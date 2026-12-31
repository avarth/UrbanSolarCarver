"""The site's location in the local web service: stored as shared settings in config.yaml, its source derived (typed, or the weather
file's), reported with the weather file's distance, and read by the run, Simulate, the sun tool and the typical building."""
import json

import pytest
import yaml

from _epw import BUNDLED_EPW
from local_web_test_support import box_bytes, build_client, create_project
from urbansolarcarver.settings.load_config import build_config_from_mode_starting_values
from urbansolarcarver.local_web_service import (
    input_file_changes, new_projects, project_config, project_location, simulation, study_changes, surface_sets, typical_building,
)
from urbansolarcarver.local_web_service.api_models import ProjectDetail
from urbansolarcarver.local_web_service.projects import ProjectStore
from urbansolarcarver.local_web_service.run_summary import sun_path_for_config
from urbansolarcarver.local_web_service.stage_records import missing_inputs
from urbansolarcarver.local_web_service.studies import metric_infos
from urbansolarcarver.settings.site_location import SiteLocation

pytestmark = pytest.mark.skipif(not BUNDLED_EPW.is_file(), reason="the bundled weather file is missing")

NAME = "p"
THESSALONIKI = {"latitude": 40.6, "longitude": 22.95, "time_zone": 2.0}
NO_LOCATION = {"latitude": None, "longitude": None, "time_zone": None}
# The Golden file with the LOCATION line of Brisbane, as the weather-notice tests of test_local_web_projects.py make it.
BRISBANE_EPW_BYTES = (b"LOCATION,Brisbane,QLD,AUS,IWEC,945780,-27.38,153.10,10.0,5.0\n"
                      + b"".join(BUNDLED_EPW.read_bytes().splitlines(keepends=True)[1:]))


def project_reply(store: ProjectStore, name: str = NAME) -> ProjectDetail:
    """The project as the app opens it (GET /api/projects/<name>), from a service over the store's folder."""
    client, _worker = build_client(store.projects_folder)
    reply = client.get(f"/api/projects/{name}")
    assert reply.status_code == 200, reply.text
    return ProjectDetail.model_validate(reply.json())


def read_config_yaml(store: ProjectStore, name: str = NAME) -> dict:
    return yaml.safe_load((store.open(name) / "config.yaml").read_text(encoding="utf-8"))


@pytest.fixture
def store_with_golden(tmp_path):
    """A project with the Golden weather file and one Sun hours criterion."""
    store = ProjectStore(tmp_path / "projects")
    new_projects.create_project(store, NAME, "time-based")
    input_file_changes.add_input(store, NAME, "weather", "golden.epw", BUNDLED_EPW.read_bytes())
    return store


@pytest.fixture
def empty_store(tmp_path):
    """A project without a weather file and with one Sun hours criterion."""
    store = ProjectStore(tmp_path / "projects")
    new_projects.create_project(store, NAME, "time-based")
    return store


@pytest.fixture
def empty_store_irradiance(tmp_path):
    """A project without a weather file and with one Solar energy criterion."""
    store = ProjectStore(tmp_path / "projects")
    new_projects.create_project(store, NAME, "irradiance")
    return store


# ---- The source and the reply ----

def test_a_project_with_a_weather_file_and_no_typed_location_takes_the_files(store_with_golden):
    reply = project_reply(store_with_golden)
    assert (reply.site_location.source, reply.site_location.latitude) == ("weather_file", 39.74)
    assert (reply.site_location.longitude, reply.site_location.time_zone) == (-105.18, -7.0)
    assert reply.weather_distance_km is None and reply.weather_time_zone == -7.0
    assert "latitude" not in read_config_yaml(store_with_golden)          # nothing is written for the file's location


def test_a_project_without_a_weather_file_or_a_typed_location_has_no_location(empty_store):
    reply = project_reply(empty_store)
    assert reply.site_location is None and reply.weather_distance_km is None and reply.weather_time_zone is None


