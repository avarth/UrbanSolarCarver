"""The weighted family of thresholding (api_core/_threshold_performance.py) on one column of four voxels: what it carves, what it
reports and what it adds to the summary, without preprocessing or tracing."""
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from _readout_stubs import StubMeasure
from urbansolarcarver.api_core import _threshold_performance as performance
from urbansolarcarver.api_core._threshold_shared import Criterion, Masking, Voxels
from urbansolarcarver.errors import StageChainError
from urbansolarcarver.pydantic_schemas import ThresholdSpec
from urbansolarcarver.run_context import RunContext, run_context

SCORES = np.array([1.0, 2.0, 3.0, 4.0], dtype=np.float32).reshape(1, 1, 4)
# Ray i crosses voxel i alone; the last one crosses none. With nothing carved 6 of 10 parts arrive, and voxel 3 holds 2 more.
RAYS = [([0], 1.0), ([1], 0.5), ([2], 0.5), ([3], 2.0), ([], 6.0)]


def _criterion(method, value, *, protected=()):
    received = np.ones(SCORES.shape, dtype=bool)
    held = np.zeros(SCORES.shape, dtype=bool)
    held[0, 0, list(protected)] = True
    voxels = Voxels(received, received, held, received & ~held, has_kept_volume=bool(protected))
    effective = {"carve_above": False, "carve_above_min_consecutive": 1, "max_slope_deg": None}
    pre = SimpleNamespace(manifest=SimpleNamespace(run_id="run", performance_measure_path=None), manifest_path=Path("pre/manifest.json"))
    return Criterion(pre=pre, previous=None, settings=SimpleNamespace(kept_volume_path=None), options=SimpleNamespace(device=None),
                     effective=effective, threshold=ThresholdSpec(method=method, value=value), voxels=voxels,
                     masking=Masking.of(voxels, SCORES, effective), out_path=Path("thr"))


def _carve(criterion, measure=None):
    """The carving of *criterion*, and the code and values of each issue it reported."""
    with run_context(RunContext()) as context:
        carving = performance.carve_measured(criterion, measure or StubMeasure(RAYS), None)
    return carving, [(issue.code, issue.values) for issue in context.issues]


def _kept(carving):
    return carving.masks.final[0, 0].tolist()


def test_a_share_within_reach_carves_the_least_that_keeps_it():
    carving, issues = _carve(_criterion("performance_kept", 0.8))
    assert _kept(carving) == [True, True, True, False] and 3.0 <= carving.value < 4.0
    assert carving.performance == pytest.approx(0.8) and carving.volume == 0.75
    assert carving.summary["performance"]["outcome"] == "reached" and issues == []


def test_a_share_that_is_already_there_carves_nothing_and_is_no_issue():
    carving, issues = _carve(_criterion("performance_kept", 0.6))
    assert _kept(carving) == [True] * 4
    assert carving.summary["performance"]["outcome"] == "already_there" and issues == []


def test_a_share_that_takes_every_voxel_is_reported():
    carving, issues = _carve(_criterion("performance_kept", 1.0))
    assert _kept(carving) == [False] * 4
    assert issues == [("everything_carved", {"rule": "performance_kept"})]


def test_a_kept_volume_in_the_way_is_named_and_everything_carved_is_not_reported_as_well():
    carving, issues = _carve(_criterion("performance_kept", 1.0, protected=[0]))
    assert _kept(carving) == [True, False, False, False]
    assert issues == [("performance_kept_not_reached", {"most_percent": "90.0", "kept_volume_in_the_way": True})]


def test_nothing_that_reaches_the_test_surfaces_leaves_nothing_to_keep():
    carving, issues = _carve(_criterion("performance_kept", 0.8), StubMeasure(RAYS, reaching=0.0))
    assert _kept(carving) == [True] * 4
    assert (carving.performance, carving.volume, carving.summary) == (None, None, {})
    assert issues == [("performance_no_open_rays", {})]


@pytest.mark.parametrize("cutoff, kept, share, codes", [
    (2.5, [True, True, False, False], 0.85, []),
    (9.0, [True] * 4, 0.6, ["nothing_carved"]),
    (0.5, [False] * 4, 1.0, ["everything_carved"]),
])
def test_a_given_cutoff_is_applied_and_measured(cutoff, kept, share, codes):
    carving, issues = _carve(_criterion("cutoff", cutoff))
    assert _kept(carving) == kept and carving.value == cutoff
    assert carving.performance == pytest.approx(share) and carving.summary["performance"]["asked"] is None
    assert issues == [(code, {"rule": "cutoff"}) for code in codes]


def test_without_a_measure_a_cutoff_still_carves_and_a_share_is_refused():
    carving = performance.carve_weighted(_criterion("cutoff", 2.5), None)
    assert _kept(carving) == [True, True, False, False] and carving.performance is None
    with pytest.raises(StageChainError, match="wrote no performance measure"):
        performance.carve_weighted(_criterion("performance_kept", 0.8), None)
