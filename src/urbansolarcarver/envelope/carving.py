"""Find how much sun, sky or view each voxel of the grid blocks.

Each carver traces rays from the test points through the voxel grid and adds up
what crosses every voxel. A threshold is applied to these sums later, so a new
threshold needs no new rays. The carvers for the sun and for planes also return
the grid without the voxels whose count is above 0.

Contents
--------
- Carvers: `carve_with_sun_rays` counts rays to positions of the sun,
  `carve_with_sky_patch_rays` adds up weighted rays to the sky or to a view, and
  `carve_with_planes` removes everything above planes that rise from the test
  surfaces at a given angle above the horizontal.
- Ray sets: `sun_ray_set`, `sky_patch_ray_set`, `tregenza_rays` and
  `view_cell_ray_set`.
- Blocked rays: `drop_blocked_patch_rays` and `_drop_blocked_by_length` find the
  rays that the surroundings block.
- Tracing: `_run_batches` traces the rays in batches, for `_count_ray_hits` and
  `_score_rays`.

Conventions
-----------
Lengths are in metres. All coordinates of a call are in one frame, usually the
local frame of preprocessing.py. Shapes are given with P for test points, R for
rays, V for sky patches and res for voxels per axis. In the view mode, V stands
for the view cells, or for the samples on the view targets (see Background).

The carvers raise `WarpBackendUnavailableError` if Warp, the library that traces
the rays, cannot run on the device of the voxel grid. Counts are the same in
every run. Scores can differ in their last digits, because the order of the
additions can vary.

Background
----------
The maximum volume is the largest building volume allowed on the site, given as
a mesh. A grid divides this volume and the space around it into equal cubes, the
voxels. The voxels inside the volume are occupied. Voxels below the terrain are
first taken out of the maximum volume. So are the vertical columns of voxels in
which the context stands. The context is the existing buildings and large trees
that remain. The terrain is the surface of the ground.

A test surface is a flat surface whose sun, sky or view is protected, such as a
facade, a window or a public square. A test point is a point on a test surface
from which rays are traced to the sun, the sky or the view. A voxel can block
the rays that cross it, if it is built. The score of a voxel is the number of
these rays, or the sum of their weights.

The setting `mode` says what is protected, such as sun hours, irradiance,
daylight or a view. The sky is divided into 145 patches. Each has a weight, such
as the solar energy that comes from it (see `get_weights`). One ray to the
centre of each patch leaves gaps of 11 to 14 degrees. N sub-rays can therefore
take its place. They go to different places in the patch and share its weight.

The view mode protects a view in place of the sun or sky. A view region is a
range of directions that the user draws, such as the directions towards the sea.
It is divided into small view cells. A view target is an object to keep in view,
such as a monument, given as a mesh. Samples are points on its surface. The
parameters `sample_points` and `sample_normals` are not samples in this sense:
they describe the test points.

The skin is the layer of voxels that the plane of a test surface cuts. If the
surface is a facade of the maximum volume, these are the outer voxels of its own
building. They would block every ray that starts at the facade, so they are not
counted. The skin is corrected afterwards: a skin voxel that a ray crosses gets
the count or score of the voxel behind it, if that is larger. Otherwise the skin
would stay when that mass is carved. An occupied skin voxel with no mass behind
it belongs to something else than the building of the test surface, so it is
counted.

The surroundings are everything that blocks a ray whatever is built on the site:
the context, the terrain and, for the sun and sky, far obstacles such as
mountains. For a view, they also include the land in front of a view region, and
the view targets themselves. The sun, sky or view that they block is lost in any
case. The blocked rays are therefore left out and add nothing to any voxel.
"""

import math
import os
import queue
import threading
import torch
import numpy as np

from .scoring import get_weights
from ..settings.mode_registry import MODES
from ..settings.stage_settings import PreprocessingSettings
from ..sun_and_sky.sky_patches import fetch_tregenza_patch_cells, fetch_tregenza_patch_directions, patch_facing_margin
from ..settings.site_location import site_of
from ..sun_and_sky.sun import get_sun_vectors
from ..run_context import active_context, report_issue, report_progress
from ..rays.ray_tracing import (
    SkySubRays, generate_sun_rays, generate_sky_patch_rays, trace_and_count_dda, trace_and_score_dda,
    follow_mass_behind_skin_dda, auto_batch_size, sky_sub_ray_directions, mesh_blocks_rays, mesh_blocks_sky_sub_rays,
)
from ..rays.warp_kernels import require_dda_backend
from ..rays.context_geometry import BlockingMesh, RayDrop, drop_blocked_rays, sub_ray_drop
from ..rays.sky_obstacles import ObstacleTable
from ..settings.view_regions import ViewCells, ray_side
from typing import TYPE_CHECKING, NamedTuple, Sequence

if TYPE_CHECKING:
    # view_targets.py imports this module. An import at run time here would be
    # circular, so the functions that need it import it when they are called.
    from .view_targets import TargetSamples

# The view mode traces its rays in parts, so that they fit in memory. This is
# the largest number of rays in a part.
VIEW_RAYS_PER_PART = 20_000_000
# Value in `view_heights` for a voxel that no sight line crosses. Real heights
# are 0 or more, because they are measured from the lowest test point.
VIEW_HEIGHT_NONE = -1.0
# Distance in metres from a test point to the start of its ray, when the program
# tests what blocks the rays to targets. See `mesh_blocks_rays`.
_TARGET_TEST_ORIGIN_OFFSET_M = 0.01


class SkyPatchCarvingResult(NamedTuple):
    """Score of each voxel, with the rays and weights that gave it.

    The fields that begin with `view_` are None except in the view mode. A part
    is a range of view cells, or of samples on the view targets, whose rays are
    in memory together. The skin is corrected in `raw_voxel_scores` and
    `view_heights`.

    Attributes
    ----------
    ray_origins, ray_directions : (R, 3) arrays or None
        Start and direction of each traced ray, or of each traced sub-ray if the
        rays are divided. None without `return_rays`.
    raw_voxel_scores : (res**3,) float32 array
        Score of each voxel. It is a sum over test points and not yet multiplied
        by the area that a test point stands for.
    patch_weights : (V,) array
        Weight of each sky patch, view cell or sample.
    ray_drop : RayDrop or None
        Number and weight of the rays that the surroundings block. None if there
        was nothing to test against.
    view_parts : list of tuple of int or None
        First index of each part, and the index after its last.
    view_skip_bits : list of (array or None) or None
        For each part, 1 for every ray or sub-ray that was not traced, packed
        with `np.packbits`. An entry is None if nothing was tested.
    view_sub_rays : list of int or None
        Number of sub-rays in each part, which is needed to unpack
        `view_skip_bits`. With view targets it is the number of rays, which are
        not divided.
    view_heights : (res**3,) float32 array or None
        Height of the highest test point with a sight line through the voxel. It
        is measured from the lowest test point. `VIEW_HEIGHT_NONE` if there is
        no such line.
    """
    ray_origins: "np.ndarray | None"
    ray_directions: "np.ndarray | None"
    raw_voxel_scores: np.ndarray
    patch_weights: np.ndarray
    ray_drop: "RayDrop | None" = None
    view_parts: "list[tuple[int, int]] | None" = None
    view_skip_bits: "list[np.ndarray | None] | None" = None
    view_sub_rays: "list[int] | None" = None
    view_heights: "np.ndarray | None" = None


def _resolve_batch_size(device, *, ray_batch_size: int) -> int:
    """Return the number of rays per batch, where 0 means automatic."""
    if ray_batch_size > 0:
        return int(ray_batch_size)
    return auto_batch_size(device)


def _validate_cubic_resolution(grid_resolution, func_name: str):
    """Raise an error if `grid_resolution` does not describe a cube.

    Parameters
    ----------
    grid_resolution : int, or tuple or list of 3 int
        Voxels per axis. NumPy integers and arrays are refused.
    func_name : str
        Name of the calling function, for the error message.
    """
    if isinstance(grid_resolution, int):
        return
    if (
        isinstance(grid_resolution, (tuple, list))
        and len(grid_resolution) == 3
        and grid_resolution[0] == grid_resolution[1] == grid_resolution[2]
    ):
        return
    raise ValueError(
        f"{func_name}: expected cubic grid_resolution (int or 3-tuple of equal ints), "
        f"got {grid_resolution}"
    )

      

def _follow_mass_behind_skin(values, min_corner, scale, res,
                             origins, directions, point_ids, surface_normals,
                             occupancy, ray_length, patch_ids=None, sub_rays=None, skip=None, ray_lengths=None):
    """Return `values` with the skin corrected.

    See `follow_mass_behind_skin_dda`.
    """
    return follow_mass_behind_skin_dda(
        min_corner, scale, res, origins, directions, point_ids,
        surface_normals, occupancy, values, ray_length,
        patch_ids=patch_ids, sub_rays=sub_rays, skip=skip, ray_lengths=ray_lengths,
    )


