"""Pack the scores of the voxels for the 3D view.

The app draws each voxel as a point with the colour of its score. There can be
millions of them, so they are sent as binary arrays. `build_score_points` and
`build_carved_by_criterion` describe the two formats.
"""
from __future__ import annotations

import json
import math
import os
import struct
from pathlib import Path
from typing import TypeVar

import numpy as np
from pydantic import BaseModel

from ..settings.mode_registry import MODES
from ..settings.pydantic_schemas import PreprocessingManifest, ThresholdingManifest
from ..settings.stage_settings import stage_folder
from .api_models import CriterionEntry
from .criteria import active_criteria, criterion_run_folder, find_criterion
from .project_names import ProjectError
from .projects import RUN_FOLDER, ProjectStore

# Largest number of voxels that are sent for the drawing.
SCORE_POINTS_CAP = 1_000_000
MANIFEST_FILE_NAME = "manifest.json"
# A browser can read an array of 4-byte numbers in place only if it starts at a
# multiple of 4 bytes. The header is filled up for this. The compared scores in
# `build_score_points` can start at any byte, so the app copies them first.
HEADER_ALIGNMENT_BYTES = 4

NO_SCORES_MESSAGE = "This project has no scores yet: run the analysis first."

StageManifest = TypeVar("StageManifest", bound=BaseModel)


UNREADABLE_RESULTS_MESSAGE = "The results of this run cannot be read: run the analysis again."


def chosen_criterion_id(store: ProjectStore, name: str, criterion_id: str | None) -> str:
    """Return the id of the criterion whose results are wanted.

    Parameters
    ----------
    store : ProjectStore
    name : str
    criterion_id : str or None
        None means the last criterion that is not bypassed.

    Raises
    ------
    ProjectError
        If there is no such criterion, or if all are bypassed (status 404).
    """
    if criterion_id is not None:
        return find_criterion(store.read_project_json(name), criterion_id).id
    active = active_criteria(store.criteria(name))
    if not active:
        raise ProjectError(NO_SCORES_MESSAGE, status_code=404)
    return active[-1].id


