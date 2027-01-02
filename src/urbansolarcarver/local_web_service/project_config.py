"""Settings of a project: those of each criterion, the shared ones, config.yaml.

project.json holds the settings of each criterion. config.yaml holds the shared
settings, such as the voxel size. All criteria use these. After each change
config.yaml is written again with both, so that `usc run` can read it.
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

# Settings that the service sets itself. Values from the browser are dropped.
# These are all paths, the compute device, and what the service derives from
# other parts of project.json: the outlines of the drawn sites, the regions or
# targets of a Views criterion, and the distant features that block sun and sky.
SERVICE_OWNED_SETTINGS = ("max_volume_path", "test_surface_path", "context_path", "terrain_path", "epw_path", "out_dir", "device",
                          "simulated_weights_path", "kept_volume_path", "development_sites", "view_regions", "view_targets",
                          "sky_obstacles")
# Settings that the service never stores. The engine uses its default, for
# `grid_step` half the voxel size. A value from an older version is dropped.
SETTINGS_LEFT_TO_THE_ENGINE = ("grid_step",)
# Key in a save of the shared settings that is no setting of the engine. It says
# where the typed time zone came from (see `TimeZoneOrigin`) and is stored in
# project.json.
TIME_ZONE_ORIGIN = "time_zone_origin"
# Key that a page of an older version sends instead, until it is loaded again.
# True means "estimated". False is ignored.
OLDER_TIME_ZONE_MARK = "time_zone_estimated"
TIME_ZONE_MARKS = (TIME_ZONE_ORIGIN, OLDER_TIME_ZONE_MARK)


class GridOverBudget(ConfigError):
    """Error for a voxel grid that is too large for a run.

    Attributes
    ----------
    grid_plan : GridPlanReply
        The refused grid. The app calculates from it the smallest voxel size
        that is possible.
    """

    def __init__(self, message: str, errors, grid_plan: GridPlanReply):
        super().__init__(message, errors)
        self.grid_plan = grid_plan


class CriterionConfigError(ConfigError):
    """Error in the settings of one criterion.

    Attributes
    ----------
    criterion : str
        Id of the criterion, so that the app can show the error there.
    """

    def __init__(self, error: ConfigError, criterion: str):
        super().__init__(str(error), error.errors)
        self.criterion = criterion


@contextlib.contextmanager
def naming_criterion(criterion_id: str):
    """Add the id of a criterion to each `ConfigError` in the block.

    The error is raised again as `CriterionConfigError`. An error that already
    names a criterion stays as it is.
    """
    try:
        yield
    except CriterionConfigError:
        raise
    except ConfigError as error:
        raise CriterionConfigError(error, criterion_id) from error


def _validated_field(key: str, value):
    """Check one setting on its own and return the value that the engine reads.

    Raises
    ------
    ConfigError
        If the value is not valid.
    """
    try:
        field = UserConfig.model_fields[key]
        annotation = Annotated[(field.annotation, *field.metadata)] if field.metadata else field.annotation  # With its limits
        return TypeAdapter(annotation).validate_python(value)
    except ValidationError as error:
        message = config_field_errors(error)[0].message
        raise ConfigError(f"{key}: {message}", [ConfigFieldError(key, message)]) from error


def read_stored_config(store: ProjectStore, name: str, criterion_id: str | None = None, *, for_engine: bool = True) -> dict:
    """Return the settings of one criterion together with the shared ones.

    The result has the form of a config with one criterion, with its paths and
    the device. `SETTINGS_LEFT_TO_THE_ENGINE` are missing. If config.yaml has no
    list of criteria, for example after a wrong edit by hand, only its content
    is returned.

    Parameters
    ----------
    criterion_id : str, optional
        By default the first criterion.
    for_engine : bool
        True for the settings that config.yaml gives to the engine (see
        `engine_settings`). False for those in project.json.

    Raises
    ------
    ProjectError
        With status 404 if there is no such project or criterion. With 422 if
        config.yaml is missing, or if one of the two files cannot be read.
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
    """Return the settings of one criterion and the shared ones for the browser.

    `SERVICE_OWNED_SETTINGS` are missing. By default the first criterion is
    used.
    """
    return _without_service_owned(read_stored_config(store, name, criterion_id, for_engine=False))


def config_from_settings(store: ProjectStore, name: str, settings: dict, looks_at: str = "features") -> UserConfig:
    """Check stored settings and return them as a config of the engine.

    Relative paths start at the folder of the project.

    Parameters
    ----------
    looks_at : {'features', 'targets'}
        What a Views criterion looks at.

    Raises
    ------
    ConfigError
        If the settings are not valid. A Views criterion with nothing to look at
        is refused here, before the engine checks it. The error of the engine
        would name no setting that the app shows.
    """
    view_features.refuse_views_without_regions(settings, looks_at)
    return build_config(settings, base_folder=store.open(name))


