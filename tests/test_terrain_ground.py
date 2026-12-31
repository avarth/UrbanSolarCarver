"""The ground of a Simulate study on a sloped site: with a terrain file, "ground" is the terrain within the study's circle."""
import math

import numpy as np
import pytest
import torch
import trimesh

from _geometry import box_between
from urbansolarcarver.rays.warp_kernels import dda_backend_available

REQUIRES_WARP_CPU = pytest.mark.skipif(not dda_backend_available(torch.device("cpu")), reason="Warp CPU unavailable")

CENTRE, RADIUS = (5.0, 5.0), 30.0
DISC = (*CENTRE, RADIUS)


def hill_height(x, y):
    """A gentle slope with a rise and a hollow, as measured ground is."""
    return 0.1 * x + 1.5 * np.sin(x / 12.0) * np.cos(y / 15.0)


def grid_mesh(x_lines, y_lines, height=hill_height):
    """The surface z = *height*(x, y) as two triangles per cell of the given grid lines, facing up."""
    x, y = np.meshgrid(x_lines, y_lines, indexing="ij")
    vertices = np.column_stack([x.ravel(), y.ravel(), np.broadcast_to(height(x, y), x.shape).ravel()])
    index = np.arange(x.size).reshape(x.shape)
    a, b, c, d = index[:-1, :-1].ravel(), index[1:, :-1].ravel(), index[1:, 1:].ravel(), index[:-1, 1:].ravel()
    return trimesh.Trimesh(vertices, np.vstack([np.column_stack([a, b, c]), np.column_stack([a, c, d])]), process=False)


def hill(half=40.0, step=1.0, height=hill_height):
    lines = np.arange(5.0 - half, 5.0 + half + step / 2, step)
    return grid_mesh(lines, lines, height)


def study(tmp_path, terrain, *, context=None, test_surface=None, metric="sky_view", disc=DISC, max_volume=None, **settings):
    from urbansolarcarver.settings.check_settings import CheckSettings
    from urbansolarcarver.geometry.io import save_mesh
    from urbansolarcarver.envelope.solar_check import simulate_study
    tmp_path.mkdir(exist_ok=True)
    paths = {}
    for name, mesh in (("max_volume", max_volume or box_between([0, 0, -5], [10, 10, 12])), ("terrain", terrain), ("context", context),
                       ("test_surface", test_surface)):
        paths[name] = None
        if mesh is not None:
            paths[name] = str(tmp_path / f"{name}.ply")
            save_mesh(mesh, paths[name])
    return simulate_study(paths["test_surface"], paths["max_volume"],
                          CheckSettings(**{"metric": metric, "sample_spacing": 1.0, "rays_per_patch": 1, "surfaces_from": ["ground"], **settings}),
                          context_path=paths["context"], terrain_path=paths["terrain"], ground_disc=disc, out_dir=tmp_path / "study", device="cpu")


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("step", [0.5, 1.0, 5.0])
def test_the_ground_follows_a_smooth_hill_however_fine_its_triangles_are(tmp_path, step):
    result = study(tmp_path, hill(step=step))
    points, normals = result.points.points, result.points.normals
    assert len(points) == pytest.approx(math.pi * RADIUS ** 2, rel=0.02)            # one for each square meter of plan
    assert np.hypot(points[:, 0] - 5.0, points[:, 1] - 5.0).max() <= RADIUS
    assert np.abs(points[:, 2] - hill_height(points[:, 0], points[:, 1])).max() < (0.05 if step <= 1.0 else 0.3)
    assert np.linalg.norm(normals, axis=1) == pytest.approx(1.0) and normals[:, 2].min() > 0.9
    assert result.summary["ground_on_terrain"] is True


@REQUIRES_WARP_CPU
def test_the_patch_of_each_point_covers_its_square_of_plan_on_the_slope(tmp_path):
    result = study(tmp_path, hill(step=1.0))
    quads = result.points.quads
    assert np.ptp(quads[:, :, 0], axis=1) == pytest.approx(1.0) and np.ptp(quads[:, :, 1], axis=1) == pytest.approx(1.0)
    assert np.abs(quads[:, :, 2] - hill_height(quads[:, :, 0], quads[:, :, 1])).max() < 0.1


@REQUIRES_WARP_CPU
def test_the_size_of_the_terrain_file_and_its_finely_meshed_parts_do_not_move_the_points(tmp_path):
    small = study(tmp_path / "small", hill(half=40.0, step=2.0)).points.points
    large = study(tmp_path / "large", hill(half=120.0, step=2.0)).points.points
    assert large == pytest.approx(small, abs=1e-3)
    uneven = grid_mesh(np.concatenate([np.arange(-35.0, 5.0, 4.0), np.arange(5.0, 45.5, 0.5)]), np.arange(-35.0, 45.5, 2.0))
    points = study(tmp_path / "uneven", uneven).points.points
    assert points[:, :2] == pytest.approx(small[:, :2])


@REQUIRES_WARP_CPU
def test_an_open_slope_sees_the_sky_of_its_tilt(tmp_path):
    tilt = math.radians(15)
    result = study(tmp_path, hill(half=200.0, step=20.0, height=lambda x, y: x * math.tan(tilt)), geometry="none", rays_per_patch=4)
    assert result.values["open"] == pytest.approx(100 * (1 + math.cos(tilt)) / 2, abs=1.0)


