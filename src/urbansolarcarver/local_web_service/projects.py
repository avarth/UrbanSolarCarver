"""Project folders of the local web service: names, layout and project.json.

Each other subject of a project has a file of its own, with functions that take
the store: project_config.py, criterion_changes.py, surface_sets.py and others.

A project is a folder under the projects folder, named by the user. The
service never takes a path from the browser, so every folder is derived from
a validated name and checked to be a direct child of the projects folder.
"""
from __future__ import annotations

import contextlib
import functools
import importlib
import inspect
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
from .project_names import PROJECT_JSON_FILE_NAME, ProjectError, validate_project_name
from .project_removal import check_project_folder_can_be_removed, move_to_recycle_bin

CONFIG_FILE_NAME = "config.yaml"
RUN_FOLDER = "run"
REQUIRED_MESH_ROLES = ("max_volume",)       # the test surfaces are required per criterion (see missing_inputs)
OPTIONAL_MESH_ROLES = ("context", "terrain")   # existing surroundings and terrain: a run without them is a run as before
MESH_ROLES = (*REQUIRED_MESH_ROLES, test_surfaces.ROLE, *OPTIONAL_MESH_ROLES)
WEATHER_ROLE = "weather"
WEATHER_FILE_NAME = "weather.epw"
INPUTS_FOLDER = "inputs"
# Where a removed input's stored file goes, one folder per role (inputs/removed/<role>/): removing a file takes it out of the
# project and its calculations but keeps it, so an accidental removal is undone by adding it again (decided 2026-11-09).
REMOVED_INPUTS_FOLDER = "removed"
JOINED_FOLDER = "inputs/joined"


def is_from_example(project_json: ProjectJson, example: str, example_title: str) -> bool:
    """Whether a project was made from the example named *example* (titled *example_title*).

    project.json records the example, so a renamed project is still found. A project made before the field existed counts
    when its name is exactly the example's title; numbered copies ("New urban block 2") stay ordinary projects.
    """
    if project_json.example is None:
        return project_json.name == example_title
    return project_json.example == example


def example_of_project(project_json: ProjectJson) -> ExampleProject | None:
    """The packaged example a project was made from (see is_from_example), None for any other project."""
    return next((example for example in read_examples() if is_from_example(project_json, example.name, example.title)), None)


def _utc_iso(timestamp_seconds: float) -> str:
    return datetime.fromtimestamp(timestamp_seconds, timezone.utc).isoformat(timespec="seconds")


def keep_removed_file(project_folder: Path, role: str, stored_path: Path, file_name: str) -> Path | None:
    """Move the stored file of a removed input to inputs/removed/<role>/<file_name>, where it can be found and added again; the
    path it got, or None when there was no file. A name already there gets " (2)", " (3)" and so on. OSError when it cannot move
    (a program has it open), and the file stays."""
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
    """The project's picture (project_pictures.py), oldest first: one, or two for the moment one replaces another."""
    return sorted(project_folder.glob("picture-*.jpg"), key=lambda path: path.stat().st_mtime)


def _picture_fingerprint(project_folder: Path) -> str | None:
    pictures = picture_files(project_folder)
    return pictures[-1].stem.removeprefix("picture-") if pictures else None


def write_bytes_atomically(target_path: Path, data: bytes) -> None:
    """Write *data* so that a reader never sees a partial file."""
    descriptor, temporary_path = tempfile.mkstemp(dir=target_path.parent, prefix=target_path.stem, suffix=".tmp")
    try:
        with os.fdopen(descriptor, "wb") as temporary_file:
            temporary_file.write(data)
        os.replace(temporary_path, target_path)
    except BaseException:
        Path(temporary_path).unlink(missing_ok=True)
        raise


