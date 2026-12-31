"""The settings of a project: those of each criterion, the shared ones, config.yaml.

project.json holds the settings of the criteria. config.yaml holds the shared
settings, and is written from both, so that it is a valid input for ``usc run``.
"""
from __future__ import annotations

import contextlib
import json
import math
import os
import tempfile
from pathlib import Path
from typing import Annotated, get_args

import yaml
from pydantic import TypeAdapter, ValidationError

from ..settings.chain_config import CRITERION_KEYS, load_chain
from ..errors import ConfigError, ConfigFieldError
from ..settings.grid_planning import MAX_GRID_VOXELS, VoxelGridPlan, check_voxel_grid_budget, plan_voxel_grid
from ..settings.load_config import build_config, build_config_from_mode_starting_values
from ..settings.mode_registry import MODES, mode_spec
from ..settings.pydantic_schemas import UserConfig, config_field_errors
from . import view_features
from .api_models import ConfigReply, CriterionEntry, GridPlanReply, ProjectJson, TimeZoneOrigin
from .criteria import (
    CRITERIA_FOLDER, LIFTED_TO_SHARED, LOCATION_KEYS, OPTIONAL_SERVICE_PATHS, SERVICE_PATHS, active_criteria, append_criterion,
    chain_config_document, chain_config_text, find_criterion, flat_settings, has_typed_location, joined_test_surfaces_path,
    kept_volume_service_path, lifted_from_config, picked_view_settings, reads_weather_file, set_criterion_settings, split_settings,
    with_lifted_settings,
)
from .joined_files import joined_bounds
from .projects import CONFIG_FILE_NAME, RUN_FOLDER, ProjectError, ProjectStore, read_config_file, write_bytes_atomically
from .site_input import development_sites, sites_plot_area, uses_sites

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


def _validated_field(key: str, value):
    """*value* checked as the engine's config field *key* takes it; ConfigError naming the field when it does not."""
    try:
        field = UserConfig.model_fields[key]
        annotation = Annotated[(field.annotation, *field.metadata)] if field.metadata else field.annotation     # with its bounds
        return TypeAdapter(annotation).validate_python(value)
    except ValidationError as error:
        message = config_field_errors(error)[0].message
        raise ConfigError(f"{key}: {message}", [ConfigFieldError(key, message)]) from error


def read_stored_config(store: ProjectStore, name: str, criterion_id: str | None = None, *, for_engine: bool = True) -> dict:
    """The settings of one criterion as one flat mapping, service paths and device included (the single-criterion form of
    config.yaml that the app and the stage records work with), without the settings left to the engine
    (SETTINGS_LEFT_TO_THE_ENGINE): the next save writes the file without them.

    It is the shared settings at the top of config.yaml plus the criterion's settings from project.json and its own
    test_surface_path; *criterion_id* defaults to the first criterion (404 for an unknown one). A config.yaml that is not
    a chain file (a hand edit that is not valid) is returned as it is, with no criterion.
    The criterion's settings are those config.yaml gives the engine (an energy-weighted criterion's weights file in place of
    its balance temperature, criteria.engine_settings), or with *for_engine* false those project.json stores.
    """
    with store.project_lock(name):
        project_json = store.read_project_json(name)
        stored_config = read_config_file(store.open(name) / CONFIG_FILE_NAME, name)
        if "criteria" in stored_config:
            shared_and_paths = with_lifted_settings(lifted_from_config(stored_config), project_json.criteria)
            entry = None if not project_json.criteria else find_criterion(project_json, criterion_id)
            stored_config = flat_settings(shared_and_paths, entry, for_engine, project_json,
                                          has_weather_file=store.weather_file_path(name) is not None)
        return {key: value for key, value in stored_config.items() if key not in SETTINGS_LEFT_TO_THE_ENGINE}


def read_settings(store: ProjectStore, name: str, criterion_id: str | None = None) -> dict:
    """The stored settings of a criterion (default: the first) with the shared ones, without the paths and device the service owns.
    An energy-weighted criterion keeps its balance temperature here, so the browser sends it back with its other settings."""
    return _without_service_owned(read_stored_config(store, name, criterion_id, for_engine=False))


