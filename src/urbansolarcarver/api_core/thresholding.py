"""Thresholding stage: decide which voxels to carve from their scores.

Reads the preprocessing scores, optionally smooths them, applies the threshold (``performance_kept``, which keeps a share
of what an empty site gives the test surfaces, ``carve_fraction``, ``headtail``, a number, or in the view mode
``view_from_height``, which cuts the view height field, or ``view_kept``) together with ``carve_above`` and the slope limit,
and writes the kept voxels to ``mask.npy``. With ``after`` (the previous criterion's result) it decides only among the voxels that
criterion kept. It can be re-run with other threshold settings without tracing the rays again.
"""
from __future__ import annotations
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, Optional, Union, overload
import numpy as np
from ..load_config import user_config
from ..errors import StageChainError
from ..pydantic_schemas import ThresholdingManifest, ThresholdSpec
from ..run_context import Issue, RunContext, report_issue, report_progress, stage_context
from ..scoring import carve_fraction_threshold, headtail_threshold
from ..column_postprocessing import carve_above_scores, limit_column_slope
from ..mode_registry import MODES
from ..compute_device import resolve_compute_device
from ..context_geometry import context_occupancy
from ..io import load_optional_mesh
from ..performance_measure import PerformanceMeasure
from ..view_curve import bins_of, candidate_cutoffs, view_kept_per_candidate, volume_kept_per_candidate
from ..view_measure import ViewMeasure, view_summary

if TYPE_CHECKING:
    from .preprocessing import PreprocessingResult
from ..stage_settings import (
    RunOptions, ThresholdingSettings, applied_smoothing_radius_m, requested_smoothing_radius_m,
)
from ._performance_readout import (
    EarlierCurve, curve_key, cutoff_carving_nothing, cutoff_keeping, earlier_curve, figures_at, parts_of, performance_block,
    performance_curve,
)
from ._util import _resolve_cfg, ensure_diag, load_occupancy
from ._stage_io import (
    LoadedManifest, _manifest_path_of, begin_stage, commit_manifest, load_upstream, new_run_id, stored_path,
)
from ._diagnostics import (
    ThresholdingPlotInputs, score_statistics, warn_score_anomalies,
    write_thresholding_diagnostics,
)

# Everything thresholding writes into its folder, besides manifest.json.
_THRESHOLDING_OUTPUTS = (
    "mask.npy", "scores_compared_with_cutoff.npy", "view_cells_open.npz",
    "diagnostics/diagnostic.json", "diagnostics/threshold_histogram.png",
)

@dataclass(frozen=True)
class ThresholdingResult:
    """Immutable record returned by :func:`thresholding`.

    Stores the path to the binary mask, the provenance chain back to the
    upstream preprocessing run (``upstream_run_id`` and ``upstream_manifest``
    path), the resolved threshold, and voxel counts over occupied voxels.
    ``performance`` (what still reaches the test surfaces, as a share of what
    an empty site gives them) and ``volume`` (the share of the maximum volume
    kept) are those of the summary's ``performance`` block, None without one.
    Implements ``__fspath__`` (returning the manifest path) so it can be
    passed directly as a path-like to :func:`exporting`.
    """
    out_dir: Path
    mask_path: Path
    run_id: str
    upstream_run_id: str
    upstream_manifest: Path
    threshold_method: str = ""
    threshold_value: float = 0.0
    voxels_kept: int = 0
    voxels_removed: int = 0
    retention_pct: float = 0.0
    issues: tuple[Issue, ...] = ()
    performance: Optional[float] = None
    volume: Optional[float] = None
    @property
    def manifest_path(self) -> Path:
        return self.out_dir / "manifest.json"
    def __fspath__(self) -> str:
        return str(self.manifest_path)

def _apply_score_smoothing(raw, kind, voxel_size, score_smoothing, occ=None):
    """Gaussian-blur the continuous score volume before thresholding.

    Smooths resolution-dependent noise so the binary mask (and carved mesh)
    is cleaner at fine voxel sizes.  Only applied to weighted-score modes;
    violation-count modes (time-based, tilted_plane) are left untouched.

    With an occupancy grid *occ*, the blur is a normalized convolution over
    occupied voxels only: G*(s·occ) / G*occ, and empty cells are set to 0.
    Empty cells carry the scores of every ray crossing the street or
    courtyard in front of a facade; a plain blur would leak that air into
    the building's boundary voxels.

    ``score_smoothing``: None means auto (1.1 × voxel_size), 0 disables
    smoothing, and a positive value is the radius in meters.  The radius is
    used as the Gaussian sigma and clipped to 0.5-8 voxels (with a warning).

    Returns (scores, applied, radius_m, sigma_voxels), where radius_m is the
    radius after clipping.
    """
    if kind != "weighted_sum":
        return raw, False, 0.0, 0.0

    requested_m = requested_smoothing_radius_m(kind, voxel_size, score_smoothing)
    if requested_m <= 0:
        return raw, False, 0.0, 0.0

    from scipy.ndimage import gaussian_filter
    radius_m = applied_smoothing_radius_m(kind, voxel_size, score_smoothing)
    sigma_voxels = radius_m / voxel_size
    if radius_m != requested_m:
        report_issue(
            "smoothing_radius_clipped",
            f"score_smoothing={requested_m:g} m is {requested_m / voxel_size:.2g} voxels; clipped to "
            f"{sigma_voxels:g} voxels ({radius_m:g} m).",
        )
    # A NaN or Inf score has no score mass (it is carved on its own, as check_finite_scores warns): it adds 0 to the blur of
    # its neighbours and keeps its own value, instead of spreading to every voxel the kernel reaches.
    finite = np.isfinite(raw)
    blurred = np.where(finite, raw, 0.0).astype(np.float32)
    if occ is None:
        smoothed = gaussian_filter(blurred, sigma=sigma_voxels)
        return np.where(finite, smoothed, raw).astype(np.float32), True, radius_m, sigma_voxels
    w = occ.astype(np.float32)
    num = gaussian_filter(np.where(occ, blurred, 0.0).astype(np.float32), sigma=sigma_voxels)
    den = gaussian_filter(w, sigma=sigma_voxels)
    smoothed = np.where(occ, num / np.maximum(den, 1e-12), 0.0)
    return np.where(occ & ~finite, raw, smoothed).astype(np.float32), True, radius_m, sigma_voxels


def _kept_voxels(path, origin, voxel_size: float, grid_shape, device_name: str):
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


class _Masks(NamedTuple):
    """The masks one cutoff gives: after the comparison with the cutoff, after carve_above, and the final one."""
    by_cutoff: np.ndarray
    before_slope: np.ndarray
    final: np.ndarray


# The view kept counts as reached within this much: the open weights are summed in varying order.
_VIEW_KEPT_TOLERANCE = 1e-9
# Under the two view rules the curve trace is the first half of the stage's progress, the final measuring trace the second.
_PROGRESS_UNITS = 1000
# Under view_from_height the counted test points keep their whole view within this much.
_COUNTED_VIEW_TOLERANCE = 1e-6
# The part of a new performance curve in the stage's progress; the traces of the final masks have the rest (about their times
# on the district example).
_PERFORMANCE_CURVE_PART = 0.75
# The most points of the curve the results give.
_CURVE_POINTS = 64


