"""Compute the view and the volume that remain at many cutoffs.

The cutoff is the number that decides the carving: a voxel whose value is above
it is carved. A higher cutoff therefore keeps more volume and blocks more of the
view. A candidate is a cutoff that is tried. The functions here give the volume
and the view at each candidate, and the view needs only one trace of the rays.

Conventions
-----------
K is the number of candidate cutoffs, in ascending order and numbered from 0.

Background
----------
The value of a voxel is its score, after score smoothing and `carve_above`.
Under `view_from_height` it is a height in metres. A voxel that must be kept has
the value minus infinity, which is below every cutoff.

The bin of a voxel is the number of the first candidate that keeps it. The bin
is K if no candidate does. The building that candidate j leaves consists of the
voxels with bins 0 to j.

A sight line is a ray from a test point to a part of the view. A voxel on it can
block it if it lies in front of the test surface. A skin voxel can block it only
if there is no mass behind the voxel (see the Background of carving.py). At
candidate j, such a voxel blocks the sight line if its bin is j or less. Only
the smallest of these bins matters, so one trace gives the result for all
candidates. `ViewMeasure.open_curve` does this trace.
"""

from __future__ import annotations

import numpy as np


def candidate_cutoffs(values: np.ndarray, count: int = 4096) -> np.ndarray:
    """Return cutoffs that are spread evenly over the sorted values.

    The values are sorted, and cutoffs are taken at equal distances in this
    order. From one cutoff to the next, the number of carved voxels therefore
    changes by about the same amount. The step is larger where many voxels have
    the same value, and there are then fewer cutoffs.

    Parameters
    ----------
    values : array
        Values of the voxels. Only finite values above 0 are used.
    count : int
        Largest number of cutoffs. Must be at least 2.

    Returns
    -------
    (K,) array
        Cutoffs in ascending order, without repetitions. The first lies just
        below the smallest value, so it carves every voxel with a value above 0.
        The last is the largest finite value, which carves none of the voxels
        used. If all values are equal, only the first is returned. The array is
        empty if no finite value is above 0.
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
    """Return the bin of each voxel (see Background).

    Parameters
    ----------
    values : array
        Values of the voxels. Minus infinity gives bin 0. Infinity gives bin K.
    occupied : bool array of the same shape
        Voxels that are part of the building.
    candidates : (K,) array
        Cutoffs in ascending order.

    Returns
    -------
    int32 array of the same shape
        Bins from 0 to K. An empty voxel gets K + 1, which blocks nothing in
        `ViewMeasure.open_curve`.
    """
    values = np.asarray(values)
    bins = np.searchsorted(candidates, values, side="left").astype(np.int32)
    return np.where(np.asarray(occupied, dtype=bool), bins, np.int32(len(candidates) + 1)).astype(np.int32)


def view_kept_per_candidate(histogram: np.ndarray, open_empty_total: float) -> np.ndarray:
    """Return the share of the view that is kept at each cutoff.

    Parameters
    ----------
    histogram : (K + 2,) array
        Weight of the sight lines for each smallest bin, from
        `ViewMeasure.open_curve`. The last entry is for the sight lines that no
        voxel blocks.
    open_empty_total : float
        Weight of all open sight lines on an empty site. Must not be 0.

    Returns
    -------
    (K,) float64 array
        Entry j is the sum of `histogram` after bin j, divided by
        `open_empty_total`.
    """
    above = np.cumsum(np.asarray(histogram, dtype=np.float64)[::-1])[::-1]
    return above[1:-1] / float(open_empty_total)


def volume_kept_per_candidate(values: np.ndarray, occupied: np.ndarray, candidates: np.ndarray) -> np.ndarray:
    """Return the share of the occupied voxels that each cutoff keeps.

    Parameters
    ----------
    values, occupied, candidates
        As in `bins_of`.

    Returns
    -------
    (K,) float64 array
        Shares from 0 to 1. All are 0 if no voxel is occupied.
    """
    kept = np.sort(np.asarray(values)[np.asarray(occupied, dtype=bool)].ravel())
    if kept.size == 0:
        return np.zeros(len(candidates), dtype=np.float64)
    return np.searchsorted(kept, candidates, side="right") / kept.size
