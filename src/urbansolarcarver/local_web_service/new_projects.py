"""Create a project, empty or from an example, and reset one to its example."""
from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path

from . import criterion_changes, input_file_changes, project_config, site_changes, study_changes, surface_sets, test_surfaces, view_feature_changes, view_features
from .api_models import (
    ExampleProject, GroundOutline, HeightsJson, NEW_PROJECT_HEIGHTS, ProjectJson, SiteJson,
    ViewFeatureJson, ViewFeaturesBody,
)
from .project_names import PROJECT_JSON_FILE_NAME, ProjectError, validate_project_name
from .project_removal import ProjectRemovalRefused
from .projects import RUN_FOLDER, ProjectStore, is_from_example

INPUT_ROLE_FOLDERS = ("inputs/max_volume", "inputs/test_surfaces", "inputs/context", "inputs/terrain", "inputs/joined")
NEW_PROJECT_MODULE_M = 10.0


def create_project(store: ProjectStore, name: str, mode: str, example: str | None = None, mode_to_choose: bool = False, settings: dict | None = None) -> Path:
    """Make the project folder with its layout, project.json (recording the *example* it comes from) and the first config.yaml of the mode.

    The project starts with one criterion, "1", in that mode (see write_config_from_values), with *settings* on top of the
    mode's starting values when given (an example's own, such as its angle).

    Raises ConfigError, and leaves no folder behind, when the mode is not one the engine knows.
    """
    project_name = validate_project_name(name)
    project_folder = store.project_folder(project_name)
    try:
        project_folder.mkdir(parents=True)
    except FileExistsError:
        raise ProjectError(f"A project named '{project_name}' already exists.", status_code=409) from None
    for sub_folder in (*INPUT_ROLE_FOLDERS, RUN_FOLDER):
        (project_folder / sub_folder).mkdir(parents=True)
    created = datetime.now(timezone.utc).isoformat(timespec="seconds")
    store.write_project_json(project_name, ProjectJson(name=project_name, created=created, example=example, mode_to_choose=mode_to_choose,
                                                       heights=HeightsJson.model_validate(NEW_PROJECT_HEIGHTS)))
    try:
        # A 10 m module: floor modules of 8 to 12 m read as rooms and flats;
        # the engine's default for the CLI and Python stays 3 m.
        project_config.write_config_from_values(store, project_name, {"mode": mode, "min_plate_dimension": NEW_PROJECT_MODULE_M, **(settings or {})})
    except BaseException:
        shutil.rmtree(project_folder, ignore_errors=True)   # the folder was made by this call, so no earlier project is lost
        raise
    return project_folder


