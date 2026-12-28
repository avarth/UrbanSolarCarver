"""Project folders of the local web service: names, layout and project.json.

A project is a folder under the projects folder, named by the user. The
service never takes a path from the browser, so every folder is derived from
a validated name and checked to be a direct child of the projects folder.
"""
from __future__ import annotations

import contextlib
import copy
import json
import math
import os
import re
import shutil
import tempfile
import threading
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, get_args

import trimesh
import yaml
from pydantic import ValidationError

from ..chain_config import CRITERION_KEYS, load_chain
from ..cold_period import cold_period_from_weather_file
from ..errors import ConfigError, ConfigFieldError, InputError
from ..grid_planning import MAX_GRID_VOXELS, VoxelGridPlan, check_voxel_grid_budget, plan_voxel_grid
from ..io import load_mesh, save_mesh
from ..load_config import build_config, build_config_from_mode_starting_values
from ..mode_registry import MODES, mode_spec
from ..pydantic_schemas import UserConfig, config_field_errors
from ..site_location import SiteLocation, distance_km
from . import context_blocks, ground_surfaces, location_data, picked_surfaces, site_input, stored_files, test_surfaces, uploads, view_features
from .api_models import GroundOutline, SurfacePick, SurfaceSetJson, ViewFeatureJson, ViewFeaturesBody
from .api_models import (
    ColdPeriodDates, ColdPeriodReply, ConfigReply, CriterionEntry, ExampleProject, GridPlanReply, HeightsJson, InputFileInfo, InputFilesReply,
    NEW_PROJECT_HEIGHTS, PROJECT_FORMAT, NearestCityReply, ProjectJson, ProjectSummary, SiteJson, SiteLocationReply, StudyEntry, TimeZoneOrigin,
)
from .criteria import (
    kept_volume_service_path, has_typed_location, LOCATION_KEYS,
    CRITERIA_FOLDER, OPTIONAL_SERVICE_PATHS, SERVICE_PATHS, active_criteria, append_criterion, chain_config_document, chain_config_text, checked_colour,
    checked_criterion_name, criterion_run_folder, find_criterion, flat_settings, joined_test_surfaces_path, picked_view_settings,
    reads_weather_file, LIFTED_TO_SHARED, lifted_from_config, set_criterion_settings, split_settings, with_lifted_settings,
)
from .example_catalog import read_examples
from .project_file import ProjectFromNewerVersion, parse_project_json
from .project_names import PROJECT_JSON_FILE_NAME, ProjectError, check_not_a_windows_device_name, validate_project_name
from .project_removal import ProjectRemovalRefused, check_project_folder_can_be_removed, discard_folder, move_to_recycle_bin
from ..check_files import run_geometry_files
from ..check_settings import CHECK_METRICS
from .studies import (
    DEFAULT_VIEW_METRIC, NOT_SENT, append_study, change_study, checked_metric, default_study_name, feature_names_of,
    default_study_settings, default_view_settings, find_study, find_study_with_surfaces, joined_study_surfaces_path,
    painted_features, study_folder, study_from_criterion,
)

CONFIG_FILE_NAME = "config.yaml"
INPUT_ROLE_FOLDERS = ("inputs/max_volume", "inputs/test_surfaces", "inputs/context", "inputs/terrain", "inputs/joined")
RUN_FOLDER = "run"
REQUIRED_MESH_ROLES = ("max_volume",)       # the test surfaces are required per criterion (see missing_inputs)
OPTIONAL_MESH_ROLES = ("context", "terrain")   # existing surroundings and terrain: a run without them is a run as before
MESH_ROLES = (*REQUIRED_MESH_ROLES, test_surfaces.ROLE, *OPTIONAL_MESH_ROLES)
WEATHER_ROLE = "weather"
MESH_EXTENSIONS = (".ply", ".obj", ".stl", ".glb", ".dxf")
WEATHER_EXTENSION = ".epw"
NEW_PROJECT_MODULE_M = 10.0
WEATHER_FILE_NAME = "weather.epw"
INPUTS_FOLDER = "inputs"
# Where a removed input's stored file goes, one folder per role (inputs/removed/<role>/): removing a file takes it out of the
# project and its calculations but keeps it, so an accidental removal is undone by adding it again (decided 2026-11-09).
REMOVED_INPUTS_FOLDER = "removed"
# Beside a removed surface set's file, its name and picks (SurfaceSetJson), so that an undo brings the set back as it was.
SET_RECORD_SUFFIX = ".set.json"
JOINED_FOLDER = "inputs/joined"
# Settings the service decides, whatever the browser sends: every file location (the service takes no path from the browser;
# simulated_weights_path is set for an energy-weighted criterion, see criteria.engine_settings), the compute device, and a Views
# criterion's view_regions, written from the view features it picks (view_features.py), its view_targets (surface files), and the
# project's sky_obstacles, written from the features that block sun and sky.
SERVICE_OWNED_SETTINGS = ("max_volume_path", "test_surface_path", "context_path", "terrain_path", "epw_path", "out_dir", "device",
                          "simulated_weights_path", "kept_volume_path", "development_sites", "view_regions", "view_targets",
                          "sky_obstacles")
# Settings the browser does not set, left to the engine's own value: the sample spacing on the test surfaces (half the voxel
# size). One stored by an earlier version, or sent by an older page, is left out when the settings are read and written.
SETTINGS_LEFT_TO_THE_ENGINE = ("grid_step",)
# A key the browser sends with the shared settings that is not an engine setting: where the typed time zone came from (typed,
# estimated from the longitude, or copied from the weather file). A shared-settings save keeps it in project.json
# (ProjectJson.time_zone_origin); no save passes it to the engine.
TIME_ZONE_ORIGIN = "time_zone_origin"
# The key a page opened before time_zone_origin sends in its place, until it is reloaded: true is "estimated", false says nothing
OLDER_TIME_ZONE_MARK = "time_zone_estimated"
TIME_ZONE_MARKS = (TIME_ZONE_ORIGIN, OLDER_TIME_ZONE_MARK)
# SERVICE_PATHS and OPTIONAL_SERVICE_PATHS (the shared paths of config.yaml) are in criteria.py; each criterion's test_surface_path is
# the joined file of its own test surfaces.
UNWANTED_FILE_NAME_CHARACTERS = re.compile(r"[^A-Za-z0-9_.-]")
FILE_NAME_SEPARATORS = re.compile(r"[\\/]")



COPY_SUFFIX = re.compile(r" copy(?: (\d+))?$")


def copy_name(name: str, taken: list[str]) -> str:
    """The name of a copy of *name*: "<name> copy", then "<name> copy 2" and so on while the name is taken. A copy of a copy counts
    from the same name ("Roofs copy" gives "Roofs copy 2", not "Roofs copy copy")."""
    base = COPY_SUFFIX.sub("", name) or name
    candidate, number = f"{base} copy", 1
    while candidate in taken:
        number += 1
        candidate = f"{base} copy {number}"
    return candidate

class GridOverBudget(ConfigError):
    """The voxel grid of the max volume and voxel size has more voxels than preprocessing can score.

    ``grid_plan`` is the rejected plan, so the app can name the smallest voxel size that fits.
    """

    def __init__(self, message: str, errors, grid_plan: GridPlanReply):
        super().__init__(message, errors)
        self.grid_plan = grid_plan


class CriterionConfigError(ConfigError):
    """A ConfigError that comes from the settings of one criterion; ``criterion`` is its id, so the app can show it on that criterion."""

    def __init__(self, error: ConfigError, criterion: str):
        super().__init__(str(error), error.errors)
        self.criterion = criterion


@contextlib.contextmanager
def naming_criterion(criterion_id: str):
    """Makes a ConfigError raised in the block a CriterionConfigError naming *criterion_id* (one that names a criterion already stays)."""
    try:
        yield
    except CriterionConfigError:
        raise
    except ConfigError as error:
        raise CriterionConfigError(error, criterion_id) from error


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


def _validated_field(key: str, value):
    """*value* checked as the engine's config field *key* takes it; ConfigError naming the field when it does not."""
    from pydantic import TypeAdapter
    try:
        field = UserConfig.model_fields[key]
        annotation = Annotated[(field.annotation, *field.metadata)] if field.metadata else field.annotation     # with its bounds
        return TypeAdapter(annotation).validate_python(value)
    except ValidationError as error:
        message = config_field_errors(error)[0].message
        raise ConfigError(f"{key}: {message}", [ConfigFieldError(key, message)]) from error


def sanitize_file_name(name: str) -> str:
    """The last part of an uploaded file name with only letters, digits, '-', '_' and '.' kept.

    Raises ProjectError(422) when nothing usable is left, the name would be hidden (starts with '.') or it is a
    Windows device name (CON, NUL, COM1, ...), also with an extension.
    """
    last_part = FILE_NAME_SEPARATORS.split(name)[-1]
    clean_name = UNWANTED_FILE_NAME_CHARACTERS.sub("", last_part)
    if not clean_name or clean_name.startswith("."):
        raise ProjectError(f"'{name}' has no usable file name: use letters, digits, '-', '_' and '.'.", status_code=422)
    check_not_a_windows_device_name(clean_name)
    return clean_name


# GLB is the exception to Z up: glTF is Y-up, every GLB is turned from Y-up (io.GLTF_TO_USC), and exporters write Y-up by default.
_EXPORT_A_MESH = ("export it as OBJ, PLY, STL or DXF, in metres, with Z up, or as GLB, in metres, with the exporter's default axes "
                  "(glTF is Y-up).")
_MODEL_FORMAT = "{file} is {kind} file, which USC cannot read. E" + _EXPORT_A_MESH[1:]
_NURBS = ("{file} is a NURBS (STEP or IGES) file, which USC cannot read. Mesh it in your modelling program first, then "
          + _EXPORT_A_MESH)
_GIS = ("{file} is GIS data, which USC cannot read. Build a mesh from it in projected metres (not degrees) in a GIS or "
        "modelling program, then " + _EXPORT_A_MESH)
# Formats people often have at hand that USC does not read, and what to export instead ({file} is the uploaded name).
UNREADABLE_FORMATS: dict[str, str] = {
    ".3dm": _MODEL_FORMAT.replace("{kind}", "a Rhino"),
    ".skp": _MODEL_FORMAT.replace("{kind}", "a SketchUp"),
    ".ifc": _MODEL_FORMAT.replace("{kind}", "an IFC"),
    ".fbx": _MODEL_FORMAT.replace("{kind}", "an FBX"),
    ".dae": _MODEL_FORMAT.replace("{kind}", "a COLLADA"),
    ".3ds": _MODEL_FORMAT.replace("{kind}", "a 3ds Max"),
    ".max": _MODEL_FORMAT.replace("{kind}", "a 3ds Max"),
    ".blend": _MODEL_FORMAT.replace("{kind}", "a Blender"),
    ".dwg": "{file} is a DWG drawing, which USC cannot read. Save it as DXF, which USC reads with its units.",
    ".step": _NURBS, ".stp": _NURBS, ".iges": _NURBS, ".igs": _NURBS,
    ".gltf": "{file} is a glTF file in its text form, which USC cannot read. Export the single-file GLB instead.",
    ".shp": _GIS, ".geojson": _GIS, ".kml": _GIS, ".kmz": _GIS, ".gml": _GIS,
}


def mesh_extension_refusal(file_name: str) -> str | None:
    """Why an upload named *file_name* is refused as a mesh, or None when its extension is one USC reads.

    A format in UNREADABLE_FORMATS is named, with what to export instead; any other gets the list of mesh formats."""
    extension = Path(file_name).suffix.lower()
    if extension in MESH_EXTENSIONS:
        return None
    if extension in UNREADABLE_FORMATS:
        return UNREADABLE_FORMATS[extension].replace("{file}", file_name)
    return f"A mesh file must be one of {', '.join(MESH_EXTENSIONS)}."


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


def _name_list(names: list[str]) -> str:
    """'A', 'A and B', 'A, B and C'."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def picture_files(project_folder: Path) -> list[Path]:
    """The project's picture (project_pictures.py), oldest first: one, or two for the moment one replaces another."""
    return sorted(project_folder.glob("picture-*.jpg"), key=lambda path: path.stat().st_mtime)


