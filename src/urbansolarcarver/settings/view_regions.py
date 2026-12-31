"""
UrbanSolarCarver View Regions Module

Cuts regions painted by the user, outlines in compass bearing and altitude,
into small direction cells that the ray tracer shoots through the voxel grid.
Pure NumPy.

The cells lie on one global lattice, so regions share cells and a cell
belongs to the first region that contains it. Columns are ``cell_deg`` wide
in bearing from 0, rows are ``cell_deg / 2`` high in altitude from -90. A
cell is kept when its centre lies inside an outline; a region holds one
outline or several, and a cell belongs to it when its centre lies inside any
of them. Each cell is returned in
the same form as a sky patch cell (see ``sky_patches.tregenza_patch_cells``):
``(sin_alt_low, sin_alt_high, az_low, az_high)`` with azimuth in radians
clockwise from +Y, and a direction is ``(cos alt sin az, cos alt cos az,
sin alt)``.

Core Functions
--------------
1. view_cells(regions, north_deg, cell_deg) → ViewCells
2. cell_size_deg(voxel_size, far_distance_m, rays_per_patch) → float
3. ray_side(rays_per_patch) → int
4. outline_crosses_itself(outline) → bool
5. outlines_of(region) → list
6. cells_of_run(settings, sample_points, grid_origin, grid_extent, frame_z, default_level) → RunCells
7. outline_mask(outline, col_centres, row_centres) → bool array
"""

from __future__ import annotations

import math
from typing import Any, Mapping, NamedTuple, Sequence

import numpy as np

from ..errors import ViewRegionTooSmallError

# The most sub-rays per test point a run traces: cells times the rays per cell (20,000 cells at 16 rays).
MAX_VIEW_SUB_RAYS = 320_000
# The guard of view_cells: the most cells a run can have, MAX_VIEW_SUB_RAYS at the fewest rays per cell (4).
MAX_VIEW_CELLS = MAX_VIEW_SUB_RAYS // 4
# cells_of_run enlarges the cells by this factor again while the sub-rays are still above the limit.
_COARSEN_STEP = 1.05
MIN_CELL_DEG = 0.1
MAX_CELL_DEG = 1.0


class ViewCells(NamedTuple):
    """Direction cells of the view regions, ordered by region."""

    cells: np.ndarray            # (C, 4) float64: sin_alt_low, sin_alt_high, az_low, az_high
    centres: np.ndarray          # (C, 3) float64 unit vectors
    weights: np.ndarray          # (C,) float64, solid angle share, sums to 1
    region_of_cell: np.ndarray   # (C,) int32
    starts_at_m: np.ndarray      # (C,) float64, 0 where the region has none
    level_m: np.ndarray          # (C,) float64, NaN where the region gives none


class RunCells(NamedTuple):
    """The cells of one run, the cell size they were cut at and the size the voxel rule asked for."""

    cells: ViewCells
    cell_deg: float              # the width of the cells, in degrees
    cell_deg_wanted: float       # the width the voxel rule gives; below cell_deg when the cells were coarsened


def ray_side(rays_per_patch: int) -> int:
    """Rays per side of the square grid of sub-rays that traces one cell."""
    return max(2, math.isqrt(rays_per_patch))


def cell_size_deg(voxel_size: float, far_distance_m: float, rays_per_patch: int) -> float:
    """Cell width in degrees: one voxel at the far distance times the rays per side, within 0.1 to 1."""
    size = math.degrees(voxel_size / far_distance_m) * ray_side(rays_per_patch)
    return min(MAX_CELL_DEG, max(MIN_CELL_DEG, size))


def _column_width(cell_deg: float) -> float:
    """The width in degrees of the lattice's columns for a cell size of *cell_deg*: 360 over a whole number."""
    return 360.0 / max(1, round(360.0 / cell_deg))


def _field(region: Any, key: str, default: Any = None) -> Any:
    if isinstance(region, Mapping):
        return region.get(key, default)
    return getattr(region, key, default)


def outlines_of(region: Any) -> list:
    """The outlines of *region* (a mapping or an object) as a list: its ``outlines``, or its ``outline`` alone."""
    outlines = _field(region, "outlines")
    return list(outlines) if outlines is not None else [_field(region, "outline")]


def _unwrapped_outline(outline: Sequence[Sequence[float]]) -> np.ndarray:
    """Outline as (N, 2) bearing and altitude in degrees, each bearing within 180 of the one before."""
    points = np.array(outline, dtype=np.float64).reshape(-1, 2)
    for i in range(1, len(points)):
        points[i, 0] -= 360.0 * round((points[i, 0] - points[i - 1, 0]) / 360.0)
    return points


