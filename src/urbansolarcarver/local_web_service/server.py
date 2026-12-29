"""The HTTP service of the local browser app: security checks, routes, run events and the built front-end.

``create_app`` builds the FastAPI application. One ProjectStore is shared by every route and the run worker,
so their per-project locks serialize requests that touch the same project. Change folder replaces the store and
the worker together (``_ProjectsFolderInUse``); the routes read them from there on every request. The routes are plain functions that
FastAPI runs on its thread pool; only the WebSocket handler is asynchronous, and it waits for events in a thread.
Importing this module does not import torch (the engine is imported when the first run starts).
"""
from __future__ import annotations

import asyncio
import contextlib
import hmac
import logging
import os
import tempfile
import threading
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Union, get_args
from urllib.parse import parse_qs

from fastapi import APIRouter, FastAPI, File, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from .. import __version__
from ..errors import ConfigError
from ..mode_registry import MODES, ModeSpec
from ..pydantic_schemas import UserConfig
from ..stage_settings import PIPELINE_STAGES
from . import base_image, context_blocks, facing_into_mass, folder_picker, inspection, location_data, project_move, project_pictures, simulation, site_import, site_input, sun_study, typical_building, user_preferences, view_features
from .api_models import (
    CarvingUpdatesRequest, ReportViewRequest, DrawnSurfaceRequest, FacingIntoMassReply, GroundOutline, OutlinesReply, PickedSurfacesRequest, SurfacePicksReply, SurfaceSetNameRequest, TerrainHeightsReply,
    TerrainHeightsRequest,
)
from .api_models import (
    NEW_PROJECT_MODE,
    BaseImageAlignmentRequest, BaseImageOpacityRequest, BaseImageReply, RestoreBaseImageRequest,
    ContextBlocksReply, ContextBlocksRequest,
    CancelRunReply, ColdPeriodReply, ConfigErrorReply, ConfigReply, ConfigValuesRequest, CreateCriterionRequest, CreateProjectRequest,
    CriterionEntry, CriterionOrderRequest, CriterionSettingsReply, ErrorDetailReply, ExampleInfo, ExampleProject, FieldErrorReply, HealthReply, InputFileInfo, InputFilesReply, InspectedFile, InspectReply, MissingInputsReply, ModeInfo, ProjectDetail, RemovedInputsReply, RestoreOriginalRequest, RestoreRemovedInputRequest,
    MoveProjectsReply, ProjectsFolderChoiceReply, ProjectsFolderReply, ProjectsFolderSource, ProjectSummary, RenameProjectRequest, RunSummary, SkippedSurfaces, SkyDome, StageStatusReply, StartRunReply, StartRunRequest, StoredFileChangedReply, SunChart, SunPath, SunPositions, TurnSurfacesRequest,
    UpdateCriterionRequest, AddStudyRequest, ReorderStudiesRequest, StudiesReply, StudyEntry, StudyWithState, UpdateStudyRequest,
    NewLibraryEntryRequest, TypicalBuildingLibraryEntry, TypicalBuildingReply, TypicalBuildingRequest, TypicalBuildingWeightsReply,
    TypicalBuildingProgressReply, UpdateLibraryEntryRequest, MaxVolumeSourceRequest, SitesReply, SitesRequest, HeightsJson,
    ViewFeaturePicksRequest, ViewFeaturesBody, ViewFeaturesReply, ViewSquaresResult, ViewTargetPicksRequest, ViewTargetsResult,
)
from .criteria import CRITERION_SETTINGS, active_criteria, find_criterion
from .example_catalog import EXAMPLE_PROJECTS_FOLDER, EXAMPLE_WEATHER_FILE_NAME, read_examples
from .folder_picker import FolderPickerUnavailable
from .gpu_warm_up import GpuWarmUp
from .projects import (
    CONFIG_FILE_NAME, MESH_ROLES, RUN_FOLDER, WEATHER_ROLE, CriterionConfigError, GridOverBudget, ProjectError, ProjectStore, example_of_project,
    validate_project_name,
)
from .run_summary import build_run_summary, build_skipped_surfaces, build_sky_dome, build_view_squares, build_view_targets, sun_path_for_config
from .run_worker import MissingInputs, RunConflict, RunWorker
from .score_points import build_carved_by_criterion, build_score_points
from .stage_records import stage_status_reply
from .studies import NOT_SENT, PERSON_SETTING_KEYS, find_study, metric_infos, painted_features, study_folder

_log = logging.getLogger(__name__)
API_PREFIX = "/api"
TOKEN_HEADER = "X-USC-Token"
TOKEN_QUERY_PARAMETER = "token"
WEBSOCKET_CLOSE_UNAUTHORIZED = 4401     # no or wrong token
WEBSOCKET_CLOSE_FORBIDDEN = 4403        # Host header that is not this machine
WEBSOCKET_CLOSE_UNKNOWN_RUN = 4404
LAST_EVENT_TYPES = ("run_finished", "run_failed", "run_cancelled")
EVENT_WAIT_SECONDS = 1.0
DEFAULT_STATIC_FOLDER = Path(__file__).resolve().parent.parent / "ui_static"
NO_CACHE = {"Cache-Control": "no-cache"}    # a result file is rewritten by the next run, so the browser asks each time

_ERROR_RESPONSES = {
    409: {"model": ErrorDetailReply, "description": "A run of this project is active."},
    422: {"model": ErrorDetailReply, "description": "The request cannot be served as sent."},
}
# A turn or a restore of a test surface file in Inspect: a run is active, or the stored file is not the version named.
_STORED_FILE_CHANGED_RESPONSE = {
    "model": Union[StoredFileChangedReply, ErrorDetailReply],
    "description": "A run of this project is active, or the file changed in the project folder since Inspect read it (stored_file_changed).",
}
_CRITERION_RESPONSES = {
    404: {"model": ErrorDetailReply, "description": "There is no such criterion."},
    **_ERROR_RESPONSES,
}
_STUDY_RESPONSES = {
    404: {"model": ErrorDetailReply, "description": "There is no such study."},
    **_ERROR_RESPONSES,
}
_LIBRARY_RESPONSES = {
    404: {"model": ErrorDetailReply, "description": "There is no such building in the library."},
    409: {"model": ErrorDetailReply, "description": "The entry is an example (read-only), or the name is in use."},
    422: {"model": ConfigErrorReply, "description": "A value or the name is not valid (the fields)."},
}
_CONFIG_OR_MESSAGE_ERROR = {
    "model": Union[ConfigErrorReply, ErrorDetailReply],
    "description": "Settings that do not validate (the fields), or a request that cannot be served as sent (a message).",
}
TIME_BASIS_QUERY_DESCRIPTION = ("The clock the times are read in: standard (the weather file's local standard time), daylight_saving "
                                "(an hour ahead) or solar (true solar time, noon when the sun crosses the meridian).")
SUN_PATH_CRITERION_QUERY_DESCRIPTION = "The id of a criterion; the first criterion that is on when omitted (the first one when none is)."
RESULTS_CRITERION_QUERY_DESCRIPTION = "The id of a criterion; the last criterion that is on when omitted."
DROP_TARGET_PICKS_QUERY_DESCRIPTION = ("A surface set that criteria pick as a view target: remove it all the same and take it out of their "
                                       "view targets (the user said yes). Without it such a removal is refused, naming the criteria.")


class SecurityMiddleware:
    """Refuses a request whose Host header is not this machine's service address (403), and an API request without the token (401).

    The Host check stops a web page on another site from reaching the service through DNS rebinding; the
    token, which only the launch URL carries, stops other programs and pages from using the API.
    A WebSocket is refused after the checks and before any event is sent: it is accepted (which sends no data) and closed at once
    with a code the app can tell apart, because a server answers a close before the accept with an HTTP 403 that a browser reports as 1006.
    The token travels in a header for HTTP and in the query string for a WebSocket (a browser cannot set a header there).
    """

    def __init__(self, app: ASGIApp, token: str, port: int):
        self._app = app
        self._token = token.encode("utf-8")
        self._allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self._app(scope, receive, send)
            return
        if Headers(scope=scope).get("host", "").lower() not in self._allowed_hosts:
            await self._refuse(scope, receive, send, 403, WEBSOCKET_CLOSE_FORBIDDEN, "The Host header is not this service's address.")
        elif self._is_api_path(scope["path"]) and not self._has_token(scope):
            await self._refuse(scope, receive, send, 401, WEBSOCKET_CLOSE_UNAUTHORIZED, "The access token is missing or wrong.")
        else:
            await self._app(scope, receive, send)

    @staticmethod
    def _is_api_path(path: str) -> bool:
        return path == API_PREFIX or path.startswith(API_PREFIX + "/")

    def _has_token(self, scope: Scope) -> bool:
        if scope["type"] == "websocket":
            query = parse_qs(scope["query_string"].decode("latin-1"))
            provided = query.get(TOKEN_QUERY_PARAMETER, [""])[0]
        else:
            provided = Headers(scope=scope).get(TOKEN_HEADER, "")
        return hmac.compare_digest(provided.encode("utf-8"), self._token)

    @staticmethod
    async def _refuse(scope: Scope, receive: Receive, send: Send, status_code: int, websocket_close_code: int, message: str) -> None:
        if scope["type"] == "websocket":
            await receive()     # the connect message, which the protocol has the application read before it answers
            await send({"type": "websocket.accept"})
            await send({"type": "websocket.close", "code": websocket_close_code, "reason": message})
        else:
            await JSONResponse({"detail": message}, status_code=status_code)(scope, receive, send)


