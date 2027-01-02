"""Add, remove and restore the input files of a project.

They are the meshes of each role and the weather file. A test surface file is a
surface set (surface_sets.py).
"""
from __future__ import annotations

import contextlib
import os
import tempfile
from functools import lru_cache
from pathlib import Path

from ..errors import InputError
from ..geometry.io import load_mesh
from . import picked_surfaces, project_config, project_location, site_input, surface_sets, test_surfaces, uploads
from .api_models import InputFileInfo, InputFilesReply, ProjectJson, SurfaceSetJson
from .criteria import has_typed_location
from .joined_files import (
    joined_bounds, load_stored_meshes, record_stored_file, replace_joined_file, role_meshes, stored_file_path, write_joined_temporary_file,
)
from .projects import (
    INPUTS_FOLDER, MESH_ROLES, OPTIONAL_MESH_ROLES, REMOVED_INPUTS_FOLDER, WEATHER_FILE_NAME, WEATHER_ROLE, ProjectError, ProjectStore,
    keep_removed_file,
)
from .surface_sets import SET_RECORD_SUFFIX
from .uploads import mesh_extension_refusal, sanitize_file_name

WEATHER_EXTENSION = ".epw"


def add_input(store: ProjectStore, name: str, role: str, file_name: str, data: bytes) -> InputFilesReply:
    """Store an uploaded input file.

    A file with the name of a stored one replaces it. Upper and lower case count
    as the same. A weather file always replaces the earlier one. The joined file
    of the role is built again. A test surface file with a new name becomes a
    surface set that no criterion or study uses yet. If its content is stored
    already, nothing is added (see `accept_upload`).

    Raises
    ------
    ProjectError
        With status 422 in these cases:

        - The file cannot be read as a mesh or as a weather file.
        - Its name or role is not allowed.
        - Another file of the role cannot be read.
        - It is a maximum volume file, and the project makes its maximum volume
          from sites.
        - A picked surface set cannot be joined again, because another test
          surface file cannot be read. Only in this case, the uploaded file is
          stored already. project.json is not written.
    """
    _check_role(role)
    if role == test_surfaces.ROLE:
        surface_sets.add_surface_set(store, name, file_name, data)
        return _reply(store, name, role, store.read_project_json(name))
    clean_name = sanitize_file_name(file_name)
    extension = Path(clean_name).suffix.lower()
    with store.project_lock(name):
        project_json = store.read_project_json(name)
        site_input.refuse_mesh_files_while_sites(project_json, role)
        project_folder = store.open(name)
        if role == WEATHER_ROLE:
            if extension != WEATHER_EXTENSION:
                raise ProjectError(f"The weather file must be an {WEATHER_EXTENSION} file.", status_code=422)
            _store_weather_file(project_folder, clean_name, data)
            project_json.input_files[role] = {WEATHER_FILE_NAME: 0}
            record_stored_file(project_json, role, WEATHER_FILE_NAME, stored_file_path(project_folder, role, WEATHER_FILE_NAME))
            project_config.update_optional_paths(store, project_folder, name)
        else:
            if (refusal := mesh_extension_refusal(clean_name)) is not None:
                raise ProjectError(refusal, status_code=422)
            _add_mesh_file(project_folder, project_json, role, clean_name, data)
            if role == site_input.MAX_VOLUME_ROLE:
                site_input.update_kept_volume(project_folder, project_json)
            if role in picked_surfaces.JOINED_MASS:
                surface_sets.rebuild_picked_sets(project_folder, project_json)
            if role in OPTIONAL_MESH_ROLES or role == site_input.MAX_VOLUME_ROLE:
                project_config.update_optional_paths(store, project_folder, name)
        project_json.inputs_revision += 1
        store.write_project_json(name, project_json)
        return _reply(store, name, role, project_json)


