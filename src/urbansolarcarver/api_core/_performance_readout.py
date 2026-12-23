"""The performance and the volume of a weighted criterion's carving, with the curve of both over the candidate cutoffs.

The performance is what still reaches the test surfaces, in the mode's check metric, as a share of what an empty site gives
them (:mod:`~urbansolarcarver.performance_measure`); the volume is the share of the maximum volume that is kept. The masks the
candidate cutoffs give are nested: a voxel kept at one cutoff is kept at every higher one. So each voxel has one candidate from
which it is kept, and one trace of the rays gives the performance at every candidate.

A run that changes only the cutoff, or the amount it comes from, takes the curve of the run before it in the same folder
(:func:`earlier_curve`, :func:`curve_key`) and traces its own mask only.

The figures count whole voxels, while the check of an envelope (:mod:`~urbansolarcarver.solar_check`) clips it by the maximum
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
from ..view_curve import candidate_cutoffs

# The most cutoffs the curve takes from the scores; the cutoff taken and the one that carves nothing are added to them. Every
# cutoff builds a mask, most of it the slope limit's work: on the district example (232 voxels a side) 33 masks take 6 s and
# 129 take 23 s. The figures at the cutoff taken are exact with any number. Between the points, read against the carve amount,
# the curve of 32 stays within 0.2 points (performance) and 1.6 points (volume) of that of 128 on three examples.
_CANDIDATES = 32
# Raised when the way the curve is computed changes, so that no run reuses a curve of an older version.
_CURVE_METHOD = 1
# The candidate masks' part of the progress of a new curve, the traces' the rest (about their times on the district example).
_MASKS_PART = 0.75
# The numbers of a curve point.
_POINT_FIELDS = ("cutoff", "carve_amount", "performance", "volume")


class EarlierCurve(NamedTuple):
    """The curve an earlier run wrote, with its key (:func:`curve_key`) and the values before carving that go with it."""
    key: str
    points: list
    includes_slope_limit: bool
    before: float
    performance_before: float


class _MaskCounts(NamedTuple):
    """What is kept of the masks of ascending cutoffs: per received voxel the number of masks that hold it, per mask its
    voxels."""
    masks_holding: np.ndarray
    voxels_kept: np.ndarray


def performance_block(measure, *, max_volume: np.ndarray, received: np.ndarray, decide: np.ndarray, compared: np.ndarray,
                      scores: np.ndarray, mask_at, cutoff: float, device=None, progress=None,
                      earlier: EarlierCurve | None = None) -> dict | None:
    """The run summary's "performance" block, or None when nothing reaches the test surfaces on an empty site.

    ``empty``, ``before`` and ``now`` are means over the test points in the metric's unit: on an empty site, with the volume
    this criterion received, and with what its carving left. ``performance_before`` and ``performance`` are the last two as
    shares of ``empty``. ``volume`` is the kept voxels over those of the maximum volume, ``volume_of_received`` over those
    this criterion received. ``curve`` has a point per candidate cutoff, ascending; the figures are those of its point at the
    cutoff taken.

    When a voxel is kept at one candidate and lost at a higher one, the curve is built from the masks before the slope limit
    (``includes_slope_limit`` false). The figures are then those of the final mask, traced on its own, so they always
    describe the mask that is exported.

    With *earlier* no candidate mask is built and no curve is traced: its points stay, the figures are those of the final mask,
    traced on its own, and the cutoff taken adds its point to the curve, in place of one with the same cutoff.

    Parameters
    ----------
    measure : PerformanceMeasure
        What the preprocessing of this criterion wrote.
    max_volume, received, decide : bool array, shape (X, Y, Z)
        The occupied voxels of the maximum volume, those this criterion received (what the previous one kept), and those of
        them it decides about (without the kept volume); the last holds at least one voxel.
    compared, scores : array, shape (X, Y, Z)
        The values the cutoff is compared with, and the scores a carve amount counts.
    mask_at : callable
        ``mask_at(cutoff)`` gives an object with the masks ``before_slope`` and ``final``.
    cutoff : float
        The cutoff taken.
    device
        As in :meth:`PerformanceMeasure.open_curve`.
    progress : callable, optional
        Called with the share of the work done, from 0 to 1, never lower than before; nothing is reported without it.
    earlier : EarlierCurve, optional
        The curve of an earlier run whose key is this run's.

    Raises
    ------
    RunCancelled
        When the active run context was cancelled, before the next mask or the next batch of a trace.
    """
    empty = float(measure.open_empty.sum())
    if empty <= 0.0:
        return None
    part = _parts_of(progress)
    max_volume_voxels = int(max_volume.sum())
    unit_per_weight = measure.scale / len(measure.points)

    def carve_amounts(cutoffs):
        return _carve_amounts(compared[decide], scores[decide], cutoffs)

    def open_weight(mask, report):
        return float(measure.open_weight(mask, device=device, progress=report).sum())

    if earlier is None:
        curve = _new_curve(measure, received, mask_at, _candidates(compared[decide], cutoff), device, part)
        nested = curve.nested
        before, performance_before = curve.open_before * unit_per_weight, curve.open_before / empty
        points = [_point(*values) for values in zip(curve.cutoffs, carve_amounts(curve.cutoffs), curve.open_at / empty,
                                                    curve.voxels_kept / max_volume_voxels)]
        if nested:
            chosen = int(np.searchsorted(curve.cutoffs, cutoff))
            open_now, kept = float(curve.open_at[chosen]), int(curve.voxels_kept[chosen])
        else:
            final = mask_at(cutoff).final
            open_now, kept = open_weight(final, part((1.0 + _MASKS_PART) / 2, 1.0)), int(final.sum())
    else:
        # Kept as the earlier curve has it, without checking the new mask against the others: the figures of the setting taken
        # are traced from the final mask either way.
        nested = earlier.includes_slope_limit
        before, performance_before = earlier.before, earlier.performance_before
        masks = mask_at(cutoff)
        open_now, kept = open_weight(masks.final, part(0.0, 1.0 if nested else 0.5)), int(masks.final.sum())
        open_at_point, kept_at_point = open_now, kept
        if not nested:      # the curve is of the masks before the slope limit, so its new point is too
            open_at_point, kept_at_point = open_weight(masks.before_slope, part(0.5, 1.0)), int(masks.before_slope.sum())
        taken = _point(cutoff, carve_amounts(np.array([cutoff]))[0], open_at_point / empty, kept_at_point / max_volume_voxels)
        points = sorted([p for p in earlier.points if p["cutoff"] != taken["cutoff"]] + [taken], key=lambda p: p["cutoff"])

    return {
        "metric": measure.metric,
        "unit": measure.unit,
        "empty": empty * unit_per_weight,
        "before": before,
        "now": open_now * unit_per_weight,
        "performance": open_now / empty,
        "performance_before": performance_before,
        "volume": kept / max_volume_voxels,
        "volume_of_received": kept / int(received.sum()),
        "points": len(measure.points),
        "curve": {"points": points, "chosen_cutoff": float(cutoff), "includes_slope_limit": nested},
    }


def curve_key(*, preprocessing_run_id: str, after_run_id: str | None, effective_values: dict,
              kept_volume_path: str | None) -> str:
    """The digest of everything the curve depends on: two runs with the same key have the same curve but for the point of the
    cutoff taken.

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
    ``begin_stage`` clears the folder."""
    try:
        summary = json.loads((Path(stage_folder) / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8"))
        block = summary["performance"]
        curve = block["curve"]
        points = [_point(*(point[name] for name in _POINT_FIELDS)) for point in curve["points"]]
        found = EarlierCurve(summary["performance_curve_key"], points, curve["includes_slope_limit"], float(block["before"]),
                             float(block["performance_before"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return found if points and isinstance(found.key, str) and isinstance(found.includes_slope_limit, bool) else None


def _point(cutoff, carve_amount, performance, volume) -> dict:
    """One point of the curve."""
    return dict(zip(_POINT_FIELDS, map(float, (cutoff, carve_amount, performance, volume))))


class _NewCurve(NamedTuple):
    """The curve over ascending *cutoffs*: at each the open weight and the voxels kept, the open weight of the volume received,
    and whether the masks are nested with the slope limit (else they are those before it)."""
    cutoffs: np.ndarray
    open_at: np.ndarray
    voxels_kept: np.ndarray
    open_before: float
    nested: bool


def _new_curve(measure, received: np.ndarray, mask_at, candidates: np.ndarray, device, part) -> _NewCurve:
    """The curve at *candidates*: a mask for each, then one trace. *part* gives the progress of a part (:func:`_parts_of`)."""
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
    # Masks that are not nested leave the second half of the traces' part to the trace of the final mask.
    histogram = measure.open_curve(bins, count + 1, device=device,
                                   progress=part(_MASKS_PART, 1.0 if nested else (1.0 + _MASKS_PART) / 2))
    # Entry j: the weight of the rays whose smallest bin is above j, which are open at candidate j.
    open_above = np.cumsum(histogram[::-1])[::-1][1:]
    return _NewCurve(candidates, open_above[:count], counts.voxels_kept, float(histogram[-1]), nested)


def _parts_of(progress: Callable[[float], None] | None):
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


def _candidates(compared: np.ndarray, cutoff: float) -> np.ndarray:
    """The cutoffs of the curve, ascending and distinct: from just below the smallest of the values *compared* that is above
    0, which carves every voxel with a score, to the largest, which carves nothing; with *cutoff* among them."""
    finite = compared[np.isfinite(compared)]
    carves_nothing = max(float(finite.max()), 0.0) if finite.size else 0.0
    from_scores = candidate_cutoffs(compared, _CANDIDATES).astype(np.float64)
    return np.unique(np.concatenate([from_scores, [carves_nothing, float(cutoff)]]))


def _count_masks(mask_of, candidates: np.ndarray, received: np.ndarray, report) -> _MaskCounts | None:
    """The counts of the masks ``mask_of(cutoff)`` of *candidates*, from the lowest to the highest, over the voxels *received*
    (a mask holds no other); None when one of them lacks a voxel of the one before it. *report* is told the share of the masks
    done after each one, and the run can be cancelled before each one."""
    context = active_context()
    previous = np.zeros(int(received.sum()), dtype=bool)
    masks_holding, voxels_kept = np.zeros(previous.shape, dtype=np.int32), []
    for done, cutoff in enumerate(candidates, start=1):
        if context is not None:
            context.raise_if_cancelled()
        kept = mask_of(float(cutoff))[received]
        if (previous & ~kept).any():
            return None
        masks_holding += kept
        voxels_kept.append(int(kept.sum()))
        previous = kept
        report(done / len(candidates))
    return _MaskCounts(masks_holding, np.array(voxels_kept))


def _carve_amounts(compared: np.ndarray, scores: np.ndarray, candidates: np.ndarray) -> np.ndarray:
    """Per candidate, the *scores* of the voxels whose value *compared* is above it over the scores of all of them, as
    :func:`~urbansolarcarver.scoring.carve_fraction_threshold` counts them: without the values that are not finite. 0 when no
    voxel has a score. The candidates are compared in the values' own type, as the mask compares them: a cutoff that rounds to
    a value keeps its voxels."""
    finite = np.isfinite(compared) & np.isfinite(scores)
    order = np.argsort(compared[finite])
    ascending, mass = compared[finite][order], scores[finite][order].astype(np.float64)
    # Entry i: the score of the voxels from the i-th smallest value up.
    mass_from = np.concatenate([np.cumsum(mass[::-1])[::-1], [0.0]])
    if mass_from[0] <= 0.0:
        return np.zeros(len(candidates))
    return mass_from[np.searchsorted(ascending, candidates.astype(compared.dtype), side="right")] / mass_from[0]
