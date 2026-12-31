"""The height field of the view mode: for each voxel, the height of the highest test point one of whose sight lines
crosses it, above the lowest test point (``carving.VIEW_HEIGHT_NONE`` where none does).

The small scene: a 32 m grid of 1 m voxels, empty, and one view cell 0.5 degrees wide around the direction (2, 0, -1),
east and 26.6 degrees down. Test point C stands 9 m above the lowest point A and B 2 m above it, on C's sight line 7 m
lower; A faces away from the cell and traces nothing. With ``RAY_LENGTH`` 18 m, C's sight lines end 1 m past B's, before
the grid's floor, and B's run on to the floor. Along the line x = 0.5 + 2s, z = 9.7 - s (y = 16.5):

- voxel (15, 16, 2) holds the point s = 7.5, beyond B and within C's reach: crossed by both;
- voxel (18, 16, 0) holds the point s = 9.0, beyond C's reach (s = 8.05) and above the floor (s = 9.7): crossed by B only;
- voxel (0, 0, 31) is far from the line: crossed by none.

The sub-rays spread at most 0.25 degrees from the line, under 0.1 m at 20 m, and each named point lies at least 0.2 m
inside its voxel, so the sub-rays of a point cross its voxels or miss them all alike.
"""
import json

import numpy as np
import pytest
import torch

from urbansolarcarver.rays.warp_kernels import dda_backend_available

pytestmark = pytest.mark.skipif(not dda_backend_available(torch.device("cpu")), reason="Warp CPU unavailable")

CPU = torch.device("cpu")
RES, EXTENT, RAY_LENGTH = 32, 32.0, 18.0
SIGHT_LINE = np.array([2.0, 0.0, -1.0]) / np.sqrt(5.0)
LOWEST, LOWER, HIGHER = [30.5, 5.5, 0.7], [14.5, 16.5, 2.7], [0.5, 16.5, 9.7]
CROSSED_BY_BOTH, CROSSED_BY_THE_LOWER_ONLY, CROSSED_BY_NONE = (15, 16, 2), (18, 16, 0), (0, 0, 31)


def _flat(voxel):
    x, y, z = voxel
    return x * RES * RES + y * RES + z


def _settings(**overrides):
    from urbansolarcarver.settings.load_config import user_config
    from urbansolarcarver.settings.stage_settings import PreprocessingSettings
    values = dict(max_volume_path="unused", test_surface_path="unused", out_dir="unused", mode="daylight",
                  voxel_size=1.0, grid_step=1.0, ray_length=RAY_LENGTH, device="cpu", rays_per_patch=4)
    values.update(overrides)
    return PreprocessingSettings.from_config(user_config(**values))


def _one_cell():
    """One view cell 0.5 degrees wide in altitude and azimuth around SIGHT_LINE."""
    from urbansolarcarver.settings.view_regions import ViewCells
    alt = np.arcsin(SIGHT_LINE[2])
    half = np.radians(0.25)
    cells = np.array([[np.sin(alt - half), np.sin(alt + half), np.pi / 2 - half, np.pi / 2 + half]])
    return ViewCells(cells=cells, centres=SIGHT_LINE[None, :].copy(), weights=np.array([1.0]),
                     region_of_cell=np.array([0], dtype=np.int32), starts_at_m=np.array([0.0]),
                     level_m=np.array([np.nan]))


def _points(extra=()):
    """A, B, C and *extra* points that face the cell, with their normals."""
    points = np.array([LOWEST, LOWER, HIGHER, *extra], dtype=np.float32)
    normals = np.tile(SIGHT_LINE.astype(np.float32), (len(points), 1))
    normals[0] = [-1.0, 0.0, 0.0]                      # A faces away from the cell
    return points, normals


