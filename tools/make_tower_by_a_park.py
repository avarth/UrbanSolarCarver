"""Write the files of the example "Tower beside a park".

The buildings are real ones from PLATEAU, the open 3D city models of Japan, by
the Ministry of Land, Infrastructure, Transport and Tourism
(https://www.mlit.go.jp/plateau/). They are used under its site policy
(https://www.mlit.go.jp/plateau/site-policy/) and the Public Data License 1.0
(https://www.digital.go.jp/resources/open_data/public_data_license_v1.0).

The example is anonymous, so this script does not name the place. The user gives
the area to download, and the point and angle that place the scene. These
numbers are not in the repository. They are kept with the project's notes.

    .venv/Scripts/python.exe tools/make_tower_by_a_park.py fetch
        <folder> <min lon>,<min lat>,<max lon>,<max lat>

downloads the files with the buildings of an area to <folder> (about 110 MB).

    .venv/Scripts/python.exe tools/make_tower_by_a_park.py build
        <folder> <centre lat> <centre lon> <angle in degrees>

writes the files of the example to `SOURCE` and `PACKAGED`.

Notes
-----
The scene is changed compared with PLATEAU:

- It is turned around the centre, which becomes the origin.
- All buildings stand on level ground at z = 0.
- Each building is about 2 cm smaller, so that neighbours stay separate closed
  bodies.
- The two sheds on the vacant block are left out, and so are small and distant
  buildings.
- Names and other data of the buildings are left out.

A building has the shape of its roof (level of detail 2) if the data have it as
a closed body. Otherwise it is a block with the height of the building (level
1).

Some surfaces are not in the data. The site is drawn on the vacant block. The
park is drawn in the app, from its outline in examples.json. The far sides of
the four streets follow from `STREET_WIDTH_M`.

Lengths are in metres. The angle must turn the scene so that the long side of
the vacant block runs along y. This turns the real north too. The example
ignores that and takes y as north.
"""

import json
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import mapbox_earcut
import numpy as np
import trimesh
from shapely.geometry import box

ROOT = Path(__file__).resolve().parents[1]
# Folder of the example and of its copy in the package.
SOURCE = ROOT / "examples/test_inputs/tower_by_a_park"
PACKAGED = ROOT / "src/urbansolarcarver/example_projects/tower_by_a_park"
API = "https://api.plateauview.mlit.go.jp/datacatalog/citygml/r:"
BLDG, GML = "{http://www.opengis.net/citygml/building/2.0}", "{http://www.opengis.net/gml}"

# Buildings are kept if the x and y of their middle are at most this far from
# the middle of the block.
SCENE_M = 330.0
# The vacant block: smallest and largest x, then smallest and largest y.
BLOCK = (-58.0, 58.0, -88.0, 88.0)
# The site, 6 m inside the outline of the block.
PLOT = (-52.0, 52.0, -82.0, 82.0)
PLOT_HEIGHT_M = 150.0
# Distance from the outline of the block to the far side of each street. The
# widths were measured on the road polygons of PLATEAU. The east street is drawn
# 2 m narrower than measured, because a building reaches into it.
STREET_WIDTH_M = {"north": 19.0, "east": 40.0, "south": 31.0, "west": 33.0}
# The far side of a street is drawn this much closer to the block.
STREET_INSET_M = 0.5
# Buildings up to this distance from the block have their walls toward it
# protected.
AROUND_M = 90.0
# Such a wall faces the block if the cosine between its normal and the direction
# to the nearest point of the block is above this.
AROUND_FACING = 0.3
# The far side of a street is a vertical strip of this height. The Angle rule
# draws its plane from the lower edge of the strip.
STRIP_HEIGHT_M = 3.0
# Height of the lower edge of the strips above the ground.
GROUND_M = 0.1
# Two towers keep their view from the facades toward the plot. Each has a point
# inside the tower and the direction that these facades face.
TOWERS = (((144.0, 47.0), (-1.0, 0.0)), ((36.0, 175.0), (0.0, -1.0)))
# A building is left out if both its area and its height are smaller than this.
# The area is that of the rectangle around it, parallel to x and y.
SMALL_AREA_M2, SMALL_HEIGHT_M = 60.0, 4.0
CONTEXT_INSET_M = 0.02
# Distance of a protected wall from its building.
SURFACE_OFFSET_M = 0.05
# A wall faces a direction if the cosine between it and the normal of the wall
# is above this.
FACING = 0.5
# Length of one degree of latitude at the place, in metres.
LAT_M = 110_940.0


