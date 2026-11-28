"""The view_kept threshold of the view mode on the plot scene (tests/_plot_scene.py): thresholding searches the carve
fraction for the least carving whose view kept reaches the share asked for, and reports the view kept for every method."""
import json
from pathlib import Path

import numpy as np
import pytest
import trimesh
import yaml

from _plot_scene import SCENE_SETTINGS, plot_scene
from test_view_mode import EAST, NORTH, SOUTH
from urbansolarcarver.errors import ConfigError
from urbansolarcarver.load_config import build_config
from urbansolarcarver.pydantic_schemas import ThresholdSpec, resolve_threshold

DAYLIGHT = dict(max_volume_path="volume.ply", test_surface_path="facade.ply", context_path="context.ply",
                out_dir="run", mode="daylight", **SCENE_SETTINGS)


def _view(folder, **values):
    """Run the plot scene in mode view with the SOUTH region and, unless *values* name another, the threshold method
    view_kept; return (kept voxel count, the summary's "view" dict, issues)."""
    from urbansolarcarver import run_pipeline
    folder = Path(folder)
    scene = plot_scene(folder)
    values.setdefault("view_regions", [SOUTH])
    values.setdefault("threshold", "view_kept")
    result = run_pipeline(scene.config(folder / "run", "view", **values), folder / "run", produce=("thresholding",))
    summary = json.loads((result.thresholding.out_dir / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8"))
    return result.thresholding.voxels_kept, summary["view"], result.issues


def _occupied(folder):
    """The set voxels of the run's ``voxel_grid.npy`` in *folder*."""
    return int(np.count_nonzero(np.load(Path(folder) / "run" / "preprocessing" / "voxel_grid.npy")))


def _chain_issues(folder):
    """A chain on the plot scene: tilted_plane at 1 degree, which removes everything, then view; return its issues."""
    from urbansolarcarver import run_chain
    from urbansolarcarver.chain_config import load_chain
    folder = Path(folder)
    scene = plot_scene(folder)
    data = dict(max_volume_path=str(scene.volume), context_path=str(scene.context), out_dir=str(folder / "run"),
                **SCENE_SETTINGS, criteria=[
                    {"mode": "tilted_plane", "test_surface_path": str(scene.facade), "tilted_plane_angle_deg": 1.0},
                    {"mode": "view", "test_surface_path": str(scene.facade), "view_regions": [SOUTH],
                     "threshold": "view_kept", "view_kept": 0.9},
                ])
    path = folder / "chain.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return run_chain(load_chain(str(path)), folder / "run", produce=("thresholding",)).issues


@pytest.mark.slow
def test_after_a_criterion_that_carved_part_of_the_volume_the_view_starts_higher_and_is_reached(tmp_path):
    """A chain on the plot scene: daylight at carve fraction 0.4, then view at view_kept 0.6. The daylight carving opens
    part of the view, so the view criterion starts from more of it than alone, and its search still reaches 0.6."""
    from urbansolarcarver import run_chain
    from urbansolarcarver.chain_config import load_chain
    _, alone, _ = _view(tmp_path / "alone", view_kept=0.6)
    folder = tmp_path / "chain"
    scene = plot_scene(folder)
    data = dict(max_volume_path=str(scene.volume), context_path=str(scene.context), out_dir=str(folder / "run"),
                **SCENE_SETTINGS, criteria=[
                    {"mode": "daylight", "test_surface_path": str(scene.facade), "carve_fraction": 0.4},
                    {"mode": "view", "test_surface_path": str(scene.facade), "view_regions": [SOUTH],
                     "threshold": "view_kept", "view_kept": 0.6},
                ])
    path = folder / "chain.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    result = run_chain(load_chain(str(path)), folder / "run", produce=("thresholding",))
    last = Path(result.criteria[-1].thresholding.out_dir)
    view = json.loads((last / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8"))["view"]
    assert view["view_kept_start"] > alone["view_kept_start"]
    assert view["view_kept"] >= 0.6 - 1e-9 and view["carve_fraction_found"] is not None


@pytest.mark.slow
def test_the_view_asked_for_is_reached_with_the_least_carving(tmp_path):
    kept_half, view_half, _ = _view(tmp_path / "a", view_kept=0.5)
    kept_most, view_most, _ = _view(tmp_path / "b", view_kept=0.9)
    assert view_half["view_kept"] >= 0.5 and view_most["view_kept"] >= 0.9
    assert kept_most < kept_half
    assert 0.0 < view_half["carve_fraction_found"] <= view_most["carve_fraction_found"] <= 1.0


@pytest.mark.slow
def test_the_whole_view_takes_every_blocking_voxel(tmp_path):
    _, view, _ = _view(tmp_path, view_kept=1.0)
    assert view["view_kept"] == pytest.approx(1.0, abs=1e-6) and view["points_without_view_left"] == 0


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:Thresholding produced an all-True mask")
@pytest.mark.filterwarnings("ignore:The view asked for is already kept")
def test_a_view_the_volume_already_leaves_carves_nothing(tmp_path):
    _, start, _ = _view(tmp_path / "a", threshold="carve_fraction", carve_fraction=0.0)
    kept, view, issues = _view(tmp_path / "b", view_kept=max(start["view_kept_start"] / 2, 1e-3))
    assert view["carve_fraction_found"] == 0.0 and any(issue.code == "nothing_carved" for issue in issues)


@pytest.mark.slow
def test_the_other_methods_still_report_the_view(tmp_path):
    _, view, _ = _view(tmp_path, threshold="carve_fraction", carve_fraction=0.7)
    assert view["carve_fraction_found"] is None and 0.0 < view["view_kept"] <= 1.0
    assert view["view_kept"] > view["view_kept_start"]


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:The view asked for is already kept")
@pytest.mark.filterwarnings("ignore:thresholding. no test point sees")
def test_regions_no_point_faces_carve_nothing_and_say_so(tmp_path):
    kept, view, issues = _view(tmp_path, view_regions=[NORTH])
    assert view["view_kept"] is None and any(issue.code == "view_no_open_rays" for issue in issues)
    assert kept == _occupied(tmp_path)


def test_view_kept_is_refused_outside_the_view_mode():
    with pytest.raises(ConfigError, match="view_kept.*daylight|daylight.*view_kept"):
        build_config({**DAYLIGHT, "threshold": "view_kept"})


def test_view_kept_without_a_value_takes_the_view_kept_setting():
    assert resolve_threshold("view", ThresholdSpec(method="view_kept"), 0.7) == ThresholdSpec(method="view_kept", value=0.75)
    assert resolve_threshold("view", ThresholdSpec(method="view_kept"), 0.7, view_kept=0.4).value == 0.4
    assert resolve_threshold("view", ThresholdSpec(method="view_kept", value=0.6), 0.7, view_kept=0.4).value == 0.6
    assert resolve_threshold("daylight", None, 0.7).method == "carve_fraction"
    with pytest.raises(ValueError):
        ThresholdSpec(method="view_kept", value=0.0)


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:Thresholding produced an all-False mask")
@pytest.mark.filterwarnings("ignore:thresholding. the previous criterion kept no voxel")
def test_view_kept_after_a_criterion_that_left_nothing_does_not_search(tmp_path):
    """A chain: tilted_plane at 1 degree removes everything, then view."""
    issues = _chain_issues(tmp_path)
    assert any(issue.code == "nothing_left_to_carve" for issue in issues)
    assert not any(issue.code == "view_kept_not_reached" for issue in issues)


def test_the_run_report_lists_the_view_kept(tmp_path):
    from urbansolarcarver.api_core._reporting import generate_run_report
    figures = dict(view_kept=0.8, view_kept_start=0.3, points_with_view=169, points_without_view_left=4)
    view = dict(figures, carve_fraction_found=0.4375, regions=[dict(figures, name="South")],
                by_height=[dict(figures, from_m=0.0, to_m=6.0), dict(figures, view_kept=None, from_m=6.0, to_m=12.0)])
    thr_dir = tmp_path / "thresholding"
    (thr_dir / "diagnostics").mkdir(parents=True)
    (thr_dir / "diagnostics" / "diagnostic.json").write_text(
        json.dumps({"threshold_method": "view_kept", "threshold_value": 0.1, "view": view}), encoding="utf-8")
    report = generate_run_report(tmp_path, tmp_path / "preprocessing", thr_dir).read_text(encoding="utf-8")
    assert "- **View kept:** 80.0% (at the start: 30.0%)" in report
    assert "- **View kept toward South:** 80.0%" in report
    assert "0 to 6 m: 80.0%, 6 to 12 m: -" in report
    assert "- **Test points with no view left:** 4 of 169" in report
    assert "- **Carve fraction found:** 0.438" in report


def test_the_view_cells_line_says_when_the_cells_were_coarsened():
    from urbansolarcarver.api_core._reporting import _view_cells_line
    line = _view_cells_line({"regions": ["Sea", "Ridge"], "cells": 2400, "cell_deg": 1.2, "cell_deg_wanted": 0.8})
    assert line.startswith("- **View regions:** Sea, Ridge; 2,400 cells 1.2 degrees wide (coarsened from 0.8 degrees")


@pytest.mark.slow
def test_the_run_report_gives_the_view_of_a_view_criterion_that_is_not_the_last(tmp_path):
    """A chain of two on the plot scene, run to exporting: view first (two regions), daylight second. The Thresholding
    and Preprocessing sections describe daylight, so the view of the first criterion, its regions and cells included,
    is in its own block after the Criteria table."""
    from urbansolarcarver import run_chain
    from urbansolarcarver.chain_config import load_chain
    scene = plot_scene(tmp_path)
    data = dict(max_volume_path=str(scene.volume), context_path=str(scene.context), out_dir=str(tmp_path / "run"),
                **SCENE_SETTINGS, criteria=[
                    {"name": "Sea view", "mode": "view", "test_surface_path": str(scene.facade),
                     "view_regions": [SOUTH, EAST], "threshold": "view_kept", "view_kept": 0.6},
                    {"name": "Daylight", "mode": "daylight", "test_surface_path": str(scene.facade), "carve_fraction": 0.3},
                ])
    path = tmp_path / "chain.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    result = run_chain(load_chain(str(path)), tmp_path / "run")
    view = json.loads((Path(result.criteria[0].thresholding.out_dir) / "diagnostics" / "diagnostic.json")
                      .read_text(encoding="utf-8"))["view"]
    pre_view = json.loads((Path(result.criteria[0].preprocessing.out_dir) / "diagnostics" / "diagnostic.json")
                          .read_text(encoding="utf-8"))["view"]
    report = (tmp_path / "run" / "run_report.md").read_text(encoding="utf-8")
    block = report.split("### View of criterion 1: Sea view")[1].split("## Preprocessing")[0]
    assert f"- **View regions:** South, East; {pre_view['cells']:,} cells" in block
    assert f"- **View kept:** {100 * view['view_kept']:.1f}%" in block
    assert f"- **Carve fraction found:** {view['carve_fraction_found']:.3g}" in block
    assert "- **Test points with no view left:**" in block
    assert "- **View kept toward South:**" in block and "- **View kept toward East:**" in block
    assert "View of criterion 2" not in report
    assert "do not hide" not in report
    # The Preprocessing section describes daylight's run, which has no view regions.
    assert "View regions" not in report.split("## Preprocessing")[1]


def _kept_north_half(folder):
    """A closed box over the plot's north half (y from 0 m, past the plot's north edge at 6 m, up to 20 m), as a PLY file in *folder*: the voxels
    in it are never carved, and they lie between the facade and the south."""
    box = trimesh.creation.box(bounds=[[-8.0, 0.0, -1.0], [8.0, 8.0, 20.0]])
    path = Path(folder) / "kept.ply"
    path.parent.mkdir(parents=True, exist_ok=True)
    box.export(path)
    return path


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:Keeping the view asked for removes")
@pytest.mark.filterwarnings("ignore:thresholding. the view kept is")
def test_a_kept_volume_that_blocks_the_view_makes_the_target_unreachable(tmp_path):
    """The kept north half is never carved, so even carve fraction 1 keeps less of the view than asked for."""
    _, view, issues = _view(tmp_path, view_kept=0.9, kept_volume_path=_kept_north_half(tmp_path))
    assert any(issue.code == "view_kept_not_reached" for issue in issues)
    assert view["carve_fraction_found"] == 1.0 and view["view_kept"] < 0.9


@pytest.mark.slow
def test_thresholding_in_the_view_mode_without_the_measure_file_raises(tmp_path):
    from urbansolarcarver import preprocessing, thresholding
    from urbansolarcarver.errors import StageChainError
    scene = plot_scene(tmp_path)
    config = scene.config(tmp_path / "run", "view", view_regions=[SOUTH])
    pre = preprocessing(config, tmp_path / "run" / "preprocessing")
    manifest = json.loads((pre.out_dir / "manifest.json").read_text(encoding="utf-8"))
    (pre.out_dir / manifest["view_measure_path"]).unlink()
    with pytest.raises(StageChainError, match="view measure file"):
        thresholding(pre, config, tmp_path / "run" / "thresholding")


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:Thresholding produced an all-True mask")
@pytest.mark.filterwarnings("ignore:Thresholding produced an all-False mask")
@pytest.mark.parametrize("values", [dict(threshold="headtail"), dict(threshold=0.01)])
def test_headtail_and_a_cutoff_also_write_the_view_block(tmp_path, values):
    _, view, _ = _view(tmp_path, **values)
    assert view["carve_fraction_found"] is None
    assert view["view_kept"] is not None and [region["name"] for region in view["regions"]] == ["South"]
    assert view["by_height"]


@pytest.mark.slow
def test_a_view_kept_run_traces_each_mask_once_and_never_the_empty_site(tmp_path, monkeypatch):
    """Preprocessing stores the empty site's open weights; thresholding traces the start once, reuses it for fraction 0
    (nothing carved there, so its mask is the occupancy) and reuses the search's trace of the final mask. Wraps
    ``ViewMeasure.open_weight`` to see every grid traced."""
    from urbansolarcarver import preprocessing, thresholding
    from urbansolarcarver.api_core.thresholding import _VIEW_KEPT_STEPS
    from urbansolarcarver.view_measure import ViewMeasure
    scene = plot_scene(tmp_path)
    config = scene.config(tmp_path / "run", "view", view_regions=[SOUTH], threshold="view_kept", view_kept=0.6)
    pre = preprocessing(config, tmp_path / "run" / "preprocessing")
    grids = []
    measure = ViewMeasure.open_weight

    def counted(self, occupancy, *args, **kwargs):
        grids.append(np.asarray(occupancy).astype(bool))
        return measure(self, occupancy, *args, **kwargs)

    monkeypatch.setattr(ViewMeasure, "open_weight", counted)
    result = thresholding(pre, config, tmp_path / "run" / "thresholding")
    summary = json.loads((result.out_dir / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8"))
    assert 0.0 < summary["view"]["carve_fraction_found"] < 1.0
    # No grid twice: not the start for fraction 0, not the final mask again, and an empty grid at most once (fraction 1
    # may carve every voxel here; the empty site's weights come from preprocessing).
    assert all(not np.array_equal(a, b) for i, a in enumerate(grids) for b in grids[i + 1:])
    assert np.array_equal(grids[0], np.load(pre.out_dir / "voxel_grid.npy") != 0)      # the start first
    assert any(np.array_equal(grid, np.load(result.mask_path)) for grid in grids)       # the final mask, by the search
    # The start, fraction 1 and at most the halvings: before the reuse there were also the empty site, fraction 0 and the
    # final mask again.
    assert 3 <= len(grids) <= 2 + _VIEW_KEPT_STEPS


@pytest.mark.slow
def test_a_view_kept_run_reports_one_rising_progress(tmp_path):
    """The progress events of the thresholding stage of a view_kept run never fall and end at 1.0."""
    from urbansolarcarver import run_pipeline
    from urbansolarcarver.run_context import RunContext
    events = []
    context = RunContext(on_progress=lambda stage, done, total: events.append((stage, done / total)))
    scene = plot_scene(tmp_path)
    config = scene.config(tmp_path / "run", "view", view_regions=[SOUTH], threshold="view_kept", view_kept=0.6)
    run_pipeline(config, tmp_path / "run", produce=("thresholding",), context=context)
    shares = [share for stage, share in events if stage == "thresholding"]
    assert len(shares) > 3 and shares[-1] == 1.0
    assert all(a <= b for a, b in zip(shares, shares[1:]))
    assert any(0.0 < share < 1.0 for share in shares)


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:Thresholding produced an all-True mask")
@pytest.mark.filterwarnings("ignore:The view asked for is already kept")
def test_a_view_the_volume_already_keeps_says_so_in_its_own_words(tmp_path):
    _, start, _ = _view(tmp_path / "a", threshold="carve_fraction", carve_fraction=0.0)
    _, view, issues = _view(tmp_path / "b", view_kept=max(start["view_kept_start"] / 2, 1e-3))
    message = next(issue.message for issue in issues if issue.code == "nothing_carved")
    assert message == (f"The view asked for is already kept without carving: "
                       f"{100 * view['view_kept']:.0f}% of the view is kept.")
    assert view["view_kept"] == view["view_kept_start"]


@pytest.mark.slow
def test_the_progress_does_not_fall_when_the_search_traces_more_than_its_steps(tmp_path, monkeypatch):
    """A search that traces 12 masks besides the start (more than the steps counted): the shares never fall and end at 1.0."""
    from urbansolarcarver import run_pipeline
    import importlib
    stage = importlib.import_module("urbansolarcarver.api_core.thresholding")
    from urbansolarcarver.run_context import RunContext

    def many_traces(target, open_empty_total, mask_at, cutoff_of, open_total_of):
        for index in range(1, 13):
            fraction = index / 13
            open_total_of(fraction, mask_at(cutoff_of(fraction)).final)
        return 0.5

    monkeypatch.setattr(stage, "_search_view_kept", many_traces)
    events = []
    context = RunContext(on_progress=lambda name, done, total: events.append((name, done / total)))
    scene = plot_scene(tmp_path)
    config = scene.config(tmp_path / "run", "view", view_regions=[SOUTH], threshold="view_kept", view_kept=0.6)
    run_pipeline(config, tmp_path / "run", produce=("thresholding",), context=context)
    shares = [share for name, share in events if name == "thresholding"]
    assert shares[-1] == 1.0 and all(a <= b for a, b in zip(shares, shares[1:])), [(i, a, b) for i, (a, b) in enumerate(zip(shares, shares[1:])) if a > b]


# ---- view_from_height: every test point from a height up keeps its whole view ----

HEIGHT_RULE = {"method": "view_from_height"}


def _height_runs(folder, heights, **values):
    """Preprocess the plot scene in mode view with the SOUTH region once, then threshold it under view_from_height at
    each of *heights*; return [(mask, the summary's "view" dict, issues) per height]."""
    from urbansolarcarver import preprocessing, thresholding
    folder = Path(folder)
    scene = plot_scene(folder)
    values.setdefault("view_regions", [SOUTH])
    pre = preprocessing(scene.config(folder / "run", "view", threshold=HEIGHT_RULE, **values),
                        folder / "run" / "preprocessing")
    runs = []
    for index, height in enumerate(heights):
        config = scene.config(folder / "run", "view", threshold={**HEIGHT_RULE, "value": height}, **values)
        result = thresholding(pre, config, folder / "run" / f"thresholding_{index}")
        summary = json.loads((result.out_dir / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8"))
        runs.append((np.load(result.mask_path), summary["view"], result.issues))
    return runs


@pytest.mark.slow
def test_counted_points_keep_their_whole_view(tmp_path):
    """From 6 m up (the facade's rows at 6 to 12 m, 13 points each) the counted points keep all of their view; the
    points below, whose sight lines cross the foot of the plot that stays, keep less."""
    kept, view, issues = _view(tmp_path, threshold={**HEIGHT_RULE, "value": 6.0})
    assert view["counted"]["view_kept"] == pytest.approx(1.0, abs=1e-6)
    assert view["counted"]["from_m"] == 6.0 and view["counted"]["points"] == 7 * 13
    assert 0 < kept < _occupied(tmp_path) and view["view_kept"] < 1.0
    assert view["carve_fraction_found"] is None
    assert not any(issue.code == "view_counted_points_lose_view" for issue in issues)


@pytest.mark.slow
def test_the_cut_matches_a_run_with_only_the_counted_points(tmp_path):
    """The height 5.5 m lies between the facade's rows at 5 and 6 m. A second run whose test surface is the facade from
    6 m up alone, carved at a score cutoff of 0 with no smoothing and no slope limit, carves every voxel those points'
    sight lines cross. The sub-rays are jittered by point number, which differs between the two runs, so the masks agree
    closely, not voxel for voxel."""
    from urbansolarcarver import run_pipeline
    [(mask_from_height, view, _)] = _height_runs(tmp_path / "height", [5.5])
    folder = tmp_path / "upper"
    scene = plot_scene(folder)
    upper = trimesh.Trimesh([[-6.0, 16.0, 6.0], [6.0, 16.0, 6.0], [6.0, 16.0, 12.0], [-6.0, 16.0, 12.0]],
                            [[0, 1, 2], [0, 2, 3]])        # the facade's upper half, facing south as the facade does
    upper.export(folder / "upper.ply")
    config = scene.config(folder / "run", "view", view_regions=[SOUTH], test_surface_path=folder / "upper.ply",
                          threshold=0.0, score_smoothing=0.0, max_slope_deg=90.0)
    result = run_pipeline(config, folder / "run", produce=("thresholding",))
    mask_of_upper_points_only = np.load(result.thresholding.mask_path)
    occupied = _occupied(tmp_path / "height")
    assert view["counted"]["points"] == 7 * 13           # the rows at 6 to 12 m, 13 points each
    assert 0 < mask_from_height.sum() < occupied
    assert (mask_from_height != mask_of_upper_points_only).sum() <= 0.01 * occupied


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:thresholding. views are to be kept from")
def test_raising_the_height_never_carves_more(tmp_path):
    runs = _height_runs(tmp_path, [0.0, 6.0, 12.0, 13.0])
    (mask_at_0, _, _), (mask_at_6, _, _), (mask_at_12, _, _), (mask_at_13, view_at_13, issues) = runs
    assert mask_at_0.sum() <= mask_at_6.sum() <= mask_at_12.sum()
    assert not (mask_at_0 & ~mask_at_6).any() and not (mask_at_6 & ~mask_at_12).any()
    assert mask_at_0.sum() < mask_at_12.sum()
    # A height above every point (the top row is 12 m above the lowest) counts no point, carves nothing and says so.
    assert mask_at_13.sum() == _occupied(tmp_path)
    assert "view_height_above_points" in [issue.code for issue in issues]
    assert view_at_13["counted"] == {"from_m": 13.0, "points": 0, "view_kept": None}


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:thresholding. the test points from")
def test_a_kept_volume_on_a_sight_line_is_kept_and_reported(tmp_path):
    from urbansolarcarver import run_pipeline
    scene = plot_scene(tmp_path)
    config = scene.config(tmp_path / "run", "view", view_regions=[SOUTH], threshold={**HEIGHT_RULE, "value": 6.0},
                          kept_volume_path=_kept_north_half(tmp_path))
    result = run_pipeline(config, tmp_path / "run", produce=("thresholding",))
    view = json.loads((result.thresholding.out_dir / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8"))["view"]
    assert view["counted"]["view_kept"] < 1.0
    assert "view_counted_points_lose_view" in [issue.code for issue in result.issues]
    voxels = scene.voxels(result.thresholding.out_dir)
    assert voxels.kept[voxels.northing > 0.0].all()      # the kept north half


@pytest.mark.slow
@pytest.mark.parametrize("how", ["file removed", "not named"])
def test_a_folder_without_the_height_field_asks_for_preprocessing_again(tmp_path, how):
    from urbansolarcarver import preprocessing, thresholding
    from urbansolarcarver.errors import StageChainError
    scene = plot_scene(tmp_path)
    config = scene.config(tmp_path / "run", "view", view_regions=[SOUTH])
    pre = preprocessing(config, tmp_path / "run" / "preprocessing")
    manifest_path = pre.out_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if how == "file removed":
        (pre.out_dir / manifest["view_heights_path"]).unlink()
    else:
        manifest_path.write_text(json.dumps({**manifest, "view_heights_path": None}), encoding="utf-8")
    with pytest.raises(StageChainError, match="Re-run preprocessing"):
        thresholding(pre.out_dir, config, tmp_path / "run" / "thresholding")


@pytest.mark.slow
def test_in_a_chain_voxels_the_previous_criterion_carved_are_not_obstacles(tmp_path):
    """Daylight at carve fraction 0.4, then view from 6 m by the default method: the voxels daylight carved block no
    sight line, and the counted points keep their whole view."""
    from urbansolarcarver import run_chain
    from urbansolarcarver.chain_config import load_chain
    scene = plot_scene(tmp_path)
    data = dict(max_volume_path=str(scene.volume), context_path=str(scene.context), out_dir=str(tmp_path / "run"),
                **SCENE_SETTINGS, criteria=[
                    {"mode": "daylight", "test_surface_path": str(scene.facade), "carve_fraction": 0.4},
                    {"mode": "view", "test_surface_path": str(scene.facade), "view_regions": [SOUTH],
                     "view_from_height_m": 6.0},
                ])
    path = tmp_path / "chain.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    result = run_chain(load_chain(str(path)), tmp_path / "run", produce=("thresholding",))
    last = Path(result.criteria[-1].thresholding.out_dir)
    summary = json.loads((last / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8"))
    assert summary["threshold_method"] == "view_from_height"
    assert summary["view"]["counted"]["view_kept"] == pytest.approx(1.0, abs=1e-6)
    assert summary["view"]["view_kept_start"] > 0.0 and 0 < summary["voxels_kept"] < summary["voxels_at_start"]


def test_the_view_summary_counts_the_points_from_a_height():
    from urbansolarcarver.view_measure import view_summary
    empty = np.array([[1.0, 1.0, 0.0, 2.0]])
    now = np.array([[0.0, 1.0, 0.0, 1.0]])
    z = np.array([10.0, 13.0, 16.0, 16.0])           # heights 0, 3, 6 and 6 m; the third point has no view
    counted = view_summary(empty, empty, now, z, ["Sea"], counted_from_m=3.0)["counted"]
    assert counted == {"from_m": 3.0, "points": 2, "view_kept": pytest.approx(2.0 / 3.0)}
    assert view_summary(empty, empty, now, z, ["Sea"])["counted"] is None
    assert view_summary(empty, empty, now, z, ["Sea"], counted_from_m=7.0)["counted"] == {
        "from_m": 7.0, "points": 0, "view_kept": None}


def test_the_run_report_lists_the_counted_points(tmp_path):
    from urbansolarcarver.api_core._reporting import generate_run_report
    figures = dict(view_kept=0.8, view_kept_start=0.3, points_with_view=169, points_without_view_left=4)
    view = dict(figures, carve_fraction_found=None, regions=[dict(figures, name="South")], by_height=[],
                counted=dict(from_m=6.0, points=91, view_kept=1.0))
    thr_dir = tmp_path / "thresholding"
    (thr_dir / "diagnostics").mkdir(parents=True)
    (thr_dir / "diagnostics" / "diagnostic.json").write_text(
        json.dumps({"threshold_method": "view_from_height", "threshold_value": 6.0, "view": view}), encoding="utf-8")
    report = generate_run_report(tmp_path, tmp_path / "preprocessing", thr_dir).read_text(encoding="utf-8")
    assert ("- **Test points counted, from 6 m up:** 91 that have a view on an empty site; "
            "they keep 100.0% of it") in report
    assert "Carve fraction found" not in report
