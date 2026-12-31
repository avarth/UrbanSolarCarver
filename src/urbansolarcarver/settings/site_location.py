"""
The site's location: where on Earth the sun is computed.

A ``SiteLocation`` is a latitude, a longitude and a time zone typed in
the settings. When a project has one, every sun and sky computation uses
it in place of the location written in the weather file; the weather
file then gives only the weather. With no site, the location is the
weather file's, as it always was.

This module and the errors it raises use only the standard library, so the service can import it
without torch. Ladybug is imported inside ``ladybug_location``.
"""

import math
import os
from dataclasses import dataclass

from ..errors import SettingsCheckError

EARTH_RADIUS_KM = 6371.0


@dataclass(frozen=True)
class SiteLocation:
    """A typed location: latitude [°, north positive], longitude [°, east positive], time zone [hours from UTC, standard time].

    Frozen, so it is hashable and can be part of a cache key.
    """

    latitude: float
    longitude: float
    time_zone: float


def site_of(settings) -> SiteLocation | None:
    """The site typed in *settings* (any object with ``latitude``, ``longitude`` and ``time_zone``), or None when they are None."""
    if settings.latitude is None or settings.longitude is None or settings.time_zone is None:
        return None
    return SiteLocation(settings.latitude, settings.longitude, settings.time_zone)


def check_location_settings(latitude, longitude, time_zone) -> None:
    """Refuse a partly typed location or a time zone that is not a whole number of quarter hours.

    Raises:
      ValueError: With the message a settings validator shows.
    """
    given = [value is not None for value in (latitude, longitude, time_zone)]
    if any(given) and not all(given):
        raise SettingsCheckError("latitude, longitude and time_zone go together: give all three or none",
                                 ("latitude", "longitude", "time_zone"), "location_partly_given")
    if time_zone is not None and abs(time_zone * 4 - round(time_zone * 4)) > 1e-9:
        raise SettingsCheckError("time_zone must be a whole number of quarter hours (0.25)", ("time_zone",))


def check_sky_matrix_time_zone(time_zone, what: str) -> None:
    """Refuse a time zone above 12 where a sky matrix is built (*what* names the mode or metric).

    Radiance's gendaymtx takes a meridian up to 180 degrees (UTC+12) and
    stops with "Bad time zone" beyond it, after the rays are traced.

    Raises:
      ValueError: With the message a settings validator shows.
    """
    if time_zone is not None and time_zone > 12:
        raise SettingsCheckError(
            f"time_zone {time_zone:g} is above 12: {what} builds its sky with Radiance, which takes time zones "
            f"from -12 to 12. Sun hours takes time zones up to 14.", ("time_zone",))


def ladybug_location(site: SiteLocation | None, epw_path: str | None):
    """The Ladybug Location that every sun and sky computation uses.

    With a *site*: city "Site" and the site's latitude, longitude and time
    zone, at the elevation of the weather file at *epw_path* when that is
    a file, else 0. With no site: the weather file's own location.

    Raises:
      ValueError: If there is no site and no weather file.
    """
    from ladybug.location import Location

    from urbansolarcarver.settings.weather_file import read_weather_file

    if site is None:
        if not epw_path:
            raise ValueError("No location: set latitude, longitude and time_zone, or give a weather file.")
        return read_weather_file(epw_path).location

    has_weather_file = bool(epw_path) and os.path.isfile(epw_path)
    elevation = read_weather_file(epw_path).location.elevation if has_weather_file else 0
    return Location(
        city="Site",
        latitude=site.latitude,
        longitude=site.longitude,
        time_zone=site.time_zone,
        elevation=elevation,
    )


def solar_irradiance_wea_at(epw_path: str, site: SiteLocation | None):
    """The weather file's hourly radiation as a Ladybug Wea, placed at *site* when given, else at the file's own location."""
    from urbansolarcarver.settings.weather_file import read_weather_file

    location = ladybug_location(site, epw_path) if site is not None else None
    return read_weather_file(epw_path).solar_irradiance_wea(location)


def distance_km(latitude_a: float, longitude_a: float, latitude_b: float, longitude_b: float) -> float:
    """The great-circle distance [km] between two points [°], on a sphere of radius 6,371.0 km (haversine)."""
    phi_a = math.radians(latitude_a)
    phi_b = math.radians(latitude_b)
    delta_phi = phi_b - phi_a
    delta_lambda = math.radians(longitude_b - longitude_a)
    half_chord_squared = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi_a) * math.cos(phi_b) * math.sin(delta_lambda / 2) ** 2
    )
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(half_chord_squared))
