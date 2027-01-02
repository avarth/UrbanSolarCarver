"""Which stages of a project have output that matches its settings and inputs, and which stages a run has to execute.

project.json keeps one record per completed stage: the settings it ran with, the inputs revision and the run_id of its
manifest. Preprocessing and thresholding run once per criterion, so each criterion has its own records of them
(``criterion_records``), with the fingerprint of its joined test surfaces; exporting and massing are built once, from the
last criterion that is on, and their records (``stage_records``) hold that criterion's settings. A stage is ``current``
when its record still matches the project, ``out_of_date`` when it completed but its settings, its inputs or the stage it
read changed since, and ``missing`` when it never completed (or a run that was cut off removed its record, or a file it
wrote is gone from the project folder). The engine compares settings only and does not know whether a stage
ever ran, so this module is where the service decides that.

What goes out of date: the maximum volume, context, terrain, weather file or a shared setting change every criterion's
settings or the inputs, so everything. The inputs are compared by content (inputs_fingerprint): an edit undone, or a file added
and removed again, leaves the joined files as the run read them, and the stages current, though inputs_revision rose with each
change. A record written before the fingerprint existed is compared by the revision; a criterion's own settings or test surfaces (its fingerprint) date its
preprocessing, and through it the thresholding of every criterion after it; a change of order, a bypass or a deletion
gives a criterion another previous one than its thresholding was decided after, which dates it and every one after it. The
preprocessing record of an energy-weighted criterion keeps the typical building's key it ran with (typical_building.py): a change
of the building dates the preprocessing of those criteria only. The preprocessing record of a Views criterion looking at targets keeps
the fingerprint of its target files (view_targets_fingerprint): a target file replaced, or a picked set built again after the
surroundings changed, dates the preprocessing of exactly the criteria that look at it; a rename of the set dates none (a target's
name is not part of the settings compared). The preprocessing of a weighted criterion that has no performance measure, though its settings
keep one (an analysis of a version before the measure), is out of date, so that a run writes it (lacks_performance_measure).
"""
from __future__ import annotations

import functools
import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import ConfigError
from ..settings.mode_registry import MODES
from ..settings.pydantic_schemas import UserConfig
from ..settings.stage_settings import PIPELINE_STAGES, has_performance_measure, stage_folder, stages_needed_for, stages_to_rerun
from . import project_config, project_location, stored_files, test_surfaces, typical_building, view_features
from .api_models import ProjectJson, StageRecord, StageState, StageStatusReply
from .criteria import active_criteria, criterion_run_folder, names_weather_file, uses_typical_building, written_view_target_files
from .projects import (
    INPUTS_FOLDER, JOINED_FOLDER, OPTIONAL_MESH_ROLES, REQUIRED_MESH_ROLES, RUN_FOLDER, WEATHER_FILE_NAME, WEATHER_ROLE, ProjectStore,
)
from .score_points import resolve_stored_path

MANIFEST_FILE_NAME = "manifest.json"
ANALYSIS_STAGES = ("preprocessing", "thresholding")     # the stages every criterion runs, and every result is built on
LEAF_STAGES = ("exporting", "massing")                  # built once, from the last criterion's thresholding
# The manifest fields that name the files each stage wrote; time-based and tilted plane runs have no patch weights, and
# only view runs have a view measure, a height field and the open view per cell. The other weighted modes have a performance
# measure (performance_readout).
OUTPUT_FIELDS = {
    "preprocessing": ("scores_path", "voxel_grid_path", "footprint_path", "patch_weights_path", "skipped_surfaces_path",
                      "view_measure_path", "view_heights_path", "performance_measure_path"),
    "thresholding": ("mask_path", "scores_compared_with_cutoff_path", "view_cells_open_path", "kept_volume_voxels_path"),
    "exporting": ("mesh_path",),
    "massing": ("plates_path", "mesh_path", "export_mesh_path", "standing_mesh_path"),
}
def inputs_fingerprint(project_folder: Path, with_weather: bool = True) -> str:
    """One digest of what every run of the project reads besides its settings and test surfaces: the joined maximum volume, context
    and terrain, and the weather file, each by its content (test_surfaces.cached_content_digest; none for a file that is not there). Each raise of inputs_revision
    changes one of them, so two equal fingerprints mean the same inputs, whatever happened in between."""
    paths = [Path(project_folder) / JOINED_FOLDER / f"{role}.ply" for role in (*REQUIRED_MESH_ROLES, *OPTIONAL_MESH_ROLES)]
    if with_weather:        # left out for a criterion whose mode reads no weather file (_inputs_changed)
        paths.append(Path(project_folder) / INPUTS_FOLDER / WEATHER_FILE_NAME)
    whole = hashlib.sha256()
    for path in paths:
        whole.update(f"{path.name}={test_surfaces.cached_content_digest(path) or 'none'};".encode("utf-8"))
    return whole.hexdigest()


