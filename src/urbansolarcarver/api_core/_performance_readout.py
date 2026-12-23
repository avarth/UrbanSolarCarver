"""The performance and the volume of a weighted criterion's carving, with the curve of both over the candidate cutoffs.

The performance is what still reaches the test surfaces, in the mode's check metric, as a share of what an empty site gives
them (:mod:`~urbansolarcarver.performance_measure`); the volume is the share of the maximum volume that is kept. The masks the
candidate cutoffs give are nested: a voxel kept at one cutoff is kept at every higher one. So each voxel has one candidate from
which it is kept, and one trace of the rays gives the performance at every candidate.
"""
from __future__ import annotations

from typing import Iterable, NamedTuple

import numpy as np

from ..view_curve import candidate_cutoffs

# The most cutoffs the curve takes from the scores; the cutoff taken and the one that carves nothing are added to them. Every
# cutoff builds a mask, most of it the slope limit's work: on the district example (232 voxels a side) 33 masks take 6 s and
# 129 take 23 s. The figures at the cutoff taken are exact with any number. Between the points, read against the carve amount,
# the curve of 32 stays within 0.2 points (performance) and 1.6 points (volume) of that of 128 on three examples.
_CANDIDATES = 32


class _MaskCounts(NamedTuple):
    """What is kept of the masks of ascending cutoffs: per received voxel the number of masks that hold it, per mask its
    voxels."""
    masks_holding: np.ndarray
    voxels_kept: np.ndarray


def performance_block(measure, *, max_volume: np.ndarray, received: np.ndarray, decide: np.ndarray, compared: np.ndarray,
                      scores: np.ndarray, mask_at, cutoff: float, device=None, progress=None) -> dict | None:
    """The run summary's "performance" block, or None when nothing reaches the test surfaces on an empty site.

    ``empty``, ``before`` and ``now`` are means over the test points in the metric's unit: on an empty site, with the volume
    this criterion received, and with what its carving left. ``performance_before`` and ``performance`` are the last two as
    shares of ``empty``. ``volume`` is the kept voxels over those of the maximum volume, ``volume_of_received`` over those
    this criterion received. ``curve`` has a point per candidate cutoff, ascending; the figures are those of its point at the
    cutoff taken.

    When a voxel is kept at one candidate and lost at a higher one, the curve is built from the masks before the slope limit
    (``includes_slope_limit`` false). The figures are then those of the final mask, traced on its own, so they always
    describe the mask that is exported.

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
    device, progress
        As in :meth:`PerformanceMeasure.open_curve`.
    """
    empty = float(measure.open_empty.sum())
    if empty <= 0.0:
        return None
    candidates = _candidates(compared[decide], cutoff)
    counts = _count_masks((mask_at(c).final for c in candidates), received)
    nested = counts is not None
    if not nested:
        counts = _count_masks((mask_at(c).before_slope for c in candidates), received)
        if counts is None:
            raise RuntimeError("thresholding: a higher cutoff lost a voxel before the slope limit")

    # A voxel's bin is the first candidate that keeps it. The last bin is for a received voxel that no candidate keeps (the
    # slope limit can take some even when the cutoff carves nothing): it blocks only before this criterion's carving.
    count = len(candidates)
    bins = np.full(received.shape, count + 1, dtype=np.int32)
    bins[received] = count - counts.masks_holding
    histogram = measure.open_curve(bins, count + 1, device=device, progress=progress)
    # Entry j: the weight of the rays whose smallest bin is above j, which are open at candidate j.
    open_above = np.cumsum(histogram[::-1])[::-1][1:]
    open_at, open_before = open_above[:count], float(histogram[-1])

    max_volume_voxels, received_voxels = int(max_volume.sum()), int(received.sum())
    carve_amounts = _carve_amounts(compared[decide], scores[decide], candidates)
    points = [{"cutoff": float(candidates[j]), "carve_amount": float(carve_amounts[j]),
               "performance": float(open_at[j]) / empty, "volume": int(counts.voxels_kept[j]) / max_volume_voxels}
              for j in range(count)]

    if nested:
        chosen = int(np.searchsorted(candidates, cutoff))
        open_now, kept = float(open_at[chosen]), int(counts.voxels_kept[chosen])
    else:
        final = mask_at(cutoff).final
        open_now, kept = float(measure.open_weight(final, device=device, progress=progress).sum()), int(final.sum())

    unit_per_weight = measure.scale / len(measure.points)
    return {
        "metric": measure.metric,
        "unit": measure.unit,
        "empty": empty * unit_per_weight,
        "before": open_before * unit_per_weight,
        "now": open_now * unit_per_weight,
        "performance": open_now / empty,
        "performance_before": open_before / empty,
        "volume": kept / max_volume_voxels,
        "volume_of_received": kept / received_voxels,
        "points": len(measure.points),
        "curve": {"points": points, "chosen_cutoff": float(cutoff), "includes_slope_limit": nested},
    }


def _candidates(compared: np.ndarray, cutoff: float) -> np.ndarray:
    """The cutoffs of the curve, ascending and distinct: from just below the smallest of the values *compared* that is above
    0, which carves every voxel with a score, to the largest, which carves nothing; with *cutoff* among them."""
    finite = compared[np.isfinite(compared)]
    carves_nothing = max(float(finite.max()), 0.0) if finite.size else 0.0
    from_scores = candidate_cutoffs(compared, _CANDIDATES).astype(np.float64)
    return np.unique(np.concatenate([from_scores, [carves_nothing, float(cutoff)]]))


def _count_masks(masks: Iterable[np.ndarray], received: np.ndarray) -> _MaskCounts | None:
    """The counts of *masks*, given from the lowest cutoff to the highest, over the voxels *received* (a mask holds no
    other); None when one of them lacks a voxel of the one before it."""
    previous = np.zeros(int(received.sum()), dtype=bool)
    masks_holding, voxels_kept = np.zeros(previous.shape, dtype=np.int32), []
    for mask in masks:
        kept = mask[received]
        if (previous & ~kept).any():
            return None
        masks_holding += kept
        voxels_kept.append(int(kept.sum()))
        previous = kept
    return _MaskCounts(masks_holding, np.array(voxels_kept))


def _carve_amounts(compared: np.ndarray, scores: np.ndarray, candidates: np.ndarray) -> np.ndarray:
    """Per candidate, the *scores* of the voxels whose value *compared* is above it over the scores of all of them, as
    :func:`~urbansolarcarver.scoring.carve_fraction_threshold` counts them: without the values that are not finite. 0 when no
    voxel has a score."""
    finite = np.isfinite(compared) & np.isfinite(scores)
    order = np.argsort(compared[finite])
    ascending, mass = compared[finite][order], scores[finite][order].astype(np.float64)
    # Entry i: the score of the voxels from the i-th smallest value up.
    mass_from = np.concatenate([np.cumsum(mass[::-1])[::-1], [0.0]])
    if mass_from[0] <= 0.0:
        return np.zeros(len(candidates))
    return mass_from[np.searchsorted(ascending, candidates, side="right")] / mass_from[0]
