"""Collect the results of a run for the app, and calculate the path of the sun.

The figures come from the files diagnostic.json, plates.json and manifest.json
that the stages write. The weights of the sky patches and the share of a view
that is kept come from arrays of numbers. The path of the sun needs no run. It
follows from the settings and the location of the site. The location can come
from the weather file.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import TypeVar

import numpy as np
from pydantic import BaseModel

from ..settings.pydantic_schemas import ExportingManifest, MassingManifest, PreprocessingManifest, ThresholdingManifest, UserConfig
from ..settings.site_location import ladybug_location, site_of
from ..settings.stage_settings import stage_folder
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
# If the analysis period has more hours per day than this, the sun is marked
# every 3 hours, otherwise every 2.
LONG_DAY_HOURS = 8
DAY_PATH_STEP_MINUTES = 10
STEPS_PER_HOUR_OF_PERIOD_PATH = 12
# How long after sunrise and before sunset `_sun_path_of_day` looks for a time
# with the sun above the horizon.
HORIZON_SEARCH_MINUTES = 5
# Decimals of the coordinates of view targets, in metres. More would only make
# the reply longer.
TARGET_CORNER_DECIMALS = 3
SUN_PATH_MODE = "time-based"


def build_run_summary(store: ProjectStore, name: str) -> RunSummary:
    """Return the figures of all stages.

    Distant features and view targets have the names that they have now in the
    app, and not those at the time of the run. Renaming one therefore needs no
    new run.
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
    """Return the content of a JSON file, or None if it cannot be read."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _criterion_results(store: ProjectStore, name: str, criterion: CriterionEntry) -> tuple[CriterionCarvingSummary, float | None]:
    """Return the results of a criterion and the voxel size of its grid.

    The voxel size is in metres. It is None if preprocessing has no result.
    """
    run_folder = store.open(name) / RUN_FOLDER
    diagnostic = _read_json(criterion_run_folder(run_folder, criterion.id, "thresholding") / DIAGNOSTIC_PATH)
    preprocessing = read_stage_manifest(run_folder, "preprocessing", PreprocessingManifest, criterion.id)
    carving = None if diagnostic is None else _carving_summary(
        diagnostic, _performance_measure_missing(store, name, criterion.id, None if preprocessing is None else preprocessing[0]))
    voxel_size = None if preprocessing is None else preprocessing[0].voxel_size
    # Files of older versions have only `voxels_occupied`. It is the same
    # number.
    voxels_at_start = None if diagnostic is None else diagnostic.get("voxels_at_start", diagnostic["voxels_occupied"])
    volume_kept = None if carving is None or voxel_size is None else carving.voxels_kept * voxel_size ** 3
    volume_removed = (None if carving is None or voxel_size is None or voxels_at_start is None
                      else (voxels_at_start - carving.voxels_kept) * voxel_size ** 3)
    preprocessing_diagnostic = _read_json(criterion_run_folder(run_folder, criterion.id, "preprocessing") / DIAGNOSTIC_PATH)
    return CriterionCarvingSummary(
        id=criterion.id, name=criterion.name, colour=criterion.colour, mode=str(criterion.settings.get("mode")),
        carving=carving, voxels_at_start=voxels_at_start, volume_kept_m3=volume_kept, volume_removed_m3=volume_removed,
        view_cells=_view_cells_summary(preprocessing_diagnostic), view_targets=_view_targets_summary(preprocessing_diagnostic)), voxel_size


def _with_region_names_now(result: tuple[CriterionCarvingSummary, float | None],
                           project_json: ProjectJson) -> tuple[CriterionCarvingSummary, float | None]:
    """Give distant features and view targets of a result their present names.

    The result is changed in place and returned.
    """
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
    """Return the present names of the features or targets of a run.

    Parameters
    ----------
    run_names : list of str
        Names at the time of the run.
    record : StageRecord or None
        Record of the preprocessing. It tells which feature or surface set each
        name stands for.
    project_json : ProjectJson

    Returns
    -------
    list of str
        The name in the run stays if the feature or the surface set has been
        deleted, or if the record does not name it.
    """
    target_files = _target_files_of_record(record)
    if target_files is not None:
        stored = project_json.input_files.get(TEST_SURFACES_ROLE, {})
        return [shown_name(target_files[position], project_json.surface_sets.get(target_files[position]))
                if position < len(target_files) and target_files[position] in stored else name
                for position, name in enumerate(run_names)]
    return region_names_now(run_names, record.view_feature_ids if record is not None else None, project_json.view_features)


def _target_files_of_record(record: StageRecord | None) -> list[str] | None:
    """Return the file names of the surface sets that were the targets of a run.

    They are in the order of the run. None if there is no record or the
    criterion did not look at targets.
    """
    targets = record.config.get("view_targets") if record is not None else None
    if not isinstance(targets, list) or not targets:
        return None
    return [Path(str(target.get("path", ""))).name if isinstance(target, dict) else "" for target in targets]


def _chain_summary(results: list[tuple[CriterionCarvingSummary, float | None]]) -> ChainSummary | None:
    """Return the volumes that the criteria leave one after the other.

    Parameters
    ----------
    results : list of tuple
        From `_criterion_results`, in the order of carving.

    Returns
    -------
    ChainSummary or None
        None if a criterion has no volume, or if all criteria are bypassed.

    Notes
    -----
    All criteria use the same voxel grid. The maximum volume can therefore be
    taken from the result of the first one, even if that criterion was not the
    first in its run. Results of older versions do not hold the maximum volume.
    The volume that the first criterion received is then used. It is too small
    if another criterion came before it in the run.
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
    """Return whether a criterion lacks a required performance measure.

    As in `lacks_performance_measure`. False if the settings are not valid.
    """
    config = criterion_config(store, name, criterion_id)
    return config is not None and lacks_performance_measure(config, None if preprocessing is None else preprocessing.performance_measure_path)