def _percent_short_of_all(share: float) -> str:
    """*share* (below 1) as a percentage with one decimal, or with as many more as it takes not to read 100."""
    return _percent_below(share, 100.0)


def _percent_below(share: float, percent: float) -> str:
    """*share* as a percentage with one decimal, or with as many more as it takes to read below *percent*."""
    for decimals in range(1, 9):
        text = f"{100 * share:.{decimals}f}"
        if float(text) < percent:
            return text
    return text


def _load_view_measure(pre: LoadedManifest) -> ViewMeasure:
    """The view measure the preprocessing run in the view mode wrote; StageChainError when it is missing."""
    stored = pre.manifest.view_measure_path
    path = None if stored is None else pre.resolve(stored)
    if path is None or not path.is_file():
        raise StageChainError(
            f"The view measure file {'is not named' if path is None else f'{path} is missing'} in the preprocessing "
            f"manifest {pre.manifest_path}; thresholding in the view mode needs it. Re-run preprocessing.")
    return ViewMeasure.load(path)


def _load_performance_measure(pre: LoadedManifest) -> PerformanceMeasure | None:
    """The performance measure the preprocessing run wrote; None when its manifest names none (the setting
    ``performance_readout`` off, or a run from before it), StageChainError when the file it names is missing."""
    stored = pre.manifest.performance_measure_path
    if stored is None:
        return None
    path = pre.resolve(stored)
    if not path.is_file():
        raise StageChainError(
            f"Performance measure file not found: {path} (referenced by manifest {pre.manifest_path}). "
            f"Re-run preprocessing.")
    return PerformanceMeasure.load(path)


def _save_view_cells_open(path: Path, measure: ViewMeasure, open_now: np.ndarray) -> None:
    """Write per view cell its model azimuths and altitudes in degrees, its region, and its open weight on an empty
    site and through the final mask, with the run's north, to the ``.npz`` file *path* (``kind`` "cells").

    For a run that looks at targets the file holds instead, per sample (``kind`` "targets"), its position, normal and
    drawing square in world coordinates, its target, and its open weight on an empty site and through the final mask.
    """
    if measure.targets is not None:
        samples, frame = measure.targets, np.asarray(measure.frame, dtype=np.float64)
        np.savez_compressed(
            path,
            kind=np.array("targets"),
            points=np.asarray(samples.points, dtype=np.float64) + frame,
            normals=np.asarray(samples.normals, dtype=np.float64),
            quads=np.asarray(samples.quads, dtype=np.float64) + frame,
            target_of_sample=np.asarray(samples.target_of_sample, dtype=np.int32),
            open_empty=np.asarray(measure.open_empty_of_cell, dtype=np.float64),
            open_now=np.asarray(open_now, dtype=np.float64),
        )
        return
    sin_alt_low, sin_alt_high, az_low, az_high = (measure.cells.cells[:, i] for i in range(4))
    np.savez_compressed(
        path,
        kind=np.array("cells"),
        az_low_deg=np.degrees(az_low), az_high_deg=np.degrees(az_high),
        altitude_low_deg=np.degrees(np.arcsin(np.clip(sin_alt_low, -1.0, 1.0))),
        altitude_high_deg=np.degrees(np.arcsin(np.clip(sin_alt_high, -1.0, 1.0))),
        region_of_cell=np.asarray(measure.cells.region_of_cell),
        open_empty=np.asarray(measure.open_empty_of_cell, dtype=np.float64),
        open_now=np.asarray(open_now, dtype=np.float64),
        north_deg=np.float64(measure.north_deg),
    )


def _load_view_heights(pre: LoadedManifest, grid_shape: tuple) -> np.ndarray:
    """The view height field the preprocessing run in the view mode wrote, shaped as the grid; StageChainError when it
    is missing or does not match the grid."""
    stored = pre.manifest.view_heights_path
    path = None if stored is None else pre.resolve(stored)
    if path is None or not path.is_file():
        raise StageChainError(
            f"The view height file {'is not named' if path is None else f'{path} is missing'} in the preprocessing "
            f"manifest {pre.manifest_path}; keeping the views from a height needs it. Re-run preprocessing.")
    heights = np.load(path, allow_pickle=False)
    if heights.ndim == 1 and heights.size == int(np.prod(grid_shape)):
        return heights.reshape(grid_shape).astype(np.float32, copy=False)
    if tuple(heights.shape) != grid_shape:
        raise StageChainError(
            f"View height array shape {tuple(heights.shape)} does not match the grid shape {grid_shape} recorded in "
            f"{pre.manifest_path}; the files are from different runs. Re-run preprocessing.")
    return heights.astype(np.float32, copy=False)


def _curve_heights(top_m: float | None, chosen_m: float) -> np.ndarray:
    """The heights of the curve under view_from_height, ascending: 0 to *top_m* (the highest test point above the
    lowest) in equal steps and *chosen_m*, at most ``_CURVE_POINTS``; *chosen_m* alone when *top_m* is 0 or None."""
    if not top_m or top_m <= 0.0:
        return np.array([float(chosen_m)])
    steps = np.linspace(0.0, float(top_m), _CURVE_POINTS)
    if np.float32(chosen_m) in steps.astype(np.float32):
        return steps
    return np.unique(np.append(np.linspace(0.0, float(top_m), _CURVE_POINTS - 1), float(chosen_m)))


def _thinned(count: int, chosen: int) -> np.ndarray:
    """At most ``_CURVE_POINTS`` ascending indices of ``range(count)`` at equal steps of index, *chosen* among them."""
    if count <= _CURVE_POINTS:
        return np.arange(count)
    steps = np.round(np.linspace(0, count - 1, _CURVE_POINTS - 1)).astype(np.int64)
    return np.union1d(steps, [chosen])


def _resolve_threshold(scores, spec, removal_scores=None):
    """Resolve a validated :class:`ThresholdSpec` into a numeric cutoff.

    *spec* is complete and valid for the mode
    (``ThresholdingSettings.effective_values``), so this only
    dispatches: ``cutoff`` is the value itself; ``headtail`` (Jiang 2013
    head/tail breaks) and ``carve_fraction`` (a score-mass cutoff, not a
    percentile of voxel counts) compute it from *scores*.

    *removal_scores* (same shape as *scores*): the cutoff at which each
    voxel is removed once carve_above runs
    (:func:`~urbansolarcarver.column_postprocessing.carve_above_scores`).  carve_fraction
    then ranks by it and counts *scores*, so the fraction includes what
    carve_above removes.
    """
    if spec.method == "cutoff":
        return float(spec.value)
    if spec.method == "headtail":
        return float(headtail_threshold(scores, max_iterations=50))
    if spec.method == "carve_fraction":
        if removal_scores is None:
            return carve_fraction_threshold(scores, float(spec.value))
        return carve_fraction_threshold(removal_scores, float(spec.value), mass=scores)
    raise ValueError(f"Unknown threshold method: {spec.method!r}")


