"""The threshold rule performance_kept: the cutoff whose carving keeps the share asked of what an empty site gives the test
surfaces (api_core/_performance_readout.py, cutoff_keeping), alone on a column of voxels and in the thresholding stage."""
import importlib
import json

import numpy as np
import pytest
import torch
import yaml

from _cutoffs import SKY_PATCH_MODES
from _geometry import box_between
from _plot_scene import plot_scene
from _readout_stubs import FRESH_CURVE, StubMeasure, nested_masks, not_nested_masks, record_curves_built
from _stage_scene import cube_config
from urbansolarcarver import preprocessing, run_chain, thresholding
from urbansolarcarver.api_core._performance_readout import (
    EarlierCurve, Taken, cutoff_keeping, figures_at, performance_block, performance_curve,
)
from urbansolarcarver.chain_config import load_chain
from urbansolarcarver.errors import RunCancelled, StageChainError
from urbansolarcarver.local_web_service.example_catalog import EXAMPLE_PROJECTS_FOLDER, EXAMPLE_WEATHER_FILE_NAME
from urbansolarcarver.local_web_service.projects import ProjectStore
from urbansolarcarver.pydantic_schemas import ThresholdSpec
from urbansolarcarver.run_context import RunContext, run_context
from urbansolarcarver.warp_kernels import dda_backend_available

REQUIRES_WARP_CPU = pytest.mark.skipif(not dda_backend_available(torch.device("cpu")), reason="Warp CPU unavailable")

SHORT = 0.001          # 0.1 point
EXCESS = 0.002         # 0.2 point

# --- the reading of the cutoff, on a column of voxels --------------------------------------------------------------

# Voxel i has the score i, and each voxel stands in the way of one ray. Voxel 0 is never carved. Of the other 311 scores the
# candidates are the lowest and every tenth after it, so candidate j is 1 + 10 j (the first one just below 1) and ten voxels go
# between two candidates.
VOXELS, STEP_OF_CANDIDATES = 312, 10
SHAPE = (1, 1, VOXELS + 1)
SCORES = np.arange(VOXELS + 1, dtype=np.float32).reshape(SHAPE)
OCCUPIED = SCORES < VOXELS                                        # the last cell is empty: its ray is always open
NEVER_CARVED = SCORES == 0

# The brackets of the cases, by their lower candidate.
LOWER, BEND, STEP, LATE_BEND, LATE_STEP = 10, 15, 20, 25, 27


def _between(candidate):
    """The ten voxels carved at *candidate* and kept at the next one."""
    first = STEP_OF_CANDIDATES * candidate + 2
    return slice(first, first + STEP_OF_CANDIDATES)


WEIGHTS = np.ones(VOXELS + 1)
WEIGHTS[:32] = 0.0                                                # the lowest candidates open nothing more
WEIGHTS[0] = 10.0
WEIGHTS[_between(BEND)] = [1.6] * 5 + [0.4] * 5                   # eight tenths of it lost in the lower half
WEIGHTS[_between(STEP)] = [10.0] + [0.0] * 9                      # all of it lost just above the lower candidate
SCORES[..., _between(STEP).start] = STEP_OF_CANDIDATES * STEP + 1.01    # so close that no reading comes below it
WEIGHTS[_between(LATE_BEND)] = [0.4] * 5 + [1.6] * 5              # eight tenths of it lost in the upper half
WEIGHTS[_between(LATE_STEP)] = [0.0] * 6 + [10.0] + [0.0] * 3     # all of it lost a little above the middle
WEIGHTS[VOXELS] = 60.0
EMPTY = WEIGHTS.sum()

_nested = nested_masks(OCCUPIED, SCORES, NEVER_CARVED)
_not_nested = not_nested_masks(_nested, (0, 0, 40), from_cutoff=60.0)


def _measure():
    return StubMeasure([([voxel], weight) for voxel, weight in enumerate(WEIGHTS)])


def _curve(mask_at=_nested, **changes):
    return performance_curve(_measure(), received=OCCUPIED, decide=OCCUPIED & ~NEVER_CARVED, compared=SCORES,
                             mask_at=mask_at, **changes)


CURVE = _curve()


def _asked_below(candidate, weight):
    """The share at *candidate* less *weight*."""
    return (CURVE.open_at[candidate] - weight) / EMPTY


