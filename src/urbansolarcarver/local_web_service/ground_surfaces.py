"""Test surfaces that the user draws on flat ground, such as a garden.

Such a surface is horizontal and faces up. It is stored as a mesh file, like any
other surface set. A change of the context or the maximum volume does not change
it.
"""
from __future__ import annotations

import numpy as np
import shapely
import trimesh
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient

from .api_models import GroundOutline, ProjectJson
from .project_names import ProjectError

GROUND_PREFIX = "ground_"
# In m², also for a hole. The same as for a site (`MIN_SITE_AREA`).
MIN_AREA = 1.0
# Largest difference in elevation from the first corner, in metres.
SAME_LEVEL = 0.001


def _refused(reason: str) -> ProjectError:
    """Return the error for an outline that is not allowed."""
    return ProjectError(f"Not saved: {reason}.", status_code=422)


def _ring_polygon(points: list[list[float]]) -> Polygon:
    """Return the area in plan inside a closed line, given by its corners."""
    return Polygon([(x, y) for x, y, _ in points])


def checked_polygon(outline: GroundOutline) -> tuple[Polygon, float]:
    """Return the area of an outline in plan, and its elevation.

    The area is a Polygon without the holes. The elevation is that of the first
    corner. The rules for the shape are those for a site (see `check_site`). All
    corners, also those of the holes, must have the same elevation within
    `SAME_LEVEL`.

    Raises
    ------
    ProjectError
        With status 422 if the outline is not allowed. The message says why.
    """
    every = [*outline.points, *(point for hole in outline.holes for point in hole)]
    z = float(outline.points[0][2])
    if any(abs(point[2] - z) > SAME_LEVEL for point in every):
        raise _refused("a ground surface is flat: its vertices need one elevation")
    shell = _ring_polygon(outline.points)
    if not shell.is_valid:
        raise _refused("the outline crosses itself")
    holes = [_ring_polygon(hole) for hole in outline.holes]
    for number, hole in enumerate(holes, start=1):
        if not hole.is_valid:
            raise _refused(f"hole {number} crosses itself")
        if hole.area < MIN_AREA:
            raise _refused(f"hole {number}'s area is {hole.area:.2f} m², less than 1 m²")
        if not shell.contains(hole) or shell.exterior.intersects(hole.exterior):
            raise _refused(f"hole {number} is not strictly inside the outline")
    for first in range(len(holes)):
        for second in range(first + 1, len(holes)):
            if holes[first].intersects(holes[second]):
                raise _refused(f"hole {first + 1} and hole {second + 1} touch or cross")
    polygon = Polygon(shell.exterior.coords, [hole.exterior.coords for hole in holes])
    if polygon.area < MIN_AREA:
        raise _refused(f"the surface's area is {polygon.area:.2f} m², less than 1 m²")
    return polygon, z


def ground_mesh(outline: GroundOutline) -> trimesh.Trimesh:
    """Return the mesh of a surface drawn on the ground.

    The area without the holes is divided into triangles by a constrained
    Delaunay triangulation. It keeps the edges of the outline and the holes, and
    avoids narrow triangles where it can. All triangles lie at the elevation of
    the first corner.

    Raises
    ------
    ProjectError
        As in `checked_polygon`.
    """
    polygon, z = checked_polygon(outline)
    vertices, faces, index = [], [], {}

    def vertex(x: float, y: float) -> int:
        key = (round(x, 6), round(y, 6))
        if key not in index:
            index[key] = len(vertices)
            vertices.append([x, y, z])
        return index[key]

    for triangle in shapely.constrained_delaunay_triangles(orient(polygon, 1.0)).geoms:
        # Counterclockwise seen from above, so that the triangle faces up.
        a, b, c = np.asarray(orient(triangle, 1.0).exterior.coords)[:3]
        faces.append([vertex(*a), vertex(*b), vertex(*c)])
    return trimesh.Trimesh(vertices=np.asarray(vertices), faces=np.asarray(faces), process=True)


def next_ground_file_name(recorded_names) -> str:
    """Return a free file name for a new surface.

    The names are ground_1.ply, ground_2.ply and so on.
    Names that differ only in upper and lower case count as the same.
    """
    taken = {name.lower() for name in recorded_names}
    number = 1
    while f"{GROUND_PREFIX}{number}.ply" in taken:
        number += 1
    return f"{GROUND_PREFIX}{number}.ply"


def next_ground_name(project_json: ProjectJson) -> str:
    """Return a free name for a new surface set.

    The names are "Ground 1", "Ground 2" and so on. A name is free if the app
    shows no other surface set under it.
    """
    from .picked_surfaces import shown_name
    from .test_surfaces import ROLE
    shown = {shown_name(file_name, project_json.surface_sets.get(file_name)).lower() for file_name in project_json.input_files.get(ROLE, {})}
    number = 1
    while f"ground {number}" in shown:
        number += 1
    return f"Ground {number}"