def _heights(points, normals, ray_batch_size=0, blocking_mesh=None):
    from urbansolarcarver.envelope.carving import carve_with_sky_patch_rays
    grid = torch.zeros((RES, RES, RES), dtype=torch.uint8)
    result = carve_with_sky_patch_rays(grid, np.zeros(3), EXTENT, RES, points, normals, _settings(), None,
                                       ray_batch_size=ray_batch_size, blocking_mesh=blocking_mesh,
                                       view_cells=_one_cell())
    return result.view_heights


@pytest.mark.parametrize("point_weights", [None, [1.0, 0.5, 0.8]], ids=["no point weights", "point weights"])
def test_scores_are_the_same_with_and_without_the_height_field(point_weights):
    """Without and with per-point weights (edge_taper), the branch production view runs take."""
    from urbansolarcarver.envelope.carving import view_cell_ray_set
    from urbansolarcarver.rays.ray_tracing import trace_and_score_dda
    points, normals = _points()
    rays = view_cell_ray_set(CPU, points, normals, _one_cell(), (0, 1), 4)
    weights = None if point_weights is None else torch.tensor(point_weights)

    def scores_of(**heights):
        scores = torch.zeros(RES ** 3)
        trace_and_score_dda((0.0, 0.0, 0.0), EXTENT, RES, rays.origins, rays.directions, rays.patch_ids,
                            rays.patch_weights, scores, RAY_LENGTH, point_ids=rays.point_ids, point_weights=weights,
                            surface_normals=rays.surface_normals, sub_rays=rays.sub_rays, **heights)
        return scores

    scores_plain = scores_of()
    max_values = torch.full((RES ** 3,), -1.0)
    scores_with_heights = scores_of(max_values=max_values, point_values=torch.tensor([0.0, 2.0, 9.0]))
    assert scores_plain.sum() > 0
    assert torch.allclose(scores_plain, scores_with_heights, rtol=1e-5, atol=1e-7)
    assert max_values.max() == pytest.approx(9.0)


def test_max_values_and_point_values_come_together():
    from urbansolarcarver.rays.ray_tracing import trace_and_score_dda
    one = torch.zeros((1, 3))
    with pytest.raises(ValueError, match="max_values and point_values"):
        trace_and_score_dda((0.0, 0.0, 0.0), EXTENT, RES, one, one, torch.zeros(1, dtype=torch.int32),
                            torch.ones(1), torch.zeros(RES ** 3), RAY_LENGTH, max_values=torch.zeros(RES ** 3))


def test_a_voxel_holds_the_height_of_its_highest_viewer():
    from urbansolarcarver.envelope.carving import VIEW_HEIGHT_NONE
    heights = _heights(*_points())
    assert heights.dtype == np.float32 and heights.shape == (RES ** 3,)
    assert heights[_flat(CROSSED_BY_BOTH)] == pytest.approx(9.0)
    assert heights[_flat(CROSSED_BY_THE_LOWER_ONLY)] == pytest.approx(2.0)
    assert heights[_flat(CROSSED_BY_NONE)] == VIEW_HEIGHT_NONE


def test_the_height_field_is_the_same_in_one_batch_and_in_many():
    """A block of 66 more points beside C, 4 sub-rays each: ray batches of 8 sub-rays give 34 batches."""
    extra = [[0.5, y, z] for y in np.arange(10.5, 21.0, 1.0) for z in np.arange(4.7, 10.0, 1.0)]
    points, normals = _points(extra)
    heights_one_batch = _heights(points, normals, ray_batch_size=1_000_000)
    heights_many_batches = _heights(points, normals, ray_batch_size=8)
    assert (heights_one_batch > 2.0).sum() > 100
    assert np.array_equal(heights_one_batch, heights_many_batches)


