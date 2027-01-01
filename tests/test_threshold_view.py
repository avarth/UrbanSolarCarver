"""Unit tests for the thresholding of the view mode.

They use a single column of four voxels and a stub measure, so nothing is
preprocessed or ray traced.
"""
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from urbansolarcarver.api_core import _threshold_view as view
from urbansolarcarver.api_core._threshold_shared import Criterion, Masking, Voxels
from urbansolarcarver.settings.pydantic_schemas import ThresholdSpec
from urbansolarcarver.run_context import RunContext, run_context

SCORES = np.array([1.0, 2.0, 3.0, 4.0], dtype=np.float32).reshape(1, 1, 4)
# Each sight line is (test point, voxel it crosses, weight). The last one is
# never blocked, so 6 of the total weight of 10 are open before any carving.
SIGHT_LINES = [(0, 0, 1.0), (0, 1, 0.5), (0, 2, 0.5), (1, 3, 2.0), (1, None, 6.0)]
# Height of the highest test point whose view each voxel blocks. This is what
# view_from_height compares with the requested height.
HEIGHTS = np.array([0.0, 0.0, 0.0, 3.0], dtype=np.float32).reshape(1, 1, 4)


class StubMeasure:
    """View measure of one region with two test points, 0 m and 3 m high."""
    region_names = ["Region"]
    points = np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 3.0]])
    open_empty_of_cell = north_deg = None

    def __init__(self, sight_lines=SIGHT_LINES, targets=None):
        self.sight_lines, self.targets = sight_lines, targets
        self.open_empty = self.open_weight(np.zeros(SCORES.shape))

    def open_weight(self, occupancy, device=None, progress=None):
        occupied, total = np.asarray(occupancy).ravel().astype(bool), np.zeros((1, 2))
        for point, voxel, weight in self.sight_lines:
            total[0, point] += 0.0 if voxel is not None and occupied[voxel] else weight
        return total

    def open_by_cell(self, occupancy, device=None, progress=None):
        return self.open_weight(occupancy), np.zeros(1)

    def open_curve(self, bin_of_voxel, bin_count, device=None, progress=None):
        bins, histogram = np.asarray(bin_of_voxel).ravel(), np.zeros(bin_count + 1)
        for _, voxel, weight in self.sight_lines:
            histogram[bin_count if voxel is None else bins[voxel]] += weight
        return histogram, self.open_weight(bins.reshape(SCORES.shape) < bin_count)


def _carve(method, value, *, protected=(), values=SCORES, measure=None, carve_above=False):
    """Return the carving and the (code, values) of each reported issue."""
    received, held = np.ones(SCORES.shape, dtype=bool), np.zeros(SCORES.shape, dtype=bool)
    held[0, 0, list(protected)] = True
    voxels = Voxels(received, received, held, received & ~held, has_kept_volume=bool(protected))
    effective = {"carve_above": carve_above, "carve_above_min_consecutive": 1, "max_slope_deg": None}
    criterion = Criterion(
        pre=SimpleNamespace(manifest=SimpleNamespace(view_points_top_m=3.0)), previous=None, settings=None,
        options=SimpleNamespace(device=None), effective=effective, threshold=ThresholdSpec(method=method, value=value),
        voxels=voxels, masking=Masking.of(voxels, values, effective), out_path=Path("thr"))
    with run_context(RunContext()) as context:
        carving = view.carve_measured(criterion, measure or StubMeasure())
    return carving, [(issue.code, issue.values) for issue in context.issues]


def _kept(carving):
    return carving.masks.final[0, 0].tolist()


def test_reachable_share_carves_as_little_as_possible():
    carving, issues = _carve("view_kept", 0.7)
    assert _kept(carving) == [True, True, True, False] and carving.value == 3.0
    assert carving.summary["view"]["view_kept"] == pytest.approx(0.8)
    assert issues == []


def test_share_already_met_carves_nothing():
    carving, issues = _carve("view_kept", 0.6)
    assert _kept(carving) == [True] * 4
    assert issues == [("nothing_carved", {"rule": "view_kept"})]


def test_unreachable_share_carves_for_the_largest_view():
    # Voxel 3 blocks 2 of 10 and stays, so 8 of 10 can be open at most.
    carving, issues = _carve("view_kept", 0.9, protected=[3])
    assert _kept(carving) == [False, False, False, True]
    assert carving.summary["view"]["view_kept"] == pytest.approx(0.8)
    assert issues == [("view_kept_not_reached", {"most_percent": "80.0"}),
                      ("everything_carved", {"rule": "view_kept", "others_remain": True})]