ASKED_BETWEEN = _asked_below(LOWER, 4.4)
ASKED_ON_THE_BEND = _asked_below(BEND, 5.0)
ASKED_ON_THE_STEP = _asked_below(STEP, 5.0)
ASKED_ON_THE_LATE_BEND = _asked_below(LATE_BEND, 5.0)
ASKED_ON_THE_LATE_STEP = _asked_below(LATE_STEP, 5.0)
PERFORMANCE_OF_THE_LEAST_CARVING = CURVE.open_at[-1] / EMPTY


def _taken_with_trace(asked, mask_at=_nested):
    curve, cutoffs_traced = _curve(mask_at), []

    def traced(cutoff):
        cutoffs_traced.append(cutoff)
        return mask_at(cutoff)
    return cutoff_keeping(asked, curve, _measure(), traced), cutoffs_traced


def _taken(asked, mask_at=_nested):
    return _taken_with_trace(asked, mask_at)[0]


def _share_at(cutoff):
    """The share the test surfaces keep through the final mask of *cutoff*."""
    return _measure().open_weight(_nested(cutoff).final).sum() / EMPTY


def test_the_curve_holds_the_candidates_only():
    assert len(CURVE.cutoffs) == 32 and CURVE.includes_slope_limit
    assert np.array_equal(CURVE.cutoffs[1:], np.arange(11, 312, 10))
    for cutoff, open_weight, kept in zip(CURVE.cutoffs, CURVE.open_at, CURVE.voxels_kept):
        mask = _nested(cutoff).final
        assert open_weight == pytest.approx(_measure().open_weight(mask).sum()) and kept == mask.sum()


def test_a_share_between_two_candidates_is_read_and_measured():
    taken = _taken(asked=ASKED_BETWEEN)
    assert taken.outcome == "reached" and taken.readings >= 1
    assert CURVE.cutoffs[LOWER] < taken.cutoff < CURVE.cutoffs[LOWER + 1]
    assert taken.open_now / EMPTY >= ASKED_BETWEEN - SHORT
    final = _nested(taken.cutoff).final
    assert (taken.open_now, taken.voxels_kept) == (_measure().open_weight(final).sum(), final.sum())


def test_a_reading_that_falls_short_is_read_again_below_it():
    taken, cutoffs_traced = _taken_with_trace(asked=ASKED_ON_THE_BEND)
    assert taken.readings == 2 and cutoffs_traced[1] < cutoffs_traced[0]
    assert taken.cutoff == cutoffs_traced[1] and taken.outcome == "reached"
    assert taken.open_now / EMPTY >= ASKED_ON_THE_BEND - SHORT


def test_a_reading_far_above_the_share_becomes_the_lower_end_and_the_search_goes_on():
    taken, cutoffs_traced = _taken_with_trace(asked=ASKED_ON_THE_LATE_BEND)
    assert _share_at(cutoffs_traced[0]) > ASKED_ON_THE_LATE_BEND + EXCESS
    assert taken.readings == len(cutoffs_traced) >= 2 and cutoffs_traced[1] > cutoffs_traced[0]
    assert taken.cutoff > cutoffs_traced[0] and taken.outcome == "reached"
    assert -SHORT <= taken.open_now / EMPTY - ASKED_ON_THE_LATE_BEND <= EXCESS


def test_a_reading_within_two_tenths_of_a_point_above_the_share_is_taken():
    taken, cutoffs_traced = _taken_with_trace(asked=ASKED_BETWEEN)
    assert 0.0 < _share_at(cutoffs_traced[0]) - ASKED_BETWEEN <= EXCESS
    assert cutoffs_traced == [taken.cutoff] and (taken.outcome, taken.readings) == ("reached", 1)


def test_a_candidate_within_two_tenths_of_a_point_of_the_share_is_taken_without_a_reading():
    just_within, just_beyond = (_asked_below(LOWER, share * EMPTY) for share in (0.0019, 0.0021))
    taken = _taken(asked=just_within)
    assert (taken.outcome, taken.readings, taken.cutoff) == ("reached", 0, CURVE.cutoffs[LOWER])
    assert (taken.open_now, taken.voxels_kept) == (CURVE.open_at[LOWER], CURVE.voxels_kept[LOWER])
    assert _taken(asked=just_beyond).readings > 0