def test_a_typed_location_is_stored_and_reported_with_the_distance(store_with_golden):
    project_config.write_shared_settings(store_with_golden, NAME, THESSALONIKI)
    reply = project_reply(store_with_golden)
    assert reply.site_location.source == "typed"
    assert (reply.site_location.latitude, reply.site_location.longitude, reply.site_location.time_zone) == (40.6, 22.95, 2.0)
    assert reply.weather_distance_km == pytest.approx(9_653, rel=0.01)     # Golden to Thessaloniki, by distance_km
    assert reply.weather_time_zone == -7.0
    assert {key: read_config_yaml(store_with_golden)[key] for key in THESSALONIKI} == THESSALONIKI


def test_the_sun_follows_the_typed_location_and_not_the_weather_files(store_with_golden):
    assert project_location.site_location(store_with_golden, NAME).latitude == 39.74
    project_config.write_shared_settings(store_with_golden, NAME, THESSALONIKI)
    assert project_location.site_location(store_with_golden, NAME).latitude == 40.6


def test_a_typed_location_without_a_weather_file_has_no_distance(empty_store):
    project_config.write_shared_settings(empty_store, NAME, THESSALONIKI)
    reply = project_reply(empty_store)
    assert reply.site_location.source == "typed" and reply.weather_distance_km is None and reply.weather_time_zone is None


def test_the_input_files_reply_carries_the_location(empty_store):
    reply = input_file_changes.add_input(empty_store, NAME, "weather", "golden.epw", BUNDLED_EPW.read_bytes())
    assert (reply.site_location.source, reply.site_location.latitude, reply.weather_time_zone) == ("weather_file", 39.74, -7.0)
    assert reply.weather_distance_km is None


def test_saving_none_returns_to_the_weather_files_location(store_with_golden):
    project_config.write_shared_settings(store_with_golden, NAME, THESSALONIKI)
    project_config.write_shared_settings(store_with_golden, NAME, NO_LOCATION)
    assert project_reply(store_with_golden).site_location.source == "weather_file"
    assert "latitude" not in read_config_yaml(store_with_golden)
    assert project_config.read_settings(store_with_golden, NAME).get("latitude") is None


def test_a_partly_typed_location_is_refused(store_with_golden):
    from urbansolarcarver.errors import ConfigError
    with pytest.raises(ConfigError):
        project_config.write_shared_settings(store_with_golden, NAME, {"latitude": 40.6})
    assert "latitude" not in read_config_yaml(store_with_golden)


@pytest.mark.slow
def test_where_the_time_zone_came_from_is_kept_in_project_json_not_in_config_yaml(store_with_golden):
    project_config.write_shared_settings(store_with_golden, NAME, {**THESSALONIKI, "time_zone_origin": "estimated"})
    assert store_with_golden.read_project_json(NAME).time_zone_origin == "estimated"
    assert "time_zone_origin" not in read_config_yaml(store_with_golden)
    assert project_reply(store_with_golden).site_location.time_zone_origin == "estimated"
    project_config.write_shared_settings(store_with_golden, NAME, {"time_zone": 2.0, "time_zone_origin": "typed"})
    assert project_reply(store_with_golden).site_location.time_zone_origin == "typed"
    project_config.write_shared_settings(store_with_golden, NAME, {"time_zone_origin": "weather_file"})
    assert project_reply(store_with_golden).site_location.time_zone_origin == "weather_file"
    project_config.write_shared_settings(store_with_golden, NAME, {"longitude": 30.0, "time_zone_origin": "weather_file_unchecked"})
    assert project_reply(store_with_golden).site_location.time_zone_origin == "weather_file_unchecked"


def test_a_time_zone_origin_that_is_not_one_of_the_four_is_refused(store_with_golden):
    from urbansolarcarver.errors import ConfigError
    with pytest.raises(ConfigError):
        project_config.write_shared_settings(store_with_golden, NAME, {**THESSALONIKI, "time_zone_origin": "guessed"})
    assert "latitude" not in read_config_yaml(store_with_golden)


