"""Test surfaces picked on the existing surroundings or on the maximum volume, and the names of surface sets
(design/test-surfaces-on-context.md).

A **surface set** is a stored test surface file (inputs/test_surfaces/), as before; project.json's ``surface_sets`` gives it a name to
show (none: the file name without its extension) and, for a set picked in the view, its **picks**: the point clicked on the
surroundings and the direction of the click's ray, in the input files' coordinates.

A pick stands for the **flat piece** under the point: the triangle of the joined surroundings closest to it (within PICK_DISTANCE) and
the triangles reached from it across shared edges whose normal is within FLAT_ANGLE of its own and whose corners lie within
FLAT_DISTANCE of its plane. The piece is turned to face the side it was clicked from (its normal against the ray), whatever the file's
winding: the joined surroundings keep their faces as stored. A set's file is built from its picks again whenever the surroundings
change; a pick that finds no face any more is counted (``picks_lost``) and said in the set's row.

A pick on the maximum volume works the same on the joined maximum volume: the facades and roofs a new building may have at most. While
the maximum volume is made from the sites, such a pick follows its site (follow_sites): the wall it lies on stays picked when the site
is moved, reshaped or given another height.
"""
from __future__ import annotations

import os
import tempfile
from collections import deque
from pathlib import Path

import numpy as np
import trimesh
from shapely.geometry import LinearRing, Point

from ..sites import Site, all_points, hole_points, outline_points, site_polygon
from .api_models import ProjectJson, SurfacePick, SurfaceSetJson
from .project_names import ProjectError

FLAT_ANGLE_DEG = 1.0            # the normals of one flat piece differ by no more than this
FLAT_DISTANCE_M = 0.01          # and its corners lie this close to the clicked triangle's plane
PICK_DISTANCE_M = 0.05          # a pick finds the triangle within this of its point
PICKED_PREFIX = "picked_"
JOINED_MASS = {"context": "inputs/joined/context.ply", "max_volume": "inputs/joined/max_volume.ply"}    # by SurfacePick.on


def shown_name(file_name: str, surface_set: SurfaceSetJson | None) -> str:
    """The name a set is shown by: its own, else the file name without its extension."""
    if surface_set is not None and surface_set.name:
        return surface_set.name
    return Path(file_name).stem


# Corners closer than this are one vertex: modelling tools repeat a vertex where faces meet, a few micrometres apart (the view merges
# them the same way, context_pieces.ts)
SAME_CORNER_DIGITS = 4          # 0.1 mm


def load_picked_masses(project_folder: Path, picks: list[SurfacePick]) -> dict[str, trimesh.Trimesh | None]:
    """What *picks* lie on, by SurfacePick.on: the joined surroundings and the joined maximum volume, each only when a pick is on it."""
    return {on: _load_mass(project_folder / JOINED_MASS[on]) for on in sorted({pick.on for pick in picks})}


def _load_mass(path: Path) -> trimesh.Trimesh | None:
    """A joined mesh, with its faces as stored and the vertices within 0.1 mm of each other merged; None without the file."""
    if not path.is_file():
        return None
    mesh = trimesh.load(str(path), force="mesh", process=True)
    if not isinstance(mesh, trimesh.Trimesh) or not len(mesh.faces):
        return None
    mesh.merge_vertices(merge_tex=True, merge_norm=True, digits_vertex=SAME_CORNER_DIGITS)     # stored vertex normals would keep corners apart
    return mesh


def flat_piece(mesh: trimesh.Trimesh, seed: int) -> np.ndarray:
    """The faces of the flat piece of *seed*: reached from it across shared edges, within FLAT_ANGLE_DEG of its normal (either way
    round: neighbouring faces may be wound opposite) and FLAT_DISTANCE_M of its plane."""
    normals = mesh.face_normals
    seed_normal = normals[seed]
    plane_point = mesh.triangles[seed][0]
    cos_limit = np.cos(np.radians(FLAT_ANGLE_DEG))
    in_plane = np.all(np.abs((mesh.triangles - plane_point) @ seed_normal) <= FLAT_DISTANCE_M, axis=1)
    parallel = np.abs(normals @ seed_normal) >= cos_limit
    eligible = in_plane & parallel
    neighbours: dict[int, list[int]] = {}
    for a, b in mesh.face_adjacency:
        neighbours.setdefault(int(a), []).append(int(b))
        neighbours.setdefault(int(b), []).append(int(a))
    found = {seed}
    queue = deque([seed])
    while queue:
        face = queue.popleft()
        for other in neighbours.get(face, ()):
            if other not in found and eligible[other]:
                found.add(other)
                queue.append(other)
    return np.array(sorted(found), dtype=np.int64)


