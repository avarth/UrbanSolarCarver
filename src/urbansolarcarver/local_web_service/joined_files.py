"""The joined mesh files of a project, and the records of the files behind them.

The engine reads the joined files in inputs/joined/. The files that a user adds
are in inputs/<role>/. project.json keeps a record of each one, so a change
made outside the app can be found (stored_files.py).
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import trimesh

from ..errors import InputError
from ..geometry.io import load_mesh, save_mesh
from . import context_blocks, test_surfaces
from .api_models import ProjectJson, StoredFileRecord
from .projects import INPUTS_FOLDER, JOINED_FOLDER, OPTIONAL_MESH_ROLES, WEATHER_FILE_NAME, WEATHER_ROLE, ProjectError, ProjectStore


def role_meshes(project_json: ProjectJson, role: str, file_meshes: list[trimesh.Trimesh]) -> list[trimesh.Trimesh]:
    """What the joined file of a mesh role is built from: its files' meshes and, for the context, the drawn blocks' volumes
    (context_blocks.py). Every path that builds a joined file goes through here, so none can leave the blocks out."""
    if role != "context" or not project_json.context_blocks:
        return file_meshes
    return [*file_meshes, *context_blocks.block_meshes(project_json.context_blocks)]


def load_stored_meshes(project_folder: Path, role: str, file_names: list[str]) -> dict[str, trimesh.Trimesh]:
    """The meshes of recorded files by file name, in name order, or ProjectError when one cannot be read.

    Context and terrain keep their faces as stored. `load_optional_mesh` turns their closed bodies outwards when a run
    or a study reads the joined file."""
    meshes = {}
    for file_name in sorted(file_names):
        try:
            meshes[file_name] = load_mesh(str(project_folder / INPUTS_FOLDER / role / file_name),
                                          fix_normals=role not in OPTIONAL_MESH_ROLES)
        except InputError as error:
            raise ProjectError(f"The {role} file '{file_name}' cannot be read, so the joined file was not rebuilt: {error}",
                               status_code=422) from error
    return meshes


def write_joined_temporary_file(project_folder: Path, role: str, meshes: list[trimesh.Trimesh]) -> Path | None:
    """Join the meshes of a role into a new temporary file.

    Max volume, context and terrain meshes are concatenated and their coincident vertices merged (the joined test surface
    files of the criteria are built in test_surfaces.py). Returns None for no meshes (the joined file is then removed).
    The temporary name is unique, so concurrent builds never share a file.
    """
    if not meshes:
        return None
    descriptor, temporary_name = tempfile.mkstemp(dir=project_folder / JOINED_FOLDER, prefix=f"{role}-", suffix=".tmp.ply")
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    try:
        joined_mesh = trimesh.util.concatenate(meshes)
        joined_mesh.merge_vertices()
        save_mesh(joined_mesh, str(temporary_path))
    except Exception as error:
        temporary_path.unlink(missing_ok=True)
        raise ProjectError(f"The {role} files could not be combined: {error}", status_code=500) from error
    return temporary_path


def replace_joined_file(project_folder: Path, role: str, joined_temporary_path: Path | None) -> None:
    """Move the new joined file into place, or remove the joined file when the role has no mesh left."""
    joined_path = project_folder / JOINED_FOLDER / f"{role}.ply"
    if joined_temporary_path is None:
        joined_path.unlink(missing_ok=True)
    else:
        os.replace(joined_temporary_path, joined_path)


def joined_bounds(store: ProjectStore, name: str) -> list[list[float]] | None:
    """[[xmin, ymin, zmin], [xmax, ymax, zmax]] of the joined max volume, None before any is uploaded.

    Read with trimesh's own loader, which keeps the vertices load_mesh keeps: load_mesh then only reorders
    faces (fix_normals), which takes about 80 times longer than the read and does not move the bounds.
    """
    joined_path = store.open(name) / JOINED_FOLDER / "max_volume.ply"
    if not joined_path.is_file():
        return None
    return trimesh.load(str(joined_path), force="mesh").bounds.tolist()


def stored_file_path(project_folder: Path, role: str, file_name: str) -> Path:
    if role == WEATHER_ROLE:
        return project_folder / INPUTS_FOLDER / WEATHER_FILE_NAME
    return project_folder / INPUTS_FOLDER / role / file_name


def join_test_surfaces(project_folder: Path, file_names_by_key: dict[str, list[str]]) -> None:
    """Build the joined files of the criteria and studies in *file_names_by_key* (test_surfaces.build_joined_files says how it is
    keyed) and move them into place; none changes unless every one could be built."""
    joined_files = test_surfaces.build_joined_files(project_folder, file_names_by_key)
    try:
        test_surfaces.install_joined_files(project_folder, joined_files)
    finally:
        test_surfaces.remove_temporary_files(joined_files)


def file_record(path: Path) -> StoredFileRecord:
    """The size, modification time and content digest of a stored file."""
    status = path.stat()
    return StoredFileRecord(size=status.st_size, modified_ns=status.st_mtime_ns, digest=test_surfaces.content_digest(path))


def record_stored_file(project_json: ProjectJson, role: str, file_name: str, path: Path) -> None:
    """Keep the record of a file the service has just stored, so refresh_changed_inputs takes it as it is."""
    project_json.stored_files.setdefault(role, {})[file_name] = file_record(path)


def users_of_files(project_json: ProjectJson, file_names: list[str]) -> dict[str, list[str]]:
    """The criteria and studies (keys of test_surfaces.build_joined_files) that list any of *file_names*, with all the files each lists."""
    users = {criterion.id: criterion.test_surface_files for criterion in project_json.criteria}
    users.update({test_surfaces.study_key(study.id): study.test_surface_files for study in project_json.studies})
    return {key: names for key, names in users.items() if set(names) & set(file_names)}


def join_test_surfaces_again(project_folder: Path, project_json: ProjectJson, file_names: list[str]) -> list[str]:
    """Build again the joined files of the criteria and studies that list any of *file_names*; the names of those files listed by a
    joined file that came out different (only those joined files are replaced), and of those a Views criterion has as targets."""
    meshes = test_surfaces.load_stored_meshes(project_folder, file_names)
    for file_name, mesh in meshes.items():
        project_json.input_files[test_surfaces.ROLE][file_name] = len(mesh.faces)
    file_names_by_key = users_of_files(project_json, file_names)
    joined_files = test_surfaces.build_joined_files(project_folder, file_names_by_key, meshes)
    try:
        different = {key: path for key, path in joined_files.items()
                     if not same_joined_content(path, test_surfaces.joined_path_of_key(project_folder, key))}
        test_surfaces.install_joined_files(project_folder, different)
    finally:
        test_surfaces.remove_temporary_files(joined_files)
    # A set that is a Views criterion's target is in no joined file, but a run reads the file itself: its change is noticed too
    # (the criterion goes out of date by the fingerprint of its targets).
    targets = {file_name for criterion in project_json.criteria for file_name in criterion.view_target_files}
    in_joined_files = {file_name for key in different for file_name in file_names_by_key[key] if file_name in file_names}
    return sorted(in_joined_files | (targets & set(file_names)))


def same_joined_content(new_path: Path | None, old_path: Path) -> bool:
    """Whether a joined file built now holds what the one in place holds: the same bytes. None is a joined file to be removed."""
    if new_path is None:
        return not old_path.is_file()
    if not old_path.is_file():
        return False
    return os.path.getsize(new_path) == os.path.getsize(old_path) and test_surfaces.content_digest(new_path) == test_surfaces.content_digest(old_path)
