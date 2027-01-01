"""Divide the view regions into small view cells.

A view region is a range of directions that the user draws, such as the
directions towards the sea. It is drawn as one or more outlines in bearing and
altitude. Rays can only follow single directions, so each region is divided into
cells, and every cell gets a few rays.

Contents
--------
- `cells_of_run` chooses the cell size for a run and cuts the cells.
  `cell_size_deg` calculates this size. `ray_side` gives the number of sub-rays
  along each side of a cell.
- `view_cells` cuts the cells for a given size.
- `outlines_of`, `outline_crosses_itself` and `outline_mask` read the outlines.

Conventions
-----------
Bearings and altitudes of outlines are in degrees. A bearing is measured
clockwise from north, and an altitude upwards from the horizon. The azimuth of a
cell is in radians, clockwise from the +Y axis of the model. An altitude alt and
an azimuth az stand for the direction:

    (cos(alt) * sin(az), cos(alt) * cos(az), sin(alt))

V is the number of cells. Their extent has the same form as that of the sky
patches (see `tregenza_patch_cells`).

Background
----------
The Background of carving.py explains test point and sub-ray. All regions use
one lattice of cells, which covers all directions. The columns begin at bearing
0 and the rows at altitude -90 degrees. A row is half as high as a column is
wide. A cell belongs to a region if its centre lies inside one of the outlines.
If this holds for several regions, the cell belongs to the first of them.

The weight of a cell is its solid angle, as a share of that of all cells:

    solid angle = (sin(alt_high) - sin(alt_low)) * (az_high - az_low)
"""

from __future__ import annotations

import math
from typing import Any, Mapping, NamedTuple, Sequence

import numpy as np

from ..errors import ViewRegionTooSmallError

# Largest number of sub-rays per test point in a run. With 16 sub-rays per cell
# this is 20,000 cells. If a run needs more, its cells are enlarged and a
# warning is reported.
MAX_VIEW_SUB_RAYS = 320_000
# Largest number of cells that `view_cells` accepts. It is the number that a run
# can reach with 4 sub-rays per cell, the fewest possible.
MAX_VIEW_CELLS = MAX_VIEW_SUB_RAYS // 4
# Factor by which `cells_of_run` enlarges the cells again if there are still too
# many sub-rays.
_COARSEN_STEP = 1.05
# Smallest and largest width that `cell_size_deg` returns, in degrees.
# `cells_of_run` can make the cells wider.
MIN_CELL_DEG = 0.1
MAX_CELL_DEG = 1.0


class ViewCells(NamedTuple):
    """View cells of the view regions, ordered by region.

    Attributes
    ----------
    cells : (V, 4) float64 array
        Extent of each cell: the sines of its lowest and highest altitude, then
        its first and last azimuth in radians.
    centres : (V, 3) float64 array
        Unit vectors to the middle of each cell, in altitude and azimuth.
    weights : (V,) float64 array
        Solid angle of each cell as a share of that of all cells.
    region_of_cell : (V,) int32 array
        Number of the view region of each cell.
    starts_at_m : (V,) float64 array
        Horizontal distance in metres from the test point to what the region
        shows, such as the sea behind a coast. A sight line that comes down to
        `level_m` before this distance ends on land and is blocked. 0 if none is
        given.
    level_m : (V,) float64 array
        Elevation of what the region shows, such as the sea, in metres. It is
        only needed with `starts_at_m`. NaN if none is given.
    """

    cells: np.ndarray
    centres: np.ndarray
    weights: np.ndarray
    region_of_cell: np.ndarray
    starts_at_m: np.ndarray
    level_m: np.ndarray


class RunCells(NamedTuple):
    """View cells of a run and their size.

    Attributes
    ----------
    cells : ViewCells
    cell_deg : float
        Width of the cells in degrees.
    cell_deg_wanted : float
        Width before the cells were enlarged because of `MAX_VIEW_SUB_RAYS`.
        Equal to `cell_deg` if this was not needed.
    """

    cells: ViewCells
    cell_deg: float
    cell_deg_wanted: float