def config_from_settings(store: ProjectStore, name: str, settings: dict, looks_at: str = "features") -> UserConfig:
    """The engine's validated config for a stored settings dict, with its paths resolved inside the project folder.

    Raises ConfigError when the settings are not valid; for a Views criterion with nothing to look at the service's own, before
    the engine's (view_features.refuse_views_without_regions): it names the setting view_features, or view_targets ("Pick at
    least one target.") when the criterion *looks_at* targets.
    """
    view_features.refuse_views_without_regions(settings, looks_at)
    return build_config(settings, base_folder=store.open(name))


def load_project_config(store: ProjectStore, name: str, criterion_id: str | None = None) -> UserConfig:
    """The stored settings of a criterion (default: the first) as the engine's validated config, with its paths resolved inside the project folder.

    A Views criterion with nothing to look at (no feature with squares picked, or no target while it looks at targets) is read
    with its mode's starting region, as a save validates it (_config_from_browser_values), so the settings it shares (the grid,
    north) can still be read; a run refuses it (config_from_settings, which the run start calls on the stored settings). One
    looking at targets that has them is read as it is: it lacks nothing.
    """
    settings = read_stored_config(store, name, criterion_id)
    if view_features.lacks_view_regions(settings):
        settings = {**settings, "view_regions": MODES[view_features.VIEW_MODE].starting_values["view_regions"]}
    return config_from_settings(store, name, settings)


def write_config_from_values(store: ProjectStore, name: str, values: dict, criterion_id: str | None = None) -> ConfigReply:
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
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        entry = _criterion_for_settings(project_json, criterion_id)
        target_id = entry.id if entry is not None else str(project_json.next_criterion_id)
        config, service_paths = _config_from_browser_values(
            store, project_folder, _with_sites_plot_area(project_json, values), target_id,
            picked_view_settings(entry, project_json, values.get("mode")))
        grid_plan = _plan_and_check_grid(store, name, config)
        # Only the settings that were given: the engine warns when a config file sets a setting the mode does not
        # use, and loading it back sets exactly the stored ones, so a full dump would warn at every load.
        stored_config = {**config.model_dump(mode="json", exclude_unset=True), **service_paths}
        shared, criterion_settings = split_settings(_without_service_owned(stored_config))
        if entry is None:
            entry = append_criterion(project_json, criterion_settings)
        else:
            set_criterion_settings(entry, criterion_settings)
        write_chain(store, name, project_folder, project_json, shared)
        return ConfigReply(settings={**shared, **entry.settings}, grid_plan=grid_plan)


def write_shared_settings(store: ProjectStore, name: str, values: dict) -> ConfigReply:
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
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        browser_values = {key: value for key, value in values.items()
                          if key not in SERVICE_OWNED_SETTINGS and key not in SETTINGS_LEFT_TO_THE_ENGINE and key not in TIME_ZONE_MARKS}
        criterion_keys = sorted(key for key in browser_values if key in CRITERION_KEYS)
        if criterion_keys:
            raise ConfigError(
                f"{', '.join(criterion_keys)}: a setting of one criterion, not shared by the criteria; save it with the criterion.",
                [ConfigFieldError(key, "A setting of one criterion, not shared by the criteria.") for key in criterion_keys])
        merged = _without_location_set_to_none({**stored_shared_settings(project_folder, name), **browser_values})
        shared = _with_sites_plot_area(project_json, merged)
        checked = active_criteria(project_json.criteria) or project_json.criteria
        if not checked:
            raise ProjectError("Add a criterion first.", status_code=422)
        configs = []
        for criterion in checked:
            with naming_criterion(criterion.id):          # the app says which criterion the shared value does not suit
                configs.append(_config_from_browser_values(store, project_folder, {**shared, **criterion.settings}, criterion.id,
                                                           picked_view_settings(criterion, project_json))[0])
        grid_plan = _plan_and_check_grid(store, name, configs[0])
        # Stored as the engine's config reads them ("2" is 2.0, "yes" is True), as write_config_from_values stores them.
        shared_values = shared
        shared = split_settings(_without_service_owned(configs[0].model_dump(mode="json", exclude_unset=True)))[0]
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
        write_chain(store, name, project_folder, project_json, shared)
        return ConfigReply(settings=shared, grid_plan=grid_plan)