# 1 GiB for the buffers of all threads together.
_CPU_BUFFER_BUDGET_BYTES = 1 << 30


def _run_batches(batch_ranges, launch, out, device, parallel: bool, progress=None) -> None:
    """Trace all rays in batches and add the results to `out`.

    On the CPU, Warp runs each launch on one core. Up to four threads therefore
    trace different batches at the same time. Warp's additions are not safe if
    two threads change the same array, so each thread fills its own buffer. The
    buffers are added at the end.

    Parameters
    ----------
    batch_ranges : list of tuple of int
        First ray of each batch, and the ray after its last.
    launch : callable
        Called as `launch(start, end, buffer)`. Must add its results to
        `buffer`.
    out : tensor
        Changed in place.
    device : torch.device
    parallel : bool
        Whether threads may be used on the CPU. Give False if results cannot be
        combined by addition.
    progress : callable, optional
        Called as `progress(done, total)` after each batch, with numbers of
        batches and always from the calling thread. None reports to the active
        run.

    Raises
    ------
    RunCancelled
        If the active run is cancelled. This is checked before each batch.
    """
    # Read here, because the worker threads do not see the active run.
    context = active_context()
    total = len(batch_ranges)
    notify = progress if progress is not None else report_progress

    def run_in_order(ranges, buffer, done):
        for start, end in ranges:
            if context is not None:
                context.raise_if_cancelled()
            launch(start, end, buffer)
            done += 1
            notify(done, total)
        return done

    if not parallel or device.type != "cpu" or total < 2:
        run_in_order(batch_ranges, out, 0)
        return

    # The first batch runs alone, so that Warp compiles the kernel once and not
    # in several threads at the same time.
    done = run_in_order(batch_ranges[:1], out, 0)
    rest = batch_ranges[1:]
    buffer_bytes = out.numel() * out.element_size()
    n_workers = min(4, os.cpu_count() or 1, len(rest),
                    max(1, _CPU_BUFFER_BUDGET_BYTES // max(buffer_bytes, 1)))
    if n_workers < 2:
        run_in_order(rest, out, done)
        return

    from concurrent.futures import ThreadPoolExecutor
    buffers = [torch.zeros_like(out) for _ in range(n_workers)]
    chunks = [rest[i::n_workers] for i in range(n_workers)]
    finished_batches = queue.Queue()
    stop_workers = threading.Event()

    def _work(i):
        try:
            for start, end in chunks[i]:
                if stop_workers.is_set():
                    return
                if context is not None:
                    context.raise_if_cancelled()
                launch(start, end, buffers[i])
                finished_batches.put(1)
        except BaseException:
            stop_workers.set()
            raise

    with ThreadPoolExecutor(max_workers=n_workers) as pool:
        futures = [pool.submit(_work, i) for i in range(n_workers)]
        try:
            while done < total:
                try:
                    finished_batches.get(timeout=0.05)
                except queue.Empty:
                    if all(future.done() for future in futures):
                        # All workers have ended. One has stopped early, or the
                        # last batches were finished just now.
                        break
                    continue
                done += 1
                notify(done, total)
        except BaseException:
            # Without this, an error in `progress` would leave the workers
            # running.
            stop_workers.set()
            raise
        # The loop above can end just before the last batches are reported.
        while True:
            try:
                finished_batches.get_nowait()
            except queue.Empty:
                break
            done += 1
            notify(done, total)
    for future in futures:
        future.result()
    for buf in buffers:
        out += buf


def _count_ray_hits(voxel_grid, min_corner, scale, res, origins, directions,
                    settings: PreprocessingSettings, point_ids, surface_normals, occupancy,
                    *, ray_batch_size: int):
    """Count the rays that cross each voxel.

    Parameters
    ----------
    voxel_grid : tensor
        Only its size and device are used.
    point_ids : (R,) tensor
        Test point of each ray, as a row of `surface_normals`.
    occupancy : (res**3,) uint8 tensor
        The `skin_occupancy` of `carve_with_sun_rays`, as a flat tensor.

    Returns
    -------
    (res**3,) int32 tensor
        The skin is not yet corrected, see `_follow_mass_behind_skin`.
    """
    device = voxel_grid.device
    counts = torch.zeros(voxel_grid.numel(), dtype=torch.int32, device=device)
    batch_size = _resolve_batch_size(device, ray_batch_size=ray_batch_size)
    batch_ranges = [
        (start, min(start + batch_size, origins.shape[0]))
        for start in range(0, origins.shape[0], batch_size)
    ]

    def _count_batch(start, end, buf):
        trace_and_count_dda(
            min_corner, scale, res,
            origins[start:end], directions[start:end],
            buf, float(settings.ray_length),
            point_ids=point_ids[start:end], surface_normals=surface_normals,
            occupancy=occupancy,
        )

    _run_batches(batch_ranges, _count_batch, counts, device, parallel=True)
    # Warp has its own queue of work on the graphics card. PyTorch must wait
    # until that is finished.
    if device.type == "cuda":
        torch.cuda.synchronize()
    return counts

def _occupancy_flat(voxel_grid) -> torch.Tensor:
    """Return a grid as a flat uint8 tensor, 1 where occupied."""
    return (voxel_grid.reshape(-1) != 0).to(torch.uint8).contiguous()


def _carve_by_counts(voxel_grid, counts) -> torch.Tensor:
    """Return the grid without the voxels whose count is above 0."""
    keep = counts.view_as(voxel_grid) == 0
    return (voxel_grid.bool() & keep).to(voxel_grid.dtype)


class SunRaySet(NamedTuple):
    """Rays from the test points to the sun.

    Attributes
    ----------
    origins, directions : (R, 3) tensors
        Start of each ray, and unit vector towards the sun.
    point_ids : (R,) tensor
        Test point of each ray.
    surface_normals : (P, 3) float32 tensor
        Normal of each test point.
    """
    origins: torch.Tensor
    directions: torch.Tensor
    point_ids: torch.Tensor
    surface_normals: torch.Tensor


def sun_ray_set(device, sample_points, sample_normals, settings: PreprocessingSettings,
                datetimes) -> "SunRaySet | None":
    """Make a ray from each test point to each sun position its surface faces.

    Parameters
    ----------
    sample_points, sample_normals : (P, 3) arrays or tensors
        Test points and their normals, pointing outwards.
    settings : PreprocessingSettings
        Gives the location, the north, `time_basis`, and `min_altitude` in
        degrees.
    datetimes : sequence of ladybug DateTime
        As in `carve_with_sun_rays`.

    Returns
    -------
    SunRaySet or None
        None if the sun is never above `min_altitude`, with the issue
        `no_sun_vectors`. If no test surface faces the sun, the set has no rays.

    Raises
    ------
    ValueError
        If `datetimes` is empty, or if the settings give neither a location nor
        a weather file.
    """
    sun_dirs = get_sun_vectors(
        settings.epw_path, datetimes, settings.min_altitude,
        north_deg=settings.north_deg, time_basis=settings.time_basis, site=site_of(settings),
    )
    if isinstance(sun_dirs, torch.Tensor):
        sun_arr = sun_dirs.clone().detach().to(device)
    else:
        sun_arr = torch.as_tensor(sun_dirs, dtype=torch.float32, device=device)
    if sun_arr.numel() == 0:
        report_issue(
            "no_sun_vectors",
            f"The sun is never above {settings.min_altitude:g}° at the given times, so there are no rays to it.",
        )
        return None
    sun_arr = sun_arr / (sun_arr.norm(dim=1, keepdim=True) + 1e-9)

    normals_np = (sample_normals.detach().cpu().numpy()
                  if isinstance(sample_normals, torch.Tensor) else np.asarray(sample_normals))
    points_np = (sample_points.detach().cpu().numpy()
                 if isinstance(sample_points, torch.Tensor) else np.asarray(sample_points))
    origins, directions, point_idx = generate_sun_rays(
        points_np, normals_np, sun_arr.cpu().numpy(), device,
        return_point_idx=True,
    )
    surface_normals = torch.as_tensor(normals_np, dtype=torch.float32, device=device)
    return SunRaySet(origins, directions, point_idx, surface_normals)


class SkyPatchRaySet(NamedTuple):
    """Rays from the test points to sky patches, view cells or view targets.

    Attributes
    ----------
    origins, directions : (R, 3) tensors
        Start of each ray, and unit vector to the centre of its patch or cell,
        or to a place near its sample. All rays to one sample would otherwise
        meet in one point.
    patch_ids : (R,) tensor
        Patch, cell or sample of each ray, as an index of `patch_weights`.
    point_ids : (R,) int32 tensor
        Test point of each ray.
    surface_normals : (P, 3) float32 tensor
        Normal of each test point.
    point_weights : (P,) tensor or None
        As in `carve_with_sky_patch_rays`.
    patch_weights : (V,) tensor
        Weight of each patch, cell or sample.
    sub_rays : SkySubRays or None
        Division of the rays into sub-rays. None if each ray is traced as it is.
    incidence : bool
        Whether the weight of a ray is multiplied by the cosine of incidence.
    lengths : (R,) float32 tensor or None
        Length of each ray. None if all have the length in the settings.
    """
    origins: torch.Tensor
    directions: torch.Tensor
    patch_ids: torch.Tensor
    point_ids: torch.Tensor
    surface_normals: torch.Tensor
    point_weights: "torch.Tensor | None"
    patch_weights: torch.Tensor
    sub_rays: "SkySubRays | None" = None
    incidence: bool = False
    lengths: "torch.Tensor | None" = None


def _without_zero_weight_points(device, sample_points, point_weights, ray_origins, ray_directions, patch_ids,
                                point_idx):
    """Return the rays without those of test points with weight 0.

    Returns
    -------
    tuple
        The four ray tensors, then `point_weights` as a tensor or None.

    Raises
    ------
    ValueError
        If `point_weights` does not have one entry per test point.
    """
    if point_weights is None:
        return ray_origins, ray_directions, patch_ids, point_idx, None
    pw_t = torch.as_tensor(point_weights, dtype=torch.float32, device=device)
    n_pts = sample_points.shape[0]
    if pw_t.numel() != n_pts:
        raise ValueError(
            f"carve_with_sky_patch_rays: point_weights length "
            f"{pw_t.numel()} does not match sample_points ({n_pts})"
        )
    keep = pw_t[point_idx] > 0.0
    if not bool(keep.all()):
        ray_origins = ray_origins[keep]
        ray_directions = ray_directions[keep]
        patch_ids = patch_ids[keep]
        point_idx = point_idx[keep]
    return ray_origins, ray_directions, patch_ids, point_idx, pw_t


def view_cell_ray_set(device, sample_points, sample_normals, view_cells: ViewCells,
                      cell_range: "tuple[int, int]", rays_per_patch: int, point_weights=None) -> SkyPatchRaySet:
    """Make the rays from the test points to a range of the view cells.

    A ray is made for each cell that is at least partly in front of the test
    surface. The check uses the size of the largest cell for all cells, so a few
    cells behind the surface get a ray too. Their sub-rays are not traced.

    Parameters
    ----------
    sample_points, sample_normals : (P, 3) arrays
        Test points and their normals. A normal of zero stands for a person, who
        can look in every direction.
    view_cells : ViewCells
        All cells of the view regions.
    cell_range : tuple of int
        First cell, and the cell after the last.
    rays_per_patch : int
        Sub-rays per cell. At least 4 are used.
    point_weights : (P,) array, optional
        As in `carve_with_sky_patch_rays`.

    Returns
    -------
    SkyPatchRaySet
        `patch_ids` counts from the first of all cells, not from the start of
        the range. The directions of the sub-rays are calculated from this
        number, so they are the same in every range that contains the cell.

    Raises
    ------
    ValueError
        If `point_weights` does not have one entry per test point.
    """
    low, high = int(cell_range[0]), int(cell_range[1])
    directions = torch.as_tensor(view_cells.centres[low:high], dtype=torch.float32, device=device)
    margin = patch_facing_margin(view_cells.cells[low:high], view_cells.centres[low:high])
    ray_origins, ray_directions, patch_ids, point_idx = generate_sky_patch_rays(
        sample_points, sample_normals, directions, device=device, facing_margin=margin)
    patch_ids = patch_ids + low
    ray_origins, ray_directions, patch_ids, point_idx, pw_t = _without_zero_weight_points(
        device, sample_points, point_weights, ray_origins, ray_directions, patch_ids, point_idx)
    surface_normals = torch.as_tensor(sample_normals, dtype=torch.float32, device=device)
    sub_rays = SkySubRays(ray_side(int(rays_per_patch)),
                          torch.as_tensor(view_cells.cells, dtype=torch.float32, device=device))
    weights = torch.as_tensor(view_cells.weights, dtype=torch.float32, device=device)
    return SkyPatchRaySet(ray_origins, ray_directions, patch_ids, point_idx.to(torch.int32),
                          surface_normals, pw_t, weights, sub_rays, False)


def tregenza_rays(device, sample_points, sample_normals, rays_per_patch: int):
    """Make the rays from the test points to the 145 patches of the sky.

    Parameters
    ----------
    sample_points, sample_normals : (P, 3) arrays
        Test points and their normals, pointing outwards.
    rays_per_patch : int
        1 gives one ray to the centre of each patch in front of the surface. 4,
        9 or 16 divide the rays into sub-rays. Patches that are only partly in
        front of the surface then get a ray too, as in `view_cell_ray_set`.

    Returns
    -------
    origins, directions : (R, 3) tensors
    patch_ids, point_ids : (R,) tensors
    sub_rays : SkySubRays or None
        None if the rays are not divided.
    """
    sky_dirs = fetch_tregenza_patch_directions(device)
    sub_rays, facing_margin = None, 0.0
    side = math.isqrt(int(rays_per_patch))
    if side > 1:
        sub_rays = SkySubRays(side, fetch_tregenza_patch_cells(device))
        facing_margin = _tregenza_facing_margin()
    rays = generate_sky_patch_rays(sample_points, sample_normals, sky_dirs, device=device, facing_margin=facing_margin)
    return *rays, sub_rays


def sky_patch_ray_set(device, sample_points, sample_normals, settings: PreprocessingSettings,
                      hoys, point_weights=None, view_cells: "ViewCells | None" = None,
                      cell_range: "tuple[int, int] | None" = None) -> SkyPatchRaySet:
    """Make the rays to the sky patches or view cells, with their weights.

    Parameters
    ----------
    sample_points, sample_normals : (P, 3) arrays
        Test points and their normals, pointing outwards. With `view_cells`, a
        normal of zero is allowed as in `view_cell_ray_set`.
    settings : PreprocessingSettings
    hoys : sequence of int
        Hours of the year, from 0. Only used by irradiance and benefit.
    point_weights : (P,) array, optional
        As in `carve_with_sky_patch_rays`.
    view_cells : ViewCells, optional
        Cells of the view regions, in place of the sky patches.
    cell_range : tuple of int, optional
        First view cell, and the cell after the last. None means all.

    Returns
    -------
    SkyPatchRaySet

    Raises
    ------
    ValueError
        If `point_weights` does not have one entry per test point, if irradiance
        or benefit has no weather file or no `hoys`, or if the mode is
        time-based or tilted_plane, which use no patches.
    """
    if view_cells is not None:
        if cell_range is None:
            cell_range = (0, len(view_cells.weights))
        return view_cell_ray_set(device, sample_points, sample_normals, view_cells, cell_range,
                                 settings.rays_per_patch, point_weights)

    ray_origins, ray_directions, patch_ids, point_idx, sub_rays = tregenza_rays(
        device, sample_points, sample_normals, settings.rays_per_patch)
    surface_normals = torch.as_tensor(sample_normals, dtype=torch.float32, device=device)

    ray_origins, ray_directions, patch_ids, point_idx, pw_t = _without_zero_weight_points(
        device, sample_points, point_weights, ray_origins, ray_directions, patch_ids, point_idx)

    patch_weights = get_weights(
        mode=settings.mode,
        device=device,
        epw_file=settings.epw_path,
        hoys=hoys,
        dew_point_celsius=settings.dew_point_celsius,
        bliss_k=settings.bliss_k,
        balance_temperature=settings.balance_temperature,
        balance_offset=settings.balance_offset,
        north_deg=settings.north_deg,
        min_sky_elevation_deg=settings.min_sky_elevation_deg,
        include_harm=settings.include_harm,
        simulated_weights_path=settings.simulated_weights_path,
        site=site_of(settings),
    )
    return SkyPatchRaySet(ray_origins, ray_directions, patch_ids, point_idx.to(torch.int32),
                          surface_normals, pw_t, patch_weights, sub_rays,
                          MODES[settings.mode].incidence)


def _incidence_cosines(directions: torch.Tensor, surface_normals: torch.Tensor, point_ids: torch.Tensor) -> torch.Tensor:
    """Return the cosine of incidence of each ray, or 0 if it is negative.

    The angle is between the ray and the normal of its test point. `_ray_start`
    in warp_kernels.py must calculate the same cosine.
    """
    normals = surface_normals[point_ids.long()].to(torch.float64)
    return (directions.to(torch.float64) * normals).sum(dim=1).clamp_min(0.0)


_facing_margin_cache: "float | None" = None


def _tregenza_facing_margin() -> float:
    """Return the sine of the largest angle from a patch centre to its edge."""
    global _facing_margin_cache
    if _facing_margin_cache is None:
        from ..sun_and_sky.sky_patches import tregenza_patch_cells
        cpu = torch.device("cpu")
        _facing_margin_cache = patch_facing_margin(
            tregenza_patch_cells(), fetch_tregenza_patch_directions(cpu).numpy().astype(np.float64))
    return _facing_margin_cache


def carve_with_sun_rays(
    voxel_grid,
    grid_origin,
    grid_extent,
    grid_resolution,
    sample_points,
    sample_normals,
    settings: PreprocessingSettings,
    datetimes,
    return_counts: bool = False,
    return_rays: bool = False,
    *,
    ray_batch_size: int,
    blocking_mesh: "BlockingMesh | None" = None,
    return_ray_drop: bool = False,
    skin_occupancy=None,
    obstacles: "ObstacleTable | None" = None,
):
    """Remove the voxels that block sun rays, and count these rays per voxel.

    What remains is the solar envelope: the part of the maximum volume that
    shades no test point at the given times. Times with the sun at or below
    `min_altitude` are left out. The count of a voxel is the number of rays that
    it would block, with one ray for each test point and sun position.

    Parameters
    ----------
    voxel_grid : (res, res, res) tensor
        The maximum volume, nonzero where occupied. The rays are traced on its
        device.
    grid_origin : (3,) array
        Lower corner of the grid.
    grid_extent : float
        Edge length of the grid.
    grid_resolution : int, or tuple or list of 3 equal int
        Voxels per axis.
    sample_points, sample_normals : (P, 3) arrays or tensors
        Test points and their normals, pointing outwards.
    settings : PreprocessingSettings
        Gives what `sun_ray_set` needs, and `ray_length`.
    datetimes : sequence of ladybug DateTime
        Times for which the sunlight of the test points is protected. The
        setting `time_basis` says if they are standard, daylight saving or solar
        time.
    return_counts : bool, default False
        Whether to return the counts too.
    return_rays : bool, default False
        Whether to return the rays. A million rays take 24 MB.
    ray_batch_size : int
        Rays per batch. 0 means automatic.
    blocking_mesh : BlockingMesh, optional
        Context and terrain. The rays that they block are not counted.
    return_ray_drop : bool, default False
        Whether to return the `RayDrop` too.
    skin_occupancy : (res, res, res) tensor, optional
        All solid mass before carving, nonzero where solid: the maximum volume,
        and the voxels inside the context and below the ground. It shows if
        there is mass behind a skin voxel. None means `voxel_grid`.
    obstacles : ObstacleTable, optional
        Far obstacles, such as mountains. Rays towards them are not counted.

    Returns
    -------
    carved_grid : (res, res, res) tensor
        The grid without the voxels whose count is above 0.
    ray_origins, ray_directions : (R, 3) arrays or None
        The counted rays. None without `return_rays`.
    counts : (res**3,) int32 array
        Only with `return_counts`. The skin is corrected.
    ray_drop : RayDrop or None
        Only with `return_ray_drop`. None if neither `blocking_mesh` nor
        `obstacles` is given.

    Raises
    ------
    ValueError
        If the grid is not a cube, or as in `sun_ray_set`.

    Notes
    -----
    If the sun is never above `min_altitude`, the grid is returned unchanged and
    the issue `no_sun_vectors` is reported.
    """
    require_dda_backend(voxel_grid.device)
    _validate_cubic_resolution(grid_resolution, "carve_with_sun_rays")
    res = int(grid_resolution if isinstance(grid_resolution, int) else grid_resolution[0])

    rays = sun_ray_set(voxel_grid.device, sample_points, sample_normals, settings, datetimes)
    if rays is None:
        empty = np.empty((0, 3), dtype=np.float32) if return_rays else None
        out = (voxel_grid.clone(), empty, empty)
        if return_counts:
            out += (np.zeros(voxel_grid.numel(), dtype=np.int32),)
        if return_ray_drop:
            nothing_drops = blocking_mesh is None and obstacles is None
            out += (None if nothing_drops else RayDrop(0, 0, 0.0, 0.0, 0),)
        return out
    origins, directions, point_idx, surface_normals = rays
    ray_drop = None
    if blocking_mesh is not None or obstacles is not None:
        keep, ray_drop = drop_blocked_rays(blocking_mesh, origins, directions, point_idx, surface_normals,
                                           float(settings.ray_length), obstacles=obstacles)
        origins, directions, point_idx = origins[keep], directions[keep], point_idx[keep]
    ray_origins = origins.cpu().numpy() if return_rays else None
    ray_directions = directions.cpu().numpy() if return_rays else None

    min_corner = (float(grid_origin[0]), float(grid_origin[1]), float(grid_origin[2]))
    occupancy = _occupancy_flat(voxel_grid if skin_occupancy is None else skin_occupancy)
    counts = _count_ray_hits(
        voxel_grid, min_corner, float(grid_extent), res, origins, directions, settings,
        point_idx, surface_normals, occupancy, ray_batch_size=ray_batch_size,
    )
    counts = _follow_mass_behind_skin(
        counts, min_corner, float(grid_extent), res, origins, directions,
        point_idx, surface_normals, occupancy, float(settings.ray_length))
    carved_grid = _carve_by_counts(voxel_grid, counts)

    out = (carved_grid, ray_origins, ray_directions)
    if return_counts:
        out += (counts.detach().cpu().numpy(),)
    if return_ray_drop:
        out += (ray_drop,)
    return out

def carve_with_sky_patch_rays(
    voxel_grid,
    grid_origin,
    grid_extent,
    grid_resolution,
    sample_points,
    sample_normals,
    settings: PreprocessingSettings,
    hoys: Sequence[int],
    return_rays: bool = False,
    point_weights: "np.ndarray | None" = None,
    *,
    ray_batch_size: int,
    blocking_mesh: "BlockingMesh | None" = None,
    skin_occupancy=None,
    view_cells: "ViewCells | None" = None,
    obstacles: "ObstacleTable | None" = None,
    view_targets: "TargetSamples | None" = None,
    target_blocking_mesh: "BlockingMesh | None" = None,
):
    """Score each voxel by the sun, sky or view that it blocks.

    The sky is divided into patches with a weight each, such as the solar energy
    that comes from there. Rays go from the test points to the patches. The
    score of a voxel is the total weight of the rays that cross it. No voxel is
    removed.

    A test point sends rays only to the patches in front of its surface, where
    the angle between the ray and the normal is less than 90 degrees.

    The view mode uses view cells in place of the patches, or samples on target
    surfaces.

    Parameters that are not listed are as in `carve_with_sun_rays`.

    Parameters
    ----------
    sample_points, sample_normals : (P, 3) arrays
        Test points and their normals, pointing outwards. In the view mode, a
        normal of zero stands for a person, who can look in every direction.
    settings : PreprocessingSettings
        Gives the mode, `ray_length`, `rays_per_patch` and what the weights
        need.
    hoys : sequence of int
        Hours of the year, from 0. Only used by irradiance and benefit.
    return_rays : bool, default False
        Whether to return the rays, or the sub-rays if the rays are divided.
    point_weights : (P,) array, optional
        Factor for each test point. It rises from 0 at the edge of a test
        surface to 1 at the distance `edge_taper`. If the view is that of a
        standing person, 0 also marks test points on surfaces that are too steep
        to stand on. A point with 0 gets no rays.
    blocking_mesh : BlockingMesh, optional
        Context and terrain. The rays that they block add nothing.
    view_cells : ViewCells, optional
        Cells of the view regions, for the view mode.
    obstacles : ObstacleTable, optional
        Far obstacles, such as mountains. They block the sun and sky but not a
        view, so the view mode refuses them.
    view_targets : TargetSamples, optional
        Samples on the target surfaces, for the view mode in place of
        `view_cells`. Each ray ends just before its target, whatever
        `ray_length` says.
    target_blocking_mesh : BlockingMesh, optional
        The target surfaces, because a target can hide its own back or another
        target. Only with `view_targets`.

    Returns
    -------
    SkyPatchCarvingResult

    Raises
    ------
    ValueError
        If the grid is not a cube, if the inputs for the view mode are not
        allowed together, or as in `sky_patch_ray_set`. The view mode needs
        either `view_cells` or `view_targets`.

    Notes
    -----
    Each ray or sub-ray adds this to the voxels that it crosses, where N is the
    number of sub-rays per ray, or 1:

        weight of the patch * weight of the test point * cos θ / N

    θ is the angle between the ray and the normal. The factor cos θ is only used
    for irradiance and benefit, whose weights are for a surface that faces the
    patch.

    The view mode traces its rays in parts, to limit the memory. A part contains
    rays to only one view region or target, because the view that is kept is
    measured for each of them separately. The scores add up over the parts.
    """
    if view_cells is not None and view_targets is not None:
        raise ValueError("carve_with_sky_patch_rays: give view_cells or view_targets, not both: a view criterion looks "
                         "either at regions or at targets")
    if settings.mode == "view" and view_cells is None and view_targets is None:
        raise ValueError("carve_with_sky_patch_rays: the view mode needs view_cells or view_targets")
    if (view_cells is not None or view_targets is not None) and obstacles is not None:
        raise ValueError("carve_with_sky_patch_rays: the view mode does not take obstacles; obstacles never block "
                         "a sight line")
    if target_blocking_mesh is not None and view_targets is None:
        raise ValueError("carve_with_sky_patch_rays: target_blocking_mesh is for the target rays of view_targets")
    viewing = view_cells is not None or view_targets is not None
    device = voxel_grid.device
    require_dda_backend(device)
    _validate_cubic_resolution(grid_resolution, 'carve_with_sky_patch_rays')
    res = int(grid_resolution if isinstance(grid_resolution, int) else grid_resolution[0])
    grid_extent_m = float(grid_extent)
    ray_length = float(settings.ray_length)
    occupancy = _occupancy_flat(voxel_grid if skin_occupancy is None else skin_occupancy)
    scores = torch.zeros(voxel_grid.numel(), device=device)
    heights, point_heights = None, None
    if viewing:
        point_z = torch.as_tensor(np.asarray(sample_points)[:, 2], dtype=torch.float32, device=device)
        point_heights = point_z - point_z.min()
        heights = torch.full_like(scores, VIEW_HEIGHT_NONE)
    # Set after the rays of the first part exist, because the automatic size
    # depends on the memory that they leave free.
    traced_batch_size = None

    if view_targets is not None:
        parts = _target_parts_of(view_targets, int(np.asarray(sample_points).shape[0]))
    elif view_cells is None:
        parts = [None]
    else:
        parts = _view_parts(view_cells.region_of_cell, int(np.asarray(sample_points).shape[0]), VIEW_RAYS_PER_PART)

    def rays_of(part):
        if view_targets is not None:
            return _target_rays_of(device, sample_points, sample_normals, view_targets, part, point_weights)
        return sky_patch_ray_set(device, sample_points, sample_normals, settings, hoys, point_weights,
                                 view_cells=view_cells, cell_range=part)

    def drop_blocked(rays):
        if view_targets is not None:
            return _drop_blocked_by_length(rays, blocking_mesh, target_blocking_mesh)
        return drop_blocked_patch_rays(rays, blocking_mesh, ray_length, ground, obstacles)

    # A view region can begin at a distance, such as the sea behind a coast. A
    # sight line that comes down on the land before it does not reach the
    # region. `mesh_blocks_sky_sub_rays` finds these lines. If one region begins
    # at a distance, all parts are tested, so that the `RayDrop` contains every
    # region.
    ground = None
    if view_cells is not None and np.any(view_cells.starts_at_m > 0.0):
        ground = (torch.as_tensor(view_cells.starts_at_m, dtype=torch.float32, device=device),
                  torch.as_tensor(view_cells.level_m, dtype=torch.float32, device=device))

    def progress_of(index):
        # For the progress, every part counts the same, whatever its number of
        # rays.
        if len(parts) == 1:
            return None
        return lambda done, total: report_progress(index * total + done, len(parts) * total)

    context = active_context()

    # The sums per test point are added over the parts. Only then can a
    # `RayDrop` tell which points have lost all their rays.
    ray_drop, per_point, per_point_of_targets = None, None, None
    skip_bits, sub_ray_counts, traced, kept = [], [], [], None
    for index, part in enumerate(parts):
        if context is not None:
            context.raise_if_cancelled()
        rays = rays_of(part)
        rays, skip, drop = drop_blocked(rays)
        if isinstance(drop, RayDrop):
            # Only the sky modes come here, and they always have one part.
            ray_drop = drop
        elif isinstance(drop, _TargetRayBlocking):
            per_point_of_targets = drop if per_point_of_targets is None else per_point_of_targets.plus(drop)
        elif drop is not None:
            sums = (drop.rays_of_point, drop.blocked_of_point, drop.weight_of_point, drop.blocked_weight_of_point,
                    drop.obstacle_of_point, drop.obstacle_weight_of_point)
            per_point = sums if per_point is None else tuple(a + b for a, b in zip(per_point, sums))
        if traced_batch_size is None:
            traced_batch_size = _resolve_batch_size(device, ray_batch_size=ray_batch_size)
        _score_rays(rays, skip, scores, grid_origin, grid_extent_m, res, ray_length, occupancy, traced_batch_size,
                    progress=progress_of(index), heights=heights, point_heights=point_heights)
        if viewing:
            skip_bits.append(None if skip is None else np.packbits((skip != 0).cpu().numpy()))
            sub_ray_counts.append(int(rays.origins.shape[0]) * _traced_per_ray(rays))
        if return_rays:
            traced.append(_traced_rays(rays, skip))
        patch_weights = rays.patch_weights
        if len(parts) == 1:
            # A single part keeps its rays for the correction of the skin below.
            kept = (rays, skip)
        del rays, skip, drop
    if per_point is not None:
        ray_drop = sub_ray_drop(*per_point)
    if per_point_of_targets is not None:
        ray_drop = per_point_of_targets.ray_drop()

    # The correction of the skin needs the finished scores of all parts. If
    # there are several parts, the rays of each are therefore made a second
    # time. A voxel gets the largest value that any part gives.
    with torch.no_grad():
        if len(parts) == 1:
            rays, skip = kept
            del kept
            scores = _follow_mass_behind_skin_of(rays, skip, scores, grid_origin, grid_extent_m, res, occupancy,
                                                 ray_length)
            if heights is not None:
                heights = _follow_mass_behind_skin_of(rays, skip, heights, grid_origin, grid_extent_m, res, occupancy,
                                                      ray_length)
        else:
            finished, finished_heights = scores, heights
            scores = finished.clone()
            heights = None if finished_heights is None else finished_heights.clone()
            for part, bits in zip(parts, skip_bits):
                if context is not None:
                    context.raise_if_cancelled()
                rays = rays_of(part)
                skip = None
                if bits is not None:
                    count = rays.origins.shape[0] * _traced_per_ray(rays)
                    skip = torch.from_numpy(np.unpackbits(bits, count=count)).to(device)
                scores = torch.maximum(scores, _follow_mass_behind_skin_of(
                    rays, skip, finished, grid_origin, grid_extent_m, res, occupancy, ray_length))
                if heights is not None:
                    heights = torch.maximum(heights, _follow_mass_behind_skin_of(
                        rays, skip, finished_heights, grid_origin, grid_extent_m, res, occupancy, ray_length))
                del rays, skip

    return SkyPatchCarvingResult(
        ray_origins=np.concatenate([o for o, _ in traced]) if return_rays else None,
        ray_directions=np.concatenate([d for _, d in traced]) if return_rays else None,
        raw_voxel_scores=scores.cpu().numpy(),
        patch_weights=patch_weights.cpu().numpy(),
        ray_drop=ray_drop,
        view_parts=[tuple(part) for part in parts] if viewing else None,
        view_skip_bits=skip_bits if viewing else None,
        view_sub_rays=sub_ray_counts if viewing else None,
        view_heights=None if heights is None else heights.cpu().numpy(),
    )


def _view_parts(region_of_cell: np.ndarray, num_points: int, max_pairs: int) -> "list[tuple[int, int]]":
    """Divide the view cells into parts that fit in memory.

    Parameters
    ----------
    region_of_cell : (V,) array
        View region of each cell. The cells must be ordered by region.
    num_points : int
        Number of test points.
    max_pairs : int
        Most rays per part, with one ray for each test point and cell. A part
        has at least one cell, even if that gives more.

    Returns
    -------
    list of tuple of int
        First cell of each part, and the cell after its last. No part contains
        cells of two regions, because `ViewMeasure` in view_measure.py adds up
        the view by region.
    """
    region_of_cell = np.asarray(region_of_cell)
    cells_per_part = max(1, int(max_pairs) // max(1, int(num_points)))
    bounds = [0, *(np.flatnonzero(np.diff(region_of_cell)) + 1).tolist(), len(region_of_cell)]
    return [(start, min(start + cells_per_part, end))
            for begin, end in zip(bounds[:-1], bounds[1:])
            for start in range(begin, end, cells_per_part)]


def drop_blocked_patch_rays(rays: SkyPatchRaySet, blocking_mesh: "BlockingMesh | None", ray_length: float,
                            ground=None, obstacles: "ObstacleTable | None" = None):
    """Remove or mark the rays that the surroundings block.

    Rays without sub-rays are removed if they are blocked. A ray with sub-rays
    is kept, and `skip` says which of its sub-rays are left out.

    Parameters
    ----------
    rays : SkyPatchRaySet
    blocking_mesh : BlockingMesh or None
        Context and terrain.
    ray_length : float
        Length of all rays.
    ground : tuple of two tensors, optional
        Land in front of view regions that begin at a distance, as in
        `mesh_blocks_sky_sub_rays`. Only sub-rays are tested against it.
    obstacles : ObstacleTable, optional
        Far obstacles. They are tested first, so a ray that the context blocks
        too counts for the obstacle.

    Returns
    -------
    rays : SkyPatchRaySet
    skip : uint8 tensor or None
        0 for each sub-ray to trace, 1 if it is blocked, and 2 if the test
        surface does not face it. None without sub-rays.
    drop : SkySubRayBlocking, RayDrop or None
        What was blocked, as `SkySubRayBlocking` with sub-rays and as `RayDrop`
        without. `skip` and `drop` are None if there is nothing to test against.

    Raises
    ------
    ValueError
        If only `ground` is given and the rays have no sub-rays.
    """
    if blocking_mesh is None and ground is None and obstacles is None:
        return rays, None, None
    if rays.sub_rays is not None:
        blocking = mesh_blocks_sky_sub_rays(
            blocking_mesh, rays.origins, rays.patch_ids, rays.point_ids, rays.surface_normals, rays.sub_rays,
            rays.patch_weights, ray_length, point_weights=rays.point_weights, incidence=rays.incidence,
            ground=ground, obstacles=obstacles)
        return rays, blocking.status, blocking
    if blocking_mesh is None and obstacles is None:
        raise ValueError("the ground rule of the view regions needs sub-rays")
    ray_weights = rays.patch_weights.to(torch.float64)[rays.patch_ids.long()]
    if rays.point_weights is not None:
        ray_weights = ray_weights * rays.point_weights.to(torch.float64)[rays.point_ids.long()]
    if rays.incidence:
        ray_weights = ray_weights * _incidence_cosines(rays.directions, rays.surface_normals, rays.point_ids)
    keep, ray_drop = drop_blocked_rays(blocking_mesh, rays.origins, rays.directions, rays.point_ids,
                                       rays.surface_normals, ray_length, ray_weights, obstacles=obstacles)
    rays = rays._replace(origins=rays.origins[keep], directions=rays.directions[keep],
                         patch_ids=rays.patch_ids[keep], point_ids=rays.point_ids[keep],
                         lengths=None if rays.lengths is None else rays.lengths[keep])
    return rays, None, ray_drop


def _traced_per_ray(rays: SkyPatchRaySet) -> int:
    """Return the number of sub-rays per ray, or 1 without sub-rays."""
    return 1 if rays.sub_rays is None else int(rays.sub_rays.count)


def _target_parts_of(view_targets: "TargetSamples", num_points: int) -> "list[tuple[int, int]]":
    """Divide the samples on the targets into parts, as `_view_parts` does."""
    from .view_targets import target_parts
    return target_parts(view_targets.target_of_sample, num_points, VIEW_RAYS_PER_PART)


def _target_rays_of(device, sample_points, sample_normals, view_targets: "TargetSamples",
                    sample_range: "tuple[int, int]", point_weights) -> SkyPatchRaySet:
    """Make the rays from the test points to a range of the samples."""
    from .view_targets import target_ray_set
    return target_ray_set(device, sample_points, sample_normals, view_targets, sample_range, point_weights)


class _TargetRayBlocking(NamedTuple):
    """Numbers and weights of the rays to view targets, per test point.

    The results of several parts can be added.

    Attributes
    ----------
    rays_of_point : (P,) tensor
        Number of rays.
    context_of_point : (P,) tensor
        Number of rays that the context or the terrain blocks.
    targets_of_point : (P,) tensor
        Number of rays that a target blocks, of those that the context and the
        terrain leave.
    weight_of_point, context_weight_of_point, targets_weight_of_point
        Weights of the same rays, as (P,) tensors.
    """
    rays_of_point: torch.Tensor
    context_of_point: torch.Tensor
    targets_of_point: torch.Tensor
    weight_of_point: torch.Tensor
    context_weight_of_point: torch.Tensor
    targets_weight_of_point: torch.Tensor

    def plus(self, other: "_TargetRayBlocking") -> "_TargetRayBlocking":
        """Return the sums of this part and another one."""
        return _TargetRayBlocking(*(mine + theirs for mine, theirs in zip(self, other)))

    def ray_drop(self) -> RayDrop:
        """Return the sums over all test points as a `RayDrop`."""
        lost_of_point = self.context_of_point + self.targets_of_point
        fully_blocked = int(((self.rays_of_point > 0) & (lost_of_point == self.rays_of_point)).sum())
        return RayDrop(rays_total=int(self.rays_of_point.sum()), rays_dropped=int(self.context_of_point.sum()),
                       weight_total=float(self.weight_of_point.sum()),
                       weight_dropped=float(self.context_weight_of_point.sum()),
                       test_points_fully_blocked=fully_blocked,
                       rays_blocked_by_targets=int(self.targets_of_point.sum()),
                       weight_blocked_by_targets=float(self.targets_weight_of_point.sum()))


def _drop_blocked_by_length(rays: SkyPatchRaySet, blocking_mesh: "BlockingMesh | None",
                            target_blocking_mesh: "BlockingMesh | None"):
    """Find the rays to view targets that are blocked before they arrive.

    All rays are kept and the blocked ones are marked. A part that is made a
    second time can then use the same marks.

    Parameters
    ----------
    rays : SkyPatchRaySet
        Must have `lengths`.
    blocking_mesh : BlockingMesh or None
        Context and terrain. They are tested first.
    target_blocking_mesh : BlockingMesh or None
        The targets themselves.

    Returns
    -------
    rays : SkyPatchRaySet
        Not changed.
    skip : (R,) uint8 tensor or None
        1 for each ray that is blocked.
    blocking : _TargetRayBlocking or None
        `skip` and `blocking` are None if both meshes are None.

    Raises
    ------
    ValueError
        If the rays have no lengths.
    """
    if rays.lengths is None:
        raise ValueError("_drop_blocked_by_length: the rays have no lengths; target rays end at their target")
    if blocking_mesh is None and target_blocking_mesh is None:
        return rays, None, None
    from .view_targets import TARGET_END_OFFSET_M
    # Imported here, so that the tests of the project can change the value.
    from ..rays.ray_tracing import _SUB_RAYS_PER_MESH_LAUNCH
    device = rays.origins.device
    num_rays = int(rays.origins.shape[0])
    # A ray ends `TARGET_END_OFFSET_M` in front of its target.
    # `mesh_blocks_rays` shifts the whole ray by `_TARGET_TEST_ORIGIN_OFFSET_M`,
    # which can bring its end closer to the target. The ray is shortened by both
    # distances, so that it does not hit its own target.
    test_lengths = (rays.lengths - (_TARGET_TEST_ORIGIN_OFFSET_M + TARGET_END_OFFSET_M)).clamp_min(0.0)

    def blocked_by(mesh, which):
        """Return whether a mesh blocks each of the chosen rays."""
        blocked = torch.zeros(int(which.numel()), dtype=torch.bool, device=device)
        for start in range(0, int(which.numel()), _SUB_RAYS_PER_MESH_LAUNCH):
            end = min(start + _SUB_RAYS_PER_MESH_LAUNCH, int(which.numel()))
            chosen = which[start:end]
            blocked[start:end] = mesh_blocks_rays(
                mesh, rays.origins[chosen], rays.directions[chosen], rays.point_ids[chosen], rays.surface_normals,
                # The 0.0 is `max_t`, which is not used with `ray_lengths`.
                0.0, origin_offset=_TARGET_TEST_ORIGIN_OFFSET_M, ray_lengths=test_lengths[chosen])
        return blocked

    by_context = torch.zeros(num_rays, dtype=torch.bool, device=device)
    if blocking_mesh is not None:
        by_context = blocked_by(blocking_mesh, torch.arange(num_rays, device=device))
    by_targets = torch.zeros(num_rays, dtype=torch.bool, device=device)
    if target_blocking_mesh is not None:
        left = torch.nonzero(~by_context).squeeze(1)
        by_targets[left] = blocked_by(target_blocking_mesh, left)

    weights = rays.patch_weights.to(torch.float64)[rays.patch_ids.long()]
    if rays.point_weights is not None:
        weights = weights * rays.point_weights.to(torch.float64)[rays.point_ids.long()]
    ids = rays.point_ids.long()
    num_points = int(rays.surface_normals.shape[0])

    def per_point(mask=None, with_weights=False):
        chosen = slice(None) if mask is None else mask
        return torch.bincount(ids[chosen], weights=weights[chosen] if with_weights else None, minlength=num_points)

    blocking = _TargetRayBlocking(
        rays_of_point=per_point(), context_of_point=per_point(by_context), targets_of_point=per_point(by_targets),
        weight_of_point=per_point(with_weights=True), context_weight_of_point=per_point(by_context, True),
        targets_weight_of_point=per_point(by_targets, True))
    return rays, (by_context | by_targets).to(torch.uint8), blocking


def _score_rays(rays: SkyPatchRaySet, skip, scores, grid_origin, grid_extent_m: float, res: int,
                ray_length: float, occupancy, traced_batch_size: int, progress=None, heights=None,
                point_heights=None) -> None:
    """Trace rays and add their weights to the voxels that they cross.

    Parameters
    ----------
    rays : SkyPatchRaySet
    skip : uint8 tensor or None
        Nonzero for each ray or sub-ray that is left out.
    scores : (res**3,) float32 tensor
        Changed in place.
    grid_origin, grid_extent_m, res
        Lower corner, edge length and voxels per axis of the grid.
    ray_length : float
        Length of all rays that have no length of their own.
    occupancy : (res**3,) uint8 tensor
        The `skin_occupancy` of `carve_with_sun_rays`, as a flat tensor.
    traced_batch_size : int
        Rays per batch. Each sub-ray counts as one.
    progress : callable, optional
        As in `_run_batches`.
    heights : (res**3,) float32 tensor, optional
        Changed in place to the largest of `point_heights` over the rays that
        cross the voxel.
    point_heights : (P,) tensor, optional
        Height of each test point. Needed with `heights`.
    """
    device = scores.device
    per_ray = 1 if rays.sub_rays is None else rays.sub_rays.count
    total_rays = rays.origins.size(0)
    batch_size = max(1, traced_batch_size // per_ray)

    def _score_batch(start: int, end: int, buf) -> None:
        trace_and_score_dda(
            grid_origin, float(grid_extent_m), res,
            rays.origins[start:end], rays.directions[start:end], rays.patch_ids[start:end],
            rays.patch_weights, buf, ray_length,
            point_ids=rays.point_ids[start:end],
            point_weights=rays.point_weights,
            surface_normals=rays.surface_normals,
            occupancy=occupancy,
            sub_rays=rays.sub_rays,
            skip=None if skip is None else skip[start * per_ray:end * per_ray],
            incidence=rays.incidence,
            max_values=heights,
            point_values=point_heights,
            ray_lengths=None if rays.lengths is None else rays.lengths[start:end],
        )

    batch_ranges = [
        (start, min(start + batch_size, total_rays))
        for start in range(0, total_rays, batch_size)
    ]
    with torch.no_grad():
        # Threads cannot be used with `heights`. Every batch writes to it
        # directly, which is not safe between threads. Separate buffers would
        # not help, because `_run_batches` adds them and the heights need the
        # largest value.
        _run_batches(batch_ranges, _score_batch, scores, device, parallel=heights is None, progress=progress)

    # See `_count_ray_hits`.
    if device.type == "cuda":
        torch.cuda.synchronize()


def _follow_mass_behind_skin_of(rays: SkyPatchRaySet, skip, scores, grid_origin, grid_extent_m: float, res: int,
                                occupancy, ray_length: float):
    """Return scores or heights with the skin corrected, for a set of rays."""
    return _follow_mass_behind_skin(
        scores, grid_origin, grid_extent_m, res, rays.origins,
        rays.directions, rays.point_ids, rays.surface_normals, occupancy,
        ray_length, patch_ids=rays.patch_ids, sub_rays=rays.sub_rays, skip=skip, ray_lengths=rays.lengths)


def _traced_rays(rays: SkyPatchRaySet, skip) -> "tuple[np.ndarray, np.ndarray]":
    """Return the start and direction of each ray or sub-ray that was traced.

    The sub-rays of test points with a normal of zero are missing, although they
    were traced.
    """
    origins, directions = rays.origins, rays.directions
    if rays.sub_rays is not None:
        per_ray = rays.sub_rays.count
        directions = sky_sub_ray_directions(rays.point_ids, rays.patch_ids, rays.sub_rays)
        normals_of_ray = rays.surface_normals[rays.point_ids.long()].repeat_interleave(per_ray, dim=0)
        traced_mask = (directions * normals_of_ray).sum(1) > 0
        if skip is not None:
            traced_mask &= skip == 0
        origins = origins.repeat_interleave(per_ray, dim=0)[traced_mask]
        directions = directions[traced_mask]
    elif skip is not None:
        origins, directions = origins[skip == 0], directions[skip == 0]
    return origins.cpu().numpy(), directions.cpu().numpy()


def _tilt_angles_deg(horizontal_dirs, spec, north_deg) -> np.ndarray:
    """Return the angle of the tilted plane for each direction in plan.

    Parameters
    ----------
    horizontal_dirs : (N, 2) array
        Unit vectors in the coordinates of the model.
    spec : float or sequence of 8 float
        Angle above the horizon in degrees. Eight values are for the directions
        N, NE, E, SE, S, SW, W and NW.
    north_deg : float
        North of the model, in degrees clockwise from +Y.

    Returns
    -------
    (N,) float64 array

    Raises
    ------
    ValueError
        If `spec` is neither a number nor 8 values.
    """
    if isinstance(spec, (int, float)) or np.isscalar(spec):
        return np.full((horizontal_dirs.shape[0],), float(spec), dtype=np.float64)
    table = np.asarray(spec, dtype=np.float64)
    if table.shape != (8,):
        raise ValueError(
            "tilted_plane_angle_deg must be a single number or an 8-length list [N, NE, E, SE, S, SW, W, NW]"
        )
    phi = (np.degrees(np.arctan2(horizontal_dirs[:, 0], horizontal_dirs[:, 1])) - float(north_deg) + 360.0) % 360.0
    # Each of the eight directions covers 45 degrees, with the direction in the
    # middle. North is from 337.5 to 22.5 degrees.
    idx = np.floor(((phi + 22.5) % 360.0) / 45.0).astype(np.int64)
    return table[idx]


def _tilted_directions(horizontal_dirs, alpha_deg) -> np.ndarray:
    """Return horizontal directions raised by an angle.

    Parameters
    ----------
    horizontal_dirs : (N, 2) array
        Unit vectors h.
    alpha_deg : (N,) array
        Angle α above the horizon, in degrees.

    Returns
    -------
    (N, 3) float64 array
        Unit vectors cos α * h + sin α * z, where z points up.
    """
    alpha_rad = np.radians(alpha_deg)
    dirs = np.empty((horizontal_dirs.shape[0], 3), dtype=np.float64)
    dirs[:, :2] = np.cos(alpha_rad)[:, None] * horizontal_dirs
    dirs[:, 2] = np.sin(alpha_rad)
    return dirs


# Largest distance in plan between neighbouring test points, as a multiple of
# their spacing `grid_step`.
_CORNER_NEIGHBOUR_STEPS = 1.5
# In metres. Two test points that are closer are in the same place.
_SAME_PLACE_M = 0.001
# Largest angle in plan between the normals of two walls that form a corner.
# Above it the normals are opposite, as on the two sides of a thin wall.
_CORNER_MAX_TURN_DEG = 179.0


def _corner_fan_rays(points, horizontal_normals, usable, spec, north_deg,
                     grid_step, cell_size, grid_top_z, grid_extent, ray_length):
    """Make extra rays that turn the tilted plane around outside corners.

    At an outside corner, the rays of the two walls point away from each other.
    No ray would cross the vertical columns of voxels between them, which would
    stay at full height. Extra rays fill this gap like a fan.

    Parameters
    ----------
    points : (P, 3) float64 array
        Test points.
    horizontal_normals : (P, 2) float64 array
        Horizontal direction that each surface faces, as unit vectors.
    usable : (P,) bool array
        False for surfaces that are horizontal or nearly so.
    spec, north_deg
        As in `_tilt_angles_deg`. Each extra ray gets the angle of its own
        direction.
    grid_step : float
        Distance between test points.
    cell_size : float
        Edge length of a voxel.
    grid_top_z : float
        Height of the top of the grid.
    grid_extent : float
        Edge length of the grid.
    ray_length : float
        Length of all rays.

    Returns
    -------
    directions : (F, 3) float64 array
        Unit vectors.
    source_ids : (F,) int64 array
        Test point at which each ray starts. Its surface also decides which
        voxels are skin.

    Notes
    -----
    A corner is found from pairs of neighbouring test points at about the same
    height. It is an outside corner if the difference of the normals n and that
    of the points p have a positive dot product:

        (n2 - n1) · (p2 - p1) > 0

    The directions between n1 and n2 are divided into equal steps. The steps are
    so small that neighbouring rays with the same start are at most about 0.9
    voxels apart in plan, as far as the grid reaches. The first half of the rays
    starts at p1 and the second half at p2, so that no ray points behind the
    surface at which it starts.

    At an inside corner the two planes meet, so no extra rays are needed.
    """
    from scipy.spatial import cKDTree

    empty = (np.zeros((0, 3), dtype=np.float64), np.zeros(0, dtype=np.int64))
    candidate_ids = np.nonzero(usable)[0]
    if candidate_ids.size < 2:
        return empty
    tree = cKDTree(points[candidate_ids, :2])
    pairs = tree.query_pairs(_CORNER_NEIGHBOUR_STEPS * grid_step, output_type="ndarray")
    if pairs.size == 0:
        return empty
    first, second = candidate_ids[pairs[:, 0]], candidate_ids[pairs[:, 1]]
    same_row = np.abs(points[first, 2] - points[second, 2]) <= 0.5 * grid_step
    first, second = first[same_row], second[same_row]

    heading = np.arctan2(horizontal_normals[:, 1], horizontal_normals[:, 0])
    turn = (heading[second] - heading[first] + np.pi) % (2.0 * np.pi) - np.pi
    offset = points[second, :2] - points[first, :2]
    # Two walls can each have a test point on their common edge. The offset
    # between them is then only a rounding error and does not show which kind of
    # corner it is. The next points along the walls show it.
    apart = np.linalg.norm(offset, axis=1) > _SAME_PLACE_M
    diverging = ((horizontal_normals[second] - horizontal_normals[first]) * offset).sum(axis=1) > 0.0

    # Horizontal distance until a ray leaves the grid. The lowest angle gives
    # the longest one.
    alpha_min = float(np.min(np.atleast_1d(np.asarray(spec, dtype=np.float64))))
    tan_min = np.tan(np.radians(alpha_min))
    reach = np.full(first.shape, min(float(ray_length) * np.cos(np.radians(alpha_min)),
                                     np.sqrt(2.0) * grid_extent))
    if tan_min > 1e-6:
        reach = np.minimum(reach, (grid_top_z - points[first, 2]) / tan_min)
    angular_step = 0.9 * cell_size / np.maximum(reach, 1e-9)

    keep = (apart & diverging
            & (np.abs(turn) < np.radians(_CORNER_MAX_TURN_DEG))
            & (np.abs(turn) > angular_step)
            & (reach > 0.0))
    first, second = first[keep], second[keep]
    turn, angular_step = turn[keep], angular_step[keep]
    if first.size == 0:
        return empty

    # Only the directions between the two normals. The test points have their
    # own rays along the normals.
    steps = np.ceil(np.abs(turn) / angular_step).astype(np.int64)
    rays_per_pair = steps - 1
    pair_of_ray = np.repeat(np.arange(first.size), rays_per_pair)
    starts = np.cumsum(rays_per_pair) - rays_per_pair
    m = np.arange(pair_of_ray.size) - starts[pair_of_ray] + 1
    fraction = m / steps[pair_of_ray]
    fan_heading = heading[first][pair_of_ray] + turn[pair_of_ray] * fraction
    fan_horizontal = np.stack([np.cos(fan_heading), np.sin(fan_heading)], axis=1)

    source_ids = np.where(fraction <= 0.5, first[pair_of_ray], second[pair_of_ray])
    directions = _tilted_directions(fan_horizontal, _tilt_angles_deg(fan_horizontal, spec, north_deg))
    return directions, source_ids


def carve_with_planes(
    voxel_grid,
    grid_origin,
    grid_extent,
    grid_resolution,
    sample_points,
    sample_normals,
    settings: PreprocessingSettings,
    return_counts: bool = False,
    *,
    ray_batch_size: int,
    skin_occupancy=None,
):
    """Remove everything above planes that rise from the test surfaces.

    This is an angle rule as in the Greek New Building Regulation (law
    4067/2012, article 15): a building must stay below a plane that starts at
    the test surface and rises at an angle α above the horizontal. The plane is
    traced with one ray per test point, and every voxel above a ray is removed
    too.

    The parameters that are not listed are as in `carve_with_sun_rays`. The rays
    only mark the plane, so the context and the terrain do not block them.

    Parameters
    ----------
    settings : PreprocessingSettings
        Gives `tilted_plane_angle_deg` as described in `_tilt_angles_deg`, and
        `north_deg`, `grid_step` and `ray_length`.
    return_counts : bool, default False
        Whether to return the counts too.

    Returns
    -------
    carved_grid : (res, res, res) tensor
        The grid without the voxels whose count is above 0.
    ray_origins, ray_directions : (P, 3) arrays
        One ray per test point. The extra rays at corners are not included.
    counts : (res**3,) int32 array
        Only with `return_counts`. Each voxel has the largest count at or below
        it in its column. The skin is treated as in `carve_with_sun_rays`.

    Raises
    ------
    ValueError
        If the grid is not a cube, or if `tilted_plane_angle_deg` is neither a
        number nor 8 values.

    Notes
    -----
    The direction of a ray is the horizontal direction that the surface faces,
    raised by α (`_tilted_directions`). Walls that meet at an outside corner get
    extra rays, see `_corner_fan_rays`.

    The issue `horizontal_test_surfaces` is reported for test surfaces that are
    horizontal to within about 3 degrees. If a surface is exactly horizontal,
    its rays go straight up. Otherwise they rise at α towards the side to which
    the normal leans, which is not a reliable direction.
    """
    require_dda_backend(voxel_grid.device)
    _validate_cubic_resolution(grid_resolution, "carve_tilted_plane")
    side_len = int(grid_resolution if isinstance(grid_resolution, int) else grid_resolution[0])

    device = voxel_grid.device

    if isinstance(sample_points, torch.Tensor):
        pts_np = sample_points.detach().cpu().numpy().astype(np.float32)
    else:
        pts_np = np.asarray(sample_points, dtype=np.float32)

    if isinstance(sample_normals, torch.Tensor):
        norms_np = sample_normals.detach().cpu().numpy().astype(np.float32)
    else:
        norms_np = np.asarray(sample_normals, dtype=np.float32)

    n_xy = norms_np.copy()
    n_xy[:, 2] = 0.0
    lens = np.linalg.norm(n_xy[:, :2], axis=1, keepdims=True)
    # The normal is less than about 3 degrees from vertical.
    flat = lens[:, 0] < 0.05
    if flat.any():
        report_issue(
            "horizontal_test_surfaces",
            f"tilted_plane: {int(flat.sum())} of {len(lens)} sample points lie on "
            f"(nearly) horizontal test surfaces, which have no reliable facing "
            f"direction for a tilted plane. On exactly horizontal surfaces the ray "
            f"goes straight up and protects only the sky directly above; on nearly "
            f"horizontal ones it follows the small horizontal tilt of the normal.",
            points=int(flat.sum()), all_points=len(lens),
        )
    np.maximum(lens, 1e-9, out=lens)
    n_xy[:, :2] /= lens

    spec = settings.tilted_plane_angle_deg
    alpha_deg = _tilt_angles_deg(n_xy[:, :2], spec, settings.north_deg).astype(np.float32)

    alpha_rad = np.radians(alpha_deg).astype(np.float32)

    dirs_np = (
        np.cos(alpha_rad)[:, None] * n_xy
        + np.sin(alpha_rad)[:, None] * np.array([[0.0, 0.0, 1.0]], dtype=np.float32)
    )
    dirs_np /= np.maximum(np.linalg.norm(dirs_np, axis=1, keepdims=True), 1e-9)
    dirs_np = dirs_np.astype(np.float32)

    cell_size = float(grid_extent) / side_len
    fan_dirs, fan_source_ids = _corner_fan_rays(
        pts_np.astype(np.float64), n_xy[:, :2].astype(np.float64), ~flat,
        spec, settings.north_deg, float(settings.grid_step), cell_size,
        float(grid_origin[2]) + float(grid_extent), float(grid_extent),
        float(settings.ray_length),
    )
    source_ids = np.concatenate([np.arange(pts_np.shape[0]), fan_source_ids])
    all_dirs = np.concatenate([dirs_np, fan_dirs.astype(np.float32)])

    origins_tensor = torch.from_numpy(pts_np[source_ids]).to(device, non_blocking=True)
    dirs_tensor = torch.from_numpy(all_dirs).to(device, non_blocking=True)

    grid_min_corner = (float(grid_origin[0]), float(grid_origin[1]), float(grid_origin[2]))
    occupancy = _occupancy_flat(voxel_grid if skin_occupancy is None else skin_occupancy)
    ray_point_ids = torch.from_numpy(source_ids).to(device)
    surface_normals = torch.from_numpy(norms_np).to(device)
    counts = _count_ray_hits(
        voxel_grid, grid_min_corner, float(grid_extent), side_len,
        origins_tensor, dirs_tensor, settings,
        ray_point_ids, surface_normals, occupancy,
        ray_batch_size=ray_batch_size,
    )

    def _up_columns(c):
        return torch.cummax(c.view(side_len, side_len, side_len), dim=2).values.reshape(-1)

    # Each voxel gets the largest count at or below it in its column. A ray
    # through an empty voxel counts too, because it still limits the mass above
    # it.
    counts = _up_columns(counts)
    # The skin takes the final counts of the mass behind it, so it is corrected
    # after this. The columns are then done again with the new counts of the
    # skin.
    counts = _up_columns(_follow_mass_behind_skin(
        counts, grid_min_corner, float(grid_extent), side_len,
        origins_tensor, dirs_tensor, ray_point_ids, surface_normals, occupancy,
        float(settings.ray_length)))
    carved_grid = _carve_by_counts(voxel_grid, counts)

    if not return_counts:
        return carved_grid, pts_np, dirs_np
    return carved_grid, pts_np, dirs_np, counts.detach().cpu().numpy()
