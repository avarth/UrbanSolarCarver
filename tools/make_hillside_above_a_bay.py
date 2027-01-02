"""Write the files of the example "Hillside houses above a bay".

The buildings and the ground are real and come from open data:

- outlines of buildings with a base elevation and a height, © Wellington City
  Council, CC BY 4.0;
- an elevation model of 2019-2020 with cells of 1 m, measured by LiDAR (laser
  scanning from the air), Wellington City Council and Toitu Te Whenua Land
  Information New Zealand, CC BY 4.0.

The user gives the area and the point and angle that place the scene. The
example does not name the place.

    .venv/Scripts/python.exe tools/make_hillside_above_a_bay.py fetch
        <folder> <min x>,<min y>,<max x>,<max y>

downloads the buildings in an area to <folder>/buildings.json. The coordinates
are in metres, in the system New Zealand Transverse Mercator.

    .venv/Scripts/python.exe tools/make_hillside_above_a_bay.py build
        <folder> <middle x> <middle y> <angle in degrees>

writes the files of the example to `SOURCE` and `PACKAGED`.

The second step also needs the ground as <folder>/terrain.tif. It comes from the
archive `nz-elevation` (wellington-city_2019-2020/dem_1m). Those files can only
be read with GDAL, a program for map data:

    gdal_translate -projwin <min x> <max y> <max x> <min y>
        -co COMPRESS=NONE <file of the archive> <folder>/terrain.tif

Notes
-----
The scene is changed compared with the data:

- It is turned, so that the shore runs along x. The middle becomes the origin.
- Each building is a block from 1 m below its lowest ground to its roof.
- Each building is 2 cm smaller on all sides, so that neighbours stay separate
  closed bodies.
- Sheds are left out, and so are all buildings on the four plots.
- The ground is simplified and ends at the shore.
- Names and other data of the buildings are left out.

Lengths are in metres, with y towards the water. The direction of north is the
setting `north_deg` in examples.json, which must fit the angle. The app draws
the plots from their outlines in examples.json. `PLOTS` must cover the same
area.
"""

import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image
from scipy.interpolate import LinearNDInterpolator
from scipy.ndimage import map_coordinates
from scipy.spatial import Delaunay
from shapely.geometry import Point, Polygon, box
from shapely.ops import nearest_points

ROOT = Path(__file__).resolve().parents[1]
# Folder of the example and of its copy in the package.
SOURCE = ROOT / "examples/test_inputs/hillside_above_a_bay"
PACKAGED = ROOT / "src/urbansolarcarver/example_projects/hillside_above_a_bay"
BUILDINGS = "https://gis.wcc.govt.nz/arcgis/rest/services/PropertyAndBoundaries/BuildingFootprints/MapServer/0/query?"

# The four plots together. A building is left out if more than half of its area
# is on the plots or within 4 m around them.
PLOTS = box(-41.5, -14.0, 38.5, 9.0)
# Smallest and largest x, then smallest and largest y.
SCENE = (-150.0, 150.0, -150.0, 60.0)
# The ground is drawn only where it is higher than this.
SHORE_M = 0.4
# Largest error in height of the simplified ground, near the plots and
# elsewhere.
TERRAIN_ERROR_M = (0.5, 1.5)
# Distance from the plots up to which the smaller error applies.
NEAR_M = 55.0
# The elevations of the buildings and of the ground have different zero levels.
# This is added to those of the buildings.
DATUM_M = -0.4
# A building with a smaller area or a lower height is a shed.
SHED_M2, SHED_HEIGHT_M = 40.0, 3.5
INSET_M = 0.02
# Houses are protected if their middle is at or below this y and they are at
# most this far from the plots.
UPHILL_Y_M, UPHILL_REACH_M = -18.0, 50.0
# A wall faces the plots if the cosine between its normal and the direction to
# their nearest point is at least this.
FACING = 0.3
# Protected walls are divided into panels: width of a panel, distance from the
# highest ground in front of it to its lower edge, and smallest height.
PANEL_M, PANEL_FOOT_M, PANEL_MIN_M = 3.0, 0.3, 1.5
# Distance of a panel from its wall.
OFFSET_M = 0.05


def fetch(folder: Path, bounds: str) -> None:
    """Download the buildings in an area to buildings.json in `folder`.

    Raises
    ------
    SystemExit
        If the area has more buildings than the service sends in one reply.
    """
    folder.mkdir(parents=True, exist_ok=True)
    query = {"f": "json", "where": "1=1", "geometry": bounds, "geometryType": "esriGeometryEnvelope", "inSR": 2193, "outSR": 2193,
             "spatialRel": "esriSpatialRelIntersects", "outFields": "OBJECTID_1,base_elev,approx_hei", "orderByFields": "OBJECTID_1"}
    with urllib.request.urlopen(BUILDINGS + urllib.parse.urlencode(query), timeout=120) as reply:
        data = json.load(reply)
    if data.get("exceededTransferLimit"):
        raise SystemExit("The box holds more buildings than one answer: ask for a smaller one.")
    (folder / "buildings.json").write_text(json.dumps(data), encoding="utf-8")
    print(len(data["features"]), "buildings")