@REQUIRES_WARP_CPU
def test_a_terrain_facing_down_and_a_solid_one_give_their_top_facing_up(tmp_path):
    expected = study(tmp_path / "up", hill(step=2.0)).points
    down = hill(step=2.0)
    down.invert()
    turned = study(tmp_path / "down", down).points
    assert turned.points == pytest.approx(expected.points, abs=1e-4) and turned.normals == pytest.approx(expected.normals, abs=1e-4)
    solid = study(tmp_path / "solid", box_between([-60, -60, -9], [60, 60, -2])).points
    assert solid.points[:, 2] == pytest.approx(-2.0, abs=1e-4) and solid.normals == pytest.approx(np.tile([0.0, 0.0, 1.0], (len(solid.points), 1)))


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("far", [0.0, 500_000.0])
def test_points_keep_their_height_in_survey_coordinates(tmp_path, far):
    terrain, volume = hill(step=1.0), box_between([0, 0, -5], [10, 10, 12])
    for mesh in (terrain, volume):
        mesh.apply_translation([far, 8 * far, 100.0])
    points = study(tmp_path, terrain, max_volume=volume, disc=(5.0 + far, 5.0 + 8 * far, RADIUS)).points.points
    assert points[:, 2] - 100.0 == pytest.approx(hill_height(points[:, 0] - far, points[:, 1] - 8 * far), abs=0.06)


@REQUIRES_WARP_CPU
def test_ground_under_the_building_and_a_neighbor_on_the_slope_is_marked(tmp_path):
    result = study(tmp_path, hill(), context=box_between([20, -5, -5], [28, 15, 20]))
    x, y = result.points.points[:, 0], result.points.points[:, 1]
    building = (x > 0) & (x < 10) & (y > 0) & (y < 10)
    neighbor = (x > 20) & (x < 28) & (y > -5) & (y < 15)
    assert building.any() and neighbor.any() and np.array_equal(result.covered, building | neighbor)


@REQUIRES_WARP_CPU
def test_a_terrain_smaller_than_the_circle_gives_points_where_it_lies_and_one_elsewhere_is_refused(tmp_path):
    from urbansolarcarver.errors import InputError
    points = study(tmp_path / "small", hill(half=10.0)).points.points
    assert 0 < len(points) <= 21 * 21 and np.abs(points[:, :2] - 5.0).max() <= 10.0
    away = hill()
    away.apply_translation([500, 0, 0])
    with pytest.raises(InputError, match="terrain"):
        study(tmp_path / "away", away)


@REQUIRES_WARP_CPU
def test_ground_on_the_terrain_joins_the_files_and_the_building_of_a_study(tmp_path):
    wall = trimesh.Trimesh(vertices=[[11, 0, 5], [11, 6, 5], [11, 6, 11], [11, 0, 11]], faces=[[0, 1, 2], [0, 2, 3]])
    ground = study(tmp_path / "ground", hill()).summary["point_count"]
    both = study(tmp_path / "both", hill(), test_surface=wall, sample_geometry=True)
    on_building = both.summary["geometry_point_count"]
    on_wall = np.abs(both.points.points[:, 0] - 11.0) < 1e-6
    assert on_building > 0 and on_wall.sum() >= 36 and both.summary["point_count"] >= ground + 36 + on_building
    again = study(tmp_path / "both", hill(), test_surface=wall, sample_geometry=True)
    assert again.points.points == pytest.approx(both.points.points, abs=1e-3)


@REQUIRES_WARP_CPU
def test_a_standing_person_on_the_terrain_is_told_from_one_on_a_bank_too_steep(tmp_path):
    bank = hill(height=lambda x, y: np.where(x > 15.0, (x - 15.0) * 0.6, 0.0))            # 31 degrees east of x = 15
    result = study(tmp_path, bank, metric="view_band", view_from="surfaces", viewpoint="standing")
    east = result.points.points[:, 0] > 15.0
    assert np.array_equal(result.steep, east) and result.summary["below_horizon_open"] is False
    assert result.summary["unsupported_slope_count"] == {"suitable": 0, "all": 0}


@REQUIRES_WARP_CPU
def test_without_a_terrain_the_ground_stays_the_flat_disc(tmp_path):
    result = study(tmp_path, None)
    assert np.allclose(result.points.points[:, 2], -5.0) and result.summary["ground_on_terrain"] is False


def test_the_terrain_is_no_source_of_its_own():
    from pydantic import ValidationError
    from urbansolarcarver.settings.check_settings import CheckSettings
    with pytest.raises(ValidationError):
        CheckSettings(metric="sky_view", surfaces_from=["terrain"])


def test_a_study_stored_with_the_terrain_switch_of_before_reads_as_one_of_the_ground():
    from urbansolarcarver.local_web_service.api_models import StudyEntry
    read = lambda sources: StudyEntry(id="1", name="Sky", colour="#123456", metric="sky_view", settings={"surfaces_from": sources}).settings["surfaces_from"]
    assert read(["terrain"]) == ["ground"] and read(["context", "ground", "terrain"]) == ["context", "ground"] and read(["context"]) == ["context"]