def create_example_project(store: ProjectStore, name: str, example: ExampleProject, example_files: list[tuple[str, str, bytes]]) -> Path:
    """Make the project *name* with the criteria and the input files (role, file name, content) of *example*, and record the example.

    The first criterion has the example's mode, settings and test surfaces; each of ``more_criteria`` follows with its own. A
    test surface file that several criteria name is stored once. ``max_height_m`` and ``base_height_m`` become the heights of all
    sites, and the maximum volume is made from ``drawn_sites`` when there are any. Each of ``drawn_test_surfaces`` becomes a set
    drawn on the ground, and each of ``picked_test_surfaces`` a picked set, used by the criteria it names. Each of ``distant_features`` is stored and picked by the Views criteria it
    names. Each of ``studies`` is a study like one of the criteria. The project is complete before another request can reach it. A
    folder made by this call is removed again when it fails.
    """
    with store.project_lock(name):
        project_folder = create_project(store, name, example.mode, example.name, settings=example.settings)
        try:
            first_id = store.criteria(name)[0].id
            if example.criterion_name is not None:
                criterion_changes.update_criterion(store, name, first_id, name=example.criterion_name)
            surfaces_of_criterion = [(first_id, example.test_surfaces)]
            for criterion in example.more_criteria:
                entry = criterion_changes.add_criterion(store, name, criterion.mode)
                criterion_changes.update_criterion(store, name, entry.id, name=criterion.name, values=criterion.settings or None,
                                                   bypassed=criterion.bypassed)
                surfaces_of_criterion.append((entry.id, criterion.test_surfaces))
            surface_files = {}
            for role, file_name, data in example_files:
                if role == test_surfaces.ROLE:
                    surface_files[file_name] = data
                else:
                    input_file_changes.add_input(store, name, role, file_name, data)
            stored: set[str] = set()
            for criterion_id, file_names in surfaces_of_criterion:
                for file_name in file_names:
                    if file_name in stored:
                        surface_sets.use_test_surface(store, name, criterion_id, file_name)
                    else:
                        surface_sets.add_criterion_test_surface(store, name, criterion_id, file_name, surface_files[file_name])
                        stored.add(file_name)
            heights = store.read_project_json(name).heights
            wanted = {"max": example.max_height_m, "base": example.base_height_m}
            site_changes.set_heights(store, name, heights.model_copy(update={
                which: getattr(heights, which).model_copy(update={"value": value}) for which, value in wanted.items() if value is not None}))
            if example.drawn_sites:
                height = store.read_project_json(name).heights.max.value
                site_changes.save_sites(store, name, [SiteJson(name=site.name, points=[[x, y, site.elevation_m] for x, y in site.points], height=height)
                                                    for site in example.drawn_sites])
                site_changes.set_max_volume_source(store, name, "sites")
            for drawn in example.drawn_test_surfaces:
                outline = GroundOutline(points=[[x, y, drawn.elevation_m] for x, y in drawn.points])
                drawn_file = surface_sets.draw_surface_set(store, name, outline, drawn.name, None).name
                for position in drawn.criteria:
                    surface_sets.use_test_surface(store, name, surfaces_of_criterion[position - 1][0], drawn_file)
            for picked_set in example.picked_test_surfaces:         # after the sites, whose walls they may be
                picked_file = surface_sets.pick_surface_set(store, name, picked_set.picks, picked_set.name, None).name
                for position in picked_set.criteria:
                    surface_sets.use_test_surface(store, name, surfaces_of_criterion[position - 1][0], picked_file)
            if example.distant_features:
                features = [ViewFeatureJson(
                    id=number, name=feature.name, colour=feature.colour,
                    squares=[(column, row) for band in [feature, *feature.more_bands]
                             for column in range(band.bearing_deg[0] // view_features.SQUARE_DEG, band.bearing_deg[1] // view_features.SQUARE_DEG)
                             for row in range((band.altitude_deg[0] - view_features.BOTTOM_DEG) // view_features.SQUARE_DEG,
                                              (band.altitude_deg[1] - view_features.BOTTOM_DEG) // view_features.SQUARE_DEG)])
                    for number, feature in enumerate(example.distant_features, start=1)]
                view_feature_changes.save_view_features(store, name, ViewFeaturesBody(features=features))
                for position, (criterion_id, _) in enumerate(surfaces_of_criterion, start=1):
                    picked = [number for number, feature in enumerate(example.distant_features, start=1) if position in feature.criteria]
                    if picked:
                        view_feature_changes.pick_view_features(store, name, criterion_id, picked)
            for study in example.studies:       # after the test surfaces: a study copies those of its criterion
                entry = (study_changes.add_study(store, name, metric=study.metric) if study.criterion is None
                         else study_changes.add_study(store, name, from_criterion=surfaces_of_criterion[study.criterion - 1][0]))
                if study.settings or study.name:
                    study_changes.update_study(store, name, entry.id, name=study.name, values={**entry.settings, **study.settings})
                if study.test_surfaces is not None:
                    for file_name in study.test_surfaces:
                        surface_sets.use_study_test_surface(store, name, entry.id, file_name)
                    for file_name in set(entry.test_surface_files) - set(study.test_surfaces):
                        surface_sets.remove_study_test_surface(store, name, entry.id, file_name)
            if example.report_view is not None:
                project_json = store.read_project_json(name)
                project_json.report_view = example.report_view
                store.write_project_json(name, project_json)
        except BaseException:
            shutil.rmtree(project_folder, ignore_errors=True)   # the folder was made by this call, so no earlier project is lost
            raise
        return project_folder


def reset_project_to_example(store: ProjectStore, name: str, example: ExampleProject, example_files: list[tuple[str, str, bytes]]) -> None:
    """Replace a project made from *example* by a fresh copy of it under the same name; the old folder goes to the recycle bin.

    ProjectError 422 when the project is not from *example* or the guardrails refuse (see delete_project); nothing changes then.
    When the move succeeds but the new project cannot be made, the error (500) says the old content is in the recycle bin.
    """
    with store.project_lock(name):
        project_json = store.read_project_json(name)
        project_name = project_json.name
        if project_name.lower() != validate_project_name(name).lower():
            # a hand-edited project.json: removing and making "project_name" would take the lock of a second project
            raise ProjectRemovalRefused(f"{PROJECT_JSON_FILE_NAME} in the folder '{name}' names the project '{project_name}', so it is left as it is.")
        if not is_from_example(project_json, example.name, example.title):
            raise ProjectError(f"'{project_name}' was not made from the example '{example.title}', so it cannot be reset to it.", status_code=422)
        store.delete_project(project_name)
        try:
            create_example_project(store, project_name, example, example_files)
        except Exception as error:
            raise ProjectError(f"'{project_name}' could not be made again from the example ({error}). Its old content is in the recycle bin.",
                               status_code=500) from error
