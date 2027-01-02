"""List of cities and outlines of the countries, for the location of a project.

With them, the app finds a city by its name and shows a map of the world without
the internet. The two files are in the folder location_data of the package.
tools/write_location_data.py makes them from Natural Earth data, which are in
the public domain.

Notes
-----
cities.json has a list `cities`, with the largest city first. Each entry has:

    name, country, latitude, longitude, time zone, population, other names

world_outline.json has a list `rings` of closed lines. Each line is a list of
numbers:

    longitude, latitude, longitude, latitude, ...

Latitudes and longitudes are in degrees, positive to the north and the east. A
time zone is the number of hours that standard time is ahead of UTC.
"""
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from urbansolarcarver.settings.site_location import distance_km

DATA_FOLDER = Path(__file__).resolve().parent.parent / "location_data"
CITIES_FILE = DATA_FOLDER / "cities.json"
WORLD_OUTLINE_FILE = DATA_FOLDER / "world_outline.json"

# Largest distance in kilometres from a site to the city that the app names
# beside its coordinates.
NAMED_AFTER_CITY_WITHIN_KM = 25.0
# Length of one degree of latitude in kilometres, rounded down.
KM_PER_DEGREE_OF_LATITUDE = 111.0


@dataclass(frozen=True)
class City:
    """City of the list in cities.json.

    Attributes
    ----------
    name, country : str
    latitude, longitude : float
        Degrees, positive to the north and the east.
    time_zone : float
        Hours ahead of UTC, in standard time.
    """
    name: str
    country: str
    latitude: float
    longitude: float
    time_zone: float


@lru_cache(maxsize=1)
def cities() -> tuple[City, ...]:
    """Return all cities of the list, with the largest first."""
    rows = json.loads(CITIES_FILE.read_text(encoding="utf-8"))["cities"]
    return tuple(City(row[0], row[1], float(row[2]), float(row[3]), float(row[4])) for row in rows)


def nearest_city(latitude: float, longitude: float, within_km: float = NAMED_AFTER_CITY_WITHIN_KM) -> tuple[City, float] | None:
    """Return the city nearest to a point, and its distance in kilometres.

    None if no city of the list lies within `within_km`.
    """
    latitude_margin = within_km / KM_PER_DEGREE_OF_LATITUDE
    nearest = None
    for city in cities():
        if abs(city.latitude - latitude) > latitude_margin:
            continue
        distance = distance_km(latitude, longitude, city.latitude, city.longitude)
        if distance <= within_km and (nearest is None or distance < nearest[1]):
            nearest = (city, distance)
    return nearest
