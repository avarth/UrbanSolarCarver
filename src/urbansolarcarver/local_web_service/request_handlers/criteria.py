"""Requests about criteria, their settings, test surfaces and targets.

The settings that the criteria share are here too.
"""
from __future__ import annotations

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import Response

from .. import criterion_changes, project_config, surface_sets, view_feature_changes
from ..api_models import (
    ConfigReply, ConfigValuesRequest, CreateCriterionRequest, CriterionEntry, CriterionOrderRequest, CriterionSettingsReply,
    UpdateCriterionRequest, ViewFeaturePicksRequest, ViewTargetPicksRequest,
)
from ..criteria import find_criterion
from .shared import CONFIG_OR_MESSAGE_ERROR, CRITERION_RESPONSES, ERROR_RESPONSES, ProjectsFolderInUse


def build_router(folder_in_use: ProjectsFolderInUse) -> APIRouter:
    """Return the routes of this file."""
    router = APIRouter()

    @router.get("/projects/{name}/criteria/{criterion_id}/settings", responses={404: CRITERION_RESPONSES[404]})
    def criterion_settings(name: str, criterion_id: str) -> CriterionSettingsReply:
        """Return the settings of one criterion and the shared ones.

        Settings that the service makes itself are missing, such as paths, the
        compute device and what a Views criterion looks at. The input files are
        not checked, so the reply is fast.
        """
        store = folder_in_use.store
        with store.project_lock(name):
            entry = find_criterion(store.read_project_json(name), criterion_id)
            return CriterionSettingsReply(criterion_id=entry.id, settings=project_config.read_settings(store, name, entry.id))

    @router.put("/projects/{name}/shared-settings", responses={409: ERROR_RESPONSES[409], 422: CONFIG_OR_MESSAGE_ERROR})
    def save_shared_settings(name: str, request: ConfigValuesRequest) -> ConfigReply:
        """Save settings that all criteria share, such as the voxel size.

        Settings that are not sent stay. A setting of one criterion is refused.
        So is a value that makes a criterion invalid. Bypassed criteria are
        checked only if all are bypassed.
        """
        with folder_in_use.writable_project(name) as store:
            return project_config.write_shared_settings(store, name, request.values)

    @router.post("/projects/{name}/criteria", responses={409: ERROR_RESPONSES[409], 422: CONFIG_OR_MESSAGE_ERROR})
    def add_criterion(name: str, request: CreateCriterionRequest) -> CriterionEntry:
        """Add a criterion at the end of the list.

        It has the starting values of its mode and no test surfaces.
        """
        with folder_in_use.writable_project(name) as store:
            return criterion_changes.add_criterion(store, name, request.mode, request.name)

    @router.patch("/projects/{name}/criteria/{criterion_id}", responses={**CRITERION_RESPONSES, 422: CONFIG_OR_MESSAGE_ERROR})
    def update_criterion(name: str, criterion_id: str, request: UpdateCriterionRequest) -> CriterionEntry:
        """Change a criterion. What is not sent stays.

        `values` replaces all its settings. Shared settings in it are ignored
        (see `/projects/{name}/shared-settings`). A misspelt name is ignored
        too, without an error. Nothing is changed after an error.
        """
        with folder_in_use.writable_project(name) as store:
            return criterion_changes.update_criterion(store, name, criterion_id, name=request.name, colour=request.colour,
                                                      bypassed=request.bypassed, values=request.values, energy_weighted=request.energy_weighted)

    @router.delete("/projects/{name}/criteria/{criterion_id}", status_code=204, response_class=Response,
                   responses=CRITERION_RESPONSES)
    def delete_criterion(name: str, criterion_id: str) -> Response:
        """Delete a criterion with its results.

        Its surface sets stay in the project. The only criterion of a project
        cannot be deleted.
        """
        with folder_in_use.writable_project(name) as store:
            criterion_changes.delete_criterion(store, name, criterion_id)
        return Response(status_code=204)

    @router.post("/projects/{name}/criteria/{criterion_id}/duplicate", responses=CRITERION_RESPONSES)
    def duplicate_criterion(name: str, criterion_id: str) -> CriterionEntry:
        """Add a copy of a criterion at the end of the list."""
        with folder_in_use.writable_project(name) as store:
            return criterion_changes.duplicate_criterion(store, name, criterion_id)

    @router.put("/projects/{name}/criteria/order", responses={409: ERROR_RESPONSES[409], 422: ERROR_RESPONSES[422]})
    def reorder_criteria(name: str, request: CriterionOrderRequest) -> list[CriterionEntry]:
        """Put the criteria in the order of `ids`, which names each one once."""
        with folder_in_use.writable_project(name) as store:
            criterion_changes.reorder_criteria(store, name, request.ids)
            return store.criteria(name)

    @router.post("/projects/{name}/criteria/{criterion_id}/test-surfaces", responses=CRITERION_RESPONSES)
    def add_criterion_test_surface(name: str, criterion_id: str, file: UploadFile = File(...)) -> CriterionEntry:
        """Upload a file with test surfaces for a criterion.

        It replaces a stored file of the same name for every criterion and study
        that uses it. Upper and lower case count as the same.
        """
        data = file.file.read()
        with folder_in_use.writable_project(name) as store:
            return surface_sets.add_criterion_test_surface(store, name, criterion_id, file.filename or "", data)

    @router.put("/projects/{name}/criteria/{criterion_id}/test-surfaces/{file_name}", responses=CRITERION_RESPONSES)
    def use_test_surface(name: str, criterion_id: str, file_name: str) -> CriterionEntry:
        """Give a criterion a surface set that the project already has.

        Status 404 if the project has no such criterion or no such set.
        """
        with folder_in_use.writable_project(name) as store:
            return surface_sets.use_test_surface(store, name, criterion_id, file_name)

    @router.delete("/projects/{name}/criteria/{criterion_id}/test-surfaces/{file_name}", responses=CRITERION_RESPONSES)
    def remove_criterion_test_surface(name: str, criterion_id: str, file_name: str) -> CriterionEntry:
        """Take a surface set out of a criterion.

        The set stays in the project.
        """
        with folder_in_use.writable_project(name) as store:
            return surface_sets.remove_criterion_test_surface(store, name, criterion_id, file_name)

    @router.put("/projects/{name}/criteria/{criterion_id}/view-features", responses=CRITERION_RESPONSES)
    def pick_view_features(name: str, criterion_id: str, request: ViewFeaturePicksRequest) -> CriterionEntry:
        """Set the distant features that a Views criterion keeps in view.

        A criterion of another mode is refused. So is a feature that is unknown
        or named twice.
        """
        with folder_in_use.writable_project(name) as store:
            return view_feature_changes.pick_view_features(store, name, criterion_id, request.ids)

    @router.put("/projects/{name}/criteria/{criterion_id}/view-targets", responses=CRITERION_RESPONSES)
    def set_view_targets(name: str, criterion_id: str, request: ViewTargetPicksRequest) -> CriterionEntry:
        """Set what a Views criterion looks at: distant features or targets.

        Targets are surface sets that it keeps in view. `files` replaces the
        stored targets even if `look_at` is "features". The chosen features stay
        stored. A criterion of another mode is refused. So is a set that is
        unknown, named twice, or also a test surface of the criterion.
        """
        with folder_in_use.writable_project(name) as store:
            return surface_sets.set_view_targets(store, name, criterion_id, request.look_at, request.files)

    return router
