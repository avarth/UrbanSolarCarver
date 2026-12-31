"""The criteria of a project: palette, default names, the split of mixed settings, and the generated config.yaml.

project.json keeps the criteria (``CriterionEntry``); config.yaml is generated from them and from the shared settings
as the engine's chain file (``criteria:`` form, see ``chain_config.py``), so the project folder is a valid input for
``usc run``. The service never reads criterion settings back from config.yaml, it writes the file again after every change.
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

# Colours of the criteria in the 3D view, given in order to the criteria of a project and cycling after the eighth. None is grey,
# which the context is (the eighth was #888780 until 2026-11-13; a criterion keeps the colour it was given).
CRITERION_COLOURS = ("#7F77DD", "#D85A30", "#1D9E75", "#D4537E", "#BA7517", "#378ADD", "#639922", "#8B2F3C")
CONFIG_COMMENT = "# Written by the UrbanSolarCarver app from project.json; change settings in the app."
# The name and id of a criterion are the service's: the browser never sets them through settings.
NOT_FROM_THE_BROWSER = ("name", "id")

# The settings of a criterion: the engine's, and those it removed, which a project of an earlier version may still carry. Such a one
# stays with its criterion, so that a save or a run of it reaches the engine, which refuses it with what to use instead.
CRITERION_SETTINGS = CRITERION_KEYS | REMOVED_SETTINGS.keys()

# The paths the service sets in config.yaml, relative to the project folder; epw_path only when a criterion reads a weather file.
SERVICE_PATHS = {
    "max_volume_path": "inputs/joined/max_volume.ply",
    "epw_path": "inputs/weather.epw",
    "out_dir": "run",
}
# The shared settings of a typed site location (site_location.py): all three or none, at the top of config.yaml like north_deg.
LOCATION_KEYS = ("latitude", "longitude", "time_zone")
# The paths of the optional mesh roles, set in config.yaml exactly when the role's joined file exists.
OPTIONAL_SERVICE_PATHS = {
    "context": ("context_path", "inputs/joined/context.ply"),
    "terrain": ("terrain_path", "inputs/joined/terrain.ply"),
}
# The volume the base heights keep (site_input.update_kept_volume), named by a digest of its content so that config.yaml names a
# new path at every change: thresholding then goes out of date, not the analysis. Set in config.yaml exactly when the file exists.
KEPT_VOLUME_PATH = "inputs/joined/kept_volume_{digest}.ply"
KEPT_VOLUME_GLOB = "kept_volume_*.ply"
JOINED_TEST_SURFACES_PATH = "inputs/joined/test_surfaces_{id}.ply"     # the joined test surfaces of one criterion
# The file of a surface set a Views criterion looks at as a target, as config.yaml names it (the stored test surface file,
# test_surfaces.STORED_FOLDER, which this module cannot import: test_surfaces imports it)
VIEW_TARGET_PATH = "inputs/test_surfaces/{file_name}"
WEIGHTS_PATH = "inputs/typical_building/weights.json"     # relative to the project folder; the heatmap PNG is beside it
TEST_SURFACES_ROLE = "test_surfaces"
# The folder of the criteria's stage folders in a run folder: run/criteria/<id>/<stage>, the layout of the engine's run_chain
# (api_core/chain.py, which the service does not import: it pulls in torch).
CRITERIA_FOLDER = "criteria"
# The settings an energy-weighted criterion leaves out of config.yaml: its weights replace the balance temperature, and the engine
# warns when both are given.
BALANCE_POINT_KEYS = ("balance_temperature", "balance_offset")
# The names the app shows for the modes are mode_registry.MODE_LABELS (the run report gives them too); imported above.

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


def free_colour(colours_in_use: list[str]) -> str:
    """The palette colour for a new criterion or study, given the colours of the others in its list: the first one none of them has.
    With every palette colour taken, the one fewest of them have (the first such in palette order). An id is never reused, so a
    colour taken from the id would repeat while the list is short (criterion 10 drawn as criterion 2)."""
    in_use = [colour.upper() for colour in colours_in_use]
    return min(CRITERION_COLOURS, key=lambda colour: (in_use.count(colour.upper()), CRITERION_COLOURS.index(colour)))


def active_criteria(criteria: list[CriterionEntry]) -> list[CriterionEntry]:
    """The criteria that are on, in chain order: the chain a run carves; a bypassed criterion is not one of them."""
    return [criterion for criterion in criteria if not criterion.bypassed]


def criterion_run_folder(run_folder: Path, criterion_id: str, stage: str | None = None) -> Path:
    """The folder of a criterion's results in a run folder, run/criteria/<id>, or of one of its stages, run/criteria/<id>/<stage>."""
    folder = Path(run_folder) / CRITERIA_FOLDER / criterion_id
    return folder if stage is None else folder / stage


