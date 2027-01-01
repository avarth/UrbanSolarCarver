"""Remove voxels that float, or that rise too steeply, after carving.

A cutoff is a limit on the scores of the voxels: those with a higher score are
carved. It treats each voxel alone. It can therefore leave voxels that float
above a gap, and columns that stand far above their neighbours. Two rules
correct this:

- What stands above a run of carved voxels is carved too (setting
  `carve_above`). `carve_above_columns` applies this rule to a mask, and
  `carve_above_scores` includes it in the scores.
- `limit_column_slope` lowers columns that rise too steeply (setting
  `max_slope_deg`).

Both rules only remove voxels, so they never add a voxel that blocks sun, sky or
view.

Conventions
-----------
Grids have the shape (X, Y, Z), and Z points up. A column is all voxels with the
same X and Y. In a mask, True means that the voxel is kept. Voxels are cubes.

The functions whose names end in `_kernel`, and `_slope_envelope`, are compiled
with Numba, because plain Python loops over all columns are slow.
"""

import warnings

import numpy as np
from numba import njit


def carve_above_columns(
    mask: "np.ndarray",
    voxel_grid: "np.ndarray",
    min_consecutive: int = 1,
) -> "np.ndarray":
    """Carve what stands above the carved voxels of each column.

    A run is a series of carved voxels directly above each other in a column. It
    ends at a kept voxel or at an empty cell. All voxels above the lowest run
    that is long enough are carved.

    Parameters
    ----------
    mask : (X, Y, Z) bool array
        True for the voxels that the cutoff keeps. It is not changed.
    voxel_grid : (X, Y, Z) bool array
        True for the occupied voxels before carving.
    min_consecutive : int, default 1
        Number of voxels that a run needs. With 2 or 3, a single carved voxel
        does not remove what stands above it, which then floats.

    Returns
    -------
    (X, Y, Z) bool array
        A copy of `mask` without the voxels above that run.
    """
    out = np.ascontiguousarray(mask.astype(bool, copy=True))
    occ = np.ascontiguousarray(voxel_grid.astype(bool, copy=False))
    _carve_above_kernel(out, occ, int(min_consecutive))
    return out


@njit(cache=True)
def _carve_above_kernel(out, voxel_grid, min_consecutive):
    """Do the work of `carve_above_columns`. Changes `out` in place."""
    nx, ny, nz = out.shape
    for x in range(nx):
        for y in range(ny):
            trigger_top = -1
            z = 0
            while z < nz:
                # An empty cell can be False in `out` too, but it was not
                # carved.
                if voxel_grid[x, y, z] and not out[x, y, z]:
                    run_start = z
                    while z < nz and voxel_grid[x, y, z] and not out[x, y, z]:
                        z += 1
                    if z - run_start >= min_consecutive:
                        trigger_top = z - 1
                        break
                else:
                    z += 1

            if trigger_top >= 0:
                for z_above in range(trigger_top + 1, nz):
                    if voxel_grid[x, y, z_above]:
                        out[x, y, z_above] = False


def carve_above_scores(scores, occupancy, min_consecutive: int = 1) -> np.ndarray:
    """Return, for each voxel, the cutoff below which it is removed.

    The result contains the effect of `carve_above_columns`. One comparison with
    a cutoff then gives the same mask as carving by score and applying that
    function. Many cutoffs can be tested without repeating the column rule.

    Parameters
    ----------
    scores : (X, Y, Z) float array
        Voxels with a score above the cutoff are carved. NaN counts as infinite,
        so such a voxel is always carved.
    occupancy : (X, Y, Z) bool array
        True for the occupied voxels before carving.
    min_consecutive : int, default 1
        Number of carved voxels above each other that is needed to carve what
        stands above them.

    Returns
    -------
    (X, Y, Z) float64 array
        The voxel is removed if the cutoff is below this value. The values of
        empty cells have no meaning.

    Notes
    -----
    A voxel is removed for one of two reasons. Its own score is above the
    cutoff, or all scores of a run of `min_consecutive` voxels below it are. All
    scores of a run are above the cutoff if the smallest one is. The value is
    therefore:

        value = max(own score, largest of min(scores of the run))

    Here a run is any `min_consecutive` occupied voxels directly above each
    other, with no empty cell between them. The largest is taken over all runs
    below the voxel in its column.

    Examples
    --------
    The second voxel from the ground scores 5. It takes the two voxels above it
    with it at every cutoff below 5:

    >>> scores = np.array([[[0.0, 5.0, 1.0, 2.0]]])
    >>> carve_above_scores(scores, np.ones((1, 1, 4), dtype=bool))
    array([[[0., 5., 5., 5.]]])
    """
    s = np.ascontiguousarray(np.asarray(scores, dtype=np.float64))
    occ = np.ascontiguousarray(np.asarray(occupancy, dtype=bool))
    out = np.empty_like(s)
    _carve_above_scores_kernel(s, occ, int(min_consecutive), out)
    return out


@njit(cache=True)
def _carve_above_scores_kernel(scores, occ, k, out):
    """Do the work of `carve_above_scores`. Writes the result into `out`.

    `k` is the number of voxels in a run. `trigger` is the largest of the
    smallest scores of the runs below the current voxel.
    """
    nx, ny, nz = occ.shape
    for x in range(nx):
        for y in range(ny):
            trigger = -np.inf
            run = 0
            for z in range(nz):
                value = scores[x, y, z]
                if value != value:          # only NaN differs from itself
                    value = np.inf
                if not occ[x, y, z]:
                    out[x, y, z] = value
                    run = 0
                    continue
                out[x, y, z] = max(value, trigger)
                run += 1
                if run >= k:
                    window = value
                    for zz in range(z - k + 1, z):
                        below = scores[x, y, zz]
                        if below != below:
                            below = np.inf
                        window = min(window, below)
                    trigger = max(trigger, window)