def _carving_summary(diagnostic: dict, performance_measure_missing: bool) -> CarvingSummary:
    """Return the results of thresholding from its diagnostic.json."""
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
    """Return the figures on the view cells of a criterion.

    None if the criterion did not look at distant features.
    """
    if diagnostic is None or _looked_at_targets(diagnostic):
        return None
    return _diagnostic_block(diagnostic, "view", ViewCellsSummary)


def _view_targets_summary(diagnostic: dict | None) -> ViewTargetsSummary | None:
    """Return the figures on the view targets of a criterion.

    None if the criterion did not look at targets.
    """
    if diagnostic is None or not _looked_at_targets(diagnostic):
        return None
    return _diagnostic_block(diagnostic, "view", ViewTargetsSummary)


def _looked_at_targets(diagnostic: dict) -> bool:
    """Return whether a diagnostic.json of preprocessing has view targets."""
    block = diagnostic.get("view") if isinstance(diagnostic, dict) else None
    return isinstance(block, dict) and "targets" in block


def _diagnostic_block(diagnostic: dict, key: str, model: type[Block]) -> Block | None:
    """Return a part of a diagnostic.json as a model.

    Parameters
    ----------
    diagnostic : dict
    key : str
    model : type of BaseModel

    Returns
    -------
    BaseModel or None
        None if the part is missing or has another form, as in files of older
        versions.
    """
    block = diagnostic.get(key) if isinstance(diagnostic, dict) else None
    if not isinstance(block, dict):
        return None
    try:
        return model.model_validate(block)
    except ValueError:
        return None


def _envelope_summary(run_folder: Path, voxel_size: float | None) -> EnvelopeSummary | None:
    """Return the file name and the volume of the envelope.

    The volume is None without a voxel size, because the files of exporting hold
    only the number of voxels.
    """
    manifest = read_stage_manifest(run_folder, "exporting", ExportingManifest)
    if manifest is None:
        return None
    diagnostic = _read_json(stage_folder(run_folder, "exporting") / DIAGNOSTIC_PATH)
    volume = None if diagnostic is None or voxel_size is None else diagnostic["voxels_retained"] * voxel_size ** 3
    return EnvelopeSummary(mesh_file=Path(manifest[0].mesh_path).name, envelope_volume_m3=volume)