def remove_input(store: ProjectStore, name: str, role: str, file_name: str, drop_target_picks: bool = False) -> InputFilesReply:
    """Take an input file out of a project.

    The file is not deleted. It moves to inputs/removed/<role>/, and
    `restore_removed_input` can bring it back. If the location of the site comes
    from the weather file, it is stored as a typed location first.

    Parameters
    ----------
    store : ProjectStore
    name, role, file_name : str
    drop_target_picks : bool
        Whether a surface set may be removed that criteria look at as a view
        target.

    Returns
    -------
    InputFilesReply

    Raises
    ------
    ProjectError
        With status 404 if there is no such file. With 422 in these cases:

        - Another file of the role cannot be read.
        - A criterion or a study uses the surface set (see
          `delete_surface_set`).
        - It is a maximum volume file, and the maximum volume is made from
          sites.
        - A picked surface set cannot be joined again, because another test
          surface file cannot be read. Only in this case, the file has moved
          already. project.json still lists it.
    OSError
        If the file cannot be moved, for example because a program has it open.
        The location of a weather file has then been stored already. There is no
        error for a surface set. Its file stays in the folder, but the project
        does not list it any more.
    """
    _check_role(role)
    if role == test_surfaces.ROLE:
        kept = surface_sets.delete_surface_set(store, name, file_name, drop_target_picks)
        return _reply(store, name, role, store.read_project_json(name)).model_copy(update={"kept_as": None if kept is None else kept.name})
    with store.project_lock(name):
        project_json = store.read_project_json(name)
        project_folder = store.open(name)
        if file_name not in project_json.input_files.get(role, {}):
            raise ProjectError(f"There is no {role} file named '{file_name}'.", status_code=404)
        site_input.refuse_mesh_files_while_sites(project_json, role)
        if role == WEATHER_ROLE:
            _keep_weather_files_location(store, name, project_folder, project_json)
        remaining_names = [other for other in project_json.input_files[role] if other != file_name]
        joined_temporary_path = None
        try:
            if role != WEATHER_ROLE:
                joined_temporary_path = write_joined_temporary_file(project_folder, role, role_meshes(
                    project_json, role, list(load_stored_meshes(project_folder, role, remaining_names).values())))
            kept = keep_removed_file(project_folder, role, stored_file_path(project_folder, role, file_name), file_name)
            if role != WEATHER_ROLE:
                replace_joined_file(project_folder, role, joined_temporary_path)
        finally:
            if joined_temporary_path is not None:
                joined_temporary_path.unlink(missing_ok=True)
        del project_json.input_files[role][file_name]
        project_json.stored_files.get(role, {}).pop(file_name, None)
        if role == site_input.MAX_VOLUME_ROLE:
            site_input.update_kept_volume(project_folder, project_json)
        if role in picked_surfaces.JOINED_MASS:
            surface_sets.rebuild_picked_sets(project_folder, project_json)
        if role in OPTIONAL_MESH_ROLES or role in (site_input.MAX_VOLUME_ROLE, WEATHER_ROLE):
            project_config.update_optional_paths(store, project_folder, name)
        project_json.inputs_revision += 1
        store.write_project_json(name, project_json)
        return _reply(store, name, role, project_json).model_copy(update={"kept_as": None if kept is None else kept.name})


def _keep_weather_files_location(store: ProjectStore, name: str, project_folder: Path, project_json: ProjectJson) -> None:
    """Store the location of the weather file as a typed location.

    The site then keeps its location when the weather file is removed. Nothing
    happens if a location is typed already or the file has no usable one.

    Notes
    -----
    The engine accepts time zones only in steps of a quarter of an hour, so the
    time zone is rounded. The sun moves by at most 7.5 minutes through this. The
    time zone is marked as coming from the weather file (`time_zone_origin`).
    """
    shared = project_config.stored_shared_settings(project_folder, name)
    location = project_location.weather_file_location(store, name)
    if has_typed_location(shared) or location is None:
        return
    project_json.time_zone_origin = "weather_file"
    time_zone_in_quarter_hours = round(location.time_zone * 4) / 4
    typed = {"latitude": location.latitude, "longitude": location.longitude, "time_zone": time_zone_in_quarter_hours}
    project_config.write_chain(store, name, project_folder, project_json, {**shared, **typed})