class Ground:
    """Elevation model of the ground, in the coordinates of the example.

    Called with points in plan, it returns the height of the ground there.
    Heights between the cells are interpolated. Outside the model, those of its
    edge are used.

    Parameters
    ----------
    path : Path
        GeoTIFF file with cells of 1 m.
    middle : (2,) array
        Origin of the example in the coordinates of the file.
    turn : (2, 2) array
        Rotation from the directions of the file to those of the example.
    """

    def __init__(self, path: Path, middle: np.ndarray, turn: np.ndarray):
        with Image.open(path) as image:
            self.z = np.asarray(image, dtype=np.float64)
            # This GeoTIFF tag has the position of the north-west corner.
            self.x0, self.y0 = image.tag_v2[33922][3:5]
        self.middle, self.turn = middle, turn

    def __call__(self, points) -> np.ndarray:
        at = np.atleast_2d(points)[:, :2] @ self.turn + self.middle
        return map_coordinates(self.z, [self.y0 - at[:, 1] - 0.5, at[:, 0] - self.x0 - 0.5], order=1, mode="nearest")


def terrain(ground: Ground) -> tuple[trimesh.Trimesh, LinearNDInterpolator]:
    """Return the ground as a mesh of few triangles.

    The mesh starts with points 30 m apart, joined by a Delaunay triangulation.
    In each triangle with too large an error, the point with the largest error
    is added. This is repeated until none of these points has an error above its
    limit in `TERRAIN_ERROR_M`. In a triangle that is partly near the plots, a
    near point can keep an error above the smaller limit.

    Returns
    -------
    mesh : trimesh.Trimesh
        The ground above `SHORE_M`. Only the largest connected part is kept.
    height_at : LinearNDInterpolator
        Returns the height of the simplified ground at points in plan, including
        the part below `SHORE_M`.
    """
    x0, x1, y0, y1 = SCENE
    xs, ys = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1))
    grid = np.column_stack([xs.ravel(), ys.ravel()])
    z = ground(grid)
    x_far = np.maximum(np.maximum(PLOTS.bounds[0] - grid[:, 0], grid[:, 0] - PLOTS.bounds[2]), 0)
    y_far = np.maximum(np.maximum(PLOTS.bounds[1] - grid[:, 1], grid[:, 1] - PLOTS.bounds[3]), 0)
    allowed = np.where(np.hypot(x_far, y_far) < NEAR_M, *TERRAIN_ERROR_M)
    chosen = np.flatnonzero((grid[:, 0] % 30 == 0) & (grid[:, 1] % 30 == 0))
    while True:
        sheet = Delaunay(grid[chosen])
        inside = sheet.find_simplex(grid)
        shift = sheet.transform[inside]
        first = np.einsum("nij,nj->ni", shift[:, :2], grid - shift[:, 2])
        weights = np.column_stack([first, 1 - first.sum(1)])
        error = np.abs((weights * z[chosen][sheet.simplices[inside]]).sum(1) - z)
        order = np.lexsort((-error, inside))
        worst = order[np.r_[True, inside[order][1:] != inside[order][:-1]]]
        worst = worst[error[worst] > allowed[worst]]
        if not len(worst):
            break
        chosen = np.r_[chosen, worst]
    corners = z[chosen][sheet.simplices]
    faces = sheet.simplices[corners.min(1) > SHORE_M]
    mesh = trimesh.Trimesh(np.column_stack([grid[chosen], z[chosen]]), faces, process=True)
    if mesh.face_normals[:, 2].mean() < 0:
        mesh.invert()
    parts = mesh.split(only_watertight=False)
    return max(parts, key=lambda part: part.area), LinearNDInterpolator(sheet, z[chosen])


def panels(outline: Polygon, top: float, ground: LinearNDInterpolator, others: list[tuple[Polygon, float]]) -> list[np.ndarray]:
    """Return the walls of a house that face the plots, as vertical panels.

    Parameters
    ----------
    outline : Polygon
        Outline of the house, counterclockwise.
    top : float
        Elevation of its roof.
    ground : LinearNDInterpolator
        Height of the ground at points in plan.
    others : list of (Polygon, float)
        Outline and elevation of the roof of the buildings beside the house. A
        panel begins above a building that touches its wall.

    Returns
    -------
    list of (4, 3) array
        Corners of each panel.
    """
    found = []
    ring = np.array(outline.exterior.coords)
    for start, end in zip(ring[:-1], ring[1:]):
        length = np.linalg.norm(end - start)
        if length < 0.8:
            continue
        along = (end - start) / length
        outward = np.array([along[1], -along[0]])
        middle = (start + end) / 2
        toward = np.array(nearest_points(PLOTS, Point(middle))[0].coords[0]) - middle
        if outward @ toward < FACING * np.linalg.norm(toward):
            continue
        cuts = np.linspace(0, length, max(1, round(length / PANEL_M)) + 1)
        for a, b in zip(cuts[:-1], cuts[1:]):
            p, q = (start + along * t + outward * OFFSET_M for t in (a, b))
            in_front = [p + (q - p) * share + outward * step for share in np.linspace(0, 1, 7) for step in (0.0, 0.3)]
            foot = np.nanmax(ground(in_front)) + PANEL_FOOT_M
            for polygon, other_top in others:
                if polygon.distance(Point((p + q) / 2)) < 0.3:
                    foot = max(foot, other_top + PANEL_FOOT_M)
            if top - foot < PANEL_MIN_M:
                continue
            found.append(np.array([[*p, foot], [*q, foot], [*q, top], [*p, top]]))
    return found


