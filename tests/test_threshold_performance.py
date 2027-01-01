"""Unit tests for the thresholding of the weighted modes.

They use a single column of four voxels and a stub measure, so nothing is
preprocessed or ray traced.
"""
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from _readout_stubs import StubMeasure
from urbansolarcarver.api_core import _threshold_performance as performance
from urbansolarcarver.api_core._threshold_shared import Criterion, Masking, Voxels, carve_at_cutoff
from urbansolarcarver.errors import StageChainError
from urbansolarcarver.settings.pydantic_schemas import ThresholdSpec
from urbansolarcarver.run_context import RunContext, run_context

SCORES = np.array([1.0, 2.0, 3.0, 4.0], dtype=np.float32).reshape(1, 1, 4)
# Each ray is (voxels crossed, weight). The last ray is never blocked, so 6 of
# the total weight of 10 arrive before any carving.
RAYS = [([0], 1.0), ([1], 0.5), ([2], 0.5), ([3], 2.0), ([], 6.0)]


def _criterion(method, value, *, protected=(), values=SCORES, carve_above=False):
    received = np.ones(SCORES.shape, dtype=bool)
    held = np.zeros(SCORES.shape, dtype=bool)
    held[0, 0, list(protected)] = True
    voxels = Voxels(received, received, held, received & ~held, has_kept_volume=bool(protected))
    effective = {"carve_above": carve_above, "carve_above_min_consecutive": 1, "max_slope_deg": None}
    pre = SimpleNamespace(manifest=SimpleNamespace(run_id="run", performance_measure_path=None), manifest_path=Path("pre/manifest.json"))
    return Criterion(pre=pre, previous=None, settings=SimpleNamespace(kept_volume_path=None), options=SimpleNamespace(device=None),
                     effective=effective, threshold=ThresholdSpec(method=method, value=value), voxels=voxels,
                     masking=Masking.of(voxels, values, effective), out_path=Path("thr"))


def _carve(criterion, measure=None):
    """Return the carving and the (code, values) of each reported issue."""
    with run_context(RunContext()) as context:
        carving = performance.carve_measured(criterion, measure or StubMeasure(RAYS), None)
    return carving, [(issue.code, issue.values) for issue in context.issues]


def _issues_of(carve, criterion):
    """Return the (code, values) of each issue that a function reports."""
    with run_context(RunContext()) as context:
        carve(criterion)
    return [(issue.code, issue.values) for issue in context.issues]


def _kept(carving):
    return carving.masks.final[0, 0].tolist()


def test_reachable_share_carves_as_little_as_possible():
    carving, issues = _carve(_criterion("performance_kept", 0.8))
    assert _kept(carving) == [True, True, True, False] and 3.0 <= carving.value < 4.0
    assert carving.performance == pytest.approx(0.8) and carving.volume == 0.75
    assert carving.summary["performance"]["outcome"] == "reached" and issues == []


def test_share_already_met_carves_nothing():
    carving, issues = _carve(_criterion("performance_kept", 0.6))
    assert _kept(carving) == [True] * 4
    assert carving.summary["performance"]["outcome"] == "already_there" and issues == []


def test_carving_everything_is_reported():
    carving, issues = _carve(_criterion("performance_kept", 1.0))
    assert _kept(carving) == [False] * 4
    assert issues == [("everything_carved", {"rule": "performance_kept"})]


def test_unreachable_share_reports_the_kept_volume():
    carving, issues = _carve(_criterion("performance_kept", 1.0, protected=[0]))
    assert _kept(carving) == [True, False, False, False]
    assert issues == [("performance_kept_not_reached", {"most_percent": "90.0", "kept_volume_in_the_way": True})]


def test_no_performance_on_an_empty_site():
    carving, issues = _carve(_criterion("performance_kept", 0.8), StubMeasure(RAYS, reaching=0.0))
    assert _kept(carving) == [True] * 4
    assert (carving.performance, carving.volume, carving.summary) == (None, None, {})
    assert issues == [("performance_no_open_rays", {})]


@pytest.mark.parametrize("scores, no_scores", [(SCORES, False), (np.zeros_like(SCORES), True)])
def test_a_cutoff_is_not_blamed_when_no_voxel_has_a_score(scores, no_scores):
    issues = _issues_of(carve_at_cutoff, _criterion("cutoff", 9.0, values=scores))
    assert issues == [("nothing_carved", {"rule": "cutoff", "no_scores": no_scores})]


@pytest.mark.parametrize("cutoff, kept, share, codes", [
    (2.5, [True, True, False, False], 0.85, []),
    (9.0, [True] * 4, 0.6, [("nothing_carved", {"rule": "cutoff", "no_scores": False})]),
    (0.5, [False] * 4, 1.0, [("everything_carved", {"rule": "cutoff", "others_remain": False})]),
])
def test_user_cutoff_is_applied_and_measured(cutoff, kept, share, codes):
    carving, issues = _carve(_criterion("cutoff", cutoff))
    assert _kept(carving) == kept and carving.value == cutoff
    assert carving.performance == pytest.approx(share) and carving.summary["performance"]["asked"] is None
    assert issues == codes


@pytest.mark.parametrize("carve", [
    lambda criterion: _carve(criterion)[1],
    lambda criterion: _issues_of(carve_at_cutoff, criterion),
], ids=["measured", "ray counts"])
def test_user_cutoff_that_leaves_nothing_with_carve_above_is_reported(carve):
    # The cutoff alone keeps voxel 1. The run that starts at voxel 0 takes it.
    scores = np.array([4.0, 1.0, 4.0, 4.0], dtype=np.float32).reshape(1, 1, 4)
    criterion = _criterion("cutoff", 2.0, values=scores, carve_above=True)
    masks = criterion.masking.at(2.0)
    assert masks.by_cutoff.sum() == 1 and masks.final.sum() == 0
    assert carve(criterion) == [("everything_carved", {"rule": "cutoff", "others_remain": False})]


def test_a_cutoff_that_leaves_only_the_kept_volume_says_that_something_remains():
    issues = _issues_of(carve_at_cutoff, _criterion("cutoff", 0.5, protected=[1]))
    assert issues == [("everything_carved", {"rule": "cutoff", "others_remain": True})]


def test_performance_kept_needs_a_measure():
    carving = performance.carve_weighted(_criterion("cutoff", 2.5), None)
    assert _kept(carving) == [True, True, False, False] and carving.performance is None
    with pytest.raises(StageChainError, match="wrote no performance measure"):
        performance.carve_weighted(_criterion("performance_kept", 0.8), None)
