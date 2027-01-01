"""Make the maximum volume from the outlines of sites.

The volume of a site is a closed mesh with three parts: the ground inside the
outline, a flat top, and vertical walls between them.

Conventions
-----------
Lengths are in metres and areas in m². Coordinates are those of the other input
files, with +Z up. A corner is (x, y, z), where z is the elevation of the ground
at that point.

Background
----------
Site
    A piece of land with one height for the building volume on it. The user
    draws or imports its outline. It can have holes.
Ring
    A closed line, given as a list of its corners. It is the outline of a site
    or the edge of a hole.
Corner
    Any vertex of a ring, also where the line hardly turns.
Hole
    An area inside the outline that does not belong to the site, such as a
    courtyard. Nothing may be built there.
Height of a site
    The vertical distance from the lowest corner of all rings to the flat top of
    the volume.
Elevation
    The z coordinate of a point.

The elevation of the ground is known only along the rings: between two corners
it changes linearly. Inside, it is interpolated by the harmonic function with
these values on the boundary. This is the shape of a membrane stretched over the
rings. It has no peaks or hollows of its own, so the ground is never above the
highest corner or below the lowest.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import shapely
from shapely.geometry import LinearRing, Polygon
from shapely.geometry.polygon import orient

# In m².
MIN_SITE_AREA = 1.0
# Sets the largest edge of the ground mesh on a large site, to
# sqrt(area / 20,000). Despite the name, it does not limit the number of points,
# because most edges end up shorter. A site of 1,000 by 800 m gets 49,537.
MAX_GROUND_POINTS = 20_000
# Smallest number of edges across the shorter side of a small site.
MIN_POINTS_ACROSS = 20
# Points closer than this in plan, in metres, count as the same point.
_SAME_POINT = 1e-6


Ring = tuple[tuple[float, float, float], ...]


@dataclass(frozen=True)
class Site:
    """Piece of land with one height for the building volume on it.

    Attributes
    ----------
    name : str
    points : tuple of (float, float, float)
        Corners of the outline. The first one is not repeated at the end.
    height : float
        Distance in metres from the lowest corner, those of the holes included,
        to the flat top of the volume.
    holes : tuple of tuples of (float, float, float)
        Corners of each hole. A hole must lie inside the outline without
        touching it.
    """
    name: str
    points: Ring
    height: float
    holes: tuple[Ring, ...] = ()


def _ring(points) -> Ring:
    return tuple(tuple(float(c) for c in p) for p in points)


def site_from_dict(data: dict) -> Site:
    """Return the Site that `site_to_dict` has written as a dictionary.

    A missing entry becomes an empty name, no points, a height of 0 or no holes.
    """
    return Site(str(data.get("name", "")), _ring(data.get("points", ())), float(data.get("height", 0.0)),
                tuple(_ring(hole) for hole in data.get("holes", ()) or ()))


def site_to_dict(site: Site) -> dict:
    """Return a site as a dictionary that can be saved as JSON."""
    data = {"name": site.name, "points": [list(p) for p in site.points], "height": site.height}
    if site.holes:
        data["holes"] = [[list(p) for p in hole] for hole in site.holes]
    return data


def ring_points(points) -> np.ndarray:
    """Return the corners of a ring without repeated points.

    A point is left out if it lies less than 0.000001 m in plan from the point
    before it. So is the last point if it lies as close to the first.

    Returns
    -------
    (n, 3) float64 array
    """
    points = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    if len(points) > 1 and np.hypot(*(points[-1, :2] - points[0, :2])) < _SAME_POINT:
        points = points[:-1]
    keep = [0] + [i for i in range(1, len(points)) if np.hypot(*(points[i, :2] - points[i - 1, :2])) >= _SAME_POINT]
    return points[keep] if len(points) else points


def outline_points(site: Site) -> np.ndarray:
    """Return the corners of the outline of a site, as from `ring_points`."""
    return ring_points(site.points)


def hole_points(site: Site) -> list[np.ndarray]:
    """Return the corners of each hole of a site, as from `ring_points`."""
    return [ring_points(hole) for hole in site.holes]


def all_points(site: Site) -> np.ndarray:
    """Return the corners of the outline and of all holes, in one array."""
    return np.vstack([outline_points(site), *hole_points(site)]) if site.holes else outline_points(site)


def site_polygon(site: Site) -> Polygon:
    """Return the area of a site in plan, without its holes, as a Polygon."""
    return Polygon(outline_points(site)[:, :2], [hole[:, :2] for hole in hole_points(site)])


def site_rise(site: Site) -> float:
    """Return the height difference between the lowest and highest corner.

    In metres. The corners of the holes are included.
    """
    z = all_points(site)[:, 2]
    return float(z.max() - z.min()) if len(z) else 0.0


def check_site(site: Site) -> list[str]:
    """Return the reasons why no volume can be made of a site.

    Parameters
    ----------
    site : Site

    Returns
    -------
    list of str
        One sentence for the user per reason. Empty if the site is valid. A
        valid site has at least 3 corners, an outline that does not cross or
        touch itself, at least 1 m² without its holes, holes that fit, and a top
        above its highest corner.
    """
    # Before `ring_points`, which would leave out a corner that is not a number.
    if not all(np.all(np.isfinite(np.asarray(ring, dtype=np.float64))) for ring in (site.points, *site.holes)):
        return ["a vertex has no number for a coordinate"]
    points = outline_points(site)
    if len(points) < 3:
        return ["an outline needs at least 3 vertices"]
    reasons = []
    if len(points) > 3 and not LinearRing(points[:, :2]).is_simple:
        reasons.append("the outline crosses itself")
    else:
        hole_reasons = _hole_reasons(points, hole_points(site))
        reasons += hole_reasons
        area = site_polygon(site).area if not hole_reasons else Polygon(points[:, :2]).area
        if area < MIN_SITE_AREA:
            reasons.append(f"the site's area is {area:.2f} m², less than {MIN_SITE_AREA:g} m²")
    if not math.isfinite(site.height) or site.height <= 0:
        reasons.append("the height must be more than 0 m")
    else:
        rise = site_rise(site)
        if site.height <= rise:
            reasons.append(f"this site rises {rise:.2f} m, so its height must be more than {rise:.2f} m")
    return reasons


def _hole_reasons(outline: np.ndarray, holes: list[np.ndarray]) -> list[str]:
    """Return the reasons why the holes of a site are not valid.

    Each hole needs at least 3 corners and 1 m², and must not cross or touch
    itself. It must lie inside the outline of the site, without touching the
    outline or another hole.

    Parameters
    ----------
    outline : (n, 3) array
        Corners of the outline of the site.
    holes : list of (n, 3) arrays
        Corners of each hole.
    """
    reasons = []
    outer = Polygon(outline[:, :2])
    rings = []
    for number, hole in enumerate(holes, start=1):
        label = f"hole {number}"
        if len(hole) < 3:
            reasons.append(f"{label} needs at least 3 vertices")
            continue
        if len(hole) > 3 and not LinearRing(hole[:, :2]).is_simple:
            reasons.append(f"{label} crosses itself")
            continue
        polygon = Polygon(hole[:, :2])
        if polygon.area < MIN_SITE_AREA:
            reasons.append(f"{label}'s area is {polygon.area:.2f} m², less than {MIN_SITE_AREA:g} m²")
            continue
        if not outer.contains(polygon) or outer.exterior.intersects(polygon.exterior):
            reasons.append(f"{label} is not strictly inside the outline")
            continue
        rings.append((label, polygon))
    for index, (label, polygon) in enumerate(rings):
        for other_label, other in rings[index + 1:]:
            if polygon.intersects(other):
                reasons.append(f"{label} and {other_label} touch or cross")
    return reasons


def ground_spacing(site: Site, spacing: float) -> float:
    """Return the largest length of an edge in the mesh of the ground.

    Parameters
    ----------
    site : Site
    spacing : float
        Length that is wanted, in metres. It is reduced on a small site, and
        increased on a very large one.

    Returns
    -------
    float
        In metres, at least 0.001.

    Notes
    -----
    With w the shorter side of the smallest rectangle around the site, at any
    angle:

        largest of  min(spacing, w / 20)
                    sqrt(area / 20,000)
                    0.001
    """
    polygon = site_polygon(site)
    rectangle = shapely.minimum_rotated_rectangle(Polygon(polygon.exterior))
    corners = np.asarray(rectangle.exterior.coords)
    shorter = min(np.hypot(*(corners[1] - corners[0])), np.hypot(*(corners[2] - corners[1])))
    result = min(spacing, shorter / MIN_POINTS_ACROSS)
    return max(result, math.sqrt(polygon.area / MAX_GROUND_POINTS), 1e-3)


def site_ground(site: Site, spacing: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return the mesh of the ground inside a site.

    Divides the site into triangles by a constrained Delaunay triangulation, and
    halves their edges until all are short enough. The elevations follow from
    the rings (see Background).

    Parameters
    ----------
    site : Site
    spacing : float
        As in `ground_spacing`.

    Returns
    -------
    vertices : (n, 3) float64 array
    triangles : (m, 3) int array
        Vertices of each triangle, counterclockwise seen from above.
    boundary : (n,) bool array
        Vertices that lie on a ring.
    """
    import trimesh

    points = outline_points(site)
    origin = points[:, :2].min(axis=0)
    rings = []
    for ring_xyz in [points, *hole_points(site)]:
        ring = ring_xyz.copy()
        ring[:, :2] -= origin
        rings.append(ring)
    polygon = Polygon(rings[0][:, :2], [ring[:, :2] for ring in rings[1:]])
    step = ground_spacing(site, spacing)

    corner_z = {(round(x, 9), round(y, 9)): z for ring in rings for x, y, z in ring}
    vertices, triangles = [], []
    index: dict[tuple[float, float], int] = {}

    def vertex(x: float, y: float) -> int:
        key = (round(x, 9), round(y, 9))
        if key not in index:
            index[key] = len(vertices)
            vertices.append((x, y, corner_z.get(key, 0.0)))
        return index[key]

    for triangle in shapely.constrained_delaunay_triangles(orient(polygon, 1.0)).geoms:
        a, b, c = np.asarray(orient(triangle, 1.0).exterior.coords)[:3]
        triangles.append([vertex(*a), vertex(*b), vertex(*c)])
    vertices_array, triangles_array = trimesh.remesh.subdivide_to_size(np.asarray(vertices), np.asarray(triangles), max_edge=step,
                                                                         max_iter=64)
    # Merges the points that were added once for each triangle at an edge.
    mesh = trimesh.Trimesh(vertices_array, triangles_array, process=True)
    vertices_array, triangles_array = np.asarray(mesh.vertices, dtype=np.float64).copy(), np.asarray(mesh.faces)

    # An edge that belongs to only one triangle lies on a ring.
    boundary_edges = mesh.edges_sorted[trimesh.grouping.group_rows(mesh.edges_sorted, require_count=1)]
    boundary = np.zeros(len(vertices_array), dtype=bool)
    boundary[boundary_edges.ravel()] = True
    vertices_array[boundary, 2] = _ground_along_rings(rings, vertices_array[boundary, :2])
    vertices_array[~boundary, 2] = _harmonic(vertices_array, triangles_array, boundary)
    vertices_array[:, :2] += origin
    return vertices_array, triangles_array, boundary