def view_targets_fingerprint(project_folder: Path, project_json: ProjectJson, criterion_id: str) -> str | None:
    """One digest of the target files of a Views criterion looking at targets: each file config.yaml gives it (written_view_target_files),
    in order, by its name and the sha256 of its content (none for a file that is not there), as test_surfaces.fingerprint digests a
    joined test surface file. None for a criterion that does not look at targets."""
    file_names = written_view_target_files(project_json, criterion_id)
    if file_names is None:
        return None
    whole = hashlib.sha256()
    for file_name in file_names:
        digest = test_surfaces.cached_content_digest(test_surfaces.stored_path(project_folder, file_name))
        whole.update(f"{file_name}={digest or 'none'};".encode("utf-8"))
    return whole.hexdigest()


@dataclass(frozen=True)
class StageChoice:
    """The stages a run executes, the stages it asks the engine to produce, and where in the chain it starts."""
    stages: list[str]               # pipeline order; empty when everything asked for is current
    produce_for_engine: list[str]   # the chosen stages that were asked for
    start_from: str | None          # the first of stages (the engine's start_from); None when nothing runs
    trace_criteria: list[str]       # the criteria that are on whose preprocessing is not current, in chain order: traced again
    # Every criterion that is on -> the stages the run executes for it, as run_chain runs them (empty when it runs none).
    criterion_stages: dict[str, list[str]]
    # Where thresholding starts when run_chain would not start it there on its own: with trace_criteria, a criterion before the
    # first traced one (its thresholding is not current while its preprocessing is); without them, the first criterion whose
    # thresholding is not current. None when thresholding starts at the first traced or the first criterion anyway, or does not run.
    threshold_from: str | None = None


@dataclass(frozen=True)
class RunSettings:
    """What a run starts with, which the records of the stages it completes keep."""
    inputs_revision: int
    inputs_fingerprint: str                         # of the inputs at the start (inputs_fingerprint)
    inputs_fingerprint_without_weather: str         # the same, the weather file left out
    criteria: dict[str, dict]                       # criterion id -> its settings as one flat mapping (read_stored_config)
    test_surfaces_fingerprints: dict[str, str | None]   # criterion id -> fingerprint of its joined test surface file
    leaf_settings: dict                             # the settings of the last criterion that is on: exporting and massing run with them
    # criterion id -> the typical building's key, for the criteria that are on and use it (criteria.uses_typical_building)
    weights_keys: dict[str, str] = field(default_factory=dict)
    typical_building_values: dict | None = None     # the typical building's values, when a criterion that is on uses it
    # criterion id -> the ids of the view features written into its view_regions, in order, for the Views criteria that are on
    view_feature_ids: dict[str, list[int]] = field(default_factory=dict)
    # criterion id -> the fingerprint of its target files (view_targets_fingerprint), for the Views criteria that are on and look at targets
    view_targets_fingerprints: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class _ProjectStatus:
    criteria: dict[str, dict[str, StageState]]      # as criterion_status
    stages: dict[str, StageState]                   # as stage_status


def _read_manifest_file(manifest_path: Path) -> dict | None:
    """A manifest as a dict; None when it is not there or cannot be read."""
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return manifest if isinstance(manifest, dict) else None


def _read_manifest(run_folder: Path, stage: str) -> dict | None:
    """The manifest of exporting or massing; None when the stage has none or it cannot be read."""
    return _read_manifest_file(stage_folder(run_folder, stage) / MANIFEST_FILE_NAME)


def _read_criterion_manifest(run_folder: Path, criterion_id: str, stage: str) -> dict | None:
    """The manifest of a criterion's preprocessing or thresholding; None when it has none or it cannot be read."""
    return _read_manifest_file(criterion_run_folder(run_folder, criterion_id, stage) / MANIFEST_FILE_NAME)


