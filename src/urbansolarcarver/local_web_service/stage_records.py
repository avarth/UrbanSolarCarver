"""Decide which results of a project are up to date and which stages must run.

A criterion is a demand for sun, sky or view at some test surfaces. A run carves
the maximum volume, which is divided into small cubes, the voxels. It has four
stages. Preprocessing gives each voxel a score for a criterion. Thresholding
uses the scores to decide which voxels are removed. Both run once for each
criterion. Exporting makes the mesh of the envelope and massing the storeys.
They run once, from the result of the last criterion. Criteria that are bypassed
(switched off) are left out everywhere.

When a stage is complete, project.json keeps a `StageRecord` with the settings
and inputs of the run. The record is compared with the project as it is now. The
result of a stage has one of three states:

- "current": it is up to date.
- "out_of_date": the stage must run again, in most cases because the settings,
  the inputs or an earlier result have changed since.
- "missing": the stage has never been completed, one of its files is gone, or
  the last run that included it has not completed it. Each run in the app
  deletes the records of its stages at the start.

Notes
-----
If a result is out of date, all results made from it are out of date too. Each
criterion receives the voxels that the one before it has kept. A change in one
criterion therefore reaches the thresholding of all criteria after it. It does
not reach their preprocessing.

These changes put results out of date:

- Maximum volume, context or terrain: all results, even if the mode of a
  criterion ignores the context.
- Weather file: the results of the criteria whose mode reads it.
- Shared setting: the stages that read it. For example, the voxel size concerns
  all stages and the floor height only massing.
- Base heights: the thresholding of all criteria.
- Setting of a criterion: its preprocessing or only its thresholding, depending
  on the setting.
- Test surfaces, view targets or typical building: the preprocessing of the
  criteria that use them.
- Order of the criteria, or a criterion that is added, deleted or bypassed: the
  thresholding of each criterion whose predecessor has changed. This includes a
  criterion that has become the first. If the last criterion has changed,
  exporting and massing are out of date.
- Run outside the app, for example with `usc run`: the stages that it has run.
- Update of the program: results that lack a file or a figure of the present
  version (see `criterion_status` and `_what_plates_tell`).

Names and colours do not count, for example those of a surface set. The inputs
are compared by their content. If a change is undone before the next run, the
results are up to date again.
"""
from __future__ import annotations

import functools
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from ..check_files import voxel_size_of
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
ANALYSIS_STAGES = ("preprocessing", "thresholding")
LEAF_STAGES = ("exporting", "massing")
# A manifest is the file manifest.json of a stage. It names the run and the
# files of the stage. These are its fields with the path of a file that the
# stage has written. Paths of its input files are not listed. A field can be
# None or missing, because some files are written only for certain modes or
# settings.
OUTPUT_FIELDS = {
    "preprocessing": ("scores_path", "voxel_grid_path", "footprint_path", "patch_weights_path", "skipped_surfaces_path",
                      "view_measure_path", "view_heights_path", "performance_measure_path"),
    "thresholding": ("mask_path", "scores_compared_with_cutoff_path", "view_cells_open_path", "kept_volume_voxels_path"),
    "exporting": ("mesh_path",),
    "massing": ("plates_path", "mesh_path", "export_mesh_path", "standing_mesh_path"),
}
def inputs_fingerprint(project_folder: Path, with_weather: bool = True) -> str:
    """Return one digest of the input files that all criteria share.

    A digest is a short code calculated from the content. Equal digests mean
    equal content. The files are the joined maximum volume, context and terrain
    and the weather file. A missing file also changes the digest.

    Parameters
    ----------
    project_folder : Path
    with_weather : bool
        Whether the weather file counts.
    """
    paths = [Path(project_folder) / JOINED_FOLDER / f"{role}.ply" for role in (*REQUIRED_MESH_ROLES, *OPTIONAL_MESH_ROLES)]
    if with_weather:
        paths.append(Path(project_folder) / INPUTS_FOLDER / WEATHER_FILE_NAME)
    whole = hashlib.sha256()
    for path in paths:
        whole.update(f"{path.name}={test_surfaces.cached_content_digest(path) or 'none'};".encode("utf-8"))
    return whole.hexdigest()


