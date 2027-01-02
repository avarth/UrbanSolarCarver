"""Find test surfaces that face into an existing building.

An example is a facade that was drawn the wrong way round. Its test points look
into the building and are always in shadow. A run gives no error for such a
surface, but the criterion hardly protects it. The user starts this check in the
Inspect workspace.

For each triangle, one point is tested just in front of its centre and one just
behind it. The triangle faces into a building if the front point is inside the
context and the back point is not. A test surface is reported if this is so for
more than half of its area. Three cases are not reported:

- Both points are inside. Turning the surface would not help.
- Both points are outside. This includes a facade that faces the building from
  more than `FRONT_BACK_REACH_M` in front of it.
- The normal of the triangle rises by more than about 6 degrees above the
  horizontal. Examples are a courtyard floor and the ground below a building.
  Turned over, they would face down. A facade that leans outwards by more than
  this angle is not reported either if it was drawn the wrong way round.

Only the context is tested. Test surfaces may face into the maximum volume,
because a run carves it for them.

Notes
-----
`points_inside` uses the winding number. It tells how many times a mesh encloses
a point: 1 inside a closed body, 0 outside. Its sign depends on the direction of
the triangles. Those of a context can face either way. The test is therefore
done twice, for the mesh and for a copy with all triangles reversed. A point is
inside if one of the two finds it inside. Buildings with gaps, such as a missing
floor, still have an inside. A single wall has none. Two copies of a building
that face opposite ways cancel each other.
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

# Distance of the two tested points from the triangle.
FRONT_BACK_REACH_M = 0.05
# A triangle faces up if the z of its unit normal is above this. The normal then
# rises by more than about 6 degrees above the horizontal.
MAX_FLAGGED_NORMAL_Z = 0.1
# Meshes that are tested, each with its joined file in the project folder.
MASS_FILES = (("context", OPTIONAL_SERVICE_PATHS["context"][1]),)
# Number of results that are kept in memory.
KEPT_REPLY_COUNT = 16
INSIDE_TEST_FAILED_TEXT = "The check could not run on the GPU just now. Try again in a moment."
_log = logging.getLogger(__name__)

_kept: OrderedDict[tuple, FacingIntoMassReply] = OrderedDict()
_kept_lock = threading.Lock()


def surfaces_facing_into(mesh: trimesh.Trimesh, surface_of_face: np.ndarray, surface_count: int,
                         masses: list[trimesh.Trimesh]) -> np.ndarray:
    """Return which surfaces of a mesh face into another mesh.

    The module docstring explains the rule.

    Parameters
    ----------
    mesh : trimesh.Trimesh
    surface_of_face : (T,) int array
        Number of the surface for each triangle.
    surface_count : int
    masses : list of trimesh.Trimesh
        Meshes of existing buildings. Their triangles can face either way.

    Returns
    -------
    (surface_count,) bool array

    Raises
    ------
    ProjectError
        If the test fails on the graphics card, for example because its memory
        is full (status 503). Trying again can help.
    """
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
    # Warp and torch raise a RuntimeError for a fault of the graphics card, such
    # as full memory. The two errors here are also RuntimeErrors, but they mean
    # a fault in the program. They must not be reported as something to try
    # again.
    except (NotImplementedError, RecursionError):
        raise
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
    """Return the test surfaces of a file that face into an existing building.

    The result is kept until the file or the context changes.

    Raises
    ------
    ProjectError
        With status 404 if there is no such file. With 422 if it or the context
        cannot be read. With 503 if the test fails on the graphics card.
    """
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
    """Return path, size and time of the last change of a file.

    None if there is no such file.
    """
    try:
        status = path.stat()
    except OSError:
        return None
    return str(path), status.st_size, status.st_mtime_ns
