"""Find input files that were changed in the project folder outside the app.

The service keeps the input files in inputs/<role>/ and the weather file as
inputs/weather.epw. For meshes, the engine reads joined files in inputs/joined/
that are built from them. If a user saves a new export over an input file, the
joined file stays as it was. Results of the earlier file would then seem up to
date.

project.json therefore holds a `StoredFileRecord` for each input file.
`refresh_changed_inputs` compares the records with the folder and builds the
joined files again. The app shows a `ChangedFileNotice` for each changed file
that affects results, until the user dismisses it.
"""
from __future__ import annotations

import contextlib
from datetime import datetime, timezone
from pathlib import Path


from . import picked_surfaces, project_config, surface_sets, test_surfaces
from .criteria import looks_at_targets
from .api_models import ChangedFileNotice, InputFileChange, ProjectJson, StoredFileRecord
from .joined_files import (
    file_record, join_test_surfaces_again, load_stored_meshes, record_stored_file, replace_joined_file, role_meshes, same_joined_content, stored_file_path, users_of_files, write_joined_temporary_file,
)
from .projects import JOINED_FOLDER, WEATHER_ROLE, ProjectError
from .site_input import update_kept_volume

# Words for the roles in messages to the user.
ROLE_WORDS = {"max_volume": "maximum volume", "test_surfaces": "test surface", "context": "context", "terrain": "terrain", "weather": "weather"}


def refresh_changed_inputs(store, name: str) -> bool:
    """Build changed input files into the joined files of a project.

    A file has changed if its content differs from its record. The content is
    read only if the size or the time of the last change differs. The role
    decides what happens to a changed file:

    - Test surfaces: the joined files of the criteria and studies that use the
      file are built again. The copy from before its surfaces were turned is
      deleted.
    - Maximum volume, context and terrain: the joined file of the role is built
      again. If its content differs, `inputs_revision` rises. This number in
      project.json counts the changes of these inputs and of the weather file.
      After a change of the context or the maximum volume, the picked surface
      sets are built again. Files of the maximum volume are skipped while it is
      made from sites.
    - Weather: `inputs_revision` rises, and the file gets a notice.

    A joined file is replaced only if its content differs. Otherwise the results
    stay up to date and the changed file gets no notice. View targets are an
    exception: they always get a notice, because a run reads the files
    themselves.

    A file without a record belongs to an older project. It counts as changed. A
    weather file only gets a record then. Missing files are left out here (see
    `input_changes`).

    Opening a project, reading its stage status and starting a run all call this
    function first. It is therefore also the place that converts a project from
    the development branch of the Views mode (see
    `store_typed_regions_as_features`).

    Returns
    -------
    bool
        Whether project.json was changed. The conversion does not count.

    Raises
    ------
    StoredFilesNotRead
        If a file could not be read, for example while it is copied, or if a
        file needed for the same joined file is missing. No changed file of this
        role is then built in. The other roles are. The records of the files
        that were not built in stay, so the next call tries them again.

        The error is also raised if a picked surface set cannot be joined again,
        because another test surface file cannot be read. In this case, the
        joined file of the context or the maximum volume can be replaced
        already.
    """
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        project_config.store_typed_regions_as_features(store, name, project_json)
        as_read = project_json.model_dump()
        first_error: ProjectError | None = None
        # (role, file name) of each file that could not be read or built in.
        not_read: set[tuple[str, str]] = set()
        renewed: dict[tuple[str, str], StoredFileRecord] = {}
        suspects: dict[str, dict[str, tuple[StoredFileRecord | None, StoredFileRecord]]] = {}
        for role, file_names in project_json.input_files.items():
            for file_name in file_names:
                path = stored_file_path(project_folder, role, file_name)
                try:
                    status = path.stat()
                except OSError:
                    continue
                old_record = project_json.stored_files.get(role, {}).get(file_name)
                if old_record is not None and (old_record.size, old_record.modified_ns) == (status.st_size, status.st_mtime_ns):
                    continue
                try:
                    new_record = file_record(path)
                except OSError as error:
                    first_error = first_error or _not_read(role, file_name, error)
                    not_read.add((role, file_name))
                    continue
                if old_record is not None and old_record.digest == new_record.digest:
                    renewed[(role, file_name)] = new_record
                else:
                    suspects.setdefault(role, {})[file_name] = (old_record, new_record)
        listed = {(role, file_name) for role, file_names in project_json.input_files.items() for file_name in file_names}
        unlisted = [(role, file_name) for role, records in project_json.stored_files.items() for file_name in records
                    if (role, file_name) not in listed]
        for role, file_name in unlisted:
            del project_json.stored_files[role][file_name]
        noticed: list[tuple[str, str]] = []
        for role, files in sorted(suspects.items()):
            try:
                if role == WEATHER_ROLE:
                    changed_names = [file_name for file_name, (old_record, _) in files.items() if old_record is not None]
                    if changed_names:
                        project_json.inputs_revision += 1
                elif role == test_surfaces.ROLE:
                    changed_names = join_test_surfaces_again(project_folder, project_json, sorted(files))
                    # The copy from before surfaces were turned belongs to the
                    # file that was replaced.
                    for file_name in files:
                        with contextlib.suppress(OSError):
                            test_surfaces.original_path(project_folder, file_name).unlink(missing_ok=True)
                elif role == "max_volume" and project_json.max_volume_source == "sites":
                    # The maximum volume is made from the sites. Its files are
                    # kept but not used.
                    changed_names = []
                else:
                    changed_names = _join_mesh_role_again(store, name, project_folder, project_json, role, sorted(files))
                    if role in picked_surfaces.JOINED_MASS and changed_names:
                        surface_sets.rebuild_picked_sets(project_folder, project_json)
            except (ProjectError, OSError) as error:
                first_error = first_error or (error if isinstance(error, ProjectError) else _not_read(role, ", ".join(sorted(files)), error))
                not_read.update((role, file_name) for file_name in files)
                continue
            for file_name, (_, new_record) in files.items():
                renewed[(role, file_name)] = new_record
            noticed.extend((role, file_name) for file_name in changed_names)
        for (role, file_name), new_record in renewed.items():
            project_json.stored_files.setdefault(role, {})[file_name] = new_record
        if _picked_sets_written_before(store, project_folder, project_json):
            try:
                surface_sets.rebuild_picked_sets(project_folder, project_json)
            except ProjectError as error:
                first_error = first_error or error
        noticed_on =datetime.now(timezone.utc).isoformat(timespec="seconds")
        project_json.changed_files = [notice for notice in project_json.changed_files if (notice.role, notice.file_name) not in noticed]
        project_json.changed_files.extend(ChangedFileNotice(role=role, file_name=file_name, noticed=noticed_on) for role, file_name in noticed)
        changed = project_json.model_dump() != as_read
        if changed:
            store.write_project_json(name, project_json)
        if first_error is not None:
            raise StoredFilesNotRead(first_error, frozenset(not_read)) from first_error
        return changed