def _with_its_files(manifest: dict | None, folder: Path, stage: str) -> dict | None:
    """*manifest*, or None when a file it names is gone, so the stage is missing and a run writes it again."""
    if manifest is None:
        return None
    stored_paths = [manifest[field_name] for field_name in OUTPUT_FIELDS[stage] if manifest.get(field_name)]
    return manifest if all(resolve_stored_path(folder, path).is_file() for path in stored_paths) else None


def _output_of_criterion_stage(run_folder: Path, criterion_id: str, stage: str) -> dict | None:
    """The manifest of a criterion's preprocessing or thresholding, when the files it names are there."""
    return _with_its_files(_read_criterion_manifest(run_folder, criterion_id, stage), criterion_run_folder(run_folder, criterion_id, stage), stage)


def criterion_status(store: ProjectStore, name: str) -> dict[str, dict[str, StageState]]:
    """The state of the preprocessing and the thresholding of every criterion that is on, in chain order; a bypassed criterion is
    not listed, and with no criterion on the mapping is empty.

    A criterion's preprocessing is current when its record, its manifest and the files the manifest names exist, the inputs
    (by their fingerprint), the fingerprint of its test surfaces and, for one looking at targets, that of its target files are the
    recorded ones, its settings would not run it again and it has the performance measure they keep. Its
    thresholding is current when its preprocessing is current and is the run the thresholding read, its settings would not run
    it again, and it was decided after
    the thresholding run of the previous criterion that is on (none for the first), which is current.
    """
    return _project_status(store, name).criteria


def stage_status(store: ProjectStore, name: str) -> dict[str, StageState]:
    """The state of every pipeline stage of a project, in pipeline order.

    Preprocessing and thresholding sum up the criteria that are on (criterion_status): missing when one is missing (or no
    criterion is on), else out_of_date when one is, else current. Exporting and massing read the thresholding of the last
    criterion that is on. When the stored settings of a criterion do not validate (a hand-edited config.yaml, or an engine update
    that validates a setting differently), none of its stages can be current, so every completed one is out_of_date; the
    project still opens and the next save or run reports the field.
    """
    return _project_status(store, name).stages


def stage_status_reply(store: ProjectStore, name: str) -> StageStatusReply:
    """stage_status and criterion_status in one reply, with the stored input files changed in the folder or missing from it."""
    status = _project_status(store, name)
    return StageStatusReply(stages=status.stages, criteria=status.criteria, input_changes=stored_files.input_changes(store, name))


def _project_status(store: ProjectStore, name: str) -> _ProjectStatus:
    project_json = store.read_project_json(name)
    project_folder = store.open(name)
    run_folder = project_folder / RUN_FOLDER
    inputs_now = (inputs_fingerprint(project_folder), inputs_fingerprint(project_folder, with_weather=False))
    criteria: dict[str, dict[str, StageState]] = {}
    last_config = None
    previous_thresholding: tuple[StageState, StageRecord | None] | None = None   # of the previous criterion that is on
    active = active_criteria(project_json.criteria)
    building_key = (typical_building.current_key(store, name, project_json)
                    if any(uses_typical_building(criterion) for criterion in active) else None)
    for criterion in active:
        criterion_id = criterion.id
        last_config = criterion_config(store, name, criterion_id)
        records = project_json.criterion_records.get(criterion_id, {})
        preprocessing = _preprocessing_state(
            store, name, project_json, inputs_now, records.get("preprocessing"), _output_of_criterion_stage(run_folder, criterion_id, "preprocessing"),
            last_config, test_surfaces.fingerprint(project_folder, criterion_id), building_key if uses_typical_building(criterion) else None,
            view_targets_fingerprint(project_folder, project_json, criterion_id))
        thresholding = _thresholding_state(
            store, name, project_json, inputs_now, records.get("thresholding"), _output_of_criterion_stage(run_folder, criterion_id, "thresholding"),
            last_config, (preprocessing, records.get("preprocessing")), previous_thresholding)
        criteria[criterion_id] = {"preprocessing": preprocessing, "thresholding": thresholding}
        previous_thresholding = (thresholding, records.get("thresholding"))
    stages: dict[str, StageState] = {stage: _sum_of([states[stage] for states in criteria.values()]) for stage in ANALYSIS_STAGES}
    for stage in LEAF_STAGES:
        stages[stage] = _leaf_state(store, name, project_json, inputs_now, stage, _with_its_files(_read_manifest(run_folder, stage), stage_folder(run_folder, stage), stage), last_config,
                                    previous_thresholding or ("missing", None))
    return _ProjectStatus(criteria=criteria, stages=stages)


