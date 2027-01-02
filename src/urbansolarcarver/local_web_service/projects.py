"""Project folders of the local web service: names, layout and project.json.

A project is a folder in the projects folder. The user gives its name. The
service takes no path from the browser. It makes each path from a checked name.

The other subjects of a project have files of their own, such as
project_config.py and surface_sets.py. Their functions take the `ProjectStore`.
"""
from __future__ import annotations

import contextlib
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

import yaml
from pydantic import ValidationError

from . import test_surfaces
from .api_models import CriterionEntry, ExampleProject, PROJECT_FORMAT, ProjectJson, ProjectSummary
from .criteria import active_criteria
from .example_catalog import read_examples
from .project_file import ProjectFromNewerVersion, parse_project_json
from .project_names import PROJECT_JSON_FILE_NAME, ProjectError, is_project_name, new_project_name, project_key, validate_project_name
from .project_removal import check_project_folder_can_be_removed, move_to_recycle_bin

CONFIG_FILE_NAME = "config.yaml"
RUN_FOLDER = "run"
# Test surfaces are not in this list, because each criterion needs its own (see
# `missing_inputs` in stage_records.py).
REQUIRED_MESH_ROLES = ("max_volume",)
OPTIONAL_MESH_ROLES = ("context", "terrain")
MESH_ROLES = (*REQUIRED_MESH_ROLES, test_surfaces.ROLE, *OPTIONAL_MESH_ROLES)
WEATHER_ROLE = "weather"
WEATHER_FILE_NAME = "weather.epw"
INPUTS_FOLDER = "inputs"
# Folder in inputs/ for the files of removed inputs, with one folder for each
# role. A file that was removed by mistake can be added again from there.
REMOVED_INPUTS_FOLDER = "removed"
JOINED_FOLDER = "inputs/joined"


def is_from_example(project_json: ProjectJson, example: str, example_title: str) -> bool:
    """Return whether a project was made from an example.

    The record in project.json decides. Older projects have no such record. They
    count if their name is exactly the title of the example.
    """
    if project_json.example is None:
        return project_json.name == example_title
    return project_json.example == example


def example_of_project(project_json: ProjectJson) -> ExampleProject | None:
    """Return the packaged example that a project was made from, or None."""
    return next((example for example in read_examples() if is_from_example(project_json, example.name, example.title)), None)


def _utc_iso(timestamp_seconds: float) -> str:
    return datetime.fromtimestamp(timestamp_seconds, timezone.utc).isoformat(timespec="seconds")


def keep_removed_file(project_folder: Path, role: str, stored_path: Path, file_name: str) -> Path | None:
    """Move the file of a removed input to inputs/removed/<role>/.

    If there is already a file of this name, the new one gets " (2)", " (3)" and
    so on.

    Returns
    -------
    Path or None
        New path of the file. None if there was no file.

    Raises
    ------
    OSError
        If the file cannot be moved, for example because a program has it open.
        It then stays where it is.
    """
    if not stored_path.is_file():
        return None
    folder = project_folder / INPUTS_FOLDER / REMOVED_INPUTS_FOLDER / role
    folder.mkdir(parents=True, exist_ok=True)
    stem, suffix = Path(file_name).stem, Path(file_name).suffix
    target, number = folder / file_name, 2
    while target.exists():
        target, number = folder / f"{stem} ({number}){suffix}", number + 1
    os.replace(stored_path, target)
    return target


def picture_files(project_folder: Path) -> list[Path]:
    """Return the pictures in the folder of a project, the oldest first.

    Normally there is at most one. There are two while `save_picture` replaces
    it, and afterwards if the old one could not be deleted.
    """
    return sorted(project_folder.glob("picture-*.jpg"), key=lambda path: path.stat().st_mtime)


def _picture_fingerprint(project_folder: Path) -> str | None:
    pictures = picture_files(project_folder)
    return pictures[-1].stem.removeprefix("picture-") if pictures else None


