"""What the thresholding of every mode shares: the voxels a criterion works on, its scores, the mask a cutoff gives, the plain
cutoff and the run summary.

``thresholding.py`` runs the stage. The modes fall into three families. Ray counts (time-based, tilted_plane) are cut at a given
number and need nothing beyond this module. The weighted modes can also keep a share of the performance, and views a share of the
view or every view from a height; both also measure what a plain cutoff leaves. Each family gives back a :class:`Carving`, and
what follows is the same for all: no code here asks which rule was used.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

import numpy as np

from ..column_postprocessing import carve_above_scores, limit_column_slope
from ..compute_device import resolve_compute_device
from ..context_geometry import context_occupancy
from ..errors import StageChainError
from ..io import load_optional_mesh
from ..mode_registry import MODES
from ..pydantic_schemas import ThresholdSpec
from ..run_context import report_issue
from ..stage_settings import (
    RunOptions, ThresholdingSettings, applied_smoothing_radius_m, requested_smoothing_radius_m,
)
from ._diagnostics import score_statistics, warn_score_anomalies
from ._stage_io import LoadedManifest, load_upstream
from ._util import load_occupancy

# The stage reports its progress in this many units.
PROGRESS_UNITS = 1000


# ---- the voxels ----

@dataclass(frozen=True)
class Voxels:
    """The voxels one criterion works on: bool arrays of the grid's shape."""
    maximum: np.ndarray         # the occupied voxels of the maximum volume
    received: np.ndarray        # of those, the ones the previous criterion kept; all of them for a first criterion
    protected: np.ndarray       # of the received, the ones inside the kept volume: never carved
    decide: np.ndarray          # the other received ones: this criterion keeps or carves each
    has_kept_volume: bool

    @property
    def nothing_left(self) -> bool:
        """The previous criterion kept no voxel."""
        return not self.received.any()

    @property
    def nothing_to_decide(self) -> bool:
        """No voxel is left, or the kept volume holds every one: the mask is what was received."""
        return not self.decide.any()


def load_voxels(pre: LoadedManifest, previous: LoadedManifest | None, settings: ThresholdingSettings,
                options: RunOptions) -> Voxels:
    """The voxels of the criterion whose preprocessing run is *pre*, after the thresholding run *previous* (None for a first
    criterion). Reports when there is nothing to decide."""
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
    """Raise StageChainError unless *previous_pre* (the preprocessing run of the
    previous criterion) has the voxel grid of *pre*: voxel size, origin,
    shape and occupancy (*occ* is the occupancy of *pre*)."""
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
    """The cells of the grid whose centre lies inside the kept volume mesh at *path*, or None without one.

    *origin* is the grid's lowest corner in the files' coordinates (the preprocessing manifest's ``origin``). The mesh is
    moved by it before voxelizing, so far-off coordinates keep their precision. An empty file counts as none.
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
    # Each body on its own: the parity rule would count the overlap of two bodies (two sites' prisms) as outside.
    device = resolve_compute_device(device_name)
    inside = np.zeros((resolution,) * 3, dtype=bool)
    for body in mesh.split(only_watertight=False):
        vertices = np.asarray(body.vertices, dtype=np.float64) - np.asarray(origin, dtype=np.float64)
        inside |= context_occupancy(vertices, np.asarray(body.faces), np.zeros(3), voxel_size, resolution, device)
    return inside


# ---- the scores ----

class Smoothing(NamedTuple):
    """The blur applied to the scores."""
    applied: bool
    radius_m: float
    sigma_voxels: float


def load_scores(pre: LoadedManifest) -> np.ndarray:
    """The scores of the preprocessing run *pre*, shaped as its grid; StageChainError when the file is missing or of another
    shape, so that a stale file fails here with a clear message instead of deep in numpy."""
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
    # Thresholding can run on its own on a file that never went through this process's preprocessing, and
    # `score <= cutoff` carves every NaN voxel without a word.
    warn_score_anomalies(raw, context="thresholding")
    return raw


def apply_score_smoothing(raw, kind, voxel_size, score_smoothing, occ):
    """Gaussian-blur the continuous score volume before thresholding.

    Smooths resolution-dependent noise so the binary mask (and carved mesh)
    is cleaner at fine voxel sizes.  Only applied to weighted-score modes;
    violation-count modes (time-based, tilted_plane) are left untouched.

    The blur is a normalized convolution over the occupied voxels *occ*
    only: G*(s·occ) / G*occ, and empty cells are set to 0.
    Empty cells carry the scores of every ray crossing the street or
    courtyard in front of a facade; a plain blur would leak that air into
    the building's boundary voxels.

    ``score_smoothing``: None means auto (1.1 × voxel_size), 0 disables
    smoothing, and a positive value is the radius in meters.  The radius is
    used as the Gaussian sigma and clipped to 0.5-8 voxels (with a warning).

    Returns the scores and the :class:`Smoothing` applied, its radius after
    clipping.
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
    # A NaN or Inf score has no score mass (it is carved on its own, as check_finite_scores warns): it adds 0 to the blur of
    # its neighbours and keeps its own value, instead of spreading to every voxel the kernel reaches.
    finite = np.isfinite(raw)
    blurred = np.where(finite, raw, 0.0).astype(np.float32)
    w = occ.astype(np.float32)
    num = gaussian_filter(np.where(occ, blurred, 0.0).astype(np.float32), sigma=sigma_voxels)
    den = gaussian_filter(w, sigma=sigma_voxels)
    smoothed = np.where(occ, num / np.maximum(den, 1e-12), 0.0)
    return np.where(occ & ~finite, raw, smoothed).astype(np.float32), Smoothing(True, radius_m, sigma_voxels)


