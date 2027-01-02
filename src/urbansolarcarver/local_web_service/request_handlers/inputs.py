"""Answer requests on input files, surface sets and the base image.

The base image is a map or plan below the model in the 3D view.
"""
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
        """Store an uploaded mesh or weather file.

        A file with the name of a stored one replaces it. A test surface file
        with a new name becomes a surface set that no criterion or study uses
        yet. Status 422 if the file, or another file of the role, cannot be
        read. A maximum volume file also gets status 422 if the maximum volume
        is made from sites.
        """
        store = folder_in_use.store
        data = file.file.read()
        with store.project_lock(name):
            folder_in_use.refuse_while_running(name)
            return input_file_changes.add_input(store, name, role, file.filename or "", data)

    @router.get("/projects/{name}/inputs/{role}")
    def input_files(name: str, role: str) -> list[InputFileInfo]:
        """Return the input files of a role, sorted by name."""
        return input_file_changes.input_files(folder_in_use.store, name, role)

    @router.get("/projects/{name}/inputs/{role}/{file_name}")
    def input_file(name: str, role: str, file_name: str) -> FileResponse:
        """Return an input file as it is stored."""
        return FileResponse(input_file_changes.input_file_path(folder_in_use.store, name, role, file_name), headers=NO_CACHE)

    @router.get("/projects/{name}/inputs/{role}/{file_name}/mesh", response_class=Response,
                responses={**ERROR_RESPONSES, 200: {"content": {"application/octet-stream": {}}}})
    def input_file_mesh(name: str, role: str, file_name: str) -> Response:
        """Return the mesh of an input file as a binary PLY in metres.

        The 3D view needs it for formats that it cannot read, such as DXF.
        Status 404 if there is no such file. Status 422 for the weather file and
        for a file that cannot be read.
        """
        return Response(input_file_changes.input_mesh_as_ply(folder_in_use.store, name, role, file_name),
                        media_type="application/octet-stream", headers=NO_CACHE)

    @router.delete("/projects/{name}/inputs/{role}/{file_name}", responses=ERROR_RESPONSES)
    def remove_input(name: str, role: str, file_name: str,
                     drop_target_picks: bool = Query(False, description=DROP_TARGET_PICKS_QUERY_DESCRIPTION)) -> InputFilesReply:
        """Take an input file out of the project.

        The file moves to inputs/removed/<role>/ under the name in `kept_as`.
        This is null if the file was missing. It is also null for a surface set
        whose file a program has open. That file stays in its folder, but the
        project does not list it any more.

        Status 404 if the project lists no such file. Status 422 in these cases:

        - A criterion or a study uses the surface set as a test surface.
        - The surface set is a view target, and `drop_target_picks` is false.
        - Another file of the role cannot be read.
        - It is a maximum volume file, and the maximum volume is made from
          sites.
        - A picked surface set cannot be joined again (see `remove_input` in
          input_file_changes.py).
        """
        store = folder_in_use.store
        with store.project_lock(name):
            folder_in_use.refuse_while_running(name)
            return input_file_changes.remove_input(store, name, role, file_name, drop_target_picks)

    @router.post("/projects/{name}/inputs/{role}/restore", responses=ERROR_RESPONSES)
    def restore_removed_input(name: str, role: str, request: RestoreRemovedInputRequest) -> InputFilesReply:
        """Add a removed input file again.

        Status 404 if it is not in inputs/removed/<role>/.
        """
        store = folder_in_use.store
        with store.project_lock(name):
            folder_in_use.refuse_while_running(name)
            return input_file_changes.restore_removed_input(store, name, role, request.kept_as, request.file_name)

    @router.get("/projects/{name}/removed-inputs", responses={404: CRITERION_RESPONSES[404]})
    def removed_inputs(name: str) -> RemovedInputsReply:
        """Return the number of removed input files and base images."""
        return RemovedInputsReply(count=input_file_changes.removed_inputs_count(folder_in_use.store, name))

    @router.post("/projects/{name}/removed-inputs/open-folder", status_code=204, response_class=Response,
                 responses={404: {"model": ErrorDetailReply, "description": "There is no such project."}, 422: ERROR_RESPONSES[422]})
    def open_removed_inputs_folder(name: str) -> Response:
        """Open the folder inputs/removed/ of the project on this computer.

        The folder is created if it does not exist.
        """
        folder = input_file_changes.removed_inputs_folder(folder_in_use.store, name)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            open_folder_function(folder)
        except OSError as error:
            raise ProjectError(f"The folder {folder} could not be opened: {error}", status_code=422) from error
        return Response(status_code=204)

    @router.post("/projects/{name}/surface-sets/picked", responses=ERROR_RESPONSES)
    def pick_surface_set(name: str, request: PickedSurfacesRequest) -> InputFileInfo:
        """Make or change a surface set from picks in the 3D view.

        The picks are on the context or the maximum volume.

        `replace` names the picked set to change. Without it, a new set is made.
        No criterion or study uses a new set yet.
        """
        with folder_in_use.writable_project(name) as store:
            return surface_sets.pick_surface_set(store, name, request.picks, request.name, request.replace)

    @router.post("/projects/{name}/surface-sets/drawn", responses=ERROR_RESPONSES)
    def draw_surface_set(name: str, request: DrawnSurfaceRequest) -> InputFileInfo:
        """Make or change a surface set from an outline drawn on the ground.

        `replace` names the drawn set to change. Without it, a new set is made.
        No criterion or study uses a new set yet.
        """
        with folder_in_use.writable_project(name) as store:
            return surface_sets.draw_surface_set(store, name, request.outline, request.name, request.replace)

    @router.get("/projects/{name}/surface-sets/{file_name}/outline", responses=ERROR_RESPONSES)
    def surface_set_outline(name: str, file_name: str) -> GroundOutline:
        """Return the outline of a surface set that was drawn on the ground.

        Status 404 if there is no such set, 422 if it was not drawn.
        """
        return surface_sets.surface_set_outline(folder_in_use.store, name, file_name)

    @router.put("/projects/{name}/surface-sets/{file_name}/name", responses=ERROR_RESPONSES)
    def rename_surface_set(name: str, file_name: str, request: SurfaceSetNameRequest) -> InputFileInfo:
        """Give a surface set another name. Its file keeps its name."""
        with folder_in_use.writable_project(name) as store:
            return surface_sets.rename_surface_set(store, name, file_name, request.name)

    @router.get("/projects/{name}/surface-sets/{file_name}/picks", responses=ERROR_RESPONSES)
    def surface_set_picks(name: str, file_name: str) -> SurfacePicksReply:
        """Return the picks of a surface set that was picked.

        Status 404 if there is no such set, 422 if it was not picked.
        """
        return SurfacePicksReply(picks=surface_sets.surface_set_picks(folder_in_use.store, name, file_name))

    @router.get("/projects/{name}/base-image", responses=ERROR_RESPONSES)
    def base_image_info(name: str) -> BaseImageReply:
        """Return the base image of the project, or a reply without an image."""
        store = folder_in_use.store
        with store.project_lock(name):
            return base_image.base_image_reply(store, name)

    @router.post("/projects/{name}/base-image", responses=ERROR_RESPONSES)
    def add_base_image(name: str, file: UploadFile = File(...)) -> BaseImageReply:
        """Store a PNG or JPEG file as the base image.

        It can have at most 8,192 pixels on a side and 100 MB. An earlier base
        image moves to inputs/removed/base_image/. Results stay up to date,
        because the engine does not use the image.
        """
        store = folder_in_use.store
        data = file.file.read()
        with store.project_lock(name):
            return base_image.add_base_image(store, name, file.filename or "", data)

    @router.get("/projects/{name}/base-image/file", responses=ERROR_RESPONSES)
    def base_image_file(name: str) -> FileResponse:
        """Return the image file. Status 404 without a base image."""
        store = folder_in_use.store
        with store.project_lock(name):
            path = base_image.base_image_path(store, name)
        return FileResponse(path, headers=NO_CACHE)

    @router.put("/projects/{name}/base-image/alignment", responses=ERROR_RESPONSES)
    def save_base_image_alignment(name: str, request: BaseImageAlignmentRequest) -> BaseImageReply:
        """Store where the base image lies.

        null removes the stored position. The app then calculates one. Status
        404 without a base image.
        """
        store = folder_in_use.store
        with store.project_lock(name):
            return base_image.save_alignment(store, name, request.alignment)

    @router.put("/projects/{name}/base-image/opacity", responses=ERROR_RESPONSES)
    def save_base_image_opacity(name: str, request: BaseImageOpacityRequest) -> BaseImageReply:
        """Store the opacity of the base image, from 0 to 1.

        Status 404 without a base image.
        """
        store = folder_in_use.store
        with store.project_lock(name):
            return base_image.save_opacity(store, name, request.opacity)

    @router.delete("/projects/{name}/base-image", responses=ERROR_RESPONSES)
    def remove_base_image(name: str) -> BaseImageReply:
        """Take the base image out of the project.

        Its file moves to inputs/removed/base_image/ under the name in
        `kept_as`. Status 404 without a base image.
        """
        store = folder_in_use.store
        with store.project_lock(name):
            return base_image.remove_base_image(store, name)

    @router.post("/projects/{name}/base-image/restore", responses=ERROR_RESPONSES)
    def restore_base_image(name: str, request: RestoreBaseImageRequest) -> BaseImageReply:
        """Add a removed base image again with the given alignment and opacity.

        Status 404 if the file is not in inputs/removed/base_image/.
        """
        store = folder_in_use.store
        with store.project_lock(name):
            return base_image.restore_base_image(store, name, request)

    return router
