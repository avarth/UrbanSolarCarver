"""Make rays and trace them through the voxel grid or the context.

The tracing functions check their input, turn PyTorch tensors into Warp arrays
and start one of the kernels in warp_kernels.py. They do not check whether Warp
can run. Call `require_dda_backend` before them.

Contents
--------
- Rays: `generate_sky_patch_rays` and `generate_sun_rays` make one ray for each
  test point and each direction that its surface faces.
- Sums per voxel: `trace_and_score_dda` and `trace_and_count_dda`. Then
  `follow_mass_behind_skin_dda` corrects the outer voxels of a building that has
  a test surface.
- Sun or sky that nothing blocks: `trace_point_access_dda` gives it per test
  point for one building, and `trace_min_bin_dda` in total for many cutoffs at
  once. A cutoff is a score, and the voxels that score higher are carved.
- Context and terrain: `mesh_blocks_rays` and `mesh_blocks_sky_sub_rays`.
- Memory: `auto_batch_size`.

Conventions
-----------
The Background of carving.py explains the terms, such as test point, context,
skin and view cell. The ending `_dda` stands for digital differential analyser,
the method that moves a ray from voxel to voxel.

Lengths are in metres and +Z points up. Directions and normals are unit vectors.
A normal of zero stands for a person who looks in every direction. The grid is a
cube, and all coordinates of a call are in one frame.

Shapes are given with P for test points, R for rays, V for sky patches, N for
sub-rays per ray (1 if the rays are not split) and res for voxels per axis. The
view mode uses its view cells, or the samples on its view targets, in place of
the sky patches.

All tensors of a call must be on the same device. For the functions that change
a tensor in place:

- On CUDA they return before the kernel has finished. Call
  `torch.cuda.synchronize` before you read the result.
- On the CPU, calls that run at the same time must not write to the same tensor,
  because Warp's additions are then not safe.
"""

import logging
from typing import NamedTuple, Optional, Tuple

import numpy as np
import torch

from ..compute_device import warp_device_name
from .warp_kernels import _warp_available

if _warp_available:
    import warp as wp
    from .warp_kernels import (
        _dda_first_hit_access_kernel, _dda_fused_count_kernel, _dda_fused_score_kernel,
        _dda_fused_score_max_kernel, _dda_fused_score_pw_kernel, _dda_min_bin_kernel, _mesh_any_hit_kernel,
        _Grid, _mesh_any_hit_sky_kernel, _Rays,
        _skin_follows_mass_behind_kernel, _sky_sub_ray_directions_kernel,
    )

log = logging.getLogger(__name__)


def _surface_args(num_rays, point_ids, surface_normals, occupancy, device_str, who):
    """Return the Warp inputs for the test surfaces and their skin.

    Without `surface_normals`, `front_test` is 0. Without `occupancy`,
    `skin_rule` is 0. The array that belongs to the flag is then a placeholder
    that the kernels do not read.

    Parameters
    ----------
    who : str
        Name of the calling function, for the error messages.

    Returns
    -------
    tuple
        `point_ids`, `normals`, `front_test`, `skin_rule` and `skin_occupancy`,
        as in `_Rays`.
    """
    if surface_normals is not None and point_ids is None:
        raise ValueError(f"{who}: surface_normals and point_ids must be provided together")
    if occupancy is not None and surface_normals is None:
        raise ValueError(f"{who}: occupancy requires surface_normals and point_ids")
    # The kernels always read the test point of a ray, so this array needs one
    # entry per ray.
    ids = (wp.from_torch(point_ids.contiguous().int()) if point_ids is not None
           else wp.zeros(num_rays, dtype=int, device=device_str))
    if occupancy is None:
        occ, skin_rule = wp.zeros(1, dtype=wp.uint8, device=device_str), 0
    else:
        occ, skin_rule = _occupancy_array(occupancy), 1
    if surface_normals is None:
        return ids, wp.zeros(1, dtype=wp.vec3, device=device_str), 0, skin_rule, occ
    return (ids, wp.from_torch(surface_normals.contiguous().float(), dtype=wp.vec3), 1,
            skin_rule, occ)


def _occupancy_array(occupancy: torch.Tensor):
    """Return a grid as a flat Warp array of uint8, nonzero where occupied."""
    flat = occupancy.reshape(-1)
    if flat.dtype != torch.uint8:
        flat = (flat != 0).to(torch.uint8)
    return wp.from_torch(flat.contiguous(), dtype=wp.uint8)


class SkySubRays(NamedTuple):
    """Division of each ray to a sky patch into sub-rays.

    One ray per patch leaves gaps of 11 to 14 degrees, in which voxels far from
    the test surface get no score. Sub-rays fill these gaps. The kernels
    calculate their directions, so that they need no memory.

    Attributes
    ----------
    side : int
        Number of parts along each side of the patch, from 2 to 16. Each of the
        `side` by `side` parts gets one sub-ray, at a pseudo-random place. With
        more than 256 parts, neighbouring patches would share pseudo-random
        numbers.
    patch_cells : (V, 4) float32 tensor
        Extent of each patch, from `fetch_tregenza_patch_cells`, or of each view
        cell.

    Notes
    -----
    Each of the N = side² sub-rays carries 1/N of the weight of the patch. In a
    list with one entry per sub-ray, sub-ray k of ray r is at r * N + k.
    """
    side: int
    patch_cells: torch.Tensor

    @property
    def count(self) -> int:
        """Return the number of sub-rays per ray."""
        return self.side * self.side


