"""The HTTP service of the local browser app.

`create_app` puts it together: the security checks, the replies to errors, the
functions that answer requests (`request_handlers/`) and the built front end.

One `ProjectStore` serves every request and the run worker. Its lock for each
project keeps two requests from changing the same project at once. If the user
changes the projects folder, the store and the worker are replaced. Each request
must therefore read them from `ProjectsFolderInUse`.

FastAPI answers several requests at the same time, each on a thread of its own.
Only the WebSocket with the events of a run is handled asynchronously.

Importing this module does not import torch, which takes long (see
run_worker.py).
"""
from __future__ import annotations

import hmac
from pathlib import Path
from typing import Callable, get_args
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from .. import __version__
from ..errors import ConfigError
from . import folder_picker, inspection
from .api_models import (
    ConfigErrorReply, ErrorDetailReply, FieldErrorReply, MissingInputsReply, ProjectsFolderSource, RunActiveReply, StoredFileChangedReply,
)
from .gpu_warm_up import GpuWarmUp
from .project_config import CriterionConfigError, GridOverBudget
from .projects import ProjectError, ProjectStore
from .request_handlers import criteria, engine_facts, inputs, inspect, location, projects, runs, site, studies, typical_building
from .request_handlers.shared import NO_CACHE, ProjectsFolderInUse, leaves_the_folder
from .run_worker import MissingInputs, RunConflict, RunWorker

API_PREFIX = "/api"
TOKEN_HEADER = "X-USC-Token"
TOKEN_QUERY_PARAMETER = "token"
# Codes with which a WebSocket is closed. The first means a missing or wrong
# token, the second a wrong Host header.
WEBSOCKET_CLOSE_UNAUTHORIZED = 4401
WEBSOCKET_CLOSE_FORBIDDEN = 4403
DEFAULT_STATIC_FOLDER = Path(__file__).resolve().parent.parent / "ui_static"


class SecurityMiddleware:
    """Check of each request before it reaches the service.

    Two things are checked:

    - The Host header must be the address of the service, otherwise the reply is
      403. This stops DNS rebinding, an attack in which another website gives
      its own name the address of this computer. The browser would then let its
      pages send requests to the service.
    - A request to the API must have the token, otherwise the reply is 401. The
      token is a secret text that is new at each start. The app gets it from the
      address with which it starts. Other programs and pages do not know it.

    Parameters
    ----------
    app : ASGIApp
        The service behind the check.
    token : str
    port : int

    Notes
    -----
    A WebSocket is a connection that stays open, here for the events of a run. A
    browser cannot add a header to it. Its token is therefore in the address.

    A WebSocket is refused in two steps. It is accepted and then closed at once
    with a code of its own. If it were closed without being accepted, the
    browser would report the code 1006 for every cause.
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
        """Refuse an HTTP request or a WebSocket with the matching code."""
        if scope["type"] == "websocket":
            # ASGI sends the message "websocket.connect" first.
            await receive()
            await send({"type": "websocket.accept"})
            await send({"type": "websocket.close", "code": websocket_close_code, "reason": message})
        else:
            await JSONResponse({"detail": message}, status_code=status_code)(scope, receive, send)


class _FrontEndFiles(StaticFiles):
    """Files of the built app.

    The browser must ask for index.html each time, because it names the scripts
    of one build. It can keep the scripts, because a changed script has another
    name.
    """

    def lookup_path(self, path):
        return ("", None) if leaves_the_folder(path) else super().lookup_path(path)

    def file_response(self, full_path, *args, **kwargs):
        response = super().file_response(full_path, *args, **kwargs)
        if Path(full_path).name == "index.html":
            response.headers.update(NO_CACHE)
        return response


def create_app(projects_folder: Path, token: str, port: int, device: str = "auto", static_folder: Path | None = None,
               worker: RunWorker | None = None, warm_up: GpuWarmUp | None = None, projects_folder_source: ProjectsFolderSource = "default",
               choose_folder_function: Callable[[Path], Path | None] = folder_picker.choose_folder,
               open_folder_function: Callable[[Path], None] = folder_picker.open_in_file_manager) -> FastAPI:
    """Return the service for a projects folder.

    Parameters
    ----------
    projects_folder : Path
        Not used if `worker` is given.
    token : str
    port : int
    device : str
        As in `resolve_compute_device`.
    static_folder : Path or None
        Folder of the built app. None means `DEFAULT_STATIC_FOLDER`. Without an
        index.html in the folder, the service has only the API.
    worker : RunWorker or None
        Brings its own `ProjectStore`, which the service then uses.
    warm_up : GpuWarmUp or None
        Already started. Without it, the device is not prepared.
    projects_folder_source : str
        Where the projects folder comes from, one of `ProjectsFolderSource`.
    choose_folder_function, open_folder_function : callable
        Show the window for choosing a folder, and open a folder in the file
        manager. Tests give others.

    Raises
    ------
    ValueError
        If `projects_folder_source` is not allowed.
    """
    if projects_folder_source not in get_args(ProjectsFolderSource):
        raise ValueError(f"projects_folder_source is one of {', '.join(get_args(ProjectsFolderSource))}; got {projects_folder_source!r}.")
    store = worker.store if worker is not None else ProjectStore(projects_folder, device)
    worker = worker or RunWorker(store, device)
    folder_in_use = ProjectsFolderInUse(store, worker, projects_folder_source, device)
    warm_up = warm_up or GpuWarmUp(device)
    app = FastAPI(title="UrbanSolarCarver local service", version=__version__, docs_url=None, redoc_url=None,
                  openapi_url=None, generate_unique_id_function=lambda route: route.name)
    app.add_middleware(SecurityMiddleware, token=token, port=port)
    _add_exception_handlers(app)
    for router in (
        engine_facts.build_router(warm_up),
        projects.build_router(folder_in_use, choose_folder_function, open_folder_function),
        inputs.build_router(folder_in_use, open_folder_function),
        site.build_router(folder_in_use),
        location.build_router(folder_in_use),
        criteria.build_router(folder_in_use),
        typical_building.build_router(folder_in_use),
        studies.build_router(folder_in_use),
        inspect.build_router(folder_in_use),
        runs.build_router(folder_in_use),
    ):
        app.include_router(router, prefix=API_PREFIX)
    static_folder = DEFAULT_STATIC_FOLDER if static_folder is None else Path(static_folder)
    if (static_folder / "index.html").is_file():
        app.mount("/", _FrontEndFiles(directory=static_folder, html=True), name="front_end")
    return app


def openapi_document() -> dict:
    """Return the OpenAPI document of the service.

    The types of the app are generated from it.
    """
    return create_app(Path("."), "x", 0).openapi()


def _add_exception_handlers(app: FastAPI) -> None:
    """Turn the errors of the service into replies."""
    @app.exception_handler(MissingInputs)
    async def missing_inputs_handler(request: Request, error: MissingInputs) -> JSONResponse:
        reply = MissingInputsReply(detail=str(error), missing_inputs=error.roles)
        return JSONResponse(reply.model_dump(mode="json"), status_code=error.status_code)

    @app.exception_handler(inspection.StoredFileChanged)
    async def stored_file_changed_handler(request: Request, error: inspection.StoredFileChanged) -> JSONResponse:
        return JSONResponse(StoredFileChangedReply(detail=str(error)).model_dump(mode="json"), status_code=error.status_code)

    @app.exception_handler(RunConflict)
    async def run_conflict_handler(request: Request, error: RunConflict) -> JSONResponse:
        return JSONResponse(RunActiveReply(detail=str(error)).model_dump(mode="json"), status_code=error.status_code)

    @app.exception_handler(ProjectError)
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
