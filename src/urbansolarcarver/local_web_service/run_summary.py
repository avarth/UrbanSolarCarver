"""What a run reports to the browser besides its meshes: the summary numbers, the sky dome and the sun path.

The numbers come from the diagnostics the stages wrote (the carving numbers of each criterion that is on from its own
folder, run/criteria/<id>/), the sky dome from the patch weights of a criterion's preprocessing, the view squares (or, for a Views
criterion looking at targets, the target patches) from the open weight per view cell (per target sample) a Views criterion's
carving wrote, and the sun path from the stored settings alone (it needs no run).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import TypeVar

import numpy as np
from pydantic import BaseModel

from ..mode_registry import canonical_mode_name
from ..pydantic_schemas import ExportingManifest, MassingManifest, PreprocessingManifest, ThresholdingManifest, UserConfig
from ..site_location import ladybug_location, site_of
from ..stage_settings import stage_folder
from .api_models import (
    CarvingSummary, ChainSummary, CriterionCarvingSummary, CriterionEntry, EnvelopeSummary, KeptVolumeSummary, MassingSummary, PerformanceSummary,
    ProjectJson, RunSummary, SkippedSurfaces, SkyDome, StageRecord,
    SunMarker, SunPath, SunPathDay, ViewCellsSummary, ViewKeptSummary, ViewSquaresOfFeature, ViewSquaresResult, ViewTargetPatches,
    ViewTargetsResult, ViewTargetsSummary,
)
from .picked_surfaces import shown_name
from .project_names import ProjectError
from .projects import RUN_FOLDER, ProjectStore
from .criteria import TEST_SURFACES_ROLE, active_criteria, criterion_run_folder
from .score_points import NO_SCORES_MESSAGE, chosen_criterion_id, read_stage_manifest, resolve_stored_path
from .stage_records import criterion_config, envelope_voxel_size, lacks_performance_measure
from .view_features import region_names_now, squares_of_cells

Block = TypeVar("Block", bound=BaseModel)

DIAGNOSTIC_PATH = Path("diagnostics") / "diagnostic.json"
PLATES_FILE_NAME = "plates.json"
HOURS_PER_DAY = 24
MINUTES_PER_DAY = 24 * 60
MINUTES_PER_YEAR = 365 * MINUTES_PER_DAY
LONG_DAY_HOURS = 8              # a daily period longer than this gets a marker every 3 hours instead of 2
DAY_PATH_STEP_MINUTES = 10
STEPS_PER_HOUR_OF_PERIOD_PATH = 12      # one point every 5 minutes
HORIZON_SEARCH_MINUTES = 5      # sunrise and sunset are rounded to a minute, which can leave the sun just below the horizon
TARGET_CORNER_DECIMALS = 3      # the corners of a target's patches are sent to the millimetre: enough to draw, a third of the text
SUN_PATH_MODE = "time-based"


def build_run_summary(store: ProjectStore, name: str) -> RunSummary:
    """The numbers of the criteria that are on and of the exporting and massing stages; each part is None when its stage has no output.

    ``criteria`` lists every criterion that is on, in chain order, with what its files give (a criterion without thresholding
    output has its numbers None); ``carving`` is the last one's. ``chain`` sums up the volumes of the criteria and is None until
    every criterion that is on has them. The envelope's volume needs the voxel size of the grid exporting meshed
    (stage_records.envelope_voxel_size); without it the envelope part has no volume, since the exporting diagnostic counts voxels only.
    The regions of a Views criterion's results are named by the current names of the view features its run wrote (the names of the
    run when its record has none, or a feature is gone), and the targets of one looking at targets by the current names of the
    surface sets its run wrote, so a rename shows at once and reruns nothing.
    """
    run_folder = store.open(name) / RUN_FOLDER
    project_json = store.read_project_json(name)
    results = [_with_region_names_now(_criterion_results(store, name, criterion), project_json)
               for criterion in active_criteria(project_json.criteria)]
    criteria = [summary for summary, _voxel_size in results]
    return RunSummary(carving=criteria[-1].carving if criteria else None,
                      envelope=_envelope_summary(run_folder, envelope_voxel_size(store, name)),
                      massing=_massing_summary(run_folder), criteria=criteria, chain=_chain_summary(results))


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _criterion_results(store: ProjectStore, name: str, criterion: CriterionEntry) -> tuple[CriterionCarvingSummary, float | None]:
    """The summary of one criterion from its folder, and the voxel size of its grid (None without its preprocessing manifest)."""
    run_folder = store.open(name) / RUN_FOLDER
    diagnostic = _read_json(criterion_run_folder(run_folder, criterion.id, "thresholding") / DIAGNOSTIC_PATH)
    preprocessing = read_stage_manifest(run_folder, "preprocessing", PreprocessingManifest, criterion.id)
    carving = None if diagnostic is None else _carving_summary(
        diagnostic, _performance_measure_missing(store, name, criterion.id, None if preprocessing is None else preprocessing[0]))
    voxel_size = None if preprocessing is None else preprocessing[0].voxel_size
    # A diagnostic written before voxels_at_start was added has only voxels_occupied, which is the same number.
    voxels_at_start = None if diagnostic is None else diagnostic.get("voxels_at_start", diagnostic["voxels_occupied"])
    volume_kept = None if carving is None or voxel_size is None else carving.voxels_kept * voxel_size ** 3
    volume_removed = (None if carving is None or voxel_size is None or voxels_at_start is None
                      else (voxels_at_start - carving.voxels_kept) * voxel_size ** 3)
    preprocessing_diagnostic = _read_json(criterion_run_folder(run_folder, criterion.id, "preprocessing") / DIAGNOSTIC_PATH)
    return CriterionCarvingSummary(
        id=criterion.id, name=criterion.name, colour=criterion.colour, mode=canonical_mode_name(criterion.settings.get("mode")),
        carving=carving, voxels_at_start=voxels_at_start, volume_kept_m3=volume_kept, volume_removed_m3=volume_removed,
        view_cells=_view_cells_summary(preprocessing_diagnostic), view_targets=_view_targets_summary(preprocessing_diagnostic)), voxel_size


def _with_region_names_now(result: tuple[CriterionCarvingSummary, float | None],
                           project_json: ProjectJson) -> tuple[CriterionCarvingSummary, float | None]:
    """*result* with the regions of its view blocks named as they are now (_region_names_now), from the criterion's preprocessing
    record: by the view features its run wrote, or the surface sets it wrote as targets."""
    summary, voxel_size = result
    record = project_json.criterion_records.get(summary.id, {}).get("preprocessing")
    view = summary.carving.view if summary.carving is not None else None
    if view is not None:
        names = _region_names_now([region.name for region in view.regions], record, project_json)
        for region, region_name in zip(view.regions, names):
            region.name = region_name
    if summary.view_cells is not None:
        summary.view_cells.regions = _region_names_now(summary.view_cells.regions, record, project_json)
    if summary.view_targets is not None:
        summary.view_targets.targets = _region_names_now(summary.view_targets.targets, record, project_json)
    return summary, voxel_size


def _region_names_now(run_names: list[str], record: StageRecord | None, project_json: ProjectJson) -> list[str]:
    """The names of a Views run's regions as the app shows them, from the preprocessing *record* of the run: for a run that looked at
    targets each by the current name of the surface set at its position among the run's targets (_target_files_of_record), for one
    that looked at features as region_names_now gives them; a region whose set or feature is gone, or of a run without a record, keeps
    its name in the run."""
    target_files = _target_files_of_record(record)
    if target_files is not None:
        stored = project_json.input_files.get(TEST_SURFACES_ROLE, {})
        return [shown_name(target_files[position], project_json.surface_sets.get(target_files[position]))
                if position < len(target_files) and target_files[position] in stored else name
                for position, name in enumerate(run_names)]
    return region_names_now(run_names, record.view_feature_ids if record is not None else None, project_json.view_features)


def _target_files_of_record(record: StageRecord | None) -> list[str] | None:
    """The surface sets a run looked at as targets, in order: the file names of the view_targets in the settings its preprocessing
    *record* keeps (config.yaml names each by its file in inputs/test_surfaces/). None without a record or targets."""
    targets = record.config.get("view_targets") if record is not None else None
    if not isinstance(targets, list) or not targets:
        return None
    return [Path(str(target.get("path", ""))).name if isinstance(target, dict) else "" for target in targets]


def _chain_summary(results: list[tuple[CriterionCarvingSummary, float | None]]) -> ChainSummary | None:
    """The volume each criterion kept and the share of the maximum volume the last one kept; None when a criterion lacks its volume.

    The maximum volume is the one the carvings report (CarvingSummary.voxels_max_volume): every criterion of a chain is carved on
    the same grid, so the first listed one's figure is the chain's, also when that criterion was not the first when it was carved
    (the one before it switched off since, or the list reordered). A carving of an earlier version reports none: the maximum
    volume is then what the first listed criterion started with, which is right only while it was carved first.
    """
    if not results or any(summary.volume_kept_m3 is None for summary, _voxel_size in results):
        return None
    volumes = [summary.volume_kept_m3 for summary, _voxel_size in results]
    first, first_voxel_size = results[0]
    reported = first.carving.voxels_max_volume
    max_volume = (first.voxels_at_start if reported is None else reported) * first_voxel_size ** 3
    return ChainSummary(volume_after_each_m3=volumes, share_of_max_volume_kept=volumes[-1] / max_volume if max_volume else None,
                        max_volume_m3=max_volume)


def _performance_measure_missing(store: ProjectStore, name: str, criterion_id: str, preprocessing: PreprocessingManifest | None) -> bool:
    """Whether the criterion's analysis (*preprocessing*, its manifest) lacks the performance measure its current settings keep
    (stage_records.lacks_performance_measure); false when the settings do not validate."""
    config = criterion_config(store, name, criterion_id)
    return config is not None and lacks_performance_measure(config, None if preprocessing is None else preprocessing.performance_measure_path)


def _carving_summary(diagnostic: dict, performance_measure_missing: bool) -> CarvingSummary:
    return CarvingSummary(
        threshold_value=diagnostic["threshold_value"],
        voxels_occupied=diagnostic["voxels_occupied"],
        voxels_max_volume=diagnostic.get("voxels_max_volume"),
        voxels_kept=diagnostic["voxels_kept"],
        voxels_removed=diagnostic["voxels_removed"],
        retention_pct=diagnostic["retention_pct"],
        carve_above_extra_voxels_removed=diagnostic["carve_above_extra_voxels_removed"],
        slope_limit_extra_voxels_removed=diagnostic["slope_limit_extra_voxels_removed"],
        kept_volume=None if not (kept := diagnostic.get("kept_volume")) else KeptVolumeSummary(
            volume_m3=kept["volume_m3"], score_mass_share=kept["score_mass_share"], decided_volume_m3=kept["decided_volume_m3"],
            decided_volume_kept_m3=kept["decided_volume_kept_m3"]),
        view=_diagnostic_block(diagnostic, "view", ViewKeptSummary),
        performance=_diagnostic_block(diagnostic, "performance", PerformanceSummary),
        performance_measure_missing=performance_measure_missing,
    )


def _view_cells_summary(diagnostic: dict | None) -> ViewCellsSummary | None:
    """How a view criterion's regions were cut into cells, from its preprocessing diagnostic; None without the block, and for a
    criterion that looked at targets (its block names targets)."""
    if diagnostic is None or _looked_at_targets(diagnostic):
        return None
    return _diagnostic_block(diagnostic, "view", ViewCellsSummary)


def _view_targets_summary(diagnostic: dict | None) -> ViewTargetsSummary | None:
    """The targets of a view criterion looking at targets and how they were sampled, from its preprocessing diagnostic; None without
    the block, and for a criterion that looked at features."""
    if diagnostic is None or not _looked_at_targets(diagnostic):
        return None
    return _diagnostic_block(diagnostic, "view", ViewTargetsSummary)


def _looked_at_targets(diagnostic: dict) -> bool:
    """Whether a preprocessing diagnostic's view block is of a criterion that looked at targets (it names them; one that looked at
    distant features names regions and cells)."""
    block = diagnostic.get("view") if isinstance(diagnostic, dict) else None
    return isinstance(block, dict) and "targets" in block


def _diagnostic_block(diagnostic: dict, key: str, model: type[Block]) -> Block | None:
    """The block *key* of a stage diagnostic as *model*; None when it is missing, partial or from an older run."""
    block = diagnostic.get(key) if isinstance(diagnostic, dict) else None
    if not isinstance(block, dict):
        return None
    try:
        return model.model_validate(block)
    except ValueError:      # pydantic's ValidationError is one
        return None


def _envelope_summary(run_folder: Path, voxel_size: float | None) -> EnvelopeSummary | None:
    """The envelope mesh exporting wrote, named by its manifest (a format chosen since does not rename it), and its volume."""
    manifest = read_stage_manifest(run_folder, "exporting", ExportingManifest)
    if manifest is None:
        return None
    diagnostic = _read_json(stage_folder(run_folder, "exporting") / DIAGNOSTIC_PATH)
    volume = None if diagnostic is None or voxel_size is None else diagnostic["voxels_retained"] * voxel_size ** 3
    return EnvelopeSummary(mesh_file=Path(manifest[0].mesh_path).name, envelope_volume_m3=volume)


def _massing_summary(run_folder: Path) -> MassingSummary | None:
    """The floor areas massing wrote and its mesh in the chosen format, named by its manifest (plates.obj for a manifest from
    before massing wrote that format)."""
    manifest = read_stage_manifest(run_folder, "massing", MassingManifest)
    massing_folder = stage_folder(run_folder, "massing")
    plates = _read_json(massing_folder / PLATES_FILE_NAME)
    diagnostic = _read_json(massing_folder / DIAGNOSTIC_PATH)
    if manifest is None or plates is None or diagnostic is None:
        return None
    return MassingSummary(
        export_mesh_file=Path(manifest[0].export_mesh_path).name,
        floor_area_m2_per_storey=plates["floor_area_m2_per_floor"],
        total_floor_area_m2=plates["total_floor_area_m2"],
        storeys_built=diagnostic["floors_built"],
    )


def build_sky_dome(store: ProjectStore, name: str, criterion_id: str | None = None) -> SkyDome | None:
    """The 145 Tregenza patches with the weights of a criterion's preprocessing; the last criterion that is on unless *criterion_id*
    names one. None for a run without patch weights (time-based and tilted plane runs have none) and for a view run, whose weights
    are per view cell, not per patch; ProjectError 404 for a criterion without preprocessing output, or an unknown one."""
    criterion_id = chosen_criterion_id(store, name, criterion_id)
    preprocessing = read_stage_manifest(store.open(name) / RUN_FOLDER, "preprocessing", PreprocessingManifest, criterion_id)
    if preprocessing is None:
        raise ProjectError(NO_SCORES_MESSAGE, status_code=404)
    if preprocessing[0].patch_weights_path is None or preprocessing[0].mode == "view":
        return None
    manifest, manifest_folder = preprocessing
    import torch
    from ..sky_patches import fetch_tregenza_patch_directions, tregenza_solid_angles
    patch_weights = np.load(resolve_stored_path(manifest_folder, manifest.patch_weights_path))
    return SkyDome(
        directions=fetch_tregenza_patch_directions(torch.device("cpu")).numpy().tolist(),
        solid_angles=tregenza_solid_angles().tolist(),
        weights=patch_weights.ravel().tolist(),
    )


def build_view_squares(store: ProjectStore, name: str, criterion_id: str | None = None) -> ViewSquaresResult | None:
    """Per region of a Views criterion's run, its squares and the share of each still seen (view_features.squares_of_cells); the last
    criterion that is on unless *criterion_id* names one. Each region is named as the run summary names it (region_names_now) and
    carries the id of the feature the run wrote it from. None for a run without the cells file (another mode, or an older
    preprocessing folder) and for a run that looked at targets (build_view_targets); ProjectError 404 for a criterion without
    thresholding output, or an unknown one."""
    criterion_id = chosen_criterion_id(store, name, criterion_id)
    run_folder = store.open(name) / RUN_FOLDER
    path = _view_cells_open_path(run_folder, criterion_id)
    if path is None:
        return None
    with np.load(path) as stored:
        if _kind_of_open_file(stored) != "cells":
            return None
        regions = squares_of_cells(stored["az_low_deg"], stored["az_high_deg"], stored["altitude_low_deg"], stored["altitude_high_deg"],
                                   stored["region_of_cell"], stored["open_empty"], stored["open_now"], float(stored["north_deg"]))
    cells = _view_cells_summary(_read_json(criterion_run_folder(run_folder, criterion_id, "preprocessing") / DIAGNOSTIC_PATH))
    run_names = [] if cells is None else list(cells.regions)
    count = max(len(regions), len(run_names))
    run_names += [f"Feature {position + 1}" for position in range(len(run_names), count)]
    regions += [{"squares": [], "still_seen": []} for _ in range(count - len(regions))]
    project_json = store.read_project_json(name)
    record = project_json.criterion_records.get(criterion_id, {}).get("preprocessing")
    feature_ids = None if record is None else record.view_feature_ids
    names = region_names_now(run_names, feature_ids, project_json.view_features)
    return ViewSquaresResult(features=[
        ViewSquaresOfFeature(feature_id=feature_ids[position] if feature_ids is not None and position < len(feature_ids) else None,
                             name=names[position], squares=[tuple(square) for square in region["squares"]], still_seen=region["still_seen"])
        for position, region in enumerate(regions)])


def _view_cells_open_path(run_folder: Path, criterion_id: str) -> Path | None:
    """The open weights file (view_cells_open.npz) a criterion's thresholding wrote, None when its manifest names none or the file is
    gone; ProjectError 404 without thresholding output."""
    thresholding = read_stage_manifest(run_folder, "thresholding", ThresholdingManifest, criterion_id)
    if thresholding is None:
        raise ProjectError(NO_SCORES_MESSAGE, status_code=404)
    manifest, manifest_folder = thresholding
    path = None if manifest.view_cells_open_path is None else resolve_stored_path(manifest_folder, manifest.view_cells_open_path)
    return path if path is not None and path.is_file() else None


def _kind_of_open_file(stored) -> str:
    """"cells" or "targets": what an open weights file holds (a file from before its kind was written holds cells)."""
    return str(stored["kind"]) if "kind" in stored.files else "cells"


def build_view_targets(store: ProjectStore, name: str, criterion_id: str | None = None) -> ViewTargetsResult | None:
    """Per target of a Views criterion's run that looked at targets, its samples' patches and the share of each still seen; the last
    criterion that is on unless *criterion_id* names one.

    A sample's share is its open weight through the final mask over its open weight on an empty site, clipped to 0 to 1 (rounding
    can put it a hair above 1), and None when the empty site's is not above 0: no test point sees it then. Each target carries the
    surface set its run wrote it from (_target_files_of_record) and is named as the run summary names it, by the set's name now.
    None for a run without the open weights file or one that looked at distant features (build_view_squares); ProjectError 404 for a
    criterion without thresholding output, or an unknown one."""
    criterion_id = chosen_criterion_id(store, name, criterion_id)
    run_folder = store.open(name) / RUN_FOLDER
    path = _view_cells_open_path(run_folder, criterion_id)
    if path is None:
        return None
    with np.load(path) as stored:
        if _kind_of_open_file(stored) != "targets":
            return None
        quads = np.round(np.asarray(stored["quads"], dtype=float), TARGET_CORNER_DECIMALS)
        target_of_sample = np.asarray(stored["target_of_sample"], dtype=np.int64)
        open_empty = np.asarray(stored["open_empty"], dtype=float)
        open_now = np.asarray(stored["open_now"], dtype=float)
    still_seen = [min(1.0, max(0.0, float(now / empty))) if empty > 0 else None for empty, now in zip(open_empty, open_now)]
    summary = _view_targets_summary(_read_json(criterion_run_folder(run_folder, criterion_id, "preprocessing") / DIAGNOSTIC_PATH))
    run_names = [] if summary is None else list(summary.targets)
    count = max(int(target_of_sample.max()) + 1 if target_of_sample.size else 0, len(run_names))
    run_names += [f"Target {position + 1}" for position in range(len(run_names), count)]
    project_json = store.read_project_json(name)
    record = project_json.criterion_records.get(criterion_id, {}).get("preprocessing")
    target_files = _target_files_of_record(record)
    names = _region_names_now(run_names, record, project_json)
    targets = []
    for position in range(count):
        samples = np.flatnonzero(target_of_sample == position)
        targets.append(ViewTargetPatches(
            file=target_files[position] if target_files is not None and position < len(target_files) else None,
            name=names[position], quads=quads[samples].tolist(), still_seen=[still_seen[sample] for sample in samples]))
    return ViewTargetsResult(targets=targets)


def build_skipped_surfaces(store: ProjectStore, name: str, criterion_id: str | None = None) -> SkippedSurfaces | None:
    """The test surfaces a criterion's preprocessing left out; the last criterion that is on unless *criterion_id* names one. None
    when it left none out; ProjectError 404 without preprocessing output, or an unknown criterion."""
    criterion_id = chosen_criterion_id(store, name, criterion_id)
    preprocessing = read_stage_manifest(store.open(name) / RUN_FOLDER, "preprocessing", PreprocessingManifest, criterion_id)
    if preprocessing is None:
        raise ProjectError(NO_SCORES_MESSAGE, status_code=404)
    manifest, manifest_folder = preprocessing
    if manifest.skipped_surfaces_path is None:
        return None
    return SkippedSurfaces.model_validate_json(resolve_stored_path(manifest_folder, manifest.skipped_surfaces_path).read_text(encoding="utf-8"))


def sun_marker_hours(start_hour: int, end_hour: int) -> list[int]:
    """The whole hours that get a sun disc: every 2 hours, every 3 hours when the daily period is longer than 8 hours.

    A period whose end hour is before its start hour runs over midnight, as in the engine
    (20 to 4 is 20, 22, 0, 2, 4).
    """
    hours_in_period = (end_hour - start_hour) % HOURS_PER_DAY
    step = 3 if hours_in_period > LONG_DAY_HOURS else 2
    return [(start_hour + hours_after_start) % HOURS_PER_DAY for hours_after_start in range(0, hours_in_period + 1, step)]


def sun_path_for_config(config: UserConfig) -> SunPath:
    """The sun path of the first and the last day of the stored analysis period (one day when they are the same).

    Empty unless the mode is time-based, the period is set and the location is known (typed, or the weather file's). The vectors
    point toward the sun in model coordinates (the stored ``north_deg`` applied). The analysis hours drawn
    are the engine's own: the times of its analysis period that fall on the day, in its ``time_basis``.
    """
    period = (config.start_month, config.start_day, config.start_hour, config.end_month, config.end_day, config.end_hour)
    if canonical_mode_name(config.mode) != SUN_PATH_MODE or None in period:
        return SunPath(days=[])
    has_weather_file = config.epw_path is not None and Path(config.epw_path).is_file()
    if site_of(config) is None and not has_weather_file:
        return SunPath(days=[])
    first_day = (config.start_month, config.start_day)
    last_day = (config.end_month, config.end_day)
    days = [first_day] if first_day == last_day else [first_day, last_day]
    period_date_times = _analysis_period_date_times(config)
    return SunPath(days=[_sun_path_of_day(config, month, day, period_date_times) for month, day in days])


def _analysis_period_date_times(config: UserConfig) -> list:
    """The times of the engine's analysis period every 5 minutes (it handles a period that runs over midnight)."""
    from ..sun import sample_period
    from ..stage_settings import PreprocessingSettings
    date_times, _ = sample_period(PreprocessingSettings.from_config(config), STEPS_PER_HOUR_OF_PERIOD_PATH)
    return date_times


def _sun_path_of_day(config: UserConfig, month: int, day: int, period_date_times: list) -> SunPathDay:
    sunrise_and_sunset_minutes = _sunrise_and_sunset_minutes_of_year(config, month, day)
    if sunrise_and_sunset_minutes is None:      # polar day or night, or no sunrise from Ladybug: the calendar day, with no ends on the horizon
        first_minute = _date_times(month, day, 0)[0].moy
        day_path = _sun_vectors(config, _date_times_of_minutes(range(first_minute, first_minute + MINUTES_PER_DAY, DAY_PATH_STEP_MINUTES)),
                                min_altitude=0.0)
    else:
        sunrise_minute, sunset_minute = sunrise_and_sunset_minutes
        day_path = _sun_vectors(
            config, _date_times_of_minutes(range(sunrise_minute, sunset_minute + 1, DAY_PATH_STEP_MINUTES)), min_altitude=0.0)
        # Ladybug rounds sunrise and sunset to a minute, so the sun can be a hair below the horizon at that minute
        # and get_sun_vectors drops it: the minutes after sunrise and before sunset are looked up too, and the
        # nearest one above the horizon is taken.
        after_sunrise = _sun_vectors(
            config, _date_times_of_minutes(range(sunrise_minute, min(sunrise_minute + HORIZON_SEARCH_MINUTES, sunset_minute) + 1)),
            min_altitude=0.0)
        before_sunset = _sun_vectors(
            config, _date_times_of_minutes(range(max(sunset_minute - HORIZON_SEARCH_MINUTES, sunrise_minute), sunset_minute + 1)),
            min_altitude=0.0)
        if after_sunrise and before_sunset:
            day_path = [_laid_on_horizon(after_sunrise[0]), *day_path, _laid_on_horizon(before_sunset[-1])]

    period_date_times_of_day = [date_time for date_time in period_date_times if (date_time.month, date_time.day) == (month, day)]
    # The analysis hours and their markers are read in the config's clock; the day's arc is the same in either.
    period_path = _sun_vectors(config, period_date_times_of_day, min_altitude=config.min_altitude,
                               time_basis=config.time_basis)
    markers = []
    for hour in sun_marker_hours(config.start_hour, config.end_hour):
        hour_vectors = _sun_vectors(config, _date_times(month, day, hour * 60), min_altitude=config.min_altitude,
                                    time_basis=config.time_basis)
        if hour_vectors:
            markers.append(SunMarker(hour=hour, vector=hour_vectors[0]))
    return SunPathDay(date=f"{month:02d}-{day:02d}", day_path=day_path, period_path=period_path, markers=markers)


def _sunrise_and_sunset_minutes_of_year(config: UserConfig, month: int, day: int) -> tuple[int, int] | None:
    """Ladybug's sunrise and sunset of the day as minutes of the year; None on a day the sun does not rise and set,
    or when Ladybug cannot give them.

    Sunset can fall after midnight, on the next calendar day, which the minute of the year keeps.
    """
    from ladybug.sunpath import Sunpath
    location = ladybug_location(site_of(config), config.epw_path)
    try:
        sunrise_and_sunset = Sunpath.from_location(location).calculate_sunrise_sunset(month, day)
    except ValueError:
        # A site whose clock is across the date line from its longitude (Samoa, 172 W on UTC+13): Ladybug works the sunrise out
        # as an hour past 23 and its DateTime refuses it. The caller then draws the calendar day, which holds the whole arc.
        return None
    sunrise, sunset = sunrise_and_sunset["sunrise"], sunrise_and_sunset["sunset"]
    if sunrise is None or sunset is None:
        return None
    return sunrise.moy, sunset.moy


def _date_times(month: int, day: int, minute_of_day: int):
    """A one-element list with the Ladybug DateTime at a minute of the day."""
    from ladybug.dt import DateTime
    return [DateTime(month, day, minute_of_day // 60, minute_of_day % 60)]


def _date_times_of_minutes(minutes_of_year):
    """Ladybug DateTimes for minutes of the year, wrapping past the end of the year."""
    from ladybug.dt import DateTime
    return [DateTime.from_moy(minute % MINUTES_PER_YEAR) for minute in minutes_of_year]


def _sun_vectors(config: UserConfig, date_times, min_altitude: float, time_basis: str = "standard") -> list[list[float]]:
    """The sun directions at the times when the sun is above ``min_altitude``, in time order.

    *date_times* are in the clock *time_basis* names: local standard time, daylight saving time or true solar time.

    A time with the sun below it is an ordinary outcome here, so the engine's issue about an empty
    result is collected in a throwaway run context instead of being raised as a warning.
    """
    if not date_times:
        return []
    import torch
    from ..run_context import RunContext, run_context
    from ..sun import get_sun_vectors
    with run_context(RunContext()):
        vectors = get_sun_vectors(config.epw_path, date_times, min_altitude, torch.device("cpu"), config.north_deg,
                                  time_basis, site=site_of(config))
    return vectors.tolist()


def _laid_on_horizon(sun_vector: list[float]) -> list[float]:
    """A sun direction with its height set to 0, as a unit vector."""
    x, y, _ = sun_vector
    horizontal_length = (x * x + y * y) ** 0.5
    return [x / horizontal_length, y / horizontal_length, 0.0]