def view_targets_fingerprint(project_folder: Path, project_json: ProjectJson, criterion_id: str) -> str | None:
    """Return one digest of the view targets of a criterion.

    It changes with the names, the order and the content of the files. None if
    the criterion does not look at targets.
    """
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
    """Stages and criteria that a run must execute.

    Attributes
    ----------
    stages : list of str
        In the order of a run. Empty if all that was asked for is up to date.
    produce_for_engine : list of str
        Those of `stages` whose results were asked for.
    start_from : str or None
        First of `stages`. None if nothing has to run.
    trace_criteria : list of str
        Criteria whose preprocessing must run, in the order of carving. Their
        rays are traced again.
    criterion_stages : dict
        Stages that the run executes for each criterion that is not bypassed.
        The list of a criterion can be empty.
    threshold_from : str or None
        First criterion to threshold, if `run_chain` must be told. None if it
        starts at the right criterion anyway or if thresholding does not run.
    """
    stages: list[str]
    produce_for_engine: list[str]
    start_from: str | None
    trace_criteria: list[str]
    criterion_stages: dict[str, list[str]]
    threshold_from: str | None = None


@dataclass(frozen=True)
class RunSettings:
    """Settings and inputs at the start of a run.

    They go into the records of the stages that the run completes. The keys of
    `leaf_settings` and `typical_building_values` are names of settings or
    values. The keys of all other dictionaries are ids of criteria. Criteria
    that are bypassed are left out of these.

    Attributes
    ----------
    inputs_revision : int
        `ProjectJson.inputs_revision`.
    inputs_fingerprint, inputs_fingerprint_without_weather : str
        From `inputs_fingerprint`.
    criteria : dict
        Settings of each criterion, together with the shared ones.
    test_surfaces_fingerprints : dict
        Digest of the joined test surfaces of each criterion.
    leaf_settings : dict
        Settings of the last criterion, for exporting and massing.
    weights_keys : dict
        Digest of the typical building, the weather file and a typed location,
        for the criteria that use the building (see `weights_key` in
        typical_building.py).
    typical_building_values : dict or None
        Values of the typical building. None if no criterion uses it.
    view_feature_ids : dict
        Distant features of each criterion that looks at some, in the order of
        its view regions.
    view_targets_fingerprints : dict
        From `view_targets_fingerprint`, for the criteria that look at targets.
    """
    inputs_revision: int
    inputs_fingerprint: str
    inputs_fingerprint_without_weather: str
    criteria: dict[str, dict]
    test_surfaces_fingerprints: dict[str, str | None]
    leaf_settings: dict
    weights_keys: dict[str, str] = field(default_factory=dict)
    typical_building_values: dict | None = None
    view_feature_ids: dict[str, list[int]] = field(default_factory=dict)
    view_targets_fingerprints: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class _ProjectStatus:
    """States of the criteria and of the stages, as in `StageStatusReply`."""
    criteria: dict[str, dict[str, StageState]]
    stages: dict[str, StageState]


def _read_manifest_file(manifest_path: Path) -> dict | None:
    """Return the content of a manifest, or None if it cannot be read."""
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return manifest if isinstance(manifest, dict) else None


def _read_manifest(run_folder: Path, stage: str) -> dict | None:
    """Return the manifest of exporting or massing, or None."""
    return _read_manifest_file(stage_folder(run_folder, stage) / MANIFEST_FILE_NAME)


def _read_criterion_manifest(run_folder: Path, criterion_id: str, stage: str) -> dict | None:
    """Return the manifest of a stage of a criterion, or None."""
    return _read_manifest_file(criterion_run_folder(run_folder, criterion_id, stage) / MANIFEST_FILE_NAME)


