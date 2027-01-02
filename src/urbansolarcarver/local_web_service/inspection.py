"""Check the input meshes for the Inspect workspace and turn test surfaces.

A body is a group of connected triangles. Two triangles are connected if they
share an edge that no third triangle uses. In a file of test surfaces, each body
is a test surface.

A run can find fewer bodies than this check, because it reads the joined files.
In the joined file of a criterion, two panels are one surface if they lie in one
plane, face the same side and share a whole edge. This check can count them as
two, for example if they are in separate files or in a GLB file. For context,
terrain and maximum volume, a run also merges vertices at the same place that
the file keeps apart.

Turning a test surface makes it face the other way. The file is written again in
its own format and read back. It replaces the stored file only if the result is
as expected. A copy of the file from before the first change is kept for
"Restore original". The surfaces of a file that is closed as a whole cannot be
turned, because `load_mesh` always turns them outwards.

A request to turn or to restore names the version of the file that the user saw.
It is refused if the file has changed since. The version is the SHA-256 of the
file, a checksum that changes with the content.

Reading a large mesh takes seconds. The results are therefore kept in memory
until the file changes. Their arrays are shared and read-only.
"""
from __future__ import annotations

import contextlib
import filecmp
import json
import os
import shutil
import struct
import tempfile
import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import trimesh

from ..errors import InputError
from ..geometry.io import float32_resolution, load_mesh, save_mesh
from ..geometry.outlines import save_dxf_faces
from ..geometry.surface_sampling import skip_reasons
from . import input_file_changes, stored_files, test_surfaces
from .api_models import InspectedFile, InspectReply, ProjectJson
from .joined_files import stored_file_path
from .project_names import ProjectError
from .projects import MESH_ROLES, OPTIONAL_MESH_ROLES, ProjectStore

ORIGINALS_FOLDER = test_surfaces.ORIGINALS_FOLDER
# The arrays of numbers after the header must start at a multiple of 4 bytes.
HEADER_ALIGNMENT_BYTES = 4
# The origin of the geometry for the app is the lowest corner of the bounds,
# rounded down to a multiple of this.
FRAME_STEP_M = 1.0
# Limits for the results in memory. Those that were not used for the longest
# time are removed first. A million triangles take about 100 MB.
KEPT_FILE_COUNT = 32
KEPT_TRIANGLE_COUNT = 5_000_000
# Largest differences between a written file and the same file read back.
# For formats with float32 numbers, `_corner_tolerance` allows more for the
# positions. The limit for the normals is the same for all formats.
NORMAL_TOLERANCE = 1e-6
POSITION_TOLERANCE_M = 1e-6
# Decimals of the coordinates in an OBJ file.
OBJ_DECIMALS = 10


class StoredFileChanged(ProjectError):
    """Error for a request that names an earlier version of a file (status 409).

    The request was not carried out. Files that the user changed in the project
    folder are already built in by then.
    """

    def __init__(self, message: str):
        super().__init__(message, status_code=409)


CHANGED_SINCE_TURNED = "The file changed in the project folder since its surfaces were turned, so nothing was saved."
CHANGED_SINCE_READ = "The file changed in the project folder since the check of the geometry read it, so nothing was restored."


@dataclass(frozen=True)
class FileInspection:
    """Results of the check of one input mesh.

    Attributes
    ----------
    summary : InspectedFile
        Its `original_kept` and `made_in_app` depend on the project and are not
        set here.
    vertices, faces : array or None
        Only for a file of test surfaces.
    surface_of_face : int32 array or None
        Number of the test surface that each triangle belongs to.
    left_out : tuple of str or None
        One entry for each test surface: the reason why a run leaves it out (see
        `skip_reasons`), or None if the run uses it. Empty for other roles.
    """
    summary: InspectedFile
    vertices: np.ndarray | None = None
    faces: np.ndarray | None = None
    surface_of_face: np.ndarray | None = None
    left_out: tuple[str | None, ...] = ()

    @property
    def kept_triangle_count(self) -> int:
        return 0 if self.faces is None else len(self.faces)

    def mesh(self) -> trimesh.Trimesh:
        """Return the triangles as a new mesh.

        trimesh keeps what it calculates, such as normals, in the mesh. With a
        new mesh for each call, this memory is freed after use.

        Raises
        ------
        ValueError
            If the file does not hold test surfaces.
        """
        if self.vertices is None or self.faces is None:
            raise ValueError(f"'{self.summary.file_name}' has no triangles to show.")
        return trimesh.Trimesh(vertices=self.vertices, faces=self.faces, process=False)