def outline_crosses_itself(outline: Sequence[Sequence[float]]) -> bool:
    """True when two non-adjacent edges of the unwrapped outline cross."""
    points = _unwrapped_outline(outline)
    n = len(points)

    def side(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    for i in range(n):
        a, b = points[i], points[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue  # the closing edge touches the first
            c, d = points[j], points[(j + 1) % n]
            if side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0:
                return True
    return False


def _inside(polygon: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Even-odd test of the grid of points (x[:, None], y[None, :]) against *polygon*."""
    inside = np.zeros((len(x), len(y)), dtype=bool)
    px, py = polygon[:, 0], polygon[:, 1]
    for i in range(len(polygon)):
        x0, y0, x1, y1 = px[i - 1], py[i - 1], px[i], py[i]
        if y0 == y1:
            continue
        crosses = (y0 > y) != (y1 > y)
        x_at = x0 + (y - y0) * (x1 - x0) / (y1 - y0)
        inside ^= crosses[None, :] & (x[:, None] < x_at[None, :])
    return inside


def _region_mask(polygon: np.ndarray, col_centres: np.ndarray, row_centres: np.ndarray) -> np.ndarray:
    """(columns, rows) mask of the lattice cells whose centre lies inside the unwrapped *polygon*."""
    mask = np.zeros((len(col_centres), len(row_centres)), dtype=bool)
    low, high = polygon.min(axis=0), polygon.max(axis=0)
    rows = np.nonzero((row_centres >= low[1]) & (row_centres <= high[1]))[0]
    if len(rows) == 0:
        return mask
    for turn in range(math.floor((low[0] - 360.0) / 360.0), math.ceil(high[0] / 360.0) + 1):
        shifted = col_centres + 360.0 * turn
        cols = np.nonzero((shifted >= low[0]) & (shifted <= high[0]))[0]
        if len(cols) == 0:
            continue
        found = _inside(polygon, shifted[cols], row_centres[rows])
        mask[np.ix_(cols, rows)] |= found
    return mask


def outline_mask(outline: Sequence[Sequence[float]], col_centres: np.ndarray, row_centres: np.ndarray) -> np.ndarray:
    """(columns, rows) mask of the lattice centres (bearings, altitudes in degrees) inside *outline*, read as the engine reads it."""
    return _region_mask(_unwrapped_outline(outline), col_centres, row_centres)


def view_cells(regions: Sequence[Any], north_deg: float, cell_deg: float) -> ViewCells:
    """Cut *regions* into direction cells.

    Each region has ``name``, ``outline`` (pairs of bearing and altitude in
    degrees) or ``outlines`` (a list of such outlines; a cell belongs to the
    region when its centre lies inside any of them), and optionally
    ``starts_at_m`` and ``level_m``. A bearing is
    turned by *north_deg* into the model frame. Each corner of an outline is
    taken within 180 degrees of the one before, so a region wider than 180
    degrees needs corners in between. The closing edge is not unwrapped: the
    last corner connects back to the first as their unwrapped bearings stand.
    Raises ``ViewRegionTooSmallError`` when none of a region's outlines holds a
    cell, and ``ValueError`` as a guard for a *cell_deg* given directly, when the cells outnumber
    ``MAX_VIEW_CELLS`` (:func:`cells_of_run` sizes the cells of a run so it
    stays within the limit).
    """
    cells = _cut(regions, north_deg, cell_deg)
    if len(cells.weights) > MAX_VIEW_CELLS:
        raise ValueError(
            f"view_cells: the view regions make {len(cells.weights)} direction cells at a cell size of "
            f"{cell_deg:g} degrees, above the limit of {MAX_VIEW_CELLS}.")
    return cells


def _cut(regions: Sequence[Any], north_deg: float, cell_deg: float) -> ViewCells:
    """The cells of :func:`view_cells`, without the guard on their count."""
    n_cols = max(1, round(360.0 / cell_deg))
    n_rows = max(1, round(180.0 / (cell_deg / 2.0)))
    col_width, row_height = 360.0 / n_cols, 180.0 / n_rows
    col_centres = (np.arange(n_cols) + 0.5) * col_width
    row_centres = -90.0 + (np.arange(n_rows) + 0.5) * row_height

    claimed = np.zeros((n_cols, n_rows), dtype=bool)
    owner = np.full((n_cols, n_rows), -1, dtype=np.int32)       # the region that took each cell
    col_ids, row_ids, region_ids = [], [], []
    for index, region in enumerate(regions):
        own = np.zeros((n_cols, n_rows), dtype=bool)
        for outline in outlines_of(region):
            own |= _region_mask(_unwrapped_outline(outline), col_centres, row_centres)
        if not own.any():
            raise ViewRegionTooSmallError(
                f"view region {_field(region, 'name')!r} holds no cell at a cell size of "
                f"{col_width:g} by {row_height:g} degrees", region=str(_field(region, "name")))
        mine = own & ~claimed
        if not mine.any():
            # Every cell of it belongs to earlier regions: it would report no view and say nothing
            earlier = ", ".join(repr(_field(regions[i], "name")) for i in sorted(set(owner[own].tolist())))
            raise ValueError(
                f"view region {_field(region, 'name')!r} lies inside {earlier}, listed before it, which takes all its "
                f"cells: a direction belongs to one region. Draw them apart, or list {_field(region, 'name')!r} first.")
        claimed |= mine
        owner[mine] = index
        cols, rows = np.nonzero(mine)
        col_ids.append(cols)
        row_ids.append(rows)
        region_ids.append(np.full(len(cols), index, dtype=np.int32))
    cols = np.concatenate(col_ids) if col_ids else np.zeros(0, dtype=np.int64)
    rows = np.concatenate(row_ids) if row_ids else np.zeros(0, dtype=np.int64)
    region_of_cell = np.concatenate(region_ids) if region_ids else np.zeros(0, dtype=np.int32)

    turn = math.radians(north_deg)
    az_low = np.radians(cols * col_width) + turn
    az_high = np.radians((cols + 1) * col_width) + turn
    alt_low = np.radians(-90.0 + rows * row_height)
    alt_high = np.radians(-90.0 + (rows + 1) * row_height)
    cells = np.stack([np.sin(alt_low), np.sin(alt_high), az_low, az_high], axis=1)

    az_mid, alt_mid = (az_low + az_high) / 2.0, (alt_low + alt_high) / 2.0
    centres = np.stack([np.cos(alt_mid) * np.sin(az_mid), np.cos(alt_mid) * np.cos(az_mid),
                        np.sin(alt_mid)], axis=1)
    solid = (cells[:, 1] - cells[:, 0]) * (cells[:, 3] - cells[:, 2])
    weights = solid / solid.sum() if len(solid) else solid

    starts = np.array([float(_field(r, "starts_at_m") or 0.0) for r in regions], dtype=np.float64)
    levels = np.array([np.nan if _field(r, "level_m") is None else float(_field(r, "level_m"))
                       for r in regions], dtype=np.float64)
    return ViewCells(cells, centres, weights, region_of_cell,
                     starts[region_of_cell] if len(regions) else np.zeros(0),
                     levels[region_of_cell] if len(regions) else np.zeros(0))


def cells_of_run(settings: Any, sample_points: np.ndarray, grid_origin: Sequence[float], grid_extent: float,
                 frame_z: float, default_level: float) -> RunCells:
    """The cells of ``settings.view_regions`` for one run, in the run's local frame.

    The cell size wanted is one voxel (``settings.voxel_size``) seen from the
    far distance, the largest distance from a sample point to a corner of the
    cubic voxel grid, times the rays per side (``settings.rays_per_patch``).
    When the cells at that size need more than ``MAX_VIEW_SUB_RAYS`` sub-rays
    (cells times the rays per side squared), they are cut again at the wanted
    size times the square root of the sub-rays over the limit, enlarged by
    ``_COARSEN_STEP`` while still above it; the 1 degree upper bound does not
    apply then. A region's level is turned from world z into the local frame
    by taking off *frame_z*; a region without a level takes *default_level*.
    Raises ``ValueError`` when none of a region's outlines holds a cell, or when earlier regions take all its cells.
    """
    corners = np.asarray(grid_origin, dtype=np.float64) + float(grid_extent) * np.array(
        [[i, j, k] for i in (0, 1) for j in (0, 1) for k in (0, 1)], dtype=np.float64)
    points = np.asarray(sample_points, dtype=np.float64).reshape(-1, 3)
    far = float(np.linalg.norm(points[:, None, :] - corners[None, :, :], axis=2).max())
    wanted = cell_size_deg(float(settings.voxel_size), far, int(settings.rays_per_patch))
    regions, north_deg = settings.view_regions or [], float(settings.north_deg)
    per_cell = ray_side(int(settings.rays_per_patch)) ** 2
    size = wanted
    cells = _cut(regions, north_deg, size)
    if len(cells.weights) * per_cell > MAX_VIEW_SUB_RAYS:
        size = wanted * math.sqrt(len(cells.weights) * per_cell / MAX_VIEW_SUB_RAYS)
        cells = _cut(regions, north_deg, size)
        while len(cells.weights) * per_cell > MAX_VIEW_SUB_RAYS:
            size *= _COARSEN_STEP
            cells = _cut(regions, north_deg, size)
    level = np.where(np.isnan(cells.level_m), float(default_level), cells.level_m - float(frame_z))
    return RunCells(cells._replace(level_m=level), _column_width(size), _column_width(wanted))