@overload
def thresholding(volume: "PreprocessingResult", cfg: Union[user_config, str, Path], out_dir: Union[str, Path],
                 after: Union[ThresholdingResult, str, Path, None] = None) -> ThresholdingResult: ...
@overload
def thresholding(volume: Union[str, Path], cfg: Union[user_config, str, Path], out_dir: Union[str, Path],
                 after: Union[ThresholdingResult, str, Path, None] = None) -> ThresholdingResult: ...

def thresholding(
    volume: Union["PreprocessingResult", str, Path],
    cfg: Union[user_config, str, Path],
    out_dir: Union[str, Path],
    after: Union[ThresholdingResult, str, Path, None] = None,
) -> ThresholdingResult:
    """Second stage of the 3-stage pipeline: score-to-mask binarisation.

    Loads the per-voxel obstruction scores produced by :func:`preprocessing`
    and applies a threshold strategy to produce a Boolean mask indicating
    which voxels to *retain* in the final envelope (``True`` = keep,
    ``False`` = carve away).

    For ``violation_count`` scores (time-based / tilted_plane modes), only
    a numeric threshold (``cutoff``) is accepted and applied directly.

    Threshold strategies (set via ``cfg.threshold``; the config layer
    normalizes every accepted spelling into a ``ThresholdSpec``, and
    ``cfg.resolved_threshold()`` fills in the mode default when it is
    unset):

    * ``cutoff`` (shorthand: a bare number): a literal cutoff; voxels with
      ``score <= value`` are kept.
    * ``headtail``: head/tail breaks (Jiang 2013).  The scores are split at
      their mean; while the part above the mean (the head) holds at most
      40 % of the values, the head is split again at its own mean.  The
      last such mean is the cutoff.  Suited to the heavy-tailed score
      distributions common in urban solar access studies.
    * ``performance_kept`` (default for the weighted modes but the view
      mode): the least carving after which the test surfaces keep the given
      share of what reaches them on an empty site, in the mode's check
      metric.  The performance at up to 33 candidate cutoffs gives the
      cutoff, read between two of them and measured on its final mask, the
      slope limit included
      (:func:`~urbansolarcarver.api_core._performance_readout.cutoff_keeping`):
      the share reached is short of the one asked by 0.1 point at most.
      When the least carving already keeps the share, no score is cut, which
      the ``outcome`` of the ``performance`` block says (``already_there``).
      When no cutoff keeps it, the one that keeps the most and carves least
      is taken (``performance_kept_not_reached``).  When nothing reaches the
      test surfaces on an empty site, no score is cut
      (``performance_no_open_rays``).  The slope limit acts in every case.
      The rule needs the performance measure that preprocessing writes under
      ``performance_readout``.
    * ``carve_fraction``: cumulative-score
      cutoff.  It finds the cutoff at which the removed voxels hold the
      given fraction of the building's total score mass, counting the
      voxels that carve_above removes along with them.
    * ``view_from_height`` (default for the view mode): every test point at
      or above the height (metres above the lowest test point) keeps every
      sight line it has to the view regions.  The cut compares the view
      height field (``view_heights.npy``) instead of the scores: a voxel is
      kept when the highest test point whose sight line crosses it is below
      the height.  ``carve_above`` and ``scores_compared_with_cutoff.npy``
      read that field too; the scores are not smoothed, and the score
      statistics and obstruction figures still read them.  A height above
      the highest test point counts no point and carves nothing
      (``view_height_above_points``); counted points that keep less than
      their whole view (a kept volume on their sight lines) give
      ``view_counted_points_lose_view``.  The ``threshold_value`` reported
      (summary, result, report) is the height asked for, not the float32
      just below it that the comparison uses.
    * ``view_kept``: the least carving whose
      test points keep the given share of the view an empty site leaves.
      One trace (:meth:`~urbansolarcarver.view_measure.ViewMeasure.open_curve`)
      gives the view kept at up to 4096 candidate cutoffs of the values
      ``scores_compared_with_cutoff.npy`` holds
      (:mod:`~urbansolarcarver.view_curve`); the cutoff is the largest
      candidate that reaches the share.  Nothing is carved when the
      maximum volume already keeps it (``nothing_carved``).  When no
      candidate reaches it, the cutoff carves every voxel that holds a
      value, with the issue ``view_kept_not_reached``.  The slope limit only
      removes more, so the view kept on the final mask can be above the
      share.

    Under either view rule, when no test point sees a region on an empty
    site, ``view_no_open_rays`` is reported in place of ``nothing_carved``.

    In the view mode the diagnostics hold ``view`` for every method: the
    view kept now and at the start, per region and per height band
    (:func:`~urbansolarcarver.view_measure.view_summary`), the view kept
    by the counted points (``counted``, None unless the method is
    ``view_from_height``), and
    ``curve`` (None for the other methods, or when there is nothing to
    decide or no candidate cutoff): ``against`` (``"height_m"`` or
    ``"view_kept"``), at most 64 ``points`` of ``value``, ``view_kept``
    and ``volume_kept`` (the share of the voxels this criterion started
    with that the cut keeps), ``chosen`` (the height or share asked for)
    and ``before_slope_limit`` (true when a slope limit applied, so the
    curve does not include what it removes).  Under ``view_from_height``
    the values are heights from 0 to the highest test point in equal
    steps plus the one asked for, and the view kept is over all test
    points, counted or not; under ``view_kept`` the value is the view
    kept.  Under both rules the stage traces twice, the curve and the
    final mask, each half of its progress.

    For the other weighted modes the diagnostics hold ``performance`` when
    preprocessing wrote its measure (``performance_readout``), a voxel is
    left to decide about and something reaches the test surfaces on an empty
    site: the performance (what still reaches the test surfaces, as a share
    of what an empty site gives them) before and after this criterion's
    carving, the share asked and how it was met, the volume left, and the
    ``curve`` of both over at most 33 cutoffs
    (:func:`~urbansolarcarver.api_core._performance_readout.performance_block`).
    Only ``performance_kept`` carves by it.
    ``performance_curve_key`` beside it says what the curve depends on: the
    next run in the same folder that changes only the threshold reuses the
    curve.

    All threshold statistics, retention counts and smoothing use occupied
    voxels only; the mask is False on empty cells.  With ``carve_above``
    (the default), occupied voxels above a carved run in their column are
    removed as well.  Then, for the score-cutoff methods of the weighted
    modes (or whenever ``max_slope_deg`` is set), columns that rise more
    steeply than ``max_slope_deg`` above their surroundings are cut down
    (:func:`~urbansolarcarver.column_postprocessing.limit_column_slope`); this removes
    some score beyond the fraction, reported as
    ``obstruction_fraction_carved_by_slope_limit``.  ``mask.npy`` is the
    final mask that gets exported.

    After a previous criterion (``after``): in a chain of criteria on one
    voxel grid, each criterion decides only among the voxels the previous
    one kept.  The base of this run is then the occupied voxels that the
    previous criterion's ``mask.npy`` keeps, instead of all occupied voxels:
    smoothing, the threshold statistics, ``carve_fraction``, ``carve_above``
    and the slope limit all act on those voxels, and the mask is never True
    where the previous mask is False.  Both runs must share the grid (max
    volume, context, terrain, voxel size and margin); otherwise a
    StageChainError is raised.  When the previous criterion kept no voxel,
    the mask is empty and the issue ``nothing_left_to_carve`` is reported.
    The manifest then records ``after_manifest`` and ``after_run_id``, and
    the diagnostics ``after_run_id`` and ``voxels_at_start`` (the voxels this
    criterion decides about).

    Score smoothing (``cfg.score_smoothing``):

    Before thresholding, a Gaussian blur can be applied to the continuous
    score volume to smooth resolution-dependent noise.  This produces a
    cleaner binary mask (and carved mesh) at fine voxel sizes.

    * ``None`` (default): auto, ``1.1 × voxel_size`` metres.
    * ``0``: disabled, no smoothing.
    * Positive float: explicit radius (Gaussian sigma) in metres.  Rule of
      thumb: keep close to ``voxel_size`` (1.0–1.2×).  Values above 2×
      ``voxel_size`` over-smooth and round features.

    Only applied to weighted-score modes (irradiance, benefit, daylight,
    radiative_cooling).  Violation-count modes (time-based, tilted_plane)
    are unaffected.

    Parameters
    ----------
    volume : PreprocessingResult | str | Path
        Either the :class:`PreprocessingResult` returned by the previous
        stage, or a path to its output directory / ``manifest.json``.
    cfg : user_config | str | Path
        Validated config or path to config file.
    out_dir : str | Path
        Output directory for this stage; created if it does not exist.
        All artifacts are written directly into it.
    after : ThresholdingResult | str | Path | None
        The previous criterion's :class:`ThresholdingResult`, or a path to
        its thresholding folder / ``manifest.json``; None (default) for a
        first or only criterion, which decides among all occupied voxels.

    Returns
    -------
    ThresholdingResult
        Frozen dataclass carrying the mask path and provenance metadata.

    Persisted artifacts
    -------------------
    ``mask.npy``
        3-D Boolean array (same shape as the voxel grid), True = keep.
    ``scores_compared_with_cutoff.npy``
        3-D float32 array (same shape as the voxel grid): the values the
        cutoff is applied to before the slope limit.  With ``carve_above``
        these are the cutoffs at which each voxel is removed
        (:func:`~urbansolarcarver.column_postprocessing.carve_above_scores`);
        otherwise the scores after score smoothing (the raw scores for the
        violation-count modes, the view height field under
        ``view_from_height``).  A voxel is kept when it is occupied and its
        value is at most the threshold.
    ``view_cells_open.npz``
        The view mode only, when preprocessing stored the empty site's open
        weight per view cell: per cell, its model azimuths
        (``az_low_deg``, ``az_high_deg``, clockwise from +Y, north
        included) and altitudes (``altitude_low_deg``,
        ``altitude_high_deg``) in degrees, its region (``region_of_cell``),
        its open weight on an empty site (``open_empty``) and through the
        final mask (``open_now``), and the run's ``north_deg``; ``kind`` is
        "cells". A run that looks at targets writes ``kind`` "targets" and,
        per target sample, its ``points`` and ``normals`` (S, 3), its drawing
        square ``quads`` (S, 4, 3), both in world coordinates, its target
        (``target_of_sample``) and ``open_empty`` and ``open_now``.
    ``manifest.json``
        ``ThresholdingManifest`` recording a random ``run_id`` (new on every
        run), the mask path, the path of ``scores_compared_with_cutoff.npy``,
        the path and ``run_id`` of the upstream
        preprocessing manifest and, with ``after``, of the previous
        criterion's thresholding manifest (paths relative to the manifest's
        folder), and
        the resolved threshold strategy, score smoothing radius (m) and slope
        limit this run applied.  The
        outputs of an earlier run in *out_dir* are deleted first and the
        manifest is written last, after the diagnostics.
    ``diagnostics/``
        ``diagnostic.json`` (resolved threshold, voxel retention, smoothing
        and carve_above statistics, wall/CPU timings) and, with
        ``cfg.diagnostic_plots``, a score histogram with the threshold line.

    Raises
    ------
    StageChainError
        If the preprocessing manifest cannot be read, *out_dir* is the previous
        criterion's own thresholding folder (with ``after``), the config's mode
        differs from the preprocessing run's, the threshold is
        ``performance_kept`` and that run wrote no performance measure, the
        previous criterion (with ``after``) is missing, was built on another
        grid, or has itself been re-run since its own upstream, or the
        scores or the occupancy
        grid it names are missing or do not match its grid shape (a
        ValueError; the message names the stage to re-run).
    ValueError
        If a non-numeric threshold is used with violation-count scores.
    """
    with stage_context("thresholding") as context:
        conf = _resolve_cfg(cfg)
        # begin_stage deletes the manifest and mask in out_dir, so refuse before it when that folder is the
        # previous criterion's own.
        if after is not None and out_dir is not None:
            if _manifest_path_of(after).parent.resolve() == Path(out_dir).resolve():
                raise StageChainError(
                    f"The output folder {Path(out_dir)} is the previous criterion's thresholding folder; "
                    f"give this criterion its own output folder (--out). The previous output is untouched.")
        earlier = None if out_dir is None else earlier_curve(Path(out_dir))     # read before begin_stage clears the folder
        out_path = begin_stage(out_dir, _THRESHOLDING_OUTPUTS)
        pre = load_upstream(volume, "preprocessing")
        previous = None if after is None else load_upstream(after, "thresholding")
        # The threshold defaults and units differ per mode, and the settings
        # model does not carry the mode. A standalone re-thresholding (CLI,
        # daemon, Grasshopper) can pair a config with scores from a run in
        # another mode, so refuse it here instead of carving with the wrong rule.
        if pre.manifest.mode != conf.mode:
            raise StageChainError(
                f"The scores in {pre.resolve(pre.manifest.scores_path)} come from a "
                f"'{pre.manifest.mode}' run, but the config's mode is '{conf.mode}'. "
                f"Re-run preprocessing or use a config with mode '{pre.manifest.mode}'."
            )
        return _run_thresholding(
            ThresholdingSettings.from_config(conf), RunOptions.from_config(conf),
            pre, out_path, context, previous, earlier)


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


