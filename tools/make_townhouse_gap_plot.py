"""Write the files of the example "Gap plot in a row of townhouses".

The buildings are real ones from the 3DBAG, an open 3D model of all buildings of
the Netherlands. Credit: © 3DBAG by tudelft3d and 3DGI, CC BY 4.0,
https://docs.3dbag.nl/en/copyright/.

The example is anonymous, so this script does not name the place. The user gives
the area to download, and the point and angle that place the scene. These
numbers are not in the repository. They are kept with the project's notes.

    .venv/Scripts/python.exe tools/make_townhouse_gap_plot.py fetch
        <folder> <min x>,<min y>,<max x>,<max y>

downloads the buildings in an area to <folder>/buildings.json. The coordinates
are in metres, in the Dutch system EPSG:7415.

    .venv/Scripts/python.exe tools/make_townhouse_gap_plot.py build
        <folder> <centre x> <centre y> <angle in degrees>

writes the files of the example to `SOURCE` and `PACKAGED`.

Notes
-----
The scene is changed compared with the 3DBAG:

- It is turned around the centre, which becomes the origin.
- All buildings stand on level ground at z = 0.
- Each building is about 2 cm smaller, so that neighbours stay separate closed
  bodies.
- The houses on the plot are left out.
- Names and other data of the buildings are left out.

The buildings have the shapes of their roofs (level of detail 2.2).

Lengths are in metres. The angle must turn the scene so that the rows of houses
run along x, with the backyards of the plot towards positive y. This turns the
real north too. The example ignores that and takes y as north.
"""

import json
import sys
import time
import urllib.request
from pathlib import Path

import mapbox_earcut
import numpy as np
import shapely
import trimesh
from shapely.geometry import Polygon

ROOT = Path(__file__).resolve().parents[1]
# Folder of the example and of its copy in the package.
SOURCE = ROOT / "examples/test_inputs/townhouse_gap_plot"
PACKAGED = ROOT / "src/urbansolarcarver/example_projects/townhouse_gap_plot"
API = "https://api.3dbag.nl/collections/pand/items"

# Smallest and largest x, then smallest and largest y, of the middle of a
# building. Others are left out.
SCENE = (-125.0, 125.0, -55.0, 80.0)
# Houses and sheds with their middle in this area are removed. The plot is the
# ground of these houses.
PLOT = (-21.0, 4.0, -8.0, 22.0)
PLOT_STOREYS, STOREY_M = 6, 3.2
# Rows of houses, by the smallest and largest y of the middle of a house. The
# backyards are north of the plot and the street is south of it.
ROW_ACROSS_BACKYARDS, ROW_OF_PLOT, ROW_ACROSS_STREET = (26.0, 46.0), (-8.0, 20.0), (-52.0, -28.0)
# Only houses up to this distance from the middle of the plot, along the row,
# are protected.
NEAR_M = 34.0
# Lower buildings are sheds. They block rays but are not protected.
HOUSE_MIN_HEIGHT_M = 5.0
CONTEXT_INSET_M = 0.02
# Distance of a protected wall or roof from its building.
SURFACE_OFFSET_M = 0.05
# A wall faces a direction if the cosine between it and the normal of the wall
# is above this.
FACING = 0.85


def fetch(folder: Path, box: str) -> None:
    """Download the buildings in an area to buildings.json in `folder`.

    The service sends them in pages of 50 and counts from 1. Its total counts
    two objects for each building. The loop therefore also ends at an empty
    page.
    """
    features, offset, matched = {}, 1, None
    while matched is None or offset <= matched:
        request = urllib.request.Request(f"{API}?bbox={box}&offset={offset}&limit=50", headers={"User-Agent": "python-urllib"})
        with urllib.request.urlopen(request, timeout=120) as response:
            page = json.loads(response.read())
        matched = page["numberMatched"]
        for feature in page["features"]:
            feature["transform"] = page["metadata"]["transform"]
            features[feature["id"]] = feature
        if not page["features"]:
            break
        offset += 50
        time.sleep(0.5)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "buildings.json").write_text(json.dumps(list(features.values())), encoding="utf-8")
    print(f"wrote {len(features)} buildings to {folder / 'buildings.json'}")