def _with_its_files(manifest: dict | None, folder: Path, stage: str) -> dict | None:
    """Return a manifest, or None if one of its files is missing."""
    if manifest is None:
        return None
    stored_paths = [manifest[field_name] for field_name in OUTPUT_FIELDS[stage] if manifest.get(field_name)]
    return manifest if all(resolve_stored_path(folder, path).is_file() for path in stored_paths) else None


def _output_of_criterion_stage(run_folder: Path, criterion_id: str, stage: str) -> dict | None:
    """Return the manifest of a stage of a criterion if its files exist."""
    return _with_its_files(_read_criterion_manifest(run_folder, criterion_id, stage), criterion_run_folder(run_folder, criterion_id, stage), stage)


def criterion_status(store: ProjectStore, name: str) -> dict[str, dict[str, StageState]]:
    """Return the states of preprocessing and thresholding for each criterion.

    The criteria are in the order of carving, without those that are bypassed.

    Notes
    -----
    Preprocessing is up to date if all of this holds:

    - Its record, its manifest and its files exist, and the manifest is from the
      run in the record.
    - The inputs, the test surfaces and the view targets have the same content.
    - Its settings and the typical building are the same.
    - It has written the performance measure if the settings ask for one.

    Thresholding is up to date if all of this holds:

    - The first point above holds for it too.
    - The inputs have the same content, and its settings are the same.
    - It has used the present preprocessing of the same criterion, which is up
      to date.
    - It has used the present thresholding of the criterion before it, which is
      up to date. The first criterion must have been the first in its run too.
    """
    return _project_status(store, name).criteria


def stage_status(store: ProjectStore, name: str) -> dict[str, StageState]:
    """Return the state of each stage, in the order of a run.

    For preprocessing and thresholding, this is the worst state of the criteria
    that are not bypassed. "missing" is worse than "out_of_date". If all
    criteria are bypassed, both stages are "missing".

    If the stored settings of a criterion are not valid, none of its results can
    be up to date. This can happen after config.yaml was edited by hand or after
    an update of the program. The project can still be opened. The error is
    shown at the next run or change.
    """
    return _project_status(store, name).stages


def stage_status_reply(store: ProjectStore, name: str) -> StageStatusReply:
    """Return the states of all stages and the changed and missing files."""
    status = _project_status(store, name)
    return StageStatusReply(stages=status.stages, criteria=status.criteria, input_changes=stored_files.input_changes(store, name))


def _project_status(store: ProjectStore, name: str) -> _ProjectStatus:
    """Return the states of all stages and criteria of a project."""
    project_json = store.read_project_json(name)
    project_folder = store.open(name)
    run_folder = project_folder / RUN_FOLDER
    inputs_now = (inputs_fingerprint(project_folder), inputs_fingerprint(project_folder, with_weather=False))
    criteria: dict[str, dict[str, StageState]] = {}
    last_config = None
    previous_thresholding: tuple[StageState, StageRecord | None] | None = None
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
    """Return the config of a criterion, or None if it is not valid."""
    try:
        return project_config.load_project_config(store, name, criterion_id)
    except ConfigError:
        return None


def _sum_of(states: list[StageState]) -> StageState:
    """Return the worst of some states. Without any, it is "missing"."""
    if not states or "missing" in states:
        return "missing"
    return "out_of_date" if "out_of_date" in states else "current"


def _state_from_record(store: ProjectStore, name: str, project_json: ProjectJson, inputs_now: tuple[str, str], stage: str, record: StageRecord | None,
                       manifest: dict | None, current_config: UserConfig | None) -> StageState | None:
    """Return the state of a stage as far as its own record shows it.

    Parameters
    ----------
    store : ProjectStore
    name : str
    project_json : ProjectJson
    inputs_now : (str, str)
        From `inputs_fingerprint` with and without the weather file.
    stage : str
    record : StageRecord or None
    manifest : dict or None
        None if the manifest or one of its files is missing.
    current_config : UserConfig or None
        None if the settings are not valid.

    Returns
    -------
    str or None
        "missing" or "out_of_date". None if the record gives no reason for
        either. The caller must then check the earlier results that the stage
        has used.
    """
    if record is None or manifest is None:
        return "missing"
    if manifest.get("run_id") != record.manifest_run_id:
        # The stage has run again outside the app, for example with `usc run`.
        # The record then belongs to an earlier result.
        return "out_of_date"
    if current_config is None or _inputs_changed(project_json, inputs_now, record, current_config):
        return "out_of_date"
    if _settings_changed(store, name, stage, record, current_config):
        return "out_of_date"
    return None


