"""The typical building of an energy-weighted Solar heating criterion (local_web_service.typical_building): its values, the
library, routes, the generated config.yaml, stage status and the run that calculates its weights first.

The engine is the fake of local_web_test_support.py. The fast tests replace the weights generator (about 7 s on the bundled
weather file) by a fake that writes a valid weights file at once; the tests marked slow run the real one. Every test has a home
folder of its own, so the library's own entries (beside the user preferences file) are never those of the user.
"""
import copy
import json

import numpy as np
import pytest
import yaml

from _epw import BUNDLED_EPW
from local_web_test_support import (
    FakeEngine, box_bytes, create_project, make_worker, run_and_wait, upload, wait_until_finished,
)
from urbansolarcarver.typical_room import room_properties, simulated_weights
from urbansolarcarver.errors import ConfigError
from urbansolarcarver.local_web_service import (
    criterion_changes, input_file_changes, new_projects, project_config, surface_sets, typical_building,
)
from urbansolarcarver.local_web_service.api_models import TypicalBuildingEntry
from urbansolarcarver.local_web_service.projects import ProjectStore
from urbansolarcarver.local_web_service.run_worker import MissingInputs
from urbansolarcarver.local_web_service.stage_records import criterion_status

pytestmark = pytest.mark.skipif(not BUNDLED_EPW.is_file(), reason="the bundled weather file is missing")

DEFAULT = typical_building.EXAMPLES["kenak-apartment-b"].values
OFFICE = typical_building.EXAMPLES["kenak-office-b"].values
# a box room: 8 x 6 x 2.7 m, windows on the south wall only, roof and floor exposed, in use every hour
BOX = typical_building.validate({
    "schedule": "always", "t_set_heating": 20.0, "t_set_cooling": 26.0, "gains_w_m2": 4.0, "fresh_air_m3h_m2": 0.0,
    "heat_recovery": 0.0, "u_wall": 0.5, "u_window": 2.8, "g_value": 0.6, "mass_capacity_kj_m2k": 165.0,
    "shading_factor": None, "shading_start": "06-01", "shading_end": "08-31",
    "room": "box", "height": 2.7, "width": 8.0, "length": 6.0, "orientation": 0.0,
    "wwr": {"north": 0.0, "east": 0.0, "south": 0.5, "west": 0.0},
    "roof_exposed": True, "u_roof": 0.3, "floor_exposed": True, "u_floor": 0.3, "ach_infiltration": 0.5})
EXAMPLE_IDS = ["kenak-apartment-a", "kenak-apartment-b", "kenak-apartment-c", "kenak-apartment-d",
               "kenak-office-a", "kenak-office-b", "kenak-office-c", "kenak-office-d"]


class FakeGenerator:
    """Stands in for simulated_weights.generate_simulated_weights: writes a valid weights file (with the heatmap file beside it) and
    keeps the archetypes it was given. ``error`` makes it raise instead."""

    def __init__(self, error: Exception | None = None):
        self.archetypes = []
        self.sites = []
        self.error = error
        self.during = None      # a function called halfway, after reporting a share of 0.5

    def __call__(self, epw_path, archetype, out_path, internal_gains_w_m2=None, eps=1.0, progress=None, site=None):
        if self.error is not None:
            raise self.error
        self.archetypes.append(archetype)
        self.sites.append(site)
        if progress is not None:
            progress(0.5)
        if self.during is not None:
            self.during()
        hours = np.arange(simulated_weights.HOURS)
        benefit = np.where(hours < 1000, 0.5, 0.0)          # 1,000 hours above 0.01, 500 of them with the sun up
        harm = np.where(hours > 8000, 0.2345, 0.0)
        sun_up = [int(hour >= 500) for hour in hours]
        meta = {"underheating_kh": 12957.1, "overheating_kh": 5110.0, "hours_below": 3201, "hours_above": 2083, "sun_up": sun_up}
        path = simulated_weights.write_simulated_weights(out_path, benefit, harm, meta)
        path.with_suffix(".png").write_bytes(b"png")
        if progress is not None:
            progress(1.0)
        return path


@pytest.fixture
def fake_generator(monkeypatch):
    generator = FakeGenerator()
    monkeypatch.setattr(simulated_weights, "generate_simulated_weights", generator)
    return generator


def benefit_project(tmp_path, criteria=("benefit",)) -> tuple[ProjectStore, str]:
    """A project with a max volume, the bundled weather file and one criterion per mode in *criteria*, each with a test surface."""
    store = ProjectStore(tmp_path / "projects")
    new_projects.create_project(store, "p", criteria[0])
    input_file_changes.add_input(store, "p", "max_volume", "volume.ply", box_bytes([0, 0, 5]))
    input_file_changes.add_input(store, "p", "weather", "golden.epw", BUNDLED_EPW.read_bytes())
    for mode in criteria[1:]:
        criterion_changes.add_criterion(store, "p", mode)
    for criterion in store.criteria("p"):
        surface_sets.add_criterion_test_surface(store, "p", criterion.id, f"surface_{criterion.id}.ply", box_bytes([0, 0, 0], extents=(6, 6, 0.1)))
    return store, "p"


def with_building(store, name, entry_id="kenak-apartment-b") -> tuple[ProjectStore, str]:
    """The project with a copy of the library entry *entry_id* as its typical building."""
    typical_building.save(store, name, typical_building.EXAMPLES[entry_id].values, entry_id)
    return store, name


def choose_building(client, project="p", entry_id="kenak-apartment-b") -> dict:
    """Choose the library entry *entry_id* as the project's building through the route; its reply."""
    reply = client.put(f"/api/projects/{project}/typical-building",
                       json={"values": typical_building.EXAMPLES[entry_id].values, "library_id": entry_id})
    assert reply.status_code == 200, reply.text
    return reply.json()


def config_criteria(store, name) -> list[dict]:
    return yaml.safe_load((store.open(name) / "config.yaml").read_text(encoding="utf-8"))["criteria"]


def changed(values: dict, **changes) -> dict:
    """A copy of *values* with *changes*; a key "wwr_<side>" changes one window share, a value None of "drop_<key>" removes a key."""
    copied = copy.deepcopy(values)
    for key, value in changes.items():
        if key.startswith("wwr_"):
            copied["wwr"][key.removeprefix("wwr_")] = value
        elif key.startswith("drop_"):
            copied.pop(key.removeprefix("drop_"))
        else:
            copied[key] = value
    return copied


