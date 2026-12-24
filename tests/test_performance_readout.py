"""The performance block of thresholding (api_core/_performance_readout.py): what still reaches the test surfaces and the
volume left, with the curve of both over the candidate cutoffs, in the summary, the result and the run report."""
import json

import numpy as np
import pytest
import torch

from _chain_scene import chain_scene
from _geometry import box_between
from _plot_scene import plot_scene
from _readout_stubs import FRESH_CURVE, StubMeasure, masks, nested_masks, not_nested_masks, record_curves_built
from _stage_scene import CUBE_CUTOFF, cube_config
from typologies import TYPOLOGIES
from urbansolarcarver import exporting, preprocessing, thresholding
from urbansolarcarver.api_core import _performance_readout
from urbansolarcarver.api_core._performance_readout import EarlierCurve, figures_at, performance_block, performance_curve
from urbansolarcarver.api_core._reporting import generate_run_report
from urbansolarcarver.errors import RunCancelled, StageChainError
from urbansolarcarver.performance_measure import PerformanceMeasure
from urbansolarcarver.run_context import RunContext, run_context
from urbansolarcarver.warp_kernels import dda_backend_available

REQUIRES_WARP_CPU = pytest.mark.skipif(not dda_backend_available(torch.device("cpu")), reason="Warp CPU unavailable")


# --- the block's arithmetic, on a column of six voxels -------------------------------------------------------------

RAYS = [([0], 1.0), ([2, 3], 2.0), ([4], 3.0), ([5, 4], 4.0), ([6], 5.0)]      # voxel 6 is empty: its ray is always open
SHAPE = (1, 1, 7)
OCCUPIED = np.array([1, 1, 1, 1, 1, 1, 0], dtype=bool).reshape(SHAPE)
SCORES = np.array([0, 1, 2, 3, 4, 5, 9], dtype=np.float32).reshape(SHAPE)
CUTOFF = 3.0
_nested = nested_masks(OCCUPIED, SCORES)
_not_nested = not_nested_masks(_nested, (0, 0, 0), from_cutoff=3.0)     # the lowest voxel goes at the higher cutoffs only


def _block(rays=RAYS, *, mask_at=_nested, cutoff=CUTOFF, received=OCCUPIED, decide=OCCUPIED, compared=SCORES, earlier=None):
    """The block of a cutoff that was given, as the stage makes it."""
    measure = StubMeasure(rays)
    curve = performance_curve(measure, received=received, decide=decide, compared=compared, mask_at=mask_at, earlier=earlier)
    taken = figures_at(cutoff, curve, measure, mask_at)
    return performance_block(measure, curve, taken, asked=None, max_volume=OCCUPIED, received=received,
                             slope_limit_voxels=1)


def _chosen(block):
    """The point of the curve at the cutoff taken, for a cutoff that is a candidate."""
    curve = block["curve"]
    return next(p for p in curve["points"] if p["cutoff"] == curve["chosen_cutoff"])


def test_the_curve_rises_as_the_volume_falls():
    block = _block()
    points = block["curve"]["points"]
    cutoffs = [p["cutoff"] for p in points]
    assert cutoffs == sorted(set(cutoffs)) and CUTOFF in cutoffs
    assert all(a["volume"] <= b["volume"] and a["performance"] >= b["performance"] for a, b in zip(points, points[1:]))
    assert points[-1]["performance"] == pytest.approx(block["performance_before"])


def test_the_block_gives_the_shares_and_the_means_in_the_metrics_unit():
    block = _block()
    # Kept: voxels 0 to 3. Open: the rays through 4, through 5 and 4, and through the empty voxel 6: 12 of 15.
    assert block["performance"] == pytest.approx(12 / 15)
    assert block["performance_before"] == pytest.approx(5 / 15)
    assert (block["empty"], block["before"], block["now"]) == pytest.approx((75.0, 25.0, 60.0))     # sum / 2 points * 10
    assert block["volume"] == block["volume_of_received"] == pytest.approx(4 / 6)
    assert (block["metric"], block["unit"], block["points"]) == ("sky_component", "%", 2)
    assert (block["asked"], block["outcome"], block["readings"]) == (None, None, 0)
    assert block["slope_limit_volume"] == pytest.approx(1 / 6)
    assert json.loads(json.dumps(block)) == block


