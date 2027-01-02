"""Requests about the typical building of a project and the library."""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import Response

from .. import typical_building
from ..api_models import (
    ConfigErrorReply, ErrorDetailReply, NewLibraryEntryRequest, TypicalBuildingLibraryEntry, TypicalBuildingProgressReply,
    TypicalBuildingReply, TypicalBuildingRequest, TypicalBuildingWeightsReply, UpdateLibraryEntryRequest,
)
from .shared import CONFIG_OR_MESSAGE_ERROR, ERROR_RESPONSES, ProjectsFolderInUse

_LIBRARY_RESPONSES = {
    404: {"model": ErrorDetailReply, "description": "There is no such building in the library."},
    409: {"model": ErrorDetailReply, "description": "The entry is an example (read-only), or the name is in use."},
    422: {"model": ConfigErrorReply, "description": "A value or the name is not valid (the fields)."},
}


def build_router(folder_in_use: ProjectsFolderInUse) -> APIRouter:
    """Return the routes of this file."""
    router = APIRouter()

    @router.get("/typical-building-library")
    def typical_building_library() -> list[TypicalBuildingLibraryEntry]:
        """Return the library of typical buildings.

        The examples come first, then the buildings that the user has saved,
        sorted by name.
        """
        return [entry.reply() for entry in typical_building.library()]

    @router.post("/typical-building-library", responses={409: _LIBRARY_RESPONSES[409], 422: _LIBRARY_RESPONSES[422]})
    def add_typical_building_library_entry(request: NewLibraryEntryRequest) -> TypicalBuildingLibraryEntry:
        """Save a new building in the library.

        Status 409 if the name is in use. Status 422 if the name or a value is
        not valid.
        """
        return typical_building.add_entry(request.name, request.values).reply()

    @router.put("/typical-building-library/{entry_id}", responses=_LIBRARY_RESPONSES)
    def update_typical_building_library_entry(entry_id: str, request: UpdateLibraryEntryRequest) -> TypicalBuildingLibraryEntry:
        """Change the name or the values of a building in the library.

        Projects that have a copy of the values do not change. Status 404 if
        there is no such building. Status 409 if it is an example or if the name
        is in use. Status 422 if the name or a value is not valid.
        """
        return typical_building.update_entry(entry_id, request.name, request.values).reply()

    @router.delete("/typical-building-library/{entry_id}", status_code=204, response_class=Response,
                   responses={404: _LIBRARY_RESPONSES[404], 409: _LIBRARY_RESPONSES[409]})
    def delete_typical_building_library_entry(entry_id: str) -> Response:
        """Delete a building from the library.

        Projects keep their copy of its values. Status 404 if there is no such
        building. Status 409 if it is an example.
        """
        typical_building.delete_entry(entry_id)
        return Response(status_code=204)

    @router.get("/projects/{name}/typical-building", responses={404: {"model": ErrorDetailReply, "description": "There is no such project."}})
    def get_typical_building(name: str) -> TypicalBuildingReply:
        """Return the typical building of a project with its weights' state.

        Without a building, the reply has no values and the state is
        "not_chosen".
        """
        return typical_building.reply(folder_in_use.store, name)

    @router.put("/projects/{name}/typical-building", responses={409: ERROR_RESPONSES[409], 422: CONFIG_OR_MESSAGE_ERROR})
    def save_typical_building(name: str, request: TypicalBuildingRequest) -> TypicalBuildingReply:
        """Store the typical building of a project.

        The weights are not calculated again. Status 409 if a run of the project
        is active. Status 422 if a value is not valid or if the library has no
        building `library_id`.
        """
        with folder_in_use.writable_project(name) as store:
            if "library_id" in request.model_fields_set:
                return typical_building.save(store, name, request.values, request.library_id)
            return typical_building.save(store, name, request.values)

    @router.post("/projects/{name}/typical-building/calculate",
                 responses={404: {"model": ErrorDetailReply, "description": f"{typical_building.NO_WEATHER_FILE_MESSAGE} Or: "
                                                                            f"{typical_building.NO_BUILDING_MESSAGE}"},
                            **ERROR_RESPONSES})
    def calculate_typical_building(name: str) -> TypicalBuildingReply:
        """Calculate the hourly weights of the typical building.

        The reply comes when the calculation is complete. Status 404 if the
        project has no building or no weather file. Status 409 if a run of the
        project is active. Status 422 if the calculation fails.
        """
        store = folder_in_use.store
        # The lock is released before the calculation, which takes seconds.
        # Requests that need the lock would otherwise wait until its end.
        with store.project_lock(name):
            folder_in_use.refuse_while_running(name)
        typical_building.calculate(store, name)
        return typical_building.reply(store, name)

    @router.get("/projects/{name}/typical-building/progress", responses={404: {"model": ErrorDetailReply, "description": "There is no such project."}})
    def typical_building_progress(name: str) -> TypicalBuildingProgressReply:
        """Return how much of the calculation of the weights is done.

        `share_done` is null if no calculation is running. The calculation can
        also be part of a carving run.
        """
        return TypicalBuildingProgressReply(share_done=typical_building.calculation_progress(folder_in_use.store, name))

    @router.get("/projects/{name}/typical-building/weights",
                responses={404: {"model": ErrorDetailReply, "description": "The typical building has not been calculated."}})
    def typical_building_weights(name: str) -> TypicalBuildingWeightsReply:
        """Return the weights of the typical building for each hour of the year.

        They are those of the last calculation, also if they are out of date.
        Status 404 if there are none.
        """
        return typical_building.weights_reply(folder_in_use.store, name)

    return router