_kept: OrderedDict[tuple[str, int, int], FileInspection] = OrderedDict()
# Number of triangles in `_kept`.
_kept_triangles = 0
_kept_lock = threading.Lock()


def inspect_file(path: Path, role: str, digest: str | None = None) -> FileInspection:
    """Return the results of the check of an input mesh.

    Parameters
    ----------
    path : Path
    role : str
    digest : str or None
        SHA-256 of the file if the caller knows it. Results in memory are then
        used only if they belong to this digest. Without it, only the size and
        the time of the last change are compared.

    Raises
    ------
    InputError
        If the file cannot be read as a mesh.
    OSError
        If the file is missing or cannot be opened.
    """
    status = Path(path).stat()
    key = (str(path), status.st_size, status.st_mtime_ns)
    with _kept_lock:
        found = _kept.get(key)
        if found is not None and (digest is None or found.summary.version == digest):
            _kept.move_to_end(key)
            return found
    version = digest if digest is not None else test_surfaces.content_digest(Path(path))
    mesh = load_mesh(str(path), fix_normals=role not in OPTIONAL_MESH_ROLES)
    inspected = _inspect_mesh(mesh, Path(path).name, role, version)
    _keep(key, inspected)
    return inspected


def _keep(key: tuple[str, int, int], inspected: FileInspection) -> None:
    """Keep results in memory and remove older ones above the limits.

    The newest results stay, even if they alone are above the limit.
    """
    global _kept_triangles
    with _kept_lock:
        replaced = _kept.pop(key, None)
        if replaced is not None:
            _kept_triangles -= replaced.kept_triangle_count
        _kept[key] = inspected
        _kept_triangles += inspected.kept_triangle_count
        while len(_kept) > 1 and (len(_kept) > KEPT_FILE_COUNT or _kept_triangles > KEPT_TRIANGLE_COUNT):
            _, left = _kept.popitem(last=False)
            _kept_triangles -= left.kept_triangle_count


def project_inspection(store: ProjectStore, name: str) -> InspectReply:
    """Return the results of the check for all mesh files of a project.

    They are in the order of the roles and then of the file names. A file that
    is missing from the folder is left out. A file that cannot be read has its
    `problem` set.

    Raises
    ------
    ProjectError
        If there is no such project (status 404) or project.json cannot be read
        (422).
    """
    project_folder = store.open(name)
    with store.project_lock(name):
        project_json = store.read_project_json(name)
        file_names = {role: sorted(project_json.input_files.get(role, {})) for role in MESH_ROLES}
    files = []
    for role in MESH_ROLES:
        for file_name in file_names[role]:
            path = stored_file_path(project_folder, role, file_name)
            if not path.is_file():
                continue
            try:
                summary = inspect_file(path, role).summary
            except (InputError, OSError) as error:
                files.append(_unreadable_summary(role, path, error))
                continue
            if role == test_surfaces.ROLE:
                summary = _as_in_project(summary, project_folder, project_json)
            files.append(summary)
    return InspectReply(files=files)