def _run_thresholding(settings: ThresholdingSettings, options: RunOptions, upstream: LoadedManifest,
                      out_path: Path, context: RunContext,
                      previous: LoadedManifest | None = None,
                      earlier: EarlierCurve | None = None) -> ThresholdingResult:
    """The computation of :func:`thresholding`, from its own settings only.

    *upstream* is the loaded preprocessing manifest: its mode and voxel size
    resolve the settings' defaults.  *out_path* is the stage folder, already
    cleared by :func:`begin_stage`.  *previous* is the loaded thresholding
    manifest of the previous criterion, or None.  *earlier* is the
    performance curve the run before left in that folder, or None; it is
    reused when only the threshold changed.
    """
    t0_wall = time.perf_counter()
    t0_cpu = time.process_time()
    pre = upstream
    pre_manifest, pre_manifest_path = pre.manifest, pre.manifest_path
    scores_path = pre.resolve(pre_manifest.scores_path)
    grid_shape = tuple(pre_manifest.shape)
    kind = pre_manifest.scores_kind

    # Load scores and check them against the manifest so a stale or mismatched
    # artifact fails here with a clear message instead of deep in numpy.
    if not scores_path.is_file():
        raise StageChainError(
            f"Scores file not found: {scores_path} (referenced by manifest "
            f"{pre_manifest_path}). Re-run preprocessing."
        )
    raw = np.load(scores_path, allow_pickle=False)
    if raw.ndim == 1:
        raw = raw.reshape(grid_shape)
    elif tuple(raw.shape) != grid_shape:
        raise StageChainError(
            f"Scores array shape {tuple(raw.shape)} does not match the grid shape "
            f"{grid_shape} recorded in {pre_manifest_path}; the scores file and "
            f"manifest are from different runs. Re-run preprocessing."
        )

    # Guard the consumer side too: thresholding can run standalone (CLI,
    # daemon, Grasshopper) on a scores.npy that never went through this
    # process's preprocessing, and `score <= thr` silently carves every
    # NaN voxel.
    warn_score_anomalies(raw, context="thresholding")

    # Only occupied voxels can be kept or carved. Empty cells still hold
    # score (rays cross streets and courtyards), and 60-80% of the total
    # score mass can sit there, so every statistic below is taken over the
    # building alone; otherwise carve_fraction/headtail would depend on how
    # much air the grid happens to contain.
    occ = load_occupancy(pre)
    max_volume = occ
    if previous is not None:
        previous_pre = load_upstream(previous.resolve(previous.manifest.upstream_manifest), "preprocessing")
        _check_same_grid(pre, previous_pre, occ)
        previous_mask_path = previous.resolve(previous.manifest.mask_path)
        if not previous_mask_path.is_file():
            raise StageChainError(
                f"Mask not found: {previous_mask_path} (named by the previous criterion's "
                f"manifest). Re-run thresholding of the previous criterion.")
        # This criterion decides only among the voxels the previous one kept.
        occ = occ & np.load(previous_mask_path, allow_pickle=False).astype(bool)
    nothing_left = previous is not None and not occ.any()
    if nothing_left:
        report_issue(
            "nothing_left_to_carve",
            "thresholding: the previous criterion kept no voxel, so this criterion has nothing to "
            "decide; the mask is empty",
        )
    # The kept volume: its voxels are never carved, and the cutoff is taken over the others (`decide`).
    kept_cells = _kept_voxels(settings.kept_volume_path, pre_manifest.origin, pre_manifest.voxel_size, grid_shape,
                              options.device)
    kept_voxels = np.zeros(grid_shape, dtype=bool) if kept_cells is None else occ & kept_cells
    decide = occ & ~kept_voxels
    all_kept = bool(kept_voxels.any()) and not decide.any()
    if all_kept:
        report_issue(
            "nothing_left_to_decide",
            "thresholding: the kept volume holds every occupied voxel, so there is nothing left to decide; "
            "the mask is the whole maximum volume",
        )
    no_decision = nothing_left or all_kept

    effective = settings.effective_values(pre_manifest.mode, pre_manifest.voxel_size)
    spec = ThresholdSpec.model_validate(effective["threshold"])
    # view_from_height cuts the height field, not the scores: neither is smoothed.
    height_rule = spec.method == "view_from_height"
    raw, _smooth_applied, _smooth_radius_m, _sigma_voxels = _apply_score_smoothing(
        raw, kind, pre_manifest.voxel_size, 0.0 if height_rule else settings.score_smoothing, occ=occ
    )

    scores = raw.astype(np.float32, copy=False)
    occ_scores = scores[occ]
    decided_scores = scores[decide]
    # The values the cutoff is compared with: the scores, or under view_from_height the height field.
    cut_values = _load_view_heights(pre, grid_shape) if height_rule else scores.reshape(grid_shape)
    if kind == "violation_count" and spec.method != "cutoff":
        raise ValueError(
            f"Scores in {scores_path} are violation counts (preprocessing mode "
            f"'{pre_manifest.mode}'), but the config requests threshold method "
            f"'{spec.method}'. Use a numeric threshold (a raw-score cutoff) "
            f"or match the config mode to the preprocessing run."
        )
    # With carve_above, each voxel goes at the cutoff of the lowest
    # carved run below it; comparing that value with the cutoff gives the
    # mask after carve_above, and lets carve_fraction count what it removes.
    # With no voxel left to decide about there is nothing to resolve a cutoff
    # from or to carve: the mask stays empty.
    # A kept voxel never starts a carved run: its score is -inf for the column scan.
    carve_above = effective["carve_above"] and not no_decision
    run_scores = cut_values
    if kept_voxels.any():
        run_scores = np.where(kept_voxels, np.float32(-np.inf), run_scores)
    removal_scores = (carve_above_scores(run_scores, occ, effective["carve_above_min_consecutive"])
                      if carve_above else None)
    decided_removal_scores = None if removal_scores is None else removal_scores[decide]
    max_slope = effective["max_slope_deg"]

    def mask_at(cutoff: float) -> _Masks:
        """The mask a cutoff gives: the comparison with the cutoff, then carve_above, then the slope limit.

        Empty cells are False: there is nothing to keep. Column post-processing belongs to the mask, so that mask.npy
        and the retention reported below describe the envelope that gets exported. The slope limit turns cliffs and
        spires left by per-voxel cutoffs into ramps.
        """
        by_cutoff = (occ if all_kept else occ & (cut_values <= cutoff)) | kept_voxels
        before_slope = (occ & (removal_scores <= cutoff)) | kept_voxels if carve_above else by_cutoff
        final = before_slope
        if max_slope is not None and not no_decision:
            final = limit_column_slope(before_slope, occ, max_slope) | kept_voxels
        return _Masks(by_cutoff, before_slope, final)

    # The values the cutoff is applied to, for tools that show the cutoff
    # against them (the UI histogram). Saved before the slope limit, which
    # removes voxels without looking at scores.
    compared_with_cutoff = (cut_values if removal_scores is None
                            else removal_scores).astype(np.float32, copy=False)
    compared_with_cutoff_path = out_path / "scores_compared_with_cutoff.npy"
    np.save(compared_with_cutoff_path, compared_with_cutoff, allow_pickle=False)
    points_top_m = pre_manifest.view_points_top_m

    # The view mode measures the view kept for every method. Under the two view rules one trace gives the view kept at
    # every candidate cutoff (the curve) and the view at the start; view_kept reads its cutoff from it.
    view_measure = _load_view_measure(pre) if pre_manifest.mode == "view" else None
    curve_rule = view_measure is not None and spec.method in ("view_kept", "view_from_height")
    last_units = [0]

    def half_of_progress(half: int):
        """Under the two view rules, the progress of the curve trace (*half* 0) or the final measuring trace (1): one
        half of the stage each, never lower than a report already made. The other methods keep each trace's own."""
        if not curve_rule:
            return None

        def report(share):
            last_units[0] = max(last_units[0], int(_PROGRESS_UNITS * (half + share) / 2))
            report_progress(last_units[0], _PROGRESS_UNITS)
        return report

    candidates = np.zeros(0, dtype=np.float32)
    histogram = curve_heights = None
    if view_measure is not None:
        # Preprocessing measured the empty site; a measure written before it did is measured here, silently under the
        # two rules so that their bar does not restart.
        open_empty = (view_measure.open_empty if view_measure.open_empty is not None
                      else view_measure.open_weight(np.zeros(grid_shape, dtype=np.uint8), device=options.device,
                                                    progress=(lambda share: None) if curve_rule else None))
        open_empty_total = float(open_empty.sum())
        if curve_rule and not no_decision and open_empty_total > 0.0:
            if height_rule:
                # A height h keeps the voxels at or below the float32 just below it.
                curve_heights = _curve_heights(points_top_m, float(spec.value))
                candidates = np.nextafter(curve_heights.astype(np.float32), np.float32(-np.inf))
            else:
                candidates = candidate_cutoffs(compared_with_cutoff[decide])
        if candidates.size:
            # The field the cut compares; a voxel of the kept volume is never carved, so its sight lines never open.
            field = np.where(kept_voxels, np.float32(-np.inf), compared_with_cutoff)
            histogram, open_start = view_measure.open_curve(
                bins_of(field, occ, candidates), len(candidates) + 1, device=options.device,
                progress=half_of_progress(0))
            view_kept_at = view_kept_per_candidate(histogram, open_empty_total)
            volume_kept_at = volume_kept_per_candidate(field, occ, candidates)
        else:
            open_start = view_measure.open_weight(occ, device=options.device, progress=half_of_progress(0))
    # Under either view rule, no test point that sees a region on an empty site leaves no view to keep.
    no_open_rays = curve_rule and not no_decision and open_empty_total <= 0.0
    if no_open_rays:
        if view_measure.targets is not None:
            message = ("thresholding: no test point sees any view target on an empty site, so there is no view to "
                       "keep. Nothing is carved. Check the side the targets' faces face.")
        else:
            message = ("thresholding: no test point sees any view region on an empty site, so there is no view to "
                       "keep. Nothing is carved. A test surface facing up sees no region below the horizon.")
        report_issue("view_no_open_rays", message)

    # The other weighted modes measure the performance: its curve comes before the cutoff, which performance_kept reads from it.
    measure = curve_of_performance = performance_key = None
    keeps_performance = spec.method == "performance_kept"
    if kind == "weighted_sum" and pre_manifest.mode != "view" and decide.any():
        measure = _load_performance_measure(pre)
        if keeps_performance and measure is None:
            raise StageChainError(
                f"The preprocessing run {pre_manifest_path} wrote no performance measure (performance_readout was off, or the "
                f"run is from an earlier version); the threshold 'performance_kept' needs it. Re-run preprocessing with "
                f"performance_readout on, or give a numeric threshold.")
    performance_part = parts_of(lambda share: report_progress(int(_PROGRESS_UNITS * share), _PROGRESS_UNITS))
    if measure is not None:
        performance_key = curve_key(
            preprocessing_run_id=pre_manifest.run_id, after_run_id=None if previous is None else previous.manifest.run_id,
            effective_values=effective, kept_volume_path=settings.kept_volume_path)
        reused = earlier if earlier is not None and earlier.key == performance_key else None
        curve_part = _PERFORMANCE_CURVE_PART if reused is None else 0.0
        curve_of_performance = performance_curve(
            measure, received=occ, decide=decide, compared=compared_with_cutoff, mask_at=mask_at, device=options.device,
            progress=performance_part(0.0, curve_part), earlier=reused)
    # Under performance_kept, nothing that reaches the test surfaces on an empty site leaves no performance to keep.
    no_performance = keeps_performance and measure is not None and curve_of_performance is None
    if no_performance:
        report_issue(
            "performance_no_open_rays",
            "thresholding: nothing reaches the test surfaces on an empty site, so there is no performance to keep. "
            "No score is cut.",
        )
    taken = None                # the cutoff taken with the figures of its final mask, when there is a performance curve

    chosen_index = None         # the candidate whose cutoff is taken
    share_not_reached = False   # view_kept: no cutoff keeps the share asked for (view_kept_not_reached is reported)
    if no_decision:
        thr_val = 0.0
    elif keeps_performance and curve_of_performance is None:
        thr_val = cutoff_carving_nothing(compared_with_cutoff[decide])
    elif keeps_performance:
        taken = cutoff_keeping(float(spec.value), curve_of_performance, measure, mask_at, device=options.device,
                               progress=performance_part(curve_part, 1.0))
        thr_val = taken.cutoff
        if taken.outcome == "not_reached":
            most = taken.open_now / float(measure.open_empty.sum())
            asked = f"{100 * float(spec.value):.1f}"
            in_the_way = (" The kept volume holds voxels that stand in the way and are never carved." if kept_voxels.any()
                          else "")
            report_issue(
                "performance_kept_not_reached",
                f"thresholding: the performance is {_percent_below(most, float(asked))}% at most, less than the {asked}% "
                f"asked for. The result carves the least that keeps this much.{in_the_way}",
            )
    elif spec.method == "view_kept":
        target = float(spec.value)
        decided_values = compared_with_cutoff[decide]
        finite = decided_values[np.isfinite(decided_values)]
        # The cutoff that carves nothing: every decided voxel with a finite value is at or below it.
        carve_nothing = max(float(finite.max()), 0.0) if finite.size else 0.0
        # The view kept with nothing carved: the sub-rays that cross no occupied voxel.
        kept_without_carving = (float(histogram[-1]) if histogram is not None
                                else float(open_start.sum())) / max(open_empty_total, 1e-300)
        reaching = (np.nonzero(view_kept_at >= target - _VIEW_KEPT_TOLERANCE)[0] if candidates.size
                    else np.zeros(0, dtype=np.int64))
        thr_val = carve_nothing
        if no_open_rays:
            pass        # reported above: the cutoff carves nothing
        elif kept_without_carving >= target - _VIEW_KEPT_TOLERANCE:
            chosen_index = len(candidates) - 1 if candidates.size else None
        elif reaching.size:
            # The view kept falls as the cutoff rises: the largest cutoff that reaches the target carves least.
            chosen_index = int(reaching[-1])
            thr_val = float(candidates[chosen_index])
        else:
            share_not_reached = True
            most = float(view_kept_at[0]) if candidates.size else kept_without_carving
            report_issue(
                "view_kept_not_reached",
                f"thresholding: the view kept is {100 * most:.1f}% at most, less than the {100 * target:.1f}% asked for. "
                "The result carves the least that keeps this much.",
            )
            if candidates.size and most > kept_without_carving + _VIEW_KEPT_TOLERANCE:
                # Of the cutoffs that keep the most view, the largest carves least: no voxel is carved that opens nothing.
                chosen_index = int(np.nonzero(view_kept_at >= most - _VIEW_KEPT_TOLERANCE)[0][-1])
                thr_val = float(candidates[chosen_index])
            elif candidates.size:
                chosen_index = len(candidates) - 1      # carving opens no view: nothing is carved
    elif height_rule:
        # A voxel is kept when its height is below the one asked for: the largest float32 below it is the cutoff of
        # the "kept when at or below" comparison.
        thr_val = float(np.nextafter(np.float32(spec.value), np.float32(-np.inf)))
    else:
        thr_val = _resolve_threshold(decided_scores, spec, decided_removal_scores)

    # The curve for the results: view kept and volume kept against the height (every height of the curve) or against
    # the view kept (a thinning of the candidates, the one taken among them, in ascending view kept).
    curve = None
    if histogram is not None:
        if height_rule:
            picked, values = np.arange(len(candidates)), curve_heights
        else:
            picked, values = _thinned(len(candidates), chosen_index)[::-1], view_kept_at
        curve = {
            "against": "height_m" if height_rule else "view_kept",
            "points": [{"value": float(values[i]), "view_kept": float(view_kept_at[i]),
                        "volume_kept": float(volume_kept_at[i])} for i in picked],
            "chosen": float(spec.value),
            "before_slope_limit": max_slope is not None,
        }

    above_points = height_rule and points_top_m is not None and float(spec.value) > points_top_m
    if above_points:
        report_issue(
            "view_height_above_points",
            f"thresholding: views are to be kept from {float(spec.value):g} m up, above the highest test point "
            f"({points_top_m:g} m above the lowest), so no test point is counted and no voxel is carved for the views.",
        )
    if curve_of_performance is not None and taken is None:
        taken = figures_at(thr_val, curve_of_performance, measure, mask_at, device=options.device,
                           progress=performance_part(curve_part, 1.0))
    masks = mask_at(thr_val)
    mask = masks.by_cutoff
    if no_decision or above_points or no_open_rays or no_performance:
        pass    # already reported
    elif share_not_reached and (mask & decide).sum() == decide.sum():
        pass    # view_kept_not_reached says it: the view is not "already kept"
    elif taken is not None and taken.outcome == "not_reached":
        pass    # performance_kept_not_reached says it, also when every voxel is carved: the performance asked is not kept
    elif keeps_performance and (mask & decide).sum() == decide.sum():
        pass    # the performance block says it: the share asked is already there
    elif (mask & decide).sum() == decide.sum():
        if spec.method == "view_kept":
            message = (f"The view asked for is already kept without carving: "
                       f"{100 * float(open_start.sum()) / max(float(open_empty.sum()), 1e-30):.0f}% of the view is kept.")
        elif height_rule:
            # With a kept volume, voxels may stand on the sight lines and stay (view_counted_points_lose_view says so)
            which = "No voxel this criterion decides stands" if kept_voxels.any() else "No voxel stands"
            message = (f"{which} on a sight line of the test points from {float(spec.value):g} m up, so "
                       f"nothing is carved.")
        else:
            message = (f"Thresholding produced an all-True mask (nothing carved). Threshold value {thr_val:.4g} "
                       f"may be too high.")
        report_issue("nothing_carved", message)
    elif not ((masks.final if height_rule or keeps_performance else mask) & decide).any():
        # Under the height rule and performance_kept the envelope is what the user gets, after carve-above and the slope
        # limit; the other methods report the cut of the cutoff itself.
        if spec.method == "view_kept" and mask.any():
            # Voxels this criterion does not decide (a kept volume, another criterion's) stay
            message = ("Keeping the view asked for carves every voxel this criterion decides. "
                       "Only the voxels it does not decide are kept.")
        elif spec.method == "view_kept":
            message = "Keeping the view asked for removes the whole volume. Every voxel is carved."
        elif keeps_performance:
            message = "Keeping the performance asked for carves every voxel this criterion decides."
        elif height_rule:
            message = (f"Keeping every view from {float(spec.value):g} m up removes the whole volume. "
                       f"Every voxel is carved. A greater height counts fewer test points and keeps more.")
        else:
            message = (f"Thresholding produced an all-False mask (everything carved). Threshold value {thr_val:.4g} "
                       f"may be too low.")
        report_issue("everything_carved", message)
    carve_above_removed = int(masks.by_cutoff.sum()) - int(masks.before_slope.sum()) if carve_above else 0
    mask_before_slope, mask = masks.before_slope, masks.final
    slope_removed = int(mask_before_slope.sum()) - int(mask.sum())
    view = None
    # The final measure also gives the open weight per view cell, kept beside the mask when preprocessing stored the
    # empty site's and north; a measure written before it did gives no cell file.
    with_cells = (view_measure is not None and view_measure.open_empty_of_cell is not None
                  and view_measure.north_deg is not None)
    open_now_of_cell = None
    if view_measure is not None:
        if np.array_equal(mask, occ):
            open_now = open_start
            if with_cells:
                _, open_now_of_cell = view_measure.open_by_cell(mask, device=options.device,
                                                                progress=half_of_progress(1))
        else:
            open_now, open_now_of_cell = view_measure.open_by_cell(mask, device=options.device,
                                                                   progress=half_of_progress(1))
        if curve_rule:
            report_progress(_PROGRESS_UNITS, _PROGRESS_UNITS)     # the end, also when the final trace was not needed
        view = view_summary(open_empty, open_start, open_now, view_measure.points[:, 2], view_measure.region_names,
                            counted_from_m=float(spec.value) if height_rule else None)
        view["curve"] = curve
        if view_measure.targets is not None:
            # The "regions" of the summary are the targets, its view the target surface seen.
            view["looks_at"] = "targets"
        counted_kept = None if view["counted"] is None else view["counted"]["view_kept"]
        if counted_kept is not None and counted_kept < 1.0 - _COUNTED_VIEW_TOLERANCE:
            report_issue(
                "view_counted_points_lose_view",
                f"thresholding: the test points from {float(spec.value):g} m up keep {_percent_short_of_all(counted_kept)}% "
                f"of their view, not all of it. The kept volume holds voxels on their sight lines, and these are "
                f"never carved.",
            )

    performance = None
    if taken is not None:
        performance = performance_block(
            measure, curve_of_performance, taken, asked=float(spec.value) if keeps_performance else None,
            max_volume=max_volume, received=occ, decide=decide, compared=compared_with_cutoff,
            scores=scores.reshape(grid_shape), slope_limit_voxels=slope_removed)

    mask_path = out_path / "mask.npy"
    np.save(mask_path, mask, allow_pickle=False)
    view_cells_open_path = None
    if with_cells:
        view_cells_open_path = out_path / "view_cells_open.npz"
        _save_view_cells_open(view_cells_open_path, view_measure, open_now_of_cell)

    # Per-stage diagnostics
    diag_dir = ensure_diag(out_path)
    nn = occ_scores
    occupied = int(occ.sum())
    kept = int(mask.sum())
    removed = occupied - kept
    threshold_method = spec.method
    # Under view_from_height the value reported is the height asked for, in metres; the float32 just below it is the
    # cutoff of the comparison only.
    reported_value = float(spec.value) if height_rule else float(thr_val)
    summary = {
        "threshold_method": threshold_method,
        "threshold_value": reported_value,
        "voxels_grid": int(np.prod(grid_shape)),
        "voxels_occupied": occupied,
        # The occupied voxels of the maximum volume, which the volumes of the performance block are shares of.
        "voxels_max_volume": int(max_volume.sum()),
        "voxels_kept": kept,
        "voxels_removed": removed,
        "retention_pct": round(100.0 * kept / max(occupied, 1), 2),
        "mask_shape": [int(x) for x in grid_shape],
        "upstream_run_id": pre_manifest.run_id,
        "after_run_id": None if previous is None else previous.manifest.run_id,
        # The occupied voxels this criterion decides about (the ones the previous criterion kept).
        "voxels_at_start": occupied,
        "carve_above_applied": carve_above,
        "carve_above_min_consecutive": effective["carve_above_min_consecutive"] if carve_above else None,
        "carve_above_extra_voxels_removed": carve_above_removed,
        "max_slope_deg": max_slope,
        "slope_limit_extra_voxels_removed": slope_removed,
        "score_smooth_applied": _smooth_applied,
        "score_smoothing_m": _smooth_radius_m,
        "score_smoothing_sigma_voxels": _sigma_voxels,
        # The voxels the kept volume held (never carved) and the ones decided; None without a kept volume.
        "kept_volume": None if kept_cells is None else {
            "path": settings.kept_volume_path,
            "voxels": int(kept_voxels.sum()),
            "volume_m3": float(kept_voxels.sum()) * float(pre_manifest.voxel_size) ** 3,
            "score_mass_share": round(float(scores[kept_voxels].sum()) / max(float(occ_scores.sum()), 1e-30), 4),
            "decided_voxels": int(decide.sum()),
            "decided_voxels_kept": int((mask & decide).sum()),
            "decided_volume_m3": float(decide.sum()) * float(pre_manifest.voxel_size) ** 3,
            "decided_volume_kept_m3": float((mask & decide).sum()) * float(pre_manifest.voxel_size) ** 3,
        },
        # Scores the threshold was compared with: occupied voxels only, after
        # score smoothing when it is applied.
        "occupied_score_stats": score_statistics(nn, detailed=options.diagnostics),
    }
    if view is not None:
        # The view kept now, at the start and per region and height band, and the curve of the two view rules.
        summary["view"] = view
    if performance is not None:
        summary["performance"] = performance
        summary["performance_curve_key"] = performance_key
    # The scores' share removed, with the units from the mode registry
    weight_unit, score_unit = MODES[pre_manifest.mode].weight_unit, MODES[pre_manifest.mode].score_unit
    summary["score_unit"] = score_unit
    # Load patch weights if available
    pw_path = pre_manifest.patch_weights_path
    n_samples = pre_manifest.sample_point_count
    if pw_path and pre.resolve(pw_path).is_file():
        patch_weights = np.load(pre.resolve(pw_path), allow_pickle=False)
        total_weight = float(patch_weights.sum())
        summary["total_patch_weight"] = total_weight
        summary["weight_unit"] = weight_unit
        # Obstruction removed: score mass of carved voxels / building score mass
        carved_mask = ~mask[occ]  # aligned with nn (occupied voxels)
        score_mass_carved = float(nn[carved_mask].sum())
        score_mass_total = float(nn.sum())
        if score_mass_total > 0:
            summary["obstruction_fraction_carved"] = round(score_mass_carved / score_mass_total, 4)
            by_slope = float(nn[mask_before_slope[occ] & ~mask[occ]].sum())
            summary["obstruction_fraction_carved_by_slope_limit"] = round(
                by_slope / score_mass_total, 4)
        if n_samples and n_samples > 0:
            # Score mass divided by the number of sample points
            summary["mean_obstruction_per_sample"] = round(score_mass_total / n_samples, 2)
            summary["mean_obstruction_carved_per_sample"] = round(score_mass_carved / n_samples, 2)
            summary["sample_point_count"] = n_samples

    # One diagnostic file per stage; the writer also draws the histogram
    # with the threshold line when diagnostic plots are enabled.
    summary["timings"] = {
        "wall_seconds": float(time.perf_counter() - t0_wall),
        "cpu_seconds": float(time.process_time() - t0_cpu),
    }
    write_thresholding_diagnostics(
        summary, diag_dir,
        ThresholdingPlotInputs(
            # Under view_from_height the line marks a height, so the histogram is of the heights it cut.
            occupied_scores=cut_values[occ] if height_rule else nn, threshold_value=reported_value,
            method=threshold_method, score_unit="m" if height_rule else score_unit),
        options.diagnostic_plots and not nothing_left,
    )

    # Manifest last (see begin_stage at the start).
    run_id = new_run_id()
    commit_manifest(out_path, ThresholdingManifest(
        run_id=run_id,
        mask_path=stored_path(mask_path, out_path),
        scores_compared_with_cutoff_path=stored_path(compared_with_cutoff_path, out_path),
        upstream_manifest=stored_path(pre_manifest_path, out_path),
        upstream_run_id=pre_manifest.run_id,
        resolved_threshold=spec,
        score_smoothing_m=_smooth_radius_m,
        max_slope_deg=max_slope,
        after_manifest=None if previous is None else stored_path(previous.manifest_path, out_path),
        after_run_id=None if previous is None else previous.manifest.run_id,
        kept_volume_path=settings.kept_volume_path if kept_cells is not None else None,
        view_cells_open_path=stored_path(view_cells_open_path, out_path) if view_cells_open_path else None,
    ))

    return ThresholdingResult(
        out_dir=out_path,
        mask_path=mask_path,
        run_id=run_id,
        upstream_run_id=pre_manifest.run_id,
        upstream_manifest=pre_manifest_path,
        threshold_method=threshold_method,
        threshold_value=reported_value,
        voxels_kept=kept,
        voxels_removed=removed,
        retention_pct=round(100.0 * kept / max(occupied, 1), 2),
        issues=context.issues_of("thresholding"),
        performance=None if performance is None else performance["performance"],
        volume=None if performance is None else performance["volume"],
    )