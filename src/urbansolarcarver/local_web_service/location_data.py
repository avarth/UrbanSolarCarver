"""The city list and the world outline of the app's Location section, read from the package.

The app finds a city by name and shows a world map to point at, with no network and no geocoding: both come from two
files in ``urbansolarcarver/location_data``, written by ``tools/write_location_data.py`` from Natural Earth data
(public domain).

``cities.json``: ``{"source": ..., "columns": [...], "cities": [[name, country, latitude, longitude, time_zone,
population, other_names], ...]}``, the largest city first. Latitude and longitude in degrees (north and east
positive), the time zone in hours from UTC in standard time, ``other_names`` the names the place is also searched by.

``world_outline.json``: ``{"source": ..., "rings": [[longitude, latitude, longitude, latitude, ...], ...]}``, the
closed outlines of the countries.

The service hands both files to the app as they are, and names the listed city nearest to a site (``nearest_city``).
"""
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from urbansolarcarver.settings.site_location import distance_km

DATA_FOLDER = Path(__file__).resolve().parent.parent / "location_data"
CITIES_FILE = DATA_FOLDER / "cities.json"
WORLD_OUTLINE_FILE = DATA_FOLDER / "world_outline.json"

# A site is named after a listed city no farther than this [km]: "Athens, Greece · 37.98° N, 23.73° E".
NAMED_AFTER_CITY_WITHIN_KM = 25.0
# One degree of latitude [km], to leave out cities too far north or south before the distance is computed.
KM_PER_DEGREE_OF_LATITUDE = 111.0


@dataclass(frozen=True)
class City:
    name: str
    country: str
    latitude: float     # degrees, north positive
    longitude: float    # degrees, east positive
    time_zone: float    # hours from UTC, standard time


@lru_cache(maxsize=1)
def cities() -> tuple[City, ...]:
    """The listed cities, the largest first."""
    rows = json.loads(CITIES_FILE.read_text(encoding="utf-8"))["cities"]
    return tuple(City(row[0], row[1], float(row[2]), float(row[3]), float(row[4])) for row in rows)


def nearest_city(latitude: float, longitude: float, within_km: float = NAMED_AFTER_CITY_WITHIN_KM) -> tuple[City, float] | None:
    """The listed city nearest to a point and its distance [km], or None when none is within *within_km*."""
    latitude_margin = within_km / KM_PER_DEGREE_OF_LATITUDE
    nearest = None
    for city in cities():
        if abs(city.latitude - latitude) > latitude_margin:
            continue
        distance = distance_km(latitude, longitude, city.latitude, city.longitude)
        if distance <= within_km and (nearest is None or distance < nearest[1]):
            nearest = (city, distance)
    return nearest