def _sub_ray_args(sub_rays: Optional[SkySubRays], skip, num_rays: int, surface_normals, device_str, who):
    """Return the Warp inputs for the sub-rays and for the rays to leave out.

    Returns
    -------
    tuple
        Number of threads, then `sub_side`, `patch_cells`, `use_skip` and
        `skip`, as in `_Rays`.
    """
    if sub_rays is None:
        side, cells, dim = 0, wp.zeros(1, dtype=wp.vec4, device=device_str), num_rays
    else:
        if sub_rays.side < 2:
            raise ValueError(f"{who}: sub_rays.side must be at least 2, got {sub_rays.side}")
        if surface_normals is None:
            raise ValueError(f"{who}: sub_rays require surface_normals (sub-rays facing away are skipped)")
        side, dim = int(sub_rays.side), num_rays * sub_rays.count
        cells = wp.from_torch(sub_rays.patch_cells.contiguous().float(), dtype=wp.vec4)
    if skip is None:
        return dim, side, cells, 0, wp.zeros(1, dtype=wp.uint8, device=device_str)
    if skip.dtype != torch.uint8 or skip.numel() != dim:
        raise ValueError(f"{who}: skip must be a uint8 tensor of {dim} entries, one per traced ray")
    return dim, side, cells, 1, wp.from_torch(skip.contiguous(), dtype=wp.uint8)


def _ray_length_args(ray_lengths, num_rays: int, sub_rays: Optional[SkySubRays], device_str, who):
    """Return the Warp inputs for rays that each have their own length.

    Returns
    -------
    tuple
        `use_ray_lengths` and `ray_lengths`, as in `_Rays`.
    """
    if ray_lengths is None:
        return 0, wp.zeros(1, dtype=float, device=device_str)
    if sub_rays is not None:
        raise ValueError(f"{who}: ray_lengths cannot be given with sub_rays (a length is per ray, not per sub-ray)")
    if ray_lengths.numel() != num_rays:
        raise ValueError(f"{who}: ray_lengths must have {num_rays} entries, one per ray, "
                         f"got {ray_lengths.numel()}")
    if warp_device_name(ray_lengths.device) != device_str:
        # The kernel would use an address of the other device.
        raise ValueError(f"{who}: ray_lengths are on {ray_lengths.device}, the rays on {device_str}; "
                         f"build the lengths on the rays' device")
    return 1, wp.from_torch(ray_lengths.reshape(-1).contiguous().float())


def _require_normals_for_incidence(incidence: bool, surface_normals, caller: str) -> None:
    """Raise an error if `incidence` is asked for without normals."""
    if incidence and surface_normals is None:
        raise ValueError(f"{caller}: incidence needs surface_normals")


def _ray_inputs(who, origins, ray_dirs, ray_length, point_ids, surface_normals, skin_occupancy, *, patch_ids=None,
                patch_weights=None, point_weights=None, incidence=False, sub_rays=None, skip=None, ray_lengths=None):
    """Return the rays in the form that every grid kernel takes.

    Parameters
    ----------
    who : str
        Name of the calling function, for the error messages.
    skin_occupancy : tensor or None
        The solid mass before the carving, called `occupancy` in
        `trace_and_score_dda`. The other parameters are as there.

    Returns
    -------
    rays : _Rays
    thread_count : int
        Number of rays, or of sub-rays if the rays are split.
    """
    _require_normals_for_incidence(incidence, surface_normals, who)
    num_rays = origins.shape[0]
    device_str = warp_device_name(origins.device)
    rays = _Rays()
    rays.origins = wp.from_torch(origins.contiguous().float(), dtype=wp.vec3)
    rays.directions = wp.from_torch(ray_dirs.contiguous().float(), dtype=wp.vec3)
    rays.max_t = float(ray_length)
    rays.incidence = int(incidence)
    rays.point_ids, rays.normals, rays.front_test, rays.skin_rule, rays.skin_occupancy = _surface_args(
        num_rays, point_ids, surface_normals, skin_occupancy, device_str, who)
    thread_count, rays.sub_side, rays.patch_cells, rays.use_skip, rays.skip = _sub_ray_args(
        sub_rays, skip, num_rays, surface_normals, device_str, who)
    rays.use_ray_lengths, rays.ray_lengths = _ray_length_args(ray_lengths, num_rays, sub_rays, device_str, who)
    rays.use_patch_ids = 0 if patch_ids is None else 1
    rays.patch_ids = (wp.zeros(1, dtype=int, device=device_str) if patch_ids is None
                      else wp.from_torch(patch_ids.contiguous().int()))
    rays.patch_weights = _weight_array(patch_weights, device_str)
    rays.use_point_weights = 0 if point_weights is None else 1
    rays.point_weights = _weight_array(point_weights, device_str)
    return rays, thread_count


def _weight_array(weights, device_str):
    """Return weights as a Warp array, or a placeholder for None."""
    if weights is None:
        return wp.zeros(1, dtype=float, device=device_str)
    return wp.from_torch(weights.contiguous().float())


def _grid_input(min_corner, scale, resolution):
    """Return the voxel grid in the form that every grid kernel takes."""
    grid = _Grid()
    grid.origin = wp.vec3(float(min_corner[0]), float(min_corner[1]), float(min_corner[2]))
    grid.cell_size = float(scale / resolution)
    grid.resolution = int(resolution)
    return grid