def test_the_figures_at_the_cutoff_taken_are_those_of_its_final_mask_and_the_curve_holds_the_candidates_only():
    candidates = [float(np.nextafter(np.float32(1), np.float32(0))), 2.0, 3.0, 4.0, 5.0]
    measure = StubMeasure(RAYS)
    for cutoff in (-1.0, 0.0, 2.5, CUTOFF, 5.0, 40.0):
        block = _block(cutoff=cutoff)
        final = _nested(cutoff).final
        assert block["curve"]["chosen_cutoff"] == cutoff
        assert block["performance"] == pytest.approx(measure.open_weight(final).sum() / measure.open_empty.sum())
        assert block["volume"] == pytest.approx(final.sum() / OCCUPIED.sum())
        assert [point["cutoff"] for point in block["curve"]["points"]] == candidates


def test_every_point_of_the_curve_is_the_open_weight_of_its_mask():
    measure = StubMeasure(RAYS)
    for point in _block()["curve"]["points"]:
        mask = _nested(point["cutoff"]).final
        assert point["performance"] == pytest.approx(measure.open_weight(mask).sum() / measure.open_empty.sum())
        assert point["volume"] == pytest.approx(mask.sum() / OCCUPIED.sum())


@pytest.mark.parametrize("earlier", [False, True], ids=["new curve", "reused curve"])
def test_a_cutoff_that_ties_with_a_score_keeps_its_voxels(earlier):
    """The mask compares the float32 scores with the cutoff in float32, where 0.1 is the score 0.1: its voxels are kept,
    at the cutoff and at the candidate."""
    scores = np.array([0.05, 0.1, 0.1, 0.1, 0.2, 0.3, 0], dtype=np.float32).reshape(SHAPE)
    changes = dict(compared=scores, cutoff=0.1, mask_at=lambda c: masks(OCCUPIED & (scores <= c)))
    if earlier:
        changes["earlier"] = _reused(_block(**{**changes, "cutoff": 0.25}))
    block = _block(**changes)
    assert block["volume"] == pytest.approx(4 / 6)
    # The candidate is the score itself, which 0.1 is not in double precision.
    point, = [point for point in block["curve"]["points"] if np.float32(point["cutoff"]) == np.float32(0.1)]
    assert point["cutoff"] != 0.1 and point["volume"] == pytest.approx(4 / 6)


def test_what_the_slope_limit_takes_at_every_cutoff_still_counts_as_there_before_carving():
    """The slope limit can take a voxel although the cutoff carves nothing: it blocks before the carving, and at no cutoff."""
    def slope_takes_the_top(cutoff):
        final = OCCUPIED & (SCORES <= cutoff)
        final[0, 0, 5] = final[0, 0, 4] = False
        return masks(final)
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
    block = _block(mask_at=lambda c: masks(_not_nested(c).final & received, _not_nested(c).before_slope & received),
                   received=received, decide=received)
    final = _not_nested(CUTOFF).final
    measure = StubMeasure(RAYS)
    assert block["curve"]["includes_slope_limit"] is False
    assert block["performance"] == pytest.approx(measure.open_weight(final).sum() / measure.open_empty.sum())
    assert block["now"] == pytest.approx(10.0 * measure.open_weight(final).mean())
    assert block["volume"] == pytest.approx(3 / 6) and block["volume_of_received"] == pytest.approx(3 / 5)
    assert block["performance"] > _chosen(block)["performance"] and block["volume"] < _chosen(block)["volume"]


def test_nothing_reaching_the_test_surfaces_gives_no_curve():
    assert performance_curve(StubMeasure(RAYS, reaching=0.0), received=OCCUPIED, decide=OCCUPIED, compared=SCORES,
                             mask_at=_nested) is None


