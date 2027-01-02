"""Make test surfaces from picks on a mesh, and name surface sets.

A pick is a point on the context or the maximum volume that the user has
clicked. It stands for a flat piece of the mesh. This is the clicked triangle
with all connected triangles that lie in the same plane, such as the wall of a
building. The side that the user saw becomes the front of the test surface. The
direction of the triangles is not used, because those of a context can face
either way.

The project keeps the picks. When the context or the maximum volume changes, the
test surfaces are built from them again. A pick can then be lost, because there
is no face at its point any more. If the maximum volume is made from sites, a
pick moves with its site (`follow_sites`).

All coordinates are those of the input files, in metres.
"""
from __future__ import annotations

import os
import tempfile
from collections import deque
from pathlib import Path

import numpy as np
import trimesh
from shapely.geometry import LinearRing, Point

from ..geometry.sites import Site, all_points, hole_points, outline_points, site_polygon
from .api_models import ProjectJson, SurfacePick, SurfaceSetJson
from .project_names import ProjectError

# Largest angle between the clicked triangle and another one of its flat piece.
FLAT_ANGLE_DEG = 1.0
# Largest distance of a corner of the flat piece from the plane of the clicked
# triangle.
FLAT_DISTANCE_M = 0.01
# Largest distance between a pick and the triangle that it finds.
PICK_DISTANCE_M = 0.05
PICKED_PREFIX = "picked_"
# Joined file for each value of `SurfacePick.on`.
JOINED_MASS = {"context": "inputs/joined/context.ply", "max_volume": "inputs/joined/max_volume.ply"}


def shown_name(file_name: str, surface_set: SurfaceSetJson | None) -> str:
    """Return the name of a surface set in the app.

    Without a name of its own, this is the file name without the extension.
    """
    if surface_set is not None and surface_set.name:
        return surface_set.name
    return Path(file_name).stem


# Modelling tools can store the corner of adjacent faces as several vertices, a
# few micrometres apart. Vertices count as one if their coordinates are equal
# after rounding to this number of decimals, which is 0.1 mm. The app must round
# to the same length (SAME_CORNER_M in context_pieces.ts).
SAME_CORNER_DIGITS = 4


def load_picked_masses(project_folder: Path, picks: list[SurfacePick]) -> dict[str, trimesh.Trimesh | None]:
    """Return the meshes that some picks are on.

    Returns
    -------
    dict
        Mesh for each value of `SurfacePick.on` that occurs. None if the project
        has no such mesh.
    """
    return {on: _load_mass(project_folder / JOINED_MASS[on]) for on in sorted({pick.on for pick in picks})}


def _load_mass(path: Path) -> trimesh.Trimesh | None:
    """Return the mesh of a joined file, or None if there is none.

    The triangles face as they do in the file.
    """
    if not path.is_file():
        return None
    mesh = trimesh.load(str(path), force="mesh", process=True)
    if not isinstance(mesh, trimesh.Trimesh) or not len(mesh.faces):
        return None
    # The two options merge vertices even if the file gives them different
    # texture coordinates or normals.
    mesh.merge_vertices(merge_tex=True, merge_norm=True, digits_vertex=SAME_CORNER_DIGITS)
    return mesh


def flat_piece(mesh: trimesh.Trimesh, seed: int) -> np.ndarray:
    """Return the triangles of the flat piece around a triangle.

    The piece grows from the triangle to its neighbours as long as they lie in
    its plane. Neighbours share an edge that no third triangle uses. A neighbour
    that faces the opposite way belongs to the piece too.

    Parameters
    ----------
    mesh : trimesh.Trimesh
    seed : int
        Number of the first triangle.

    Returns
    -------
    int array
        Numbers of the triangles, in ascending order.
    """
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
    """Return the flat pieces of some picks as one mesh.

    Each piece faces the side from which it was clicked. Several picks on one
    piece count once. If they are from both sides, the first one decides.

    Parameters
    ----------
    masses : dict
        From `load_picked_masses`.
    picks : list of SurfacePick

    Returns
    -------
    trimesh.Trimesh or None
        None if no pick finds a face.
    int
        Number of picks that find no face.
    """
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
    """Return the flat pieces of the picks on one mesh.

    Returns
    -------
    list of tuple
        Vertices, triangles and vertex normals of each piece.
    int
        Number of picks that find no face.
    """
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
        # The ray points away from the viewer. So does the normal if the
        # product is positive.
        flip = float(np.dot(facing, np.asarray(pick.ray, dtype=float))) > 0.0
        faces_by_piece[int(triangle)] = (piece, flip)
    # Each piece gets its own vertices with its own normal. `load_mesh` merges
    # vertices only if their normals are equal, so pieces that touch at an angle
    # stay separate surfaces. Merged, they would count as one surface that is
    # not flat, and a run would leave it out. `load_mesh` would also make them
    # face the same way and could reverse one of them.
    parts = []
    for seed, (piece, flip) in faces_by_piece.items():
        wanted = context.face_normals[seed] * (-1.0 if flip else 1.0)
        corners = context.triangles[piece]
        # Triangles that face the other way than their piece.
        against = context.face_normals[piece] @ wanted < 0.0
        corners[against] = corners[against][:, ::-1]
        part = trimesh.Trimesh(vertices=corners.reshape(-1, 3), faces=np.arange(3 * len(corners)).reshape(-1, 3), process=True)
        parts.append((part.vertices, part.faces, np.tile(wanted, (len(part.vertices), 1))))
    return parts, lost