# ---- The examples and the archetype ----

def test_the_examples_are_valid_and_stored_as_given():
    entries = typical_building.library()
    assert [entry.id for entry in entries] == EXAMPLE_IDS
    assert [entry.name for entry in entries[:5]] == ["Apartment, zone Α", "Apartment, zone Β", "Apartment, zone Γ", "Apartment, zone Δ",
                                                     "Office, zone Α"]
    assert [entry.group for entry in entries] == ["Greece, KENAK reference building"] * 8
    assert all(entry.read_only and entry.source for entry in entries)
    assert entries[0].source.startswith("ΤΟΤΕΕ 20701-1/2017 (ΦΕΚ Β' 4003/17.11.2017), reference building, zone Α: U values table 3.4α")
    assert "Infiltration 5.5 m³/h per m² of window (§4.4.1), 0.37 air changes per hour in this room." in entries[0].source
    for entry in entries:
        assert typical_building.validate(entry.values) == entry.values


def test_the_kenak_examples_have_the_values_of_the_reference_building():
    by_zone = {zone: typical_building.EXAMPLES[f"kenak-apartment-{zone}"].values for zone in "abcd"}
    assert [(v["u_wall"], v["u_roof"], v["u_floor"], v["u_window"]) for v in by_zone.values()] == [
        (0.60, 0.50, 0.50, 3.20), (0.50, 0.45, 0.45, 3.00), (0.45, 0.40, 0.40, 2.80), (0.40, 0.35, 0.35, 2.60)]
    assert [(v["shading_start"], v["shading_end"]) for v in by_zone.values()] == [("05-15", "09-15")] * 2 + [("06-01", "08-31")] * 2
    keys = ("schedule", "gains_w_m2", "fresh_air_m3h_m2", "heat_recovery", "mass_capacity_kj_m2k")
    assert {key: DEFAULT[key] for key in keys} == {
        "schedule": "residential", "gains_w_m2": 6.0, "fresh_air_m3h_m2": 0.75, "heat_recovery": 0.0, "mass_capacity_kj_m2k": 250.0}
    assert {key: OFFICE[key] for key in keys} == {
        "schedule": "office", "gains_w_m2": 28.5, "fresh_air_m3h_m2": 3.0, "heat_recovery": 0.5, "mass_capacity_kj_m2k": 250.0}
    assert all(entry.values["mass_capacity_kj_m2k"] == 250.0 and entry.values["ach_infiltration"] == 0.37
               for entry in typical_building.library() if entry.id.startswith("kenak-"))
    # 5.5 m³/h per m² of window: 115.2 m² of window in the 24 x 24 x 3 m room of 1,728 m³
    assert DEFAULT["ach_infiltration"] == round(5.5 * 0.4 * 4 * 24 * 3 / (24 * 24 * 3), 2)
    assert (DEFAULT["g_value"], DEFAULT["shading_factor"]) == (0.55, 0.77)
    assert (DEFAULT["room"], DEFAULT["depth"], DEFAULT["height"], DEFAULT["wwr"]) == (
        "average", 6.0, 3.0, {"ne": 0.4, "se": 0.4, "sw": 0.4, "nw": 0.4})
    assert (DEFAULT["roof_exposed"], DEFAULT["floor_exposed"]) == (False, False)


def test_the_average_room_is_a_box_turned_45_degrees():
    archetype = typical_building.archetype_of(DEFAULT, BUNDLED_EPW)
    assert (archetype["width"], archetype["length"], archetype["orientation"]) == (24.0, 24.0, 45.0)
    assert archetype["wwr"] == {"north": 0.4, "east": 0.4, "south": 0.4, "west": 0.4}
    as_box = {key: value for key, value in DEFAULT.items() if key != "depth"} | {
        "room": "box", "width": 24.0, "length": 24.0, "orientation": 45.0, "wwr": {"north": 0.4, "east": 0.4, "south": 0.4, "west": 0.4}}
    assert typical_building.archetype_of(typical_building.validate(as_box), BUNDLED_EPW) == archetype
    expanded = room_properties.expand_shoebox({key: value for key, value in archetype.items()
                                                 if key not in ("internal_gains_w_m2", "shading_hot", "shading_hot_period")})
    assert sorted(azimuth for azimuth, _area, _g in expanded["windows"]) == [45.0, 135.0, 225.0, 315.0]
    assert expanded["area_opaque"] == pytest.approx(4 * 24 * 3 * 0.6)      # the walls only: roof and floor adiabatic
    assert expanded["u_opaque"] == pytest.approx(0.5)


def test_the_air_and_the_gains_follow_the_schedule():
    archetype = typical_building.archetype_of(DEFAULT, BUNDLED_EPW)
    vent, gains = np.asarray(archetype["ach_vent"]), np.asarray(archetype["internal_gains_w_m2"])
    assert vent.shape == gains.shape == (8760,)
    assert list(gains[:24]) == [0.0] * 6 + [6.0] * 18                           # 6:00 to 24:00 every day
    assert vent.max() == pytest.approx(0.75 / 3.0) and (vent > 0).sum() == 365 * 18
    assert archetype["ach_infiltration"] == 0.37
    office = np.asarray(typical_building.archetype_of(OFFICE, BUNDLED_EPW)["internal_gains_w_m2"]).reshape(365, 24)
    # 1 January of the Golden file is a Sunday (DATA PERIODS), so the first working day is the second day of the year
    assert office[0].sum() == 0.0 and list(office[1]) == [0.0] * 8 + [28.5] * 10 + [0.0] * 6
    assert (office.sum(axis=1) > 0).sum() == 52 * 5                             # 365 days from a Sunday to a Sunday: 260 working days
    box = typical_building.archetype_of(BOX, BUNDLED_EPW)                        # every hour: one value each
    assert (box["ach_vent"], box["internal_gains_w_m2"]) == (0.0, BOX["gains_w_m2"])
    assert box["ach_infiltration"] == 0.5