def criterion_config(store: ProjectStore, name: str, criterion_id: str) -> UserConfig | None:
    """The validated config of a criterion; None when its stored settings do not validate."""
    try:
        return project_config.load_project_config(store, name, criterion_id)
    except ConfigError:
        return None


def _sum_of(states: list[StageState]) -> StageState:
    """One state for a stage of several criteria: missing when one is missing or there is none, else out_of_date when one is."""
    if not states or "missing" in states:
        return "missing"
    return "out_of_date" if "out_of_date" in states else "current"


def _state_from_record(store: ProjectStore, name: str, project_json: ProjectJson, inputs_now: tuple[str, str], stage: str, record: StageRecord | None,
                       manifest: dict | None, current_config: UserConfig | None) -> StageState | None:
    """The checks every stage starts with: missing without its record or manifest; out_of_date when the manifest is not the run the record
    describes, the current settings do not validate, the inputs changed (*inputs_now*, the fingerprint of the inputs now) or the settings would run the stage again. None
    when the stage passes them."""
    if record is None or manifest is None:
        return "missing"
    if manifest.get("run_id") != record.manifest_run_id:
        # The stage ran again outside the app (usc run in the project folder): the record describes another run's results
        return "out_of_date"
    if current_config is None or _inputs_changed(project_json, inputs_now, record, current_config):
        return "out_of_date"
    if _settings_changed(store, name, stage, record, current_config):
        return "out_of_date"
    return None


def _inputs_changed(project_json: ProjectJson, inputs_now: tuple[str, str], record: StageRecord, current_config: UserConfig) -> bool:
    """Whether the inputs differ from those *record*'s stage ran with: by their fingerprint (*inputs_now*: with and without the
    weather file), or by the inputs revision for a record written before the fingerprint existed. The weather file counts
    only where the mode of *current_config* reads one (the stages of another mode are not reached by its change); a record
    written before the fingerprint without it existed is compared with the weather file, as it was."""
    if record.inputs_fingerprint is None:
        return record.inputs_revision != project_json.inputs_revision
    with_weather, without_weather = inputs_now
    if not MODES[current_config.mode].needs_epw and record.inputs_fingerprint_without_weather is not None:
        return record.inputs_fingerprint_without_weather != without_weather
    return record.inputs_fingerprint != with_weather


def lacks_performance_measure(config: UserConfig, performance_measure_path: str | None) -> bool:
    """Whether a criterion's preprocessing lacks the performance measure it would keep with its current settings: the mode of *config*
    keeps one, its performance_readout is on, and *performance_measure_path*, the field of the preprocessing manifest, names none (None
    too for a manifest written before the field existed). Preprocessing has to run again to write it."""
    return has_performance_measure(config.mode) and config.performance_readout and not performance_measure_path


def _preprocessing_state(store: ProjectStore, name: str, project_json: ProjectJson, inputs_now: tuple[str, str], record: StageRecord | None, manifest: dict | None,
                         current_config: UserConfig | None, fingerprint: str | None, weights_key: str | None = None,
                         targets_fingerprint: str | None = None) -> StageState:
    """The state of a criterion's preprocessing; *fingerprint* is the one of its joined test surface file now, *weights_key* the
    typical building's key now for a criterion that uses it (None for another), *targets_fingerprint* the one of its target files
    now for a Views criterion looking at targets (view_targets_fingerprint; None for another)."""
    state = _state_from_record(store, name, project_json, inputs_now, "preprocessing", record, manifest, current_config)
    if state is not None:
        return state
    if record.test_surfaces_fingerprint != fingerprint:
        return "out_of_date"
    if weights_key is not None and record.weights_key != weights_key:
        return "out_of_date"
    if record.view_targets_fingerprint != targets_fingerprint:
        return "out_of_date"
    if lacks_performance_measure(current_config, manifest.get("performance_measure_path")):
        return "out_of_date"
    return "current"


