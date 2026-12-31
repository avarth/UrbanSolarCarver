"""The performance and the volume of a weighted criterion's carving, with the curve of both over the candidate cutoffs, and the
cutoff that keeps a performance asked.

The performance is what still reaches the test surfaces, in the mode's check metric, as a share of what an empty site gives
them (:mod:`~urbansolarcarver.envelope.performance_measure`); the volume is the share of the maximum volume that is kept. The masks the
candidate cutoffs give are nested: a voxel kept at one cutoff is kept at every higher one. So each voxel has one candidate from
which it is kept, and one trace of the rays gives the performance at every candidate (:func:`performance_curve`).

The candidates come from the analysis alone. :func:`cutoff_keeping` searches between two of them for the cutoff that keeps a
share: it reads cutoffs at the scores of the voxels that lie between the two, and measures each one it reads.
:func:`figures_at` gives the figures of a cutoff that was given.
:func:`performance_block` puts the curve and the figures into the run summary.

A run that changes only the threshold takes the curve of the run before it in the same folder (:func:`earlier_curve`,
:func:`curve_key`) and traces its own mask only.

The figures count whole voxels, while the check of an envelope (:mod:`~urbansolarcarver.envelope.solar_check`) clips it by the maximum
volume. The voxels stand out of the maximum volume by up to about half a voxel, so the performance read here is a little lower
than the check's: by 0.1 to 0.2 points on two of the packaged examples, and by 2 points on a plot of 12 m at 1 m voxels. The
value before carving is lower by more: 0.5 points on those examples, 5 on that plot.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Callable, NamedTuple

import numpy as np

from ..run_context import active_context
from ..envelope.view_curve import candidate_cutoffs

# The most cutoffs the curve takes from the scores; the one that carves nothing is added to them. Every cutoff builds a mask,
# most of it the slope limit's work: on the district example (232 voxels a side) 33 masks take 6 s and 129 take 23 s. The
# figures at the cutoff taken are exact with any number. Between the points, read at the same share of the score carved, the
# curve of 32 stays within 0.2 points (performance) and 1.6 points (volume) of that of 128 on three examples.
_CANDIDATES = 32
# Raised when the way the curve is computed changes, so that no run reuses a curve of an older version.
_CURVE_METHOD = 2
# The candidate masks' part of the progress of a new curve, the trace's the rest (about their times on the district example).
_MASKS_PART = 0.75
# The numbers of a curve point.
_POINT_FIELDS = ("cutoff", "performance", "volume")
# The decimals the shares of the curve and of the readings are rounded to. The open weights are summed in varying order, so
# their last digits differ between two runs of one trace; rounded, the same settings give the same cutoff in every run.
_SHARE_DECIMALS = 12
# A candidate reaches the share asked within this much.
_CANDIDATE_TOLERANCE = 1e-9
# A cutoff read between two candidates reaches the share asked when it is short of it by at most this much (0.1 point).
_READING_TOLERANCE = 0.001
# The search ends at a cutoff whose share is above the one asked by at most this much (0.2 point).
_READING_EXCESS = 0.002
# The most cutoffs read between two candidates. Each one builds a mask and traces it.
_MOST_READINGS = 6


class Curve(NamedTuple):
    """The open weight and the volume at the analysis's candidate cutoffs."""
    cutoffs: np.ndarray            # ascending; the last carves nothing
    open_at: np.ndarray            # the open weight through the mask of each
    voxels_kept: np.ndarray
    open_before: float             # with the volume the criterion received
    includes_slope_limit: bool     # False: the masks are those before the slope limit


class Taken(NamedTuple):
    """The cutoff a carving takes, with the figures of its final mask."""
    cutoff: float
    open_now: float                # through the final mask of the cutoff
    voxels_kept: int
    outcome: str | None            # "reached", "already_there", "not_reached"; None for a cutoff that was given
    readings: int                  # final masks traced to find the cutoff, 0 to 6


class EarlierCurve(NamedTuple):
    """The curve an earlier run wrote, with its key (:func:`curve_key`), the performance before carving and the voxels of the
    maximum volume, which its volumes are shares of."""
    key: str
    points: list
    includes_slope_limit: bool
    performance_before: float
    max_volume_voxels: int


