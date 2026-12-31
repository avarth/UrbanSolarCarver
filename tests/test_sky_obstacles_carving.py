"""Carve drops the rays behind band obstacles, before the context test.

An obstacle (a mountain, a far tower) is a set of directions that blocks sun and sky for every test point. The sun
rays and the sky rays without sub-rays behind it leave the ray set; the sky sub-rays behind it get status 1 in the
sub-ray kernel, one by one. The RayDrop counts them apart from what the context and terrain drop of the rest.
"""

import numpy as np
import pytest
import torch
import trimesh

from urbansolarcarver.rays.warp_kernels import dda_backend_available

pytestmark = pytest.mark.skipif(not dda_backend_available(torch.device("cpu")), reason="Warp CPU unavailable")

CPU = torch.device("cpu")
# Every direction above the horizon: corners at most 180 degrees apart, as the outlines are read.
WHOLE_SKY = {"name": "everything", "outlines": [[[0, 0], [120, 0], [240, 0], [360, 0], [360, 90], [240, 90],
                                                 [120, 90], [0, 90]]]}


def _settings(**overrides):
    from urbansolarcarver.settings.load_config import user_config
    from urbansolarcarver.settings.stage_settings import PreprocessingSettings
    values = dict(max_volume_path="unused", test_surface_path="unused", out_dir="unused",
                  mode="daylight", voxel_size=1.0, grid_step=1.0, ray_length=500.0, device="cpu")
    values.update(overrides)
    return PreprocessingSettings.from_config(user_config(**values))


def _rectangle(from_deg, to_deg, bottom_deg, top_deg, name="box"):
    return {"name": name, "outlines": [[[from_deg, bottom_deg], [to_deg, bottom_deg], [to_deg, top_deg],
                                        [from_deg, top_deg]]]}


def _table(obstacles, north_deg=0.0):
    from urbansolarcarver.rays.sky_obstacles import obstacle_table
    return obstacle_table(obstacles, north_deg, CPU)


def _blocking(meshes):
    from urbansolarcarver.rays.context_geometry import build_blocking_mesh
    return build_blocking_mesh(list(meshes), CPU)


def _target():
    """A box south of the test points, to be scored."""
    box = trimesh.creation.box(extents=(12.0, 8.0, 12.0))
    box.apply_translation([0.0, -16.0, 6.0])
    return box


def _roof_points(count):
    points = np.array([[float(i), 0.0, 0.0] for i in range(count)], np.float32)
    normals = np.tile(np.array([[0.0, 0.0, 1.0]], np.float32), (count, 1))
    return points, normals


def _sky(settings, points, normals, target=None, **keywords):
    from urbansolarcarver.envelope.carving import carve_with_sky_patch_rays
    from urbansolarcarver.rays.voxelization import voxelize
    grid, origin, extent, res = voxelize(_target() if target is None else target, settings, device=CPU)
    return carve_with_sky_patch_rays(grid, origin, extent, res, points, normals, settings, None, ray_batch_size=0,
                                     **keywords)


# ------------------------------------------------------------------ without obstacles nothing changes
def _mixed_points():
    """Roof points and points on a wall facing south, toward the target."""
    points = np.array([[x, 0.0, z] for x in (-3.0, 0.0, 3.0) for z in (0.0, 2.0)], np.float32)
    normals = np.array([[0.0, 0.0, 1.0] if z == 0.0 else [0.0, -1.0, 0.0] for _x, _y, z in points.tolist()],
                       np.float32)
    return points, normals


def _context_box():
    box = trimesh.creation.box(extents=(3.0, 2.0, 5.0))
    box.apply_translation([2.0, -7.0, 2.5])
    return box


def _scores(case, epw_path, with_context, **keywords):
    from urbansolarcarver.envelope.carving import carve_with_sun_rays
    from urbansolarcarver.sun_and_sky.sun import sample_period
    from urbansolarcarver.rays.voxelization import voxelize
    points, normals = _mixed_points()
    context = {"blocking_mesh": _blocking([_context_box()])} if with_context else {}
    if case == "time-based":
        settings = _settings(mode="time-based", epw_path=str(epw_path), start_month=12, start_day=21,
                             start_hour=9, end_month=12, end_day=21, end_hour=15)
        grid, origin, extent, res = voxelize(_target(), settings, device=CPU)
        carved, _o, _d, counts = carve_with_sun_rays(grid, origin, extent, res, points, normals, settings,
                                                     sample_period(settings)[0], return_counts=True,
                                                     ray_batch_size=0, **context, **keywords)
        return np.concatenate([counts.astype(np.float64), carved.cpu().numpy().reshape(-1).astype(np.float64)])
    rays_per_patch = {"daylight-1": 1, "daylight-4": 4}[case]
    result = _sky(_settings(rays_per_patch=rays_per_patch), points, normals, **context, **keywords)
    return result.raw_voxel_scores


