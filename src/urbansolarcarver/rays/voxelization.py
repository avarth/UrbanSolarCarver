"""Turn the maximum volume into a grid of voxels.

The maximum volume is the largest building volume allowed on the site, before
carving. A voxel is one cube of the grid, occupied or empty. `voxelize` takes
the settings of a run and calls `voxelize_mesh`, which makes the grid.
`voxelize_solid_warp` finds the voxels inside a mesh with NVIDIA Warp.

Conventions
-----------
Lengths are in metres, and the grid is in the frame of the mesh. The grid is a
cube with res voxels per axis, indexed as [x, y, z], and 1 means occupied. Along
each axis, voxel i begins at origin + i * voxel_size and its centre is at
origin + (i + 0.5) * voxel_size.
"""

import logging
from typing import Tuple

import numpy as np
import torch
import trimesh
from scipy import ndimage as ndi

from ..errors import InputError
from ..compute_device import resolve_compute_device, warp_device_name
from ..settings.grid_planning import check_voxel_grid_budget, plan_voxel_grid
from ..session import session_cache
from ..settings.stage_settings import PreprocessingSettings
from .warp_kernels import _warp_available, dda_backend_available

if _warp_available:
    import warp as wp
    from .warp_kernels import _parity_voxelize_kernel

_log = logging.getLogger(__name__)


def voxelize(envelope_mesh, settings: PreprocessingSettings, device: torch.device | None = None):
    """Return the voxel grid of the maximum volume, with empty space around it.

    Parameters
    ----------
    envelope_mesh : trimesh.Trimesh
        The maximum volume, a closed mesh.
    settings : PreprocessingSettings
        Gives `voxel_size` and `margin_frac`.
    device : torch.device, optional
        Device of the grid. None means CUDA if it is available, and the CPU
        otherwise.

    Returns
    -------
    tuple
        As from `voxelize_mesh`.

    Raises
    ------
    InputError
        If no voxel is occupied. The errors of `voxelize_mesh` are passed on.
    """
    voxel_grid, grid_origin, grid_extent, grid_resolution = voxelize_mesh(
        envelope_mesh,
        voxel_size=settings.voxel_size,
        margin_frac=settings.margin_frac,
        device=device                    
    )

    if voxel_grid.numel() == 0 or voxel_grid.sum() == 0:
        raise InputError("Voxel grid is empty after voxelization")
    
    return voxel_grid, grid_origin, grid_extent, grid_resolution


def _voxelize_cache_key(args, kwargs) -> str:
    """Return the key under which the session cache stores a grid.

    It is a hash of the vertices and faces, with the voxel size, the margin and
    the device. The identifier of trimesh cannot be used, because a mesh keeps
    it when it is rotated.
    """
    import hashlib
    mesh = args[0]
    digest = hashlib.sha1(np.ascontiguousarray(mesh.vertices, dtype=np.float64).tobytes()
                          + np.ascontiguousarray(mesh.faces, dtype=np.int64).tobytes()).hexdigest()
    return f"{digest}:{kwargs['voxel_size']}:{kwargs['margin_frac']}:{kwargs.get('device')}"


