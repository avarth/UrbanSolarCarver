"""Write the files of the example "Infill between apartment buildings".

The buildings come from a 3D model of a Greek neighbourhood that was drawn for
this project. Each building is a closed block. The example is anonymous, so this
script does not name the place or the model.

    .venv/Scripts/python.exe tools/make_apartment_infill.py <model> [<folder>]

The model is an OBJ file. Without a folder, the files are written to `SOURCE`
and `PACKAGED`.

The script moves the scene, so that the middle of the plot is the origin. It
then draws details on the apartment buildings around the plot:

- doors and windows on each storey above the ground floor, as test surfaces;
- balconies with a parapet, which shade the openings below them;
- a stairwell and rows of solar panels on the roofs. The panels are also test
  surfaces.

The storeys, bays and panels have typical sizes. They are not surveyed.

Notes
-----
Lengths are in metres, with x to the east and y to the north. The app draws the
plot from its outline in examples.json. `PLOT` must have the same outline.
"""

import sys
from pathlib import Path

import networkx as nx
import numpy as np
import shapely
import shapely.affinity
import shapely.ops
import trimesh
from shapely.geometry import LineString, MultiPoint, Polygon, box

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from urbansolarcarver.local_web_service.test_surfaces import write_joined_ply  # noqa: E402

# Folder of the example and of its copy in the package.
SOURCE = ROOT / "examples/test_inputs/apartment_infill"
PACKAGED = ROOT / "src/urbansolarcarver/example_projects/apartment_infill"

# Middle of the plot in the coordinates of the model.
MIDDLE = (49.4, 12.0)
PLOT = box(-12.5, -12.0, 12.5, 12.0)
# Each building is drawn this much smaller on all sides. Neighbours then do not
# touch and stay separate closed bodies.
INSET_M = 0.02
# Distance of an opening from its wall, and of the test surface of a solar panel
# from the panel.
OFF_THE_WALL_M = 0.03
# Only buildings up to this distance from the plot get details.
DETAILED_WITHIN_M = 45.0
# Only buildings of at least this height get details.
LOWEST_APARTMENTS_M = 10.0
# A wall has no openings if the plot is closer than this in front of it. Behind
# another building that is this close, only the storeys above its roof have
# openings.
BLIND_WITHIN_M = 4.0

# The height of the storeys above the ground floor is adjusted, so that a whole
# number of them fits into the building.
GROUND_FLOOR_M, STOREY_M = 4.0, 3.0
# Width of a bay, the part of a facade with one opening. It is adjusted to the
# length of the wall.
BAY_M = 3.6
# Width, height of the sill above the floor, and height of the opening.
DOOR, WINDOW = (2.0, 0.05, 2.1), (1.4, 0.9, 1.3)
BALCONY_DEPTH_M, SLAB_M, PARAPET_M, PARAPET_THICKNESS_M = 1.2, 0.18, 1.0, 0.1
# Width, depth and height.
STAIRWELL = (3.2, 4.4, 2.6)
PANEL_WIDTH_M, PANEL_LENGTH_M, PANEL_TILT_DEG, PANEL_GAP_M, ROW_SPACING_M = 1.13, 1.75, 30.0, 0.03, 3.4
# Smallest and largest number.
PANELS_IN_A_ROW = (6, 9)
ROOF_MARGIN_M = 1.6