def fetch(folder: Path, lon_lat_box: str) -> None:
    """Download the files with the buildings of an area.

    The service lists the data by city and year. Only the newest entry is taken,
    so the area must lie in one city. `lon_lat_box` has the smallest longitude
    and latitude, then the largest.
    """
    with urllib.request.urlopen(API + lon_lat_box, timeout=120) as response:
        cities = json.loads(response.read())["cities"]
    folder.mkdir(parents=True, exist_ok=True)
    for tile in max(cities, key=lambda city: city["year"])["files"]["bldg"]:
        target = folder / tile["url"].rsplit("/", 1)[1]
        request = urllib.request.Request(tile["url"], headers={"Accept-Encoding": "identity"})
        with urllib.request.urlopen(request, timeout=600) as response:
            target.write_bytes(response.read())
        print(f"wrote {target.name}: {target.stat().st_size / 1e6:.1f} MB")


def _rings(polygon: ET.Element) -> list[np.ndarray]:
    """Return the outline of a gml:Polygon and its holes.

    Each is an (N, 3) array of latitude, longitude and height. The last point,
    which repeats the first, is left out.
    """
    rings = []
    for ring in [polygon.find(GML + "exterior"), *polygon.findall(GML + "interior")]:
        values = np.array(ring.find(".//" + GML + "posList").text.split(), dtype=float).reshape(-1, 3)
        rings.append(values[:-1])
    return rings


def _units(tile: Path):
    """Yield the surfaces of each building in a file of PLATEAU.

    If a building is divided into parts, each part is given on its own.

    Yields
    ------
    level_2, level_1 : list of polygons
        Surfaces at the two levels of detail, each as in `_rings`. A list is
        empty if the data do not have that level.
    """
    for _, element in ET.iterparse(tile, events=("end",)):
        if element.tag != BLDG + "Building":
            continue
        parts = [part for holder in element.findall(BLDG + "consistsOfBuildingPart") for part in holder]
        for unit in parts or [element]:
            level_2 = [_rings(polygon) for bounded in unit.findall(BLDG + "boundedBy")
                       for multi in bounded.iter(BLDG + "lod2MultiSurface") for polygon in multi.iter(GML + "Polygon")]
            solid = unit.find(BLDG + "lod1Solid")
            level_1 = [_rings(polygon) for polygon in solid.iter(GML + "Polygon")] if solid is not None else []
            if level_1 or level_2:
                yield level_2, level_1
        element.clear()


def _triangles(rings: list[np.ndarray]) -> np.ndarray | None:
    """Return a flat polygon as triangles, or None if it has no area.

    Parameters
    ----------
    rings : list of (N, 3) array
        Corners of the outline, followed by those of each hole.

    Returns
    -------
    (T, 3, 3) array or None
        Corners of each triangle.

    Notes
    -----
    The polygon is projected onto its own plane and divided there. The normal of
    this plane is a sum over the edges of the outline (Newell's method):

        normal_x = sum((y1 - y2) * (z1 + z2))

    Here 1 and 2 are the ends of an edge. The other two components follow by
    exchanging x, y and z in turn.
    """
    outer, following = rings[0], np.roll(rings[0], -1, axis=0)
    normal = np.array([((outer[:, 1] - following[:, 1]) * (outer[:, 2] + following[:, 2])).sum(),
                       ((outer[:, 2] - following[:, 2]) * (outer[:, 0] + following[:, 0])).sum(),
                       ((outer[:, 0] - following[:, 0]) * (outer[:, 1] + following[:, 1])).sum()])
    if np.linalg.norm(normal) < 1e-9:
        return None
    normal /= np.linalg.norm(normal)
    u = np.cross(normal, [1.0, 0.0, 0.0] if abs(normal[0]) < 0.9 else [0.0, 1.0, 0.0])
    u /= np.linalg.norm(u)
    points = np.vstack(rings)
    flat = np.column_stack([points @ u, points @ np.cross(normal, u)])
    corners = mapbox_earcut.triangulate_float64(flat, np.cumsum([len(ring) for ring in rings]).astype(np.uint32))
    return points[corners.reshape(-1, 3)] if len(corners) else None