def save_turned_surfaces(store: ProjectStore, name: str, file_name: str, surfaces: list[int], *, version: str) -> InspectedFile:
    """Turn surfaces of a test surface file to face the other way.

    The new file replaces the stored one only if `load_mesh` reads it with the
    same triangles, the same corners and the expected normals. The joined files
    of all criteria and studies that use the file are built again, and their
    results go out of date. The caller must make sure that no run of the project
    is active.

    A copy of the stored file is kept before the first change. The copy is
    deleted when the user restores, removes or replaces the file. The file can
    be replaced by an upload or in the project folder.

    Parameters
    ----------
    store : ProjectStore
    name, file_name : str
    surfaces : list of int
        Numbers of the surfaces, from 0.
    version : str
        `InspectedFile.version` of the file in which the user chose the
        surfaces.

    Returns
    -------
    InspectedFile

    Raises
    ------
    StoredFileChanged
        If the file has changed since (status 409).
    ProjectError
        With status 404 if there is no such file. With 422 if it cannot be read,
        is closed as a whole or was made in the app, or if a number is not
        valid. Also with 422 if another file of the same criterion or study
        cannot be read. With 500 if the new file is not as expected, or if it or
        a joined file could not be written. Nothing is saved in these cases.
    """
    with store.project_lock(name):
        project_folder = store.open(name)
        path = input_file_changes.input_file_path(store, name, test_surfaces.ROLE, file_name)
        inspected = _inspect_version_or_refuse(store, name, path, version, CHANGED_SINCE_TURNED)
        made_in_app = _made_in_app(store.read_project_json(name), file_name)
        if made_in_app is not None:
            raise ProjectError(NOT_FLIPPED_MADE_IN_APP[made_in_app], status_code=422)
        if not inspected.summary.flippable:
            raise ProjectError("This file is a closed mesh, so its surfaces always face outward and cannot be flipped.",
                               status_code=422)
        surface_count = int(inspected.summary.surface_count)
        turned_surfaces = sorted(set(surfaces))
        if not turned_surfaces or turned_surfaces[0] < 0 or turned_surfaces[-1] >= surface_count:
            raise ProjectError(f"Name at least one surface of the file, numbered from 0 to {surface_count - 1}; got {surfaces}.", status_code=422)
        mesh = inspected.mesh()
        is_turned = np.isin(inspected.surface_of_face, turned_surfaces)
        faces = mesh.faces.copy()
        faces[is_turned] = faces[is_turned][:, ::-1]
        turned_mesh = trimesh.Trimesh(vertices=mesh.vertices.copy(), faces=faces, process=False)
        expected_normals = np.where(is_turned[:, None], -mesh.face_normals, mesh.face_normals)
        temporary_path = _temporary_path_beside(path)
        try:
            written = _write_turned_file(turned_mesh, temporary_path, file_name, inspected, expected_normals)
            original_path = test_surfaces.original_path(project_folder, file_name)
            original_is_new = not original_path.is_file()
            if original_is_new:
                _copy_atomically(path, original_path)
            try:
                _put_in_place(store, name, project_folder, file_name, temporary_path)
            except BaseException:
                # If the stored file could not be put back, its earlier content
                # is only in this copy and in a temporary file. The copy must
                # stay then.
                if original_is_new and _same_content(path, original_path):
                    original_path.unlink(missing_ok=True)
                raise
        finally:
            temporary_path.unlink(missing_ok=True)
        status = path.stat()
        _keep((str(path), status.st_size, status.st_mtime_ns), written)
        return _summary_of_stored_file(store, name, project_folder, file_name)


def restore_original(store: ProjectStore, name: str, file_name: str, *, version: str) -> InspectedFile:
    """Put back the copy from before the first surfaces of a file were turned.

    The joined files are built again, as in `save_turned_surfaces`. The copy is
    deleted. The caller must make sure that no run of the project is active.

    Parameters
    ----------
    store : ProjectStore
    name, file_name : str
    version : str
        `InspectedFile.version` of the file that the user saw.

    Returns
    -------
    InspectedFile

    Raises
    ------
    StoredFileChanged
        If the file has changed since (status 409).
    ProjectError
        With status 404 if there is no such file or no copy, with 422 if a file
        cannot be read, with 500 if a joined file cannot be written.
    """
    with store.project_lock(name):
        project_folder = store.open(name)
        path = input_file_changes.input_file_path(store, name, test_surfaces.ROLE, file_name)
        _refresh_and_check_version(store, name, path, version, CHANGED_SINCE_READ)
        original_path = test_surfaces.original_path(project_folder, file_name)
        if not original_path.is_file():
            raise ProjectError(f"No original is kept for the {test_surfaces.ROLE} file '{file_name}'.", status_code=404)
        temporary_path = _temporary_path_beside(path)
        try:
            shutil.copy2(original_path, temporary_path)
            _put_in_place(store, name, project_folder, file_name, temporary_path)
        finally:
            temporary_path.unlink(missing_ok=True)
        original_path.unlink(missing_ok=True)
        return _summary_of_stored_file(store, name, project_folder, file_name)