class _MaskCounts(NamedTuple):
    """What is kept of the masks of ascending cutoffs: per received voxel the number of masks that hold it, per mask its
    voxels."""
    masks_holding: np.ndarray
    voxels_kept: np.ndarray


def performance_curve(measure, *, received: np.ndarray, decide: np.ndarray, compared: np.ndarray, mask_at, device=None,
                      progress=None, earlier: EarlierCurve | None = None) -> Curve | None:
    """The curve over the candidate cutoffs, or None when nothing reaches the test surfaces on an empty site.

    The candidates are at most 32 cutoffs from the values *compared* and the one that carves nothing. A new curve takes the
    final mask of each and one trace. When a voxel is kept at one candidate and lost at a higher one, the curve is built from
    the masks before the slope limit instead (``includes_slope_limit`` false). With *earlier* no mask is built and nothing is
    traced: the curve is the one that run built, to the last digit.

    Parameters
    ----------
    measure : PerformanceMeasure
        What the preprocessing of this criterion wrote.
    received, decide : bool array, shape (X, Y, Z)
        The occupied voxels this criterion received (what the previous one kept), and those of them it decides about (without
        the kept volume); the last holds at least one voxel.
    compared : array, shape (X, Y, Z)
        The values the cutoff is compared with.
    mask_at : callable
        ``mask_at(cutoff)`` gives an object with the masks ``before_slope`` and ``final``.
    device
        As in :meth:`PerformanceMeasure.open_curve`.
    progress : callable, optional
        Called with the share of the work done, from 0 to 1, never lower than before; nothing is reported without it.
    earlier : EarlierCurve, optional
        The curve of an earlier run whose key is this run's.

    Raises
    ------
    RunCancelled
        When the active run context was cancelled, before the next mask or the next batch of the trace.
    """
    empty = _open_empty(measure)
    if empty <= 0.0:
        return None
    part = parts_of(progress)
    if earlier is not None:
        cutoffs, shares, volumes = (np.array([point[name] for point in earlier.points], dtype=np.float64)
                                    for name in ("cutoff", "performance", "volume"))
        kept = np.rint(volumes * earlier.max_volume_voxels).astype(np.int64)
        curve = Curve(cutoffs, _rounded(shares) * empty, kept, float(_rounded(earlier.performance_before)) * empty,
                      earlier.includes_slope_limit)
        part(0.0, 1.0)(1.0)
        return curve

    candidates = _candidates(compared[decide])
    report = part(0.0, _MASKS_PART)
    counts = _count_masks(lambda cutoff: mask_at(cutoff).final, candidates, received, report)
    nested = counts is not None
    if not nested:
        counts = _count_masks(lambda cutoff: mask_at(cutoff).before_slope, candidates, received, report)
        if counts is None:
            raise RuntimeError("thresholding: a higher cutoff lost a voxel before the slope limit")

    # A voxel's bin is the first candidate that keeps it. The last bin is for a received voxel that no candidate keeps (the
    # slope limit can take some even when the cutoff carves nothing): it blocks only before this criterion's carving.
    count = len(candidates)
    bins = np.full(received.shape, count + 1, dtype=np.int32)
    bins[received] = count - counts.masks_holding
    trace_report = part(_MASKS_PART, 1.0)
    histogram = measure.open_curve(bins, count + 1, device=device, progress=trace_report)
    trace_report(1.0)
    # Entry j: the weight of the rays whose smallest bin is above j, which are open at candidate j.
    open_above = np.cumsum(histogram[::-1])[::-1][1:]
    return Curve(candidates, _rounded(open_above[:count] / empty) * empty, counts.voxels_kept,
                 float(_rounded(float(histogram[-1]) / empty)) * empty, nested)