def build(folder: Path, middle: np.ndarray, angle_deg: float) -> None:
    """Write the files of the example.

    Parameters
    ----------
    folder : Path
        Folder with buildings.json and terrain.tif.
    middle : (2,) array
        Point that becomes the origin, in New Zealand Transverse Mercator.
    angle_deg : float
        Angle by which the scene is turned, counterclockwise.
    """
    angle = np.radians(angle_deg)
    turn = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
    ground = Ground(folder / "terrain.tif", middle, turn)
    x0, x1, y0, y1 = SCENE
    sheet, ground_drawn = terrain(ground)
    houses = []
    for feature in json.loads((folder / "buildings.json").read_text(encoding="utf-8"))["features"]:
        base, height = feature["attributes"]["base_elev"], feature["attributes"]["approx_hei"]
        ring = (np.array(feature["geometry"]["rings"][0], dtype=float) - middle) @ turn.T
        outline = Polygon(ring).buffer(0).simplify(0.3)
        if outline.geom_type == "MultiPolygon":
            outline = max(outline.geoms, key=lambda part: part.area)
        if base is None or height is None or height < SHED_HEIGHT_M or outline.area < SHED_M2:
            continue
        if not box(x0 + 2, y0 + 2, x1 - 2, y1 - 2).contains(outline) or outline.intersection(PLOTS.buffer(4)).area > 0.5 * outline.area:
            continue
        outline = Polygon(outline.exterior).buffer(-INSET_M, join_style="mitre")
        outline = outline if outline.geom_type == "Polygon" else max(outline.geoms, key=lambda part: part.area)
        outline = Polygon(outline.exterior.coords[::-1]) if not outline.exterior.is_ccw else outline
        inside = [(x, y) for x in np.arange(outline.bounds[0], outline.bounds[2], 1.0) for y in np.arange(outline.bounds[1], outline.bounds[3], 1.0)
                  if outline.contains(Point(x, y))]
        level = ground([*outline.exterior.coords, *inside])
        houses.append((outline, float(level.min()), base + height + DATUM_M, base + DATUM_M))
    houses = [house for house in houses if house[2] - house[1] > 2.5]
    context = []
    for outline, low, top, _ in houses:
        block = trimesh.creation.extrude_polygon(outline, top - low + 1.0)
        block.apply_translation([0, 0, low - 1.0])
        context.append(block)
    faces, kept = [], 0
    for number, (outline, _, top, _) in enumerate(houses):
        if outline.centroid.y > UPHILL_Y_M or outline.distance(PLOTS) > UPHILL_REACH_M:
            continue
        others = [(o, t) for n, (o, _, t, _) in enumerate(houses) if n != number and o.distance(outline) < 1]
        found = panels(outline, top, ground_drawn, others)
        kept += bool(found)
        faces += found
    quads = np.array(faces)
    surfaces = trimesh.Trimesh(quads.reshape(-1, 3), np.concatenate([[[4 * n, 4 * n + 1, 4 * n + 2], [4 * n, 4 * n + 2, 4 * n + 3]] for n in range(len(quads))]), process=False)
    files = {"terrain.ply": sheet, "houses.ply": trimesh.util.concatenate(context), "facades_of_the_houses_uphill.ply": surfaces}
    for target in (SOURCE, PACKAGED):
        target.mkdir(parents=True, exist_ok=True)
        for name, mesh in files.items():
            mesh.export(target / name)
    offsets = np.array([base - low for _, low, _, base in houses if low < 6])
    print(len(houses), "buildings in the scene;", kept, "houses uphill,", round(surfaces.area), "m2 of facades,", len(quads), "panels")
    print("base elevation over the lowest ground, below 6 m:", np.percentile(offsets, [10, 50, 90]).round(2))
    print({name: (len(mesh.faces), (SOURCE / name).stat().st_size) for name, mesh in files.items()}, "context closed:", files["houses.ply"].is_watertight)
    corners = [(x, y) for x in np.linspace(-41.5, 38.5, 5) for y in (9.0, -14.0)]
    print("ground at the plots' corners", [(round(x, 1), y, round(float(ground_drawn(x, y)), 1)) for x, y in corners])


if __name__ == "__main__":
    step, folder, *rest = sys.argv[1:]
    if step == "fetch":
        fetch(Path(folder), rest[0])
    else:
        build(Path(folder), np.array([float(rest[0]), float(rest[1])]), float(rest[2]))