def _thresholding_state(store: ProjectStore, name: str, project_json: ProjectJson, inputs_now: tuple[str, str], record: StageRecord | None, manifest: dict | None,
                        current_config: UserConfig | None, preprocessing: tuple[StageState, StageRecord | None],
                        previous_thresholding: tuple[StageState, StageRecord | None] | None) -> StageState:
    """The state of a criterion's thresholding; *preprocessing* is the state and record of its preprocessing, *previous_thresholding*
    those of the previous criterion's thresholding (None for the first criterion)."""
    state = _state_from_record(store, name, project_json, inputs_now, "thresholding", record, manifest, current_config)
    if state is not None:
        return state
    if not _reads_current_run(*preprocessing, manifest.get("upstream_run_id")):
        return "out_of_date"
    if previous_thresholding is None:
        return "current" if manifest.get("after_run_id") is None else "out_of_date"
    return "current" if _reads_current_run(*previous_thresholding, manifest.get("after_run_id")) else "out_of_date"


def _leaf_state(store: ProjectStore, name: str, project_json: ProjectJson, inputs_now: tuple[str, str], stage: str, manifest: dict | None,
                current_config: UserConfig | None, last_thresholding: tuple[StageState, StageRecord | None]) -> StageState:
    """The state of exporting or massing; *current_config* and *last_thresholding* are of the last criterion that is on."""
    state = _state_from_record(store, name, project_json, inputs_now, stage, project_json.stage_records.get(stage), manifest, current_config)
    if state is not None:
        return state
    if not _reads_current_run(*last_thresholding, manifest.get("upstream_run_id")):
        return "out_of_date"
    if stage == "massing":
        figures_out_of_date, has_floors_received = _what_plates_tell(
            resolve_stored_path(stage_folder(store.open(name) / RUN_FOLDER, stage), manifest.get("plates_path") or "plates.json"))
        # A version before 2026-12-27 wrote no mesh of the form with the floors received, so a study would leave those out
        if figures_out_of_date or (has_floors_received and not manifest.get("standing_mesh_path")):
            return "out_of_date"
    return "current"


def _what_plates_tell(plates_path: Path) -> tuple[bool, bool]:
    """Whether a massing has figures of an earlier version and has to be built again, and whether it has floors received from other
    sites. Before 2026-12-18 a storey without floor area (modules too narrow to draw a floor plate) was counted, so the storeys and the
    height are wrong (a later one names its figures_version); before 2026-12-28 a massing with a FAR did not say what counts as short."""
    try:
        stat = plates_path.stat()
    except OSError:
        return False, False
    return _read_what_plates_tell(plates_path, stat.st_mtime_ns, stat.st_size)


@functools.lru_cache(maxsize=64)
def _read_what_plates_tell(plates_path: Path, _modified_ns: int, _size: int) -> tuple[bool, bool]:
    """_what_plates_tell of a file as it was at that time and size: the state is asked for often, the file can be large."""
    try:
        plates = json.loads(plates_path.read_text(encoding="utf-8"))
        development, areas = plates.get("development"), plates.get("floor_area_m2_per_floor")
        if not development:
            return False, False
        received = ((development.get("transfer") or {}).get("received_m2") or 0.0) > 0.0
        targets = [group.get("floor_area_target") for group in (development, *(development.get("sites") or []))]
        if any(target is not None for target in targets) and "counted_short_m2" not in development:
            return True, received
        if "figures_version" in development or "storeys" not in development or areas is None:
            return False, received
        return development["storeys"] != sum(area > 0.0 for area in areas), received
    except (OSError, ValueError, TypeError, AttributeError):
        return False, False


def _settings_changed(store: ProjectStore, name: str, stage: str, record: StageRecord, current_config: UserConfig) -> bool:
    """Whether the stage would run again with the current settings; a record that no longer builds a valid config counts as changed."""
    try:
        recorded_config = project_config.config_from_settings(store, name, record.config)
    except ConfigError:     # e.g. an engine update since the run removed or newly validates a setting
        return True
    return stage in stages_to_rerun(recorded_config, current_config, [stage])


def _reads_current_run(state: StageState, record: StageRecord | None, run_id_read: str | None) -> bool:
    """Whether a manifest read (as its upstream, or as the thresholding it was decided after) the run that a current stage's record describes."""
    return state == "current" and record is not None and record.manifest_run_id == run_id_read