def _criterion_for_settings(project_json: ProjectJson, criterion_id: str | None) -> CriterionEntry | None:
    """The criterion a settings save belongs to: the one named, the only one, None when there is none yet (a first one is made)."""
    if criterion_id is None and len(project_json.criteria) > 1:
        raise ProjectError("No criterion was given for these settings.", status_code=422)
    if criterion_id is None and not project_json.criteria:
        return None
    return find_criterion(project_json, criterion_id)


def _config_from_browser_values(store: ProjectStore, project_folder: Path, values: dict, criterion_id: str,
                                picked: dict | None = None) -> tuple[UserConfig, dict]:
    """The engine's config for settings from the browser on top of the starting values of their mode, and the service paths in it.

    Paths, device and the settings left to the engine in *values* are dropped; the service's paths (the joined test surface
    file of criterion *criterion_id* among them) and device are put in, and *picked*, what a Views criterion picks
    (criteria.picked_view_settings: its view_regions or its view_targets). With view_targets the mode's starting region is left
    out (a criterion looks at one kind); with neither a Views criterion is validated with its mode's starting region, which is
    not stored: a run refuses it (config_from_settings). ConfigError when the settings are not valid.
    """
    browser_values = _without_location_set_to_none(
        {key: value for key, value in values.items()
         if key not in SERVICE_OWNED_SETTINGS and key not in SETTINGS_LEFT_TO_THE_ENGINE and key not in TIME_ZONE_MARKS})
    # A shared mode setting the criterion's mode does not read is left out, as the chain loader does (no warning about it)
    spec = mode_spec(values.get("mode"))
    if spec is not None:
        browser_values = {key: value for key, value in browser_values.items()
                          if key not in LIFTED_TO_SHARED or key in spec.extra_params}
    service_paths = {**_service_paths_for_mode(values.get("mode")), **_optional_service_paths(project_folder),
                     "test_surface_path": joined_test_surfaces_path(criterion_id)}
    picked = dict(picked or {})
    if picked.get("view_targets"):
        picked["view_regions"] = None       # in place of the starting region
    config = build_config_from_mode_starting_values(
        {**browser_values, **picked, **service_paths, "device": store.device}, base_folder=project_folder)
    return config, service_paths


def validated_criterion_settings(store: ProjectStore, project_folder: Path, name: str, values: dict, criterion_id: str,
                                 picked: dict | None = None) -> dict:
    """The settings of a criterion that *values* make on top of the starting values of their mode, as they are stored.

    Validated together with the shared settings stored now, the service's paths and what it *picked* (the view_regions or
    view_targets of criteria.picked_view_settings); shared settings in *values* are ignored. ConfigError when they are not valid.
    """
    _shared_in_values, criterion_values = split_settings(values)
    config, _service_paths = _config_from_browser_values(
        store, project_folder, {**stored_shared_settings(project_folder, name), **criterion_values}, criterion_id, picked)
    return split_settings(_without_service_owned(config.model_dump(mode="json", exclude_unset=True)))[1]


def stored_shared_settings(project_folder: Path, name: str) -> dict:
    """The shared settings config.yaml holds now, without the service's paths and device; none when it has no file."""
    config_path = project_folder / CONFIG_FILE_NAME
    if not config_path.is_file():
        return {}
    return _shared_settings_of(read_config_file(config_path, name))


def _shared_settings_of(stored_config: dict) -> dict:
    """The shared settings in the content of a config.yaml, without the service's paths and device."""
    return split_settings(_without_service_owned(
        {key: value for key, value in lifted_from_config(stored_config).items() if key not in SETTINGS_LEFT_TO_THE_ENGINE}))[0]


