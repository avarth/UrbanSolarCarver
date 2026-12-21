"""Write the files of the example "Tower beside a square" from real buildings of PLATEAU, the open 3D city models of Japan
(Ministry of Land, Infrastructure, Transport and Tourism, https://www.mlit.go.jp/plateau/, used under its site policy,
https://www.mlit.go.jp/plateau/site-policy/, and the Public Data License 1.0,
https://www.digital.go.jp/resources/open_data/public_data_license_v1.0).

The example is anonymous: this script does not name the place. It is given the box to fetch and the point and angle to turn
the buildings about, so the files can be made again by whoever knows them (they are kept with the project's notes).

What is changed from the PLATEAU data: the buildings are turned and moved to the origin, each is set on level ground at z = 0
and drawn 2 cm smaller so that buildings sharing a wall stay separate closed bodies, the two sheds on the vacant block are
removed, small and distant buildings are left out, and identifiers and attributes are dropped. The level of detail is 2 (roof
shapes) where the data has it as a closed body, else 1 (a block as high as the building). The plot and the square are drawn
here, on a block the data shows vacant; they are not part of the PLATEAU data.

Two steps, each with the project's Python:
    .venv/Scripts/python.exe tools/make_tower_by_a_square.py fetch <folder> <min lon>,<min lat>,<max lon>,<max lat>
        asks the PLATEAU file API which building tiles cover the box and downloads them to <folder> (about 110 MB)
    .venv/Scripts/python.exe tools/make_tower_by_a_square.py build <folder> <centre lat> <centre lon> <angle in degrees>
        writes the example's files to examples/test_inputs/tower_by_a_square and their copies in the package

After the turn the vacant block runs north to south. The numbers below are in that frame, in meters from its middle.
"""

import json
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import mapbox_earcut
import numpy as np
import trimesh
from shapely.geometry import Polygon, box

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "examples/test_inputs/tower_by_a_square"                       # the example's files
PACKAGED = ROOT / "src/urbansolarcarver/example_projects/tower_by_a_square"     # their copy in the package
API = "https://api.plateauview.mlit.go.jp/datacatalog/citygml/r:"
BLDG, GML = "{http://www.opengis.net/citygml/building/2.0}", "{http://www.opengis.net/gml}"

SCENE_M = 330.0                              # buildings whose middle is within this of the block's middle, along x and y, are kept
BLOCK = (-58.0, 58.0, -88.0, 88.0)           # the vacant block: what stands on it is removed
# The plot is the block without its north-east corner, where the square is: its corners, counter-clockwise
PLOT = ((-52.0, -82.0), (52.0, -82.0), (52.0, -4.0), (-4.0, -4.0), (-4.0, 82.0), (-52.0, 82.0))
PLOT_HEIGHT_M = 150.0
SQUARE = (2.0, 52.0, 2.0, 82.0)              # x from, to, y from, to
SQUARE_Z_M = 0.1
# The towers whose facades toward the plot keep their view: a point inside each, and the direction its protected walls face
TOWERS = (((144.0, 47.0), (-1.0, 0.0)), ((36.0, 175.0), (0.0, -1.0)))
SMALL_AREA_M2, SMALL_HEIGHT_M = 60.0, 4.0    # a building smaller and lower than both is left out
CONTEXT_INSET_M = 0.02                       # each building is drawn about this much smaller, so neighbors do not share faces
SURFACE_OFFSET_M = 0.05                      # a protected face stands this far off the building it belongs to
FACING = 0.5                                 # a wall faces a direction when the cosine between them is above this
LAT_M = 110_940.0                            # meters in a degree of latitude here; of longitude, this by the cosine below


def fetch(folder: Path, lon_lat_box: str) -> None:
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
    """The rings of a gml:Polygon as (n, 3) arrays of latitude, longitude, height, without the closing point."""
    rings = []
    for ring in [polygon.find(GML + "exterior"), *polygon.findall(GML + "interior")]:
        values = np.array(ring.find(".//" + GML + "posList").text.split(), dtype=float).reshape(-1, 3)
        rings.append(values[:-1])
    return rings


def _units(tile: Path):
    """Each building or building part of a tile that holds geometry of its own: its polygons at level 2 and at level 1."""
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
    """One flat polygon with holes as triangles ((n, 3, 3)), cut in its own plane; None for a polygon without area."""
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
    """The polygons as one closed body on level ground, drawn a little smaller toward its middle; None when they do not close."""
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
    angle, lon_m = np.radians(angle_deg), LAT_M * 111_320.0 / 110_940.0 * np.cos(np.radians(lat))
    to_x, to_y = np.array([np.cos(angle), np.sin(angle)]), np.array([-np.sin(angle), np.cos(angle)])

    def placed(ring: np.ndarray) -> np.ndarray:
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

    max_volume = trimesh.creation.extrude_polygon(Polygon(PLOT), PLOT_HEIGHT_M)
    square = trimesh.creation.extrude_polygon(box(SQUARE[0], SQUARE[2], SQUARE[1], SQUARE[3]), 1.0)
    square.update_faces(square.face_normals[:, 2] > 0.9)        # the top face alone, looking up
    square.remove_unreferenced_vertices()
    square.apply_translation([0, 0, SQUARE_Z_M - 1.0])

    def facade(inside: tuple[float, float], toward: tuple[float, float]) -> trimesh.Trimesh:
        """The walls of the building that holds the point *inside* that face *toward*, SURFACE_OFFSET_M off the building.
        A face that would stand inside another building is left out."""
        holding = [b for b in bodies if (b.bounds[0][:2] < inside).all() and (b.bounds[1][:2] > inside).all()]
        body = max(holding, key=lambda b: b.bounds[1][2])
        normals, triangles = body.face_normals, body.triangles
        pick = (np.abs(normals[:, 2]) < 0.3) & (normals[:, :2] @ np.array(toward) > FACING) & (body.area_faces > 1e-4)
        moved = triangles[pick] + normals[pick][:, None, :] * SURFACE_OFFSET_M
        surface = trimesh.Trimesh(moved.reshape(-1, 3), np.arange(len(moved) * 3).reshape(-1, 3), process=False)
        surface.update_faces(~context.contains(surface.triangles_center + surface.face_normals * 0.02))
        surface.remove_unreferenced_vertices()
        return surface

    files = {
        "max_volume.ply": max_volume,
        "square.ply": square,
        "facades_with_a_view.ply": trimesh.util.concatenate([facade(inside, toward) for inside, toward in TOWERS]),
        "surroundings.ply": context,
    }
    for target in (SOURCE, PACKAGED):
        target.mkdir(parents=True, exist_ok=True)
        for old_file in target.glob("*.ply"):
            if old_file.name not in files:
                old_file.unlink()       # a file of an earlier version of this script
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
