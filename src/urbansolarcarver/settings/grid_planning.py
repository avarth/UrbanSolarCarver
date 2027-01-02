"""Calculate the size and position of the voxel grid from the bounds of a mesh.

This needs no memory for the grid itself, so a grid that is too large can be
refused before it is built. The module must not import torch or Warp, because
the local web service checks the voxel size without them. Lengths are in metres.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..errors import ConfigError, ConfigFieldError

# Largest number of voxels in a grid. To find the voxels inside a mesh,
# voxelization.py needs 8 bytes per voxel in the memory of the graphics card or,
# without one, of the computer. For this number of voxels that is 4 GB. The
# scores add 4 bytes per voxel.
MAX_GRID_VOXELS = 500_000_000

# Memory of the computer that a run adds for each voxel at its peak, measured on
# the processor. Thresholding has the peak (daylight, 204³ and 312³ voxels),
# unless exporting makes a smoothed mesh (74 to 98 bytes, 140³ to 300³ voxels).
MEASURED_BYTES_PER_VOXEL, MEASURED_BYTES_PER_VOXEL_SMOOTHED = 42, 100


# A side may exceed a whole number of voxels by this share of a voxel without
# getting one more. This allows for the rounding of coordinates.
WHOLE_VOXEL_TOLERANCE = 1e-4


@dataclass(frozen=True)
class VoxelGridPlan:
    """Size and position of a cubic voxel grid.

    Attributes
    ----------
    resolution : int
        Number of voxels along each side.
    voxel_size : float
        Length of the side of a voxel.
    origin : (3,) float64 array
        Corner of the grid with the smallest x, y and z.
    extent : float
        Length of the side of the grid.
    """
    resolution: int
    voxel_size: float
    origin: np.ndarray
    extent: float

    @property
    def total_voxels(self) -> int:
        """Return the number of voxels in the grid."""
        return self.resolution ** 3


def plan_voxel_grid(bounds, voxel_size: float, margin_frac: float) -> VoxelGridPlan:
    """Calculate the cubic voxel grid around a mesh.

    Parameters
    ----------
    bounds : (2, 3) array_like
        Smallest and largest coordinates of the mesh.
    voxel_size : float
        Length of the side of a voxel. Must be above 0.
    margin_frac : float
        Empty margin on each side, as a share of the longest side of the mesh.
        Must not be negative.

    Returns
    -------
    VoxelGridPlan

    Raises
    ------
    ValueError
        If `voxel_size` or `margin_frac` is outside its range.

    Notes
    -----
    With s the longest side of the bounding box of the mesh:

        side       = ceil(s / voxel_size)
        margin     = ceil(s * margin_frac / voxel_size)
        resolution = side + 2 * margin

    Both divisions are rounded up, except for an excess below
    `WHOLE_VOXEL_TOLERANCE`. The lowest corner of the bounding box lies on a
    corner of a voxel. If its sides are whole numbers of voxels, the box
    therefore fills whole voxels. Along every axis the mesh is in the middle of
    the grid, to within one voxel.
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
    """Refuse a grid with more than `MAX_GRID_VOXELS` voxels.

    Raises
    ------
    ConfigError
        If the grid is too large. The error names the setting `voxel_size`.
    """
    if plan.total_voxels > MAX_GRID_VOXELS:
        message = (
            f"The voxel grid would have {plan.resolution}^3 = {plan.total_voxels:,} "
            f"voxels, more than the {MAX_GRID_VOXELS:,} preprocessing can score. "
            f"Increase voxel_size (currently {plan.voxel_size:g} m) or reduce the "
            f"maximum volume's extent."
        )
        raise ConfigError(message, [ConfigFieldError("voxel_size", message)])


def estimate_grid_memory(voxel_size: float, bounds, margin_frac: float = 0.01, apply_smoothing: bool = False) -> dict:
    """Estimate the size of the voxel grid of a maximum volume and its memory.

    Parameters
    ----------
    voxel_size : float
        Length of the side of a voxel.
    bounds : (2, 3) array_like
        Smallest and largest coordinates of the maximum volume, in metres and
        with z up. `load_mesh` converts DXF and GLB files to this form. It reads
        other files as they are.
    margin_frac : float, default 0.01
        See `plan_voxel_grid`.
    apply_smoothing : bool, default False
        Whether exporting makes a smoothed mesh, which needs more memory.

    Returns
    -------
    dict
        `grid_dims`, the number of voxels along x, y and z. `total_voxels`,
        their number. `memory_mb`, the memory of the computer that a run needs
        for the grid at its peak, in units of 1024² bytes (see
        `MEASURED_BYTES_PER_VOXEL`). `warning`, a text for the user if the grid
        is refused or has more than 50 million voxels, otherwise None.
    """
    plan = plan_voxel_grid(bounds, voxel_size, margin_frac)
    resolution, total = plan.resolution, plan.total_voxels
    mem_mb = total * (MEASURED_BYTES_PER_VOXEL_SMOOTHED if apply_smoothing else MEASURED_BYTES_PER_VOXEL) / (1024**2)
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