def _massing_summary(run_folder: Path) -> MassingSummary | None:
    """Return the floor areas of the massing and the name of its file."""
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
    """Return the weights of the 145 sky patches in the run of a criterion.

    Parameters
    ----------
    store : ProjectStore
    name : str
    criterion_id : str or None
        None means the last criterion that is not bypassed.

    Returns
    -------
    SkyDome or None
        None for sun hours, tilted plane and Views. These modes have no weights
        for the patches.

    Raises
    ------
    ProjectError
        If there is no such criterion or its preprocessing has no result (status
        404).
    """
    criterion_id = chosen_criterion_id(store, name, criterion_id)
    preprocessing = read_stage_manifest(store.open(name) / RUN_FOLDER, "preprocessing", PreprocessingManifest, criterion_id)
    if preprocessing is None:
        raise ProjectError(NO_SCORES_MESSAGE, status_code=404)
    if preprocessing[0].patch_weights_path is None or preprocessing[0].mode == "view":
        return None
    manifest, manifest_folder = preprocessing
    import torch
    from ..sun_and_sky.sky_patches import fetch_tregenza_patch_directions, tregenza_solid_angles
    patch_weights = np.load(resolve_stored_path(manifest_folder, manifest.patch_weights_path))
    return SkyDome(
        directions=fetch_tregenza_patch_directions(torch.device("cpu")).numpy().tolist(),
        solid_angles=tregenza_solid_angles().tolist(),
        weights=patch_weights.ravel().tolist(),
    )


def build_view_squares(store: ProjectStore, name: str, criterion_id: str | None = None) -> ViewSquaresResult | None:
    """Return the view kept of each square of the distant features.

    In the app, the user paints a distant feature on a grid of squares of 2 by 2
    degrees. The engine divides the feature into view cells. The view kept of a
    square is the open weight of its cells after this criterion carves, divided
    by that on an empty site (see `_view_cells_open_path`). It is None if no
    test point sees the square on the empty site.

    Parameters
    ----------
    store : ProjectStore
    name : str
    criterion_id : str or None
        None means the last criterion that is not bypassed.

    Returns
    -------
    ViewSquaresResult or None
        None if the criterion did not look at distant features, or for a run of
        an older version.

    Raises
    ------
    ProjectError
        If there is no such criterion or its thresholding has no result (status
        404).
    """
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
    """Return the path of the file with the open weights of a Views criterion.

    A sight line runs from a test point to a view cell or to a sample on a view
    target. The open weight of a cell or sample is the total weight of the sight
    lines that reach it. The file holds two values for each: on an empty site,
    and with the voxels that this criterion keeps. An empty site has nothing of
    the maximum volume on it. Its surroundings can still block sight lines.

    Returns
    -------
    Path or None
        None if thresholding wrote no such file or the file is gone.

    Raises
    ------
    ProjectError
        If thresholding has no result (status 404).
    """
    thresholding = read_stage_manifest(run_folder, "thresholding", ThresholdingManifest, criterion_id)
    if thresholding is None:
        raise ProjectError(NO_SCORES_MESSAGE, status_code=404)
    manifest, manifest_folder = thresholding
    path = None if manifest.view_cells_open_path is None else resolve_stored_path(manifest_folder, manifest.view_cells_open_path)
    return path if path is not None and path.is_file() else None


def _kind_of_open_file(stored) -> str:
    """Return whether open weights are of view cells or of view targets.

    The result is "cells" or "targets". Files of older versions do not say it.
    They are all of view cells.
    """
    return str(stored["kind"]) if "kind" in stored.files else "cells"