def _picture_fingerprint(project_folder: Path) -> str | None:
    pictures = picture_files(project_folder)
    return pictures[-1].stem.removeprefix("picture-") if pictures else None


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

    def _project_folder(self, name: str) -> Path:
        """The folder of a project with a valid name, guaranteed to lie directly in the projects folder."""
        project_folder = (self._projects_folder / validate_project_name(name)).resolve()
        if project_folder.parent != self._projects_folder.resolve():
            raise ProjectError("The project name does not name a folder of the projects folder.", status_code=422)
        return project_folder

    def create(self, name: str, mode: str, example: str | None = None, mode_to_choose: bool = False, settings: dict | None = None) -> Path:
        """Make the project folder with its layout, project.json (recording the *example* it comes from) and the first config.yaml of the mode.

        The project starts with one criterion, "1", in that mode (see write_config_from_values), with *settings* on top of the
        mode's starting values when given (an example's own, such as its angle).

        Raises ConfigError, and leaves no folder behind, when the mode is not one the engine knows.
        """
        project_name = validate_project_name(name)
        project_folder = self._project_folder(project_name)
        try:
            project_folder.mkdir(parents=True)
        except FileExistsError:
            raise ProjectError(f"A project named '{project_name}' already exists.", status_code=409) from None
        for sub_folder in (*INPUT_ROLE_FOLDERS, RUN_FOLDER):
            (project_folder / sub_folder).mkdir(parents=True)
        created = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.write_project_json(project_name, ProjectJson(name=project_name, created=created, example=example, mode_to_choose=mode_to_choose,
                                                          heights=HeightsJson.model_validate(NEW_PROJECT_HEIGHTS)))
        try:
            # A 10 m module: floor modules of 8 to 12 m read as rooms and flats;
            # the engine's default for the CLI and Python stays 3 m.
            self.write_config_from_values(project_name, {"mode": mode, "min_plate_dimension": NEW_PROJECT_MODULE_M, **(settings or {})})
        except BaseException:
            shutil.rmtree(project_folder, ignore_errors=True)   # the folder was made by this call, so no earlier project is lost
            raise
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
        project_folder = self._project_folder(name)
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

    def create_example_project(self, name: str, example: ExampleProject, example_files: list[tuple[str, str, bytes]]) -> Path:
        """Make the project *name* with the criteria and the input files (role, file name, content) of *example*, and record the example.

        The first criterion has the example's mode, settings and test surfaces; each of ``more_criteria`` follows with its own. A
        test surface file that several criteria name is stored once. ``max_height_m`` and ``base_height_m`` become the heights of all
        sites, and the maximum volume is made from ``drawn_sites`` when there are any. Each of ``drawn_test_surfaces`` becomes a set
        drawn on the ground, and each of ``picked_test_surfaces`` a picked set, used by the criteria it names. Each of ``distant_features`` is stored and picked by the Views criteria it
        names. Each of ``studies`` is a study like one of the criteria. The project is complete before another request can reach it. A
        folder made by this call is removed again when it fails.
        """
        with self.project_lock(name):
            project_folder = self.create(name, example.mode, example.name, settings=example.settings)
            try:
                first_id = self.criteria(name)[0].id
                if example.criterion_name is not None:
                    self.update_criterion(name, first_id, name=example.criterion_name)
                surfaces_of_criterion = [(first_id, example.test_surfaces)]
                for criterion in example.more_criteria:
                    entry = self.add_criterion(name, criterion.mode)
                    self.update_criterion(name, entry.id, name=criterion.name, values=criterion.settings or None,
                                          bypassed=criterion.bypassed)
                    surfaces_of_criterion.append((entry.id, criterion.test_surfaces))
                surface_files = {}
                for role, file_name, data in example_files:
                    if role == test_surfaces.ROLE:
                        surface_files[file_name] = data
                    else:
                        self.add_input(name, role, file_name, data)
                stored: set[str] = set()
                for criterion_id, file_names in surfaces_of_criterion:
                    for file_name in file_names:
                        if file_name in stored:
                            self.use_test_surface(name, criterion_id, file_name)
                        else:
                            self.add_criterion_test_surface(name, criterion_id, file_name, surface_files[file_name])
                            stored.add(file_name)
                heights = self.read_project_json(name).heights
                wanted = {"max": example.max_height_m, "base": example.base_height_m}
                site_input.set_heights(self, name, heights.model_copy(update={
                    which: getattr(heights, which).model_copy(update={"value": value}) for which, value in wanted.items() if value is not None}))
                if example.drawn_sites:
                    height = self.read_project_json(name).heights.max.value
                    site_input.save_sites(self, name, [SiteJson(name=site.name, points=[[x, y, site.elevation_m] for x, y in site.points], height=height)
                                                       for site in example.drawn_sites])
                    site_input.set_max_volume_source(self, name, "sites")
                for drawn in example.drawn_test_surfaces:
                    outline = GroundOutline(points=[[x, y, drawn.elevation_m] for x, y in drawn.points])
                    drawn_file = self.draw_surface_set(name, outline, drawn.name, None).name
                    for position in drawn.criteria:
                        self.use_test_surface(name, surfaces_of_criterion[position - 1][0], drawn_file)
                for picked_set in example.picked_test_surfaces:         # after the sites, whose walls they may be
                    picked_file = self.pick_surface_set(name, picked_set.picks, picked_set.name, None).name
                    for position in picked_set.criteria:
                        self.use_test_surface(name, surfaces_of_criterion[position - 1][0], picked_file)
                if example.distant_features:
                    features = [ViewFeatureJson(
                        id=number, name=feature.name, colour=feature.colour,
                        squares=[(column, row) for band in [feature, *feature.more_bands]
                                 for column in range(band.bearing_deg[0] // view_features.SQUARE_DEG, band.bearing_deg[1] // view_features.SQUARE_DEG)
                                 for row in range((band.altitude_deg[0] - view_features.BOTTOM_DEG) // view_features.SQUARE_DEG,
                                                  (band.altitude_deg[1] - view_features.BOTTOM_DEG) // view_features.SQUARE_DEG)])
                        for number, feature in enumerate(example.distant_features, start=1)]
                    view_features.save_view_features(self, name, ViewFeaturesBody(features=features))
                    for position, (criterion_id, _) in enumerate(surfaces_of_criterion, start=1):
                        picked = [number for number, feature in enumerate(example.distant_features, start=1) if position in feature.criteria]
                        if picked:
                            view_features.pick_view_features(self, name, criterion_id, picked)
                for study in example.studies:       # after the test surfaces: a study copies those of its criterion
                    entry = (self.add_study(name, metric=study.metric) if study.criterion is None
                             else self.add_study(name, from_criterion=surfaces_of_criterion[study.criterion - 1][0]))
                    if study.settings or study.name:
                        self.update_study(name, entry.id, name=study.name, values={**entry.settings, **study.settings})
                    if study.test_surfaces is not None:
                        for file_name in study.test_surfaces:
                            self.use_study_test_surface(name, entry.id, file_name)
                        for file_name in set(entry.test_surface_files) - set(study.test_surfaces):
                            self.remove_study_test_surface(name, entry.id, file_name)
                if example.report_view is not None:
                    project_json = self.read_project_json(name)
                    project_json.report_view = example.report_view
                    self.write_project_json(name, project_json)
            except BaseException:
                shutil.rmtree(project_folder, ignore_errors=True)   # the folder was made by this call, so no earlier project is lost
                raise
            return project_folder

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
            new_folder = self._project_folder(new_name)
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

    def reset_project_to_example(self, name: str, example: ExampleProject, example_files: list[tuple[str, str, bytes]]) -> None:
        """Replace a project made from *example* by a fresh copy of it under the same name; the old folder goes to the recycle bin.

        ProjectError 422 when the project is not from *example* or the guardrails refuse (see delete_project); nothing changes then.
        When the move succeeds but the new project cannot be made, the error (500) says the old content is in the recycle bin.
        """
        with self.project_lock(name):
            project_json = self.read_project_json(name)
            project_name = project_json.name
            if project_name.lower() != validate_project_name(name).lower():
                # a hand-edited project.json: removing and making "project_name" would take the lock of a second project
                raise ProjectRemovalRefused(f"{PROJECT_JSON_FILE_NAME} in the folder '{name}' names the project '{project_name}', so it is left as it is.")
            if not is_from_example(project_json, example.name, example.title):
                raise ProjectError(f"'{project_name}' was not made from the example '{example.title}', so it cannot be reset to it.", status_code=422)
            self.delete_project(project_name)
            try:
                self.create_example_project(project_name, example, example_files)
            except Exception as error:
                raise ProjectError(f"'{project_name}' could not be made again from the example ({error}). Its old content is in the recycle bin.",
                                   status_code=500) from error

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

        A project made on the branch of the Views mode, whose Views criteria store typed view_regions, has them turned into view
        features here (view_features.features_from_typed_regions), and project.json and config.yaml are written then, still under
        the lock: every reader sees the project only as it is after that, and the next read finds nothing to turn.
        """
        with self.project_lock(name):
            project_json_path = self.open(name) / PROJECT_JSON_FILE_NAME
            try:
                project_json = parse_project_json(project_json_path.read_text(encoding="utf-8"), name)
            except (ValidationError, OSError, UnicodeDecodeError) as error:
                raise ProjectError(f"{PROJECT_JSON_FILE_NAME} of '{name}' cannot be read: {error}", status_code=422) from error
            if view_features.features_from_typed_regions(project_json):
                self.write_project_json(name, project_json)
                self._update_optional_paths(project_json_path.parent, name)
            return project_json

    def write_project_json(self, name: str, data: ProjectJson) -> None:
        """Write project.json, in the format of this version, through a temporary file in the same folder, so a reader never sees
        a partial file."""
        data.format_version = PROJECT_FORMAT
        project_folder = self._project_folder(name)
        descriptor, temporary_path = tempfile.mkstemp(dir=project_folder, prefix=PROJECT_JSON_FILE_NAME, suffix=".tmp")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as temporary_file:
                temporary_file.write(data.model_dump_json(indent=1))
            os.replace(temporary_path, project_folder / PROJECT_JSON_FILE_NAME)
        except BaseException:
            Path(temporary_path).unlink(missing_ok=True)
            raise

    def write_config_from_values(self, name: str, values: dict, criterion_id: str | None = None) -> ConfigReply:
        """Validate settings from the browser on top of the starting values of their mode and store them: the shared settings at the
        top of config.yaml, the criterion settings in project.json (and config.yaml, which is generated from it).

        The criterion settings go to the criterion *criterion_id*, or to the only criterion when there is one, or to a first
        criterion that a project without any gets. With several criteria and no *criterion_id* the settings belong to none:
        ProjectError(422); an unknown *criterion_id* is a 404.

        The paths and the device are the service's: any the browser sends are dropped and the
        project's own are put in. When the joined max volume exists, the voxel grid it and the
        voxel size give is planned, and a grid over the engine's budget raises GridOverBudget.
        Nothing is stored unless the settings are valid, and the chain they make with the other criteria is. ConfigError propagates.
        """
        with self.project_lock(name):
            project_folder = self.open(name)
            project_json = self.read_project_json(name)
            entry = self._criterion_for_settings(project_json, criterion_id)
            target_id = entry.id if entry is not None else str(project_json.next_criterion_id)
            config, service_paths = self._config_from_browser_values(
                project_folder, self._with_sites_plot_area(project_json, values), target_id,
                picked_view_settings(entry, project_json, values.get("mode")))
            grid_plan = self._plan_and_check_grid(name, config)
            # Only the settings that were given: the engine warns when a config file sets a setting the mode does not
            # use, and loading it back sets exactly the stored ones, so a full dump would warn at every load.
            stored_config = {**config.model_dump(mode="json", exclude_unset=True), **service_paths}
            shared, criterion_settings = split_settings(self._without_service_owned(stored_config))
            if entry is None:
                entry = append_criterion(project_json, criterion_settings)
            else:
                set_criterion_settings(entry, criterion_settings)
            self._write_chain(name, project_folder, project_json, shared)
            return ConfigReply(settings={**shared, **entry.settings}, grid_plan=grid_plan)

    def write_shared_settings(self, name: str, values: dict) -> ConfigReply:
        """Store settings that the whole chain shares (voxel size, north, ...), without touching any criterion's own.

        *values* are merged into the shared settings stored now. The paths, the device and the settings left to the engine in
        *values* are dropped, as write_config_from_values drops them; a key that is a criterion's setting (CRITERION_KEYS, the mode
        among them) is refused with a ConfigError naming each. Every criterion that is on (all of them when none is) is built with
        the new shared settings (a criterion that refuses them raises a CriterionConfigError naming it), and the chain they make
        must load; the grid of the joined max volume is planned and a grid over the
        engine's budget raises GridOverBudget. Nothing is stored then. The reply holds the shared settings as stored.

        The site's location: latitude, longitude and time_zone given as None are removed, so the location comes from the weather
        file again (the engine refuses some of the three without the others). TIME_ZONE_ORIGIN, when given, is kept in
        project.json (a ConfigError when it is not one of TimeZoneOrigin), and goes back to "typed" when no location is typed
        after the save. OLDER_TIME_ZONE_MARK, sent by a page opened before it, is read as TIME_ZONE_ORIGIN "estimated" when true.
        """
        time_zone_origin = values.get(TIME_ZONE_ORIGIN)
        if time_zone_origin is None and values.get(OLDER_TIME_ZONE_MARK) is True:
            time_zone_origin = "estimated"
        if time_zone_origin is not None and time_zone_origin not in get_args(TimeZoneOrigin):
            message = f"time_zone_origin is one of {', '.join(get_args(TimeZoneOrigin))}, not {time_zone_origin!r}."
            raise ConfigError(message, [ConfigFieldError("time_zone", message)])
        with self.project_lock(name):
            project_folder = self.open(name)
            project_json = self.read_project_json(name)
            browser_values = {key: value for key, value in values.items()
                              if key not in SERVICE_OWNED_SETTINGS and key not in SETTINGS_LEFT_TO_THE_ENGINE and key not in TIME_ZONE_MARKS}
            criterion_keys = sorted(key for key in browser_values if key in CRITERION_KEYS)
            if criterion_keys:
                raise ConfigError(
                    f"{', '.join(criterion_keys)}: a setting of one criterion, not shared by the criteria; save it with the criterion.",
                    [ConfigFieldError(key, "A setting of one criterion, not shared by the criteria.") for key in criterion_keys])
            merged = self._without_location_set_to_none({**self._stored_shared_settings(project_folder, name), **browser_values})
            shared = self._with_sites_plot_area(project_json, merged)
            checked = active_criteria(project_json.criteria) or project_json.criteria
            if not checked:
                raise ProjectError("Add a criterion first.", status_code=422)
            configs = []
            for criterion in checked:
                with naming_criterion(criterion.id):          # the app says which criterion the shared value does not suit
                    configs.append(self._config_from_browser_values(project_folder, {**shared, **criterion.settings}, criterion.id,
                                                                    picked_view_settings(criterion, project_json))[0])
            grid_plan = self._plan_and_check_grid(name, configs[0])
            # Stored as the engine's config reads them ("2" is 2.0, "yes" is True), as write_config_from_values stores them.
            shared_values = shared
            shared = split_settings(self._without_service_owned(configs[0].model_dump(mode="json", exclude_unset=True)))[0]
            # A shared mode setting is kept as a criterion that reads it validated it, or checked alone when none of them reads it
            for key in LIFTED_TO_SHARED:
                readers = [config for config in configs if key in config.model_fields_set]
                if readers:
                    shared[key] = getattr(readers[0], key)
                elif key in shared_values:
                    shared[key] = _validated_field(key, shared_values[key])
            if time_zone_origin is not None:
                project_json.time_zone_origin = time_zone_origin
            if not has_typed_location(shared):
                project_json.time_zone_origin = "typed"
            self._write_chain(name, project_folder, project_json, shared)
            return ConfigReply(settings=shared, grid_plan=grid_plan)

    def criteria(self, name: str) -> list[CriterionEntry]:
        """The criteria of a project in carving order, bypassed ones included."""
        return self.read_project_json(name).criteria

    def add_criterion(self, name: str, mode: str, criterion_name: str | None = None) -> CriterionEntry:
        """Add a criterion of *mode* at the end of the chain: the mode's starting values, no test surfaces.

        It is named after its mode unless *criterion_name* is given (see default_criterion_name), and gets a palette colour no
        other criterion has (free_colour). ConfigError, and nothing changes, when the mode is not one the engine knows or the chain becomes invalid.
        """
        with self.project_lock(name):
            project_folder = self.open(name)
            project_json = self.read_project_json(name)
            settings = self._validated_criterion_settings(project_folder, name, {"mode": mode}, str(project_json.next_criterion_id))
            entry = append_criterion(project_json, settings, criterion_name)
            self._rewrite_chain(name, project_folder, project_json)
            return entry

    def update_criterion(self, project: str, criterion_id: str, /, *, name: str | None = None, colour: str | None = None,
                         bypassed: bool | None = None, values: dict | None = None, energy_weighted: bool | None = None) -> CriterionEntry:
        """Change a criterion of the project *project*; what is not given stays.

        *name* names it (it then keeps the name when its mode changes), *colour* is "#RRGGBB", *bypassed* leaves it out of the
        chain, *energy_weighted* makes a Solar heating criterion count its hours by the typical building (criteria.engine_settings;
        other modes keep the flag and ignore it), *values* are its settings from the browser, validated as write_config_from_values
        does: they replace its settings, on top of the starting values of their mode (the current mode when they name none). Shared settings in
        *values* are ignored. A criterion that is not named by the user is named after its new mode when the mode changes.
        ProjectError 404 for an unknown criterion and 422 for a bad name or colour; CriterionConfigError (a ConfigError that names
        the criterion) for settings that do not validate, or that make a chain that does not load. Nothing changes then.
        """
        with self.project_lock(project):
            project_folder = self.open(project)
            project_json = self.read_project_json(project)
            entry = find_criterion(project_json, criterion_id)
            if name is not None:
                entry.name, entry.named_by_user = checked_criterion_name(name), True
            if colour is not None:
                entry.colour = checked_colour(colour)
            if bypassed is not None:
                entry.bypassed = bypassed
            if energy_weighted is not None:
                entry.energy_weighted = energy_weighted
            with naming_criterion(entry.id):
                if values is not None:
                    values = {"mode": entry.settings.get("mode"), **values}
                    settings = self._validated_criterion_settings(
                        project_folder, project, values, entry.id, picked_view_settings(entry, project_json, values.get("mode")))
                    set_criterion_settings(entry, settings)
                self._rewrite_chain(project, project_folder, project_json)
            return entry

    def delete_criterion(self, name: str, criterion_id: str) -> None:
        """Remove a criterion, its run folder (run/criteria/<id>/) and its joined test surface file; 404 for an unknown one, and
        ProjectError(422) for the only one (a project holds at least one criterion). Nothing changes then.

        Its test surface files stay in the project as surface sets, used or not. Its id is not
        used again.
        The criteria left keep their switches: one left that is bypassed stays so (a run then refuses to start until it is on).
        """
        with self.project_lock(name):
            project_folder = self.open(name)
            project_json = self.read_project_json(name)
            removed = find_criterion(project_json, criterion_id)
            if len(project_json.criteria) == 1:
                raise ProjectError("A project needs at least one criterion.", status_code=422)
            removed_run_folder = criterion_run_folder(project_folder / RUN_FOLDER, removed.id).resolve()
            if removed_run_folder.parent != (project_folder / RUN_FOLDER / CRITERIA_FOLDER).resolve():     # an id that is a path
                raise ProjectError(f"The results folder of the criterion '{removed.name}' is not in {RUN_FOLDER}/{CRITERIA_FOLDER}, so "
                                   "nothing was removed.", status_code=422)
            project_json.criteria = [criterion for criterion in project_json.criteria if criterion.id != removed.id]
            project_json.criterion_records.pop(removed.id, None)
            self._rewrite_chain(name, project_folder, project_json)
            shutil.rmtree(removed_run_folder, ignore_errors=True)
            (project_folder / joined_test_surfaces_path(removed.id)).unlink(missing_ok=True)

    def duplicate_criterion(self, name: str, criterion_id: str) -> CriterionEntry:
        """Add a copy of a criterion at the end of the chain: its settings, test surfaces, view feature and target picks and what it looks
        at, named by copy_name."""
        with self.project_lock(name):
            project_folder = self.open(name)
            project_json = self.read_project_json(name)
            source = find_criterion(project_json, criterion_id)
            copied = append_criterion(project_json, copy.deepcopy(source.settings), copy_name(source.name, [criterion.name for criterion in project_json.criteria]))
            copied.test_surface_files = list(source.test_surface_files)
            copied.energy_weighted = source.energy_weighted
            copied.view_feature_ids = list(source.view_feature_ids)
            copied.view_look_at = source.view_look_at
            copied.view_target_files = list(source.view_target_files)
            self._rewrite_chain(name, project_folder, project_json)
            source_joined_path = project_folder / joined_test_surfaces_path(source.id)
            if source_joined_path.is_file():
                shutil.copyfile(source_joined_path, project_folder / joined_test_surfaces_path(copied.id))
            return copied

    def reorder_criteria(self, name: str, ids: list[str]) -> None:
        """Put the criteria in the order of *ids*, which names each criterion once; ProjectError 422 otherwise."""
        with self.project_lock(name):
            project_folder = self.open(name)
            project_json = self.read_project_json(name)
            by_id = {criterion.id: criterion for criterion in project_json.criteria}
            if len(ids) != len(by_id) or set(ids) != set(by_id):
                raise ProjectError("The new order must list every criterion once.", status_code=422)
            project_json.criteria = [by_id[criterion_id] for criterion_id in ids]
            self._rewrite_chain(name, project_folder, project_json)

    def studies(self, name: str) -> list[StudyEntry]:
        """The studies of a project in the order shown. A study the user did not name is given its default name as the metric's
        label reads now, so a renamed metric ("Useful solar energy" became "Useful solar gains") renames it too."""
        project_json = self.read_project_json(name)
        feature_names = feature_names_of(project_json)
        for study in project_json.studies:
            if not study.named_by_user and study.metric in CHECK_METRICS:
                study.name = default_study_name(study.metric, study.settings, study.view_from, feature_names)
        return project_json.studies

    def add_study(self, name: str, *, metric: str | None = None, from_criterion: str | None = None,
                  view_from: str | None = None) -> StudyEntry:
        """Add a study at the end of the list: of *metric* with its default period and settings and no test surface files, or like
        the criterion *from_criterion* (study_from_criterion; no link to it is kept), or a view study of the kind *view_from*
        (default_view_settings).

        Named by its metric and period, and given a palette colour no other study has. A study with test surface files gets its joined file
        (inputs/joined/study_surfaces_<id>.ply). Otherwise only project.json changes: not the criteria, config.yaml, inputs_revision
        or a stage record. ProjectError: 422 for an unknown metric or unless exactly one argument is given, 404 for an unknown criterion.
        """
        if [metric, from_criterion, view_from].count(None) != 2:
            raise ProjectError("Give one of a metric, a criterion to copy and a kind of view study.", status_code=422)
        with self.project_lock(name):
            project_folder = self.open(name)
            project_json = self.read_project_json(name)
            if metric is not None:
                study_metric, settings, files = checked_metric(metric), default_study_settings(metric), []
            elif view_from is not None:
                envelope_built = bool(run_geometry_files(project_folder / RUN_FOLDER, only="envelope"))
                study_metric, settings, files = DEFAULT_VIEW_METRIC, default_view_settings(view_from, envelope_built), []
            else:
                study_metric, settings, files, view_from = study_from_criterion(find_criterion(project_json, from_criterion))
            entry = append_study(project_json, study_metric, settings, files, view_from)
            if entry.test_surface_files:
                self._join_test_surfaces(project_folder, {test_surfaces.study_key(entry.id): sorted(entry.test_surface_files)})
            self.write_project_json(name, project_json)
            return entry

    def update_study(self, project: str, study_id: str, /, *, name: str | None = None, metric: str | None = None,
                     values: dict | None = None, target: object = NOT_SENT, target_max: object = NOT_SENT) -> StudyEntry:
        """Change a study of the project *project*; what is not given stays (change_study says how). ProjectError 404 for an
        unknown study, 422 for a name that is empty, an unknown metric, or settings that are not valid for the metric; nothing
        changes then."""
        with self.project_lock(project):
            project_json = self.read_project_json(project)
            entry = find_study(project_json, study_id)
            change_study(entry, name=name, metric=metric, values=values, target=target, target_max=target_max,
                         painted=painted_features(project_json), feature_names=feature_names_of(project_json))
            self.write_project_json(project, project_json)
            return entry

    def delete_study(self, name: str, study_id: str) -> None:
        """Remove a study, its joined test surface file and its results folder (simulate/<id>, to the recycle bin); 404 for an unknown
        one. Its id is not used again. Its test surface files stay in the project: a study owns none (decided 2026-11-07). A folder that
        cannot be moved (a program has it open) stays, and the study is gone from the list all the same."""
        with self.project_lock(name):
            project_folder = self.open(name)
            project_json = self.read_project_json(name)
            removed = find_study(project_json, study_id)
            project_json.studies = [study for study in project_json.studies if study.id != removed.id]
            self.write_project_json(name, project_json)
            (project_folder / joined_study_surfaces_path(removed.id)).unlink(missing_ok=True)
            with contextlib.suppress(OSError):
                discard_folder(study_folder(project_folder, removed.id))

    def duplicate_study(self, name: str, study_id: str) -> StudyEntry:
        """Add a copy of a study at the end of the list: its metric, settings, test surface files and target, named by copy_name
        (a name of the user's, so it stays when the copy's settings change), with the next number and a free colour; not its results."""
        with self.project_lock(name):
            project_folder = self.open(name)
            project_json = self.read_project_json(name)
            source = find_study(project_json, study_id)
            copied = append_study(project_json, source.metric, copy.deepcopy(source.settings), list(source.test_surface_files),
                                  source.view_from)
            copied.name, copied.named_by_user = copy_name(source.name, [study.name for study in project_json.studies]), True
            copied.target, copied.target_max = source.target, source.target_max
            source_joined_path = project_folder / joined_study_surfaces_path(source.id)
            if source_joined_path.is_file():
                shutil.copyfile(source_joined_path, project_folder / joined_study_surfaces_path(copied.id))
            self.write_project_json(name, project_json)
            return copied

    def reorder_studies(self, name: str, ids: list[str]) -> None:
        """Put the studies in the order of *ids*, which names each study once; ProjectError 422 otherwise."""
        with self.project_lock(name):
            project_json = self.read_project_json(name)
            by_id = {study.id: study for study in project_json.studies}
            if len(ids) != len(by_id) or set(ids) != set(by_id):
                raise ProjectError("The new order must list every study once.", status_code=422)
            project_json.studies = [by_id[study_id] for study_id in ids]
            self.write_project_json(name, project_json)

    def use_study_test_surface(self, name: str, study_id: str, file_name: str) -> StudyEntry:
        """Add a stored test surface file to the study *study_id* and build its joined file again.

        ProjectError 404 for an unknown study or a file that is not stored. A file the study has already changes nothing. Only the
        study changes: not inputs_revision and not the joined file of a criterion.
        """
        with self.project_lock(name):
            project_folder = self.open(name)
            project_json = self.read_project_json(name)
            entry = find_study_with_surfaces(project_json, study_id)
            if file_name not in project_json.input_files.get(test_surfaces.ROLE, {}):
                raise ProjectError(f"There is no {test_surfaces.ROLE} file named '{file_name}'.", status_code=404)
            if file_name in entry.test_surface_files:
                return entry
            self._join_test_surfaces(project_folder, {test_surfaces.study_key(entry.id): sorted({*entry.test_surface_files, file_name})})
            entry.test_surface_files.append(file_name)
            self.write_project_json(name, project_json)
            return entry

    def remove_study_test_surface(self, name: str, study_id: str, file_name: str) -> StudyEntry:
        """Take a test surface file out of the study *study_id* and build its joined file again (none when no file is left).

        The stored file stays in the project even when no criterion or other study lists it: a study picks among the project's test
        surface files and owns none (decided 2026-11-07). ProjectError 404 for an unknown study or a file the study does not list.
        Nothing is removed unless the joined file could be built.
        """
        with self.project_lock(name):
            project_folder = self.open(name)
            project_json = self.read_project_json(name)
            entry = find_study(project_json, study_id)
            if file_name not in entry.test_surface_files:
                raise ProjectError(f"There is no {test_surfaces.ROLE} file named '{file_name}' in the study '{entry.name}'.", status_code=404)
            remaining_names = [other for other in entry.test_surface_files if other != file_name]
            self._join_test_surfaces(project_folder, {test_surfaces.study_key(entry.id): sorted(remaining_names)})
            entry.test_surface_files = remaining_names
            self.write_project_json(name, project_json)
            return entry

    @staticmethod
    def _join_test_surfaces(project_folder: Path, file_names_by_key: dict[str, list[str]]) -> None:
        """Build the joined files of the criteria and studies in *file_names_by_key* (test_surfaces.build_joined_files says how it is
        keyed) and move them into place; none changes unless every one could be built."""
        joined_files = test_surfaces.build_joined_files(project_folder, file_names_by_key)
        try:
            test_surfaces.install_joined_files(project_folder, joined_files)
        finally:
            test_surfaces.remove_temporary_files(joined_files)

    def add_criterion_test_surface(self, name: str, criterion_id: str, file_name: str, data: bytes) -> CriterionEntry:
        """Add an uploaded test surface file to the criterion *criterion_id* (test_surfaces.accept_upload says which stored file it is).

        A file with the content of a stored one is that one; a file with the name of a stored one and other content replaces
        it in every criterion and study that uses it. The joined file of each criterion that gets another file, and of each study
        that lists a replaced file, is built again. A criterion
        the user did not name takes its default name from its first file. inputs_revision does not change: what goes out of date
        is told by the fingerprint of each joined file. ProjectError: 404 for an unknown criterion, 422 for a file that is not a
        readable mesh. Nothing on disk or in project.json changes unless the whole upload succeeds.
        """
        return self._add_uploaded_test_surface(
            name, file_name, data, lambda project_json: find_criterion(project_json, criterion_id), lambda entry: entry.id,
            lambda project_folder, project_json, entry: self._write_after_test_surface_change(name, project_folder, project_json, entry))

    def add_study_test_surface(self, name: str, study_id: str, file_name: str, data: bytes) -> StudyEntry:
        """Add an uploaded test surface file to the study *study_id*: the upload of add_criterion_test_surface, so a stored file of
        that name with other content is replaced for every criterion and study that lists it.

        The joined file of the study is built again, and so are those of the criteria and studies that list a replaced file; the
        criteria the study does not list are left alone. ProjectError: 404 for an unknown study, 422 for a file that is not a
        readable mesh.
        """
        return self._add_uploaded_test_surface(
            name, file_name, data, lambda project_json: find_study_with_surfaces(project_json, study_id), lambda entry: test_surfaces.study_key(entry.id),
            lambda _project_folder, project_json, _entry: self.write_project_json(name, project_json))

    def _add_uploaded_test_surface(self, name: str, file_name: str, data: bytes, find_user, key_of, write):
        """The upload of add_criterion_test_surface, add_study_test_surface and add_surface_set. *find_user*(project_json) is the
        criterion or study the file goes to (None for a set only added to the project, add_surface_set, which gets the stored name
        back), *key_of*(it) its key for build_joined_files, and *write*(project_folder, project_json, it) writes project.json once the
        files are in place."""
        clean_name = sanitize_file_name(file_name)
        if (refusal := mesh_extension_refusal(clean_name)) is not None:
            raise ProjectError(refusal, status_code=422)
        with self.project_lock(name):
            project_folder = self.open(name)
            project_json = self.read_project_json(name)
            entry = find_user(project_json)
            recorded_names = project_json.input_files.setdefault(test_surfaces.ROLE, {})
            stored_name, upload_path, uploaded_mesh = test_surfaces.accept_upload(project_folder, recorded_names, clean_name, data)
            try:
                if isinstance(entry, CriterionEntry):
                    self._refuse_target_as_test_surface(project_json, entry, stored_name)
                if uploaded_mesh is None and (entry is None or stored_name in entry.test_surface_files):
                    return entry if entry is not None else stored_name      # it already lists (or the project has) a file with this content
                file_names = {}
                if uploaded_mesh is not None:
                    file_names = {criterion.id: criterion.test_surface_files
                                  for criterion in test_surfaces.criteria_using(project_json.criteria, stored_name)}
                    file_names.update({test_surfaces.study_key(study.id): study.test_surface_files
                                       for study in project_json.studies if stored_name in study.test_surface_files})
                if entry is not None:
                    file_names[key_of(entry)] = sorted({*entry.test_surface_files, stored_name})
                joined_files = test_surfaces.build_joined_files(
                    project_folder, file_names, {stored_name: uploaded_mesh} if uploaded_mesh is not None else None)
                try:
                    if upload_path is not None:
                        os.replace(upload_path, test_surfaces.stored_path(project_folder, stored_name))
                    test_surfaces.install_joined_files(project_folder, joined_files)
                finally:
                    test_surfaces.remove_temporary_files(joined_files)
            finally:
                if upload_path is not None:
                    upload_path.unlink(missing_ok=True)
            if uploaded_mesh is not None:
                with contextlib.suppress(OSError):          # the kept original is of the file replaced; one held open stays
                    test_surfaces.original_path(project_folder, stored_name).unlink(missing_ok=True)
                recorded_names[stored_name] = len(uploaded_mesh.faces)
                stored_files.record_stored_file(project_json, test_surfaces.ROLE, stored_name, test_surfaces.stored_path(project_folder, stored_name))
            if entry is None:
                write(project_folder, project_json, entry)
                return stored_name
            if stored_name not in entry.test_surface_files:
                entry.test_surface_files.append(stored_name)
            write(project_folder, project_json, entry)
            return entry

    def use_test_surface(self, name: str, criterion_id: str, file_name: str) -> CriterionEntry:
        """Add a stored test surface file (one that another criterion uses) to the criterion *criterion_id* and build its joined file.

        ProjectError 404 for an unknown criterion or a file that is not stored, 422 for a file the criterion looks at as a target
        (_refuse_target_as_test_surface). A file the criterion has already changes nothing.
        """
        with self.project_lock(name):
            project_folder = self.open(name)
            project_json = self.read_project_json(name)
            entry = find_criterion(project_json, criterion_id)
            if file_name not in project_json.input_files.get(test_surfaces.ROLE, {}):
                raise ProjectError(f"There is no {test_surfaces.ROLE} file named '{file_name}'.", status_code=404)
            if file_name in entry.test_surface_files:
                return entry
            self._refuse_target_as_test_surface(project_json, entry, file_name)
            joined_files = test_surfaces.build_joined_files(project_folder, {entry.id: sorted({*entry.test_surface_files, file_name})})
            try:
                test_surfaces.install_joined_files(project_folder, joined_files)
            finally:
                test_surfaces.remove_temporary_files(joined_files)
            entry.test_surface_files.append(file_name)
            self._write_after_test_surface_change(name, project_folder, project_json, entry)
            return entry

    @staticmethod
    def _refuse_target_as_test_surface(project_json: ProjectJson, entry: CriterionEntry, file_name: str) -> None:
        """ProjectError(422) when the Views criterion *entry* picks the surface set *file_name* as a target (also while it looks at
        distant features: the picks are kept): its test points would look at themselves."""
        if view_features.is_views_criterion(entry) and file_name in entry.view_target_files:
            shown = picked_surfaces.shown_name(file_name, project_json.surface_sets.get(file_name))
            raise ProjectError(f"{shown} is a view target of {entry.name}: a surface set cannot be both a test surface and a view target of the "
                               "same criterion.", status_code=422)

    def set_view_targets(self, name: str, criterion_id: str, look_at: str, file_names: list[str]) -> CriterionEntry:
        """What the Views criterion *criterion_id* looks at ("features" or "targets") and the surface sets it looks at as targets, in
        order; config.yaml is written again, with only the kind looked at (criteria.picked_view_settings). The target picks are kept
        while it looks at distant features, as the feature picks are while it looks at targets.

        ProjectError 404 for an unknown criterion; 422 for a criterion of another mode, a file that is not a stored surface set, a file
        given twice, or one that is a test surface of the criterion (its test points would look at themselves). Nothing changes then.
        An empty list is stored: a run refuses a criterion that looks at no view target ("Pick at least one view target.").
        """
        with self.project_lock(name):
            project_folder = self.open(name)
            project_json = self.read_project_json(name)
            entry = find_criterion(project_json, criterion_id)
            if not view_features.is_views_criterion(entry):
                raise ProjectError(f"{entry.name} is not a Views criterion: only a Views criterion looks at view targets.", status_code=422)
            stored = project_json.input_files.get(test_surfaces.ROLE, {})
            unknown = [file_name for file_name in file_names if file_name not in stored]
            if unknown:
                raise ProjectError(f"There is no surface set {_name_list([repr(file_name) for file_name in unknown])}.",
                                   status_code=422)
            if len(set(file_names)) != len(file_names):
                raise ProjectError("A surface set is picked twice as a view target.", status_code=422)
            test_surface_targets = [picked_surfaces.shown_name(file_name, project_json.surface_sets.get(file_name))
                                    for file_name in file_names if file_name in entry.test_surface_files]
            if test_surface_targets:
                raise ProjectError(f"{_name_list(test_surface_targets)} {'is a test surface' if len(test_surface_targets) == 1 else 'are test surfaces'} "
                                   f"of {entry.name}: a surface set cannot be both a test surface and a view target of the same criterion.",
                                   status_code=422)
            if (entry.view_look_at, entry.view_target_files) != (look_at, list(file_names)):
                entry.view_look_at = look_at
                entry.view_target_files = list(file_names)
                self._rewrite_chain(name, project_folder, project_json)
            return entry

    def remove_criterion_test_surface(self, name: str, criterion_id: str, file_name: str) -> CriterionEntry:
        """Take a test surface file out of the criterion *criterion_id* and build its joined file again (none when no file is left).

        The stored file stays in the project as a surface set, used or not (delete_surface_set removes it). ProjectError 404 for an
        unknown criterion or a file the criterion does not use. Nothing is removed unless the joined file could be built.
        """
        with self.project_lock(name):
            project_folder = self.open(name)
            project_json = self.read_project_json(name)
            entry = find_criterion(project_json, criterion_id)
            if file_name not in entry.test_surface_files:
                raise ProjectError(f"There is no {test_surfaces.ROLE} file named '{file_name}' in the criterion '{entry.name}'.", status_code=404)
            remaining_names = [other for other in entry.test_surface_files if other != file_name]
            joined_files = test_surfaces.build_joined_files(project_folder, {entry.id: remaining_names})
            try:
                test_surfaces.install_joined_files(project_folder, joined_files)
            finally:
                test_surfaces.remove_temporary_files(joined_files)
            entry.test_surface_files = remaining_names
            self._write_after_test_surface_change(name, project_folder, project_json, entry)
            return entry

    def add_surface_set(self, name: str, file_name: str, data: bytes) -> InputFileInfo:
        """Add an uploaded test surface file to the project as a surface set (the Test surfaces box of the Site step), used by no
        criterion or study until it is switched on there. test_surfaces.accept_upload says which stored file it is: one with the name
        of a stored set and other content replaces it, and the criteria and studies that use it are joined again. ProjectError 422 for
        a file that is not a readable mesh."""
        stored = self._add_uploaded_test_surface(name, file_name, data, lambda _project_json: None, None,
                                                 lambda _project_folder, project_json, _entry: self.write_project_json(name, project_json))
        return self._file_info(self.read_project_json(name), test_surfaces.ROLE, stored)

    def delete_surface_set(self, name: str, file_name: str, drop_target_picks: bool = False) -> Path | None:
        """Remove a surface set from the project, with its name and picks: its stored file moves to inputs/removed/test_surfaces/
        (keep_removed_file), with its name and picks beside it in <file>.set.json (SET_RECORD_SUFFIX) for restore_removed_input; the path it
        was kept at, or None.

        ProjectError 404 for an unknown set, 422 while a criterion or study uses it as a test surface (the reason names them): it is
        switched off there first (decided 2026-11-09). A set that criteria pick as a target asks first: 422 naming them unless
        *drop_target_picks*, with which the set leaves their targets and config.yaml is written again."""
        with self.project_lock(name):
            project_folder = self.open(name)
            project_json = self.read_project_json(name)
            if file_name not in project_json.input_files.get(test_surfaces.ROLE, {}):
                raise ProjectError(f"There is no surface set '{file_name}'.", status_code=404)
            shown = picked_surfaces.shown_name(file_name, project_json.surface_sets.get(file_name))
            users = self._surface_set_users(project_json, file_name)
            if users:
                raise ProjectError(f"{shown} is used by {_name_list(users)}. Switch it off there first.", status_code=422)
            targeting = self._criteria_targeting(project_json, file_name)
            if targeting and not drop_target_picks:
                raise ProjectError(f"{shown} is a view target of {_name_list([criterion.name for criterion in targeting])}: removing it "
                                   "takes it out of their view targets.", status_code=422)
            project_json.input_files[test_surfaces.ROLE].pop(file_name, None)
            project_json.stored_files.get(test_surfaces.ROLE, {}).pop(file_name, None)
            set_entry = project_json.surface_sets.pop(file_name, None)
            for criterion in targeting:
                criterion.view_target_files = [target for target in criterion.view_target_files if target != file_name]
            if targeting:
                self._rewrite_chain(name, project_folder, project_json)
            else:
                self.write_project_json(name, project_json)
            kept = self._keep_removed_test_surface(project_folder, file_name)
            if kept is not None and set_entry is not None:
                with contextlib.suppress(OSError):
                    kept.with_name(kept.name + SET_RECORD_SUFFIX).write_text(set_entry.model_dump_json(), encoding="utf-8")
            return kept

    @staticmethod
    def _surface_set_users(project_json: ProjectJson, file_name: str) -> list[str]:
        """The names of the criteria, then the studies, that use a surface set."""
        return [*(criterion.name for criterion in project_json.criteria if file_name in criterion.test_surface_files),
                *(study.name for study in project_json.studies if file_name in study.test_surface_files)]

    @staticmethod
    def _criteria_targeting(project_json: ProjectJson, file_name: str) -> list[CriterionEntry]:
        """The criteria that pick a surface set as a target (whatever they look at now: the picks are kept)."""
        return [criterion for criterion in project_json.criteria if file_name in criterion.view_target_files]

    def _write_after_set_change(self, name: str, project_folder: Path, project_json: ProjectJson, file_name: str) -> None:
        """Write project.json after a surface set changed, and config.yaml too when a criterion picks it as a target, which config.yaml
        names by the set's name."""
        if self._criteria_targeting(project_json, file_name):
            self._rewrite_chain(name, project_folder, project_json)
        else:
            self.write_project_json(name, project_json)

    @staticmethod
    def _keep_removed_test_surface(project_folder: Path, file_name: str) -> Path | None:
        """Move the stored file of a surface set project.json no longer lists to inputs/removed/test_surfaces/ (keep_removed_file).
        The original kept from a saved flip of the file is dropped: the file kept is the one the project used."""
        kept = None
        with contextlib.suppress(OSError):      # a program has the file open: it stays, project.json no longer lists it
            kept = keep_removed_file(project_folder, test_surfaces.ROLE, test_surfaces.stored_path(project_folder, file_name), file_name)
        with contextlib.suppress(OSError):
            test_surfaces.original_path(project_folder, file_name).unlink(missing_ok=True)
        return kept

    def _write_after_test_surface_change(self, name: str, project_folder: Path, project_json: ProjectJson, entry: CriterionEntry) -> None:
        """Write project.json after the test surfaces of *entry* changed, and config.yaml too when its default name followed them."""
        if test_surfaces.follow_default_name(entry):
            self._rewrite_chain(name, project_folder, project_json)
        else:
            self.write_project_json(name, project_json)

    def read_stored_config(self, name: str, criterion_id: str | None = None, *, for_engine: bool = True) -> dict:
        """The settings of one criterion as one flat mapping, service paths and device included (the single-criterion form of
        config.yaml that the app and the stage records work with), without the settings left to the engine
        (SETTINGS_LEFT_TO_THE_ENGINE): the next save writes the file without them.

        It is the shared settings at the top of config.yaml plus the criterion's settings from project.json and its own
        test_surface_path; *criterion_id* defaults to the first criterion (404 for an unknown one). A config.yaml that is not
        a chain file (a hand edit that is not valid) is returned as it is, with no criterion.
        The criterion's settings are those config.yaml gives the engine (an energy-weighted criterion's weights file in place of
        its balance temperature, criteria.engine_settings), or with *for_engine* false those project.json stores.
        """
        with self.project_lock(name):
            project_json = self.read_project_json(name)
            stored_config = self._parse_config_file(self.open(name) / CONFIG_FILE_NAME, name)
            if "criteria" in stored_config:
                shared_and_paths = with_lifted_settings(lifted_from_config(stored_config), project_json.criteria)
                entry = None if not project_json.criteria else find_criterion(project_json, criterion_id)
                stored_config = flat_settings(shared_and_paths, entry, for_engine, project_json,
                                              has_weather_file=self.weather_file_path(name) is not None)
            return {key: value for key, value in stored_config.items() if key not in SETTINGS_LEFT_TO_THE_ENGINE}

    def read_settings(self, name: str, criterion_id: str | None = None) -> dict:
        """The stored settings of a criterion (default: the first) with the shared ones, without the paths and device the service owns.
        An energy-weighted criterion keeps its balance temperature here, so the browser sends it back with its other settings."""
        return self._without_service_owned(self.read_stored_config(name, criterion_id, for_engine=False))

    def config_from_settings(self, name: str, settings: dict, looks_at: str = "features") -> UserConfig:
        """The engine's validated config for a stored settings dict, with its paths resolved inside the project folder.

        Raises ConfigError when the settings are not valid; for a Views criterion with nothing to look at the service's own, before
        the engine's (view_features.refuse_views_without_regions): it names the setting view_features, or view_targets ("Pick at
        least one target.") when the criterion *looks_at* targets.
        """
        view_features.refuse_views_without_regions(settings, looks_at)
        return build_config(settings, base_folder=self.open(name))

    def load_project_config(self, name: str, criterion_id: str | None = None) -> UserConfig:
        """The stored settings of a criterion (default: the first) as the engine's validated config, with its paths resolved inside the project folder.

        A Views criterion with nothing to look at (no feature with squares picked, or no target while it looks at targets) is read
        with its mode's starting region, as a save validates it (_config_from_browser_values), so the settings it shares (the grid,
        north) can still be read; a run refuses it (config_from_settings, which the run start calls on the stored settings). One
        looking at targets that has them is read as it is: it lacks nothing.
        """
        settings = self.read_stored_config(name, criterion_id)
        if view_features.lacks_view_regions(settings):
            settings = {**settings, "view_regions": MODES[view_features.VIEW_MODE].starting_values["view_regions"]}
        return self.config_from_settings(name, settings)

    @staticmethod
    def _criterion_for_settings(project_json: ProjectJson, criterion_id: str | None) -> CriterionEntry | None:
        """The criterion a settings save belongs to: the one named, the only one, None when there is none yet (a first one is made)."""
        if criterion_id is None and len(project_json.criteria) > 1:
            raise ProjectError("No criterion was given for these settings.", status_code=422)
        if criterion_id is None and not project_json.criteria:
            return None
        return find_criterion(project_json, criterion_id)

    def _config_from_browser_values(self, project_folder: Path, values: dict, criterion_id: str,
                                    picked: dict | None = None) -> tuple[UserConfig, dict]:
        """The engine's config for settings from the browser on top of the starting values of their mode, and the service paths in it.

        Paths, device and the settings left to the engine in *values* are dropped; the service's paths (the joined test surface
        file of criterion *criterion_id* among them) and device are put in, and *picked*, what a Views criterion picks
        (criteria.picked_view_settings: its view_regions or its view_targets). With view_targets the mode's starting region is left
        out (a criterion looks at one kind); with neither a Views criterion is validated with its mode's starting region, which is
        not stored: a run refuses it (config_from_settings). ConfigError when the settings are not valid.
        """
        browser_values = self._without_location_set_to_none(
            {key: value for key, value in values.items()
             if key not in SERVICE_OWNED_SETTINGS and key not in SETTINGS_LEFT_TO_THE_ENGINE and key not in TIME_ZONE_MARKS})
        # A shared mode setting the criterion's mode does not read is left out, as the chain loader does (no warning about it)
        spec = mode_spec(values.get("mode"))
        if spec is not None:
            browser_values = {key: value for key, value in browser_values.items()
                              if key not in LIFTED_TO_SHARED or key in spec.extra_params}
        service_paths = {**self._service_paths_for_mode(values.get("mode")), **self._optional_service_paths(project_folder),
                         "test_surface_path": joined_test_surfaces_path(criterion_id)}
        picked = dict(picked or {})
        if picked.get("view_targets"):
            picked["view_regions"] = None       # in place of the starting region
        config = build_config_from_mode_starting_values(
            {**browser_values, **picked, **service_paths, "device": self._device}, base_folder=project_folder)
        return config, service_paths

    def _validated_criterion_settings(self, project_folder: Path, name: str, values: dict, criterion_id: str,
                                      picked: dict | None = None) -> dict:
        """The settings of a criterion that *values* make on top of the starting values of their mode, as they are stored.

        Validated together with the shared settings stored now, the service's paths and what it *picked* (the view_regions or
        view_targets of criteria.picked_view_settings); shared settings in *values* are ignored. ConfigError when they are not valid.
        """
        _shared_in_values, criterion_values = split_settings(values)
        config, _service_paths = self._config_from_browser_values(
            project_folder, {**self._stored_shared_settings(project_folder, name), **criterion_values}, criterion_id, picked)
        return split_settings(self._without_service_owned(config.model_dump(mode="json", exclude_unset=True)))[1]

    def _stored_shared_settings(self, project_folder: Path, name: str) -> dict:
        """The shared settings config.yaml holds now, without the service's paths and device; none when it has no file."""
        config_path = project_folder / CONFIG_FILE_NAME
        if not config_path.is_file():
            return {}
        return self._shared_settings_of(self._parse_config_file(config_path, name))

    @classmethod
    def _shared_settings_of(cls, stored_config: dict) -> dict:
        """The shared settings in the content of a config.yaml, without the service's paths and device."""
        return split_settings(cls._without_service_owned(
            {key: value for key, value in lifted_from_config(stored_config).items() if key not in SETTINGS_LEFT_TO_THE_ENGINE}))[0]

    @staticmethod
    def _with_sites_plot_area(project_json: ProjectJson, settings: dict) -> dict:
        """*settings* with the drawn sites' area as the plot area while the maximum volume comes from them (Develop's FAR and
        coverage are read against it), and their outlines for Develop's rules per site: before a save is validated and in every
        config.yaml written.

        Without sites in use, the plot area the sites wrote is dropped (see below), so a switch back to mesh files does not leave
        their area as a typed custom site area."""
        from .site_input import development_sites, sites_plot_area, uses_sites
        if uses_sites(project_json) and project_json.sites:
            return {**settings, "plot_area": sites_plot_area(project_json), "development_sites": development_sites(project_json)}
        plot_area = settings.get("plot_area")
        if project_json.sites and isinstance(plot_area, (int, float)) and math.isclose(plot_area, sites_plot_area(project_json), abs_tol=1e-6, rel_tol=1e-9):
            # The source went back to mesh files, and the stored plot area is the one the sites wrote, not a number the person
            # typed: drop it, so the setting follows its default (the footprint). A typed value that equals the sites' area to this
            # tolerance (the area is a float, written to YAML and read back) cannot be told apart and is taken as not typed.
            return {key: value for key, value in settings.items() if key != "plot_area"}
        return settings

    def _chain_config_document(self, project_folder: Path, project_json: ProjectJson, shared: dict) -> dict:
        shared = self._with_sites_plot_area(project_json, shared)
        return chain_config_document({**shared, "device": self._device}, project_json.criteria, project_folder, project_json)

    def _chain_config_text(self, project_folder: Path, project_json: ProjectJson, shared: dict) -> str:
        return chain_config_text(self._chain_config_document(project_folder, project_json, shared))

    def _rewrite_chain(self, name: str, project_folder: Path, project_json: ProjectJson) -> None:
        """_write_chain with the shared settings config.yaml holds now."""
        self._write_chain(name, project_folder, project_json, self._stored_shared_settings(project_folder, name))

    def _write_chain(self, name: str, project_folder: Path, project_json: ProjectJson, shared: dict) -> None:
        """Generate config.yaml from the criteria of *project_json* and the *shared* settings, check the engine's chain loader accepts
        it, and write config.yaml and project.json. ConfigError, with nothing written, when it does not.

        A Views criterion with nothing to look at (no picked feature has a square, or it looks at targets and picks none) is left out
        of the check, as the loader refuses it and a run refuses it with its own message (config_from_settings); a chain with no other criterion on is written without the check
        (the loader wants at least one), and a run refuses it.
        """
        document = self._chain_config_document(project_folder, project_json, shared)
        config_text = chain_config_text(document)
        checked = [criterion for criterion in document["criteria"] if not view_features.lacks_view_regions(criterion)]
        if checked:
            self._check_chain_loads(project_folder, chain_config_text({**document, "criteria": checked}))
        config_path = project_folder / CONFIG_FILE_NAME
        earlier_config = config_path.read_bytes() if config_path.is_file() else None
        self._write_bytes_atomically(config_path, config_text.encode("utf-8"))
        try:
            self.write_project_json(name, project_json)
        except BaseException:
            if earlier_config is None:
                config_path.unlink(missing_ok=True)
            else:
                self._write_bytes_atomically(config_path, earlier_config)
            raise

    @staticmethod
    def _check_chain_loads(project_folder: Path, config_text: str) -> None:
        """Load *config_text* with the engine's chain loader (as a file next to config.yaml, so relative paths resolve alike)."""
        descriptor, temporary_path = tempfile.mkstemp(dir=project_folder, prefix="config-check", suffix=".yaml")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as temporary_file:
                temporary_file.write(config_text)
            load_chain(temporary_path)
        finally:
            Path(temporary_path).unlink(missing_ok=True)

    def stored_grid_plan(self, name: str) -> GridPlanReply | None:
        """The grid the stored settings and the joined max volume give, None before a max volume exists.

        Planned as a save plans it, without writing anything; a grid over the budget is returned as it is (a larger
        max volume uploaded after the settings were saved can give one), so the app can say so when the project opens.
        None as well when the stored settings do not validate (a hand-edited config.yaml): the project still opens,
        and the next save reports the field.
        """
        bounds = self.joined_bounds(name)
        if bounds is None:
            return None
        try:
            config = self.load_project_config(name)
        except ConfigError:
            return None
        return self._grid_plan_reply(plan_voxel_grid(bounds, config.voxel_size, config.margin_frac), name)

    def _plan_and_check_grid(self, name: str, config: UserConfig) -> GridPlanReply | None:
        """The grid plan of the joined max volume, None before one exists; GridOverBudget when it is too large."""
        bounds = self.joined_bounds(name)
        if bounds is None:
            return None
        plan = plan_voxel_grid(bounds, config.voxel_size, config.margin_frac)
        plan_reply = self._grid_plan_reply(plan, name)
        try:
            check_voxel_grid_budget(plan)
        except ConfigError as error:
            raise GridOverBudget(str(error), error.errors, plan_reply) from error
        return plan_reply

    @staticmethod
    def _service_paths_for_mode(mode) -> dict:
        """SERVICE_PATHS, without the weather file for a mode that does not read one (the engine warns about an unused epw_path)."""
        if not reads_weather_file(mode):
            return {key: path for key, path in SERVICE_PATHS.items() if key != "epw_path"}
        return dict(SERVICE_PATHS)

    @staticmethod
    def _optional_service_paths(project_folder: Path) -> dict:
        """The paths of the optional mesh roles whose joined file exists (context_path, terrain_path)."""
        return {**{key: path for key, path in OPTIONAL_SERVICE_PATHS.values() if (project_folder / path).is_file()},
                **kept_volume_service_path(project_folder)}

    def _update_optional_paths(self, project_folder: Path, name: str) -> None:
        """Rewrite config.yaml so it carries each optional path exactly when the role's joined file exists, and the weather file's
        path as criteria.chain_config_document names it (a Sun hours criterion with a typed location names it only with a file).

        The rest of the stored config stays as it is; nothing is written when nothing changes. A config.yaml that does
        not hold a settings mapping (a hand edit with a YAML error, an empty file) is left as it is: the next settings
        save replaces it, as it does without the optional inputs. A chain file is generated again from project.json,
        without the check of its settings that a settings save makes: an upload does not change them.
        """
        config_path = project_folder / CONFIG_FILE_NAME
        if not config_path.is_file():
            return
        try:
            stored_config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            return
        if not isinstance(stored_config, dict):
            return
        if "criteria" in stored_config:
            config_text = self._chain_config_text(project_folder, self.read_project_json(name), self._shared_settings_of(stored_config))
            if config_text.encode("utf-8") != config_path.read_bytes():
                self._write_bytes_atomically(config_path, config_text.encode("utf-8"))

    def _grid_plan_reply(self, plan: VoxelGridPlan, name: str) -> GridPlanReply:
        seconds, voxels = self._last_scoring(name)
        return GridPlanReply(resolution=plan.resolution, voxel_size=plan.voxel_size, total_voxels=plan.total_voxels,
                             extent=plan.extent, budget_voxels=MAX_GRID_VOXELS, last_scoring_seconds=seconds, last_scoring_voxels=voxels)

    def _last_scoring(self, name: str) -> tuple[float | None, int | None]:
        """The scoring of the last run: the preprocessing time of the criteria that are on, summed (each criterion's diagnostics),
        and the voxels of its grid (its manifest); (None, None) unless every criterion that is on has both."""
        run_folder = self.open(name) / RUN_FOLDER / CRITERIA_FOLDER
        seconds, voxels = 0.0, None
        active = active_criteria(self.criteria(name))
        if not active:
            return None, None
        for entry in active:
            stage = run_folder / entry.id / "preprocessing"
            try:
                timings = json.loads((stage / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8")).get("timings", {})
                resolution = json.loads((stage / "manifest.json").read_text(encoding="utf-8")).get("grid_resolution")
            except (OSError, ValueError):
                return None, None
            wall = timings.get("wall_seconds") if isinstance(timings, dict) else None
            if not isinstance(wall, (int, float)) or not isinstance(resolution, int):
                return None, None
            seconds += float(wall)
            voxels = resolution ** 3
        return round(seconds, 1), voxels

    @staticmethod
    def _without_service_owned(stored_config: dict) -> dict:
        return {key: value for key, value in stored_config.items() if key not in SERVICE_OWNED_SETTINGS}

    @staticmethod
    def _without_location_set_to_none(values: dict) -> dict:
        """*values* without latitude, longitude or time_zone set to None: a location that is not typed is not written to config.yaml."""
        return {key: value for key, value in values.items() if not (key in LOCATION_KEYS and value is None)}

    def add_input(self, name: str, role: str, file_name: str, data: bytes) -> InputFilesReply:
        """Store an uploaded file for a role and rebuild the joined file of a mesh role.

        A mesh is checked with the engine's own loader and a weather file is read as an EPW with Ladybug's reader
        before it is kept, so a file the run would refuse is refused at upload. A file with the name of an earlier upload
        replaces it, also when the names differ only in letter case (one name, one file on Windows).
        Nothing on disk or in project.json changes unless the whole upload, joined file included, succeeds.
        A test surface file is a surface set of the project (add_surface_set): no criterion or study uses it until it is switched on there.
        """
        self._check_role(role)
        if role == test_surfaces.ROLE:
            self.add_surface_set(name, file_name, data)
            return self._reply(name, role, self.read_project_json(name))
        clean_name = sanitize_file_name(file_name)
        extension = Path(clean_name).suffix.lower()
        with self.project_lock(name):
            project_json = self.read_project_json(name)
            site_input.refuse_mesh_files_while_sites(project_json, role)
            project_folder = self.open(name)
            if role == WEATHER_ROLE:
                if extension != WEATHER_EXTENSION:
                    raise ProjectError(f"The weather file must be an {WEATHER_EXTENSION} file.", status_code=422)
                self._store_weather_file(project_folder, clean_name, data)
                project_json.input_files[role] = {WEATHER_FILE_NAME: 0}
                stored_files.record_stored_file(project_json, role, WEATHER_FILE_NAME, self._stored_file_path(project_folder, role, WEATHER_FILE_NAME))
                self._update_optional_paths(project_folder, name)     # a Sun hours criterion with a typed location names the file now
            else:
                if (refusal := mesh_extension_refusal(clean_name)) is not None:
                    raise ProjectError(refusal, status_code=422)
                self._add_mesh_file(project_folder, project_json, role, clean_name, data)
                if role == site_input.MAX_VOLUME_ROLE:
                    site_input.update_kept_volume(project_folder, project_json)     # a base level above the new mesh's lowest point
                if role in picked_surfaces.JOINED_MASS:
                    self.rebuild_picked_sets(project_folder, project_json)         # picked sets follow what they were picked on
                if role in OPTIONAL_MESH_ROLES or role == site_input.MAX_VOLUME_ROLE:
                    self._update_optional_paths(project_folder, name)
            project_json.inputs_revision += 1
            self.write_project_json(name, project_json)
            return self._reply(name, role, project_json)

    def remove_input(self, name: str, role: str, file_name: str, drop_target_picks: bool = False) -> InputFilesReply:
        """Delete an uploaded file and rebuild the joined file of a mesh role; 404 when the file is not there.

        Nothing is removed unless the joined file of the remaining files could be built. The stored file is not deleted: it moves to
        inputs/removed/<role>/ (keep_removed_file). A test surface file is a surface set (delete_surface_set): refused while a
        criterion or study uses it, and while criteria pick it as a target unless *drop_target_picks*. The weather file, when the site's location comes from it, leaves its location typed in the
        settings first (_keep_weather_files_location): the site has not moved because the file left.
        """
        self._check_role(role)
        if role == test_surfaces.ROLE:
            kept = self.delete_surface_set(name, file_name, drop_target_picks)
            return self._reply(name, role, self.read_project_json(name)).model_copy(update={"kept_as": None if kept is None else kept.name})
        with self.project_lock(name):
            project_json = self.read_project_json(name)
            project_folder = self.open(name)
            if file_name not in project_json.input_files.get(role, {}):
                raise ProjectError(f"There is no {role} file named '{file_name}'.", status_code=404)
            site_input.refuse_mesh_files_while_sites(project_json, role)
            if role == WEATHER_ROLE:
                self._keep_weather_files_location(name, project_folder, project_json)
            remaining_names = [other for other in project_json.input_files[role] if other != file_name]
            joined_temporary_path = None
            try:
                if role != WEATHER_ROLE:
                    joined_temporary_path = self._write_joined_temporary_file(project_folder, role, self._role_meshes(
                        project_json, role, list(self._load_stored_meshes(project_folder, role, remaining_names).values())))
                kept = keep_removed_file(project_folder, role, self._stored_file_path(project_folder, role, file_name), file_name)
                if role != WEATHER_ROLE:
                    self._replace_joined_file(project_folder, role, joined_temporary_path)
            finally:
                if joined_temporary_path is not None:
                    joined_temporary_path.unlink(missing_ok=True)
            del project_json.input_files[role][file_name]
            project_json.stored_files.get(role, {}).pop(file_name, None)
            if role == site_input.MAX_VOLUME_ROLE:
                site_input.update_kept_volume(project_folder, project_json)
            if role in picked_surfaces.JOINED_MASS:
                self.rebuild_picked_sets(project_folder, project_json)
            if role in OPTIONAL_MESH_ROLES or role in (site_input.MAX_VOLUME_ROLE, WEATHER_ROLE):
                self._update_optional_paths(project_folder, name)
            project_json.inputs_revision += 1
            self.write_project_json(name, project_json)
            return self._reply(name, role, project_json).model_copy(update={"kept_as": None if kept is None else kept.name})

    def _keep_weather_files_location(self, name: str, project_folder: Path, project_json: ProjectJson) -> None:
        """Before the weather file is removed: when the site's location comes from it (config.yaml holds none typed), write the file's
        latitude, longitude and time zone as the typed location, with *project_json*, its time zone marked as the file's (it
        follows a new longitude in Inputs, as one copied by the switch does). Nothing changes when a location is typed or the
        file has no usable LOCATION line.

        A typed time zone is a whole number of quarter hours (the engine refuses others), so the file's is rounded to the nearest
        quarter hour: a LOCATION line with 5.8 is kept as 5.75, which moves the sun by at most about 7 minutes."""
        shared = self._stored_shared_settings(project_folder, name)
        location = self.weather_file_location(name)
        if has_typed_location(shared) or location is None:
            return
        project_json.time_zone_origin = "weather_file"
        time_zone_in_quarter_hours = round(location.time_zone * 4) / 4
        typed = {"latitude": location.latitude, "longitude": location.longitude, "time_zone": time_zone_in_quarter_hours}
        self._write_chain(name, project_folder, project_json, {**shared, **typed})

    def restore_removed_input(self, name: str, role: str, kept_as: str, file_name: str) -> InputFilesReply:
        """Add a removed input back from inputs/removed/<role>/<kept_as> as *file_name* (add_input), then drop the kept copy; a
        surface set gets back the name and picks its removal kept beside it. 404 when there is no such kept file."""
        self._check_role(role)
        with self.project_lock(name):
            project_folder = self.open(name)
            kept = project_folder / INPUTS_FOLDER / REMOVED_INPUTS_FOLDER / role / kept_as
            if Path(kept_as).name != kept_as or not kept.is_file():
                raise ProjectError(f"There is no removed {role} file named '{kept_as}'.", status_code=404)
            set_record = kept.with_name(kept.name + SET_RECORD_SUFFIX)
            reply = self.add_input(name, role, file_name, kept.read_bytes())
            if role == test_surfaces.ROLE and set_record.is_file():
                stored = next((file.name for file in reply.files if file.name == file_name), None)
                if stored is not None:
                    project_json = self.read_project_json(name)
                    project_json.surface_sets[stored] = SurfaceSetJson.model_validate_json(set_record.read_text(encoding="utf-8"))
                    self.write_project_json(name, project_json)
                    reply = self._reply(name, role, project_json)
            for path in (kept, set_record):
                with contextlib.suppress(OSError):
                    path.unlink(missing_ok=True)
            return reply

    def removed_inputs_folder(self, name: str) -> Path:
        """inputs/removed/ of the project, where removed inputs are kept (it may not exist)."""
        return self.open(name) / INPUTS_FOLDER / REMOVED_INPUTS_FOLDER

    def removed_inputs_count(self, name: str) -> int:
        """How many removed inputs the project keeps, the records of surface sets not counted."""
        folder = self.removed_inputs_folder(name)
        if not folder.is_dir():
            return 0
        return sum(1 for path in folder.rglob("*") if path.is_file() and not path.name.endswith(SET_RECORD_SUFFIX))

    def refresh_changed_inputs(self, name: str) -> bool:
        """Build the stored files changed in the project folder from outside the app into the joined files, with a notice for each
        (stored_files.py); whether project.json changed. Called when a project is opened, on a read of its stage status or studies,
        and when a run or a simulation starts; raises ProjectError when a changed file cannot be read."""
        return stored_files.refresh_changed_inputs(self, name)

    def dismiss_input_changes(self, name: str) -> None:
        """Forget the notices of stored files changed in the project folder."""
        stored_files.dismiss_changes(self, name)

    def input_files(self, name: str, role: str) -> list[InputFileInfo]:
        """The uploaded files of a role sorted by name, with their triangle counts."""
        self._check_role(role)
        return self._file_infos(self.read_project_json(name), role)

    def input_file_path(self, name: str, role: str, file_name: str) -> Path:
        """The stored file of an upload; 404 when no such upload is recorded."""
        self._check_role(role)
        if file_name not in self.read_project_json(name).input_files.get(role, {}):
            raise ProjectError(f"There is no {role} file named '{file_name}'.", status_code=404)
        return self._stored_file_path(self.open(name), role, file_name)

    def joined_bounds(self, name: str) -> list[list[float]] | None:
        """[[xmin, ymin, zmin], [xmax, ymax, zmax]] of the joined max volume, None before any is uploaded.

        Read with trimesh's own loader, which keeps the vertices load_mesh keeps: load_mesh then only reorders
        faces (fix_normals), which takes about 80 times longer than the read and does not move the bounds.
        """
        joined_path = self.open(name) / JOINED_FOLDER / "max_volume.ply"
        if not joined_path.is_file():
            return None
        return trimesh.load(str(joined_path), force="mesh").bounds.tolist()

    def weather_file_path(self, name: str) -> Path | None:
        """The project's weather file; None when none was added."""
        weather_path = self.open(name) / INPUTS_FOLDER / WEATHER_FILE_NAME
        return weather_path if weather_path.is_file() else None

    def cold_period(self, name: str, base_temperature: float) -> ColdPeriodReply:
        """The cold period of the project's weather file for *base_temperature* (cold_period.py)."""
        weather_path = self.weather_file_path(name)
        if weather_path is None:
            return ColdPeriodReply(status="no_weather_file")
        try:
            period = cold_period_from_weather_file(str(weather_path), base_temperature)
        except Exception as error:      # Ladybug's reader fails with AssertionError, IndexError or ValueError, by what is wrong
            raise ProjectError(f"The weather file cannot be read: {error}", status_code=422) from error
        if period is None:
            return ColdPeriodReply(status="none")
        return ColdPeriodReply(status="found", period=ColdPeriodDates(**asdict(period)))

    def _weather_location_fields(self, name: str) -> list[str] | None:
        """The comma-separated fields of the weather file's LOCATION line; None without a file or that line."""
        weather_path = self.weather_file_path(name)
        if weather_path is None:
            return None
        with weather_path.open(encoding="utf-8", errors="replace") as weather_file:
            location_fields = weather_file.readline().strip().split(",")
        return location_fields if location_fields[0].upper() == "LOCATION" else None

    def weather_location(self, name: str) -> str | None:
        """'<city>, <country>' from the LOCATION line of the weather file; None without a usable file."""
        location_fields = self._weather_location_fields(name)
        if location_fields is None or len(location_fields) < 4:
            return None
        city, country = (" ".join(location_fields[index].split()) for index in (1, 3))
        return f"{city}, {country}"

    def weather_latitude(self, name: str) -> float | None:
        """Degrees north (negative south) from field 6 of the LOCATION line; None without a usable file or number."""
        location_fields = self._weather_location_fields(name)
        if location_fields is None or len(location_fields) < 7:
            return None
        try:
            latitude = float(location_fields[6])
        except ValueError:
            return None
        return latitude if -90.0 <= latitude <= 90.0 else None

    def weather_file_location(self, name: str) -> SiteLocation | None:
        """The latitude, longitude and time zone of the weather file's LOCATION line (fields 6 to 8, as Ladybug reads them); None without
        a file, or when one of them is not a number in its range (the ranges of the typed settings)."""
        location_fields = self._weather_location_fields(name)
        if location_fields is None or len(location_fields) < 9:
            return None
        try:
            latitude, longitude, time_zone = (float(location_fields[index]) for index in (6, 7, 8))
        except ValueError:
            return None
        if not (-90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0 and -12.0 <= time_zone <= 14.0):
            return None
        return SiteLocation(latitude, longitude, time_zone)

    def typed_site_location(self, name: str) -> SiteLocation | None:
        """The location typed in the settings: latitude, longitude and time_zone at the top of config.yaml; None when they are not set.

        Also None when one of them is not a number (a config.yaml edited by hand): the project still opens, and the engine's own
        check of the settings reports the value."""
        shared = self._stored_shared_settings(self.open(name), name)
        if not has_typed_location(shared):
            return None
        try:
            return SiteLocation(float(shared["latitude"]), float(shared["longitude"]), float(shared["time_zone"]))
        except (TypeError, ValueError):
            return None

    def site_location(self, name: str) -> SiteLocation | None:
        """The site's location that sets the sun: the typed one when config.yaml has it, else the weather file's, else None."""
        typed = self.typed_site_location(name)
        return typed if typed is not None else self.weather_file_location(name)

    def site_location_fields(self, name: str, project_json: ProjectJson) -> dict:
        """The site_location, weather_distance_km and weather_time_zone of the input-files and project replies.

        The source is derived, not stored: "typed" when config.yaml holds the three values, else "weather_file" when the project has a
        weather file with a usable LOCATION line. The distance is from the typed location to the file's, so it needs both."""
        typed = self.typed_site_location(name)
        from_file = self.weather_file_location(name)
        if typed is not None:
            site_location = SiteLocationReply(**asdict(typed), source="typed", time_zone_origin=project_json.time_zone_origin)
        elif from_file is not None:
            site_location = SiteLocationReply(**asdict(from_file), source="weather_file", time_zone_origin="weather_file")
        else:
            site_location = None
        if site_location is not None:
            near = location_data.nearest_city(site_location.latitude, site_location.longitude)
            if near is not None:
                city, city_distance = near
                site_location.nearest_city = NearestCityReply(name=city.name, country=city.country, distance_km=city_distance)
        distance = None
        if typed is not None and from_file is not None:
            distance = distance_km(typed.latitude, typed.longitude, from_file.latitude, from_file.longitude)
        return {"site_location": site_location, "weather_distance_km": distance,
                "weather_time_zone": from_file.time_zone if from_file is not None else None}

    @staticmethod
    def _check_role(role: str) -> None:
        if role not in (*MESH_ROLES, WEATHER_ROLE):
            raise ProjectError(f"'{role}' is not an input role.", status_code=422)

    @staticmethod
    def _stored_file_path(project_folder: Path, role: str, file_name: str) -> Path:
        if role == WEATHER_ROLE:
            return project_folder / INPUTS_FOLDER / WEATHER_FILE_NAME
        return project_folder / INPUTS_FOLDER / role / file_name

    @staticmethod
    def _file_infos(project_json: ProjectJson, role: str) -> list[InputFileInfo]:
        triangle_counts = project_json.input_files.get(role, {})
        return [ProjectStore._file_info(project_json, role, file_name) for file_name in sorted(triangle_counts)]

    @staticmethod
    def _file_info(project_json: ProjectJson, role: str, file_name: str) -> InputFileInfo:
        """A stored file with its triangle count; a test surface file with its name as a surface set and its picks' state."""
        count = project_json.input_files.get(role, {}).get(file_name, 0)
        if role != test_surfaces.ROLE:
            return InputFileInfo(name=file_name, triangle_count=count)
        surface_set = project_json.surface_sets.get(file_name)
        picked = surface_set is not None and surface_set.picks is not None
        drawn = surface_set is not None and surface_set.outline is not None
        return InputFileInfo(name=file_name, triangle_count=count, shown_name=picked_surfaces.shown_name(file_name, surface_set),
                             picked=True if picked else None, picks_lost=surface_set.picks_lost if picked and surface_set.picks_lost else None,
                             drawn=True if drawn else None, used_by=ProjectStore._surface_set_users(project_json, file_name))

    # ---- Surface sets: names, and sets picked on the surroundings (picked_surfaces.py) ------------------------------------------

    def pick_surface_set(self, name: str, picks: list[SurfacePick], set_name: str | None, replace: str | None) -> InputFileInfo:
        """Make a surface set from *picks* on the surroundings and the maximum volume: a new stored test surface file (picked_<n>.ply, named *set_name* or
        "Picked n"), or the picked set *replace*, whose picks they become; the criteria and studies that use it are joined again.

        ProjectError 404 without what the picks lie on or for an unknown set, 422 when no pick finds a face, for a set that was not
        picked, or a name another set has.
        """
        with self.project_lock(name):
            project_folder = self.open(name)
            project_json = self.read_project_json(name)
            masses = picked_surfaces.load_picked_masses(project_folder, picks)
            if all(mass is None for mass in masses.values()):
                raise ProjectError("The project has no context to pick surfaces on." if "context" in masses
                                   else "The project has no maximum volume to pick surfaces on.", status_code=404)
            mesh, lost = picked_surfaces.picked_mesh(masses, picks)
            if mesh is None:
                raise ProjectError("None of the picks is on the context or the maximum volume.", status_code=422)
            recorded = project_json.input_files.setdefault(test_surfaces.ROLE, {})
            if replace is not None:
                surface_set = project_json.surface_sets.get(replace)
                if replace not in recorded:
                    raise ProjectError(f"There is no surface set '{replace}'.", status_code=404)
                if surface_set is None or surface_set.picks is None:
                    raise ProjectError("Only picked sets can be edited by picking.", status_code=422)
                file_name = replace
                if set_name is not None:
                    surface_set.name = picked_surfaces.checked_set_name(set_name, project_json, replace)
            else:
                file_name = picked_surfaces.next_picked_file_name(recorded)
                surface_set = SurfaceSetJson(name=picked_surfaces.checked_set_name(
                    set_name if set_name is not None else picked_surfaces.next_picked_name(project_json), project_json, None))
            surface_set.picks, surface_set.picks_lost = list(picks), lost
            path = test_surfaces.stored_path(project_folder, file_name)
            picked_surfaces.write_set_file(path, mesh)
            recorded[file_name] = len(mesh.faces)
            stored_files.record_stored_file(project_json, test_surfaces.ROLE, file_name, path)
            project_json.surface_sets[file_name] = surface_set
            if replace is not None:
                stored_files.join_test_surfaces_again(project_folder, project_json, [file_name])
            self._write_after_set_change(name, project_folder, project_json, file_name)
            return self._file_info(project_json, test_surfaces.ROLE, file_name)

    def draw_surface_set(self, name: str, outline: GroundOutline, set_name: str | None, replace: str | None) -> InputFileInfo:
        """Make a surface set from *outline* drawn on the ground: a new stored test surface file
        (ground_<n>.ply, named *set_name* or "Ground n"), or the drawn set *replace*, whose outline it becomes; the criteria and
        studies that use it are joined again.

        ProjectError 404 for an unknown set, 422 for an outline the site editor would refuse, a set that was not drawn, or a name
        another set has.
        """
        with self.project_lock(name):
            project_folder = self.open(name)
            project_json = self.read_project_json(name)
            recorded = project_json.input_files.setdefault(test_surfaces.ROLE, {})
            if replace is not None:
                surface_set = project_json.surface_sets.get(replace)
                if replace not in recorded:
                    raise ProjectError(f"There is no surface set '{replace}'.", status_code=404)
                if surface_set is None or surface_set.outline is None:
                    raise ProjectError("Only sets drawn on the ground have an outline.", status_code=422)
                file_name = replace
                if set_name is not None:
                    surface_set.name = picked_surfaces.checked_set_name(set_name, project_json, replace)
            else:
                file_name = ground_surfaces.next_ground_file_name(recorded)
                surface_set = SurfaceSetJson(name=picked_surfaces.checked_set_name(
                    set_name if set_name is not None else ground_surfaces.next_ground_name(project_json), project_json, None))
            mesh = ground_surfaces.ground_mesh(outline)
            surface_set.outline = outline
            path = test_surfaces.stored_path(project_folder, file_name)
            picked_surfaces.write_set_file(path, mesh)
            recorded[file_name] = len(mesh.faces)
            stored_files.record_stored_file(project_json, test_surfaces.ROLE, file_name, path)
            project_json.surface_sets[file_name] = surface_set
            if replace is not None:
                stored_files.join_test_surfaces_again(project_folder, project_json, [file_name])
            self._write_after_set_change(name, project_folder, project_json, file_name)
            return self._file_info(project_json, test_surfaces.ROLE, file_name)

    def surface_set_outline(self, name: str, file_name: str) -> GroundOutline:
        """The outline of a set drawn on the ground, for Edit outline; 404 for an unknown file, 422 for a set that was not drawn."""
        project_json = self.read_project_json(name)
        if file_name not in project_json.input_files.get(test_surfaces.ROLE, {}):
            raise ProjectError(f"There is no surface set '{file_name}'.", status_code=404)
        surface_set = project_json.surface_sets.get(file_name)
        if surface_set is None or surface_set.outline is None:
            raise ProjectError("This surface set was not drawn on the ground.", status_code=422)
        return surface_set.outline

    def rename_surface_set(self, name: str, file_name: str, set_name: str) -> InputFileInfo:
        """Show the stored test surface file *file_name* by *set_name*; the file keeps its stored name. 404 for an unknown file, 422
        for an empty name or one another set has."""
        with self.project_lock(name):
            project_json = self.read_project_json(name)
            if file_name not in project_json.input_files.get(test_surfaces.ROLE, {}):
                raise ProjectError(f"There is no surface set '{file_name}'.", status_code=404)
            surface_set = project_json.surface_sets.setdefault(file_name, SurfaceSetJson())
            surface_set.name = picked_surfaces.checked_set_name(set_name, project_json, file_name)
            self._write_after_set_change(name, self.open(name), project_json, file_name)
            return self._file_info(project_json, test_surfaces.ROLE, file_name)

    def surface_set_picks(self, name: str, file_name: str) -> list[SurfacePick]:
        """The picks of a picked set, for Edit picks; 404 for an unknown file, 422 for a set that was not picked."""
        project_json = self.read_project_json(name)
        if file_name not in project_json.input_files.get(test_surfaces.ROLE, {}):
            raise ProjectError(f"There is no surface set '{file_name}'.", status_code=404)
        surface_set = project_json.surface_sets.get(file_name)
        if surface_set is None or surface_set.picks is None:
            raise ProjectError("This surface set was not picked.", status_code=422)
        return surface_set.picks

    @staticmethod
    def rebuild_picked_sets(project_folder: Path, project_json: ProjectJson) -> list[str]:
        """Build each picked set again from its picks on the surroundings and the maximum volume as they are now, and join again the criteria and studies
        that use one that changed; the files that changed. A set none of whose picks finds a face keeps its file and counts them
        all as lost."""
        picked = {file_name: surface_set for file_name, surface_set in project_json.surface_sets.items()
                  if surface_set.picks and file_name in project_json.input_files.get(test_surfaces.ROLE, {})}
        if not picked:
            return []
        masses = picked_surfaces.load_picked_masses(project_folder, [pick for surface_set in picked.values() for pick in surface_set.picks])
        changed = []
        for file_name, surface_set in picked.items():
            mesh, lost = picked_surfaces.picked_mesh(masses, surface_set.picks)
            surface_set.picks_lost = lost
            if mesh is None:
                continue
            path = test_surfaces.stored_path(project_folder, file_name)
            picked_surfaces.write_set_file(path, mesh)
            project_json.input_files[test_surfaces.ROLE][file_name] = len(mesh.faces)
            stored_files.record_stored_file(project_json, test_surfaces.ROLE, file_name, path)
            changed.append(file_name)
        return stored_files.join_test_surfaces_again(project_folder, project_json, changed) if changed else []

    def _reply(self, name: str, role: str, project_json: ProjectJson) -> InputFilesReply:
        return InputFilesReply(
            role=role,
            files=self._file_infos(project_json, role),
            joined_bounds=self.joined_bounds(name),
            weather_location=self.weather_location(name),
            weather_latitude=self.weather_latitude(name),
            **self.site_location_fields(name, project_json),
        )

    @staticmethod
    def _write_bytes_atomically(target_path: Path, data: bytes) -> None:
        descriptor, temporary_path = tempfile.mkstemp(dir=target_path.parent, prefix=target_path.stem, suffix=".tmp")
        try:
            with os.fdopen(descriptor, "wb") as temporary_file:
                temporary_file.write(data)
            os.replace(temporary_path, target_path)
        except BaseException:
            Path(temporary_path).unlink(missing_ok=True)
            raise

    @staticmethod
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

    def _add_mesh_file(self, project_folder: Path, project_json: ProjectJson, role: str, clean_name: str, data: bytes) -> None:
        """Check an uploaded mesh, build the joined file with it, then move both into place."""
        role_folder = project_folder / INPUTS_FOLDER / role
        recorded_names = project_json.input_files.setdefault(role, {})
        stored_name = uploads.matching_stored_name(recorded_names, clean_name) or clean_name
        upload_path, uploaded_mesh = uploads.checked_upload(role_folder, clean_name, data, fix_normals=role not in OPTIONAL_MESH_ROLES)
        joined_temporary_path = None
        try:
            other_names = [recorded for recorded in recorded_names if recorded != stored_name]
            meshes_by_name = self._load_stored_meshes(project_folder, role, other_names)
            meshes_by_name[stored_name] = uploaded_mesh
            joined_temporary_path = self._write_joined_temporary_file(
                project_folder, role, self._role_meshes(project_json, role, [meshes_by_name[mesh_name] for mesh_name in sorted(meshes_by_name)]))
            os.replace(upload_path, role_folder / stored_name)
            self._replace_joined_file(project_folder, role, joined_temporary_path)
        finally:
            upload_path.unlink(missing_ok=True)
            if joined_temporary_path is not None:
                joined_temporary_path.unlink(missing_ok=True)
        recorded_names[stored_name] = len(uploaded_mesh.faces)
        stored_files.record_stored_file(project_json, role, stored_name, role_folder / stored_name)

    @staticmethod
    def _role_meshes(project_json: ProjectJson, role: str, file_meshes: list[trimesh.Trimesh]) -> list[trimesh.Trimesh]:
        """What the joined file of a mesh role is built from: its files' meshes and, for the context, the drawn blocks' volumes
        (context_blocks.py). Every path that builds a joined file goes through here, so none can leave the blocks out."""
        if role != "context" or not project_json.context_blocks:
            return file_meshes
        return [*file_meshes, *context_blocks.block_meshes(project_json.context_blocks)]

    @staticmethod
    def _load_stored_meshes(project_folder: Path, role: str, file_names: list[str]) -> dict[str, trimesh.Trimesh]:
        """The meshes of recorded files by file name, in name order, or ProjectError when one cannot be read.

        Context and terrain keep their faces as stored (nothing reads their orientation; fixing it is slow on large
        meshes)."""
        meshes = {}
        for file_name in sorted(file_names):
            try:
                meshes[file_name] = load_mesh(str(project_folder / INPUTS_FOLDER / role / file_name),
                                              fix_normals=role not in OPTIONAL_MESH_ROLES)
            except InputError as error:
                raise ProjectError(f"The {role} file '{file_name}' cannot be read, so the joined file was not rebuilt: {error}",
                                   status_code=422) from error
        return meshes

    @staticmethod
    def _write_joined_temporary_file(project_folder: Path, role: str, meshes: list[trimesh.Trimesh]) -> Path | None:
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

    @staticmethod
    def _replace_joined_file(project_folder: Path, role: str, joined_temporary_path: Path | None) -> None:
        """Move the new joined file into place, or remove the joined file when the role has no mesh left."""
        joined_path = project_folder / JOINED_FOLDER / f"{role}.ply"
        if joined_temporary_path is None:
            joined_path.unlink(missing_ok=True)
        else:
            os.replace(joined_temporary_path, joined_path)

    @staticmethod
    def _modified(project_folder: Path) -> str:
        file_paths = [project_folder / PROJECT_JSON_FILE_NAME, project_folder / CONFIG_FILE_NAME]
        return _utc_iso(max(path.stat().st_mtime for path in file_paths if path.is_file()))

    @classmethod
    def _mode(cls, project_folder: Path, project_json: ProjectJson) -> str:
        """The mode of the project's first criterion that is on (the first one when none is); "" without a config.yaml or one that
        sets no mode (a hand edit)."""
        config_path = project_folder / CONFIG_FILE_NAME
        if not config_path.is_file():
            return ""
        stored_config = cls._parse_config_file(config_path, project_folder.name)
        if "criteria" in stored_config:
            first = (active_criteria(project_json.criteria) or project_json.criteria)[:1]
            return str(first[0].settings.get("mode", "")) if first else ""
        return ""

    @staticmethod
    def _parse_config_file(config_path: Path, name: str) -> dict:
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