def inspection_geometry(store: ProjectStore, name: str, file_name: str) -> bytes:
    """Return the triangles of a test surface file in a binary format.

    Returns
    -------
    bytes
        All numbers are little-endian. In this order:

        1. uint32: length of the header in bytes.
        2. The header as JSON in UTF-8, filled up with spaces to a multiple of 4
           bytes.
        3. float32: x, y and z of the three corners of each triangle.
        4. uint32: number of the surface of each triangle.

    Raises
    ------
    ProjectError
        With status 404 if there is no such file, with 422 if it cannot be read.

    Notes
    -----
    The header has these entries:

    - `frame`: origin of all other coordinates, in the coordinates of the file.
    - `triangle_count` and `surface_count`.
    - `surfaces`: for each surface its `centre`, its unit `normal`, its `area`
      in square metres and `left_out`, the reason why a run leaves it out (see
      `skip_reasons`).

    The centre and the normal are averages over the triangles, weighted by area.
    If the normals cancel or there is no area, the normal is (0, 0, 1). Without
    area, the centre is the origin of the coordinates of the file.

    The coordinates are relative to `frame`, because float32 numbers are not
    exact enough for large map coordinates.
    """
    path = input_file_changes.input_file_path(store, name, test_surfaces.ROLE, file_name)
    if not path.is_file():
        raise ProjectError(f"There is no {test_surfaces.ROLE} file named '{file_name}'.", status_code=404)
    inspected = _inspect_or_refuse(path, test_surfaces.ROLE)
    mesh = inspected.mesh()
    surface_numbers = inspected.surface_of_face
    frame = np.floor(mesh.bounds[0] / FRAME_STEP_M) * FRAME_STEP_M
    corners = (mesh.vertices[mesh.faces] - frame).astype("<f4")
    areas = mesh.area_faces
    surface_count = int(inspected.summary.surface_count)
    area = np.bincount(surface_numbers, weights=areas, minlength=surface_count)
    centre = np.stack([np.bincount(surface_numbers, weights=mesh.triangles_center[:, axis] * areas, minlength=surface_count)
                       for axis in range(3)], axis=1) / np.maximum(area, np.finfo(float).tiny)[:, None]
    normal = np.stack([np.bincount(surface_numbers, weights=mesh.face_normals[:, axis] * areas, minlength=surface_count)
                       for axis in range(3)], axis=1)
    length = np.linalg.norm(normal, axis=1)
    normal = np.where(length[:, None] > 0, normal / np.maximum(length, np.finfo(float).tiny)[:, None], [0.0, 0.0, 1.0])
    header = {"frame": frame.tolist(), "triangle_count": int(len(mesh.faces)), "surface_count": surface_count,
              "surfaces": [{"centre": (centre[number] - frame).tolist(), "normal": normal[number].tolist(), "area": float(area[number]),
                            "left_out": inspected.left_out[number]}
                           for number in range(surface_count)]}
    header_bytes = json.dumps(header).encode("utf-8")
    header_bytes += b" " * (-len(header_bytes) % HEADER_ALIGNMENT_BYTES)
    return b"".join([struct.pack("<I", len(header_bytes)), header_bytes, corners.tobytes(), surface_numbers.astype("<u4").tobytes()])


def _refresh_and_check_version(store: ProjectStore, name: str, path: Path, version: str, changed_message: str) -> str:
    """Raise an error if a file of test surfaces has changed since a version.

    Files that were changed in the project folder are built into the project
    first. An error in another file is ignored.

    Returns
    -------
    str
        `version`.

    Raises
    ------
    StoredFileChanged
        With `changed_message`, if the file has another version (status 409).
    ProjectError
        With status 404 if the file is missing, with 422 if it cannot be read.
    """
    try:
        stored_files.refresh_changed_inputs(store, name)
    except stored_files.StoredFilesNotRead as error:
        if (test_surfaces.ROLE, path.name) in error.files:
            raise
    try:
        stored_version = test_surfaces.content_digest(path)
    except FileNotFoundError as error:
        raise ProjectError(f"There is no {test_surfaces.ROLE} file named '{path.name}'.", status_code=404) from error
    except OSError as error:
        raise ProjectError(f"The {test_surfaces.ROLE} file '{path.name}' cannot be read: {error}", status_code=422) from error
    if stored_version != version:
        raise StoredFileChanged(changed_message)
    return stored_version