class StoredFilesNotRead(ProjectError):
    """Error for input files that could not be read or built in.

    It has the message and the status of the first error.

    Attributes
    ----------
    files : frozenset of (str, str)
        Role and name of each of these files. A missing file is not among them,
        even if the others could not be built in because of it.
    """

    def __init__(self, first_error: ProjectError, files: frozenset[tuple[str, str]]):
        super().__init__(str(first_error), first_error.status_code)
        self.files = files


def _picked_sets_written_before(store, project_folder: Path, project_json: ProjectJson) -> bool:
    """Return whether the file of a picked surface set must be written again.

    This is so for files of older projects, in which pieces that touch are one
    surface (see `written_with_pieces_apart`).
    """
    for file_name, surface_set in project_json.surface_sets.items():
        path = test_surfaces.stored_path(project_folder, file_name)
        if surface_set.picks and file_name in project_json.input_files.get(test_surfaces.ROLE, {}) and path.is_file():
            with contextlib.suppress(OSError):
                if not picked_surfaces.written_with_pieces_apart(path):
                    return True
    return False


def _not_read(role: str, file_names: str, error: OSError) -> ProjectError:
    """Return the error for input files that could not be read."""
    return ProjectError(f"The {ROLE_WORDS.get(role, role)} file '{file_names}' in the project folder could not be read: {error}", status_code=422)


def build_in_test_surface_file(project_folder: Path, project_json: ProjectJson, file_name: str) -> None:
    """Update the joined files after the service replaced a test surface file.

    This has the same effect as an upload. The joined files of all criteria and
    studies that use the file are replaced, and their results go out of date.
    There is no notice, and `inputs_revision` stays the same. The caller must
    write project.json.

    Raises
    ------
    ProjectError
        If a test surface file cannot be read (status 422) or a joined file
        cannot be written (500). No joined file is replaced then.
    """
    path = test_surfaces.stored_path(project_folder, file_name)
    meshes = test_surfaces.load_stored_meshes(project_folder, [file_name])
    file_names_by_key = users_of_files(project_json, [file_name])
    joined_files = test_surfaces.build_joined_files(project_folder, file_names_by_key, meshes)
    try:
        test_surfaces.install_joined_files(project_folder, joined_files)
    finally:
        test_surfaces.remove_temporary_files(joined_files)
    project_json.input_files[test_surfaces.ROLE][file_name] = len(meshes[file_name].faces)
    record_stored_file(project_json, test_surfaces.ROLE, file_name, path)