@pytest.mark.parametrize("with_context", [False, True], ids=["no context", "context box"])
@pytest.mark.parametrize("case", ["time-based", "daylight-1", "daylight-4"])
def test_without_obstacles_scores_are_bit_identical(case, with_context, example_epw_path):
    plain = _scores(case, example_epw_path, with_context)
    none = _scores(case, example_epw_path, with_context, obstacles=None)
    assert plain.sum() > 0
    assert np.array_equal(plain, none)


# ------------------------------------------------------------------ the sky modes
@pytest.mark.parametrize("rays_per_patch", [1, 4])
def test_an_obstacle_over_the_whole_sky_leaves_nothing_to_score(rays_per_patch):
    points, normals = _mixed_points()
    result = _sky(_settings(rays_per_patch=rays_per_patch), points, normals, obstacles=_table([WHOLE_SKY]))
    assert np.all(result.raw_voxel_scores == 0)
    drop = result.ray_drop
    assert drop.rays_total > 0
    assert drop.rays_behind_obstacles == drop.rays_total
    assert drop.rays_dropped == 0
    assert drop.weight_behind_obstacles == pytest.approx(drop.weight_total)
    assert drop.weight_behind_obstacles_share == pytest.approx(1.0)
    assert drop.test_points_fully_blocked == len(points)


def test_sub_rays_behind_an_obstacle_are_dropped_one_by_one():
    """An obstacle over the western half of one patch of the lowest band, 1 degree inside its edges: of the 4
    sub-rays each roof point traces toward that patch, only those behind the obstacle are dropped, the same ones
    the direction lookup finds behind it."""
    from urbansolarcarver.rays.ray_tracing import SkySubRays, sky_sub_ray_directions
    from urbansolarcarver.rays.sky_obstacles import behind_obstacles
    from urbansolarcarver.sun_and_sky.sky_patches import fetch_tregenza_patch_cells, tregenza_patch_cells
    patch = 7
    sin_low, sin_high, az_low, az_high = tregenza_patch_cells()[patch]
    bottom, top = np.degrees(np.arcsin(sin_low)) + 1.0, np.degrees(np.arcsin(sin_high)) - 1.0
    west, middle = np.degrees(az_low) + 1.0, np.degrees((az_low + az_high) / 2.0) - 1.0
    table = _table([_rectangle(west % 360.0, middle % 360.0, bottom, top)])
    num_points = 30
    points, normals = _roof_points(num_points)
    drop = _sky(_settings(rays_per_patch=4), points, normals, obstacles=table).ray_drop
    faced_of_patch = num_points * 4                       # a roof point faces every sub-ray
    assert drop.rays_total == num_points * 145 * 4
    assert 0 < drop.rays_behind_obstacles < faced_of_patch
    # The kernel finds behind the obstacle exactly the sub-rays the lookup does.
    point_ids = torch.arange(num_points).repeat_interleave(145)
    patch_ids = torch.arange(145).repeat(num_points)
    directions = sky_sub_ray_directions(point_ids, patch_ids, SkySubRays(2, fetch_tregenza_patch_cells(CPU)))
    assert drop.rays_behind_obstacles == int(behind_obstacles(table, directions).sum())
    assert drop.rays_dropped == 0


def _east_wall():
    """A context wall 10 m east of the point at the origin: it hides the eastern sky up to tan(alt) = sin(azimuth)."""
    wall = trimesh.creation.box(extents=(2.0, 400.0, 10.0))
    wall.apply_translation([11.0, 0.0, 5.0])
    return wall


def _well(centre):
    """Four context walls 2 m around *centre*, from 1 m below it to 4 m above: only the sky above about 55 degrees
    is open."""
    x, y, z = centre
    walls = []
    for offset, extents in (((2.25, 0.0), (0.5, 5.0, 5.0)), ((-2.25, 0.0), (0.5, 5.0, 5.0)),
                            ((0.0, 2.25), (5.0, 0.5, 5.0)), ((0.0, -2.25), (5.0, 0.5, 5.0))):
        wall = trimesh.creation.box(extents=extents)
        wall.apply_translation([x + offset[0], y + offset[1], z + 1.5])
        walls.append(wall)
    return trimesh.util.concatenate(walls)


