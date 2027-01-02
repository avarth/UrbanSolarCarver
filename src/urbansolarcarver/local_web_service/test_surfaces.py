"""Store the test surface files of a project and join them for each criterion.

Each file is stored once in inputs/test_surfaces/. Several criteria and studies
can use it. The engine reads one file for each criterion or study. This joined
file in inputs/joined/ holds all its test surfaces. Results are out of date if
its content has changed since they were calculated (see `fingerprint`).

The functions do not write project.json. The caller must do this and must hold
the lock of the project.
"""
from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path

import numpy as np
import trimesh

from ..errors import InputError
from ..geometry.io import load_mesh
from . import uploads
from .api_models import CriterionEntry, ProjectJson
from .criteria import default_criterion_name, joined_test_surfaces_path
from .project_names import ProjectError
from .studies import joined_study_surfaces_path

ROLE = "test_surfaces"
STORED_FOLDER = "inputs/test_surfaces"
JOINED_FOLDER = "inputs/joined"
# Folder for the copies of test surface files from before their surfaces were
# turned in the Inspect workspace.
ORIGINALS_FOLDER = f"inputs/originals/{ROLE}"


def content_digest(path: Path) -> str:
    """Return the SHA-256 of the content of a file, in hexadecimal digits."""
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


# Size, time of the last change and digest of each file, by path. The app asks
# for the state of the results often, and the context can be a city model with a
# million triangles.
_digests_read: dict[str, tuple[int, int, str]] = {}


def cached_content_digest(path: Path | str | None) -> str | None:
    """Return the digest of a file, or None if there is no file.

    The file is read only if its size or the time of its last change is not the
    same as at the last call.
    """
    if path is None:
        return None
    try:
        status = Path(path).stat()
    except OSError:
        return None
    known = _digests_read.get(str(path))
    if known is not None and known[:2] == (status.st_size, status.st_mtime_ns):
        return known[2]
    digest = content_digest(Path(path))
    _digests_read[str(path)] = (status.st_size, status.st_mtime_ns, digest)
    return digest


# Start of the keys that stand for a study in `build_joined_files`. Any other
# key is the id of a criterion.
STUDY_KEY_PREFIX = "study:"


def study_key(study_id: str) -> str:
    """Return the key of a study for `build_joined_files`."""
    return f"{STUDY_KEY_PREFIX}{study_id}"


def joined_path(project_folder: Path, criterion_id: str) -> Path:
    """Return the path of the joined test surface file of a criterion.

    There is no such file if the criterion has no test surfaces.
    """
    return Path(project_folder) / joined_test_surfaces_path(criterion_id)


def joined_path_of_key(project_folder: Path, key: str) -> Path:
    """Return the path of the joined file for a key of `build_joined_files`."""
    if key.startswith(STUDY_KEY_PREFIX):
        return Path(project_folder) / joined_study_surfaces_path(key[len(STUDY_KEY_PREFIX):])
    return joined_path(project_folder, key)


def fingerprint(project_folder: Path, criterion_id: str) -> str | None:
    """Return the digest of the joined test surface file of a criterion.

    None if there is no such file.
    """
    path = joined_path(project_folder, criterion_id)
    return content_digest(path) if path.is_file() else None


def stored_path(project_folder: Path, file_name: str) -> Path:
    """Return the path of a test surface file."""
    return Path(project_folder) / STORED_FOLDER / file_name


def original_path(project_folder: Path, file_name: str) -> Path:
    """Return the path of the copy from before a surface was turned.

    The copy exists only if surfaces were turned and not restored.
    """
    return Path(project_folder) / ORIGINALS_FOLDER / file_name


def criteria_using(criteria: list[CriterionEntry], file_name: str) -> list[CriterionEntry]:
    """Return the criteria that have a file as test surfaces."""
    return [criterion for criterion in criteria if file_name in criterion.test_surface_files]