def test_two_readings_that_moved_the_same_end_are_followed_by_one_at_the_middle():
    _, from_below = _taken_with_trace(asked=ASKED_ON_THE_LATE_BEND)       # the first two reach the share
    assert from_below[2] == pytest.approx((from_below[1] + CURVE.cutoffs[LATE_BEND + 1]) / 2)
    _, from_above = _taken_with_trace(asked=_asked_below(STEP, 2.0))      # the first two fall short
    assert from_above[2] == pytest.approx((CURVE.cutoffs[STEP] + from_above[1]) / 2)


def test_after_six_readings_that_all_fall_short_the_candidate_is_taken():
    taken, cutoffs_traced = _taken_with_trace(asked=ASKED_ON_THE_STEP)
    assert all(_share_at(cutoff) < ASKED_ON_THE_STEP - SHORT for cutoff in cutoffs_traced)
    assert taken.readings == len(cutoffs_traced) == 6
    assert taken.cutoff == CURVE.cutoffs[STEP] and taken.outcome == "reached"
    assert (taken.open_now, taken.voxels_kept) == (CURVE.open_at[STEP], CURVE.voxels_kept[STEP])


def test_the_cutoff_taken_is_the_last_reading_that_reached_the_share():
    taken, cutoffs_traced = _taken_with_trace(asked=ASKED_ON_THE_LATE_STEP)
    reached = [cutoff for cutoff in cutoffs_traced if _share_at(cutoff) >= ASKED_ON_THE_LATE_STEP - SHORT]
    assert taken.readings == 6 and len(reached) >= 2 and cutoffs_traced[-1] not in reached
    assert taken.cutoff == reached[-1] == max(reached) and taken.outcome == "reached"
    final = _nested(taken.cutoff).final
    assert (taken.open_now, taken.voxels_kept) == (_measure().open_weight(final).sum(), final.sum())


def test_the_share_of_a_candidate_takes_that_candidate_without_a_reading():
    taken = _taken(asked=CURVE.open_at[LOWER] / EMPTY)
    assert (taken.outcome, taken.readings, taken.cutoff) == ("reached", 0, CURVE.cutoffs[LOWER])


def test_a_share_already_there_takes_the_least_carving():
    taken = _taken(asked=PERFORMANCE_OF_THE_LEAST_CARVING - 0.05)
    assert (taken.outcome, taken.readings, taken.cutoff) == ("already_there", 0, CURVE.cutoffs[-1])


def test_a_share_no_cut_reaches_takes_the_least_carving_that_reaches_the_most():
    taken = _taken(asked=1.0)        # a kept voxel stands in the way at every cutoff
    assert taken.outcome == "not_reached" and taken.open_now == CURVE.open_at.max()
    assert taken.cutoff == CURVE.cutoffs[np.nonzero(CURVE.open_at == CURVE.open_at.max())[0][-1]]
    assert taken.cutoff > CURVE.cutoffs[0] and taken.readings == 0


@pytest.mark.parametrize("asked, readings, takes_a_reading", [
    (ASKED_BETWEEN, 2, True), (ASKED_ON_THE_LATE_STEP, 6, True), (ASKED_ON_THE_STEP, 6, False),
])
def test_masks_that_are_not_nested_give_the_figures_of_the_final_mask(asked, readings, takes_a_reading):
    taken, cutoffs_traced = _taken_with_trace(asked, _not_nested)
    assert _curve(_not_nested).includes_slope_limit is False
    assert (taken.outcome, taken.readings) == ("reached", readings)
    assert (taken.cutoff in cutoffs_traced[:readings]) is takes_a_reading
    assert len(cutoffs_traced) == readings + (not takes_a_reading)          # a candidate is traced after the readings
    assert taken.open_now == _measure().open_weight(_not_nested(taken.cutoff).final).sum()


@pytest.mark.parametrize("asked, outcome", [(PERFORMANCE_OF_THE_LEAST_CARVING - 0.05, "reached"), (1.0, "not_reached")])
def test_masks_that_are_not_nested_trace_the_final_mask_of_a_candidate_too(asked, outcome):
    taken, cutoffs_traced = _taken_with_trace(asked, _not_nested)
    assert taken.outcome == outcome and cutoffs_traced == [taken.cutoff] and taken.readings == 0
    assert taken.open_now == _measure().open_weight(_not_nested(taken.cutoff).final).sum()