def _with_sites_plot_area(project_json: ProjectJson, settings: dict) -> dict:
    """*settings* with the drawn sites' area as the plot area while the maximum volume comes from them (Develop's FAR and
    coverage are read against it), and their outlines for Develop's rules per site: before a save is validated and in every
    config.yaml written.

    Without sites in use, the plot area the sites wrote is dropped (see below), so a switch back to mesh files does not leave
    their area as a typed custom site area."""
    if uses_sites(project_json) and project_json.sites:
        return {**settings, "plot_area": sites_plot_area(project_json), "development_sites": development_sites(project_json)}
    plot_area = settings.get("plot_area")
    if project_json.sites and isinstance(plot_area, (int, float)) and math.isclose(plot_area, sites_plot_area(project_json), abs_tol=1e-6, rel_tol=1e-9):
        # The source went back to mesh files, and the stored plot area is the one the sites wrote, not a number the person
        # typed: drop it, so the setting follows its default (the footprint). A typed value that equals the sites' area to this
        # tolerance (the area is a float, written to YAML and read back) cannot be told apart and is taken as not typed.
        return {key: value for key, value in settings.items() if key != "plot_area"}
    return settings


def _chain_config_document(store: ProjectStore, project_folder: Path, project_json: ProjectJson, shared: dict) -> dict:
    shared = _with_sites_plot_area(project_json, shared)
    return chain_config_document({**shared, "device": store.device}, project_json.criteria, project_folder, project_json)


def _chain_config_text(store: ProjectStore, project_folder: Path, project_json: ProjectJson, shared: dict) -> str:
    return chain_config_text(_chain_config_document(store, project_folder, project_json, shared))


def rewrite_chain(store: ProjectStore, name: str, project_folder: Path, project_json: ProjectJson) -> None:
    """write_chain with the shared settings config.yaml holds now."""
    write_chain(store, name, project_folder, project_json, stored_shared_settings(project_folder, name))


def write_chain(store: ProjectStore, name: str, project_folder: Path, project_json: ProjectJson, shared: dict) -> None:
    """Generate config.yaml from the criteria of *project_json* and the *shared* settings, check the engine's chain loader accepts
    it, and write config.yaml and project.json. ConfigError, with nothing written, when it does not.

    A Views criterion with nothing to look at (no picked feature has a square, or it looks at targets and picks none) is left out
    of the check, as the loader refuses it and a run refuses it with its own message (config_from_settings); a chain with no other criterion on is written without the check
    (the loader wants at least one), and a run refuses it.
    """
    document = _chain_config_document(store, project_folder, project_json, shared)
    config_text = chain_config_text(document)
    checked = [criterion for criterion in document["criteria"] if not view_features.lacks_view_regions(criterion)]
    if checked:
        _check_chain_loads(project_folder, chain_config_text({**document, "criteria": checked}))
    config_path = project_folder / CONFIG_FILE_NAME
    earlier_config = config_path.read_bytes() if config_path.is_file() else None
    write_bytes_atomically(config_path, config_text.encode("utf-8"))
    try:
        store.write_project_json(name, project_json)
    except BaseException:
        if earlier_config is None:
            config_path.unlink(missing_ok=True)
        else:
            write_bytes_atomically(config_path, earlier_config)
        raise


def _check_chain_loads(project_folder: Path, config_text: str) -> None:
    """Load *config_text* with the engine's chain loader (as a file next to config.yaml, so relative paths resolve alike)."""
    descriptor, temporary_path = tempfile.mkstemp(dir=project_folder, prefix="config-check", suffix=".yaml")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as temporary_file:
            temporary_file.write(config_text)
        load_chain(temporary_path)
    finally:
        Path(temporary_path).unlink(missing_ok=True)


