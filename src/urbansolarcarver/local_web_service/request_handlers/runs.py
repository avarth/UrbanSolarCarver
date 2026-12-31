"""Requests that start, cancel or follow a run, and requests for its results.

The WebSocket handler is asynchronous and waits for events in a thread.
"""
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
        return folder_in_use.store.open(name) / RUN_FOLDER

    @router.post("/projects/{name}/runs", responses={409: ERROR_RESPONSES[409], 422: {"model": MissingInputsReply}})
    def start_run(name: str, request: StartRunRequest) -> StartRunReply:
        unknown_stages = [stage for stage in request.produce if stage not in PIPELINE_STAGES]
        if unknown_stages or not request.produce:
            raise ProjectError(f"'produce' names one or more of {', '.join(PIPELINE_STAGES)}; got {request.produce}.", status_code=422)
        with folder_in_use.folder_lock:     # not while the projects folder is being switched
            return folder_in_use.worker.start(name, request.produce)

    @router.post("/runs/{run_id}/cancel")
    def cancel_run(run_id: str) -> CancelRunReply:
        if folder_in_use.worker.run_state(run_id) is None:
            raise ProjectError(f"There is no run '{run_id}'.", status_code=404)
        return CancelRunReply(cancelled=folder_in_use.worker.cancel(run_id))

    @router.websocket("/runs/{run_id}/events")
    async def run_events(websocket: WebSocket, run_id: str) -> None:
        """Every event of the run from the first, then new ones as they come; closes after the run's last event."""
        run_state = folder_in_use.worker.run_state(run_id)
        if run_state is None:
            await websocket.accept()    # accepted, then closed: a close before the accept would reach the browser as 1006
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
            return      # the browser left; the run goes on and a new connection reads its events from the start

    @router.get("/projects/{name}/run/summary")
    def run_summary(name: str) -> RunSummary:
        return build_run_summary(folder_in_use.store, name)

    @router.get("/projects/{name}/run/sky-patches")
    def run_sky_patches(name: str, criterion: str | None = Query(None, description=RESULTS_CRITERION_QUERY_DESCRIPTION)) -> SkyDome | None:
        """The sky patches of a criterion's run (default: the last criterion that is on); null for a run without them (time-based and
        tilted plane runs). 404 for a criterion that has not run."""
        return build_sky_dome(folder_in_use.store, name, criterion)

    @router.get("/projects/{name}/run/view-squares")
    def run_view_squares(name: str, criterion: str | None = Query(None, description=RESULTS_CRITERION_QUERY_DESCRIPTION)) -> ViewSquaresResult | None:
        """Per feature of a Views criterion's run (default: the last criterion that is on), its squares and the share of each the test
        points still see after carving; null for a run without them (another mode, or an older preprocessing folder). 404 for a
        criterion that has not been carved."""
        return build_view_squares(folder_in_use.store, name, criterion)

    @router.get("/projects/{name}/run/view-targets")
    def run_view_targets(name: str, criterion: str | None = Query(None, description=RESULTS_CRITERION_QUERY_DESCRIPTION)) -> ViewTargetsResult | None:
        """Per target of a Views criterion's run that looked at targets (default: the last criterion that is on), the patches of its
        samples and the share of each the test points still see after carving (null where no test point sees it on an empty site);
        null for a run without them (another mode, or a run that looked at distant features). 404 for a criterion that has not been
        carved."""
        return build_view_targets(folder_in_use.store, name, criterion)

    @router.get("/projects/{name}/run/skipped-surfaces")
    def run_skipped_surfaces(name: str, criterion: str | None = Query(None, description=RESULTS_CRITERION_QUERY_DESCRIPTION)) -> SkippedSurfaces | None:
        """The test surfaces a criterion's run left out (default: the last criterion that is on), with the reason; null when it left
        none out. 404 for a criterion that has not run."""
        return build_skipped_surfaces(folder_in_use.store, name, criterion)

    @router.get("/projects/{name}/run/score-points", response_class=Response, responses={200: {"content": {"application/octet-stream": {}}}})
    def run_score_points(name: str, criterion: str | None = Query(None, description=RESULTS_CRITERION_QUERY_DESCRIPTION)) -> Response:
        """The score layer of a criterion's run (default: the last criterion that is on)."""
        return Response(build_score_points(folder_in_use.store, name, criterion), media_type="application/octet-stream", headers=NO_CACHE)

    @router.get("/projects/{name}/run/carved-by-criterion", response_class=Response, responses={200: {"content": {"application/octet-stream": {}}}})
    def run_carved_by_criterion(name: str) -> Response:
        """Which criterion removed each voxel of the grid (layout in score_points.py); 404 until every criterion that is on has run."""
        return Response(build_carved_by_criterion(folder_in_use.store, name), media_type="application/octet-stream", headers=NO_CACHE)

    @router.get("/projects/{name}/run/files/{path:path}")
    def run_file(name: str, path: str) -> FileResponse:
        run_folder = run_folder_of(name).resolve()
        file_path, inside_run_folder = run_folder, False
        if not leaves_the_folder(path):        # before the lookup, not after it
            with contextlib.suppress(OSError, ValueError):
                file_path = (run_folder / path).resolve()       # a link in the run folder could still lead out of it
                inside_run_folder = file_path.is_relative_to(run_folder) and file_path.is_file()
        if not inside_run_folder:
            raise ProjectError(f"There is no result file '{path}'.", status_code=404)
        return FileResponse(file_path, headers=NO_CACHE)

    return router