def _inputs_changed(project_json: ProjectJson, inputs_now: tuple[str, str], record: StageRecord, current_config: UserConfig) -> bool:
    """Return whether the inputs have changed since a stage ran.

    The weather file counts only if the mode reads it. Records of older versions
    have no fingerprint without the weather file, or no fingerprint at all. The
    first are compared with the weather file, the others by `inputs_revision`.
    """
    if record.inputs_fingerprint is None:
        return record.inputs_revision != project_json.inputs_revision
    with_weather, without_weather = inputs_now
    if not MODES[current_config.mode].needs_epw and record.inputs_fingerprint_without_weather is not None:
        return record.inputs_fingerprint_without_weather != without_weather
    return record.inputs_fingerprint != with_weather


def lacks_performance_measure(config: UserConfig, performance_measure_path: str | None) -> bool:
    """Return whether a criterion lacks a required performance measure.

    False if its mode has none or if `performance_readout` is off.
    `has_performance_measure` explains the measure.

    Parameters
    ----------
    config : UserConfig
    performance_measure_path : str or None
        From the manifest of preprocessing. None if the file was not written.
    """
    return has_performance_measure(config.mode) and config.performance_readout and not performance_measure_path


def _preprocessing_state(store: ProjectStore, name: str, project_json: ProjectJson, inputs_now: tuple[str, str], record: StageRecord | None, manifest: dict | None,
                         current_config: UserConfig | None, fingerprint: str | None, weights_key: str | None = None,
                         targets_fingerprint: str | None = None) -> StageState:
    """Return the state of the preprocessing of a criterion.

    Parameters
    ----------
    store, name, project_json, inputs_now, record, manifest, current_config
        As in `_state_from_record`.
    fingerprint : str or None
        Present digest of the joined test surfaces.
    weights_key : str or None
        Present key of the typical building. None if the criterion does not use
        it.
    targets_fingerprint : str or None
        Present digest of the view targets. None if the criterion does not look
        at targets.
    """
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
    """Return the state of the thresholding of a criterion.

    Parameters
    ----------
    store, name, project_json, inputs_now, record, manifest, current_config
        As in `_state_from_record`.
    preprocessing : (str, StageRecord or None)
        State and record of the preprocessing of this criterion.
    previous_thresholding : (str, StageRecord or None) or None
        State and record of the thresholding of the criterion before it. None
        for the first criterion.
    """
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
    """Return the state of exporting or massing.

    Parameters
    ----------
    store, name, project_json, inputs_now, stage, manifest
        As in `_state_from_record`.
    current_config : UserConfig or None
        Settings of the last criterion.
    last_thresholding : (str, StageRecord or None)
        State and record of its thresholding.
    """
    state = _state_from_record(store, name, project_json, inputs_now, stage, project_json.stage_records.get(stage), manifest, current_config)
    if state is not None:
        return state
    if not _reads_current_run(*last_thresholding, manifest.get("upstream_run_id")):
        return "out_of_date"
    if stage == "massing":
        figures_out_of_date, has_floors_received = _what_plates_tell(
            resolve_stored_path(stage_folder(store.open(name) / RUN_FOLDER, stage), manifest.get("plates_path") or "plates.json"))
        # A site can receive floors from other sites. A study of the massing
        # needs the mesh that includes them (`standing_mesh_path`). Older
        # versions did not write it.
        if figures_out_of_date or (has_floors_received and not manifest.get("standing_mesh_path")):
            return "out_of_date"
    return "current"


