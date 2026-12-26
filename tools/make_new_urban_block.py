"""Write the files of the example "New urban block" from a model of a Greek neighborhood drawn for this project.

    .venv/Scripts/python.exe tools/make_new_urban_block.py <neighborhood.obj>

The example is anonymous: this script does not name the place, and the model it reads is kept with the project's notes. The model
has the buildings as closed blocks around a large open ground, all at one small angle to the axes.

What is changed: the scene is turned so the buildings stand square to the axes, moved so the new block is at the origin, and each
building is drawn 2 cm smaller so that neighbors stay separate closed bodies. Sidewalks are added, thin slabs around the buildings
and around the new block, so the streets between them show in the 3D view.

The test surfaces are the facades and roofs of the buildings around, and the rear facades of the block's own buildings, which outline
its courtyard. The plots themselves are not in the files: examples.json draws them as sites (drawn_sites) with a height limit and a
coverage each (site_rules), which plots() below repeats. The numbers are in the turned frame, in meters from the block's middle, with
+y to the north.
"""

import sys
from pathlib import Path

import networkx as nx
import numpy as np
import shapely
import shapely.affinity
import shapely.ops
import trimesh
from shapely.geometry import MultiPoint, Polygon, box

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "examples/test_inputs/new_urban_block"                       # the example's files
PACKAGED = ROOT / "src/urbansolarcarver/example_projects/new_urban_block"    # their copy in the package

BUILDINGS_ANGLE_DEG = 1.3           # how far the model's buildings are turned from the axes, counterclockwise
MIDDLE = (24.0, -12.8)              # the block's middle in the turned model
BLOCK = box(-66, -30, 66, 30)
SIDEWALK_M = 2.5                    # from a building line to the kerb
SIDEWALK_HEIGHT_M = 0.12
INSET_M = 0.02                      # each building is drawn this much smaller, and stands this far from the slab around it
CORNER_M = 0.3                      # and stops this far from its corners, where the next building may touch it
SURFACE_OFFSET_M = 0.05             # a protected facade stands this far off its building
PROTECTED_WITHIN_M = 36.0           # the protected facades and roofs are of the buildings at most this far from the block
# The block's plots: where their party walls stand (x), the rear building line of each (y) and its height limit
NORTH_LINES, NORTH_REAR, NORTH_HEIGHTS = (-66, -39, -21, 3, 18, 39, 66), (12, 12, 15, 12, 15, 12), (19, 22, 19, 16, 13, 22)
SOUTH_LINES, SOUTH_REAR, SOUTH_HEIGHTS = (-66, -42, -27, 0, 21, 39, 66), (-12, -12, -15, -12, -15, -12), (16, 19, 16, 13, 19, 19)
COURTYARD_X = (-48, 48)
# The ground of the blocks around, building line to building line: x from, y from, x to, y to. The streets are what is left between
BLOCKS_AROUND = {
    "west": (-160, -141, -82.2, 46),
    "north west": (-160, 55, -76.1, 104),
    "north": (-68, 46.0, 69, 105),
    "far north": (-68, 113.0, 69, 152),
    "east": (81.5, -34, 131, 134),
    "south": (-68, -141, 118, -48.1),
}


