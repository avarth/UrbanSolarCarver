"""Find the cutoff that keeps a given performance, and report the figures.

The performance is the share of the sun or sky that still reaches the test
surfaces. It cannot be read from the scores, because a ray that crosses several
voxels adds to the score of each of them. It is therefore measured at up to 32
cutoffs, which gives a curve. A search between two points of the curve then
finds the cutoff for the performance that the user asked for.

Contents
--------
- `performance_curve` measures the performance and the volume at the candidate
  cutoffs, which are the points of the curve.
- `curve_key` and `earlier_curve` let a run use the curve of the run before it
  in the same folder, if only the threshold has changed.
- `cutoff_keeping` searches for the cutoff. `figures_at` gives the figures at a
  cutoff that the user gave.
- `performance_block` puts the figures together for the run summary.
- `cutoff_carving_nothing` and `parts_of` are small helpers that the view mode
  needs too.

Background
----------
The Background of thresholding.py explains cutoff, criterion, slope limit, kept
volume and empty site. That of performance_measure.py explains the open weight.

    performance = open weight after carving / open weight on an empty site
    volume      = kept voxels / voxels of the maximum volume

The volume is here a share of the maximum volume and not a number of cubic
metres. A higher cutoff carves less. A voxel that is kept at one cutoff is
therefore kept at every higher one too. For each voxel it is enough to know the
first candidate that keeps it. One trace of the rays then gives the performance
at all candidates (see `PerformanceMeasure.open_curve`).

`solar_check`, the simulation of the sun and sky at the test points, finds a
slightly higher performance for the same envelope. It cuts off what stands out
of the maximum volume. Here whole voxels block the rays, and they stand out of
it by up to about half a voxel. The performance differed by 0.1 to 0.2
percentage points in two examples of the package. On a site 12 m wide with
voxels of 1 m, it differed by 2 percentage points. Before carving, the
performance differed by 0.5 percentage points in the examples and by 5 on that
site.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Callable, NamedTuple

import numpy as np

from ..run_context import active_context
from ..envelope.view_curve import candidate_cutoffs

# Largest number of candidate cutoffs. Each candidate needs a mask, and the
# slope limit takes most of the time to build one. In the example with a whole
# district (232 voxels per axis), about 30 masks took 6 s and about 130 took 23
# s. In three examples the curve of 32 stayed within 0.2 percentage points
# (performance) and 1.6 points (volume) of the curve of 128. This concerns only
# the curve. The figures at the chosen cutoff are always those of its own mask.
_CANDIDATES = 32
# Version number of the method that computes the curve. Raise it if the method
# changes. It is part of `curve_key`, so that no run uses a curve of an older
# version again.
_CURVE_METHOD = 2
# Part of the progress bar for the masks of a new curve. The rest is for the
# trace. The masks took about this share of the time in the example with a whole
# district.
_MASKS_PART = 0.75
# Keys of a point of the curve in the run summary.
_POINT_FIELDS = ("cutoff", "performance", "volume")
# Decimals of the performance in the curve and in the search for the cutoff. The
# open weights are added in varying order, so their last digits differ between
# runs. With rounded values the same settings always give the same cutoff.
_SHARE_DECIMALS = 12
# Tolerance for comparing the performance of a candidate with the one asked for.
_CANDIDATE_TOLERANCE = 1e-9
# A reading is one measurement in the search of `cutoff_keeping`: the mask of
# one cutoff is built and traced. The performance that it gives may be below the
# one asked for by this much, which is 0.1 percentage points.
_READING_TOLERANCE = 0.001
# The search ends if the performance is above the one asked for by at most this
# much, which is 0.2 percentage points.
_READING_EXCESS = 0.002
# Largest number of readings. Each one needs a mask and a trace.
_MOST_READINGS = 6


class Curve(NamedTuple):
    """Performance and volume at the candidate cutoffs.

    Attributes
    ----------
    cutoffs : np.ndarray
        Candidate cutoffs in ascending order. The last one is the largest finite
        value of the voxels that can be carved, or 0 if none is above 0. At this
        cutoff only the slope limit still carves, apart from voxels whose value
        is not finite.
    open_at : np.ndarray
        Open weight of all test points at each cutoff.
    voxels_kept : np.ndarray
        Number of voxels that are kept at each cutoff.
    open_before : float
        Open weight of all test points before this criterion carves.
    includes_slope_limit : bool
        False if the figures are those before the slope limit (see
        `performance_curve`).
    """
    cutoffs: np.ndarray
    open_at: np.ndarray
    voxels_kept: np.ndarray
    open_before: float
    includes_slope_limit: bool


class Taken(NamedTuple):
    """Cutoff that is used for the carving, with the figures of its final mask.

    Attributes
    ----------
    cutoff : float
    open_now : float
        Open weight of all test points after carving.
    voxels_kept : int
    outcome : {'reached', 'already_there', 'not_reached'} or None
        Result of the search, as explained in `cutoff_keeping`. None for a
        cutoff that the user gave.
    readings : int
        Number of readings of the search, 0 to 6.
    """
    cutoff: float
    open_now: float
    voxels_kept: int
    outcome: str | None
    readings: int


class EarlierCurve(NamedTuple):
    """Performance curve that an earlier run wrote to its summary.

    Attributes
    ----------
    key : str
        Its `curve_key`.
    points : list of dict
        Points of the curve, with the keys `cutoff`, `performance` and `volume`.
    includes_slope_limit : bool
        As in `Curve`.
    performance_before : float
        Performance before the criterion carved.
    max_volume_voxels : int
        Voxels of the maximum volume. The volumes of the points are shares of
        it.
    """
    key: str
    points: list
    includes_slope_limit: bool
    performance_before: float
    max_volume_voxels: int


class _MaskCounts(NamedTuple):
    """Voxels kept by each mask of a series, and masks that keep each voxel.

    Attributes
    ----------
    masks_holding : np.ndarray
        For each received voxel, the number of masks that keep it.
    voxels_kept : np.ndarray
        For each mask, the number of voxels that it keeps.
    """
    masks_holding: np.ndarray
    voxels_kept: np.ndarray


def performance_curve(measure, *, received: np.ndarray, decide: np.ndarray, compared: np.ndarray, mask_at, device=None,
                      progress=None, earlier: EarlierCurve | None = None) -> Curve | None:
    """Measure the performance and the volume at the candidate cutoffs.

    Parameters
    ----------
    measure : PerformanceMeasure
        Performance measure of the preprocessing run.
    received : (X, Y, Z) bool array
        Occupied voxels that this criterion received.
    decide : (X, Y, Z) bool array
        Received voxels that the criterion can carve, which leaves out the kept
        volume. At least one must be True.
    compared : (X, Y, Z) array
        Values that are compared with the cutoff.
    mask_at : callable
        Called as `mask_at(cutoff)`. Returns the masks of that cutoff, with the
        attributes `before_slope` and `final`, such as `Masking.at`.
    device : torch.device or str, optional
        As in `PerformanceMeasure.open_curve`.
    progress : callable, optional
        Called with the finished share of the work, from 0 to 1. The share never
        falls. None means that no progress is reported.
    earlier : EarlierCurve, optional
        Curve of an earlier run with the same `curve_key`. It is returned as it
        was, without masks or tracing.

    Returns
    -------
    Curve or None
        None if nothing reaches the test surfaces on an empty site.

    Raises
    ------
    RunCancelled
        If the active run is cancelled. This is checked before each mask and
        before each batch of rays.

    Notes
    -----
    One trace is enough only if each mask keeps all voxels of the masks at lower
    cutoffs. If the slope limit broke this rule, the curve would be built from
    the masks before the slope limit. `includes_slope_limit` would then be
    False. `limit_column_slope` keeps the rule, so this case does not occur with
    the present code.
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

    # The bin of a voxel is the number of the first candidate that keeps it. The
    # slope limit can carve voxels at every candidate. These get one more bin at
    # the end: they block rays only before this criterion carves.
    count = len(candidates)
    bins = np.full(received.shape, count + 1, dtype=np.int32)
    bins[received] = count - counts.masks_holding
    trace_report = part(_MASKS_PART, 1.0)
    histogram = measure.open_curve(bins, count + 1, device=device, progress=trace_report)
    trace_report(1.0)
    # Entry j is the open weight at candidate j: the sum over the rays whose
    # smallest bin is above j.
    open_above = np.cumsum(histogram[::-1])[::-1][1:]
    return Curve(candidates, _rounded(open_above[:count] / empty) * empty, counts.voxels_kept,
                 float(_rounded(float(histogram[-1]) / empty)) * empty, nested)


