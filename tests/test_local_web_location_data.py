"""The city list and the world outline of the app's Location section (local_web_service/location_data.py): what the two files in
the package hold, the routes that hand them to the app, and the listed city a site is named after."""
import json

import pytest

from local_web_test_support import build_client
from urbansolarcarver.local_web_service import location_data, new_projects, project_config
from urbansolarcarver.local_web_service.api_models import ProjectDetail
from urbansolarcarver.local_web_service.projects import ProjectStore

NAME = "p"
ATHENS = {"latitude": 37.98, "longitude": 23.73, "time_zone": 2.0}
# The middle of the Aegean: no listed city within 25 km.
OPEN_SEA = {"latitude": 38.9, "longitude": 25.1, "time_zone": 2.0}


def city_named(name: str, country: str) -> location_data.City:
    return next(city for city in location_data.cities() if city.name == name and city.country == country)


def test_the_city_list_has_usable_rows():
    rows = json.loads(location_data.CITIES_FILE.read_text(encoding="utf-8"))["cities"]
    assert len(rows) > 6000
    for name, country, latitude, longitude, time_zone, population, other_names in rows:
        assert name and isinstance(country, str)
        assert -90 <= latitude <= 90 and -180 <= longitude <= 180
        # what the engine takes as a typed time zone: quarter hours from -12 to 14
        assert -12 <= time_zone <= 14 and (time_zone * 4) == int(time_zone * 4)
        assert population >= 0 and all(isinstance(other, str) and other for other in other_names)
    populations = [row[5] for row in rows]
    assert populations == sorted(populations, reverse=True)       # the largest first: the order a search lists equal matches in


@pytest.mark.parametrize("name, country, time_zone", [
    ("Athens", "Greece", 2.0), ("Thessaloniki", "Greece", 2.0), ("Madrid", "Spain", 1.0),
    ("Kathmandu", "Nepal", 5.75), ("Mumbai", "India", 5.5),
    ("Sydney", "Australia", 10.0),          # standard time, though January is daylight saving there
    ("Dublin", "Ireland", 0.0),             # the time zone database writes Ireland's winter as a negative daylight saving
    ("New York", "United States of America", -5.0),
])
def test_a_city_has_its_standard_time(name, country, time_zone):
    assert city_named(name, country).time_zone == time_zone


def test_a_city_is_also_found_by_its_other_names():
    rows = json.loads(location_data.CITIES_FILE.read_text(encoding="utf-8"))["cities"]
    serres = next(row for row in rows if row[0] == "Seres" and row[1] == "Greece")     # Natural Earth's spelling
    assert "Serres" in serres[6]


def test_the_world_outline_is_rings_of_longitude_and_latitude():
    rings = json.loads(location_data.WORLD_OUTLINE_FILE.read_text(encoding="utf-8"))["rings"]
    assert len(rings) > 500
    for ring in rings:
        assert len(ring) >= 8 and len(ring) % 2 == 0
        assert all(-180 <= longitude <= 180 for longitude in ring[0::2])
        assert all(-90 <= latitude <= 90 for latitude in ring[1::2])


def test_the_nearest_city_of_a_point():
    city, distance = location_data.nearest_city(**{key: ATHENS[key] for key in ("latitude", "longitude")})
    assert (city.name, city.country) == ("Athens", "Greece") and distance < 2.0
    assert location_data.nearest_city(OPEN_SEA["latitude"], OPEN_SEA["longitude"]) is None
    # a wider search finds a city there
    assert location_data.nearest_city(OPEN_SEA["latitude"], OPEN_SEA["longitude"], within_km=200.0) is not None


def test_the_routes_hand_over_the_two_files(tmp_path):
    client, _worker = build_client(tmp_path / "projects")
    cities = client.get("/api/cities")
    assert cities.status_code == 200 and cities.headers["content-type"].startswith("application/json")
    assert cities.json()["cities"][0][0] == "Tokyo"
    outline = client.get("/api/world-outline")
    assert outline.status_code == 200 and len(outline.json()["rings"]) > 500


def project_reply(store: ProjectStore) -> ProjectDetail:
    client, _worker = build_client(store.projects_folder)
    reply = client.get(f"/api/projects/{NAME}")
    assert reply.status_code == 200, reply.text
    return ProjectDetail.model_validate(reply.json())


def test_a_site_near_a_listed_city_is_named_after_it(tmp_path):
    store = ProjectStore(tmp_path / "projects")
    new_projects.create_project(store, NAME, "time-based")
    project_config.write_shared_settings(store, NAME, ATHENS)
    near = project_reply(store).site_location.nearest_city
    assert (near.name, near.country) == ("Athens", "Greece") and near.distance_km < 2.0

    project_config.write_shared_settings(store, NAME, OPEN_SEA)
    assert project_reply(store).site_location.nearest_city is None


def test_a_time_zone_taken_from_the_nearest_city_is_stored_as_such(tmp_path):
    store = ProjectStore(tmp_path / "projects")
    new_projects.create_project(store, NAME, "time-based")
    project_config.write_shared_settings(store, NAME, {**ATHENS, "time_zone_origin": "nearest_city"})
    assert project_reply(store).site_location.time_zone_origin == "nearest_city"
    # the user's own time zone ends it
    project_config.write_shared_settings(store, NAME, {"time_zone": 2.0, "time_zone_origin": "typed"})
    assert project_reply(store).site_location.time_zone_origin == "typed"
