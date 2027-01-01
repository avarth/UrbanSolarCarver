"""Measure the sun or sky that reaches each test point past a building.

Makes the rays as preprocessing.py does, traces them through a voxel grid, and
adds up the weights of the open and the blocked rays at each test point. Compare
the results for the maximum volume and for the envelope to see what the carving
gains.

Only the building in the grid blocks rays here. The context, the terrain and far
obstacles do not, unlike in preprocessing.py and performance_measure.py.

The Background of carving.py explains test point, sub-ray, skin and the other
terms.
"""
from typing import NamedTuple

import numpy as np
import torch

from .carving import (
    _resolve_batch_size, _run_batches, _validate_cubic_resolution, sky_patch_ray_set, sun_ray_set,
)
from ..compute_device import resolve_compute_device
from ..settings.mode_registry import MODES, MODES_NEEDING_PERIOD
from ..rays.ray_tracing import trace_point_access_dda
from ..settings.stage_settings import PreprocessingSettings
from ..sun_and_sky.sun import sample_period
from ..rays.warp_kernels import require_dda_backend


class PointAccessResult(NamedTuple):
    """Weight of the open and of the blocked rays at each test point.

    Attributes
    ----------
    test_point_accessible_weight : (P,) float64 array
        Sum of the weights of the open rays: those that the building does not
        block.
    test_point_blocked_weight : (P,) float64 array
        Sum of the weights of the blocked rays.
    weight_unit : str
        Unit of both sums: that of the mode's weights, or "h" for time-based.
    """
    test_point_accessible_weight: np.ndarray
    test_point_blocked_weight: np.ndarray
    weight_unit: str


