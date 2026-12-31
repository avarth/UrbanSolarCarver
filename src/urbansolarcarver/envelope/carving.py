"""
UrbanSolarCarver: carving utilities
===================================

Purpose
-------
Convert point/normal samples on analysis surfaces into ray sets, trace those
through a voxelized envelope, and count or score the voxels they visit.
Supports:

• Time-based solar carving (sun vectors from the EPW for specific datetimes):
  every visited voxel is removed.
• Sky-patch-weighted carving (Tregenza patches + mode-specific weights):
  returns per-voxel scores; the threshold is applied later, in
  api_core/thresholding.py.
• Tilted-plane daylight carving (single or per-octant plane angle): every
  voxel at or above a visited voxel in its column is removed; extra rays
  rotate the plane around convex turns of the test-surface outline.

Raytracing contract
-------------------
Rays are traced by the fused DDA kernels of warp_kernels.py (launched from
ray_tracing.py), which visit every voxel a ray crosses exactly once and
accumulate counts or scores in place; without Warp the carvers raise
WarpBackendUnavailableError.  The kernels count voxels that lie entirely
in front of the surface a ray starts from, plus the surface's skin voxels
(crossed by its plane) that are occupied and have nothing of the max
volume behind them.  Occupied skin voxels with max volume behind them are
the surface's own skin: not counted, but raised to the value of the voxel
behind them once tracing is done (`_follow_mass_behind_skin`), so they
never outlast the mass behind them.

Context and terrain
-------------------
With a ``blocking_mesh`` (context_geometry.build_blocking_mesh), the two ray
carvers drop every ray that hits the context or terrain right after the ray
set is built, before scoring and before the skin rule: that sun or sky is
lost whatever is built, so no voxel is blamed for it.  With a
``skin_occupancy`` (the max volume plus the cells inside the context and
below the ground), every carver's skin rule counts context and ground as
solid mass behind a skin voxel, as the max volume is.

With ``obstacles`` (sky_obstacles.obstacle_table), the two ray carvers also
drop every ray whose direction lies behind a band obstacle, a far thing such
as a mountain that blocks the same directions for every test point.  The
obstacles go first, before the context test, and block whether or not the
context does: the sun rays and the sky rays without sub-rays behind them
leave the ray set, and each sky sub-ray behind them is skipped on its own.
The RayDrop counts the obstacles' share apart, and the context's figures
count only what the obstacles left.  The view mode never takes obstacles.

View targets
------------
With ``view_targets`` (view_targets.target_samples) the view mode traces
rays as given from each test point to the samples on the targets, each ray
with its own length (it ends 1 cm before the target).  Its context test
keeps every ray and marks the blocked ones in a skip mask, as the sub-rays
of the view cells are marked, so a part built again finds them; the
context and terrain (``blocking_mesh``) and the criterion's own targets
(``target_blocking_mesh``, a target hides its own back) are tested, each
only up to the ray's end, and the RayDrop counts the two apart.

Coordinate/scale conventions
----------------------------
`grid_origin` is the world-space min corner for grid index [0,0,0].
`grid_extent` is the physical cube size (meters). `grid_resolution` is D, the
number of voxels per side, so one voxel is `grid_extent / D` meters wide.
The tracers receive `scale = grid_extent`.

Determinism and batching
------------------------
Given a fixed config, hit counts are deterministic. Float scores are summed
with atomic adds on the GPU, so the order of additions, and therefore the last
bits of a score, can differ between runs. Rays are processed in batches of
the `ray_batch_size` run option (0 = sized from free GPU memory) on the device of the
input voxel grid.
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
    # view_targets builds its rays as SkyPatchRaySet, so carving reads it only inside the functions that need it.
    from .view_targets import TargetSamples

# The most point and cell pairs one part of the view cells holds: the rays of
# a part, its sub-rays' skip mask and its context test fit in memory at once.
VIEW_RAYS_PER_PART = 20_000_000
# The view height field's value where no sight line crosses the voxel; heights are metres above the lowest test point.
VIEW_HEIGHT_NONE = -1.0
# How far the context test of a target ray moves its start off the test surface, along the surface normal, in metres
# (the default of ray_tracing.mesh_blocks_rays, so a test surface lying on a context face is not blocked by that face).
_TARGET_TEST_ORIGIN_OFFSET_M = 0.01


class SkyPatchCarvingResult(NamedTuple):
    """Return type for :func:`carve_with_sky_patch_rays`.

    ``ray_origins`` / ``ray_directions`` are None unless the carver was
    called with ``return_rays=True``: copying the full ray set to host
    memory costs hundreds of MB at typical ray counts.
    """
    ray_origins: "np.ndarray | None"      # (N, 3) ray start points, or None
    ray_directions: "np.ndarray | None"   # (N, 3) ray unit vectors, or None
    raw_voxel_scores: np.ndarray          # (X*Y*Z,) float32 per-voxel weighted scores
    patch_weights: np.ndarray             # (P,) weight per Tregenza sky patch, or per view cell
    ray_drop: "RayDrop | None" = None     # rays the obstacles, context and terrain dropped; None without them
    view_parts: "list[tuple[int, int]] | None" = None          # cell range of each part; None for the sky modes
    view_skip_bits: "list[np.ndarray | None] | None" = None   # per part, np.packbits of its sub-rays' skip mask,
                                                              # None when nothing was tested; None for the sky modes
    view_sub_rays: "list[int] | None" = None   # per part, the number of its sub-rays; None for the sky modes
    view_heights: "np.ndarray | None" = None   # (X*Y*Z,) float32, per voxel the height of the highest test point whose
                                               # sight line crosses it (VIEW_HEIGHT_NONE: none); None for the sky modes
    # With view targets: view_parts are sample ranges, view_skip_bits pack one entry per ray (not per sub-ray), and
    # view_sub_rays holds the rays of each part.


def _resolve_batch_size(device, *, ray_batch_size: int) -> int:
    """Return the effective ray batch size, auto-tuning if requested.

    If *ray_batch_size* is 0 the batch size is computed from free GPU
    memory via :func:`auto_batch_size` (a fixed default on CPU).
    """
    if ray_batch_size > 0:
        return int(ray_batch_size)
    return auto_batch_size(device)


def _validate_cubic_resolution(grid_resolution, func_name: str):
    """
    Validate that `grid_resolution` encodes a cubic grid.

    Parameters
    ----------
    grid_resolution : int | tuple[int, int, int] | list[int]
        Either a single side length D, or a 3-tuple/list with all
        entries equal to D.
    func_name : str
        Name of the caller for error context.

    Raises
    ------
    ValueError
        If the value does not represent a cube.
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

      
#--- Ray tracing and carving -----------------------------------------------------------------------------------