def load_project_config(store: ProjectStore, name: str, criterion_id: str | None = None) -> UserConfig:
    """Return the stored settings of one criterion as a config of the engine.

    By default the first criterion is used. A Views criterion with nothing to
    look at gets the starting region of its mode. Its other settings, such as
    the voxel size, can then still be read. `config_from_settings` refuses such
    a criterion when a run starts.

    Raises
    ------
    ConfigError
        If the settings are not valid.
    ProjectError
        See `read_stored_config`.
    """
    settings = read_stored_config(store, name, criterion_id)
    if view_features.lacks_view_regions(settings):
        settings = {**settings, "view_regions": MODES[view_features.VIEW_MODE].starting_values["view_regions"]}
    return config_from_settings(store, name, settings)


def write_config_from_values(store: ProjectStore, name: str, values: dict, criterion_id: str | None = None) -> ConfigReply:
    """Check settings from the browser and store them.

    The shared settings in `values` replace all stored ones in config.yaml. A
    shared setting that is missing goes back to its default. The other settings
    are stored with the criterion in project.json. If one of these is missing,
    it gets the starting value of the mode.

    Parameters
    ----------
    criterion_id : str, optional
        Not needed if there is only one criterion. If there is none, the first
        criterion is added.

    Returns
    -------
    ConfigReply
        Stored settings and the voxel grid that they give.

    Raises
    ------
    ConfigError
        If the settings are not valid, alone or together with the other
        criteria.
    GridOverBudget
        If the voxel grid is too large. This is checked only if there is a
        maximum volume.
    ProjectError
        If there is no such project or criterion (status 404), or if
        `criterion_id` is missing for several criteria (422).

    Notes
    -----
    Nothing is stored after an error.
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
        # Store only the settings that were given. Otherwise the engine would
        # warn at each load about settings that the mode does not use.
        stored_config = {**config.model_dump(mode="json", exclude_unset=True), **service_paths}
        shared, criterion_settings = split_settings(_without_service_owned(stored_config))
        if entry is None:
            entry = append_criterion(project_json, criterion_settings)
        else:
            set_criterion_settings(entry, criterion_settings)
        write_chain(store, name, project_folder, project_json, shared)
        return ConfigReply(settings={**shared, **entry.settings}, grid_plan=grid_plan)


def write_shared_settings(store: ProjectStore, name: str, values: dict) -> ConfigReply:
    """Check settings that all criteria share and store them.

    Shared settings that are not given stay. The new values are checked together
    with each criterion that is not bypassed, or with all if all are bypassed.

    Parameters
    ----------
    values : dict
        Shared settings by name. None for `latitude`, `longitude` or `time_zone`
        removes the setting. Without these three, the location comes from the
        weather file. `TIME_ZONE_ORIGIN` can be given too. If the project has no
        typed location after the save, its default "typed" is stored instead.

    Returns
    -------
    ConfigReply
        All shared settings as stored, and the voxel grid that they give.

    Raises
    ------
    ConfigError
        If a setting belongs to one criterion, or if the origin of the time zone
        is unknown. Also if a value is not valid and no checked criterion reads
        it, for example `rays_per_patch` with only Sun hours criteria.
    CriterionConfigError
        If a criterion is not valid with the new values.
    GridOverBudget
        If the voxel grid is too large.
    ProjectError
        If there is no such project (status 404) or it has no criteria (422).

    Notes
    -----
    Nothing is stored after an error.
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
            with naming_criterion(criterion.id):
                configs.append(_config_from_browser_values(store, project_folder, {**shared, **criterion.settings}, criterion.id,
                                                           picked_view_settings(criterion, project_json))[0])
        grid_plan = _plan_and_check_grid(store, name, configs[0])
        # Store the values as the engine reads them, for example 2.0 for "2".
        shared_values = shared
        shared = split_settings(_without_service_owned(configs[0].model_dump(mode="json", exclude_unset=True)))[0]
        # Only some modes read these settings. Take the value from a criterion
        # that reads it. If there is none, check the value on its own.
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
    """Return the criterion that settings belong to.

    Returns
    -------
    CriterionEntry or None
        None if the project has no criteria yet.

    Raises
    ------
    ProjectError
        If there is no such criterion (status 404), or if `criterion_id` is None
        with several criteria (422).
    """
    if criterion_id is None and len(project_json.criteria) > 1:
        raise ProjectError("No criterion was given for these settings.", status_code=422)
    if criterion_id is None and not project_json.criteria:
        return None
    return find_criterion(project_json, criterion_id)


