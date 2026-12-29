"""Thresholding stage: decide which voxels to carve from their scores.

Reads the preprocessing scores, optionally smooths them, applies the threshold (``performance_kept``, which keeps a share
of what an empty site gives the test surfaces, a number, or in the view mode ``view_from_height``, which cuts the view height
field, or ``view_kept``) together with ``carve_above`` and the slope limit, and writes the kept voxels to ``mask.npy``. With
``after`` (the previous criterion's result) it decides only among the voxels that criterion kept. It can be re-run with other
threshold settings without tracing the rays again.
"""
from __future__ import annotations
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Optional, Union, overload
import numpy as np
from ..load_config import user_config
from ..errors import StageChainError
from ..pydantic_schemas import ThresholdingManifest, ThresholdSpec
from ..run_context import Issue, RunContext, report_issue, report_progress, stage_context
from ..performance_measure import PerformanceMeasure
from ..view_curve import bins_of, candidate_cutoffs, view_kept_per_candidate, volume_kept_per_candidate
from ..view_measure import ViewMeasure, view_summary
from ..stage_settings import RunOptions, ThresholdingSettings
from ._performance_readout import (
    EarlierCurve, Taken, curve_key, cutoff_carving_nothing, cutoff_keeping, earlier_curve, figures_at, parts_of,
    performance_block, performance_curve,
)
from ._util import _resolve_cfg, asked_percent, ensure_diag, percent_below
from ._stage_io import (
    LoadedManifest, _manifest_path_of, begin_stage, commit_manifest, load_upstream, new_run_id, stored_path,
)
from ._diagnostics import ThresholdingPlotInputs, write_thresholding_diagnostics
from ._threshold_shared import (
    PROGRESS_UNITS, Carving, Criterion, Masking, Masks, Voxels, apply_score_smoothing, carve_at_cutoff, carves_everything,
    carves_nothing, load_scores, load_voxels, run_summary, warn_of_cutoff,
)

if TYPE_CHECKING:
    from .preprocessing import PreprocessingResult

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

# The view kept counts as reached within this much: the open weights are summed in varying order.
_VIEW_KEPT_TOLERANCE = 1e-9
# Under view_from_height the counted test points keep their whole view within this much.
_COUNTED_VIEW_TOLERANCE = 1e-6
# The part of a new performance curve in the stage's progress; the traces of the final masks have the rest (about their times
# on the district example).
_PERFORMANCE_CURVE_PART = 0.75
# The most points of the curve the results give.
_CURVE_POINTS = 64


