"""A performance measure and the masks of a column of voxels, for the tests of the performance readout's arithmetic
(api_core/_performance_readout.py) without tracing; and a record of the curves a test builds."""
from types import SimpleNamespace

import numpy as np

# What record_curves_built records for one new curve.
FRESH_CURVE = ["candidate masks", "curve trace"]


class StubMeasure:
    """A measure with a short list of rays, each the heights of the voxels it crosses and its weight, two test points and
    a scale of 10."""
    metric, unit, scale = "sky_component", "%", 10.0
    points = np.zeros((2, 3))

    def __init__(self, rays, reaching=1.0):
        self.rays = rays
        self.open_empty = np.full(2, sum(weight for _, weight in rays) / 2 * reaching)

    def open_curve(self, bin_of_voxel, bin_count, device=None, progress=None):
        bins = np.minimum(np.asarray(bin_of_voxel).ravel(), bin_count)
        histogram = np.zeros(bin_count + 1)
        for voxels, weight in self.rays:
            histogram[min([bins[v] for v in voxels], default=bin_count)] += weight
        return histogram

    def open_weight(self, occupancy, device=None, progress=None):
        occupied = np.asarray(occupancy).ravel().astype(bool)
        weight = sum(weight for voxels, weight in self.rays if not any(occupied[v] for v in voxels))
        return np.full(2, weight / 2)


def masks(final, before_slope=None):
    """What ``mask_at`` gives, as far as the readout reads it."""
    return SimpleNamespace(final=final, before_slope=final if before_slope is None else before_slope)


def nested_masks(occupied, scores, never_carved=None):
    """A ``mask_at`` that keeps the *occupied* voxels whose score is at most the cutoff, and those *never_carved*."""
    def mask_at(cutoff):
        kept = occupied & (scores <= cutoff)
        return masks(kept if never_carved is None else kept | never_carved)
    return mask_at


def not_nested_masks(nested, voxel, from_cutoff):
    """The masks of *nested* with a slope limit that takes *voxel* off those of *from_cutoff* and above only."""
    def mask_at(cutoff):
        before = nested(cutoff).final
        final = before.copy()
        if cutoff >= from_cutoff:
            final[voxel] = False
        return masks(final, before)
    return mask_at


def record_curves_built(monkeypatch):
    """The list that gets the names of the two costly parts of every curve built from now on, in the order they run: the
    candidate masks and the curve trace."""
    from urbansolarcarver.api_core import _performance_readout
    from urbansolarcarver.envelope.performance_measure import PerformanceMeasure
    built = []
    count_masks, open_curve = _performance_readout._count_masks, PerformanceMeasure.open_curve

    def counted_masks(*args, **kwargs):
        built.append("candidate masks")
        return count_masks(*args, **kwargs)

    def counted_curve(self, *args, **kwargs):
        built.append("curve trace")
        return open_curve(self, *args, **kwargs)

    monkeypatch.setattr(_performance_readout, "_count_masks", counted_masks)
    monkeypatch.setattr(PerformanceMeasure, "open_curve", counted_curve)
    return built
