"""One trace gives the view kept at every cutoff (view_curve.py, ViewMeasure.open_curve).

Thresholding keeps a voxel when its value is at or below the cutoff, so a sight line is open exactly when the smallest
value among the occupied voxels it crosses is above the cutoff. The scene: a 12 m grid of 1 m voxels; nine test points
on a neighbour's facade at y = 11 m facing south (-y), whose wall (the layer y = 11) is in the skin mass; a block of
occupied voxels in front of them with seeded random values, some 0 and some minus infinity (a kept volume), and ties.
Two regions, the first traced in two parts.
"""
import numpy as np
import pytest
import torch

from urbansolarcarver.envelope.view_curve import (
    bins_of, candidate_cutoffs, view_kept_per_candidate, volume_kept_per_candidate,
)
from urbansolarcarver.rays.warp_kernels import dda_backend_available

pytestmark = pytest.mark.skipif(not dda_backend_available(torch.device("cpu")), reason="Warp CPU unavailable")

RES = 12
SOUTH = {"name": "South", "outline": [[150, 0], [210, 0], [210, 20], [150, 20]]}
LOW = {"name": "Low", "outline": [[160, -20], [200, -20], [200, 0], [160, 0]]}


def _scene():
    """The measure, the occupied voxels and their values."""
    from urbansolarcarver.envelope.view_measure import ViewMeasure
    from urbansolarcarver.settings.view_regions import view_cells
    cells = view_cells([SOUTH, LOW], 0.0, 2.0)
    first_of_low = int(np.argmax(cells.region_of_cell == 1))
    parts = [(0, first_of_low // 2), (first_of_low // 2, first_of_low), (first_of_low, len(cells.weights))]
    occupied = np.zeros((RES,) * 3, dtype=bool)
    occupied[1:11, 2:9, 0:7] = True
    skin = occupied.copy()
    skin[:, 11, :] = True
    points = np.array([[x, 11.0, z] for x in (3.0, 6.0, 9.0) for z in (1.0, 4.0, 7.0)])
    measure = ViewMeasure(
        cells=cells, region_names=["South", "Low"], points=points, normals=np.tile([0.0, -1.0, 0.0], (9, 1)),
        point_weights=None, parts=parts, skip_bits=[None] * 3, ray_length=30.0, rays_per_patch=4,
        origin=np.zeros(3), extent=float(RES), resolution=RES, skin_bits=np.packbits(skin.ravel()))
    rng = np.random.default_rng(7)
    values = np.round(rng.uniform(0.0, 5.0, occupied.shape), 1)        # ties at a tenth
    values[rng.random(occupied.shape) < 0.1] = 0.0
    values[1:11, 2:9, 0:2] = -np.inf                                    # a kept volume at the bottom
    values[~occupied] = 0.0
    return measure, occupied, values


def test_bins_count_the_candidates_below_a_value():
    candidates = np.array([1.0, 2.0, 4.0])
    values = np.array([-np.inf, 1.0, 1.5, 4.0, 9.0, 0.0]).reshape(6, 1, 1)
    occupied = np.array([1, 1, 1, 1, 1, 0], dtype=bool).reshape(6, 1, 1)
    assert bins_of(values, occupied, candidates).ravel().tolist() == [0, 0, 1, 2, 3, 4]


def test_the_candidates_start_below_the_smallest_score_and_end_at_the_largest():
    values = np.array([-np.inf, 0.0, np.nan, 3.0, 1.0, 2.0, 2.0, 5.0])
    candidates = candidate_cutoffs(values, count=3)
    assert candidates.tolist() == [np.nextafter(1.0, -np.inf), 2.0, 5.0]
    assert candidate_cutoffs(values).tolist() == [np.nextafter(1.0, -np.inf), 2.0, 3.0, 5.0]
    assert candidate_cutoffs(np.array([-np.inf, 0.0])).size == 0


def test_the_volume_kept_is_the_share_of_occupied_voxels_at_or_below_a_candidate():
    values = np.array([-np.inf, 1.0, 2.0, 4.0, 7.0])
    occupied = np.array([1, 1, 1, 1, 0], dtype=bool)
    assert volume_kept_per_candidate(values, occupied, np.array([0.5, 2.0, 4.0])).tolist() == [0.25, 0.75, 1.0]


def test_the_curve_matches_a_measure_at_every_candidate():
    measure, occupied, values = _scene()
    candidates = candidate_cutoffs(values[occupied], count=8)
    bins = bins_of(values, occupied, candidates)
    bin_count = len(candidates) + 1
    histogram, _ = measure.open_curve(bins, bin_count, device="cpu")
    open_empty_total = measure.open_weight(np.zeros_like(occupied), device="cpu").sum()
    from_curve = view_kept_per_candidate(histogram, open_empty_total)
    from_measures = np.array([measure.open_weight(occupied & (values <= c), device="cpu").sum() / open_empty_total
                              for c in candidates])
    assert 0.0 < from_measures.min() < from_measures.max() < 1.0      # the scene carves some view, not all
    assert np.allclose(from_curve, from_measures, atol=1e-9)


def test_the_last_bin_is_the_view_with_nothing_carved():
    measure, occupied, values = _scene()
    candidates = candidate_cutoffs(values[occupied], count=16)
    bins, bin_count = bins_of(values, occupied, candidates), len(candidates) + 1
    histogram, open_start = measure.open_curve(bins, bin_count, device="cpu")
    assert histogram.shape == (bin_count + 1,) and open_start.shape == (2, len(measure.points))
    assert np.allclose(open_start, measure.open_weight(occupied, device="cpu"))
    assert histogram[bin_count] == pytest.approx(open_start.sum())


def test_the_view_kept_never_falls_as_the_cutoff_falls():
    measure, occupied, values = _scene()
    candidates = candidate_cutoffs(values[occupied])
    histogram, _ = measure.open_curve(bins_of(values, occupied, candidates), len(candidates) + 1, device="cpu")
    total = measure.open_weight(np.zeros_like(occupied), device="cpu").sum()
    assert np.all(np.diff(view_kept_per_candidate(histogram, total)) <= 1e-12)    # candidates ascend


def test_the_histogram_holds_every_sub_ray_the_measure_counts():
    measure, occupied, values = _scene()
    candidates = candidate_cutoffs(values[occupied], count=16)
    histogram, open_start = measure.open_curve(bins_of(values, occupied, candidates), len(candidates) + 1,
                                               device="cpu")
    blocked_weight_with_the_max_volume = (measure.open_weight(np.zeros_like(occupied), device="cpu").sum()
                                          - measure.open_weight(occupied, device="cpu").sum())
    assert blocked_weight_with_the_max_volume > 0.0
    assert histogram.sum() == pytest.approx(open_start.sum() + blocked_weight_with_the_max_volume)


def test_a_bin_grid_of_another_size_is_refused():
    measure, _, _ = _scene()
    with pytest.raises(ValueError, match="bin_of_voxel has 125 cells"):
        measure.open_curve(np.zeros((5, 5, 5), dtype=np.int32), 3, device="cpu")