def test_voxels_without_a_score_give_a_curve_that_carves_nothing():
    zeros = np.zeros(SHAPE, dtype=np.float32)
    block = _block(compared=zeros, cutoff=0.0, mask_at=lambda c: masks(OCCUPIED & (zeros <= c)))
    (point,) = block["curve"]["points"]
    assert point["volume"] == block["volume"] == 1.0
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
    return EarlierCurve("key", curve["points"], curve["includes_slope_limit"], block["performance_before"],
                        int(OCCUPIED.sum()))


@pytest.mark.parametrize("mask_at", [_nested, _not_nested], ids=["nested", "not nested"])
def test_a_reused_curve_gives_the_block_of_a_fresh_one(mask_at):
    for cutoff in (2.5, CUTOFF, 40.0):
        fresh = _block(mask_at=mask_at, cutoff=cutoff)
        again = _block(mask_at=mask_at, cutoff=cutoff, earlier=_reused(_block(mask_at=mask_at, cutoff=1.5)))
        assert again == fresh
        assert again["curve"]["includes_slope_limit"] is (mask_at is _nested)


@pytest.fixture
def curves_built(monkeypatch):
    """The costly parts of the curves built during the test, in the order they ran (record_curves_built)."""
    return record_curves_built(monkeypatch)


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("change", [dict(threshold=1.0), dict(threshold="performance_kept", performance_kept=0.9)],
                         ids=["cutoff", "rule"])
def test_a_run_that_changes_only_the_cutoff_reuses_the_curve(tmp_path, curves_built, change):
    config = cube_config(tmp_path, performance_readout=True)
    changed = cube_config(tmp_path, performance_readout=True, **change)
    pre, first = _carved(config, tmp_path)
    first_block = _summary(first.out_dir)["performance"]
    assert curves_built == FRESH_CURVE
    second = thresholding(pre, changed, tmp_path / "thr")
    assert curves_built == FRESH_CURVE                          # nothing more was built
    summary = _summary(second.out_dir)
    fresh = thresholding(pre, changed, tmp_path / "fresh")
    fresh_summary = _summary(fresh.out_dir)
    block, fresh_block = summary["performance"], fresh_summary["performance"]
    assert summary["performance_curve_key"] == fresh_summary["performance_curve_key"]
    for field in ("empty", "before", "now", "performance", "performance_before", "volume", "volume_of_received"):
        assert block[field] == pytest.approx(fresh_block[field], rel=1e-9), field
    assert (second.performance, second.volume) == (block["performance"], block["volume"])
    assert block["curve"]["chosen_cutoff"] == second.threshold_value != first.threshold_value
    assert block["curve"]["points"] == first_block["curve"]["points"] == fresh_block["curve"]["points"]
    assert np.array_equal(np.load(second.mask_path), np.load(fresh.mask_path))


@REQUIRES_WARP_CPU
def test_a_curve_whose_points_hold_a_carve_amount_is_reused_without_it(tmp_path, curves_built):
    """A run of a version before the removal of the carve amount wrote it into every point: the other numbers are read."""
    pre, first = _carved(cube_config(tmp_path, performance_readout=True), tmp_path)
    path = first.out_dir / "diagnostics" / "diagnostic.json"
    summary = _summary(first.out_dir)
    points = summary["performance"]["curve"]["points"]
    summary["performance"]["curve"]["points"] = [{**point, "carve_amount": 0.5} for point in points]
    path.write_text(json.dumps(summary), encoding="utf-8")
    again = thresholding(pre, cube_config(tmp_path, performance_readout=True, threshold=1.0), tmp_path / "thr")
    assert curves_built == FRESH_CURVE                          # nothing more was built
    assert _summary(again.out_dir)["performance"]["curve"]["points"] == points
    assert all(set(point) == {"cutoff", "performance", "volume"} for point in points)