def _percent_short_of_all(share: float) -> str:
    """*share* (below 1) as a percentage with one decimal, or with as many more as it takes not to read 100."""
    return percent_below(share, 100.0)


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
    * ``performance_kept`` (default for the weighted modes but the view
      mode): the least carving after which the test surfaces keep the given
      share of what reaches them on an empty site, in the mode's check
      metric.  The performance at up to 33 candidate cutoffs gives the
      cutoff, searched between two of them with at most six readings, each
      at the score of a voxel that lies between them and measured on its
      final mask, the slope limit included
      (:func:`~urbansolarcarver.api_core._performance_readout.cutoff_keeping`):
      the share reached is short of the one asked by 0.1 point at most, and
      the search ends once it is at most 0.2 point above it, or when no
      score is left between the two ends.
      When the least carving already keeps the share, no score is cut, which
      the ``outcome`` of the ``performance`` block says (``already_there``).
      When no cutoff keeps it, the one that keeps the most and carves least
      is taken (``performance_kept_not_reached``).  When nothing reaches the
      test surfaces on an empty site, no score is cut
      (``performance_no_open_rays``).  The slope limit acts in every case.
      The rule needs the performance measure that preprocessing writes under
      ``performance_readout``.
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
    some score beyond the cutoff's, reported as
    ``obstruction_fraction_carved_by_slope_limit``.  ``mask.npy`` is the
    final mask that gets exported.

    After a previous criterion (``after``): in a chain of criteria on one
    voxel grid, each criterion decides only among the voxels the previous
    one kept.  The base of this run is then the occupied voxels that the
    previous criterion's ``mask.npy`` keeps, instead of all occupied voxels:
    smoothing, the threshold and its statistics, ``carve_above`` and the
    slope limit all act on those voxels, and the mask is never True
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
        # Python) can pair a config with scores from a run in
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
    t0_wall, t0_cpu = time.perf_counter(), time.process_time()
    pre = upstream.manifest
    raw = load_scores(upstream)
    voxels = load_voxels(upstream, previous, settings, options)

    effective = settings.effective_values(pre.mode, pre.voxel_size)
    threshold = ThresholdSpec.model_validate(effective["threshold"])
    if pre.scores_kind == "violation_count" and threshold.method != "cutoff":
        raise ValueError(
            f"Scores in {upstream.resolve(pre.scores_path)} are violation counts (preprocessing mode "
            f"'{pre.mode}'), but the config requests threshold method "
            f"'{threshold.method}'. Use a numeric threshold (a raw-score cutoff) "
            f"or match the config mode to the preprocessing run."
        )
    # view_from_height cuts a field of heights, not the scores: then neither is smoothed.
    heights = _load_view_heights(upstream, tuple(pre.shape)) if threshold.method == "view_from_height" else None
    scores, smoothing = apply_score_smoothing(
        raw, pre.scores_kind, pre.voxel_size, settings.score_smoothing if heights is None else 0.0, voxels.received)
    scores = scores.astype(np.float32, copy=False)
    masking = Masking.of(voxels, scores if heights is None else heights, effective)
    # For tools that show the cutoff against the values it is applied to (the histogram of the app).
    compared_path = out_path / "scores_compared_with_cutoff.npy"
    np.save(compared_path, masking.compared, allow_pickle=False)

    criterion = Criterion(upstream, previous, settings, options, effective, threshold, voxels, masking, out_path)
    if pre.mode == "view":
        carving = _carve_view(criterion)
    elif pre.scores_kind == "weighted_sum":
        carving = _carve_weighted(criterion, earlier)
    else:
        carving = carve_at_cutoff(criterion)

    mask_path = out_path / "mask.npy"
    np.save(mask_path, carving.masks.final, allow_pickle=False)
    summary = run_summary(criterion, scores, smoothing, carving)
    summary["timings"] = {
        "wall_seconds": float(time.perf_counter() - t0_wall),
        "cpu_seconds": float(time.process_time() - t0_cpu),
    }
    # One diagnostic file per stage; the writer also draws the histogram
    # with the threshold line when diagnostic plots are enabled.
    write_thresholding_diagnostics(
        summary, ensure_diag(out_path),
        ThresholdingPlotInputs(
            occupied_scores=masking.values[voxels.received], threshold_value=carving.value, method=threshold.method,
            score_unit=carving.value_unit or summary["score_unit"]),
        options.diagnostic_plots and not voxels.nothing_left,
    )

    # Manifest last (see begin_stage at the start).
    run_id = new_run_id()
    commit_manifest(out_path, ThresholdingManifest(
        run_id=run_id,
        mask_path=stored_path(mask_path, out_path),
        scores_compared_with_cutoff_path=stored_path(compared_path, out_path),
        upstream_manifest=stored_path(upstream.manifest_path, out_path),
        upstream_run_id=pre.run_id,
        resolved_threshold=threshold,
        score_smoothing_m=smoothing.radius_m,
        max_slope_deg=masking.max_slope_deg,
        after_manifest=None if previous is None else stored_path(previous.manifest_path, out_path),
        after_run_id=None if previous is None else previous.manifest.run_id,
        kept_volume_path=settings.kept_volume_path if voxels.has_kept_volume else None,
        view_cells_open_path=(None if carving.view_cells_open_path is None
                              else stored_path(carving.view_cells_open_path, out_path)),
    ))

    return ThresholdingResult(
        out_dir=out_path,
        mask_path=mask_path,
        run_id=run_id,
        upstream_run_id=pre.run_id,
        upstream_manifest=upstream.manifest_path,
        threshold_method=threshold.method,
        threshold_value=carving.value,
        voxels_kept=summary["voxels_kept"],
        voxels_removed=summary["voxels_removed"],
        retention_pct=summary["retention_pct"],
        issues=context.issues_of("thresholding"),
        performance=carving.performance,
        volume=carving.volume,
    )


