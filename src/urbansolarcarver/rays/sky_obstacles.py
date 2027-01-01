"""Find the directions of the sun and sky that far obstacles block.

A far obstacle is a mountain, a tower or a similar object that is too far away
to be part of the context, the mesh of the existing buildings and trees. At this
distance it covers the same directions for every test point. It is therefore
stored as a table of directions and not as a mesh. It blocks the sun and the
sky, but no view.

Conventions
-----------
Bearing is the compass direction in degrees, clockwise from north. Altitude is
the angle above the horizon in degrees. Directions are unit vectors in the axes
of the model, where north lies `north_deg` degrees clockwise from +Y.

Background
----------
The settings describe a far obstacle as a `SkyObstacle`, with one or more
outlines. An outline is a closed line in the sky around the directions that the
obstacle covers, given by its corners (bearing, altitude). From one corner to
the next it takes the shorter way around the horizon, so an edge longer than 180
degrees needs a corner in between. The edge from the last corner to the first is
an exception: it joins the two bearings directly (see `view_cells`).

All directions are divided into cells of 0.5 by 0.5 degrees, in 720 columns of
bearing and 360 rows of altitude. The table has one entry per cell. A cell is
blocked if its centre is inside an outline. The cell of a direction d is:

    bearing = degrees(atan2(d.x, d.y)) - north_deg, from 0 to 360
    altitude = degrees(asin(d.z))
    column = floor(bearing / 0.5), at most 719
    row = floor((altitude + 90) / 0.5), at most 359

`_behind_obstacle` in warp_kernels.py does this calculation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

import numpy as np
import torch

from ..compute_device import warp_device_name
from ..settings.view_regions import outline_mask

# Width and height of a cell in degrees.
CELL_DEG = 0.5
COLUMNS = 720
ROWS = 360


@dataclass(frozen=True)
class ObstacleTable:
    """Table of the directions that far obstacles block.

    Attributes
    ----------
    cells : (COLUMNS * ROWS,) uint8 torch.Tensor
        1 where a cell is blocked, else 0. The index of a cell is
        column * ROWS + row.
    north_deg : float
        Direction of north in the model, in degrees clockwise from +Y.
    """
    cells: torch.Tensor
    north_deg: float


def _outlines_of(obstacle: Any) -> Sequence[Sequence[Sequence[float]]]:
    if isinstance(obstacle, Mapping):
        return obstacle["outlines"]
    return obstacle.outlines


def obstacle_cells(obstacles: Sequence[Any]) -> np.ndarray:
    """Return which cells of the table the far obstacles block.

    Parameters
    ----------
    obstacles : sequence of SkyObstacle or mapping
        Each has `outlines`, a list of outlines (see Background).

    Returns
    -------
    (COLUMNS * ROWS,) uint8 array
        As `cells` in `ObstacleTable`.
    """
    column_centres = (np.arange(COLUMNS) + 0.5) * CELL_DEG
    row_centres = (np.arange(ROWS) + 0.5) * CELL_DEG - 90.0
    blocked = np.zeros((COLUMNS, ROWS), dtype=bool)
    for obstacle in obstacles:
        for outline in _outlines_of(obstacle):
            blocked |= outline_mask(outline, column_centres, row_centres)
    return blocked.astype(np.uint8).reshape(-1)


def obstacle_table(obstacles: Sequence[Any] | None, north_deg: float, device) -> ObstacleTable | None:
    """Return the table of the far obstacles, or None if there are none.

    Parameters
    ----------
    obstacles : sequence of SkyObstacle or mapping, or None
        As in `obstacle_cells`.
    north_deg : float
        Direction of north in degrees, clockwise from +Y.
    device : torch.device or str
        Device for the table.
    """
    if not obstacles:
        return None
    cells = torch.from_numpy(obstacle_cells(obstacles)).to(device)
    return ObstacleTable(cells=cells, north_deg=float(north_deg))


def behind_obstacles(table: ObstacleTable, directions: torch.Tensor) -> torch.Tensor:
    """Return which directions point at a far obstacle.

    Parameters
    ----------
    table : ObstacleTable
    directions : (R, 3) torch.Tensor
        Unit vectors in the axes of the model.

    Returns
    -------
    (R,) bool torch.Tensor
        On the device of `directions`.
    """
    count = directions.shape[0]
    if count == 0:
        return torch.zeros(0, dtype=torch.bool, device=directions.device)
    import warp as wp
    # warp_kernels.py imports this module, so it cannot be imported at the top.
    from .warp_kernels import _behind_obstacle_kernel
    device_name = warp_device_name(directions.device)
    out = torch.zeros(count, dtype=torch.uint8, device=directions.device)
    wp.launch(
        _behind_obstacle_kernel,
        dim=count,
        inputs=[wp.from_torch(table.cells.to(directions.device).contiguous(), dtype=wp.uint8),
                float(np.radians(table.north_deg)),
                wp.from_torch(directions.contiguous().float(), dtype=wp.vec3),
                wp.from_torch(out, dtype=wp.uint8)],
        device=device_name,
    )
    wp.synchronize_device(device_name)
    return out.bool()
