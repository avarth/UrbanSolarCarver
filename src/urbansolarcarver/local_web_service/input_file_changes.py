"""Add, remove and restore the input files of a project.

They are the meshes of each role and the weather file. A test surface file is
a surface set (surface_sets.py).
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
    """Store an uploaded file for a role and rebuild the joined file of a mesh role.

    A mesh is checked with the engine's own loader and a weather file is read as an EPW with Ladybug's reader
    before it is kept, so a file the run would refuse is refused at upload. A file with the name of an earlier upload
    replaces it, also when the names differ only in letter case (one name, one file on Windows).
    Nothing on disk or in project.json changes unless the whole upload, joined file included, succeeds.
    A test surface file is a surface set of the project (add_surface_set): no criterion or study uses it until it is switched on there.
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
            project_config.update_optional_paths(store, project_folder, name)     # a Sun hours criterion with a typed location names the file now
        else:
            if (refusal := mesh_extension_refusal(clean_name)) is not None:
                raise ProjectError(refusal, status_code=422)
            _add_mesh_file(project_folder, project_json, role, clean_name, data)
            if role == site_input.MAX_VOLUME_ROLE:
                site_input.update_kept_volume(project_folder, project_json)     # a base level above the new mesh's lowest point
            if role in picked_surfaces.JOINED_MASS:
                surface_sets.rebuild_picked_sets(project_folder, project_json)         # picked sets follow what they were picked on
            if role in OPTIONAL_MESH_ROLES or role == site_input.MAX_VOLUME_ROLE:
                project_config.update_optional_paths(store, project_folder, name)
        project_json.inputs_revision += 1
        store.write_project_json(name, project_json)
        return _reply(store, name, role, project_json)


def remove_input(store: ProjectStore, name: str, role: str, file_name: str, drop_target_picks: bool = False) -> InputFilesReply:
    """Delete an uploaded file and rebuild the joined file of a mesh role; 404 when the file is not there.

    Nothing is removed unless the joined file of the remaining files could be built. The stored file is not deleted: it moves to
    inputs/removed/<role>/ (keep_removed_file). A test surface file is a surface set (delete_surface_set): refused while a
    criterion or study uses it, and while criteria pick it as a target unless *drop_target_picks*. The weather file, when the site's location comes from it, leaves its location typed in the
    settings first (_keep_weather_files_location): the site has not moved because the file left.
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
    """Before the weather file is removed: when the site's location comes from it (config.yaml holds none typed), write the file's
    latitude, longitude and time zone as the typed location, with *project_json*, its time zone marked as the file's (it
    follows a new longitude in Inputs, as one copied by the switch does). Nothing changes when a location is typed or the
    file has no usable LOCATION line.

    A typed time zone is a whole number of quarter hours (the engine refuses others), so the file's is rounded to the nearest
    quarter hour: a LOCATION line with 5.8 is kept as 5.75, which moves the sun by at most about 7 minutes."""
    shared = project_config.stored_shared_settings(project_folder, name)
    location = project_location.weather_file_location(store, name)
    if has_typed_location(shared) or location is None:
        return
    project_json.time_zone_origin = "weather_file"
    time_zone_in_quarter_hours = round(location.time_zone * 4) / 4
    typed = {"latitude": location.latitude, "longitude": location.longitude, "time_zone": time_zone_in_quarter_hours}
    project_config.write_chain(store, name, project_folder, project_json, {**shared, **typed})


def restore_removed_input(store: ProjectStore, name: str, role: str, kept_as: str, file_name: str) -> InputFilesReply:
    """Add a removed input back from inputs/removed/<role>/<kept_as> as *file_name* (add_input), then drop the kept copy; a
    surface set gets back the name and picks its removal kept beside it. 404 when there is no such kept file."""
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
    """inputs/removed/ of the project, where removed inputs are kept (it may not exist)."""
    return store.open(name) / INPUTS_FOLDER / REMOVED_INPUTS_FOLDER


def removed_inputs_count(store: ProjectStore, name: str) -> int:
    """How many removed inputs the project keeps, the records of surface sets not counted."""
    folder = removed_inputs_folder(store, name)
    if not folder.is_dir():
        return 0
    return sum(1 for path in folder.rglob("*") if path.is_file() and not path.name.endswith(SET_RECORD_SUFFIX))


def input_files(store: ProjectStore, name: str, role: str) -> list[InputFileInfo]:
    """The uploaded files of a role sorted by name, with their triangle counts."""
    _check_role(role)
    return surface_sets.file_infos(store.read_project_json(name), role)


def input_file_path(store: ProjectStore, name: str, role: str, file_name: str) -> Path:
    """The stored file of an upload; 404 when no such upload is recorded."""
    _check_role(role)
    if file_name not in store.read_project_json(name).input_files.get(role, {}):
        raise ProjectError(f"There is no {role} file named '{file_name}'.", status_code=404)
    return stored_file_path(store.open(name), role, file_name)


def input_mesh_as_ply(store: ProjectStore, name: str, role: str, file_name: str) -> bytes:
    """The mesh of a stored file as the engine reads it, as a binary PLY in metres.

    ProjectError 404 when no such upload is recorded or the file is gone, 422 for the weather file and for a file that
    the engine cannot read.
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
    """Read *path* and return its mesh as a PLY. A DXF of 48,000 triangles takes about 6 s to read, so the result is kept.

    *modified_ns* and *size* are part of the key only: a changed file is read again.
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
    """Check an uploaded weather file by reading it as an EPW, then move it over the earlier one.

    Ladybug's reader, which the engine uses for the same file, needs a LOCATION line, the eight header
    lines and the hourly rows of a whole year. The earlier weather file stays when the new one is refused.
    """
    from ladybug.epw import EPW
    inputs_folder = project_folder / INPUTS_FOLDER
    descriptor, upload_name = tempfile.mkstemp(dir=inputs_folder, prefix="upload", suffix=WEATHER_EXTENSION)
    upload_path = Path(upload_name)
    try:
        with os.fdopen(descriptor, "wb") as upload_file:
            upload_file.write(data)
        try:
            EPW(str(upload_path)).dry_bulb_temperature      # the first hourly field loads, and so checks, the whole body
        except Exception as error:      # the reader fails with AssertionError, IndexError or ValueError, by what is wrong
            reason = "its LOCATION line, header lines or fields are missing" if isinstance(error, IndexError) else str(error)
            raise ProjectError(f"'{clean_name}' cannot be read as an EPW weather file: {reason or type(error).__name__}",
                               status_code=422) from error
        os.replace(upload_path, inputs_folder / WEATHER_FILE_NAME)
    finally:
        upload_path.unlink(missing_ok=True)


def _add_mesh_file(project_folder: Path, project_json: ProjectJson, role: str, clean_name: str, data: bytes) -> None:
    """Check an uploaded mesh, build the joined file with it, then move both into place."""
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