@dataclass(frozen=True)
class _FolderState:
    store: ProjectStore
    worker: RunWorker
    source: ProjectsFolderSource


class _ProjectsFolderInUse:
    """The store and the run worker of the projects folder in use, and the switch to another folder.

    Routes read ``store`` and ``worker`` from here on every request, so they follow a switch. ``folder_lock`` makes
    starting a run and switching the folder exclusive: a run starts while holding it, and a switch checks for an active
    run and swaps while holding it.
    """

    def __init__(self, store: ProjectStore, worker: RunWorker, source: ProjectsFolderSource, device: str):
        self._current = _FolderState(store, worker, source)     # replaced whole, so a reader never sees a store of one folder with a worker of another
        self._device = device
        self._store_before: ProjectStore | None = None          # of the folder used before the last switch, whose projects can be moved here
        self.folder_lock = threading.Lock()
        self.picker_lock = threading.Lock()     # one folder picker at a time

    @property
    def store(self) -> ProjectStore:
        return self._current.store

    @property
    def worker(self) -> RunWorker:
        return self._current.worker

    @property
    def source(self) -> ProjectsFolderSource:
        return self._current.source

    def can_change(self) -> bool:
        return self._current.worker.active_project() is None

    def refuse_unless_changeable(self) -> None:
        """Raises ProjectError (409) when a run is active."""
        active_project = self._current.worker.active_project()
        if active_project is not None:
            raise ProjectError(f"A run of project '{active_project}' is active. Wait for it to finish or cancel it before changing the projects folder.",
                               status_code=409)

    def switch_to(self, folder: Path) -> None:
        """Remember *folder*, then use it: a new store, and a worker that keeps the engine handler and the compute session.

        Raises ProjectError: 409 when a run is active, 422 when the folder cannot be made or remembered. Nothing changes then.
        """
        with self.folder_lock:
            self.refuse_unless_changeable()
            try:
                user_preferences.write_projects_folder_preference(folder)
            except OSError as error:
                raise ProjectError(f"The folder {folder} cannot be used as the projects folder: {error}", status_code=422) from error
            store, earlier = ProjectStore(folder, self._device), self.store
            self._current = _FolderState(store, self._current.worker.for_store(store), "preference")
            if earlier.projects_folder.resolve() != folder.resolve():
                self._store_before = earlier

    def move_projects_here(self) -> MoveProjectsReply:
        """Move the projects of the folder used before to the one in use. No run starts and no switch happens meanwhile.

        ProjectError (409) when a run is active, or the folder was not changed since the start.
        """
        with self.folder_lock:
            self.refuse_unless_changeable()
            if self._store_before is None:
                raise ProjectError("The projects folder has not been changed, so there are no projects to move.", status_code=409)
            return project_move.move_projects(self._store_before, self.store)


def _settings_ignored_in(mode: ModeSpec) -> list[str]:
    """The settings that only other modes read. The standing person is not among them: view studies read it whatever the mode."""
    read_by_some_modes = {setting for spec in MODES.values() for setting in spec.extra_params}
    return sorted(read_by_some_modes - mode.extra_params - set(PERSON_SETTING_KEYS))


def _leaves_the_folder(path: str) -> bool:
    """Whether *path*, sent by a client for a file under a folder, names a place outside it: a network path, a drive or a '..'.

    Told from the text alone, before anything looks the path up: Windows contacts the computer a network path names, and offers it
    the user's login, as soon as a program asks where the path leads."""
    return path.startswith(("/", "\\")) or ":" in path or ".." in path.replace("\\", "/").split("/")


class _FrontEndFiles(StaticFiles):
    """The built front-end. The browser asks for the start page each time, because it names the script files of one build; those
    have a new name in every build, so the browser may keep them."""

    def lookup_path(self, path):
        return ("", None) if _leaves_the_folder(path) else super().lookup_path(path)

    def file_response(self, full_path, *args, **kwargs):
        response = super().file_response(full_path, *args, **kwargs)
        if Path(full_path).name == "index.html":
            response.headers.update(NO_CACHE)
        return response


def create_app(projects_folder: Path, token: str, port: int, device: str = "auto", static_folder: Path | None = None,
               worker: RunWorker | None = None, warm_up: GpuWarmUp | None = None, projects_folder_source: ProjectsFolderSource = "default",
               choose_folder_function: Callable[[Path], Path | None] = folder_picker.choose_folder,
               open_folder_function: Callable[[Path], None] = folder_picker.open_in_file_manager) -> FastAPI:
    """The service for the projects under *projects_folder*.

    *worker* defaults to a RunWorker for *device*; a given worker brings its own ProjectStore, which the
    routes then use, so its projects folder is the one that counts. *warm_up* defaults to a GpuWarmUp that
    is never started (the state stays ``not_started``); ``usc ui`` passes one it has started.
    *projects_folder_source* says where the folder came from (``command_line``, ``preference`` or ``default``). *choose_folder_function* shows the folder picker and *open_folder_function*
    opens a project's folder in the file manager (tests give fakes).
    A *static_folder* without ``index.html`` (the front-end is not built) leaves the app with the API only.
    """
    if projects_folder_source not in get_args(ProjectsFolderSource):
        raise ValueError(f"projects_folder_source is one of {', '.join(get_args(ProjectsFolderSource))}; got {projects_folder_source!r}.")
    store = worker.store if worker is not None else ProjectStore(projects_folder, device)
    worker = worker or RunWorker(store, device)
    folder_in_use = _ProjectsFolderInUse(store, worker, projects_folder_source, device)
    warm_up = warm_up or GpuWarmUp(device)
    app = FastAPI(title="UrbanSolarCarver local service", version=__version__, docs_url=None, redoc_url=None,
                  openapi_url=None, generate_unique_id_function=lambda route: route.name)
    app.add_middleware(SecurityMiddleware, token=token, port=port)
    _add_exception_handlers(app)
    app.include_router(_build_router(folder_in_use, warm_up, choose_folder_function, open_folder_function), prefix=API_PREFIX)
    static_folder = DEFAULT_STATIC_FOLDER if static_folder is None else Path(static_folder)
    if (static_folder / "index.html").is_file():
        app.mount("/", _FrontEndFiles(directory=static_folder, html=True), name="front_end")
    return app


def openapi_document() -> dict:
    """The OpenAPI document of the service, from which the front-end types are generated."""
    return create_app(Path("."), "x", 0).openapi()


def _add_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(MissingInputs)
    async def missing_inputs_handler(request: Request, error: MissingInputs) -> JSONResponse:
        reply = MissingInputsReply(detail=str(error), missing_inputs=error.roles)
        return JSONResponse(reply.model_dump(mode="json"), status_code=error.status_code)

    @app.exception_handler(inspection.StoredFileChanged)
    async def stored_file_changed_handler(request: Request, error: inspection.StoredFileChanged) -> JSONResponse:
        return JSONResponse(StoredFileChangedReply(detail=str(error)).model_dump(mode="json"), status_code=error.status_code)

    @app.exception_handler(ProjectError)    # includes RunConflict (409)
    async def project_error_handler(request: Request, error: ProjectError) -> JSONResponse:
        return JSONResponse(ErrorDetailReply(detail=str(error)).model_dump(mode="json"), status_code=error.status_code)

    @app.exception_handler(ConfigError)
    async def config_error_handler(request: Request, error: ConfigError) -> JSONResponse:
        field_errors = [FieldErrorReply.model_validate(field_error) for field_error in error.errors]
        reply = ConfigErrorReply(
            field_errors=field_errors or [FieldErrorReply(field=None, message=str(error))],
            grid_plan=error.grid_plan if isinstance(error, GridOverBudget) else None,
            criterion=error.criterion if isinstance(error, CriterionConfigError) else None)
        return JSONResponse(reply.model_dump(mode="json"), status_code=422)