def build_view_targets(store: ProjectStore, name: str, criterion_id: str | None = None) -> ViewTargetsResult | None:
    """Return the view kept of each sample on the view targets.

    Parameters
    ----------
    store : ProjectStore
    name : str
    criterion_id : str or None
        None means the last criterion that is not bypassed.

    Returns
    -------
    ViewTargetsResult or None
        None if the criterion did not look at targets.

    Raises
    ------
    ProjectError
        If there is no such criterion or its thresholding has no result (status
        404).

    Notes
    -----
    The view kept of a sample is its open weight after this criterion carves,
    divided by that on an empty site (see `_view_cells_open_path`). Rounding
    can make it slightly larger than 1, so it is limited to 1. It is None if no
    test point sees the sample on the empty site.
    """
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
    """Return the test surfaces that the run of a criterion has left out.

    Parameters
    ----------
    store : ProjectStore
    name : str
    criterion_id : str or None
        None means the last criterion that is not bypassed.

    Returns
    -------
    SkippedSurfaces or None
        None if no surface was left out.

    Raises
    ------
    ProjectError
        If there is no such criterion or its preprocessing has no result (status
        404).
    """
    criterion_id = chosen_criterion_id(store, name, criterion_id)
    preprocessing = read_stage_manifest(store.open(name) / RUN_FOLDER, "preprocessing", PreprocessingManifest, criterion_id)
    if preprocessing is None:
        raise ProjectError(NO_SCORES_MESSAGE, status_code=404)
    manifest, manifest_folder = preprocessing
    if manifest.skipped_surfaces_path is None:
        return None
    return SkippedSurfaces.model_validate_json(resolve_stored_path(manifest_folder, manifest.skipped_surfaces_path).read_text(encoding="utf-8"))


def sun_marker_hours(start_hour: int, end_hour: int) -> list[int]:
    """Return the full hours at which the sun is marked.

    They start at the first hour and are 2 hours apart, or 3 if the period has
    more than `LONG_DAY_HOURS` hours per day. The last hour can be without a
    marker: 9 and 16 give 9, 11, 13 and 15. If the last hour is before the
    first, the period runs over midnight. 20 and 4 give 20, 22, 0, 2 and 4.
    """
    hours_in_period = (end_hour - start_hour) % HOURS_PER_DAY
    step = 3 if hours_in_period > LONG_DAY_HOURS else 2
    return [(start_hour + hours_after_start) % HOURS_PER_DAY for hours_after_start in range(0, hours_in_period + 1, step)]


def sun_path_for_config(config: UserConfig) -> SunPath:
    """Return the sun path on the first and last day of the analysis period.

    The path during the analysis period has the hours of the engine
    (`sample_period`), in the time basis of the settings. The markers have the
    hours of `sun_marker_hours` on both days. If the period runs over midnight,
    some of them are outside the period. The result is empty if the mode is not
    sun hours, or if the period or the location is missing.
    """
    period = (config.start_month, config.start_day, config.start_hour, config.end_month, config.end_day, config.end_hour)
    if config.mode != SUN_PATH_MODE or None in period:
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
    """Return the times of the analysis period, every 5 minutes."""
    from ..sun_and_sky.sun import sample_period
    from ..settings.stage_settings import PreprocessingSettings
    date_times, _ = sample_period(PreprocessingSettings.from_config(config), STEPS_PER_HOUR_OF_PERIOD_PATH)
    return date_times


