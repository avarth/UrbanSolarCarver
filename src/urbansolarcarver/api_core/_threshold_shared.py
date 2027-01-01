"""Load, mask and summarise the voxels of a thresholding run.

All modes use these functions. What only some modes need is in
`_threshold_performance.py` and `_threshold_view.py`. The Background of
thresholding.py explains the terms, such as criterion, cutoff and kept volume.

Contents
--------
- `load_scores` and `load_voxels` read the files of earlier runs.
- `apply_score_smoothing` reduces noise in the scores.
- `Masking` turns a cutoff into a mask.
- `carve_at_cutoff` carves at a number that the user gave.
- `run_summary` collects the figures for `diagnostic.json`.
- `Criterion` holds the inputs of a run, and `Carving` holds its result.

Conventions
-----------
Grids have the shape (X, Y, Z), and Z points up. Lengths are in metres and
angles in degrees. A cell is one of the equal cubes of the grid. In this file, a
voxel is a cell that the maximum volume occupies. In a mask, True means that the
voxel is kept.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

import numpy as np

from ..envelope.column_postprocessing import carve_above_scores, limit_column_slope
from ..compute_device import resolve_compute_device
from ..rays.context_geometry import context_occupancy
from ..errors import StageChainError
from ..geometry.io import load_optional_mesh
from ..settings.mode_registry import MODES
from ..settings.pydantic_schemas import ThresholdSpec
from ..run_context import report_issue, report_progress
from ..settings.stage_settings import (
    RunOptions, ThresholdingSettings, applied_smoothing_radius_m, requested_smoothing_radius_m,
)
from ._diagnostics import score_statistics, warn_score_anomalies
from ._stage_io import LoadedManifest, load_upstream
from ._util import load_occupancy

# Total number of progress units reported by the stage.
_PROGRESS_UNITS = 1000


def report_share(share: float) -> None:
    """Report which share of the stage is done, from 0 to 1."""
    report_progress(int(_PROGRESS_UNITS * share), _PROGRESS_UNITS)


@dataclass(frozen=True)
class Voxels:
    """Voxel masks for one criterion of a chain.

    All arrays are boolean and have the shape of the grid.

    Attributes
    ----------
    maximum : np.ndarray
        Voxels of the maximum volume.
    received : np.ndarray
        Voxels that the previous criterion kept. Same as `maximum` for the first
        criterion.
    protected : np.ndarray
        Received voxels inside the kept volume. They are never carved.
    decide : np.ndarray
        The other received voxels. Only these can be carved.
    has_kept_volume : bool
        Whether the user gave a kept volume that has triangles.
    """
    maximum: np.ndarray
    received: np.ndarray
    protected: np.ndarray
    decide: np.ndarray
    has_kept_volume: bool

    @property
    def nothing_left(self) -> bool:
        """Return whether the previous criterion carved every voxel."""
        return not self.received.any()

    @property
    def nothing_to_decide(self) -> bool:
        """Return whether there is no voxel that can be carved."""
        return not self.decide.any()


def load_voxels(pre: LoadedManifest, previous: LoadedManifest | None, settings: ThresholdingSettings,
                options: RunOptions) -> Voxels:
    """Load the voxels that one criterion works on.

    Reports an issue if no voxel can be carved.

    Parameters
    ----------
    pre : LoadedManifest
        Manifest of the preprocessing run of this criterion.
    previous : LoadedManifest or None
        Manifest of the thresholding of the previous criterion. None for the
        first criterion.
    settings : ThresholdingSettings
        Supplies the path of the kept volume.
    options : RunOptions
        Supplies the device that voxelizes the kept volume.

    Returns
    -------
    Voxels

    Raises
    ------
    StageChainError
        If a file of an earlier run is missing, if the previous criterion used
        another grid, or if there is a kept volume and the grid is not a cube.
    InputError
        If the file of the kept volume is missing or cannot be read.
    """
    maximum = received = load_occupancy(pre)
    if previous is not None:
        previous_pre = load_upstream(previous.resolve(previous.manifest.upstream_manifest), "preprocessing")
        _check_same_grid(pre, previous_pre, maximum)
        previous_mask_path = previous.resolve(previous.manifest.mask_path)
        if not previous_mask_path.is_file():
            raise StageChainError(
                f"Mask not found: {previous_mask_path} (named by the previous criterion's "
                f"manifest). Re-run thresholding of the previous criterion.")
        received = maximum & np.load(previous_mask_path, allow_pickle=False).astype(bool)
        if not received.any():
            report_issue(
                "nothing_left_to_carve",
                "thresholding: the previous criterion kept no voxel, so this criterion has nothing to "
                "decide; the mask is empty",
            )
    grid = pre.manifest
    kept_cells = _cells_of_kept_volume(settings.kept_volume_path, grid.origin, grid.voxel_size, tuple(grid.shape), options.device)
    protected = np.zeros(received.shape, dtype=bool) if kept_cells is None else received & kept_cells
    voxels = Voxels(maximum, received, protected, received & ~protected, has_kept_volume=kept_cells is not None)
    if voxels.nothing_to_decide and not voxels.nothing_left:
        report_issue(
            "nothing_left_to_decide",
            "thresholding: the kept volume holds every occupied voxel, so there is nothing left to decide; "
            "the mask is the whole maximum volume",
        )
    return voxels


def _check_same_grid(pre: LoadedManifest, previous_pre: LoadedManifest, occ: np.ndarray) -> None:
    """Check that two preprocessing runs share the same voxel grid.

    Parameters
    ----------
    pre, previous_pre : LoadedManifest
        Preprocessing runs of this criterion and of the previous one.
    occ : np.ndarray
        Occupancy grid of `pre`.

    Raises
    ------
    StageChainError
        If the voxel size, origin, shape or occupancy differ.
    """
    a, b = pre.manifest, previous_pre.manifest
    if a.voxel_size != b.voxel_size:
        reason = f"voxel size {b.voxel_size:g} m, this run has {a.voxel_size:g} m"
    elif not np.allclose(a.origin, b.origin, rtol=0.0, atol=1e-9):
        reason = f"grid origin {tuple(b.origin)}, this run has {tuple(a.origin)}"
    elif tuple(a.shape) != tuple(b.shape):
        reason = f"grid shape {tuple(b.shape)}, this run has {tuple(a.shape)}"
    elif not np.array_equal(occ, load_occupancy(previous_pre)):
        reason = "another maximum volume (its occupied voxels differ from this run's)"
    else:
        return
    raise StageChainError(
        f"The previous criterion was built on a different grid: {reason}. Every criterion of a "
        f"chain must share the max volume, context, terrain, voxel size and margin.")


def _cells_of_kept_volume(path, origin, voxel_size: float, grid_shape, device_name: str):
    """Return the grid cells inside the kept volume.

    Reports an issue if the mesh is not closed.

    Parameters
    ----------
    path : str or None
        Mesh file of the kept volume.
    origin : sequence of float
        Corner of the grid with the smallest x, y and z, in the coordinates of
        the mesh file.
    voxel_size : float
        Voxel size in metres.
    grid_shape : tuple of int
        Shape of the grid. The three sizes must be equal, because the voxelizer
        takes one number for all axes.
    device_name : str
        Device that voxelizes the mesh.

    Returns
    -------
    np.ndarray or None
        Boolean grid, True where the centre of a cell is inside the mesh. None
        if there is no path or the file is empty.

    Raises
    ------
    StageChainError
        If the grid is not cubic.
    """
    if path is None:
        return None
    mesh = load_optional_mesh(path, "kept_volume")
    if mesh is None:
        return None
    if not mesh.is_watertight:
        report_issue(
            "kept_volume_not_closed",
            "thresholding: the kept volume mesh is not closed (watertight), so the voxels kept where an open body "
            "meets the grid may be too few or too many",
        )
    resolution = int(grid_shape[0])
    if tuple(grid_shape) != (resolution,) * 3:
        raise StageChainError(f"thresholding: a kept volume needs a cubic grid, not {tuple(grid_shape)}")
    # Each connected part of the mesh is voxelized on its own. The voxelizer
    # follows a ray through the mesh and counts the faces that it crosses. A
    # cell is inside after an odd number of faces. Where two parts overlap, the
    # number would be even, and the overlap would count as outside.
    device = resolve_compute_device(device_name)
    inside = np.zeros((resolution,) * 3, dtype=bool)
    for body in mesh.split(only_watertight=False):
        vertices = np.asarray(body.vertices, dtype=np.float64) - np.asarray(origin, dtype=np.float64)
        inside |= context_occupancy(vertices, np.asarray(body.faces), np.zeros(3), voxel_size, resolution, device)
    return inside


class Smoothing(NamedTuple):
    """Radius of the Gaussian blur of the scores, and whether it was applied.

    Attributes
    ----------
    applied : bool
        False if the scores were left as they were.
    radius_m : float
        Radius of the blur in metres, after clipping. It is the standard
        deviation of the normal distribution.
    sigma_voxels : float
        The same radius in voxels.
    """
    applied: bool
    radius_m: float
    sigma_voxels: float


def load_scores(pre: LoadedManifest) -> np.ndarray:
    """Load the scores of a preprocessing run in the shape of its grid.

    Reports an issue if a score is NaN or infinite.

    Parameters
    ----------
    pre : LoadedManifest
        Manifest of the preprocessing run.

    Returns
    -------
    np.ndarray
        One score per cell.

    Raises
    ------
    StageChainError
        If the file is missing, or if it holds a 3D array in another shape than
        the grid.
    ValueError
        If it holds a flat array of another length than the grid.
    """
    path, grid_shape = pre.resolve(pre.manifest.scores_path), tuple(pre.manifest.shape)
    if not path.is_file():
        raise StageChainError(
            f"Scores file not found: {path} (referenced by manifest "
            f"{pre.manifest_path}). Re-run preprocessing."
        )
    raw = np.load(path, allow_pickle=False)
    if raw.ndim == 1:
        raw = raw.reshape(grid_shape)
    elif tuple(raw.shape) != grid_shape:
        raise StageChainError(
            f"Scores array shape {tuple(raw.shape)} does not match the grid shape "
            f"{grid_shape} recorded in {pre.manifest_path}; the scores file and "
            f"manifest are from different runs. Re-run preprocessing."
        )
    # A comparison with NaN is always False, so a voxel with the score NaN is
    # carved at every cutoff on the scores, unless it is in the kept volume. The
    # user must be told. Preprocessing reports it too, but possibly in an
    # earlier session.
    warn_score_anomalies(raw, context="thresholding")
    return raw


def apply_score_smoothing(raw, kind, voxel_size, score_smoothing, occ):
    """Smooth the scores with a Gaussian blur.

    The scores contain noise that depends on the voxel size. Smoothing reduces
    the noise, so that the carved surface is cleaner. The scores of sun hours
    and the angle rule are returned unchanged.

    Parameters
    ----------
    raw : np.ndarray
        One score per cell.
    kind : str
        ``"violation_count"`` for sun hours and the angle rule,
        ``"weighted_sum"`` for the other modes.
    voxel_size : float
        Voxel size in metres.
    score_smoothing : float or None
        Radius in metres. None means 1.1 times the voxel size, and 0 turns
        smoothing off. A radius outside 0.5 to 8 voxels is clipped and reported.
        Above about 2 voxels, features become visibly rounded.
    occ : np.ndarray
        Boolean grid, True for the voxels whose scores are smoothed.

    Returns
    -------
    scores : np.ndarray
        Smoothed scores, with 0 in all other cells. If smoothing is off, `raw`
        itself.
    smoothing : Smoothing
        The smoothing that was applied.

    Notes
    -----
    Each score becomes a weighted mean of the scores around it. The weights
    follow a normal distribution, and its standard deviation is the radius. Only
    the voxels in `occ` count:

        smoothed = blur(raw * occ) / blur(occ)

    Empty cells have scores too, from rays that cross a street or courtyard. A
    plain blur would mix those scores into the voxels of the facade.

    A NaN or infinite score counts as 0 for its neighbours and keeps its own
    value.
    """
    if kind != "weighted_sum":
        return raw, Smoothing(False, 0.0, 0.0)

    requested_m = requested_smoothing_radius_m(kind, voxel_size, score_smoothing)
    if requested_m <= 0:
        return raw, Smoothing(False, 0.0, 0.0)

    from scipy.ndimage import gaussian_filter
    radius_m = applied_smoothing_radius_m(kind, voxel_size, score_smoothing)
    sigma_voxels = radius_m / voxel_size
    if radius_m != requested_m:
        report_issue(
            "smoothing_radius_clipped",
            f"score_smoothing={requested_m:g} m is {requested_m / voxel_size:.2g} voxels; clipped to "
            f"{sigma_voxels:g} voxels ({radius_m:g} m).",
            radius_m=f"{radius_m:g}",
        )
    # The blur would spread a NaN or infinite score to all its neighbours.
    finite = np.isfinite(raw)
    blurred = np.where(finite, raw, 0.0).astype(np.float32)
    w = occ.astype(np.float32)
    num = gaussian_filter(np.where(occ, blurred, 0.0).astype(np.float32), sigma=sigma_voxels)
    den = gaussian_filter(w, sigma=sigma_voxels)
    smoothed = np.where(occ, num / np.maximum(den, 1e-12), 0.0)
    return np.where(occ & ~finite, raw, smoothed).astype(np.float32), Smoothing(True, radius_m, sigma_voxels)


class Masks(NamedTuple):
    """Masks produced by one cutoff, True where a voxel is kept.

    Attributes
    ----------
    by_cutoff : np.ndarray
        Voxels that the cutoff alone keeps, with the protected voxels.
    before_slope : np.ndarray
        After ``carve_above``.
    final : np.ndarray
        After the slope limit.
    """
    by_cutoff: np.ndarray
    before_slope: np.ndarray
    final: np.ndarray

    @property
    def taken_by_carve_above(self) -> int:
        """Return how many more voxels ``carve_above`` carves."""
        return int(self.by_cutoff.sum()) - int(self.before_slope.sum())

    @property
    def taken_by_slope_limit(self) -> int:
        """Return how many more voxels the slope limit carves."""
        return int(self.before_slope.sum()) - int(self.final.sum())


@dataclass(frozen=True)
class Masking:
    """Values of the voxels and the rules that turn a cutoff into a mask.

    Build it with :meth:`of`, then call :meth:`at` for each cutoff.

    Attributes
    ----------
    voxels : Voxels
        Voxels of the criterion.
    values : np.ndarray
        Value of each cell, usually its score. With the threshold method
        ``view_from_height``, which protects the view from a given height up, it
        is a height in metres. This is the height of the highest test point with
        a sight line through the cell, above the lowest test point.
    removed_above : np.ndarray or None
        For each voxel, the lowest cutoff at which it is kept if ``carve_above``
        acts too (see `carve_above_scores`). None if ``carve_above`` is off or
        if no voxel can be carved.
    max_slope_deg : float or None
        Slope limit in degrees, or None for no limit.
    """
    voxels: Voxels
    values: np.ndarray
    removed_above: np.ndarray | None
    max_slope_deg: float | None

    @classmethod
    def of(cls, voxels: Voxels, values: np.ndarray, effective: dict) -> Masking:
        """Create the masking for one value per cell.

        Parameters
        ----------
        voxels : Voxels
            Voxels of the criterion.
        values : np.ndarray
            Value to compare with the cutoff in each cell.
        effective : dict
            Settings of the stage, with defaults filled in.

        Returns
        -------
        Masking
            The masking with ``carve_above`` applied to its values, if it is on.
        """
        removed_above = None
        if effective["carve_above"] and not voxels.nothing_to_decide:
            # A protected voxel is never carved, so it must not cause the
            # carving of the voxels above it. Minus infinity is below every
            # cutoff.
            starts_a_run = np.where(voxels.protected, np.float32(-np.inf), values) if voxels.protected.any() else values
            removed_above = carve_above_scores(starts_a_run, voxels.received, effective["carve_above_min_consecutive"])
        return cls(voxels, values, removed_above, effective["max_slope_deg"])

    @property
    def compared(self) -> np.ndarray:
        """Return the values that are compared with the cutoff, as float32.

        They include the effect of ``carve_above``, but not of the slope limit.
        """
        return (self.values if self.removed_above is None else self.removed_above).astype(np.float32, copy=False)

    def at(self, cutoff: float) -> Masks:
        """Return the masks for a cutoff.

        A voxel is kept if its value is at or below the cutoff. Protected voxels
        are always kept.

        The slope limit acts after the cutoff, because it depends on the shape
        of the mask and not on the values.
        """
        received, protected = self.voxels.received, self.voxels.protected
        if self.voxels.nothing_to_decide:
            return Masks(received, received, received)
        by_cutoff = (received & (self.values <= cutoff)) | protected
        before_slope = by_cutoff if self.removed_above is None else (received & (self.removed_above <= cutoff)) | protected
        final = before_slope
        if self.max_slope_deg is not None:
            final = limit_column_slope(before_slope, received, self.max_slope_deg) | protected
        return Masks(by_cutoff, before_slope, final)


@dataclass(frozen=True)
class Criterion:
    """One criterion, with the data that its thresholding needs.

    Attributes
    ----------
    pre : LoadedManifest
        Preprocessing run that is being thresholded.
    previous : LoadedManifest or None
        Thresholding run of the previous criterion, if any.
    settings : ThresholdingSettings
        Settings as the user gave them.
    options : RunOptions
        Device and diagnostics options.
    effective : dict
        Settings with the defaults of the mode filled in.
    threshold : ThresholdSpec
        Threshold method and value.
    voxels : Voxels
        Voxels this criterion works on.
    masking : Masking
        Turns a cutoff into a mask.
    out_path : Path
        Output folder of the stage.
    """
    pre: LoadedManifest
    previous: LoadedManifest | None
    settings: ThresholdingSettings
    options: RunOptions
    effective: dict
    threshold: ThresholdSpec
    voxels: Voxels
    masking: Masking
    out_path: Path


@dataclass(frozen=True)
class Carving:
    """Result of carving for one criterion.

    Attributes
    ----------
    value : float
        Threshold value to report: the cutoff, or the height in metres under
        ``view_from_height``.
    masks : Masks
        Masks at the chosen cutoff.
    value_unit : str or None
        Unit of `value`. None means the unit of the scores.
    summary : dict
        Extra entries for the run summary.
    performance : float or None
        Performance after carving, between 0 and 1. None if it was not measured.
    volume : float or None
        Voxels kept as a share of the maximum volume. It is calculated together
        with the performance, and is None without it.
    view_cells_open_path : Path or None
        Path of `view_cells_open.npz`. View mode only.
    """
    value: float
    masks: Masks
    value_unit: str | None = None
    summary: dict = field(default_factory=dict)
    performance: float | None = None
    volume: float | None = None
    view_cells_open_path: Path | None = None


def carves_nothing(mask: np.ndarray, voxels: Voxels) -> bool:
    """Return whether a mask keeps every voxel that can be carved."""
    return (mask & voxels.decide).sum() == voxels.decide.sum()


def carves_everything(mask: np.ndarray, voxels: Voxels) -> bool:
    """Return whether a mask keeps no voxel that can be carved."""
    return not (mask & voxels.decide).any()


def carve_at_cutoff(criterion: Criterion) -> Carving:
    """Carve at the cutoff that the user gave.

    Reports an issue if the cutoff carves nothing or everything. If there is no
    voxel to carve, the reported value is 0.
    """
    if criterion.voxels.nothing_to_decide:
        return Carving(0.0, criterion.masking.at(0.0))
    cutoff = float(criterion.threshold.value)
    masks = criterion.masking.at(cutoff)
    warn_of_cutoff(cutoff, masks, criterion)
    return Carving(cutoff, masks)


def warn_of_cutoff(cutoff: float, masks: Masks, criterion: Criterion) -> None:
    """Report an issue if the user's cutoff carves nothing or everything.

    Carving nothing is tested before the slope limit, which can carve even if
    the cutoff carves nothing. Carving everything is tested on the final mask,
    because the rules for columns can remove what the cutoff left.
    """
    voxels = criterion.voxels
    if carves_nothing(masks.by_cutoff, voxels):
        # A cutoff is never negative, so it cannot carve a voxel with the score
        # 0.
        no_scores = not (criterion.masking.compared[voxels.decide] > 0.0).any()
        reason = "No voxel has a score above 0." if no_scores else f"Threshold value {cutoff:.4g} may be too high."
        report_issue(
            "nothing_carved",
            f"Thresholding produced an all-True mask (nothing carved). {reason}",
            rule="cutoff", no_scores=no_scores)
    elif carves_everything(masks.final, voxels):
        others_remain = bool(masks.final.any())
        carved = ("Thresholding carved every voxel this criterion decides. Only the voxels it does not decide are kept."
                  if others_remain else "Thresholding produced an all-False mask (everything carved).")
        report_issue(
            "everything_carved",
            f"{carved} Threshold value {cutoff:.4g} may be too low.",
            rule="cutoff", others_remain=others_remain)


def run_summary(criterion: Criterion, scores: np.ndarray, smoothing: Smoothing, carving: Carving) -> dict:
    """Return the figures of a run for `diagnostic.json`, without its timings.

    The statistics of the scores cover only the voxels that the criterion
    received. Empty cells of streets and courtyards also have scores, because
    rays cross them. They typically hold 60 to 80 % of the total score.

    Under ``view_from_height``, `threshold_value` is a height in metres. The
    statistics, the shares and `score_unit` still refer to the scores.

    Parameters
    ----------
    criterion : Criterion
        Inputs of the run.
    scores : np.ndarray
        Scores after smoothing.
    smoothing : Smoothing
        Smoothing that was applied.
    carving : Carving
        Result of the run.

    Returns
    -------
    dict
    """
    voxels, masks, pre_manifest = criterion.voxels, carving.masks, criterion.pre.manifest
    received, mask, effective = voxels.received, masks.final, criterion.effective
    carve_above = criterion.masking.removed_above is not None
    occupied, kept = int(received.sum()), int(mask.sum())
    summary = {
        "threshold_method": criterion.threshold.method,
        "threshold_value": carving.value,
        "voxels_grid": int(np.prod(received.shape)),
        "voxels_occupied": occupied,
        # In the performance block, `volume` and `slope_limit_volume` are shares
        # of this number.
        "voxels_max_volume": int(voxels.maximum.sum()),
        "voxels_kept": kept,
        "voxels_removed": occupied - kept,
        "retention_pct": round(100.0 * kept / max(occupied, 1), 2),
        "mask_shape": [int(x) for x in received.shape],
        "upstream_run_id": pre_manifest.run_id,
        "after_run_id": None if criterion.previous is None else criterion.previous.manifest.run_id,
        "voxels_at_start": occupied,
        "carve_above_applied": carve_above,
        "carve_above_min_consecutive": effective["carve_above_min_consecutive"] if carve_above else None,
        "carve_above_extra_voxels_removed": masks.taken_by_carve_above,
        "max_slope_deg": effective["max_slope_deg"],
        "slope_limit_extra_voxels_removed": masks.taken_by_slope_limit,
        "score_smooth_applied": smoothing.applied,
        "score_smoothing_m": smoothing.radius_m,
        "score_smoothing_sigma_voxels": smoothing.sigma_voxels,
        "kept_volume": _kept_volume_block(criterion, scores, mask) if voxels.has_kept_volume else None,
        "occupied_score_stats": score_statistics(scores[received], detailed=criterion.options.diagnostics),
    }
    summary.update(carving.summary)
    summary["score_unit"] = MODES[pre_manifest.mode].score_unit
    summary.update(_score_shares(criterion, scores, masks))
    return summary


def _kept_volume_block(criterion: Criterion, scores: np.ndarray, mask: np.ndarray) -> dict:
    """Return the figures of the kept volume and the other voxels."""
    voxels, voxel_m3 = criterion.voxels, float(criterion.pre.manifest.voxel_size) ** 3
    return {
        "path": criterion.settings.kept_volume_path,
        "voxels": int(voxels.protected.sum()),
        "volume_m3": float(voxels.protected.sum()) * voxel_m3,
        "score_mass_share": round(
            float(scores[voxels.protected].sum()) / max(float(scores[voxels.received].sum()), 1e-30), 4),
        "decided_voxels": int(voxels.decide.sum()),
        "decided_voxels_kept": int((mask & voxels.decide).sum()),
        "decided_volume_m3": float(voxels.decide.sum()) * voxel_m3,
        "decided_volume_kept_m3": float((mask & voxels.decide).sum()) * voxel_m3,
    }


def _score_shares(criterion: Criterion, scores: np.ndarray, masks: Masks) -> dict:
    """Return the scores of the carved voxels as shares and per test point.

    The shares refer to the sum of the scores of all received voxels. That sum
    per test point and the sum of the patch weights are given too. The
    dictionary is empty if preprocessing stored no patch weights, as for sun
    hours and the angle rule.
    """
    pre, received = criterion.pre, criterion.voxels.received
    path = pre.manifest.patch_weights_path
    if not path or not pre.resolve(path).is_file():
        return {}
    shares = {"total_patch_weight": float(np.load(pre.resolve(path), allow_pickle=False).sum()),
              "weight_unit": MODES[pre.manifest.mode].weight_unit}
    occupied_scores, kept = scores[received], masks.final[received]
    carved, total = float(occupied_scores[~kept].sum()), float(occupied_scores.sum())
    if total > 0:
        shares["obstruction_fraction_carved"] = round(carved / total, 4)
        by_slope = float(occupied_scores[masks.before_slope[received] & ~kept].sum())
        shares["obstruction_fraction_carved_by_slope_limit"] = round(by_slope / total, 4)
    points = pre.manifest.sample_point_count
    if points and points > 0:
        shares["mean_obstruction_per_sample"] = round(total / points, 2)
        shares["mean_obstruction_carved_per_sample"] = round(carved / points, 2)
        shares["sample_point_count"] = points
    return shares