def users_of(project_json: ProjectJson, file_name: str) -> list[str]:
    """Return the criteria and studies that have a file as test surfaces.

    The entries have the form "criterion:<id>" and "study:<id>".
    """
    return [*(f"criterion:{criterion.id}" for criterion in project_json.criteria if file_name in criterion.test_surface_files),
            *(f"study:{study.id}" for study in project_json.studies if file_name in study.test_surface_files)]


def follow_default_name(entry: CriterionEntry) -> bool:
    """Update the automatic name of a criterion.

    It is made from the mode and the test surfaces. A name from the user is
    kept.

    Returns
    -------
    bool
        Whether the name has changed.
    """
    if entry.named_by_user:
        return False
    default_name = default_criterion_name(entry.settings.get("mode"), entry.test_surface_files)
    changed = default_name != entry.name
    entry.name = default_name
    return changed


def write_joined_ply(meshes: list[trimesh.Trimesh], path: Path) -> None:
    """Write meshes to one PLY file (see `joined_ply_bytes`)."""
    path.write_bytes(joined_ply_bytes(meshes))


def joined_ply_bytes(meshes: list[trimesh.Trimesh]) -> bytes:
    """Return several meshes as one binary PLY with vertex normals.

    Positions are float64, so that large map coordinates stay exact.

    Notes
    -----
    The normals keep test surfaces separate. A run takes each group of connected
    triangles as one surface. `load_mesh` merges vertices at the same place only
    if their normals are equal. Without normals, two walls that meet at a corner
    would become one surface. The run would leave it out, because it is not
    flat. Walls that share vertices in their own mesh are one surface already
    and stay so.
    """
    vertex_offsets = np.cumsum([0] + [len(mesh.vertices) for mesh in meshes[:-1]])
    vertex_rows = np.empty(sum(len(mesh.vertices) for mesh in meshes), dtype=[("position", "<f8", (3,)), ("normal", "<f4", (3,))])
    vertex_rows["position"] = np.vstack([mesh.vertices for mesh in meshes])
    vertex_rows["normal"] = np.vstack([mesh.vertex_normals for mesh in meshes])
    face_rows = np.empty(sum(len(mesh.faces) for mesh in meshes), dtype=[("count", "u1"), ("vertex_indices", "<i4", (3,))])
    face_rows["count"] = 3
    face_rows["vertex_indices"] = np.vstack([mesh.faces + offset for mesh, offset in zip(meshes, vertex_offsets)])
    header = ("ply\nformat binary_little_endian 1.0\n"
              f"element vertex {len(vertex_rows)}\n"
              "property double x\nproperty double y\nproperty double z\n"
              "property float nx\nproperty float ny\nproperty float nz\n"
              f"element face {len(face_rows)}\n"
              "property list uchar int vertex_indices\nend_header\n")
    return header.encode("ascii") + vertex_rows.tobytes() + face_rows.tobytes()


def load_stored_meshes(project_folder: Path, file_names: list[str]) -> dict[str, trimesh.Trimesh]:
    """Return the meshes of test surface files by file name, in order.

    Raises
    ------
    ProjectError
        If a file is missing or cannot be read (status 422).
    """
    meshes = {}
    for file_name in sorted(file_names):
        try:
            meshes[file_name] = load_mesh(str(stored_path(project_folder, file_name)))
        except InputError as error:
            raise ProjectError(f"The {ROLE} file '{file_name}' cannot be read, so the joined file was not rebuilt: {error}",
                               status_code=422) from error
    return meshes