def _join_mesh_role_again(store, name: str, project_folder: Path, project_json: ProjectJson, role: str, file_names: list[str]) -> list[str]:
    """Build the joined file of maximum volume, context or terrain again.

    Returns
    -------
    list of str
        `file_names` if the content of the joined file changed, otherwise empty.
    """
    meshes = load_stored_meshes(project_folder, role, list(project_json.input_files.get(role, {})))
    for file_name in file_names:
        project_json.input_files[role][file_name] = len(meshes[file_name].faces)
    joined_temporary_path = write_joined_temporary_file(
        project_folder, role, role_meshes(project_json, role, [meshes[file_name] for file_name in sorted(meshes)]))
    try:
        if same_joined_content(joined_temporary_path, project_folder / JOINED_FOLDER / f"{role}.ply"):
            return []
        # `inputs_revision` must be stored before the joined file is replaced.
        # In older projects, only this number shows that the inputs of a result
        # have changed. In the other order, a crash between the two steps would
        # leave results of the earlier file that seem up to date.
        project_json.inputs_revision += 1
        store.write_project_json(name, project_json)
        replace_joined_file(project_folder, role, joined_temporary_path)
        # Base heights are measured from the lowest point of the maximum volume.
        if role == "max_volume":
            if update_kept_volume(project_folder, project_json):
                project_config.update_optional_paths(store, project_folder, name)
    finally:
        if joined_temporary_path is not None:
            joined_temporary_path.unlink(missing_ok=True)
    return file_names


def input_changes(store, name: str) -> list[InputFileChange]:
    """Return the changed input files of a project, then the missing ones.

    Both are sorted by role and name. Changed files are those with a notice that
    the user has not dismissed. `refresh_changed_inputs` must find them first.
    """
    project_folder = store.open(name)
    project_json = store.read_project_json(name)
    changed = sorted((notice for notice in project_json.changed_files if notice.file_name in project_json.input_files.get(notice.role, {})),
                     key=lambda notice: (notice.role, notice.file_name))
    return [*(InputFileChange(role=notice.role, file_name=notice.file_name, state="changed", noticed=notice.noticed) for notice in changed),
            *(InputFileChange(role=role, file_name=file_name, state="missing") for role, file_name in missing_files(store, project_folder, project_json))]


def missing_files(store, project_folder: Path, project_json: ProjectJson) -> list[tuple[str, str]]:
    """Return role and name of the input files that are not in the folder."""
    return sorted((role, file_name) for role, file_names in project_json.input_files.items() for file_name in file_names
                  if not stored_file_path(project_folder, role, file_name).is_file())


def refuse_missing_files(store, name: str, job: str) -> None:
    """Raise an error if a run or a simulation needs a file that is missing.

    Without this check, the engine would read the joined files that were built
    from the missing file.

    Parameters
    ----------
    store : ProjectStore
    name : str
    job : {'run', 'simulation'}
        A run needs the test surfaces of all criteria that are not bypassed
        (switched off), and the view targets of those that look at targets. A
        simulation needs the test surfaces of all studies. Both need all files
        of the other roles. This includes files of the maximum volume that are
        not used because it is made from sites.

    Raises
    ------
    ProjectError
        With the names of the missing files (status 422).
    """
    project_json = store.read_project_json(name)
    if job == "run":
        criteria_on = [criterion for criterion in project_json.criteria if not criterion.bypassed]
        listed = {file_name for criterion in criteria_on for file_name in criterion.test_surface_files}
        listed |= {file_name for criterion in criteria_on if looks_at_targets(criterion) for file_name in criterion.view_target_files}
    else:
        listed = {file_name for study in project_json.studies for file_name in study.test_surface_files}
    missing = [(role, file_name) for role, file_name in missing_files(store, store.open(name), project_json)
               if role != test_surfaces.ROLE or file_name in listed]
    if missing:
        listed = ", ".join(f"the {ROLE_WORDS.get(role, role)} file '{file_name}'" for role, file_name in missing)
        raise ProjectError(f"Missing from the project folder: {listed}. Put it back, or remove it from the project.", status_code=422)


def dismiss_changes(store, name: str) -> None:
    """Delete the notices of changed input files."""
    with store.project_lock(name):
        project_json = store.read_project_json(name)
        if project_json.changed_files:
            project_json.changed_files = []
            store.write_project_json(name, project_json)