def cutoff_keeping(asked: float, curve: Curve, measure, mask_at, *, decided_values: np.ndarray, device=None,
                   progress=None) -> Taken:
    """The cutoff that carves the least while the test surfaces keep the share *asked* of what an empty site gives them.

    * The candidate that carves nothing keeps the share: it is taken (``already_there``).
    * No candidate keeps it: of those that keep the most, the one that carves least is taken (``not_reached``).
    * Else the cutoff is searched between the last candidate that keeps the share, the lower end, and the next one, the upper
      end. A cutoff between the two is read and its final mask traced: it becomes the lower end when it reaches the share, to
      within 0.1 point, else the upper end. The search ends when the share of the lower end is at most 0.2 point above the one
      asked, when no cutoff is left to read between the two ends, or after six readings, and the lower end is taken
      (``reached``): the last reading that reached the share, or the candidate when none did.

    The mask changes only at the score of a voxel: a cutoff between two scores gives the mask of the lower one again. So a
    cutoff is read at one of the *decided_values* that lie between the two ends, and none is left once every score between
    them has been an end. The score read is the one nearest to where the straight line between the two ends gives the share
    asked, or the middle one of those between the ends when the last two readings moved the same end: on a curve that bends,
    the line alone would approach the share from one side only.

    A curve without the slope limit gives the cutoff the same way. Its outcome is ``reached`` or ``not_reached`` by the share of
    its final mask, which is traced for a candidate too.

    *decided_values* are the values the cutoff is compared with, of the voxels this criterion decides about (any shape; a value
    that is not finite is left out). *measure*, *mask_at*, *device*, *progress* and the cancelling are as in
    :func:`performance_curve`.
    """
    part = parts_of(progress)
    empty = _open_empty(measure)
    shares = _rounded(curve.open_at / empty)
    traces = _MOST_READINGS + 1          # the readings, and the trace of a candidate the curve gives no final figures of
    readings = 0

    def trace(cutoff: float) -> tuple[float, int]:
        return _final_figures(cutoff, measure, mask_at, device, part(readings / traces, (readings + 1) / traces))

    def taken_with(cutoff: float, figures: tuple[float, int], outcome: str) -> Taken:
        open_now, kept = figures
        if not curve.includes_slope_limit:
            outcome = "reached" if open_now / empty >= asked - _READING_TOLERANCE else "not_reached"
        part(0.0, 1.0)(1.0)
        return Taken(float(cutoff), open_now, kept, outcome, readings)

    def candidate(index: int, outcome: str) -> Taken:
        cutoff = float(curve.cutoffs[index])
        figures = ((float(curve.open_at[index]), int(curve.voxels_kept[index])) if curve.includes_slope_limit
                   else trace(cutoff))
        return taken_with(cutoff, figures, outcome)

    def last_at_least(share: float) -> int:
        """The highest candidate whose share is at least *share*; the shares fall as the cutoff rises."""
        return int(np.nonzero(shares >= share - _CANDIDATE_TOLERANCE)[0][-1])

    if shares[-1] >= asked - _CANDIDATE_TOLERANCE:
        return candidate(len(shares) - 1, "already_there")
    if shares[0] < asked - _CANDIDATE_TOLERANCE:
        return candidate(last_at_least(shares[0]), "not_reached")

    lower = last_at_least(asked)
    cutoff_low, share_low = float(curve.cutoffs[lower]), float(shares[lower])
    cutoff_high, share_high = float(curve.cutoffs[lower + 1]), float(shares[lower + 1])
    figures_low = None                   # the figures of the lower end, once a reading is the lower end
    ends_moved = []                      # by each reading, "lower" or "upper"
    scores = None                        # the scores a cutoff can be read at, ascending; sorted once a reading is needed
    while share_low > asked + _READING_EXCESS and readings < _MOST_READINGS:
        if scores is None:
            scores = _distinct_ascending(decided_values)
        between = scores[np.searchsorted(scores, cutoff_low, side="right"):np.searchsorted(scores, cutoff_high, side="left")]
        if between.size == 0:
            break
        if ends_moved[-2:] in (["lower", "lower"], ["upper", "upper"]):
            cutoff = float(between[between.size // 2])
        else:
            on_the_line = cutoff_low + (cutoff_high - cutoff_low) * (share_low - asked) / (share_low - share_high)
            cutoff = _nearest(between, on_the_line)
        figures = trace(cutoff)
        readings += 1
        share = float(_rounded(figures[0] / empty))
        if share >= asked - _READING_TOLERANCE:
            cutoff_low, share_low, figures_low = cutoff, share, figures
            ends_moved.append("lower")
        else:
            cutoff_high, share_high = cutoff, share
            ends_moved.append("upper")
    if figures_low is None:
        return candidate(lower, "reached")
    return taken_with(cutoff_low, figures_low, "reached")


def figures_at(cutoff: float, curve: Curve, measure, mask_at, *, device=None, progress=None) -> Taken:
    """The figures of a *cutoff* that was given: those of the curve for a candidate, when the curve includes the slope limit,
    else those of its final mask, traced. The other parameters are as in :func:`cutoff_keeping`."""
    report = parts_of(progress)(0.0, 1.0)
    at_candidate = np.nonzero(curve.cutoffs == cutoff)[0]
    if curve.includes_slope_limit and at_candidate.size:
        index = int(at_candidate[0])
        open_now, kept = float(curve.open_at[index]), int(curve.voxels_kept[index])
    else:
        open_now, kept = _final_figures(cutoff, measure, mask_at, device, report)
    report(1.0)
    return Taken(float(cutoff), open_now, kept, None, 0)


def performance_block(measure, curve: Curve, taken: Taken, *, asked: float | None, max_volume: np.ndarray,
                      received: np.ndarray, slope_limit_voxels: int) -> dict:
    """The run summary's "performance" block.

    ``empty``, ``before`` and ``now`` are means over the test points in the metric's unit: on an empty site, with the volume
    this criterion received, and with what its carving left. ``performance_before`` and ``performance`` are the last two as
    shares of ``empty``; ``asked`` is the share asked for, None when the cutoff was given, and ``outcome`` and ``readings``
    are those of *taken*. ``volume`` is the kept voxels over those of the maximum volume, ``volume_of_received`` over those
    this criterion received, and ``slope_limit_volume`` the *slope_limit_voxels*, which the slope limit took, over those of
    the maximum volume. ``curve`` has a point per candidate cutoff, ascending; ``chosen_cutoff`` is the cutoff taken, which
    need not be one of them. The figures are always those of the mask that is exported.

    *max_volume* is the occupied voxels of the maximum volume; *received* is as in :func:`performance_curve`.
    """
    empty = _open_empty(measure)
    unit_per_weight = measure.scale / len(measure.points)
    max_volume_voxels = int(max_volume.sum())
    points = [_point(*values) for values in zip(curve.cutoffs, curve.open_at / empty, curve.voxels_kept / max_volume_voxels)]
    return {
        "metric": measure.metric,
        "unit": measure.unit,
        "empty": empty * unit_per_weight,
        "before": curve.open_before * unit_per_weight,
        "now": taken.open_now * unit_per_weight,
        "performance": taken.open_now / empty,
        "performance_before": curve.open_before / empty,
        "asked": asked,
        "outcome": taken.outcome,
        "readings": taken.readings,
        "volume": taken.voxels_kept / max_volume_voxels,
        "volume_of_received": taken.voxels_kept / int(received.sum()),
        "slope_limit_volume": slope_limit_voxels / max_volume_voxels,
        "points": len(measure.points),
        "curve": {"points": points, "chosen_cutoff": taken.cutoff, "includes_slope_limit": curve.includes_slope_limit},
    }


def curve_key(*, preprocessing_run_id: str, after_run_id: str | None, effective_values: dict,
              kept_volume_path: str | None) -> str:
    """The digest of everything the curve depends on: two runs with the same key have the same curve.

    That is the analysis (its run id), the previous criterion's thresholding (its run id, None for a first criterion), the
    kept volume (its file's bytes, None without one), the stage's *effective_values* without the threshold
    (``ThresholdingSettings.effective_values``), the number of candidates and the version of the method.
    """
    settings = {name: value for name, value in effective_values.items() if name != "threshold"}
    kept_volume = None if kept_volume_path is None else hashlib.sha256(Path(kept_volume_path).read_bytes()).hexdigest()
    parts = {"method": _CURVE_METHOD, "candidates": _CANDIDATES, "preprocessing": preprocessing_run_id, "after": after_run_id,
             "kept_volume": kept_volume, "settings": settings}
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode("utf-8")).hexdigest()


def earlier_curve(stage_folder: Path) -> EarlierCurve | None:
    """The curve an earlier run left in the summary of *stage_folder*, or None without one that can be used. Read it before
    ``begin_stage`` clears the folder. A point's other numbers (a run of an earlier version wrote a carve amount) are left out."""
    try:
        summary = json.loads((Path(stage_folder) / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8"))
        block = summary["performance"]
        curve = block["curve"]
        points = [_point(*(point[name] for name in _POINT_FIELDS)) for point in curve["points"]]
        found = EarlierCurve(summary["performance_curve_key"], points, curve["includes_slope_limit"],
                             float(block["performance_before"]), int(summary["voxels_max_volume"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return found if points and isinstance(found.key, str) and isinstance(found.includes_slope_limit, bool) else None


def parts_of(progress: Callable[[float], None] | None):
    """``part(start, end)``, which gives the progress callback of a part of the work, from *start* to *end* of the whole: it
    takes the share of the part done and tells *progress* the share of the whole, never lower than one told before."""
    told = [0.0]

    def part(start: float, end: float) -> Callable[[float], None]:
        def report(share: float) -> None:
            told[0] = max(told[0], start + (end - start) * share)
            if progress is not None:
                progress(told[0])
        return report
    return part


def cutoff_carving_nothing(compared: np.ndarray) -> float:
    """The lowest cutoff at or above every finite value *compared*, and at least 0: it carves no voxel that has one."""
    finite = compared[np.isfinite(compared)]
    return max(float(finite.max()), 0.0) if finite.size else 0.0


def _point(cutoff, performance, volume) -> dict:
    """One point of the curve."""
    return dict(zip(_POINT_FIELDS, map(float, (cutoff, performance, volume))))


def _open_empty(measure) -> float:
    """The open weight of all the test points on an empty site."""
    return float(measure.open_empty.sum())


def _rounded(shares):
    """*shares* rounded to ``_SHARE_DECIMALS``."""
    return np.round(shares, _SHARE_DECIMALS)


def _distinct_ascending(values: np.ndarray) -> np.ndarray:
    """The finite *values*, each once, ascending, as float64."""
    values = np.asarray(values).ravel()
    return np.unique(values[np.isfinite(values)]).astype(np.float64)


def _nearest(ascending: np.ndarray, value: float) -> float:
    """The one of the *ascending* values (at least one) nearest to *value*; of two as near, the lower."""
    above = int(np.searchsorted(ascending, value))
    if above == 0 or above == ascending.size:
        return float(ascending[min(above, ascending.size - 1)])
    lower, upper = float(ascending[above - 1]), float(ascending[above])
    return lower if value - lower <= upper - value else upper


def _raise_if_cancelled() -> None:
    """Stop here when the active run was cancelled."""
    context = active_context()
    if context is not None:
        context.raise_if_cancelled()


def _final_figures(cutoff: float, measure, mask_at, device, report) -> tuple[float, int]:
    """The open weight through the final mask of *cutoff*, traced, and the voxels it keeps."""
    _raise_if_cancelled()
    final = mask_at(cutoff).final
    _raise_if_cancelled()
    return float(measure.open_weight(final, device=device, progress=report).sum()), int(final.sum())


def _candidates(compared: np.ndarray) -> np.ndarray:
    """The cutoffs of the curve, ascending and distinct: from just below the smallest of the values *compared* that is above
    0, which carves every voxel with a score, to the largest, which carves nothing."""
    from_scores = candidate_cutoffs(compared, _CANDIDATES).astype(np.float64)
    return np.unique(np.append(from_scores, cutoff_carving_nothing(compared)))


def _count_masks(mask_of, candidates: np.ndarray, received: np.ndarray, report) -> _MaskCounts | None:
    """The counts of the masks ``mask_of(cutoff)`` of *candidates*, from the lowest to the highest, over the voxels *received*
    (a mask holds no other); None when one of them lacks a voxel of the one before it. *report* is told the share of the masks
    done after each one, and the run can be cancelled before each one."""
    previous = np.zeros(int(received.sum()), dtype=bool)
    masks_holding, voxels_kept = np.zeros(previous.shape, dtype=np.int32), []
    for done, cutoff in enumerate(candidates, start=1):
        _raise_if_cancelled()
        kept = mask_of(float(cutoff))[received]
        if (previous & ~kept).any():
            return None
        masks_holding += kept
        voxels_kept.append(int(kept.sum()))
        previous = kept
        report(done / len(candidates))
    return _MaskCounts(masks_holding, np.array(voxels_kept))