@pytest.mark.parametrize("rays_per_patch", [1, 4])
def test_the_context_counts_only_what_the_obstacles_left(rays_per_patch):
    """The obstacle (bearings 60 to 120, up to 30 degrees) lies inside the wall's shadow, which reaches 40.9
    degrees there, so with both the wall drops what it dropped alone less what the obstacle took first."""
    settings = _settings(rays_per_patch=rays_per_patch)
    points = np.array([[0.0, 0.0, 0.0]], np.float32)
    normals = np.array([[0.0, 0.0, 1.0]], np.float32)
    table = _table([_rectangle(60, 120, 0, 30)])
    wall = _blocking([_east_wall()])
    wall_alone = _sky(settings, points, normals, blocking_mesh=wall).ray_drop
    obstacle_alone = _sky(settings, points, normals, obstacles=table).ray_drop
    both = _sky(settings, points, normals, blocking_mesh=wall, obstacles=table).ray_drop
    assert obstacle_alone.rays_behind_obstacles > 0 and obstacle_alone.rays_dropped == 0
    assert both.rays_total == wall_alone.rays_total == obstacle_alone.rays_total
    assert both.rays_behind_obstacles == obstacle_alone.rays_behind_obstacles
    assert both.rays_dropped == wall_alone.rays_dropped - obstacle_alone.rays_behind_obstacles
    assert both.weight_dropped == pytest.approx(wall_alone.weight_dropped - obstacle_alone.weight_behind_obstacles,
                                                abs=1e-9)
    assert both.weight_total == pytest.approx(wall_alone.weight_total)


@pytest.mark.parametrize("rays_per_patch", [1, 4])
def test_a_point_enclosed_by_walls_and_an_obstacle_is_fully_blocked(rays_per_patch):
    """Walls around a point hide its sky up to about 55 degrees and an obstacle hides the sky from 45 degrees up:
    neither alone blocks every ray of the point, both together do."""
    settings = _settings(rays_per_patch=rays_per_patch)
    points = np.array([[0.0, 40.0, 0.0]], np.float32)
    normals = np.array([[0.0, 0.0, 1.0]], np.float32)
    cap = {"name": "cap", "outlines": [[[0, 45], [120, 45], [240, 45], [360, 45], [360, 90], [240, 90], [120, 90],
                                        [0, 90]]]}
    table = _table([cap])
    well = _blocking([_well((0.0, 40.0, 0.0))])
    walls_alone = _sky(settings, points, normals, blocking_mesh=well).ray_drop
    obstacle_alone = _sky(settings, points, normals, obstacles=table).ray_drop
    both = _sky(settings, points, normals, blocking_mesh=well, obstacles=table).ray_drop
    assert walls_alone.test_points_fully_blocked == 0
    assert obstacle_alone.test_points_fully_blocked == 0
    assert both.test_points_fully_blocked == 1
    assert 0 < both.rays_behind_obstacles < both.rays_total
    assert both.rays_dropped + both.rays_behind_obstacles == both.rays_total


def test_view_cells_refuse_obstacles():
    from urbansolarcarver.envelope.carving import carve_with_sky_patch_rays
    from urbansolarcarver.settings.view_regions import ViewCells
    direction = np.array([1.0, 0.0, 0.0])
    half = np.radians(0.25)
    cells = ViewCells(cells=np.array([[-np.sin(half), np.sin(half), np.pi / 2 - half, np.pi / 2 + half]]),
                      centres=direction[None, :], weights=np.array([1.0]), region_of_cell=np.array([0], np.int32),
                      starts_at_m=np.array([0.0]), level_m=np.array([np.nan]))
    points, normals = np.zeros((1, 3), np.float32), np.array([[1.0, 0.0, 0.0]], np.float32)
    grid = torch.zeros((8, 8, 8), dtype=torch.uint8)
    with pytest.raises(ValueError, match="obstacles"):
        carve_with_sky_patch_rays(grid, np.zeros(3), 8.0, 8, points, normals, _settings(rays_per_patch=4), None,
                                  ray_batch_size=0, view_cells=cells, obstacles=_table([WHOLE_SKY]))