def _config_from_browser_values(store: ProjectStore, project_folder: Path, values: dict, criterion_id: str,
                                picked: dict | None = None) -> tuple[UserConfig, dict]:
    """Check settings from the browser and return them as an engine config.

    Missing settings get the starting value of the mode. The paths and the
    device come from the service.

    Parameters
    ----------
    criterion_id : str
        Criterion whose joined test surfaces are used.
    picked : dict, optional
        What a Views criterion looks at (see `picked_view_settings`). If this is
        empty, the criterion is checked with the starting region of its mode.
        The region is not stored.

    Returns
    -------
    config : UserConfig
    service_paths : dict
        The paths in it, relative to the project folder.

    Raises
    ------
    ConfigError
        If the settings are not valid.
    """
    browser_values = _without_location_set_to_none(
        {key: value for key, value in values.items()
         if key not in SERVICE_OWNED_SETTINGS and key not in SETTINGS_LEFT_TO_THE_ENGINE and key not in TIME_ZONE_MARKS})
    # Leave out shared settings that the mode does not read. The engine would
    # warn about them.
    spec = mode_spec(values.get("mode"))
    if spec is not None:
        browser_values = {key: value for key, value in browser_values.items()
                          if key not in LIFTED_TO_SHARED or key in spec.extra_params}
    service_paths = {**_service_paths_for_mode(values.get("mode")), **_optional_service_paths(project_folder),
                     "test_surface_path": joined_test_surfaces_path(criterion_id)}
    picked = dict(picked or {})
    # A criterion has regions or targets, never both.
    if picked.get("view_targets"):
        picked["view_regions"] = None
    config = build_config_from_mode_starting_values(
        {**browser_values, **picked, **service_paths, "device": store.device}, base_folder=project_folder)
    return config, service_paths


def validated_criterion_settings(store: ProjectStore, project_folder: Path, name: str, values: dict, criterion_id: str,
                                 picked: dict | None = None) -> dict:
    """Check the settings of one criterion and return them as they are stored.

    Missing settings get the starting value of the mode. The check uses the
    stored shared settings. Shared settings in `values` are ignored.

    Parameters
    ----------
    picked : dict, optional
        See `_config_from_browser_values`.

    Raises
    ------
    ConfigError
        If the settings are not valid.
    """
    _shared_in_values, criterion_values = split_settings(values)
    config, _service_paths = _config_from_browser_values(
        store, project_folder, {**stored_shared_settings(project_folder, name), **criterion_values}, criterion_id, picked)
    return split_settings(_without_service_owned(config.model_dump(mode="json", exclude_unset=True)))[1]


def stored_shared_settings(project_folder: Path, name: str) -> dict:
    """Return the shared settings in the config.yaml of a project.

    `SERVICE_OWNED_SETTINGS` are missing. The result is empty if there is no
    file or if it is not valid YAML.

    Raises
    ------
    ProjectError
        If the file cannot be read or is not in UTF-8 (status 422).
    """
    config_path = project_folder / CONFIG_FILE_NAME
    if not config_path.is_file():
        return {}
    return _shared_settings_of(read_config_file(config_path, name))


def _shared_settings_of(stored_config: dict) -> dict:
    """Return the shared settings in the content of a config.yaml."""
    return split_settings(_without_service_owned(
        {key: value for key, value in lifted_from_config(stored_config).items() if key not in SETTINGS_LEFT_TO_THE_ENGINE}))[0]


def _with_sites_plot_area(project_json: ProjectJson, settings: dict) -> dict:
    """Return settings with the area and the outlines of the drawn sites.

    This applies if the maximum volume comes from drawn sites. Massing uses the
    area for the floor area ratio (FAR) and the site coverage. It uses the
    outlines for rules per site.

    If the maximum volume comes from mesh files, a plot area that came from the
    sites is removed. Massing then uses its default, the footprint of the
    maximum volume.
    """
    if uses_sites(project_json) and project_json.sites:
        return {**settings, "plot_area": sites_plot_area(project_json), "development_sites": development_sites(project_json)}
    plot_area = settings.get("plot_area")
    if project_json.sites and isinstance(plot_area, (int, float)) and math.isclose(plot_area, sites_plot_area(project_json), abs_tol=1e-6, rel_tol=1e-9):
        # This is the area of the sites. The tolerance allows for rounding in
        # config.yaml. The same number typed by the user cannot be told apart
        # and is removed too.
        return {key: value for key, value in settings.items() if key != "plot_area"}
    return settings


