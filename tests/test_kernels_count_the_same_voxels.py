"""The grid kernels take the same voxels of a ray into account: those of a reference written in NumPy.

A voxel counts when it lies wholly in front of the ray's test surface. A voxel that the surface's plane crosses counts
when it is occupied and the voxel behind it is empty or outside the grid. Every ray is traced by itself, so the voxels
that a kernel took are read from its result.
"""
import numpy as np
import pytest
import torch
import warp as wp

from urbansolarcarver.rays.ray_tracing import (
    follow_mass_behind_skin_dda, trace_and_count_dda, trace_and_score_dda, trace_min_bin_dda, trace_point_access_dda,
)
from urbansolarcarver.rays.warp_kernels import _dda_init, _dda_step

RESOLUTION = 12
CELL = 1.5
CORNER = (-4.0, 3.0, 1.0)
GRID = (CORNER, RESOLUTION * CELL, RESOLUTION)
LENGTH = 40.0
RAY_COUNT = 40
BIN_COUNT = 6


def random_rays():
    """Test points in the grid, the unit normals of their surfaces, and a direction that each surface faces."""
    generator = np.random.default_rng(3)
    origins = generator.uniform(3.0, 15.0, (RAY_COUNT, 3)) + CORNER
    normals = generator.normal(size=(RAY_COUNT, 3))
    normals[::3] = (0.0, -1.0, 0.0)
    normals /= np.linalg.norm(normals, axis=1, keepdims=True)
    directions = generator.normal(size=(RAY_COUNT, 3))
    directions *= np.sign((directions * normals).sum(axis=1, keepdims=True))
    directions /= np.linalg.norm(directions, axis=1, keepdims=True)
    occupancy = generator.random((RESOLUTION,) * 3) < 0.6
    bins = generator.integers(0, BIN_COUNT + 1, (RESOLUTION,) * 3)
    return origins, normals, directions, occupancy, bins


def centre(voxel):
    return np.asarray(CORNER) + (np.asarray(voxel) + 0.5) * CELL


def voxel_behind(voxel, origin, normal, half_extent):
    """The first voxel, at most three steps of one cell against the normal, that lies wholly behind the plane."""
    for step in (1, 2, 3):
        behind = np.floor((centre(voxel) - step * CELL * normal - CORNER) / CELL).astype(int)
        if normal @ (centre(behind) - origin) <= -half_extent:
            break
    return tuple(behind) if ((behind >= 0) & (behind < RESOLUTION)).all() else None


def reference(visited, origin, normal, occupancy):
    """The visited voxels that count, and the skin voxels with occupied mass behind them."""
    half_extent = 0.5 * CELL * np.abs(normal).sum()
    counting, own_skin = set(), {}
    for voxel in map(tuple, np.argwhere(visited)):
        distance = normal @ (centre(voxel) - origin)
        if distance > half_extent:
            counting.add(voxel)
        elif distance > -half_extent and occupancy[voxel]:
            behind = voxel_behind(voxel, origin, normal, half_extent)
            if behind is None or not occupancy[behind]:
                counting.add(voxel)
            else:
                own_skin[voxel] = behind
    return counting, own_skin


def voxels_of(volume):
    return set(map(tuple, np.argwhere(volume.numpy().reshape((RESOLUTION,) * 3))))


