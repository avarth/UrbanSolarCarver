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

    @router.put("/projects/{name}/typical-building", responses={409: ERROR_RESPONSES[409], 422: CONFIG_OR_MESSAGE_ERROR})
    def save_typical_building(name: str, request: TypicalBuildingRequest) -> TypicalBuildingReply:
        """Save the typical building's values and, when library_id is sent, the library entry they came from (choosing an entry sends
        its values and id; null: from none); a value that is not valid is 422 with its field (a window share as "wwr.<side>"), and
        nothing changes then. The weights are not calculated again here."""
        with folder_in_use.writable_project(name) as store:
            if "library_id" in request.model_fields_set:
                return typical_building.save(store, name, request.values, request.library_id)
            return typical_building.save(store, name, request.values)

    @router.post("/projects/{name}/typical-building/calculate",
                 responses={404: {"model": ErrorDetailReply, "description": f"{typical_building.NO_WEATHER_FILE_MESSAGE} Or: "
                                                                            f"{typical_building.NO_BUILDING_MESSAGE}"},
                            **ERROR_RESPONSES})
    def calculate_typical_building(name: str) -> TypicalBuildingReply:
        """Calculate the hourly weights of the stored typical building with the project's weather file (about 7 s; GET
        .../progress tells how far it has come); 404 without a building or a weather file, 409 while a run of the project is
        active."""
        store = folder_in_use.store
        with store.project_lock(name):      # not held while the weights are calculated: calculate takes it to put them in place
            folder_in_use.refuse_while_running(name)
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

    return router