def test_the_mass_and_the_shading_become_engine_keys():
    archetype = typical_building.archetype_of(DEFAULT)
    assert archetype["mass_capacity_kj_m2k"] == 250.0 and "mass_class" not in archetype
    assert typical_building.validate(changed(DEFAULT, mass_capacity_kj_m2k=300))["mass_capacity_kj_m2k"] == 300.0
    assert (archetype["shading_hot"], archetype["shading_hot_period"]) == (0.77, [135, 258])     # 15 May to 15 September
    unshaded = typical_building.archetype_of(changed(DEFAULT, shading_factor=None))
    assert not {"shading_hot", "shading_hot_period"} & set(unshaded)


def test_a_capacity_of_a_class_gives_the_zone_of_that_class():
    """80 and 260 kJ/m²K are the capacities of the ISO 13790 classes very light and heavy, so a box given one has the zone of its
    class."""
    def zone(archetype):
        expanded = room_properties.expand_shoebox({key: value for key, value in archetype.items()
                                                     if key not in ("internal_gains_w_m2", "shading_hot", "shading_hot_period",
                                                                    "operation", "vent_above", "vent_ach")})
        expanded.pop("windows")
        return simulated_weights.ZoneParams.from_archetype(**expanded)

    for capacity, mass_class in ((80.0, "very_light"), (260.0, "heavy")):
        archetype = typical_building.archetype_of(changed(BOX, mass_capacity_kj_m2k=capacity))
        by_class = {key: value for key, value in archetype.items() if key != "mass_capacity_kj_m2k"} | {"mass_class": mass_class}
        assert zone(archetype) == zone(by_class)


def test_the_weekday_of_the_first_day_comes_from_the_weather_file(tmp_path):
    assert typical_building.first_weekday(BUNDLED_EPW) == 6
    no_header = tmp_path / "plain.epw"
    no_header.write_text("LOCATION,x\n1999,1,1,1,0\n", encoding="latin-1")
    assert typical_building.first_weekday(no_header) == 0 and typical_building.first_weekday(None) == 0
    assert typical_building.first_weekday(tmp_path / "missing.epw") == 0


@pytest.mark.parametrize("values, changes, field", [
    (DEFAULT, {"schedule": "night"}, "schedule"),                       # Use
    (DEFAULT, {"t_set_cooling": 19.0}, "t_set_cooling"),
    (DEFAULT, {"gains_w_m2": -1.0}, "gains_w_m2"),
    (DEFAULT, {"fresh_air_m3h_m2": "a lot"}, "fresh_air_m3h_m2"),
    (DEFAULT, {"heat_recovery": 1.5}, "heat_recovery"),
    (DEFAULT, {"u_wall": 0.0}, "u_wall"),                               # Fabric
    (DEFAULT, {"u_window": None}, "u_window"),
    (DEFAULT, {"g_value": 1.2}, "g_value"),
    (DEFAULT, {"mass_capacity_kj_m2k": 0.0}, "mass_capacity_kj_m2k"),
    (DEFAULT, {"mass_capacity_kj_m2k": "heavy"}, "mass_capacity_kj_m2k"),
    (DEFAULT, {"mass_capacity_kj_m2k": True}, "mass_capacity_kj_m2k"),
    (DEFAULT, {"u_wall": 100.0}, "u_wall"),                             # the engine's check: more loss than the mass can take
    (DEFAULT, {"shading_factor": 2.0}, "shading_factor"),               # Summer shading
    (DEFAULT, {"shading_start": "02-29"}, "shading_start"),
    (DEFAULT, {"shading_end": "9-15"}, "shading_end"),
    (DEFAULT, {"room": "castle"}, "room"),                              # Room
    (DEFAULT, {"height": 0}, "height"),
    (DEFAULT, {"depth": -6.0}, "depth"),
    (DEFAULT, {"wwr_ne": 0.95}, "wwr.ne"),
    (DEFAULT, {"wwr": {"north": 0.4}}, "wwr"),                          # a side of the box in the average room
    (DEFAULT, {"wwr": {"ne": 0, "se": 0, "sw": 0, "nw": 0}}, "wwr"),
    (BOX, {"width": 0.0}, "width"),
    (BOX, {"orientation": "south"}, "orientation"),
    (DEFAULT, {"roof_exposed": "yes"}, "roof_exposed"),                 # Roof and floor
    (DEFAULT, {"floor_exposed": 1}, "floor_exposed"),
    (DEFAULT, {"u_roof": 0.0}, "u_roof"),
    (DEFAULT, {"u_floor": "0.4"}, "u_floor"),
    (DEFAULT, {"ach_infiltration": -1.0}, "ach_infiltration"),         # Air
    (DEFAULT, {"ach_infiltration": 0.0}, "ach_infiltration"),          # no air change at night
    (DEFAULT, {"schedule": "always", "heat_recovery": 1.0, "ach_infiltration": 0.0}, "ach_infiltration"),   # no heat leaves with the air
])
def test_a_bad_value_is_refused_at_its_field(values, changes, field):
    with pytest.raises(ConfigError) as refused:
        typical_building.validate(changed(values, **changes))
    assert [error.field for error in refused.value.errors] == [field]


def test_the_messages_name_what_to_give():
    def messages(**changes):
        with pytest.raises(ConfigError) as refused:
            typical_building.validate(changed(DEFAULT, **changes))
        return [error.message for error in refused.value.errors]

    assert messages(schedule="night") == ["Choose one of residential, office, always."]
    assert messages(mass_capacity_kj_m2k=0) == ["Give a number above 0."]
    assert messages(shading_start="02-29") == ["Give a day as MM-DD, for example 05-15 for 15 May (not 02-29)."]
    assert messages(roof_exposed="yes") == ["Give true or false."]
    assert messages(wwr_ne=0.95) == ["Give a number from 0 to 0.9."]
    assert messages(ach_infiltration=0.0) == [
        "In some hours the outdoor air takes no heat out of the room (no air change, or full heat recovery): "
        "give the infiltration a value above 0."]


def test_a_missing_or_unknown_value_is_refused():
    with pytest.raises(ConfigError) as refused:
        typical_building.validate({**changed(DEFAULT, drop_u_wall=None), "colour": "red", "width": 8.0, "mass_class": "heavy"})
    assert {(error.field, error.message) for error in refused.value.errors} == {
        ("u_wall", "This value is missing."), ("colour", "Not a value of the typical building."),
        ("width", "Not a value of the average room."), ("mass_class", "Not a value of the typical building.")}
    with pytest.raises(ConfigError) as refused:
        typical_building.validate(changed(BOX, drop_orientation=None))
    assert [(error.field, error.message) for error in refused.value.errors] == [("orientation", "This value is missing.")]


