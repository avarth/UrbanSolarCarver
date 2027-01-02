"""Import outlines of sites from DXF and OBJ files, and read terrain heights.

The functions return the outlines and store no site. The app adds them to the
sites and saves the whole list, as it does for a site that the user draws.

Background
----------
Drawing level
    The elevation at which the user draws a site. It is the lowest corner of the
    outlines of the stored sites. Without sites, it is the lowest point of the
    context and the terrain, or 0 without these. The app (`drawingLevel` in
    site_drawing.ts) also counts the corners of the holes. Its level is lower if
    a hole is lower than all outlines.
Placing
    A file from a survey can have elevations far from those of the model. All
    outlines are therefore moved up or down together, until the lowest corner is
    at the drawing level:

        z_new = z - lowest z of all outlines + drawing level

    Outlines that cannot be a site do not count for the lowest z. Those that are
    left out because they overlap do count. The position in plan does not
    change.
Nesting
    An outline inside another one is a hole in it, and an outline inside this
    hole is a site again. In general, an outline inside an odd number of others
    is a hole in the smallest of them. An outline inside an even number of
    others is a site.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import numpy as np
import trimesh
from shapely.geometry import Polygon

from ..errors import InputError
from ..geometry.outlines import read_outlines
from ..geometry.sites import Site, check_site, site_polygon, site_rise
from .api_models import ImportedOutline, OutlinesReply, TerrainHeightsReply
from .site_input import OVERLAP_AREA, site_of
from .project_names import ProjectError
from .uploads import sanitize_file_name

# The imported files are kept here. The service does not read them again.
SITES_FOLDER = "inputs/sites"
JOINED_FOLDER = "inputs/joined"
OUTLINE_EXTENSIONS = (".dxf", ".obj")
# Distance in plan in metres. If the outlines are further away from the other
# inputs, the app shows a warning.
FAR_FROM_INPUTS = 1000.0


def drawing_level(project_folder: Path, site_points: list[list[list[float]]]) -> float:
    """Return the elevation at which the user draws a site, in metres.

    Parameters
    ----------
    project_folder : Path
    site_points : list
        Corners of the outline of each stored site.
    """
    z = [point[2] for points in site_points for point in points]
    if z:
        return float(min(z))
    lows = [bounds[0][2] for bounds in (_bounds_of(project_folder / JOINED_FOLDER / f"{role}.ply") for role in ("context", "terrain"))
            if bounds is not None]
    return float(min(lows)) if lows else 0.0


def _bounds_of(path: Path):
    """Return the bounds of a mesh file, or None if there is no such file."""
    return trimesh.load(str(path), force="mesh").bounds if path.is_file() else None


def placed(outline_points_list: list[np.ndarray], level: float) -> list[np.ndarray]:
    """Return outlines after moving them up or down together.

    Their lowest corner is then at the elevation `level`.
    """
    lowest = min(float(points[:, 2].min()) for points in outline_points_list)
    return [np.column_stack([points[:, :2], points[:, 2] - lowest + level]) for points in outline_points_list]


def nested(outlines: list[np.ndarray]) -> list[tuple[int, list[int]]]:
    """Return which outlines are sites and which are holes in them.

    An outline that touches another one is not inside it.

    Returns
    -------
    list of (int, list of int)
        For each site, its position in `outlines` and the positions of its
        holes.
    """
    polygons = [Polygon(points[:, :2]) for points in outlines]
    around = [[j for j, other in enumerate(polygons) if j != i and other.contains(polygon) and not other.exterior.intersects(polygon.exterior)]
              for i, polygon in enumerate(polygons)]
    holes_of: dict[int, list[int]] = {i: [] for i in range(len(outlines)) if len(around[i]) % 2 == 0}
    for i in range(len(outlines)):
        if len(around[i]) % 2 == 1:
            holes_of[min(around[i], key=lambda j: polygons[j].area)].append(i)
    return [(i, holes_of[i]) for i in sorted(holes_of)]


def _plan_gap(outlines: list[np.ndarray], bounds_list: list[np.ndarray]) -> float | None:
    """Return the distance in plan between the outlines and the other inputs.

    It is the distance between their bounding boxes in metres, and 0 if these
    overlap. None if there are no other inputs.
    """
    if not bounds_list:
        return None
    every = np.vstack(outlines)
    low, high = every[:, :2].min(axis=0), every[:, :2].max(axis=0)
    inputs_low = np.min([bounds[0][:2] for bounds in bounds_list], axis=0)
    inputs_high = np.max([bounds[1][:2] for bounds in bounds_list], axis=0)
    gap = np.maximum(0.0, np.maximum(inputs_low - high, low - inputs_high))
    return float(np.hypot(*gap))


def read_outline_file(store, name: str, file_name: str, data: bytes) -> OutlinesReply:
    """Return the closed polylines of a DXF or OBJ file as outlines for sites.

    The file is stored in inputs/sites/ and replaces an earlier one of the same
    name. An outline is left out if it cannot be a site, or if it overlaps a
    stored site or an earlier outline of the file. If the holes of an outline
    are not valid, for example because they touch, the outline is returned
    without them.

    Parameters
    ----------
    store : ProjectStore
    name : str
    file_name : str
        Name of the uploaded file.
    data : bytes
        Its content.

    Raises
    ------
    ProjectError
        With status 422 if the file is not a DXF or OBJ file, if it cannot be
        read, or if all its outlines are left out. If some were left out because
        of overlaps, the file is stored already.
    """
    clean_name = sanitize_file_name(file_name)
    if Path(clean_name).suffix.lower() not in OUTLINE_EXTENSIONS:
        raise ProjectError("Outlines are imported from DXF or OBJ files.", status_code=422)
    project_folder = store.open(name)
    folder = project_folder / SITES_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    descriptor, upload_name = tempfile.mkstemp(dir=folder, prefix="upload", suffix=Path(clean_name).suffix.lower())
    upload_path = Path(upload_name)
    try:
        with os.fdopen(descriptor, "wb") as upload_file:
            upload_file.write(data)
        try:
            found = read_outlines(upload_path)
        except InputError as error:
            raise ProjectError(str(error).replace(upload_path.name, clean_name), status_code=422) from error
        left_out = [text.replace(upload_path.name, clean_name) for text in found.left_out]
        kept = []
        for number, outline in enumerate(found.outlines, start=1):
            points = np.asarray(outline.points, dtype=float)
            # The height is always valid, so that only the shape of the outline
            # counts.
            reasons = check_site(Site(outline.name, outline.points, _rise(points) + 10.0))
            if reasons:
                left_out.append(f"{outline.name or f'Outline {number}'}: {'; '.join(reasons)}")
            else:
                kept.append((outline.name, points))
        if not kept:
            raise ProjectError(f"No closed polyline in {clean_name} can be a site: {'; '.join(left_out)}.", status_code=422)
        project_json = store.read_project_json(name)
        level = drawing_level(project_folder, [site.points for site in project_json.sites])
        placed_points = placed([points for _, points in kept], level)
        os.replace(upload_path, folder / clean_name)
    finally:
        upload_path.unlink(missing_ok=True)
    other_bounds = [bounds for bounds in (_bounds_of(project_folder / JOINED_FOLDER / f"{role}.ply")
                                          for role in ("max_volume", "context", "terrain")) if bounds is not None]
    gap = _plan_gap(placed_points, other_bounds)
    outlines = []
    taken = [(entry.name, site_polygon(site_of(entry))) for entry in project_json.sites if not check_site(site_of(entry))]
    for index, hole_indices in nested(placed_points):
        outline_name, points = kept[index][0], placed_points[index]
        holes = tuple(tuple(map(tuple, placed_points[hole].tolist())) for hole in hole_indices)
        site = Site(outline_name, tuple(map(tuple, points.tolist())), 1.0, holes)
        hole_reasons = check_site(Site(site.name, site.points, site_rise(site) + 10.0, site.holes)) if holes else []
        if hole_reasons:
            left_out.append(f"the holes of {outline_name or f'Outline {index + 1}'}: {'; '.join(hole_reasons)}")
            site = Site(outline_name, site.points, 1.0)
        polygon = site_polygon(site)
        shown = outline_name or f"Outline {index + 1}"
        over = next((other for other, area in taken if polygon.intersects(area) and polygon.intersection(area).area > OVERLAP_AREA), None)
        if over is not None:
            left_out.append(f"{shown}: it overlaps {over or 'another outline'}")
            continue
        taken.append((shown, polygon))
        outlines.append(ImportedOutline(name=outline_name, points=points.tolist(), area=float(site_polygon(site).area),
                                        rise=float(site_rise(site)), holes=[[list(point) for point in hole] for hole in site.holes]))
    if not outlines:
        raise ProjectError(f"No closed polyline in {clean_name} can be a site: {'; '.join(left_out)}.", status_code=422)
    return OutlinesReply(file=clean_name, unit=found.unit, outlines=outlines, left_out=left_out,
                         distance_from_inputs=gap if gap is not None and gap > FAR_FROM_INPUTS else None)


def _rise(points: np.ndarray) -> float:
    """Return the height difference between the lowest and the highest point."""
    return float(points[:, 2].max() - points[:, 2].min()) if len(points) else 0.0


def terrain_heights(store, name: str, points: list[list[float]]) -> TerrainHeightsReply:
    """Return the elevation of the terrain at points in plan.

    Where the terrain has several surfaces above each other, the highest one
    counts.

    Raises
    ------
    ProjectError
        With status 404 if the project has no terrain.
    """
    path = store.open(name) / JOINED_FOLDER / "terrain.ply"
    if not path.is_file():
        raise ProjectError("The project has no terrain: add it in Inputs to place sites on it.", status_code=404)
    terrain = trimesh.load(str(path), force="mesh")
    xy = np.asarray(points, dtype=float)
    top = float(terrain.bounds[1][2]) + 1.0
    origins = np.column_stack([xy, np.full(len(xy), top)])
    directions = np.tile([0.0, 0.0, -1.0], (len(xy), 1))
    locations, ray_index, _ = terrain.ray.intersects_location(origins, directions, multiple_hits=True)
    heights: list[float | None] = [None] * len(xy)
    for location, index in zip(locations, ray_index):
        z = float(location[2])
        if heights[index] is None or z > heights[index]:
            heights[index] = z
    return TerrainHeightsReply(heights=heights)
