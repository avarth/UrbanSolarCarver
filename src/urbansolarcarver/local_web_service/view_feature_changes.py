"""Save the view features of a project and what a Views criterion picks of them.

view_features.py says what a view feature is.
"""
from __future__ import annotations

from . import project_config
from .api_models import CriterionEntry, ViewFeaturesBody, ViewFeaturesReply
from .criteria import find_criterion
from .projects import ProjectError, ProjectStore
from .view_features import features_reply, is_views_criterion, refused_features


def save_view_features(store: ProjectStore, name: str, body: ViewFeaturesBody) -> ViewFeaturesReply:
    """Store the whole list of the project's view features and the eye height, and write config.yaml again: a criterion that picks
    a changed feature then goes out of date by its settings (a rename or a colour change is not part of them). The picks of a
    feature that is gone are removed from every criterion. ProjectError 422 names every problem (refused_features), or a new feature
    numbered below next_view_feature_id (a deleted feature's number, which a run record may still name), and then nothing changes. The inputs revision is never raised: a tick of "Blocks sun and sky" puts the criteria and studies that use it out of date through their settings digest, not through the inputs."""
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
    """The features a Views criterion keeps in view, in order, and config.yaml written again. ProjectError 404 for an unknown
    criterion, 422 for a criterion of another mode, an id without a feature or an id given twice; nothing changes then."""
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