def buildings(model: Path) -> list[tuple[Polygon, float]]:
    """The outline and height of every closed body of the model, square to the axes and about the block's middle."""
    corners, triangles = [], []
    for line in model.read_text(encoding="utf-8", errors="replace").splitlines():
        words = line.split()
        if words[:1] == ["v"]:
            corners.append([float(value) for value in words[1:4]])
        elif words[:1] == ["f"]:
            face = [int(word.split("/")[0]) - 1 for word in words[1:]]
            triangles += [[face[0], face[i], face[i + 1]] for i in range(1, len(face) - 1)]
    mesh = trimesh.Trimesh(corners, triangles, process=False)
    mesh.merge_vertices()
    turn = np.radians(-BUILDINGS_ANGLE_DEG)
    x, y = mesh.vertices[:, 0], mesh.vertices[:, 1]
    plan = np.column_stack([x * np.cos(turn) - y * np.sin(turn), x * np.sin(turn) + y * np.cos(turn)]) - MIDDLE
    bodies = nx.Graph()
    bodies.add_nodes_from(range(len(mesh.faces)))
    bodies.add_edges_from(mesh.face_adjacency)
    found = []
    for faces in nx.connected_components(bodies):
        faces = mesh.faces[sorted(faces)]
        level = [face for face in faces if np.ptp(mesh.vertices[face][:, 2]) < 1e-3 and mesh.vertices[face][0, 2] > 0.5]
        outline = shapely.union_all([Polygon(plan[face]).buffer(0.001, join_style="mitre") for face in level]) if level else MultiPoint(plan[np.unique(faces)]).convex_hull
        assert outline.geom_type == "Polygon"
        found.append((Polygon(outline.exterior).simplify(0.02), float(mesh.vertices[np.unique(faces), 2].max())))
    return found


def upright(start, end, bottom: float, top: float) -> list:
    """The two triangles of a wall from *start* to *end* in plan, which faces the right of that direction (from west to east: south)."""
    a, b, c, d = (*start, bottom), (*end, bottom), (*end, top), (*start, top)
    return [[a, b, c], [a, c, d]]


def facing(start, end, toward) -> tuple:
    """The wall from *start* to *end*, set 5 cm off toward the point *toward*, cut back at both ends, and drawn so it faces that way."""
    start, end, toward = np.array(start, float), np.array(end, float), np.array(toward, float)
    along = (end - start) / np.linalg.norm(end - start)
    normal = np.array([along[1], -along[0]])
    if normal @ (toward - start) < 0:
        start, end, along, normal = end, start, -along, -normal
    return start + along * CORNER_M + normal * SURFACE_OFFSET_M, end - along * CORNER_M + normal * SURFACE_OFFSET_M


def edges(outline: Polygon):
    corners = list(outline.exterior.coords)
    return zip(corners[:-1], corners[1:])


def surface(panels: list) -> trimesh.Trimesh:
    points = np.array(panels).reshape(-1, 3)
    return trimesh.Trimesh(points, np.arange(len(points)).reshape(-1, 3), process=False)


def facades_toward_the_block(outlines: list[tuple[Polygon, float]]) -> trimesh.Trimesh:
    """The walls that face the block, from the sidewalk up, of the buildings across the streets and across the corners: a wall counts
    when it faces the block's nearest point within 60 degrees."""
    panels, count = [], 0
    for outline, height in outlines:
        if outline.distance(BLOCK) > PROTECTED_WITHIN_M:
            continue
        count += 1
        on_the_building, on_the_block = (np.array(point.coords[0]) for point in shapely.ops.nearest_points(outline, BLOCK))
        toward = (on_the_block - on_the_building) / np.linalg.norm(on_the_block - on_the_building)
        middle = np.array(outline.centroid.coords[0])
        for start, end in edges(outline):
            away = (np.array(start) + end) / 2 * 2 - middle       # a point in front of the wall, outside the building
            a, b = facing(start, end, away)
            normal = np.array([(b - a)[1], -(b - a)[0]]) / np.linalg.norm(b - a)
            if normal @ toward > 0.5:
                panels += upright(a, b, SIDEWALK_HEIGHT_M + 0.05, height)
    print(f"facades of {count} buildings")
    return surface(panels)


def roofs_around_the_block(outlines: list[tuple[Polygon, float]]) -> trimesh.Trimesh:
    """The flat roofs of the buildings around, 5 cm up."""
    panels, count = [], 0
    for outline, height in outlines:
        if outline.distance(BLOCK) <= PROTECTED_WITHIN_M:
            count += 1
            a, b, c, d = [(x, y, height + SURFACE_OFFSET_M) for x, y in shapely.geometry.polygon.orient(outline.buffer(-CORNER_M, join_style="mitre")).exterior.coords[:-1]]
            panels += [[a, b, c], [a, c, d]]
    print(f"roofs of {count} buildings")
    return surface(panels)


