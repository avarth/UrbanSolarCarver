"""Divide the maximum volume into floors and draw the outline of each floor.

The footprint is divided into bays: cells of about `bay_width` by `bay_width`,
aligned with the facades. On each floor a bay is either built or left out. It is
built if it lies inside the maximum volume and enough of it lies inside the
envelope (`build_floors` gives all conditions). Connected built bays form a
floor plate. docs/massing.md describes the method with its settings.

Contents
--------
- `footprint_polygons`, `footprint_from_columns` and `split_facades` give the
  footprint and its facades.
- `assign_faces`, `cut_bays` and `bay_polygons` divide the footprint into bays
  and draw them.
- `floor_levels` and `build_floors` decide which bays are built on each floor.
- `footprint_for_allocation` gives the footprint to aim for. `trim_bays`,
  `trim_with_order` and `grow_bays` remove or add bays to reach a floor area.
  `floors_of_mask`, `floors_side_by_side` and `with_kept_bays` turn the result
  into floors again.
- `plate_polygons` and `prism_mesh` give the outline and the mesh of a plate.

Conventions
-----------
Lengths are in metres. Plan coordinates are local: they are measured from the
lower corner of the voxel grid. Column (i, j) therefore covers i * voxel_size to
(i + 1) * voxel_size in x, and the same with j in y. Heights are those of the
model. Shapes are given with N for columns, B for bays and F for floors.

The outlines of the footprint and of the plates have the building on their left:
exterior rings run counter-clockwise and holes clockwise. For a facade with the
unit direction (x, y), the unit normal (-y, x) therefore points into the
building. The outlines of `bay_polygons` can run either way.

Background
----------
Maximum volume
    The largest building volume allowed on the site, before carving.
Envelope
    The part of the maximum volume that is left after carving.
Column
    The voxels above one square of the grid, not a structural column. Only
    columns with a voxel of the maximum volume are used.
Footprint
    The area that the maximum volume covers in plan, without the columns that
    the context takes. It can consist of several separate polygons, called
    parts. The functions that remove or add bays use the footprint of the built
    floors. It is the total area of the bays with at least one built floor, in
    m².
Corner
    A point where the edge of the footprint turns by more than 30 degrees.
Facade
    An outer wall of the maximum volume, also one around a courtyard, drawn in
    plan as a line. It runs from one corner to the next, and can be curved. A
    round tower has a single facade.
Face
    The part of the footprint that is assigned to one facade, as a set of
    columns. It is an area in plan, not a surface of the building. Most columns
    belong to their nearest facade, but at a corner the longer facade takes
    columns from the shorter one. The end walls of a slab therefore have no face
    (see `assign_faces`).
Bay
    One cell of a face, about `bay_width` wide and deep. On a floor, also the
    block above this cell, as high as the floor. The app and docs/massing.md
    call it a module.
Row
    The bays one behind the other, from the facade inward.
Plate
    A group of connected built bays on one floor.
Stack
    All built blocks of one bay. Its height is the number of its floors.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
import shapely
from shapely.geometry import LineString, Polygon
from shapely.geometry.polygon import orient

# The outline has a corner where it turns by more than this. Smaller turns
# belong to a curved facade or to one with many short edges.
CORNER_ANGLE_DEG = 30.0
# Smallest angle that a cut between two faces may leave at a corner of a bay
# (see `bay_polygons`).
MIN_CUT_ANGLE_DEG = 30.0
# Tolerance for simplifying the shared edge of two bays that are drawn from
# their columns, as a share of the bay width (see `_outlines_from_columns`).
JOINT_TOLERANCE_SHARE = 0.5
# Shift of the column centres in metres. `assign_faces` gives the reason. The
# two values differ, because an equal shift in x and y would leave a point on a
# line at 45 degrees.
_TIE_SHIFT = np.array([1.1e-6, 2.3e-6])


@dataclass(frozen=True)
class Facade:
    """Outer wall, drawn in plan as a line from corner to corner or as a ring.

    Attributes
    ----------
    part : int
        Index of the footprint polygon.
    line : LineString
        The wall in plan, with the building on its left.
    length : float
        Length of `line`.
    straight : bool
        Whether `line` is a single edge.
    direction : ndarray, shape (2,)
        Unit vector from `start` to `end`. It is (1, 0) if the two are the same
        point.
    start, end : ndarray, shape (2,)
        Ends of `line`.
    closed : bool
        Whether the line is a ring without corners, as for a round tower.
    """
    part: int
    line: LineString
    length: float
    straight: bool
    direction: np.ndarray
    start: np.ndarray
    end: np.ndarray
    closed: bool


@dataclass(frozen=True)
class Corner:
    """Two successive facades and the corner of the building between them.

    Attributes
    ----------
    ending, starting : int
        Indices of the two facades.
    convex : bool
        Whether the outline turns left, so that the angle inside the building is
        below 180 degrees.
    point : ndarray, shape (2,)
        End of the first facade.
    across_short_facades : bool
        Whether facades that are too short for a face lie between the two.
    """
    ending: int
    starting: int
    convex: bool
    point: np.ndarray
    across_short_facades: bool = False


def footprint_polygons(mesh, offset_xy) -> list:
    """Return the area that a mesh covers, seen from above.

    All triangles are projected onto the ground plane and merged. The result
    does not depend on the shape of the base, and overhangs are included.

    Parameters
    ----------
    mesh : trimesh.Trimesh
        The maximum volume or another building volume.
    offset_xy : array_like
        Plan coordinates of the point that becomes the origin of the result.
        Values after the second are not used.

    Returns
    -------
    list of Polygon
        One polygon for each separate part, with its holes. Empty if the mesh
        covers no area.
    """
    tri = np.asarray(mesh.triangles, dtype=np.float64)[:, :, :2] - np.asarray(offset_xy, dtype=np.float64)[:2]
    a, b = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    # Upright triangles project to lines and are left out.
    tri = tri[np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) > 1e-12]
    if not len(tri):
        return []
    # Coordinates are rounded to 1 micrometre, so that the shared edges of the
    # triangles merge exactly.
    merged = shapely.union_all(shapely.polygons(tri), grid_size=1e-6)
    parts = getattr(merged, "geoms", [merged])
    return [orient(p, 1.0) for p in parts if isinstance(p, Polygon) and p.area > 0.0]


def footprint_to_dict(polygons) -> dict:
    """Return polygons as plain lists that can be written as JSON.

    Parameters
    ----------
    polygons : list of Polygon
        The footprint.

    Returns
    -------
    dict
        Under "polygons" one dict for each polygon. Its "exterior" is a list of
        [x, y], and its "holes" is a list of such lists.
    """
    return {"polygons": [{
        "exterior": np.asarray(p.exterior.coords).tolist(),
        "holes": [np.asarray(ring.coords).tolist() for ring in p.interiors],
    } for p in polygons]}


def footprint_from_dict(data) -> list:
    """Return the polygons of a dict from `footprint_to_dict`."""
    return [Polygon(entry["exterior"], entry["holes"]) for entry in data["polygons"]]


def footprint_from_columns(columns, voxel_size) -> list:
    """Return the outline of the occupied columns as a footprint.

    It is used if there is no usable footprint from the mesh. Its edges can be
    up to about one and a half voxels off.

    Parameters
    ----------
    columns : ndarray of bool, shape (nx, ny)
        Columns of the grid with a voxel of the maximum volume.
    voxel_size : float
        Side of a voxel.

    Returns
    -------
    list of Polygon
        One polygon for each separate part, in local coordinates.
    """
    i, j = np.nonzero(columns)
    vs = float(voxel_size)
    squares = shapely.box(i * vs, j * vs, (i + 1) * vs, (j + 1) * vs)
    # An outline at 45 degrees to the grid has steps, whose corners lie 0.71
    # voxels off the straight line. The tolerance is a little larger, so that
    # such an outline becomes one facade and not one for each step.
    merged = shapely.coverage_union_all(squares).simplify(0.75 * vs, preserve_topology=True)
    parts = getattr(merged, "geoms", [merged])
    return [orient(p, 1.0) for p in parts if isinstance(p, Polygon) and p.area > 0.0]


def _facade(part, xy, closed, straight_tolerance=1e-6) -> Facade:
    """Return the facade through the points `xy`.

    It is straight if all points lie within `straight_tolerance` of the line
    from the first to the last one. The points between them are then dropped.
    """
    start, end = xy[0], xy[-1]
    chord = end - start
    norm = float(np.hypot(*chord))
    direction = chord / norm if norm > 0.0 else np.array([1.0, 0.0])
    off_line = np.abs((xy[:, 0] - start[0]) * direction[1] - (xy[:, 1] - start[1]) * direction[0])
    straight = (not closed) and norm > 0.0 and bool(off_line.max() <= straight_tolerance)
    line = LineString([start, end] if straight else xy)
    return Facade(part=part, line=line, length=float(line.length), straight=straight,
                  direction=direction, start=start, end=end, closed=closed)


def _ring_facades(coords, part, corner_angle_deg, straight_tolerance):
    """Return the facades of one ring and the kind of the corner after each.

    The second list tells for each facade whether the corner at its end is
    convex. It is empty for a ring without corners.
    """
    # The last point repeats the first one. Edge k goes from point k to the next
    # one, and `incoming` is the edge that ends at point k.
    pts = np.asarray(coords, dtype=np.float64)[:-1]
    edge = np.roll(pts, -1, axis=0) - pts
    incoming = np.roll(edge, 1, axis=0)
    cross = incoming[:, 0] * edge[:, 1] - incoming[:, 1] * edge[:, 0]
    dot = (incoming * edge).sum(axis=1)
    # Positive where the outline turns left.
    turn = np.degrees(np.arctan2(cross, dot))
    corners = np.flatnonzero(np.abs(turn) > corner_angle_deg)
    if corners.size == 0:
        return [_facade(part, np.vstack([pts, pts[:1]]), closed=True)], []
    n = len(pts)
    facades, convex = [], []
    for a, b in zip(corners, np.roll(corners, -1)):
        idx = np.arange(a, b + 1) if b > a else np.r_[np.arange(a, n), np.arange(0, b + 1)]
        facades.append(_facade(part, pts[idx], closed=False, straight_tolerance=straight_tolerance))
        # The building is on the left of every ring, so a left turn is a convex
        # corner.
        convex.append(bool(turn[b] > 0.0))
    return facades, convex


def split_facades(polygons, corner_angle_deg=CORNER_ANGLE_DEG, straight_tolerance=1e-6):
    """Split the outline of the footprint into facades at its corners.

    Parameters
    ----------
    polygons : list of Polygon
        Parts of the footprint.
    corner_angle_deg : float
        The outline has a corner where it turns by more than this.
    straight_tolerance : float
        A facade is straight if all its vertices lie within this distance of the
        line from its first to its last vertex.

    Returns
    -------
    facades : list of Facade
        Facades of all exterior rings and holes. A ring without corners is one
        closed facade.
    corners : list of Corner
        Corners between two facades. A ring with a single corner has none,
        because its facade would meet itself.

    Notes
    -----
    Footprints from meshes can have vertices a fraction of a millimetre off a
    straight wall. With a tolerance below that, such a wall counts as curved,
    and its bays are drawn less exactly. The default of 1 micrometre is too
    small for these footprints.
    """
    facades, corners = [], []
    for part, polygon in enumerate(polygons):
        polygon = orient(polygon, 1.0)
        for ring in [polygon.exterior, *polygon.interiors]:
            ring_facades, convex = _ring_facades(ring.coords, part, corner_angle_deg, straight_tolerance)
            first = len(facades)
            facades.extend(ring_facades)
            count = len(ring_facades)
            if ring_facades[0].closed:
                continue
            for m in range(count):
                a, b = first + m, first + (m + 1) % count
                if a != b:
                    corners.append(Corner(a, b, convex[m], facades[a].end))
    return facades, corners


@dataclass(frozen=True)
class Faces:
    """Facade of each column, and its position along and behind this facade.

    Attributes
    ----------
    face : ndarray of int, shape (N,)
        Index of the facade.
    u : ndarray, shape (N,)
        Position along the facade, in metres.
    d : ndarray, shape (N,)
        Distance behind the facade, in metres. It is negative in front of a
        straight facade. For a curved facade it can be negative only beyond an
        end. `assign_faces` defines u and d.
    """
    face: np.ndarray
    u: np.ndarray
    d: np.ndarray


def part_of_points(points, polygons):
    """Return the index of the polygon that contains each point.

    A point outside all polygons gets the nearest one.

    Parameters
    ----------
    points : ndarray of Point, shape (N,)
        The points.
    polygons : list of Polygon
        Parts of the footprint.

    Returns
    -------
    ndarray of int, shape (N,)
        Index into `polygons`.
    """
    part = np.full(len(points), -1, dtype=np.int64)
    for k, polygon in enumerate(polygons):
        part[(part < 0) & shapely.intersects(polygon, points)] = k
    missing = part < 0
    if missing.any():
        dist = np.stack([shapely.distance(p, points[missing]) for p in polygons], axis=1)
        part[missing] = np.argmin(dist, axis=1)
    return part


def _half_depth(facade, polygon, voxel_size):
    """Return half the building depth behind a facade, in metres.

    Lines are drawn inward from points along the facade, about one for each
    voxel length. The building depth is the median of their lengths up to the
    next outline. The result is 0 if no line enters the building.
    """
    n = max(1, int(facade.length / voxel_size))
    t = (np.arange(n) + 0.5) * facade.length / n
    step = min(1e-3, facade.length / (4 * n))
    ahead = shapely.get_coordinates(shapely.line_interpolate_point(facade.line, np.minimum(t + step, facade.length)))
    behind = shapely.get_coordinates(shapely.line_interpolate_point(facade.line, np.maximum(t - step, 0.0)))
    at = shapely.get_coordinates(shapely.line_interpolate_point(facade.line, t))
    tangent = ahead - behind
    tangent /= np.linalg.norm(tangent, axis=1, keepdims=True)
    inward = np.stack([-tangent[:, 1], tangent[:, 0]], axis=1)
    x0, y0, x1, y1 = polygon.bounds
    reach = float(np.hypot(x1 - x0, y1 - y0)) + 1.0
    thickness = []
    step_inside = 1e-6
    for p, d in zip(at, inward):
        ray = LineString([p + d * step_inside, p + d * reach])
        inside = ray.intersection(polygon)
        pieces = [g for g in getattr(inside, "geoms", [inside]) if g.length > 0.0]
        # Only the stretch at the facade counts. Behind a courtyard the line can
        # enter the building again.
        first = [g for g in pieces if shapely.distance(g, shapely.Point(p)) < 1e-4]
        if first:
            thickness.append(first[0].length + step_inside)
    return 0.5 * float(np.median(thickness)) if thickness else 0.0


def _longer(a, b, facades):
    """Return the indices of the longer and of the shorter of two facades.

    If both have the same length, as in a square, the one closer to the
    direction of the x axis counts as longer. The result then does not depend on
    the vertex at which the outline starts. If that is equal too, as in a square
    turned by 45 degrees, the lower index counts as longer.
    """
    la, lb = facades[a].length, facades[b].length
    if abs(la - lb) > 1e-9:
        return (a, b) if la > lb else (b, a)
    xa, xb = abs(facades[a].direction[0]), abs(facades[b].direction[0])
    if abs(xa - xb) > 1e-9:
        return (a, b) if xa > xb else (b, a)
    return (a, b) if a < b else (b, a)


def _corners_across_short_facades(facades, corners, short):
    """Return the corners between the facades that have a face.

    A facade marked in `short`, such as a chamfer or a small step, has no face.
    The facades before and after it are then treated as if they met at one
    corner. That corner is convex if the outline turns left from the last edge
    of the first facade to the first edge of the second.
    """
    following = {c.ending: c.starting for c in corners}
    kept = []
    for c in corners:
        if short[c.ending]:
            continue
        nxt = c.starting
        while short[nxt] and nxt != c.ending:
            nxt = following[nxt]
        # No other facade of this ring has a face.
        if nxt == c.ending:
            continue
        if nxt == c.starting:
            kept.append(c)
            continue
        a = np.asarray(facades[c.ending].line.coords)
        b = np.asarray(facades[nxt].line.coords)
        ea, eb = a[-1] - a[-2], b[1] - b[0]
        kept.append(Corner(c.ending, nxt, bool(ea[0] * eb[1] - ea[1] * eb[0] > 0.0),
                           facades[c.ending].end, across_short_facades=True))
    return kept


def _distance_to_tangent(facade, at_end, xy):
    """Return the distance of points from the line through an end edge.

    The edge is the last one of the facade if `at_end`, and the first one
    otherwise.
    """
    coords = np.asarray(facade.line.coords)
    a, b = (coords[-2], coords[-1]) if at_end else (coords[0], coords[1])
    d = (b - a) / np.hypot(*(b - a))
    rel = xy - a
    return np.abs(rel[:, 0] * d[1] - rel[:, 1] * d[0])


def _outside_columns_onto_the_footprint(probe, part, polygons, step_inside=1e-4):
    """Return the points with those outside the footprint moved just inside.

    The voxels of the maximum volume also fill columns with their centre just
    outside a facade that is not parallel to the grid. At a convex corner, such
    a column could stay with the shorter facade while the columns beside it go
    to the longer one (see `assign_faces`). Its bay would then not line up with
    theirs, because each face has its own cuts. Each point outside is therefore
    moved to the nearest point of its part, and `step_inside` metres further.

    `probe` has shape (N, 2), and `part` gives the polygon of each point.
    """
    probe = probe.copy()
    for k, polygon in enumerate(polygons):
        outside = np.flatnonzero((part == k) & ~shapely.contains_xy(polygon, probe[:, 0], probe[:, 1]))
        if not outside.size:
            continue
        on_outline = shapely.get_coordinates(shapely.shortest_line(shapely.points(probe[outside]), polygon))[1::2]
        towards = on_outline - probe[outside]
        length = np.maximum(np.hypot(towards[:, 0], towards[:, 1]), 1e-12)
        probe[outside] = on_outline + towards / length[:, None] * step_inside
    return probe


def assign_faces(xy, facades, corners, polygons, voxel_size, min_facade_length=0.0) -> Faces:
    """Assign each column of the footprint to a facade.

    Each column goes to its nearest facade, as in a Voronoi diagram. At a square
    corner this alone would end both faces in a diagonal. The longer facade
    therefore takes the columns at the corner, up to half the depth of the
    building. The remaining faces end at a right angle to their facade, and the
    end wall of a slab keeps no columns.

    Parameters
    ----------
    xy : ndarray, shape (N, 2)
        Centres of the columns.
    facades : list of Facade
        Facades of `split_facades`.
    corners : list of Corner
        Corners of `split_facades`.
    polygons : list of Polygon
        Parts of the footprint.
    voxel_size : float
        Side of a voxel.
    min_facade_length : float
        Shorter facades, such as chamfers, get no face. Their columns go to the
        neighbouring facades. If all facades of a part are shorter, they keep
        their faces.

    Returns
    -------
    Faces
        Facade, position and depth of each column.

    Notes
    -----
    The half depth of a facade is half the building depth behind it. The longer
    of the two facades at a corner (see `_longer`) gets these columns:

    - Convex corner: the columns of the shorter facade that lie straight behind
      the longer one, up to the half depth of the longer one. If facades without
      a face lie between the two, the area also reaches past the end of the
      longer facade.
    - Reflex corner, where the building has an angle above 180 degrees as inside
      an L: the columns beyond the ends of both facades, up to the half depth of
      each.

    For a straight facade, a column with the centre p has:

        u = (p - centroid of the part) · direction
        d = (p - start of the facade) · inward normal

    u starts at the centroid, so that parallel facades on both sides of a
    building can be cut at the same places.

    For a curved facade, u is the length along it from its start, and d is the
    distance from it. Beyond an end, the end edge is extended as a straight
    line. There u continues along this line, and d is the distance from it.
    """
    xy = np.asarray(xy, dtype=np.float64)
    # A centre can be equally far from two facades. The shift sends all such
    # columns to the same one, so that faces stay rectangular.
    probe = xy + _TIE_SHIFT
    part = part_of_points(shapely.points(probe), polygons)
    probe = _outside_columns_onto_the_footprint(probe, part, polygons)
    points = shapely.points(probe)
    facade_part = np.array([f.part for f in facades])
    short = np.array([f.length < min_facade_length for f in facades])
    for p in np.unique(facade_part):
        if short[facade_part == p].all():
            short[facade_part == p] = False
    corners = _corners_across_short_facades(facades, corners, short)
    lines = np.array([f.line for f in facades], dtype=object)
    dist = shapely.distance(points[:, None], lines[None, :])
    dist = np.where((part[:, None] == facade_part[None, :]) & ~short[None, :], dist, np.inf)
    nearest = np.argmin(dist, axis=1)

    half_depth = np.array([_half_depth(f, polygons[f.part], voxel_size) for f in facades])

    face = nearest.copy()
    for c in (c for c in corners if c.convex):
        longer, shorter = _longer(c.ending, c.starting, facades)
        # Whether the longer facade ends at the corner. Otherwise it starts
        # there.
        at_end = longer == c.ending
        length = facades[longer].length
        t = shapely.line_locate_point(facades[longer].line, points)
        # A column lies straight behind the facade if its nearest point there is
        # not an end. If facades without a face lie between the two, only the
        # far end counts.
        if c.across_short_facades:
            within = (t > 1e-9) if at_end else (t < length - 1e-9)
            depth = _distance_to_tangent(facades[longer], at_end, probe)
        else:
            within = (t > 1e-9) & (t < length - 1e-9)
            depth = dist[:, longer]
        face[(nearest == shorter) & within & (depth <= half_depth[longer])] = longer
    for c in (c for c in corners if not c.convex):
        ending, starting = facades[c.ending], facades[c.starting]
        longer, _ = _longer(c.ending, c.starting, facades)
        at_vertex = ((shapely.line_locate_point(ending.line, points) >= ending.length - 1e-9)
                     & (shapely.line_locate_point(starting.line, points) <= 1e-9))
        near = ((_distance_to_tangent(ending, True, probe) <= half_depth[c.ending])
                & (_distance_to_tangent(starting, False, probe) <= half_depth[c.starting]))
        face[at_vertex & near & (part == ending.part)] = longer

    centroids = np.array([[p.centroid.x, p.centroid.y] for p in polygons])
    u = np.zeros(len(xy))
    d = np.zeros(len(xy))
    for k, f in enumerate(facades):
        mine = face == k
        if not mine.any():
            continue
        if f.straight:
            u[mine] = (xy[mine] - centroids[f.part]) @ f.direction
            inward = np.array([-f.direction[1], f.direction[0]])
            d[mine] = (xy[mine] - f.start) @ inward
        else:
            d[mine] = shapely.distance(points[mine], f.line)
            t = shapely.line_locate_point(f.line, points[mine])
            if not f.closed:
                # Beyond an end, as at a reflex corner, the position continues
                # along the line of the end edge. Otherwise all these columns
                # would have the same position.
                coords = np.asarray(f.line.coords)
                first, last = coords[1] - coords[0], coords[-1] - coords[-2]
                first, last = first / np.hypot(*first), last / np.hypot(*last)
                before, after = (xy[mine] - f.start) @ first, (xy[mine] - f.end) @ last
                at_start, at_end = t <= 1e-9, t >= f.length - 1e-9
                t = np.where(at_start, np.minimum(before, 0.0),
                             np.where(at_end, f.length + np.maximum(after, 0.0), t))
                # The depth is measured from the same line, so that the bays
                # there are square.
                inward_first, inward_last = np.array([-first[1], first[0]]), np.array([-last[1], last[0]])
                d[mine] = np.where(at_start, (xy[mine] - f.start) @ inward_first,
                                   np.where(at_end, (xy[mine] - f.end) @ inward_last, d[mine]))
            u[mine] = t
    return Faces(face=face, u=u, d=d)


def _bay_span(u, voxel_size):
    """Return the length that columns cover along u or d, in metres.

    `u` holds the positions of their centres. One voxel is added to the distance
    between the outermost centres, which is exact only for a facade parallel to
    the grid.
    """
    return float(u.max() - u.min()) + voxel_size


def row_cut_lines(facade, polygon, bay_width):
    """Return the positions of the cuts between the rows of a straight facade.

    Parameters
    ----------
    facade : Facade
        A straight facade.
    polygon : Polygon
        Part of the footprint that the facade belongs to.
    bay_width : float
        Width of a row.

    Returns
    -------
    ndarray
        Positions u along the facade, in increasing order (see `assign_faces`).
        Empty if the part is shorter than two rows.

    Notes
    -----
    The rows are laid from both ends of the part towards its middle. The middle
    row takes the remainder, or the two middle rows share it. With rows of 3 m,
    a length of 10 m gives rows of 3, 4 and 3 m, and 13 m gives 3, 3.5, 3.5 and
    3 m.

    With at least three rows, the first and last row therefore have the normal
    width. A remainder at an end would make the last row wider. In a block with
    a courtyard that is carved lower, this row could be wider than the wing at
    the end. Its bays would then reach over the courtyard and could be left out.
    The opposite parallel facade is cut at the same places.
    """
    w = float(bay_width)
    centroid = np.array(polygon.centroid.coords[0])
    extent = (np.asarray(polygon.exterior.coords) - centroid) @ facade.direction
    lo, hi = float(extent.min()), float(extent.max())
    n = int(np.floor((hi - lo) / w + 1e-9))
    from_each_end = max(n - 1, 0) // 2
    cuts = [lo + w * np.arange(1, from_each_end + 1), hi - w * np.arange(from_each_end, 0, -1)]
    if n >= 2 and n % 2 == 0:
        cuts.append([0.5 * (lo + hi)])
    return np.sort(np.concatenate(cuts))


def _rows(faces, mine, facade, polygon, bay_width):
    """Return the row number of the columns `mine` of a facade.

    A curved facade is cut every `bay_width` of its length, from its start.
    """
    if facade.straight:
        return np.searchsorted(row_cut_lines(facade, polygon, bay_width), faces.u[mine] + 1e-9, side="right")
    return np.floor(faces.u[mine] / bay_width + 1e-9).astype(np.int64)


def cut_bays(faces: Faces, facades, polygons, bay_width, voxel_size):
    """Divide each face into bays.

    The cuts run across the facade and parallel to it, `bay_width` apart, so
    most bays are squares. A bay that takes a remainder is larger, usually less
    than twice as wide or deep and in rare cases more than three times. A bay is
    smaller where the face itself is smaller.

    Parameters
    ----------
    faces : Faces
        Facade, position and depth of each column.
    facades : list of Facade
        Facades of the footprint.
    polygons : list of Polygon
        Parts of the footprint.
    bay_width : float
        Width and depth of a bay.
    voxel_size : float
        Side of a voxel.

    Returns
    -------
    bay : ndarray of int, shape (N,)
        Bay of each column, from 0 to B - 1.
    bay_face : ndarray of int, shape (B,)
        Index of the facade of each bay.

    Notes
    -----
    `row_cut_lines` gives the cuts across a straight facade. The cuts parallel
    to it lie at the depths `bay_width`, 2 * `bay_width` and so on. A face can
    end inside the building, at a corner area that belongs to another facade.
    Its first or last row can then be narrower than `bay_width`, and joins the
    row beside it. If the last bay of a row is shallower than `bay_width`, it
    joins the one in front.

    The maximum volume of a perimeter block can also cover its courtyard, where
    the carving lowers it. Without cuts in depth, a bay would reach from the
    street into this lower area. The building along the street would then lose
    its upper floors.
    """
    k = np.zeros(len(faces.u), dtype=np.int64)
    for f in np.unique(faces.face):
        mine = faces.face == f
        k[mine] = _rows(faces, mine, facades[f], polygons[facades[f].part], bay_width)
    # A column whose centre lies in front of the facade has a negative depth. It
    # belongs to the first bay of its row.
    m = np.floor(np.maximum(faces.d, 0.0) / bay_width + 1e-9).astype(np.int64)
    for f in np.unique(faces.face):
        mine = np.flatnonzero(faces.face == f)
        ks, us = k[mine], faces.u[mine]
        lo, hi = ks.min(), ks.max()
        if hi > lo and _bay_span(us[ks == lo], voxel_size) < bay_width - 1e-9:
            ks[ks == lo] = lo + 1
        lo, hi = ks.min(), ks.max()
        if hi > lo and _bay_span(us[ks == hi], voxel_size) < bay_width - 1e-9:
            ks[ks == hi] = hi - 1
        k[mine] = ks
        for row in np.unique(ks):
            in_row = mine[ks == row]
            ms, ds = m[in_row], faces.d[in_row]
            lo, hi = ms.min(), ms.max()
            if hi > lo and _bay_span(ds[ms == hi], voxel_size) < bay_width - 1e-9:
                ms[ms == hi] = hi - 1
            m[in_row] = ms
    keys, bay = np.unique(np.stack([faces.face, k, m], axis=1), axis=0, return_inverse=True)
    return bay.ravel().astype(np.int64), keys[:, 0].astype(np.int64)


def _rectangle(origin, along, inward, u0, u1, d0, d1):
    """Return a rectangle given by positions along a facade and depths.

    `origin` is the point where both are 0. `along` and `inward` are unit
    vectors.
    """
    corners = [(u0, d0), (u1, d0), (u1, d1), (u0, d1)]
    return Polygon([origin + u * along + d * inward for u, d in corners])


def _inward(facade):
    """Return the unit normal of a straight facade, into the building."""
    return np.array([-facade.direction[1], facade.direction[0]])


def _bisector(facade, other):
    """Return the unit normal and offset of the bisector of two facades.

    Each point p of the bisector is equally far behind both straight facades,
    and n · p = offset. The two faces meet along this line, unless
    `assign_faces` has given the corner to one of them. The result is None if
    the facades are parallel and have the building on the same side.
    """
    towards = _inward(facade) - _inward(other)
    norm = float(np.hypot(*towards))
    if norm <= 1e-9:
        return None
    return towards / norm, (_inward(facade) @ facade.start - _inward(other) @ other.start) / norm


def _neighbours(facades, k, part_facades):
    """Return the facades of `part_facades` that meet facade `k` at an end."""
    f = facades[k]
    return [j for j in part_facades if j != k
            and (np.allclose(facades[j].end, f.start, atol=1e-9) or np.allclose(facades[j].start, f.end, atol=1e-9))]


def _lines_between_faces(facades, mine, theirs, part_facades, half_depth):
    """Return the lines along which the faces of two facades can meet.

    Parameters
    ----------
    facades : list of Facade
        Facades of the footprint.
    mine, theirs : int
        Indices of the two facades.
    part_facades : list of int
        Indices of all facades of their part.
    half_depth : callable
        Returns the half depth of the facade with a given index.

    Returns
    -------
    list of tuple
        Unit normal and offset of each line, as in `_bisector`. The best line
        comes first.

    Notes
    -----
    Only straight facades give lines. The order is:

    1. The bisector of the two facades.
    2. The edges of the corner areas of `assign_faces`: for each facade the line
       at its half depth and the lines across it at its two ends.
    3. The bisectors of each facade with the facades that meet it.

    Other facades give no line. Such a line could separate the columns by chance
    and would cut a wedge out of the bay.
    """
    pair = [k for k in (mine, theirs) if facades[k].straight]
    lines = [_bisector(facades[mine], facades[theirs])] if len(pair) == 2 else []
    for k in pair:
        f = facades[k]
        lines += [(_inward(f), _inward(f) @ f.start + half_depth(k)),
                  (f.direction, f.direction @ f.start), (f.direction, f.direction @ f.end)]
    lines += [_bisector(facades[k], facades[j]) for k in pair for j in _neighbours(facades, k, part_facades)
              if j not in (mine, theirs) and facades[j].straight]
    return [line for line in lines if line is not None]


def _separates(mine, theirs, normal, offset):
    """Return whether a line lies between two groups of points.

    The points `mine` must be on the side n · p <= offset, and `theirs` on the
    other.
    """
    return (mine @ normal - offset).max() <= 1e-9 and (theirs @ normal - offset).min() >= -1e-9


def _separating_line(mine, theirs, candidate_lines, snap_normals=()):
    """Return a line between two groups of points, or None.

    Parameters
    ----------
    mine, theirs : ndarray, shape (number of points, 2)
        Centres of the columns of two bays.
    candidate_lines : list of tuple
        Unit normal and offset of the lines to try, in this order.
    snap_normals : sequence of ndarray
        Directions that the normal can have if no candidate separates the
        groups.

    Returns
    -------
    tuple or None
        Unit normal n and offset, with n · p <= offset for all points p of
        `mine`. None if no allowed line separates the two groups.

    Notes
    -----
    If no candidate separates the groups, the widest straight strip between them
    is used. The normal is the one of `snap_normals` that is closest to the
    direction across this strip. The line lies in the middle between the two
    groups in the direction of its normal. A line in any other direction would
    cut a wedge out of the bay.
    """
    for normal, offset in candidate_lines:
        for sign in (1.0, -1.0):
            if _separates(mine, theirs, sign * normal, sign * offset):
                return sign * normal, sign * offset
    hull_mine = shapely.MultiPoint(mine).convex_hull
    hull_theirs = shapely.MultiPoint(theirs).convex_hull
    if not len(snap_normals) or hull_mine.distance(hull_theirs) <= 1e-9:
        return None
    a, z = shapely.get_coordinates(shapely.shortest_line(hull_mine, hull_theirs))
    widest = (z - a) / np.hypot(*(z - a))
    snapped = max(snap_normals, key=lambda normal: abs(normal @ widest))
    normal = snapped if snapped @ widest > 0.0 else -snapped
    low, high = (mine @ normal).max(), (theirs @ normal).min()
    return (normal, float(0.5 * (low + high))) if high > low + 1e-9 else None


def _convex_cut(polygon, lines):
    """Return the part of a convex polygon behind all given lines, or None.

    Each line has a unit normal n and an offset, and the points with n · p <=
    offset are kept. The result is None if nothing is left.
    """
    points = np.asarray(polygon.exterior.coords)[:-1]
    for normal, offset in lines:
        side = points @ normal - offset
        kept = []
        for k in range(len(points)):
            p, q, side_p, side_q = points[k - 1], points[k], side[k - 1], side[k]
            if (side_p < 0.0 < side_q) or (side_q < 0.0 < side_p):
                kept.append(p + (q - p) * side_p / (side_p - side_q))
            if side_q <= 0.0:
                kept.append(q)
        # Points closer than a nanometre are merged. Otherwise two lines that
        # cross at a corner of the polygon would leave a spike.
        kept = [p for k, p in enumerate(kept) if np.hypot(*(p - kept[k - 1])) > 1e-9] if len(kept) > 1 else kept
        if len(kept) < 3:
            return None
        points = np.array(kept)
    return Polygon(points)


def bay_polygons(xy, faces: Faces, bay, bay_face, facades, polygons, bay_width, voxel_size):
    """Draw the outline of each bay.

    The columns give an outline with steps at any facade that is not parallel to
    the grid. A bay on a straight facade is therefore drawn as a rectangle along
    the facade, with its sides on exact lines.

    Parameters
    ----------
    xy : ndarray, shape (N, 2)
        Centres of the columns. No square of the grid can occur twice.
    faces : Faces
        Facade, position and depth of each column.
    bay, bay_face : ndarray of int, shapes (N,) and (B,)
        Result of `cut_bays`.
    facades : list of Facade
        Facades of the footprint.
    polygons : list of Polygon
        Parts of the footprint.
    bay_width : float
        Width and depth of a bay.
    voxel_size : float
        Side of a voxel.

    Returns
    -------
    list of Polygon, MultiPolygon or None
        Outline of each bay in local coordinates. It can reach out of the
        footprint, and `plate_polygons` cuts it there. None or empty for a bay
        that others cover completely.

    Notes
    -----
    The place of each side of the rectangle depends on what lies beyond it:

    - Another bay of the same face: the cut between the two.
    - The face of a parallel facade opposite: the middle between the two
      facades.
    - Nothing: one voxel beyond the edge of the columns, which is outside the
      footprint. The front of a bay at the facade also lies outside.
      `plate_polygons` cuts both at the footprint.
    - Anything else: the edge of the columns.

    Columns of other bays can lie inside the rectangle, for example at a corner
    of the building that is not square. The rectangle is then extended to the
    next cuts, by at most `bay_width`, so that it reaches the line where the two
    faces meet. It is cut along this line (see `_separating_line`). If there is
    no such line, or if the cut leaves a piece narrower than a voxel or a sharp
    angle (`MIN_CUT_ANGLE_DEG`), the rectangle is cut without being extended. If
    that fails too, the outline comes from the columns (see
    `_outlines_from_columns`), as for all bays on curved facades.
    """
    xy = np.asarray(xy, dtype=np.float64)
    vs, w = float(voxel_size), float(bay_width)
    part = part_of_points(shapely.points(xy), polygons)
    # Positions of the columns as `assign_faces` used them. Only columns with
    # their centre inside the footprint help to place the lines between faces.
    # The others were assigned by the nearest point of the outline and not by
    # their own position.
    seen_at = xy + _TIE_SHIFT
    in_footprint = shapely.contains_xy(shapely.union_all(polygons), seen_at[:, 0], seen_at[:, 1])
    facades_of_part = {}
    for k, f in enumerate(facades):
        facades_of_part.setdefault(f.part, []).append(k)
    half_depths = {}

    def half_depth(f_index):
        if f_index not in half_depths:
            half_depths[f_index] = _half_depth(facades[f_index], polygons[facades[f_index].part], vs)
        return half_depths[f_index]

    shapes = [None] * len(bay_face)
    columns_of_bay = np.split(np.argsort(bay, kind="stable"),
                              np.cumsum(np.bincount(bay, minlength=len(bay_face)))[:-1])
    # Table of the column in each square of the grid, or -1. With it each bay
    # reads only the columns near it. Reading all columns for each bay took 78 s
    # and not 4 s for a footprint of 400 x 400 m with voxels of 0.5 m.
    grid_cell = np.rint(xy / vs - 0.5).astype(np.int64)
    first_cell = grid_cell.min(axis=0)
    grid_cell -= first_cell
    column_at_cell = np.full(grid_cell.max(axis=0) + 1, -1, dtype=np.int64)
    column_at_cell[grid_cell[:, 0], grid_cell[:, 1]] = np.arange(len(xy))

    def columns_near(corners_xy):
        """Return the columns in and just around the bounding box of points."""
        lo = np.maximum(np.floor(corners_xy.min(axis=0) / vs).astype(np.int64) - first_cell - 1, 0)
        hi = np.floor(corners_xy.max(axis=0) / vs).astype(np.int64) - first_cell + 2
        window = column_at_cell[lo[0]:max(hi[0], 0), lo[1]:max(hi[1], 0)].ravel()
        return window[window >= 0]

    def snap_normals_of(f_index, other):
        """Return the normals that a line between two faces can have.

        They are the directions and normals of the two facades and the normal of
        their bisector. Curved facades give none.
        """
        straight = [facades[k] for k in (f_index, other) if facades[k].straight]
        normals = [direction for f in straight for direction in (f.direction, _inward(f))]
        bisector = _bisector(facades[f_index], facades[other]) if len(straight) == 2 else None
        return normals + ([bisector[0]] if bisector is not None else [])

    def well_shaped(shape, lines, part_index):
        """Return whether a cut leaves no sliver and no sharp wedge.

        The result is False if a piece of `shape` inside the footprint is
        narrower than a voxel everywhere. It is also False if a corner on one of
        the `lines` is sharper than `MIN_CUT_ANGLE_DEG`, unless it is a corner
        of the footprint.
        """
        polygon = polygons[part_index]
        corners = shapely.MultiPoint(np.vstack([np.asarray(ring.coords) for ring in [polygon.exterior, *polygon.interiors]]))
        for piece in shapely.get_parts(shape.intersection(polygon)):
            if not isinstance(piece, Polygon) or piece.area <= 1e-6:
                continue
            if piece.buffer(-0.5 * vs, join_style="mitre").is_empty:
                return False
            for ring in [piece.exterior, *piece.interiors]:
                points = np.asarray(ring.coords)[:-1]
                for k, point in enumerate(points):
                    u, v = points[k - 1] - point, points[(k + 1) % len(points)] - point
                    cosine = u @ v / max(np.hypot(*u) * np.hypot(*v), 1e-18)
                    on_a_cut = any(abs(point @ normal - offset) < 1e-6 for normal, offset in lines)
                    if (on_a_cut and cosine > np.cos(np.radians(MIN_CUT_ANGLE_DEG))
                            and corners.distance(shapely.Point(point)) > 1e-3):
                        return False
        return True

    def cut_between_bays(pieces, b, f_index):
        """Return a bay's rectangles, cut off where the next bays begin.

        `pieces` are convex polygons that are joined after the cut. The result
        is None if no line separates the columns of bay `b` from those of
        another bay, or if the cut is not `well_shaped`.
        """
        shape = shapely.union_all(pieces)
        x0, y0, x1, y1 = shape.bounds
        near = columns_near(np.array([[x0, y0], [x1, y1]]))
        near = near[bay[near] != b]
        inside = near[shapely.contains_xy(shape, xy[near, 0], xy[near, 1]) & in_footprint[near]]
        mine = columns_of_bay[b]
        mine = seen_at[mine[in_footprint[mine]]] if in_footprint[mine].any() else seen_at[mine]
        lines = []
        for other in np.unique(bay[inside]):
            theirs = seen_at[inside[bay[inside] == other]]
            candidates = _lines_between_faces(facades, f_index, bay_face[other], facades_of_part[facades[f_index].part],
                                              half_depth)
            lines.append(_separating_line(mine, theirs, candidates, snap_normals_of(f_index, bay_face[other])))
            if lines[-1] is None:
                return None
        cut = [piece for piece in (_convex_cut(piece, lines) for piece in pieces) if piece is not None]
        shape = shapely.union_all(cut) if cut else None
        return shape if shape is not None and well_shaped(shape, lines, facades[f_index].part) else None

    for f_index in np.unique(bay_face):
        facade = facades[f_index]
        if not facade.straight:
            continue
        origin = np.array(polygons[facade.part].centroid.coords[0])
        along = facade.direction
        inward = np.array([-along[1], along[0]])
        # A column's square reaches this far from its centre along u and along
        # d. Columns that touch are at most `gap` apart in each of the two.
        reach = 0.5 * vs * (abs(along[0]) + abs(along[1]))
        gap = 2.0 * reach + 1e-9
        # The point of the facade's line with u = 0 and d = 0.
        on_facade = origin + ((facade.start - origin) @ inward) * inward
        u_all = (xy - on_facade) @ along
        d_all = (xy - on_facade) @ inward
        u_start, u_end = (facade.start - on_facade) @ along, (facade.end - on_facade) @ along
        cuts = row_cut_lines(facade, polygons[facade.part], w)

        def side(edge, outward, beyond):
            """Return the edge of the columns on one side of the bay.

            If nothing lies beyond, it is moved out by one voxel.
            """
            return edge + outward * (reach if beyond.any() else reach + vs)

        for b in np.flatnonzero(bay_face == f_index):
            mine = columns_of_bay[b]
            u, d = u_all[mine], d_all[mine]
            u_lo, u_hi, d_lo, d_hi = u.min(), u.max(), d.min(), d.max()
            k_lo, k_hi = np.searchsorted(cuts, [u_lo + 1e-9, u_hi + 1e-9], side="right")
            # All columns that the tests below need lie between these limits.
            # They cover the rows on both sides. If such a row is the first or
            # last one, two bay widths are enough, because it is less than one
            # and a half wide.
            row_before = cuts[k_lo - 2] if k_lo >= 2 else u_lo - 2 * w
            row_after = cuts[k_hi + 1] if k_hi + 1 < len(cuts) else u_hi + 2 * w
            u_min, u_max = min(row_before, u_lo - gap) - vs, max(row_after, u_hi + gap) + vs
            d_min, d_max = d_lo - gap - vs, d_hi + gap + vs
            near = columns_near(np.array([on_facade + uu * along + dd * inward
                                          for uu in (u_min, u_max) for dd in (d_min, d_max)]))
            near = near[bay[near] != b]
            others = near[part[near] == facade.part]
            u_o, d_o = u_all[others], d_all[others]
            # True if columns of another bay lie inside the rectangle.
            slanted_end = ((u_o > u_lo + 1e-9) & (u_o < u_hi - 1e-9)
                           & (d_o > d_lo + 1e-9) & (d_o < d_hi - 1e-9)).any()
            in_u = (u_o >= u_lo - 1e-9) & (u_o <= u_hi + 1e-9)
            in_d = (d_o >= d_lo - 1e-9) & (d_o <= d_hi + 1e-9)
            others_on_face = faces.face[others] == f_index
            face_near = near[faces.face[near] == f_index]
            # Row of each nearby column of the same face, and whether the column
            # lies at the same depth as this bay.
            k_face, d_face = np.searchsorted(cuts, u_all[face_near] + 1e-9, side="right"), d_all[face_near]
            at_depth = (d_face >= d_lo - 1e-9) & (d_face <= d_hi + 1e-9)
            u0_on_cut, u1_on_cut = ((k_face == k_lo - 1) & at_depth).any(), ((k_face == k_hi + 1) & at_depth).any()
            before, after = in_d & (u_o < u_lo) & (u_o >= u_lo - gap), in_d & (u_o > u_hi) & (u_o <= u_hi + gap)
            u0 = cuts[k_lo - 1] if u0_on_cut else side(u_lo, -1.0, before)
            u1 = cuts[k_hi] if u1_on_cut else side(u_hi, 1.0, after)
            in_front = in_u & (d_o < d_lo) & (d_o >= d_lo - gap)
            behind = in_u & (d_o > d_hi) & (d_o <= d_hi + gap)
            module_in_front = (in_front & others_on_face).any()
            module_behind = (behind & others_on_face).any()
            m_lo = np.floor(max(d_lo, 0.0) / w + 1e-9)
            d0 = m_lo * w if module_in_front else side(d_lo, -1.0, in_front)
            d1 = (m_lo + 1) * w if module_behind else side(d_hi, 1.0, behind)
            across = np.unique(faces.face[others[behind]])
            # True if only the face of a parallel facade opposite lies behind.
            on_ridge = (not module_behind and len(across) == 1 and facades[across[0]].straight
                        and facades[across[0]].direction @ along < -1.0 + 1e-9)
            if on_ridge:
                d1 = 0.5 * ((facades[across[0]].start - on_facade) @ inward)

            def module(u0, u1, d0, d1):
                """Return the bay's rectangle and one that reaches the facade.

                The second reaches one voxel in front of the facade, over the
                length where the bay and the facade overlap. It is left out if
                another bay of the row lies in front.
                """
                pieces = [_rectangle(on_facade, along, inward, u0, u1, d0, d1)]
                a, z = max(u0, u_start), min(u1, u_end)
                if z > a and d0 > -vs and not module_in_front:
                    pieces.append(_rectangle(on_facade, along, inward, a, z, -vs, d1))
                return pieces

            rectangles = module(u0, u1, d0, d1)
            shapes[b] = shapely.union_all(rectangles)
            if slanted_end:
                # Move each side with other columns beyond it out to the next
                # cut, by at most the bay width, unless it lies on a cut
                # already. The line between the two faces then ends the bay, and
                # not the edge of its columns.
                m_hi = np.floor(max(d_hi, 0.0) / w + 1e-9)
                if not u0_on_cut and before.any():
                    u0 = max(u0 - w, cuts[k_lo - 1] if k_lo > 0 else -np.inf)
                if not u1_on_cut and after.any():
                    u1 = min(u1 + w, cuts[k_hi] if k_hi < len(cuts) else np.inf)
                if not module_in_front and m_lo > 0 and in_front.any():
                    d0 = max(d0 - w, m_lo * w)
                if not module_behind and not on_ridge and behind.any():
                    d1 = min(d1 + w, (m_hi + 1) * w)
                grown = cut_between_bays(module(u0, u1, d0, d1), b, f_index)
                shapes[b] = grown if grown is not None else cut_between_bays(rectangles, b, f_index)
    return _outlines_from_columns(_without_overlaps(shapes), xy, bay, vs, JOINT_TOLERANCE_SHARE * w)


def _outlines_from_columns(shapes, xy, bay, voxel_size, tolerance):
    """Return `shapes` with an outline from the columns for each missing one.

    Parameters
    ----------
    shapes : list
        Outline of each bay, or None.
    xy : ndarray, shape (N, 2)
        Centres of the columns.
    bay : ndarray of int, shape (N,)
        Bay of each column.
    voxel_size : float
        Side of a voxel.
    tolerance : float
        A vertex is removed if the triangle that it forms with its two
        neighbours has an area below about the square of this length, in metres.

    Returns
    -------
    list
        Outline of each bay. None if the others leave nothing of a bay.

    Notes
    -----
    The squares of the columns give an outline with steps of one voxel. Such
    steps would show wherever the next bay is not built. The edges between two
    of these bays are therefore simplified to a few straight lines. All other
    edges are first moved out by one and a half voxels. The parts that then lie
    in another bay are removed, so the edge there is that of the other bay.
    Edges to the outside are cut later at the footprint.
    """
    missing = np.array([b for b, shape in enumerate(shapes) if shape is None], dtype=np.int64)
    if not len(missing):
        return shapes
    vs = float(voxel_size)
    half = 0.5 * vs
    squares = shapely.box(xy[:, 0] - half, xy[:, 1] - half, xy[:, 0] + half, xy[:, 1] + half)
    of_columns = np.array([shapely.coverage_union_all(squares[bay == b]) for b in missing], dtype=object)
    # Simplify only the edges between two of these bays. The other edges are
    # replaced below.
    straightened = shapely.coverage_simplify(of_columns, tolerance, simplify_boundary=False)
    with_shape = np.array([shape for shape in shapes if shape is not None], dtype=object)
    shaped_near = shapely.STRtree(with_shape) if len(with_shape) else None
    straightened_near = shapely.STRtree(straightened)
    shapes = list(shapes)
    for k, b in enumerate(missing):
        grown = straightened[k].buffer(1.5 * vs, join_style="mitre")
        others = [straightened[j] for j in straightened_near.query(grown, predicate="intersects") if j != k]
        if shaped_near is not None:
            others += list(with_shape[shaped_near.query(grown, predicate="intersects")])
        if others:
            grown = grown.difference(shapely.union_all(others))
        # The larger outline can reach around a corner of another bay, which
        # leaves a separate piece there. Keep only the pieces that hold columns
        # of the bay.
        core = straightened[k].buffer(-0.25 * vs)
        parts = [part for part in shapely.get_parts(grown) if isinstance(part, Polygon) and part.intersects(core)]
        shapes[b] = shapely.union_all(parts) if parts else None
    return shapes


def _without_overlaps(shapes):
    """Return `shapes` without the areas where two of them overlap.

    The rectangles of two bays can overlap at a corner that is not square. The
    bay with the lower index keeps the area. Plates of different bays then
    neither overlap nor leave a gap there.
    """
    indices = np.array([b for b, shape in enumerate(shapes) if shape is not None], dtype=np.int64)
    if not len(indices):
        return shapes
    geoms = np.array([shapes[b] for b in indices], dtype=object)
    this, other = shapely.STRtree(geoms).query(geoms, predicate="intersects")
    lower = other < this
    this, other = this[lower], other[lower]
    # Leave out pairs that only touch.
    interiors_meet = shapely.relate_pattern(geoms[this], geoms[other], "2********")
    this, other = this[interiors_meet], other[interiors_meet]
    overlap = shapely.area(shapely.intersection(geoms[this], geoms[other])) > 1e-9
    shapes = list(shapes)
    # In increasing order, so that all shapes with a lower index are final.
    for n in np.unique(this[overlap]):
        b = indices[n]
        shapes[b] = shapes[b].difference(shapely.union_all([shapes[indices[m]] for m in other[overlap & (this == n)]]))
    return shapes


def floor_levels(z0, z_top, ground_floor_height, floor_height):
    """Return the bottom and top of each floor.

    Parameters
    ----------
    z0 : float
        Bottom of the ground floor.
    z_top : float
        Height that no floor can exceed.
    ground_floor_height, floor_height : float
        Height of the ground floor and of each floor above it.

    Returns
    -------
    list of tuple
        Bottom and top of each floor, from the lowest. Empty if the ground floor
        does not fit.

    Examples
    --------
    >>> floor_levels(0.0, 12.0, ground_floor_height=5.0, floor_height=3.0)
    [(0.0, 5.0), (5.0, 8.0), (8.0, 11.0)]
    """
    levels = []
    zb, zt = float(z0), float(z0) + ground_floor_height
    while zt <= z_top + 1e-6:
        levels.append((zb, zt))
        zb, zt = zt, zt + floor_height
    return levels


def layers_centred_within(z_grid0, voxel_size, nz, lowest_z, highest_z):
    """Return which voxel layers are centred within the maximum volume's height.

    Parameters
    ----------
    z_grid0 : float
        Bottom of the voxel grid.
    voxel_size : float
        Side of a voxel.
    nz : int
        Number of layers.
    lowest_z, highest_z : float
        Lowest and highest point of the maximum volume.

    Returns
    -------
    ndarray of bool, shape (nz,)
        True for each layer with its centre between the two heights.

    Notes
    -----
    A layer with its centre below the base or above the roof lies mostly outside
    the maximum volume. A voxel of this layer is filled only if the vertical
    line through its centre meets the base or the roof. A column with its centre
    just outside a facade therefore has no filled voxel there. If the layer
    counted, this gap would add to the share of the bay outside the envelope.
    Without `column_share`, the bay would even fail the first condition of
    `build_floors`.
    """
    centres = z_grid0 + (np.arange(nz) + 0.5) * voxel_size
    return (centres >= lowest_z - 1e-9) & (centres <= highest_z + 1e-9)


def layer_overlaps(z_grid0, voxel_size, nz, zb, zt):
    """Return how much of each voxel layer lies between two heights.

    Parameters
    ----------
    z_grid0 : float
        Bottom of the voxel grid.
    voxel_size : float
        Side of a voxel.
    nz : int
        Number of layers.
    zb, zt : float
        Lower and upper height.

    Returns
    -------
    ndarray, shape (nz,)
        Height of the overlap in metres, from 0 to `voxel_size`.
    """
    bottoms = z_grid0 + np.arange(nz) * voxel_size
    return np.clip(np.minimum(zt, bottoms + voxel_size) - np.maximum(zb, bottoms), 0.0, voxel_size)


@dataclass(frozen=True)
class Floor:
    """One floor: which bays are built on it, and its plates.

    Attributes
    ----------
    zb, zt : float
        Heights of its bottom and top.
    kept_bays : ndarray of bool, shape (B,)
        Bays that are built.
    outside_share : ndarray, shape (B,)
        Share of the volume of each bay on this floor that lies outside the
        envelope, from 0 to 1. It is also given for bays that are not built.
    plate : ndarray of int, shape (N,)
        Number of the plate of each column, or -1 if the column is not built.
    on_ground : ndarray of bool, shape (B,), or None
        Bays that reach the terrain on this floor. Without a terrain it is False
        for all bays, also on the lowest floor. None means the same.
    """
    zb: float
    zt: float
    kept_bays: np.ndarray
    outside_share: np.ndarray
    plate: np.ndarray
    on_ground: np.ndarray | None = None


def _disc(side):
    """Return a disc with a diameter of `side` columns, as a mask.

    Up to a `side` of 3, the mask is a full square.
    """
    offset = np.arange(side) - 0.5 * (side - 1)
    return offset[:, None] ** 2 + offset[None, :] ** 2 <= (0.5 * side) ** 2


def _drop_narrow_bays(keep, bay, cells_ij, grid_shape, side, column_share, bay_columns):
    """Return `keep` without the bays in parts of the floor that are too narrow.

    A part is wide enough where a disc of `side` columns fits into it (a
    morphological opening). A bay stays if such discs cover at least half of its
    columns. Each column counts by its `column_share`.

    A disc depends less on the angle to the grid than a square. At an angle t, a
    strip must be side * (cos t + sin t) columns wide to hold the square, but
    only `side` wide to hold the disc. Up to a `side` of 3, however, `_disc` is
    a square. This is so with bays of 3 m and voxels of 1 m. A strip one bay
    wide can then lose bays if it is not parallel to the grid, most of all near
    45 degrees.
    """
    from scipy.ndimage import binary_opening
    built = keep[bay]
    grid = np.zeros(grid_shape, dtype=bool)
    grid[cells_ij[built, 0], cells_ij[built, 1]] = True
    opened = binary_opening(grid, structure=_disc(side))
    surviving = opened[cells_ij[:, 0], cells_ij[:, 1]] & built
    share = np.bincount(bay, weights=surviving * column_share, minlength=len(keep))
    return keep & (share >= 0.5 * bay_columns)


def _label_plates(built, cells_ij, grid_shape):
    """Return the number of the plate of each column, or -1 if it is not built.

    A plate is a group of built columns that are connected by their edges.
    Columns that touch only at a corner are not connected.
    """
    from scipy.ndimage import label
    grid = np.zeros(grid_shape, dtype=bool)
    grid[cells_ij[built, 0], cells_ij[built, 1]] = True
    labels, _ = label(grid)
    plate = labels[cells_ij[:, 0], cells_ij[:, 1]].astype(np.int64) - 1
    plate[~built] = -1
    return plate


def column_shares_inside(cells_ij, voxel_size, footprint):
    """Return the share of each column's square that lies inside the footprint.

    It is below 1 where a facade passes through the square. The voxels of the
    maximum volume also fill most of these columns.

    Parameters
    ----------
    cells_ij : ndarray of int, shape (N, 2)
        Indices of the columns in the grid.
    voxel_size : float
        Side of a voxel.
    footprint : Polygon or MultiPolygon
        The footprint in local coordinates.

    Returns
    -------
    ndarray, shape (N,)
        Shares from 0 to 1.
    """
    i, j = cells_ij[:, 0], cells_ij[:, 1]
    vs = float(voxel_size)
    squares = shapely.box(i * vs, j * vs, (i + 1) * vs, (j + 1) * vs)
    shapely.prepare(footprint)
    share = np.ones(len(squares))
    on_outline = ~shapely.contains_properly(footprint, squares)
    share[on_outline] = shapely.area(shapely.intersection(squares[on_outline], footprint)) / (vs * vs)
    return np.clip(share, 0.0, 1.0)


def bay_column_counts(bay, n_bays, column_share=None):
    """Return the number of columns of each bay, each counted by its share.

    Parameters
    ----------
    bay : ndarray of int, shape (N,)
        Bay of each column.
    n_bays : int
        Number of bays.
    column_share : ndarray, shape (N,), optional
        Share by which each column counts. By default each counts as 1.

    Returns
    -------
    ndarray, shape (B,)
        Sum of the shares in each bay.
    """
    return np.bincount(bay, weights=column_share, minlength=n_bays).astype(np.float64)


def build_floors(cells_ij, bay, occupancy, kept, z_grid0, voxel_size, levels,
                 tolerance, stacking, min_dimension, counted_layers=None, column_share=None, ground=None):
    """Decide which bays are built on each floor.

    The floors are decided from the lowest to the highest. Each bay is built
    completely or not at all.

    Parameters
    ----------
    cells_ij : ndarray of int, shape (N, 2)
        Indices of the columns in the grid.
    bay : ndarray of int, shape (N,)
        Bay of each column.
    occupancy : ndarray of bool, shape (nx, ny, nz)
        Voxels of the maximum volume.
    kept : ndarray of bool, shape (nx, ny, nz)
        Voxels of the envelope.
    z_grid0 : float
        Bottom of the voxel grid.
    voxel_size : float
        Side of a voxel.
    levels : list of tuple
        Bottom and top of each floor, from `floor_levels`.
    tolerance : float
        Largest share of a bay's volume that can lie outside the envelope.
    stacking : str
        "supported" if a bay needs a built bay or the ground below it, or
        "free".
    min_dimension : float
        Smallest width of a part of a floor.
    counted_layers : ndarray of bool, shape (nz,), optional
        Layers to count, from `layers_centred_within`. By default all.
    column_share : ndarray, shape (N,), optional
        Share of each column inside the footprint, from `column_shares_inside`.
        By default 1.
    ground : ndarray of bool, shape (nx, ny, nz), optional
        Voxels below the terrain.

    Returns
    -------
    list of Floor
        One for each of `levels`. A floor can have no built bays.

    Notes
    -----
    A bay is built on a floor if all these conditions hold:

    1. Its columns are filled by the maximum volume over the whole height of the
       floor. Columns less than half inside the footprint do not need to be
       filled. Voxels can lie up to one voxel outside a facade, and one such
       column would otherwise fail the whole bay.
    2. Its share outside the envelope is at most `tolerance`. The sums go over
       its columns:

           share = sum of (column_share * height outside) / sum of (column_share
           * height)

    3. It has support, if `stacking` is "supported". The lowest floor is not
       tested for this.
    4. It is not in a part narrower than `min_dimension`.

    Layers outside `counted_layers` are left out of all heights. With a terrain,
    a floor can lie partly below the ground. Voxels of the ground then count as
    filled and as part of the envelope. A bay completely below the ground is not
    built. A bay with a column that reaches the ground stands on it and needs no
    other support.
    """
    n_bays = int(bay.max()) + 1 if bay.size else 0
    column_share = np.ones(len(bay)) if column_share is None else np.asarray(column_share, dtype=np.float64)
    occ_cols = occupancy[cells_ij[:, 0], cells_ij[:, 1], :].astype(np.float64)
    kept_cols = (kept & occupancy)[cells_ij[:, 0], cells_ij[:, 1], :].astype(np.float64)
    ground_cols = None if ground is None else ground[cells_ij[:, 0], cells_ij[:, 1], :].astype(np.float64)
    if ground_cols is not None:
        occ_cols = np.maximum(occ_cols, ground_cols)
        kept_cols = np.maximum(kept_cols, ground_cols)
    bay_columns = np.maximum(bay_column_counts(bay, n_bays, column_share), 1e-9)
    mostly_inside = column_share >= 0.5
    grid_shape = occupancy.shape[:2]
    side = max(1, int(round(min_dimension / voxel_size)))
    n_layers = occupancy.shape[2]
    not_counted = np.zeros(n_layers, dtype=bool) if counted_layers is None else ~np.asarray(counted_layers, dtype=bool)
    floors, below = [], None
    for zb, zt in levels:
        overlap = layer_overlaps(z_grid0, voxel_size, n_layers, zb, zt)
        # Height of the floor without the layers that do not count.
        height = zt - zb - overlap[not_counted].sum()
        overlap[not_counted] = 0.0
        column_full = occ_cols @ overlap >= height - 1e-6
        in_max = np.bincount(bay, weights=(~column_full & mostly_inside).astype(np.float64), minlength=n_bays) == 0
        outside = (np.bincount(bay, weights=(height - kept_cols @ overlap) * column_share, minlength=n_bays)
                   / (bay_columns * height))
        keep = in_max & (outside <= tolerance + 1e-9)
        on_ground = np.zeros(n_bays, dtype=bool)
        if ground_cols is not None:
            in_floor = ground_cols @ overlap
            buried = in_floor >= height - 1e-6
            keep &= np.bincount(bay, weights=(~buried).astype(np.float64), minlength=n_bays) > 0
            # The layer below the one that holds the bottom of the floor.
            layer_under = int(np.floor((zb - z_grid0) / voxel_size + 1e-6)) - 1
            under = ground_cols[:, layer_under] > 0 if 0 <= layer_under < n_layers else np.zeros(len(bay), dtype=bool)
            on_ground = np.bincount(bay, weights=((in_floor > 1e-6) | under).astype(np.float64), minlength=n_bays) > 0
        if stacking == "supported" and below is not None:
            keep &= below | on_ground
        keep = _drop_narrow_bays(keep, bay, cells_ij, grid_shape, side, column_share, bay_columns)
        floors.append(Floor(zb=zb, zt=zt, kept_bays=keep, outside_share=outside,
                            plate=_label_plates(keep[bay], cells_ij, grid_shape), on_ground=on_ground))
        below = keep
    return floors


def _removal_order(depth, keep_side):
    """Return the rank for removal among stacks of the same height.

    Rank 0 is removed first. With `keep_side` "frontage" it is the stack deepest
    behind its facade, and with "interior" the one closest to it. If the depths
    are equal too, it is the one with the lower index.
    """
    key = -np.asarray(depth, dtype=np.float64) if keep_side == "frontage" else np.asarray(depth, dtype=np.float64)
    order = np.lexsort((np.arange(len(key)), key))
    rank = np.empty(len(key), dtype=np.int64)
    rank[order] = np.arange(len(key))
    return rank


def footprint_for_allocation(kept, bay_area, bay_depth, floor_area_target, coverage_cap, allocation, keep_side):
    """Return the footprint area that the setting `allocation` asks for.

    The same floor area can stand on a small footprint with many floors or on a
    large one with few. `allocation` chooses between the two extremes.

    Parameters
    ----------
    kept : ndarray of bool, shape (F, B)
        Bays that are built on each floor before anything is removed.
    bay_area : array_like, shape (B,)
        Area of each bay in m².
    bay_depth : array_like, shape (B,)
        Depth of each bay behind its facade.
    floor_area_target : float or None
        Floor area to reach, in m². If it is None, the largest footprint is
        returned.
    coverage_cap : float or None
        Largest footprint that is allowed, in m². None for no limit.
    allocation : float
        From 0 for the smallest footprint to 1 for the largest.
    keep_side : str
        "frontage" or "interior" (see `trim_bays`).

    Returns
    -------
    float
        Footprint in m².

    Notes
    -----
    The smallest footprint is that of the tallest stacks that together reach
    `floor_area_target`. The largest is `coverage_cap`, but at most the
    footprint of `kept`. Between them:

        footprint = smallest + allocation * (largest - smallest)

    The result is never above `coverage_cap`.
    """
    heights = np.asarray(kept).sum(axis=0)
    area = np.asarray(bay_area, dtype=np.float64)
    built = heights > 0
    full = float(area[built].sum())
    spread = full if coverage_cap is None else min(float(coverage_cap), full)
    if floor_area_target is None:
        return spread
    # Among stacks of the same height, the one that would be removed last is
    # taken first.
    keep_rank = -_removal_order(bay_depth, keep_side)
    vertical, held = 0.0, 0.0
    for b in np.lexsort((keep_rank, -heights)):
        if not built[b] or held >= floor_area_target - 1e-9:
            continue
        held += heights[b] * area[b]
        vertical += area[b]
    vertical = min(vertical, full)
    target = vertical + float(allocation) * (spread - vertical)
    return target if coverage_cap is None else min(target, float(coverage_cap))


def trim_bays(kept, bay_area, bay_depth, floor_area_target, footprint_target, keep_side):
    """Remove bays until the footprint and floor area are within their targets.

    Parameters
    ----------
    kept : array_like of bool, shape (F, B)
        Bays that are built on each floor.
    bay_area : array_like, shape (B,)
        Area of each bay in m².
    bay_depth : array_like, shape (B,)
        Depth of each bay behind its facade.
    floor_area_target : float or None
        Largest floor area in m². None for no limit.
    footprint_target : float or None
        Largest footprint in m². None for no limit.
    keep_side : str
        Decides between stacks of the same height. "frontage" keeps those close
        to their facade, and "interior" those far behind it.

    Returns
    -------
    ndarray of bool, shape (F, B)
        Bays that are left. `kept` itself is not changed.

    Notes
    -----
    First whole stacks are removed, the lowest ones first, until the footprint
    is small enough. For the same footprint, a low stack holds less floor area
    than a tall one, so this loses the least. Then the top bay of the tallest
    stack is removed, again and again, until the floor area is small enough.
    Every bay that is left still has the same bays below it.

    Examples
    --------
    Two stacks of bays of 9 m² each have 3 floors and 1 floor. At most 27 m² of
    floor area are allowed:

    >>> kept = [[True, True], [True, False], [True, False]]
    >>> left = trim_bays(kept, [9, 9], [0, 0], 27, None, "frontage")
    >>> left.astype(int).tolist()
    [[1, 1], [1, 0], [0, 0]]
    """
    return trim_with_order(kept, bay_area, bay_depth, floor_area_target, footprint_target, keep_side)[0]


def trim_with_order(kept, bay_area, bay_depth, floor_area_target, footprint_target, keep_side):
    """Remove bays as `trim_bays` does, and return their order too.

    Returns
    -------
    kept : ndarray of bool, shape (F, B)
        Bays that are left.
    order : list of tuple
        Floor and bay of each removed bay, in the order of removal. A whole
        stack is listed from its top down. In the reverse order the bays can be
        put back one by one.
    """
    kept = np.array(kept, dtype=bool, copy=True)
    area = np.asarray(bay_area, dtype=np.float64)
    rank = _removal_order(bay_depth, keep_side)
    heights = kept.sum(axis=0)
    order: list[tuple[int, int]] = []
    if footprint_target is not None:
        while heights.any() and area[heights > 0].sum() > footprint_target + 1e-9:
            built = np.flatnonzero(heights > 0)
            b = int(built[np.lexsort((rank[built], heights[built]))[0]])
            order.extend((int(f), b) for f in np.flatnonzero(kept[:, b])[::-1])
            kept[:, b] = False
            heights[b] = 0
    if floor_area_target is not None:
        while heights.any() and (heights * area).sum() > floor_area_target + 1e-9:
            built = np.flatnonzero(heights > 0)
            b = int(built[np.lexsort((rank[built], -heights[built]))[0]])
            top = int(np.flatnonzero(kept[:, b])[-1])
            kept[top, b] = False
            order.append((top, b))
            heights[b] -= 1
    return kept, order


def grow_bays(kept, available, bay_area, bay_depth, floor_area_target, footprint_cap, keep_side):
    """Add bays until the floor area reaches its target.

    Parameters
    ----------
    kept : array_like of bool, shape (F, B)
        Bays that are built on each floor.
    available : array_like of bool, shape (F, B)
        Bays that can be added.
    bay_area : array_like, shape (B,)
        Area of each bay in m².
    bay_depth : array_like, shape (B,)
        Depth of each bay behind its facade.
    floor_area_target : float or None
        Floor area to reach, in m². If it is None, all possible bays are added.
    footprint_cap : float or None
        Largest footprint in m². None for no limit.
    keep_side : str
        Decides between stacks with the same number of floors. The one that
        `trim_bays` would remove first grows first.

    Returns
    -------
    ndarray of bool, shape (F, B)
        `kept` with the added bays. `kept` itself is not changed.

    Notes
    -----
    The lowest stack grows first. It can grow only by the bay directly above its
    top. If no stack can grow, a new one starts at the bay with the most
    available floors, on the lowest of them. It can start only if the footprint
    stays within `footprint_cap`.

    The result can be above the target by at most half a bay. The function stops
    at the first bay that would exceed this, even if a smaller bay would still
    fit.
    """
    kept = np.array(kept, dtype=bool, copy=True)
    available = np.asarray(available, dtype=bool)
    area = np.asarray(bay_area, dtype=np.float64)
    n_floors = kept.shape[0]
    # There is no floor if the height limit is below the top of the ground
    # floor.
    if n_floors == 0:
        return kept
    keep_first = -_removal_order(bay_depth, keep_side)
    heights = kept.sum(axis=0)
    top = np.where(heights > 0, n_floors - 1 - np.argmax(kept[::-1], axis=0), -1)
    floor_area = float((heights * area).sum())
    footprint = float(area[heights > 0].sum())
    target = np.inf if floor_area_target is None else float(floor_area_target)
    cap = np.inf if footprint_cap is None else float(footprint_cap)
    column_heights = available.sum(axis=0)
    while floor_area < target - 1e-9:
        above = top + 1
        growing = np.flatnonzero((heights > 0) & (above < n_floors))
        growing = growing[available[above[growing], growing]]
        if growing.size:
            b = int(growing[np.lexsort((-keep_first[growing], heights[growing]))[0]])
            f = int(above[b])
        else:
            new = np.flatnonzero((heights == 0) & (column_heights > 0) & (footprint + area <= cap + 1e-9))
            if not new.size:
                break
            b = int(new[np.lexsort((-keep_first[new], -column_heights[new]))[0]])
            f = int(np.argmax(available[:, b]))
        if floor_area + area[b] > target + 0.5 * area[b]:
            break
        if heights[b] == 0:
            footprint += area[b]
        kept[f, b] = True
        top[b] = f
        heights[b] += 1
        floor_area += area[b]
    return kept


def floors_of_mask(floors, kept, cells_ij, bay, grid_shape):
    """Return floors with the bays of `kept` and number their plates again.

    Parts that are too narrow are not dropped, so that any set of bays can be
    drawn as it is.

    Parameters
    ----------
    floors : list of Floor
        Floors that give the heights, `outside_share` and `on_ground`.
    kept : array_like of bool, shape (F, B)
        Bays that are built on each floor.
    cells_ij : ndarray of int, shape (N, 2)
        Indices of the columns in the grid.
    bay : ndarray of int, shape (N,)
        Bay of each column.
    grid_shape : tuple of int
        Number of columns of the grid in x and y.

    Returns
    -------
    list of Floor
        Copies of `floors` with the new bays and plates.
    """
    return [replace(floor, kept_bays=keep, plate=_label_plates(keep[bay], cells_ij, grid_shape))
            for floor, keep in zip(floors, np.asarray(kept, dtype=bool))]


def floors_side_by_side(floors, groups):
    """Join the floors of several sites without joining their plates.

    A site is a piece of land whose outline the user has drawn. Here each site
    has its own limits for floor area, footprint and height.

    Parameters
    ----------
    floors : list of Floor
        Floors that give the heights, `outside_share` and `on_ground`.
    groups : list of list of Floor
        For each site its own floors, one for each of `floors`. Each bay belongs
        to one site only.

    Returns
    -------
    list of Floor
        Floors with the bays of all sites. A plate never reaches over two sites,
        even where they touch.
    """
    out = []
    for n, floor in enumerate(floors):
        keep = np.zeros_like(floor.kept_bays)
        plate = np.full_like(floor.plate, -1)
        plates_so_far = 0
        for group in groups:
            own = group[n].plate
            keep = keep | group[n].kept_bays
            plate = np.where(own >= 0, own + plates_so_far, plate)
            plates_so_far += int(own.max()) + 1
        out.append(replace(floor, kept_bays=keep, plate=plate))
    return out


def with_kept_bays(floors, kept, cells_ij, bay, grid_shape, side, column_share, bay_columns, stacking="free"):
    """Return floors with fewer bays, checked again for support and width.

    Parameters
    ----------
    floors : list of Floor
        Result of `build_floors`.
    kept : array_like of bool, shape (F, B)
        Bays that should stay on each floor.
    cells_ij : ndarray of int, shape (N, 2)
        Indices of the columns in the grid.
    bay : ndarray of int, shape (N,)
        Bay of each column.
    grid_shape : tuple of int
        Number of columns of the grid in x and y.
    side : int
        Smallest width of a part of a floor, in columns.
    column_share : ndarray, shape (N,)
        Share of each column inside the footprint.
    bay_columns : ndarray, shape (B,)
        Number of columns of each bay, from `bay_column_counts`.
    stacking : str
        "supported" or "free", as in `build_floors`.

    Returns
    -------
    list of Floor
        Floors with the bays that are left and their plates.

    Notes
    -----
    Removing a bay can make a part of a floor too narrow, so that the bays
    beside it are dropped too. The bays above them then have no support. Both
    rules of `build_floors` are therefore applied again from the lowest floor
    up.

    A floor that keeps all its bays is not changed. Its narrow parts are dropped
    already, and a second pass could drop more.
    """
    out, below = [], None
    for floor, keep in zip(floors, np.asarray(kept, dtype=bool)):
        if stacking == "supported" and below is not None:
            on_ground = floor.on_ground if floor.on_ground is not None else np.zeros_like(keep)
            keep = keep & (below | on_ground)
        if not np.array_equal(keep, floor.kept_bays):
            keep = _drop_narrow_bays(keep, bay, cells_ij, grid_shape, side, column_share, bay_columns)
            floor = replace(floor, kept_bays=keep, plate=_label_plates(keep[bay], cells_ij, grid_shape))
        out.append(floor)
        below = floor.kept_bays
    return out

def _squares(cells_ij, mask, voxel_size):
    """Return the union of the squares of the columns in `mask`."""
    i, j = cells_ij[mask, 0], cells_ij[mask, 1]
    vs = float(voxel_size)
    return shapely.coverage_union_all(shapely.box(i * vs, j * vs, (i + 1) * vs, (j + 1) * vs))


def _near(cells_ij, mask, columns):
    """Return the columns close to those in `mask`.

    Close means at most `columns` away, in i and in j.
    """
    from scipy.ndimage import binary_dilation
    ij = cells_ij - cells_ij.min(axis=0)
    grid = np.zeros(ij.max(axis=0) + 1, dtype=bool)
    grid[ij[mask, 0], ij[mask, 1]] = True
    grid = binary_dilation(grid, structure=np.ones((2 * columns + 1,) * 2, dtype=bool))
    return grid[ij[:, 0], ij[:, 1]]


def _from_columns(cells_ij, in_plate, removed, voxel_size):
    """Return an outline that is drawn from the columns of a plate.

    The squares of the columns are enlarged by one and a half voxels, so that
    they reach the facade after the simplification. The squares of the columns
    in `removed` are cut out, and the outline is simplified by up to half a
    voxel.
    """
    vs = float(voxel_size)
    shape = _squares(cells_ij, in_plate, vs).buffer(1.5 * vs, join_style="mitre")
    # Columns further away do not reach the enlarged squares.
    removed = removed & _near(cells_ij, in_plate, 2)
    if removed.any():
        shape = shape.difference(_squares(cells_ij, removed, vs))
    return shape.simplify(vs / 2, preserve_topology=True)


def plate_polygons(cells_ij, in_plate, removed, voxel_size, footprint, min_dimension=0.0,
                   bay=None, bay_shapes=None):
    """Draw the outline of one plate.

    Parameters
    ----------
    cells_ij : ndarray of int, shape (N, 2)
        Indices of the columns in the grid.
    in_plate : ndarray of bool, shape (N,)
        Columns of the plate.
    removed : ndarray of bool, shape (N,)
        Columns that are not in the plate, such as those of bays that are not
        built.
    voxel_size : float
        Side of a voxel.
    footprint : Polygon or MultiPolygon
        The footprint in local coordinates.
    min_dimension : float
        Pieces that are narrower than this everywhere are left out.
    bay : ndarray of int, shape (N,), optional
        Bay of each column. Needed with `bay_shapes`.
    bay_shapes : list, optional
        Outlines from `bay_polygons`. Without them, the plate is drawn from its
        columns, and its edges are exact only to about half a voxel.

    Returns
    -------
    list of Polygon
        Pieces of the plate in local coordinates, with their holes. Pieces up to
        the area of one column are left out.

    Notes
    -----
    The plate is the union of the outlines of its bays, cut by the footprint.
    Gaps narrower than a voxel between the bays are closed. The outlines of the
    bays of the `removed` columns are cut out. The squares of these columns are
    cut out only where the plate reaches beyond the outlines of its own bays.
    The width is tested again here, because columns can make a narrow piece look
    one voxel wider than it is.
    """
    vs = float(voxel_size)
    if bay_shapes is None:
        shape = _from_columns(cells_ij, in_plate, removed, vs).intersection(footprint)
    else:
        has_shape = np.array([s is not None for s in bay_shapes])
        rectangles = shapely.union_all([bay_shapes[b] for b in np.unique(bay[in_plate]) if has_shape[b]])
        pieces = [rectangles]
        by_columns = in_plate & ~has_shape[bay]
        if by_columns.any():
            pieces.append(_from_columns(cells_ij, by_columns, removed, vs))
        # Close narrow gaps by an outward and an inward offset. The inward
        # offset of GEOS, the library behind shapely, can drop whole pieces, so
        # the original pieces are added again. At a sharp corner it can leave an
        # outline that crosses itself, which an offset of 0 repairs.
        pieces = shapely.union_all(pieces)
        closed = pieces.buffer(vs / 2, join_style="mitre").buffer(-vs / 2, join_style="mitre")
        shape = shapely.union_all([pieces, closed if closed.is_valid else closed.buffer(0)])
        removed_near = removed & _near(cells_ij, in_plate, 2)
        if removed_near.any():
            # Where the plate reaches beyond the outlines of its bays, it must
            # not cover the squares of other columns.
            beyond_rectangles = shapely.get_parts(shape.difference(rectangles))
            # Rounding leaves lines and slivers along the outlines of the bays.
            # They have almost no area and are left out.
            beyond_rectangles = beyond_rectangles[shapely.area(beyond_rectangles) > 1e-9]
            i, j = cells_ij[removed_near, 0], cells_ij[removed_near, 1]
            squares = shapely.box(i * vs, j * vs, (i + 1) * vs, (j + 1) * vs)
            reached = squares[np.unique(shapely.STRtree(squares).query(beyond_rectangles, predicate="intersects")[1])]
            if len(reached):
                shape = shape.difference(shapely.coverage_union_all(reached).difference(rectangles))
        nearby_removed = np.unique(bay[removed_near])
        removed_rectangles = [bay_shapes[b] for b in nearby_removed if has_shape[b]]
        if removed_rectangles:
            shape = shape.difference(shapely.union_all(removed_rectangles))
        # The outline is simplified after the cut by the footprint. Otherwise a
        # side that ends at a facade could leave two vertices a rounding error
        # apart.
        shape = shape.intersection(footprint).simplify(1e-6)
    parts = [_without_spikes(p) for p in getattr(shape, "geoms", [shape]) if isinstance(p, Polygon) and p.area > vs * vs]
    if min_dimension > 0.0:
        parts = [p for p in parts if not p.buffer(-0.5 * min_dimension + 1e-3).is_empty]
    return [orient(p, 1.0) for p in parts]


def _without_spikes(polygon, max_angle_deg=0.5):
    """Return the polygon without spikes and cracks that have no width.

    Union and difference of polygons can leave them. A vertex is removed if the
    outline turns back there with an angle below `max_angle_deg`, or if it lies
    within a nanometre of a neighbour. If the result is not valid, the polygon
    is returned as it was.
    """
    limit = np.cos(np.radians(max_angle_deg))

    def ring_without_spikes(coords):
        points = [np.asarray(p, dtype=np.float64) for p in np.asarray(coords)[:-1]]
        k = 0
        while k < len(points) and len(points) > 3:
            u, v = points[k - 1] - points[k], points[(k + 1) % len(points)] - points[k]
            length_u, length_v = np.hypot(*u), np.hypot(*v)
            if length_u < 1e-9 or length_v < 1e-9 or u @ v > limit * length_u * length_v:
                del points[k]
                # The vertex before can now be a spike too.
                k = max(k - 1, 0)
            else:
                k += 1
        return points

    exterior = ring_without_spikes(polygon.exterior.coords)
    holes = [ring for ring in (ring_without_spikes(r.coords) for r in polygon.interiors) if len(ring) >= 3]
    if len(exterior) < 3:
        return polygon
    cleaned = Polygon(exterior, holes)
    return cleaned if cleaned.is_valid and not cleaned.is_empty else polygon


def prism_mesh(polygon, zb, zt):
    """Return the closed mesh of a polygon between two heights.

    Parameters
    ----------
    polygon : Polygon
        The outline, which can have holes.
    zb, zt : float
        Lower and upper height.

    Returns
    -------
    trimesh.Trimesh
        Mesh with its triangles facing outwards, in the plan coordinates of
        `polygon`.
    """
    import trimesh
    polygon = orient(polygon, 1.0)
    vertices, faces = [], []

    def add(triangle):
        base = len(vertices)
        vertices.extend(triangle)
        faces.append([base, base + 1, base + 2])

    # Shapely divides top and bottom into triangles. The function of trimesh
    # that extrudes a polygon needs another package, which is not a dependency.
    for tri in shapely.constrained_delaunay_triangles(polygon).geoms:
        a, b, c = np.asarray(orient(tri, 1.0).exterior.coords)[:3]
        # Counter-clockwise for the top, so that it faces up, and reversed for
        # the bottom.
        add([(*a, zt), (*b, zt), (*c, zt)])
        add([(*a, zb), (*c, zb), (*b, zb)])
    for ring in [polygon.exterior, *polygon.interiors]:
        xy = np.asarray(ring.coords)
        for p, q in zip(xy[:-1], xy[1:]):
            # The building is on the left from p to q, so this order of the
            # corners makes the wall face outwards.
            add([(*p, zb), (*q, zb), (*q, zt)])
            add([(*p, zb), (*q, zt), (*p, zt)])
    mesh = trimesh.Trimesh(np.asarray(vertices, dtype=np.float64), np.asarray(faces), process=True)
    mesh.merge_vertices()
    trimesh.repair.fix_normals(mesh)
    return mesh