def test_every_kernel_takes_the_voxels_of_the_reference():
    origins, normals, directions, occupancy, bins = random_rays()
    volume_size = RESOLUTION ** 3
    full, bin_grid = torch.tensor(occupancy.ravel()), torch.tensor(bins.ravel(), dtype=torch.int32)
    values = torch.arange(1, volume_size + 1, dtype=torch.float32)
    weight, one_point = torch.tensor([2.0]), torch.zeros(1, dtype=torch.int32)
    seen_skin = seen_own_skin = 0
    for origin, normal, direction in zip(origins, normals, directions):
        ray = (torch.tensor(origin[None], dtype=torch.float32), torch.tensor(direction[None], dtype=torch.float32))
        surface = {"point_ids": one_point, "surface_normals": torch.tensor(normal[None], dtype=torch.float32)}

        visited = torch.zeros(volume_size, dtype=torch.int32)
        trace_and_count_dda(*GRID, *ray, visited, LENGTH)
        visited = visited.numpy().reshape((RESOLUTION,) * 3)
        counting, own_skin = reference(visited, origin, normal, occupancy)
        seen_skin += sum(normal @ (centre(voxel) - origin) <= 0.5 * CELL * np.abs(normal).sum() for voxel in counting)
        seen_own_skin += len(own_skin)

        counts = torch.zeros(volume_size, dtype=torch.int32)
        trace_and_count_dda(*GRID, *ray, counts, LENGTH, occupancy=full, **surface)
        assert voxels_of(counts) == counting

        maxima = torch.zeros(volume_size)
        for options in ({}, {"point_weights": torch.tensor([0.5])}, {"max_values": maxima, "point_values": torch.tensor([7.0])}):
            scores = torch.zeros(volume_size)
            trace_and_score_dda(*GRID, *ray, one_point, weight, scores, LENGTH, occupancy=full, **surface, **options)
            assert voxels_of(scores) == counting
        assert voxels_of(maxima) == counting

        access = torch.zeros(2, dtype=torch.float64)
        trace_point_access_dda(*GRID, *ray, one_point, weight, access, LENGTH, full, **surface)
        blocked = any(occupancy[voxel] for voxel in counting)
        assert access.tolist() == ([0.0, 2.0] if blocked else [2.0, 0.0])

        histogram = torch.zeros(BIN_COUNT + 2, dtype=torch.float64)
        trace_min_bin_dda(*GRID, *ray, one_point, weight, histogram, LENGTH, bin_grid, BIN_COUNT, skin_occupancy=full, **surface)
        smallest = min((bins[voxel] for voxel in counting), default=BIN_COUNT)
        assert histogram.nonzero().flatten().tolist() == ([smallest, BIN_COUNT + 1] if smallest == BIN_COUNT else [smallest])

        raised = follow_mass_behind_skin_dda(*GRID, *ray, one_point, surface["surface_normals"], full, values, LENGTH)
        expected = values.numpy().reshape((RESOLUTION,) * 3).copy()
        for voxel, behind in own_skin.items():
            expected[voxel] = max(expected[voxel], expected[behind])
        assert np.array_equal(raised.numpy().reshape((RESOLUTION,) * 3), expected)
    assert seen_skin > 10 and seen_own_skin > 10


@wp.kernel(enable_backward=False)
def _count_visits(
    origins: wp.array(dtype=wp.vec3), directions: wp.array(dtype=wp.vec3), grid_origin: wp.vec3, cell_size: float,
    resolution: int, visits: wp.array(dtype=wp.int32),     # out: voxels visited, of them outside the grid, rays cut short
):
    ray = wp.tid()
    state = _dda_init(origins[ray], directions[ray], grid_origin, cell_size, resolution, 100.0)
    for _step in range(3 * resolution):
        if state.active == 0:
            return
        wp.atomic_add(visits, 0, 1)
        if (wp.min(state.vx, wp.min(state.vy, state.vz)) < 0
                or wp.max(state.vx, wp.max(state.vy, state.vz)) >= resolution):
            wp.atomic_add(visits, 1, 1)
        state = _dda_step(state, resolution, 100.0)
    if state.active == 1:
        wp.atomic_add(visits, 2, 1)


@pytest.mark.slow
def test_a_ray_visits_no_voxel_outside_the_grid():
    """The kernels read and write their grids at every visited voxel without testing its index."""
    generator = np.random.default_rng(5)
    count = 200_000
    origins = generator.uniform(-10.0, 28.0, (count, 3))
    origins[::4] = np.round(origins[::4] / CELL) * CELL        # on the faces and corners of voxels
    directions = generator.normal(size=(count, 3))
    directions[1::4, 0] = 0.0
    directions[2::4] = np.sign(directions[2::4])
    directions /= np.linalg.norm(directions, axis=1, keepdims=True)
    visits = wp.zeros(3, dtype=wp.int32, device="cpu")
    wp.launch(_count_visits, dim=count, device="cpu", inputs=[
        wp.array(origins, dtype=wp.vec3, device="cpu"), wp.array(directions, dtype=wp.vec3, device="cpu"),
        wp.vec3(0.0, 0.0, 0.0), CELL, RESOLUTION, visits])
    visited, outside, cut_short = visits.numpy()
    assert visited > count and outside == 0 and cut_short == 0