def _follow_mass_behind_skin(values, min_corner, scale, res,
                             origins, directions, point_ids, surface_normals,
                             occupancy, ray_length, patch_ids=None, sub_rays=None, skip=None, ray_lengths=None):
    """Raise every own-skin voxel to the value of the voxel behind it.

    A voxel the source surface's plane passes through, with occupied max
    volume behind it, is the surface's own skin: the surface's rays do not
    count it, but it must not outlast the mass behind it.  *values* are the
    finished flat counts or scores.  Runs the Warp pass over the rays (the
    sky sub-rays of *sub_rays*, less those *skip* marks, when given; each
    ray to its own length when *ray_lengths* are given) and returns a new
    tensor.
    """
    return follow_mass_behind_skin_dda(
        min_corner, scale, res, origins, directions, point_ids,
        surface_normals, occupancy, values, ray_length,
        patch_ids=patch_ids, sub_rays=sub_rays, skip=skip, ray_lengths=ray_lengths,
    )


_CPU_BUFFER_BUDGET_BYTES = 1 << 30  # 1 GiB cap on the per-thread accumulation buffers


def _run_batches(batch_ranges, launch, out, device, parallel: bool, progress=None) -> None:
    """Call ``launch(start, end, buffer)`` for every batch, accumulating into *out*.

    On CPU, Warp kernel launches release the GIL, so a few threads can run
    batches on separate cores. Warp's CPU ``atomic_add`` is a plain
    read-modify-write, not atomic across threads, so each thread writes its
    own buffer and the buffers are summed at the end. The first batch runs
    alone because it triggers Warp's one-time module compile.

    The active run context is checked for cancellation before each batch and
    told how many batches are done after each one.  Context variables do not
    reach worker threads, so the context is read here, on the calling thread,
    and handed to the workers; progress is reported from the calling thread,
    through *progress* ``(done, total)`` when given, else :func:`report_progress`.
    """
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
            stop_workers.set()  # cancelled or failed: the other workers stop at their next batch
            raise

    with ThreadPoolExecutor(max_workers=n_workers) as pool:
        futures = [pool.submit(_work, i) for i in range(n_workers)]
        try:
            while done < total:
                try:
                    finished_batches.get(timeout=0.05)
                except queue.Empty:
                    if all(future.done() for future in futures):
                        break  # a worker stopped early: cancelled or failed
                    continue
                done += 1
                notify(done, total)
        except BaseException:
            stop_workers.set()  # a failing progress callback must not leave the pool running
            raise
        # The loop can end on an empty queue just before the last batches of
        # finished workers arrive in it; report those too.
        while True:
            try:
                finished_batches.get_nowait()
            except queue.Empty:
                break
            done += 1
            notify(done, total)
    for future in futures:
        future.result()  # re-raises the first worker exception, RunCancelled included
    for buf in buffers:
        out += buf