def picked_mesh(masses: dict[str, trimesh.Trimesh | None], picks: list[SurfacePick]) -> tuple[trimesh.Trimesh | None, int]:
    """The flat pieces of *picks* on *masses* (load_picked_masses), each turned to face its click (two picks of one piece count once),
    as one mesh, and how many picks found no face; None when none did."""
    lost = 0
    parts: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []
    for on in dict.fromkeys(pick.on for pick in picks):
        picks_on = [pick for pick in picks if pick.on == on]
        mass = masses.get(on)
        if mass is None:
            lost += len(picks_on)
            continue
        found, lost_on = _picked_parts(mass, picks_on)
        parts += found
        lost += lost_on
    if not parts:
        return None, lost
    starts = np.cumsum([0, *(len(vertices) for vertices, _faces, _normals in parts)])
    mesh = trimesh.Trimesh(vertices=np.vstack([part[0] for part in parts]),
                           faces=np.vstack([part[1] + start for part, start in zip(parts, starts)]),
                           vertex_normals=np.vstack([part[2] for part in parts]), process=False)
    return mesh, lost


def _picked_parts(context: trimesh.Trimesh, picks: list[SurfacePick]) -> tuple[list[tuple[np.ndarray, np.ndarray, np.ndarray]], int]:
    """The vertices, faces and vertex normals of each flat piece of *picks* on one mesh, and how many picks found no face."""
    points = np.asarray([pick.point for pick in picks], dtype=float)
    _closest, distances, triangles = trimesh.proximity.closest_point(context, points)
    lost = 0
    faces_by_piece: dict[int, tuple[np.ndarray, bool]] = {}
    taken: set[int] = set()
    for pick, distance, triangle in zip(picks, distances, triangles):
        if not np.isfinite(distance) or distance > PICK_DISTANCE_M:
            lost += 1
            continue
        if int(triangle) in taken:
            continue
        piece = flat_piece(context, int(triangle))
        taken.update(int(face) for face in piece)
        facing = context.face_normals[int(triangle)]
        flip = float(np.dot(facing, np.asarray(pick.ray, dtype=float))) > 0.0      # the normal points away from the viewer
        faces_by_piece[int(triangle)] = (piece, flip)
    # Each piece has corners of its own, carrying its normal: the engine's loader merges corners only where their normals agree too,
    # so pieces that touch stay apart. Merged, they would be one surface, which the sampling skips as non-planar and whose winding
    # the loader makes agree across the shared edge (a canopy seen from above turned down to agree with its wall seen from the east).
    parts = []
    for seed, (piece, flip) in faces_by_piece.items():
        wanted = context.face_normals[seed] * (-1.0 if flip else 1.0)
        corners = context.triangles[piece]
        against = context.face_normals[piece] @ wanted < 0.0          # wound against its piece: turned with it
        corners[against] = corners[against][:, ::-1]
        part = trimesh.Trimesh(vertices=corners.reshape(-1, 3), faces=np.arange(3 * len(corners)).reshape(-1, 3), process=True)
        parts.append((part.vertices, part.faces, np.tile(wanted, (len(part.vertices), 1))))
    return parts, lost


def follow_sites(project_json: ProjectJson, before: list[Site], after: list[Site]) -> None:
    """Move each pick that lies on a site of *before* to the same wall, or the top, of the site of that name in *after*, at the same share
    of the wall's length and height. A pick stays where it is when the site is gone or has another number of vertices: the wall it lies on
    may still be there (a vertex added to an edge), and else the pick is counted as lost."""
    after_by_name = {site.name: site for site in after}
    for surface_set in project_json.surface_sets.values():
        for index, pick in enumerate(surface_set.picks or []):
            if pick.on != "max_volume":
                continue
            for site in before:
                place = _place_on_site(site, np.asarray(pick.point, dtype=float))
                if place is None:
                    continue
                moved = after_by_name.get(site.name)
                if moved is not None and moved != site and [len(ring) for ring in _rings(moved)] == [len(ring) for ring in _rings(site)]:
                    surface_set.picks[index] = _pick_at(moved, place)
                break


def _rings(site: Site) -> list[np.ndarray]:
    return [outline_points(site), *hole_points(site)]


def _top_of(site: Site) -> float:
    return float(all_points(site)[:, 2].min()) + site.height