def _what_plates_tell(plates_path: Path) -> tuple[bool, bool]:
    """Return two facts on a massing from its file plates.json.

    Returns
    -------
    bool
        Whether the massing was made by an older version with other figures. It
        must then be built again. Some versions counted storeys without floor
        area. Their number of storeys and height are wrong. Others did not store
        whether the floor area that is missing to the target is large enough to
        count (see `counted_short` in massing_plan.py).
    bool
        Whether it has floor area received from other sites.
    """
    try:
        stat = plates_path.stat()
    except OSError:
        return False, False
    return _read_what_plates_tell(plates_path, stat.st_mtime_ns, stat.st_size)


@functools.lru_cache(maxsize=64)
def _read_what_plates_tell(plates_path: Path, _modified_ns: int, _size: int) -> tuple[bool, bool]:
    """Read the file for `_what_plates_tell`.

    The result is kept in memory, because the state is asked for often and the
    file can be large. The file is read again only if its time or size has
    changed.
    """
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
    """Return whether a stage must run again because of its settings.

    This is also so if the recorded settings are no longer valid, for example
    after an update of the program.
    """
    try:
        recorded_config = project_config.config_from_settings(store, name, record.config)
    except ConfigError:
        return True
    return stage in stages_to_rerun(recorded_config, current_config, [stage])


def _reads_current_run(state: StageState, record: StageRecord | None, run_id_read: str | None) -> bool:
    """Return whether a stage has used the present result of another stage.

    Parameters
    ----------
    state : str
        State of the other stage.
    record : StageRecord or None
        Record of the other stage.
    run_id_read : str or None
        Run of the other stage that was used. It is in the manifest of the stage
        that used it.
    """
    return state == "current" and record is not None and record.manifest_run_id == run_id_read