def test_carving_that_opens_no_view_is_avoided():
    carving, issues = _carve("view_kept", 0.9, protected=[3], measure=StubMeasure([(0, 3, 4.0), (1, None, 6.0)]))
    assert _kept(carving) == [True] * 4
    assert issues == [("view_kept_not_reached", {"most_percent": "60.0"})]


@pytest.mark.parametrize("protected, others_remain", [([], False), ([3], True)])
def test_carving_everything_with_carve_above_is_reported(protected, others_remain):
    # The cutoff alone keeps voxel 1. The run that starts at voxel 0 takes it.
    scores = np.array([4.0, 1.0, 4.0, 4.0], dtype=np.float32).reshape(1, 1, 4)
    measure = StubMeasure([(0, 0, 4.0), (1, None, 6.0)])
    carving, issues = _carve("view_kept", 0.9, values=scores, protected=protected, measure=measure, carve_above=True)
    assert carving.masks.by_cutoff[0, 0, 1] and not carving.masks.final[0, 0, :3].any()
    assert issues == [("everything_carved", {"rule": "view_kept", "others_remain": others_remain})]


def test_share_without_any_score_has_no_curve():
    carving, issues = _carve("view_kept", 0.9, values=np.zeros_like(SCORES))
    assert _kept(carving) == [True] * 4 and carving.summary["view"]["curve"] is None
    assert issues == [("view_kept_not_reached", {"most_percent": "60.0"})]


def test_curve_of_a_share_starts_at_the_smallest_share():
    curve = _carve("view_kept", 0.7)[0].summary["view"]["curve"]
    assert (curve["against"], curve["chosen"]) == ("view_kept", 0.7)
    assert [point["value"] for point in curve["points"]] == pytest.approx([0.6, 0.8, 0.85, 1.0])
    assert [point["volume_kept"] for point in curve["points"]] == [1.0, 0.75, 0.5, 0.0]


def test_height_carves_the_voxels_that_block_a_counted_point():
    carving, issues = _carve("view_from_height", 2.0, values=HEIGHTS)
    assert _kept(carving) == [True, True, True, False]
    assert (carving.value, carving.value_unit) == (2.0, "m")
    assert carving.summary["view"]["counted"]["view_kept"] == 1.0
    assert issues == []


def test_height_reports_a_view_lost_to_the_kept_volume():
    carving, issues = _carve("view_from_height", 2.0, values=HEIGHTS, protected=[3])
    assert _kept(carving) == [True] * 4
    assert issues == [
        ("nothing_carved", {"rule": "view_from_height", "from_height_m": "2", "beside_kept_volume": True}),
        ("view_counted_points_lose_view", {"from_height_m": "2", "kept_percent": "75.0"})]


def test_height_zero_counts_every_test_point():
    carving, issues = _carve("view_from_height", 0.0, values=HEIGHTS)
    assert _kept(carving) == [False] * 4
    assert issues == [("everything_carved", {"rule": "view_from_height", "from_height_m": "0", "others_remain": False})]


def test_height_that_leaves_only_the_kept_volume_says_that_something_remains():
    _, issues = _carve("view_from_height", 0.0, values=HEIGHTS, protected=[1])
    assert ("everything_carved", {"rule": "view_from_height", "from_height_m": "0", "others_remain": True}) in issues


def test_height_above_the_test_points_is_reported():
    carving, issues = _carve("view_from_height", 5.0, values=HEIGHTS)
    assert _kept(carving) == [True] * 4
    assert issues == [("view_height_above_points", {"from_height_m": "5", "highest_point_m": "3"})]


@pytest.mark.parametrize("targets, looking_at", [(None, "regions"), (object(), "targets")])
def test_no_view_on_an_empty_site_carves_nothing(targets, looking_at):
    carving, issues = _carve("view_kept", 0.9, measure=StubMeasure([], targets))
    assert _kept(carving) == [True] * 4
    assert issues == [("view_no_open_rays", {"looking_at": looking_at})]


def test_user_cutoff_is_applied_and_measured_without_a_curve():
    carving, issues = _carve("cutoff", 2.5)
    assert _kept(carving) == [True, True, False, False]
    assert carving.summary["view"]["view_kept"] == pytest.approx(0.85) and carving.summary["view"]["curve"] is None
    assert issues == []


def test_nothing_to_decide_still_measures_the_view():
    carving, issues = _carve("view_kept", 0.9, protected=[0, 1, 2, 3])
    assert _kept(carving) == [True] * 4 and carving.value == 0.0
    assert carving.summary["view"]["view_kept"] == pytest.approx(0.6) and issues == []