def test_the_key_follows_the_values_and_the_weather_file(tmp_path):
    other_weather = tmp_path / "other.epw"
    other_weather.write_bytes(BUNDLED_EPW.read_bytes() + b"\n")
    key = typical_building.weights_key(DEFAULT, BUNDLED_EPW)
    assert key == typical_building.weights_key(copy.deepcopy(DEFAULT), BUNDLED_EPW)
    assert len({key, typical_building.weights_key(changed(DEFAULT, depth=5.0), BUNDLED_EPW),
                typical_building.weights_key(DEFAULT, other_weather), typical_building.weights_key(DEFAULT, None)}) == 4


def field_messages(reply) -> list[tuple[str, str]]:
    return [(error["field"], error["message"]) for error in reply.json()["field_errors"]]


# ---- The library ----

def test_the_library_lists_the_examples_then_the_own_entries(client, home_folder):
    listed = client.get("/api/typical-building-library").json()
    assert [entry["id"] for entry in listed] == EXAMPLE_IDS
    assert listed[1] == {"id": "kenak-apartment-b", "name": "Apartment, zone Β", "group": "Greece, KENAK reference building",
                         "read_only": True, "source": typical_building.EXAMPLES["kenak-apartment-b"].source, "values": DEFAULT}
    added = client.post("/api/typical-building-library", json={"name": "  My flat ", "values": changed(DEFAULT, u_wall=0.3)})
    assert added.status_code == 200, added.text
    entry = added.json()
    assert entry["id"].startswith("own-") and (entry["name"], entry["group"], entry["read_only"], entry["source"]) == (
        "My flat", None, False, None)
    client.post("/api/typical-building-library", json={"name": "Another flat", "values": DEFAULT})
    listed = client.get("/api/typical-building-library").json()
    assert [entry["name"] for entry in listed[len(EXAMPLE_IDS):]] == ["Another flat", "My flat"]
    stored = yaml.safe_load((home_folder / ".urbansolarcarver" / "typical_buildings" / f"{entry['id']}.yaml").read_text(encoding="utf-8"))
    assert stored == {"name": "My flat", "values": changed(DEFAULT, u_wall=0.3)}


def test_an_own_entry_is_renamed_changed_and_deleted(client):
    entry_id = client.post("/api/typical-building-library", json={"name": "Mine", "values": DEFAULT}).json()["id"]
    renamed = client.put(f"/api/typical-building-library/{entry_id}", json={"name": "Ours"})
    assert renamed.status_code == 200 and renamed.json()["name"] == "Ours" and renamed.json()["values"] == DEFAULT
    saved = client.put(f"/api/typical-building-library/{entry_id}", json={"values": changed(DEFAULT, depth=5.0)}).json()
    assert saved["name"] == "Ours" and saved["values"]["depth"] == 5.0
    assert client.delete(f"/api/typical-building-library/{entry_id}").status_code == 204
    assert client.delete(f"/api/typical-building-library/{entry_id}").status_code == 404
    assert client.put(f"/api/typical-building-library/{entry_id}", json={"name": "Again"}).status_code == 404
    assert [entry["id"] for entry in client.get("/api/typical-building-library").json()] == EXAMPLE_IDS


def test_the_examples_are_read_only(client):
    refused = client.put("/api/typical-building-library/kenak-office-a", json={"name": "Mine"})
    assert refused.status_code == 409 and "example" in refused.json()["detail"]
    assert client.delete("/api/typical-building-library/kenak-apartment-c").status_code == 409
    assert client.delete("/api/typical-building-library/..%5Cui").status_code == 404
    assert typical_building.EXAMPLES["kenak-office-a"].name == "Office, zone Α"


def test_a_name_in_use_or_a_bad_value_is_refused_and_nothing_is_saved(client, home_folder):
    entry_id = client.post("/api/typical-building-library", json={"name": "Mine", "values": DEFAULT}).json()["id"]
    for name in ("mine", "Apartment, zone Β"):
        refused = client.post("/api/typical-building-library", json={"name": name, "values": DEFAULT})
        assert refused.status_code == 409 and name in refused.json()["detail"]
    assert client.put(f"/api/typical-building-library/{entry_id}", json={"name": "MINE"}).status_code == 200     # its own name
    refused = client.post("/api/typical-building-library", json={"name": " ", "values": DEFAULT})
    assert refused.status_code == 422 and field_messages(refused) == [("name", "Give the building a name.")]
    refused = client.post("/api/typical-building-library", json={"name": "x" * 81, "values": DEFAULT})
    assert refused.json()["field_errors"][0]["field"] == "name"
    refused = client.put(f"/api/typical-building-library/{entry_id}", json={"values": changed(DEFAULT, wwr_se=0.95)})
    assert refused.status_code == 422 and field_messages(refused) == [("wwr.se", "Give a number from 0 to 0.9.")]
    assert len(list((home_folder / ".urbansolarcarver" / "typical_buildings").iterdir())) == 1
    assert typical_building.library_entry(entry_id).values == DEFAULT


def test_a_damaged_own_entry_is_left_out(home_folder):
    entry = typical_building.add_entry("Mine", DEFAULT)
    folder = typical_building.library_folder()
    assert folder == home_folder / ".urbansolarcarver" / "typical_buildings"
    (folder / "own-0123456789ab.yaml").write_text("{not yaml", encoding="utf-8")
    (folder / "own-ba9876543210.yaml").write_text(yaml.safe_dump({"name": "Old", "values": {"width": 5.0}}), encoding="utf-8")
    earlier_form = {key: value for key, value in DEFAULT.items() if key not in ("mass_capacity_kj_m2k", "ach_infiltration")} | {
        "mass_kind": "totee", "totee_category": "reference", "infiltration_m3h_m2_window": 5.5}
    (folder / "own-aaaaaaaaaaaa.yaml").write_text(yaml.safe_dump({"name": "Earlier", "values": earlier_form}), encoding="utf-8")
    assert [own.id for own in typical_building.own_entries()] == [entry.id]
    assert typical_building.library_entry("own-0123456789ab") is None