def trace_and_score_dda(
    min_corner: Tuple[float, float, float],
    scale: float,
    resolution: int,
    origins: torch.Tensor,
    ray_dirs: torch.Tensor,
    patch_ids: torch.Tensor,
    patch_weights: torch.Tensor,
    scores: torch.Tensor,
    ray_length: float,
    point_ids: "torch.Tensor | None" = None,
    point_weights: "torch.Tensor | None" = None,
    surface_normals: "torch.Tensor | None" = None,
    occupancy: "torch.Tensor | None" = None,
    sub_rays: "SkySubRays | None" = None,
    skip: "torch.Tensor | None" = None,
    incidence: bool = False,
    max_values: "torch.Tensor | None" = None,
    point_values: "torch.Tensor | None" = None,
    ray_lengths: "torch.Tensor | None" = None,
) -> None:
    """Add the weight of each ray to every voxel that can block it.

    The score of a voxel is the sun, sky or view that it would block if it were
    solid. It is the total weight of the rays that it can block.

    Parameters
    ----------
    min_corner : tuple of float
        Lower corner of the grid.
    scale : float
        Edge length of the whole grid.
    resolution : int
        Voxels per axis.
    origins, ray_dirs : (R, 3) tensors
        Start and direction of each ray. With `sub_rays`, the directions are not
        used.
    patch_ids : (R,) tensor
        Sky patch of each ray.
    patch_weights : (V,) tensor
        Weight of each sky patch.
    scores : (res**3,) float32 tensor
        Changed in place. Must be contiguous.
    ray_length : float
        Length of all rays.
    point_ids : (R,) tensor, optional
        Test point of each ray. Needed with `surface_normals`,
        `point_weights` or `max_values`. It is an error to give it with neither
        `surface_normals` nor `point_weights`.
    point_weights : (P,) tensor, optional
        Factor from 0 to 1 for each test point, as in
        `carve_with_sky_patch_rays`.
    surface_normals : (P, 3) tensor, optional
        Normal of each test point. With it, a voxel counts only if it can block
        a ray from the test surface, see `_voxel_counts` in warp_kernels.py.
        Without it, every voxel counts.
    occupancy : (res**3,) or (res, res, res) tensor, optional
        All solid mass before the carving, nonzero where solid: the maximum
        volume, the context and the ground. Columns of the maximum volume that
        contain context are left out, because nothing is built there. With this
        array, an occupied voxel in the plane of the test surface counts too if
        there is no mass behind it. Needs `surface_normals`.
    sub_rays : SkySubRays, optional
        Division of the rays into sub-rays. Needs `surface_normals`.
    skip : (R * N,) uint8 tensor, optional
        Nonzero for each ray or sub-ray that is left out, for example because
        the context blocks it. The order is described in `SkySubRays`.
    incidence : bool, default False
        Whether to multiply by the cosine of incidence. Needs `surface_normals`.
    max_values : (res**3,) float32 tensor, optional
        Largest point value per voxel, over the test points whose rays add to
        its score. Changed in place, but a larger value that is already there
        stays. Must be contiguous.
    point_values : (P,) tensor, optional
        Value of each test point. The view mode gives the heights, so
        `max_values` holds the height of the highest test point whose view the
        voxel blocks.
    ray_lengths : (R,) float32 tensor, optional
        Length of each ray, in place of `ray_length`, for rays that end at a
        view target. Only with `max_values` and without `sub_rays`.

    Raises
    ------
    ValueError
        If an input is missing that another one needs, if `skip` or
        `ray_lengths` has the wrong length, or if `scores` or `max_values` is
        not a contiguous float32 tensor. No other length is checked, not even
        that of `scores`.

    Notes
    -----
    Each ray or sub-ray adds this weight, where θ is the angle between its
    direction and the normal, and cos θ is left out without `incidence`:

        patch_weights[patch] * point_weights[point] * cos θ / N
    """
    if ray_lengths is not None and max_values is None:
        raise ValueError("trace_and_score_dda: ray_lengths need max_values "
                         "(only the scoring kernel that keeps maxima reads them)")
    if (max_values is None) != (point_values is None):
        raise ValueError("trace_and_score_dda: max_values and point_values must be provided together")
    if max_values is not None:
        if point_ids is None:
            raise ValueError("trace_and_score_dda: max_values and point_values need point_ids")
        if not max_values.is_contiguous() or max_values.dtype != torch.float32:
            raise ValueError("trace_and_score_dda: max_values must be a contiguous float32 tensor "
                             "(in-place update would silently fail on a copy)")
    num_rays = origins.shape[0]
    if num_rays == 0:
        return
    if point_ids is not None and point_weights is None and surface_normals is None:
        raise ValueError(
            "trace_and_score_dda: point_ids must be provided together with "
            "point_weights or surface_normals"
        )
    if point_weights is not None and point_ids is None:
        raise ValueError(
            "trace_and_score_dda: point_ids and point_weights must be "
            "provided together"
        )
    _require_normals_for_incidence(incidence, surface_normals, "trace_and_score_dda")
    if not scores.is_contiguous() or scores.dtype != torch.float32:
        raise ValueError(
            "trace_and_score_dda: scores must be a contiguous float32 tensor "
            "(in-place update would silently fail on a copy)"
        )
    rays, thread_count = _ray_inputs(
        "trace_and_score_dda", origins, ray_dirs, ray_length, point_ids, surface_normals, occupancy,
        patch_ids=patch_ids, patch_weights=patch_weights, point_weights=point_weights, incidence=incidence,
        sub_rays=sub_rays, skip=skip, ray_lengths=ray_lengths)
    inputs = [rays, _grid_input(min_corner, scale, resolution), wp.from_torch(scores)]
    kernel = _dda_fused_score_kernel
    if max_values is not None:
        kernel = _dda_fused_score_max_kernel
        inputs += [wp.from_torch(max_values), wp.from_torch(point_values.contiguous().float())]
    elif point_weights is not None:
        kernel = _dda_fused_score_pw_kernel
    wp.launch(kernel, dim=thread_count, inputs=inputs, device=warp_device_name(origins.device))