@REQUIRES_WARP_CPU
def test_the_cutoff_of_a_candidate_takes_its_figures_from_the_curve(tmp_path, curves_built, monkeypatch):
    config = cube_config(tmp_path, performance_readout=True)
    pre, first = _carved(config, tmp_path)
    curve = _summary(first.out_dir)["performance"]["curve"]
    traced = []
    open_weight = PerformanceMeasure.open_weight
    monkeypatch.setattr(PerformanceMeasure, "open_weight",
                        lambda self, *args, **kwargs: traced.append("mask") or open_weight(self, *args, **kwargs))
    point = curve["points"][len(curve["points"]) // 2]
    at_candidate = cube_config(tmp_path, performance_readout=True, threshold=point["cutoff"])
    result = thresholding(pre, at_candidate, tmp_path / "thr")
    block = _summary(result.out_dir)["performance"]
    assert curves_built == FRESH_CURVE and not traced
    assert block["curve"] == {**curve, "chosen_cutoff": point["cutoff"]}
    assert (block["performance"], block["volume"]) == (point["performance"], point["volume"])
    assert block["performance"] == pytest.approx(_share(_measure(pre), np.load(result.mask_path)), rel=1e-9)
    traced.clear()
    thresholding(pre, config, tmp_path / "thr")              # between two candidates: one trace, and the same curve
    assert traced == ["mask"] and _summary(first.out_dir)["performance"]["curve"] == curve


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
    assert curves_built == 2 * FRESH_CURVE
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
    assert curves_built == FRESH_CURVE                          # the same run of it: reused
    earlier_criterion = thresholding(pre_of_first, first, tmp_path / "1/thr")
    thresholding(pre, second, tmp_path / "2/thr", after=earlier_criterion)
    assert curves_built == 2 * FRESH_CURVE
    thresholding(pre, second, tmp_path / "2/thr")               # no earlier criterion any more
    assert curves_built == 3 * FRESH_CURVE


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
    assert curves_built == 2 * FRESH_CURVE and not recwarn.list and not result.issues
    assert _summary(result.out_dir)["performance"] == expected


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("settings", [{}, {"threshold": "performance_kept", "performance_kept": 0.6}],
                         ids=["given cutoff", "performance_kept"])
def test_the_progress_of_the_readout_never_falls_and_ends_full(tmp_path, settings):
    config = cube_config(tmp_path, performance_readout=True, **settings)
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
REACHED = {"asked": 0.8, "outcome": "reached", "performance": 0.802}      # over BLOCK: a share asked that a cutoff reached


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _report(folder, **diagnostic):
    _write(folder / "thr/diagnostics/diagnostic.json", {
        "threshold_method": "performance_kept", "threshold_value": 2.0, "obstruction_fraction_carved": 0.5, **diagnostic})
    return generate_run_report(folder, folder / "pre", folder / "thr").read_text(encoding="utf-8")


def _performance_table(before, carved, *, measure="Overcast sky component", empty="34.0%", started_with="the maximum volume"):
    """The table of the performance as the report writes it; *before* and *carved* are the cells after the name of each state."""
    return (f"| Performance | {measure} on the test surfaces | Share of the empty site |\n"
            "|---|---|---|\n"
            f"| Empty site | {empty} | 100% |\n"
            f"| With {started_with} | {before} |\n"
            f"| With the carved volume | {carved} |\n")


def test_the_run_report_gives_the_performance_in_three_states_and_the_volume(tmp_path):
    report = _report(tmp_path, performance=BLOCK)
    assert _performance_table("18.4% | 54.2%", "24.1% | 70.8%") in report
    assert "- **Volume:** 22.6% of the maximum volume\n" in report


def test_the_performance_table_stands_between_the_voxels_and_the_share_required(tmp_path):
    report = _report(tmp_path, max_slope_deg=75.0, slope_limit_extra_voxels_removed=1234, voxels_kept=10, voxels_removed=5,
                     obstruction_fraction_carved_by_slope_limit=0.1,
                     performance={**BLOCK, **REACHED, "performance_before": 0.734, "volume": 0.613, "slope_limit_volume": 0.021})
    assert ("- **Slope limit:** 75 deg, removed 1,234 voxels\n"
            "- **Voxels kept / removed:** 10 / 5\n"
            "\n"
            + _performance_table("18.4% | 73.4%", "24.1% | 80.2%") +
            "\n"
            "- **Performance required:** 80% of the empty site\n"
            "- **Volume:** 61.3% of the maximum volume; the slope limit took 2.1% of it\n") in report
    assert "Obstruction score removed" not in report and "of the obstruction score" not in report


def test_the_performance_table_gives_the_measure_in_its_own_unit(tmp_path):
    solar = {**BLOCK, "metric": "useful_solar_energy", "unit": "kWh/m²", "empty": 1459.747, "before": 319.527, "now": 321.475,
             "performance": 0.2202, "performance_before": 0.2189}
    report = _report(tmp_path, performance=solar)
    assert _performance_table("319.5 kWh/m² | 21.9%", "321.5 kWh/m² | 22.0%", measure="Useful solar gains", empty="1,459.7 kWh/m²") in report


def test_the_performance_table_of_a_later_criterion_names_the_volume_it_started_with(tmp_path):
    report = _report(tmp_path, performance=BLOCK, after_run_id="earlier")
    assert _performance_table("18.4% | 54.2%", "24.1% | 70.8%", started_with="the volume from the previous criterion") in report


def test_the_report_says_when_the_least_carving_gives_the_performance_required(tmp_path):
    report = _report(tmp_path, performance={**BLOCK, "asked": 0.7, "outcome": "already_there", "performance": 0.857})
    assert "| With the carved volume | 24.1% | 85.7% |\n" in report
    assert "- **Performance required:** 70% of the empty site; the least carving gives that much, so no score is cut\n" in report


def test_the_report_says_when_no_cut_gives_the_performance_required(tmp_path):
    report = _report(tmp_path, performance={**BLOCK, "asked": 0.95, "outcome": "not_reached", "performance": 0.88})
    assert "| With the carved volume | 24.1% | 88.0% |\n" in report
    assert "- **Performance required:** 95% of the empty site; no cut gives that much: 88.0% is the most\n" in report


@pytest.mark.parametrize("asked, most, required, reached", [
    (0.8, 0.7997, "80%", "79.97%"), (0.8, 0.79996, "80%", "79.996%"), (0.70049, 0.7002, "70.049%", "70.0%"),
])
def test_the_most_a_cut_gives_reads_below_the_share_required_in_the_report(tmp_path, asked, most, required, reached):
    report = _report(tmp_path, performance={**BLOCK, "asked": asked, "outcome": "not_reached", "performance": most})
    assert f"| With the carved volume | 24.1% | {reached} |\n" in report
    assert f"- **Performance required:** {required} of the empty site; no cut gives that much: {reached} is the most\n" in report


def test_the_report_of_a_given_cutoff_gives_the_performance_without_a_share_required(tmp_path):
    report = _report(tmp_path, performance={**BLOCK, "asked": None, "outcome": None, "slope_limit_volume": 0.0})
    assert _performance_table("18.4% | 54.2%", "24.1% | 70.8%") in report
    assert "**Performance required:**" not in report
    assert "- **Volume:** 22.6% of the maximum volume\n" in report      # the slope limit took nothing


def test_the_report_leaves_out_a_part_of_the_slope_limit_that_rounds_to_nothing(tmp_path):
    report = _report(tmp_path, performance={**BLOCK, "slope_limit_volume": 0.0004})
    assert "- **Volume:** 22.6% of the maximum volume\n" in report
    report = _report(tmp_path, performance={**BLOCK, "slope_limit_volume": 0.0006})
    assert "- **Volume:** 22.6% of the maximum volume; the slope limit took 0.1% of it\n" in report


@pytest.mark.parametrize("asked, text", [(0.8, "80%"), (0.825, "82.5%"), (0.57, "57%"), (1.0, "100%")])
def test_the_share_required_is_written_without_a_trailing_zero(tmp_path, asked, text):
    report = _report(tmp_path, performance={**BLOCK, **REACHED, "asked": asked})
    assert f"- **Performance required:** {text} of the empty site\n" in report


def test_the_run_report_of_a_later_criterion_gives_its_volume_twice(tmp_path):
    report = _report(tmp_path, performance=BLOCK, after_run_id="earlier")
    assert "- **Volume:** 22.6% of the maximum volume; 61.8% of what the earlier criteria left\n" in report
    report = _report(tmp_path, performance={**BLOCK, "slope_limit_volume": 0.021}, after_run_id="earlier")
    assert ("- **Volume:** 22.6% of the maximum volume; the slope limit took 2.1% of it; 61.8% of what the earlier criteria left\n"
            in report)


def test_the_run_report_without_a_block_has_no_shares(tmp_path):
    report = _report(tmp_path)
    assert "| Performance |" not in report and "**Performance required:**" not in report
    assert "**Volume:**" not in report and "bstruction score" not in report


def _chain_report(run, blocks):
    listed = []
    for number, block in enumerate(blocks, start=1):
        folder = run / "criteria" / str(number)
        _write(folder / "thresholding/manifest.json", {"run_id": f"thr-{number}"})
        _write(folder / "thresholding/diagnostics/diagnostic.json", {
            "threshold_method": "cutoff", "threshold_value": 1.0, "voxels_at_start": 1000, "voxels_kept": 500,
            **({} if block is None else {"performance": block})})
        _write(folder / "preprocessing/manifest.json", {"voxel_size": 1.0})
        listed.append({"id": str(number), "name": f"C{number}", "mode": "daylight", "thresholding_run_id": f"thr-{number}"})
    _write(run / "criteria/chain.json", {"criteria": listed})
    last = run / "criteria" / str(len(blocks))
    return generate_run_report(run, last / "preprocessing", last / "thresholding").read_text(encoding="utf-8")


def test_the_chain_table_gives_the_performance_of_each_criterion_that_has_one(tmp_path):
    report = _chain_report(tmp_path, [None, BLOCK, {**BLOCK, **REACHED, "asked": 0.825}])
    assert "| Share of the maximum volume (%) | Performance required (%) | Performance reached (%) |\n" in report
    assert "| 1 | C1 | 500.0 | 50.0 | - | - |\n" in report
    assert "| 2 | C2 | 500.0 | 50.0 | - | 70.8 |\n" in report       # a cutoff was given: no share asked
    assert "| 3 | C3 | 500.0 | 50.0 | 82.5 | 80.2 |\n" in report
    report = _chain_report(tmp_path / "not_reached", [BLOCK, {**BLOCK, "asked": 0.8, "outcome": "not_reached", "performance": 0.7997}])
    assert "| 2 | C2 | 500.0 | 50.0 | 80 | 79.97 |\n" in report          # a share not reached reads below the one asked
    header, rule = next((line, below) for line, below in zip(report.splitlines(), report.splitlines()[1:])
                        if "Performance required" in line)
    assert header.count("|") == rule.count("|") == 7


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
    On this 12 m plot, with 82 % of the performance kept, that is 0.9 points at 0.5 m voxels and 2.0 at 1 m, measured 2026-12-23;
    without the clip the two agree within 0.02. The less is carved, the larger it is: 1.5 points at 0.5 m voxels with 70 % kept."""
    from dataclasses import replace
    from urbansolarcarver.check_settings import CheckSettings
    from urbansolarcarver.solar_check import run_geometries, solar_check
    scene = plot_scene(tmp_path)
    config = scene.config(tmp_path / "run", "daylight", voxel_size=0.5, grid_step=0.5, threshold="performance_kept",
                          performance_kept=0.82, performance_readout=True)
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
