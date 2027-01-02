"""Answer requests of the Inspect workspace, which checks the input meshes."""
from __future__ import annotations

from typing import Union

from fastapi import APIRouter
from fastapi.responses import Response

from .. import facing_into_mass, inspection
from ..api_models import (
    ErrorDetailReply, FacingIntoMassReply, InspectReply, InspectedFile, RestoreOriginalRequest, RunActiveReply, StoredFileChangedReply,
    TurnSurfacesRequest,
)
from .shared import ERROR_RESPONSES, NO_CACHE, ProjectsFolderInUse

# Reply 409 for turning and restoring test surfaces.
_STORED_FILE_CHANGED_RESPONSE = {
    "model": Union[StoredFileChangedReply, RunActiveReply],
    "description": "A run of this project is active (run_active), or the file changed in the project folder since Inspect read it (stored_file_changed).",
}


def build_router(folder_in_use: ProjectsFolderInUse) -> APIRouter:
    """Return the routes of this file."""
    router = APIRouter()

    @router.get("/projects/{name}/inspect", responses={404: {"model": ErrorDetailReply, "description": "There is no such project."}, 422: ERROR_RESPONSES[422]})
    def inspect_inputs(name: str) -> InspectReply:
        """Return the results of the check for all mesh files of the project.

        This is also possible while a run is active.
        """
        return inspection.project_inspection(folder_in_use.store, name)

    @router.get("/projects/{name}/inspect/test_surfaces/{file_name}/geometry", response_class=Response,
                responses={200: {"content": {"application/octet-stream": {}}}, 404: {"model": ErrorDetailReply, "description": "There is no such project or file."}})
    def inspect_test_surface_geometry(name: str, file_name: str) -> Response:
        """Return the triangles of a test surface file in a binary format.

        `inspection_geometry` in inspection.py describes the format.
        """
        return Response(inspection.inspection_geometry(folder_in_use.store, name, file_name), media_type="application/octet-stream", headers=NO_CACHE)

    @router.get("/projects/{name}/inspect/test_surfaces/{file_name}/facing-into-mass",
                responses={404: {"model": ErrorDetailReply, "description": "There is no such project or file."}, 422: ERROR_RESPONSES[422],
                           503: {"model": ErrorDetailReply, "description": "The check could not run on the GPU just now."}})
    def inspect_facing_into_mass(name: str, file_name: str) -> FacingIntoMassReply:
        """Find test surfaces of a file that face into an existing building.

        Input files that were changed in the project folder are built in first.
        This is not done during a run of the project. The check then uses the
        context that the run started with. If a context file cannot be read, the
        check uses the context from before the change and gives no error.
        """
        folder_in_use.store.open(name)      # 404 for an unknown project, before the refresh
        folder_in_use.refresh_changed_inputs(name)
        return facing_into_mass.check_test_surface_file(folder_in_use.store, name, file_name)

    @router.post("/projects/{name}/inspect/test_surfaces/{file_name}/turn",
                 responses={404: {"model": ErrorDetailReply, "description": "There is no such project or file."}, **ERROR_RESPONSES,
                            409: _STORED_FILE_CHANGED_RESPONSE,
                            500: {"model": ErrorDetailReply, "description": "The turned file did not load as turned, so nothing was saved."}})
    def turn_test_surfaces(name: str, file_name: str, request: TurnSurfacesRequest) -> InspectedFile:
        """Turn surfaces of a test surface file to face the other way.

        A copy of the file is kept before the first change. Files that were
        changed in the project folder are read again first. Status 409 if this
        file is then not the version named in the request.
        """
        with folder_in_use.writable_project(name) as store:
            return inspection.save_turned_surfaces(store, name, file_name, request.surfaces, version=request.version)

    @router.post("/projects/{name}/inspect/test_surfaces/{file_name}/restore",
                 responses={404: {"model": ErrorDetailReply, "description": "There is no such project or file, or no original is kept."}, **ERROR_RESPONSES,
                            409: _STORED_FILE_CHANGED_RESPONSE})
    def restore_test_surface_original(name: str, file_name: str, request: RestoreOriginalRequest) -> InspectedFile:
        """Put back the copy from before any surface of a file was turned.

        Files that were changed in the project folder are read again first.
        Status 409 if this file is then not the version named in the request.
        """
        with folder_in_use.writable_project(name) as store:
            return inspection.restore_original(store, name, file_name, version=request.version)

    return router