# ---- The project's building ----

def test_a_new_project_has_no_building_until_one_is_chosen(client):
    create_project(client, "p", "benefit")
    reply = client.get("/api/projects/p/typical-building").json()
    assert reply == {"values": None, "library_id": None, "library_name": None, "changed": False,
                     "state": "not_chosen", "heating_kwh_m2": None, "cooling_kwh_m2": None, "underheating_kh": None,
                     "overheating_kh": None, "hours_below": None, "hours_above": None, "counted_hours": None}
    assert client.get("/api/projects/p/typical-building/weights").status_code == 404
    chosen = choose_building(client)
    assert (chosen["values"], chosen["library_id"], chosen["library_name"], chosen["changed"], chosen["state"]) == (
        DEFAULT, "kenak-apartment-b", "Apartment, zone Β", False, "missing")


def test_values_saved_without_an_entry_make_a_building_from_none(client):
    create_project(client, "p", "benefit")
    reply = client.put("/api/projects/p/typical-building", json={"values": BOX}).json()     # library_id left out
    assert (reply["values"], reply["library_id"], reply["library_name"], reply["state"]) == (BOX, None, None, "missing")


def test_choosing_an_entry_and_editing_the_copy(client):
    create_project(client, "p", "benefit")
    chosen = client.put("/api/projects/p/typical-building", json={"values": OFFICE, "library_id": "kenak-office-b"})
    assert chosen.status_code == 200, chosen.text
    assert (chosen.json()["library_id"], chosen.json()["library_name"], chosen.json()["changed"]) == (
        "kenak-office-b", "Office, zone Β", False)
    edited = client.put("/api/projects/p/typical-building", json={"values": changed(OFFICE, depth=5)}).json()     # library_id left out
    assert (edited["library_id"], edited["changed"], edited["values"]["depth"]) == ("kenak-office-b", True, 5.0)
    assert client.get("/api/projects/p/typical-building").json() == edited
    detached = client.put("/api/projects/p/typical-building", json={"values": OFFICE, "library_id": None}).json()
    assert (detached["library_id"], detached["library_name"], detached["changed"]) == (None, None, False)
    refused = client.put("/api/projects/p/typical-building", json={"values": OFFICE, "library_id": "kenak-office-z"})
    assert refused.status_code == 422 and field_messages(refused) == [("library_id", "Not a building in the library.")]


def test_the_copy_survives_a_change_and_a_deletion_of_its_entry(client):
    create_project(client, "p", "benefit")
    entry_id = client.post("/api/typical-building-library", json={"name": "Mine", "values": BOX}).json()["id"]
    client.put("/api/projects/p/typical-building", json={"values": BOX, "library_id": entry_id})
    client.put(f"/api/typical-building-library/{entry_id}", json={"name": "Ours", "values": changed(BOX, width=10.0)})
    reply = client.get("/api/projects/p/typical-building").json()
    assert (reply["values"], reply["library_name"], reply["changed"]) == (BOX, "Ours", True)
    client.put(f"/api/typical-building-library/{entry_id}", json={"values": BOX})          # Save to library
    assert client.get("/api/projects/p/typical-building").json()["changed"] is False
    client.delete(f"/api/typical-building-library/{entry_id}")
    reply = client.get("/api/projects/p/typical-building").json()
    assert (reply["values"], reply["library_id"], reply["library_name"], reply["changed"]) == (BOX, entry_id, "Mine", False)


@pytest.mark.parametrize("stored_values", [
    {"width": 5.0, "u_opaque": 0.5},                                    # the first build's form
    {key: value for key, value in DEFAULT.items() if key not in ("mass_capacity_kj_m2k", "ach_infiltration", "schedule")} | {
        "schedule": "apartment", "mass_kind": "totee", "mass_class": "heavy", "totee_category": "reference",
        "infiltration_m3h_m2_window": 5.5},                             # the library build's form
])
def test_a_building_of_an_earlier_form_reads_as_none_chosen(tmp_path, stored_values):
    store, name = benefit_project(tmp_path)
    project_json = store.read_project_json(name)
    project_json.typical_building = TypicalBuildingEntry(values=stored_values, library_id="kenak-apartment-b",
                                                         library_name="Apartment, zone Β", calculated_key="old")
    store.write_project_json(name, project_json)
    assert typical_building.building_of(store.read_project_json(name)) is None
    assert typical_building.reply(store, name).state == "not_chosen"
    assert typical_building.current_key(store, name) == typical_building.NO_BUILDING_KEY
    chosen = typical_building.save(store, name, OFFICE, "kenak-office-b")      # choosing one replaces it
    assert (chosen.values, chosen.library_id, chosen.state) == (OFFICE, "kenak-office-b", "missing")
    assert store.read_project_json(name).typical_building.calculated_key is None


def test_a_bad_value_is_refused_by_the_route_and_nothing_changes(client):
    create_project(client, "p", "benefit")
    choose_building(client)
    refused = client.put("/api/projects/p/typical-building", json={"values": changed(DEFAULT, wwr_sw=0.95)})
    assert refused.status_code == 422
    assert field_messages(refused) == [("wwr.sw", "Give a number from 0 to 0.9.")]
    assert client.get("/api/projects/p/typical-building").json()["values"] == DEFAULT


def test_calculate_writes_the_weights_and_answers_the_numbers(client, fake_generator):
    create_project(client, "p", "benefit")
    choose_building(client)
    assert upload(client, "p", "weather", ("golden.epw", BUNDLED_EPW.read_bytes())).status_code == 200
    reply = client.post("/api/projects/p/typical-building/calculate")
    assert reply.status_code == 200, reply.text
    assert reply.json() | {"values": None} == {"values": None, "library_id": "kenak-apartment-b", "library_name": "Apartment, zone Β",
                                               "changed": False, "state": "current", "heating_kwh_m2": None, "cooling_kwh_m2": None,
                                               "underheating_kh": 12957.1, "overheating_kh": 5110.0, "hours_below": 3201,
                                               "hours_above": 2083,
                                               "counted_hours": 500}       # the hours with the sun up only
    assert json.dumps(fake_generator.archetypes) == json.dumps([typical_building.archetype_of(DEFAULT, BUNDLED_EPW)])
    assert fake_generator.sites == [None]       # no site is passed until the service has one (the weather file's own location)
    weights = client.get("/api/projects/p/typical-building/weights").json()
    assert len(weights["benefit"]) == len(weights["harm"]) == len(weights["sun_up"]) == 8760
    assert weights["benefit"][0] == 0.5 and weights["harm"][-1] == 0.234      # 3 decimals
    assert weights["sun_up"][499:501] == [0, 1]
    # a change after the calculation leaves the numbers and dates them
    saved = client.put("/api/projects/p/typical-building", json={"values": changed(DEFAULT, depth=5.0)}).json()
    assert saved["state"] == "out_of_date" and saved["counted_hours"] == 500 and saved["changed"] is True