def test_the_weather_files_location_has_the_files_time_zone(store_with_golden):
    assert project_reply(store_with_golden).site_location.time_zone_origin == "weather_file"


def test_returning_to_the_weather_file_drops_the_estimate_mark(store_with_golden):
    project_config.write_shared_settings(store_with_golden, NAME, {**THESSALONIKI, "time_zone_origin": "estimated"})
    project_config.write_shared_settings(store_with_golden, NAME, NO_LOCATION)
    assert store_with_golden.read_project_json(NAME).time_zone_origin == "typed"


def test_a_project_json_with_the_older_estimate_mark_reads_it_as_the_time_zones_origin(store_with_golden):
    project_config.write_shared_settings(store_with_golden, NAME, THESSALONIKI)
    project_json_path = store_with_golden.open(NAME) / "project.json"
    for older_mark, origin in ((True, "estimated"), (False, "typed")):
        stored = json.loads(project_json_path.read_text(encoding="utf-8"))
        stored.pop("time_zone_origin", None)
        project_json_path.write_text(json.dumps({**stored, "time_zone_estimated": older_mark}), encoding="utf-8")
        assert project_reply(store_with_golden).site_location.time_zone_origin == origin


def test_a_page_opened_before_the_origin_still_saves_with_its_older_estimate_mark(store_with_golden):
    # Such a page sends time_zone_estimated with every shared save until it is reloaded: true is an estimate, false says nothing
    project_config.write_shared_settings(store_with_golden, NAME, {**THESSALONIKI, "time_zone_estimated": True})
    assert "time_zone_estimated" not in read_config_yaml(store_with_golden)
    assert store_with_golden.read_project_json(NAME).time_zone_origin == "estimated"
    project_config.write_shared_settings(store_with_golden, NAME, {"time_zone_origin": "weather_file", "time_zone_estimated": False})
    assert store_with_golden.read_project_json(NAME).time_zone_origin == "weather_file"
    settings = project_config.read_settings(store_with_golden, NAME)
    project_config.write_config_from_values(store_with_golden, NAME, {**settings, "time_zone_estimated": True}, "1")
    assert "time_zone_estimated" not in read_config_yaml(store_with_golden)


def test_a_criterion_save_ignores_the_time_zones_origin(store_with_golden):
    settings = project_config.read_settings(store_with_golden, NAME)
    project_config.write_config_from_values(store_with_golden, NAME, {**settings, "time_zone_origin": "estimated"}, "1")
    assert "time_zone_origin" not in read_config_yaml(store_with_golden)


# ---- The weather file comes and goes ----

def test_removing_the_weather_file_keeps_its_location_as_typed(store_with_golden):
    input_file_changes.remove_input(store_with_golden, NAME, "weather", "weather.epw")
    location = project_reply(store_with_golden).site_location
    assert (location.source, location.latitude, location.longitude, location.time_zone) == ("typed", 39.74, -105.18, -7.0)
    assert location.time_zone_origin == "weather_file"          # copied from the file: it follows a new longitude in Settings
    assert "epw_path" not in read_config_yaml(store_with_golden)          # the Sun hours criterion runs from the typed location


def test_removing_a_weather_file_whose_time_zone_is_not_in_quarter_hours_keeps_it_rounded(empty_store):
    # A LOCATION line with UTC+5.8: the engine takes a typed time zone only in quarter hours, so the kept one is the nearest, 5.75.
    odd_time_zone_epw = (b"LOCATION,Somewhere,,IND,IWEC,000000,28.60,77.20,5.8,216.0\n"
                         + b"".join(BUNDLED_EPW.read_bytes().splitlines(keepends=True)[1:]))
    input_file_changes.add_input(empty_store, NAME, "weather", "odd.epw", odd_time_zone_epw)
    input_file_changes.remove_input(empty_store, NAME, "weather", "weather.epw")
    location = project_reply(empty_store).site_location
    assert (location.source, location.latitude, location.longitude, location.time_zone) == ("typed", 28.6, 77.2, 5.75)
    assert not (empty_store.open(NAME) / "inputs" / "weather.epw").exists()