def choose_stages(store: ProjectStore, name: str, produce: list[str]) -> StageChoice:
    """The stages to execute to bring *produce* up to date, and the criteria they run for.

    When the preprocessing of a criterion that is on is not current (as far as *produce* needs it), the run starts at
    preprocessing and traces those criteria again (trace_criteria); run_chain then thresholds every criterion from the first
    traced one on, or from an earlier one whose thresholding is not current (threshold_from). Else, when the thresholding of
    one is not current, it starts at thresholding and thresholds the chain from the first criterion whose thresholding is not
    current on (threshold_from; the ones before it keep theirs). Either way it runs every stage of *produce* that follows: those read the new thresholding, so they cannot stay.
    Otherwise it runs each stage of *produce* that is not current. Raises ValueError for a stage name the pipeline does not have.
    """
    needed = stages_needed_for(produce)
    status = _project_status(store, name)
    analysis_stages = [stage for stage in ANALYSIS_STAGES if stage in needed]
    leaves = [stage for stage in needed if stage in LEAF_STAGES]
    trace = [criterion_id for criterion_id, states in status.criteria.items() if states["preprocessing"] != "current"]
    if trace and "preprocessing" in analysis_stages:
        chosen = {*analysis_stages, *leaves}
    elif "thresholding" in analysis_stages and any(states["thresholding"] != "current" for states in status.criteria.values()):
        trace, chosen = [], {"thresholding", *leaves}
    else:
        trace, chosen = [], {stage for stage in leaves if status.stages[stage] != "current"}
    stages = [stage for stage in PIPELINE_STAGES if stage in chosen]
    criterion_ids = list(status.criteria)
    threshold_from = None
    if "thresholding" in chosen:
        # Thresholding starts at the first criterion whose is not current; run_chain starts it at the first traced one (or at the
        # first criterion, with no tracing) unless told.
        first_to_threshold = next(criterion_id for criterion_id in criterion_ids if status.criteria[criterion_id]["thresholding"] != "current")
        starts_on_its_own_at = criterion_ids.index(trace[0]) if trace else 0
        if criterion_ids.index(first_to_threshold) != starts_on_its_own_at:     # a traced criterion's thresholding is never current
            threshold_from = first_to_threshold
    return StageChoice(stages=stages, produce_for_engine=[stage for stage in stages if stage in produce],
                       start_from=stages[0] if stages else None, trace_criteria=trace,
                       criterion_stages=_criterion_stages(criterion_ids, stages, trace, threshold_from), threshold_from=threshold_from)


def _criterion_stages(criterion_ids: list[str], stages: list[str], trace: list[str], threshold_from: str | None) -> dict[str, list[str]]:
    """The analysis stages a run of *stages* executes for each criterion, as run_chain runs them: from preprocessing it traces the
    criteria of *trace* and thresholds every criterion from the first of them (or from *threshold_from*, when that is earlier) on;
    from thresholding it thresholds every criterion from *threshold_from* on (from the first, without it)."""
    thresholds = "thresholding" in stages
    starts = [criterion_ids.index(criterion_id) for criterion_id in [*trace, *([threshold_from] if threshold_from else [])]]
    first_thresholded = min(starts) if starts else 0
    return {criterion_id: [*(["preprocessing"] if "preprocessing" in stages and criterion_id in trace else []),
                           *(["thresholding"] if thresholds and position >= first_thresholded else [])]
            for position, criterion_id in enumerate(criterion_ids)}


def envelope_voxel_size(store: ProjectStore, name: str) -> float | None:
    """The voxel size of the grid the envelope mesh on disk was built from.

    It is the one of the settings exporting last completed with. Without that record (a run that redoes exporting removed
    it when it began, or a run was cut off) it is the one of the manifest chain: the preprocessing run that the thresholding
    run exporting read was built on, found through the upstream manifest each names (in the chain layout, exporting names the
    last criterion's thresholding). None when that chain is broken (a later run replaced one of them) or the recorded
    settings no longer validate.
    """
    record = store.read_project_json(name).stage_records.get("exporting")
    if record is None:
        return _voxel_size_of_the_exporting_chain(store.open(name) / RUN_FOLDER)
    try:
        return project_config.config_from_settings(store, name, record.config).voxel_size
    except ConfigError:
        return None


