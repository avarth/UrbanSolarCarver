"""Requests about studies: their settings, their results and running them."""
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
        """Return the studies of a project with their states, and all metrics.

        A metric is not available if it needs a weather file, a location or a
        distant feature that the project does not have. Other missing inputs,
        such as the maximum volume, are reported in the state of each study.
        """
        store = folder_in_use.store
        store.open(name)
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
        """Add a study at the end of the list.

        The request has a metric, a criterion to copy from or the kind of a view
        study. Status 404 if there is no such criterion. Status 422 unless
        exactly one of the three is given. Also 422 if the metric or a setting
        is not valid, or if a test surface file cannot be read.
        """
        with folder_in_use.writable_project(name) as store:
            return study_changes.add_study(store, name, metric=request.metric, from_criterion=request.from_criterion, view_from=request.view_from)

    @router.put("/projects/{name}/studies/order", responses={409: ERROR_RESPONSES[409], 422: ERROR_RESPONSES[422]})
    def reorder_studies(name: str, request: ReorderStudiesRequest) -> list[StudyEntry]:
        """Put the studies in a new order.

        Status 422 unless `ids` has the id of each study once.
        """
        with folder_in_use.writable_project(name) as store:
            study_changes.reorder_studies(store, name, request.ids)
            return study_changes.studies(store, name)

    @router.patch("/projects/{name}/studies/{study_id}", responses=_STUDY_RESPONSES)
    def update_study(name: str, study_id: str, request: UpdateStudyRequest) -> StudyEntry:
        """Change the name, the metric, the settings or the target of a study.

        What is not sent stays, with two exceptions. A new metric changes the
        settings. `target` and `target_max` are removed if the metric or a
        setting that affects the result changes. `UpdateStudyRequest` says it in
        detail. Status 422 if a value is not valid.
        """
        target = request.target if "target" in request.model_fields_set else NOT_SENT
        target_max = request.target_max if "target_max" in request.model_fields_set else NOT_SENT
        with folder_in_use.writable_project(name) as store:
            return study_changes.update_study(store, name, study_id, name=request.name, metric=request.metric, values=request.values, target=target,
                                              target_max=target_max)

    @router.post("/projects/{name}/studies/{study_id}/duplicate", responses=_STUDY_RESPONSES)
    def duplicate_study(name: str, study_id: str) -> StudyEntry:
        """Add a copy of a study, without results, at the end of the list."""
        with folder_in_use.writable_project(name) as store:
            return study_changes.duplicate_study(store, name, study_id)

    @router.delete("/projects/{name}/studies/{study_id}", status_code=204, response_class=Response, responses=_STUDY_RESPONSES)
    def delete_study(name: str, study_id: str) -> Response:
        """Delete a study.

        Its results go to the recycle bin. On a drive without one they are
        deleted for good. Its test surface files stay in the project.
        """
        with folder_in_use.writable_project(name) as store:
            study_changes.delete_study(store, name, study_id)
        return Response(status_code=204)

    @router.post("/projects/{name}/studies/{study_id}/test-surfaces", responses=_STUDY_RESPONSES)
    def add_study_test_surface(name: str, study_id: str, file: UploadFile = File(...)) -> StudyEntry:
        """Add an uploaded file to the test surfaces of a study.

        A stored file with the same name is replaced, for all criteria and
        studies that use it. Status 422 if the file cannot be read, or if the
        study looks from the new building and takes no test surfaces.
        """
        data = file.file.read()
        with folder_in_use.writable_project(name) as store:
            return surface_sets.add_study_test_surface(store, name, study_id, file.filename or "", data)

    @router.put("/projects/{name}/studies/{study_id}/test-surfaces/{file_name}", responses=_STUDY_RESPONSES)
    def use_study_test_surface(name: str, study_id: str, file_name: str) -> StudyEntry:
        """Add a surface set of the project to the test surfaces of a study.

        A surface set is a stored file of test surfaces. Status 404 if there is
        no such study or set. Status 422 if a set of the study cannot be read,
        or if the study looks from the new building and takes no test surfaces.
        """
        with folder_in_use.writable_project(name) as store:
            return surface_sets.use_study_test_surface(store, name, study_id, file_name)

    @router.delete("/projects/{name}/studies/{study_id}/test-surfaces/{file_name}", responses=_STUDY_RESPONSES)
    def remove_study_test_surface(name: str, study_id: str, file_name: str) -> StudyEntry:
        """Take a surface set out of the test surfaces of a study.

        It stays in the project. Status 404 if the study does not use it.
        """
        with folder_in_use.writable_project(name) as store:
            return surface_sets.remove_study_test_surface(store, name, study_id, file_name)

    @router.get("/projects/{name}/studies/{study_id}/values", response_class=Response,
                responses={200: {"content": {"application/octet-stream": {}}}, 404: _STUDY_RESPONSES[404]})
    def study_values(name: str, study_id: str, points_key: str | None = None) -> Response:
        """Return the test points of the last result of a study, and the values.

        `study_values` in simulation.py explains the binary format. If
        `points_key` is that of the result, the reply leaves out the squares of
        the test points, because the app has them already. Status 404 if there
        is no such study or no result.
        """
        store = folder_in_use.store
        with store.project_lock(name):
            find_study(store.read_project_json(name), study_id)
            values = simulation.study_values(study_folder(store.open(name), study_id), points_key)
        if values is None:
            raise ProjectError(f"The study '{study_id}' has no result yet.", status_code=404)
        return Response(values, media_type="application/octet-stream", headers=NO_CACHE)

    @router.get("/projects/{name}/studies/{study_id}/sky-patches", responses={404: _STUDY_RESPONSES[404]})
    def study_sky_patches(name: str, study_id: str) -> SkyDome | None:
        """Return the weight of each sky patch in the last result of a study.

        Null for a metric that does not use the sky patches, such as sun hours
        or a view. Status 404 if there is no such study or no result.
        """
        store = folder_in_use.store
        with store.project_lock(name):
            find_study(store.read_project_json(name), study_id)
            folder = study_folder(store.open(name), study_id)
            if simulation.read_summary(folder) is None:
                raise ProjectError(f"The study '{study_id}' has no result yet.", status_code=404)
            return simulation.study_sky_patches(folder)

    @router.post("/projects/{name}/simulate", responses={404: {"model": ErrorDetailReply, "description": "There is no such project."}, **ERROR_RESPONSES})
    def simulate(name: str, study_id: str | None = None) -> StartRunReply:
        """Start the studies that have no result or one that is out of date.

        With `study_id`, only this study is considered. The progress is reported
        like that of a carving run. Status 404 if there is no such project or
        study. Status 409 if a run or a simulation of any project is active.
        Status 422 if there is no study, or if each one is up to date or cannot
        run. Also 422 if an input file is missing or cannot be read. The message
        gives the reason.
        """
        # The projects folder must not change meanwhile.
        with folder_in_use.folder_lock:
            state = folder_in_use.worker.start_simulation(name, study_id)
        return StartRunReply(status="started", run_id=state.run_id, stages=state.stages, criterion_stages={})

    return router