def limit_column_slope(mask, occupancy, max_slope_deg: float, median_size: int = 5):
    """Lower the columns that rise too steeply above their neighbours.

    Neighbouring columns with almost equal scores can end at very different
    heights. The heights are smoothed with a median filter and then limited to a
    maximum slope. This turns cliffs into ramps and removes spires.

    Parameters
    ----------
    mask : (X, Y, Z) bool array
        True for the kept voxels. It is not changed.
    occupancy : (X, Y, Z) bool array
        True for the occupied voxels before carving. Columns without any are not
        part of the building and are left out of the calculation.
    max_slope_deg : float
        Largest slope in degrees above horizontal, between 0 and 90. It is
        measured against the median heights, so the difference to a single
        neighbour can be larger, for example beside a narrow slot.
    median_size : int, default 5
        Width of the window of the median filter, in voxels.

    Returns
    -------
    (X, Y, Z) bool array
        A copy of `mask` without the voxels above the limit.

    Raises
    ------
    ValueError
        If `max_slope_deg` is not between 0 and 90. Both ends are excluded.

    Notes
    -----
    The height of a column is that of its highest kept voxel. Gaps below it do
    not matter. With all lengths in voxels, the limit of a column c is:

        rise     = tan(max_slope_deg)
        limit(c) = rise + min over q of (median(q) + rise * distance(c, q))

    Here median(q) is the median height in the window around a column q. The
    distance is that of a way over columns of the building (see
    `_slope_envelope`). Voxels above the limit are removed. The first `rise`
    lets each column stand up to `rise` voxels above its own median.

    The median ignores what fills less than half of the window, such as a spire
    or a narrow slot. A spire therefore ends at most `rise` voxels above flat
    surroundings, which is 3 whole voxels at 75 degrees. At the edge of the
    building the window holds fewer columns. A tall strip along the edge that is
    two columns wide is therefore not ignored.

    If `mask` has fewer voxels, no limit becomes higher. A lower cutoff
    therefore never keeps a voxel that a higher cutoff removes.
    """
    from numpy.lib.stride_tricks import sliding_window_view
    if not 0.0 < max_slope_deg < 90.0:
        raise ValueError(f"max_slope_deg must be between 0 and 90, got {max_slope_deg}")
    z = np.arange(mask.shape[2])
    building = np.asarray(occupancy, dtype=bool).any(axis=2)
    top = np.where(mask.any(axis=2), (mask * (z + 1)).max(axis=2), 0).astype(np.float64)
    half = median_size // 2
    with np.errstate(all="ignore"), warnings.catch_warnings():
        # Windows without a building column give a warning. Their median is not
        # used.
        warnings.simplefilter("ignore", RuntimeWarning)
        windows = sliding_window_view(
            np.pad(np.where(building, top, np.nan), half, constant_values=np.nan),
            (median_size, median_size))
        reference = np.where(building, np.nanmedian(windows, axis=(-2, -1)), 0.0)
    rise = float(np.tan(np.radians(max_slope_deg)))
    cap = _slope_envelope(np.ascontiguousarray(reference), building, rise, rise * np.sqrt(2.0))
    cap = np.minimum(top, cap + rise)
    # The 1e-9 makes up for rounding errors. The computed tangent of 45 degrees,
    # for example, is slightly below 1, and would be rounded down to 0.
    return mask & (z[None, None, :] < np.floor(cap + 1e-9)[:, :, None])


@njit(cache=True)
def _slope_envelope(h, valid, rise_axis, rise_diag):
    """Lower the heights so that none rises too steeply above another.

    Parameters
    ----------
    h : (X, Y) float array
        Height of each column in voxels. It is changed in place.
    valid : (X, Y) bool array
        True for the columns of the building. The others are neither read nor
        changed.
    rise_axis : float
        Largest allowed height of a column above one of the four columns beside
        it, in voxels.
    rise_diag : float
        Largest allowed height of a column above one of the four columns at its
        corners, in voxels.

    Returns
    -------
    (X, Y) float array
        `h` itself.

    Notes
    -----
    Each column limits every other column to its own height plus the rise along
    the shortest way between them. The way goes over columns of the building,
    straight or diagonally. If no courtyard or notch lies in between, it is at
    most about 8 % longer than the straight line. Columns that no such way
    connects do not limit each other.

    The first pass carries the limits towards higher X and Y, and the second
    pass carries them back. This is enough for a rectangle along the axes of the
    grid. In an L or U shape, or around a courtyard, two passes can miss part of
    a way. Some columns then stay higher than allowed, and the result depends on
    how the building is turned.
    """
    nx, ny = h.shape
    for i in range(nx):
        for j in range(ny):
            if not valid[i, j]:
                continue
            for di, dj, r in ((-1, 0, rise_axis), (0, -1, rise_axis),
                              (-1, -1, rise_diag), (-1, 1, rise_diag)):
                a, b = i + di, j + dj
                if 0 <= a < nx and 0 <= b < ny and valid[a, b] and h[a, b] + r < h[i, j]:
                    h[i, j] = h[a, b] + r
    for i in range(nx - 1, -1, -1):
        for j in range(ny - 1, -1, -1):
            if not valid[i, j]:
                continue
            for di, dj, r in ((1, 0, rise_axis), (0, 1, rise_axis),
                              (1, 1, rise_diag), (1, -1, rise_diag)):
                a, b = i + di, j + dj
                if 0 <= a < nx and 0 <= b < ny and valid[a, b] and h[a, b] + r < h[i, j]:
                    h[i, j] = h[a, b] + r
    return h