def courtyard() -> Polygon:
    """The open ground that the rear building lines of the plots are meant to leave in the middle."""
    west, east = COURTYARD_X
    return shapely.union_all([box(max(x0, west), 0, min(x1, east), rear) for x0, x1, rear in zip(NORTH_LINES[:-1], NORTH_LINES[1:], NORTH_REAR)]
                             + [box(max(x0, west), rear, min(x1, east), 0) for x0, x1, rear in zip(SOUTH_LINES[:-1], SOUTH_LINES[1:], SOUTH_REAR)])


def plots() -> dict[str, tuple[Polygon, float]]:
    """The outline and height limit of each plot, by name: a row along the north street and one along the south street, back to back."""
    return {f"{row} {i}": (box(x0, min(0, edge), x1, max(0, edge)), top)
            for row, edge, lines, tops in (("North", 30, NORTH_LINES, NORTH_HEIGHTS), ("South", -30, SOUTH_LINES, SOUTH_HEIGHTS))
            for i, (x0, x1, top) in enumerate(zip(lines[:-1], lines[1:], tops), start=1)}


def facades_to_the_courtyard() -> trimesh.Trimesh:
    """The rear facades of the block's own buildings, each up to its plot's height limit; the short returns between neighbors of
    unequal depth are left out."""
    yard, panels = courtyard(), []
    for plot, top in plots().values():
        rear = plot.difference(yard).boundary.intersection(yard.boundary)
        for line in (line for line in getattr(rear, "geoms", [rear]) if line.length):
            for start, end in zip(line.coords[:-1], line.coords[1:]):
                if np.hypot(end[0] - start[0], end[1] - start[1]) > 4:
                    middle = (np.array(start) + end) / 2
                    side = np.array([-(end[1] - start[1]), end[0] - start[0]]) * 0.01
                    toward = middle + side if yard.contains(shapely.Point(middle + side)) else middle - side
                    panels += upright(*facing(start, end, toward), 0.2, top)
    return surface(panels)


def main(model: Path) -> None:
    outlines = buildings(model)
    ground = {name: box(*bounds) for name, bounds in BLOCKS_AROUND.items()}
    for outline, _ in outlines:
        assert any(plot.buffer(0.1).contains(outline) for plot in ground.values()), f"a building stands in a street: {outline.bounds}"
    bodies = [trimesh.creation.extrude_polygon(outline.buffer(-INSET_M, join_style="mitre"), height) for outline, height in outlines]
    built = shapely.union_all([outline.buffer(INSET_M, join_style="mitre") for outline, _ in outlines])
    slabs = [plot.buffer(SIDEWALK_M, join_style="mitre").difference(built) for plot in ground.values()]
    slabs.append(BLOCK.buffer(SIDEWALK_M, join_style="mitre").difference(BLOCK.buffer(INSET_M, join_style="mitre")))
    for slab in slabs:
        bodies += [trimesh.creation.extrude_polygon(part, SIDEWALK_HEIGHT_M) for part in getattr(slab, "geoms", [slab]) if part.area > 0.5]
    assert all(body.is_watertight for body in bodies)
    for name, plot in ground.items():
        if name in ("west", "north", "east", "south"):
            print(f"street to the {name}: {plot.distance(BLOCK):.1f} m between building lines")
    files = {"neighbors.ply": trimesh.util.concatenate(bodies), "facades_around_the_block.ply": facades_toward_the_block(outlines),
             "roofs_around_the_block.ply": roofs_around_the_block(outlines), "facades_to_the_courtyard.ply": facades_to_the_courtyard()}
    for folder in (SOURCE, PACKAGED):
        folder.mkdir(parents=True, exist_ok=True)
        for file_name, mesh in files.items():
            (folder / file_name).write_bytes(mesh.export(file_type="ply"))
    print(f"{len(outlines)} buildings, up to {max(height for _, height in outlines):.0f} m;",
          "; ".join(f"{file_name}: {len(mesh.faces)} faces, {mesh.area:.0f} m2" for file_name, mesh in files.items()))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