def _chain_config_document(store: ProjectStore, project_folder: Path, project_json: ProjectJson, shared: dict) -> dict:
    shared = _with_sites_plot_area(project_json, shared)
    return chain_config_document({**shared, "device": store.device}, project_json.criteria, project_folder, project_json)


def _chain_config_text(store: ProjectStore, project_folder: Path, project_json: ProjectJson, shared: dict) -> str:
    return chain_config_text(_chain_config_document(store, project_folder, project_json, shared))


def rewrite_chain(store: ProjectStore, name: str, project_folder: Path, project_json: ProjectJson) -> None:
    """Write config.yaml and project.json after a change of the criteria.

    The shared settings stay as they are. If the present config.yaml is missing
    or is not valid YAML, they get their defaults. See `write_chain`.
    """
    write_chain(store, name, project_folder, project_json, stored_shared_settings(project_folder, name))


def write_chain(store: ProjectStore, name: str, project_folder: Path, project_json: ProjectJson, shared: dict) -> None:
    """Generate config.yaml and write it together with project.json.

    The engine first checks the new config.yaml. Bypassed criteria are not in
    this file. A Views criterion with nothing to look at is left out of the
    check, because the engine would refuse it. It is refused when a run starts.
    If no criterion is left to check, the file is written unchecked.

    Raises
    ------
    ConfigError
        If the engine refuses the file. Nothing is written then.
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
    """Load the text of a config.yaml with the engine.

    It is written to a temporary file in the folder of the project, because
    relative paths start at the folder of the file.

    Raises
    ------
    ConfigError
        If the engine refuses it.
    """
    descriptor, temporary_path = tempfile.mkstemp(dir=project_folder, prefix="config-check", suffix=".yaml")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as temporary_file:
            temporary_file.write(config_text)
        load_chain(temporary_path)
    finally:
        Path(temporary_path).unlink(missing_ok=True)


def update_optional_paths(store: ProjectStore, project_folder: Path, name: str) -> None:
    """Write config.yaml again after a change of the input files or the sites.

    The context, the terrain and the kept volume are named in it only if their
    files exist. For the weather file, `names_weather_file` decides. The area
    and the outlines of drawn sites are taken from the stored project.json. A
    caller that changes the sites must therefore write project.json first.

    The settings are not checked, because the user has not changed them. A file
    without criteria stays as it is, for example after a wrong edit by hand.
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
    """Return `SERVICE_PATHS`, without the weather file if the mode reads none.

    The engine would warn about the unused path.
    """
    if not reads_weather_file(mode):
        return {key: path for key, path in SERVICE_PATHS.items() if key != "epw_path"}
    return dict(SERVICE_PATHS)


def _optional_service_paths(project_folder: Path) -> dict:
    """Return the paths of context, terrain and kept volume if they exist."""
    return {**{key: path for key, path in OPTIONAL_SERVICE_PATHS.values() if (project_folder / path).is_file()},
            **kept_volume_service_path(project_folder)}


def _without_service_owned(stored_config: dict) -> dict:
    return {key: value for key, value in stored_config.items() if key not in SERVICE_OWNED_SETTINGS}


def _without_location_set_to_none(values: dict) -> dict:
    """Remove latitude, longitude and time zone from settings if they are None.

    None means that no location is typed. config.yaml then does not name them.
    """
    return {key: value for key, value in values.items() if not (key in LOCATION_KEYS and value is None)}


def stored_grid_plan(store: ProjectStore, name: str) -> GridPlanReply | None:
    """Return the voxel grid for the stored settings and the maximum volume.

    A grid that is too large is returned too, so that the app can report it when
    the project opens. This can happen if a larger maximum volume is added after
    the settings were saved.

    Returns
    -------
    GridPlanReply or None
        None without a maximum volume, or if the stored settings are not valid.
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
    """Return the voxel grid for a config, or None without a maximum volume.

    Raises
    ------
    GridOverBudget
        If the grid is too large.
    """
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
    """Return the duration of the last preprocessing and its number of voxels.

    The duration in seconds is the sum over the criteria that are not bypassed.
    Both are None unless the results of all these criteria give both numbers.
    """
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
    """Turn typed view regions into distant features and store the project.

    A typed view region is an outline that the user entered as bearings and
    altitudes. Only projects from the development branch of the Views mode have
    them, in their criteria. Nothing is written for other projects.
    """
    if view_features.features_from_typed_regions(project_json):
        store.write_project_json(name, project_json)
        update_optional_paths(store, store.open(name), name)
