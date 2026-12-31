"""Sky obstacles: far things, such as a mountain or a far tower, that block sun and sky by direction.

An obstacle is a name and outlines of ``[bearing, altitude]`` corners in degrees, the same outlines the view regions use. It
blocks the directions inside its outlines for every test point alike, whatever the distance, so it needs no geometry.

The table holds the obstacles as 720 columns of compass bearing by 360 rows of altitude, cells of 0.5 degrees, in one flat
array of ``COLUMNS * ROWS`` bytes at index ``column * ROWS + row``. A cell is blocked (1) when its centre lies inside any
outline. A direction ``d`` of the model frame is looked up at bearing ``(degrees(atan2(d.x, d.y)) - north_deg) mod 360`` and
altitude ``degrees(asin(d.z))``, the convention of ``view_regions._cut``, with ``column = floor(bearing / 0.5)`` and
``row = floor((altitude + 90) / 0.5)``, both clamped into range. The lookup itself is ``warp_kernels._behind_obstacle``, which
every kernel that honours obstacles calls.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

import numpy as np
import torch

from ..compute_device import warp_device_name
from ..settings.view_regions import outline_mask

CELL_DEG = 0.5
COLUMNS = 720
ROWS = 360


@dataclass(frozen=True)
class ObstacleTable:
    """The cells of the obstacles on the run's device, and the model's north (degrees clockwise from +Y, the north_deg setting)."""
    cells: torch.Tensor      # (COLUMNS * ROWS,) uint8
    north_deg: float


def _outlines_of(obstacle: Any) -> Sequence[Sequence[Sequence[float]]]:
    if isinstance(obstacle, Mapping):
        return obstacle["outlines"]
    return obstacle.outlines


def obstacle_cells(obstacles: Sequence[Any]) -> np.ndarray:
    """(COLUMNS * ROWS,) uint8, 1 where a cell's centre is inside any outline of any obstacle.

    Each obstacle is a ``SkyObstacle`` or a mapping with an ``outlines`` key.
    """
    column_centres = (np.arange(COLUMNS) + 0.5) * CELL_DEG
    row_centres = (np.arange(ROWS) + 0.5) * CELL_DEG - 90.0
    blocked = np.zeros((COLUMNS, ROWS), dtype=bool)
    for obstacle in obstacles:
        for outline in _outlines_of(obstacle):
            blocked |= outline_mask(outline, column_centres, row_centres)
    return blocked.astype(np.uint8).reshape(-1)


def obstacle_table(obstacles: Sequence[Any] | None, north_deg: float, device) -> ObstacleTable | None:
    """The table of *obstacles* on *device*, or None when there are none."""
    if not obstacles:
        return None
    cells = torch.from_numpy(obstacle_cells(obstacles)).to(device)
    return ObstacleTable(cells=cells, north_deg=float(north_deg))


def behind_obstacles(table: ObstacleTable, directions: torch.Tensor) -> torch.Tensor:
    """(R,) bool on the device of *directions* (R, 3 unit vectors of the model frame): True where a direction is behind an obstacle."""
    count = directions.shape[0]
    if count == 0:
        return torch.zeros(0, dtype=torch.bool, device=directions.device)
    import warp as wp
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