def trace_point_access_dda(
    min_corner: Tuple[float, float, float],
    scale: float,
    resolution: int,
    origins: torch.Tensor,
    ray_dirs: torch.Tensor,
    patch_ids: torch.Tensor,
    patch_weights: torch.Tensor,
    access: torch.Tensor,
    ray_length: float,
    occupancy: torch.Tensor,
    point_ids: torch.Tensor,
    point_weights: "torch.Tensor | None" = None,
    surface_normals: "torch.Tensor | None" = None,
    skin_occupancy: "torch.Tensor | None" = None,
    sub_rays: "SkySubRays | None" = None,
    incidence: bool = False,
    skip: "torch.Tensor | None" = None,
    ray_lengths: "torch.Tensor | None" = None,
) -> None:
    """Add the weight of each ray to the open or blocked sum of its test point.

    Measures how much sun, sky or view the test points keep past a building. A
    ray is blocked if it meets an occupied voxel that counts (see
    `surface_normals` in `trace_and_score_dda`). Otherwise it is open.

    Parameters that are not listed are as in `trace_and_score_dda`.

    Parameters
    ----------
    access : (2 * P,) float64 tensor
        Changed in place: the open weight of each test point, then the blocked
        weight of each. Must be contiguous.
    occupancy : (res**3,) or (res, res, res) tensor
        The building to evaluate, nonzero where occupied.
    skin_occupancy : tensor of the same shape, optional
        The solid mass before the carving. Needed if `occupancy` is already
        carved. Otherwise a skin voxel that is left in front of carved mass
        would block the rays of its own test surface. None means `occupancy`. It
        has no effect without `surface_normals`.
    ray_lengths : (R,) float32 tensor, optional
        Length of each ray, in place of `ray_length`. Only without `sub_rays`.

    Raises
    ------
    ValueError
        If an input is missing that another one needs, if `skip` or
        `ray_lengths` has the wrong length, or if `access` is not a contiguous
        float64 tensor of even length. The length of `access` is not compared
        with the test points.

    Notes
    -----
    Rays that `skip` leaves out are added to neither sum. The same holds for
    sub-rays that the test surface does not face.
    """
    num_rays = origins.shape[0]
    if num_rays == 0:
        return
    if not access.is_contiguous() or access.dtype != torch.float64 or access.numel() % 2:
        raise ValueError(
            "trace_point_access_dda: access must be a contiguous float64 tensor "
            "of 2 * num_points entries"
        )
    skin = None
    if surface_normals is not None:
        skin = occupancy if skin_occupancy is None else skin_occupancy
    rays, thread_count = _ray_inputs(
        "trace_point_access_dda", origins, ray_dirs, ray_length, point_ids, surface_normals, skin,
        patch_ids=patch_ids, patch_weights=patch_weights, point_weights=point_weights, incidence=incidence,
        sub_rays=sub_rays, skip=skip, ray_lengths=ray_lengths)
    wp.launch(
        _dda_first_hit_access_kernel,
        dim=thread_count,
        inputs=[rays, _grid_input(min_corner, scale, resolution), _occupancy_array(occupancy),
                wp.from_torch(access, dtype=wp.float64), int(access.numel() // 2)],
        device=warp_device_name(origins.device),
    )


def trace_min_bin_dda(
    min_corner: Tuple[float, float, float],
    scale: float,
    resolution: int,
    origins: torch.Tensor,
    ray_dirs: torch.Tensor,
    patch_ids: torch.Tensor,
    patch_weights: torch.Tensor,
    out: torch.Tensor,
    ray_length: float,
    bin_of_voxel: torch.Tensor,
    bin_count: int,
    point_ids: torch.Tensor,
    point_weights: "torch.Tensor | None" = None,
    surface_normals: "torch.Tensor | None" = None,
    skin_occupancy: "torch.Tensor | None" = None,
    sub_rays: "SkySubRays | None" = None,
    incidence: bool = False,
    skip: "torch.Tensor | None" = None,
    cell_count: int = 0,
    ray_lengths: "torch.Tensor | None" = None,
) -> None:
    """Add each ray's weight to the smallest bin among its blocking voxels.

    Gives the open weight for many cutoffs with one pass over the rays. The open
    weight is the weight of the rays that nothing blocks. A bin is a group of
    voxels that the same cutoffs carve. The bins are numbered from 0, from low
    to high scores, so a falling cutoff carves the highest bin first. A ray is
    therefore open once the voxel with its smallest bin is carved. If the voxels
    of the bins up to j remain, the open weight is the sum of the entries of
    `out` from j + 1 to `bin_count`.

    Parameters that are not listed are as in `trace_and_score_dda`.

    Parameters
    ----------
    out : (bin_count + 1 + P + cell_count,) float64 tensor
        Changed in place. Must be contiguous. It holds, in this order:

        - the weight of the rays per smallest bin;
        - one entry for the rays that no occupied voxel blocks;
        - the weight of these open rays per test point;
        - the weight of these open rays per sky patch.
    bin_of_voxel : (res**3,) or (res, res, res) int32 tensor
        Bin of each voxel, from 0. `bin_count` or more means an empty voxel.
    bin_count : int
        Number of bins.
    skin_occupancy : (res**3,) or (res, res, res) tensor, optional
        The solid mass before the carving. None means the voxels with a bin
        below `bin_count`. It has no effect without `surface_normals`.
    cell_count : int, default 0
        Number of sky patches in `out`. 0 leaves out these entries.
    ray_lengths : (R,) float32 tensor, optional
        Length of each ray, in place of `ray_length`. Only without `sub_rays`.

    Raises
    ------
    ValueError
        If an input is missing that another one needs, if `skip` or
        `ray_lengths` has the wrong length, if `out` is not a contiguous float64
        tensor, or if `bin_of_voxel` is not int32. Also if `out` has no entries
        for test points. Their number is not compared with the test points.
    """
    num_rays = origins.shape[0]
    if num_rays == 0:
        return
    cell_count = int(cell_count)
    if (not out.is_contiguous() or out.dtype != torch.float64 or cell_count < 0
            or out.numel() <= bin_count + 1 + cell_count):
        raise ValueError("trace_min_bin_dda: out must be a contiguous float64 tensor of "
                         "bin_count + 1 + num_points + cell_count entries")
    if bin_of_voxel.dtype != torch.int32:
        raise ValueError("trace_min_bin_dda: bin_of_voxel must be an int32 tensor")
    bins = bin_of_voxel.reshape(-1).contiguous()
    skin = None
    if surface_normals is not None:
        skin = (bins < bin_count) if skin_occupancy is None else skin_occupancy
    rays, thread_count = _ray_inputs(
        "trace_min_bin_dda", origins, ray_dirs, ray_length, point_ids, surface_normals, skin,
        patch_ids=patch_ids, patch_weights=patch_weights, point_weights=point_weights, incidence=incidence,
        sub_rays=sub_rays, skip=skip, ray_lengths=ray_lengths)
    wp.launch(
        _dda_min_bin_kernel,
        dim=thread_count,
        inputs=[rays, _grid_input(min_corner, scale, resolution), wp.from_torch(bins, dtype=wp.int32), int(bin_count),
                wp.from_torch(out, dtype=wp.float64), int(out.numel() - cell_count), cell_count],
        device=warp_device_name(origins.device),
    )


def trace_and_count_dda(
    min_corner: Tuple[float, float, float],
    scale: float,
    resolution: int,
    origins: torch.Tensor,
    ray_dirs: torch.Tensor,
    counts: torch.Tensor,
    ray_length: float,
    point_ids: "torch.Tensor | None" = None,
    surface_normals: "torch.Tensor | None" = None,
    occupancy: "torch.Tensor | None" = None,
) -> None:
    """Count the rays that each voxel can block.

    For rays that all weigh the same, such as those to the positions of the sun.

    Parameters that are not listed are as in `trace_and_score_dda`.

    Parameters
    ----------
    counts : (res**3,) int32 tensor
        Changed in place. Must be contiguous.

    Raises
    ------
    ValueError
        If `counts` is not a contiguous int32 tensor, or if `surface_normals` is
        given without `point_ids`, or `occupancy` without `surface_normals`.
    """
    num_rays = origins.shape[0]
    if num_rays == 0:
        return
    if not counts.is_contiguous() or counts.dtype != torch.int32:
        raise ValueError(
            "trace_and_count_dda: counts must be a contiguous int32 tensor "
            "(in-place update would silently fail on a copy)"
        )
    rays, thread_count = _ray_inputs(
        "trace_and_count_dda", origins, ray_dirs, ray_length, point_ids, surface_normals, occupancy)
    wp.launch(
        _dda_fused_count_kernel,
        dim=thread_count,
        inputs=[rays, _grid_input(min_corner, scale, resolution), wp.from_torch(counts)],
        device=warp_device_name(origins.device),
    )


def follow_mass_behind_skin_dda(
    min_corner: Tuple[float, float, float],
    scale: float,
    resolution: int,
    origins: torch.Tensor,
    ray_dirs: torch.Tensor,
    point_ids: torch.Tensor,
    surface_normals: torch.Tensor,
    occupancy: torch.Tensor,
    values: torch.Tensor,
    ray_length: float,
    patch_ids: "torch.Tensor | None" = None,
    sub_rays: "SkySubRays | None" = None,
    skip: "torch.Tensor | None" = None,
    ray_lengths: "torch.Tensor | None" = None,
) -> torch.Tensor:
    """Return values with each skin voxel raised to that of the voxel behind.

    Rays from a test surface on the maximum volume do not count the outer voxels
    of its building, the skin. The skin would therefore stay when the mass
    behind it is carved. Each skin voxel that a ray crosses gets the value of
    the voxel behind it, if that is larger. A voxel at the corner of two facades
    has a voxel behind it for each facade, and gets the larger value.

    Parameters that are not listed are as in `trace_and_score_dda`. Give the
    same rays that made the values.

    Parameters
    ----------
    occupancy : (res**3,) or (res, res, res) tensor
        As in `trace_and_score_dda`. A skin voxel is only changed if it and the
        voxel behind it are occupied.
    values : (res**3,) int32 or float32 tensor
        Finished counts or scores. Not changed.
    patch_ids : (R,) tensor, optional
        Only needed with `sub_rays`.
    ray_lengths : (R,) float32 tensor, optional
        Length of each ray, in place of `ray_length`. Only without `sub_rays`.

    Returns
    -------
    (res**3,) tensor
        Same type as `values`. It can be read at once.

    Raises
    ------
    ValueError
        If `values` has another type, if an input is missing that another one
        needs, or if `skip` or `ray_lengths` has the wrong length.
    """
    if values.dtype not in (torch.int32, torch.float32):
        raise ValueError("follow_mass_behind_skin_dda: values must be int32 or float32")
    values_in = values.reshape(-1).contiguous()
    values_out = values_in.clone()
    num_rays = origins.shape[0]
    if num_rays == 0:
        return values_out
    wp_dtype = wp.int32 if values.dtype == torch.int32 else wp.float32
    if sub_rays is not None and patch_ids is None:
        raise ValueError("follow_mass_behind_skin_dda: sub_rays require patch_ids")
    rays, thread_count = _ray_inputs(
        "follow_mass_behind_skin_dda", origins, ray_dirs, ray_length, point_ids, surface_normals, occupancy,
        patch_ids=patch_ids if sub_rays is not None else None, sub_rays=sub_rays, skip=skip, ray_lengths=ray_lengths)
    wp.launch(
        _skin_follows_mass_behind_kernel,
        dim=thread_count,
        inputs=[rays, _grid_input(min_corner, scale, resolution),
                wp.from_torch(values_in, dtype=wp_dtype), wp.from_torch(values_out, dtype=wp_dtype)],
        device=warp_device_name(origins.device),
    )
    # Warp has its own queue of work on the graphics card. PyTorch must wait
    # until that is finished.
    if origins.is_cuda:
        torch.cuda.synchronize()
    return values_out

def mesh_blocks_rays(
    blocking,
    origins: torch.Tensor,
    directions: torch.Tensor,
    point_ids: torch.Tensor,
    surface_normals: torch.Tensor,
    max_t: float,
    origin_offset: float = 0.01,
    min_hit: float = 1e-3,
    ray_lengths: "torch.Tensor | None" = None,
) -> torch.Tensor:
    """Return which rays a mesh blocks.

    Parameters
    ----------
    blocking : BlockingMesh
        The context and terrain, or the view targets. A target can hide its own
        back or another target.
    origins, directions : (R, 3) tensors
        Test point and direction of each ray.
    point_ids : (R,) tensor
        Test point of each ray, as a row of `surface_normals`.
    surface_normals : (P, 3) tensor
        Normal of each test point, pointing outwards.
    max_t : float
        Length of all rays, from their start after `origin_offset`.
    origin_offset : float, default 0.01
        Distance from the test point to the start of its rays, along the normal.
    min_hit : float, default 0.001
        Hits closer than this to the start are ignored. Together with
        `origin_offset`, this keeps a test surface on a facade of the context
        from being blocked by that facade.
    ray_lengths : (R,) float32 tensor, optional
        Length of each ray, in place of `max_t`.

    Returns
    -------
    (R,) bool tensor
        True if the ray is blocked.

    Raises
    ------
    ValueError
        If `ray_lengths` has the wrong length or is on another device.
    """
    num_rays = origins.shape[0]
    if num_rays == 0:
        return torch.zeros(0, dtype=torch.bool, device=origins.device)
    device_str = warp_device_name(origins.device)
    use_ray_lengths, wp_ray_lengths = _ray_length_args(ray_lengths, num_rays, None, device_str, "mesh_blocks_rays")
    blocked = torch.zeros(num_rays, dtype=torch.uint8, device=origins.device)
    wp.launch(
        _mesh_any_hit_kernel,
        dim=num_rays,
        inputs=[
            blocking.mesh.id,
            wp.from_torch(origins.contiguous().float(), dtype=wp.vec3),
            wp.from_torch(directions.contiguous().float(), dtype=wp.vec3),
            wp.from_torch(point_ids.contiguous().int()),
            wp.from_torch(surface_normals.contiguous().float(), dtype=wp.vec3),
            float(origin_offset), float(min_hit), float(max_t),
            use_ray_lengths, wp_ray_lengths,
            wp.from_torch(blocked, dtype=wp.uint8),
        ],
        device=device_str,
    )
    wp.synchronize_device(device_str)
    return blocked.bool()


# Largest number of rays or sub-rays per launch, about 16 million. A graphics
# card that also drives a display stops a launch that takes too long.
_SUB_RAYS_PER_MESH_LAUNCH = 1 << 24


class SkySubRayBlocking(NamedTuple):
    """Blocked sub-rays to the sky, with their number and weight per test point.

    A sub-ray can be blocked by a far obstacle, by the context and terrain, or
    by the land in front of a view region (see `ground` in
    `mesh_blocks_sky_sub_rays`).

    Attributes
    ----------
    status : (R * N,) uint8 tensor
        0 if the sub-ray is free, 1 if it is blocked, 2 if the test surface does
        not face it. The order is described in `SkySubRays`.
    rays_of_point, weight_of_point : (P,) int32 and float64 tensors
        Number and weight of the sub-rays that the surface faces.
    blocked_of_point, blocked_weight_of_point : (P,) tensors, same types
        The blocked ones among them.
    obstacle_of_point, obstacle_weight_of_point : (P,) tensors, same types
        Those that point at a far obstacle, also if the context would block them
        too. The blocked ones include them.
    """
    status: torch.Tensor
    rays_of_point: torch.Tensor
    blocked_of_point: torch.Tensor
    weight_of_point: torch.Tensor
    blocked_weight_of_point: torch.Tensor
    obstacle_of_point: torch.Tensor
    obstacle_weight_of_point: torch.Tensor


def mesh_blocks_sky_sub_rays(
    blocking,
    origins: torch.Tensor,
    patch_ids: torch.Tensor,
    point_ids: torch.Tensor,
    surface_normals: torch.Tensor,
    sub_rays: SkySubRays,
    patch_weights: torch.Tensor,
    max_t: float,
    point_weights: "torch.Tensor | None" = None,
    origin_offset: float = 0.01,
    min_hit: float = 1e-3,
    incidence: bool = False,
    ground: "tuple[torch.Tensor, torch.Tensor] | None" = None,
    obstacles=None,
) -> SkySubRayBlocking:
    """Find which sub-rays to the sky are blocked, and add up their weights.

    Parameters that are not listed are as in `mesh_blocks_rays`. At least one of
    `blocking`, `ground` and `obstacles` must be given.

    Parameters
    ----------
    blocking : BlockingMesh or None
        Context and terrain.
    patch_ids : (R,) tensor
        Sky patch of each ray.
    sub_rays : SkySubRays
        Division of the rays into sub-rays.
    patch_weights : (V,) tensor
        Weight of each sky patch.
    point_weights : (P,) tensor, optional
        Factor for each test point.
    incidence : bool, default False
        Whether to multiply the weights by the cosine of incidence.
    ground : tuple of two (V,) float32 tensors, optional
        Land between the test points and what a view region shows, such as the
        sea behind a coast. The first tensor is the horizontal distance to what
        the region shows, per view cell, or 0 if none is given. The second is
        the height of what the region shows, such as the sea, in the frame of
        `origins`. The land in front of it is taken to be flat at this height. A
        sub-ray that comes down to this height within the distance is blocked by
        land.
    obstacles : ObstacleTable, optional
        Far obstacles, such as mountains, as a table of directions.

    Returns
    -------
    SkySubRayBlocking

    Raises
    ------
    ValueError
        If `blocking`, `ground` and `obstacles` are all None.
    """
    if blocking is None and ground is None and obstacles is None:
        raise ValueError("mesh_blocks_sky_sub_rays needs a blocking mesh, a ground or obstacles")
    num_rays = origins.shape[0]
    num_points = int(surface_normals.shape[0])
    device = origins.device
    count = sub_rays.count
    status = torch.zeros(num_rays * count, dtype=torch.uint8, device=device)
    per_point = [torch.zeros(num_points, dtype=dtype, device=device)
                 for dtype in (torch.int32, torch.int32, torch.float64, torch.float64, torch.int32, torch.float64)]
    if num_rays == 0:
        return SkySubRayBlocking(status, *per_point)
    device_str = warp_device_name(device)
    if point_weights is not None:
        use_pw, wp_point_weights = 1, wp.from_torch(point_weights.contiguous().float())
    else:
        use_pw, wp_point_weights = 0, wp.zeros(1, dtype=float, device=device_str)
    normals = wp.from_torch(surface_normals.contiguous().float(), dtype=wp.vec3)
    cells = wp.from_torch(sub_rays.patch_cells.contiguous().float(), dtype=wp.vec4)
    weights = wp.from_torch(patch_weights.contiguous().float())
    use_mesh, mesh_id = (0, wp.uint64(0)) if blocking is None else (1, blocking.mesh.id)
    if ground is not None:
        use_ground = 1
        ground_tensors = [g.to(device).contiguous().float() for g in ground]
        ground_reach, ground_level = (wp.from_torch(g) for g in ground_tensors)
    else:
        use_ground = 0
        ground_reach, ground_level = (wp.zeros(1, dtype=float, device=device_str) for _ in range(2))
    if obstacles is not None:
        use_obstacles = 1
        obstacle_tensor = obstacles.cells.to(device).contiguous()
        obstacle_cells = wp.from_torch(obstacle_tensor, dtype=wp.uint8)
        north_rad = float(np.radians(obstacles.north_deg))
    else:
        use_obstacles, north_rad = 0, 0.0
        obstacle_cells = wp.zeros(1, dtype=wp.uint8, device=device_str)
    outputs = [wp.from_torch(per_point[0], dtype=wp.int32), wp.from_torch(per_point[1], dtype=wp.int32),
               wp.from_torch(per_point[2], dtype=wp.float64), wp.from_torch(per_point[3], dtype=wp.float64),
               wp.from_torch(per_point[4], dtype=wp.int32), wp.from_torch(per_point[5], dtype=wp.float64)]
    step = max(1, _SUB_RAYS_PER_MESH_LAUNCH // count)
    for start in range(0, num_rays, step):
        end = min(start + step, num_rays)
        wp.launch(
            _mesh_any_hit_sky_kernel,
            dim=(end - start) * count,
            inputs=[
                mesh_id, use_mesh, use_ground, ground_reach, ground_level, use_obstacles, obstacle_cells, north_rad,
                wp.from_torch(origins[start:end].contiguous().float(), dtype=wp.vec3),
                wp.from_torch(patch_ids[start:end].contiguous().int()),
                wp.from_torch(point_ids[start:end].contiguous().int()),
                normals, int(sub_rays.side), cells, weights, use_pw, wp_point_weights, int(incidence),
                float(origin_offset), float(min_hit), float(max_t),
                wp.from_torch(status[start * count:end * count], dtype=wp.uint8),
                *outputs,
            ],
            device=device_str,
        )
    wp.synchronize_device(device_str)
    return SkySubRayBlocking(status, *per_point)


def sky_sub_ray_directions(point_ids: torch.Tensor, patch_ids: torch.Tensor, sub_rays: SkySubRays) -> torch.Tensor:
    """Return the directions of the sub-rays, as the kernels calculate them.

    Parameters
    ----------
    point_ids, patch_ids : (R,) tensors
        Test point and sky patch of each ray.
    sub_rays : SkySubRays
        Division of the rays into sub-rays.

    Returns
    -------
    (R * N, 3) float32 tensor
        In the order described in `SkySubRays`. Also contains the sub-rays that
        the test surface does not face.
    """
    num_rays = point_ids.shape[0]
    directions = torch.zeros((num_rays * sub_rays.count, 3), dtype=torch.float32, device=point_ids.device)
    if num_rays == 0:
        return directions
    device_str = warp_device_name(point_ids.device)
    wp.launch(
        _sky_sub_ray_directions_kernel,
        dim=num_rays * sub_rays.count,
        inputs=[
            wp.from_torch(point_ids.contiguous().int()), wp.from_torch(patch_ids.contiguous().int()),
            int(sub_rays.side), wp.from_torch(sub_rays.patch_cells.contiguous().float(), dtype=wp.vec4),
            wp.from_torch(directions, dtype=wp.vec3),
        ],
        device=device_str,
    )
    wp.synchronize_device(device_str)
    return directions


def generate_sky_patch_rays(
    pts: np.ndarray,
    norms: np.ndarray,
    patch_dirs: torch.Tensor,
    device: torch.device,
    facing_margin: float = 0.0,
) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
    """Make a ray from each test point to each sky patch its surface faces.

    Parameters
    ----------
    pts, norms : (P, 3) arrays
        Test points and their normals, pointing outwards. A normal of zero needs
        a `facing_margin` above 0 to keep any patch.
    patch_dirs : (V, 3) tensor
        Direction of the centre of each sky patch.
    device : torch.device
        Device of the results.
    facing_margin : float, default 0.0
        How far behind the plane of the surface the centre of a patch may lie,
        as the sine of the angle. 0 keeps the patches whose centre is in front
        of the surface. The value of `patch_facing_margin` also keeps those that
        are only partly in front, which sub-rays need.

    Returns
    -------
    origins, ray_dirs : (R, 3) float32 tensors
        Test point and direction of each ray.
    patch_ids, point_idx : (R,) int64 tensors
        Sky patch and test point of each ray.

    Raises
    ------
    ValueError
        If the arrays do not have the shape (P, 3).

    Notes
    -----
    The rays are ordered by patch and then by test point. Rays that are traced
    together are then nearly the same and visit nearby voxels, which the
    graphics card finds in its cache. In a model of a district with one ray per
    patch, this took a quarter of the time of rays ordered by test point.
    """
    if pts.ndim != 2 or pts.shape[1] != 3:
        raise ValueError(f"pts must be Nx3, got {pts.shape}")
    if norms.shape != pts.shape:
        raise ValueError(f"norms shape {norms.shape} must match pts shape {pts.shape}")

    point_coords = torch.from_numpy(pts.astype(np.float32)).to(device)
    normal_vecs = torch.from_numpy(norms.astype(np.float32)).to(device)
    sky_vectors = patch_dirs.to(dtype=torch.float32, device=device)

    patch_ids, point_idx = torch.nonzero(sky_vectors @ normal_vecs.t() > -float(facing_margin), as_tuple=True)
    return point_coords[point_idx], sky_vectors[patch_ids], patch_ids, point_idx

def generate_sun_rays(
    points_3d: np.ndarray,
    point_normals: np.ndarray,
    sun_directions: np.ndarray,
    device: torch.device,
    return_point_idx: bool = False,
):
    """Make a ray from each test point to each sun position its surface faces.

    Parameters
    ----------
    points_3d, point_normals : (P, 3) arrays
        Test points and their normals, pointing outwards.
    sun_directions : (S, 3) array
        Unit vectors towards the S positions of the sun.
    device : torch.device
        Device of the results.
    return_point_idx : bool, default False
        Whether to return the test point of each ray too.

    Returns
    -------
    ray_origins, ray_directions : (R, 3) float32 tensors
        Test point and direction of each ray, ordered by test point.
    idx_pts : (R,) int64 tensor
        Test point of each ray. Only with `return_point_idx`.

    Raises
    ------
    ValueError
        If an array has the wrong shape.
    """
    if points_3d.ndim != 2 or points_3d.shape[1] != 3:
        raise ValueError(f"points_3d must be Nx3, got {points_3d.shape}")
    if point_normals.shape != points_3d.shape:
        raise ValueError(f"point_normals shape {point_normals.shape} must match points_3d shape {points_3d.shape}")
    if sun_directions.ndim != 2 or sun_directions.shape[1] != 3:
        raise ValueError(f"sun_directions must be Sx3, got {sun_directions.shape}")
    pts_tensor   = torch.from_numpy(points_3d.astype(np.float32)).to(device)
    norms_tensor = torch.from_numpy(point_normals.astype(np.float32)).to(device)
    suns_tensor  = torch.from_numpy(sun_directions.astype(np.float32)).to(device)

    dot_ps = norms_tensor @ suns_tensor.t()

    facing_mask = dot_ps > 0.0

    idx_pts, idx_suns = torch.nonzero(facing_mask, as_tuple=True)

    ray_origins    = pts_tensor[idx_pts]
    ray_directions = suns_tensor[idx_suns]

    if return_point_idx:
        return ray_origins, ray_directions, idx_pts
    return ray_origins, ray_directions

def auto_batch_size(
    device: torch.device,
    *,
    vram_fraction: float = 0.6,
    fallback: int = 300_000,
) -> int:
    """Return how many rays to trace in one launch.

    Parameters
    ----------
    device : torch.device
    vram_fraction : float, default 0.6
        Share of the free memory of the graphics card to use.
    fallback : int, default 300_000
        Result on the CPU, or if the free memory cannot be read.

    Returns
    -------
    int
        From 10,000 to 5,000,000 on a graphics card. If the rays are split, this
        is the number of sub-rays.

    """
    if device.type != "cuda":
        return fallback

    try:
        free, total = torch.cuda.mem_get_info(device)
    except Exception:
        return fallback

    budget_bytes = int(free * vram_fraction)

    # A ray takes 24 bytes for its start and direction, and 16 for the numbers
    # of its patch and test point. The 40 bytes are rounded up to 48, and
    # doubled for the copies that Warp can need.
    bytes_per_ray = 96
    batch = min(max(budget_bytes // bytes_per_ray, 10_000), 5_000_000)

    log.info("auto_batch_size: free=%.0f MB, budget=%.0f MB, batch=%d",
             free / 1e6, budget_bytes / 1e6, batch)
    return batch
