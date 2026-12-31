"""Where the sun's location of a project comes from, and its cold period.

The location is typed in the settings, or comes from the weather file.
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
    """The cold period of the project's weather file for *base_temperature* (cold_period.py)."""
    weather_path = store.weather_file_path(name)
    if weather_path is None:
        return ColdPeriodReply(status="no_weather_file")
    try:
        period = cold_period_from_weather_file(str(weather_path), base_temperature)
    except Exception as error:      # Ladybug's reader fails with AssertionError, IndexError or ValueError, by what is wrong
        raise ProjectError(f"The weather file cannot be read: {error}", status_code=422) from error
    if period is None:
        return ColdPeriodReply(status="none")
    return ColdPeriodReply(status="found", period=ColdPeriodDates(**asdict(period)))


def _weather_location_fields(store: ProjectStore, name: str) -> list[str] | None:
    """The comma-separated fields of the weather file's LOCATION line; None without a file or that line."""
    weather_path = store.weather_file_path(name)
    if weather_path is None:
        return None
    with weather_path.open(encoding="utf-8", errors="replace") as weather_file:
        location_fields = weather_file.readline().strip().split(",")
    return location_fields if location_fields[0].upper() == "LOCATION" else None


def weather_location(store: ProjectStore, name: str) -> str | None:
    """'<city>, <country>' from the LOCATION line of the weather file; None without a usable file."""
    location_fields = _weather_location_fields(store, name)
    if location_fields is None or len(location_fields) < 4:
        return None
    city, country = (" ".join(location_fields[index].split()) for index in (1, 3))
    return f"{city}, {country}"


def weather_latitude(store: ProjectStore, name: str) -> float | None:
    """Degrees north (negative south) from field 6 of the LOCATION line; None without a usable file or number."""
    location_fields = _weather_location_fields(store, name)
    if location_fields is None or len(location_fields) < 7:
        return None
    try:
        latitude = float(location_fields[6])
    except ValueError:
        return None
    return latitude if -90.0 <= latitude <= 90.0 else None


def weather_file_location(store: ProjectStore, name: str) -> SiteLocation | None:
    """The latitude, longitude and time zone of the weather file's LOCATION line (fields 6 to 8, as Ladybug reads them); None without
    a file, or when one of them is not a number in its range (the ranges of the typed settings)."""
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
    """The location typed in the settings: latitude, longitude and time_zone at the top of config.yaml; None when they are not set.

    Also None when one of them is not a number (a config.yaml edited by hand): the project still opens, and the engine's own
    check of the settings reports the value."""
    shared = stored_shared_settings(store.open(name), name)
    if not has_typed_location(shared):
        return None
    try:
        return SiteLocation(float(shared["latitude"]), float(shared["longitude"]), float(shared["time_zone"]))
    except (TypeError, ValueError):
        return None


def site_location(store: ProjectStore, name: str) -> SiteLocation | None:
    """The site's location that sets the sun: the typed one when config.yaml has it, else the weather file's, else None."""
    typed = typed_site_location(store, name)
    return typed if typed is not None else weather_file_location(store, name)


def site_location_fields(store: ProjectStore, name: str, project_json: ProjectJson) -> dict:
    """The site_location, weather_distance_km and weather_time_zone of the input-files and project replies.

    The source is derived, not stored: "typed" when config.yaml holds the three values, else "weather_file" when the project has a
    weather file with a usable LOCATION line. The distance is from the typed location to the file's, so it needs both."""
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