def _sun_path_of_day(config: UserConfig, month: int, day: int, period_date_times: list) -> SunPathDay:
    """Return the path of the sun on one day of the analysis period.

    Parameters
    ----------
    config : UserConfig
    month, day : int
    period_date_times : list of ladybug DateTime
        From `_analysis_period_date_times`.
    """
    sunrise_and_sunset_minutes = _sunrise_and_sunset_minutes_of_year(config, month, day)
    if sunrise_and_sunset_minutes is None:
        # The path then covers the whole calendar day and has no points on the
        # horizon. It is empty in polar night. For a site such as Samoa, where
        # Ladybug finds no sunrise, this day contains the whole path.
        first_minute = _date_times(month, day, 0)[0].moy
        day_path = _sun_vectors(config, _date_times_of_minutes(range(first_minute, first_minute + MINUTES_PER_DAY, DAY_PATH_STEP_MINUTES)),
                                min_altitude=0.0)
    else:
        sunrise_minute, sunset_minute = sunrise_and_sunset_minutes
        day_path = _sun_vectors(
            config, _date_times_of_minutes(range(sunrise_minute, sunset_minute + 1, DAY_PATH_STEP_MINUTES)), min_altitude=0.0)
        # Ladybug rounds sunrise and sunset to full minutes. The sun can still
        # be slightly below the horizon then, and `get_sun_vectors` leaves out
        # such a time. The nearest minute with the sun above the horizon is used
        # in its place.
        after_sunrise = _sun_vectors(
            config, _date_times_of_minutes(range(sunrise_minute, min(sunrise_minute + HORIZON_SEARCH_MINUTES, sunset_minute) + 1)),
            min_altitude=0.0)
        before_sunset = _sun_vectors(
            config, _date_times_of_minutes(range(max(sunset_minute - HORIZON_SEARCH_MINUTES, sunrise_minute), sunset_minute + 1)),
            min_altitude=0.0)
        if after_sunrise and before_sunset:
            day_path = [_laid_on_horizon(after_sunrise[0]), *day_path, _laid_on_horizon(before_sunset[-1])]

    period_date_times_of_day = [date_time for date_time in period_date_times if (date_time.month, date_time.day) == (month, day)]
    # The path of the whole day does not depend on the time basis. The analysis
    # hours do.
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
    """Return sunrise and sunset in minutes since the start of the year.

    The sunrise can lie on the day before, or the sunset on the day after. This
    happens in high latitudes, or if the time zone does not fit the place.

    Returns
    -------
    (int, int) or None
        None if the sun does not rise or set on this day, or if Ladybug cannot
        calculate the times.
    """
    from ladybug.sunpath import Sunpath
    location = ladybug_location(site_of(config), config.epw_path)
    try:
        sunrise_and_sunset = Sunpath.from_location(location).calculate_sunrise_sunset(month, day)
    except ValueError:
        # Where the clock belongs to the other side of the date line, Ladybug
        # finds an hour above 23 or below 0 and raises an error. An example is
        # Samoa at 172 degrees west, with the time zone +13.
        return None
    sunrise, sunset = sunrise_and_sunset["sunrise"], sunrise_and_sunset["sunset"]
    if sunrise is None or sunset is None:
        return None
    return sunrise.moy, sunset.moy


def _date_times(month: int, day: int, minute_of_day: int):
    """Return a list with one Ladybug DateTime for a minute of a day."""
    from ladybug.dt import DateTime
    return [DateTime(month, day, minute_of_day // 60, minute_of_day % 60)]


def _date_times_of_minutes(minutes_of_year):
    """Return the Ladybug DateTimes for some minutes of the year.

    Minutes after the end of the year count from its start.
    """
    from ladybug.dt import DateTime
    return [DateTime.from_moy(minute % MINUTES_PER_YEAR) for minute in minutes_of_year]


def _sun_vectors(config: UserConfig, date_times, min_altitude: float, time_basis: str = "standard") -> list[list[float]]:
    """Return the unit vectors to the sun, as `get_sun_vectors` on the CPU.

    Times with the sun at or below `min_altitude`, in degrees, are left out. The
    result is empty for no times.
    """
    if not date_times:
        return []
    import torch
    from ..sun_and_sky.sun import get_sun_vectors
    vectors = get_sun_vectors(config.epw_path, date_times, min_altitude, torch.device("cpu"), config.north_deg,
                              time_basis, site=site_of(config))
    return vectors.tolist()


def _laid_on_horizon(sun_vector: list[float]) -> list[float]:
    """Return the horizontal unit vector in the compass direction of the sun."""
    x, y, _ = sun_vector
    horizontal_length = (x * x + y * y) ** 0.5
    return [x / horizontal_length, y / horizontal_length, 0.0]