def restore_removed_input(store: ProjectStore, name: str, role: str, kept_as: str, file_name: str) -> InputFilesReply:
    """Add a removed input file again and delete the kept copy.

    A surface set also gets back its name, its picks and its outline.

    Parameters
    ----------
    store : ProjectStore
    name, role : str
    kept_as : str
        Name of the file in inputs/removed/<role>/.
    file_name : str
        Name that the file gets in the project.

    Returns
    -------
    InputFilesReply

    Raises
    ------
    ProjectError
        If there is no such removed file (status 404), or as in `add_input`.
    """
    _check_role(role)
    with store.project_lock(name):
        project_folder = store.open(name)
        kept = project_folder / INPUTS_FOLDER / REMOVED_INPUTS_FOLDER / role / kept_as
        if Path(kept_as).name != kept_as or not kept.is_file():
            raise ProjectError(f"There is no removed {role} file named '{kept_as}'.", status_code=404)
        set_record = kept.with_name(kept.name + SET_RECORD_SUFFIX)
        reply = add_input(store, name, role, file_name, kept.read_bytes())
        if role == test_surfaces.ROLE and set_record.is_file():
            stored = next((file.name for file in reply.files if file.name == file_name), None)
            if stored is not None:
                project_json = store.read_project_json(name)
                project_json.surface_sets[stored] = SurfaceSetJson.model_validate_json(set_record.read_text(encoding="utf-8"))
                store.write_project_json(name, project_json)
                reply = _reply(store, name, role, project_json)
        for path in (kept, set_record):
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)
        return reply


def removed_inputs_folder(store: ProjectStore, name: str) -> Path:
    """Return the folder that keeps the removed input files of a project.

    The function does not create it.
    """
    return store.open(name) / INPUTS_FOLDER / REMOVED_INPUTS_FOLDER


def removed_inputs_count(store: ProjectStore, name: str) -> int:
    """Return the number of removed files that the project keeps.

    Removed base images are counted too. The files with the names, picks and
    outlines of removed surface sets are not.
    """
    folder = removed_inputs_folder(store, name)
    if not folder.is_dir():
        return 0
    return sum(1 for path in folder.rglob("*") if path.is_file() and not path.name.endswith(SET_RECORD_SUFFIX))


def input_files(store: ProjectStore, name: str, role: str) -> list[InputFileInfo]:
    """Return the input files of a role, sorted by name."""
    _check_role(role)
    return surface_sets.file_infos(store.read_project_json(name), role)


def input_file_path(store: ProjectStore, name: str, role: str, file_name: str) -> Path:
    """Return the path of an input file.

    The file itself can be missing from the folder.

    Raises
    ------
    ProjectError
        If project.json has no such file (status 404).
    """
    _check_role(role)
    if file_name not in store.read_project_json(name).input_files.get(role, {}):
        raise ProjectError(f"There is no {role} file named '{file_name}'.", status_code=404)
    return stored_file_path(store.open(name), role, file_name)


def input_mesh_as_ply(store: ProjectStore, name: str, role: str, file_name: str) -> bytes:
    """Return the mesh of an input file as `load_mesh` reads it.

    The triangles of context and terrain face as they do in the file. A run
    turns closed bodies outwards.

    Returns
    -------
    bytes
        Binary PLY, in metres.

    Raises
    ------
    ProjectError
        With status 404 if there is no such file. With 422 for the weather file
        and for a file that cannot be read.
    """
    if role == WEATHER_ROLE:
        raise ProjectError("The weather file has no mesh.", status_code=422)
    path = input_file_path(store, name, role, file_name)
    if not path.is_file():
        raise ProjectError(f"The {role} file '{file_name}' is not in the project folder.", status_code=404)
    status = path.stat()
    try:
        return _mesh_as_ply(path, role not in OPTIONAL_MESH_ROLES, status.st_mtime_ns, status.st_size)
    except InputError as error:
        raise ProjectError(f"The {role} file '{file_name}' cannot be read: {error}", status_code=422) from error