def read_config_file(config_path: Path, name: str) -> dict:
    """The settings a config.yaml holds as a dict; ProjectError(422) when the file cannot be read or is not UTF-8.

    An empty file, one that holds no mapping, or one with a YAML syntax error (a hand edit) gives an empty
    dict: it sets no setting, so it fails validation like any other config without a mode, the project
    still opens with every completed stage out of date, and the next save replaces the file.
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
    """The projects under one projects folder."""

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
        """The compute device that config.yaml names."""
        return self._device

    def project_lock(self, name: str) -> threading.RLock:
        """The lock that serializes changes to one project.

        The HTTP layer runs requests in a thread pool, so two requests can change the same project
        at once. Every read-modify-write of project.json (and the files it describes) holds this
        lock; it is re-entrant, so a caller may hold it around several store calls.
        """
        lock_key = validate_project_name(name).lower()   # Windows folder names ignore letter case
        with self._project_locks_guard:
            return self._project_locks.setdefault(lock_key, threading.RLock())

    @contextlib.contextmanager
    def project_locks(self, *names: str):
        """Hold the locks of several projects at once, taken in one order (by lower-case name, each once).

        A request that needs two projects (a rename needs the old and the new name) must take them through this, so that
        two requests that name the same projects in opposite order cannot each hold one lock and wait for the other.
        """
        with contextlib.ExitStack() as held_locks:
            for lock_key in sorted({validate_project_name(name).lower() for name in names}):
                held_locks.enter_context(self.project_lock(lock_key))
            yield

    def project_folder(self, name: str) -> Path:
        """The folder of a project with a valid name, guaranteed to lie directly in the projects folder."""
        project_folder = (self._projects_folder / validate_project_name(name)).resolve()
        if project_folder.parent != self._projects_folder.resolve():
            raise ProjectError("The project name does not name a folder of the projects folder.", status_code=422)
        return project_folder

    def mode_chosen(self, name: str) -> None:
        """The user chose the mode of a new project's first criterion (saved with its settings): the app stops asking."""
        with self.project_lock(name):
            self.open(name)
            project_json = self.read_project_json(name)
            project_json.mode_to_choose = False
            self.write_project_json(name, project_json)

    def open(self, name: str) -> Path:
        """The folder of an existing project."""
        project_folder = self.project_folder(name)
        if not (project_folder / PROJECT_JSON_FILE_NAME).is_file():
            raise ProjectError(f"There is no project named '{name.strip(' ')}'.", status_code=404)
        return project_folder

    def list(self) -> list[ProjectSummary]:
        """The projects sorted by name.

        A folder is skipped, not reported as an error, when it is not a project this service
        could have made: no project.json, a name the service would not accept, or a project.json
        or config.yaml that cannot be read. One bad folder must not hide the other projects.
        A config.yaml with a YAML syntax error is read as holding no settings, so its project is listed without a mode.
        A project saved by a newer version is listed without a mode too: opening it says that it needs that version.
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

    def summary(self, name: str) -> ProjectSummary:
        """The list row of one existing project."""
        with self.project_lock(name):   # config.yaml is read here too, and a save replaces it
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
        """Rename the project folder and the name in its project.json; the new folder.

        ProjectError: 422 for a bad new name, 404 for an unknown project, 409 when a project (or any folder) already has the
        new name, also in another letter case (folder names ignore it on Windows), with its own message when the new name
        differs from the old one only in letter case, and 422 when the folder cannot be moved (a program has a file of it
        open). Nothing changes then.

        A project made before project.json recorded the example counts as from an example only while its name is the
        example's title (see is_from_example), so the example is recorded with the new name and the link survives the rename.
        """
        old_name, new_name = validate_project_name(name), validate_project_name(new_name)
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
        """Move the project folder to the recycle bin when the guardrails of project_removal allow it; ProjectError otherwise, and nothing changes.

        The caller makes sure no run of the project is active.
        """
        with self.project_lock(name):
            move_to_recycle_bin(check_project_folder_can_be_removed(self._projects_folder, name))

    def projects_of_examples(self, example_titles: dict[str, str]) -> dict[str, str | None]:
        """For each example (name -> title) the project made from it (see is_from_example), in one pass over the projects.

        When several projects come from one example the most recently modified one is named; None when there is none.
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
        """The name of the project made from one example (see projects_of_examples), None when there is none."""
        return self.projects_of_examples({example: example_title})[example]

    def read_project_json(self, name: str) -> ProjectJson:
        """project.json of a project, read under the project lock.

        On Windows a file that is open cannot be replaced, so a read without the lock can make a concurrent
        write_project_json fail with PermissionError (for example the record a finished run writes).
        ProjectFromNewerVersion when a later version saved it: its file is not touched.
        """
        with self.project_lock(name):
            project_json_path = self.open(name) / PROJECT_JSON_FILE_NAME
            try:
                project_json = parse_project_json(project_json_path.read_text(encoding="utf-8"), name)
            except (ValidationError, OSError, UnicodeDecodeError) as error:
                raise ProjectError(f"{PROJECT_JSON_FILE_NAME} of '{name}' cannot be read: {error}", status_code=422) from error
            return project_json

    def write_project_json(self, name: str, data: ProjectJson) -> None:
        """Write project.json, in the format of this version, through a temporary file in the same folder, so a reader never sees
        a partial file."""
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
        """The criteria of a project in carving order, bypassed ones included."""
        return self.read_project_json(name).criteria

    def weather_file_path(self, name: str) -> Path | None:
        """The project's weather file; None when none was added."""
        weather_path = self.open(name) / INPUTS_FOLDER / WEATHER_FILE_NAME
        return weather_path if weather_path.is_file() else None


    @staticmethod
    def _modified(project_folder: Path) -> str:
        file_paths = [project_folder / PROJECT_JSON_FILE_NAME, project_folder / CONFIG_FILE_NAME]
        return _utc_iso(max(path.stat().st_mtime for path in file_paths if path.is_file()))

    @staticmethod
    def _mode(project_folder: Path, project_json: ProjectJson) -> str:
        """The mode of the project's first criterion that is on (the first one when none is); "" without a config.yaml or one that
        sets no mode (a hand edit)."""
        config_path = project_folder / CONFIG_FILE_NAME
        if not config_path.is_file():
            return ""
        stored_config = read_config_file(config_path, project_folder.name)
        if "criteria" in stored_config:
            first = (active_criteria(project_json.criteria) or project_json.criteria)[:1]
            return str(first[0].settings.get("mode", "")) if first else ""
        return ""

    def __getattr__(self, name: str):
        """The function that a method of this class became, for the tests that call it by its old name."""
        if name not in _FUNCTIONS_OF_METHODS:
            raise AttributeError(name)
        module, function_name = _FUNCTIONS_OF_METHODS[name]
        function = getattr(importlib.import_module(f"{__package__}.{module}"), function_name)
        takes_the_store = next(iter(inspect.signature(function).parameters)) == "store"
        return functools.partial(function, self) if takes_the_store else function


