"""Answer requests to start, cancel or follow a run and for its results."""
from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response

from ...settings.stage_settings import PIPELINE_STAGES
from ..api_models import (
    CancelRunReply, MissingInputsReply, RunSummary, SkippedSurfaces, SkyDome, StartRunReply, StartRunRequest, ViewSquaresResult,
    ViewTargetsResult,
)
from ..projects import ProjectError, RUN_FOLDER
from ..run_summary import build_run_summary, build_skipped_surfaces, build_sky_dome, build_view_squares, build_view_targets
from ..score_points import build_carved_by_criterion, build_score_points
from .shared import ERROR_RESPONSES, NO_CACHE, ProjectsFolderInUse, leaves_the_folder

WEBSOCKET_CLOSE_UNKNOWN_RUN = 4404
LAST_EVENT_TYPES = ("run_finished", "run_failed", "run_cancelled")
EVENT_WAIT_SECONDS = 1.0
RESULTS_CRITERION_QUERY_DESCRIPTION = "The id of a criterion; the last criterion that is on when omitted."


def build_router(folder_in_use: ProjectsFolderInUse) -> APIRouter:
    """Return the routes of this file."""
    router = APIRouter()

    def run_folder_of(name: str) -> Path:
        """Return the folder with the results of a project."""
        return folder_in_use.store.open(name) / RUN_FOLDER

    @router.post("/projects/{name}/runs", responses={409: ERROR_RESPONSES[409], 422: {"model": MissingInputsReply}})
    def start_run(name: str, request: StartRunRequest) -> StartRunReply:
        """Start a run that brings some results up to date.

        Status 404 if there is no such project. Status 409 while a run or a
        simulation is active, also one of another project. Status 422 in these
        cases:

        - `produce` is empty or names an unknown stage.
        - An input is missing or cannot be read.
        - All criteria are bypassed.
        - The settings are not valid.
        """
        unknown_stages = [stage for stage in request.produce if stage not in PIPELINE_STAGES]
        if unknown_stages or not request.produce:
            raise ProjectError(f"'produce' names one or more of {', '.join(PIPELINE_STAGES)}; got {request.produce}.", status_code=422)
        # The projects folder must not change meanwhile.
        with folder_in_use.folder_lock:
            return folder_in_use.worker.start(name, request.produce)

    @router.post("/runs/{run_id}/cancel")
    def cancel_run(run_id: str) -> CancelRunReply:
        """Ask a run or a simulation to stop.

        `cancelled` is false if it has already ended. Status 404 if there is no
        such run.
        """
        if folder_in_use.worker.run_state(run_id) is None:
            raise ProjectError(f"There is no run '{run_id}'.", status_code=404)
        return CancelRunReply(cancelled=folder_in_use.worker.cancel(run_id))

    @router.websocket("/runs/{run_id}/events")
    async def run_events(websocket: WebSocket, run_id: str) -> None:
        """Send all events of a run so far and then each new one.

        The connection is closed after the last event of the run.
        """
        run_state = folder_in_use.worker.run_state(run_id)
        if run_state is None:
            # `SecurityMiddleware` explains why it is accepted first.
            await websocket.accept()
            await websocket.close(code=WEBSOCKET_CLOSE_UNKNOWN_RUN)
            return
        await websocket.accept()
        events_sent = 0
        try:
            while True:
                new_events = await asyncio.to_thread(run_state.wait_for_events, events_sent, EVENT_WAIT_SECONDS)
                for event in new_events:
                    await websocket.send_json(event)
                events_sent += len(new_events)
                if any(event["type"] in LAST_EVENT_TYPES for event in new_events):
                    break
            await websocket.close()
        except WebSocketDisconnect:
            return

    @router.get("/projects/{name}/run/summary")
    def run_summary(name: str) -> RunSummary:
        """Return the figures of all stages."""
        return build_run_summary(folder_in_use.store, name)

    @router.get("/projects/{name}/run/sky-patches")
    def run_sky_patches(name: str, criterion: str | None = Query(None, description=RESULTS_CRITERION_QUERY_DESCRIPTION)) -> SkyDome | None:
        """Return the weights of the sky patches in the run of a criterion.

        null for sun hours, tilted plane and Views, which have none. Status 404
        if the criterion has no result.
        """
        return build_sky_dome(folder_in_use.store, name, criterion)

    @router.get("/projects/{name}/run/view-squares")
    def run_view_squares(name: str, criterion: str | None = Query(None, description=RESULTS_CRITERION_QUERY_DESCRIPTION)) -> ViewSquaresResult | None:
        """Return the view kept of each square of the distant features.

        null if the criterion did not look at distant features, or for a run of
        an older version. Status 404 if the criterion has no result.
        """
        return build_view_squares(folder_in_use.store, name, criterion)

    @router.get("/projects/{name}/run/view-targets")
    def run_view_targets(name: str, criterion: str | None = Query(None, description=RESULTS_CRITERION_QUERY_DESCRIPTION)) -> ViewTargetsResult | None:
        """Return the view kept of each sample on the view targets.

        null if the criterion did not look at targets. Status 404 if the
        criterion has no result.
        """
        return build_view_targets(folder_in_use.store, name, criterion)

    @router.get("/projects/{name}/run/skipped-surfaces")
    def run_skipped_surfaces(name: str, criterion: str | None = Query(None, description=RESULTS_CRITERION_QUERY_DESCRIPTION)) -> SkippedSurfaces | None:
        """Return the test surfaces that the run of a criterion has left out.

        Each has its reason. null if none was left out. Status 404 if the
        criterion has no result.
        """
        return build_skipped_surfaces(folder_in_use.store, name, criterion)

    @router.get("/projects/{name}/run/score-points", response_class=Response, responses={200: {"content": {"application/octet-stream": {}}}})
    def run_score_points(name: str, criterion: str | None = Query(None, description=RESULTS_CRITERION_QUERY_DESCRIPTION)) -> Response:
        """Return the scores of the voxels in a binary format.

        `build_score_points` in score_points.py describes the format. Status 404
        if the criterion has no result.
        """
        return Response(build_score_points(folder_in_use.store, name, criterion), media_type="application/octet-stream", headers=NO_CACHE)

    @router.get("/projects/{name}/run/carved-by-criterion", response_class=Response, responses={200: {"content": {"application/octet-stream": {}}}})
    def run_carved_by_criterion(name: str) -> Response:
        """Return which criterion removed each voxel, in a binary format.

        `build_carved_by_criterion` in score_points.py describes the format.
        Status 404 if a criterion has no result.
        """
        return Response(build_carved_by_criterion(folder_in_use.store, name), media_type="application/octet-stream", headers=NO_CACHE)

    @router.get("/projects/{name}/run/files/{path:path}")
    def run_file(name: str, path: str) -> FileResponse:
        """Return a file with a result. Status 404 if it does not exist.

        `path` is relative to the folder of the run.
        """
        run_folder = run_folder_of(name).resolve()
        file_path, inside_run_folder = run_folder, False
        if not leaves_the_folder(path):
            with contextlib.suppress(OSError, ValueError):
                # A link in the folder could still lead out of it.
                file_path = (run_folder / path).resolve()
                inside_run_folder = file_path.is_relative_to(run_folder) and file_path.is_file()
        if not inside_run_folder:
            raise ProjectError(f"There is no result file '{path}'.", status_code=404)
        return FileResponse(file_path, headers=NO_CACHE)

    return router