def test_progress_tells_the_share_done_while_the_weights_are_calculated(client, fake_generator):
    create_project(client, "p", "benefit")
    choose_building(client)
    assert upload(client, "p", "weather", ("golden.epw", BUNDLED_EPW.read_bytes())).status_code == 200
    assert client.get("/api/projects/p/typical-building/progress").json() == {"share_done": None}
    seen = []
    fake_generator.during = lambda: seen.append(client.get("/api/projects/p/typical-building/progress").json())
    assert client.post("/api/projects/p/typical-building/calculate").status_code == 200
    assert seen == [{"share_done": 0.5}]
    assert client.get("/api/projects/p/typical-building/progress").json() == {"share_done": None}
    assert client.get("/api/projects/nobody/typical-building/progress").status_code == 404


def test_a_failed_calculation_leaves_no_progress(tmp_path, monkeypatch):
    monkeypatch.setattr(simulated_weights, "generate_simulated_weights", FakeGenerator(error=ValueError("no")))
    store, name = with_building(*benefit_project(tmp_path))
    with pytest.raises(typical_building.ProjectError):
        typical_building.calculate(store, name)
    assert typical_building.calculation_progress(store, name) is None


def test_calculate_without_a_building_or_a_weather_file_is_refused(client, fake_generator):
    create_project(client, "p", "benefit")
    refused = client.post("/api/projects/p/typical-building/calculate")
    assert refused.status_code == 404 and refused.json()["detail"] == typical_building.NO_BUILDING_MESSAGE
    choose_building(client)
    refused = client.post("/api/projects/p/typical-building/calculate")
    assert refused.status_code == 404 and refused.json()["detail"] == typical_building.NO_WEATHER_FILE_MESSAGE
    assert fake_generator.archetypes == []


def test_calculate_is_refused_while_a_run_of_the_project_is_active(client_with_blocking_run, fake_generator):
    client, _run_id = client_with_blocking_run
    assert client.post("/api/projects/p/typical-building/calculate").status_code == 409
    assert client.put("/api/projects/p/typical-building", json={"values": DEFAULT}).status_code == 409


def test_a_failed_calculation_is_reported_and_keeps_the_earlier_weights(tmp_path, monkeypatch):
    store, name = with_building(*benefit_project(tmp_path))
    monkeypatch.setattr(simulated_weights, "generate_simulated_weights", FakeGenerator())
    first_key = typical_building.calculate(store, name)
    monkeypatch.setattr(simulated_weights, "generate_simulated_weights", FakeGenerator(ValueError("the weather file is broken")))
    with pytest.raises(typical_building.ProjectError, match="the weather file is broken") as refused:
        typical_building.calculate(store, name, changed(DEFAULT, depth=5.0))
    assert refused.value.status_code == 422
    assert store.read_project_json(name).typical_building.calculated_key == first_key
    folder = store.open(name) / "inputs" / "typical_building"
    assert sorted(path.name for path in folder.iterdir()) == ["weights.json", "weights.png"]


# ---- The criterion and config.yaml ----

def test_an_energy_weighted_criterion_names_the_weights_and_keeps_its_balance_temperature(tmp_path):
    store, name = benefit_project(tmp_path)
    criterion_changes.update_criterion(store, name, "1", values={"mode": "benefit", "balance_temperature": 16.0, "balance_offset": 1.0})
    assert config_criteria(store, name)[0]["balance_temperature"] == 16.0
    entry = criterion_changes.update_criterion(store, name, "1", energy_weighted=True)
    assert entry.energy_weighted and entry.settings["balance_temperature"] == 16.0
    criterion = config_criteria(store, name)[0]
    assert criterion["simulated_weights_path"] == typical_building.WEIGHTS_PATH
    assert "balance_temperature" not in criterion and "balance_offset" not in criterion
    flat = project_config.read_stored_config(store, name, "1")
    assert flat["simulated_weights_path"] == typical_building.WEIGHTS_PATH and "balance_temperature" not in flat
    assert project_config.read_settings(store, name, "1")["balance_temperature"] == 16.0          # the browser's settings keep it
    assert "simulated_weights_path" not in project_config.read_settings(store, name, "1")
    criterion_changes.update_criterion(store, name, "1", energy_weighted=False)                        # switching back restores it
    criterion = config_criteria(store, name)[0]
    assert (criterion["balance_temperature"], criterion["balance_offset"]) == (16.0, 1.0) and "simulated_weights_path" not in criterion


def test_the_flag_is_ignored_by_another_mode_and_kept_by_a_copy(tmp_path):
    store, name = benefit_project(tmp_path, ("benefit", "irradiance"))
    criterion_changes.update_criterion(store, name, "2", energy_weighted=True)
    assert "simulated_weights_path" not in config_criteria(store, name)[1]
    criterion_changes.update_criterion(store, name, "1", energy_weighted=True)
    copied = criterion_changes.duplicate_criterion(store, name, "1")
    assert copied.energy_weighted and config_criteria(store, name)[2]["simulated_weights_path"] == typical_building.WEIGHTS_PATH


def test_the_criterion_route_takes_the_flag(client):
    create_project(client, "p", "benefit")
    reply = client.patch("/api/projects/p/criteria/1", json={"energy_weighted": True})
    assert reply.status_code == 200, reply.text
    assert reply.json()["energy_weighted"] is True
    assert client.get("/api/projects/p").json()["criteria"][0]["energy_weighted"] is True


# ---- Stage status and runs ----

