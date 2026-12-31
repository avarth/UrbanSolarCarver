"""The thresholds of the view mode on the plot scene (tests/_plot_scene.py): view_kept reads from one trace the least
carving whose view kept reaches the share asked for, view_from_height keeps every view from a height up, both report
their curve, and every method reports the view kept."""
import json
import shutil
from pathlib import Path

import numpy as np
import pytest
import trimesh
import yaml

from _plot_scene import (
    DAYLIGHT_CUTOFF_CARVING_LESS, PLOT_CUTOFFS, SCENE_SETTINGS, VIEW_CUTOFF, grid_before_2026_12_28, plot_scene,
)
from test_view_mode import EAST, NORTH, SOUTH
from urbansolarcarver.errors import ConfigError
from urbansolarcarver.settings.load_config import build_config
from urbansolarcarver.settings.pydantic_schemas import ThresholdSpec, resolve_threshold

DAYLIGHT = dict(max_volume_path="volume.ply", test_surface_path="facade.ply", context_path="context.ply",
                out_dir="run", mode="daylight", **SCENE_SETTINGS)


# ---- the analysis most tests here threshold: the plot scene, mode view, the SOUTH region ----

@pytest.fixture(scope="module")
def south_preprocessed(tmp_path_factory):
    """The plot scene preprocessed once in mode view with the SOUTH region: (scene, folder, preprocessing result). Tests read
    its folder and never change it; a test that has to change a file in it takes copy_of_south_preprocessed."""
    from urbansolarcarver import preprocessing
    folder = tmp_path_factory.mktemp("south")
    scene = plot_scene(folder)
    pre = preprocessing(scene.config(folder / "run", "view", view_regions=[SOUTH]), folder / "run" / "preprocessing")
    return scene, folder, pre


@pytest.fixture(scope="module")
def south_preprocessed_on_the_earlier_grid(tmp_path_factory):
    """As south_preprocessed, on the grid the bisection's results were recorded on."""
    from urbansolarcarver import preprocessing
    folder = tmp_path_factory.mktemp("south_earlier_grid")
    scene = plot_scene(folder)
    with grid_before_2026_12_28():
        pre = preprocessing(scene.config(folder / "run", "view", view_regions=[SOUTH]), folder / "run" / "preprocessing")
    return scene, folder, pre