# ------------------------------------------------------------------ the sun
@pytest.mark.parametrize("north_deg", [0.0, 30.0])
def test_noon_sun_behind_a_south_obstacle_is_dropped_at_any_north(north_deg, example_epw_path):
    """On 21 December from 11:00 to 13:00 the sun stands between bearings 150 and 210: an obstacle over them
    drops every sun ray, whichever way the model's north points."""
    from urbansolarcarver.envelope.carving import carve_with_sun_rays
    from urbansolarcarver.sun_and_sky.sun import sample_period
    from urbansolarcarver.rays.voxelization import voxelize
    settings = _settings(mode="time-based", epw_path=str(example_epw_path), north_deg=north_deg, start_month=12,
                         start_day=21, start_hour=11, end_month=12, end_day=21, end_hour=13)
    points, normals = _roof_points(4)
    grid, origin, extent, res = voxelize(_target(), settings, device=CPU)
    table = _table([_rectangle(150, 210, 0, 90)], north_deg)
    carved, _o, _d, counts, drop = carve_with_sun_rays(
        grid, origin, extent, res, points, normals, settings, sample_period(settings)[0], return_counts=True,
        ray_batch_size=0, return_ray_drop=True, obstacles=table)
    assert drop.rays_total == len(points) * 3
    assert drop.rays_behind_obstacles == drop.rays_total
    assert drop.rays_dropped == 0
    assert drop.test_points_fully_blocked == len(points)
    assert counts.sum() == 0
    assert torch.equal(carved, grid)


def test_an_obstacle_away_from_the_sun_drops_no_sun_ray(example_epw_path):
    """The same sun with an obstacle in the north: no ray is dropped, and the RayDrop is still returned."""
    from urbansolarcarver.envelope.carving import carve_with_sun_rays
    from urbansolarcarver.sun_and_sky.sun import sample_period
    from urbansolarcarver.rays.voxelization import voxelize
    settings = _settings(mode="time-based", epw_path=str(example_epw_path), start_month=12, start_day=21,
                         start_hour=11, end_month=12, end_day=21, end_hour=13)
    points, normals = _roof_points(4)
    grid, origin, extent, res = voxelize(_target(), settings, device=CPU)
    *_, drop = carve_with_sun_rays(grid, origin, extent, res, points, normals, settings, sample_period(settings)[0],
                                   ray_batch_size=0, return_ray_drop=True, obstacles=_table([_rectangle(330, 390, 0, 90)]))
    assert drop.rays_total == len(points) * 3
    assert drop.rays_behind_obstacles == 0
    assert drop.weight_behind_obstacles_share == 0.0


# ------------------------------------------------------------------ the sums of the sub-ray kernel
def test_the_context_weight_is_never_below_zero():
    """On a GPU the blocked sums and the obstacle sums get the same weights through separate atomic adds, in
    different orders, so their difference can be 1 ulp below zero when the context blocks nothing."""
    from urbansolarcarver.rays.context_geometry import sub_ray_drop
    behind = 0.3
    blocked = float(np.nextafter(behind, 0.0))            # 1 ulp less than the obstacles' share
    rays = torch.tensor([4], dtype=torch.int32)
    weight = torch.tensor([1.0], dtype=torch.float64)

    nothing_from_context = sub_ray_drop(rays, torch.tensor([2], dtype=torch.int32), weight,
                                        torch.tensor([blocked], dtype=torch.float64),
                                        torch.tensor([2], dtype=torch.int32), torch.tensor([behind], dtype=torch.float64))
    assert nothing_from_context.rays_dropped == 0
    assert nothing_from_context.weight_dropped == 0.0
    assert nothing_from_context.weight_dropped_share == 0.0

    with_context = sub_ray_drop(rays, torch.tensor([3], dtype=torch.int32), weight,
                                torch.tensor([blocked], dtype=torch.float64),
                                torch.tensor([2], dtype=torch.int32), torch.tensor([behind], dtype=torch.float64))
    assert with_context.rays_dropped == 1
    assert with_context.weight_dropped == 0.0

    real = sub_ray_drop(rays, torch.tensor([3], dtype=torch.int32), weight, torch.tensor([0.5], dtype=torch.float64),
                        torch.tensor([2], dtype=torch.int32), torch.tensor([behind], dtype=torch.float64))
    assert real.weight_dropped == pytest.approx(0.2)