# ---- from a cutoff to a mask ----

class Masks(NamedTuple):
    """The masks one cutoff gives: after the comparison with the cutoff, after carve_above, and the final one."""
    by_cutoff: np.ndarray
    before_slope: np.ndarray
    final: np.ndarray

    @property
    def taken_by_carve_above(self) -> int:
        return int(self.by_cutoff.sum()) - int(self.before_slope.sum())

    @property
    def taken_by_slope_limit(self) -> int:
        return int(self.before_slope.sum()) - int(self.final.sum())


@dataclass(frozen=True)
class Masking:
    """How a cutoff becomes a mask: ``at(cutoff)``."""
    voxels: Voxels
    values: np.ndarray                  # per voxel what the cutoff is compared with: its score, or a height
    removed_above: np.ndarray | None    # with carve_above, the cutoff above which each voxel goes; None without it
    max_slope_deg: float | None

    @classmethod
    def of(cls, voxels: Voxels, values: np.ndarray, effective: dict) -> Masking:
        """The masking of *values* under the stage's *effective* settings."""
        removed_above = None
        if effective["carve_above"] and not voxels.nothing_to_decide:
            # Each voxel goes at the cutoff of the lowest carved run below it. A protected voxel never starts a carved run.
            starts_a_run = np.where(voxels.protected, np.float32(-np.inf), values) if voxels.protected.any() else values
            removed_above = carve_above_scores(starts_a_run, voxels.received, effective["carve_above_min_consecutive"])
        return cls(voxels, values, removed_above, effective["max_slope_deg"])

    @property
    def compared(self) -> np.ndarray:
        """The values the cutoff is applied to before the slope limit, which removes voxels without looking at them."""
        return (self.values if self.removed_above is None else self.removed_above).astype(np.float32, copy=False)

    def at(self, cutoff: float) -> Masks:
        """The masks of *cutoff*. Empty cells are False: there is nothing to keep. The slope limit turns the cliffs and spires
        that per-voxel cutoffs leave into ramps."""
        received, protected = self.voxels.received, self.voxels.protected
        if self.voxels.nothing_to_decide:
            return Masks(received, received, received)
        by_cutoff = (received & (self.values <= cutoff)) | protected
        before_slope = by_cutoff if self.removed_above is None else (received & (self.removed_above <= cutoff)) | protected
        final = before_slope
        if self.max_slope_deg is not None:
            final = limit_column_slope(before_slope, received, self.max_slope_deg) | protected
        return Masks(by_cutoff, before_slope, final)


# ---- one criterion, and what its carving gives ----

@dataclass(frozen=True)
class Criterion:
    """What one thresholding run works on."""
    pre: LoadedManifest                 # its preprocessing run
    previous: LoadedManifest | None     # the thresholding run of the criterion before it
    settings: ThresholdingSettings
    options: RunOptions
    effective: dict                     # settings.effective_values: the settings with the defaults of the mode filled in
    threshold: ThresholdSpec
    voxels: Voxels
    masking: Masking
    out_path: Path