def choose_stages(store: ProjectStore, name: str, produce: list[str]) -> StageChoice:
    """Return the stages and criteria that must run for some results.

    Parameters
    ----------
    store : ProjectStore
    name : str
    produce : list of str
        Stages whose results are wanted.

    Returns
    -------
    StageChoice

    Raises
    ------
    ValueError
        If a name in `produce` is not a stage.

    Notes
    -----
    If `produce` is only `preprocessing`, it runs for the criteria for which it
    is not up to date. In all other cases, thresholding is needed too. The first
    of these cases that applies then decides:

    1. Preprocessing is not up to date for some criteria. It runs for them.
       Thresholding runs from the first of them on, or from an earlier criterion
       whose thresholding is not up to date.
    2. Thresholding is not up to date for some criteria. It runs from the first
       of them on, because each criterion receives the voxels that the one
       before it has kept.
    3. Preprocessing and thresholding are up to date. Of exporting and massing,
       those in `produce` run that are not up to date.

    In the first two cases, exporting and massing run if they are in `produce`,
    even if their state was "current".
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
        # Without `threshold_from`, `run_chain` starts thresholding at the first
        # criterion that is traced, or at the first of all if none is.
        first_to_threshold = next(criterion_id for criterion_id in criterion_ids if status.criteria[criterion_id]["thresholding"] != "current")
        starts_on_its_own_at = criterion_ids.index(trace[0]) if trace else 0
        if criterion_ids.index(first_to_threshold) != starts_on_its_own_at:
            threshold_from = first_to_threshold
    return StageChoice(stages=stages, produce_for_engine=[stage for stage in stages if stage in produce],
                       start_from=stages[0] if stages else None, trace_criteria=trace,
                       criterion_stages=_criterion_stages(criterion_ids, stages, trace, threshold_from), threshold_from=threshold_from)


def _criterion_stages(criterion_ids: list[str], stages: list[str], trace: list[str], threshold_from: str | None) -> dict[str, list[str]]:
    """Return the stages that `run_chain` executes for each criterion.

    Parameters
    ----------
    criterion_ids : list of str
        In the order of carving.
    stages, trace, threshold_from
        As `stages`, `trace_criteria` and `threshold_from` in `StageChoice`.
    """
    thresholds = "thresholding" in stages
    starts = [criterion_ids.index(criterion_id) for criterion_id in [*trace, *([threshold_from] if threshold_from else [])]]
    first_thresholded = min(starts) if starts else 0
    return {criterion_id: [*(["preprocessing"] if "preprocessing" in stages and criterion_id in trace else []),
                           *(["thresholding"] if thresholds and position >= first_thresholded else [])]
            for position, criterion_id in enumerate(criterion_ids)}


def envelope_voxel_size(store: ProjectStore, name: str) -> float | None:
    """Return the voxel size of the envelope that is stored now, in metres.

    It is in the record of exporting. A run that includes exporting deletes this
    record at its start and writes a new one at its end. In between, the voxel
    size comes from the manifests (see `voxel_size_of`). This is also so after a
    run that stopped before exporting was complete.

    The function does not check whether the record belongs to the stored
    envelope. After `usc run` has replaced the envelope, the value is still that
    of the last run in the app.

    Returns
    -------
    float or None
        None if neither gives it, or if the recorded settings are no longer
        valid.
    """
    record = store.read_project_json(name).stage_records.get("exporting")
    if record is None:
        return voxel_size_of(stage_folder(store.open(name) / RUN_FOLDER, "exporting"))
    try:
        return project_config.config_from_settings(store, name, record.config).voxel_size
    except ConfigError:
        return None


def forget_stages(store: ProjectStore, name: str, stages, criterion_stages: dict[str, list[str]] | None = None) -> None:
    """Delete the records of some stages, so that their state is "missing".

    Parameters
    ----------
    store : ProjectStore
    name : str
    stages : iterable of str
    criterion_stages : dict or None
        Stages by criterion, as in `StageChoice`. Only these records of
        preprocessing and thresholding are deleted. None deletes them for all
        criteria.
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
    """Return the settings and inputs of a run that starts now."""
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
    """Record all stages of a run as complete.

    Parameters
    ----------
    store : ProjectStore
    name : str
    choice : StageChoice
    settings : RunSettings
        From the start of the run. Settings that the user has changed since must
        not be recorded.
    """
    _record(store, name, settings, stage_run_ids(store, name, choice))


def stage_run_ids(store: ProjectStore, name: str, choice: StageChoice) -> dict[tuple[str | None, str], str | None]:
    """Return the `run_id` in the stored manifest of each stage of a run.

    Returns
    -------
    dict
        The keys are (criterion id, stage), with None as the id for exporting
        and massing. The value is None if there is no manifest.
    """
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
    """Record the stages that a stopped run has completed.

    A stage writes its manifest last. It is therefore complete if the `run_id`
    in its manifest has changed since the start of the run.

    Parameters
    ----------
    store : ProjectStore
    name : str
    choice : StageChoice
    settings : RunSettings
    run_ids_before : dict
        From `stage_run_ids` at the start of the run.
    """
    finished = {stage: run_id for stage, run_id in stage_run_ids(store, name, choice).items()
                if run_id is not None and run_id != run_ids_before.get(stage)}
    _record(store, name, settings, finished)


def _record(store: ProjectStore, name: str, settings: RunSettings, run_ids: dict[tuple[str | None, str], str]) -> None:
    """Write the records of some stages.

    `run_ids` has the form that `stage_run_ids` returns.
    """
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
    """Return what a project still needs before a run.

    Returns
    -------
    list of str
        These items can occur:

        - "max_volume" if there is no maximum volume. The context and the
          terrain are optional.
        - "criteria" if all criteria are bypassed.
        - "test_surfaces:<id>" for a criterion without test surfaces.
        - "weather" if a criterion needs the weather file and there is none. Sun
          hours can use a typed location in its place.
        - `typical_building.MISSING_ROLE` if a criterion uses the typical
          building and the project has none.
    """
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
