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
from .project_names import ProjectError, new_project_name
from .projects import RUN_FOLDER, ProjectStore, is_from_example

INPUT_ROLE_FOLDERS = ("inputs/max_volume", "inputs/test_surfaces", "inputs/context", "inputs/terrain", "inputs/joined")
NEW_PROJECT_MODULE_M = 10.0


def create_project(store: ProjectStore, name: str, mode: str, example: str | None = None, mode_to_choose: bool = False, settings: dict | None = None) -> Path:
    """Create a project with its folders, project.json and config.yaml.

    It has one criterion.

    Parameters
    ----------
    mode : str
        Mode of the criterion.
    example : str, optional
        Name of the example that the project is made from. It is only recorded.
        `create_example_project` adds the content.
    mode_to_choose : bool
        Whether the app asks the user for the mode.
    settings : dict, optional
        Settings that replace the starting values of the mode.

    Returns
    -------
    Path
        Folder of the project.

    Raises
    ------
    ProjectError
        If the name is not allowed (status 422) or already exists (409).
    ConfigError
        If the mode is unknown or a setting is not valid. The folder is removed
        again.
    """
    project_name = new_project_name(name)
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
        # Side of the square modules that floors are built from. Modules of 8 to
        # 12 m can be read as rooms and flats. The engine uses 3 m if a config
        # does not name this setting.
        project_config.write_config_from_values(store, project_name, {"mode": mode, "min_plate_dimension": NEW_PROJECT_MODULE_M, **(settings or {})})
    except BaseException:
        shutil.rmtree(project_folder, ignore_errors=True)  # Made by this call
        raise
    return project_folder


def create_example_project(store: ProjectStore, name: str, example: ExampleProject, example_files: list[tuple[str, str, bytes]]) -> Path:
    """Create a project from a packaged example.

    `ExampleProject` describes what an example contains. Requests that open or
    change the project wait until everything is stored. A download does not
    wait. If an error occurs, the new folder is removed again.

    Parameters
    ----------
    example_files : list of tuple
        Input role, file name and content of each file.

    Returns
    -------
    Path
        Folder of the project.
    """
    name = new_project_name(name)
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
            # After the sites, because the surfaces can be walls of the maximum
            # volume that is made from the sites.
            for picked_set in example.picked_test_surfaces:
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
            # After the test surfaces, because a study copies those of its
            # criterion.
            for study in example.studies:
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
            shutil.rmtree(project_folder, ignore_errors=True)  # Made by this call
            raise
        return project_folder


def reset_project_to_example(store: ProjectStore, name: str, example: ExampleProject, example_files: list[tuple[str, str, bytes]]) -> None:
    """Replace a project by a new copy of the example that it was made from.

    The old folder goes to the recycle bin.

    Raises
    ------
    ProjectError
        With status 422 if the project was not made from `example`, or if its
        folder must not or cannot be moved to the recycle bin. Nothing is
        changed then. With status 500 if the new project cannot be made. The old
        one is then in the recycle bin.
    """
    with store.project_lock(name):
        project_json = store.read_project_json(name)
        project_name = project_json.name
        if not is_from_example(project_json, example.name, example.title):
            raise ProjectError(f"'{project_name}' was not made from the example '{example.title}', so it cannot be reset to it.", status_code=422)
        store.delete_project(project_name)
        try:
            create_example_project(store, project_name, example, example_files)
        except Exception as error:
            raise ProjectError(f"'{project_name}' could not be made again from the example ({error}). Its old content is in the recycle bin.",
                               status_code=500) from error