def read_stage_manifest(run_folder: Path, stage: str, manifest_class: type[StageManifest],
                        criterion_id: str | None = None) -> tuple[StageManifest, Path] | None:
    """Return the manifest of a stage and the folder in which it lies.

    Parameters
    ----------
    run_folder : Path
    stage : str
    manifest_class : type of BaseModel
    criterion_id : str or None
        Needed for preprocessing and thresholding. None for exporting and
        massing.

    Returns
    -------
    (BaseModel, Path) or None
        None if there is no manifest or it cannot be read.
    """
    stage_folder_path = (stage_folder(run_folder, stage) if criterion_id is None
                         else criterion_run_folder(run_folder, criterion_id, stage))
    try:
        manifest = manifest_class.model_validate_json((stage_folder_path / MANIFEST_FILE_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return manifest, stage_folder_path


def resolve_stored_path(manifest_folder: Path, stored_path: str) -> Path:
    """Return the path of a file that a manifest names.

    The path in the manifest can be relative to the folder of the manifest or
    absolute.
    """
    path = Path(stored_path)
    return path if path.is_absolute() else Path(os.path.normpath(manifest_folder / path))


def build_score_points(store: ProjectStore, name: str, criterion_id: str | None = None, cap: int = SCORE_POINTS_CAP) -> bytes:
    """Return the scores of the voxels that a criterion has received.

    The first criterion receives the maximum volume. Each later one receives the
    voxels that the criterion before it in the run has kept. If the criterion
    before was carved again since, its newer result is used.

    All voxels of the maximum volume are returned in two cases: the criterion
    before has no result any more, or the thresholding of this criterion has not
    run since its preprocessing.

    Parameters
    ----------
    store : ProjectStore
    name : str
    criterion_id : str or None
        None means the last criterion that is not bypassed.
    cap : int
        Largest number of voxels in the result. If there are more, only every
        second one is sent, or every third and so on.

    Returns
    -------
    bytes
        All numbers are little-endian. In this order:

        1. uint32: length of the header in bytes.
        2. The header as JSON in UTF-8, filled up with spaces to a multiple of 4
           bytes.
        3. uint32: index in the grid of each voxel that is sent, in ascending
           order. The voxels are numbered in C order: z changes fastest, x
           slowest.
        4. float32: score of each of these voxels.
        5. uint8: 1 for a voxel that was kept and 0 for one that was removed.
           Only if `has_mask` is true.
        6. float32: value of each voxel that was compared with the cutoff. Only
           if `has_compared_scores` is true.

    Raises
    ------
    ProjectError
        With status 404 if there is no such criterion, if all are bypassed, if
        preprocessing has no result or if an array is missing. With 500 if an
        array or the manifest of the criterion before is damaged. A damaged
        manifest of this criterion counts as no result.

    Notes
    -----
    The header has these entries:

    - `origin`, `shape` and `voxel_size` of the grid.
    - `mode`, `scores_kind`, `weight_unit` and `score_unit`.
    - `score_min` and `score_max`: range of the scores. Voxels that were not
      sent count too. Scores that are not finite do not. None if no score is
      finite.
    - `compared_score_max`: highest finite value that was compared with the
      cutoff. With a higher cutoff, only the slope limit and values that are not
      finite still remove voxels. For the rule `view_from_height`, this is a
      height in metres. None without such values.
    - `occupied_count`: number of voxels before some are left out because of
      `cap`.
    - `point_count`: number of voxels in the result.
    - `thinning_step`: 1 if all were sent, 2 for every second one and so on.
    - `has_mask` and `has_compared_scores`: false if thresholding has not run
      since preprocessing.
    """
    run_folder = store.open(name) / RUN_FOLDER
    criterion_id = chosen_criterion_id(store, name, criterion_id)
    preprocessing = read_stage_manifest(run_folder, "preprocessing", PreprocessingManifest, criterion_id)
    if preprocessing is None:
        raise ProjectError(NO_SCORES_MESSAGE, status_code=404)
    preprocessing_manifest, preprocessing_folder = preprocessing
    voxel_grid = _load_array(resolve_stored_path(preprocessing_folder, preprocessing_manifest.voxel_grid_path))
    all_scores = _load_array(resolve_stored_path(preprocessing_folder, preprocessing_manifest.scores_path)).ravel()

    occupied = voxel_grid.ravel().astype(bool)
    kept_before = _kept_by_the_criterion_before(run_folder, criterion_id, preprocessing_manifest.run_id)
    if kept_before is not None:
        occupied &= kept_before
    occupied_indices = np.flatnonzero(occupied)
    occupied_count = len(occupied_indices)
    thinning_step = max(1, math.ceil(occupied_count / cap))
    point_indices = occupied_indices[::thinning_step]
    point_scores = all_scores[point_indices].astype("<f4")
    occupied_scores = all_scores[occupied_indices]
    # The engine only warns about scores that are NaN.
    finite_occupied_scores = occupied_scores[np.isfinite(occupied_scores)]

    kept_mask, compared_scores = _thresholding_arrays(run_folder, criterion_id, preprocessing_manifest.run_id)
    finite_occupied_compared = (None if compared_scores is None
                                else compared_scores[occupied_indices][np.isfinite(compared_scores[occupied_indices])])
    header = {
        "origin": list(preprocessing_manifest.origin),
        "shape": list(preprocessing_manifest.shape),
        "voxel_size": preprocessing_manifest.voxel_size,
        "mode": preprocessing_manifest.mode,
        "scores_kind": preprocessing_manifest.scores_kind,
        "weight_unit": MODES[preprocessing_manifest.mode].weight_unit,
        "score_unit": MODES[preprocessing_manifest.mode].score_unit,
        "score_min": float(finite_occupied_scores.min()) if len(finite_occupied_scores) else None,
        "score_max": float(finite_occupied_scores.max()) if len(finite_occupied_scores) else None,
        "compared_score_max": (float(finite_occupied_compared.max())
                               if finite_occupied_compared is not None and len(finite_occupied_compared) else None),
        "occupied_count": occupied_count,
        "point_count": len(point_indices),
        "thinning_step": thinning_step,
        "has_mask": kept_mask is not None,
        "has_compared_scores": compared_scores is not None,
    }
    # A browser cannot read NaN or Infinity in JSON.
    header_bytes = json.dumps(header, allow_nan=False).encode("utf-8")
    header_bytes += b" " * (-len(header_bytes) % HEADER_ALIGNMENT_BYTES)

    blob_parts = [struct.pack("<I", len(header_bytes)), header_bytes,
                  point_indices.astype("<u4").tobytes(), point_scores.tobytes()]
    if kept_mask is not None:
        blob_parts.append(kept_mask[point_indices].astype("u1").tobytes())
    if compared_scores is not None:
        blob_parts.append(compared_scores[point_indices].astype("<f4").tobytes())
    return b"".join(blob_parts)


def _thresholding_arrays(run_folder: Path, criterion_id: str,
                         preprocessing_run_id: str) -> tuple[np.ndarray | None, np.ndarray | None]:
    """Return the arrays that thresholding has written for a criterion.

    Parameters
    ----------
    run_folder : Path
    criterion_id : str
    preprocessing_run_id : str
        Run of preprocessing whose scores are shown.

    Returns
    -------
    array or None
        Whether each voxel was kept.
    array or None
        Value of each voxel that was compared with the cutoff. Both are None if
        thresholding has not run since preprocessing.
    """
    thresholding = read_stage_manifest(run_folder, "thresholding", ThresholdingManifest, criterion_id)
    if thresholding is None:
        return None, None
    thresholding_manifest, thresholding_folder = thresholding
    if thresholding_manifest.upstream_run_id != preprocessing_run_id:
        return None, None
    kept_mask = _load_array(resolve_stored_path(thresholding_folder, thresholding_manifest.mask_path)).ravel()
    compared_path = thresholding_manifest.scores_compared_with_cutoff_path
    compared_scores = _load_array(resolve_stored_path(thresholding_folder, compared_path)).ravel()
    return kept_mask, compared_scores


def _kept_by_the_criterion_before(run_folder: Path, criterion_id: str, preprocessing_run_id: str) -> np.ndarray | None:
    """Return which voxels the criterion before this one keeps.

    The order is that of the run, not the present one. If the criterion before
    was carved again since, its newer mask is used.

    Parameters
    ----------
    run_folder : Path
    criterion_id : str
    preprocessing_run_id : str
        Run of preprocessing whose scores are shown.

    Returns
    -------
    bool array or None
        None for the first criterion, or if thresholding has not run since
        preprocessing. Also None if the criterion before has no result any more.
        All voxels of the maximum volume are then shown.

    Raises
    ------
    ProjectError
        With status 404 if the array is missing, with 500 if a file is damaged.
    """
    thresholding = read_stage_manifest(run_folder, "thresholding", ThresholdingManifest, criterion_id)
    if thresholding is None:
        return None
    manifest, folder = thresholding
    if manifest.upstream_run_id != preprocessing_run_id or manifest.after_manifest is None:
        return None
    previous_path = resolve_stored_path(folder, manifest.after_manifest)
    try:
        previous = ThresholdingManifest.model_validate_json(previous_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        # The criterion before this one was deleted, or its thresholding was
        # stopped. The result of this one is out of date then.
        return None
    except (OSError, ValueError):
        raise ProjectError(UNREADABLE_RESULTS_MESSAGE, status_code=500) from None
    return _load_array(resolve_stored_path(previous_path.parent, previous.mask_path)).ravel().astype(bool)


def build_carved_by_criterion(store: ProjectStore, name: str) -> bytes:
    """Return which criterion removed each voxel of the grid.

    Returns
    -------
    bytes
        All numbers are little-endian. In this order:

        1. uint32: length of the header in bytes.
        2. The header as JSON in UTF-8, filled up with spaces to a multiple of 4
           bytes. Its entries are `origin`, `shape` and `voxel_size` of the
           grid, and `criterion_ids` in the order of carving.
        3. uint8 for each voxel of the grid, in C order: 1 if the first
           criterion removed it, 2 for the second and so on. 0 for a voxel that
           was kept or is outside the maximum volume.

    Raises
    ------
    ProjectError
        With status 404 if all criteria are bypassed, if one has no result or a
        damaged manifest, if an array is missing or if the results are of
        different grids. With 500 if an array is damaged.

    Notes
    -----
    The criteria are taken in the present order, without those that are
    bypassed. A criterion removed a voxel if the criterion before it kept the
    voxel and this one did not. The first criterion is compared with the maximum
    volume. Whether the results are up to date is not checked. If a criterion
    was bypassed after the run, the voxels that it removed count for the next
    one.
    """
    run_folder = store.open(name) / RUN_FOLDER
    active = active_criteria(store.criteria(name))
    preprocessing = (None if not active
                     else read_stage_manifest(run_folder, "preprocessing", PreprocessingManifest, active[0].id))
    if preprocessing is None:
        raise ProjectError(NO_SCORES_MESSAGE, status_code=404)
    preprocessing_manifest, preprocessing_folder = preprocessing
    kept_before = _load_array(resolve_stored_path(preprocessing_folder, preprocessing_manifest.voxel_grid_path)).astype(bool)
    carved_by = np.zeros(kept_before.shape, dtype="u1")
    for position, criterion in enumerate(active, start=1):
        kept = _kept_mask(run_folder, criterion)
        if kept.shape != kept_before.shape:
            raise ProjectError("The results of the criteria do not match. Run the analysis again.", status_code=404)
        carved_by[kept_before & ~kept] = position
        kept_before = kept
    header = {
        "origin": list(preprocessing_manifest.origin),
        "shape": list(preprocessing_manifest.shape),
        "voxel_size": preprocessing_manifest.voxel_size,
        "criterion_ids": [criterion.id for criterion in active],
    }
    header_bytes = json.dumps(header, allow_nan=False).encode("utf-8")
    header_bytes += b" " * (-len(header_bytes) % HEADER_ALIGNMENT_BYTES)
    return b"".join([struct.pack("<I", len(header_bytes)), header_bytes, carved_by.tobytes()])


def _kept_mask(run_folder: Path, criterion: CriterionEntry) -> np.ndarray:
    """Return which voxels a criterion has kept.

    Raises
    ------
    ProjectError
        With status 404 if thresholding has no result or the array is missing,
        with 500 if the file is damaged.
    """
    thresholding = read_stage_manifest(run_folder, "thresholding", ThresholdingManifest, criterion.id)
    if thresholding is None:
        raise ProjectError(f"The criterion '{criterion.name}' has no results yet: run the analysis first.", status_code=404)
    manifest, manifest_folder = thresholding
    return _load_array(resolve_stored_path(manifest_folder, manifest.mask_path)).astype(bool)


def _load_array(path: Path) -> np.ndarray:
    """Return an array that a stage has written.

    Raises
    ------
    ProjectError
        With status 404 if the file is missing, with 500 if it is damaged.
    """
    try:
        return np.load(path, allow_pickle=False)
    except FileNotFoundError:
        raise ProjectError(UNREADABLE_RESULTS_MESSAGE, status_code=404) from None
    except (OSError, ValueError):
        raise ProjectError(UNREADABLE_RESULTS_MESSAGE, status_code=500) from None
