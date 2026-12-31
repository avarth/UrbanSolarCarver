"""
UrbanSolarCarver View Curve Module

The view kept and the volume kept at every candidate cutoff of a per-voxel
field, from one trace. Thresholding keeps a voxel when its value is at or
below the cutoff, so a sight line is open exactly when the smallest value
among the occupied voxels it crosses is above the cutoff.
:func:`candidate_cutoffs` picks the cutoffs, :func:`bins_of` turns each
occupied voxel's value into the number of candidates below it, and
:meth:`ViewMeasure.open_curve` traces every sight line once and adds its
weight to the bin of the smallest bin it crosses. A sight line whose
smallest bin is ``b`` is open at ``candidates[j]`` exactly when
``b >= j + 1``; :func:`view_kept_per_candidate` sums the histogram that way.

Core Functions
--------------
1. candidate_cutoffs(values, count) -> (K,) ascending cutoffs
2. bins_of(values, occupied, candidates) -> int32 bin per voxel
3. view_kept_per_candidate(histogram, open_empty_total) -> (K,)
4. volume_kept_per_candidate(values, occupied, candidates) -> (K,)
"""

from __future__ import annotations

import numpy as np


def candidate_cutoffs(values: np.ndarray, count: int = 4096) -> np.ndarray:
    """At most *count* ascending, distinct cutoffs at equal steps of rank over the finite *values* above 0.

    The first is the value just below the smallest of them, so it carves
    every voxel that holds a score; the last is the largest, which carves
    none. Empty when no value is above 0.
    """
    scores = np.asarray(values).ravel()
    scores = np.sort(scores[np.isfinite(scores) & (scores > 0)])
    if scores.size == 0:
        return scores
    ranks = np.round(np.linspace(0, scores.size - 1, min(int(count), scores.size))).astype(np.int64)
    candidates = np.unique(scores[ranks])
    candidates[0] = np.nextafter(candidates[0], -np.inf)
    return candidates


def bins_of(values: np.ndarray, occupied: np.ndarray, candidates: np.ndarray) -> np.ndarray:
    """Per voxel, int32 in the grid's shape: the number of *candidates* below its value where occupied.

    An occupied voxel gets 0 to ``len(candidates)`` (minus infinity gives
    0); a free one gets ``len(candidates) + 1``, the bin count, which the
    trace reads as nothing there.
    """
    values = np.asarray(values)
    bins = np.searchsorted(candidates, values, side="left").astype(np.int32)
    return np.where(np.asarray(occupied, dtype=bool), bins, np.int32(len(candidates) + 1)).astype(np.int32)


def view_kept_per_candidate(histogram: np.ndarray, open_empty_total: float) -> np.ndarray:
    """Entry ``j``: the view kept at ``candidates[j]``, the weight of the bins above ``j`` over *open_empty_total*.

    *histogram* is what :meth:`ViewMeasure.open_curve` returns, of length
    ``len(candidates) + 2``; *open_empty_total* the summed open weight of
    an empty site.
    """
    above = np.cumsum(np.asarray(histogram, dtype=np.float64)[::-1])[::-1]
    return above[1:-1] / float(open_empty_total)


def volume_kept_per_candidate(values: np.ndarray, occupied: np.ndarray, candidates: np.ndarray) -> np.ndarray:
    """The share of the occupied voxels whose value is at or below each candidate."""
    kept = np.sort(np.asarray(values)[np.asarray(occupied, dtype=bool)].ravel())
    if kept.size == 0:
        return np.zeros(len(candidates), dtype=np.float64)
    return np.searchsorted(kept, candidates, side="right") / kept.size
