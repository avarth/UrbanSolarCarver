"""Add, change, copy, order and delete the criteria of a project.

criteria.py holds the rules about criteria that need no stored project.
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
    """Add a criterion of *mode* at the end of the chain: the mode's starting values, no test surfaces.

    It is named after its mode unless *criterion_name* is given (see default_criterion_name), and gets a palette colour no
    other criterion has (free_colour). ConfigError, and nothing changes, when the mode is not one the engine knows or the chain becomes invalid.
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
    """Change a criterion of the project *project*; what is not given stays.

    *name* names it (it then keeps the name when its mode changes), *colour* is "#RRGGBB", *bypassed* leaves it out of the
    chain, *energy_weighted* makes a Solar heating criterion count its hours by the typical building (criteria.engine_settings;
    other modes keep the flag and ignore it), *values* are its settings from the browser, validated as write_config_from_values
    does: they replace its settings, on top of the starting values of their mode (the current mode when they name none). Shared settings in
    *values* are ignored. A criterion that is not named by the user is named after its new mode when the mode changes.
    ProjectError 404 for an unknown criterion and 422 for a bad name or colour; CriterionConfigError (a ConfigError that names
    the criterion) for settings that do not validate, or that make a chain that does not load. Nothing changes then.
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
    """Remove a criterion, its run folder (run/criteria/<id>/) and its joined test surface file; 404 for an unknown one, and
    ProjectError(422) for the only one (a project holds at least one criterion). Nothing changes then.

    Its test surface files stay in the project as surface sets, used or not. Its id is not
    used again.
    The criteria left keep their switches: one left that is bypassed stays so (a run then refuses to start until it is on).
    """
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        removed = find_criterion(project_json, criterion_id)
        if len(project_json.criteria) == 1:
            raise ProjectError("A project needs at least one criterion.", status_code=422)
        removed_run_folder = criterion_run_folder(project_folder / RUN_FOLDER, removed.id).resolve()
        if removed_run_folder.parent != (project_folder / RUN_FOLDER / CRITERIA_FOLDER).resolve():     # an id that is a path
            raise ProjectError(f"The results folder of the criterion '{removed.name}' is not in {RUN_FOLDER}/{CRITERIA_FOLDER}, so "
                               "nothing was removed.", status_code=422)
        project_json.criteria = [criterion for criterion in project_json.criteria if criterion.id != removed.id]
        project_json.criterion_records.pop(removed.id, None)
        project_config.rewrite_chain(store, name, project_folder, project_json)
        shutil.rmtree(removed_run_folder, ignore_errors=True)
        (project_folder / joined_test_surfaces_path(removed.id)).unlink(missing_ok=True)


def duplicate_criterion(store: ProjectStore, name: str, criterion_id: str) -> CriterionEntry:
    """Add a copy of a criterion at the end of the chain: its settings, test surfaces, view feature and target picks and what it looks
    at, named by copy_name."""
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
    """Put the criteria in the order of *ids*, which names each criterion once; ProjectError 422 otherwise."""
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        by_id = {criterion.id: criterion for criterion in project_json.criteria}
        if len(ids) != len(by_id) or set(ids) != set(by_id):
            raise ProjectError("The new order must list every criterion once.", status_code=422)
        project_json.criteria = [by_id[criterion_id] for criterion_id in ids]
        project_config.rewrite_chain(store, name, project_folder, project_json)