def test_a_run_without_a_building_is_refused_as_a_missing_input(tmp_path, fake_generator):
    store, name = benefit_project(tmp_path, ("benefit", "benefit"))
    worker = make_worker(store)
    criterion_changes.update_criterion(store, name, "1", bypassed=True, energy_weighted=True)     # bypassed: it needs nothing
    run_and_wait(worker, name, ["thresholding"])
    criterion_changes.update_criterion(store, name, "1", bypassed=False)
    with pytest.raises(MissingInputs) as refused:
        worker.start(name, ["thresholding"])
    assert refused.value.roles == ["typical_building"]
    assert str(refused.value) == ("Choose a typical building for the energy-weighted criteria: Edit building, in the Settings of the "
                                  "criterion.")
    assert fake_generator.archetypes == []


def test_the_run_route_names_the_missing_building(client):
    create_project(client, "p", "benefit")
    assert upload(client, "p", "weather", ("golden.epw", BUNDLED_EPW.read_bytes())).status_code == 200
    client.patch("/api/projects/p/criteria/1", json={"energy_weighted": True})
    refused = client.post("/api/projects/p/runs", json={"produce": ["thresholding"]})
    assert refused.status_code == 422, refused.text
    assert "typical_building" in refused.json()["missing_inputs"] and "typical building" in refused.json()["detail"]


def test_a_run_with_missing_weights_calculates_them_first(tmp_path, fake_generator):
    store, name = with_building(*benefit_project(tmp_path))
    criterion_changes.update_criterion(store, name, "1", energy_weighted=True)
    worker = make_worker(store)
    reply = worker.start(name, ["thresholding"])
    events = wait_until_finished(worker, reply.run_id)
    assert events[-1]["type"] == "run_finished", events[-1]
    progress = [(event["stage"], event["criterion"], event["done"], event["total"]) for event in events if event["type"] == "stage_progress"]
    assert progress[:3] == [("typical_building", None, 0, 100), ("typical_building", None, 50, 100), ("typical_building", None, 100, 100)]
    assert progress[3][0] == "preprocessing"
    assert len(fake_generator.archetypes) == 1
    key = typical_building.current_key(store, name)
    project_json = store.read_project_json(name)
    assert project_json.typical_building.calculated_key == key
    assert project_json.criterion_records["1"]["preprocessing"].weights_key == key
    assert project_json.criterion_records["1"]["thresholding"].weights_key is None
    assert criterion_status(store, name)["1"] == {"preprocessing": "current", "thresholding": "current"}
    assert typical_building.reply(store, name).state == "current"


def test_a_run_with_current_weights_does_not_calculate_them_again(tmp_path, fake_generator):
    store, name = with_building(*benefit_project(tmp_path))
    criterion_changes.update_criterion(store, name, "1", energy_weighted=True)
    typical_building.calculate(store, name)
    worker = make_worker(store)
    events = wait_until_finished(worker, worker.start(name, ["thresholding"]).run_id)
    assert events[-1]["type"] == "run_finished"
    assert len(fake_generator.archetypes) == 1
    assert not any(event.get("stage") == "typical_building" for event in events)


def test_a_changed_building_dates_only_the_energy_weighted_criteria(tmp_path, fake_generator):
    store, name = with_building(*benefit_project(tmp_path, ("benefit", "benefit")))
    criterion_changes.update_criterion(store, name, "2", energy_weighted=True)
    worker = make_worker(store)
    run_and_wait(worker, name, ["thresholding"])
    assert criterion_status(store, name) == {criterion_id: {"preprocessing": "current", "thresholding": "current"} for criterion_id in "12"}
    typical_building.save(store, name, changed(DEFAULT, mass_capacity_kj_m2k=370.0))
    assert criterion_status(store, name) == {"1": {"preprocessing": "current", "thresholding": "current"},
                                             "2": {"preprocessing": "out_of_date", "thresholding": "out_of_date"}}
    reply = run_and_wait(worker, name, ["thresholding"])
    assert reply.criterion_stages == {"1": [], "2": ["preprocessing", "thresholding"]}
    assert fake_generator.archetypes[-1]["mass_capacity_kj_m2k"] == 370.0 and len(fake_generator.archetypes) == 2
    assert criterion_status(store, name)["2"] == {"preprocessing": "current", "thresholding": "current"}


def test_switching_to_cold_hours_dates_the_criterion_through_its_settings(tmp_path, fake_generator):
    store, name = with_building(*benefit_project(tmp_path))
    criterion_changes.update_criterion(store, name, "1", energy_weighted=True)
    run_and_wait(make_worker(store), name, ["thresholding"])
    criterion_changes.update_criterion(store, name, "1", energy_weighted=False)
    assert criterion_status(store, name)["1"]["preprocessing"] == "out_of_date"


def test_a_failed_calculation_ends_the_run(tmp_path, monkeypatch):
    store, name = with_building(*benefit_project(tmp_path))
    criterion_changes.update_criterion(store, name, "1", energy_weighted=True)
    monkeypatch.setattr(simulated_weights, "generate_simulated_weights", FakeGenerator(ValueError("no sun in this file")))
    engine = FakeEngine()
    worker = make_worker(store, handle_request=engine)
    events = wait_until_finished(worker, worker.start(name, ["thresholding"]).run_id)
    assert events[-1]["type"] == "run_failed" and "no sun in this file" in events[-1]["message"]
    assert engine.requests == []
    assert criterion_status(store, name)["1"]["preprocessing"] == "missing"


# ---- With the real generator ----

@pytest.mark.slow
def test_calculate_with_the_engine_gives_the_numbers_of_its_file(client, projects_folder):
    create_project(client, "p", "benefit")
    choose_building(client)
    assert upload(client, "p", "weather", ("golden.epw", BUNDLED_EPW.read_bytes())).status_code == 200
    reply = client.post("/api/projects/p/typical-building/calculate").json()
    assert reply["state"] == "current"
    assert 0 < reply["underheating_kh"] < 8760 * 30 and 0 < reply["overheating_kh"] < 8760 * 30
    assert 0 < reply["hours_below"] < 8760 and 0 < reply["hours_above"] < 8760
    assert reply["heating_kwh_m2"] is None and reply["cooling_kwh_m2"] is None
    benefit, _harm, meta = simulated_weights.read_simulated_weights(projects_folder / "p" / typical_building.WEIGHTS_PATH)
    assert meta["operation"] == "free_running"
    assert (reply["underheating_kh"], reply["overheating_kh"]) == (meta["underheating_kh"], meta["overheating_kh"])
    assert reply["counted_hours"] == int(((benefit > 0.01) & np.asarray(meta["sun_up"], dtype=bool)).sum())
    weights = client.get("/api/projects/p/typical-building/weights").json()
    january, july = slice(0, 31 * 24), slice(181 * 24, 212 * 24)
    assert np.mean(weights["benefit"][january]) > np.mean(weights["benefit"][july])


