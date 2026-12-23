"""The performance block of thresholding (api_core/_performance_readout.py): what still reaches the test surfaces and the
volume left, with the curve of both over the candidate cutoffs, in the summary, the result and the run report."""
import json
from types import SimpleNamespace

import numpy as np
import pytest
import torch

from _chain_scene import chain_scene
from _geometry import box_between
from _plot_scene import plot_scene
from _stage_scene import CUBE_CUTOFF, cube_config
from typologies import TYPOLOGIES
from urbansolarcarver import exporting, preprocessing, thresholding
from urbansolarcarver.api_core import _performance_readout
from urbansolarcarver.api_core._performance_readout import EarlierCurve, performance_block
from urbansolarcarver.api_core._reporting import generate_run_report
from urbansolarcarver.errors import RunCancelled, StageChainError
from urbansolarcarver.performance_measure import PerformanceMeasure
from urbansolarcarver.run_context import RunContext, run_context
from urbansolarcarver.warp_kernels import dda_backend_available

REQUIRES_WARP_CPU = pytest.mark.skipif(not dda_backend_available(torch.device("cpu")), reason="Warp CPU unavailable")


# --- the block's arithmetic, on a column of six voxels -------------------------------------------------------------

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


RAYS = [([0], 1.0), ([2, 3], 2.0), ([4], 3.0), ([5, 4], 4.0), ([6], 5.0)]      # voxel 6 is empty: its ray is always open
SHAPE = (1, 1, 7)
OCCUPIED = np.array([1, 1, 1, 1, 1, 1, 0], dtype=bool).reshape(SHAPE)
SCORES = np.array([0, 1, 2, 3, 4, 5, 9], dtype=np.float32).reshape(SHAPE)
CUTOFF = 3.0


def _masks(final, before_slope=None):
    return SimpleNamespace(final=final, before_slope=final if before_slope is None else before_slope)


def _nested(cutoff):
    return _masks(OCCUPIED & (SCORES <= cutoff))


def _not_nested(cutoff):
    """A slope limit that takes the lowest voxel off the higher masks only."""
    before = OCCUPIED & (SCORES <= cutoff)
    final = before.copy()
    if cutoff >= 3.0:
        final[0, 0, 0] = False
    return _masks(final, before)


def _fields(**changes):
    return {**dict(max_volume=OCCUPIED, received=OCCUPIED, decide=OCCUPIED, compared=SCORES, scores=SCORES,
                   mask_at=_nested, cutoff=CUTOFF), **changes}


def _block(rays=RAYS, **changes):
    return performance_block(StubMeasure(rays), **_fields(**changes))


def _chosen(block):
    curve = block["curve"]
    return next(p for p in curve["points"] if p["cutoff"] == curve["chosen_cutoff"])


def test_the_curve_rises_as_the_volume_falls():
    block = _block()
    points = block["curve"]["points"]
    cutoffs = [p["cutoff"] for p in points]
    assert cutoffs == sorted(set(cutoffs)) and CUTOFF in cutoffs
    assert all(a["volume"] <= b["volume"] and a["performance"] >= b["performance"] for a, b in zip(points, points[1:]))
    assert points[-1]["carve_amount"] == 0.0
    assert points[-1]["performance"] == pytest.approx(block["performance_before"])
    assert points[0]["carve_amount"] == pytest.approx(1.0)


def test_the_block_gives_the_shares_and_the_means_in_the_metrics_unit():
    block = _block()
    # Kept: voxels 0 to 3. Open: the rays through 4, through 5 and 4, and through the empty voxel 6: 12 of 15.
    assert block["performance"] == pytest.approx(12 / 15)
    assert block["performance_before"] == pytest.approx(5 / 15)
    assert (block["empty"], block["before"], block["now"]) == pytest.approx((75.0, 25.0, 60.0))     # sum / 2 points * 10
    assert block["volume"] == block["volume_of_received"] == pytest.approx(4 / 6)
    assert (block["metric"], block["unit"], block["points"]) == ("sky_component", "%", 2)
    assert _chosen(block)["carve_amount"] == pytest.approx((4 + 5) / 15)
    assert json.loads(json.dumps(block)) == block