def test_a_cutoff_that_was_given_is_read_from_the_curve_or_traced():
    traced = []

    def mask_at(cutoff):
        traced.append(cutoff)
        return _nested(cutoff)
    at_candidate = figures_at(CURVE.cutoffs[LOWER], CURVE, _measure(), mask_at)
    assert not traced and at_candidate.open_now == CURVE.open_at[LOWER]
    between = figures_at(104.0, CURVE, _measure(), mask_at)
    assert traced == [104.0] and between.open_now == _measure().open_weight(_nested(104.0).final).sum()
    assert {(taken.outcome, taken.readings) for taken in (at_candidate, between)} == {(None, 0)}


def test_a_curve_read_back_from_the_summary_is_the_curve_it_was():
    """To the last digit, so a run that reuses it takes the same cutoff."""
    measure = _measure()
    selection = dict(received=OCCUPIED, decide=OCCUPIED & ~NEVER_CARVED)
    block = performance_block(measure, CURVE, _taken(ASKED_BETWEEN), asked=ASKED_BETWEEN, max_volume=OCCUPIED,
                              received=OCCUPIED, slope_limit_voxels=0)
    earlier = EarlierCurve("key", block["curve"]["points"], True, block["performance_before"], int(OCCUPIED.sum()))
    again = performance_curve(measure, compared=SCORES, mask_at=None, earlier=earlier, **selection)
    for field, value in CURVE._asdict().items():
        assert np.array_equal(getattr(again, field), value), field


@pytest.mark.parametrize("mask_at", [_nested, _not_nested], ids=["nested", "not nested"])
@pytest.mark.parametrize("asked", [ASKED_BETWEEN, ASKED_ON_THE_BEND, ASKED_ON_THE_STEP, ASKED_ON_THE_LATE_STEP, 1.0])
def test_the_progress_of_the_reading_never_falls_and_ends_full(asked, mask_at):
    seen = []
    cutoff_keeping(asked, _curve(mask_at), _measure(), mask_at, progress=seen.append)
    assert seen == sorted(seen) and seen[-1] == 1.0


def test_the_reading_can_be_cancelled_before_a_mask():
    context, built = RunContext(), []

    def cancel_after_the_first(cutoff):
        built.append(cutoff)
        context.cancel()
        return _nested(cutoff)
    with run_context(context), pytest.raises(RunCancelled):
        cutoff_keeping(ASKED_ON_THE_STEP, CURVE, _measure(), cancel_after_the_first)
    assert len(built) == 1


# --- in the stage, on the cube --------------------------------------------------------------------------------------

@pytest.fixture
def curves_built(monkeypatch):
    """The costly parts of the curves built during the test, in the order they ran (record_curves_built)."""
    return record_curves_built(monkeypatch)


def _keeping(folder, share, **settings):
    """The cube's daylight config that keeps *share* of the performance."""
    return cube_config(folder, threshold="performance_kept", performance_kept=share, performance_readout=True, **settings)


def _summary(folder):
    return json.loads((folder / "thr/diagnostics/diagnostic.json").read_text(encoding="utf-8"))


def _carved(folder, performance_kept, **settings):
    """The thresholding result of a run on the cube in *folder*, and the performance block of its summary."""
    config = _keeping(folder, performance_kept, **settings)
    result = thresholding(preprocessing(config, folder / "pre"), config, folder / "thr")
    return result, _summary(folder)["performance"]


def _block(folder, performance_kept):
    return _carved(folder, performance_kept)[1]


@REQUIRES_WARP_CPU
def test_a_daylight_carving_keeps_the_performance_asked(tmp_path):
    block = _block(tmp_path, performance_kept=0.6)
    assert block["asked"] == 0.6 and block["outcome"] == "reached"
    assert 0.6 - SHORT <= block["performance"]
    assert _summary(tmp_path)["threshold_method"] == "performance_kept"
    assert _summary(tmp_path)["threshold_value"] == block["curve"]["chosen_cutoff"]


@REQUIRES_WARP_CPU
def test_the_mask_is_that_of_the_cutoff_taken(tmp_path):
    result, _ = _carved(tmp_path, performance_kept=0.6)
    by_cutoff = cube_config(tmp_path, threshold=result.threshold_value)
    again = thresholding(tmp_path / "pre", by_cutoff, tmp_path / "by_cutoff")
    assert 0 < result.voxels_removed and np.array_equal(np.load(again.mask_path), np.load(result.mask_path))