def _count_ray_hits(voxel_grid, min_corner, scale, res, origins, directions,
                    settings: PreprocessingSettings, point_ids, surface_normals, occupancy,
                    *, ray_batch_size: int):
    """Count how many rays visit each voxel with the fused Warp count kernel.

    Each (ray, voxel) pair counts at most once.  Voxels behind the ray's
    source surface (*point_ids* maps rays to rows of *surface_normals*) and
    its own skin (crossed by its plane, with max volume behind it;
    *occupancy* is the flat uint8 grid) are skipped.  Returns a flat int32
    tensor.  The carvers check first that Warp can run on the grid's device.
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
    # Warp launches run on Warp's own CUDA stream; the counts buffer is
    # shared zero-copy with torch, so synchronize before torch reads it.
    if device.type == "cuda":
        torch.cuda.synchronize()
    return counts

def _occupancy_flat(voxel_grid) -> torch.Tensor:
    """Flat contiguous uint8 copy of the max volume occupancy (1 = occupied)."""
    return (voxel_grid.reshape(-1) != 0).to(torch.uint8).contiguous()


def _carve_by_counts(voxel_grid, counts) -> torch.Tensor:
    """Remove every voxel visited by at least one ray."""
    keep = counts.view_as(voxel_grid) == 0
    return (voxel_grid.bool() & keep).to(voxel_grid.dtype)


class SunRaySet(NamedTuple):
    """Rays from the sample points toward the sun (:func:`sun_ray_set`)."""
    origins: torch.Tensor          # (N, 3) ray start points
    directions: torch.Tensor       # (N, 3) unit vectors toward the sun
    point_ids: torch.Tensor        # (N,) source sample point per ray
    surface_normals: torch.Tensor  # (P, 3) float32 normal per sample point


def sun_ray_set(device, sample_points, sample_normals, settings: PreprocessingSettings,
                datetimes) -> "SunRaySet | None":
    """The rays of time-based carving: from each sample point toward the sun
    at each of *datetimes* that it faces, on *device*.

    Uses ``epw_path``, ``min_altitude``, ``north_deg``, ``time_basis`` and
    the typed location (``latitude``, ``longitude``, ``time_zone``) of
    *settings*.  Returns None when no sun position is above
    ``min_altitude``.
    """
    # Sun directions in model coordinates (rotated by north_deg).
    sun_dirs = get_sun_vectors(
        settings.epw_path, datetimes, settings.min_altitude,
        north_deg=settings.north_deg, time_basis=settings.time_basis, site=site_of(settings),
    )
    if isinstance(sun_dirs, torch.Tensor):
        sun_arr = sun_dirs.clone().detach().to(device)
    else:
        sun_arr = torch.as_tensor(sun_dirs, dtype=torch.float32, device=device)
    if sun_arr.numel() == 0:
        return None
    # The 1e-9 guards against division by zero for a zero-length vector. It is
    # far below float32 precision (~1.2e-7), so unit vectors are unchanged.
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
    """Rays and weights of the sky-patch modes (:func:`sky_patch_ray_set`)."""
    origins: torch.Tensor                    # (N, 3) ray start points
    directions: torch.Tensor                 # (N, 3) unit vectors to patch centres
    patch_ids: torch.Tensor                  # (N,) sky patch per ray
    point_ids: torch.Tensor                  # (N,) int32 source sample point per ray
    surface_normals: torch.Tensor            # (P, 3) float32 normal per sample point
    point_weights: "torch.Tensor | None"     # (P,) edge_taper weight per sample point, or None
    patch_weights: torch.Tensor              # (145,) weight per sky patch for the mode, or (C,) per view cell
    sub_rays: "SkySubRays | None" = None     # jittered sub-rays per ray, or None: trace the patch centres
    incidence: bool = False                  # each ray counts its weight times cos θ to its surface (MODES[mode].incidence)
    lengths: "torch.Tensor | None" = None    # (N,) float32 length of each ray, or None: every ray ends at ray_length


def _without_zero_weight_points(device, sample_points, point_weights, ray_origins, ray_directions, patch_ids,
                                point_idx):
    """The rays of the points whose *point_weights* entry is above 0, and the weights as a tensor (or None).

    Raises ValueError when *point_weights* does not have one entry per sample point.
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
    """The rays of the view cells ``cell_range[0]`` to ``cell_range[1] - 1``, on *device*.

    One ray from each sample point toward every cell of the range that its
    surface faces in part; rays of points whose *point_weights* (edge_taper)
    entry is 0 are dropped.  The kernels trace each ray as ``ray_side(
    rays_per_patch) ** 2`` jittered sub-rays, at least 4, and skip those the
    surface does not face.  ``patch_ids`` index the whole cell list, and the
    cells and weights given to the kernels are those of all the cells, so a
    ray is traced the same way whatever range it is built in.

    Raises
    ------
    ValueError
        If *point_weights* does not have one entry per sample point.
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
    """One ray from each sample point toward every Tregenza patch on the outward side of its normal, on *device*.

    Returns ``(origins, directions, patch_ids, point_ids, sub_rays)``.  With
    *rays_per_patch* above 1 a ray stands for that many jittered sub-rays
    (*sub_rays*, else None), and is kept for every patch the surface faces
    in part, not only those whose centre it faces.
    """
    sky_dirs = fetch_tregenza_patch_directions(device)  # (P, 3) unit vectors to patch centres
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
    """The rays and weights of the sky-patch modes, on *device*.

    One ray from each sample point toward every Tregenza patch on the
    outward side of its normal; rays of points whose *point_weights*
    (edge_taper) entry is 0 are dropped.  The patch weights are those of
    ``settings.mode`` over the hours *hoys*; in the modes whose ``incidence``
    is set (irradiance, benefit) each traced ray counts its patch weight times
    cos θ to its surface's normal, which the kernels apply per ray or sub-ray.

    With ``settings.rays_per_patch`` above 1, the kernels trace each ray as
    that many jittered sub-rays (``sub_rays``), and a ray is kept for every
    patch the surface faces in part, not only those whose centre it faces.

    With *view_cells* the rays go toward the view cells instead, those of
    *cell_range* (default all), with the cells' weights
    (:func:`view_cell_ray_set`).

    Raises
    ------
    ValueError
        If *point_weights* does not have one entry per sample point.
    """
    if view_cells is not None:
        if cell_range is None:
            cell_range = (0, len(view_cells.weights))
        return view_cell_ray_set(device, sample_points, sample_normals, view_cells, cell_range,
                                 settings.rays_per_patch, point_weights)

    # --- 1) Ray generation ------------------------------------------------
    # point_idx maps each ray back to its source sample point, for the
    # behind-surface test and the per-point design weights (edge_taper).
    ray_origins, ray_directions, patch_ids, point_idx, sub_rays = tregenza_rays(
        device, sample_points, sample_normals, settings.rays_per_patch)
    surface_normals = torch.as_tensor(sample_normals, dtype=torch.float32, device=device)

    # --- 2) Per-point design weights (edge_taper) --------------------------
    # Fold sample-point weights into per-ray weighting; rays from
    # zero-weight points contribute nothing, so drop them before tracing.
    ray_origins, ray_directions, patch_ids, point_idx, pw_t = _without_zero_weight_points(
        device, sample_points, point_weights, ray_origins, ray_directions, patch_ids, point_idx)

    # --- 3) Patch weights: one value per sky patch for the chosen mode -----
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
    """cos θ between each ray and its source surface's normal (R,), float64, at least 0: the kernels' incidence term."""
    normals = surface_normals[point_ids.long()].to(torch.float64)
    return (directions.to(torch.float64) * normals).sum(dim=1).clamp_min(0.0)


_facing_margin_cache: "float | None" = None


def _tregenza_facing_margin() -> float:
    """:func:`sky_patches.patch_facing_margin` of the Tregenza patches, computed once."""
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
    """
    Time-based carving of a voxel grid with sun vectors for explicit datetimes.

    This builds a classical solar envelope by tracing rays toward the sun
    positions computed from the EPW location for the given datetimes. No
    scoring, normalization, or thresholding is applied here: any voxel
    visited by any ray is removed from the returned grid.

    Core procedure
      1. Compute sun vectors for the provided datetimes from the EPW file and
         drop those below ``settings.min_altitude``.
      2. For each surface sample point, build rays toward the sun directions
         on the outward side of its normal (dot product > 0).
      3. Trace each ray through the grid (exact Warp DDA when available),
         counting hits per voxel and skipping voxels behind the source surface.
      4. Remove every voxel visited by at least one ray.

    Parameters
    ----------
    voxel_grid : torch.Tensor, shape (X, Y, Z)
        Input occupancy grid on CPU or GPU.
    grid_origin : array_like, shape (3,)
        Minimum corner of the voxel volume in world coordinates.
    grid_extent : float
        Physical span of the cubic grid (meters).
    grid_resolution : int or (3,)
        Number of voxels along each axis (must represent a cube).
    sample_points : torch.Tensor or np.ndarray, shape (R, 3)
        Coordinates of R surface evaluation points.
    sample_normals : torch.Tensor or np.ndarray, shape (R, 3)
        Outward unit normals at each sample point.
    settings : PreprocessingSettings
        Settings used:
          - epw_path: path to EPW file used for sun positions.
          - min_altitude: degrees above horizon for filtering sun vectors.
          - north_deg: model north, degrees clockwise from +Y.
          - time_basis: "standard", "daylight_saving" or "solar", the clock
            *datetimes* are in.
          - ray_length: maximum traced distance along each ray.
    datetimes : Sequence[datetime.datetime]
        Timestamps for which sun vectors are generated, in local standard
        time, daylight saving time or true solar time (``settings.time_basis``).
    return_counts : bool, default False
        If True, return a 4th element: per-voxel hit counts (int32 array).
    return_rays : bool, default False
        If True, return the full ray set as host numpy arrays.  Off by
        default: at millions of rays this is hundreds of MB of
        device-to-host transfer that the pipeline never uses.
    ray_batch_size : int
        Rays processed per batch (0 = automatic); keyword only.
    blocking_mesh : BlockingMesh, optional
        Context and terrain: rays that hit it are dropped before counting.
    return_ray_drop : bool, default False
        If True, return a last element: the RayDrop (None without
        *blocking_mesh* and *obstacles*); keyword only.
    skin_occupancy : torch.Tensor, optional
        The solid mass the skin rule reads (whether a skin voxel has mass
        behind it): the max volume plus the context and the ground; default
        *voxel_grid*; keyword only.
    obstacles : ObstacleTable, optional
        The band obstacles: rays toward a sun position behind one are
        dropped before the context test and before counting; keyword only.

    Returns
    -------
    carved_grid : torch.Tensor, shape (X, Y, Z)
        Voxel grid after removing all cells intersected by any traced ray.
    ray_origins : np.ndarray, shape (N, 3), or None
        World-space ray start points (None unless *return_rays* is True).
    ray_directions : np.ndarray, shape (N, 3), or None
        Unit ray directions (None unless *return_rays* is True).
    counts : np.ndarray, shape (X*Y*Z,), int32, optional
        Per-voxel hit counts (flat).  Only returned when *return_counts* is True.
    """
    require_dda_backend(voxel_grid.device)
    _validate_cubic_resolution(grid_resolution, "carve_with_sun_rays")
    res = int(grid_resolution if isinstance(grid_resolution, int) else grid_resolution[0])

    rays = sun_ray_set(voxel_grid.device, sample_points, sample_normals, settings, datetimes)
    if rays is None:
        report_issue(
            "no_sun_vectors",
            "carve_with_sun_rays: no sun vectors above min_altitude; "
            "the grid is returned unmodified.",
        )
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

    # scale is the cubic grid extent in world units (meters), not per-voxel size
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
    """
    Score each voxel by the sky-patch weight of the rays that cross it.

    Each Tregenza sky patch gets a weight according to ``settings.mode``:
      • irradiance: cumulative direct + diffuse irradiance per patch (kWh/m²)
        from the EPW over the analysis hours (Ladybug sky matrix).
      • benefit: the same, counted only in hours cold enough for solar gains
        to offset heating (kWh/m²), optionally minus hot-hour irradiance
        (``include_harm``).
      • daylight: relative luminance of the CIE standard overcast sky times
        the patch solid angle.
      • radiative_cooling: long-wave cooling potential from the dew point and
        the Bliss angular law, normalized to sum to 1.

    With *view_cells* (the view mode) the rays go toward the view cells
    instead, each with its share of the view, always through sub-rays.
    The cells are traced in parts so that no part holds more than
    ``VIEW_RAYS_PER_PART`` point and cell pairs, and a part never spans two
    regions; the scores and the ray drop add up over the parts.  A
    sub-ray that goes down to its region's level closer than the region's
    "starts at" distance lands on land and is dropped like one the context
    blocks; once any region has a start, every part is tested, even
    without *blocking_mesh*.

    With *view_targets* (the view mode looking at targets) the rays go from
    each test point to each sample on the targets (``view_targets.
    target_ray_set``), as given, each ending 1 cm before its target.  The
    samples are traced in parts of at most ``VIEW_RAYS_PER_PART`` rays,
    none spanning two targets.  The context test keeps every ray and marks
    in a skip mask those *blocking_mesh* or *target_blocking_mesh* block,
    each tested up to the ray's end only; the RayDrop adds up over the parts.

    Procedure:
      1. Take the 145 Tregenza patch directions.
      2. Cast a ray from each sample point toward every patch on the outward
         side of its normal: toward the patch centre with
         ``settings.rays_per_patch`` 1, else ``rays_per_patch`` jittered
         sub-rays spread over the patch (one per cell of equal solid angle),
         each with that share of the patch weight.
      3. Trace the rays through the voxel volume and add each ray's patch
         weight (times its point weight, if given) to every voxel it visits
         in front of its source surface.

    No voxel is removed here: thresholding the scores into a keep/carve mask
    happens in ``api_core.thresholding``.

    Parameters
    ----------
    voxel_grid : torch.Tensor, shape (X, Y, Z)
        Occupancy grid; only its shape and device are used.
    grid_origin : array_like, shape (3,)
        Minimum corner of the voxel volume in world coordinates.
    grid_extent : float
        Physical span of the cubic grid (meters).
    grid_resolution : int or (3,)
        Number of voxels along each axis (must represent a cube).
    sample_points : np.ndarray, shape (R, 3)
        Coordinates of R surface evaluation points.
    sample_normals : np.ndarray, shape (R, 3)
        Outward-facing unit normals at each sample point.
    settings : PreprocessingSettings
        Settings used:
          - mode: weight mode selector.
          - epw_path: EPW file (irradiance and benefit).
          - dew_point_celsius, bliss_k, min_sky_elevation_deg: radiative_cooling.
          - balance_temperature, balance_offset, include_harm,
            simulated_weights_path: benefit.
          - north_deg: model north, degrees clockwise from +Y.
          - ray_length: maximum ray length.
          - rays_per_patch: rays traced per sky patch (1, 4, 9 or 16).
    hoys : Sequence[int]
        Hour-of-year indices (0..8759) of the analysis period, used by the
        EPW-based modes.
    return_rays : bool, default False
        If True, include the full ray set (host numpy arrays) in the
        result.  Off by default: at millions of rays this is hundreds of
        MB of device-to-host transfer that the pipeline never uses.
    point_weights : np.ndarray (R,), optional
        Per-sample-point design weights in [0, 1] (edge_taper): each ray's
        contribution is patch_weight × point_weight, and zero-weight rays
        are dropped before tracing.  None (default) = all points count
        fully.
    ray_batch_size : int
        Rays processed per batch (0 = automatic); keyword only.
    blocking_mesh : BlockingMesh, optional
        Context and terrain: rays that hit it are dropped before scoring;
        keyword only.
    skin_occupancy : torch.Tensor, optional
        The solid mass the skin rule reads, as in :func:`carve_with_sun_rays`;
        keyword only.
    view_cells : ViewCells, optional
        The cells of the view regions, for the view mode; *hoys* and the
        weight settings are then not read; keyword only.
    obstacles : ObstacleTable, optional
        The band obstacles: the rays, or with sub-rays each sub-ray, whose
        direction lies behind one are dropped before the context test and
        before scoring.  The view mode never takes them; keyword only.
    view_targets : view_targets.TargetSamples, optional
        The samples on the targets, for the view mode in place of
        *view_cells*; *hoys* and the weight settings are then not read, and
        ``settings.ray_length`` does not cut a target ray; keyword only.
    target_blocking_mesh : BlockingMesh, optional
        The criterion's targets, which block its own target rays (a target
        hides its own back) whatever *blocking_mesh* holds; only with
        *view_targets*; keyword only.

    Returns
    -------
    SkyPatchCarvingResult
        NamedTuple with fields:
        - ray_origins (N, 3): ray start points, or None unless return_rays.
        - ray_directions (N, 3): unit ray vectors, or None unless return_rays.
        - raw_voxel_scores (X*Y*Z,): accumulated weights per voxel (float32).
        - patch_weights (P,): weight per Tregenza sky patch, or per view cell.
        - ray_drop: the RayDrop of *obstacles*, *blocking_mesh* and the
          ground rule of the view regions, or None when none applies; with
          *view_targets*, of *blocking_mesh* and *target_blocking_mesh*
          (``rays_blocked_by_targets`` and ``weight_blocked_by_targets``
          count what the targets blocked of the rest).
        - view_parts: the cell range of each part (the sample range with
          *view_targets*), or None without either.
        - view_skip_bits: per part, the packed skip mask of its sub-rays
          (of its rays with *view_targets*), None when nothing was tested;
          None without either.
        - view_sub_rays: per part, the number of its sub-rays (of its rays
          with *view_targets*), or None without either.
        - view_heights (X*Y*Z,): per voxel, the height above the lowest
          sample point of the highest one whose sight line crosses it
          (``VIEW_HEIGHT_NONE`` where none does), traced with the scores
          under the same rules, or None without either.

    Raises
    ------
    ValueError
        If *point_weights* does not have one entry per sample point, if
        both *view_cells* and *view_targets* are given (or neither in the
        view mode), if *obstacles* come with either, or if
        *target_blocking_mesh* comes without *view_targets*.
    """

    # --- 0) Setup ----------------------------------------------------------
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
    scores = torch.zeros(voxel_grid.numel(), device=device)  # float32, flat X*Y*Z
    # The view mode's height field, traced with the scores: per voxel, the height above the lowest test point of the
    # highest point whose sight line crosses it.
    heights, point_heights = None, None
    if viewing:
        point_z = torch.as_tensor(np.asarray(sample_points)[:, 2], dtype=torch.float32, device=device)
        point_heights = point_z - point_z.min()
        heights = torch.full_like(scores, VIEW_HEIGHT_NONE)
    # Resolved after the first part's rays and context test exist, so the
    # automatic size reads the GPU memory those leave free.
    traced_batch_size = None

    # --- 1) Parts: the sky modes have one, the view cells and the targets as many as memory needs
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

    # The ground rule of the regions below the horizon: per cell, its region's
    # "starts at" distance (0: none) and level.  Once any cell has a start,
    # every part is tested with it (a reach of 0 leaves a cell's sub-rays
    # free), so the ray drop counts the sub-rays of every region and every
    # part has a skip mask.
    ground = None
    if view_cells is not None and np.any(view_cells.starts_at_m > 0.0):
        ground = (torch.as_tensor(view_cells.starts_at_m, dtype=torch.float32, device=device),
                  torch.as_tensor(view_cells.level_m, dtype=torch.float32, device=device))

    def progress_of(index):
        # Progress over all parts: part *index* of len(parts), each counted in its own batches.
        if len(parts) == 1:
            return None
        return lambda done, total: report_progress(index * total + done, len(parts) * total)

    context = active_context()

    # --- 2) Per part: rays, the context test, then scoring -----------------
    # Only one part's rays and skip mask are alive at a time; the single part
    # keeps them for the skin pass.
    # per_point: sub-ray counts and weights per test point, summed over parts; per_point_of_targets: the same for the
    # target rays. A RayDrop is made from the sums once every part is traced, so it adds up over the parts.
    ray_drop, per_point, per_point_of_targets = None, None, None
    skip_bits, sub_ray_counts, traced, kept = [], [], [], None
    for index, part in enumerate(parts):
        if context is not None:
            context.raise_if_cancelled()
        rays = rays_of(part)
        rays, skip, drop = drop_blocked(rays)
        if isinstance(drop, RayDrop):
            # Rays as given of the sky modes, which trace one part.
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
            kept = (rays, skip)
        del rays, skip, drop
    if per_point is not None:
        ray_drop = sub_ray_drop(*per_point)
    if per_point_of_targets is not None:
        ray_drop = per_point_of_targets.ray_drop()

    # --- 3) Own skin scores at least as much as the mass behind it ---------
    # So it is never kept once that mass is carved.  The skin pass reads the
    # finished scores: with several parts each part's rays are built again
    # and the largest value any part gives is kept.  The height field gets
    # the same pass, so own skin holds at least the height of the mass
    # behind it.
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

    # Thresholding lives in api_core.thresholding, so users can re-threshold
    # without re-tracing rays.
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
    """Cell ranges ``(start, end)`` of at most ``max_pairs // num_points`` cells each (at least one), none spanning two regions."""
    region_of_cell = np.asarray(region_of_cell)
    cells_per_part = max(1, int(max_pairs) // max(1, int(num_points)))
    bounds = [0, *(np.flatnonzero(np.diff(region_of_cell)) + 1).tolist(), len(region_of_cell)]
    return [(start, min(start + cells_per_part, end))
            for begin, end in zip(bounds[:-1], bounds[1:])
            for start in range(begin, end, cells_per_part)]


def drop_blocked_patch_rays(rays: SkyPatchRaySet, blocking_mesh: "BlockingMesh | None", ray_length: float,
                            ground=None, obstacles: "ObstacleTable | None" = None):
    """The rays the obstacles, the context and the terrain let through: ``(rays, skip, drop)``.

    The carver and the performance measure (:mod:`performance_measure`) both
    find their blocked rays here.

    With sub-rays, each sub-ray has its own direction, so the test runs per
    sub-ray and leaves *skip*, the uint8 status of each sub-ray (nonzero:
    not traced), instead of shortening the ray set; *drop* is the test's
    SkySubRayBlocking, whose sums per test point make the RayDrop.  A
    sub-ray behind one of *obstacles* is skipped before the mesh is tried.
    *ground* (view cells only, which always have sub-rays) adds the rule of
    :func:`ray_tracing.mesh_blocks_sky_sub_rays`: a sub-ray that lands
    before its region starts is dropped too.  Without sub-rays the rays
    behind an obstacle and then the rays the mesh blocks leave the set, and
    *drop* is the RayDrop.  Without *blocking_mesh*, *ground* and
    *obstacles*: the rays, None and None.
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
    """The rays traced (kernel threads) per ray of *rays*: its sub-rays, or 1 for rays as given."""
    return 1 if rays.sub_rays is None else int(rays.sub_rays.count)


def _target_parts_of(view_targets: "TargetSamples", num_points: int) -> "list[tuple[int, int]]":
    """The sample ranges of the target rays, at most ``VIEW_RAYS_PER_PART`` rays each (view_targets.target_parts)."""
    from .view_targets import target_parts
    return target_parts(view_targets.target_of_sample, num_points, VIEW_RAYS_PER_PART)


def _target_rays_of(device, sample_points, sample_normals, view_targets: "TargetSamples",
                    sample_range: "tuple[int, int]", point_weights) -> SkyPatchRaySet:
    """The target rays of the samples in *sample_range* (view_targets.target_ray_set), on *device*."""
    from .view_targets import target_ray_set
    return target_ray_set(device, sample_points, sample_normals, view_targets, sample_range, point_weights)


class _TargetRayBlocking(NamedTuple):
    """What the context test of target rays blocked, summed per test point, so that the sums of several parts give the
    RayDrop of all their rays.  Weights are float64, each ray's weight being its sample's times its point's."""
    rays_of_point: torch.Tensor              # (P,) rays built
    context_of_point: torch.Tensor           # (P,) of them, those the context and terrain blocked
    targets_of_point: torch.Tensor           # (P,) those the criterion's targets blocked of the ones the context left
    weight_of_point: torch.Tensor            # (P,) weight of the rays built
    context_weight_of_point: torch.Tensor
    targets_weight_of_point: torch.Tensor

    def plus(self, other: "_TargetRayBlocking") -> "_TargetRayBlocking":
        """The sums of these rays and of *other*'s (another part of the same test points)."""
        return _TargetRayBlocking(*(mine + theirs for mine, theirs in zip(self, other)))

    def ray_drop(self) -> RayDrop:
        """The RayDrop: a test point is fully blocked when it had rays and the context or the targets blocked them all."""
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
    """The context test of rays as given with a length each (the target rays): ``(rays, skip, blocking)``.

    Every ray stays in *rays*; *skip* is the uint8 status of each ray (1: blocked, not traced), so a part built again
    finds its blocked rays from the packed mask.  *blocking_mesh* (context and terrain) is tested first, then
    *target_blocking_mesh* (the criterion's targets) on the rays it left; *blocking* is the _TargetRayBlocking of the
    two.  Each ray starts ``_TARGET_TEST_ORIGIN_OFFSET_M`` off its test surface and is tested up to its length less that
    offset and ``view_targets.TARGET_END_OFFSET_M``: moving the start off the surface can bring the ray's end that much
    nearer the target's plane (as much as the whole offset for a test surface that faces the target head on, which
    would put the end on the face), so a ray never reaches the face it ends at.  Each mesh test is launched in slices of
    at most ``ray_tracing._SUB_RAYS_PER_MESH_LAUNCH`` rays, as the sub-rays of the view cells are, to stay under a GPU's
    display watchdog (a part holds up to ``VIEW_RAYS_PER_PART`` rays).  Without either mesh: the rays, None and None.
    """
    if rays.lengths is None:
        raise ValueError("_drop_blocked_by_length: the rays have no lengths; target rays end at their target")
    if blocking_mesh is None and target_blocking_mesh is None:
        return rays, None, None
    from .view_targets import TARGET_END_OFFSET_M
    from ..rays.ray_tracing import _SUB_RAYS_PER_MESH_LAUNCH   # read at each call, so a test can lower it
    device = rays.origins.device
    num_rays = int(rays.origins.shape[0])
    test_lengths = (rays.lengths - (_TARGET_TEST_ORIGIN_OFFSET_M + TARGET_END_OFFSET_M)).clamp_min(0.0)

    def blocked_by(mesh, which):
        """Whether *mesh* blocks each ray of the index tensor *which*, one launch per slice of it."""
        blocked = torch.zeros(int(which.numel()), dtype=torch.bool, device=device)
        for start in range(0, int(which.numel()), _SUB_RAYS_PER_MESH_LAUNCH):
            end = min(start + _SUB_RAYS_PER_MESH_LAUNCH, int(which.numel()))
            chosen = which[start:end]
            # max_t is not read: every ray is tested up to its own length.
            blocked[start:end] = mesh_blocks_rays(
                mesh, rays.origins[chosen], rays.directions[chosen], rays.point_ids[chosen], rays.surface_normals,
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
    """Trace *rays* (less the sub-rays *skip* marks) and add their weights to *scores* in place.

    *progress* is called with the batches done and their total after each batch (default :func:`report_progress`).
    With *heights* and *point_heights* (per sample point) each voxel scored also keeps in *heights* the largest
    point height of the rays that cross it.  The batches then run one after another on the CPU too: the parallel
    CPU workers each get a zeroed buffer that is added up at the end, which does not give a maximum, and Warp's CPU
    atomics are not atomic across threads, so the workers cannot share *heights* either.
    """
    device = scores.device
    per_ray = 1 if rays.sub_rays is None else rays.sub_rays.count  # traced rays (threads) per ray of the set
    total_rays = rays.origins.size(0)  # after facing and zero-weight filtering
    # The batch size counts traced rays, so a batch takes fewer rays with sub-rays.
    batch_size = max(1, traced_batch_size // per_ray)

    def _score_batch(start: int, end: int, buf) -> None:
        # Trace and accumulate in one Warp kernel, writing into buf.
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
        _run_batches(batch_ranges, _score_batch, scores, device, parallel=heights is None, progress=progress)

    # Warp launches run on Warp's own CUDA stream; wait for them before
    # torch reads the shared scores buffer.
    if device.type == "cuda":
        torch.cuda.synchronize()


def _follow_mass_behind_skin_of(rays: SkyPatchRaySet, skip, scores, grid_origin, grid_extent_m: float, res: int,
                                occupancy, ray_length: float):
    """:func:`_follow_mass_behind_skin` over the rays of *rays*, less the sub-rays *skip* marks."""
    return _follow_mass_behind_skin(
        scores, grid_origin, grid_extent_m, res, rays.origins,
        rays.directions, rays.point_ids, rays.surface_normals, occupancy,
        ray_length, patch_ids=rays.patch_ids, sub_rays=rays.sub_rays, skip=skip, ray_lengths=rays.lengths)


def _traced_rays(rays: SkyPatchRaySet, skip) -> "tuple[np.ndarray, np.ndarray]":
    """Host copies of the origins and directions of the rays traced: with sub-rays, those the surfaces face and the context lets through."""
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
        # Rays as given that the context test kept in the set but marked (the target rays).
        origins, directions = origins[skip == 0], directions[skip == 0]
    return origins.cpu().numpy(), directions.cpu().numpy()


def _tilt_angles_deg(horizontal_dirs, spec, north_deg) -> np.ndarray:
    """Tilt angle, in degrees above the horizon, for each horizontal unit
    direction (N, 2): the single angle, or the compass-octant entry of an
    8-element table [N, NE, E, SE, S, SW, W, NW].

    Raises
    ------
    ValueError
        If *spec* is neither a number nor 8 values.
    """
    if isinstance(spec, (int, float)) or np.isscalar(spec):
        return np.full((horizontal_dirs.shape[0],), float(spec), dtype=np.float64)
    table = np.asarray(spec, dtype=np.float64)
    if table.shape != (8,):
        raise ValueError(
            "tilted_plane_angle_deg must be a single number or an 8-length list [N, NE, E, SE, S, SW, W, NW]"
        )
    # Compute the model-space azimuth from +Y clockwise toward +X, then
    # subtract north_deg (model north, degrees clockwise from +Y) to get
    # the true compass azimuth of each direction.
    phi = (np.degrees(np.arctan2(horizontal_dirs[:, 0], horizontal_dirs[:, 1])) - float(north_deg) + 360.0) % 360.0
    # Octant bins are 45° wide (360° / 8). Adding half a bin (22.5°)
    # centres each bin on its direction (N = 0°, NE = 45°, E = 90°, ...),
    # so N covers 337.5° to 22.5°.
    idx = np.floor(((phi + 22.5) % 360.0) / 45.0).astype(np.int64)
    return table[idx]


def _tilted_directions(horizontal_dirs, alpha_deg) -> np.ndarray:
    """d = cos(a)*h + sin(a)*z_hat for horizontal unit directions h (N, 2):
    horizontal at a = 0, vertical at a = 90 deg."""
    alpha_rad = np.radians(alpha_deg)
    dirs = np.empty((horizontal_dirs.shape[0], 3), dtype=np.float64)
    dirs[:, :2] = np.cos(alpha_rad)[:, None] * horizontal_dirs
    dirs[:, 2] = np.sin(alpha_rad)
    return dirs


# Sample points closer than this many grid steps (in plan, on the same row)
# are neighbours on the test-surface outline; a pair whose normals differ is
# a turn of the outline.
_CORNER_NEIGHBOUR_STEPS = 1.5
# Two sample points closer than this, in metres, are in the same place.
_SAME_PLACE_M = 0.001
# Normals this close to opposite (back-to-back faces of a thin wall) have no
# corner to rotate around.
_CORNER_MAX_TURN_DEG = 179.0


def _corner_fan_rays(points, horizontal_normals, usable, spec, north_deg,
                     grid_step, cell_size, grid_top_z, grid_extent, ray_length):
    """Extra rays that rotate the tilted plane around convex turns of the
    test-surface outline.

    One ray per sample point along its own normal leaves a wedge between
    the rays of two panels that meet at a convex turn: the rays diverge,
    and columns between them are crossed by none. For every pair of
    neighbouring sample points (same row, at most 1.5 grid steps apart in
    plan) whose horizontal normals turn convexly, this casts rays at headings
    swept from the first point's normal to its neighbour's, spaced so that
    neighbouring rays are at most 0.9 voxels apart where they leave the
    grid. Rays in the first half of the sweep start at the first point, the
    rest at its neighbour, and each skips the voxels its source facade's
    plane passes through (the same own-skin rule as the sample points' own
    rays). Each ray takes the tilt angle of its own heading. Concave
    turns (rays converge) are skipped. Two walls can each have a sample point
    on their common edge. Such a pair is in the same place and does not show
    which kind of turn it is, so it is skipped too. The next points along the
    walls show the turn.
    A swept ray from point p caps a column at distance t at
    z_p + tan(angle) * t, never lower than the same angle measured from the
    nearest sample point.

    Parameters
    ----------
    points : (N, 3) float64
    horizontal_normals : (N, 2) float64
        Unit horizontal normals.
    usable : (N,) bool
        False for (nearly) horizontal surfaces, which have no facing direction.

    Returns
    -------
    directions : (F, 3) float64
    source_ids : (F,) int64
        Sample point each ray starts from (its origin and its facade plane).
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
    # For two points in the same place, the offset is only a rounding error. Its
    # direction means nothing.
    apart = np.linalg.norm(offset, axis=1) > _SAME_PLACE_M
    # True at an outside corner: each wall faces away from the other point.
    diverging = ((horizontal_normals[second] - horizontal_normals[first]) * offset).sum(axis=1) > 0.0

    # Horizontal reach of a ray before it leaves the grid (its top, its
    # plan diagonal, or ray_length), at the lowest tilt angle in use; the
    # angular step keeps rays within 0.9 voxels of each other out to that
    # reach.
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

    # Interior headings only: m = 1 .. k-1 of k equal steps (the end
    # headings are the two points' own rays).
    steps = np.ceil(np.abs(turn) / angular_step).astype(np.int64)
    rays_per_pair = steps - 1
    pair_of_ray = np.repeat(np.arange(first.size), rays_per_pair)
    starts = np.cumsum(rays_per_pair) - rays_per_pair
    m = np.arange(pair_of_ray.size) - starts[pair_of_ray] + 1
    fraction = m / steps[pair_of_ray]
    fan_heading = heading[first][pair_of_ray] + turn[pair_of_ray] * fraction
    fan_horizontal = np.stack([np.cos(fan_heading), np.sin(fan_heading)], axis=1)

    # The first half of the sweep starts at the first point, the second half
    # at its neighbour: every ray is within half the turn of its source
    # point's normal and leaves from in front of that point's facade.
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
    """
    Tilted-plane daylight carving.

    One ray per sample point:
      1) Project the surface normal onto the XY plane to get n_xy.
      2) Select the tilt angle α (single value or per-octant table).
      3) Form d = cos(α)·n_xy + sin(α)·ẑ and trace a ray along it.
    Every voxel at or above a visited cell in its (x, y) column is deleted:
    the ray traces the plane's section through that column, and everything
    above the plane is forbidden, not only the cells the ray crosses.

    Where the test-surface outline turns convexly (two panels meeting at an
    outside corner or a kink), the rays of the two panels diverge. Extra
    rays from the corner sweep the headings between the two normals, so the
    plane rotates around the corner instead of leaving the columns between
    the diverging rays standing (see :func:`_corner_fan_rays`).

    Parameters
    ----------
    voxel_grid, grid_origin, grid_extent, grid_resolution,
    sample_points, sample_normals :
        See :func:`carve_with_sun_rays` for shared parameter descriptions.
    settings : PreprocessingSettings
        Must contain ``tilted_plane_angle_deg``: a single angle in degrees
        above the horizon, or an 8-element list [N, NE, E, SE, S, SW, W, NW]
        looked up by the compass direction the surface faces (which uses
        ``north_deg``).
    return_counts : bool, default False
        If True, return a 4th element: per-voxel counts, propagated up each
        column (a voxel's count is the largest ray count at or below it).
    ray_batch_size : int
        Rays processed per batch (0 = automatic); keyword only.
    skin_occupancy : torch.Tensor, optional
        The solid mass the skin rule reads, as in :func:`carve_with_sun_rays`;
        keyword only.

    Returns
    -------
    carved_grid : torch.Tensor, shape (D, D, D)
    ray_origins : np.ndarray, shape (R, 3)
        The sample points (one ray each; the corner rays are not included).
    ray_directions : np.ndarray, shape (R, 3)
    counts : np.ndarray, shape (D*D*D,), int32, optional
        Only returned when *return_counts* is True.

    Raises
    ------
    ValueError
        If ``tilted_plane_angle_deg`` is neither a number nor 8 values.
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

    # Project surface normals onto the XY (horizontal) plane: the result is
    # the horizontal direction each test surface faces, which the tilt angle
    # is measured up from and which selects the octant (N, NE, E, ...).
    n_xy = norms_np.copy()
    n_xy[:, 2] = 0.0
    lens = np.linalg.norm(n_xy[:, :2], axis=1, keepdims=True)
    # A horizontal component below 0.05 means the normal is within about 3°
    # of vertical (roofs, courtyard floors): no usable facade direction.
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

    # Assign a tilt angle to each sample point.
    # Scalar: all surfaces share the same angle.
    # 8-element list: each surface gets an angle based on the compass octant
    # its horizontal normal faces ([N, NE, E, SE, S, SW, W, NW]).
    spec = settings.tilted_plane_angle_deg
    alpha_deg = _tilt_angles_deg(n_xy[:, :2], spec, settings.north_deg).astype(np.float32)

    alpha_rad = np.radians(alpha_deg).astype(np.float32)

    # Ray direction d = cos(a)*n_xy + sin(a)*z_hat: horizontal and outward
    # at a = 0, vertical at a = 90 deg, a deg above the horizon in between.
    dirs_np = (
        np.cos(alpha_rad)[:, None] * n_xy
        + np.sin(alpha_rad)[:, None] * np.array([[0.0, 0.0, 1.0]], dtype=np.float32)
    )
    dirs_np /= np.maximum(np.linalg.norm(dirs_np, axis=1, keepdims=True), 1e-9)
    dirs_np = dirs_np.astype(np.float32)

    # Rotate the plane around convex turns of the outline: without these
    # rays, columns between the diverging rays of two panels stay standing.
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
    # Corner rays use their source sample point's facade plane, for both the
    # in-front test and the own-skin rule.
    ray_point_ids = torch.from_numpy(source_ids).to(device)
    surface_normals = torch.from_numpy(norms_np).to(device)
    counts = _count_ray_hits(
        voxel_grid, grid_min_corner, float(grid_extent), side_len,
        origins_tensor, dirs_tensor, settings,
        ray_point_ids, surface_normals, occupancy,
        ray_batch_size=ray_batch_size,
    )

    # Propagate counts up each (x, y) column (running maximum along z), so
    # every cell at or above a visited cell is carved. Visits to empty cells
    # count too: a ray passing over a low roof still bounds the mass above it.
    def _up_columns(c):
        return torch.cummax(c.view(side_len, side_len, side_len), dim=2).values.reshape(-1)

    counts = _up_columns(counts)
    # Own skin goes with the mass behind it (that mass's final state, so
    # after the column pass), and then takes its own column with it.
    counts = _up_columns(_follow_mass_behind_skin(
        counts, grid_min_corner, float(grid_extent), side_len,
        origins_tensor, dirs_tensor, ray_point_ids, surface_normals, occupancy,
        float(settings.ray_length)))
    carved_grid = _carve_by_counts(voxel_grid, counts)

    if not return_counts:
        return carved_grid, pts_np, dirs_np
    return carved_grid, pts_np, dirs_np, counts.detach().cpu().numpy()
