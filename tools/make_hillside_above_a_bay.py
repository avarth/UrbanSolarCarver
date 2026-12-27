"""Write the files of the example "Hillside houses above a bay" from open data of a real hillside:

- buildings: outlines with a base elevation and a height, (c) Wellington City Council, CC BY 4.0
- terrain: LiDAR 1 m elevation model of 2019-2020, Wellington City Council and Toitu Te Whenua Land Information New Zealand, CC BY 4.0

What is changed: the scene is turned and moved to the origin so that the shore row runs west to east, each building is drawn as a
block from below its lowest ground to its roof elevation, moved from the city's old height datum to that of the terrain, and
2 cm smaller so that buildings sharing a wall stay separate closed bodies; the low buildings on the four plots are removed,
sheds are left out, the terrain is simplified and cut at the shore, and identifiers are dropped. The plots are not in the data:
they are drawn in the app (examples.json gives their outlines).

The script is given the place, which the example does not name. Two steps, each with the project's Python:
    .venv/Scripts/python.exe tools/make_hillside_above_a_bay.py fetch <folder> <min x>,<min y>,<max x>,<max y>
        downloads the building outlines of the box (New Zealand Transverse Mercator, m) to <folder>/buildings.json
    .venv/Scripts/python.exe tools/make_hillside_above_a_bay.py build <folder> <middle x> <middle y> <angle in degrees>
        writes the example's files to examples/test_inputs/hillside_above_a_bay and their copies in the package

The terrain is a file of the `nz-elevation` archive (wellington-city_2019-2020/dem_1m), packed in a way that needs GDAL to read:
put the part of the box in <folder>/terrain.tif with `gdal_translate -projwin <min x> <max y> <max x> <min y> -co COMPRESS=NONE`.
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
SOURCE = ROOT / "examples/test_inputs/hillside_above_a_bay"                       # the example's files
PACKAGED = ROOT / "src/urbansolarcarver/example_projects/hillside_above_a_bay"     # their copy in the package
BUILDINGS = "https://gis.wcc.govt.nz/arcgis/rest/services/PropertyAndBoundaries/BuildingFootprints/MapServer/0/query?"

# In the frame of the example: x along the shore, y toward the water, in meters
PLOTS = box(-41.5, -14.0, 38.5, 9.0)        # the four plots together: what stands on them is removed
SCENE = (-150.0, 150.0, -150.0, 60.0)       # x from, to, y from, to
SHORE_M = 0.4                               # the terrain is cut where the ground is lower than this
TERRAIN_ERROR_M = (0.5, 1.5)                # the simplified terrain is this close to the 1 m model: near the plots, and elsewhere
NEAR_M = 55.0                               # near the plots: within this distance of them
DATUM_M = -0.4                              # from the height datum of the buildings to that of the terrain
SHED_M2, SHED_HEIGHT_M = 40.0, 3.5          # a building smaller or lower than this is left out
INSET_M = 0.02                              # each building is drawn this much smaller, so neighbors do not share faces
UPHILL_Y_M, UPHILL_REACH_M = -18.0, 50.0    # houses behind this line and this close to the plots keep their view, sun and daylight
FACING = 0.3                                # a wall faces the plots when the cosine to their nearest point is above this
PANEL_M, PANEL_FOOT_M, PANEL_MIN_M = 3.0, 0.3, 1.5     # a wall is cut in panels, each from this far above its own ground
OFFSET_M = 0.05                             # a protected face stands this far off its wall


def fetch(folder: Path, bounds: str) -> None:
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
    """The 1 m terrain model, read in the frame of the example."""

    def __init__(self, path: Path, middle: np.ndarray, turn: np.ndarray):
        with Image.open(path) as image:
            self.z = np.asarray(image, dtype=np.float64)
            self.x0, self.y0 = image.tag_v2[33922][3:5]     # the outer corner of the first cell, which is the north-west one
        self.middle, self.turn = middle, turn

    def __call__(self, points) -> np.ndarray:
        at = np.atleast_2d(points)[:, :2] @ self.turn + self.middle
        return map_coordinates(self.z, [self.y0 - at[:, 1] - 0.5, at[:, 0] - self.x0 - 0.5], order=1, mode="nearest")


def terrain(ground: Ground) -> tuple[trimesh.Trimesh, LinearNDInterpolator]:
    """The ground as a sheet of few triangles, and the height of that sheet at a point: points are added where it is farthest from
    the 1 m model until none is off by more than TERRAIN_ERROR_M."""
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
        worst = order[np.r_[True, inside[order][1:] != inside[order][:-1]]]         # the worst point of each triangle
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
    """The walls of a house toward the plots, as upright panels that stand on the slope and lie on no other building."""
    found = []
    ring = np.array(outline.exterior.coords)
    for start, end in zip(ring[:-1], ring[1:]):
        length = np.linalg.norm(end - start)
        if length < 0.8:
            continue
        along = (end - start) / length
        outward = np.array([along[1], -along[0]])                       # the outline runs counter-clockwise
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