def test_a_hand_edited_latitude_that_is_not_a_number_does_not_stop_the_project_opening(store_with_golden):
    config_path = store_with_golden.open(NAME) / "config.yaml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    config.update({"latitude": "forty", "longitude": 22.95, "time_zone": 2})
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    assert project_location.typed_site_location(store_with_golden, NAME) is None
    project_reply(store_with_golden)          # 200: the engine's own check reports the value when the settings are checked


def test_removing_the_weather_file_keeps_a_typed_location_as_it_is(store_with_golden):
    project_config.write_shared_settings(store_with_golden, NAME, THESSALONIKI)
    input_file_changes.remove_input(store_with_golden, NAME, "weather", "weather.epw")
    assert project_reply(store_with_golden).site_location.latitude == 40.6


def test_a_new_weather_file_does_not_replace_a_typed_location(store_with_golden):
    project_config.write_shared_settings(store_with_golden, NAME, THESSALONIKI)
    input_file_changes.remove_input(store_with_golden, NAME, "weather", "weather.epw")
    input_file_changes.add_input(store_with_golden, NAME, "weather", "other.epw", BRISBANE_EPW_BYTES)
    reply = project_reply(store_with_golden)
    assert (reply.site_location.source, reply.site_location.latitude) == ("typed", 40.6)
    assert reply.weather_time_zone == 10.0
    assert read_config_yaml(store_with_golden)["epw_path"] == "inputs/weather.epw"      # named again with a file


def test_a_replaced_weather_file_gives_its_own_location(store_with_golden):
    input_file_changes.add_input(store_with_golden, NAME, "weather", "other.epw", BRISBANE_EPW_BYTES)
    location = project_reply(store_with_golden).site_location
    assert (location.source, location.latitude, location.longitude) == ("weather_file", -27.38, 153.10)


# ---- epw_path in config.yaml ----

def test_sun_hours_with_a_typed_location_and_no_weather_file_names_no_epw_path(empty_store):
    assert read_config_yaml(empty_store)["epw_path"] == "inputs/weather.epw"     # as today without a location
    project_config.write_shared_settings(empty_store, NAME, THESSALONIKI)
    assert "epw_path" not in read_config_yaml(empty_store)              # the one criterion is time-based
    assert "epw_path" not in project_config.read_stored_config(empty_store, NAME)
    assert project_config.load_project_config(empty_store, NAME).latitude == 40.6


def test_solar_energy_without_a_weather_file_still_names_epw_path(empty_store_irradiance):
    assert read_config_yaml(empty_store_irradiance)["epw_path"] == "inputs/weather.epw"
    project_config.write_shared_settings(empty_store_irradiance, NAME, THESSALONIKI)
    assert read_config_yaml(empty_store_irradiance)["epw_path"] == "inputs/weather.epw"
    assert project_config.read_stored_config(empty_store_irradiance, NAME)["epw_path"] == "inputs/weather.epw"


def test_sun_hours_with_a_typed_location_and_a_weather_file_names_epw_path(store_with_golden):
    project_config.write_shared_settings(store_with_golden, NAME, THESSALONIKI)
    assert read_config_yaml(store_with_golden)["epw_path"] == "inputs/weather.epw"


# ---- The run, Simulate and the typical building ----

def test_a_sun_hours_run_needs_no_weather_file_with_a_typed_location(empty_store):
    assert "weather" in missing_inputs(empty_store, NAME)
    project_config.write_shared_settings(empty_store, NAME, THESSALONIKI)
    assert "weather" not in missing_inputs(empty_store, NAME)


def test_a_solar_energy_run_still_needs_the_weather_file(empty_store_irradiance):
    project_config.write_shared_settings(empty_store_irradiance, NAME, THESSALONIKI)
    assert "weather" in missing_inputs(empty_store_irradiance, NAME)