def _body(polygons: list[list[np.ndarray]]) -> trimesh.Trimesh | None:
    """Return polygons as one closed body that stands on z = 0.

    The body is made slightly smaller, towards its middle. The result is None if
    the polygons do not form a closed body.
    """
    found = [triangles for rings in polygons if (triangles := _triangles(rings)) is not None]
    if not found:
        return None
    points = np.vstack(found).reshape(-1, 3)
    points[:, 2] -= points[:, 2].min()
    middle = (points[:, :2].min(axis=0) + points[:, :2].max(axis=0)) / 2
    half = max(np.ptp(points[:, 0]), np.ptp(points[:, 1])) / 2
    points[:, :2] = middle + (points[:, :2] - middle) * (1 - CONTEXT_INSET_M / max(half, 0.5))
    mesh = trimesh.Trimesh(points, np.arange(len(points)).reshape(-1, 3), process=True)
    mesh.update_faces(mesh.nondegenerate_faces())
    mesh.update_faces(mesh.unique_faces())
    mesh.remove_unreferenced_vertices()
    if not mesh.is_watertight or mesh.volume <= 0:
        return None
    return mesh


def build(folder: Path, lat: float, lon: float, angle_deg: float) -> None:
    """Write the files of the example.

    Parameters
    ----------
    folder : Path
        Folder with the files from `fetch`.
    lat, lon : float
        Point that becomes the origin, in degrees.
    angle_deg : float
        Angle of the x axis of the example, counterclockwise from east.

    Notes
    -----
    Near the origin, the Earth is treated as flat. A difference in longitude or
    latitude then is a distance in metres:

        east  = (longitude - lon) * 111320 * cos(lat)
        north = (latitude - lat) * 110940
    """
    angle, lon_m = np.radians(angle_deg), LAT_M * 111_320.0 / 110_940.0 * np.cos(np.radians(lat))
    to_x, to_y = np.array([np.cos(angle), np.sin(angle)]), np.array([-np.sin(angle), np.cos(angle)])

    def placed(ring: np.ndarray) -> np.ndarray:
        """Return points in the coordinates of the example."""
        east_north = np.column_stack([(ring[:, 1] - lon) * lon_m, (ring[:, 0] - lat) * LAT_M])
        return np.column_stack([east_north @ to_x, east_north @ to_y, ring[:, 2]])

    bodies, detailed, removed = [], 0, 0
    for tile in sorted(folder.glob("*_bldg_*.gml")):
        for level_2, level_1 in _units(tile):
            first = placed((level_2 or level_1)[0][0])[0]
            if abs(first[0]) > SCENE_M + 150 or abs(first[1]) > SCENE_M + 150:
                continue
            body = _body([[placed(ring) for ring in rings] for rings in level_2]) if level_2 else None
            detailed += body is not None
            if body is None and level_1:
                body = _body([[placed(ring) for ring in rings] for rings in level_1])
            if body is None:
                continue
            low, high = body.bounds
            middle = (low[:2] + high[:2]) / 2
            if max(abs(middle)) > SCENE_M:
                continue
            if BLOCK[0] < middle[0] < BLOCK[1] and BLOCK[2] < middle[1] < BLOCK[3]:
                removed += 1
                continue
            if (high[0] - low[0]) * (high[1] - low[1]) < SMALL_AREA_M2 and high[2] < SMALL_HEIGHT_M:
                continue
            bodies.append(body)
    context = trimesh.util.concatenate(bodies)

    max_volume = trimesh.creation.extrude_polygon(box(PLOT[0], PLOT[2], PLOT[1], PLOT[3]), PLOT_HEIGHT_M)

    def facade(inside: tuple[float, float], toward: tuple[float, float]) -> trimesh.Trimesh:
        """Return the walls of a tower that face a direction.

        The tower is the tallest building around the point `inside`.
        """
        holding = [b for b in bodies if (b.bounds[0][:2] < inside).all() and (b.bounds[1][:2] > inside).all()]
        return walls(max(holding, key=lambda b: b.bounds[1][2]), toward)

    def walls(body: trimesh.Trimesh, toward: tuple[float, float] | None) -> trimesh.Trimesh:
        """Return the walls of a building that face a direction.

        If `toward` is None, they are the walls that face the block. Parts of a
        wall that are inside another building are left out.
        """
        normals, triangles = body.face_normals, body.triangles
        if toward is None:
            middles = body.triangles_center[:, :2]
            to_block = np.clip(middles, [BLOCK[0], BLOCK[2]], [BLOCK[1], BLOCK[3]]) - middles
            facing = (normals[:, :2] * to_block).sum(axis=1) / np.maximum(np.linalg.norm(to_block, axis=1), 1e-9) > AROUND_FACING
        else:
            facing = normals[:, :2] @ np.array(toward) > FACING
        pick = (np.abs(normals[:, 2]) < 0.3) & facing & (body.area_faces > 1e-4)
        moved = triangles[pick] + normals[pick][:, None, :] * SURFACE_OFFSET_M
        surface = trimesh.Trimesh(moved.reshape(-1, 3), np.arange(len(moved) * 3).reshape(-1, 3), process=False)
        surface.update_faces(~context.contains(surface.triangles_center + surface.face_normals * 0.02))
        surface.remove_unreferenced_vertices()
        return surface

    def quad(corners: list[tuple[float, float, float]], toward: tuple[float, float, float]) -> trimesh.Trimesh:
        """Return a surface with four corners that faces `toward`."""
        points = np.array(corners, dtype=float)
        if np.cross(points[1] - points[0], points[2] - points[0]) @ np.array(toward) < 0:
            points = points[::-1]
        return trimesh.Trimesh(points, [[0, 1, 2], [0, 2, 3]], process=False)

    # For each street: middle of its far side, direction along it, direction to
    # the block, and half its length.
    far_sides = (
        ((0.0, BLOCK[3] + STREET_WIDTH_M["north"]), (1.0, 0.0), (0.0, -1.0), (BLOCK[1] - BLOCK[0]) / 2),
        ((BLOCK[1] + STREET_WIDTH_M["east"], 0.0), (0.0, 1.0), (-1.0, 0.0), (BLOCK[3] - BLOCK[2]) / 2),
        ((0.0, BLOCK[2] - STREET_WIDTH_M["south"]), (1.0, 0.0), (0.0, 1.0), (BLOCK[1] - BLOCK[0]) / 2),
        ((BLOCK[0] - STREET_WIDTH_M["west"], 0.0), (0.0, 1.0), (1.0, 0.0), (BLOCK[3] - BLOCK[2]) / 2),
    )
    lines, around = [], []
    for middle, along, inward, half in far_sides:
        middle, along, inward = np.array(middle), np.array(along), np.array(inward)
        near = middle + inward * STREET_INSET_M
        a, b = near - along * half, near + along * half
        lines.append(quad([(*a, GROUND_M), (*b, GROUND_M), (*b, GROUND_M + STRIP_HEIGHT_M), (*a, GROUND_M + STRIP_HEIGHT_M)],
                          (*inward, 0.0)))

    block_low, block_high = np.array([BLOCK[0], BLOCK[2]]), np.array([BLOCK[1], BLOCK[3]])
    for body in bodies:
        gap = np.maximum(np.maximum(body.bounds[0][:2] - block_high, block_low - body.bounds[1][:2]), 0.0)
        if np.linalg.norm(gap) < AROUND_M:
            around.append(walls(body, None))

    files = {
        "max_volume.ply": max_volume,
        "far_sides_of_the_streets.ply": trimesh.util.concatenate(lines),
        "facades_around_the_block.ply": trimesh.util.concatenate([surface for surface in around if len(surface.faces)]),
        "facades_with_a_view.ply": trimesh.util.concatenate([facade(inside, toward) for inside, toward in TOWERS]),
        "surroundings.ply": context,
    }
    for target in (SOURCE, PACKAGED):
        target.mkdir(parents=True, exist_ok=True)
        # Every other PLY file is deleted. Earlier versions of this script wrote
        # files with other names.
        for old_file in target.glob("*.ply"):
            if old_file.name not in files:
                old_file.unlink()
    print(f"{len(bodies)} buildings kept ({detailed} with roof shapes), {removed} removed from the block, "
          f"highest {context.bounds[1][2]:.0f} m")
    for file_name, mesh in files.items():
        data = mesh.export(file_type="ply")
        (SOURCE / file_name).write_bytes(data)
        (PACKAGED / file_name).write_bytes(data)
        print(f"wrote {file_name}: {len(mesh.faces)} faces, {mesh.area:.0f} m2, {len(data) / 1024:.0f} KB")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "fetch":
        fetch(Path(sys.argv[2]), sys.argv[3])
    elif len(sys.argv) == 6 and sys.argv[1] == "build":
        build(Path(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4]), float(sys.argv[5]))
    else:
        sys.exit(__doc__)
