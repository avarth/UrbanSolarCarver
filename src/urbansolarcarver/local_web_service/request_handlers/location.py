"""Requests about the location, the sun and the cold period."""
from __future__ import annotations

from fastapi import APIRouter, Query
from fastapi.responses import Response

from .. import location_data, project_config, project_location, sun_study
from ..api_models import ColdPeriodReply, ErrorDetailReply, SunChart, SunPath, SunPositions
from ..criteria import active_criteria
from ..run_summary import sun_path_for_config
from .shared import CRITERION_RESPONSES, ERROR_RESPONSES, ProjectsFolderInUse

TIME_BASIS_QUERY_DESCRIPTION = ("The clock the times are read in: standard (the weather file's local standard time), daylight_saving "
                                "(an hour ahead) or solar (true solar time, noon when the sun crosses the meridian).")
SUN_PATH_CRITERION_QUERY_DESCRIPTION = "The id of a criterion; the first criterion that is on when omitted (the first one when none is)."


def build_router(folder_in_use: ProjectsFolderInUse) -> APIRouter:
    """Return the routes of this file."""
    router = APIRouter()

    def sun_site(name: str, time_basis: str) -> sun_study.SunSite:
        """Return what the sun path of Simulate depends on.

        North is the same for all criteria, so that any of them can give it. The
        first one that is not bypassed is used.
        """
        store = folder_in_use.store
        active = active_criteria(store.criteria(name))
        weather = store.weather_file_path(name)
        north = project_config.load_project_config(store, name, active[0].id if active else None).north_deg
        return sun_study.SunSite(str(weather) if weather is not None else None, north, time_basis, project_location.site_location(store, name))

    @router.get("/projects/{name}/sun-path", responses={404: CRITERION_RESPONSES[404]})
    def sun_path(name: str, criterion: str | None = Query(None, description=SUN_PATH_CRITERION_QUERY_DESCRIPTION)) -> SunPath:
        """Return the sun path on the first and last day of an analysis period.

        The period is that of a sun hours criterion. The reply has no days if
        the criterion has another mode, or if the period or the location is
        missing.

        Without `criterion`, the first criterion that is not bypassed is used.
        If all are bypassed, the first one is used.
        """
        store = folder_in_use.store
        if criterion is None:
            active = active_criteria(store.criteria(name))
            criterion = active[0].id if active else None
        return sun_path_for_config(project_config.load_project_config(store, name, criterion))

    @router.get("/projects/{name}/sun-chart", responses={404: {"model": ErrorDetailReply, "description": sun_study.NO_LOCATION_MESSAGE},
                                                         422: {"model": ErrorDetailReply, "description": "The date is not MM-DD."}})
    def sun_chart(name: str, date: str = Query("06-21", description="The day whose arc is drawn, MM-DD."),
                  time_basis: str = Query("standard", description=TIME_BASIS_QUERY_DESCRIPTION)) -> SunChart:
        """Return the sun path of the year and of one day, for Simulate.

        For the year, the reply has the paths on the March equinox and the two
        solstices. It also has a line for each whole hour with sun, which joins
        the positions at this hour throughout the year (analemma).

        Status 404 if the project has neither a typed location nor a weather
        file. Status 422 if `date`, `time_basis` or a stored setting is not
        valid.
        """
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
        """Return the positions of the sun during a range of days and hours.

        Only positions above the horizon are returned. If `end` is before
        `start`, the hours run over midnight. If the range has more than 240
        times, only every second day is used, or every third and so on. The
        times of a day are never reduced. A small step can therefore give more
        than 240 positions.

        Status 404 if the project has neither a typed location nor a weather
        file. Status 422 if a date, a time, the step, `time_basis` or a stored
        setting is not valid.
        """
        first, last = sun_study.parse_date(from_date), sun_study.parse_date(to_date)
        return sun_study.sun_positions(sun_site(name, time_basis), first, last, start, end, step)

    @router.get("/projects/{name}/cold-period", responses=ERROR_RESPONSES)
    def cold_period(name: str, base_temperature: float = Query(ge=-60, le=60, allow_inf_nan=False)) -> ColdPeriodReply:
        """Return the cold period in the weather file of a project.

        This is the longest part of the year in which the temperature, averaged
        over 31 days, is below `base_temperature` in °C (see cold_period.py).
        For the benefit mode, the app sends `balance_temperature` -
        `balance_offset`. Status 422 if the weather file cannot be read. If
        there is none, the reply says so and is not an error.
        """
        return project_location.cold_period(folder_in_use.store, name, base_temperature)

    @router.get("/cities", response_class=Response, responses={200: {"content": {"application/json": {}}}})
    def cities() -> Response:
        """Return the list of cities in which the app searches for a name.

        location_data.py explains the file.
        """
        return Response(content=location_data.CITIES_FILE.read_bytes(), media_type="application/json")

    @router.get("/world-outline", response_class=Response, responses={200: {"content": {"application/json": {}}}})
    def world_outline() -> Response:
        """Return the outlines of the countries for the map of the world.

        location_data.py explains the file.
        """
        return Response(content=location_data.WORLD_OUTLINE_FILE.read_bytes(), media_type="application/json")

    return router