@session_cache(_voxelize_cache_key)
def voxelize_mesh(
    mesh: trimesh.Trimesh,
    voxel_size: float = 1.0,
    margin_frac: float = 0.2,
    device: torch.device = None
) -> Tuple[torch.Tensor, np.ndarray, float, int]:
    """Return the voxel grid of a closed mesh, with empty space around it.

    Solid voxelization: a voxel is occupied if its centre is inside the mesh. It
    is also occupied if a line through its centre along x, y or z meets the
    surface within the voxel. Cavities that are closed on all sides are filled.
    So is the space that two bodies of the mesh share, which the rays of Warp
    count as outside. If trimesh is used instead of Warp, the voxels at the
    surface can differ.

    If a session is active (see `CarverSession`), it keeps the result for later
    calls. This works only if the call has the form `voxelize_mesh(mesh,
    voxel_size=..., margin_frac=..., device=...)`, with these names written out.
    `device` can be left out.

    Parameters
    ----------
    mesh : trimesh.Trimesh
        Should be closed. With an open mesh, the grid can be wrong. This gives
        no error, and the log only says `watertight=False`.
    voxel_size : float, default 1.0
        Edge length of a voxel.
    margin_frac : float, default 0.2
        Least empty space on each side, as a share of the longest side of the
        bounding box, rounded up to whole voxels. With 0, a closed cavity can
        stay empty, because it can be taken for the space around the mesh.
    device : torch.device, optional
        Device of the grid. None means CUDA if it is available, and the CPU
        otherwise.

    Returns
    -------
    voxels : (res, res, res) uint8 tensor
        1 where occupied. The cache can return the same tensor again, so do not
        change it.
    origin : (3,) array
        Lower corner of the grid.
    grid_extent : float
        Edge length of the grid.
    resolution : int
        Voxels per axis.

    Raises
    ------
    ValueError
        If `voxel_size` is not above 0 or `margin_frac` is negative.
    ConfigError
        If the grid would have more than `MAX_GRID_VOXELS` voxels.
    RuntimeError
        If the device is not available or the voxelization fails. Trimesh is
        used only if Warp cannot run on the device, not after an error of Warp.
    """
    device = resolve_compute_device(device)

    # Check the size of the grid before any memory is used for it.
    plan = plan_voxel_grid(mesh.bounds, voxel_size, margin_frac)
    check_voxel_grid_budget(plan)
    resolution, grid_extent, origin = plan.resolution, plan.extent, plan.origin

    # An error of Warp is not caught here. Trimesh gives a different grid at the
    # surface, and the session cache would then keep that grid.
    grid_np = voxelize_solid_warp(
        mesh.vertices, mesh.faces, origin, voxel_size, resolution, device
    )

    if grid_np is None:
        try:
            # This gives only the voxels at the surface. The inside is filled
            # below.
            vox = mesh.voxelized(pitch=voxel_size)

            try:
                # This fills a voxel if there are surface voxels on both sides
                # of it along all three axes. Unlike the default fill, it
                # tolerates small gaps in the surface.
                vox = vox.fill(method='orthographic')
            except Exception as exc:
                _log.warning("Orthographic fill failed (%s), trying default fill", exc)
                try:
                    vox = vox.fill()
                except Exception as exc2:
                    _log.warning("Default fill also failed (%s), proceeding with surface-only voxels", exc2)

            raw_grid = vox.matrix

            # Trimesh gives the centre of its first voxel. Voxel m of this grid
            # has its centre at origin + (m + 0.5) * voxel_size, which is solved
            # for m.
            vox_center0 = np.asarray(vox.transform[:3, 3])
            offset = np.round((vox_center0 - origin) / voxel_size - 0.5).astype(int)

            grid_np = np.zeros((resolution, resolution, resolution), dtype=bool)
            src_start = np.maximum(-offset, 0)
            dst_start = np.maximum(offset, 0)
            src_end = np.minimum(np.array(raw_grid.shape), np.array(grid_np.shape) - offset)
            copy_shape = np.minimum(src_end - src_start, np.array(grid_np.shape) - dst_start)
            if (copy_shape > 0).all():
                slc_dst = tuple(slice(d, d + s) for d, s in zip(dst_start, copy_shape))
                slc_src = tuple(slice(s, s + sz) for s, sz in zip(src_start, copy_shape))
                grid_np[slc_dst] = raw_grid[slc_src]
        except Exception as e:
            raise RuntimeError(f"voxelize_mesh: trimesh voxelization failed: {e}")

    surface_count = int(grid_np.sum())
    if surface_count == 0:
        filled = grid_np
    else:
        empty_space = ~grid_np
        # With a margin, there is always empty space around the mesh. If all
        # empty voxels are connected, they are that space, and there is no
        # closed cavity. Finding that out is faster than the fill. Empty voxels
        # are connected only if they share a face. A cavity that touches the
        # outside only at an edge or a corner of a voxel therefore counts as
        # closed.
        _, num_empty_components = ndi.label(empty_space)
        if num_empty_components <= 1:
            _log.debug(
                "voxelize_mesh: no interior cavities detected "
                "(single exterior component); skipping binary_fill_holes"
            )
            filled = grid_np
        else:
            filled = ndi.binary_fill_holes(grid_np)
            cavities_sealed = int(filled.sum()) - surface_count
            _log.debug(
                "voxelize_mesh: binary_fill_holes sealed %d cavity voxels "
                "(%d empty components detected)",
                cavities_sealed, num_empty_components,
            )

    _log.info(
        "voxelize_mesh: watertight=%s voxels_before_fill=%d filled_voxels=%d "
        "fill_ratio=%.1fx",
        mesh.is_watertight, surface_count, int(filled.sum()),
        int(filled.sum()) / max(surface_count, 1),
    )

    voxels = torch.from_numpy(filled.astype(np.uint8)).to(device)
    return voxels, origin, grid_extent, resolution