def _ground_along_rings(rings: list[np.ndarray], xy: np.ndarray) -> np.ndarray:
    """Return the elevation of the ground at points on the rings.

    Each point gets the elevation of the nearest place on a ring, which is
    interpolated between the two corners of its edge.

    Parameters
    ----------
    rings : list of (n, 3) arrays
        Corners of each ring.
    xy : (k, 2) array
        Points in plan.

    Returns
    -------
    (k,) float64 array
    """
    start = np.vstack(rings)
    end = np.vstack([np.roll(ring, -1, axis=0) for ring in rings])
    direction = end[:, :2] - start[:, :2]
    length_squared = np.maximum((direction ** 2).sum(axis=1), 1e-18)
    offset = xy[:, None, :] - start[None, :, :2]
    t = np.clip((offset * direction[None]).sum(axis=2) / length_squared[None], 0.0, 1.0)
    nearest = start[None, :, :2] + t[..., None] * direction[None]
    edge = np.argmin(((xy[:, None, :] - nearest) ** 2).sum(axis=2), axis=1)
    rows = np.arange(len(xy))
    return start[edge, 2] + t[rows, edge] * (end[edge, 2] - start[edge, 2])


def _harmonic(vertices: np.ndarray, triangles: np.ndarray, boundary: np.ndarray) -> np.ndarray:
    """Return the elevation of the vertices that do not lie on a ring.

    Solves the discrete Laplace equation on the triangles, with the elevations
    on the rings as boundary values.

    Parameters
    ----------
    vertices : (n, 3) array
        Only the elevations of the boundary vertices are read.
    triangles : (m, 3) int array
    boundary : (n,) bool array
        Vertices whose elevation is known.

    Returns
    -------
    1-D float64 array
        Elevations of the other vertices, in their order.

    Notes
    -----
    The elevation z_i of each inner vertex is a weighted mean of those of its
    neighbours:

        sum over j of w_ij * (z_j - z_i) = 0

    The weight of an edge is the sum of cot(a) / 2 over the triangles at the
    edge, where a is the angle opposite to it. A cotangent is negative for an
    obtuse angle. Each term is therefore set to at least 0.000001, which differs
    from the exact formula. With positive weights, no elevation is above the
    highest or below the lowest boundary value.
    """
    from scipy.sparse import coo_matrix
    from scipy.sparse.linalg import spsolve

    inner = np.flatnonzero(~boundary)
    if not len(inner):
        return np.empty(0)
    xy = vertices[:, :2]
    rows, columns, weights = [], [], []
    for k in range(3):
        i, j, o = triangles[:, k], triangles[:, (k + 1) % 3], triangles[:, (k + 2) % 3]
        u, v = xy[i] - xy[o], xy[j] - xy[o]
        cross = np.abs(u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0])
        cotangent = (u * v).sum(axis=1) / np.maximum(cross, 1e-18)
        weight = np.maximum(cotangent / 2, 1e-6)
        rows += [i, j]
        columns += [j, i]
        weights += [weight, weight]
    n = len(vertices)
    matrix = coo_matrix((np.concatenate(weights), (np.concatenate(rows), np.concatenate(columns))), shape=(n, n)).tocsr()
    degree = np.asarray(matrix.sum(axis=1)).ravel()
    known = np.flatnonzero(boundary)
    inner_matrix = (-matrix[inner][:, inner]).tolil()
    inner_matrix.setdiag(degree[inner])
    right = matrix[inner][:, known] @ vertices[known, 2]
    return np.asarray(spsolve(inner_matrix.tocsc(), right)).ravel()