def build_joined_files(project_folder: Path, file_names_by_criterion: dict[str, list[str]],
                       new_meshes: dict[str, trimesh.Trimesh] | None = None) -> dict[str, Path | None]:
    """Write the joined files of criteria and studies to temporary files.

    `install_joined_files` then puts them in place. Until then, nothing in the
    project changes.

    Parameters
    ----------
    project_folder : Path
    file_names_by_criterion : dict
        Test surface files of each criterion or study. The key is the id of the
        criterion, or `study_key` for a study.
    new_meshes : dict or None
        Meshes by file name for files that are not stored yet or will be
        replaced. All others are read from the project.

    Returns
    -------
    dict
        Path of the temporary file for each key. None for a criterion or study
        without test surfaces.

    Raises
    ------
    ProjectError
        If a file cannot be read (status 422) or written (500). No temporary
        file is left then.
    """
    meshes_by_name = dict(new_meshes or {})
    stored_names = {name for names in file_names_by_criterion.values() for name in names if name not in meshes_by_name}
    meshes_by_name.update(load_stored_meshes(project_folder, list(stored_names)))
    temporary_paths: dict[str, Path | None] = {}
    try:
        for key, file_names in file_names_by_criterion.items():
            temporary_paths[key] = _write_temporary_joined_file(
                project_folder, key, [meshes_by_name[file_name] for file_name in sorted(file_names)])
    except BaseException:
        remove_temporary_files(temporary_paths)
        raise
    return temporary_paths


def _write_temporary_joined_file(project_folder: Path, key: str, meshes: list[trimesh.Trimesh]) -> Path | None:
    """Write meshes to a new temporary file for a criterion or a study.

    Returns None if there are no meshes.
    """
    if not meshes:
        return None
    joined_folder = Path(project_folder) / JOINED_FOLDER
    joined_folder.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(dir=joined_folder, prefix=f"{joined_path_of_key(project_folder, key).stem}-", suffix=".tmp.ply")
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    try:
        write_joined_ply(meshes, temporary_path)
    except Exception as error:
        temporary_path.unlink(missing_ok=True)
        raise ProjectError(f"The {ROLE} files could not be combined: {error}", status_code=500) from error
    return temporary_path


def install_joined_files(project_folder: Path, temporary_paths: dict[str, Path | None]) -> None:
    """Move the files from `build_joined_files` into place.

    The joined file is deleted for a criterion or study without test surfaces.
    """
    for key, temporary_path in temporary_paths.items():
        if temporary_path is None:
            joined_path_of_key(project_folder, key).unlink(missing_ok=True)
        else:
            os.replace(temporary_path, joined_path_of_key(project_folder, key))


def remove_temporary_files(temporary_paths: dict[str, Path | None]) -> None:
    """Delete the files from `build_joined_files` that are not in place yet."""
    for temporary_path in temporary_paths.values():
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def accept_upload(project_folder: Path, recorded_names: dict[str, int], clean_name: str,
                  data: bytes) -> tuple[str, Path | None, trimesh.Trimesh | None]:
    """Check an uploaded test surface file and decide which stored file it is.

    - If a stored file has the same name, the upload replaces it. Nothing
      changes if the content is the same too. Upper and lower case of names
      count as the same.
    - Otherwise, if a stored file with another name has the same content, that
      file is used.
    - Otherwise the upload is a new file.

    Parameters
    ----------
    project_folder : Path
    recorded_names : dict
        Number of triangles of each test surface file, by file name.
    clean_name : str
        As `sanitize_file_name` returns it.
    data : bytes

    Returns
    -------
    str
        Name of the stored file.
    Path or None
        Temporary file with the upload. The caller must move or delete it. None
        if the content is stored already.
    trimesh.Trimesh or None
        Mesh of the upload. None if the content is stored already.

    Raises
    ------
    ProjectError
        If the file cannot be read as a mesh (status 422).
    """
    same_name = uploads.matching_stored_name(recorded_names, clean_name)
    digest = hashlib.sha256(data).hexdigest()
    for candidate in [same_name] if same_name is not None else list(recorded_names):
        path = stored_path(project_folder, candidate)
        if path.is_file() and path.stat().st_size == len(data) and content_digest(path) == digest:
            return candidate, None, None
    upload_path, mesh = uploads.checked_upload(Path(project_folder) / STORED_FOLDER, clean_name, data)
    return same_name or clean_name, upload_path, mesh