def voxelize_solid_warp(
    vertices: np.ndarray,
    faces: np.ndarray,
    grid_origin,
    voxel_size: float,
    resolution: int,
    device,
    *,
    centre_only: bool = False,
    span_min: "np.ndarray | None" = None,
    span_max: "np.ndarray | None" = None,
) -> "np.ndarray | None":
    """Return which voxels are inside a closed mesh.

    Uses the parity rule: a ray from outside a closed body is inside it after an
    odd number of crossings with its surface. Each voxel centre is tested along
    x, y and z and is inside if at least two of the three agree. One ray that is
    misled by a small hole or an edge therefore does not decide.

    Parameters
    ----------
    vertices : (n, 3) array
    faces : (m, 3) int array
    grid_origin : (3,) array
        Lower corner of the grid.
    voxel_size : float
    resolution : int
        Voxels per axis.
    device : torch.device
    centre_only : bool, default False
        True for only the voxels whose centre is inside. False adds the voxels
        in which one of the rays meets the surface.
    span_min, span_max : (3,) arrays, optional
        Lower and upper corner of the bounding box of the mesh, if the mesh
        reaches out of the grid. With them, the rays start and end outside the
        mesh, which the parity rule needs. None means that the mesh lies inside
        the grid. Use them with `centre_only`, because each crossing outside the
        grid would otherwise add a voxel at its border.

    Returns
    -------
    (res, res, res) bool array or None
        None if Warp cannot run on the device.

    Raises
    ------
    ValueError
        If the mesh has no vertices or no faces.

    Notes
    -----
    At most 256 crossings per ray are followed. Voxels after them count as
    outside along that ray.
    """
    if not dda_backend_available(device):
        return None
    if len(vertices) == 0 or len(faces) == 0:
        raise ValueError("voxelize_solid_warp: mesh has no vertices or faces")
    device_str = warp_device_name(device)

    pts = wp.array(np.ascontiguousarray(vertices, dtype=np.float32), dtype=wp.vec3, device=device_str)
    idx = wp.array(np.ascontiguousarray(faces, dtype=np.int32).ravel(), dtype=wp.int32, device=device_str)
    wp_mesh = wp.Mesh(points=pts, indices=idx)

    n = resolution ** 3
    votes = wp.zeros(n, dtype=wp.int32, device=device_str)
    surface = wp.zeros(n, dtype=wp.int32, device=device_str)
    origin_wp = wp.vec3(float(grid_origin[0]), float(grid_origin[1]), float(grid_origin[2]))
    grid_min = np.asarray(grid_origin, dtype=np.float64)
    grid_max = grid_min + resolution * float(voxel_size)
    before = np.zeros(3) if span_min is None else np.maximum(grid_min - np.asarray(span_min, dtype=np.float64), 0.0)
    after = np.zeros(3) if span_max is None else np.maximum(np.asarray(span_max, dtype=np.float64) - grid_max, 0.0)
    before_wp = wp.vec3(*(float(value) for value in before))
    after_wp = wp.vec3(*(float(value) for value in after))

    for axis in (0, 1, 2):
        wp.launch(
            _parity_voxelize_kernel,
            dim=resolution * resolution,
            inputs=[wp_mesh.id, axis, origin_wp, float(voxel_size), int(resolution),
                    before_wp, after_wp, votes, surface],
            device=device_str,
        )
    wp.synchronize()

    shape = (resolution, resolution, resolution)
    v = votes.numpy().reshape(shape)
    if centre_only:
        return v >= 2
    s = surface.numpy().reshape(shape)
    return (v >= 2) | (s > 0)