def _example_input_files(example: ExampleProject) -> list[tuple[str, str, bytes]]:
    """The packaged files of an example as (role, file name, content), all read before any project is made from them."""
    example_folder = EXAMPLE_PROJECTS_FOLDER / example.name
    # A test surface file that several criteria name is read once
    test_surface_files = list(dict.fromkeys([*example.test_surfaces, *(file_name for criterion in example.more_criteria
                                                                       for file_name in criterion.test_surfaces)]))
    files = [(role, file_name, (example_folder / file_name).read_bytes())
             for role, file_names in (("max_volume", example.max_volume), ("test_surfaces", test_surface_files),
                                      ("context", example.context), ("terrain", example.terrain))
             for file_name in file_names]
    if example.weather:
        files.append((WEATHER_ROLE, EXAMPLE_WEATHER_FILE_NAME, (EXAMPLE_PROJECTS_FOLDER / "weather" / EXAMPLE_WEATHER_FILE_NAME).read_bytes()))
    return files


def _example_info(example: ExampleProject, project: str | None) -> ExampleInfo:
    """An example as the start screen lists it; *project* was made from it."""
    modes = list(dict.fromkeys([example.mode, *(criterion.mode for criterion in example.more_criteria if not criterion.bypassed)]))
    # A mode that reads only the sun's position works from the example's typed location
    reads_weather = any(MODES[mode].needs_epw and not MODES[mode].sun_position_only for mode in modes)
    return ExampleInfo(name=example.name, title=example.title, description=example.description, modes=modes,
                       needs_weather_file=reads_weather and not example.weather, picture=project_pictures.example_picture_fingerprint(example.name),
                       project=project)


def _same_project(first_name: str, second_name: str) -> bool:
    """Whether two request names address one project folder (Windows folder names ignore letter case)."""
    return validate_project_name(first_name).lower() == validate_project_name(second_name).lower()