def cutoff_keeping(asked: float, curve: Curve, measure, mask_at, *, decided_values: np.ndarray, device=None,
                   progress=None) -> Taken:
    """Find a cutoff that carves little and keeps the performance asked for.

    The search narrows an interval between two cutoffs from both sides. It uses
    linear interpolation (false position), and the middle value if the
    interpolation moves the same end twice.

    Parameters
    ----------
    asked : float
        Performance to keep, above 0 and at most 1.
    curve : Curve
        Curve of this run.
    measure, mask_at, device, progress
        As in `performance_curve`.
    decided_values : array
        Values that are compared with the cutoff, for the voxels that this
        criterion can carve. Values that are not finite are left out.

    Returns
    -------
    Taken

    Raises
    ------
    RunCancelled
        As in `performance_curve`.

    Notes
    -----
    There are three cases:

    1. The last candidate, which carves nothing by its cutoff, keeps the
       performance. It is taken (`already_there`).
    2. No candidate keeps it, for example because the kept volume blocks too
       much. Of those that keep the most, the highest is taken (`not_reached`).
    3. Otherwise the cutoff is searched between two ends. The lower end is the
       highest candidate that keeps the performance, and the upper end is the
       next candidate. The lower cutoff carves more, so its performance is
       higher. The last lower end is taken (`reached`).

    In case 3, each reading builds and traces the final mask of one cutoff
    between the two ends. If the performance is at most 0.1 percentage points
    below the one asked for, this cutoff becomes the lower end. Otherwise it
    becomes the upper end. The search ends if the performance at the lower end
    is at most 0.2 points above the one asked for, if no score is left between
    the ends, or after six readings.

    The mask changes only at a value that is compared with the cutoff. Here
    these values are called scores. Each reading therefore uses one of the
    scores between the ends. It is the one nearest to the interpolated cutoff,
    or the middle one if the last two readings moved the same end. On a bent
    curve, interpolation alone could approach the performance from one side
    only.

    If the curve leaves out the slope limit, the cutoff that is taken is traced
    with it. The outcome is then `reached` or `not_reached`, by this
    performance.
    """
    part = parts_of(progress)
    empty = _open_empty(measure)
    shares = _rounded(curve.open_at / empty)
    # One more than the readings. If the curve leaves out the slope limit, a
    # candidate needs a trace too.
    traces = _MOST_READINGS + 1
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
        """Return the index of the highest candidate that keeps a share."""
        return int(np.nonzero(shares >= share - _CANDIDATE_TOLERANCE)[0][-1])

    if shares[-1] >= asked - _CANDIDATE_TOLERANCE:
        return candidate(len(shares) - 1, "already_there")
    if shares[0] < asked - _CANDIDATE_TOLERANCE:
        return candidate(last_at_least(shares[0]), "not_reached")

    lower = last_at_least(asked)
    cutoff_low, share_low = float(curve.cutoffs[lower]), float(shares[lower])
    cutoff_high, share_high = float(curve.cutoffs[lower + 1]), float(shares[lower + 1])
    # Open weight and voxels at the lower end. None while it is a candidate.
    figures_low = None
    # The end that each reading moved, "lower" or "upper".
    ends_moved = []
    # Filled only if a reading is needed.
    scores = None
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
    """Return the figures at a cutoff that the user gave.

    The figures are read from the curve if the cutoff is a candidate and the
    curve includes the slope limit. Otherwise the final mask is built and
    traced. The other parameters are as in `cutoff_keeping`.
    """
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
    """Return the block "performance" of the run summary.

    Parameters
    ----------
    measure : PerformanceMeasure
        Performance measure of the preprocessing run.
    curve : Curve
    taken : Taken
    asked : float or None
        Performance that the user asked for. None if the user gave a cutoff.
    max_volume : (X, Y, Z) bool array
        Occupied voxels of the maximum volume.
    received : (X, Y, Z) bool array
        Occupied voxels that this criterion received.
    slope_limit_voxels : int
        Number of voxels that the slope limit carved.

    Returns
    -------
    dict
        With these keys, among others:

        - `empty`, `before`, `now`: mean over the test points in the unit of the
          metric, on an empty site, before and after this criterion carves.
        - `performance_before`, `performance`: the last two as shares of
          `empty`.
        - `volume`, `slope_limit_volume`: kept voxels, and voxels that the slope
          limit carved, as shares of the maximum volume.
        - `volume_of_received`: kept voxels as a share of the received ones.
        - `curve`: the candidates as `points`, and the cutoff that was taken as
          `chosen_cutoff`. It need not be one of the points.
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
    """Return a hash of everything that the performance curve depends on.

    Two runs with the same key have the same curve.

    Parameters
    ----------
    preprocessing_run_id : str
    after_run_id : str or None
        Thresholding run of the previous criterion. None for the first one.
    effective_values : dict
        Settings of the stage, from `ThresholdingSettings.effective_values`. The
        threshold is left out, because the curve does not depend on it.
    kept_volume_path : str or None
        File of the kept volume. Its content is part of the key, not its path.

    Returns
    -------
    str
        SHA-256 hash in hexadecimal digits.
    """
    settings = {name: value for name, value in effective_values.items() if name != "threshold"}
    kept_volume = None if kept_volume_path is None else hashlib.sha256(Path(kept_volume_path).read_bytes()).hexdigest()
    parts = {"method": _CURVE_METHOD, "candidates": _CANDIDATES, "preprocessing": preprocessing_run_id, "after": after_run_id,
             "kept_volume": kept_volume, "settings": settings}
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode("utf-8")).hexdigest()


def earlier_curve(stage_folder: Path) -> EarlierCurve | None:
    """Read the performance curve of the last run from its summary.

    Call this before `begin_stage`, which deletes the summary.

    Parameters
    ----------
    stage_folder : Path
        Output folder of the thresholding stage.

    Returns
    -------
    EarlierCurve or None
        None if there is no summary or if it has no usable curve. Other numbers
        of a point, which earlier versions wrote, are left out.
    """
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
    """Divide a progress bar into parts.

    Parameters
    ----------
    progress : callable or None
        Called with the finished share of the whole work, from 0 to 1.

    Returns
    -------
    callable
        Call it as `part(start, end)` for the part between two shares of the
        whole. It returns a function that takes the finished share of this part.
        The share given to `progress` never falls.
    """
    told = [0.0]

    def part(start: float, end: float) -> Callable[[float], None]:
        def report(share: float) -> None:
            told[0] = max(told[0], start + (end - start) * share)
            if progress is not None:
                progress(told[0])
        return report
    return part


def cutoff_carving_nothing(compared: np.ndarray) -> float:
    """Return the lowest cutoff, from 0 up, that no finite value exceeds."""
    finite = compared[np.isfinite(compared)]
    return max(float(finite.max()), 0.0) if finite.size else 0.0


def _point(cutoff, performance, volume) -> dict:
    """Return one point of the curve for the run summary."""
    return dict(zip(_POINT_FIELDS, map(float, (cutoff, performance, volume))))


def _open_empty(measure) -> float:
    """Return the open weight of all test points on an empty site."""
    return float(measure.open_empty.sum())


def _rounded(shares):
    """Return the shares rounded to `_SHARE_DECIMALS`."""
    return np.round(shares, _SHARE_DECIMALS)


def _distinct_ascending(values: np.ndarray) -> np.ndarray:
    """Return the finite values in ascending order, each once, as float64."""
    values = np.asarray(values).ravel()
    return np.unique(values[np.isfinite(values)]).astype(np.float64)


def _nearest(ascending: np.ndarray, value: float) -> float:
    """Return the value of an ascending array that is nearest to a number.

    The array must not be empty. If two values are equally near, the lower one
    is returned.
    """
    above = int(np.searchsorted(ascending, value))
    if above == 0 or above == ascending.size:
        return float(ascending[min(above, ascending.size - 1)])
    lower, upper = float(ascending[above - 1]), float(ascending[above])
    return lower if value - lower <= upper - value else upper


def _raise_if_cancelled() -> None:
    """Raise `RunCancelled` if the active run was cancelled."""
    context = active_context()
    if context is not None:
        context.raise_if_cancelled()


def _final_figures(cutoff: float, measure, mask_at, device, report) -> tuple[float, int]:
    """Build and trace the final mask of a cutoff.

    Returns
    -------
    tuple
        Open weight of all test points, and number of voxels kept.
    """
    _raise_if_cancelled()
    final = mask_at(cutoff).final
    _raise_if_cancelled()
    return float(measure.open_weight(final, device=device, progress=report).sum()), int(final.sum())


def _candidates(compared: np.ndarray) -> np.ndarray:
    """Return the candidate cutoffs in ascending order.

    Parameters
    ----------
    compared : array
        Values that are compared with the cutoff, for the voxels that this
        criterion can carve.

    Returns
    -------
    float64 array
        The first lies just below the smallest value above 0, so it carves every
        voxel with such a value. The last is the largest value, which carves no
        voxel with a finite value. If no value is above 0, the only candidate is
        0.
    """
    from_scores = candidate_cutoffs(compared, _CANDIDATES).astype(np.float64)
    return np.unique(np.append(from_scores, cutoff_carving_nothing(compared)))


def _count_masks(mask_of, candidates: np.ndarray, received: np.ndarray, report) -> _MaskCounts | None:
    """Build the masks of the candidates and count their voxels.

    Parameters
    ----------
    mask_of : callable
        Called as `mask_of(cutoff)`. Returns a mask that keeps received voxels
        only.
    candidates : array
        Cutoffs in ascending order.
    received : (X, Y, Z) bool array
    report : callable
        Called with the finished share of the masks after each one.

    Returns
    -------
    _MaskCounts or None
        None if a mask lacks a voxel that the one before it keeps.
    """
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