def blocks(model: Path) -> list[tuple[trimesh.Trimesh, Polygon, float, bool]]:
    """Return the buildings of the model.

    Parameters
    ----------
    model : Path
        OBJ file with the buildings.

    Returns
    -------
    list of (trimesh.Trimesh, Polygon, float, bool)
        Mesh, outline in plan and height of each building, with the middle of
        the plot as origin. The last value is True if the building has vertical
        walls and one flat roof. The outline of any other building is the convex
        hull of its corners.
    """
    corners, triangles = [], []
    for line in model.read_text(encoding="utf-8", errors="replace").splitlines():
        words = line.split()
        if words[:1] == ["v"]:
            corners.append([float(value) for value in words[1:4]])
        elif words[:1] == ["f"]:
            face = [int(word.split("/")[0]) - 1 for word in words[1:]]
            triangles += [[face[0], face[i], face[i + 1]] for i in range(1, len(face) - 1)]
    mesh = trimesh.Trimesh(np.array(corners) - (*MIDDLE, 0), triangles, process=False)
    mesh.merge_vertices()
    adjacency = nx.Graph()
    adjacency.add_nodes_from(range(len(mesh.faces)))
    adjacency.add_edges_from(mesh.face_adjacency)
    found = []
    for faces in nx.connected_components(adjacency):
        body = mesh.submesh([sorted(faces)], append=True)
        top = float(body.vertices[:, 2].max())
        roof = [body.triangles[i][:, :2] for i in range(len(body.faces)) if (body.triangles[i][:, 2] > top - 1e-3).all()]
        walls = np.isin(np.round(body.vertices[:, 2], 3), (0.0, round(top, 3))).all()
        outline = (shapely.union_all([Polygon(triangle).buffer(0.001, join_style="mitre") for triangle in roof]) if roof and walls
                   else MultiPoint(body.vertices[:, :2]).convex_hull)
        found.append((body, Polygon(outline.exterior).simplify(0.02), top, bool(roof and walls)))
    return found


def smaller(body: trimesh.Trimesh, outline: Polygon, height: float, flat: bool) -> trimesh.Trimesh:
    """Return a building that is `INSET_M` smaller on all sides in plan."""
    if flat:
        return trimesh.creation.extrude_polygon(outline.buffer(-INSET_M, join_style="mitre"), height)
    body = body.copy()
    middle = body.bounds.mean(axis=0)
    size = np.ptp(body.bounds, axis=0)
    scale = np.array([1 - 2 * INSET_M / size[0], 1 - 2 * INSET_M / size[1], 1.0])
    body.vertices = (body.vertices - (middle[0], middle[1], 0)) * scale + (middle[0], middle[1], 0)
    body.fix_normals()
    return body


def panel(points) -> trimesh.Trimesh:
    """Return a flat surface with four corners.

    Seen from the side that the surface faces, the corners must be in
    counterclockwise order.
    """
    return trimesh.Trimesh(np.array(points, float), [[0, 1, 2], [0, 2, 3]], process=False)


class Wall:
    """Outer wall of a building, drawn in plan as a line.

    Attributes
    ----------
    start : (2,) array
        Left end, seen from outside.
    length : float
        Length in metres.
    along : (2,) array
        Unit vector from the left to the right end.
    normal : (2,) array
        Unit vector that points away from the building.
    """

    def __init__(self, start, end):
        self.start = np.array(start, float)
        self.length = float(np.hypot(*(np.array(end) - start)))
        self.along = (np.array(end) - start) / self.length
        self.normal = np.array([self.along[1], -self.along[0]])

    def at(self, right: float, out: float, up: float) -> tuple:
        """Return a point given by its position on the wall.

        It is `right` metres from the left end, `out` metres in front of the
        wall and `up` metres above the ground.
        """
        return (*(self.start + self.along * right + self.normal * out), up)

    def opening(self, middle: float, width: float, bottom: float, height: float) -> trimesh.Trimesh:
        """Return the surface of a door or window.

        `middle` is the distance of its middle from the left end of the wall.
        """
        left, right = middle - width / 2, middle + width / 2
        return panel([self.at(left, OFF_THE_WALL_M, bottom), self.at(right, OFF_THE_WALL_M, bottom),
                      self.at(right, OFF_THE_WALL_M, bottom + height), self.at(left, OFF_THE_WALL_M, bottom + height)])

    def balcony(self, left: float, right: float, floor: float) -> trimesh.Trimesh:
        """Return a balcony as one closed body.

        It is a slab with a parapet along its front. `left` and `right` are the
        distances of its ends from the left end of the wall. `floor` is the
        height of the top of the slab.
        """
        near, far = 0.0, BALCONY_DEPTH_M
        profile = Polygon([(near, -SLAB_M), (far, -SLAB_M), (far, PARAPET_M), (far - PARAPET_THICKNESS_M, PARAPET_M),
                           (far - PARAPET_THICKNESS_M, 0), (near, 0)])
        body = trimesh.creation.extrude_polygon(profile, right - left)
        # The profile lies in the plane of the first two axes.
        out, up, along = body.vertices.T
        body.vertices = [self.at(left + a, o, floor + u) for o, u, a in zip(out, up, along)]
        body.fix_normals()
        return body


