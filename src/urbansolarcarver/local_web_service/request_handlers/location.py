"""Requests about the sun, the location and the cold period."""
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
        """What Simulate's sun tool reads: the project's weather file, North (shared by the criteria; the first that is on) and the
        site's location (typed, else the weather file's)."""
        store = folder_in_use.store
        active = active_criteria(store.criteria(name))
        weather = store.weather_file_path(name)
        north = project_config.load_project_config(store, name, active[0].id if active else None).north_deg
        return sun_study.SunSite(str(weather) if weather is not None else None, north, time_basis, project_location.site_location(store, name))

    @router.get("/projects/{name}/sun-path", responses={404: CRITERION_RESPONSES[404]})
    def sun_path(name: str, criterion: str | None = Query(None, description=SUN_PATH_CRITERION_QUERY_DESCRIPTION)) -> SunPath:
        """The sun path of a criterion's stored settings (default: the first criterion that is on, the first one when none is)."""
        store = folder_in_use.store
        if criterion is None:
            active = active_criteria(store.criteria(name))
            criterion = active[0].id if active else None
        return sun_path_for_config(project_config.load_project_config(store, name, criterion))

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

    @router.get("/projects/{name}/cold-period", responses=ERROR_RESPONSES)
    def cold_period(name: str, base_temperature: float = Query(ge=-60, le=60, allow_inf_nan=False)) -> ColdPeriodReply:
        """The cold period of the weather file for a base temperature; the page sends balance_temperature - balance_offset as shown."""
        return project_location.cold_period(folder_in_use.store, name, base_temperature)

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

    return router