def ray_side(rays_per_patch: int) -> int:
    """Return the number of sub-rays along each side of a cell.

    It is at least 2, so `rays_per_patch` = 1 also gives 4 sub-rays per cell.
    The test with `starts_at_m` works only with sub-rays.
    """
    return max(2, math.isqrt(rays_per_patch))


def cell_size_deg(voxel_size: float, far_distance_m: float, rays_per_patch: int) -> float:
    """Return the cell width at which sight lines are about one voxel apart.

    Parameters
    ----------
    voxel_size : float
        Edge length of a voxel in metres.
    far_distance_m : float
        Largest distance from a test point to a corner of the voxel grid, in
        metres.
    rays_per_patch : int
        Sub-rays per cell. At least 4 are used.

    Returns
    -------
    float
        Width in degrees, limited to the range from 0.1 to 1.

    Notes
    -----
    Seen from the far distance, a voxel fills an angle of about `voxel_size /
    far_distance_m` radians. The cell is that angle multiplied by the sub-rays
    along its side. Near the horizon, neighbouring sub-rays of one test point
    are then about one voxel apart horizontally at the far distance. In altitude
    they are about half a voxel apart, because a cell is half as high as it is
    wide.

    With wider cells, sight lines could miss voxels at the far side of the grid,
    and the scores could show bands.
    """
    size = math.degrees(voxel_size / far_distance_m) * ray_side(rays_per_patch)
    return min(MAX_CELL_DEG, max(MIN_CELL_DEG, size))


def _column_width(cell_deg: float) -> float:
    """Return the width of the columns of the lattice in degrees.

    This is `cell_deg`, changed slightly so that a whole number of columns fits
    in 360 degrees.
    """
    return 360.0 / max(1, round(360.0 / cell_deg))


def _field(region: Any, key: str, default: Any = None) -> Any:
    if isinstance(region, Mapping):
        return region.get(key, default)
    return getattr(region, key, default)


def outlines_of(region: Any) -> list:
    """Return the outlines of a view region as a list.

    Parameters
    ----------
    region : mapping or object
        With `outlines`, or with a single `outline`.
    """
    outlines = _field(region, "outlines")
    return list(outlines) if outlines is not None else [_field(region, "outline")]


def _unwrapped_outline(outline: Sequence[Sequence[float]]) -> np.ndarray:
    """Return an outline whose bearings do not jump at north.

    Turns of 360 degrees are added or taken off, so that each bearing is within
    180 degrees of the one before. An edge from 350 to 10 degrees then runs to
    370 and crosses north. The edge from the last corner to the first is not
    shortened in this way (see `view_cells`).

    Returns
    -------
    (N, 2) float64 array
        Bearing and altitude of each corner, in degrees.
    """
    points = np.array(outline, dtype=np.float64).reshape(-1, 2)
    for i in range(1, len(points)):
        points[i, 0] -= 360.0 * round((points[i, 0] - points[i - 1, 0]) / 360.0)
    return points


