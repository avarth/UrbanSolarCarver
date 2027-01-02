"""Location of a project for the sun, and the cold period of its weather file.

The position of the sun depends on the latitude, the longitude and the time
zone. The user can type these three values. Otherwise they come from the first
line of the weather file, which starts with LOCATION. This line has the city in
field 1, the country in field 3 and the three values in fields 6 to 8, counted
from 0.
"""
from __future__ import annotations

from dataclasses import asdict

from ..sun_and_sky.cold_period import cold_period_from_weather_file
from ..settings.site_location import SiteLocation, distance_km
from . import location_data
from .api_models import ColdPeriodDates, ColdPeriodReply, NearestCityReply, ProjectJson, SiteLocationReply
from .criteria import has_typed_location
from .project_config import stored_shared_settings
from .projects import ProjectError, ProjectStore


def cold_period(store: ProjectStore, name: str, base_temperature: float) -> ColdPeriodReply:
    """Return the cold period in the weather file of a project.

    This is the longest part of the year in which the temperature, averaged over
    31 days, is below `base_temperature` in °C (see cold_period.py).

    Raises
    ------
    ProjectError
        With status 422 if the weather file cannot be read.
    """
    weather_path = store.weather_file_path(name)
    if weather_path is None:
        return ColdPeriodReply(status="no_weather_file")
    try:
        period = cold_period_from_weather_file(str(weather_path), base_temperature)
    except Exception as error:
        # OSError if Ladybug cannot read the file. ValueError if the file has
        # no temperatures.
        raise ProjectError(f"The weather file cannot be read: {error}", status_code=422) from error
    if period is None:
        return ColdPeriodReply(status="none")
    return ColdPeriodReply(status="found", period=ColdPeriodDates(**asdict(period)))


def _weather_location_fields(store: ProjectStore, name: str) -> list[str] | None:
    """Return the fields of the first line of the weather file.

    None if there is no file or if the line does not start with LOCATION.
    """
    weather_path = store.weather_file_path(name)
    if weather_path is None:
        return None
    with weather_path.open(encoding="utf-8", errors="replace") as weather_file:
        location_fields = weather_file.readline().strip().split(",")
    return location_fields if location_fields[0].upper() == "LOCATION" else None


def weather_location(store: ProjectStore, name: str) -> str | None:
    """Return the city and the country in the weather file.

    An example is "Athens, GRC". None if there is no file, or if its first line
    is too short or does not start with LOCATION.
    """
    location_fields = _weather_location_fields(store, name)
    if location_fields is None or len(location_fields) < 4:
        return None
    city, country = (" ".join(location_fields[index].split()) for index in (1, 3))
    return f"{city}, {country}"


def weather_latitude(store: ProjectStore, name: str) -> float | None:
    """Return the latitude in the weather file in degrees.

    None if there is no file or no valid latitude in it.
    """
    location_fields = _weather_location_fields(store, name)
    if location_fields is None or len(location_fields) < 7:
        return None
    try:
        latitude = float(location_fields[6])
    except ValueError:
        return None
    return latitude if -90.0 <= latitude <= 90.0 else None


def weather_file_location(store: ProjectStore, name: str) -> SiteLocation | None:
    """Return the location in the weather file.

    None if there is no file or if its first line does not start with LOCATION.
    None also if one of the three values is missing, is not a number or is out
    of its range. The ranges are those of the typed values.
    """
    location_fields = _weather_location_fields(store, name)
    if location_fields is None or len(location_fields) < 9:
        return None
    try:
        latitude, longitude, time_zone = (float(location_fields[index]) for index in (6, 7, 8))
    except ValueError:
        return None
    if not (-90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0 and -12.0 <= time_zone <= 14.0):
        return None
    return SiteLocation(latitude, longitude, time_zone)


def typed_site_location(store: ProjectStore, name: str) -> SiteLocation | None:
    """Return the location that the user has typed.

    None if one of the three values is missing or is not a number, for example
    after a wrong edit of config.yaml by hand. The project can then still be
    opened. The ranges are not checked here. The engine reports a wrong value
    when it checks the settings.
    """
    shared = stored_shared_settings(store.open(name), name)
    if not has_typed_location(shared):
        return None
    try:
        return SiteLocation(float(shared["latitude"]), float(shared["longitude"]), float(shared["time_zone"]))
    except (TypeError, ValueError):
        return None


def site_location(store: ProjectStore, name: str) -> SiteLocation | None:
    """Return the location for which the sun is calculated.

    This is the typed location if there is one, otherwise that of the weather
    file. None if there is neither.
    """
    typed = typed_site_location(store, name)
    return typed if typed is not None else weather_file_location(store, name)


def site_location_fields(store: ProjectStore, name: str, project_json: ProjectJson) -> dict:
    """Return the fields on the location for the reply on a project.

    Returns
    -------
    dict
        `site_location` is a `SiteLocationReply` or None. `weather_distance_km`
        is the distance from the typed location to that of the weather file. It
        is None if one of them is missing. `weather_time_zone` is the time zone
        of the weather file or None.
    """
    typed = typed_site_location(store, name)
    from_file = weather_file_location(store, name)
    if typed is not None:
        site_location = SiteLocationReply(**asdict(typed), source="typed", time_zone_origin=project_json.time_zone_origin)
    elif from_file is not None:
        site_location = SiteLocationReply(**asdict(from_file), source="weather_file", time_zone_origin="weather_file")
    else:
        site_location = None
    if site_location is not None:
        near = location_data.nearest_city(site_location.latitude, site_location.longitude)
        if near is not None:
            city, city_distance = near
            site_location.nearest_city = NearestCityReply(name=city.name, country=city.country, distance_km=city_distance)
    distance = None
    if typed is not None and from_file is not None:
        distance = distance_km(typed.latitude, typed.longitude, from_file.latitude, from_file.longitude)
    return {"site_location": site_location, "weather_distance_km": distance,
            "weather_time_zone": from_file.time_zone if from_file is not None else None}