def test_the_figures_at_the_cutoff_taken_are_a_point_of_the_curve():
    for cutoff in (-1.0, 0.0, 2.5, CUTOFF, 5.0, 40.0):
        block = _block(cutoff=cutoff)
        chosen = _chosen(block)
        assert block["curve"]["chosen_cutoff"] == cutoff
        assert chosen["performance"] == block["performance"] and chosen["volume"] == block["volume"]


def test_every_point_of_the_curve_is_the_open_weight_of_its_mask():
    measure = StubMeasure(RAYS)
    for point in _block()["curve"]["points"]:
        mask = _nested(point["cutoff"]).final
        assert point["performance"] == pytest.approx(measure.open_weight(mask).sum() / measure.open_empty.sum())
        assert point["volume"] == pytest.approx(mask.sum() / OCCUPIED.sum())


def test_a_carve_amount_counts_the_scores_of_what_goes_with_a_carved_voxel():
    # carve_above removes voxel 3 (score 1) with voxel 2 (score 4), so its compared value is 4 and its own score 1.
    scores = np.array([0, 1, 4, 1, 2, 2, 0], dtype=np.float32).reshape(SHAPE)
    compared = np.array([0, 1, 4, 4, 4, 4, 0], dtype=np.float32).reshape(SHAPE)
    block = _block(scores=scores, compared=compared, cutoff=1.0, mask_at=lambda c: _masks(OCCUPIED & (compared <= c)))
    assert _chosen(block)["carve_amount"] == pytest.approx(9 / 10)
    points = block["curve"]["points"]
    assert points[0]["carve_amount"] == pytest.approx(1.0) and points[-1]["carve_amount"] == 0.0


@pytest.mark.parametrize("earlier", [False, True], ids=["new curve", "reused curve"])
def test_a_cutoff_that_ties_with_a_score_keeps_its_voxels_in_the_carve_amount(earlier):
    """The mask compares the float32 scores with the cutoff in float32, where 0.1 is the score 0.1: its voxels are kept, and
    the carve amount does not count them."""
    scores = np.array([0, 0.1, 0.1, 0.1, 0.2, 0.3, 0], dtype=np.float32).reshape(SHAPE)
    changes = dict(scores=scores, compared=scores, cutoff=0.1, mask_at=lambda c: _masks(OCCUPIED & (scores <= c)))
    if earlier:
        changes["earlier"] = _reused(_block(**{**changes, "cutoff": 0.25}))
    block = _block(**changes)
    assert block["volume"] == pytest.approx(4 / 6)
    assert _chosen(block)["carve_amount"] == pytest.approx(0.5 / 0.8)


def test_what_the_slope_limit_takes_at_every_cutoff_still_counts_as_there_before_carving():
    """The slope limit can take a voxel although the cutoff carves nothing: it blocks before the carving, and at no cutoff."""
    def slope_takes_the_top(cutoff):
        final = OCCUPIED & (SCORES <= cutoff)
        final[0, 0, 5] = final[0, 0, 4] = False
        return _masks(final)
    block = _block(mask_at=slope_takes_the_top)
    assert block["performance_before"] == pytest.approx(5 / 15)
    assert block["curve"]["points"][-1]["performance"] == pytest.approx(12 / 15)
    assert block["curve"]["includes_slope_limit"] is True


def test_masks_that_are_not_nested_give_the_curve_before_the_slope_limit():
    block, before_slope = _block(mask_at=_not_nested), _block()
    assert before_slope["curve"]["includes_slope_limit"] is True
    assert block["curve"]["includes_slope_limit"] is False
    assert block["curve"]["points"] == before_slope["curve"]["points"]      # _nested is _not_nested before the slope limit