def _voxel_size_of_the_exporting_chain(run_folder: Path) -> float | None:
    """The preprocessing manifest's voxel size when exporting read the thresholding run on disk, and it the preprocessing run."""
    exporting_folder = stage_folder(run_folder, "exporting")
    exporting = _read_manifest_file(exporting_folder / MANIFEST_FILE_NAME)
    thresholding = _upstream_of(exporting_folder, exporting)
    preprocessing = _upstream_of(*thresholding) if thresholding is not None else None
    if preprocessing is None:
        return None
    voxel_size = preprocessing[1].get("voxel_size")
    return float(voxel_size) if isinstance(voxel_size, (int, float)) else None


def _upstream_of(manifest_folder: Path, manifest: dict | None) -> tuple[Path, dict] | None:
    """The folder and the manifest that a manifest names as its upstream, when it is there and is the run that manifest read."""
    stored_path = manifest.get("upstream_manifest") if manifest is not None else None
    if not isinstance(stored_path, str):
        return None
    path = Path(stored_path)
    upstream_path = path if path.is_absolute() else Path(os.path.normpath(manifest_folder / path))
    upstream = _read_manifest_file(upstream_path)
    if upstream is None or upstream.get("run_id") != manifest.get("upstream_run_id"):
        return None
    return upstream_path.parent, upstream


def forget_stages(store: ProjectStore, name: str, stages, criterion_stages: dict[str, list[str]] | None = None) -> None:
    """Remove the records of *stages*, so they count as missing until a run completes them again.

    *criterion_stages* names the preprocessing and thresholding records to remove per criterion (StageChoice.criterion_stages);
    without it those of *stages* are removed for every criterion.
    """
    with store.project_lock(name):
        project_json = store.read_project_json(name)
        for stage in stages:
            if stage not in ANALYSIS_STAGES:
                project_json.stage_records.pop(stage, None)
                continue
            for criterion_id, records in project_json.criterion_records.items():
                if criterion_stages is None or stage in criterion_stages.get(criterion_id, ()):
                    records.pop(stage, None)
        store.write_project_json(name, project_json)


def run_settings(store: ProjectStore, name: str) -> RunSettings:
    """The settings, inputs revision and fingerprint, test surface fingerprints and typical building a run starting now runs with, for
    record_stages."""
    with store.project_lock(name):
        project_json = store.read_project_json(name)
        project_folder = store.open(name)
        active = active_criteria(project_json.criteria)
        active_ids = [criterion.id for criterion in active]
        criteria = {criterion_id: project_config.read_stored_config(store, name, criterion_id) for criterion_id in active_ids}
        building_users = [criterion.id for criterion in active if uses_typical_building(criterion)]
        building_key = typical_building.current_key(store, name, project_json) if building_users else None
        building = typical_building.building_of(project_json) if building_users else None
        return RunSettings(
            inputs_revision=project_json.inputs_revision, inputs_fingerprint=inputs_fingerprint(project_folder),
            inputs_fingerprint_without_weather=inputs_fingerprint(project_folder, with_weather=False), criteria=criteria,
            test_surfaces_fingerprints={criterion_id: test_surfaces.fingerprint(project_folder, criterion_id) for criterion_id in active_ids},
            leaf_settings=criteria[active_ids[-1]] if active_ids else project_config.read_stored_config(store, name),
            weights_keys={criterion_id: building_key for criterion_id in building_users},
            typical_building_values=building.values if building is not None else None,
            view_feature_ids={criterion_id: feature_ids for criterion_id in active_ids
                              if (feature_ids := view_features.written_view_feature_ids(project_json, criterion_id)) is not None},
            view_targets_fingerprints={criterion_id: fingerprint for criterion_id in active_ids
                                       if (fingerprint := view_targets_fingerprint(project_folder, project_json, criterion_id)) is not None})


def record_stages(store: ProjectStore, name: str, choice: StageChoice, settings: RunSettings) -> None:
    """Record the stages of *choice* as completed with *settings* (taken when the run started) and the manifest each wrote:
    each criterion's preprocessing and thresholding that ran, with its settings and test surface fingerprint (and the typical
    building's key in the preprocessing of a criterion that uses it, the ids of the view features written in that of a Views
    criterion, the fingerprint of the target files in that of one looking at targets), and exporting and massing, with the settings
    of the last criterion."""
    _record(store, name, settings, stage_run_ids(store, name, choice))