def site_volume(site: Site, spacing: float):
    """Return the closed mesh of the volume of a site.

    It reaches from the ground to the flat top. Its walls follow the outline and
    the holes.

    Parameters
    ----------
    site : Site
    spacing : float
        As in `ground_spacing`. Not used if all corners have the same elevation.

    Returns
    -------
    trimesh.Trimesh

    Raises
    ------
    ValueError
        If `check_site` gives a reason.
    """
    import trimesh

    from .floor_plates import prism_mesh

    reasons = check_site(site)
    if reasons:
        raise ValueError(f"site {site.name!r}: " + "; ".join(reasons))
    low = float(all_points(site)[:, 2].min())
    top = low + site.height
    if site_rise(site) < 1e-9:
        return prism_mesh(site_polygon(site), low, top)
    ground, triangles, _ = site_ground(site, spacing)
    n = len(ground)
    lid = ground.copy()
    lid[:, 2] = top
    # The ground faces down, and the top faces up.
    faces = [triangles[:, ::-1], triangles + n]
    edges = np.sort(np.concatenate([triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]]), axis=1)
    once = trimesh.grouping.group_rows(edges, require_count=1)
    directed = np.concatenate([triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]])[once]
    # From a to b, the inside of the site is on the left.
    a, b = directed[:, 0], directed[:, 1]
    faces.append(np.stack([a, b, b + n], axis=1))
    faces.append(np.stack([a, b + n, a + n], axis=1))
    mesh = trimesh.Trimesh(np.concatenate([ground, lid]), np.concatenate(faces), process=True)
    trimesh.repair.fix_normals(mesh)
    return mesh