def joined_test_surfaces_path(criterion_id: str) -> str:
    """The joined test surface file of a criterion, relative to the project folder."""
    return JOINED_TEST_SURFACES_PATH.format(id=criterion_id)


def reads_weather_file(mode) -> bool:
    """Whether a criterion of this mode needs the weather file (a mode the engine does not know counts as one that does,
    so its error is reported by the engine's own validation)."""
    mode_settings = mode_spec(mode)
    return mode_settings is None or mode_settings.needs_epw


def reads_sun_positions_only(mode) -> bool:
    """Whether a criterion of this mode reads only the location from the weather file (ModeSpec.sun_position_only), so a typed
    location serves in its place."""
    mode_settings = mode_spec(mode)
    return mode_settings is not None and mode_settings.sun_position_only


def has_typed_location(settings: Mapping[str, Any]) -> bool:
    """Whether *settings* hold a typed location: latitude, longitude and time_zone all set (the engine refuses some without the others)."""
    return all(settings.get(key) is not None for key in LOCATION_KEYS)


def names_weather_file(mode, location_without_weather_file: bool) -> bool:
    """Whether a criterion of this mode is given the weather file's path (epw_path): when its mode reads a weather file, except a
    mode that reads only the sun positions when *location_without_weather_file* (a typed location and no weather file in the
    project). That criterion runs from the location, and a path to a file that is not there would make the engine refuse it."""
    if not reads_weather_file(mode):
        return False
    return not (location_without_weather_file and reads_sun_positions_only(mode))


def uses_typical_building(entry: CriterionEntry) -> bool:
    """Whether a criterion counts its hours by the typical building: energy-weighted and of the mode benefit (Solar heating)."""
    return entry.energy_weighted and entry.settings.get("mode") == "benefit"


# Settings a criterion stored before they became shared by the chain (rays_per_patch, 2026-11-09; the standing person, 2026-12-19). A project that has one in a
# criterion gives the chain the value of its first criterion that is on (the first when none is), the one Simulate read; the criteria's
# copies are left out of what is read and written, and the next save of a criterion drops them.
LIFTED_TO_SHARED = ("rays_per_patch", "person_height_m", "standing_max_slope_deg")


def criterion_own(settings: Mapping[str, Any]) -> dict:
    """A criterion's stored settings without those now shared by the chain (LIFTED_TO_SHARED)."""
    return {key: value for key, value in settings.items() if key not in LIFTED_TO_SHARED}


def with_lifted_settings(shared: Mapping[str, Any], criteria: list[CriterionEntry]) -> dict:
    """*shared* with each LIFTED_TO_SHARED setting it lacks taken from the first criterion that is on (the first when none is), when
    that criterion stored one."""
    lifted = dict(shared)
    source = (active_criteria(criteria) or criteria)[:1]
    for key in LIFTED_TO_SHARED:
        if key not in lifted and source and key in source[0].settings:
            lifted[key] = source[0].settings[key]
    return lifted


def lifted_from_config(stored_config: Mapping[str, Any]) -> dict:
    """The top of a config.yaml with each LIFTED_TO_SHARED setting it lacks taken from its first criterion entry (the first that is on,
    as an earlier version wrote them), so the value a project ran with is kept whatever happens to the criteria before the next write."""
    top = {key: value for key, value in stored_config.items() if key != "criteria"}
    entries = stored_config.get("criteria")
    first = entries[0] if isinstance(entries, list) and entries and isinstance(entries[0], Mapping) else {}
    for key in LIFTED_TO_SHARED:
        if key not in top and key in first:
            top[key] = first[key]
    return top