def _surfaces(feature: dict, lod: str) -> list[tuple[list[np.ndarray], str | None]]:
    """Return the surfaces of a building at one level of detail.

    Returns
    -------
    list of (list of (N, 3) array, str or None)
        Outline and holes of each surface in metres, and its kind, such as
        "WallSurface" or "RoofSurface".
    """
    transform = feature["transform"]
    vertices = np.array(feature["vertices"], dtype=float) * transform["scale"] + transform["translate"]
    surfaces = []
    for city_object in feature["CityObjects"].values():
        for geometry in city_object.get("geometry", []):
            if geometry["lod"] != lod:
                continue
            solid = geometry["type"] == "Solid"
            boundaries = geometry["boundaries"][0] if solid else geometry["boundaries"]
            semantics = geometry.get("semantics") or {}
            values = semantics["values"][0] if solid and semantics.get("values") else [None] * len(boundaries)
            for rings, value in zip(boundaries, values):
                kind = semantics["surfaces"][value]["type"] if value is not None else None
                surfaces.append(([vertices[ring] for ring in rings], kind))
    return surfaces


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
    if np.linalg.norm(normal) == 0:
        return None
    normal /= np.linalg.norm(normal)
    u = np.cross(normal, [1.0, 0.0, 0.0] if abs(normal[0]) < 0.9 else [0.0, 1.0, 0.0])
    u /= np.linalg.norm(u)
    points = np.vstack(rings)
    flat = np.column_stack([points @ u, points @ np.cross(normal, u)])
    corners = mapbox_earcut.triangulate_float64(flat, np.cumsum([len(ring) for ring in rings]).astype(np.uint32))
    return points[corners.reshape(-1, 3)] if len(corners) else None