def test_masks_that_are_not_nested_give_the_figures_of_the_final_mask():
    received = OCCUPIED.copy()
    received[0, 0, 5] = False
    block = _block(mask_at=lambda c: _masks(_not_nested(c).final & received, _not_nested(c).before_slope & received),
                   received=received, decide=received)
    final = _not_nested(CUTOFF).final
    measure = StubMeasure(RAYS)
    assert block["curve"]["includes_slope_limit"] is False
    assert block["performance"] == pytest.approx(measure.open_weight(final).sum() / measure.open_empty.sum())
    assert block["now"] == pytest.approx(10.0 * measure.open_weight(final).mean())
    assert block["volume"] == pytest.approx(3 / 6) and block["volume_of_received"] == pytest.approx(3 / 5)
    assert block["performance"] > _chosen(block)["performance"] and block["volume"] < _chosen(block)["volume"]


def test_nothing_reaching_the_test_surfaces_gives_no_block():
    assert performance_block(StubMeasure(RAYS, reaching=0.0), **_fields()) is None


def test_voxels_without_a_score_give_a_curve_that_carves_nothing():
    zeros = np.zeros(SHAPE, dtype=np.float32)
    block = _block(scores=zeros, compared=zeros, cutoff=0.0, mask_at=lambda c: _masks(OCCUPIED & (zeros <= c)))
    (point,) = block["curve"]["points"]
    assert point["carve_amount"] == 0.0 and block["volume"] == 1.0
    assert block["performance"] == block["performance_before"]


# --- in the stage --------------------------------------------------------------------------------------------------