def _build_router(folder_in_use: _ProjectsFolderInUse, warm_up: GpuWarmUp, choose_folder_function: Callable[[Path], Path | None],
                  open_folder_function: Callable[[Path], None]) -> APIRouter:
    router = APIRouter()

    def refuse_while_running(name: str) -> None:
        """Call with the project lock held: the worker records the settings and inputs it starts with, so they stay fixed during its run."""
        active_project = folder_in_use.worker.active_project()
        if active_project is not None and _same_project(active_project, name):
            raise RunConflict(active_project)

    def refresh_changed_inputs(name: str) -> None:
        """Build the stored files changed in the project folder into the joined files (stored_files.py), unless a run of the project
        is active (the run reads them; its end asks again). A file that cannot be read is left for a run to report."""
        store = folder_in_use.store
        with store.project_lock(name):
            active_project = folder_in_use.worker.active_project()
            if active_project is not None and _same_project(active_project, name):
                return
            try:
                store.refresh_changed_inputs(name)
            except ProjectError as error:
                _log.warning("Project '%s': a file changed in its folder was not built into the joined files: %s", name, error)

    @contextlib.contextmanager
    def writable_project(name: str):
        """Hold the project's lock and refuse (409) while a run of it is active; yields the store the change goes through."""
        store = folder_in_use.store
        with store.project_lock(name):
            refuse_while_running(name)
            yield store

    def project_detail(store: ProjectStore, name: str) -> ProjectDetail:
        """The project as the browser opens it, with the settings of its first criterion."""
        with store.project_lock(name):
            summary = store.summary(name)
            status = stage_status_reply(store, name)
            project_json = store.read_project_json(name)
            return ProjectDetail(
                name=summary.name, created=summary.created, modified=summary.modified, example=summary.example, picture=summary.picture,
                settings=store.read_settings(name),
                inputs={role: store.input_files(name, role) for role in (*MESH_ROLES, WEATHER_ROLE)},
                joined_bounds=store.joined_bounds(name), weather_location=store.weather_location(name),
                weather_latitude=store.weather_latitude(name), **store.site_location_fields(name, project_json),
                stage_status=status, grid_plan=store.stored_grid_plan(name),
                carving_chain=project_json.carving_chain, criteria=project_json.criteria,
                criterion_status=status.criteria, mode_to_choose=project_json.mode_to_choose,
                carving_updates_itself=project_json.carving_updates_itself,
                inspect_prompt_answered=project_json.inspect_prompt_answered, report_view=project_json.report_view)

    def run_folder_of(name: str) -> Path:
        return folder_in_use.store.open(name) / RUN_FOLDER

    @router.get("/health")
    def health() -> HealthReply:
        return HealthReply(version=__version__, warm_up=warm_up.state())

    @router.get("/schema")
    def schema() -> dict:
        return UserConfig.model_json_schema()

    @router.get("/modes")
    def modes() -> list[ModeInfo]:
        return [ModeInfo(name=mode.name, description=mode.description, needs_epw=mode.needs_epw, needs_period=mode.needs_period,
                         sun_position_only=mode.sun_position_only, experimental=mode.experimental, score_kind=mode.score_kind,
                         weight_unit=mode.weight_unit, score_unit=mode.score_unit, starting_values=dict(mode.starting_values),
                         ignored_settings=_settings_ignored_in(mode))
                for mode in MODES.values()]

    @router.get("/projects-folder")
    def projects_folder() -> ProjectsFolderReply:
        return ProjectsFolderReply(path=str(folder_in_use.store.projects_folder), source=folder_in_use.source, can_change=folder_in_use.can_change())

    @router.post("/projects-folder/choose", responses={409: _ERROR_RESPONSES[409], 422: _ERROR_RESPONSES[422]})
    def choose_projects_folder() -> ProjectsFolderChoiceReply:
        """Show the folder picker on this computer and switch to the folder chosen; the browser sends no path."""
        folder_in_use.refuse_unless_changeable()
        if not folder_in_use.picker_lock.acquire(blocking=False):
            raise ProjectError("The folder picker is already open on this computer.", status_code=409)
        try:
            try:
                chosen_folder = choose_folder_function(folder_picker.user_folder())
            except FolderPickerUnavailable as error:
                return ProjectsFolderChoiceReply(status="unavailable", path=str(folder_in_use.store.projects_folder), problem=str(error))
            if chosen_folder is None:
                return ProjectsFolderChoiceReply(status="cancelled", path=str(folder_in_use.store.projects_folder), problem=None)
            folder_in_use.switch_to(chosen_folder.resolve())
            return ProjectsFolderChoiceReply(status="changed", path=str(folder_in_use.store.projects_folder), problem=None)
        finally:
            folder_in_use.picker_lock.release()

    @router.post("/projects-folder/move-projects", responses={409: _ERROR_RESPONSES[409]})
    def move_projects() -> MoveProjectsReply:
        """Move the projects of the folder used before the last change to the folder in use; one whose name is taken there stays."""
        return folder_in_use.move_projects_here()

    @router.get("/projects")
    def list_projects() -> list[ProjectSummary]:
        return folder_in_use.store.list()

    @router.post("/projects", responses={409: _ERROR_RESPONSES[409], 422: {"model": ConfigErrorReply}})
    def create_project(request: CreateProjectRequest) -> ProjectDetail:
        store = folder_in_use.store
        store.create(request.name, request.mode or NEW_PROJECT_MODE, mode_to_choose=request.mode is None)
        return project_detail(store, request.name)

    @router.get("/examples")
    def examples() -> list[ExampleInfo]:
        examples_in_order = read_examples()
        project_of_example = folder_in_use.store.projects_of_examples({example.name: example.title for example in examples_in_order})
        return [_example_info(example, project_of_example[example.name]) for example in examples_in_order]

    @router.get("/examples/{example}/picture", responses={404: {"model": ErrorDetailReply, "description": "There is no such example, or it has no picture."}})
    def example_picture(example: str) -> FileResponse:
        """The picture of a packaged example on the start screen."""
        if example not in {candidate.name for candidate in read_examples()} or not project_pictures.example_picture_path(example).is_file():
            raise ProjectError(f"There is no picture of an example '{example}'.", status_code=404)
        return FileResponse(project_pictures.example_picture_path(example), headers=NO_CACHE)

    @router.post("/projects/{name}/examples/{example}", responses={404: {"model": ErrorDetailReply, "description": "There is no such example."}, **_ERROR_RESPONSES})
    def create_example_project(name: str, example: str) -> ProjectDetail:
        """A new project named *name* with the mode and the input files of a packaged example."""
        store = folder_in_use.store
        chosen = next((candidate for candidate in read_examples() if candidate.name == example), None)
        if chosen is None:
            raise ProjectError(f"There is no example '{example}'.", status_code=404)
        example_files = _example_input_files(chosen)
        store.create_example_project(name, chosen, example_files)
        return project_detail(store, name)

    @router.post("/projects/{name}/rename", responses={404: {"model": ErrorDetailReply, "description": "There is no such project."}, **_ERROR_RESPONSES})
    def rename_project(name: str, request: RenameProjectRequest) -> ProjectDetail:
        """Rename the project and its folder; 409 when the new name exists in any letter case or a run of the project is active."""
        store = folder_in_use.store
        with store.project_locks(name, request.new_name):   # both names in one order: two renames in opposite directions must not deadlock
            refuse_while_running(name)
            store.rename_project(name, request.new_name)
        return project_detail(store, request.new_name)

    @router.delete("/projects/{name}", status_code=204, response_class=Response,
                   responses={404: {"model": ErrorDetailReply, "description": "There is no such project."}, **_ERROR_RESPONSES})
    def delete_project(name: str, confirm_name: str) -> Response:
        """Move the project folder to the recycle bin; *confirm_name* must be the project's name as stored (else 422)."""
        store = folder_in_use.store
        with store.project_lock(name):
            refuse_while_running(name)
            project_name = store.read_project_json(name).name
            if confirm_name != project_name:
                raise ProjectError(f"To delete the project, type its name '{project_name}' to confirm.", status_code=422)
            store.delete_project(name)
        return Response(status_code=204)

    @router.post("/projects/{name}/reset-to-example",
                 responses={404: {"model": ErrorDetailReply, "description": "There is no such project."}, **_ERROR_RESPONSES})
    def reset_project_to_example(name: str) -> ProjectDetail:
        """Replace a project made from an example by a fresh copy of it; the old folder goes to the recycle bin."""
        store = folder_in_use.store
        with store.project_lock(name):
            refuse_while_running(name)
            project_json = store.read_project_json(name)
            example = example_of_project(project_json)
            if example is None:
                raise ProjectError(f"'{project_json.name}' was not made from an example, so there is nothing to reset it to.", status_code=422)
            store.reset_project_to_example(name, example, _example_input_files(example))
            return project_detail(store, project_json.name)

    @router.post("/projects/{name}/open-folder", status_code=204, response_class=Response,
                 responses={404: {"model": ErrorDetailReply, "description": "There is no such project."}, 422: _ERROR_RESPONSES[422]})
    def open_project_folder(name: str) -> Response:
        """Open the project's folder in the file manager of this computer; also while a run of the project is active (it changes nothing)."""
        project_folder = folder_in_use.store.open(name)
        try:
            open_folder_function(project_folder)
        except OSError as error:
            raise ProjectError(f"The folder {project_folder} could not be opened: {error}", status_code=422) from error
        return Response(status_code=204)

    @router.get("/projects/{name}", responses={404: _CRITERION_RESPONSES[404]})
    def open_project(name: str) -> ProjectDetail:
        """The project with the shared settings and those of its first criterion; 404 for an unknown project."""
        store = folder_in_use.store
        store.open(name)    # 404 for an unknown project, before the refresh
        refresh_changed_inputs(name)
        return project_detail(store, name)

    @router.get("/projects/{name}/stage-status")
    def project_stage_status(name: str) -> StageStatusReply:
        """The state of each stage, with the stored input files changed in the project folder (built into the joined files first) or missing from it."""
        folder_in_use.store.open(name)      # 404 for an unknown project
        refresh_changed_inputs(name)
        return stage_status_reply(folder_in_use.store, name)

    @router.delete("/projects/{name}/input-changes", status_code=204, response_class=Response,
                   responses={404: {"model": ErrorDetailReply, "description": "There is no such project."}})
    def dismiss_input_changes(name: str) -> Response:
        """Forget the notices of stored input files changed in the project folder; a missing file stays listed until it is back or removed."""
        folder_in_use.store.dismiss_input_changes(name)
        return Response(status_code=204)

    @router.get("/projects/{name}/sun-path", responses={404: _CRITERION_RESPONSES[404]})
    def sun_path(name: str, criterion: str | None = Query(None, description=SUN_PATH_CRITERION_QUERY_DESCRIPTION)) -> SunPath:
        """The sun path of a criterion's stored settings (default: the first criterion that is on, the first one when none is)."""
        store = folder_in_use.store
        if criterion is None:
            active = active_criteria(store.criteria(name))
            criterion = active[0].id if active else None
        return sun_path_for_config(store.load_project_config(name, criterion))

    def sun_site(name: str, time_basis: str) -> sun_study.SunSite:
        """What Simulate's sun tool reads: the project's weather file, North (shared by the criteria; the first that is on) and the
        site's location (typed, else the weather file's)."""
        store = folder_in_use.store
        active = active_criteria(store.criteria(name))
        weather = store.weather_file_path(name)
        north = store.load_project_config(name, active[0].id if active else None).north_deg
        return sun_study.SunSite(str(weather) if weather is not None else None, north, time_basis, store.site_location(name))

    @router.get("/projects/{name}/sun-chart", responses={404: {"model": ErrorDetailReply, "description": sun_study.NO_LOCATION_MESSAGE},
                                                         422: {"model": ErrorDetailReply, "description": "The date is not MM-DD."}})
    def sun_chart(name: str, date: str = Query("06-21", description="The day whose arc is drawn, MM-DD."),
                  time_basis: str = Query("standard", description=TIME_BASIS_QUERY_DESCRIPTION)) -> SunChart:
        """Simulate's sun path: the arcs of the March equinox and the solstices, an hour line for each whole hour through the year, and
        the arc of *date*, in the weather file's local standard time; 404 without a weather file."""
        day = sun_study.parse_date(date)
        return sun_study.sun_chart(sun_site(name, time_basis), *day)

    @router.get("/projects/{name}/sun-positions", responses={404: {"model": ErrorDetailReply, "description": sun_study.NO_LOCATION_MESSAGE},
                                                             422: {"model": ErrorDetailReply, "description": "A date or a time is out of range."}})
    def sun_positions(name: str, from_date: str = Query(alias="from", description="The first day, MM-DD."),
                      to_date: str = Query(alias="to", description="The last day, MM-DD (before the first: over the new year)."),
                      start: int = Query(description="The first minute of each day, 0 to 1440."),
                      end: int = Query(description="The last minute of each day, at or after start."),
                      step: int = Query(15, description="Minutes between two times of a day."),
                      time_basis: str = Query("standard", description=TIME_BASIS_QUERY_DESCRIPTION)) -> SunPositions:
        """The sun above the horizon every *step* minutes from *start* to *end* on each day from *from* to *to* (local standard
        time), sampled on every n-th day when that would give more than 240 times; 404 without a weather file."""
        first, last = sun_study.parse_date(from_date), sun_study.parse_date(to_date)
        return sun_study.sun_positions(sun_site(name, time_basis), first, last, start, end, step)

    @router.get("/projects/{name}/criteria/{criterion_id}/settings", responses={404: _CRITERION_RESPONSES[404]})
    def criterion_settings(name: str, criterion_id: str) -> CriterionSettingsReply:
        """The settings of one criterion with the shared ones, without the paths and device the service owns. It reads the stored
        settings only: the test surface files are not looked at, so it answers at once (the project detail looks at them for the stage status)."""
        store = folder_in_use.store
        with store.project_lock(name):
            entry = find_criterion(store.read_project_json(name), criterion_id)      # 404 for an unknown criterion
            return CriterionSettingsReply(criterion_id=entry.id, settings=store.read_settings(name, entry.id))

    @router.get("/projects/{name}/cold-period", responses=_ERROR_RESPONSES)
    def cold_period(name: str, base_temperature: float = Query(ge=-60, le=60, allow_inf_nan=False)) -> ColdPeriodReply:
        """The cold period of the weather file for a base temperature; the page sends balance_temperature - balance_offset as shown."""
        return folder_in_use.store.cold_period(name, base_temperature)

    @router.post("/projects/{name}/inputs/{role}", responses=_ERROR_RESPONSES)
    def add_input(name: str, role: str, file: UploadFile = File(...)) -> InputFilesReply:
        store = folder_in_use.store
        data = file.file.read()
        with store.project_lock(name):
            refuse_while_running(name)
            return store.add_input(name, role, file.filename or "", data)

    @router.get("/projects/{name}/inputs/{role}")
    def input_files(name: str, role: str) -> list[InputFileInfo]:
        return folder_in_use.store.input_files(name, role)

    @router.get("/projects/{name}/inputs/{role}/{file_name}")
    def input_file(name: str, role: str, file_name: str) -> FileResponse:
        return FileResponse(folder_in_use.store.input_file_path(name, role, file_name), headers=NO_CACHE)

    @router.delete("/projects/{name}/inputs/{role}/{file_name}", responses=_ERROR_RESPONSES)
    def remove_input(name: str, role: str, file_name: str,
                     drop_target_picks: bool = Query(False, description=DROP_TARGET_PICKS_QUERY_DESCRIPTION)) -> InputFilesReply:
        """Take an input file out of the project; it is kept under inputs/removed/<role>/ (``kept_as``). A surface set used as a test
        surface is refused (422); one that criteria pick as a target is refused (422, naming them) unless *drop_target_picks*."""
        store = folder_in_use.store
        with store.project_lock(name):
            refuse_while_running(name)
            return store.remove_input(name, role, file_name, drop_target_picks)

    @router.post("/projects/{name}/inputs/{role}/restore", responses=_ERROR_RESPONSES)
    def restore_removed_input(name: str, role: str, request: RestoreRemovedInputRequest) -> InputFilesReply:
        """Add a removed input back from inputs/removed/<role>/ (the undo of a removal); 404 when the kept file is not there."""
        store = folder_in_use.store
        with store.project_lock(name):
            refuse_while_running(name)
            return store.restore_removed_input(name, role, request.kept_as, request.file_name)

    @router.get("/projects/{name}/base-image", responses=_ERROR_RESPONSES)
    def base_image_info(name: str) -> BaseImageReply:
        """The project's base image (a map or plan under the model in the 3D view), or an empty reply."""
        store = folder_in_use.store
        with store.project_lock(name):
            return base_image.base_image_reply(store, name)

    @router.post("/projects/{name}/base-image", responses=_ERROR_RESPONSES)
    def add_base_image(name: str, file: UploadFile = File(...)) -> BaseImageReply:
        """Store a PNG or JPEG (at most 8,192 pixels a side and 100 MB) as the base image; a file it replaces is kept under
        inputs/removed/base_image/. It is not an input: no result goes out of date."""
        store = folder_in_use.store
        data = file.file.read()
        with store.project_lock(name):
            return base_image.add_base_image(store, name, file.filename or "", data)

    @router.get("/projects/{name}/base-image/file", responses=_ERROR_RESPONSES)
    def base_image_file(name: str) -> FileResponse:
        """The stored image file; 404 without a base image."""
        store = folder_in_use.store
        with store.project_lock(name):
            path = base_image.base_image_path(store, name)
        return FileResponse(path, headers=NO_CACHE)

    @router.put("/projects/{name}/base-image/alignment", responses=_ERROR_RESPONSES)
    def save_base_image_alignment(name: str, request: BaseImageAlignmentRequest) -> BaseImageReply:
        """Save where the base image lies (None: the starting placement); 404 without a base image."""
        store = folder_in_use.store
        with store.project_lock(name):
            return base_image.save_alignment(store, name, request.alignment)

    @router.put("/projects/{name}/base-image/opacity", responses=_ERROR_RESPONSES)
    def save_base_image_opacity(name: str, request: BaseImageOpacityRequest) -> BaseImageReply:
        """Save the base image's opacity, 0 to 1; 404 without a base image."""
        store = folder_in_use.store
        with store.project_lock(name):
            return base_image.save_opacity(store, name, request.opacity)

    @router.delete("/projects/{name}/base-image", responses=_ERROR_RESPONSES)
    def remove_base_image(name: str) -> BaseImageReply:
        """Take the base image out of the project; its file is kept under inputs/removed/base_image/ (``kept_as``)."""
        store = folder_in_use.store
        with store.project_lock(name):
            return base_image.remove_base_image(store, name)

    @router.post("/projects/{name}/base-image/restore", responses=_ERROR_RESPONSES)
    def restore_base_image(name: str, request: RestoreBaseImageRequest) -> BaseImageReply:
        """Bring a kept base image file back with the alignment and opacity given (the undo of a removal); 404 when the kept file
        is not there."""
        store = folder_in_use.store
        with store.project_lock(name):
            return base_image.restore_base_image(store, name, request)

    @router.get("/projects/{name}/removed-inputs", responses={404: _CRITERION_RESPONSES[404]})
    def removed_inputs(name: str) -> RemovedInputsReply:
        """How many removed inputs the project folder keeps under inputs/removed/."""
        return RemovedInputsReply(count=folder_in_use.store.removed_inputs_count(name))

    @router.post("/projects/{name}/removed-inputs/open-folder", status_code=204, response_class=Response,
                 responses={404: {"model": ErrorDetailReply, "description": "There is no such project."}, 422: _ERROR_RESPONSES[422]})
    def open_removed_inputs_folder(name: str) -> Response:
        """Open inputs/removed/ of the project in the file manager of this computer (made when missing)."""
        folder = folder_in_use.store.removed_inputs_folder(name)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            open_folder_function(folder)
        except OSError as error:
            raise ProjectError(f"The folder {folder} could not be opened: {error}", status_code=422) from error
        return Response(status_code=204)

    @router.get("/projects/{name}/sites", responses=_ERROR_RESPONSES)
    def sites(name: str) -> SitesReply:
        """What the maximum volume is made from (the mesh files or the sites), the sites, and the joined max volume's bounds and grid."""
        return site_input.sites_reply(folder_in_use.store, name)

    @router.get("/projects/{name}/max-volume", responses=_ERROR_RESPONSES)
    def joined_max_volume(name: str) -> FileResponse:
        """The joined max volume the engine carves (built from the mesh files or from the sites); 404 before there is one."""
        path = site_input.joined_max_volume_path(folder_in_use.store, name)
        return FileResponse(path, headers=NO_CACHE)

    @router.get("/projects/{name}/base-volume", responses=_ERROR_RESPONSES)
    def base_volume(name: str) -> FileResponse:
        """The part of the maximum volume below the base heights, which the view draws solid; 404 without a base height."""
        path = site_input.base_volume_path(folder_in_use.store, name)
        return FileResponse(path, headers=NO_CACHE)

    @router.put("/projects/{name}/sites", responses=_ERROR_RESPONSES)
    def save_sites(name: str, request: SitesRequest) -> SitesReply:
        """Store the whole list of sites; while the maximum volume is made from them, it is built again (the criteria go out of date).
        422 names every site that cannot make a volume, and nothing is stored."""
        with writable_project(name) as store:
            return site_input.save_sites(store, name, request.sites)

    @router.get("/projects/{name}/context-blocks", responses=_ERROR_RESPONSES)
    def context_blocks_list(name: str) -> ContextBlocksReply:
        """The drawn context blocks, and whether their mesh can be read."""
        return context_blocks.blocks_reply(folder_in_use.store, name)

    @router.put("/projects/{name}/context-blocks", responses=_ERROR_RESPONSES)
    def save_context_blocks(name: str, request: ContextBlocksRequest) -> ContextBlocksReply:
        """Store the whole list of drawn context blocks; the joined context is built again with the context files, which are never
        written (the criteria go out of date). 422 names every block that is refused (overlaps, names, outlines), and nothing is stored."""
        with writable_project(name) as store:
            return context_blocks.save_context_blocks(store, name, request.blocks)

    @router.get("/projects/{name}/view-features", responses=_ERROR_RESPONSES)
    def view_features_list(name: str) -> ViewFeaturesReply:
        """The project's view features, the eye height of the window that paints them, and the id a new feature takes."""
        return view_features.features_reply(folder_in_use.store.read_project_json(name))

    @router.put("/projects/{name}/view-features", responses=_ERROR_RESPONSES)
    def save_view_features(name: str, request: ViewFeaturesBody) -> ViewFeaturesReply:
        """Store the whole list of view features and the eye height; the Views criteria that pick a changed feature go out of date
        (a rename or a colour change dates none), and a deleted feature leaves the picks. 422 names every problem, and nothing is
        stored."""
        with writable_project(name) as store:
            return view_features.save_view_features(store, name, request)

    @router.get("/projects/{name}/context-blocks/mesh", responses=_ERROR_RESPONSES)
    def context_blocks_mesh(name: str) -> FileResponse:
        """The drawn blocks alone as one mesh, for the 3D view; 404 without blocks."""
        return FileResponse(context_blocks.blocks_mesh_path(folder_in_use.store, name), headers=NO_CACHE)

    @router.post("/projects/{name}/outlines", responses=_ERROR_RESPONSES)
    def read_outlines(name: str, file: UploadFile = File(...)) -> OutlinesReply:
        """Read the closed polylines of a DXF or OBJ file as outlines placed in the model and keep the file in
        inputs/sites/; no site is added (the page adds them with PUT sites). 422 for a file with none, or that cannot be read."""
        data = file.file.read()
        with writable_project(name) as store:
            return site_import.read_outline_file(store, name, file.filename or "", data)

    @router.post("/projects/{name}/terrain-heights", responses=_ERROR_RESPONSES)
    def terrain_heights(name: str, request: TerrainHeightsRequest) -> TerrainHeightsReply:
        """The height of the top of the project's terrain at each plan point (Place on terrain); null where there is none. 404 without
        terrain. Reads only."""
        return site_import.terrain_heights(folder_in_use.store, name, request.points)

    @router.put("/projects/{name}/heights", responses=_ERROR_RESPONSES)
    def set_heights(name: str, request: HeightsJson) -> SitesReply:
        """Store the max height and the base height of the sites, each one for all sites or each site's own.
        422 names every site the heights refuse, and nothing is stored. A base height change puts thresholding out of date only."""
        with writable_project(name) as store:
            return site_input.set_heights(store, name, request)

    @router.put("/projects/{name}/max-volume-source", responses=_ERROR_RESPONSES)
    def set_max_volume_source(name: str, request: MaxVolumeSourceRequest) -> SitesReply:
        """Make the maximum volume from the mesh files or from the sites; the other input's data is kept."""
        with writable_project(name) as store:
            return site_input.set_max_volume_source(store, name, request.source)

    @router.put("/projects/{name}/shared-settings", responses={409: _ERROR_RESPONSES[409], 422: _CONFIG_OR_MESSAGE_ERROR})
    def save_shared_settings(name: str, request: ConfigValuesRequest) -> ConfigReply:
        """Save the settings shared by the criteria (voxel size, north, ...); no mode is needed. A key that is a criterion's setting is
        refused (422, the fields named); a value that makes any criterion that is on invalid is refused too. The reply holds the shared
        settings as stored and the grid plan."""
        with writable_project(name) as store:
            return store.write_shared_settings(name, request.values)

    @router.get("/cities", response_class=Response, responses={200: {"content": {"application/json": {}}}})
    def cities() -> Response:
        """The cities the Location section finds by name, as location_data/cities.json holds them (location_data.py): no network and
        no geocoding. Each row is name, country, latitude, longitude, time zone (hours from UTC, standard time), population and the
        other names it is searched by; the largest city first."""
        return Response(content=location_data.CITIES_FILE.read_bytes(), media_type="application/json")

    @router.get("/world-outline", response_class=Response, responses={200: {"content": {"application/json": {}}}})
    def world_outline() -> Response:
        """The outlines of the countries for the Location section's world map, as location_data/world_outline.json holds them: rings
        of longitude, latitude, longitude, latitude, ... in degrees."""
        return Response(content=location_data.WORLD_OUTLINE_FILE.read_bytes(), media_type="application/json")

    @router.get("/criterion-keys")
    def criterion_keys() -> list[str]:
        """The names of the settings that belong to a criterion; every other setting is shared by the criteria."""
        return sorted(CRITERION_SETTINGS)

    @router.post("/projects/{name}/surface-sets/picked", responses=_ERROR_RESPONSES)
    def pick_surface_set(name: str, request: PickedSurfacesRequest) -> InputFileInfo:
        """Make a surface set from picks on the surroundings: a new stored test surface file, or
        the picked set *replace*. The reply is the set; a criterion or study then uses it with its own PUT."""
        with writable_project(name) as store:
            return store.pick_surface_set(name, request.picks, request.name, request.replace)

    @router.post("/projects/{name}/surface-sets/drawn", responses=_ERROR_RESPONSES)
    def draw_surface_set(name: str, request: DrawnSurfaceRequest) -> InputFileInfo:
        """Make a surface set from an outline drawn on the ground: a new stored test surface file,
        or the drawn set *replace*. The reply is the set; a criterion or study then uses it with its own PUT."""
        with writable_project(name) as store:
            return store.draw_surface_set(name, request.outline, request.name, request.replace)

    @router.get("/projects/{name}/surface-sets/{file_name}/outline", responses=_ERROR_RESPONSES)
    def surface_set_outline(name: str, file_name: str) -> GroundOutline:
        """The outline of a set drawn on the ground (Edit outline)."""
        return folder_in_use.store.surface_set_outline(name, file_name)

    @router.put("/projects/{name}/surface-sets/{file_name}/name", responses=_ERROR_RESPONSES)
    def rename_surface_set(name: str, file_name: str, request: SurfaceSetNameRequest) -> InputFileInfo:
        """Show a stored test surface file by another name; the file keeps its stored name."""
        with writable_project(name) as store:
            return store.rename_surface_set(name, file_name, request.name)

    @router.get("/projects/{name}/surface-sets/{file_name}/picks", responses=_ERROR_RESPONSES)
    def surface_set_picks(name: str, file_name: str) -> SurfacePicksReply:
        """The picks of a set picked on the surroundings (Edit picks)."""
        return SurfacePicksReply(picks=folder_in_use.store.surface_set_picks(name, file_name))

    @router.put("/projects/{name}/carving-updates", status_code=204, response_class=Response, responses=_ERROR_RESPONSES)
    def set_carving_updates(name: str, request: CarvingUpdatesRequest) -> Response:
        """Whether the app reruns the carving as its settings change (Settings > Carving). A choice of the page's, not of a result: it is
        stored during a run too."""
        store = folder_in_use.store
        with store.project_lock(name):
            project_json = store.read_project_json(name)
            project_json.carving_updates_itself = request.on
            store.write_project_json(name, project_json)
        return Response(status_code=204)

    @router.put("/projects/{name}/report-view", status_code=204, response_class=Response, responses=_ERROR_RESPONSES)
    def set_report_view(name: str, request: ReportViewRequest) -> Response:
        """The view of the project report's 3D pictures (Outputs > Report); null: the standard one. A choice of the page's, not of a
        result: it is stored during a run too."""
        store = folder_in_use.store
        with store.project_lock(name):
            project_json = store.read_project_json(name)
            project_json.report_view = request.view
            store.write_project_json(name, project_json)
        return Response(status_code=204)

    @router.get("/projects/{name}/picture", responses=_ERROR_RESPONSES)
    def project_picture(name: str) -> FileResponse:
        """The project's picture on the start screen; 404 before it has one."""
        store = folder_in_use.store
        with store.project_lock(name):
            path = project_pictures.picture_path(store, name)
        return FileResponse(path, headers=NO_CACHE)

    @router.put("/projects/{name}/picture/{fingerprint}", status_code=204, response_class=Response, responses=_ERROR_RESPONSES)
    def save_project_picture(name: str, fingerprint: str, file: UploadFile = File(...)) -> Response:
        """Store the picture the app drew of the project (a JPEG), with the fingerprint of what it shows. It is no input and no setting:
        nothing goes out of date and the project does not count as changed."""
        store = folder_in_use.store
        data = file.file.read(project_pictures.MAX_FILE_BYTES + 1)
        with store.project_lock(name):
            project_pictures.save_picture(store, name, fingerprint, data)
        return Response(status_code=204)

    @router.post("/projects/{name}/inspect-prompt-answered", status_code=204, response_class=Response, responses=_ERROR_RESPONSES)
    def inspect_prompt_answered(name: str) -> Response:
        """The user answered the prompt to check face directions in Inspect: it is not shown again in this project. A choice of the
        page's, not of a result: it is stored during a run too."""
        store = folder_in_use.store
        with store.project_lock(name):
            project_json = store.read_project_json(name)
            project_json.inspect_prompt_answered = True
            store.write_project_json(name, project_json)
        return Response(status_code=204)

    @router.post("/projects/{name}/mode-chosen", status_code=204, response_class=Response, responses=_ERROR_RESPONSES)
    def mode_chosen(name: str) -> Response:
        """The user chose the mode of a new project; the mode itself is saved with the criterion's settings."""
        with writable_project(name) as store:
            store.mode_chosen(name)
        return Response(status_code=204)

    @router.post("/projects/{name}/criteria", responses={409: _ERROR_RESPONSES[409], 422: _CONFIG_OR_MESSAGE_ERROR})
    def add_criterion(name: str, request: CreateCriterionRequest) -> CriterionEntry:
        """Add a criterion of a mode at the end of the chain, with the mode's starting values and no test surfaces."""
        with writable_project(name) as store:
            return store.add_criterion(name, request.mode, request.name)

    @router.patch("/projects/{name}/criteria/{criterion_id}", responses={**_CRITERION_RESPONSES, 422: _CONFIG_OR_MESSAGE_ERROR})
    def update_criterion(name: str, criterion_id: str, request: UpdateCriterionRequest) -> CriterionEntry:
        """Change the name, colour, bypass, settings or Which hours count (energy_weighted) of a criterion; what is not sent stays.

        *values* replace the criterion's settings on top of the starting values of their mode. The shared settings
        among them are ignored: they are saved with PUT /projects/{name}/shared-settings. A bad name or colour is 422 with a
        message; settings that do not validate are 422 with the fields. Nothing changes then.
        """
        with writable_project(name) as store:
            return store.update_criterion(name, criterion_id, name=request.name, colour=request.colour,
                                          bypassed=request.bypassed, values=request.values, energy_weighted=request.energy_weighted)

    @router.delete("/projects/{name}/criteria/{criterion_id}", status_code=204, response_class=Response,
                   responses=_CRITERION_RESPONSES)
    def delete_criterion(name: str, criterion_id: str) -> Response:
        """Remove a criterion with its results and its joined test surface file; its id is not used again. The only criterion of a
        project is not removed (422)."""
        with writable_project(name) as store:
            store.delete_criterion(name, criterion_id)
        return Response(status_code=204)

    @router.post("/projects/{name}/criteria/{criterion_id}/duplicate", responses=_CRITERION_RESPONSES)
    def duplicate_criterion(name: str, criterion_id: str) -> CriterionEntry:
        """Add a copy of a criterion, with its settings and test surfaces, at the end of the chain."""
        with writable_project(name) as store:
            return store.duplicate_criterion(name, criterion_id)

    @router.put("/projects/{name}/criteria/order", responses={409: _ERROR_RESPONSES[409], 422: _ERROR_RESPONSES[422]})
    def reorder_criteria(name: str, request: CriterionOrderRequest) -> list[CriterionEntry]:
        """Put the criteria in the order of *ids*, which names each criterion once (else 422)."""
        with writable_project(name) as store:
            store.reorder_criteria(name, request.ids)
            return store.criteria(name)

    @router.get("/typical-building-library")
    def typical_building_library() -> list[TypicalBuildingLibraryEntry]:
        """The library of typical buildings, apart from projects: the examples (read-only, in groups named by the source of their
        values), then the user's own entries by name."""
        return [entry.reply() for entry in typical_building.library()]

    @router.post("/typical-building-library", responses={409: _LIBRARY_RESPONSES[409], 422: _LIBRARY_RESPONSES[422]})
    def add_typical_building_library_entry(request: NewLibraryEntryRequest) -> TypicalBuildingLibraryEntry:
        """Save a new own entry (Save as new); 422 with the field for a value or the name, 409 for a name in use."""
        return typical_building.add_entry(request.name, request.values).reply()

    @router.put("/typical-building-library/{entry_id}", responses=_LIBRARY_RESPONSES)
    def update_typical_building_library_entry(entry_id: str, request: UpdateLibraryEntryRequest) -> TypicalBuildingLibraryEntry:
        """Rename an own entry or change its values (Save to library); 409 for an example or a name in use. The projects that copied the
        entry keep their copies (they read as changed when they differ)."""
        return typical_building.update_entry(entry_id, request.name, request.values).reply()

    @router.delete("/typical-building-library/{entry_id}", status_code=204, response_class=Response,
                   responses={404: _LIBRARY_RESPONSES[404], 409: _LIBRARY_RESPONSES[409]})
    def delete_typical_building_library_entry(entry_id: str) -> Response:
        """Delete an own entry; 409 for an example. The projects that copied it keep their copies and the entry's name."""
        typical_building.delete_entry(entry_id)
        return Response(status_code=204)

    @router.get("/projects/{name}/typical-building", responses={404: {"model": ErrorDetailReply, "description": "There is no such project."}})
    def get_typical_building(name: str) -> TypicalBuildingReply:
        """The project's typical building (no values and the state not_chosen until one is chosen from the library), the entry it
        came from, and the state of its weights."""
        return typical_building.reply(folder_in_use.store, name)

    @router.put("/projects/{name}/typical-building", responses={409: _ERROR_RESPONSES[409], 422: _CONFIG_OR_MESSAGE_ERROR})
    def save_typical_building(name: str, request: TypicalBuildingRequest) -> TypicalBuildingReply:
        """Save the typical building's values and, when library_id is sent, the library entry they came from (choosing an entry sends
        its values and id; null: from none); a value that is not valid is 422 with its field (a window share as "wwr.<side>"), and
        nothing changes then. The weights are not calculated again here."""
        with writable_project(name) as store:
            if "library_id" in request.model_fields_set:
                return typical_building.save(store, name, request.values, request.library_id)
            return typical_building.save(store, name, request.values)

    @router.post("/projects/{name}/typical-building/calculate",
                 responses={404: {"model": ErrorDetailReply, "description": f"{typical_building.NO_WEATHER_FILE_MESSAGE} Or: "
                                                                            f"{typical_building.NO_BUILDING_MESSAGE}"},
                            **_ERROR_RESPONSES})
    def calculate_typical_building(name: str) -> TypicalBuildingReply:
        """Calculate the hourly weights of the stored typical building with the project's weather file (about 7 s; GET
        .../progress tells how far it has come); 404 without a building or a weather file, 409 while a run of the project is
        active."""
        store = folder_in_use.store
        with store.project_lock(name):      # not held while the weights are calculated: calculate takes it to put them in place
            refuse_while_running(name)
        typical_building.calculate(store, name)
        return typical_building.reply(store, name)

    @router.get("/projects/{name}/typical-building/progress", responses={404: {"model": ErrorDetailReply, "description": "There is no such project."}})
    def typical_building_progress(name: str) -> TypicalBuildingProgressReply:
        """How far the calculation of the typical building's weights has come (Calculate's or a run's), which the app asks while
        Calculate waits; share_done is null when none is under way."""
        return TypicalBuildingProgressReply(share_done=typical_building.calculation_progress(folder_in_use.store, name))

    @router.get("/projects/{name}/typical-building/weights",
                responses={404: {"model": ErrorDetailReply, "description": "The typical building has not been calculated."}})
    def typical_building_weights(name: str) -> TypicalBuildingWeightsReply:
        """The hourly benefit and harm weights of the last calculation and its hours with the sun up, 8,760 each; 404 before the first
        one."""
        return typical_building.weights_reply(folder_in_use.store, name)

    @router.get("/projects/{name}/studies", responses={404: _STUDY_RESPONSES[404]})
    def list_studies(name: str) -> StudiesReply:
        """The studies of the project in order, and the metrics a study can show (those that need the weather file are not available
        without one)."""
        store = folder_in_use.store
        store.open(name)        # 404 for an unknown project
        refresh_changed_inputs(name)
        with store.project_lock(name):
            studies = []
            for study in store.studies(name):
                state, reason = simulation.study_state(store, name, study)
                studies.append(StudyWithState(entry=study, state=state, reason=reason,
                                              steep_share=simulation.shown_steep_share(store, name, study, state),
                                              geometries=simulation.result_geometries(store, name, study.id)))
            return StudiesReply(studies=studies, metrics=metric_infos(store.weather_file_path(name) is not None,
                                                                      store.site_location(name) is not None,
                                                                      bool(painted_features(store.read_project_json(name)))))

    @router.post("/projects/{name}/studies", responses={**_STUDY_RESPONSES, 404: {"model": ErrorDetailReply, "description": "There is no such criterion."}})
    def add_study(name: str, request: AddStudyRequest) -> StudyEntry:
        """Add a study from a metric (its default period and settings, no test surface files), like a criterion (its metric, period,
        mode settings and test surface file names), or a view study of a kind. None or more than one is 422."""
        with writable_project(name) as store:
            return store.add_study(name, metric=request.metric, from_criterion=request.from_criterion, view_from=request.view_from)

    @router.put("/projects/{name}/studies/order", responses={409: _ERROR_RESPONSES[409], 422: _ERROR_RESPONSES[422]})
    def reorder_studies(name: str, request: ReorderStudiesRequest) -> list[StudyEntry]:
        """Put the studies in the order of *ids*, which names each study once (else 422)."""
        with writable_project(name) as store:
            store.reorder_studies(name, request.ids)
            return store.studies(name)

    @router.patch("/projects/{name}/studies/{study_id}", responses=_STUDY_RESPONSES)
    def update_study(name: str, study_id: str, request: UpdateStudyRequest) -> StudyEntry:
        """Change the name, metric, settings or target of a study; what is not sent stays. A new metric resets the settings to its
        defaults (the keys both have keep their values); *values* then change settings. A target of null removes the target."""
        target = request.target if "target" in request.model_fields_set else NOT_SENT
        target_max = request.target_max if "target_max" in request.model_fields_set else NOT_SENT
        with writable_project(name) as store:
            return store.update_study(name, study_id, name=request.name, metric=request.metric, values=request.values, target=target,
                                      target_max=target_max)

    @router.post("/projects/{name}/studies/{study_id}/duplicate", responses=_STUDY_RESPONSES)
    def duplicate_study(name: str, study_id: str) -> StudyEntry:
        """Add a copy of a study (its metric, settings and test surface files, not its results) at the end of the list."""
        with writable_project(name) as store:
            return store.duplicate_study(name, study_id)

    @router.delete("/projects/{name}/studies/{study_id}", status_code=204, response_class=Response, responses=_STUDY_RESPONSES)
    def delete_study(name: str, study_id: str) -> Response:
        """Remove a study and move its results folder to the recycle bin; its id is not used again."""
        with writable_project(name) as store:
            store.delete_study(name, study_id)
        return Response(status_code=204)

    @router.post("/projects/{name}/studies/{study_id}/test-surfaces", responses=_STUDY_RESPONSES)
    def add_study_test_surface(name: str, study_id: str, file: UploadFile = File(...)) -> StudyEntry:
        """Add an uploaded test surface file to a study (multipart, as a criterion's); a stored file of that name is replaced."""
        data = file.file.read()
        with writable_project(name) as store:
            return store.add_study_test_surface(name, study_id, file.filename or "", data)

    @router.put("/projects/{name}/studies/{study_id}/test-surfaces/{file_name}", responses=_STUDY_RESPONSES)
    def use_study_test_surface(name: str, study_id: str, file_name: str) -> StudyEntry:
        """Let a study use a test surface file that is stored already (404 when it is not)."""
        with writable_project(name) as store:
            return store.use_study_test_surface(name, study_id, file_name)

    @router.delete("/projects/{name}/studies/{study_id}/test-surfaces/{file_name}", responses=_STUDY_RESPONSES)
    def remove_study_test_surface(name: str, study_id: str, file_name: str) -> StudyEntry:
        """Take a test surface file out of a study; the stored file goes to the recycle bin when no criterion or study lists it."""
        with writable_project(name) as store:
            return store.remove_study_test_surface(name, study_id, file_name)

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

    @router.post("/projects/{name}/simulate", responses={404: {"model": ErrorDetailReply, "description": "There is no such project."}, **_ERROR_RESPONSES})
    def simulate(name: str, study_id: str | None = None) -> StartRunReply:
        """Run the studies that need a run (no result, or one out of date), one job of the run worker (stage "simulate"); its
        events are read as a run's. With *study_id*, only that study. 409 while any run or simulation is active, 422 when none is
        left to run (the message names each study that cannot run and why, or says that the results are up to date)."""
        with folder_in_use.folder_lock:     # not while the projects folder is being switched
            state = folder_in_use.worker.start_simulation(name, study_id)
        return StartRunReply(status="started", run_id=state.run_id, stages=state.stages, criterion_stages={})

    @router.post("/projects/{name}/criteria/{criterion_id}/test-surfaces", responses=_CRITERION_RESPONSES)
    def add_criterion_test_surface(name: str, criterion_id: str, file: UploadFile = File(...)) -> CriterionEntry:
        """Add an uploaded test surface file to a criterion (multipart, as the inputs upload)."""
        data = file.file.read()
        with writable_project(name) as store:
            return store.add_criterion_test_surface(name, criterion_id, file.filename or "", data)

    @router.put("/projects/{name}/criteria/{criterion_id}/test-surfaces/{file_name}", responses=_CRITERION_RESPONSES)
    def use_test_surface(name: str, criterion_id: str, file_name: str) -> CriterionEntry:
        """Let a criterion use a test surface file that is stored already (404 when it is not)."""
        with writable_project(name) as store:
            return store.use_test_surface(name, criterion_id, file_name)

    @router.delete("/projects/{name}/criteria/{criterion_id}/test-surfaces/{file_name}", responses=_CRITERION_RESPONSES)
    def remove_criterion_test_surface(name: str, criterion_id: str, file_name: str) -> CriterionEntry:
        """Take a test surface file out of a criterion; the stored file is deleted when no criterion uses it any more."""
        with writable_project(name) as store:
            return store.remove_criterion_test_surface(name, criterion_id, file_name)

    @router.put("/projects/{name}/criteria/{criterion_id}/view-features", responses=_CRITERION_RESPONSES)
    def pick_view_features(name: str, criterion_id: str, request: ViewFeaturePicksRequest) -> CriterionEntry:
        """The view features a Views criterion keeps in view, in order; 422 for a criterion of another mode or an id without a feature."""
        with writable_project(name) as store:
            return view_features.pick_view_features(store, name, criterion_id, request.ids)

    @router.put("/projects/{name}/criteria/{criterion_id}/view-targets", responses=_CRITERION_RESPONSES)
    def set_view_targets(name: str, criterion_id: str, request: ViewTargetPicksRequest) -> CriterionEntry:
        """What a Views criterion looks at (distant features or targets) and the surface sets it looks at as targets, in order; both
        kinds of picks are kept, config.yaml gets the kind looked at. 422 for a criterion of another mode, a file that is not a stored
        surface set, a file given twice, or a test surface of the criterion."""
        with writable_project(name) as store:
            return store.set_view_targets(name, criterion_id, request.look_at, request.files)

    @router.post("/projects/{name}/runs", responses={409: _ERROR_RESPONSES[409], 422: {"model": MissingInputsReply}})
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

    @router.get("/projects/{name}/inspect", responses={404: {"model": ErrorDetailReply, "description": "There is no such project."}, 422: _ERROR_RESPONSES[422]})
    def inspect_inputs(name: str) -> InspectReply:
        """The summary of each mesh file of the project (inspection.py); allowed while a run is active."""
        return inspection.project_inspection(folder_in_use.store, name)

    @router.get("/projects/{name}/inspect/test_surfaces/{file_name}/geometry", response_class=Response,
                responses={200: {"content": {"application/octet-stream": {}}}, 404: {"model": ErrorDetailReply, "description": "There is no such project or file."}})
    def inspect_test_surface_geometry(name: str, file_name: str) -> Response:
        """The triangles of a test surface file with the surface of each (layout in inspection.inspection_geometry)."""
        return Response(inspection.inspection_geometry(folder_in_use.store, name, file_name), media_type="application/octet-stream", headers=NO_CACHE)

    @router.get("/projects/{name}/inspect/test_surfaces/{file_name}/facing-into-mass",
                responses={404: {"model": ErrorDetailReply, "description": "There is no such project or file."}, 422: _ERROR_RESPONSES[422],
                           503: {"model": ErrorDetailReply, "description": "The check could not run on the GPU just now."}})
    def inspect_facing_into_mass(name: str, file_name: str) -> FacingIntoMassReply:
        """The surfaces of a test surface file that face into the context (facing_into_mass.py), worked out
        only when Inspect asks, on the user's press; allowed while a run is active. A context replaced in the
        project folder is built into the joined context first."""
        folder_in_use.store.open(name)      # 404 for an unknown project, before the refresh
        refresh_changed_inputs(name)
        return facing_into_mass.check_test_surface_file(folder_in_use.store, name, file_name)

    @router.post("/projects/{name}/inspect/test_surfaces/{file_name}/turn",
                 responses={404: {"model": ErrorDetailReply, "description": "There is no such project or file."}, **_ERROR_RESPONSES,
                            409: _STORED_FILE_CHANGED_RESPONSE,
                            500: {"model": ErrorDetailReply, "description": "The turned file did not load as turned, so nothing was saved."}})
    def turn_test_surfaces(name: str, file_name: str, request: TurnSurfacesRequest) -> InspectedFile:
        """Turn surfaces of a test surface file the other way and save the file, keeping its original (inspection.save_turned_surfaces).

        The files changed in the project folder are built in first; a stored file that is not the version named is refused (409)."""
        with writable_project(name) as store:
            return inspection.save_turned_surfaces(store, name, file_name, request.surfaces, version=request.version)

    @router.post("/projects/{name}/inspect/test_surfaces/{file_name}/restore",
                 responses={404: {"model": ErrorDetailReply, "description": "There is no such project or file, or no original is kept."}, **_ERROR_RESPONSES,
                            409: _STORED_FILE_CHANGED_RESPONSE})
    def restore_test_surface_original(name: str, file_name: str, request: RestoreOriginalRequest) -> InspectedFile:
        """Put the original of a test surface file back in place of the saved one (inspection.restore_original).

        The files changed in the project folder are built in first; a stored file that is not the version named is refused (409)."""
        with writable_project(name) as store:
            return inspection.restore_original(store, name, file_name, version=request.version)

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
        if not _leaves_the_folder(path):        # before the lookup, not after it
            with contextlib.suppress(OSError, ValueError):
                file_path = (run_folder / path).resolve()       # a link in the run folder could still lead out of it
                inside_run_folder = file_path.is_relative_to(run_folder) and file_path.is_file()
        if not inside_run_folder:
            raise ProjectError(f"There is no result file '{path}'.", status_code=404)
        return FileResponse(file_path, headers=NO_CACHE)

    @router.get("/projects/{name}/config.yaml", response_class=FileResponse, responses={200: {"content": {"application/yaml": {}}}})
    def download_config(name: str) -> FileResponse:
        """The project's config.yaml as stored, for the Export step's settings download; 404 when the project has none."""
        config_path = folder_in_use.store.open(name) / CONFIG_FILE_NAME
        if not config_path.is_file():
            raise ProjectError(f"Project '{name}' has no {CONFIG_FILE_NAME}.", status_code=404)
        return FileResponse(config_path, media_type="application/yaml", filename=CONFIG_FILE_NAME, headers=NO_CACHE)

    @router.get("/projects/{name}/download", response_class=FileResponse, responses={200: {"content": {"application/zip": {}}}})
    def download_project(name: str) -> FileResponse:
        project_folder = folder_in_use.store.open(name)
        descriptor, archive_name = tempfile.mkstemp(prefix="usc-download-", suffix=".zip")
        os.close(descriptor)
        try:
            with zipfile.ZipFile(archive_name, "w", zipfile.ZIP_DEFLATED) as archive:
                for file_path in sorted(project_folder.rglob("*")):
                    if file_path.is_file():
                        archive.write(file_path, Path(project_folder.name) / file_path.relative_to(project_folder))
        except BaseException:
            Path(archive_name).unlink(missing_ok=True)
            raise
        return FileResponse(archive_name, media_type="application/zip", filename=f"{project_folder.name}.zip",
                            background=BackgroundTask(Path(archive_name).unlink, missing_ok=True))

    return router