@lru_cache(maxsize=32)
def _mesh_as_ply(path: Path, fix_normals: bool, modified_ns: int, size: int) -> bytes:
    """Return the mesh of a file as a binary PLY.

    The results are kept, because a DXF file with 48,000 triangles takes about 6
    seconds to read.

    Parameters
    ----------
    path : Path
    fix_normals : bool
        As in `load_mesh`.
    modified_ns, size : int
        Not used in the function. They make sure that a changed file is read
        again.
    """
    return test_surfaces.joined_ply_bytes([load_mesh(str(path), fix_normals=fix_normals)])


def _check_role(role: str) -> None:
    if role not in (*MESH_ROLES, WEATHER_ROLE):
        raise ProjectError(f"'{role}' is not an input role.", status_code=422)


def _reply(store: ProjectStore, name: str, role: str, project_json: ProjectJson) -> InputFilesReply:
    return InputFilesReply(
        role=role,
        files=surface_sets.file_infos(project_json, role),
        joined_bounds=joined_bounds(store, name),
        weather_location=project_location.weather_location(store, name),
        weather_latitude=project_location.weather_latitude(store, name),
        **project_location.site_location_fields(store, name, project_json),
    )


def _store_weather_file(project_folder: Path, clean_name: str, data: bytes) -> None:
    """Check an uploaded weather file and put it in place of the earlier one.

    Ladybug reads it, as in the engine. The hourly rows must start at line 9 and
    cover a whole year, with 8760 rows or 8784 in a leap year. Of the eight
    header lines, only the location (line 1) and the line on leap years and
    daylight saving time (line 5) must have content. The number of columns is
    not checked.

    Raises
    ------
    ProjectError
        If the file cannot be read (status 422). The earlier file stays then.
    """
    from ladybug.epw import EPW
    inputs_folder = project_folder / INPUTS_FOLDER
    descriptor, upload_name = tempfile.mkstemp(dir=inputs_folder, prefix="upload", suffix=WEATHER_EXTENSION)
    upload_path = Path(upload_name)
    try:
        with os.fdopen(descriptor, "wb") as upload_file:
            upload_file.write(data)
        try:
            # Ladybug reads the hourly rows only when one of their values is
            # needed.
            EPW(str(upload_path)).dry_bulb_temperature
        # The type of the error depends on the fault in the file, for example
        # AssertionError, IndexError or ValueError.
        except Exception as error:
            reason = "its LOCATION line, header lines or fields are missing" if isinstance(error, IndexError) else str(error)
            raise ProjectError(f"'{clean_name}' cannot be read as an EPW weather file: {reason or type(error).__name__}",
                               status_code=422) from error
        os.replace(upload_path, inputs_folder / WEATHER_FILE_NAME)
    finally:
        upload_path.unlink(missing_ok=True)


def _add_mesh_file(project_folder: Path, project_json: ProjectJson, role: str, clean_name: str, data: bytes) -> None:
    """Store an uploaded mesh and build the joined file of its role.

    No file is replaced before the joined file could be built.
    """
    role_folder = project_folder / INPUTS_FOLDER / role
    recorded_names = project_json.input_files.setdefault(role, {})
    stored_name = uploads.matching_stored_name(recorded_names, clean_name) or clean_name
    upload_path, uploaded_mesh = uploads.checked_upload(role_folder, clean_name, data, fix_normals=role not in OPTIONAL_MESH_ROLES)
    joined_temporary_path = None
    try:
        other_names = [recorded for recorded in recorded_names if recorded != stored_name]
        meshes_by_name = load_stored_meshes(project_folder, role, other_names)
        meshes_by_name[stored_name] = uploaded_mesh
        joined_temporary_path = write_joined_temporary_file(
            project_folder, role, role_meshes(project_json, role, [meshes_by_name[mesh_name] for mesh_name in sorted(meshes_by_name)]))
        os.replace(upload_path, role_folder / stored_name)
        replace_joined_file(project_folder, role, joined_temporary_path)
    finally:
        upload_path.unlink(missing_ok=True)
        if joined_temporary_path is not None:
            joined_temporary_path.unlink(missing_ok=True)
    recorded_names[stored_name] = len(uploaded_mesh.faces)
    record_stored_file(project_json, role, stored_name, role_folder / stored_name)
