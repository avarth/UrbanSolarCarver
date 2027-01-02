"""Write the files of the example "Densification scenario".

The buildings are real ones from the 3DBAG, an open 3D model of all buildings of
the Netherlands. Credit: © 3DBAG by tudelft3d and 3DGI, CC BY 4.0,
https://docs.3dbag.nl/en/copyright/.

The example is anonymous, so this script does not name the place. The user gives
the area to download, and the point and angle that place the scene. These
numbers are not in the repository. They are kept with the project's notes.

    .venv/Scripts/python.exe tools/make_densification_scenario.py fetch
        <folder> <min x>,<min y>,<max x>,<max y>

downloads the outlines of the buildings in an area to <folder>/outlines.json.
The coordinates are in metres, in the Dutch system EPSG:28992.

    .venv/Scripts/python.exe tools/make_densification_scenario.py build
        <folder> <centre x> <centre y> <angle in degrees>

writes the files of the example to `SOURCE` and `PACKAGED`.

Notes
-----
The scene is changed compared with the 3DBAG:

- It is turned around the centre, which becomes the origin.
- All buildings stand on level ground at z = 0.
- Joined houses with a pitched roof are one body with a gable roof. Its eaves
  and ridge have the median heights of the houses. Narrow extensions are low
  blocks.
- All other buildings are blocks with a flat top. Its height is the 70th
  percentile of the heights of the roof, so it can be below the ridge.
- Each building is 2 cm smaller on all sides, so that neighbours stay separate
  closed bodies.
- Names and other data of the buildings are left out.

The example adds storeys to one row of houses, the one nearest to the origin.
The script leaves this row out of the files. It prints the outline of the row,
moved 6 cm inwards. This outline is drawn as a site in examples.json.

Lengths are in metres. The angle must turn the scene so that this row runs along
x, with gardens on both sides. North is then not along y. Its direction is the
setting `north_deg` in examples.json, which must fit the angle.
"""

import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
import shapely
import shapely.ops
import trimesh
from shapely.affinity import rotate, translate
from shapely.geometry import LineString, Point, Polygon, shape

ROOT = Path(__file__).resolve().parents[1]
# Folder of the example and of its copy in the package.
SOURCE = ROOT / "examples/test_inputs/densification_scenario"
PACKAGED = ROOT / "src/urbansolarcarver/example_projects/densification_scenario"
SERVICE = "https://data.3dbag.nl/api/BAG3D/wfs"

# Smallest and largest x, then smallest and largest y, of the middle of a
# building. Others are left out.
SCENE = (-120.0, 120.0, -100.0, 100.0)
# A part of a row of houses that is narrower than this is an extension. All
# extensions are drawn with the same height.
EXTENSION_WIDTH_M, EXTENSION_HEIGHT_M = 7.0, 3.0
# A roof that rises less than this from eaves to ridge is flat.
MIN_ROOF_RISE_M = 1.5
# A deeper building is not a row of houses and is drawn as a block.
MAX_GABLE_DEPTH_M = 13.0
# Lower buildings are sheds and garages. They block rays but are not protected.
HOUSE_MIN_HEIGHT_M = 4.5
# Largest distance from which a wall counts as seeing the row with the new
# storeys. The protected side of a row of houses can extend further (see
# `SEEN_SHARE`).
NEAR_M = 60.0
# A roof is protected if a wall of the same row of houses is, or if that row is
# at most this far from the row with the new storeys.
BESIDE_M = 25.0
CONTEXT_INSET_M = 0.02
# Distance of a protected wall or roof from its building.
SURFACE_OFFSET_M = 0.05
# A wall is a long side of its row if the cosine between the two directions is
# at least this. Other walls are gable ends.
LONG_WALL = 0.85
# A wall looks at a point that is less than 80 degrees from its normal. This is
# the cosine.
LOOKS_AT = 0.17
# A side of a row is protected if at least this share of its length sees the row
# with the new storeys.
SEEN_SHARE = 0.25


