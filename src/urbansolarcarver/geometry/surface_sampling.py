"""Place the test points on the test surfaces.

A test surface is a surface whose sun, sky or view is protected, such as a
facade, a window or a public square. Test points are points on it from which
rays are traced. In the mesh, each connected group of triangles that share edges
is one test surface. It must be flat, because all its points get the same
normal. Four walls that share their corner edges are one part, which is not flat
and gets no points. The triangles of a surface must not overlap, because its
outline is found from them. Each other surface gets a square grid of points, and
more points along its edges where the grid leaves gaps.

Contents
--------
- Sampling: `sample_surface` takes the settings of a run and calls
  `discretize_surface_with_normals`. This samples each flat surface with
  `sample_planar_surface`, and records the others in `SkippedSurfaces`.
- Flatness: `skip_reasons` says which surfaces cannot be sampled, and why.
- Display: `AnalysisMesh` holds one square per test point.

Conventions
-----------
Lengths are in metres. Shapes are given with N for test points, S for surfaces
and T for triangles. The coordinates u and v lie in the plane of a surface. Its
normal points to the side from which the corners of its triangles run
counter-clockwise. Rays leave the surface only on this side. Exceptions are the
view of a standing person, and the angle rule on surfaces that face partly
downwards. The angle rule is the mode `tilted_plane`, which keeps the building
below a plane that rises from the test surface.
"""

from dataclasses import dataclass, field

import numpy as np
import trimesh
from scipy.spatial import cKDTree
from shapely import contains_xy
from shapely.geometry import LineString, Polygon
from shapely.geometry.polygon import orient

from ..errors import InputError
from ..run_context import report_issue
from ..settings.mode_registry import MODES
from ..settings.stage_settings import PreprocessingSettings


@dataclass
class SkippedSurfaces:
    """Test surfaces that got no test points.

    Attributes
    ----------
    surface_count : int
        Number of all surfaces of the mesh, with those that were sampled.
    surfaces : list of dict
        One for each surface without test points. `reason` is "degenerate",
        "non-planar", "overlapping" (see `skip_reasons`) or "no samples". The
        last is a safeguard, because any other surface gets at least one point.
        `triangles` is a (T, 3, 3) array of corners.
    """
    surface_count: int = 0
    surfaces: list = field(default_factory=list)


# Text of the error message for each reason of `SkippedSurfaces`: what is wrong,
# and what the user can do.
_NO_POINTS_ADVICE = {
    "non-planar": ("not flat", "Walls that share corner edges count as one surface, which is not flat: split "
                               "them into separate flat panels in the program that made them."),
    "overlapping": ("with overlapping triangles", "Delete the triangles that lie on each other, such as a panel "
                                                  "that is in the file twice."),
    "degenerate": ("without area", "Replace the surfaces without area."),
    "no samples": ("without points", "Report this as an error of the program."),
}


def sample_surface(insolation_mesh, settings: PreprocessingSettings, skipped_surfaces: "SkippedSurfaces | None" = None):
    """Place test points on the test surfaces of a run.

    Parameters
    ----------
    insolation_mesh : trimesh.Trimesh
        The test surfaces. Each connected part must be flat.
    settings : PreprocessingSettings
        Gives `grid_step` and `edge_taper`.
    skipped_surfaces : SkippedSurfaces, optional
        Changed in place: gets the surfaces without test points.

    Returns
    -------
    sample_points, sample_normals, analysis_mesh, sample_weights, taper_stats
        As from `discretize_surface_with_normals`. In sun hours and the angle
        rule all weights are 1, because these modes ignore `edge_taper`.

    Raises
    ------
    InputError
        If no surface gets a test point.
    """
    uses_weights = MODES[settings.mode].score_kind != "violation_count"
    if skipped_surfaces is None:
        skipped_surfaces = SkippedSurfaces()
    sample_points, sample_normals, analysis_mesh, sample_weights, taper_stats = (
        discretize_surface_with_normals(
            insolation_mesh, settings.grid_step, edge_taper=settings.edge_taper if uses_weights else 0.0,
            skipped_surfaces=skipped_surfaces
        )
    )

    if sample_points.size == 0:
        reasons = [surface["reason"] for surface in skipped_surfaces.surfaces]
        found = [(reasons.count(reason), words, advice) for reason, (words, advice) in _NO_POINTS_ADVICE.items()
                 if reason in reasons]
        raise InputError(" ".join([
            f"No points sampled from test surfaces: none of the {skipped_surfaces.surface_count} can be used "
            f"({', '.join(f'{count} {words}' for count, words, _ in found)}).",
            *(advice for _, _, advice in found)]))
    return sample_points, sample_normals, analysis_mesh, sample_weights, taper_stats