def walls_of(outline: Polygon) -> list[Wall]:
    """Return the walls of a building from its outline."""
    corners = list(shapely.geometry.polygon.orient(outline).exterior.coords)
    return [Wall(start, end) for start, end in zip(corners[:-1], corners[1:])]


def blind_up_to(wall: Wall, others) -> float:
    """Return the height up to which a wall has no openings.

    This is the height of the tallest building that stands close in front of the
    middle half of the wall, or 0 if there is none. It is infinite if the plot
    is there. `others` has the outline and height of the other buildings.
    """
    strip = Polygon([wall.at(wall.length * share, out, 0)[:2] for share, out in ((0.25, 0.05), (0.75, 0.05), (0.75, BLIND_WITHIN_M), (0.25, BLIND_WITHIN_M))])
    return np.inf if strip.intersects(PLOT) else max((height for other, height in others if strip.intersects(other)), default=0.0)


def sees_the_plot(wall: Wall, outline: Polygon, others) -> bool:
    """Return whether a wall looks at the plot.

    This is so if a line from the wall to a corner of the plot is less than 60
    degrees from the normal of the wall and crosses no apartment building. Other
    buildings lower than `LOWEST_APARTMENTS_M` are ignored. The line starts at
    the middle of the wall or near one of its ends. The rear walls of the
    adjoining buildings therefore count too. A deeper building on the plot would
    shade them from the side.
    """
    for share in (0.15, 0.5, 0.85):
        here = np.array(wall.at(wall.length * share, 0.1, 0)[:2])
        for corner in PLOT.exterior.coords[:-1]:
            ahead = wall.normal @ (corner - here) / np.linalg.norm(corner - here)
            sight = LineString([here, corner])
            if ahead > 0.5 and not sight.intersects(outline) and not any(
                    sight.intersects(other) for other, height in others if height >= LOWEST_APARTMENTS_M):
                return True
    return False


def bays_with_balcony(count: int, building: int) -> list[bool]:
    """Return for each bay whether it has a balcony.

    Two bays with a balcony are followed by one with a window. The number
    `building` shifts this pattern, so that not all buildings are the same.
    """
    return [(bay + building) % 3 != 2 for bay in range(count)]


def detail_wall(wall: Wall, height: float, building: int, above: float) -> tuple[list, list]:
    """Return the openings and the balconies of a wall.

    Parameters
    ----------
    wall : Wall
        The wall.
    height : float
        Height of the building.
    building : int
        Number of the building (see `bays_with_balcony`).
    above : float
        Storeys with a floor below this height get no openings and balconies.
    """
    storeys = max(1, round((height - GROUND_FLOOR_M) / STOREY_M))
    storey = (height - GROUND_FLOOR_M) / storeys
    count = max(1, round((wall.length - 0.8) / BAY_M))
    bay = (wall.length - 0.8) / count
    balconies = bays_with_balcony(count, building)
    openings, bodies = [], []
    for n in range(storeys):
        floor = GROUND_FLOOR_M + n * storey
        if floor < above:
            continue
        for i, has_balcony in enumerate(balconies):
            width, sill, tall = DOOR if has_balcony else WINDOW
            openings.append(wall.opening(0.4 + (i + 0.5) * bay, width, floor + sill, tall))
        first = None
        for i, has_balcony in enumerate([*balconies, False]):
            if has_balcony and first is None:
                first = i
            elif not has_balcony and first is not None:
                bodies.append(wall.balcony(0.4 + first * bay + 0.25, 0.4 + i * bay - 0.25, floor))
                first = None
    return openings, bodies


