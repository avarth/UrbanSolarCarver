"""Change the distant features of a project.

`pick_view_features` changes which of them a Views criterion looks at.
view_features.py explains what a distant feature is.
"""
from __future__ import annotations

from . import project_config
from .api_models import CriterionEntry, ViewFeaturesBody, ViewFeaturesReply
from .criteria import find_criterion
from .projects import ProjectError, ProjectStore
from .view_features import features_reply, is_views_criterion, refused_features


def save_view_features(store: ProjectStore, name: str, body: ViewFeaturesBody) -> ViewFeaturesReply:
    """Replace all distant features of a project, and the eye height.

    config.yaml is written again if anything differs. These results are then out
    of date:

    - If the squares of a feature change or it is deleted: the criteria and
      studies that look at it.
    - If the directions that block sun and sky change: all criteria except Views
      and the angle rule, and all studies of sun or sky.

    Names, colours and the eye height change no result. A feature that is
    deleted is also removed from the choice of each criterion. Studies keep its
    id, which then has no effect.

    `inputs_revision` in project.json stays the same. It counts the changes of
    the maximum volume, the context, the terrain and the weather file.

    Raises
    ------
    ConfigError
        If the engine refuses the new config.yaml. Nothing is changed.
    ProjectError
        With status 422 if `refused_features` gives a reason, or if a new
        feature has an id below `next_view_feature_id`. It could be the id of a
        deleted feature, which the record of an earlier run can still name.
        Nothing is changed in these cases.
    """
    with store.project_lock(name):
        refused = refused_features(body.features)
        if refused:
            raise ProjectError(" ".join(refused), status_code=422)
        project_json = store.read_project_json(name)
        stored_ids = {feature.id for feature in project_json.view_features}
        taken_before = sorted(feature.id for feature in body.features
                              if feature.id not in stored_ids and feature.id < project_json.next_view_feature_id)
        if taken_before:
            raise ProjectError(f"The distant feature number {', '.join(map(str, taken_before))} belonged to a deleted feature; give a new "
                               f"feature the number {project_json.next_view_feature_id} or above.", status_code=422)
        if ([feature.model_dump() for feature in body.features] == [feature.model_dump() for feature in project_json.view_features]
                and body.eye_height_m == project_json.view_eye_height_m):
            return features_reply(project_json)
        kept_ids = {feature.id for feature in body.features}
        for criterion in project_json.criteria:
            criterion.view_feature_ids = [feature_id for feature_id in criterion.view_feature_ids if feature_id in kept_ids]
        project_json.view_features = list(body.features)
        project_json.view_eye_height_m = body.eye_height_m
        project_json.next_view_feature_id = max([project_json.next_view_feature_id, *(feature.id + 1 for feature in body.features)])
        project_config.rewrite_chain(store, name, store.open(name), project_json)
        return features_reply(project_json)


def pick_view_features(store: ProjectStore, name: str, criterion_id: str, ids: list[int]) -> CriterionEntry:
    """Choose the distant features that a Views criterion keeps in view.

    config.yaml is written again if the choice differs. The results of the
    criterion are out of date if its view regions or their order change. While
    the criterion looks at view targets, the choice is stored but has no effect.

    Parameters
    ----------
    store : ProjectStore
    name : str
    criterion_id : str
    ids : list of int
        Ids of the features, in the order that their view regions get.

    Raises
    ------
    ConfigError
        If the engine refuses the new config.yaml. Nothing is changed.
    ProjectError
        With status 404 if there is no such criterion. With 422 if its mode is
        not Views, if an id belongs to no feature, or if `ids` has an id twice.
        Nothing is changed in these cases.
    """
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        entry = find_criterion(project_json, criterion_id)
        if not is_views_criterion(entry):
            raise ProjectError(f"{entry.name} is not a Views criterion: only a Views criterion keeps distant features in view.", status_code=422)
        known = {feature.id for feature in project_json.view_features}
        unknown = [str(feature_id) for feature_id in ids if feature_id not in known]
        if unknown:
            raise ProjectError(f"There is no distant feature numbered {', '.join(unknown)}.", status_code=422)
        if len(set(ids)) != len(ids):
            raise ProjectError("A distant feature is picked twice.", status_code=422)
        if entry.view_feature_ids != ids:
            entry.view_feature_ids = list(ids)
            project_config.rewrite_chain(store, name, project_folder, project_json)
        return entry