def view_targets_of_picks(project_json: ProjectJson, file_names: Sequence[str]) -> list[dict]:
    """The engine's view_targets for the surface sets *file_names*, in their order: each set still stored as {"name": its name as
    shown, "path": its file in inputs/test_surfaces/}. A name another target of the list already has (two uploads whose file names
    differ only in their extension) is replaced by the file name, as the engine wants a name of its own for each target."""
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
    """Whether a criterion is a Views criterion that looks at targets (surface sets) rather than distant features."""
    return entry.settings.get("mode") == VIEW_MODE and entry.view_look_at == "targets"


def written_view_target_files(project_json: ProjectJson, criterion_id: str) -> list[str] | None:
    """The surface sets config.yaml gives the criterion *criterion_id* as its view_targets (the picks still stored), in order; None
    for a criterion that does not look at targets, or none."""
    entry = next((criterion for criterion in project_json.criteria if criterion.id == criterion_id), None)
    if entry is None or not looks_at_targets(entry):
        return None
    stored = project_json.input_files.get(TEST_SURFACES_ROLE, {})
    return [file_name for file_name in entry.view_target_files if file_name in stored]


def picked_view_settings(entry: CriterionEntry | None, project_json: ProjectJson | None, mode=None) -> dict:
    """What a criterion of *mode* (default: its own) gives the engine of its picks: for a Views criterion looking at distant features
    {"view_regions": [...]}, the regions of the features it picks that have squares (view_features.regions_of_picks); for one
    looking at targets {"view_targets": [...]}, the surface sets it picks (view_targets_of_picks). {} for another mode, no
    criterion, no project, or when nothing of the kind looked at is picked (a run refuses that)."""
    if entry is None or project_json is None or (entry.settings.get("mode") if mode is None else mode) != VIEW_MODE:
        return {}
    if entry.view_look_at == "targets":
        # view_targets_of_picks leaves out the picks that are no longer stored, as written_view_target_files does
        targets = view_targets_of_picks(project_json, entry.view_target_files)
        return {"view_targets": targets} if targets else {}
    regions = regions_of_picks(list(project_json.view_features), entry.view_feature_ids)[0]
    return {"view_regions": regions} if regions else {}


def engine_settings(entry: CriterionEntry, project_json: ProjectJson | None = None) -> dict:
    """A criterion's settings as config.yaml gives them to the engine: for one that uses the typical building, the weights file as
    simulated_weights_path and no balance temperature or offset (its stored settings keep them, so switching back restores them); for
    a Views criterion its picks in *project_json* (picked_view_settings): the regions of the features it picks as view_regions, or
    the surface sets it looks at as view_targets, never both (none when nothing is picked, which a run refuses)."""
    settings = criterion_own(entry.settings)
    if uses_typical_building(entry):
        settings = {key: value for key, value in settings.items() if key not in BALANCE_POINT_KEYS}
        settings["simulated_weights_path"] = WEIGHTS_PATH
    if entry.settings.get("mode") == VIEW_MODE:
        settings = {key: value for key, value in settings.items() if key not in ("view_regions", "view_targets")}
        settings.update(picked_view_settings(entry, project_json))
    return settings


def mode_label(mode) -> str:
    """The name the app shows for a mode (MODE_LABELS); a mode the engine does not know is named as it is."""
    return MODE_LABELS.get(str(mode), str(mode))


def default_criterion_name(mode, test_surface_files) -> str:
    """The name a criterion has until the user names it: the mode's label (mode_label) and the test surface sets it uses, by their
    file names without extension: "Daylight on windows", "Daylight on roofs and windows", and from three sets "Daylight on 3 surface
    sets"; the label alone without a set."""
    mode_name = mode_label(mode)
    names = [Path(file_name).stem for file_name in test_surface_files]
    if not names:
        return mode_name
    if len(names) > 2:
        return f"{mode_name} on {len(names)} surface sets"
    return f"{mode_name} on {' and '.join(names)}"


def checked_criterion_name(name: str) -> str:
    """The name without surrounding spaces; ProjectError(422) when nothing is left."""
    if not name.strip():
        raise ProjectError("A criterion needs a name.", status_code=422)
    return name.strip()


def checked_colour(colour: str) -> str:
    """The colour when it is "#RRGGBB"; ProjectError(422) otherwise."""
    if COLOUR_PATTERN.fullmatch(colour) is None:
        raise ProjectError(f"'{colour}' is not a colour: use #RRGGBB.", status_code=422)
    return colour