@REQUIRES_WARP_CPU
def test_a_run_that_reuses_the_curve_gives_the_mask_of_a_fresh_run(tmp_path, curves_built):
    _carved(tmp_path, performance_kept=0.5)
    assert curves_built == FRESH_CURVE
    config = _keeping(tmp_path, 0.6)
    reused = thresholding(tmp_path / "pre", config, tmp_path / "thr")
    assert curves_built == FRESH_CURVE
    fresh = thresholding(tmp_path / "pre", config, tmp_path / "fresh")
    assert curves_built == 2 * FRESH_CURVE
    assert reused.threshold_value == fresh.threshold_value
    assert np.array_equal(np.load(reused.mask_path), np.load(fresh.mask_path))


@REQUIRES_WARP_CPU
def test_a_run_that_changes_only_the_share_builds_no_curve(tmp_path, curves_built):
    _, first = _carved(tmp_path, performance_kept=0.5)
    thresholding(tmp_path / "pre", _keeping(tmp_path, 0.75), tmp_path / "thr")
    second = _summary(tmp_path)["performance"]
    assert curves_built == FRESH_CURVE
    assert second["asked"] == 0.75 and second["performance"] > first["performance"]
    assert second["curve"]["points"] == first["curve"]["points"]


@pytest.mark.slow
@REQUIRES_WARP_CPU
def test_on_a_small_cube_a_higher_share_never_keeps_more_and_the_excess_stays_small(tmp_path):
    half_metre = dict(voxel_size=0.5, grid_step=0.5)
    pre = preprocessing(_keeping(tmp_path, 0.4, **half_metre), tmp_path / "pre")
    voxels_kept, excess = [], []
    for percent in range(40, 99, 2):
        share = percent / 100
        result = thresholding(pre, _keeping(tmp_path, share, **half_metre), tmp_path / "thr")    # reuses the curve
        block = _summary(tmp_path)["performance"]
        voxels_kept.append(result.voxels_kept)
        if block["outcome"] == "reached":
            excess.append(block["performance"] - share)
    assert voxels_kept == sorted(voxels_kept, reverse=True)
    assert len(excess) > 20 and min(excess) >= -SHORT and np.mean(excess) <= 0.005


@REQUIRES_WARP_CPU
def test_a_share_already_there_cuts_no_score_and_raises_no_issue(tmp_path):
    result, block = _carved(tmp_path, performance_kept=0.005)         # the whole cube lets 0.6 % through
    assert block["outcome"] == "already_there" and result.issues == ()
    assert block["slope_limit_volume"] == _summary(tmp_path)["slope_limit_extra_voxels_removed"] / _summary(tmp_path)["voxels_occupied"]
    assert block["readings"] == 0 and result.voxels_removed == _summary(tmp_path)["slope_limit_extra_voxels_removed"]


@REQUIRES_WARP_CPU
def test_the_slope_limits_volume_is_a_share_of_the_maximum_volume(tmp_path):
    _, block = _carved(tmp_path, performance_kept=0.6, max_slope_deg=30.0)
    summary = _summary(tmp_path)
    assert block["slope_limit_volume"] == summary["slope_limit_extra_voxels_removed"] / summary["voxels_occupied"] > 0.0