def test_point_access_evaluation(
    occupancy,
    grid_origin,
    grid_extent,
    grid_resolution,
    sample_points,
    sample_normals,
    settings: PreprocessingSettings,
    point_weights: "np.ndarray | None" = None,
    *,
    max_volume=None,
    device=None,
    ray_batch_size: int = 0,
) -> PointAccessResult:
    """Return the weight of the open and the blocked rays at each test point.

    P is the number of test points, and X, Y and Z are the voxels per axis.

    Parameters
    ----------
    occupancy : (X, Y, Z) tensor or array
        Building to evaluate, nonzero where occupied: the maximum volume, or an
        envelope in the same grid.
    grid_origin : sequence of 3 float
        Lowest corner of the grid in metres, in the frame of `sample_points`.
    grid_extent : float
        Length of an edge of the grid in metres.
    grid_resolution : int or tuple of 3 int
        Voxels per axis. The three numbers must be equal.
    sample_points, sample_normals : (P, 3) arrays
        Test points and their normals, pointing outwards. A normal must have
        length 1, which is not checked.
    settings : PreprocessingSettings
        Settings of the preprocessing run, such as the mode, the analysis period
        and the ray length.
    point_weights : (P,) array, optional
        Weight of each test point, as from `edge_taper`. Not used by time-based.
    max_volume : (X, Y, Z) tensor or array, optional
        Needed if `occupancy` is an envelope. A skin voxel blocks no ray if
        there is mass behind it in the maximum volume. If this mass is carved
        and `max_volume` is missing, the voxel would block the rays of its own
        test surface. None means `occupancy`.
    device : torch.device or str, optional
        Device for the rays. None means that of `occupancy`. If that is an
        array, `resolve_compute_device` chooses.
    ray_batch_size : int
        Rays per batch, or sub-rays if each ray is divided. 0 means automatic.

    Returns
    -------
    PointAccessResult

    Raises
    ------
    ValueError
        If the mode is tilted_plane, which has no rays to the sun or sky, or
        view, which `ViewMeasure` measures. Also if the grid is not a cube.
    WarpBackendUnavailableError
        If Warp, the library that traces the rays, cannot run on the device.

    Notes
    -----
    The weight of a ray is:

        sky modes    patch weight * point weight, and for irradiance and benefit
                     also * cosine of the angle to the surface normal
        time-based   1 / sun_steps_per_hour, in hours

    Sub-rays share the weight of their patch. Rays that the test surface does
    not face are not counted. A voxel blocks a ray by the same rule as in the
    scoring (see `surface_normals` in `trace_and_score_dda`).
    """
    mode = settings.mode
    if mode == "tilted_plane":
        raise ValueError("test_point_access_evaluation: tilted_plane traces planes, not sun or sky rays")
    if mode == "view":
        raise ValueError("test_point_access_evaluation: the view mode traces view cells, not sun or sky rays; "
                         "measure the view kept with view_measure.ViewMeasure (the view_measure.npz of preprocessing)")
    if device is None:
        device = occupancy.device if isinstance(occupancy, torch.Tensor) else resolve_compute_device("auto")
    device = resolve_compute_device(device)
    require_dda_backend(device)
    _validate_cubic_resolution(grid_resolution, "test_point_access_evaluation")
    res = int(grid_resolution if isinstance(grid_resolution, int) else grid_resolution[0])
    occ = occupancy if isinstance(occupancy, torch.Tensor) else torch.from_numpy(np.asarray(occupancy))
    occ = (occ.to(device).reshape(-1) != 0).to(torch.uint8).contiguous()
    skin_occ = None
    if max_volume is not None:
        skin_occ = max_volume if isinstance(max_volume, torch.Tensor) else torch.from_numpy(np.asarray(max_volume))
        skin_occ = (skin_occ.to(device).reshape(-1) != 0).to(torch.uint8).contiguous()
    num_points = len(sample_points)
    access = torch.zeros(2 * num_points, dtype=torch.float64, device=device)

    datetimes, hoys = [], []
    if mode in MODES_NEEDING_PERIOD:
        steps = settings.sun_steps_per_hour if mode == "time-based" else 1
        datetimes, hoys = sample_period(settings, steps_per_hour=steps)

    # Of the modes with rays, only time-based counts violations.
    if MODES[mode].score_kind == "violation_count":
        rays = sun_ray_set(device, sample_points, sample_normals, settings, datetimes)
        if rays is None:
            return PointAccessResult(np.zeros(num_points), np.zeros(num_points), "h")
        origins, directions, point_ids, normals = rays
        patch_ids = torch.zeros(origins.shape[0], dtype=torch.int32, device=device)
        patch_weights = torch.tensor([1.0 / settings.sun_steps_per_hour], dtype=torch.float32, device=device)
        pw, unit, sub_rays, incidence = None, "h", None, False
    else:
        rays = sky_patch_ray_set(device, sample_points, sample_normals, settings, hoys, point_weights)
        origins, directions, patch_ids, point_ids = rays.origins, rays.directions, rays.patch_ids, rays.point_ids
        normals, pw, patch_weights = rays.surface_normals, rays.point_weights, rays.patch_weights
        unit, sub_rays, incidence = MODES[mode].weight_unit, rays.sub_rays, rays.incidence

    min_corner = (float(grid_origin[0]), float(grid_origin[1]), float(grid_origin[2]))
    total_rays = origins.shape[0]
    per_ray = 1 if sub_rays is None else sub_rays.count
    batch_size = max(1, _resolve_batch_size(device, ray_batch_size=ray_batch_size) // per_ray)
    batch_ranges = [(start, min(start + batch_size, total_rays)) for start in range(0, total_rays, batch_size)]

    def _access_batch(start, end, buf):
        trace_point_access_dda(
            min_corner, float(grid_extent), res, origins[start:end], directions[start:end],
            patch_ids[start:end], patch_weights, buf, float(settings.ray_length), occ,
            point_ids[start:end], point_weights=pw, surface_normals=normals, skin_occupancy=skin_occ,
            sub_rays=sub_rays, incidence=incidence,
        )

    with torch.no_grad():
        _run_batches(batch_ranges, _access_batch, access, device, parallel=True)
    if device.type == "cuda":
        torch.cuda.synchronize()
    access = access.cpu().numpy()
    return PointAccessResult(access[:num_points], access[num_points:], unit)


# The name starts with "test_", so pytest would run this function as a test in
# every test file that imports it.
test_point_access_evaluation.__test__ = False