def _inspect_version_or_refuse(store: ProjectStore, name: str, path: Path, version: str, changed_message: str) -> FileInspection:
    """Return the results of the check for one version of a test surface file.

    The errors are those of `_refresh_and_check_version`.
    """
    stored_version = _refresh_and_check_version(store, name, path, version, changed_message)
    inspected = _inspect_or_refuse(path, test_surfaces.ROLE, stored_version)
    if inspected.summary.version != version:
        raise StoredFileChanged(changed_message)
    return inspected


NOT_FLIPPED_MADE_IN_APP = {
    "picked": "This set was picked in the app and is built again from its picks, so a flip of its file would not last: pick it "
              "again from the other side.",
    "drawn": "This set was drawn on the ground and is built again from its outline, so a flip of its file would not last.",
}


def _made_in_app(project_json: ProjectJson, file_name: str) -> str | None:
    """Return "picked" or "drawn" for a set made in the app, otherwise None."""
    surface_set = project_json.surface_sets.get(file_name)
    if surface_set is not None and surface_set.picks is not None:
        return "picked"
    if surface_set is not None and surface_set.outline is not None:
        return "drawn"
    return None


def _as_in_project(summary: InspectedFile, project_folder: Path, project_json: ProjectJson) -> InspectedFile:
    """Return the summary of a test surface file completed for its project.

    A set that was made in the app cannot be turned, because its file is built
    again from the picks or the outline.
    """
    made_in_app = _made_in_app(project_json, summary.file_name)
    return summary.model_copy(update={"original_kept": test_surfaces.original_path(project_folder, summary.file_name).is_file(),
                                      "made_in_app": made_in_app, "flippable": summary.flippable and made_in_app is None})


def _summary_of_stored_file(store: ProjectStore, name: str, project_folder: Path, file_name: str) -> InspectedFile:
    path = input_file_changes.input_file_path(store, name, test_surfaces.ROLE, file_name)
    return _as_in_project(_inspect_or_refuse(path, test_surfaces.ROLE).summary, project_folder, store.read_project_json(name))


def _temporary_path_beside(path: Path) -> Path:
    """Create an empty temporary file in the folder of another file.

    It has the same extension, because the extension decides the format of a
    mesh. The caller must delete it.
    """
    descriptor, temporary_name = tempfile.mkstemp(dir=path.parent, prefix=f"{path.stem}-", suffix=f".tmp{path.suffix}")
    os.close(descriptor)
    return Path(temporary_name)