def stage_run_ids(store: ProjectStore, name: str, choice: StageChoice) -> dict[tuple[str | None, str], str | None]:
    """The run_id of the manifest on disk of each stage of *choice*, None without one: (criterion id, stage) for preprocessing and
    thresholding, (None, stage) for exporting and massing."""
    run_folder = store.open(name) / RUN_FOLDER
    run_ids = {}
    for criterion_id, stages in choice.criterion_stages.items():
        for stage in stages:
            manifest = _read_criterion_manifest(run_folder, criterion_id, stage)
            run_ids[criterion_id, stage] = manifest.get("run_id") if manifest is not None else None
    for stage in choice.stages:
        if stage in LEAF_STAGES:
            manifest = _read_manifest(run_folder, stage)
            run_ids[None, stage] = manifest.get("run_id") if manifest is not None else None
    return run_ids


def record_finished_stages(store: ProjectStore, name: str, choice: StageChoice, settings: RunSettings,
                           run_ids_before: dict[tuple[str | None, str], str | None]) -> None:
    """As record_stages for a run that stopped before its end: only the stages it finished, whose manifest is not the one of
    *run_ids_before* (stage_run_ids when it started). A stage writes its manifest last, so a new one means the stage is complete."""
    finished = {stage: run_id for stage, run_id in stage_run_ids(store, name, choice).items()
                if run_id is not None and run_id != run_ids_before.get(stage)}
    _record(store, name, settings, finished)


def _record(store: ProjectStore, name: str, settings: RunSettings, run_ids: dict[tuple[str | None, str], str]) -> None:
    """Write the records of the stages of *run_ids* (as stage_run_ids), with *settings*."""
    with store.project_lock(name):
        project_json = store.read_project_json(name)
        for (criterion_id, stage), run_id in run_ids.items():
            if criterion_id is None:
                project_json.stage_records[stage] = StageRecord(
                    config=settings.leaf_settings, inputs_revision=settings.inputs_revision, inputs_fingerprint=settings.inputs_fingerprint,
                    inputs_fingerprint_without_weather=settings.inputs_fingerprint_without_weather, manifest_run_id=run_id)
            else:
                project_json.criterion_records.setdefault(criterion_id, {})[stage] = StageRecord(
                    config=settings.criteria[criterion_id], inputs_revision=settings.inputs_revision,
                    inputs_fingerprint=settings.inputs_fingerprint,
                    inputs_fingerprint_without_weather=settings.inputs_fingerprint_without_weather, manifest_run_id=run_id,
                    test_surfaces_fingerprint=settings.test_surfaces_fingerprints[criterion_id],
                    weights_key=settings.weights_keys.get(criterion_id) if stage == "preprocessing" else None,
                    view_feature_ids=settings.view_feature_ids.get(criterion_id) if stage == "preprocessing" else None,
                    view_targets_fingerprint=settings.view_targets_fingerprints.get(criterion_id) if stage == "preprocessing" else None)
        store.write_project_json(name, project_json)


def missing_inputs(store: ProjectStore, name: str) -> list[str]:
    """What a run of the project still lacks: the required meshes without a joined file (the role), a criterion that is on and
    protects nothing ("test_surfaces:<id>"), "criteria" when no criterion is on, the weather file when the mode of a criterion
    that is on reads one (not Sun hours with a typed location: criteria.names_weather_file), and the typical building
    (typical_building.MISSING_ROLE) when an energy-weighted criterion is on and the project has none. Context and terrain are
    optional; a bypassed criterion needs nothing."""
    project_folder = store.open(name)
    absent = [role for role in REQUIRED_MESH_ROLES if not (project_folder / JOINED_FOLDER / f"{role}.ply").is_file()]
    active = active_criteria(store.criteria(name))
    if not active:
        absent.append("criteria")
    absent += [f"{test_surfaces.ROLE}:{criterion.id}" for criterion in active
               if not criterion.test_surface_files or not test_surfaces.joined_path(project_folder, criterion.id).is_file()]
    if not (project_folder / INPUTS_FOLDER / WEATHER_FILE_NAME).is_file():
        location_typed = project_location.typed_site_location(store, name) is not None
        if any(names_weather_file(criterion.settings.get("mode"), location_typed) for criterion in active):
            absent.append(WEATHER_ROLE)
    if (any(uses_typical_building(criterion) for criterion in active)
            and typical_building.building_of(store.read_project_json(name)) is None):
        absent.append(typical_building.MISSING_ROLE)
    return absent
