"""What the view mode carves on the plot scene (tests/_plot_scene.py): the neighbour's facade, 16 m north of the plot's
centre, faces south across the street, so a region to the south looks through the plot's north side."""
import json

import numpy as np
import pytest
import trimesh

from _plot_scene import FACADE_HEIGHT, FACADE_NORTHING, PLOT_HALF_WIDTH, assert_carves_the_north_side, plot_scene

SOUTH = {"name": "South", "outline": [[150, 0], [210, 0], [210, 20], [150, 20]]}
EAST = {"name": "East", "outline": [[95, 0], [105, 0], [105, 20], [95, 20]]}      # passes east of the plot
NORTH = {"name": "North", "outline": [[330, 0], [390, 0], [390, 20], [330, 20]]}  # behind the facade


def _carve(folder, mode, epw_path=None, north_deg=0.0, **values):
    """Run *mode* to exporting on the plot scene written into *folder*; return the scene's voxels of the run."""
    from urbansolarcarver import run_pipeline
    scene = plot_scene(folder, north_deg=north_deg)
    config = scene.config(folder / "run", mode, epw_path, **values)
    result = run_pipeline(config, folder / "run")
    return scene.voxels(result.thresholding.out_dir)


def _scores(folder, **values):
    """Preprocess the view mode on the plot scene written into *folder*; return the scores of the occupied voxels.

    Rays also cross the empty cells of the grid, so only the voxels of the maximum volume count.
    """
    from urbansolarcarver import preprocessing
    scene = plot_scene(folder)
    result = preprocessing(scene.config(folder / "run", "view", **values), folder / "run" / "preprocessing")
    occupied = np.load(result.out_dir / "voxel_grid.npy").reshape(-1) != 0
    return np.load(result.volume_path)[occupied]


def _wall_before_the_facade(folder, height=FACADE_HEIGHT + 2):
    """A wall 1 m south of the facade, wider than it and *height* m high (higher than it), as a PLY file in *folder*."""
    wall = trimesh.creation.box(bounds=[[-2 * PLOT_HALF_WIDTH, FACADE_NORTHING - 1.5, 0],
                                        [2 * PLOT_HALF_WIDTH, FACADE_NORTHING - 1.0, height]])
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "wall.ply"
    wall.export(path)
    return path


def _ray_drop(folder):
    """The rays the context dropped in the run of ``_scores`` in *folder*, from its diagnostics."""
    summary = json.loads((folder / "run" / "preprocessing" / "diagnostics" / "diagnostic.json").read_text())
    return {key: summary["context"][key] for key in ("rays_total", "rays_dropped", "test_points_fully_blocked")}


@pytest.mark.slow
def test_a_region_beyond_the_plot_carves_the_side_toward_the_facade(tmp_path):
    voxels = _carve(tmp_path, "view", view_regions=[SOUTH], threshold="carve_fraction", carve_fraction=0.7)
    assert_carves_the_north_side(voxels)


@pytest.mark.slow
@pytest.mark.parametrize("region", [EAST, NORTH])
def test_a_region_the_plot_does_not_stand_in_scores_nothing(tmp_path, region):
    scores = _scores(tmp_path, view_regions=[region])
    assert scores.max() == 0.0


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:preprocessing.*have every ray blocked")
def test_a_region_the_context_hides_scores_nothing(tmp_path):
    """A wall 1 m south of the facade, wider and higher than it, written as the context in place of the neighbour."""
    assert _scores(tmp_path, view_regions=[SOUTH], context_path=_wall_before_the_facade(tmp_path)).max() == 0.0


@pytest.mark.slow
def test_a_site_turned_by_north_deg_carves_the_same_side(tmp_path):
    voxels = _carve(tmp_path, "view", north_deg=40.0, view_regions=[SOUTH], threshold="carve_fraction",
                    carve_fraction=0.7)
    assert_carves_the_north_side(voxels)


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:preprocessing.*have every ray blocked")
def test_scores_are_the_same_whatever_the_part_size(tmp_path, monkeypatch):
    """At 2000 pairs a part holds 11 of the 2400 cells. Behind a wall half as high as the facade, part of the sub-rays
    are dropped, so the skin pass reads each part's skip mask again. The same sub-rays are traced, but the float32
    scores are summed in another order: measured 2026-11-28, they differ by up to 1.7e-5 of their value."""
    wall = _wall_before_the_facade(tmp_path, height=FACADE_HEIGHT / 2)
    whole = _scores(tmp_path / "a", view_regions=[SOUTH], context_path=wall)
    monkeypatch.setattr("urbansolarcarver.carving.VIEW_RAYS_PER_PART", 2000)
    in_parts = _scores(tmp_path / "b", view_regions=[SOUTH], context_path=wall)
    assert _ray_drop(tmp_path / "b") == _ray_drop(tmp_path / "a")
    assert _ray_drop(tmp_path / "a")["rays_dropped"] > 0
    assert whole.max() > 0.0
    assert np.allclose(in_parts, whole, rtol=1e-4)


@pytest.mark.slow
def test_one_ray_per_patch_still_traces_four_per_cell(tmp_path):
    assert _scores(tmp_path, view_regions=[SOUTH], rays_per_patch=1).max() > 0.0


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:preprocessing. the view regions would need")
def test_regions_above_the_sub_ray_limit_run_with_larger_cells_and_say_so(tmp_path, monkeypatch):
    """The limit is lowered to 2,000 sub-rays so the run stays small: SOUTH at 1 degree is 60 by 40 cells, 9,600
    sub-rays at the default 4 rays per cell."""
    from urbansolarcarver import preprocessing
    monkeypatch.setattr("urbansolarcarver.view_regions.MAX_VIEW_SUB_RAYS", 2000)
    scene = plot_scene(tmp_path)
    result = preprocessing(scene.config(tmp_path / "run", "view", view_regions=[SOUTH]), tmp_path / "run" / "preprocessing")
    [issue] = [issue for issue in result.issues if issue.code == "view_cells_coarsened"]
    assert "voxel_size" in issue.message and "bands" in issue.message
    view = json.loads((result.out_dir / "diagnostics" / "diagnostic.json").read_text())["view"]
    assert view["cell_deg"] > view["cell_deg_wanted"]
    assert view["cells"] * 4 <= 2000
    assert np.load(result.volume_path).max() > 0.0
