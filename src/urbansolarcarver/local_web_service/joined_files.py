"""Build the joined mesh files of a project and record its input files.

A joined file holds several input meshes as one mesh. The engine reads the
joined files in inputs/joined/. The files that a user adds are in
inputs/<role>/. project.json keeps a record of each one, so that a change made
outside the app can be found (stored_files.py).

Maximum volume, context and terrain have one joined file each. Each criterion
and study has its own joined file of test surfaces (test_surfaces.py).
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
    """Return all meshes that belong in the joined file of a role.

    For the context, these are the meshes of its files and the volumes of the
    drawn blocks. All functions that build the file must use this one. Otherwise
    the blocks would be missing.
    """
    if role != "context" or not project_json.context_blocks:
        return file_meshes
    return [*file_meshes, *context_blocks.block_meshes(project_json.context_blocks)]


def load_stored_meshes(project_folder: Path, role: str, file_names: list[str]) -> dict[str, trimesh.Trimesh]:
    """Return the meshes of input files by file name, in the order of the names.

    The triangles of context and terrain face as they do in the file. When a run
    or a study reads the joined file, `load_optional_mesh` turns closed bodies
    outwards.

    Raises
    ------
    ProjectError
        If a file is missing or cannot be read (status 422).
    """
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
    """Join the meshes of a role in a new temporary file.

    Vertices at the same place are merged, even if their normals differ. Only
    different texture coordinates keep them apart. This function is not for test
    surfaces. `build_joined_files` joins them and keeps vertices with different
    normals apart.

    Returns
    -------
    Path or None
        None if there are no meshes. `replace_joined_file` then removes the
        joined file.

    Raises
    ------
    ProjectError
        If the file cannot be written (status 500).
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
    """Move a new joined file into place.

    If `joined_temporary_path` is None, the joined file of the role is deleted.
    """
    joined_path = project_folder / JOINED_FOLDER / f"{role}.ply"
    if joined_temporary_path is None:
        joined_path.unlink(missing_ok=True)
    else:
        os.replace(joined_temporary_path, joined_path)


def joined_bounds(store: ProjectStore, name: str) -> list[list[float]] | None:
    """Return the bounds of the maximum volume, or None if there is none.

    Returns
    -------
    list of list of float or None
        [[x, y, z], [x, y, z]] with the lowest and the highest coordinates.
    """
    joined_path = store.open(name) / JOINED_FOLDER / "max_volume.ply"
    if not joined_path.is_file():
        return None
    # `load_mesh` would also make the triangles face the same way. This takes
    # much longer and does not change the bounds.
    return trimesh.load(str(joined_path), force="mesh").bounds.tolist()


def stored_file_path(project_folder: Path, role: str, file_name: str) -> Path:
    if role == WEATHER_ROLE:
        return project_folder / INPUTS_FOLDER / WEATHER_FILE_NAME
    return project_folder / INPUTS_FOLDER / role / file_name


def join_test_surfaces(project_folder: Path, file_names_by_key: dict[str, list[str]]) -> None:
    """Build the joined test surface files of criteria and studies.

    No file is replaced before all of them could be built.

    Parameters
    ----------
    project_folder : Path
    file_names_by_key : dict
        As `file_names_by_criterion` in `build_joined_files`.
    """
    joined_files = test_surfaces.build_joined_files(project_folder, file_names_by_key)
    try:
        test_surfaces.install_joined_files(project_folder, joined_files)
    finally:
        test_surfaces.remove_temporary_files(joined_files)


def file_record(path: Path) -> StoredFileRecord:
    """Return the record of an input file as it is at the moment."""
    status = path.stat()
    return StoredFileRecord(size=status.st_size, modified_ns=status.st_mtime_ns, digest=test_surfaces.content_digest(path))


def record_stored_file(project_json: ProjectJson, role: str, file_name: str, path: Path) -> None:
    """Record an input file that the service has just written.

    Otherwise `refresh_changed_inputs` would take it for a file that was changed
    outside the app. The caller must write project.json.
    """
    project_json.stored_files.setdefault(role, {})[file_name] = file_record(path)


def users_of_files(project_json: ProjectJson, file_names: list[str]) -> dict[str, list[str]]:
    """Return the criteria and studies that use at least one of the files.

    Returns
    -------
    dict
        All test surface files of each of these criteria and studies. The keys
        are those of `build_joined_files`.
    """
    users = {criterion.id: criterion.test_surface_files for criterion in project_json.criteria}
    users.update({test_surfaces.study_key(study.id): study.test_surface_files for study in project_json.studies})
    return {key: names for key, names in users.items() if set(names) & set(file_names)}


def join_test_surfaces_again(project_folder: Path, project_json: ProjectJson, file_names: list[str]) -> list[str]:
    """Build the joined files again for test surface files that have changed.

    Only joined files with a different content are replaced. The caller must
    write project.json.

    Returns
    -------
    list of str
        Names of those files that can change a result, in order. They are in a
        joined file that was replaced, or a criterion has them as a view target.
        A criterion that is switched off or looks at distant features counts
        too.

    Raises
    ------
    ProjectError
        If a test surface file cannot be read (status 422) or a joined file
        cannot be written (500). No joined file is replaced then.
    """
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
    # A run reads view targets from the files themselves. No joined file shows
    # that they have changed.
    targets = {file_name for criterion in project_json.criteria for file_name in criterion.view_target_files}
    in_joined_files = {file_name for key in different for file_name in file_names_by_key[key] if file_name in file_names}
    return sorted(in_joined_files | (targets & set(file_names)))


def same_joined_content(new_path: Path | None, old_path: Path) -> bool:
    """Return whether a new joined file equals the one in place.

    None as `new_path` means that there will be no joined file.
    """
    if new_path is None:
        return not old_path.is_file()
    if not old_path.is_file():
        return False
    return os.path.getsize(new_path) == os.path.getsize(old_path) and test_surfaces.content_digest(new_path) == test_surfaces.content_digest(old_path)
