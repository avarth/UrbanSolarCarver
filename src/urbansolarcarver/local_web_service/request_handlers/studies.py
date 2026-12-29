"""Requests about studies: their settings, results and simulation."""
from __future__ import annotations

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import Response

from .. import project_location, simulation, study_changes, surface_sets
from ..api_models import (
    AddStudyRequest, ErrorDetailReply, ReorderStudiesRequest, SkyDome, StartRunReply, StudiesReply, StudyEntry, StudyWithState,
    UpdateStudyRequest,
)
from ..projects import ProjectError
from ..studies import NOT_SENT, find_study, metric_infos, painted_features, study_folder
from .shared import ERROR_RESPONSES, NO_CACHE, ProjectsFolderInUse

_STUDY_RESPONSES = {
    404: {"model": ErrorDetailReply, "description": "There is no such study."},
    **ERROR_RESPONSES,
}


def build_router(folder_in_use: ProjectsFolderInUse) -> APIRouter:
    """Return the routes of this file."""
    router = APIRouter()

    @router.get("/projects/{name}/studies", responses={404: _STUDY_RESPONSES[404]})
    def list_studies(name: str) -> StudiesReply:
        """The studies of the project in order, and the metrics a study can show (those that need the weather file are not available
        without one)."""
        store = folder_in_use.store
        store.open(name)        # 404 for an unknown project
        folder_in_use.refresh_changed_inputs(name)
        with store.project_lock(name):
            studies = []
            for study in study_changes.studies(store, name):
                state, reason = simulation.study_state(store, name, study)
                studies.append(StudyWithState(entry=study, state=state, reason=reason,
                                              steep_share=simulation.shown_steep_share(store, name, study, state),
                                              geometries=simulation.result_geometries(store, name, study.id)))
            return StudiesReply(studies=studies, metrics=metric_infos(store.weather_file_path(name) is not None,
                                                                      project_location.site_location(store, name) is not None,
                                                                      bool(painted_features(store.read_project_json(name)))))

    @router.post("/projects/{name}/studies", responses={**_STUDY_RESPONSES, 404: {"model": ErrorDetailReply, "description": "There is no such criterion."}})
    def add_study(name: str, request: AddStudyRequest) -> StudyEntry:
        """Add a study from a metric (its default period and settings, no test surface files), like a criterion (its metric, period,
        mode settings and test surface file names), or a view study of a kind. None or more than one is 422."""
        with folder_in_use.writable_project(name) as store:
            return study_changes.add_study(store, name, metric=request.metric, from_criterion=request.from_criterion, view_from=request.view_from)

    @router.put("/projects/{name}/studies/order", responses={409: ERROR_RESPONSES[409], 422: ERROR_RESPONSES[422]})
    def reorder_studies(name: str, request: ReorderStudiesRequest) -> list[StudyEntry]:
        """Put the studies in the order of *ids*, which names each study once (else 422)."""
        with folder_in_use.writable_project(name) as store:
            study_changes.reorder_studies(store, name, request.ids)
            return study_changes.studies(store, name)

    @router.patch("/projects/{name}/studies/{study_id}", responses=_STUDY_RESPONSES)
    def update_study(name: str, study_id: str, request: UpdateStudyRequest) -> StudyEntry:
        """Change the name, metric, settings or target of a study; what is not sent stays. A new metric resets the settings to its
        defaults (the keys both have keep their values); *values* then change settings. A target of null removes the target."""
        target = request.target if "target" in request.model_fields_set else NOT_SENT
        target_max = request.target_max if "target_max" in request.model_fields_set else NOT_SENT
        with folder_in_use.writable_project(name) as store:
            return study_changes.update_study(store, name, study_id, name=request.name, metric=request.metric, values=request.values, target=target,
                                              target_max=target_max)

    @router.post("/projects/{name}/studies/{study_id}/duplicate", responses=_STUDY_RESPONSES)
    def duplicate_study(name: str, study_id: str) -> StudyEntry:
        """Add a copy of a study (its metric, settings and test surface files, not its results) at the end of the list."""
        with folder_in_use.writable_project(name) as store:
            return study_changes.duplicate_study(store, name, study_id)

    @router.delete("/projects/{name}/studies/{study_id}", status_code=204, response_class=Response, responses=_STUDY_RESPONSES)
    def delete_study(name: str, study_id: str) -> Response:
        """Remove a study and move its results folder to the recycle bin; its id is not used again."""
        with folder_in_use.writable_project(name) as store:
            study_changes.delete_study(store, name, study_id)
        return Response(status_code=204)

    @router.post("/projects/{name}/studies/{study_id}/test-surfaces", responses=_STUDY_RESPONSES)
    def add_study_test_surface(name: str, study_id: str, file: UploadFile = File(...)) -> StudyEntry:
        """Add an uploaded test surface file to a study (multipart, as a criterion's); a stored file of that name is replaced."""
        data = file.file.read()
        with folder_in_use.writable_project(name) as store:
            return surface_sets.add_study_test_surface(store, name, study_id, file.filename or "", data)

    @router.put("/projects/{name}/studies/{study_id}/test-surfaces/{file_name}", responses=_STUDY_RESPONSES)
    def use_study_test_surface(name: str, study_id: str, file_name: str) -> StudyEntry:
        """Let a study use a test surface file that is stored already (404 when it is not)."""
        with folder_in_use.writable_project(name) as store:
            return surface_sets.use_study_test_surface(store, name, study_id, file_name)

    @router.delete("/projects/{name}/studies/{study_id}/test-surfaces/{file_name}", responses=_STUDY_RESPONSES)
    def remove_study_test_surface(name: str, study_id: str, file_name: str) -> StudyEntry:
        """Take a test surface file out of a study; the stored file goes to the recycle bin when no criterion or study lists it."""
        with folder_in_use.writable_project(name) as store:
            return surface_sets.remove_study_test_surface(store, name, study_id, file_name)

    @router.get("/projects/{name}/studies/{study_id}/values", response_class=Response,
                responses={200: {"content": {"application/octet-stream": {}}}, 404: _STUDY_RESPONSES[404]})
    def study_values(name: str, study_id: str, points_key: str | None = None) -> Response:
        """The test point patches of the study's last result and the values of each column (layout in simulation.study_values);
        the patches are left out when *points_key* is the result's (the page holds them already). 404 for an unknown study or one
        without a result."""
        store = folder_in_use.store
        with store.project_lock(name):
            find_study(store.read_project_json(name), study_id)
            values = simulation.study_values(study_folder(store.open(name), study_id), points_key)
        if values is None:
            raise ProjectError(f"The study '{study_id}' has no result yet.", status_code=404)
        return Response(values, media_type="application/octet-stream", headers=NO_CACHE)

    @router.get("/projects/{name}/studies/{study_id}/sky-patches", responses={404: _STUDY_RESPONSES[404]})
    def study_sky_patches(name: str, study_id: str) -> SkyDome | None:
        """The sky patches of the study's last result with the value each carried for its metric; null for a result without them, or a
        sun hours study (its directions are sun positions); 404 for an unknown study or one without a result."""
        store = folder_in_use.store
        with store.project_lock(name):
            find_study(store.read_project_json(name), study_id)
            folder = study_folder(store.open(name), study_id)
            if simulation.read_summary(folder) is None:
                raise ProjectError(f"The study '{study_id}' has no result yet.", status_code=404)
            return simulation.study_sky_patches(folder)

    @router.post("/projects/{name}/simulate", responses={404: {"model": ErrorDetailReply, "description": "There is no such project."}, **ERROR_RESPONSES})
    def simulate(name: str, study_id: str | None = None) -> StartRunReply:
        """Run the studies that need a run (no result, or one out of date), one job of the run worker (stage "simulate"); its
        events are read as a run's. With *study_id*, only that study. 409 while any run or simulation is active, 422 when none is
        left to run (the message names each study that cannot run and why, or says that the results are up to date)."""
        with folder_in_use.folder_lock:     # not while the projects folder is being switched
            state = folder_in_use.worker.start_simulation(name, study_id)
        return StartRunReply(status="started", run_id=state.run_id, stages=state.stages, criterion_stages={})

    return router