def _carve_view(criterion: Criterion) -> Carving:
    """The carving of a view criterion under any of its rules, and the view it keeps."""
    pre, options, spec, voxels, masking = (
        criterion.pre, criterion.options, criterion.threshold, criterion.voxels, criterion.masking)
    pre_manifest, grid_shape = pre.manifest, tuple(pre.manifest.shape)
    occ, kept_voxels, decide = voxels.received, voxels.protected, voxels.decide
    no_decision, compared_with_cutoff = voxels.nothing_to_decide, masking.compared
    max_slope = masking.max_slope_deg
    height_rule = spec.method == "view_from_height"
    points_top_m = pre_manifest.view_points_top_m

    # The view mode measures the view kept for every method. Under the two view rules one trace gives the view kept at
    # every candidate cutoff (the curve) and the view at the start; view_kept reads its cutoff from it.
    view_measure = _load_view_measure(pre)
    curve_rule = spec.method in ("view_kept", "view_from_height")
    last_units = [0]

    def half_of_progress(half: int):
        """Under the two view rules, the progress of the curve trace (*half* 0) or the final measuring trace (1): one
        half of the stage each, never lower than a report already made. The other methods keep each trace's own."""
        if not curve_rule:
            return None

        def report(share):
            last_units[0] = max(last_units[0], int(PROGRESS_UNITS * (half + share) / 2))
            report_progress(last_units[0], PROGRESS_UNITS)
        return report

    candidates = np.zeros(0, dtype=np.float32)
    histogram = curve_heights = None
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
            report_issue(
                "view_no_open_rays",
                "thresholding: no test point sees any view target on an empty site, so there is no view to "
                "keep. Nothing is carved. Check the side the targets' faces face.",
                looking_at="targets")
        else:
            report_issue(
                "view_no_open_rays",
                "thresholding: no test point sees any view region on an empty site, so there is no view to "
                "keep. Nothing is carved. A test surface facing up sees no region below the horizon.",
                looking_at="regions")

    chosen_index = None         # the candidate whose cutoff is taken
    share_not_reached = False   # view_kept: no cutoff keeps the share asked for (view_kept_not_reached is reported)
    if no_decision:
        thr_val = 0.0
    elif spec.method == "view_kept":
        target = float(spec.value)
        decided_values = compared_with_cutoff[decide]
        # The view kept with nothing carved: the sub-rays that cross no occupied voxel.
        kept_without_carving = (float(histogram[-1]) if histogram is not None
                                else float(open_start.sum())) / max(open_empty_total, 1e-300)
        reaching = (np.nonzero(view_kept_at >= target - _VIEW_KEPT_TOLERANCE)[0] if candidates.size
                    else np.zeros(0, dtype=np.int64))
        thr_val = cutoff_carving_nothing(decided_values)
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
                most_percent=f"{100 * most:.1f}",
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
        thr_val = float(spec.value)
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
            from_height_m=f"{float(spec.value):g}", highest_point_m=f"{points_top_m:g}",
        )
    masks = masking.at(thr_val)
    if no_decision or above_points or no_open_rays:
        pass    # already reported
    elif not curve_rule:
        warn_of_cutoff(thr_val, masks, voxels)
    elif carves_nothing(masks.by_cutoff, voxels):
        if share_not_reached:
            pass    # view_kept_not_reached says it: the view is not "already kept"
        elif spec.method == "view_kept":
            report_issue(
                "nothing_carved",
                f"The view asked for is already kept without carving: "
                f"{100 * float(open_start.sum()) / max(float(open_empty.sum()), 1e-30):.0f}% of the view is kept.",
                rule="view_kept")
        else:
            # With a kept volume, voxels may stand on the sight lines and stay (view_counted_points_lose_view says so)
            beside_kept_volume = bool(kept_voxels.any())
            which = "No voxel this criterion decides stands" if beside_kept_volume else "No voxel stands"
            report_issue(
                "nothing_carved",
                f"{which} on a sight line of the test points from {float(spec.value):g} m up, so "
                f"nothing is carved.",
                rule="view_from_height", from_height_m=f"{float(spec.value):g}", beside_kept_volume=beside_kept_volume)
    # Under the height rule the envelope is what the user gets, after carve-above and the slope limit; the share rule reports
    # the cut of the cutoff itself.
    elif carves_everything(masks.final if height_rule else masks.by_cutoff, voxels):
        if spec.method == "view_kept" and masks.by_cutoff.any():
            # Voxels this criterion does not decide (a kept volume, another criterion's) stay
            report_issue(
                "everything_carved",
                "Keeping the view asked for carves every voxel this criterion decides. "
                "Only the voxels it does not decide are kept.",
                rule="view_kept", others_remain=True)
        elif spec.method == "view_kept":
            report_issue(
                "everything_carved",
                "Keeping the view asked for removes the whole volume. Every voxel is carved.",
                rule="view_kept", others_remain=False)
        else:
            report_issue(
                "everything_carved",
                f"Keeping every view from {float(spec.value):g} m up removes the whole volume. "
                f"Every voxel is carved. A greater height counts fewer test points and keeps more.",
                rule="view_from_height", from_height_m=f"{float(spec.value):g}")
    mask = masks.final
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
            report_progress(PROGRESS_UNITS, PROGRESS_UNITS)     # the end, also when the final trace was not needed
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
                from_height_m=f"{float(spec.value):g}", kept_percent=_percent_short_of_all(counted_kept),
            )

    view_cells_open_path = None
    if with_cells:
        view_cells_open_path = criterion.out_path / "view_cells_open.npz"
        _save_view_cells_open(view_cells_open_path, view_measure, open_now_of_cell)

    return Carving(
        # Under view_from_height the value reported is the height asked for, in metres; the float32 just below it is the
        # cutoff of the comparison only.
        value=float(spec.value) if height_rule else float(thr_val), masks=masks, value_unit="m" if height_rule else None,
        # The view kept now, at the start and per region and height band, and the curve of the two view rules.
        summary={"view": view}, view_cells_open_path=view_cells_open_path)