def fetch(folder: Path, box: str) -> None:
    """Download the outlines in the area `box` to outlines.json in `folder`."""
    query = {"service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": "BAG3D:lod12", "outputFormat": "application/json",
             "srsName": "EPSG:28992", "bbox": f"{box},EPSG:28992"}
    request = urllib.request.Request(f"{SERVICE}?{urllib.parse.urlencode(query)}", headers={"User-Agent": "python-urllib"})
    with urllib.request.urlopen(request, timeout=120) as response:
        data = response.read()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "outlines.json").write_bytes(data)
    print(f"wrote {len(json.loads(data)['features'])} outlines to {folder / 'outlines.json'}")


def _parts(area) -> list[Polygon]:
    """Return the polygons of a shape that are larger than 0.5 m²."""
    return [part for part in getattr(area, "geoms", [area]) if part.geom_type == "Polygon" and part.area > 0.5]


def _body(outline, height: float) -> trimesh.Trimesh:
    """Return a block with an outline and a height."""
    mesh = trimesh.creation.extrude_polygon(outline, height)
    assert mesh.is_watertight
    return mesh


class Gable:
    """Row of houses under one gable roof.

    The ridge runs along the middle of the row.

    Attributes
    ----------
    outline : Polygon
        Outline in plan.
    eaves, ridge : float
        Heights above the ground.
    middle : (2,) array
        Middle of the row in plan.
    along, across : (2,) arrays
        Unit vectors in the direction of the ridge and at a right angle to it.
    half_depth : float
        Distance from the ridge to the eaves in plan.
    """

    def __init__(self, outline: Polygon, eaves: float, ridge: float):
        corners = np.array(outline.minimum_rotated_rectangle.exterior.coords)[:4]
        sides = corners[[1, 2]] - corners[[0, 1]]
        longer = int(np.argmax(np.hypot(*sides.T)))
        self.along = sides[longer] / np.hypot(*sides[longer])
        self.across = np.array([-self.along[1], self.along[0]])
        self.half_depth = np.hypot(*sides[1 - longer]) / 2
        self.middle = corners.mean(axis=0)
        self.outline, self.eaves, self.ridge = outline, eaves, ridge

    def height_at(self, points: np.ndarray) -> np.ndarray:
        """Return the height of the roof at points in plan."""
        off = np.abs((np.asarray(points)[:, :2] - self.middle) @ self.across) / self.half_depth
        return self.ridge - (self.ridge - self.eaves) * np.clip(off, 0, 1)

    def _roof(self, outline: Polygon) -> tuple[np.ndarray, np.ndarray]:
        """Return the two slopes of the roof over an outline, in plan.

        Returns
        -------
        points : (N, 2) array
            Corners of the triangles.
        faces : (T, 3) array
            Rows of `points` for each triangle, counterclockwise.
        """
        line = LineString([self.middle - self.along * 500, self.middle + self.along * 500])
        points, faces = [], []
        for half in _parts(shapely.ops.split(outline, line)):
            corners, triangles = trimesh.creation.triangulate_polygon(half, engine="earcut")
            faces.append(triangles + sum(map(len, points)))
            points.append(corners)
        points, faces = np.vstack(points), np.vstack(faces)
        a, b, c = (points[faces[:, k]] for k in range(3))
        turned = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0]) < 0
        faces[turned] = faces[turned][:, ::-1]
        return points, faces

    def body(self, inset: float) -> trimesh.Trimesh:
        """Return the row as a closed body, smaller by `inset` metres."""
        points, faces = self._roof(self.outline.buffer(-inset, join_style="mitre"))
        points, index = np.unique(points.round(6), axis=0, return_inverse=True)
        faces, count = index.reshape(-1)[faces], len(points)
        edges = np.vstack([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
        inner = {tuple(edge) for edge in edges[:, ::-1]}
        rim = np.array([edge for edge in edges if tuple(edge) not in inner])
        walls = np.vstack([np.column_stack([rim[:, 0] + count, rim[:, 1] + count, rim[:, 1]]), np.column_stack([rim[:, 0] + count, rim[:, 1], rim[:, 0]])])
        corners = np.vstack([np.column_stack([points, self.height_at(points)]), np.column_stack([points, np.zeros(count)])])
        mesh = trimesh.Trimesh(corners, np.vstack([faces, faces[:, ::-1] + count, walls]), process=False)
        assert mesh.is_watertight and mesh.volume > 0
        return mesh

    def roof(self) -> trimesh.Trimesh:
        """Return the two slopes as test surfaces.

        Each is moved away from the house along its own normal, so that they do
        not touch at the ridge. Together they would be one bent surface, and a
        test surface must be flat.
        """
        points, faces = self._roof(self.outline.buffer(-CONTEXT_INSET_M, join_style="mitre"))
        mesh = trimesh.Trimesh(np.column_stack([points, self.height_at(points)]), faces, process=False)
        corners = mesh.triangles + mesh.face_normals[:, None, :] * SURFACE_OFFSET_M
        return trimesh.Trimesh(corners.reshape(-1, 3), np.arange(3 * len(corners)).reshape(-1, 3), process=False)


def build(folder: Path, centre: tuple[float, float], angle_deg: float) -> None:
    """Write the files of the example.

    Parameters
    ----------
    folder : Path
        Folder with outlines.json.
    centre : (float, float)
        Point that becomes the origin, in EPSG:28992.
    angle_deg : float
        Angle by which the scene is turned, counterclockwise.
    """
    # A block is an outline and a height. The houses are joined into rows later.
    blocks, houses = [], []
    for feature in json.loads((folder / "outlines.json").read_text(encoding="utf-8"))["features"]:
        properties = feature["properties"]
        ground = properties["b3_h_maaiveld"]
        outline = rotate(translate(shape(feature["geometry"]).buffer(0), -centre[0], -centre[1]), angle_deg, origin=(0, 0))
        height, eaves = properties["b3_h_70p"] - ground, properties["b3_h_min"] - ground
        ridge = (properties["b3_h_nok"] or properties["b3_h_max"]) - ground
        if outline.is_empty or height < 1.0 or not (SCENE[0] < outline.centroid.x < SCENE[1] and SCENE[2] < outline.centroid.y < SCENE[3]):
            continue
        if height > HOUSE_MIN_HEIGHT_M and outline.area > 25 and ridge - eaves > MIN_ROOF_RISE_M:
            houses.append((outline, height, eaves, ridge))
        else:
            blocks += [(part, height) for part in _parts(outline)]

    rows = []
    half = EXTENSION_WIDTH_M / 2
    for joined in _parts(shapely.union_all([house[0].buffer(0.3, join_style="mitre") for house in houses]).buffer(-0.3, join_style="mitre")):
        members = [house for house in houses if joined.buffer(0.5).contains(house[0].centroid)]
        main = joined.buffer(-half, join_style="mitre").buffer(half, join_style="mitre").intersection(joined)
        body = max(_parts(main), key=lambda part: part.area, default=None)
        gable = body and Gable(Polygon(body.exterior).simplify(0.15), float(np.median([m[2] for m in members if m[2] > 4.0] or [0])),
                               float(np.median([m[3] for m in members])))
        if not gable or gable.eaves < 4.0 or 2 * gable.half_depth > MAX_GABLE_DEPTH_M:
            blocks += [(part, member[1]) for member in members for part in _parts(member[0])]
            continue
        rows.append(gable)
        blocks += [(part, EXTENSION_HEIGHT_M) for part in _parts(joined.difference(gable.outline.buffer(0.1, join_style="mitre"))) if part.area > 4.0]
    row = min(rows, key=lambda r: np.hypot(*r.middle))
    others = [r for r in rows if r is not row]

    site = row.outline.buffer(-3 * CONTEXT_INSET_M, join_style="mitre")
    bodies = [r.body(CONTEXT_INSET_M) for r in others]
    for outline, height in blocks:
        bodies += [_body(part, height) for part in _parts(outline.buffer(-CONTEXT_INSET_M, join_style="mitre").simplify(0.02))]
    context = trimesh.util.concatenate(bodies)

    footprint = np.array(row.outline.exterior.segmentize(4.0).coords)[:-1]

    def sees_the_row(point: np.ndarray, outward: np.ndarray, own: Gable) -> bool:
        """Return whether a wall sees the row with the new storeys.

        This is so if a point on the outline of that row is near and in front of
        the wall, with no other row of houses between them. `outward` is the
        normal of the wall and `own` the row to which it belongs.
        """
        toward = footprint - point
        distance = np.hypot(*toward.T)
        in_view = footprint[(distance <= NEAR_M) & (toward @ outward > LOOKS_AT * distance)]
        return any(not any(LineString([point, target]).intersects(r.outline) for r in others if r is not own) for target in in_view)

    def walls(r: Gable, side: float) -> list:
        """Return the triangles of the protected walls on one side of a row.

        `side` is 1 for the side to which `r.across` points and -1 for the other
        side. The list is empty if too little of this side sees the row with the
        new storeys. Otherwise it has the whole side, up to the eaves. Behind an
        extension or a shed, only the part above it is included.
        """
        ring = np.array(shapely.geometry.polygon.orient(r.outline).exterior.coords)
        pieces, sees = [], []
        for start, end in zip(ring[:-1], ring[1:]):
            length = np.hypot(*(end - start))
            if length < 0.5 or abs((end - start) @ r.along) / length < LONG_WALL:
                continue
            outward = np.array([(end - start)[1], -(end - start)[0]]) / length
            if (outward @ r.across) * side < 0:
                continue
            # Pieces of about 1 m.
            steps = np.linspace(start, end, max(1, round(length)) + 1)
            pieces += [(a, b, outward) for a, b in zip(steps[:-1], steps[1:])]
            sees += [sees_the_row((a + b) / 2, outward, r) for a, b in zip(steps[:-1], steps[1:])]
        if not sees or np.mean(sees) < SEEN_SHARE:
            return []
        triangles = []
        for a, b, outward in pieces:
            front = Point((a + b) / 2 + outward * 0.4)
            bottom = max([height for outline, height in blocks if outline.contains(front)], default=0.0)
            if r.eaves - bottom < 1.0:
                continue
            a, b = a + outward * SURFACE_OFFSET_M, b + outward * SURFACE_OFFSET_M
            corners = [np.r_[a, bottom], np.r_[b, bottom], np.r_[b, r.eaves], np.r_[a, r.eaves]]
            triangles += [[corners[0], corners[1], corners[2]], [corners[0], corners[2], corners[3]]]
        return triangles

    found = [(r, walls(r, 1.0) + walls(r, -1.0)) for r in others]
    points = np.array([triangle for _, triangles in found for triangle in triangles]).reshape(-1, 3)
    facades = trimesh.Trimesh(points, np.arange(len(points)).reshape(-1, 3), process=False)
    seen = sum(1 for _, triangles in found if triangles)
    protected = [r for r, triangles in found if triangles or r.outline.distance(row.outline) <= BESIDE_M]

    files = {
        "facades_around_the_row.ply": facades,
        "roofs_around_the_row.ply": trimesh.util.concatenate([r.roof() for r in protected]),
        "neighbors.ply": context,
    }
    print(f"{len(rows)} rows of houses and {len(blocks)} other bodies; the row: {row.outline.area:.0f} m2, eaves {row.eaves:.2f} m, ridge {row.ridge:.2f} m; "
          f"facades of {seen} rows and roofs of {len(protected)} protected, {min(r.outline.distance(row.outline) for r in protected):.1f} m away and more; tallest neighbor {context.bounds[1][2]:.1f} m")
    print("the site:", [[round(x, 2), round(y, 2)] for x, y in list(shapely.geometry.polygon.orient(site).exterior.coords)[:-1]])
    for target in (SOURCE, PACKAGED):
        target.mkdir(parents=True, exist_ok=True)
    for file_name, mesh in files.items():
        data = mesh.export(file_type="ply")
        (SOURCE / file_name).write_bytes(data)
        (PACKAGED / file_name).write_bytes(data)
        print(f"wrote {file_name}: {len(mesh.faces)} faces, {mesh.area:.0f} m2, {len(data) / 1024:.0f} KB")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "fetch":
        fetch(Path(sys.argv[2]), sys.argv[3])
    elif len(sys.argv) == 6 and sys.argv[1] == "build":
        build(Path(sys.argv[2]), (float(sys.argv[3]), float(sys.argv[4])), float(sys.argv[5]))
    else:
        sys.exit(__doc__)