def test_sun_hours_study_is_available_from_a_typed_location():
    available = {info.name: info.available for info in metric_infos(has_weather_file=False, has_site_location=True)}
    assert available["sun_hours"] and not available["solar_energy"]
    assert not {info.name: info.available for info in metric_infos(has_weather_file=False, has_site_location=False)}["sun_hours"]
    sun_position_only = {info.name: info.sun_position_only for info in metric_infos(has_weather_file=True, has_site_location=True)}
    assert sun_position_only["sun_hours"] and not sun_position_only["solar_energy"]


def test_a_sun_hours_study_reads_the_typed_location_without_a_weather_file(empty_store):
    project_config.write_shared_settings(empty_store, NAME, THESSALONIKI)
    input_file_changes.add_input(empty_store, NAME, "max_volume", "volume.ply", box_bytes([0, 0, 5]))
    sun_hours = study_changes.add_study(empty_store, NAME, metric="sun_hours")
    solar = study_changes.add_study(empty_store, NAME, metric="solar_energy")
    for study in (sun_hours, solar):
        surface_sets.add_study_test_surface(empty_store, NAME, study.id, "surface.ply", box_bytes([0, 0, 0], extents=(6, 6, 0.1)))
    settings = simulation.study_settings(empty_store, NAME, sun_hours)
    assert (settings.latitude, settings.longitude, settings.time_zone, settings.epw_path) == (40.6, 22.95, 2.0, None)
    assert simulation.refusal_of(empty_store, NAME, study_changes.studies(empty_store, NAME)[0]) is None
    assert simulation.refusal_of(empty_store, NAME, study_changes.studies(empty_store, NAME)[1]) == simulation.ADD_WEATHER_FILE


def test_a_study_reads_no_location_without_a_typed_one(store_with_golden):
    study = study_changes.add_study(store_with_golden, NAME, metric="sun_hours")
    settings = simulation.study_settings(store_with_golden, NAME, study)
    assert settings.latitude is None and settings.epw_path is not None


def test_the_typical_buildings_key_follows_a_typed_location_only(store_with_golden):
    typical_building.save(store_with_golden, NAME, typical_building.EXAMPLES["kenak-apartment-b"].values, "kenak-apartment-b")
    values = typical_building.building_of(store_with_golden.read_project_json(NAME)).values
    weather = store_with_golden.weather_file_path(NAME)
    assert typical_building.current_key(store_with_golden, NAME) == typical_building.weights_key(values, weather)
    project_config.write_shared_settings(store_with_golden, NAME, THESSALONIKI)
    assert typical_building.current_key(store_with_golden, NAME) == typical_building.weights_key(
        values, weather, SiteLocation(40.6, 22.95, 2.0))


def test_the_modes_say_which_one_a_typed_location_serves(client):
    modes = {mode["name"]: mode["sun_position_only"] for mode in client.get("/api/modes").json()}
    assert modes["time-based"] and not modes["irradiance"] and not modes["daylight"]


def test_the_sun_tool_route_works_from_a_typed_location(client):
    create_project(client, NAME, "time-based")
    assert client.get(f"/api/projects/{NAME}/sun-chart").status_code == 404
    assert client.put(f"/api/projects/{NAME}/shared-settings", json={"values": THESSALONIKI}).status_code == 200
    reply = client.get(f"/api/projects/{NAME}/sun-chart", params={"date": "06-21"})
    assert reply.status_code == 200, reply.text
    assert reply.json()["day"]["runs"]


def test_the_criterions_sun_path_is_drawn_from_a_typed_location_without_a_weather_file():
    config = build_config_from_mode_starting_values({"mode": "time-based", "max_volume_path": "v.ply", "test_surface_path": "s.ply",
                                                      "out_dir": "run", **THESSALONIKI})
    path = sun_path_for_config(config)
    assert len(path.days) == 1 and path.days[0].markers and path.days[0].day_path[0][2] == 0.0

