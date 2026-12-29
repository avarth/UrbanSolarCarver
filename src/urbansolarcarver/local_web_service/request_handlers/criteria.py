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
        """The settings of one criterion with the shared ones, without the paths and device the service owns. It reads the stored
        settings only: the test surface files are not looked at, so it answers at once (the project detail looks at them for the stage status)."""
        store = folder_in_use.store
        with store.project_lock(name):
            entry = find_criterion(store.read_project_json(name), criterion_id)      # 404 for an unknown criterion
            return CriterionSettingsReply(criterion_id=entry.id, settings=project_config.read_settings(store, name, entry.id))

    @router.put("/projects/{name}/shared-settings", responses={409: ERROR_RESPONSES[409], 422: CONFIG_OR_MESSAGE_ERROR})
    def save_shared_settings(name: str, request: ConfigValuesRequest) -> ConfigReply:
        """Save the settings shared by the criteria (voxel size, north, ...); no mode is needed. A key that is a criterion's setting is
        refused (422, the fields named); a value that makes any criterion that is on invalid is refused too. The reply holds the shared
        settings as stored and the grid plan."""
        with folder_in_use.writable_project(name) as store:
            return project_config.write_shared_settings(store, name, request.values)

    @router.post("/projects/{name}/criteria", responses={409: ERROR_RESPONSES[409], 422: CONFIG_OR_MESSAGE_ERROR})
    def add_criterion(name: str, request: CreateCriterionRequest) -> CriterionEntry:
        """Add a criterion of a mode at the end of the chain, with the mode's starting values and no test surfaces."""
        with folder_in_use.writable_project(name) as store:
            return criterion_changes.add_criterion(store, name, request.mode, request.name)

    @router.patch("/projects/{name}/criteria/{criterion_id}", responses={**CRITERION_RESPONSES, 422: CONFIG_OR_MESSAGE_ERROR})
    def update_criterion(name: str, criterion_id: str, request: UpdateCriterionRequest) -> CriterionEntry:
        """Change the name, colour, bypass, settings or Which hours count (energy_weighted) of a criterion; what is not sent stays.

        *values* replace the criterion's settings on top of the starting values of their mode. The shared settings
        among them are ignored: they are saved with PUT /projects/{name}/shared-settings. A bad name or colour is 422 with a
        message; settings that do not validate are 422 with the fields. Nothing changes then.
        """
        with folder_in_use.writable_project(name) as store:
            return criterion_changes.update_criterion(store, name, criterion_id, name=request.name, colour=request.colour,
                                                      bypassed=request.bypassed, values=request.values, energy_weighted=request.energy_weighted)

    @router.delete("/projects/{name}/criteria/{criterion_id}", status_code=204, response_class=Response,
                   responses=CRITERION_RESPONSES)
    def delete_criterion(name: str, criterion_id: str) -> Response:
        """Remove a criterion with its results and its joined test surface file; its id is not used again. The only criterion of a
        project is not removed (422)."""
        with folder_in_use.writable_project(name) as store:
            criterion_changes.delete_criterion(store, name, criterion_id)
        return Response(status_code=204)

    @router.post("/projects/{name}/criteria/{criterion_id}/duplicate", responses=CRITERION_RESPONSES)
    def duplicate_criterion(name: str, criterion_id: str) -> CriterionEntry:
        """Add a copy of a criterion, with its settings and test surfaces, at the end of the chain."""
        with folder_in_use.writable_project(name) as store:
            return criterion_changes.duplicate_criterion(store, name, criterion_id)

    @router.put("/projects/{name}/criteria/order", responses={409: ERROR_RESPONSES[409], 422: ERROR_RESPONSES[422]})
    def reorder_criteria(name: str, request: CriterionOrderRequest) -> list[CriterionEntry]:
        """Put the criteria in the order of *ids*, which names each criterion once (else 422)."""
        with folder_in_use.writable_project(name) as store:
            criterion_changes.reorder_criteria(store, name, request.ids)
            return store.criteria(name)

    @router.post("/projects/{name}/criteria/{criterion_id}/test-surfaces", responses=CRITERION_RESPONSES)
    def add_criterion_test_surface(name: str, criterion_id: str, file: UploadFile = File(...)) -> CriterionEntry:
        """Add an uploaded test surface file to a criterion (multipart, as the inputs upload)."""
        data = file.file.read()
        with folder_in_use.writable_project(name) as store:
            return surface_sets.add_criterion_test_surface(store, name, criterion_id, file.filename or "", data)

    @router.put("/projects/{name}/criteria/{criterion_id}/test-surfaces/{file_name}", responses=CRITERION_RESPONSES)
    def use_test_surface(name: str, criterion_id: str, file_name: str) -> CriterionEntry:
        """Let a criterion use a test surface file that is stored already (404 when it is not)."""
        with folder_in_use.writable_project(name) as store:
            return surface_sets.use_test_surface(store, name, criterion_id, file_name)

    @router.delete("/projects/{name}/criteria/{criterion_id}/test-surfaces/{file_name}", responses=CRITERION_RESPONSES)
    def remove_criterion_test_surface(name: str, criterion_id: str, file_name: str) -> CriterionEntry:
        """Take a test surface file out of a criterion; the stored file is deleted when no criterion uses it any more."""
        with folder_in_use.writable_project(name) as store:
            return surface_sets.remove_criterion_test_surface(store, name, criterion_id, file_name)

    @router.put("/projects/{name}/criteria/{criterion_id}/view-features", responses=CRITERION_RESPONSES)
    def pick_view_features(name: str, criterion_id: str, request: ViewFeaturePicksRequest) -> CriterionEntry:
        """The view features a Views criterion keeps in view, in order; 422 for a criterion of another mode or an id without a feature."""
        with folder_in_use.writable_project(name) as store:
            return view_feature_changes.pick_view_features(store, name, criterion_id, request.ids)

    @router.put("/projects/{name}/criteria/{criterion_id}/view-targets", responses=CRITERION_RESPONSES)
    def set_view_targets(name: str, criterion_id: str, request: ViewTargetPicksRequest) -> CriterionEntry:
        """What a Views criterion looks at (distant features or targets) and the surface sets it looks at as targets, in order; both
        kinds of picks are kept, config.yaml gets the kind looked at. 422 for a criterion of another mode, a file that is not a stored
        surface set, a file given twice, or a test surface of the criterion."""
        with folder_in_use.writable_project(name) as store:
            return surface_sets.set_view_targets(store, name, criterion_id, request.look_at, request.files)

    return router