def site_base_volume(site: Site, base: float, bottom: float):
    """Return a closed mesh that contains the base volume of a site.

    The base volume is the part of the maximum volume below the base height. It
    is never carved. The mesh is a prism over the area of the site. It also
    reaches below the ground, where the maximum volume has no voxels.

    Parameters
    ----------
    site : Site
        Its height is not used.
    base : float
        Base height: distance in metres from the lowest corner to the top of the
        prism.
    bottom : float
        Elevation of the lower face of the prism in metres. It must be below the
        ground of the site, which is not checked.

    Returns
    -------
    trimesh.Trimesh

    Raises
    ------
    ValueError
        If the outline or a hole is not valid, if `base` is not above 0, or if
        `bottom` is not below the top of the prism.
    """
    from .floor_plates import prism_mesh

    # With a height that is always valid, only the outline and the holes are
    # checked.
    reasons = check_site(Site(site.name, site.points, site_rise(site) + 1.0, site.holes))
    if reasons:
        raise ValueError(f"site {site.name!r}: " + "; ".join(reasons))
    if not base > 0:
        raise ValueError(f"site {site.name!r}: the base height must be more than 0 m")
    level = float(all_points(site)[:, 2].min()) + base
    if not bottom < level:
        raise ValueError(f"site {site.name!r}: the bottom {bottom} is not below the base level {level}")
    return prism_mesh(site_polygon(site), bottom, level)


def sites_volume(sites: list[Site], spacing: float):
    """Return the volumes of several sites as one mesh.

    The volumes stay separate bodies, also where they overlap.

    Parameters
    ----------
    sites : list of Site
    spacing : float
        As in `ground_spacing`.

    Raises
    ------
    ValueError
        If there is no site, or if `check_site` gives a reason for one.
    """
    import trimesh

    if not sites:
        raise ValueError("no site")
    return trimesh.util.concatenate([site_volume(site, spacing) for site in sites])
