"""List, add, change, copy, order and delete the studies of a project.

studies.py holds the rules about studies that need no stored project.
"""
from __future__ import annotations

import contextlib
import copy
import shutil

from ..check_files import run_geometry_files
from ..settings.check_settings import CHECK_METRICS
from . import test_surfaces
from .api_models import StudyEntry
from .criteria import copy_name, find_criterion
from .joined_files import join_test_surfaces
from .project_removal import discard_folder
from .projects import RUN_FOLDER, ProjectError, ProjectStore
from .studies import (
    DEFAULT_VIEW_METRIC, NOT_SENT, append_study, change_study, checked_metric, default_study_name, default_study_settings, default_view_settings,
    feature_names_of, find_study, joined_study_surfaces_path, painted_features, study_folder, study_from_criterion,
)


def studies(store: ProjectStore, name: str) -> list[StudyEntry]:
    """The studies of a project in the order shown. A study the user did not name is given its default name as the metric's
    label reads now, so a renamed metric ("Useful solar energy" became "Useful solar gains") renames it too."""
    project_json = store.read_project_json(name)
    feature_names = feature_names_of(project_json)
    for study in project_json.studies:
        if not study.named_by_user and study.metric in CHECK_METRICS:
            study.name = default_study_name(study.metric, study.settings, study.view_from, feature_names)
    return project_json.studies


def add_study(store: ProjectStore, name: str, *, metric: str | None = None, from_criterion: str | None = None,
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
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        if metric is not None:
            study_metric, settings, files = checked_metric(metric), default_study_settings(metric), []
        elif view_from is not None:
            envelope_built = bool(run_geometry_files(project_folder / RUN_FOLDER, only="envelope"))
            study_metric, settings, files = DEFAULT_VIEW_METRIC, default_view_settings(view_from, envelope_built), []
        else:
            study_metric, settings, files, view_from = study_from_criterion(find_criterion(project_json, from_criterion))
        entry = append_study(project_json, study_metric, settings, files, view_from)
        if entry.test_surface_files:
            join_test_surfaces(project_folder, {test_surfaces.study_key(entry.id): sorted(entry.test_surface_files)})
        store.write_project_json(name, project_json)
        return entry


def update_study(store: ProjectStore, project: str, study_id: str, /, *, name: str | None = None, metric: str | None = None,
                 values: dict | None = None, target: object = NOT_SENT, target_max: object = NOT_SENT) -> StudyEntry:
    """Change a study of the project *project*; what is not given stays (change_study says how). ProjectError 404 for an
    unknown study, 422 for a name that is empty, an unknown metric, or settings that are not valid for the metric; nothing
    changes then."""
    with store.project_lock(project):
        project_json = store.read_project_json(project)
        entry = find_study(project_json, study_id)
        change_study(entry, name=name, metric=metric, values=values, target=target, target_max=target_max,
                     painted=painted_features(project_json), feature_names=feature_names_of(project_json))
        store.write_project_json(project, project_json)
        return entry


def delete_study(store: ProjectStore, name: str, study_id: str) -> None:
    """Remove a study, its joined test surface file and its results folder (simulate/<id>, to the recycle bin); 404 for an unknown
    one. Its id is not used again. Its test surface files stay in the project: a study owns none (decided 2026-11-07). A folder that
    cannot be moved (a program has it open) stays, and the study is gone from the list all the same."""
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        removed = find_study(project_json, study_id)
        project_json.studies = [study for study in project_json.studies if study.id != removed.id]
        store.write_project_json(name, project_json)
        (project_folder / joined_study_surfaces_path(removed.id)).unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            discard_folder(study_folder(project_folder, removed.id))


def duplicate_study(store: ProjectStore, name: str, study_id: str) -> StudyEntry:
    """Add a copy of a study at the end of the list: its metric, settings, test surface files and target, named by copy_name
    (a name of the user's, so it stays when the copy's settings change), with the next number and a free colour; not its results."""
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        source = find_study(project_json, study_id)
        copied = append_study(project_json, source.metric, copy.deepcopy(source.settings), list(source.test_surface_files),
                              source.view_from)
        copied.name, copied.named_by_user = copy_name(source.name, [study.name for study in project_json.studies]), True
        copied.target, copied.target_max = source.target, source.target_max
        source_joined_path = project_folder / joined_study_surfaces_path(source.id)
        if source_joined_path.is_file():
            shutil.copyfile(source_joined_path, project_folder / joined_study_surfaces_path(copied.id))
        store.write_project_json(name, project_json)
        return copied


def reorder_studies(store: ProjectStore, name: str, ids: list[str]) -> None:
    """Put the studies in the order of *ids*, which names each study once; ProjectError 422 otherwise."""
    with store.project_lock(name):
        project_json = store.read_project_json(name)
        by_id = {study.id: study for study in project_json.studies}
        if len(ids) != len(by_id) or set(ids) != set(by_id):
            raise ProjectError("The new order must list every study once.", status_code=422)
        project_json.studies = [by_id[study_id] for study_id in ids]
        store.write_project_json(name, project_json)