def build(folder: Path, centre: np.ndarray, angle_deg: float) -> None:
    """Write the files of the example.

    Parameters
    ----------
    folder : Path
        Folder with buildings.json.
    centre : (2,) array
        Point that becomes the origin, in EPSG:7415.
    angle_deg : float
        Angle by which the scene is turned, counterclockwise.
    """
    angle = np.radians(angle_deg)
    turn = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])

    def placed(points: np.ndarray) -> np.ndarray:
        """Return points in the coordinates of the example."""
        out = np.array(points, dtype=float)
        out[:, :2] = (out[:, :2] - centre) @ turn.T
        return out

    buildings = []
    for feature in json.loads((folder / "buildings.json").read_text(encoding="utf-8")):
        parts = [(placed(triangles.reshape(-1, 3)).reshape(-1, 3, 3), kind)
                 for rings, kind in _surfaces(feature, "2.2") if (triangles := _triangles(rings)) is not None]
        if not parts:
            continue
        triangles = np.vstack([part for part, _ in parts])
        kinds = np.array([kind for part, kind in parts for _ in part])
        triangles[:, :, 2] -= triangles[:, :, 2].min()
        middle = triangles.reshape(-1, 3)[:, :2].mean(axis=0)
        if not (SCENE[0] < middle[0] < SCENE[1] and SCENE[2] < middle[1] < SCENE[3]):
            continue
        footprint = shapely.union_all([Polygon(placed(rings[0])[:, :2]) for rings, _ in _surfaces(feature, "0")])
        buildings.append({"triangles": triangles, "kinds": kinds, "middle": middle, "footprint": footprint,
                          "height": float(triangles[:, :, 2].max())})
    on_plot = [b for b in buildings if PLOT[0] < b["middle"][0] < PLOT[1] and PLOT[2] < b["middle"][1] < PLOT[3]]
    kept = [b for b in buildings if not any(b is removed for removed in on_plot)]

    # The plot is the ground of the removed houses. Narrow gaps between them are
    # closed, and its outline is moved 6 cm inwards.
    plot = shapely.union_all([b["footprint"] for b in on_plot if b["height"] > HOUSE_MIN_HEIGHT_M])
    plot = plot.buffer(1.0).buffer(-1.0 - 3 * CONTEXT_INSET_M).simplify(0.15)
    plot = Polygon(max(plot.geoms, key=lambda part: part.area).exterior if plot.geom_type != "Polygon" else plot.exterior)
    max_volume = trimesh.creation.extrude_polygon(plot, PLOT_STOREYS * STOREY_M)
    assert max_volume.is_watertight

    def body(building: dict) -> trimesh.Trimesh:
        """Return a building as a closed body that is slightly smaller."""
        points = building["triangles"].reshape(-1, 3).copy()
        half = max(np.ptp(points[:, 0]), np.ptp(points[:, 1])) / 2
        points[:, :2] = building["middle"] + (points[:, :2] - building["middle"]) * (1 - CONTEXT_INSET_M / max(half, 0.5))
        mesh = trimesh.Trimesh(points, np.arange(len(points)).reshape(-1, 3), process=True)
        assert mesh.is_watertight
        return mesh

    context = trimesh.util.concatenate([body(building) for building in kept])

    def protected(row: tuple[float, float], kind: str, toward=None) -> trimesh.Trimesh:
        """Return protected surfaces of the houses in a row near the plot.

        Parameters
        ----------
        row : (float, float)
            Smallest and largest y of the middle of a house.
        kind : str
            "WallSurface" or "RoofSurface".
        toward : (3,) vector, optional
            Only surfaces that face this direction are returned.

        Notes
        -----
        Parts of a surface that are inside another building are left out, such
        as a wall behind a shed.
        """
        found = []
        for building in kept:
            if not row[0] < building["middle"][1] < row[1] or abs(building["middle"][0] - plot.centroid.x) > NEAR_M:
                continue
            if building["height"] < HOUSE_MIN_HEIGHT_M:
                continue
            triangles = building["triangles"]
            normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
            areas = np.linalg.norm(normals, axis=1) / 2
            normals /= np.maximum(2 * areas, 1e-12)[:, None]
            pick = (building["kinds"] == kind) & (areas > 1e-4)
            if toward is not None:
                pick &= normals @ np.array(toward, dtype=float) > FACING
            found.append(triangles[pick] + normals[pick][:, None, :] * SURFACE_OFFSET_M)
        triangles = np.vstack(found)
        surface = trimesh.Trimesh(triangles.reshape(-1, 3), np.arange(len(triangles) * 3).reshape(-1, 3), process=False)
        in_front = surface.triangles_center + surface.face_normals * 0.02
        surface.update_faces(~context.contains(in_front))
        surface.remove_unreferenced_vertices()
        return surface

    files = {
        "max_volume.ply": max_volume,
        "facades_across_the_backyards.ply": protected(ROW_ACROSS_BACKYARDS, "WallSurface", [0, -1, 0]),
        "facades_across_the_street.ply": protected(ROW_ACROSS_STREET, "WallSurface", [0, 1, 0]),
        "roofs.ply": trimesh.util.concatenate([protected(ROW_ACROSS_BACKYARDS, "RoofSurface"), protected(ROW_OF_PLOT, "RoofSurface")]),
        "townhouses.ply": context,
    }
    for target in (SOURCE, PACKAGED):
        target.mkdir(parents=True, exist_ok=True)
        # Every other PLY file is deleted. Earlier versions of this script wrote
        # files with other names.
        for old_file in target.glob("*.ply"):
            if old_file.name not in files:
                old_file.unlink()
    print(f"{len(kept)} buildings kept, {len(on_plot)} removed for a plot of {plot.area:.0f} m2")
    for file_name, mesh in files.items():
        data = mesh.export(file_type="ply")
        (SOURCE / file_name).write_bytes(data)
        (PACKAGED / file_name).write_bytes(data)
        print(f"wrote {file_name}: {len(mesh.faces)} faces, {mesh.area:.0f} m2, {len(data) / 1024:.0f} KB")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "fetch":
        fetch(Path(sys.argv[2]), sys.argv[3])
    elif len(sys.argv) == 6 and sys.argv[1] == "build":
        build(Path(sys.argv[2]), np.array([float(sys.argv[3]), float(sys.argv[4])]), float(sys.argv[5]))
    else:
        sys.exit(__doc__)