@pytest.fixture
def thresholding_summary(south_preprocessed, tmp_path):
    """A function that thresholds the preprocessed plot scene with the settings given and returns its diagnostics,
    with the run's issues under "issues" and its mask under "mask"."""
    from urbansolarcarver import thresholding
    scene, folder, pre = south_preprocessed

    def run(**values):
        result = thresholding(pre, scene.config(folder / "run", "view", view_regions=[SOUTH], **values),
                              tmp_path / f"thresholding_{len(list(tmp_path.iterdir()))}")
        summary = json.loads((result.out_dir / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8"))
        return dict(summary, issues=[issue.code for issue in result.issues], mask=np.load(result.mask_path),
                    messages={issue.code: issue.message for issue in result.issues})
    return run


@pytest.fixture
def copy_of_south_preprocessed(south_preprocessed, tmp_path):
    """The preprocessing folder of south_preprocessed copied for one test, which may remove or rewrite its files:
    (scene, the config's run folder, the copy)."""
    scene, folder, pre = south_preprocessed
    copy = tmp_path / "preprocessing"
    shutil.copytree(pre.out_dir, copy)
    return scene, folder / "run", copy


def _view(folder, **values):
    """For a test whose analysis is not the shared one (other regions, another test surface): run the plot scene in mode view
    with the SOUTH region and, unless *values* name another, the threshold method view_kept; return (kept voxel count, the
    summary's "view" dict, issues)."""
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
    from urbansolarcarver.settings.chain_config import load_chain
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
def test_after_a_criterion_that_carved_part_of_the_volume_the_view_starts_higher_and_is_reached(tmp_path, thresholding_summary):
    """A chain on the plot scene: daylight at a light cutoff, then view at view_kept 0.6. The daylight carving opens
    part of the view, so the view criterion starts from more of it than alone, and its search still reaches 0.6."""
    from urbansolarcarver import run_chain
    from urbansolarcarver.settings.chain_config import load_chain
    alone = thresholding_summary(threshold={"method": "view_kept", "value": 0.6})["view"]
    folder = tmp_path / "chain"
    scene = plot_scene(folder)
    data = dict(max_volume_path=str(scene.volume), context_path=str(scene.context), out_dir=str(folder / "run"),
                **SCENE_SETTINGS, criteria=[
                    {"mode": "daylight", "test_surface_path": str(scene.facade),
                     "threshold": DAYLIGHT_CUTOFF_CARVING_LESS},
                    {"mode": "view", "test_surface_path": str(scene.facade), "view_regions": [SOUTH],
                     "threshold": "view_kept", "view_kept": 0.6},
                ])
    path = folder / "chain.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    result = run_chain(load_chain(str(path)), folder / "run", produce=("thresholding",))
    last = Path(result.criteria[-1].thresholding.out_dir)
    view = json.loads((last / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8"))["view"]
    assert view["view_kept_start"] > alone["view_kept_start"]
    assert view["view_kept"] >= 0.6 - 1e-9 and view["curve"] is not None


@pytest.mark.slow
def test_the_view_asked_for_is_reached_with_the_least_carving(thresholding_summary):
    half = thresholding_summary(threshold={"method": "view_kept", "value": 0.5})
    most = thresholding_summary(threshold={"method": "view_kept", "value": 0.9})
    assert half["view"]["view_kept"] >= 0.5 and most["view"]["view_kept"] >= 0.9
    assert most["voxels_kept"] < half["voxels_kept"]


@pytest.mark.slow
def test_the_whole_view_takes_every_blocking_voxel(thresholding_summary):
    view = thresholding_summary(threshold={"method": "view_kept", "value": 1.0})["view"]
    assert view["view_kept"] == pytest.approx(1.0, abs=1e-6) and view["points_without_view_left"] == 0


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:thresholding. no test point sees")
def test_regions_no_point_faces_carve_nothing_and_say_so(tmp_path):
    kept, view, issues = _view(tmp_path, view_regions=[NORTH])
    assert view["view_kept"] is None
    assert [issue.code for issue in issues if issue.stage == "thresholding"] == ["view_no_open_rays"]
    assert kept == _occupied(tmp_path)


def test_view_kept_is_refused_outside_the_view_mode():
    with pytest.raises(ConfigError, match="view_kept.*daylight|daylight.*view_kept"):
        build_config({**DAYLIGHT, "threshold": "view_kept"})


def test_view_kept_without_a_value_takes_the_view_kept_setting():
    assert resolve_threshold("view", ThresholdSpec(method="view_kept")) == ThresholdSpec(method="view_kept", value=0.75)
    assert resolve_threshold("view", ThresholdSpec(method="view_kept"), view_kept=0.4).value == 0.4
    assert resolve_threshold("view", ThresholdSpec(method="view_kept", value=0.6), view_kept=0.4).value == 0.6
    assert resolve_threshold("daylight", None).method == "performance_kept"
    with pytest.raises(ValueError):
        ThresholdSpec(method="view_kept", value=0.0)


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:Thresholding produced an all-False mask")
@pytest.mark.filterwarnings("ignore:thresholding. the previous criterion kept no voxel")
def test_view_kept_after_a_criterion_that_left_nothing_says_only_that(tmp_path):
    """A chain: tilted_plane at 1 degree removes everything, then view."""
    issues = _chain_issues(tmp_path)
    assert any(issue.code == "nothing_left_to_carve" for issue in issues)
    assert not any(issue.code == "view_kept_not_reached" for issue in issues)


def test_the_run_report_lists_the_view_kept(tmp_path):
    from urbansolarcarver.api_core._reporting import generate_run_report
    figures = dict(view_kept=0.8, view_kept_start=0.3, points_with_view=169, points_without_view_left=4)
    view = dict(figures, regions=[dict(figures, name="South")],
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
    assert "Carve fraction found" not in report
    assert "View required" not in report                 # no curve, so no share required to report


def test_the_run_report_gives_the_share_required_and_reached_under_the_share_rule(tmp_path):
    from urbansolarcarver.api_core._reporting import generate_run_report
    figures = dict(view_kept=0.754, view_kept_start=0.3, points_with_view=169, points_without_view_left=4)
    view = dict(figures, regions=[dict(figures, name="South")], by_height=[], counted=None,
                curve=dict(against="view_kept", points=[], chosen=0.75, before_slope_limit=True))
    thr_dir = tmp_path / "thresholding"
    (thr_dir / "diagnostics").mkdir(parents=True)
    (thr_dir / "diagnostics" / "diagnostic.json").write_text(
        json.dumps({"threshold_method": "view_kept", "threshold_value": 0.1, "view": view}), encoding="utf-8")
    report = generate_run_report(tmp_path, tmp_path / "preprocessing", thr_dir).read_text(encoding="utf-8")
    assert "- **View required:** 75%, reached 75.4%" in report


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
    from urbansolarcarver.settings.chain_config import load_chain
    scene = plot_scene(tmp_path)
    data = dict(max_volume_path=str(scene.volume), context_path=str(scene.context), out_dir=str(tmp_path / "run"),
                **SCENE_SETTINGS, criteria=[
                    {"name": "Sea view", "mode": "view", "test_surface_path": str(scene.facade),
                     "view_regions": [SOUTH, EAST], "threshold": "view_kept", "view_kept": 0.6},
                    {"name": "Daylight", "mode": "daylight", "test_surface_path": str(scene.facade),
                     "threshold": PLOT_CUTOFFS["daylight"] / 2},        # what the view criterion left scores lower
                ])
    path = tmp_path / "chain.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    result = run_chain(load_chain(str(path)), tmp_path / "run")
    view = json.loads((Path(result.criteria[0].thresholding.out_dir) / "diagnostics" / "diagnostic.json")
                      .read_text(encoding="utf-8"))["view"]
    pre_view = json.loads((Path(result.criteria[0].preprocessing.out_dir) / "diagnostics" / "diagnostic.json")
                          .read_text(encoding="utf-8"))["view"]
    report = (tmp_path / "run" / "run_report.md").read_text(encoding="utf-8")
    block = report.split("### View of criterion 1: Sea view")[1].split("## Analysis")[0]
    assert f"- **View regions:** South, East; {pre_view['cells']:,} cells" in block
    assert f"- **View kept:** {100 * view['view_kept']:.1f}%" in block
    assert "Carve fraction found" not in block
    assert "- **Test points with no view left:**" in block
    assert "- **View kept toward South:**" in block and "- **View kept toward East:**" in block
    assert "View of criterion 2" not in report
    assert "do not hide" not in report
    # The Preprocessing section describes daylight's run, which has no view regions.
    assert "View regions" not in report.split("## Analysis")[1]


@pytest.mark.slow
def test_the_run_report_gives_the_regions_of_a_last_view_criterion_once(tmp_path):
    """A chain of two on the plot scene, daylight first and view last: the Preprocessing section describes the view
    criterion's run, whose regions are already in its own block, so the report says them once."""
    from urbansolarcarver import run_chain
    from urbansolarcarver.settings.chain_config import load_chain
    scene = plot_scene(tmp_path)
    data = dict(max_volume_path=str(scene.volume), context_path=str(scene.context), out_dir=str(tmp_path / "run"),
                **SCENE_SETTINGS, criteria=[
                    {"name": "Daylight", "mode": "daylight", "test_surface_path": str(scene.facade),
                     "threshold": DAYLIGHT_CUTOFF_CARVING_LESS},
                    {"name": "Sea view", "mode": "view", "test_surface_path": str(scene.facade),
                     "view_regions": [SOUTH, EAST], "threshold": "view_kept", "view_kept": 0.6},
                ])
    path = tmp_path / "chain.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    run_chain(load_chain(str(path)), tmp_path / "run")
    report = (tmp_path / "run" / "run_report.md").read_text(encoding="utf-8")
    assert report.count("- **View regions:**") == 1
    assert "- **View regions:** South, East" in report.split("### View of criterion 2: Sea view")[1].split("## Analysis")[0]


def _kept_north_half(folder):
    """A closed box over the plot's north half (y from 0 m, past the plot's north edge at 6 m, up to 20 m), as a PLY file in *folder*: the voxels
    in it are never carved, and they lie between the facade and the south."""
    box = trimesh.creation.box(bounds=[[-8.0, 0.0, -1.0], [8.0, 8.0, 20.0]])
    path = Path(folder) / "kept.ply"
    path.parent.mkdir(parents=True, exist_ok=True)
    box.export(path)
    return path


@pytest.mark.slow
def test_thresholding_in_the_view_mode_without_the_measure_file_raises(copy_of_south_preprocessed, tmp_path):
    from urbansolarcarver import thresholding
    from urbansolarcarver.errors import StageChainError
    scene, run_folder, preprocessing_folder = copy_of_south_preprocessed
    manifest = json.loads((preprocessing_folder / "manifest.json").read_text(encoding="utf-8"))
    (preprocessing_folder / manifest["view_measure_path"]).unlink()
    with pytest.raises(StageChainError, match="view measure file"):
        thresholding(preprocessing_folder, scene.config(run_folder, "view", view_regions=[SOUTH]), tmp_path / "thresholding")


@pytest.mark.slow
@pytest.mark.parametrize("threshold", [{"method": "view_kept", "value": 0.6}, {"method": "view_from_height", "value": 6.0}])
def test_a_run_of_either_rule_reports_one_rising_progress(south_preprocessed, tmp_path, threshold):
    """The progress events of the thresholding stage never fall and end at 1.0; the curve trace ends at half."""
    from urbansolarcarver import thresholding
    from urbansolarcarver.run_context import RunContext, run_context
    scene, folder, pre = south_preprocessed
    events = []
    context = RunContext(on_progress=lambda stage, done, total: events.append((stage, done / total)))
    with run_context(context):
        thresholding(pre, scene.config(folder / "run", "view", view_regions=[SOUTH], threshold=threshold), tmp_path / "thresholding")
    shares = [share for stage, share in events if stage == "thresholding"]
    assert len(shares) > 3 and shares[-1] == 1.0
    assert all(a <= b for a, b in zip(shares, shares[1:]))
    assert 0.5 in shares and any(0.0 < share < 0.5 for share in shares) and any(0.5 < share < 1.0 for share in shares)


# ---- the open view per direction cell, beside the mask ----

CELL_FILE_KEYS = {"az_low_deg", "az_high_deg", "altitude_low_deg", "altitude_high_deg", "region_of_cell", "open_empty",
                  "open_now", "north_deg", "kind"}


def _threshold_south(south_preprocessed, out_dir, volume=None, threshold=None):
    """Threshold the preprocessed plot scene (or the preprocessing folder *volume*) at view_kept 0.75 into *out_dir*;
    return (manifest, diagnostics)."""
    from urbansolarcarver import thresholding
    scene, folder, pre = south_preprocessed
    config = scene.config(folder / "run", "view", view_regions=[SOUTH],
                          threshold=threshold or {"method": "view_kept", "value": 0.75})
    result = thresholding(pre if volume is None else volume, config, out_dir)
    manifest = json.loads((result.out_dir / "manifest.json").read_text(encoding="utf-8"))
    summary = json.loads((result.out_dir / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8"))
    return manifest, summary


@pytest.fixture(scope="module")
def view_run(south_preprocessed, tmp_path_factory):
    """The preprocessed plot scene thresholded at view_kept 0.75: its folder, manifest, diagnostics and measure."""
    from types import SimpleNamespace
    from urbansolarcarver.envelope.view_measure import ViewMeasure
    folder = tmp_path_factory.mktemp("cells_run") / "thresholding"
    manifest, summary = _threshold_south(south_preprocessed, folder)
    pre = south_preprocessed[2]
    pre_manifest = json.loads((pre.out_dir / "manifest.json").read_text(encoding="utf-8"))
    return SimpleNamespace(thresholding_folder=folder, manifest=manifest, summary=summary,
                           measure=ViewMeasure.load(pre.out_dir / pre_manifest["view_measure_path"]))


@pytest.fixture
def recorded_figures(south_preprocessed, monkeypatch, tmp_path):
    """The view block of the same run with the final measure taken by open_weight, as it was before the cell sums."""
    from urbansolarcarver.envelope.view_measure import ViewMeasure

    def by_open_weight(self, occupancy, skin_occupancy=None, device=None, progress=None):
        return (self.open_weight(occupancy, skin_occupancy, device, progress),
                np.zeros(len(self.cells.weights), dtype=np.float64))
    monkeypatch.setattr(ViewMeasure, "open_by_cell", by_open_weight)
    return _threshold_south(south_preprocessed, tmp_path / "thresholding")[1]["view"]


@pytest.fixture
def view_run_with_old_measure(south_preprocessed, copy_of_south_preprocessed, tmp_path):
    """The preprocessing folder copied, its measure saved without the cell sums and north (as written before them),
    and thresholded: (manifest, diagnostics, thresholding folder)."""
    from urbansolarcarver.envelope.view_measure import ViewMeasure
    copy = copy_of_south_preprocessed[2]
    measure_path = copy / json.loads((copy / "manifest.json").read_text(encoding="utf-8"))["view_measure_path"]
    measure = ViewMeasure.load(measure_path)
    measure.open_empty_of_cell, measure.north_deg = None, None
    measure.save(measure_path)
    with np.load(measure_path) as data:
        assert "open_empty_of_cell" not in data.files and "north_deg" not in data.files
    folder = tmp_path / "thresholding"
    manifest, summary = _threshold_south(south_preprocessed, folder, volume=copy)
    return manifest, summary, folder


def _assert_same_figures(now, before, where="view"):
    """Equal integers, strings and None; floats within 1e-9 relative, recursively."""
    if isinstance(before, dict):
        assert set(now) == set(before), where
        for key in before:
            _assert_same_figures(now[key], before[key], f"{where}.{key}")
    elif isinstance(before, list):
        assert len(now) == len(before), where
        for index, (a, b) in enumerate(zip(now, before)):
            _assert_same_figures(a, b, f"{where}[{index}]")
    elif isinstance(before, float):
        assert now == pytest.approx(before, rel=1e-9, abs=1e-12), where
    else:
        assert now == before, where


@pytest.mark.slow
def test_thresholding_writes_the_cell_file(view_run):
    data = np.load(view_run.thresholding_folder / "view_cells_open.npz")
    assert set(data.files) == CELL_FILE_KEYS and str(data["kind"]) == "cells"
    assert view_run.manifest["view_cells_open_path"] == "view_cells_open.npz"
    assert np.all(data["open_now"] <= data["open_empty"] * (1 + 1e-9))
    assert data["open_now"].sum() < data["open_empty"].sum()
    cells = view_run.measure.cells
    assert np.array_equal(data["open_empty"], view_run.measure.open_empty_of_cell)
    assert np.array_equal(data["region_of_cell"], cells.region_of_cell) and float(data["north_deg"]) == 0.0
    assert np.allclose(data["az_low_deg"], np.degrees(cells.cells[:, 2]))
    assert np.allclose(data["az_high_deg"], np.degrees(cells.cells[:, 3]))
    assert np.allclose(data["altitude_low_deg"], np.degrees(np.arcsin(cells.cells[:, 0])))
    assert np.allclose(data["altitude_high_deg"], np.degrees(np.arcsin(cells.cells[:, 1])))
    # The South region: bearings 150 to 210 degrees, altitudes 0 to 20 degrees.
    assert data["az_low_deg"].min() >= 150.0 - 1e-9 and data["az_high_deg"].max() <= 210.0 + 1e-9
    assert data["altitude_low_deg"].min() >= -1e-9 and data["altitude_high_deg"].max() <= 20.0 + 1e-9
    # The cells hold the final measure: their sum is the view kept the summary reports.
    view = view_run.summary["view"]
    assert data["open_now"].sum() / data["open_empty"].sum() == pytest.approx(view["view_kept"], rel=1e-9)


@pytest.mark.slow
def test_the_reported_view_figures_are_unchanged(view_run, recorded_figures):
    _assert_same_figures(view_run.summary["view"], recorded_figures)
    measure = view_run.measure
    empty = measure.open_weight(np.zeros((measure.resolution,) * 3, dtype=np.uint8), device="cpu")
    assert np.allclose(measure.open_empty, empty, rtol=1e-9, atol=1e-12)


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:Thresholding produced an all-True mask")
@pytest.mark.filterwarnings("ignore:The view asked for is already kept")
def test_a_run_that_carves_nothing_still_writes_the_cells_of_the_final_mask(south_preprocessed, tmp_path):
    manifest, summary = _threshold_south(south_preprocessed, tmp_path / "thresholding",
                                         threshold={"method": "view_kept", "value": 0.01})
    assert summary["voxels_kept"] == summary["voxels_occupied"]
    data = np.load(tmp_path / "thresholding" / manifest["view_cells_open_path"])
    view = summary["view"]
    assert view["view_kept"] == view["view_kept_start"]
    assert data["open_now"].sum() / data["open_empty"].sum() == pytest.approx(view["view_kept_start"], rel=1e-9)


@pytest.mark.slow
def test_no_cell_file_from_an_older_measure(view_run_with_old_measure, view_run):
    manifest, summary, folder = view_run_with_old_measure
    assert manifest["view_cells_open_path"] is None and not (folder / "view_cells_open.npz").exists()
    assert summary["voxels_kept"] == view_run.summary["voxels_kept"]
    _assert_same_figures(summary["view"], view_run.summary["view"])


# ---- the curve: one trace gives the view kept at every cutoff ----

@pytest.mark.slow
@pytest.mark.parametrize("asked", [0.5, 0.75, 0.9])
def test_with_a_slope_limit_the_share_asked_is_reached(asked, thresholding_summary):
    view = thresholding_summary(threshold={"method": "view_kept", "value": asked}, max_slope_deg=75.0)["view"]
    assert view["view_kept"] >= asked - 1e-9


@pytest.mark.slow
@pytest.mark.parametrize("asked", [0.5, 0.75, 0.9])
def test_by_default_the_share_asked_is_reached_within_the_resolution_of_the_curve(asked, thresholding_summary):
    """No slope limit unless one is set: nothing carves after the cut, so the view reached is the one the curve gives."""
    summary = thresholding_summary(threshold={"method": "view_kept", "value": asked})
    assert summary["view"]["curve"]["before_slope_limit"] is False
    assert asked - 1e-9 <= summary["view"]["view_kept"] < asked + 0.02


@pytest.mark.slow
# Recorded from the bisection before it was deleted (commit 2b63506), with the slope limit off (max_slope_deg 90):
# the view it reached (to 4 decimals) and the voxels it kept, of 3211.
@pytest.mark.parametrize("asked, view_kept_by_search, voxels_kept_by_search",
                         [(0.5, 0.5396, 984), (0.75, 0.7612, 862), (0.9, 0.9098, 509)])
def test_without_a_slope_limit_the_curve_carves_no_more_than_the_search(asked, view_kept_by_search, voxels_kept_by_search,
                                                                        south_preprocessed_on_the_earlier_grid, tmp_path):
    from urbansolarcarver import thresholding
    scene, folder, pre = south_preprocessed_on_the_earlier_grid
    config = scene.config(folder / "run", "view", view_regions=[SOUTH], threshold={"method": "view_kept", "value": asked},
                          max_slope_deg=90.0)
    result = thresholding(pre, config, tmp_path / "thresholding")
    summary = json.loads((result.out_dir / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8"))
    assert asked - 1e-9 <= summary["view"]["view_kept"] <= view_kept_by_search + 1e-9
    assert summary["voxels_kept"] >= voxels_kept_by_search


@pytest.mark.slow
def test_with_a_slope_limit_the_view_reached_can_be_above_the_share_asked(thresholding_summary):
    """The slope limit, when on, only removes more, so the view kept is then at or
    above the value; the figure reported is the one measured on the final mask. The curve does not include the slope
    limit, so on the plot scene at 0.5 the slope limit carves more (938 voxels kept, where the bisection, which
    measured after the slope limit, kept 1048) and the view reached is well above 0.5."""
    view = thresholding_summary(threshold={"method": "view_kept", "value": 0.5}, max_slope_deg=75.0)["view"]
    assert view["view_kept"] > 0.5 + 0.01
    assert view["curve"]["before_slope_limit"] is True


def _call_counter(monkeypatch, name):
    """Count the calls of ``ViewMeasure.<name>``; return the list of their results."""
    from urbansolarcarver.envelope.view_measure import ViewMeasure
    results = []
    method = getattr(ViewMeasure, name)

    def counted(self, *args, **kwargs):
        results.append(method(self, *args, **kwargs))
        return results[-1]
    monkeypatch.setattr(ViewMeasure, name, counted)
    return results


@pytest.mark.slow
def test_the_share_rule_traces_twice(monkeypatch, thresholding_summary):
    """The curve, and the final mask; the empty site's weights come from preprocessing."""
    curves, measures = _call_counter(monkeypatch, "open_curve"), _call_counter(monkeypatch, "open_by_cell")
    by_open_weight = _call_counter(monkeypatch, "open_weight")
    summary = thresholding_summary(threshold={"method": "view_kept", "value": 0.75})
    assert 0 < summary["voxels_kept"] < summary["voxels_occupied"]
    assert (len(curves), len(measures), len(by_open_weight)) == (1, 1, 0)


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:The view asked for is already kept")
def test_a_share_already_kept_carves_nothing_and_says_so_in_its_own_words(monkeypatch, thresholding_summary):
    start = thresholding_summary(threshold={"method": "view_kept", "value": 0.5})["view"]["view_kept_start"]
    curves, measures = _call_counter(monkeypatch, "open_curve"), _call_counter(monkeypatch, "open_by_cell")
    summary = thresholding_summary(threshold={"method": "view_kept", "value": start / 2})
    assert summary["mask"].sum() == summary["voxels_occupied"]
    assert summary["view"]["view_kept"] == summary["view"]["view_kept_start"]
    assert summary["messages"]["nothing_carved"] == (f"The view asked for is already kept without carving: "
                                                     f"{100 * summary['view']['view_kept']:.0f}% of the view is kept.")
    # The curve once; the final mask, the whole occupied volume, once more only for the open weight of each view cell.
    assert (len(curves), len(measures)) == (1, 1)


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:Keeping the view asked for removes")
@pytest.mark.filterwarnings("ignore:thresholding. the view kept is")
def test_a_share_out_of_reach_says_so(tmp_path, thresholding_summary):
    """The kept north half is never carved, so no cutoff keeps the view asked for: the result carves the least that
    keeps the most view it can."""
    summary = thresholding_summary(threshold={"method": "view_kept", "value": 0.9},
                                   kept_volume_path=_kept_north_half(tmp_path / "kept"))
    assert "view_kept_not_reached" in summary["issues"] and summary["view"]["view_kept"] < 0.9
    # Carving opens no more view here, so no voxel is carved
    assert summary["kept_volume"]["decided_voxels_kept"] == summary["kept_volume"]["decided_voxels"]


@pytest.mark.slow
def test_the_height_rule_reports_a_curve_against_height(thresholding_summary):
    view = thresholding_summary(threshold={"method": "view_from_height", "value": 6.0})["view"]
    curve = view["curve"]
    assert curve["against"] == "height_m" and curve["chosen"] == 6.0 and len(curve["points"]) <= 64
    assert curve["points"][0]["value"] == 0.0 and curve["points"][-1]["value"] == pytest.approx(12.0)
    assert 6.0 in [point["value"] for point in curve["points"]]
    assert all(a["volume_kept"] <= b["volume_kept"] + 1e-12 for a, b in zip(curve["points"], curve["points"][1:]))
    assert all(a["view_kept"] >= b["view_kept"] - 1e-12 for a, b in zip(curve["points"], curve["points"][1:]))
    assert curve["before_slope_limit"] is False


@pytest.mark.slow
def test_the_share_rule_reports_a_curve_against_the_view_kept(thresholding_summary):
    view = thresholding_summary(threshold={"method": "view_kept", "value": 0.75})["view"]
    curve = view["curve"]
    assert curve["against"] == "view_kept" and curve["chosen"] == 0.75 and 2 <= len(curve["points"]) <= 64
    values = [point["value"] for point in curve["points"]]
    assert values == sorted(values) and all(point["value"] == point["view_kept"] for point in curve["points"])
    # The cutoff taken is among the points: the least carving that reaches the share.
    reaching = [point for point in curve["points"] if point["view_kept"] >= 0.75 - 1e-9]
    assert reaching and curve["before_slope_limit"] is False


@pytest.mark.slow
@pytest.mark.parametrize("threshold", [{"method": "view_from_height", "value": 6.0},
                                       {"method": "view_kept", "value": 0.75}])
def test_the_curve_point_at_the_chosen_value_matches_the_result_without_a_slope_limit(threshold, thresholding_summary):
    summary = thresholding_summary(threshold=threshold, max_slope_deg=90.0)      # 90 degrees: no slope limit
    view, curve = summary["view"], summary["view"]["curve"]
    assert curve["before_slope_limit"] is False
    if threshold["method"] == "view_from_height":
        nearest_point = next(point for point in curve["points"] if point["value"] == 6.0)
    else:
        nearest_point = max((point for point in curve["points"] if point["view_kept"] >= 0.75 - 1e-9),
                            key=lambda point: point["volume_kept"])
    assert nearest_point["view_kept"] == pytest.approx(view["view_kept"], abs=1e-6)
    assert nearest_point["volume_kept"] == pytest.approx(summary["voxels_kept"] / summary["voxels_occupied"], abs=1e-9)


@pytest.mark.slow
def test_a_cutoff_still_reports_the_view_with_its_regions_and_heights_and_no_curve(monkeypatch, thresholding_summary):
    """The view rules are not the only ones that report the view: a score cutoff writes the same block, without a curve."""
    curves, measures = _call_counter(monkeypatch, "open_curve"), _call_counter(monkeypatch, "open_weight")
    by_cell = _call_counter(monkeypatch, "open_by_cell")
    view = thresholding_summary(threshold=VIEW_CUTOFF)["view"]
    assert 0.0 < view["view_kept"] <= 1.0 and view["view_kept"] > view["view_kept_start"]
    assert [region["name"] for region in view["regions"]] == ["South"] and view["by_height"]
    assert view["curve"] is None
    # The start through open_weight, the final mask through open_by_cell.
    assert (len(curves), len(measures), len(by_cell)) == (0, 1, 1)


@pytest.mark.slow
def test_a_chain_step_skips_the_voxels_carved_before(tmp_path, monkeypatch):
    """Daylight at a light cutoff, then view at view_kept 0.6: the weight of the sub-rays that cross no voxel in the
    curve trace is the open weight through the voxels daylight left."""
    from urbansolarcarver import run_chain
    from urbansolarcarver.settings.chain_config import load_chain
    from urbansolarcarver.envelope.view_measure import ViewMeasure
    curves = _call_counter(monkeypatch, "open_curve")
    scene = plot_scene(tmp_path)
    data = dict(max_volume_path=str(scene.volume), context_path=str(scene.context), out_dir=str(tmp_path / "run"),
                **SCENE_SETTINGS, criteria=[
                    {"mode": "daylight", "test_surface_path": str(scene.facade),
                     "threshold": DAYLIGHT_CUTOFF_CARVING_LESS},
                    {"mode": "view", "test_surface_path": str(scene.facade), "view_regions": [SOUTH],
                     "threshold": "view_kept", "view_kept": 0.6},
                ])
    path = tmp_path / "chain.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    result = run_chain(load_chain(str(path)), tmp_path / "run", produce=("thresholding",))
    first, last = result.criteria[0], result.criteria[-1]
    left = np.load(first.thresholding.mask_path) & (np.load(Path(last.preprocessing.out_dir) / "voxel_grid.npy") != 0)
    assert 0 < left.sum() < np.count_nonzero(np.load(Path(last.preprocessing.out_dir) / "voxel_grid.npy"))
    manifest = json.loads((Path(last.preprocessing.out_dir) / "manifest.json").read_text(encoding="utf-8"))
    measure = ViewMeasure.load(Path(last.preprocessing.out_dir) / manifest["view_measure_path"])
    [(histogram, open_start)] = curves
    assert histogram[-1] == pytest.approx(float(measure.open_weight(left, device="cpu").sum()), rel=1e-9)
    assert float(open_start.sum()) == pytest.approx(histogram[-1], rel=1e-12)


# ---- view_from_height: every test point from a height up keeps its whole view ----

HEIGHT_RULE = {"method": "view_from_height"}


def _from_height(height):
    """The threshold setting that keeps every view from *height* metres up."""
    return {**HEIGHT_RULE, "value": height}


@pytest.mark.slow
def test_counted_points_keep_their_whole_view(thresholding_summary):
    """From 6 m up (the facade's rows at 6 to 12 m, 13 points each) the counted points keep all of their view; the
    points below, whose sight lines cross the foot of the plot that stays, keep less."""
    summary = thresholding_summary(threshold=_from_height(6.0))
    view = summary["view"]
    assert view["counted"]["view_kept"] == pytest.approx(1.0, abs=1e-6)
    assert view["counted"]["from_m"] == 6.0 and view["counted"]["points"] == 7 * 13
    assert 0 < summary["voxels_kept"] < summary["voxels_occupied"] and view["view_kept"] < 1.0
    assert "view_counted_points_lose_view" not in summary["issues"]


@pytest.mark.slow
def test_the_cut_matches_a_run_with_only_the_counted_points(tmp_path, thresholding_summary):
    """The height 5.5 m lies between the facade's rows at 5 and 6 m. A second run whose test surface is the facade from
    6 m up alone, carved at a score cutoff of 0 with no smoothing and no slope limit, carves every voxel those points'
    sight lines cross. The sub-rays are jittered by point number, which differs between the two runs, so the masks agree
    closely, not voxel for voxel."""
    from urbansolarcarver import run_pipeline
    from_height = thresholding_summary(threshold=_from_height(5.5))
    mask_from_height, view, occupied = from_height["mask"], from_height["view"], from_height["voxels_occupied"]
    folder = tmp_path / "upper"
    scene = plot_scene(folder)
    upper = trimesh.Trimesh([[-6.0, 16.0, 6.0], [6.0, 16.0, 6.0], [6.0, 16.0, 12.0], [-6.0, 16.0, 12.0]],
                            [[0, 1, 2], [0, 2, 3]])        # the facade's upper half, facing south as the facade does
    upper.export(folder / "upper.ply")
    config = scene.config(folder / "run", "view", view_regions=[SOUTH], test_surface_path=folder / "upper.ply",
                          threshold=0.0, score_smoothing=0.0, max_slope_deg=90.0)
    result = run_pipeline(config, folder / "run", produce=("thresholding",))
    mask_of_upper_points_only = np.load(result.thresholding.mask_path)
    assert view["counted"]["points"] == 7 * 13           # the rows at 6 to 12 m, 13 points each
    assert 0 < mask_from_height.sum() < occupied
    assert (mask_from_height != mask_of_upper_points_only).sum() <= 0.01 * occupied


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:thresholding. views are to be kept from")
def test_raising_the_height_never_carves_more(thresholding_summary):
    mask_at_0, mask_at_6, mask_at_12 = (thresholding_summary(threshold=_from_height(height))["mask"] for height in (0.0, 6.0, 12.0))
    assert mask_at_0.sum() <= mask_at_6.sum() <= mask_at_12.sum()
    assert not (mask_at_0 & ~mask_at_6).any() and not (mask_at_6 & ~mask_at_12).any()
    assert mask_at_0.sum() < mask_at_12.sum()
    # A height above every point (the top row is 12 m above the lowest) counts no point, carves nothing and says so.
    at_13 = thresholding_summary(threshold=_from_height(13.0))
    assert at_13["mask"].sum() == at_13["voxels_occupied"]
    assert "view_height_above_points" in at_13["issues"]
    assert at_13["view"]["counted"] == {"from_m": 13.0, "points": 0, "view_kept": None}


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore")
def test_carving_all_a_criterion_decides_beside_a_kept_volume_is_not_called_the_whole_volume(tmp_path):
    """A region below the horizon, the whole view asked for, and a kept box over the plot from the facade's top up: every
    voxel under it stands on a sight line and is carved, the kept box stays."""
    low = {"name": "Low", "outline": [[160, -20], [200, -20], [200, 0], [160, 0]]}
    (tmp_path / "kept").mkdir()
    trimesh.creation.box(bounds=[[-8.0, -8.0, 12.0], [8.0, 8.0, 20.0]]).export(tmp_path / "kept" / "kept.ply")
    kept, _, issues = _view(tmp_path, view_regions=[low], threshold={"method": "view_kept", "value": 1.0}, score_smoothing=0,
                            carve_above=False, kept_volume_path=tmp_path / "kept" / "kept.ply")
    message = next(issue.message for issue in issues if issue.code == "everything_carved")
    assert kept > 0 and "whole volume" not in message and "every voxel this criterion decides" in message


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore")
def test_a_share_out_of_reach_carves_the_least_that_keeps_the_most_view(tmp_path, thresholding_summary):
    """The kept north half hides part of the view for good. Of the cutoffs that keep the most view attainable, the one
    that keeps the most volume is taken: no voxel is carved that opens nothing."""
    summary = thresholding_summary(threshold={"method": "view_kept", "value": 0.9},
                                   kept_volume_path=_kept_north_half(tmp_path / "kept"))
    points = summary["view"]["curve"]["points"]
    most = max(point["view_kept"] for point in points)
    assert summary["view"]["view_kept"] == pytest.approx(most, abs=1e-6) and most < 0.9
    least_carving = max(point["volume_kept"] for point in points if point["view_kept"] >= most - 1e-9)
    assert summary["mask"].sum() / summary["voxels_occupied"] == pytest.approx(least_carving, abs=1e-6)


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:thresholding. the view kept is", "ignore:Keeping the view asked for carves every voxel")
def test_a_share_out_of_reach_still_carves_what_opens_view(tmp_path, thresholding_summary):
    """If the requested share is out of reach, keep as much view as possible.

    The kept box permanently blocks part of the view; carving the rest opens
    the other part.
    """
    quarter = tmp_path / "quarter.ply"
    trimesh.creation.box(bounds=[[-8.0, 0.0, -1.0], [0.0, 8.0, 20.0]]).export(quarter)
    summary = thresholding_summary(threshold={"method": "view_kept", "value": 0.95}, kept_volume_path=quarter)
    view = summary["view"]
    assert summary["issues"] == ["view_kept_not_reached", "everything_carved"]
    assert view["view_kept_start"] + 0.05 < view["view_kept"] < 0.95
    assert view["view_kept"] == pytest.approx(max(point["view_kept"] for point in view["curve"]["points"]), abs=1e-6)
    assert summary["kept_volume"]["decided_voxels_kept"] == 0


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:Keeping the view asked for removes the whole volume")
def test_the_share_rule_says_when_it_removes_the_whole_volume(tmp_path):
    """The region is tall enough for every voxel to block some of the view."""
    high = {"name": "High", "outline": [[170, 0], [190, 0], [190, 65], [170, 65]]}
    kept, view, issues = _view(tmp_path, view_regions=[high], threshold={"method": "view_kept", "value": 1.0}, score_smoothing=0,
                               carve_above=False)
    assert kept == 0 and view["view_kept"] == pytest.approx(1.0, abs=1e-6)
    assert [(issue.code, issue.values) for issue in issues] == [("everything_carved", {"rule": "view_kept", "others_remain": False})]


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore")
def test_a_share_out_of_reach_never_says_the_view_is_already_kept(tmp_path):
    """A region below the horizon and a kept box up to above the facade's top: every voxel on a sight line is kept, the
    voxels above score 0, so nothing is carved and the view kept stays 0 %."""
    low = {"name": "Low", "outline": [[160, -20], [200, -20], [200, 0], [160, 0]]}
    box = trimesh.creation.box(bounds=[[-8.0, -8.0, -1.0], [8.0, 8.0, 13.5]])
    (tmp_path / "kept").mkdir()
    box.export(tmp_path / "kept" / "kept.ply")
    kept, view, issues = _view(tmp_path, view_regions=[low], threshold={"method": "view_kept", "value": 0.9}, score_smoothing=0,
                            kept_volume_path=tmp_path / "kept" / "kept.ply")
    codes = [issue.code for issue in issues]
    assert "view_kept_not_reached" in codes and view["view_kept"] < 0.9
    assert "nothing_carved" not in codes
    assert kept == _occupied(tmp_path)          # carving opens no view here, so nothing is carved


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore")
def test_nothing_carved_beside_a_kept_volume_on_the_sight_lines_does_not_say_no_voxel_stands_on_one(tmp_path):
    """A region below the horizon and a kept box over the plot up to above the facade: the voxels on the sight lines are all
    kept, so nothing is carved and the counted points lose view. The two messages must not contradict each other."""
    low = {"name": "Low", "outline": [[160, -20], [200, -20], [200, 0], [160, 0]]}
    (tmp_path / "kept").mkdir()
    trimesh.creation.box(bounds=[[-8.0, -8.0, -1.0], [8.0, 8.0, 13.5]]).export(tmp_path / "kept" / "kept.ply")
    _, _, issues = _view(tmp_path, view_regions=[low], threshold=_from_height(0.0), kept_volume_path=tmp_path / "kept" / "kept.ply")
    messages = {issue.code: issue.message for issue in issues}
    assert "view_counted_points_lose_view" in messages
    assert "No voxel stands on a sight line" not in messages["nothing_carved"]
    assert "No voxel this criterion decides stands on a sight line" in messages["nothing_carved"]


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:thresholding. the test points from")
def test_a_kept_volume_on_a_sight_line_is_kept_and_reported(tmp_path):
    from urbansolarcarver import run_pipeline
    scene = plot_scene(tmp_path)
    config = scene.config(tmp_path / "run", "view", view_regions=[SOUTH], threshold=_from_height(6.0),
                          kept_volume_path=_kept_north_half(tmp_path))
    result = run_pipeline(config, tmp_path / "run", produce=("thresholding",))
    view = json.loads((result.thresholding.out_dir / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8"))["view"]
    assert view["counted"]["view_kept"] < 1.0
    assert "view_counted_points_lose_view" in [issue.code for issue in result.issues]
    voxels = scene.voxels(result.thresholding.out_dir)
    assert voxels.kept[voxels.northing > 0.0].all()      # the kept north half


@pytest.mark.slow
@pytest.mark.parametrize("how", ["file removed", "not named"])
def test_a_folder_without_the_height_field_asks_for_preprocessing_again(copy_of_south_preprocessed, tmp_path, how):
    from urbansolarcarver import thresholding
    from urbansolarcarver.errors import StageChainError
    scene, run_folder, preprocessing_folder = copy_of_south_preprocessed
    manifest_path = preprocessing_folder / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if how == "file removed":
        (preprocessing_folder / manifest["view_heights_path"]).unlink()
    else:
        manifest_path.write_text(json.dumps({**manifest, "view_heights_path": None}), encoding="utf-8")
    with pytest.raises(StageChainError, match="Re-run preprocessing"):
        thresholding(preprocessing_folder, scene.config(run_folder, "view", view_regions=[SOUTH]), tmp_path / "thresholding")


@pytest.mark.slow
def test_in_a_chain_voxels_the_previous_criterion_carved_are_not_obstacles(tmp_path):
    """Daylight at a light cutoff, then view from 6 m by the default method: the voxels daylight carved block no
    sight line, and the counted points keep their whole view."""
    from urbansolarcarver import run_chain
    from urbansolarcarver.settings.chain_config import load_chain
    scene = plot_scene(tmp_path)
    data = dict(max_volume_path=str(scene.volume), context_path=str(scene.context), out_dir=str(tmp_path / "run"),
                **SCENE_SETTINGS, criteria=[
                    {"mode": "daylight", "test_surface_path": str(scene.facade),
                     "threshold": DAYLIGHT_CUTOFF_CARVING_LESS},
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
    from urbansolarcarver.envelope.view_measure import view_summary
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
    view = dict(figures, regions=[dict(figures, name="South")], by_height=[],
                counted=dict(from_m=6.0, points=91, view_kept=1.0))
    thr_dir = tmp_path / "thresholding"
    (thr_dir / "diagnostics").mkdir(parents=True)
    (thr_dir / "diagnostics" / "diagnostic.json").write_text(
        json.dumps({"threshold_method": "view_from_height", "threshold_value": 6.0, "view": view}), encoding="utf-8")
    report = generate_run_report(tmp_path, tmp_path / "preprocessing", thr_dir).read_text(encoding="utf-8")
    assert ("- **Test points counted, from 6 m up:** 91 that have a view on an empty site; "
            "they keep 100.0% of it") in report
    assert "Carve fraction found" not in report


def test_the_view_block_of_a_chain_lists_the_counted_points():
    from urbansolarcarver.api_core._reporting import _chain_view_lines
    figures = dict(view_kept=0.8, view_kept_start=0.3, points_with_view=169, points_without_view_left=4)
    view = dict(figures, regions=[dict(figures, name="South")], by_height=[],
                counted=dict(from_m=6.0, points=91, view_kept=1.0))
    lines = _chain_view_lines([{"name": "Sea view", "diag": {"threshold_method": "view_from_height", "view": view}}])
    assert ("- **Test points counted, from 6 m up:** 91 that have a view on an empty site; "
            "they keep 100.0% of it") in lines
    share = _chain_view_lines([{"name": "Sea view", "diag": {"threshold_method": "view_kept", "view": view}}])
    assert not any("counted" in line for line in share)


def test_the_criteria_table_gives_a_height_in_metres():
    from urbansolarcarver.api_core._reporting import _criteria_lines
    diag = dict(threshold_method="view_from_height", threshold_value=6.0, score_unit="m²", voxels_at_start=100, voxels_kept=50)
    [row] = [line for line in _criteria_lines([{"name": "Sea view", "mode": "view", "diag": diag}]) if "Sea view" in line]
    assert "| Whole view (`view_from_height`) | 6 m |" in row and "m²" not in row


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:Keeping every view from")
def test_the_height_rule_reports_the_height_asked_for_as_its_threshold_value(south_preprocessed, tmp_path):
    """The comparison uses the float32 just below the height (below 0 at 0 m); the summary, the result and the run
    report give the height itself, in metres."""
    from urbansolarcarver import thresholding
    from urbansolarcarver.api_core._reporting import generate_run_report
    scene, folder, pre = south_preprocessed
    for height in (0.0, 6.0):
        config = scene.config(folder / "run", "view", view_regions=[SOUTH], threshold=_from_height(height))
        result = thresholding(pre, config, tmp_path / f"thresholding_{height:g}")
        summary = json.loads((result.out_dir / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8"))
        assert result.threshold_value == summary["threshold_value"] == height
        report = generate_run_report(result.out_dir, pre.out_dir, result.out_dir).read_text(encoding="utf-8")
        assert f"- **Cutoff:** {height:g} m\n" in report


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:thresholding. no test point sees")
def test_under_the_height_rule_regions_no_point_faces_carve_nothing_and_say_only_that(tmp_path):
    """The facade faces south and the region lies north: no test point sees it on an empty site."""
    kept, _, issues = _view(tmp_path, view_regions=[NORTH], threshold=HEIGHT_RULE)
    assert [issue.code for issue in issues if issue.stage == "thresholding"] == ["view_no_open_rays"]
    assert kept == _occupied(tmp_path)


def test_a_share_short_of_all_never_reads_100_percent():
    from urbansolarcarver.api_core._threshold_view import _percent_short_of_all
    assert _percent_short_of_all(0.805) == "80.5"
    assert _percent_short_of_all(1.0 - 2e-6) == "99.9998"
    assert _percent_short_of_all(0.99996) == "99.996"


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:Keeping every view from")
@pytest.mark.filterwarnings("ignore:thresholding. the test points from")
def test_the_height_rule_says_in_its_own_words_when_everything_is_carved(tmp_path, thresholding_summary):
    """From 0 m every test point counts and the envelope that is left, after carve-above and the slope limit, is empty:
    the issue reads the final mask, not the cut of the cutoff. From 6 m, with a kept volume, voxels survive and it is not raised."""
    from_the_ground = thresholding_summary(threshold=_from_height(0.0))
    assert from_the_ground["messages"]["everything_carved"] == (
        "Keeping every view from 0 m up removes the whole volume. Every voxel is carved. "
        "A greater height counts fewer test points and keeps more.")
    assert not from_the_ground["mask"].any()
    with_kept_volume = thresholding_summary(threshold=_from_height(6.0), kept_volume_path=_kept_north_half(tmp_path / "kept_volume"))
    assert with_kept_volume["mask"].any() and "everything_carved" not in with_kept_volume["issues"]


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:No voxel stands on a sight line")
@pytest.mark.filterwarnings("ignore:thresholding. the test points from")
def test_the_height_rule_says_in_its_own_words_when_nothing_is_carved(copy_of_south_preprocessed, tmp_path):
    """Every voxel's height is lowered to 5 m in the preprocessing folder, so a height of 6 m (below the highest test
    point, 12 m) leaves every voxel on the kept side."""
    from urbansolarcarver import thresholding
    scene, run_folder, preprocessing_folder = copy_of_south_preprocessed
    # The file is edited on purpose. The case needs test points that see a region while no voxel stands on their sight
    # lines, and none of the test scenes has one; a region no test point faces gives view_no_open_rays instead.
    path = preprocessing_folder / "view_heights.npy"
    np.save(path, np.minimum(np.load(path), np.float32(5.0)), allow_pickle=False)
    result = thresholding(preprocessing_folder, scene.config(run_folder, "view", view_regions=[SOUTH], threshold=_from_height(6.0)),
                          tmp_path / "thresholding")
    message = next(issue.message for issue in result.issues if issue.code == "nothing_carved")
    assert message == "No voxel stands on a sight line of the test points from 6 m up, so nothing is carved."
    assert "view_height_above_points" not in [issue.code for issue in result.issues]