def roof_of(outline: Polygon, height: float) -> tuple[list, list]:
    """Return the solar panels of a roof and the bodies on it.

    The bodies are a stairwell near the north edge and a thin slab under each
    row of panels. The panels face south. Both lists are empty if the stairwell
    does not fit on the roof.
    """
    west, south, east, north = outline.bounds
    middle = (west + east) / 2
    wide, deep, high = STAIRWELL
    stairwell = trimesh.creation.box(bounds=[[middle - wide / 2, north - ROOF_MARGIN_M - deep, height + INSET_M], [middle + wide / 2, north - ROOF_MARGIN_M, height + high]])
    if not outline.contains(box(*stairwell.bounds[[0, 0, 1, 1], [0, 1, 0, 1]])):
        return [], []
    bodies, panels = [stairwell], []
    in_a_row = min(PANELS_IN_A_ROW[1], int((east - west - 2 * ROOF_MARGIN_M) / PANEL_WIDTH_M))
    if in_a_row < PANELS_IN_A_ROW[0]:
        return [], bodies
    rise, run = np.sin(np.radians(PANEL_TILT_DEG)) * PANEL_LENGTH_M, np.cos(np.radians(PANEL_TILT_DEG)) * PANEL_LENGTH_M
    up = np.array([0, -np.sin(np.radians(PANEL_TILT_DEG)), np.cos(np.radians(PANEL_TILT_DEG))])
    left, y, low = middle - in_a_row * PANEL_WIDTH_M / 2, south + ROOF_MARGIN_M, height + 0.35
    while y + run < north - ROOF_MARGIN_M - deep - 0.8:
        right = left + in_a_row * PANEL_WIDTH_M
        # On an L-shaped building, some rows do not fit on the roof.
        if not outline.contains(box(left - 0.5, y - 0.5, right + 0.5, y + run + 0.5)):
            y += ROW_SPACING_M
            continue
        lower = np.array([[left, y, low], [right, y, low], [right, y + run, low + rise], [left, y + run, low + rise]])
        bodies.append(trimesh.convex.convex_hull(np.vstack([lower, lower - up * 0.05])))
        for i in range(in_a_row):
            x0, x1 = left + i * PANEL_WIDTH_M + PANEL_GAP_M / 2, left + (i + 1) * PANEL_WIDTH_M - PANEL_GAP_M / 2
            panels.append(panel(np.array([[x0, y, low], [x1, y, low], [x1, y + run, low + rise], [x0, y + run, low + rise]]) + up * OFF_THE_WALL_M))
        y += ROW_SPACING_M
    return panels, bodies


def main(model: Path, folders) -> None:
    """Write the files of the example.

    Raises
    ------
    AssertionError
        If a building of the model stands on the plot.
    """
    found = blocks(model)
    outlines = [outline for _, outline, _, _ in found]
    assert not any(outline.intersects(PLOT) for outline in outlines), "a building stands on the plot"
    bodies, across_the_street, to_the_rear_and_sides, panels = [], [], [], []
    detailed = 0
    for number, (body, outline, height, flat) in enumerate(found):
        bodies.append(smaller(body, outline, height, flat))
        if not flat or height < LOWEST_APARTMENTS_M or outline.distance(PLOT) > DETAILED_WITHIN_M:
            continue
        detailed += 1
        others = [(other, top) for _, other, top, _ in found if other is not outline]
        for wall in walls_of(outline):
            above = blind_up_to(wall, others)
            sees = sees_the_plot(wall, outline, others)
            # A wall that does not look at the plot gets balconies if its
            # building adjoins the plot. It never gets openings.
            if wall.length < 5 or above >= height - STOREY_M or not (sees or outline.distance(PLOT) < 0.5):
                continue
            openings, balconies = detail_wall(wall, height, number, above)
            bodies += balconies
            if sees:
                (across_the_street if outline.centroid.y < PLOT.bounds[1] else to_the_rear_and_sides).extend(openings)
        roof_panels, roof_bodies = roof_of(outline, height)
        bodies += roof_bodies
        # A building on the plot can shade a roof to its south only early and
        # late on days in spring and summer, when the sun is north of east or
        # west. The panels there are not test surfaces.
        if outline.centroid.y > PLOT.bounds[1]:
            panels += roof_panels
    assert all(body.is_watertight for body in bodies)
    surfaces = {"windows_across_the_street.ply": across_the_street, "windows_to_the_rear_and_sides.ply": to_the_rear_and_sides, "pv_panels.ply": panels}
    for folder in folders:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "neighbors.ply").write_bytes(trimesh.util.concatenate(bodies).export(file_type="ply"))
        for file_name, parts in surfaces.items():
            write_joined_ply(parts, folder / file_name)
    print(f"{len(found)} buildings, {detailed} of them in detail, {len(bodies)} bodies;",
          "; ".join(f"{name}: {len(parts)} pieces, {sum(part.area for part in parts):.0f} m2" for name, parts in surfaces.items()))


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    main(Path(sys.argv[1]), [Path(sys.argv[2])] if len(sys.argv) == 3 else [SOURCE, PACKAGED])