def write_bytes_atomically(target_path: Path, data: bytes) -> None:
    """Write a file in one step, so that nobody reads an unfinished one."""
    descriptor, temporary_path = tempfile.mkstemp(dir=target_path.parent, prefix=target_path.stem, suffix=".tmp")
    try:
        with os.fdopen(descriptor, "wb") as temporary_file:
            temporary_file.write(data)
        os.replace(temporary_path, target_path)
    except BaseException:
        Path(temporary_path).unlink(missing_ok=True)
        raise


def read_config_file(config_path: Path, name: str) -> dict:
    """Return the settings in a config.yaml.

    The result is empty if the file is empty, is not valid YAML or holds no
    settings. The project can still be opened after such an edit by hand. Its
    results are out of date, and the next save replaces the file.

    Raises
    ------
    ProjectError
        If the file cannot be read or is not in UTF-8 (status 422).
    """
    try:
        config_text = config_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ProjectError(f"{CONFIG_FILE_NAME} of '{name}' cannot be read: {error}", status_code=422) from error
    try:
        stored_config = yaml.safe_load(config_text)
    except yaml.YAMLError:
        return {}
    return stored_config if isinstance(stored_config, dict) else {}


class ProjectStore:
    """Projects in one projects folder."""

    def __init__(self, projects_folder: Path, device: str = "auto"):
        self._projects_folder = Path(projects_folder)
        self._device = device
        self._project_locks: dict[str, threading.RLock] = {}
        self._project_locks_guard = threading.Lock()

    @property
    def projects_folder(self) -> Path:
        return self._projects_folder

    @property
    def device(self) -> str:
        """Return the compute device that is written to config.yaml."""
        return self._device

    def project_lock(self, name: str) -> threading.RLock:
        """Return the lock for changes to one project.

        The service answers several requests at the same time, each in its own
        thread. Two of them could change the same project. Code that reads
        project.json, changes it and writes it back must hold the lock for the
        whole time. A thread that holds the lock can take it again.
        """
        lock_key = project_key(name)
        with self._project_locks_guard:
            return self._project_locks.setdefault(lock_key, threading.RLock())

    @contextlib.contextmanager
    def project_locks(self, *names: str):
        """Hold the locks of several projects, for example the old and new name.

        The locks are always taken in the same order. Otherwise two requests for
        the same two projects could each hold one lock and wait forever for the
        other.
        """
        with contextlib.ExitStack() as held_locks:
            for lock_key in sorted({project_key(name) for name in names}):
                held_locks.enter_context(self.project_lock(lock_key))
            yield

    def project_folder(self, name: str) -> Path:
        """Return the folder of a project. The folder need not exist.

        Raises
        ------
        ProjectError
            If the name is not allowed, or if the folder would not lie directly
            in the projects folder (status 422).
        """
        project_folder = (self._projects_folder / validate_project_name(name)).resolve()
        if project_folder.parent != self._projects_folder.resolve():
            raise ProjectError("The project name does not name a folder of the projects folder.", status_code=422)
        return project_folder

    def mode_chosen(self, name: str) -> None:
        """Record that the user has chosen the mode of a new project.

        The app then no longer asks. The mode itself is saved with the settings
        of the first criterion.
        """
        with self.project_lock(name):
            self.open(name)
            project_json = self.read_project_json(name)
            project_json.mode_to_choose = False
            self.write_project_json(name, project_json)

    def open(self, name: str) -> Path:
        """Return the folder of an existing project.

        Raises
        ------
        ProjectError
            If there is no such project (status 404) or the name is not allowed
            (422).
        """
        project_folder = self.project_folder(name)
        if not (project_folder / PROJECT_JSON_FILE_NAME).is_file():
            raise ProjectError(f"There is no project named '{name.strip(' ')}'.", status_code=404)
        return project_folder

    def list(self) -> list[ProjectSummary]:
        """Return the projects, sorted by name.

        A folder is left out if it has no project.json, if its name is not
        allowed, or if project.json or config.yaml cannot be read. The other
        projects are still listed. A project of a newer version is listed
        without its mode. The user learns about the version when opening it.
        """
        if not self._projects_folder.is_dir():
            return []
        summaries = []
        for project_folder in sorted(self._projects_folder.iterdir(), key=lambda folder: folder.name):
            if not (project_folder / PROJECT_JSON_FILE_NAME).is_file():
                continue
            try:
                summaries.append(self.summary(project_folder.name))
            except ProjectFromNewerVersion:
                modified = self._modified(project_folder)
                summaries.append(ProjectSummary(name=project_folder.name, created=modified, modified=modified, mode="",
                                                picture=_picture_fingerprint(project_folder)))
            except ProjectError:
                continue
        return summaries

    def folders_not_listed(self) -> list[str]:
        """Return the folders with a project whose name is not allowed."""
        if not self._projects_folder.is_dir():
            return []
        return sorted(folder.name for folder in self._projects_folder.iterdir()
                      if not is_project_name(folder.name) and (folder / PROJECT_JSON_FILE_NAME).is_file())

    def summary(self, name: str) -> ProjectSummary:
        """Return the entry of a project in the list of projects."""
        # No save may replace config.yaml while it is read here.
        with self.project_lock(name):
            project_json = self.read_project_json(name)
            project_folder = self.open(name)
            example = example_of_project(project_json)
            return ProjectSummary(
                name=project_json.name,
                created=project_json.created,
                modified=self._modified(project_folder),
                mode=self._mode(project_folder, project_json),
                example=example.name if example is not None else None,
                picture=_picture_fingerprint(project_folder),
            )

    def rename_project(self, name: str, new_name: str) -> Path:
        """Rename the folder of a project and the name in its project.json.

        An older project.json does not record the example that the project was
        made from. Only the name shows it (see `is_from_example`). The example
        is therefore recorded before the name changes.

        Returns
        -------
        Path
            New folder.

        Raises
        ------
        ProjectError
            With status 404 if there is no such project. With 409 if a folder
            has the new name already, the one of this project included. Upper
            and lower case count as the same. With 422 if a name is not allowed,
            if project.json cannot be read, or if the folder cannot be renamed,
            for example because a program has one of its files open. Nothing is
            changed in these cases. With 500 if project.json cannot be written
            and the folder cannot get its old name back.
        OSError
            If project.json cannot be written, but the folder has got its old
            name back.
        """
        old_name, new_name = validate_project_name(name), new_project_name(new_name)
        with self.project_locks(old_name, new_name):
            old_folder = self.open(old_name)
            if new_name != old_name and new_name.lower() == old_name.lower():
                raise ProjectError(f"'{new_name}' differs from '{old_name}' only in letter case. Names that differ only in letter case "
                                   "are the same project, so choose a name that differs in more than letter case.", status_code=409)
            if any(folder.name.lower() == new_name.lower() for folder in self._projects_folder.iterdir()):
                raise ProjectError(f"A project named '{new_name}' already exists (project names ignore letter case).", status_code=409)
            project_json = self.read_project_json(old_name)
            if project_json.example is None:
                example = example_of_project(project_json)
                project_json.example = example.name if example is not None else None
            new_folder = self.project_folder(new_name)
            try:
                os.replace(old_folder, new_folder)
            except OSError as error:
                raise ProjectError(f"'{old_name}' cannot be renamed: {error}. Close any program that has one of its files open.", status_code=422) from error
            project_json.name = new_name
            try:
                self.write_project_json(new_name, project_json)
            except BaseException as error:
                try:
                    os.replace(new_folder, old_folder)
                except OSError as rollback_error:
                    raise ProjectError(f"'{old_name}' was renamed to '{new_name}', but its {PROJECT_JSON_FILE_NAME} could not be updated ({error}) "
                                       f"and the folder could not be moved back ({rollback_error}). The folder is now {new_folder}.",
                                       status_code=500) from error
                raise
            return new_folder

    def delete_project(self, name: str) -> None:
        """Move the folder of a project to the recycle bin.

        The caller makes sure that no run of the project is active.

        Raises
        ------
        ProjectError
            If `check_project_folder_can_be_removed` refuses the folder, or if
            it cannot be moved. Nothing is changed then.
        """
        with self.project_lock(name):
            move_to_recycle_bin(check_project_folder_can_be_removed(self._projects_folder, name))

    def projects_of_examples(self, example_titles: dict[str, str]) -> dict[str, str | None]:
        """Return the name of the project that was made from each example.

        Parameters
        ----------
        example_titles : dict
            Title of each example, by its name.

        Returns
        -------
        dict
            Name of the project, by the name of the example. If there are
            several, the one that was changed last. None if there is none.
        """
        newest_by_example: dict[str, ProjectSummary] = {}
        for summary in self.list():
            try:
                project_json = self.read_project_json(summary.name)
            except ProjectError:
                continue
            for example, example_title in example_titles.items():
                newest = newest_by_example.get(example)
                if is_from_example(project_json, example, example_title) and (newest is None or summary.modified > newest.modified):
                    newest_by_example[example] = summary
        return {example: newest_by_example[example].name if example in newest_by_example else None for example in example_titles}

    def project_of_example(self, example: str, example_title: str) -> str | None:
        """Return the name of the project made from one example, or None.

        See `projects_of_examples`.
        """
        return self.projects_of_examples({example: example_title})[example]

    def read_project_json(self, name: str) -> ProjectJson:
        """Return the content of project.json.

        `name` in the result is always the name of the folder. The name in the
        file is wrong if the folder was renamed or copied outside the app.

        The lock of the project is held while the file is open, because Windows
        cannot replace an open file. A save at the same time would fail.

        Raises
        ------
        ProjectFromNewerVersion
            If a newer version has saved the project.
        ProjectError
            If there is no such project (status 404) or the file cannot be read
            (422).
        """
        with self.project_lock(name):
            project_folder = self.open(name)
            try:
                project_json = parse_project_json((project_folder / PROJECT_JSON_FILE_NAME).read_text(encoding="utf-8"), name)
            except (ValidationError, OSError, UnicodeDecodeError) as error:
                raise ProjectError(f"{PROJECT_JSON_FILE_NAME} of '{name}' cannot be read: {error}", status_code=422) from error
            project_json.name = project_folder.name
            return project_json

    def write_project_json(self, name: str, data: ProjectJson) -> None:
        """Write project.json in the format of this version.

        The file is replaced in one step, so that nobody reads an unfinished
        one.
        """
        data.format_version = PROJECT_FORMAT
        project_folder = self.project_folder(name)
        descriptor, temporary_path = tempfile.mkstemp(dir=project_folder, prefix=PROJECT_JSON_FILE_NAME, suffix=".tmp")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as temporary_file:
                temporary_file.write(data.model_dump_json(indent=1))
            os.replace(temporary_path, project_folder / PROJECT_JSON_FILE_NAME)
        except BaseException:
            Path(temporary_path).unlink(missing_ok=True)
            raise

    def criteria(self, name: str) -> list[CriterionEntry]:
        """Return all criteria of a project, in carving order."""
        return self.read_project_json(name).criteria

    def weather_file_path(self, name: str) -> Path | None:
        """Return the weather file of a project, or None."""
        weather_path = self.open(name) / INPUTS_FOLDER / WEATHER_FILE_NAME
        return weather_path if weather_path.is_file() else None


    @staticmethod
    def _modified(project_folder: Path) -> str:
        file_paths = [project_folder / PROJECT_JSON_FILE_NAME, project_folder / CONFIG_FILE_NAME]
        return _utc_iso(max(path.stat().st_mtime for path in file_paths if path.is_file()))

    @staticmethod
    def _mode(project_folder: Path, project_json: ProjectJson) -> str:
        """Return the mode of the first criterion that is not bypassed.

        If all are bypassed, the first one counts. The result is empty if
        config.yaml is missing or has no criteria.
        """
        config_path = project_folder / CONFIG_FILE_NAME
        if not config_path.is_file():
            return ""
        stored_config = read_config_file(config_path, project_folder.name)
        if "criteria" in stored_config:
            first = (active_criteria(project_json.criteria) or project_json.criteria)[:1]
            return str(first[0].settings.get("mode", "")) if first else ""
        return ""
