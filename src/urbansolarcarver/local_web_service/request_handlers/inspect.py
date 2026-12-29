"""Requests of Inspect: the face directions of the mesh files."""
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

# A turn or a restore of a test surface file in Inspect: a run is active, or the stored file is not the version named.
_STORED_FILE_CHANGED_RESPONSE = {
    "model": Union[StoredFileChangedReply, RunActiveReply],
    "description": "A run of this project is active (run_active), or the file changed in the project folder since Inspect read it (stored_file_changed).",
}


def build_router(folder_in_use: ProjectsFolderInUse) -> APIRouter:
    """Return the routes of this file."""
    router = APIRouter()

    @router.get("/projects/{name}/inspect", responses={404: {"model": ErrorDetailReply, "description": "There is no such project."}, 422: ERROR_RESPONSES[422]})
    def inspect_inputs(name: str) -> InspectReply:
        """The summary of each mesh file of the project (inspection.py); allowed while a run is active."""
        return inspection.project_inspection(folder_in_use.store, name)

    @router.get("/projects/{name}/inspect/test_surfaces/{file_name}/geometry", response_class=Response,
                responses={200: {"content": {"application/octet-stream": {}}}, 404: {"model": ErrorDetailReply, "description": "There is no such project or file."}})
    def inspect_test_surface_geometry(name: str, file_name: str) -> Response:
        """The triangles of a test surface file with the surface of each (layout in inspection.inspection_geometry)."""
        return Response(inspection.inspection_geometry(folder_in_use.store, name, file_name), media_type="application/octet-stream", headers=NO_CACHE)

    @router.get("/projects/{name}/inspect/test_surfaces/{file_name}/facing-into-mass",
                responses={404: {"model": ErrorDetailReply, "description": "There is no such project or file."}, 422: ERROR_RESPONSES[422],
                           503: {"model": ErrorDetailReply, "description": "The check could not run on the GPU just now."}})
    def inspect_facing_into_mass(name: str, file_name: str) -> FacingIntoMassReply:
        """The surfaces of a test surface file that face into the context (facing_into_mass.py), worked out
        only when Inspect asks, on the user's press; allowed while a run is active. A context replaced in the
        project folder is built into the joined context first."""
        folder_in_use.store.open(name)      # 404 for an unknown project, before the refresh
        folder_in_use.refresh_changed_inputs(name)
        return facing_into_mass.check_test_surface_file(folder_in_use.store, name, file_name)

    @router.post("/projects/{name}/inspect/test_surfaces/{file_name}/turn",
                 responses={404: {"model": ErrorDetailReply, "description": "There is no such project or file."}, **ERROR_RESPONSES,
                            409: _STORED_FILE_CHANGED_RESPONSE,
                            500: {"model": ErrorDetailReply, "description": "The turned file did not load as turned, so nothing was saved."}})
    def turn_test_surfaces(name: str, file_name: str, request: TurnSurfacesRequest) -> InspectedFile:
        """Turn surfaces of a test surface file the other way and save the file, keeping its original (inspection.save_turned_surfaces).

        The files changed in the project folder are built in first; a stored file that is not the version named is refused (409)."""
        with folder_in_use.writable_project(name) as store:
            return inspection.save_turned_surfaces(store, name, file_name, request.surfaces, version=request.version)

    @router.post("/projects/{name}/inspect/test_surfaces/{file_name}/restore",
                 responses={404: {"model": ErrorDetailReply, "description": "There is no such project or file, or no original is kept."}, **ERROR_RESPONSES,
                            409: _STORED_FILE_CHANGED_RESPONSE})
    def restore_test_surface_original(name: str, file_name: str, request: RestoreOriginalRequest) -> InspectedFile:
        """Put the original of a test surface file back in place of the saved one (inspection.restore_original).

        The files changed in the project folder are built in first; a stored file that is not the version named is refused (409)."""
        with folder_in_use.writable_project(name) as store:
            return inspection.restore_original(store, name, file_name, version=request.version)

    return router