def find_criterion(project_json: ProjectJson, criterion_id: str | None) -> CriterionEntry:
    """The criterion with this id, the first one for None; ProjectError(404) when there is none."""
    if criterion_id is None and project_json.criteria:
        return project_json.criteria[0]
    for criterion in project_json.criteria:
        if criterion.id == criterion_id:
            return criterion
    raise ProjectError(f"There is no criterion '{criterion_id}'.", status_code=404)


def append_criterion(project_json: ProjectJson, settings: dict, criterion_name: str | None = None) -> CriterionEntry:
    """Add a criterion with these settings at the end of the chain of *project_json*, with the next id and a palette colour no other
    criterion has (free_colour).

    It is named after its mode (and its name follows the mode) unless *criterion_name* is given.
    """
    number = project_json.next_criterion_id
    entry = CriterionEntry(
        id=str(number), name=default_criterion_name(settings.get("mode"), []) if criterion_name is None else checked_criterion_name(criterion_name),
        named_by_user=criterion_name is not None, colour=free_colour([criterion.colour for criterion in project_json.criteria]), settings=settings)
    project_json.criteria.append(entry)
    project_json.next_criterion_id = number + 1
    return entry


def set_criterion_settings(entry: CriterionEntry, settings: dict) -> None:
    """Replace a criterion's settings; a name the user did not give follows the mode when the mode changes."""
    old_mode = entry.settings.get("mode")
    entry.settings = settings
    if not entry.named_by_user and settings.get("mode") != old_mode:
        entry.name = default_criterion_name(settings.get("mode"), entry.test_surface_files)


def flat_settings(shared_and_paths: dict, entry: CriterionEntry | None, for_engine: bool = True,
                  project_json: ProjectJson | None = None, has_weather_file: bool = True) -> dict:
    """The top of a chain config.yaml and one criterion as the flat mapping of a single-criterion config.

    The weather file is in it exactly when the criterion's mode reads one, as the engine's chain loader does, except for a mode that
    reads only the sun positions with a typed location and no weather file (*has_weather_file* false; names_weather_file). The
    criterion's settings are those config.yaml gives the engine (engine_settings, with the picks of *project_json*), or with
    *for_engine* false those it stores (the browser's).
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
        # A shared mode setting the criterion's mode does not read is left out, as the engine's chain loader does (no warning about it);
        # the browser gets them all, since Project settings shows the standing person whatever the criterion
        spec = mode_spec(entry.settings.get("mode"))
        if spec is not None and for_engine:
            for key in LIFTED_TO_SHARED:
                if key not in spec.extra_params:
                    flat.pop(key, None)
    return flat


def split_settings(values: Mapping[str, Any]) -> tuple[dict, dict]:
    """The settings split into (shared, criterion) by CRITERION_SETTINGS. A name or id is dropped."""
    shared, criterion = {}, {}
    for key, value in values.items():
        if key in NOT_FROM_THE_BROWSER:
            continue
        (criterion if key in CRITERION_SETTINGS else shared)[key] = value
    return shared, criterion


def kept_volume_service_path(project_folder: Path) -> dict:
    """{"kept_volume_path": <relative path>} when the project has a kept volume file, else {}."""
    found = sorted((project_folder / "inputs" / "joined").glob(KEPT_VOLUME_GLOB))
    return {"kept_volume_path": found[0].relative_to(project_folder).as_posix()} if found else {}


def chain_config_document(shared: dict, criteria: list[CriterionEntry], project_folder: Path,
                          project_json: ProjectJson | None = None) -> dict:
    """The config.yaml mapping: the service paths and *shared* settings at the top, then one entry per criterion that is on.

    *shared* holds the shared settings (and the device); the paths are the service's, so any path in it is replaced. The
    weather file is named at the top when a criterion that is on reads one (not one that reads only the sun positions while
    *shared* holds a typed location and *project_folder* has no weather file: names_weather_file), and an optional mesh path when
    its joined file exists in *project_folder*. A criterion entry is its id, name and settings (engine_settings, with the picks of
    *project_json*), and the joined file of its test surfaces. The view features of *project_json* ticked as blocking sun and sky are
    the band obstacles at the top (``sky_obstacles``); one *shared* holds from an old config.yaml is dropped, so unticking removes it.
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
    """The content of config.yaml for *document*: the comment line that says the app writes it, then the YAML."""
    return f"{CONFIG_COMMENT}\n{yaml.safe_dump(document, allow_unicode=True, sort_keys=False)}"