def plane_frame(surface_normal: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return two perpendicular unit vectors in the plane with a given normal.

    Parameters
    ----------
    surface_normal : (3,) array
        Can have any length above 1e-12.

    Returns
    -------
    axis_u, axis_v : (3,) arrays
        cross(axis_u, axis_v) is the unit normal.

    Raises
    ------
    ValueError
        If the normal is shorter than 1e-12.

    Notes
    -----
    The axes depend only on the normal. With the opposite normal, `axis_u`
    changes its sign. The grid lines of parallel surfaces therefore run in the
    same directions.
    """
    norm_len = np.linalg.norm(surface_normal)
    if norm_len < 1e-12:
        raise ValueError("plane_frame: surface_normal has near-zero length")
    plane_normal = surface_normal / norm_len
    # axis_u is perpendicular to the normal and to a fixed axis, usually X. The
    # cross product of almost parallel vectors is inaccurate. The fixed axis is
    # therefore Y if the normal is within 26 degrees of X.
    if abs(plane_normal[0]) < 0.9:
        ref_axis = np.array([1.0, 0.0, 0.0])
    else:
        ref_axis = np.array([0.0, 1.0, 0.0])
    axis_u = np.cross(plane_normal, ref_axis)
    axis_u /= np.linalg.norm(axis_u)
    axis_v = np.cross(plane_normal, axis_u)
    return axis_u, axis_v


def _sample_boundary_edges(
    polygon: Polygon,
    sample_step: float,
    interior_pts_2d: np.ndarray,
    min_dist_fraction: float = 0.5,
    inset_fraction: float = 0.3,
) -> np.ndarray:
    """Return points along the edges of a surface, where its grid leaves gaps.

    Points are placed around the outline and around each hole, at steps of at
    most `sample_step`, and moved into the surface. The steps do not restart at
    corners, so an edge shorter than a step can get no point. Points too close
    to another point are left out.

    Parameters
    ----------
    polygon : shapely.Polygon
        The surface with its holes, in u and v.
    sample_step : float
        Spacing of the grid.
    interior_pts_2d : (M, 2) array
        The grid points on the surface.
    min_dist_fraction : float
        Smallest distance to a grid point or another point along the edges, as a
        share of `sample_step`.
    inset_fraction : float
        Distance by which a point is moved into the surface, as a share of
        `sample_step`. It is smaller where the surface is too narrow.

    Returns
    -------
    (K, 2) array
        In u and v. K can be 0.
    """
    inset = inset_fraction * sample_step
    min_dist = min_dist_fraction * sample_step
    # contains_xy does not count points on the edge of a polygon. The slightly
    # larger polygon makes it count them.
    test_poly = polygon.buffer(sample_step * 1e-3)
    candidates = []

    # With the outline counter-clockwise and the holes clockwise, the surface is
    # always to the left of the direction of travel.
    polygon = orient(polygon, sign=1.0)
    for ring in [polygon.exterior, *polygon.interiors]:
        coords = np.asarray(ring.coords)
        line = LineString(coords)
        length = line.length
        if length < 1e-12:
            continue

        n_samples = max(1, int(np.ceil(length / sample_step)))
        distances = np.linspace(0, length, n_samples, endpoint=False)

        for d in distances:
            pt = line.interpolate(d)
            px, py = pt.x, pt.y

            # The direction of the edge at this place, from a second point
            # slightly further along it.
            d2 = min(d + sample_step * 0.01, length)
            pt2 = line.interpolate(d2)
            tx, ty = pt2.x - px, pt2.y - py
            tlen = np.hypot(tx, ty)
            if tlen < 1e-12:
                continue
            tx /= tlen
            ty /= tlen

            nx, ny = -ty, tx  # to the left

            # In a narrow surface, the full distance can lead out on the other
            # side.
            placed = False
            for frac in (1.0, 0.5, 0.1):
                cx = px + nx * inset * frac
                cy = py + ny * inset * frac
                if contains_xy(test_poly, cx, cy):
                    candidates.append((cx, cy))
                    placed = True
                    break
            if not placed:
                if contains_xy(test_poly, px, py):
                    candidates.append((px, py))

    if not candidates:
        return np.empty((0, 2), dtype=np.float64)

    candidates = np.array(candidates, dtype=np.float64)

    if interior_pts_2d.size > 0:
        tree = cKDTree(interior_pts_2d)
        dists, _ = tree.query(candidates)
        candidates = candidates[dists > min_dist]

    # A point is also left out if the earlier point close to it is left out
    # itself.
    if len(candidates) > 1:
        edge_tree = cKDTree(candidates)
        pairs = edge_tree.query_pairs(r=min_dist)
        if pairs:
            remove = set()
            for i, j in pairs:
                remove.add(max(i, j))
            keep = np.array(sorted(set(range(len(candidates))) - remove))
            candidates = candidates[keep]

    return candidates if len(candidates) > 0 else np.empty((0, 2), dtype=np.float64)


def _mesh_boundary_loops(mesh: trimesh.Trimesh) -> "list[list[int]]":
    """Return the outline and the holes of a surface as lists of vertex numbers.

    The outline and the holes consist of the edges that belong to one triangle
    only. Each list ends with the vertex with which it begins. The surface must
    have an outline (see `_surfaces_without_outline`), else the search fails
    with a KeyError or finds nothing.
    """
    faces = mesh.faces
    all_edges = np.vstack([
        faces[:, [0, 1]],
        faces[:, [1, 2]],
        faces[:, [2, 0]]
    ])
    # Two triangles that share an edge can name its vertices in opposite order.
    all_edges = np.sort(all_edges, axis=1)
    unique_edges, edge_counts = np.unique(
        all_edges, axis=0, return_counts=True
    )
    boundary_edges = unique_edges[edge_counts == 1]

    adjacency: dict[int, list[int]] = {}
    for v_start, v_end in boundary_edges:
        adjacency.setdefault(int(v_start), []).append(int(v_end))
        adjacency.setdefault(int(v_end), []).append(int(v_start))
    boundary_loops: list[list[int]] = []
    while adjacency:
        start_vertex = next(iter(adjacency))
        loop = [start_vertex]
        current, previous = start_vertex, None
        while True:
            neighbors = [nbr for nbr in adjacency[current] if nbr != previous]
            if not neighbors:
                break
            next_vertex = neighbors[0]
            loop.append(next_vertex)
            adjacency[current].remove(next_vertex)
            adjacency[next_vertex].remove(current)
            if not adjacency[current]:
                adjacency.pop(current)
            if not adjacency.get(next_vertex):
                adjacency.pop(next_vertex, None)
            previous, current = current, next_vertex
            if current == start_vertex:
                break
        if len(loop) > 2:
            boundary_loops.append(loop)
    return boundary_loops


def sample_planar_surface(
    mesh: trimesh.Trimesh,
    sample_step: float = 1.0,
    include_boundary: bool = True,
    edge_taper: float = 0.0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Place test points on one flat surface.

    The points are the nodes of a square grid that lie on the surface, and extra
    points along its edges (see `_sample_boundary_edges`).

    Parameters
    ----------
    mesh : trimesh.Trimesh
        One flat, connected surface, which can have holes. Whether
        `skip_reasons` accepts it is not checked.
    sample_step : float, default 1.0
        Spacing of the grid.
    include_boundary : bool, default True
        Whether to keep grid points that lie exactly on an edge. The extra
        points are added in both cases.
    edge_taper : float, default 0.0
        Distance from the edges at which a point gets its full weight. Points
        nearer to an edge count less, so that they do not force the carving of
        the volume right beside the surface. With 0, all weights are 1.

    Returns
    -------
    points : (N, 3) float64 array
    normals : (N, 3) float64 array
        The same unit vector for each point.
    quad_verts : (4N, 3) float64 array
        Corners of the squares of `AnalysisMesh`.
    quad_faces : (N, 4) int32 array
        Indices of the corners of each square.
    weights : (N,) float32 array

    Notes
    -----
    At the distance d from the nearest edge, of the outline or of a hole, the
    weight is min(d / edge_taper, 1).

    The grid is placed so that the origin of the coordinates, projected onto the
    plane of the surface, would be one of its nodes. The grids of neighbouring
    surfaces in one plane therefore continue each other. With a separate start
    for each surface, the spacing of the points would change at the joints. On a
    coarse grid, this gives bands in the results.
    """
    # The normal of the plane that fits the vertices best is the direction in
    # which they vary least. This is the eigenvector of their covariance matrix
    # with the smallest eigenvalue (principal component analysis).
    vertices = mesh.vertices
    centroid = vertices.mean(axis=0)
    cov_mat = np.cov((vertices - centroid).T)
    evals, evecs = np.linalg.eigh(cov_mat)
    plane_normal = evecs[:, np.argmin(evals)]

    axis_u, axis_v = plane_frame(plane_normal)

    boundary_loops = _mesh_boundary_loops(mesh)

    # The list that encloses the largest area is the outline, and the others are
    # holes.
    loops_2d = [
        (vertices[loop_idx] - centroid) @ np.vstack([axis_u, axis_v]).T
        for loop_idx in boundary_loops
    ]
    loop_areas = [Polygon(ring).area for ring in loops_2d]
    exterior_index = int(np.argmax(np.abs(loop_areas)))
    exterior_loop = loops_2d[exterior_index]
    interior_loops = [
        loops_2d[i] for i in range(len(loops_2d)) if i != exterior_index
    ]
    planar_polygon = Polygon(exterior_loop, holes=[ring[::-1] for ring in interior_loops])

    # The start of the grid follows from the origin of the coordinates, see the
    # Notes.
    xmin, ymin, xmax, ymax = planar_polygon.bounds
    world_ref_u = -np.dot(centroid, axis_u)
    world_ref_v = -np.dot(centroid, axis_v)
    # _phase gives the distance from the lower edge of the surface to the first
    # grid line. If a grid line lies on the edge, rounding can give a distance
    # just above 0 or just below sample_step. Both are set to 0, so that the
    # edge always gets its row of points.
    tol = sample_step * 1e-6

    def _phase(ref, lo):
        r = (ref - lo) % sample_step
        return 0.0 if (r < tol or r > sample_step - tol) else r
    x0 = xmin + _phase(world_ref_u, xmin)
    y0 = ymin + _phase(world_ref_v, ymin)
    # tol keeps a grid line that lies on the opposite edge.
    grid_x = np.arange(x0, xmax + tol, sample_step)
    grid_y = np.arange(y0, ymax + tol, sample_step)
    grid_X, grid_Y = np.meshgrid(grid_x, grid_y)

    # contains_xy does not count points on the edge of a polygon. The slightly
    # larger polygon makes it count them.
    if include_boundary:
        buffer_epsilon = sample_step * 1e-3
        test_polygon = planar_polygon.buffer(buffer_epsilon)
    else:
        test_polygon = planar_polygon

    inside_mask = contains_xy(test_polygon, grid_X.ravel(), grid_Y.ravel()).reshape(grid_X.shape)
    points_2d = np.vstack((grid_X[inside_mask], grid_Y[inside_mask])).T

    edge_pts = _sample_boundary_edges(planar_polygon, sample_step, points_2d)
    if edge_pts.size > 0:
        points_2d = np.vstack([points_2d, edge_pts]) if points_2d.size > 0 else edge_pts

    # This point always lies inside the polygon. The centroid may not, for
    # example in an L shape.
    if len(points_2d) == 0 and planar_polygon.area > 0:
        rep = planar_polygon.representative_point()
        points_2d = np.array([[rep.x, rep.y]])

    # Flat panels that join in one plane and share vertices are one surface, so
    # the joints between them are not edges. Trimesh merges vertices at the same
    # place when it loads a file. It does not merge them from GLB files, or if
    # their normals or texture coordinates differ. The panels are then separate
    # surfaces, and their joints are edges.
    if edge_taper > 0.0 and len(points_2d) > 0:
        import shapely
        dists = shapely.distance(
            shapely.points(points_2d), planar_polygon.boundary
        )
        point_weights = np.clip(
            np.asarray(dists, dtype=np.float64) / float(edge_taper), 0.0, 1.0
        ).astype(np.float32)
    else:
        point_weights = np.ones(len(points_2d), dtype=np.float32)

    points_3d = (
        centroid
        + points_2d[:, 0:1] * axis_u
        + points_2d[:, 1:2] * axis_v
    )

    # The eigenvector can point to either side of the surface, so it is turned
    # to the side of the triangles. Their normals are added up, because one
    # triangle can have no area and no normal. axis_v is turned too, so that the
    # corners of the squares run counter-clockwise around the normal, as viewers
    # expect. The v coordinates then need the opposite sign. Otherwise the
    # squares would be mirrored, away from their points.
    face_normal = (mesh.face_normals * mesh.area_faces[:, None]).sum(axis=0)
    if np.dot(face_normal, plane_normal) < 0:
        plane_normal = -plane_normal
        axis_v = -axis_v
        points_2d = points_2d * np.array([1.0, -1.0])
    point_normals = np.tile(plane_normal, (len(points_3d), 1))

    # Each square has four corners of its own, also where squares meet.
    n_pts = len(points_2d)
    if n_pts > 0:
        hs = sample_step / 2.0
        offsets = np.array([[-hs, -hs], [hs, -hs], [hs, hs], [-hs, hs]])
        quad_verts_2d = points_2d[:, None, :] + offsets[None, :, :]
        quad_verts_2d = quad_verts_2d.reshape(-1, 2)
        quad_verts_3d = (
            centroid
            + quad_verts_2d[:, 0:1] * axis_u
            + quad_verts_2d[:, 1:2] * axis_v
        ).astype(np.float64)
        quad_faces = np.arange(4 * n_pts, dtype=np.int32).reshape(n_pts, 4)
    else:
        quad_verts_3d = np.empty((0, 3), dtype=np.float64)
        quad_faces = np.empty((0, 4), dtype=np.int32)

    return points_3d, point_normals, quad_verts_3d, quad_faces, point_weights

class AnalysisMesh:
    """Squares that show the values of the test points, one per point.

    Each square has the test point at its centre and `grid_step` as its side.
    Squares near an edge can overlap others and reach beyond the surface.

    Attributes
    ----------
    vertices : (4N, 3) float64 array
        Corners of the squares.
    faces : (N, 4) int32 array
        Indices of the corners of each square.
    """
    __slots__ = ("vertices", "faces")

    def __init__(self, vertices: np.ndarray, faces: np.ndarray):
        self.vertices = vertices
        self.faces = faces


# Distance in metres of a corner from the plane of its surface. A triangle that
# is turned away from the mean normal makes the surface non-planar only if one
# of its corners is further out than this. Modelling tools leave triangles a few
# micrometres high on flat faces, and rounding makes their normals unreliable.
_OFF_PLANE_TOLERANCE_M = 1e-4


def _flatness_of_surfaces(triangles: np.ndarray, surface_of_face: np.ndarray, surface_count: int,
                          coplanarity_tol_deg: float = 5.0) -> tuple[list[str | None], np.ndarray]:
    """Return why surfaces cannot be sampled, and their mean normals.

    All surfaces are checked in one pass, because a CAD model can have tens of
    thousands.

    Parameters
    ----------
    triangles : (T, 3, 3) array
        Corners of the triangles.
    surface_of_face : (T,) int array
        Number of the surface of each triangle, from 0. Each surface must have
        at least one triangle.
    surface_count : int
    coplanarity_tol_deg : float, default 5.0
        Angle in degrees by which a triangle can be turned from the mean normal.

    Returns
    -------
    reasons : list of str or None
        "degenerate", "non-planar", "overlapping", or None for a flat surface.
    mean_normals : (S, 3) array
        Unit vectors, or zero for a degenerate surface.

    Notes
    -----
    A surface with less than 1e-12 m² is degenerate.

    The mean normal is the direction of the sum of all normals, each multiplied
    by the area of its triangle. The normals can cancel, so that the sum is
    almost zero, as in a closed box or in four walls around a block. The normal
    of the largest triangle then takes the place of the mean.

    A surface is non-planar if a triangle is turned by more than
    `coplanarity_tol_deg` and also has a corner further than
    `_OFF_PLANE_TOLERANCE_M` from the plane. The plane goes through the centroid
    of the surface. A slightly curved surface can therefore pass.

    If the normals cancel in a flat surface, it consists of triangles that lie
    on each other and face opposite sides. It is overlapping. An example is a
    panel that the file holds twice. This assumes that neighbouring triangles
    face the same side, as `load_mesh` makes them.

    Triangles with less than 1e-12 of the area of the largest are ignored,
    because they have no reliable normal.
    """
    triangles = np.asarray(triangles, dtype=float)
    surface_of_face = np.asarray(surface_of_face, dtype=np.int64)
    order = np.argsort(surface_of_face, kind="stable")
    triangles, surface = triangles[order], surface_of_face[order]
    starts = np.searchsorted(surface, np.arange(surface_count))
    cross = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    doubled = np.linalg.norm(cross, axis=1)
    largest = np.maximum.reduceat(doubled, starts)
    real = doubled > 1e-12 * np.maximum(largest, 1e-30)[surface]
    area = np.where(real, doubled / 2.0, 0.0)
    normals = np.where(real[:, None], cross / np.where(real, doubled, 1.0)[:, None], 0.0)
    summed = np.add.reduceat(normals * area[:, None], starts)
    length = np.linalg.norm(summed, axis=1)
    total_area = np.add.reduceat(area, starts)
    degenerate = total_area < 1e-12
    cancelled = ~degenerate & (length < 1e-6 * total_area)
    unit = ~degenerate & ~cancelled
    mean = np.where(unit[:, None], summed / np.where(unit, length, 1.0)[:, None], 0.0)
    if cancelled.any():
        by_area = np.lexsort((doubled, surface))  # the largest of each surface is last
        largest_triangle = by_area[np.append(starts[1:], len(surface)) - 1]
        mean[cancelled] = normals[largest_triangle[cancelled]]
    cosines = np.clip(np.einsum("ij,ij->i", normals, mean[surface]), -1.0, 1.0)
    off_normal = real & (np.degrees(np.arccos(cosines)) > coplanarity_tol_deg)
    centre = np.add.reduceat(triangles.mean(axis=1) * area[:, None], starts) / np.where(total_area > 0, total_area, 1.0)[:, None]
    off_plane = np.abs(np.einsum("ijk,ik->ij", triangles - centre[surface][:, None, :], mean[surface])).max(axis=1)
    furthest = np.maximum.reduceat(np.where(off_normal, off_plane, 0.0), starts)
    non_planar = ~degenerate & (furthest > _OFF_PLANE_TOLERANCE_M)
    reasons = ["degenerate" if d else "non-planar" if n else "overlapping" if c else None
               for d, n, c in zip(degenerate.tolist(), non_planar.tolist(), cancelled.tolist())]
    return reasons, mean


def _surfaces_without_outline(faces: np.ndarray, surface_of_face: np.ndarray, surface_count: int) -> np.ndarray:
    """Return which surfaces have triangles that overlap and give no outline.

    Parameters
    ----------
    faces : (T, 3) int array
        Numbers of the corners of the triangles.
    surface_of_face : (T,) int array
        Number of the surface of each triangle, from 0.
    surface_count : int

    Returns
    -------
    (S,) bool array

    Notes
    -----
    The outline and the holes consist of the edges that belong to one triangle
    only. They close if an even number of these edges meets at each vertex. This
    is always so if no edge belongs to more than two triangles. In a flat
    surface, three triangles on one edge overlap, and can leave open ends. If
    every edge belongs to two or more triangles, nothing is left of the outline.
    """
    faces = np.asarray(faces, dtype=np.int64)
    surface_of_face = np.asarray(surface_of_face, dtype=np.int64)
    vertex_count = int(faces.max()) + 1
    edges = np.sort(np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]), axis=1)
    _, first, edge = np.unique(edges[:, 0] * vertex_count + edges[:, 1], return_index=True, return_inverse=True)
    # Two surfaces can share an edge, so the edges are counted per surface.
    keys, counts = np.unique(np.tile(surface_of_face, 3) * len(first) + edge, return_counts=True)
    surface, edge = np.divmod(keys[counts == 1], len(first))
    ends, ends_count = np.unique((surface[:, None] * vertex_count + edges[first[edge]]).ravel(), return_counts=True)
    without = np.bincount(surface, minlength=surface_count) == 0
    without[ends[ends_count % 2 == 1] // vertex_count] = True
    return without


def _skip_reasons_and_normals(triangles: np.ndarray, faces: np.ndarray, surface_of_face: np.ndarray, surface_count: int,
                              coplanarity_tol_deg: float) -> tuple[list[str | None], np.ndarray]:
    """Return the result of `skip_reasons`, and the mean normals."""
    reasons, mean = _flatness_of_surfaces(triangles, surface_of_face, surface_count, coplanarity_tol_deg)
    without_outline = _surfaces_without_outline(faces, surface_of_face, surface_count)
    return [reason or ("overlapping" if without else None)
            for reason, without in zip(reasons, without_outline.tolist())], mean


def skip_reasons(triangles: np.ndarray, faces: np.ndarray, surface_of_face: np.ndarray, surface_count: int,
                 coplanarity_tol_deg: float = 5.0) -> list[str | None]:
    """Return why a run would leave out surfaces before it samples them.

    Parameters
    ----------
    triangles : (T, 3, 3) array
        Corners of the triangles.
    faces : (T, 3) int array
        Numbers of these corners. Triangles share an edge if the numbers agree.
    surface_of_face, surface_count, coplanarity_tol_deg
        See `_flatness_of_surfaces`.

    Returns
    -------
    list of str or None
        "degenerate": the surface has no area. "non-planar": it is not flat.
        "overlapping": triangles lie on each other, so the surface has no clear
        outline. None: it can be sampled. The reason "no samples" is known only
        after the sampling, so it is not given.
    """
    return _skip_reasons_and_normals(triangles, faces, surface_of_face, surface_count, coplanarity_tol_deg)[0]


def discretize_surface_with_normals(
    mesh: trimesh.Trimesh,
    sample_step: float = 1.0,
    coplanarity_tol_deg: float = 5.0,
    edge_taper: float = 0.0,
    skipped_surfaces: "SkippedSurfaces | None" = None,
) -> tuple[np.ndarray, np.ndarray, "AnalysisMesh | None", np.ndarray, list]:
    """Place test points on every flat surface of a mesh.

    Surfaces that cannot be sampled are left out, and reported with the issue
    `test_surface_components_skipped`.

    Parameters
    ----------
    mesh : trimesh.Trimesh
        The surfaces. Each connected part is one surface.
    sample_step : float, default 1.0
        Spacing of the grid of test points.
    coplanarity_tol_deg : float, default 5.0
        See `_flatness_of_surfaces`.
    edge_taper : float, default 0.0
        Distance from the edges at which a point gets its full weight. With 0,
        all weights are 1.
    skipped_surfaces : SkippedSurfaces, optional
        Changed in place: gets the surfaces without test points.

    Returns
    -------
    points : (N, 3) float32 array
    normals : (N, 3) float32 array
        Unit vectors.
    analysis_mesh : AnalysisMesh or None
        None if there are no points.
    weights : (N,) float32 array
        From 0 to 1, see `sample_planar_surface`.
    taper_stats : list of dict
        One per sampled surface: its number (`component`), the number of points,
        and the mean and largest weight. `near_zero_fraction` is the share of
        points with a weight below 0.1. Empty if `edge_taper` is 0.

    Notes
    -----
    A surface narrower than about twice `edge_taper` has no point with full
    weight. The issue `edge_taper_excluded_component` reports it, because the
    surface is then protected only in part.
    """
    # By default, trimesh closes openings with 3 or 4 corners. A test surface
    # would lose its real holes.
    submeshes = mesh.split(only_watertight=False, repair=False)
    all_points, all_normals, all_weights = [], [], []
    all_quad_verts, all_quad_faces = [], []
    vertex_offset = 0
    taper_stats: list = []
    skipped = {"degenerate": [], "non-planar": [], "overlapping": [], "no samples": []}

    def skip(reason: str, index: int, surface: trimesh.Trimesh) -> None:
        skipped[reason].append(index)
        if skipped_surfaces is not None:
            skipped_surfaces.surfaces.append({"reason": reason, "triangles": np.asarray(surface.triangles)})

    if skipped_surfaces is not None:
        skipped_surfaces.surface_count = len(submeshes)
    for component_index, submesh in enumerate(submeshes):
        (reason,), (mean_normal,) = _skip_reasons_and_normals(
            submesh.triangles, submesh.faces, np.zeros(len(submesh.faces), dtype=np.int64), 1, coplanarity_tol_deg)
        if reason is not None:
            skip(reason, component_index, submesh)
            continue

        pts3d, nrm3d, qv, qf, wts = sample_planar_surface(
            submesh, sample_step, edge_taper=edge_taper
        )

        if pts3d.size == 0:
            skip("no samples", component_index, submesh)
            continue

        if edge_taper > 0.0:
            max_w = float(wts.max())
            taper_stats.append({
                "component": component_index,
                "points": int(wts.size),
                "mean_weight": round(float(wts.mean()), 4),
                "max_weight": round(max_w, 4),
                "near_zero_fraction": round(float((wts < 0.1).mean()), 4),
            })
            if max_w < 0.999:
                report_issue(
                    "edge_taper_excluded_component",
                    f"edge_taper={edge_taper:g} m: test-surface component "
                    f"{component_index} never reaches full weight "
                    f"(max {max_w:.2f}); it is narrower than ~2x edge_taper "
                    f"and is partially or wholly excluded from the protected "
                    f"program.",
                )

        if np.dot(mean_normal, nrm3d[0]) < 0:
            nrm3d = -nrm3d

        all_points.append(pts3d)
        all_normals.append(nrm3d)
        all_weights.append(wts)

        if qf.size > 0:
            all_quad_verts.append(qv)
            all_quad_faces.append(qf + vertex_offset)
            vertex_offset += qv.shape[0]

    problems = [f"{len(idx)} {why} (components {idx[:10]}{'...' if len(idx) > 10 else ''})"
                for why, idx in skipped.items() if idx]
    if problems:
        counts = f"{', '.join(problems)} of {len(submeshes)}"
        report_issue(
            "test_surface_components_skipped",
            f"Test surface: {counts} components "
            f"were skipped and are not protected. Each panel must be a single "
            f"flat face (coplanarity tolerance {coplanarity_tol_deg:g} deg); "
            f"explode polysurfaces into planar faces, and remove triangles that lie on each other.",
            counts=counts,
        )

    if not all_points:
        return (np.empty((0, 3), dtype=np.float32),
                np.empty((0, 3), dtype=np.float32), None,
                np.empty((0,), dtype=np.float32), taper_stats)

    points = np.vstack(all_points).astype(np.float32)
    normals = np.vstack(all_normals).astype(np.float32)
    weights = np.concatenate(all_weights).astype(np.float32)

    analysis_mesh = None
    if all_quad_verts:
        analysis_mesh = AnalysisMesh(
            np.vstack(all_quad_verts),
            np.vstack(all_quad_faces),
        )

    return points, normals, analysis_mesh, weights, taper_stats