# The methods that became functions: the old name, and the file and name of the function.
_FUNCTIONS_OF_METHODS = {
    "_role_meshes": ("joined_files", "role_meshes"),
    "_load_stored_meshes": ("joined_files", "load_stored_meshes"),
    "_write_joined_temporary_file": ("joined_files", "write_joined_temporary_file"),
    "_replace_joined_file": ("joined_files", "replace_joined_file"),
    "joined_bounds": ("joined_files", "joined_bounds"),
    "_stored_file_path": ("joined_files", "stored_file_path"),
    "_join_test_surfaces": ("joined_files", "join_test_surfaces"),
    "read_stored_config": ("project_config", "read_stored_config"),
    "read_settings": ("project_config", "read_settings"),
    "config_from_settings": ("project_config", "config_from_settings"),
    "load_project_config": ("project_config", "load_project_config"),
    "write_config_from_values": ("project_config", "write_config_from_values"),
    "write_shared_settings": ("project_config", "write_shared_settings"),
    "_criterion_for_settings": ("project_config", "_criterion_for_settings"),
    "_config_from_browser_values": ("project_config", "_config_from_browser_values"),
    "_validated_criterion_settings": ("project_config", "validated_criterion_settings"),
    "_stored_shared_settings": ("project_config", "stored_shared_settings"),
    "_shared_settings_of": ("project_config", "_shared_settings_of"),
    "_with_sites_plot_area": ("project_config", "_with_sites_plot_area"),
    "_chain_config_document": ("project_config", "_chain_config_document"),
    "_chain_config_text": ("project_config", "_chain_config_text"),
    "_rewrite_chain": ("project_config", "rewrite_chain"),
    "_write_chain": ("project_config", "write_chain"),
    "_check_chain_loads": ("project_config", "_check_chain_loads"),
    "_update_optional_paths": ("project_config", "update_optional_paths"),
    "_service_paths_for_mode": ("project_config", "_service_paths_for_mode"),
    "_optional_service_paths": ("project_config", "_optional_service_paths"),
    "_without_service_owned": ("project_config", "_without_service_owned"),
    "_without_location_set_to_none": ("project_config", "_without_location_set_to_none"),
    "stored_grid_plan": ("project_config", "stored_grid_plan"),
    "_plan_and_check_grid": ("project_config", "_plan_and_check_grid"),
    "_grid_plan_reply": ("project_config", "_grid_plan_reply"),
    "_last_scoring": ("project_config", "_last_scoring"),
    "cold_period": ("project_location", "cold_period"),
    "_weather_location_fields": ("project_location", "_weather_location_fields"),
    "weather_location": ("project_location", "weather_location"),
    "weather_latitude": ("project_location", "weather_latitude"),
    "weather_file_location": ("project_location", "weather_file_location"),
    "typed_site_location": ("project_location", "typed_site_location"),
    "site_location": ("project_location", "site_location"),
    "site_location_fields": ("project_location", "site_location_fields"),
    "add_criterion_test_surface": ("surface_sets", "add_criterion_test_surface"),
    "add_study_test_surface": ("surface_sets", "add_study_test_surface"),
    "_add_uploaded_test_surface": ("surface_sets", "_add_uploaded_test_surface"),
    "use_test_surface": ("surface_sets", "use_test_surface"),
    "remove_criterion_test_surface": ("surface_sets", "remove_criterion_test_surface"),
    "use_study_test_surface": ("surface_sets", "use_study_test_surface"),
    "remove_study_test_surface": ("surface_sets", "remove_study_test_surface"),
    "_refuse_target_as_test_surface": ("surface_sets", "_refuse_target_as_test_surface"),
    "set_view_targets": ("surface_sets", "set_view_targets"),
    "_write_after_test_surface_change": ("surface_sets", "_write_after_test_surface_change"),
    "add_surface_set": ("surface_sets", "add_surface_set"),
    "pick_surface_set": ("surface_sets", "pick_surface_set"),
    "draw_surface_set": ("surface_sets", "draw_surface_set"),
    "surface_set_outline": ("surface_sets", "surface_set_outline"),
    "surface_set_picks": ("surface_sets", "surface_set_picks"),
    "rename_surface_set": ("surface_sets", "rename_surface_set"),
    "delete_surface_set": ("surface_sets", "delete_surface_set"),
    "_surface_set_users": ("surface_sets", "_surface_set_users"),
    "_criteria_targeting": ("surface_sets", "_criteria_targeting"),
    "_write_after_set_change": ("surface_sets", "_write_after_set_change"),
    "_keep_removed_test_surface": ("surface_sets", "_keep_removed_test_surface"),
    "rebuild_picked_sets": ("surface_sets", "rebuild_picked_sets"),
    "_file_infos": ("surface_sets", "file_infos"),
    "_file_info": ("surface_sets", "file_info"),
    "add_criterion": ("criterion_changes", "add_criterion"),
    "update_criterion": ("criterion_changes", "update_criterion"),
    "delete_criterion": ("criterion_changes", "delete_criterion"),
    "duplicate_criterion": ("criterion_changes", "duplicate_criterion"),
    "reorder_criteria": ("criterion_changes", "reorder_criteria"),
    "studies": ("study_changes", "studies"),
    "add_study": ("study_changes", "add_study"),
    "update_study": ("study_changes", "update_study"),
    "delete_study": ("study_changes", "delete_study"),
    "duplicate_study": ("study_changes", "duplicate_study"),
    "reorder_studies": ("study_changes", "reorder_studies"),
    "add_input": ("input_file_changes", "add_input"),
    "remove_input": ("input_file_changes", "remove_input"),
    "_keep_weather_files_location": ("input_file_changes", "_keep_weather_files_location"),
    "restore_removed_input": ("input_file_changes", "restore_removed_input"),
    "removed_inputs_folder": ("input_file_changes", "removed_inputs_folder"),
    "removed_inputs_count": ("input_file_changes", "removed_inputs_count"),
    "input_files": ("input_file_changes", "input_files"),
    "input_file_path": ("input_file_changes", "input_file_path"),
    "_check_role": ("input_file_changes", "_check_role"),
    "_reply": ("input_file_changes", "_reply"),
    "_store_weather_file": ("input_file_changes", "_store_weather_file"),
    "_add_mesh_file": ("input_file_changes", "_add_mesh_file"),
    "create": ("new_projects", "create_project"),
    "create_example_project": ("new_projects", "create_example_project"),
    "reset_project_to_example": ("new_projects", "reset_project_to_example"),
    "refresh_changed_inputs": ("stored_files", "refresh_changed_inputs"),
    "dismiss_input_changes": ("stored_files", "dismiss_changes"),
}