@REQUIRES_WARP_CPU
@pytest.mark.filterwarnings("ignore:thresholding")
@pytest.mark.parametrize("what_stands_in_the_way", ["a kept volume", "voxels without a score"])
def test_a_share_no_cut_reaches_says_so_and_names_a_kept_volume_only_when_there_is_one(tmp_path, what_stands_in_the_way):
    settings = dict(score_smoothing=0.0)
    if what_stands_in_the_way == "a kept volume":
        box_between([-6, -6, -6], [0, 6, -4]).export(tmp_path / "kept.ply")
        settings["kept_volume_path"] = str(tmp_path / "kept.ply")
    config = _keeping(tmp_path, 1.0, **settings)
    pre = preprocessing(config, tmp_path / "pre")
    if what_stands_in_the_way == "voxels without a score":
        manifest = json.loads(pre.manifest_path.read_text(encoding="utf-8"))
        scores = np.load(pre.out_dir / manifest["scores_path"])
        grid = scores.reshape(manifest["shape"])
        grid[:grid.shape[0] // 2] = 0.0
        np.save(pre.out_dir / manifest["scores_path"], scores)
    result = thresholding(pre, config, tmp_path / "thr")
    block = _summary(tmp_path)["performance"]
    assert block["outcome"] == "not_reached" and block["performance"] < 1.0
    assert block["performance"] == max(point["performance"] for point in block["curve"]["points"])
    assert [issue.code for issue in result.issues] == ["performance_kept_not_reached"]      # also when every decided voxel goes
    message = result.issues[0].message
    most = f"thresholding: the performance is {100 * block['performance']:.1f}% at most, less than the 100% asked for. "
    assert message.startswith(most + "The result carves the least that keeps this much.")
    assert ("The kept volume holds voxels" in message) is (what_stands_in_the_way == "a kept volume")
    if what_stands_in_the_way == "a kept volume":
        assert result.voxels_kept == _summary(tmp_path)["kept_volume"]["voxels"]


@REQUIRES_WARP_CPU
@pytest.mark.filterwarnings("ignore:thresholding")
@pytest.mark.parametrize("asked, asked_printed, most, printed", [
    (0.7, "70", 0.65, "65.0"), (0.7, "70", 0.6996, "69.96"), (0.7, "70", 0.699996, "69.9996"),
    (0.70049, "70.049", 0.7002, "70.0"), (0.825, "82.5", 0.8248, "82.48"),
])
def test_the_most_a_cut_gives_never_reads_as_the_share_asked(tmp_path, monkeypatch, asked, asked_printed, most, printed):
    def not_reached(asked, curve, measure, mask_at, **_):
        return Taken(float(curve.cutoffs[0]), most * float(measure.open_empty.sum()), 0, "not_reached", 0)
    # By its module name: the package gives the function thresholding under the same name.
    monkeypatch.setattr(importlib.import_module("urbansolarcarver.api_core.thresholding"), "cutoff_keeping", not_reached)
    result, _ = _carved(tmp_path, performance_kept=asked)
    assert [issue.message for issue in result.issues] == [
        f"thresholding: the performance is {printed}% at most, less than the {asked_printed}% asked for. "
        "The result carves the least that keeps this much."]


@REQUIRES_WARP_CPU
@pytest.mark.filterwarnings("ignore:Keeping the performance asked for")
def test_a_share_that_takes_every_voxel_says_so(tmp_path):
    result, block = _carved(tmp_path, performance_kept=1.0)
    assert block["volume"] == 0.0 and block["performance"] == 1.0
    assert [(issue.code, issue.message) for issue in result.issues] == [
        ("everything_carved", "Keeping the performance asked for carves every voxel this criterion decides.")]


@REQUIRES_WARP_CPU
def test_an_analysis_without_the_measure_is_refused(tmp_path):
    pre = preprocessing(cube_config(tmp_path), tmp_path / "pre")                  # written with the readout off
    with pytest.raises(StageChainError, match="no performance measure.*performance_readout.*Re-run preprocessing") as raised:
        thresholding(pre, _keeping(tmp_path, 0.6), tmp_path / "thr")
    assert str(pre.manifest_path) in str(raised.value) and "'performance_kept'" in str(raised.value)
    assert not (tmp_path / "thr/mask.npy").exists()


@REQUIRES_WARP_CPU
@pytest.mark.filterwarnings("ignore:preprocessing", "ignore:thresholding")
def test_nothing_reaching_the_test_surfaces_cuts_no_score_and_says_so(tmp_path):
    box_between([-10, 14, -5], [10, 20, 20]).export(tmp_path / "around.ply")      # the facade stands inside it
    config = plot_scene(tmp_path).config(tmp_path / "run", "daylight", context_path=tmp_path / "around.ply",
                                         threshold="performance_kept", performance_readout=True, max_slope_deg=30.0)
    result = thresholding(preprocessing(config, tmp_path / "pre"), config, tmp_path / "thr")
    assert [(issue.code, issue.message) for issue in result.issues] == [
        ("performance_no_open_rays", "thresholding: nothing reaches the test surfaces on an empty site, so there is no "
                                     "performance to keep. No score is cut.")]
    assert "performance" not in _summary(tmp_path) and result.performance is None
    assert result.voxels_removed == 0 < result.voxels_kept and result.threshold_method == "performance_kept"

    # The slope limit acts as for any other setting: on what an earlier criterion left steep, the mask is that of the cutoff.
    steep = np.load(result.mask_path)
    steep[:, steep.shape[1] // 2:, steep.shape[2] // 3:] = False
    np.save(result.mask_path, steep)
    later = thresholding(tmp_path / "pre", config, tmp_path / "later", after=result)
    by_cutoff = config.model_copy(update={"threshold": ThresholdSpec(method="cutoff", value=later.threshold_value)})
    again = thresholding(tmp_path / "pre", by_cutoff, tmp_path / "by_cutoff", after=result)
    assert np.array_equal(np.load(later.mask_path), np.load(again.mask_path))
    slope_limit_took = json.loads((later.out_dir / "diagnostics/diagnostic.json").read_text(encoding="utf-8"))[
        "slope_limit_extra_voxels_removed"]
    assert later.voxels_removed == slope_limit_took > 0


@REQUIRES_WARP_CPU
def test_a_cutoff_that_was_given_reports_no_share_asked(tmp_path):
    config = cube_config(tmp_path, threshold=1.0, performance_readout=True)
    thresholding(preprocessing(config, tmp_path / "pre"), config, tmp_path / "thr")
    block = _summary(tmp_path)["performance"]
    assert (block["asked"], block["outcome"], block["readings"]) == (None, None, 0)
    assert block["curve"]["chosen_cutoff"] == 1.0


@REQUIRES_WARP_CPU
@pytest.mark.filterwarnings("ignore:thresholding")
def test_nothing_left_to_decide_needs_no_performance(tmp_path):
    box_between([-20, -20, -20], [20, 20, 20]).export(tmp_path / "kept.ply")
    config = _keeping(tmp_path, 0.6, kept_volume_path=str(tmp_path / "kept.ply"))
    result = thresholding(preprocessing(config, tmp_path / "pre"), config, tmp_path / "thr")
    assert [issue.code for issue in result.issues] == ["nothing_left_to_decide"] and result.voxels_removed == 0
    assert "performance" not in _summary(tmp_path)


# --- on the chains of the examples ----------------------------------------------------------------------------------

def _project_of(store, templates, example):
    """The folder of a project made from *example* as the app makes it."""
    templates.copy_example_project(store, example, example)
    return store.open(example)


def _chain_keeping(project_folder, run_folder, share=None):
    """The chain of the project's config.yaml on the GPU, each weighted criterion keeping *share* (its own setting for None)."""
    data = yaml.safe_load((project_folder / "config.yaml").read_text(encoding="utf-8"))
    for criterion in data["criteria"]:
        if share is not None and criterion["mode"] in SKY_PATCH_MODES:
            criterion["performance_kept"] = share
    path = project_folder / "chain_of_the_test.yaml"              # beside config.yaml, whose paths are relative to it
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    weather = EXAMPLE_PROJECTS_FOLDER / "weather" / EXAMPLE_WEATHER_FILE_NAME
    return load_chain(str(path), {"device": "cuda", "out_dir": str(run_folder), "epw_path": str(weather)})


def _weighted_blocks(run_folder, chain):
    """The performance block of each weighted criterion of a run of *chain*."""
    folders = [run_folder / "criteria" / criterion.id for criterion in chain.criteria
               if criterion.config.mode in SKY_PATCH_MODES]
    return [json.loads((folder / "thresholding/diagnostics/diagnostic.json").read_text(encoding="utf-8"))["performance"]
            for folder in folders]


@pytest.mark.slow
@pytest.mark.gpu
@pytest.mark.filterwarnings("ignore::UserWarning")
@pytest.mark.parametrize("example, weighted_criteria", [("tower_by_a_park", 1), ("townhouse_gap_plot", 3)])
def test_the_example_chains_reach_the_share_asked(tmp_path, example_project_templates, example, weighted_criteria):
    """Measured 2026-12-23: a share that was not already there was reached with one reading each time, 0.1 points short of the
    one asked to 0.15 points above it."""
    project = _project_of(ProjectStore(tmp_path / "projects"), example_project_templates, example)
    run = tmp_path / "run"
    run_chain(_chain_keeping(project, run), produce=("thresholding",))
    outcomes = []
    for asked in (0.75, 0.8, 0.85, 0.9, 0.95):
        chain = _chain_keeping(project, run, asked)
        run_chain(chain, produce=("thresholding",), start_from="thresholding")
        blocks = _weighted_blocks(run, chain)
        assert len(blocks) == weighted_criteria
        for block in blocks:
            outcomes.append(block["outcome"])
            if block["outcome"] != "already_there":
                assert asked - SHORT <= block["performance"] <= asked + 0.01
    assert "reached" in outcomes
