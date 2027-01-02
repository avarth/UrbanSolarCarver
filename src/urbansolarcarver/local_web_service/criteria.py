"""Criteria of a project: names, colours, settings and the text of config.yaml.

project.json holds the criteria. config.yaml is generated from them and from the
shared settings, in the format that chain_config.py reads. `usc run` can
therefore carve the project too. The service does not read the settings of a
criterion back from config.yaml, apart from those in `LIFTED_TO_SHARED`.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from ..settings.chain_config import CRITERION_KEYS
from ..settings.mode_registry import MODE_LABELS, mode_spec
from ..settings.pydantic_schemas import REMOVED_SETTINGS
from .api_models import COLOUR_PATTERN, CriterionEntry, ProjectJson
from .picked_surfaces import shown_name
from .project_names import ProjectError
from .view_features import VIEW_MODE, regions_of_picks, sky_obstacles_of

# Colours of criteria and studies, in the order in which they are given out.
# None is grey, because the context is grey.
CRITERION_COLOURS = ("#7F77DD", "#D85A30", "#1D9E75", "#D4537E", "#BA7517", "#378ADD", "#639922", "#8B2F3C")
CONFIG_COMMENT = "# Written by the UrbanSolarCarver app from project.json; change settings in the app."
# Keys that the service sets itself. They are dropped from the settings that the
# browser sends.
NOT_FROM_THE_BROWSER = ("name", "id")

# Settings that belong to one criterion. They include settings that no longer
# exist in the engine, because a project of an older version can still have
# them. The engine then refuses them and says what to use instead.
CRITERION_SETTINGS = CRITERION_KEYS | REMOVED_SETTINGS.keys()

# Paths in config.yaml, relative to the folder of the project. The weather file
# is not always named (see `names_weather_file`).
SERVICE_PATHS = {
    "max_volume_path": "inputs/joined/max_volume.ply",
    "epw_path": "inputs/weather.epw",
    "out_dir": "run",
}
# Settings of a typed location. Either all three are set or none.
LOCATION_KEYS = ("latitude", "longitude", "time_zone")
# Setting and path of each optional mesh. config.yaml names it only if the file
# exists.
OPTIONAL_SERVICE_PATHS = {
    "context": ("context_path", "inputs/joined/context.ply"),
    "terrain": ("terrain_path", "inputs/joined/terrain.ply"),
}
# The kept volume is the space below the base heights. It is never carved. The
# digest in the file name is a code made from the content, so a changed volume
# has a new path in config.yaml. Thresholding is then out of date. Preprocessing
# is not.
KEPT_VOLUME_PATH = "inputs/joined/kept_volume_{digest}.ply"
KEPT_VOLUME_GLOB = "kept_volume_*.ply"
JOINED_TEST_SURFACES_PATH = "inputs/joined/test_surfaces_{id}.ply"
# Stored file of a surface set that is a view target. The folder is
# `test_surfaces.STORED_FOLDER`. It cannot be imported, because test_surfaces.py
# imports this file.
VIEW_TARGET_PATH = "inputs/test_surfaces/{file_name}"
WEIGHTS_PATH = "inputs/typical_building/weights.json"
TEST_SURFACES_ROLE = "test_surfaces"
# Folder in run/ with one folder of results for each criterion.
# api_core/chain.py has the same name for the results of `usc run`. It is not
# imported here, because it loads torch.
CRITERIA_FOLDER = "criteria"
# Settings that the weights of the typical building replace. The engine would
# warn if both were given.
BALANCE_POINT_KEYS = ("balance_temperature", "balance_offset")

COPY_SUFFIX = re.compile(r" copy(?: (\d+))?$")


def copy_name(name: str, taken: list[str]) -> str:
    """Return a name for a copy that is not taken yet.

    Copies of "Roofs" are "Roofs copy", "Roofs copy 2" and so on. A copy of
    "Roofs copy" is "Roofs copy 2" as well.
    """
    base = COPY_SUFFIX.sub("", name) or name
    candidate, number = f"{base} copy", 1
    while candidate in taken:
        number += 1
        candidate = f"{base} copy {number}"
    return candidate


def free_colour(colours_in_use: list[str]) -> str:
    """Return a colour for a new criterion or study.

    It is the first colour of the palette that is not in `colours_in_use`. If
    all are in use, it is the first of those with the fewest uses.
    """
    in_use = [colour.upper() for colour in colours_in_use]
    return min(CRITERION_COLOURS, key=lambda colour: (in_use.count(colour.upper()), CRITERION_COLOURS.index(colour)))


def active_criteria(criteria: list[CriterionEntry]) -> list[CriterionEntry]:
    """Return the criteria that are not bypassed, in carving order."""
    return [criterion for criterion in criteria if not criterion.bypassed]


def criterion_run_folder(run_folder: Path, criterion_id: str, stage: str | None = None) -> Path:
    """Return the folder with the results of a criterion or a stage of it."""
    folder = Path(run_folder) / CRITERIA_FOLDER / criterion_id
    return folder if stage is None else folder / stage


def joined_test_surfaces_path(criterion_id: str) -> str:
    """Return the path of the joined test surfaces of a criterion.

    It is relative to the folder of the project.
    """
    return JOINED_TEST_SURFACES_PATH.format(id=criterion_id)


def reads_weather_file(mode) -> bool:
    """Return whether a mode reads the weather file.

    True for an unknown mode, so that the engine reports the error.
    """
    mode_settings = mode_spec(mode)
    return mode_settings is None or mode_settings.needs_epw


def reads_sun_positions_only(mode) -> bool:
    """Return whether a mode reads only the location from the weather file.

    A typed location can then replace the file.
    """
    mode_settings = mode_spec(mode)
    return mode_settings is not None and mode_settings.sun_position_only


def has_typed_location(settings: Mapping[str, Any]) -> bool:
    """Return whether latitude, longitude and time zone are all set."""
    return all(settings.get(key) is not None for key in LOCATION_KEYS)


def names_weather_file(mode, location_without_weather_file: bool) -> bool:
    """Return whether a criterion gets the path of the weather file.

    Parameters
    ----------
    location_without_weather_file : bool
        Whether the project has a typed location but no weather file. A mode
        that reads only the location then gets no path, because the engine would
        refuse the path of a missing file.
    """
    if not reads_weather_file(mode):
        return False
    return not (location_without_weather_file and reads_sun_positions_only(mode))


def uses_typical_building(entry: CriterionEntry) -> bool:
    """Return whether the typical building gives the weight of each hour.

    `TypicalBuildingEntry` explains this weight. Only Solar heating (mode
    `benefit`) offers the choice.
    """
    return entry.energy_weighted and entry.settings.get("mode") == "benefit"


# Settings that belonged to one criterion in older versions and are shared now:
# `rays_per_patch` since 2026-11-09, the other two since 2026-12-19. An older
# project can still have them in its criteria. All criteria then get the value
# of the first one that is not bypassed. If that criterion has no value, all get
# the default, even if another one has a value.
LIFTED_TO_SHARED = ("rays_per_patch", "person_height_m", "standing_max_slope_deg")


def criterion_own(settings: Mapping[str, Any]) -> dict:
    """Return the settings of a criterion without `LIFTED_TO_SHARED`."""
    return {key: value for key, value in settings.items() if key not in LIFTED_TO_SHARED}


def with_lifted_settings(shared: Mapping[str, Any], criteria: list[CriterionEntry]) -> dict:
    """Add missing `LIFTED_TO_SHARED` to shared settings and return the result.

    They come from the first criterion that is not bypassed. If all are
    bypassed, they come from the first one. A setting that this criterion lacks
    stays missing.
    """
    lifted = dict(shared)
    source = (active_criteria(criteria) or criteria)[:1]
    for key in LIFTED_TO_SHARED:
        if key not in lifted and source and key in source[0].settings:
            lifted[key] = source[0].settings[key]
    return lifted


def lifted_from_config(stored_config: Mapping[str, Any]) -> dict:
    """Return the top level of config.yaml, with `LIFTED_TO_SHARED` added.

    The top level holds the shared settings, the paths and the device. In a file
    of an older version, `LIFTED_TO_SHARED` are in the entries of the criteria.
    The first entry then gives the values, even while its criterion is being
    deleted. A setting that the first entry lacks stays missing.
    """
    top = {key: value for key, value in stored_config.items() if key != "criteria"}
    entries = stored_config.get("criteria")
    first = entries[0] if isinstance(entries, list) and entries and isinstance(entries[0], Mapping) else {}
    for key in LIFTED_TO_SHARED:
        if key not in top and key in first:
            top[key] = first[key]
    return top


def view_targets_of_picks(project_json: ProjectJson, file_names: Sequence[str]) -> list[dict]:
    """Return surface sets as the setting `view_targets` of the engine.

    Each target has the name that the app shows and the path of its file. Files
    that are no longer in the project are left out. The engine needs a different
    name for each target. If two sets have the same name, the second gets its
    file name.
    """
    stored = project_json.input_files.get(TEST_SURFACES_ROLE, {})
    targets: list[dict] = []
    taken: set[str] = set()
    for file_name in file_names:
        if file_name not in stored:
            continue
        target_name = shown_name(file_name, project_json.surface_sets.get(file_name))
        if target_name in taken:
            target_name = file_name
        taken.add(target_name)
        targets.append({"name": target_name, "path": VIEW_TARGET_PATH.format(file_name=file_name)})
    return targets


def looks_at_targets(entry: CriterionEntry) -> bool:
    """Return whether this is a Views criterion that looks at targets."""
    return entry.settings.get("mode") == VIEW_MODE and entry.view_look_at == "targets"


def written_view_target_files(project_json: ProjectJson, criterion_id: str) -> list[str] | None:
    """Return the file names of the view targets in config.yaml for a criterion.

    None if there is no such criterion or it does not look at targets.
    """
    entry = next((criterion for criterion in project_json.criteria if criterion.id == criterion_id), None)
    if entry is None or not looks_at_targets(entry):
        return None
    stored = project_json.input_files.get(TEST_SURFACES_ROLE, {})
    return [file_name for file_name in entry.view_target_files if file_name in stored]


def picked_view_settings(entry: CriterionEntry | None, project_json: ProjectJson | None, mode=None) -> dict:
    """Return what a Views criterion looks at, as a setting of the engine.

    This is `view_regions` for distant features and `view_targets` for surface
    sets. The result is empty for other modes, or if nothing is chosen. A
    feature that has no painted squares does not count.

    Parameters
    ----------
    mode : str, optional
        By default the mode of the criterion.
    """
    if entry is None or project_json is None or (entry.settings.get("mode") if mode is None else mode) != VIEW_MODE:
        return {}
    if entry.view_look_at == "targets":
        targets = view_targets_of_picks(project_json, entry.view_target_files)
        return {"view_targets": targets} if targets else {}
    regions = regions_of_picks(list(project_json.view_features), entry.view_feature_ids)[0]
    return {"view_regions": regions} if regions else {}


def engine_settings(entry: CriterionEntry, project_json: ProjectJson | None = None) -> dict:
    """Return the settings of a criterion that config.yaml gives to the engine.

    They differ from the stored settings in these points:

    - `LIFTED_TO_SHARED` are missing.
    - The weights of the typical building replace the balance temperature and
      its offset, if the criterion uses them. The stored settings keep both, so
      that the user can switch back.
    - A Views criterion gets what it looks at (see `picked_view_settings`).
    """
    settings = criterion_own(entry.settings)
    if uses_typical_building(entry):
        settings = {key: value for key, value in settings.items() if key not in BALANCE_POINT_KEYS}
        settings["simulated_weights_path"] = WEIGHTS_PATH
    if entry.settings.get("mode") == VIEW_MODE:
        settings = {key: value for key, value in settings.items() if key not in ("view_regions", "view_targets")}
        settings.update(picked_view_settings(entry, project_json))
    return settings


def mode_label(mode) -> str:
    """Return the name of a mode in the app.

    An unknown mode keeps its name.
    """
    return MODE_LABELS.get(str(mode), str(mode))


def default_criterion_name(mode, test_surface_files) -> str:
    """Return the automatic name of a criterion from its mode and surface sets.

    Examples are "Daylight on windows" and "Daylight on roofs and windows". From
    three sets on, only their number is given: "Daylight on 3 surface sets". A
    set is named by its file name without the extension, not by its name in the
    app.
    """
    mode_name = mode_label(mode)
    names = [Path(file_name).stem for file_name in test_surface_files]
    if not names:
        return mode_name
    if len(names) > 2:
        return f"{mode_name} on {len(names)} surface sets"
    return f"{mode_name} on {' and '.join(names)}"


def checked_criterion_name(name: str) -> str:
    """Return a name without spaces at its ends.

    Raises
    ------
    ProjectError
        If nothing is left (status 422).
    """
    if not name.strip():
        raise ProjectError("A criterion needs a name.", status_code=422)
    return name.strip()


def checked_colour(colour: str) -> str:
    """Return the colour if it has the form "#RRGGBB".

    Raises
    ------
    ProjectError
        If it does not (status 422).
    """
    if COLOUR_PATTERN.fullmatch(colour) is None:
        raise ProjectError(f"'{colour}' is not a colour: use #RRGGBB.", status_code=422)
    return colour


def find_criterion(project_json: ProjectJson, criterion_id: str | None) -> CriterionEntry:
    """Return the criterion with an id, or the first one for None.

    Raises
    ------
    ProjectError
        If there is none (status 404).
    """
    if criterion_id is None and project_json.criteria:
        return project_json.criteria[0]
    for criterion in project_json.criteria:
        if criterion.id == criterion_id:
            return criterion
    raise ProjectError(f"There is no criterion '{criterion_id}'.", status_code=404)


def append_criterion(project_json: ProjectJson, settings: dict, criterion_name: str | None = None) -> CriterionEntry:
    """Add a criterion at the end of the list in `project_json`.

    It gets the next id and a colour from `free_colour`. Without
    `criterion_name`, it is named after its mode.

    Raises
    ------
    ProjectError
        If `criterion_name` is empty or has only spaces (status 422).
    """
    number = project_json.next_criterion_id
    entry = CriterionEntry(
        id=str(number), name=default_criterion_name(settings.get("mode"), []) if criterion_name is None else checked_criterion_name(criterion_name),
        named_by_user=criterion_name is not None, colour=free_colour([criterion.colour for criterion in project_json.criteria]), settings=settings)
    project_json.criteria.append(entry)
    project_json.next_criterion_id = number + 1
    return entry


def set_criterion_settings(entry: CriterionEntry, settings: dict) -> None:
    """Replace the settings of a criterion.

    An automatic name changes with the mode.
    """
    old_mode = entry.settings.get("mode")
    entry.settings = settings
    if not entry.named_by_user and settings.get("mode") != old_mode:
        entry.name = default_criterion_name(settings.get("mode"), entry.test_surface_files)


def flat_settings(shared_and_paths: dict, entry: CriterionEntry | None, for_engine: bool = True,
                  project_json: ProjectJson | None = None, has_weather_file: bool = True) -> dict:
    """Return the shared settings and those of one criterion in one dict.

    Parameters
    ----------
    shared_and_paths : dict
        Top level of config.yaml.
    entry : CriterionEntry or None
        If None, only the top level is returned.
    for_engine : bool
        If True, the result has the values that config.yaml gives to the engine
        (see `engine_settings`). Shared settings that the mode does not read are
        left out, because the engine would warn about them. If False, it has the
        stored settings and all shared ones. Project settings in the app shows
        these for every mode.
    project_json : ProjectJson, optional
        Needed for what a Views criterion looks at.
    has_weather_file : bool
        Whether the project has a weather file (see `names_weather_file`).
    """
    flat = dict(shared_and_paths)
    if entry is not None:
        flat.update(engine_settings(entry, project_json) if for_engine else criterion_own(entry.settings))
        flat["test_surface_path"] = joined_test_surfaces_path(entry.id)
        location_without_weather_file = has_typed_location(flat) and not has_weather_file
        if names_weather_file(entry.settings.get("mode"), location_without_weather_file):
            flat.setdefault("epw_path", SERVICE_PATHS["epw_path"])
        else:
            flat.pop("epw_path", None)
        spec = mode_spec(entry.settings.get("mode"))
        if spec is not None and for_engine:
            for key in LIFTED_TO_SHARED:
                if key not in spec.extra_params:
                    flat.pop(key, None)
    return flat


def split_settings(values: Mapping[str, Any]) -> tuple[dict, dict]:
    """Split settings into the shared ones and those of a criterion.

    `name` and `id` are dropped.

    Returns
    -------
    shared, criterion : dict
    """
    shared, criterion = {}, {}
    for key, value in values.items():
        if key in NOT_FROM_THE_BROWSER:
            continue
        (criterion if key in CRITERION_SETTINGS else shared)[key] = value
    return shared, criterion


def kept_volume_service_path(project_folder: Path) -> dict:
    """Return the setting `kept_volume_path` of a project.

    Empty if the project has no kept volume.
    """
    found = sorted((project_folder / "inputs" / "joined").glob(KEPT_VOLUME_GLOB))
    return {"kept_volume_path": found[0].relative_to(project_folder).as_posix()} if found else {}


def chain_config_document(shared: dict, criteria: list[CriterionEntry], project_folder: Path,
                          project_json: ProjectJson | None = None) -> dict:
    """Return the content of config.yaml.

    The paths and the shared settings stand at the top. The criteria that are
    not bypassed follow, each with its id, name, settings and joined test
    surfaces.

    `shared` also holds the device. It must not hold a setting of a criterion,
    such as `test_surface_path`, because the engine would refuse the file. All
    other paths in `shared` are ignored, and so is `sky_obstacles`. The service
    sets the paths itself. It makes `sky_obstacles` from the distant features in
    `project_json` that block sun and sky.
    """
    features = project_json.view_features if project_json is not None else []
    active = active_criteria(criteria)
    shared = with_lifted_settings(shared, criteria)
    location_without_weather_file = has_typed_location(shared) and not (project_folder / SERVICE_PATHS["epw_path"]).is_file()
    paths = {key: path for key, path in SERVICE_PATHS.items()
             if key != "epw_path" or any(names_weather_file(criterion.settings.get("mode"), location_without_weather_file)
                                         for criterion in active)}
    paths.update({key: path for key, path in OPTIONAL_SERVICE_PATHS.values() if (project_folder / path).is_file()})
    paths.update(kept_volume_service_path(project_folder))
    path_keys = {*SERVICE_PATHS, *(key for key, _path in OPTIONAL_SERVICE_PATHS.values()), "kept_volume_path"}
    document = {**paths, **{key: value for key, value in shared.items() if key not in path_keys and key != "sky_obstacles"}}
    obstacles = sky_obstacles_of(features)
    if obstacles:
        document["sky_obstacles"] = obstacles
    document["criteria"] = [
        {"id": criterion.id, "name": criterion.name, **engine_settings(criterion, project_json),
         "test_surface_path": joined_test_surfaces_path(criterion.id)} for criterion in active]
    return document


def chain_config_text(document: dict) -> str:
    """Return the text of config.yaml.

    A comment at the top says that the app writes the file.
    """
    return f"{CONFIG_COMMENT}\n{yaml.safe_dump(document, allow_unicode=True, sort_keys=False)}"
