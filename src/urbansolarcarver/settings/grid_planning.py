"""Voxel grid planning: grid size from the mesh bounds, before any allocation.

``plan_voxel_grid`` computes the cubic grid that
:func:`urbansolarcarver.rays.voxelization.voxelize_mesh` builds, from the bounding box
alone, and ``check_voxel_grid_budget`` rejects a grid that is too large to
score.  Both are pure and need only numpy, so a client can validate a
request without importing torch or Warp.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..errors import ConfigError, ConfigFieldError

# Largest grid preprocessing accepts.  The Warp voxelizer alone holds 8 bytes
# per voxel on the device (two int32 counters), and scoring adds a float32
# score per voxel, so 500 million voxels is about 4 GB before scoring starts.
MAX_GRID_VOXELS = 500_000_000


# A side longer than whole voxels by less than this share of a voxel counts as whole voxels (rounding of the coordinates).
WHOLE_VOXEL_TOLERANCE = 1e-4


@dataclass(frozen=True)
class VoxelGridPlan:
    """The cubic voxel grid built for a mesh: *resolution* voxels per side
    of *voxel_size* meters, with its minimum corner at *origin*."""
    resolution: int
    voxel_size: float
    origin: np.ndarray
    extent: float

    @property
    def total_voxels(self) -> int:
        return self.resolution ** 3


def plan_voxel_grid(bounds, voxel_size: float, margin_frac: float) -> VoxelGridPlan:
    """Plan the grid for a mesh with axis-aligned *bounds* ``[min, max]``.

    The grid is cubic: its side is the longest side of the bounding box plus
    *margin_frac* of it on each side, each rounded up to whole voxels.  The
    lower corner of the bounding box lies on a voxel corner, so a model whose
    sides are whole voxels fills whole voxels; along each axis the box is in
    the middle of the grid, to within a voxel.

    Raises ValueError if voxel_size <= 0 or margin_frac < 0.
    """
    if voxel_size <= 0 or margin_frac < 0:
        raise ValueError("plan_voxel_grid: invalid voxel_size or margin_frac")
    bounds_min, bounds_max = np.asarray(bounds, dtype=np.float64)
    sides = bounds_max - bounds_min
    voxels_of_sides = np.ceil(sides / voxel_size - WHOLE_VOXEL_TOLERANCE).astype(int)
    margin = int(np.ceil(float(sides.max()) * margin_frac / voxel_size - WHOLE_VOXEL_TOLERANCE))
    resolution = max(int(voxels_of_sides.max()), 1) + 2 * margin
    origin = bounds_min - (resolution - voxels_of_sides) // 2 * float(voxel_size)
    extent = resolution * voxel_size
    return VoxelGridPlan(resolution=resolution, voxel_size=float(voxel_size),
                         origin=origin, extent=extent)


def check_voxel_grid_budget(plan: VoxelGridPlan) -> None:
    """Raise ConfigError (field ``voxel_size``) if *plan* has more than
    MAX_GRID_VOXELS voxels."""
    if plan.total_voxels > MAX_GRID_VOXELS:
        message = (
            f"The voxel grid would have {plan.resolution}^3 = {plan.total_voxels:,} "
            f"voxels, more than the {MAX_GRID_VOXELS:,} preprocessing can score. "
            f"Increase voxel_size (currently {plan.voxel_size:g} m) or reduce the "
            f"maximum volume's extent."
        )
        raise ConfigError(message, [ConfigFieldError("voxel_size", message)])


def estimate_grid_memory(voxel_size: float, bounds, margin_frac: float = 0.01) -> dict:
    """Estimate voxel grid dimensions and memory without running the full pipeline.

    Plans the grid with :func:`plan_voxel_grid`, the same function
    :func:`~urbansolarcarver.rays.voxelization.voxelize_mesh` uses, for a maximum
    volume with axis-aligned *bounds* ``[min, max]``.  The caller reads the mesh
    with :func:`urbansolarcarver.geometry.io.load_mesh`, as preprocessing does (a DXF's
    faces in metres, a GLB turned to Z-up); this module needs only numpy.

    Returns dict with keys: grid_dims, total_voxels, memory_mb, warning.
    """
    plan = plan_voxel_grid(bounds, voxel_size, margin_frac)
    resolution, total = plan.resolution, plan.total_voxels
    # 4 bytes (float32 score) + 1 byte (uint8 occupancy) per voxel
    mem_mb = total * 5 / (1024**2)
    warning = None
    try:
        check_voxel_grid_budget(plan)
    except ValueError as exc:
        warning = f"{exc} Preprocessing refuses this grid."
    else:
        if total > 50_000_000:
            warning = (
                f"Grid contains {total:,} voxels ({mem_mb:,.0f} MB). "
                f"This is large and may be slow. Consider voxel_size > {voxel_size}m for faster iteration."
            )
    return {"grid_dims": (resolution,) * 3, "total_voxels": total, "memory_mb": mem_mb, "warning": warning}