@pytest.mark.slow
@pytest.mark.sweep      # a year's simulation of each example; before a commit test_calculate_with_the_engine_gives_the_numbers_of_its_file runs one
@pytest.mark.parametrize("use", ["apartment", "office"])      # two tests of four examples, so two workers share them
def test_every_example_calculates_on_the_bundled_weather_file(tmp_path, use):
    """Each example's weights on the Golden weather file (about 5 s each); the numbers are printed (-s) for the docs."""
    numbers = {}
    entries = [entry for entry in typical_building.library() if entry.id.startswith(f"kenak-{use}-")]
    assert len(entries) == 4
    for entry in entries:
        archetype = typical_building.archetype_of(entry.values, BUNDLED_EPW)
        out = simulated_weights.generate_simulated_weights(str(BUNDLED_EPW), archetype, tmp_path / f"{entry.id}.json")
        benefit, harm, meta = simulated_weights.read_simulated_weights(out)
        sun_up = np.asarray(meta["sun_up"], dtype=bool)
        numbers[entry.id] = (meta["underheating_kh"], meta["overheating_kh"], int(((benefit > 0.01) & sun_up).sum()))
        print(f"{entry.id}: below the band {numbers[entry.id][0]:.0f}, above it {numbers[entry.id][1]:.0f} K·h, "
              f"hours that count {numbers[entry.id][2]}")
        assert numbers[entry.id][0] > 0 and numbers[entry.id][1] > 0 and 0 < numbers[entry.id][2] <= sun_up.sum()
        assert not (benefit[~sun_up] > 0.5).all()           # the mass carries some of the day's sun into the night
    underheating = [numbers[f"kenak-{use}-{zone}"][0] for zone in "abcd"]
    assert underheating == sorted(underheating, reverse=True)     # the colder zones' walls are better insulated


# ---- Values added later ----

def test_a_building_stored_before_the_window_opening_calculates_with_its_defaults(tmp_path, fake_generator):
    """A building stored before vent_above and vent_ach existed takes the engine's window opening (25 °C, 4 per hour); its key
    is that of the same values with them, and both differ from the conditioned weights' key of before."""
    earlier = {key: value for key, value in DEFAULT.items() if key not in ("vent_above", "vent_ach")}
    archetype = typical_building.archetype_of(earlier)
    assert (archetype["operation"], archetype["vent_above"], archetype["vent_ach"]) == ("free_running", 25.0, 4.0)
    assert typical_building.weights_key(earlier, BUNDLED_EPW) == typical_building.weights_key(DEFAULT, BUNDLED_EPW)
    store, name = benefit_project(tmp_path)
    project_json = store.read_project_json(name)
    project_json.typical_building = TypicalBuildingEntry(values=earlier, library_id=None, library_name=None, calculated_key=None)
    store.write_project_json(name, project_json)
    assert (typical_building.reply(store, name).values["vent_above"], typical_building.reply(store, name).values["vent_ach"]) == (25.0, 4.0)
    typical_building.calculate(store, name)
    assert fake_generator.archetypes[-1]["vent_above"] == 25.0
    assert typical_building.reply(store, name).state == "current"


# weights_key(DEFAULT, BUNDLED_EPW) while the calculation stopped on 31 December, without the heat that January gets
KEY_OF_THE_FIRST_REVISION = "4e26011b9ddf9cf0846127ceb894eedbfcc7b7dd34a8735678af31519d69d3cd"
# and while every degree-hour counted with the mean heat loss of the year
KEY_OF_THE_SECOND_REVISION = "74d370282e0991d0f4f72b9516688898cfb96f765a86fc2cda453c66431f9d61"
KEY_NOW = "ac54a4398e4047dc7b0bd3221b464a707dc1837006c6560630f77972932e498f"


def test_weights_of_an_earlier_calculation_are_out_of_date():
    assert typical_building.weights_key(DEFAULT, BUNDLED_EPW) not in (KEY_OF_THE_FIRST_REVISION, KEY_OF_THE_SECOND_REVISION)


def test_the_key_stays_the_same_until_the_calculation_changes():
    """Another key makes every project calculate its weights again. It changes only with WEIGHTS_REVISION."""
    assert typical_building.weights_key(DEFAULT, BUNDLED_EPW) == KEY_NOW


def test_the_key_changes_with_the_site():
    from urbansolarcarver.settings.site_location import SiteLocation
    thessaloniki = SiteLocation(40.6, 22.95, 2.0)
    key = typical_building.weights_key(DEFAULT, BUNDLED_EPW, thessaloniki)
    assert key != typical_building.weights_key(DEFAULT, BUNDLED_EPW)
    assert key == typical_building.weights_key(DEFAULT, BUNDLED_EPW, SiteLocation(40.6, 22.95, 2.0))
    assert key != typical_building.weights_key(DEFAULT, BUNDLED_EPW, SiteLocation(40.6, 22.95, 3.0))



def test_a_typed_location_places_the_sun_of_the_calculation_and_dates_the_weights(tmp_path, fake_generator):
    from urbansolarcarver.settings.site_location import SiteLocation
    store, name = with_building(*benefit_project(tmp_path))
    typical_building.calculate(store, name)
    assert typical_building.reply(store, name).state == "current"
    project_config.write_shared_settings(store, name, {"latitude": 40.6, "longitude": 22.95, "time_zone": 2.0})
    assert typical_building.reply(store, name).state == "out_of_date"
    typical_building.calculate(store, name)
    assert fake_generator.sites == [None, SiteLocation(40.6, 22.95, 2.0)]
    assert typical_building.reply(store, name).state == "current"
