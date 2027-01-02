"""Add, change, copy, order and delete the criteria of a project.

criteria.py has the functions that need no stored project. If a function here
raises a `ProjectError` or a `ConfigError`, nothing has changed.
"""
from __future__ import annotations

import copy
import shutil

from . import project_config
from .api_models import CriterionEntry
from .criteria import (
    CRITERIA_FOLDER, append_criterion, checked_colour, checked_criterion_name, copy_name, criterion_run_folder, find_criterion,
    joined_test_surfaces_path, picked_view_settings, set_criterion_settings,
)
from .projects import RUN_FOLDER, ProjectError, ProjectStore


def add_criterion(store: ProjectStore, name: str, mode: str, criterion_name: str | None = None) -> CriterionEntry:
    """Add a criterion at the end of the list.

    It has the starting values of its mode and no test surfaces. Without
    `criterion_name`, it is named after its mode.

    Raises
    ------
    ConfigError
        If the mode is unknown, or if the engine refuses the new config.yaml.
    ProjectError
        If `criterion_name` is empty (status 422).
    """
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        settings = project_config.validated_criterion_settings(store, project_folder, name, {"mode": mode}, str(project_json.next_criterion_id))
        entry = append_criterion(project_json, settings, criterion_name)
        project_config.rewrite_chain(store, name, project_folder, project_json)
        return entry


def update_criterion(store: ProjectStore, project: str, criterion_id: str, /, *, name: str | None = None, colour: str | None = None,
                     bypassed: bool | None = None, values: dict | None = None, energy_weighted: bool | None = None) -> CriterionEntry:
    """Change a criterion. What is not given stays.

    Parameters
    ----------
    project : str
        Name of the project.
    name : str, optional
        New name of the criterion. It then no longer changes with the mode or
        the surface sets.
    colour : str, optional
        In the form "#RRGGBB".
    bypassed : bool, optional
        Whether runs leave the criterion out.
    values : dict, optional
        New settings. They replace all its settings. Those that are missing get
        the starting value of the mode. If `mode` is missing, the mode stays.
        Shared settings and unknown names are ignored.
    energy_weighted : bool, optional
        Whether the typical building gives the weight of each hour. It is stored
        for every mode, but only Solar heating uses it.

    Raises
    ------
    CriterionConfigError
        If the settings are not valid, alone or together with the other
        criteria.
    ProjectError
        If there is no such criterion (status 404), or if the name or the colour
        is not valid (422).
    """
    with store.project_lock(project):
        project_folder = store.open(project)
        project_json = store.read_project_json(project)
        entry = find_criterion(project_json, criterion_id)
        if name is not None:
            entry.name, entry.named_by_user = checked_criterion_name(name), True
        if colour is not None:
            entry.colour = checked_colour(colour)
        if bypassed is not None:
            entry.bypassed = bypassed
        if energy_weighted is not None:
            entry.energy_weighted = energy_weighted
        with project_config.naming_criterion(entry.id):
            if values is not None:
                values = {"mode": entry.settings.get("mode"), **values}
                settings = project_config.validated_criterion_settings(
                    store, project_folder, project, values, entry.id, picked_view_settings(entry, project_json, values.get("mode")))
                set_criterion_settings(entry, settings)
            project_config.rewrite_chain(store, project, project_folder, project_json)
        return entry


def delete_criterion(store: ProjectStore, name: str, criterion_id: str) -> None:
    """Delete a criterion with its results and its joined test surfaces.

    Its surface sets stay in the project. Its id is not used again. If all
    remaining criteria are bypassed, they stay so, and no run can start.

    Raises
    ------
    ProjectError
        If there is no such criterion (status 404), or if it is the only one
        (422).
    """
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        removed = find_criterion(project_json, criterion_id)
        if len(project_json.criteria) == 1:
            raise ProjectError("A project needs at least one criterion.", status_code=422)
        removed_run_folder = criterion_run_folder(project_folder / RUN_FOLDER, removed.id).resolve()
        if removed_run_folder.parent != (project_folder / RUN_FOLDER / CRITERIA_FOLDER).resolve():  # The folder is a link
            raise ProjectError(f"The results folder of the criterion '{removed.name}' is not in {RUN_FOLDER}/{CRITERIA_FOLDER}, so "
                               "nothing was removed.", status_code=422)
        project_json.criteria = [criterion for criterion in project_json.criteria if criterion.id != removed.id]
        project_json.criterion_records.pop(removed.id, None)
        project_config.rewrite_chain(store, name, project_folder, project_json)
        shutil.rmtree(removed_run_folder, ignore_errors=True)
        (project_folder / joined_test_surfaces_path(removed.id)).unlink(missing_ok=True)


def duplicate_criterion(store: ProjectStore, name: str, criterion_id: str) -> CriterionEntry:
    """Add a copy of a criterion at the end of the list.

    Its name comes from `copy_name` and does not change with the mode or the
    surface sets. Its colour comes from `free_colour`. The copy is not bypassed
    and has no results. All other fields except the id are as in the original.
    """
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        source = find_criterion(project_json, criterion_id)
        copied = append_criterion(project_json, copy.deepcopy(source.settings), copy_name(source.name, [criterion.name for criterion in project_json.criteria]))
        copied.test_surface_files = list(source.test_surface_files)
        copied.energy_weighted = source.energy_weighted
        copied.view_feature_ids = list(source.view_feature_ids)
        copied.view_look_at = source.view_look_at
        copied.view_target_files = list(source.view_target_files)
        project_config.rewrite_chain(store, name, project_folder, project_json)
        source_joined_path = project_folder / joined_test_surfaces_path(source.id)
        if source_joined_path.is_file():
            shutil.copyfile(source_joined_path, project_folder / joined_test_surfaces_path(copied.id))
        return copied


def reorder_criteria(store: ProjectStore, name: str, ids: list[str]) -> None:
    """Put the criteria in the order of `ids`.

    Raises
    ------
    ProjectError
        If `ids` does not name each criterion once (status 422).
    """
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        by_id = {criterion.id: criterion for criterion in project_json.criteria}
        if len(ids) != len(by_id) or set(ids) != set(by_id):
            raise ProjectError("The new order must list every criterion once.", status_code=422)
        project_json.criteria = [by_id[criterion_id] for criterion_id in ids]
        project_config.rewrite_chain(store, name, project_folder, project_json)