def update_optional_paths(store: ProjectStore, project_folder: Path, name: str) -> None:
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
        config_text = _chain_config_text(store, project_folder, store.read_project_json(name), _shared_settings_of(stored_config))
        if config_text.encode("utf-8") != config_path.read_bytes():
            write_bytes_atomically(config_path, config_text.encode("utf-8"))


def _service_paths_for_mode(mode) -> dict:
    """SERVICE_PATHS, without the weather file for a mode that does not read one (the engine warns about an unused epw_path)."""
    if not reads_weather_file(mode):
        return {key: path for key, path in SERVICE_PATHS.items() if key != "epw_path"}
    return dict(SERVICE_PATHS)


def _optional_service_paths(project_folder: Path) -> dict:
    """The paths of the optional mesh roles whose joined file exists (context_path, terrain_path)."""
    return {**{key: path for key, path in OPTIONAL_SERVICE_PATHS.values() if (project_folder / path).is_file()},
            **kept_volume_service_path(project_folder)}


def _without_service_owned(stored_config: dict) -> dict:
    return {key: value for key, value in stored_config.items() if key not in SERVICE_OWNED_SETTINGS}


def _without_location_set_to_none(values: dict) -> dict:
    """*values* without latitude, longitude or time_zone set to None: a location that is not typed is not written to config.yaml."""
    return {key: value for key, value in values.items() if not (key in LOCATION_KEYS and value is None)}


def stored_grid_plan(store: ProjectStore, name: str) -> GridPlanReply | None:
    """The grid the stored settings and the joined max volume give, None before a max volume exists.

    Planned as a save plans it, without writing anything; a grid over the budget is returned as it is (a larger
    max volume uploaded after the settings were saved can give one), so the app can say so when the project opens.
    None as well when the stored settings do not validate (a hand-edited config.yaml): the project still opens,
    and the next save reports the field.
    """
    bounds = joined_bounds(store, name)
    if bounds is None:
        return None
    try:
        config = load_project_config(store, name)
    except ConfigError:
        return None
    return _grid_plan_reply(store, plan_voxel_grid(bounds, config.voxel_size, config.margin_frac), name)


def _plan_and_check_grid(store: ProjectStore, name: str, config: UserConfig) -> GridPlanReply | None:
    """The grid plan of the joined max volume, None before one exists; GridOverBudget when it is too large."""
    bounds = joined_bounds(store, name)
    if bounds is None:
        return None
    plan = plan_voxel_grid(bounds, config.voxel_size, config.margin_frac)
    plan_reply = _grid_plan_reply(store, plan, name)
    try:
        check_voxel_grid_budget(plan)
    except ConfigError as error:
        raise GridOverBudget(str(error), error.errors, plan_reply) from error
    return plan_reply


def _grid_plan_reply(store: ProjectStore, plan: VoxelGridPlan, name: str) -> GridPlanReply:
    seconds, voxels = _last_scoring(store, name)
    return GridPlanReply(resolution=plan.resolution, voxel_size=plan.voxel_size, total_voxels=plan.total_voxels,
                         extent=plan.extent, budget_voxels=MAX_GRID_VOXELS, last_scoring_seconds=seconds, last_scoring_voxels=voxels)


def _last_scoring(store: ProjectStore, name: str) -> tuple[float | None, int | None]:
    """The scoring of the last run: the preprocessing time of the criteria that are on, summed (each criterion's diagnostics),
    and the voxels of its grid (its manifest); (None, None) unless every criterion that is on has both."""
    run_folder = store.open(name) / RUN_FOLDER / CRITERIA_FOLDER
    seconds, voxels = 0.0, None
    active = active_criteria(store.criteria(name))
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


def store_typed_regions_as_features(store: ProjectStore, name: str, project_json: ProjectJson) -> None:
    """Turn typed view regions into view features and store the project.

    Projects from the development branch of the Views mode have typed regions
    in their criteria. Nothing is written for a project without them.
    """
    if view_features.features_from_typed_regions(project_json):
        store.write_project_json(name, project_json)
        update_optional_paths(store, store.open(name), name)
