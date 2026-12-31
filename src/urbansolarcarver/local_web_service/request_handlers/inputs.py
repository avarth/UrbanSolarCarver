"""Requests about input files, surface sets, the base image and removed files."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from fastapi import APIRouter, File, Query, UploadFile
from fastapi.responses import FileResponse, Response

from .. import base_image, input_file_changes, surface_sets
from ..api_models import (
    BaseImageAlignmentRequest, BaseImageOpacityRequest, BaseImageReply, DrawnSurfaceRequest, ErrorDetailReply, GroundOutline,
    InputFileInfo, InputFilesReply, PickedSurfacesRequest, RemovedInputsReply, RestoreBaseImageRequest, RestoreRemovedInputRequest,
    SurfacePicksReply, SurfaceSetNameRequest,
)
from ..projects import ProjectError
from .shared import CRITERION_RESPONSES, ERROR_RESPONSES, NO_CACHE, ProjectsFolderInUse

DROP_TARGET_PICKS_QUERY_DESCRIPTION = ("A surface set that criteria pick as a view target: remove it all the same and take it out of their "
                                       "view targets (the user said yes). Without it such a removal is refused, naming the criteria.")


def build_router(folder_in_use: ProjectsFolderInUse, open_folder_function: Callable[[Path], None]) -> APIRouter:
    """Return the routes of this file."""
    router = APIRouter()

    @router.post("/projects/{name}/inputs/{role}", responses=ERROR_RESPONSES)
    def add_input(name: str, role: str, file: UploadFile = File(...)) -> InputFilesReply:
        store = folder_in_use.store
        data = file.file.read()
        with store.project_lock(name):
            folder_in_use.refuse_while_running(name)
            return input_file_changes.add_input(store, name, role, file.filename or "", data)

    @router.get("/projects/{name}/inputs/{role}")
    def input_files(name: str, role: str) -> list[InputFileInfo]:
        return input_file_changes.input_files(folder_in_use.store, name, role)

    @router.get("/projects/{name}/inputs/{role}/{file_name}")
    def input_file(name: str, role: str, file_name: str) -> FileResponse:
        return FileResponse(input_file_changes.input_file_path(folder_in_use.store, name, role, file_name), headers=NO_CACHE)

    @router.get("/projects/{name}/inputs/{role}/{file_name}/mesh", response_class=Response,
                responses={**ERROR_RESPONSES, 200: {"content": {"application/octet-stream": {}}}})
    def input_file_mesh(name: str, role: str, file_name: str) -> Response:
        """The mesh of an input file as the engine reads it, as a PLY in metres: what the 3D view draws of a file that it
        cannot read itself (DXF)."""
        return Response(input_file_changes.input_mesh_as_ply(folder_in_use.store, name, role, file_name),
                        media_type="application/octet-stream", headers=NO_CACHE)

    @router.delete("/projects/{name}/inputs/{role}/{file_name}", responses=ERROR_RESPONSES)
    def remove_input(name: str, role: str, file_name: str,
                     drop_target_picks: bool = Query(False, description=DROP_TARGET_PICKS_QUERY_DESCRIPTION)) -> InputFilesReply:
        """Take an input file out of the project; it is kept under inputs/removed/<role>/ (``kept_as``). A surface set used as a test
        surface is refused (422); one that criteria pick as a target is refused (422, naming them) unless *drop_target_picks*."""
        store = folder_in_use.store
        with store.project_lock(name):
            folder_in_use.refuse_while_running(name)
            return input_file_changes.remove_input(store, name, role, file_name, drop_target_picks)

    @router.post("/projects/{name}/inputs/{role}/restore", responses=ERROR_RESPONSES)
    def restore_removed_input(name: str, role: str, request: RestoreRemovedInputRequest) -> InputFilesReply:
        """Add a removed input back from inputs/removed/<role>/ (the undo of a removal); 404 when the kept file is not there."""
        store = folder_in_use.store
        with store.project_lock(name):
            folder_in_use.refuse_while_running(name)
            return input_file_changes.restore_removed_input(store, name, role, request.kept_as, request.file_name)

    @router.get("/projects/{name}/removed-inputs", responses={404: CRITERION_RESPONSES[404]})
    def removed_inputs(name: str) -> RemovedInputsReply:
        """How many removed inputs the project folder keeps under inputs/removed/."""
        return RemovedInputsReply(count=input_file_changes.removed_inputs_count(folder_in_use.store, name))

    @router.post("/projects/{name}/removed-inputs/open-folder", status_code=204, response_class=Response,
                 responses={404: {"model": ErrorDetailReply, "description": "There is no such project."}, 422: ERROR_RESPONSES[422]})
    def open_removed_inputs_folder(name: str) -> Response:
        """Open inputs/removed/ of the project in the file manager of this computer (made when missing)."""
        folder = input_file_changes.removed_inputs_folder(folder_in_use.store, name)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            open_folder_function(folder)
        except OSError as error:
            raise ProjectError(f"The folder {folder} could not be opened: {error}", status_code=422) from error
        return Response(status_code=204)

    @router.post("/projects/{name}/surface-sets/picked", responses=ERROR_RESPONSES)
    def pick_surface_set(name: str, request: PickedSurfacesRequest) -> InputFileInfo:
        """Make a surface set from picks on the surroundings: a new stored test surface file, or
        the picked set *replace*. The reply is the set; a criterion or study then uses it with its own PUT."""
        with folder_in_use.writable_project(name) as store:
            return surface_sets.pick_surface_set(store, name, request.picks, request.name, request.replace)

    @router.post("/projects/{name}/surface-sets/drawn", responses=ERROR_RESPONSES)
    def draw_surface_set(name: str, request: DrawnSurfaceRequest) -> InputFileInfo:
        """Make a surface set from an outline drawn on the ground: a new stored test surface file,
        or the drawn set *replace*. The reply is the set; a criterion or study then uses it with its own PUT."""
        with folder_in_use.writable_project(name) as store:
            return surface_sets.draw_surface_set(store, name, request.outline, request.name, request.replace)

    @router.get("/projects/{name}/surface-sets/{file_name}/outline", responses=ERROR_RESPONSES)
    def surface_set_outline(name: str, file_name: str) -> GroundOutline:
        """The outline of a set drawn on the ground (Edit outline)."""
        return surface_sets.surface_set_outline(folder_in_use.store, name, file_name)

    @router.put("/projects/{name}/surface-sets/{file_name}/name", responses=ERROR_RESPONSES)
    def rename_surface_set(name: str, file_name: str, request: SurfaceSetNameRequest) -> InputFileInfo:
        """Show a stored test surface file by another name; the file keeps its stored name."""
        with folder_in_use.writable_project(name) as store:
            return surface_sets.rename_surface_set(store, name, file_name, request.name)

    @router.get("/projects/{name}/surface-sets/{file_name}/picks", responses=ERROR_RESPONSES)
    def surface_set_picks(name: str, file_name: str) -> SurfacePicksReply:
        """The picks of a set picked on the surroundings (Edit picks)."""
        return SurfacePicksReply(picks=surface_sets.surface_set_picks(folder_in_use.store, name, file_name))

    @router.get("/projects/{name}/base-image", responses=ERROR_RESPONSES)
    def base_image_info(name: str) -> BaseImageReply:
        """The project's base image (a map or plan under the model in the 3D view), or an empty reply."""
        store = folder_in_use.store
        with store.project_lock(name):
            return base_image.base_image_reply(store, name)

    @router.post("/projects/{name}/base-image", responses=ERROR_RESPONSES)
    def add_base_image(name: str, file: UploadFile = File(...)) -> BaseImageReply:
        """Store a PNG or JPEG (at most 8,192 pixels a side and 100 MB) as the base image; a file it replaces is kept under
        inputs/removed/base_image/. It is not an input: no result goes out of date."""
        store = folder_in_use.store
        data = file.file.read()
        with store.project_lock(name):
            return base_image.add_base_image(store, name, file.filename or "", data)

    @router.get("/projects/{name}/base-image/file", responses=ERROR_RESPONSES)
    def base_image_file(name: str) -> FileResponse:
        """The stored image file; 404 without a base image."""
        store = folder_in_use.store
        with store.project_lock(name):
            path = base_image.base_image_path(store, name)
        return FileResponse(path, headers=NO_CACHE)

    @router.put("/projects/{name}/base-image/alignment", responses=ERROR_RESPONSES)
    def save_base_image_alignment(name: str, request: BaseImageAlignmentRequest) -> BaseImageReply:
        """Save where the base image lies (None: the starting placement); 404 without a base image."""
        store = folder_in_use.store
        with store.project_lock(name):
            return base_image.save_alignment(store, name, request.alignment)

    @router.put("/projects/{name}/base-image/opacity", responses=ERROR_RESPONSES)
    def save_base_image_opacity(name: str, request: BaseImageOpacityRequest) -> BaseImageReply:
        """Save the base image's opacity, 0 to 1; 404 without a base image."""
        store = folder_in_use.store
        with store.project_lock(name):
            return base_image.save_opacity(store, name, request.opacity)

    @router.delete("/projects/{name}/base-image", responses=ERROR_RESPONSES)
    def remove_base_image(name: str) -> BaseImageReply:
        """Take the base image out of the project; its file is kept under inputs/removed/base_image/ (``kept_as``)."""
        store = folder_in_use.store
        with store.project_lock(name):
            return base_image.remove_base_image(store, name)

    @router.post("/projects/{name}/base-image/restore", responses=ERROR_RESPONSES)
    def restore_base_image(name: str, request: RestoreBaseImageRequest) -> BaseImageReply:
        """Bring a kept base image file back with the alignment and opacity given (the undo of a removal); 404 when the kept file
        is not there."""
        store = folder_in_use.store
        with store.project_lock(name):
            return base_image.restore_base_image(store, name, request)

    return router
