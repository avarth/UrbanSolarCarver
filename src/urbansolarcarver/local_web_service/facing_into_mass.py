"""Inspect's check for test surfaces facing into a mass, run only when the user asks for it.

A test surface that faces into the context gives a run no error, but its points are always shaded (the context drops every ray
that meets it) and the criterion barely protects them. For each triangle of a test surface file, as ``load_mesh`` reads it (the
triangles and surfaces Inspect shows), the point FRONT_BACK_REACH_M in front of its centre along its normal and the point as far
behind are tested: the triangle faces into a mass when the front point is inside a mass and the back point is inside none. A
surface is flagged when such triangles hold more than half of its area. Not flagged, since it can be meant or flipping would not
help: a surface with both points inside (buried) or both outside, and a triangle facing up (normal z above MAX_FLAGGED_NORMAL_Z:
ground under a building or a courtyard floor, which turned over would face down).

The only mass is the joined context. The maximum volume is not one: it is what a run carves, so a window facing it is the usual
case (a run cuts the volume away for it). The context's orientation is not trusted (nothing in a run reads it, and a CAD export
with a corner per face cannot have its normals fixed), so a point is inside it when the engine's winding number test
(``solar_check.points_inside``) finds it inside the mesh or inside the mesh with its faces reversed. A reply is kept until the
test surface file or the context file changes.
"""
from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from pathlib import Path

import numpy as np
import trimesh

from ..errors import InputError
from ..geometry.io import load_mesh
from . import input_file_changes, inspection, test_surfaces
from .api_models import FacingIntoMassReply
from .criteria import OPTIONAL_SERVICE_PATHS
from .projects import ProjectError, ProjectStore

FRONT_BACK_REACH_M = 0.05
MAX_FLAGGED_NORMAL_Z = 0.1          # a triangle whose normal rises more than this is never flagged: turned over it would face down
# The masses in the order a reply names them, with the joined file of each in the project folder.
MASS_FILES = (("context", OPTIONAL_SERVICE_PATHS["context"][1]),)
KEPT_REPLY_COUNT = 16
INSIDE_TEST_FAILED_TEXT = "The check could not run on the GPU just now. Try again in a moment."
_log = logging.getLogger(__name__)

_kept: OrderedDict[tuple, FacingIntoMassReply] = OrderedDict()
_kept_lock = threading.Lock()


def surfaces_facing_into(mesh: trimesh.Trimesh, surface_of_face: np.ndarray, surface_count: int,
                         masses: list[trimesh.Trimesh]) -> np.ndarray:
    """Whether each of the *surface_count* surfaces of *mesh* faces into one of *masses* (the rule of the module docstring)."""
    from ..envelope.solar_check import points_inside
    flagged = np.zeros(surface_count, dtype=bool)
    areas = np.asarray(mesh.area_faces, dtype=float)
    usable = (areas > 0) & (mesh.face_normals[:, 2] <= MAX_FLAGGED_NORMAL_Z)
    if not masses or not usable.any():
        return flagged
    centres = mesh.triangles_center[usable]
    normals = mesh.face_normals[usable]
    points = np.vstack([centres + FRONT_BACK_REACH_M * normals, centres - FRONT_BACK_REACH_M * normals])
    inside = np.zeros(len(points), dtype=bool)
    try:
        for mass in masses:
            reversed_mass = mass.copy()
            reversed_mass.invert()
            inside |= points_inside(points, mass) | points_inside(points, reversed_mass)
    # A Warp or CUDA failure (memory, a driver reset) arrives as a RuntimeError (torch's out-of-memory error is one too): not the
    # user's file, so not a 500. Any other error is a bug and stays one.
    except (NotImplementedError, RecursionError):
        raise                       # RuntimeErrors too, but bugs: not a failure to try again
    except RuntimeError as error:
        _log.warning("The facing-into-the-context check could not run: %s", error)
        raise ProjectError(INSIDE_TEST_FAILED_TEXT, status_code=503) from error
    front_inside, back_inside = np.split(inside, 2)
    facing_in = np.zeros(len(areas), dtype=bool)
    facing_in[usable] = front_inside & ~back_inside
    surfaces = np.asarray(surface_of_face, dtype=np.int64)
    area_in = np.bincount(surfaces, weights=np.where(facing_in, areas, 0.0), minlength=surface_count)
    area_all = np.bincount(surfaces, weights=areas, minlength=surface_count)
    return area_in > 0.5 * area_all


def check_test_surface_file(store: ProjectStore, name: str, file_name: str) -> FacingIntoMassReply:
    """The surfaces of the test surface file *file_name* that face into the context, kept until the file or the context file
    changes. ProjectError 404 for a file that is not a recorded test surface file or not in the folder, 422 when it or a
    mass cannot be read."""
    path = input_file_changes.input_file_path(store, name, test_surfaces.ROLE, file_name)
    if not path.is_file():
        raise ProjectError(f"There is no {test_surfaces.ROLE} file named '{file_name}'.", status_code=404)
    project_folder = store.open(name)
    mass_paths = [(mass, project_folder / relative) for mass, relative in MASS_FILES]
    key = (_file_state(path), *(_file_state(mass_path) for _mass, mass_path in mass_paths))
    with _kept_lock:
        found = _kept.get(key)
        if found is not None:
            _kept.move_to_end(key)
            return found
    inspected = inspection._inspect_or_refuse(path, test_surfaces.ROLE)
    masses_tested, masses = [], []
    for mass, mass_path in mass_paths:
        if not mass_path.is_file():
            continue
        try:
            masses.append(load_mesh(str(mass_path), fix_normals=False))
        except (InputError, OSError) as error:
            raise ProjectError(f"The {mass.replace('_', ' ')} cannot be read: {error}", status_code=422) from error
        masses_tested.append(mass)
    mesh = inspected.mesh()
    surface_count = int(inspected.summary.surface_count or 0)
    flagged = surfaces_facing_into(mesh, inspected.surface_of_face, surface_count, masses)
    area = np.bincount(inspected.surface_of_face, weights=mesh.area_faces, minlength=surface_count)
    reply = FacingIntoMassReply(file_name=file_name, version=inspected.summary.version, surface_count=surface_count,
                                surfaces=np.flatnonzero(flagged).tolist(), area_m2=float(area[flagged].sum()),
                                masses=masses_tested)
    with _kept_lock:
        _kept[key] = reply
        while len(_kept) > KEPT_REPLY_COUNT:
            _kept.popitem(last=False)
    return reply


def _file_state(path: Path) -> tuple[str, int, int] | None:
    """The path, size and modification time of *path*, or None when there is no such file."""
    try:
        status = path.stat()
    except OSError:
        return None
    return str(path), status.st_size, status.st_mtime_ns