@dataclass(frozen=True)
class Carving:
    """What the carving of one criterion gave."""
    value: float                        # the threshold value the results report
    masks: Masks
    value_unit: str | None = None       # the unit of the value; None for the mode's score unit
    summary: dict = field(default_factory=dict)     # the blocks of the run summary only this family has
    performance: float | None = None
    volume: float | None = None
    view_cells_open_path: Path | None = None


def carves_nothing(mask: np.ndarray, voxels: Voxels) -> bool:
    """The *mask* keeps every voxel the criterion decides about."""
    return (mask & voxels.decide).sum() == voxels.decide.sum()


def carves_everything(mask: np.ndarray, voxels: Voxels) -> bool:
    """The *mask* keeps no voxel the criterion decides about."""
    return not (mask & voxels.decide).any()


def carve_at_cutoff(criterion: Criterion) -> Carving:
    """The carving at the cutoff that was given, with nothing measured."""
    if criterion.voxels.nothing_to_decide:
        return Carving(0.0, criterion.masking.at(0.0))
    cutoff = float(criterion.threshold.value)
    masks = criterion.masking.at(cutoff)
    warn_of_cutoff(cutoff, masks, criterion.voxels)
    return Carving(cutoff, masks)


def warn_of_cutoff(cutoff: float, masks: Masks, voxels: Voxels) -> None:
    """Report when a *cutoff* that was given carves nothing or everything, before carve_above and the slope limit."""
    if carves_nothing(masks.by_cutoff, voxels):
        report_issue(
            "nothing_carved",
            f"Thresholding produced an all-True mask (nothing carved). Threshold value {cutoff:.4g} "
            f"may be too high.",
            rule="cutoff")
    elif carves_everything(masks.by_cutoff, voxels):
        report_issue(
            "everything_carved",
            f"Thresholding produced an all-False mask (everything carved). Threshold value {cutoff:.4g} "
            f"may be too low.",
            rule="cutoff")


# ---- the run summary ----

def run_summary(criterion: Criterion, scores: np.ndarray, smoothing: Smoothing, carving: Carving) -> dict:
    """The summary of the run without its timings: the diagnostics of the stage. Every figure is taken over the occupied voxels
    the criterion received: empty cells hold score too (rays cross streets and courtyards), 60 to 80 % of the total."""
    voxels, masks, pre_manifest = criterion.voxels, carving.masks, criterion.pre.manifest
    received, mask, effective = voxels.received, masks.final, criterion.effective
    carve_above = criterion.masking.removed_above is not None
    occupied, kept = int(received.sum()), int(mask.sum())
    summary = {
        "threshold_method": criterion.threshold.method,
        "threshold_value": carving.value,
        "voxels_grid": int(np.prod(received.shape)),
        "voxels_occupied": occupied,
        # The occupied voxels of the maximum volume, which the volumes of the performance block are shares of.
        "voxels_max_volume": int(voxels.maximum.sum()),
        "voxels_kept": kept,
        "voxels_removed": occupied - kept,
        "retention_pct": round(100.0 * kept / max(occupied, 1), 2),
        "mask_shape": [int(x) for x in received.shape],
        "upstream_run_id": pre_manifest.run_id,
        "after_run_id": None if criterion.previous is None else criterion.previous.manifest.run_id,
        # The occupied voxels this criterion decides about (the ones the previous criterion kept).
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
        # Scores the threshold was compared with: occupied voxels only, after
        # score smoothing when it is applied.
        "occupied_score_stats": score_statistics(scores[received], detailed=criterion.options.diagnostics),
    }
    summary.update(carving.summary)
    summary["score_unit"] = MODES[pre_manifest.mode].score_unit
    summary.update(_score_shares(criterion, scores, masks))
    return summary


def _kept_volume_block(criterion: Criterion, scores: np.ndarray, mask: np.ndarray) -> dict:
    """The voxels the kept volume held (never carved) and the ones decided."""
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
    """The share of the building's score the carving took, for a run whose preprocessing stored patch weights; empty without."""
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