def _place_on_site(site: Site, point: np.ndarray) -> tuple[int, int, float, float] | str | None:
    """Where *point* lies on the site's volume, within PICK_DISTANCE: (ring, edge, share of its length, share of the height from the
    ground to the top), "top", or None when it is not on the site."""
    top = _top_of(site)
    if abs(point[2] - top) <= PICK_DISTANCE_M and site_polygon(site).contains(Point(point[:2])):
        return "top"
    for ring_index, ring in enumerate(_rings(site)):
        for edge, (start, end) in enumerate(zip(ring, np.roll(ring, -1, axis=0))):
            along = end[:2] - start[:2]
            share = float(np.clip((point[:2] - start[:2]) @ along / (along @ along), 0.0, 1.0))
            if np.hypot(*(start[:2] + share * along - point[:2])) > PICK_DISTANCE_M:
                continue
            ground = start[2] + share * (end[2] - start[2])
            if ground - PICK_DISTANCE_M <= point[2] <= top + PICK_DISTANCE_M:
                return ring_index, edge, share, float(np.clip((point[2] - ground) / (top - ground), 0.0, 1.0))
    return None


def _pick_at(site: Site, place: tuple[int, int, float, float] | str) -> SurfacePick:
    """The pick of a place (_place_on_site) on *site*, seen from outside."""
    top, polygon = _top_of(site), site_polygon(site)
    if isinstance(place, str):
        inside = polygon.representative_point()
        return SurfacePick(point=[inside.x, inside.y, top], ray=[0.0, 0.0, -1.0], on="max_volume")
    ring_index, edge, share, share_of_height = place
    ring = _rings(site)[ring_index]
    start, end = ring[edge], ring[(edge + 1) % len(ring)]
    x, y, ground = start + share * (end - start)
    inward = np.array([start[1] - end[1], end[0] - start[0]]) / np.hypot(*(end[:2] - start[:2]))     # left of the edge
    counter_clockwise = LinearRing(ring[:, :2]).is_ccw
    if counter_clockwise != (ring_index == 0):      # left of an edge is the building's side round a counter-clockwise outline or a clockwise hole
        inward = -inward
    return SurfacePick(point=[float(x), float(y), float(ground + share_of_height * (top - ground))], ray=[*map(float, inward), 0.0], on="max_volume")


def written_with_pieces_apart(path: Path) -> bool:
    """Whether a picked set's file carries a normal per corner (write_set_file); one written before keeps touching pieces merged."""
    with open(path, "rb") as ply_file:
        return b"property float nx" in ply_file.read(1024).split(b"end_header")[0]


def next_picked_file_name(recorded_names) -> str:
    """picked_<n>.ply with the lowest n not stored yet (letter case ignored)."""
    taken = {name.lower() for name in recorded_names}
    number = 1
    while f"{PICKED_PREFIX}{number}.ply" in taken:
        number += 1
    return f"{PICKED_PREFIX}{number}.ply"


def write_set_file(path: Path, mesh: trimesh.Trimesh) -> None:
    """Write a set's mesh, with float64 positions and a normal per corner (write_joined_ply), through a temporary file in its folder,
    so a reader never sees a partial file."""
    from .test_surfaces import write_joined_ply      # test_surfaces builds on this module
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(dir=path.parent, prefix="picked-", suffix=".tmp.ply")
    os.close(descriptor)
    try:
        write_joined_ply([mesh], Path(temporary_name))
        os.replace(temporary_name, path)
    finally:
        Path(temporary_name).unlink(missing_ok=True)


def checked_set_name(name: str, project_json: ProjectJson, own_file: str | None) -> str:
    """*name* trimmed, refused (422) when empty, longer than 80 characters, or shown by another set already (letter case ignored)."""
    trimmed = name.strip()
    if not trimmed:
        raise ProjectError("A surface set needs a name.", status_code=422)
    if len(trimmed) > 80:
        raise ProjectError("A surface set's name has at most 80 characters.", status_code=422)
    from .test_surfaces import ROLE
    for other in project_json.input_files.get(ROLE, {}):
        if other != own_file and shown_name(other, project_json.surface_sets.get(other)).lower() == trimmed.lower():
            raise ProjectError(f"Another surface set is named '{trimmed}'.", status_code=422)
    return trimmed


def next_picked_name(project_json: ProjectJson) -> str:
    """"Picked n" with the lowest n no set is shown by."""
    from .test_surfaces import ROLE
    shown = {shown_name(file_name, project_json.surface_sets.get(file_name)).lower() for file_name in project_json.input_files.get(ROLE, {})}
    number = 1
    while f"picked {number}" in shown:
        number += 1
    return f"Picked {number}"
