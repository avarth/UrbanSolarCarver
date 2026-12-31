"""Turn the scores of the voxels into a mask of the voxels to keep.

The cutoff is given by the user or found from a target. The targets are a share
of the performance (``performance_kept``), a share of the view (``view_kept``)
and a height from which views stay open (``view_from_height``). The stage then
applies ``carve_above`` and the slope limit.

In a chain, each criterion carves only what the previous one kept. The stage
reads the scores from the preprocessing folder, so it can run again with other
settings without tracing rays.
"""
from __future__ import annotations
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Optional, Union, overload
import numpy as np
from ..settings.load_config import user_config
from ..errors import StageChainError
from ..settings.pydantic_schemas import ThresholdingManifest, ThresholdSpec
from ..run_context import Issue, RunContext, stage_context
from ..settings.stage_settings import RunOptions, ThresholdingSettings
from ._performance_readout import EarlierCurve, earlier_curve
from ._util import _resolve_cfg, ensure_diag
from ._stage_io import (
    LoadedManifest, _manifest_path_of, begin_stage, commit_manifest, load_upstream, new_run_id, stored_path,
)
from ._diagnostics import ThresholdingPlotInputs, write_thresholding_diagnostics
from ._threshold_performance import carve_weighted
from ._threshold_shared import Criterion, Masking, apply_score_smoothing, carve_at_cutoff, load_scores, load_voxels, run_summary
from ._threshold_view import carve_view, load_view_heights

if TYPE_CHECKING:
    from .preprocessing import PreprocessingResult

# Files the stage writes, besides manifest.json.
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
      One trace (:meth:`~urbansolarcarver.envelope.view_measure.ViewMeasure.open_curve`)
      gives the view kept at up to 4096 candidate cutoffs of the values
      ``scores_compared_with_cutoff.npy`` holds
      (:mod:`~urbansolarcarver.envelope.view_curve`); the cutoff is the largest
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
    (:func:`~urbansolarcarver.envelope.view_measure.view_summary`), the view kept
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
    (:func:`~urbansolarcarver.envelope.column_postprocessing.limit_column_slope`); this removes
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
        (:func:`~urbansolarcarver.envelope.column_postprocessing.carve_above_scores`);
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
    """Run the stage with settings that are already resolved.

    Parameters
    ----------
    settings : ThresholdingSettings
        Settings of this stage.
    options : RunOptions
        Device and diagnostics options.
    upstream : LoadedManifest
        Preprocessing run to threshold.
    out_path : Path
        Output folder. :func:`begin_stage` must have cleared it.
    context : RunContext
        Collects the issues reported during the run.
    previous : LoadedManifest, optional
        Thresholding run of the previous criterion.
    earlier : EarlierCurve, optional
        Performance curve of the last run in this folder. It must be read before
        the folder is cleared.

    Returns
    -------
    ThresholdingResult
        The paths and figures of the run.

    Raises
    ------
    StageChainError
        If a file of an earlier run is missing or belongs to another run.
    ValueError
        If the scores are ray counts and the threshold is not a cutoff.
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
    # view_from_height compares heights and not scores, so nothing is smoothed.
    heights = load_view_heights(upstream, tuple(pre.shape)) if threshold.method == "view_from_height" else None
    scores, smoothing = apply_score_smoothing(
        raw, pre.scores_kind, pre.voxel_size, settings.score_smoothing if heights is None else 0.0, voxels.received)
    scores = scores.astype(np.float32, copy=False)
    masking = Masking.of(voxels, scores if heights is None else heights, effective)
    # The histogram in the app shows the cutoff against these values.
    compared_path = out_path / "scores_compared_with_cutoff.npy"
    np.save(compared_path, masking.compared, allow_pickle=False)

    criterion = Criterion(upstream, previous, settings, options, effective, threshold, voxels, masking, out_path)
    if pre.mode == "view":
        carving = carve_view(criterion)
    elif pre.scores_kind == "weighted_sum":
        carving = carve_weighted(criterion, earlier)
    else:
        carving = carve_at_cutoff(criterion)

    mask_path = out_path / "mask.npy"
    np.save(mask_path, carving.masks.final, allow_pickle=False)
    summary = run_summary(criterion, scores, smoothing, carving)
    summary["timings"] = {
        "wall_seconds": float(time.perf_counter() - t0_wall),
        "cpu_seconds": float(time.process_time() - t0_cpu),
    }
    write_thresholding_diagnostics(
        summary, ensure_diag(out_path),
        ThresholdingPlotInputs(
            occupied_scores=masking.values[voxels.received], threshold_value=carving.value, method=threshold.method,
            score_unit=carving.value_unit or summary["score_unit"]),
        options.diagnostic_plots and not voxels.nothing_left,
    )

    # The manifest must be written last. A folder without one is a failed run.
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