def test_a_skipped_sight_line_leaves_no_height():
    """A context box 1 m along C's sight line blocks its sub-rays; B's still cross."""
    import trimesh
    from urbansolarcarver.rays.context_geometry import build_blocking_mesh
    box = trimesh.creation.box(extents=(0.6, 0.6, 0.6))
    box.apply_translation(np.array(HIGHER) + SIGHT_LINE)
    heights = _heights(*_points(), blocking_mesh=build_blocking_mesh([box], CPU))
    assert heights[_flat(CROSSED_BY_BOTH)] == pytest.approx(2.0)


def _preprocess(folder, mode, **values):
    from _plot_scene import plot_scene
    from urbansolarcarver import run_pipeline
    scene = plot_scene(folder)
    result = run_pipeline(scene.config(folder / "run", mode, **values), folder / "run", produce=("preprocessing",))
    out = result.preprocessing.out_dir
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    return out, manifest


@pytest.mark.slow
def test_preprocessing_writes_the_height_field(tmp_path):
    south = {"name": "South", "outline": [[150, 0], [210, 0], [210, 20], [150, 20]]}
    folder, manifest = _preprocess(tmp_path, "view", view_regions=[south])
    diagnostic = json.loads((folder / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8"))
    z = np.load(folder / "test_points.npy")[:, 2]
    highest_z, lowest_z = z.max(), z.min()
    assert manifest["view_heights_path"] == "view_heights.npy"
    heights = np.load(folder / "view_heights.npy")
    assert heights.shape == np.load(folder / "scores.npy").shape
    assert heights.max() == pytest.approx(highest_z - lowest_z)
    assert manifest["view_points_top_m"] == pytest.approx(highest_z - lowest_z)
    assert diagnostic["view"]["points_top_m"] == pytest.approx(highest_z - lowest_z)


@pytest.mark.slow
def test_preprocessing_reports_the_lowest_test_point_in_model_coordinates(tmp_path):
    """The plot scene moved 500 m east, 300 m south and 40 m up: preprocessing works in a frame at the max volume's corner, and
    the elevation it reports is back in the file's coordinates."""
    import trimesh
    from _plot_scene import plot_scene
    from urbansolarcarver import run_pipeline
    scene = plot_scene(tmp_path / "scene")
    for path in (scene.volume, scene.facade, scene.context):
        mesh = trimesh.load(path, force="mesh")
        mesh.apply_translation([500.0, -300.0, 40.0])
        mesh.export(path)
    south = {"name": "South", "outline": [[150, 0], [210, 0], [210, 20], [150, 20]]}
    result = run_pipeline(scene.config(tmp_path / "run", "view", view_regions=[south]), tmp_path / "run", produce=("preprocessing",))
    out = result.preprocessing.out_dir
    view = json.loads((out / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8"))["view"]
    z = np.load(out / "test_points.npy")[:, 2]
    assert z.min() > 39.0
    assert view["points_lowest_z"] == pytest.approx(z.min())
    assert view["points_lowest_z"] + view["points_top_m"] == pytest.approx(z.max())


@pytest.mark.slow
def test_the_height_field_is_the_same_whatever_the_part_size(tmp_path, monkeypatch):
    """At 169 * 7 pairs a part holds 7 cells of the 169 test points; a maximum does not depend on the order."""
    south = {"name": "South", "outline": [[150, 0], [210, 0], [210, 20], [150, 20]]}
    whole, _ = _preprocess(tmp_path / "a", "view", view_regions=[south])
    monkeypatch.setattr("urbansolarcarver.envelope.carving.VIEW_RAYS_PER_PART", 169 * 7)
    in_parts, _ = _preprocess(tmp_path / "b", "view", view_regions=[south])
    heights = np.load(whole / "view_heights.npy")
    assert (heights > 0).sum() > 100
    assert np.array_equal(np.load(in_parts / "view_heights.npy"), heights)


def test_other_modes_write_no_height_field(tmp_path):
    folder, manifest = _preprocess(tmp_path, "tilted_plane")
    assert manifest["view_heights_path"] is None
    assert manifest["view_points_top_m"] is None
    assert not (folder / "view_heights.npy").exists()