def _summary(thresholding_dir):
    return json.loads((thresholding_dir / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8"))


def _measure(pre):
    return PerformanceMeasure.load(pre.out_dir / "performance_measure.npz")


def _share(measure, mask):
    return measure.open_weight(mask, device="cpu").sum() / measure.open_empty.sum()


def _carved(config, folder):
    pre = preprocessing(config, folder / "pre")
    return pre, thresholding(pre, config, folder / "thr")


def _without_measure(pre):
    """The preprocessing of *pre* as a version before the measure left it: no file, and no field in the manifest."""
    manifest = json.loads(pre.manifest_path.read_text(encoding="utf-8"))
    (pre.out_dir / manifest.pop("performance_measure_path")).unlink()
    pre.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


@REQUIRES_WARP_CPU
def test_a_daylight_carving_reports_its_performance(tmp_path):
    pre, result = _carved(cube_config(tmp_path, performance_readout=True), tmp_path)
    block = _summary(result.out_dir)["performance"]
    measure, mask = _measure(pre), np.load(result.mask_path)
    assert block["performance"] == pytest.approx(_share(measure, mask), rel=1e-9)
    assert result.performance == block["performance"] and result.volume == block["volume"]
    assert block["volume"] == pytest.approx(result.voxels_kept / (result.voxels_kept + result.voxels_removed))
    assert 0.0 < block["performance_before"] < block["performance"] < 1.0
    assert block["empty"] == pytest.approx(measure.open_empty.mean() * measure.scale)
    assert block["points"] == len(measure.points)
    assert block["curve"]["chosen_cutoff"] == result.threshold_value


@REQUIRES_WARP_CPU
def test_the_mask_is_the_same_with_the_readout_off(tmp_path):
    results = {}
    for readout in (True, False):
        folder = tmp_path / str(readout)
        folder.mkdir()
        results[readout] = _carved(cube_config(folder, performance_readout=readout), folder)[1]
    assert np.array_equal(np.load(results[True].mask_path), np.load(results[False].mask_path))
    assert "performance" in _summary(results[True].out_dir)
    assert not {"performance", "performance_curve_key"} & set(_summary(results[False].out_dir))
    assert results[False].performance is None and results[False].volume is None


@REQUIRES_WARP_CPU
def test_a_later_criterion_counts_its_volume_twice(tmp_path):
    scene = chain_scene(tmp_path)
    first = scene.config(tmp_path / "1")
    _, first_result = _carved(first, tmp_path / "1")
    second = scene.config(tmp_path / "2", test_surface_path=scene.east, performance_readout=True)
    pre = preprocessing(second, tmp_path / "2/pre")
    result = thresholding(pre, second, tmp_path / "2/thr", after=first_result)
    block, measure = _summary(result.out_dir)["performance"], _measure(pre)
    received, mask = np.load(first_result.mask_path), np.load(result.mask_path)
    assert block["volume"] < block["volume_of_received"]
    assert block["volume_of_received"] == pytest.approx(mask.sum() / received.sum())
    assert block["volume"] == pytest.approx(
        mask.sum() / (first_result.voxels_kept + first_result.voxels_removed))
    assert block["performance_before"] == pytest.approx(_share(measure, received), rel=1e-9)
    assert block["performance"] == pytest.approx(_share(measure, mask), rel=1e-9)


@REQUIRES_WARP_CPU
def test_a_kept_volume_blocks_its_rays_at_every_cutoff(tmp_path):
    kept_path = tmp_path / "kept.ply"
    box_between([-30, -20, -10], [30, 20, 12]).export(kept_path)
    scene = chain_scene(tmp_path)
    config = scene.config(tmp_path / "a", kept_volume_path=kept_path, performance_readout=True)
    pre, result = _carved(config, tmp_path / "a")
    summary = _summary(result.out_dir)
    lowest = summary["performance"]["curve"]["points"][0]
    assert lowest["performance"] < 1.0
    assert lowest["volume"] >= summary["kept_volume"]["voxels"] / summary["voxels_occupied"] > 0.0
    assert summary["performance"]["performance"] == pytest.approx(
        _share(_measure(pre), np.load(result.mask_path)), rel=1e-9)


@REQUIRES_WARP_CPU
@pytest.mark.filterwarnings("ignore:thresholding")
@pytest.mark.parametrize("why", ["the kept volume holds every voxel", "the earlier criterion kept no voxel"])
def test_nothing_left_to_decide_gives_no_block(tmp_path, why):
    config = cube_config(tmp_path, performance_readout=True)
    after = None
    if why == "the kept volume holds every voxel":
        box_between([-20, -20, -20], [20, 20, 20]).export(tmp_path / "kept.ply")
        config = cube_config(tmp_path, performance_readout=True, kept_volume_path=str(tmp_path / "kept.ply"))
    pre = preprocessing(config, tmp_path / "pre")
    if why == "the earlier criterion kept no voxel":
        after = thresholding(pre, config, tmp_path / "earlier")
        np.save(after.mask_path, np.zeros_like(np.load(after.mask_path)))
    result = thresholding(pre, config, tmp_path / "thr", after=after)
    assert "performance" not in _summary(result.out_dir)
    assert result.performance is None and result.volume is None


@REQUIRES_WARP_CPU
def test_an_analysis_without_the_measure_gives_no_block(tmp_path):
    config = cube_config(tmp_path, performance_readout=True)
    pre, with_measure = _carved(config, tmp_path)
    _without_measure(pre)
    result = thresholding(pre, config, tmp_path / "older")
    assert "performance" not in _summary(result.out_dir) and result.performance is None
    assert np.array_equal(np.load(result.mask_path), np.load(with_measure.mask_path))


@REQUIRES_WARP_CPU
def test_a_measure_file_that_is_missing_is_an_error_that_says_what_to_do(tmp_path):
    config = cube_config(tmp_path, performance_readout=True)
    pre = preprocessing(config, tmp_path / "pre")
    (pre.out_dir / "performance_measure.npz").unlink()
    with pytest.raises(StageChainError, match="performance_measure.npz.*Re-run preprocessing"):
        thresholding(pre, config, tmp_path / "thr")


@REQUIRES_WARP_CPU
@pytest.mark.filterwarnings("ignore:preprocessing", "ignore:Thresholding produced")
def test_a_context_that_blocks_every_ray_gives_no_block(tmp_path):
    box_between([-10, 14, -5], [10, 20, 20]).export(tmp_path / "around.ply")      # the facade stands inside it
    config = plot_scene(tmp_path).config(tmp_path / "run", "daylight", context_path=tmp_path / "around.ply",
                                         performance_readout=True)
    pre = preprocessing(config, tmp_path / "pre")
    assert not _measure(pre).open_empty.any()
    result = thresholding(pre, config, tmp_path / "thr")
    assert "performance" not in _summary(result.out_dir) and result.performance is None


@REQUIRES_WARP_CPU
def test_a_mode_without_a_measure_gives_no_block(tmp_path):
    config = plot_scene(tmp_path).config(tmp_path / "run", "tilted_plane", performance_readout=True)
    _, result = _carved(config, tmp_path)
    assert "performance" not in _summary(result.out_dir) and result.performance is None


# --- the curve reused by a later run in the same folder ------------------------------------------------------------

def _reused(block):
    """What :func:`earlier_curve` gives for *block*."""
    curve = block["curve"]
    return EarlierCurve("key", curve["points"], curve["includes_slope_limit"], block["before"], block["performance_before"])


@pytest.mark.parametrize("mask_at", [_nested, _not_nested], ids=["nested", "not nested"])
def test_a_reused_curve_gives_the_block_of_a_fresh_one(mask_at):
    for cutoff in (2.5, CUTOFF, 40.0):
        fresh = _block(mask_at=mask_at, cutoff=cutoff)
        again = _block(mask_at=mask_at, cutoff=cutoff, earlier=_reused(_block(mask_at=mask_at, cutoff=1.5)))
        assert _chosen(again) == pytest.approx(_chosen(fresh))
        assert {**again, "curve": None} == pytest.approx({**fresh, "curve": None})
        assert again["curve"]["includes_slope_limit"] is (mask_at is _nested)
        cutoffs = [p["cutoff"] for p in again["curve"]["points"]]
        assert cutoffs == sorted(set(cutoffs)) and {1.5, cutoff} <= set(cutoffs)


@pytest.fixture
def curves_built(monkeypatch):
    """The names of the two costly parts of a curve, in the order they ran: the candidate masks and the curve trace."""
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


FRESH = ["candidate masks", "curve trace"]


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("change", [dict(threshold="carve_fraction", carve_fraction=0.3), dict(threshold=1.0),
                                    dict(threshold="headtail")],
                         ids=["amount", "cutoff", "rule"])
def test_a_run_that_changes_only_the_cutoff_reuses_the_curve(tmp_path, curves_built, change):
    config = cube_config(tmp_path, performance_readout=True, threshold="carve_fraction", carve_fraction=0.5)
    changed = cube_config(tmp_path, performance_readout=True, **change)
    pre, first = _carved(config, tmp_path)
    first_block = _summary(first.out_dir)["performance"]
    assert curves_built == FRESH
    second = thresholding(pre, changed, tmp_path / "thr")
    assert curves_built == FRESH                                # nothing more was built
    summary = _summary(second.out_dir)
    fresh = thresholding(pre, changed, tmp_path / "fresh")
    fresh_summary = _summary(fresh.out_dir)
    block, fresh_block = summary["performance"], fresh_summary["performance"]
    assert summary["performance_curve_key"] == fresh_summary["performance_curve_key"]
    for field in ("empty", "before", "now", "performance", "performance_before", "volume", "volume_of_received"):
        assert block[field] == pytest.approx(fresh_block[field], rel=1e-9), field
    assert (second.performance, second.volume) == (block["performance"], block["volume"])
    assert _chosen(block) == pytest.approx(_chosen(fresh_block), rel=1e-9)
    cutoffs = [p["cutoff"] for p in block["curve"]["points"]]
    assert block["curve"]["chosen_cutoff"] == second.threshold_value != first.threshold_value
    assert cutoffs == sorted(set(cutoffs))
    assert [p for p in block["curve"]["points"] if p["cutoff"] != second.threshold_value] == first_block["curve"]["points"]
    assert np.array_equal(np.load(second.mask_path), np.load(fresh.mask_path))


@REQUIRES_WARP_CPU
def test_a_cutoff_the_curve_has_replaces_its_point(tmp_path, curves_built):
    config = cube_config(tmp_path, performance_readout=True)
    pre, first = _carved(config, tmp_path)
    before = _summary(first.out_dir)["performance"]
    after = _summary(thresholding(pre, config, tmp_path / "thr").out_dir)["performance"]
    assert curves_built == FRESH
    assert len(after["curve"]["points"]) == len(before["curve"]["points"])
    assert _chosen(after) == pytest.approx(_chosen(before), rel=1e-9)


def _kept_box(path, top):
    box_between([-20, -20, -20], [20, 20, top]).export(path)


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("change", [
    dict(score_smoothing=0.0), dict(max_slope_deg=40.0), dict(carve_above=False), dict(carve_above_min_consecutive=3),
    "another kept volume in the same file", "another preprocessing run", "another candidate count", "another method"], ids=str)
def test_a_run_that_changes_what_the_curve_depends_on_builds_it_again(tmp_path, curves_built, monkeypatch, change):
    kept = tmp_path / "kept.ply"
    _kept_box(kept, -3.0)
    # Half the cutoff: the voxels above the higher kept volume have low scores, and some are still carved.
    settings = dict(performance_readout=True, kept_volume_path=str(kept), threshold=CUBE_CUTOFF / 2)
    config = cube_config(tmp_path, **settings)
    pre, _ = _carved(config, tmp_path)
    if isinstance(change, dict):
        config = cube_config(tmp_path, **settings, **change)
    elif change == "another kept volume in the same file":
        _kept_box(kept, 0.0)
    elif change == "another preprocessing run":
        pre = preprocessing(config, tmp_path / "pre")
    elif change == "another candidate count":
        monkeypatch.setattr(_performance_readout, "_CANDIDATES", 16)
    else:
        monkeypatch.setattr(_performance_readout, "_CURVE_METHOD", _performance_readout._CURVE_METHOD + 1)
    result = thresholding(pre, config, tmp_path / "thr")
    assert curves_built == 2 * FRESH
    fresh = thresholding(pre, config, tmp_path / "fresh")
    assert _summary(result.out_dir)["performance"] == _summary(fresh.out_dir)["performance"]


@REQUIRES_WARP_CPU
def test_another_run_of_the_earlier_criterion_builds_the_curve_again(tmp_path, curves_built):
    scene = chain_scene(tmp_path)
    first = scene.config(tmp_path / "1")
    pre_of_first = preprocessing(first, tmp_path / "1/pre")
    second = scene.config(tmp_path / "2", test_surface_path=scene.east, performance_readout=True)
    pre = preprocessing(second, tmp_path / "2/pre")
    earlier_criterion = thresholding(pre_of_first, first, tmp_path / "1/thr")
    thresholding(pre, second, tmp_path / "2/thr", after=earlier_criterion)
    thresholding(pre, second, tmp_path / "2/thr", after=earlier_criterion)
    assert curves_built == FRESH                                # the same run of it: reused
    earlier_criterion = thresholding(pre_of_first, first, tmp_path / "1/thr")
    thresholding(pre, second, tmp_path / "2/thr", after=earlier_criterion)
    assert curves_built == 2 * FRESH
    thresholding(pre, second, tmp_path / "2/thr")               # no earlier criterion any more
    assert curves_built == 3 * FRESH


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("spoiled", ["not JSON", "not an object", "no block", "no key", "no curve", "a point without its volume"])
def test_an_earlier_summary_that_cannot_be_used_builds_the_curve_again(tmp_path, curves_built, spoiled, recwarn):
    config = cube_config(tmp_path, performance_readout=True)
    pre, first = _carved(config, tmp_path)
    path = first.out_dir / "diagnostics" / "diagnostic.json"
    summary = _summary(first.out_dir)
    expected = dict(summary["performance"])
    if spoiled == "no block":
        del summary["performance"]
    elif spoiled == "no key":
        del summary["performance_curve_key"]
    elif spoiled == "no curve":
        summary["performance"]["curve"] = None
    elif spoiled == "a point without its volume":
        summary = json.loads(json.dumps(summary))
        del summary["performance"]["curve"]["points"][3]["volume"]
    path.write_text({"not JSON": "{", "not an object": "[]"}.get(spoiled, json.dumps(summary)), encoding="utf-8")
    recwarn.clear()
    result = thresholding(pre, config, tmp_path / "thr")
    assert curves_built == 2 * FRESH and not recwarn.list and not result.issues
    assert _summary(result.out_dir)["performance"] == expected


@REQUIRES_WARP_CPU
def test_the_progress_of_the_readout_never_falls_and_ends_full(tmp_path):
    config = cube_config(tmp_path, performance_readout=True)
    pre = preprocessing(config, tmp_path / "pre")
    for run in ("fresh", "reused"):
        seen = []
        with run_context(RunContext(on_progress=lambda stage, done, total: seen.append((stage, done / total)))):
            thresholding(pre, config, tmp_path / "thr")
        shares = [share for stage, share in seen]
        assert {stage for stage, _ in seen} == {"thresholding"}
        assert shares == sorted(shares) and shares[-1] == 1.0
        assert len(shares) > 20 if run == "fresh" else len(shares) >= 1


@REQUIRES_WARP_CPU
def test_a_run_can_be_cancelled_between_the_candidate_masks(tmp_path, curves_built):
    config = cube_config(tmp_path, performance_readout=True)
    pre = preprocessing(config, tmp_path / "pre")
    seen = []
    context = RunContext()

    def cancel_after_three(stage, done, total):
        seen.append(done)
        if len(seen) == 3:
            context.cancel()

    context.on_progress = cancel_after_three
    with run_context(context), pytest.raises(RunCancelled):
        thresholding(pre, config, tmp_path / "thr")
    assert len(seen) == 3 and curves_built == ["candidate masks"]


# --- in the run report ---------------------------------------------------------------------------------------------

BLOCK = {"metric": "sky_component", "unit": "%", "empty": 33.97, "before": 18.42, "now": 24.05, "performance": 0.708,
         "performance_before": 0.542, "volume": 0.226, "volume_of_received": 0.618, "points": 100, "curve": None}


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _report(folder, **diagnostic):
    _write(folder / "thr/diagnostics/diagnostic.json", {
        "threshold_method": "carve_fraction", "threshold_value": 2.0, "obstruction_fraction_carved": 0.5, **diagnostic})
    return generate_run_report(folder, folder / "pre", folder / "thr").read_text(encoding="utf-8")


def test_the_run_report_gives_the_performance_and_the_volume(tmp_path):
    report = _report(tmp_path, performance=BLOCK)
    assert "- **Performance:** 70.8% of what an empty site gives the test surfaces; 54.2% before carving\n" in report
    assert "- **Volume:** 22.6% of the maximum volume\n" in report
    assert "- **Obstruction score removed:** 50.0%\n" in report
    assert "Shading removed" not in report


def test_the_run_report_of_a_later_criterion_gives_its_volume_twice(tmp_path):
    report = _report(tmp_path, performance=BLOCK, after_run_id="earlier")
    assert "- **Volume:** 22.6% of the maximum volume; 61.8% of what the earlier criteria left\n" in report


def test_the_run_report_without_a_block_has_only_the_score_removed(tmp_path):
    report = _report(tmp_path)
    assert "**Performance:**" not in report and "**Volume:**" not in report
    assert "- **Obstruction score removed:** 50.0%\n" in report


def _chain_report(run, blocks):
    listed = []
    for number, block in enumerate(blocks, start=1):
        folder = run / "criteria" / str(number)
        _write(folder / "thresholding/manifest.json", {"run_id": f"thr-{number}"})
        _write(folder / "thresholding/diagnostics/diagnostic.json", {
            "threshold_method": "carve_fraction", "threshold_value": 1.0, "voxels_at_start": 1000, "voxels_kept": 500,
            **({} if block is None else {"performance": block})})
        _write(folder / "preprocessing/manifest.json", {"voxel_size": 1.0})
        listed.append({"id": str(number), "name": f"C{number}", "mode": "daylight", "thresholding_run_id": f"thr-{number}"})
    _write(run / "criteria/chain.json", {"criteria": listed})
    last = run / "criteria" / str(len(blocks))
    return generate_run_report(run, last / "preprocessing", last / "thresholding").read_text(encoding="utf-8")


def test_the_chain_table_gives_the_performance_of_each_criterion_that_has_one(tmp_path):
    report = _chain_report(tmp_path, [None, BLOCK])
    assert "| Share of the maximum volume (%) | Performance (%) |" in report
    assert "| 1 | C1 | 500.0 | 50.0 | - |" in report
    assert "| 2 | C2 | 500.0 | 50.0 | 70.8 |" in report


def test_the_chain_table_without_any_performance_has_no_column_for_it(tmp_path):
    report = _chain_report(tmp_path, [None, None])
    assert "| 2 | C2 | 500.0 | 50.0 |\n" in report and "Performance" not in report


# --- on whole scenes -----------------------------------------------------------------------------------------------

@REQUIRES_WARP_CPU
@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:mode 'daylight' does not use")
@pytest.mark.parametrize("typology", TYPOLOGIES)
def test_the_masks_of_every_typology_are_nested_under_the_slope_limit(typology, tmp_path):
    import cases
    from typologies import SceneSpec, build
    run = cases.run(build(SceneSpec(typology, seed=7)), tmp_path, None, "daylight", carve_above=True,
                    performance_readout=True)
    summary = _summary(tmp_path / "out" / "thresholding")
    assert summary["max_slope_deg"] is not None and run.cfg["performance_readout"]
    assert summary["performance"]["curve"]["includes_slope_limit"] is True


@REQUIRES_WARP_CPU
@pytest.mark.slow
def test_the_performance_agrees_with_the_check_of_the_envelope(tmp_path):
    """The check clips the envelope by the maximum volume, and the voxels stand out of it by up to half a voxel on each side.
    On this 12 m plot that is 0.9 points at 0.5 m voxels and 2.0 at 1 m, measured 2026-12-23; without the clip the two agree
    within 0.02."""
    from dataclasses import replace
    from urbansolarcarver.check_settings import CheckSettings
    from urbansolarcarver.solar_check import run_geometries, solar_check
    scene = plot_scene(tmp_path)
    config = scene.config(tmp_path / "run", "daylight", voxel_size=0.5, grid_step=0.5, threshold="carve_fraction",
                          performance_readout=True)
    pre = preprocessing(config, tmp_path / "run/preprocessing")
    result = thresholding(pre, config, tmp_path / "run/thresholding")
    exporting(result, config, tmp_path / "run/exporting")
    block = _summary(result.out_dir)["performance"]
    max_volume, envelope = run_geometries(scene.volume, tmp_path / "run", only="envelope")
    check = solar_check(str(scene.facade), [max_volume, envelope, replace(envelope, name="not_clipped", clip=None)],
                        CheckSettings.for_config(config), blocking=str(scene.context), device="cpu")

    def kept_share(column):
        return 100 * check.values[column].mean() / check.values["open"].mean()

    assert 100 * block["performance"] == pytest.approx(kept_share("envelope"), abs=1.0)
    assert 100 * block["performance"] == pytest.approx(kept_share("not_clipped"), abs=0.1)
    assert block["performance"] > block["performance_before"] + 0.05