def _carve_weighted(criterion: Criterion, earlier: EarlierCurve | None) -> Carving:
    """The carving of a weighted criterion, at a cutoff or at the one that keeps the performance asked, and the performance it
    keeps when preprocessing wrote the measure. *earlier* is the curve the run before left in the folder, or None."""
    voxels, masking, options = criterion.voxels, criterion.masking, criterion.options
    if voxels.nothing_to_decide:
        return Carving(0.0, masking.at(0.0))
    asked = float(criterion.threshold.value) if criterion.threshold.method == "performance_kept" else None
    measure = _load_performance_measure(criterion.pre)
    if measure is None:
        if asked is None:
            return carve_at_cutoff(criterion)
        raise StageChainError(
            f"The preprocessing run {criterion.pre.manifest_path} wrote no performance measure (performance_readout was off, or the "
            f"run is from an earlier version); the threshold 'performance_kept' needs it. Re-run preprocessing with "
            f"performance_readout on, or give a numeric threshold.")

    key = curve_key(
        preprocessing_run_id=criterion.pre.manifest.run_id,
        after_run_id=None if criterion.previous is None else criterion.previous.manifest.run_id,
        effective_values=criterion.effective, kept_volume_path=criterion.settings.kept_volume_path)
    reused = earlier if earlier is not None and earlier.key == key else None
    curve_part = _PERFORMANCE_CURVE_PART if reused is None else 0.0
    progress = parts_of(lambda share: report_progress(int(PROGRESS_UNITS * share), PROGRESS_UNITS))
    curve = performance_curve(
        measure, received=voxels.received, decide=voxels.decide, compared=masking.compared, mask_at=masking.at,
        device=options.device, progress=progress(0.0, curve_part), earlier=reused)
    if curve is None:
        return carve_at_cutoff(criterion) if asked is None else _nothing_to_keep(criterion)

    if asked is None:
        taken = figures_at(float(criterion.threshold.value), curve, measure, masking.at, device=options.device,
                           progress=progress(curve_part, 1.0))
        masks = masking.at(taken.cutoff)
        warn_of_cutoff(taken.cutoff, masks, voxels)
    else:
        taken = cutoff_keeping(asked, curve, measure, masking.at, decided_values=masking.compared[voxels.decide],
                               device=options.device, progress=progress(curve_part, 1.0))
        masks = masking.at(taken.cutoff)
        _warn_of_share(asked, taken, taken.open_now / float(measure.open_empty.sum()), masks, voxels)
    block = performance_block(measure, curve, taken, asked=asked, max_volume=voxels.maximum, received=voxels.received,
                              slope_limit_voxels=masks.taken_by_slope_limit)
    return Carving(taken.cutoff, masks, summary={"performance": block, "performance_curve_key": key},
                   performance=block["performance"], volume=block["volume"])


def _nothing_to_keep(criterion: Criterion) -> Carving:
    """performance_kept when nothing reaches the test surfaces on an empty site: no score is cut."""
    report_issue(
        "performance_no_open_rays",
        "thresholding: nothing reaches the test surfaces on an empty site, so there is no performance to keep. "
        "No score is cut.",
    )
    cutoff = cutoff_carving_nothing(criterion.masking.compared[criterion.voxels.decide])
    return Carving(cutoff, criterion.masking.at(cutoff))


def _warn_of_share(asked: float, taken: Taken, kept: float, masks: Masks, voxels: Voxels) -> None:
    """Report when the share *asked* is out of reach (*kept* is the most), or takes every voxel. That nothing had to be carved
    is no issue: the performance block says the share was already there."""
    if taken.outcome == "not_reached":
        most = percent_below(kept, float(asked_percent(asked)))
        kept_volume_in_the_way = bool(voxels.protected.any())
        in_the_way = (" The kept volume holds voxels that stand in the way and are never carved." if kept_volume_in_the_way
                      else "")
        report_issue(
            "performance_kept_not_reached",
            f"thresholding: the performance is {most}% at most, less than the {asked_percent(asked)}% "
            f"asked for. The result carves the least that keeps this much.{in_the_way}",
            most_percent=most, kept_volume_in_the_way=kept_volume_in_the_way,
        )
    elif carves_everything(masks.final, voxels) and not carves_nothing(masks.by_cutoff, voxels):
        report_issue(
            "everything_carved",
            "Keeping the performance asked for carves every voxel this criterion decides.",
            rule="performance_kept")