def follow_sites(project_json: ProjectJson, before: list[Site], after: list[Site]) -> None:
    """Move the picks on the volumes of sites after the sites have changed.

    A pick moves to the same wall, or to the roof, of the site with the same
    name. Its position along the wall and its height stay the same in
    proportion. A pick stays in place if its site is gone or has another number
    of corners. The wall can still be there, for example if only a corner was
    added elsewhere. If it is not, the pick is lost.

    Parameters
    ----------
    project_json : ProjectJson
        Its picks are changed in place.
    before, after : list of Site
    """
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
    """Return where a point lies on the volume of a site.

    Returns
    -------
    tuple, str or None
        For a wall: number of the ring, number of the edge, position along the
        edge and height between ground and roof, the last two from 0 to 1. Ring
        0 is the outline, the others are holes. "top" for the roof. None if the
        point is not within `PICK_DISTANCE_M` of a wall or the roof.
    """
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
    """Return the pick for a place on a site, as if clicked from outside.

    `place` comes from `_place_on_site`. For a roof, the result is some point of
    the roof and not the one that was clicked.
    """
    top, polygon = _top_of(site), site_polygon(site)
    if isinstance(place, str):
        inside = polygon.representative_point()
        return SurfacePick(point=[inside.x, inside.y, top], ray=[0.0, 0.0, -1.0], on="max_volume")
    ring_index, edge, share, share_of_height = place
    ring = _rings(site)[ring_index]
    start, end = ring[edge], ring[(edge + 1) % len(ring)]
    x, y, ground = start + share * (end - start)
    # Horizontal unit vector to the left of the edge. The volume of the site is
    # on this side for a counter-clockwise outline and for a clockwise hole.
    inward = np.array([start[1] - end[1], end[0] - start[0]]) / np.hypot(*(end[:2] - start[:2]))
    counter_clockwise = LinearRing(ring[:, :2]).is_ccw
    if counter_clockwise != (ring_index == 0):
        inward = -inward
    return SurfacePick(point=[float(x), float(y), float(ground + share_of_height * (top - ground))], ray=[*map(float, inward), 0.0], on="max_volume")


def written_with_pieces_apart(path: Path) -> bool:
    """Return whether the file of a picked surface set has vertex normals.

    Files of older projects have none. Pieces that touch are one surface in
    them.
    """
    with open(path, "rb") as ply_file:
        return b"property float nx" in ply_file.read(1024).split(b"end_header")[0]


def next_picked_file_name(recorded_names) -> str:
    """Return the first free name of picked_1.ply, picked_2.ply and so on."""
    taken = {name.lower() for name in recorded_names}
    number = 1
    while f"{PICKED_PREFIX}{number}.ply" in taken:
        number += 1
    return f"{PICKED_PREFIX}{number}.ply"


def write_set_file(path: Path, mesh: trimesh.Trimesh) -> None:
    """Write the file of a surface set in one step.

    Nobody can read an unfinished file, because it is written under another name
    first. `joined_ply_bytes` describes the format.
    """
    # An import at the top of the file would be circular, because
    # test_surfaces.py imports this module through criteria.py.
    from .test_surfaces import write_joined_ply
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(dir=path.parent, prefix="picked-", suffix=".tmp.ply")
    os.close(descriptor)
    try:
        write_joined_ply([mesh], Path(temporary_name))
        os.replace(temporary_name, path)
    finally:
        Path(temporary_name).unlink(missing_ok=True)


def checked_set_name(name: str, project_json: ProjectJson, own_file: str | None) -> str:
    """Check a name for a surface set and remove spaces at its ends.

    Parameters
    ----------
    name : str
    project_json : ProjectJson
    own_file : str or None
        File of the set that gets the name. None for a new set.

    Raises
    ------
    ProjectError
        If the name is empty, has more than 80 characters or belongs to another
        set (status 422). Upper and lower case count as the same.
    """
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
    """Return the first free name of "Picked 1", "Picked 2" and so on."""
    from .test_surfaces import ROLE
    shown = {shown_name(file_name, project_json.surface_sets.get(file_name)).lower() for file_name in project_json.input_files.get(ROLE, {})}
    number = 1
    while f"picked {number}" in shown:
        number += 1
    return f"Picked {number}"