def outline_crosses_itself(outline: Sequence[Sequence[float]]) -> bool:
    """Return whether two edges of an outline cross.

    Edges that only touch, or that lie on the same line, do not count.
    """
    points = _unwrapped_outline(outline)
    n = len(points)

    def side(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    for i in range(n):
        a, b = points[i], points[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue  # These two edges share the first corner.
            c, d = points[j], points[(j + 1) % n]
            if side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0:
                return True
    return False


def _inside(polygon: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Return which points of a grid lie inside a polygon.

    A point is inside if a line from it in one direction crosses an odd number
    of edges (even-odd rule).

    Parameters
    ----------
    polygon : (N, 2) array
        Corners.
    x, y : 1-D arrays
        The grid has a point for each pair of an x and a y.

    Returns
    -------
    (len(x), len(y)) bool array
    """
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
    """Return which cells of the lattice have their centre inside an outline.

    Parameters
    ----------
    polygon : (N, 2) array
        Outline from `_unwrapped_outline`. Its bearings can be below 0 or above
        360, so the lattice is also compared with it after shifts by whole
        turns.
    col_centres, row_centres : 1-D arrays
        Bearings of the columns and altitudes of the rows, in degrees.

    Returns
    -------
    (columns, rows) bool array
    """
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
    """Return which cells of a lattice have their centre inside an outline.

    Parameters
    ----------
    outline : sequence of pairs
        Bearing and altitude of each corner, in degrees.
    col_centres, row_centres : 1-D arrays
        Bearings of the columns and altitudes of the rows, in degrees.

    Returns
    -------
    (columns, rows) bool array
    """
    return _region_mask(_unwrapped_outline(outline), col_centres, row_centres)


def view_cells(regions: Sequence[Any], north_deg: float, cell_deg: float) -> ViewCells:
    """Divide view regions into view cells of a given size.

    Parameters
    ----------
    regions : sequence of mappings or objects
        Each has a `name` and either `outline` or `outlines`. An outline is a
        list of corners, as pairs of bearing and altitude in degrees.
        `starts_at_m` and `level_m` are optional.
    north_deg : float
        Direction of north in degrees, clockwise from the +Y axis. It is added
        to the bearings.
    cell_deg : float
        Wanted width of a cell in degrees. It is rounded so that a whole number
        of cells fits in 360 degrees.

    Returns
    -------
    ViewCells

    Raises
    ------
    ViewRegionTooSmallError
        If a region contains the centre of no cell.
    ValueError
        If all cells of a region belong to earlier regions, or if there are more
        than `MAX_VIEW_CELLS` cells.

    Notes
    -----
    From one corner to the next, the shorter way around the horizon is taken. An
    edge longer than 180 degrees therefore needs a corner in between. The edge
    from the last corner to the first does not follow this rule. It joins the
    two bearings directly, even if that is the longer way.

    For example, an edge from 0 to 200 degrees needs a corner at about 100,
    unless it is the edge from the last corner to the first.
    """
    cells = _cut(regions, north_deg, cell_deg)
    if len(cells.weights) > MAX_VIEW_CELLS:
        raise ValueError(
            f"view_cells: the view regions make {len(cells.weights)} direction cells at a cell size of "
            f"{cell_deg:g} degrees, above the limit of {MAX_VIEW_CELLS}.")
    return cells


def _cut(regions: Sequence[Any], north_deg: float, cell_deg: float) -> ViewCells:
    """Do the work of `view_cells`, without the limit on the number of cells."""
    n_cols = max(1, round(360.0 / cell_deg))
    n_rows = max(1, round(180.0 / (cell_deg / 2.0)))
    col_width, row_height = 360.0 / n_cols, 180.0 / n_rows
    col_centres = (np.arange(n_cols) + 0.5) * col_width
    row_centres = -90.0 + (np.arange(n_rows) + 0.5) * row_height

    claimed = np.zeros((n_cols, n_rows), dtype=bool)
    # Number of the region that each cell belongs to.
    owner = np.full((n_cols, n_rows), -1, dtype=np.int32)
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
            # Such a region would have no view to report.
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
    """Divide the view regions of a run into view cells.

    Parameters
    ----------
    settings : PreprocessingSettings
        Its `view_regions`, `voxel_size`, `rays_per_patch` and `north_deg` are
        read.
    sample_points : (P, 3) array
        Test points, in the local frame of preprocessing.py.
    grid_origin : sequence of 3 float
        Lower corner of the voxel grid, in the local frame.
    grid_extent : float
        Edge length of the voxel grid in metres.
    frame_z : float
        Elevation of the local frame in the model. It is taken off `level_m`,
        which the user gives in the coordinates of the model.
    default_level : float
        Level of the regions that give none, in the local frame.

    Returns
    -------
    RunCells
        With `level_m` in the local frame.

    Raises
    ------
    ValueError
        If a region has no cell of its own (see `view_cells`).

    Notes
    -----
    The cell size comes from `cell_size_deg`. The far distance is the largest
    one from a test point to a corner of the voxel grid.

    If the cells need more than `MAX_VIEW_SUB_RAYS` sub-rays, they are enlarged.
    The number of cells falls with the square of their size, so the size is
    multiplied by `sqrt(sub-rays / MAX_VIEW_SUB_RAYS)`. If this is not enough,
    steps of 5 % follow. The cells can then be wider than 1 degree.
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