def _copy_atomically(source: Path, target: Path) -> None:
    """Copy a file in one step, so that an unfinished copy never has the name.

    The folder is created if needed.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(dir=target.parent, prefix=f"{target.stem}-", suffix=".tmp")
    os.close(descriptor)
    try:
        shutil.copy2(source, temporary_name)
        os.replace(temporary_name, target)
    except BaseException:
        Path(temporary_name).unlink(missing_ok=True)
        raise


def _write_mesh_in_its_format(mesh: trimesh.Trimesh, path: Path) -> None:
    """Write a mesh in the format that the extension of the path stands for.

    `load_mesh` must find the same surfaces in the new file. It merges vertices
    at the same place only if their normals are equal. OBJ and PLY files
    therefore get the normals of the mesh. Texture coordinates are not written.
    Panels of one plane that only these kept apart become one surface.

    Notes
    -----
    Coordinates are exact to float64 in PLY and DXF files and to `OBJ_DECIMALS`
    in OBJ files. STL files hold float32 numbers. GLB files do too, but count
    from an offset near the model (see `save_glb`). Their rounding depends on
    the size of the model and not on its distance from the origin. A DXF file
    is always written in metres, also if the original was in another unit.
    """
    extension = path.suffix.lower()
    if extension == ".ply":
        test_surfaces.write_joined_ply([mesh], path)
    elif extension == ".obj":
        path.write_text(trimesh.exchange.obj.export_obj(mesh, include_normals=True, digits=OBJ_DECIMALS), encoding="utf-8")
    elif extension == ".glb":
        save_mesh(mesh, str(path))
    elif extension == ".dxf":
        save_dxf_faces(mesh, path)
    else:
        mesh.export(str(path), file_type=extension.lstrip("."))


def _write_turned_file(turned_mesh: trimesh.Trimesh, temporary_path: Path, file_name: str, before: FileInspection,
                       expected_normals: np.ndarray) -> FileInspection:
    """Write a turned mesh, read it back and compare it.

    Parameters
    ----------
    turned_mesh : trimesh.Trimesh
    temporary_path : Path
    file_name : str
        Name of the stored file, for the results.
    before : FileInspection
        Results for the stored file.
    expected_normals : (T, 3) array
        Normals that the triangles must have after the change.

    Returns
    -------
    FileInspection
        Results for the new file.

    Raises
    ------
    ProjectError
        If the file cannot be written, or if its triangles, normals or corners
        are not as expected (status 500).
    """
    try:
        _write_mesh_in_its_format(turned_mesh, temporary_path)
    except Exception as error:
        raise ProjectError(f"The turned file could not be written: {error}", status_code=500) from error
    refusal = ProjectError("The turned file did not load as turned, so nothing was saved.", status_code=500)
    try:
        reloaded = load_mesh(str(temporary_path))
    except InputError as error:
        raise refusal from error
    if len(reloaded.faces) != before.kept_triangle_count:
        raise refusal
    if not np.all(np.abs(reloaded.face_normals - expected_normals) <= NORMAL_TOLERANCE):
        raise refusal
    if np.abs(reloaded.vertices[reloaded.faces] - turned_mesh.vertices[turned_mesh.faces]).max() > _corner_tolerance(temporary_path, turned_mesh):
        raise refusal
    # The surfaces are not compared. Two panels in one plane that faced opposite
    # ways can become one surface after one of them is turned. This is a correct
    # result.
    try:
        version = test_surfaces.content_digest(temporary_path)
    except OSError as error:
        raise refusal from error
    return _inspect_mesh(reloaded, file_name, test_surfaces.ROLE, version)


def _corner_tolerance(path: Path, mesh: trimesh.Trimesh) -> float:
    """Return how far a written corner may move when it is read, in metres.

    For GLB and STL files, this is twice the distance between float32 numbers at
    the largest coordinate, and at least `POSITION_TOLERANCE_M`. GLB coordinates
    count from the offset that `save_glb` stores.
    """
    extension = path.suffix.lower()
    if extension == ".glb":
        coordinates = mesh.vertices - np.floor(mesh.vertices.min(axis=0))
    elif extension == ".stl":
        coordinates = mesh.vertices
    else:
        return POSITION_TOLERANCE_M
    return max(POSITION_TOLERANCE_M, 2 * float32_resolution(coordinates))


def _put_in_place(store: ProjectStore, name: str, project_folder: Path, file_name: str, new_path: Path) -> None:
    """Replace a test surface file and build it into the joined files.

    project.json is written too. If a step fails, the earlier file is put back
    and the joined files are built from it again where possible. The error is
    then raised again.
    """
    stored_path = test_surfaces.stored_path(project_folder, file_name)
    backup_path = _temporary_path_beside(stored_path)
    replaced = False
    backup_is_needed = False
    try:
        shutil.copy2(stored_path, backup_path)
        project_json = store.read_project_json(name)
        try:
            os.replace(new_path, stored_path)
            replaced = True
            stored_files.build_in_test_surface_file(project_folder, project_json, file_name)
            store.write_project_json(name, project_json)
        except BaseException:
            if replaced:
                # The backup must not be deleted before the earlier file
                # is back.
                backup_is_needed = True
                os.replace(backup_path, stored_path)
                backup_is_needed = False
                with contextlib.suppress(Exception):
                    stored_files.build_in_test_surface_file(project_folder, store.read_project_json(name), file_name)
            raise
    finally:
        if not backup_is_needed:
            backup_path.unlink(missing_ok=True)


def _same_content(first: Path, second: Path) -> bool:
    try:
        return filecmp.cmp(first, second, shallow=False)
    except OSError:
        return False


def _inspect_or_refuse(path: Path, role: str, digest: str | None = None) -> FileInspection:
    try:
        return inspect_file(path, role, digest)
    except (InputError, OSError) as error:
        raise ProjectError(f"The {role} file '{path.name}' cannot be read: {error}", status_code=422) from error


def _unreadable_summary(role: str, path: Path, error: Exception) -> InspectedFile:
    """Return the summary of a file that cannot be read, with the reason.

    All numbers are 0 or None. The version is empty if the file cannot even be
    opened.
    """
    try:
        version = test_surfaces.content_digest(path)
    except OSError:
        version = ""
    return InspectedFile(role=role, file_name=path.name, triangle_count=0, area_m2=0.0, bounds=[[0.0, 0.0, 0.0], [0.0, 0.0, 0.0]],
                         body_count=0, closed_body_count=0, problem=str(error), version=version)


def _inspect_mesh(mesh: trimesh.Trimesh, file_name: str, role: str, version: str) -> FileInspection:
    """Return the results of the check for a mesh.

    Parameters
    ----------
    mesh : trimesh.Trimesh
    file_name, role : str
    version : str
        SHA-256 of the file.
    """
    face_count = len(mesh.faces)
    labels = trimesh.graph.connected_component_labels(mesh.face_adjacency, node_count=face_count)
    _, first_face, numbers = np.unique(labels, return_index=True, return_inverse=True)
    # The bodies are numbered in the order of their first triangle.
    numbers = np.argsort(np.argsort(first_face))[numbers].astype(np.int32)
    body_count = int(numbers.max()) + 1
    closed_body_count = body_count - len(_open_bodies(mesh, numbers))
    is_test_surface = role == test_surfaces.ROLE
    left_out = tuple(skip_reasons(mesh.triangles, mesh.faces, numbers, body_count)) if is_test_surface else ()
    summary = InspectedFile(
        role=role, file_name=file_name, triangle_count=int(face_count), area_m2=float(mesh.area), bounds=mesh.bounds.tolist(),
        body_count=body_count, closed_body_count=closed_body_count, surface_count=body_count if is_test_surface else None,
        flippable=is_test_surface and not mesh.is_watertight, original_kept=False, version=version,
        not_flat_count=left_out.count("non-planar") if is_test_surface else None,
        no_area_count=left_out.count("degenerate") if is_test_surface else None,
        overlapping_count=left_out.count("overlapping") if is_test_surface else None)
    if not is_test_surface:
        return FileInspection(summary=summary)
    vertices, faces = np.asarray(mesh.vertices).view(np.ndarray), np.asarray(mesh.faces).view(np.ndarray)
    for array in (vertices, faces, numbers):
        array.flags.writeable = False
    return FileInspection(summary=summary, vertices=vertices, faces=faces, surface_of_face=numbers, left_out=left_out)


def _open_bodies(mesh: trimesh.Trimesh, body_of_face: np.ndarray) -> np.ndarray:
    """Return the numbers of the bodies that are not closed.

    A body is closed if exactly two of its triangles share each edge and use it
    in opposite directions. Other bodies do not count, so two closed bodies that
    touch along an edge are both closed.

    Parameters
    ----------
    mesh : trimesh.Trimesh
    body_of_face : int array
        Number of the body for each triangle.
    """
    # Three edges per triangle, each with a start and an end.
    edges = mesh.edges
    unique_of_edge = mesh.edges_unique_inverse
    edge_count = int(unique_of_edge.max()) + 1
    body_of_edge = body_of_face[np.arange(len(edges)) // 3].astype(np.int64)
    edge_in_body, group_of_edge = np.unique(body_of_edge * edge_count + unique_of_edge, return_inverse=True)
    direction = np.where(edges[:, 0] < edges[:, 1], 1.0, -1.0)
    faces_per_group = np.bincount(group_of_edge)
    unbalanced = np.bincount(group_of_edge, weights=direction) != 0
    return np.unique(edge_in_body[(faces_per_group != 2) | unbalanced] // edge_count)
