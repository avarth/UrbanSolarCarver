"""Location for which the sun and the sky are calculated.

The user can type a latitude, a longitude and a time zone for the site. They
then replace the location in the weather file, which gives only the weather.
Without them, the location is that of the weather file.

The module can be imported without torch and Ladybug, so that the local web
service can use it without them. `ladybug_location` imports Ladybug when it is
called.
"""

import math
import os
from dataclasses import dataclass

from ..errors import SettingsCheckError

EARTH_RADIUS_KM = 6371.0


@dataclass(frozen=True)
class SiteLocation:
    """Location that the user typed for the site.

    The values of an object cannot be changed. Results that are kept in memory
    can therefore be stored under their location and found again.

    Attributes
    ----------
    latitude : float
        Degrees, positive to the north.
    longitude : float
        Degrees, positive to the east.
    time_zone : float
        Hours ahead of UTC, in standard time.
    """

    latitude: float
    longitude: float
    time_zone: float


def site_of(settings) -> SiteLocation | None:
    """Return the location in the settings, or None if it is not complete.

    `settings` is any object with the attributes `latitude`, `longitude` and
    `time_zone`.
    """
    if settings.latitude is None or settings.longitude is None or settings.time_zone is None:
        return None
    return SiteLocation(settings.latitude, settings.longitude, settings.time_zone)


def check_location_settings(latitude, longitude, time_zone) -> None:
    """Check that a typed location is complete and its time zone is possible.

    Raises
    ------
    SettingsCheckError
        If only one or two of the three values are given, or if the time zone is
        not a multiple of 0.25 hours. The ranges are not checked.
    """
    given = [value is not None for value in (latitude, longitude, time_zone)]
    if any(given) and not all(given):
        raise SettingsCheckError("latitude, longitude and time_zone go together: give all three or none",
                                 ("latitude", "longitude", "time_zone"), "location_partly_given")
    if time_zone is not None and abs(time_zone * 4 - round(time_zone * 4)) > 1e-9:
        raise SettingsCheckError("time_zone must be a whole number of quarter hours (0.25)", ("time_zone",))


def check_sky_matrix_time_zone(time_zone, what: str) -> None:
    """Refuse a time zone above 12 for a calculation that uses Radiance.

    `gendaymtx`, the program of Radiance that calculates the sky, accepts
    meridians up to 180 degrees, which is 12 hours. Above that it stops with
    "Bad time zone", but only when the run has already started.

    Parameters
    ----------
    time_zone : float or None
        Hours ahead of UTC.
    what : str
        Name of the mode or metric for the message.

    Raises
    ------
    SettingsCheckError
        If the time zone is above 12. Values below -12 are not checked.
    """
    if time_zone is not None and time_zone > 12:
        raise SettingsCheckError(
            f"time_zone {time_zone:g} is above 12: {what} builds its sky with Radiance, which takes time zones "
            f"from -12 to 12. Sun hours takes time zones up to 14.", ("time_zone",))


def ladybug_location(site: SiteLocation | None, epw_path: str | None):
    """Return the location for the sun and the sky as a Ladybug `Location`.

    Parameters
    ----------
    site : SiteLocation or None
        Typed location. None takes the location of the weather file.
    epw_path : str or None
        Weather file. With a typed location, only its elevation is used. The
        elevation is 0 if there is no such file.

    Raises
    ------
    ValueError
        If there is no typed location and no path of a weather file.
    FileNotFoundError
        If there is no typed location and the weather file does not exist.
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
    """Return the hourly radiation of a weather file as a Ladybug `Wea`.

    Its location is `site`, or that of the file if `site` is None. The radiation
    is that of the file in both cases.
    """
    from urbansolarcarver.settings.weather_file import read_weather_file

    location = ladybug_location(site, epw_path) if site is not None else None
    return read_weather_file(epw_path).solar_irradiance_wea(location)


def distance_km(latitude_a: float, longitude_a: float, latitude_b: float, longitude_b: float) -> float:
    """Return the distance between two points on the Earth in km.

    The coordinates are in degrees.

    Notes
    -----
    The distance is the shortest one along the surface of a sphere with the
    radius R = 6,371 km. With latitudes φ and longitudes λ, the haversine
    formula is:

        h        = sin²((φ_b - φ_a) / 2)
                   + cos φ_a * cos φ_b * sin²((λ_b - λ_a) / 2)
        distance = 2 * R * arcsin(sqrt(h))
    """
    phi_a = math.radians(latitude_a)
    phi_b = math.radians(latitude_b)
    delta_phi = phi_b - phi_a
    delta_lambda = math.radians(longitude_b - longitude_a)
    half_chord_squared = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi_a) * math.cos(phi_b) * math.sin(delta_lambda / 2) ** 2
    )
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(half_chord_squared))
