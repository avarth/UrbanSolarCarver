"""Studies of the Simulate workspace in project.json, apart from the criteria (local web service)."""
import json

import pytest
import send2trash
import trimesh

from _epw import BUNDLED_EPW
from local_web_test_support import FakeRecycleBin, box_bytes
from urbansolarcarver.local_web_service import criterion_changes, input_file_changes, studies, study_changes, surface_sets, test_surfaces
from urbansolarcarver.local_web_service.criteria import CRITERION_COLOURS
from urbansolarcarver.local_web_service.projects import ProjectError
from urbansolarcarver.local_web_service.studies import (
    STUDY_SETTING_KEYS, default_study_name, joined_study_surfaces_path, study_from_criterion,
)

PERIOD_21_DEC = {"start_month": 12, "start_day": 21, "start_hour": 10, "end_month": 12, "end_day": 21, "end_hour": 14}


def _with_weather(project):
    store, name = project
    input_file_changes.add_input(store, name, "weather", "golden.epw", BUNDLED_EPW.read_bytes())
    return store, name


def test_a_project_without_studies_reads_and_lists_none(project_with_inputs):
    store, name = project_with_inputs
    project_json_path = store.open(name) / "project.json"
    stored = json.loads(project_json_path.read_text(encoding="utf-8"))
    stored.pop("studies", None)
    stored.pop("next_study_id", None)
    project_json_path.write_text(json.dumps(stored), encoding="utf-8")      # as an earlier version wrote it
    assert study_changes.studies(store, name) == []
    assert store.read_project_json(name).next_study_id == 1


def test_add_a_study_from_a_metric_takes_its_defaults_and_name(project_with_inputs):
    store, name = _with_weather(project_with_inputs)
    study = study_changes.add_study(store, name, metric="sun_hours")
    assert (study.id, study.name, study.named_by_user, study.colour) == ("1", "Sun hours, 21 Dec", False, CRITERION_COLOURS[0])
    assert study.metric == "sun_hours" and study.test_surface_files == [] and study.target is None
    assert study.settings == {**PERIOD_21_DEC, "time_basis": "standard"}
    assert study_changes.studies(store, name) == [study]
    benefit = study_changes.add_study(store, name, metric="useful_solar_energy")
    assert benefit.id == "2" and benefit.colour == CRITERION_COLOURS[1]
    assert benefit.name == "Useful solar gains, 15 Oct to 15 Apr"
    assert benefit.settings["balance_temperature"] == 15.0 and benefit.settings["include_harm"] is False
    assert benefit.settings["start_month"] == 10 and benefit.settings["end_month"] == 4
    sky = study_changes.add_study(store, name, metric="sky_component")
    assert (sky.name, sky.settings) == ("Overcast sky component", {})
    cooling = study_changes.add_study(store, name, metric="cooling_sky")
    assert cooling.settings == {"dew_point_celsius": 14.0, "bliss_k": 1.8}


def test_the_default_name_is_the_label_and_the_period_the_metric_needs():
    assert default_study_name("sun_hours", PERIOD_21_DEC) == "Sun hours, 21 Dec"
    assert default_study_name("solar_energy", {**PERIOD_21_DEC, "start_month": 9, "start_day": 1, "end_month": 5, "end_day": 31}) == \
        "Solar energy, 1 Sep to 31 May"
    assert default_study_name("sky_view", {}) == "Sky view factor"
    assert default_study_name("sky_view", PERIOD_21_DEC) == "Sky view factor"      # a period the metric does not use is not named
    assert default_study_name("sun_hours", {}) == "Sun hours"       # no period to name


def test_an_unknown_metric_is_refused(project_with_inputs):
    store, name = project_with_inputs
    with pytest.raises(ProjectError) as refused:
        study_changes.add_study(store, name, metric="shininess")
    assert refused.value.status_code == 422 and study_changes.studies(store, name) == []


def test_add_a_study_like_a_criterion_copies_metric_period_settings_and_files(project_with_inputs):
    store, name = _with_weather(project_with_inputs)
    criterion = criterion_changes.add_criterion(store, name, "benefit", "Winter sun on facades")
    surface_sets.use_test_surface(store, name, criterion.id, "surface.ply")
    criterion_changes.update_criterion(store, name, criterion.id, values={"balance_temperature": 17.5, "start_month": 11, "end_month": 3})
    criterion = store.criteria(name)[1]
    study = study_changes.add_study(store, name, from_criterion=criterion.id)
    assert study.metric == "useful_solar_energy" and study.test_surface_files == ["surface.ply"]
    assert study.settings["balance_temperature"] == 17.5 and study.settings["start_month"] == 11 and study.settings["end_month"] == 3
    assert study.settings["start_day"] == criterion.settings["start_day"]
    assert study.name == "Useful solar gains, 15 Nov to 15 Mar" and not study.named_by_user
    assert store.criteria(name)[1] == criterion      # no link is kept, and the criterion is as it was
    study.test_surface_files.append("elsewhere.ply")
    assert store.criteria(name)[1].test_surface_files == ["surface.ply"]
    like_the_first = study_changes.add_study(store, name, from_criterion="1")      # daylight: the sky component, no period
    assert like_the_first.metric == "sky_component" and like_the_first.settings == {} and like_the_first.test_surface_files == ["surface.ply"]
    with pytest.raises(ProjectError) as unknown:
        study_changes.add_study(store, name, from_criterion="9")
    assert unknown.value.status_code == 404


def test_a_study_like_a_criterion_copies_its_time_basis(project_with_inputs):
    store, name = _with_weather(project_with_inputs)
    criterion = criterion_changes.add_criterion(store, name, "time-based", "Sun on the square")
    criterion_changes.update_criterion(store, name, criterion.id, values={**criterion.settings, "time_basis": "daylight_saving"})
    study = study_changes.add_study(store, name, from_criterion=criterion.id)
    assert study.metric == "sun_hours" and study.settings["time_basis"] == "daylight_saving"
    assert study_changes.add_study(store, name, metric="sun_hours").settings["time_basis"] == "standard"


def test_study_from_criterion_takes_only_the_keys_the_metric_reads(project_with_inputs):
    store, name = project_with_inputs
    entry = store.criteria(name)[0]
    entry.settings = {**entry.settings, "mode": "time-based", "start_month": 6, "include_harm": True, "threshold": "performance_kept"}
    metric, settings, files, view_from = study_from_criterion(entry)
    assert metric == "sun_hours" and files == entry.test_surface_files == ["surface.ply"]
    assert settings["start_month"] == 6 and "include_harm" not in settings and "threshold" not in settings
    assert set(settings) <= set(STUDY_SETTING_KEYS)


def test_ids_are_never_reused_after_a_delete(project_with_inputs):
    store, name = project_with_inputs
    first, second = study_changes.add_study(store, name, metric="sky_view"), study_changes.add_study(store, name, metric="sky_view")
    study_changes.delete_study(store, name, second.id)
    third = study_changes.add_study(store, name, metric="sky_view")
    assert [first.id, second.id, third.id] == ["1", "2", "3"]
    assert [study.id for study in study_changes.studies(store, name)] == ["1", "3"]
    assert third.colour == CRITERION_COLOURS[1]        # the colour the deleted study had is free again


def test_changing_metric_or_period_renames_a_study_the_user_did_not_name(project_with_inputs):
    store, name = _with_weather(project_with_inputs)
    study = study_changes.add_study(store, name, metric="sun_hours")
    changed = study_changes.update_study(store, name, study.id, values={"start_month": 9, "start_day": 1, "end_month": 5, "end_day": 31})
    assert changed.name == "Sun hours, 1 Sep to 31 May" and not changed.named_by_user
    changed = study_changes.update_study(store, name, study.id, metric="solar_energy")
    assert changed.name == "Solar energy, 1 Sep to 31 May"      # the period is kept where the keys match
    assert changed.settings["start_month"] == 9 and changed.settings["end_hour"] == 14
    changed = study_changes.update_study(store, name, study.id, metric="cooling_sky")
    assert changed.name == "Cooling sky" and changed.settings == {"dew_point_celsius": 14.0, "bliss_k": 1.8}
    named = study_changes.update_study(store, name, study.id, name="  My facade  ")
    assert (named.name, named.named_by_user) == ("My facade", True)
    kept = study_changes.update_study(store, name, study.id, metric="sun_hours")
    assert kept.name == "My facade" and kept.settings == {**PERIOD_21_DEC, "time_basis": "standard"}    # reset to the new metric's defaults
    assert study_changes.studies(store, name) == [kept]


def test_a_study_named_by_an_earlier_label_takes_the_label_of_now(project_with_inputs):
    store, name = _with_weather(project_with_inputs)
    study = study_changes.add_study(store, name, metric="useful_solar_energy")
    named = study_changes.add_study(store, name, metric="useful_solar_energy")
    study_changes.update_study(store, name, named.id, name="Winter gains")
    with store.project_lock(name):
        project_json = store.read_project_json(name)
        project_json.studies[0].name = "Useful solar energy, 15 Oct to 15 Apr"      # as an earlier version named it
        store.write_project_json(name, project_json)
    assert [entry.name for entry in study_changes.studies(store, name)] == ["Useful solar gains, 15 Oct to 15 Apr", "Winter gains"]
    assert study.id == study_changes.studies(store, name)[0].id


def test_a_study_is_changed_by_its_target_and_its_settings(project_with_inputs):
    store, name = _with_weather(project_with_inputs)
    study = study_changes.add_study(store, name, metric="useful_solar_energy")
    changed = study_changes.update_study(store, name, study.id, target=120.5, values={"balance_temperature": 18})
    assert changed.target == 120.5 and changed.settings["balance_temperature"] == 18.0
    assert study_changes.update_study(store, name, study.id, name="Renamed").target == 120.5       # not sent: stays
    assert study_changes.update_study(store, name, study.id, target=None).target is None           # null: none
    both = study_changes.update_study(store, name, study.id, target=100.0, target_max=900.0)        # the two ends of the colour scale by value
    assert (both.target, both.target_max) == (100.0, 900.0)
    assert study_changes.update_study(store, name, study.id, target=150.0).target_max == 900.0     # not sent: stays
    assert study_changes.update_study(store, name, study.id, target_max=None).target_max is None


def test_new_settings_or_a_new_metric_clear_the_colour_range_so_the_next_run_shows_its_own(project_with_inputs):
    """The ends are in the study's unit: a range set on a year's result would not fit a day's (decided 2026-11-01)."""
    store, name = _with_weather(project_with_inputs)
    study = study_changes.add_study(store, name, metric="solar_energy")
    study_changes.update_study(store, name, study.id, target=100.0, target_max=900.0)
    kept = study_changes.update_study(store, name, study.id, name="Renamed", values=dict(study_changes.studies(store, name)[0].settings))   # same settings
    assert (kept.target, kept.target_max) == (100.0, 900.0)
    cleared = study_changes.update_study(store, name, study.id, values={"end_month": 6, "end_day": 21, "start_month": 6, "start_day": 21})
    assert (cleared.target, cleared.target_max) == (None, None)
    study_changes.update_study(store, name, study.id, target=1.0, target_max=5.0)
    assert (study_changes.update_study(store, name, study.id, metric="sun_hours").target, study_changes.studies(store, name)[0].target_max) == (None, None)
    sent = study_changes.update_study(store, name, study.id, values={"start_month": 1}, target=2.0)        # an end sent with the change stays
    assert (sent.target, sent.target_max) == (2.0, None)


def test_a_study_refuses_bad_settings_names_and_metrics(project_with_inputs):
    store, name = _with_weather(project_with_inputs)
    study = study_changes.add_study(store, name, metric="useful_solar_energy")
    for bad in ({"threshold": 1}, {"dew_point_celsius": 10}, {"start_month": 13}, {"balance_offset": -1}):
        before = study_changes.studies(store, name)
        with pytest.raises(ProjectError) as refused:
            study_changes.update_study(store, name, study.id, values=bad)
        assert refused.value.status_code == 422 and study_changes.studies(store, name) == before
    with pytest.raises(ProjectError) as empty:
        study_changes.update_study(store, name, study.id, name="   ")
    assert empty.value.status_code == 422
    with pytest.raises(ProjectError) as unknown:
        study_changes.update_study(store, name, "9", name="x")
    assert unknown.value.status_code == 404
    with pytest.raises(ProjectError) as metric:
        study_changes.update_study(store, name, study.id, metric="shininess")
    assert metric.value.status_code == 422


def test_a_study_of_any_metric_takes_the_surfaces_it_samples_and_keeps_them_through_a_new_metric(project_with_inputs):
    store, name = _with_weather(project_with_inputs)
    study = study_changes.add_study(store, name, metric="sky_view")
    assert "surfaces_from" not in study.settings          # none until chosen: the study samples its files
    changed = study_changes.update_study(store, name, study.id, values={"surfaces_from": ["ground", "context", "ground"]})
    assert changed.settings == {"surfaces_from": ["context", "ground"]} and changed.name == "Sky view factor"
    kept = study_changes.update_study(store, name, study.id, metric="sun_hours")
    assert kept.settings == {**PERIOD_21_DEC, "time_basis": "standard", "surfaces_from": ["context", "ground"]}
    for bad in ({"surfaces_from": ["roofs"]}, {"surfaces_from": ["terrain"]}, {"surfaces_from": "ground"}):
        with pytest.raises(ProjectError) as refused:
            study_changes.update_study(store, name, study.id, values=bad)
        assert refused.value.status_code == 422 and study_changes.studies(store, name)[0].settings == kept.settings


def test_a_study_takes_its_geometry_its_faces_and_its_spacing_and_keeps_them_through_a_new_metric(project_with_inputs):
    store, name = _with_weather(project_with_inputs)
    study = study_changes.add_study(store, name, metric="sky_view")
    assert not {"geometry", "sample_geometry", "sample_spacing"} & set(study.settings)     # the defaults until chosen
    changed = study_changes.update_study(store, name, study.id, values={"geometry": "massing", "sample_geometry": True, "sample_spacing": 1.5})
    assert changed.settings == {"geometry": "massing", "sample_geometry": True, "sample_spacing": 1.5}
    kept = study_changes.update_study(store, name, study.id, metric="sun_hours")
    assert {key: kept.settings[key] for key in ("geometry", "sample_geometry", "sample_spacing")} == changed.settings
    # A spacing of null follows the carving's again.
    following = study_changes.update_study(store, name, study.id, values={"sample_spacing": None})
    assert "sample_spacing" not in following.settings and following.settings["geometry"] == "massing"
    for bad in ({"geometry": "plates"}, {"sample_spacing": 0}, {"sample_spacing": -1.0}):
        with pytest.raises(ProjectError) as refused:
            study_changes.update_study(store, name, study.id, values=bad)
        assert refused.value.status_code == 422 and study_changes.studies(store, name)[0].settings == following.settings


def test_a_sun_hours_study_takes_quick_and_another_metric_drops_it(project_with_inputs):
    store, name = _with_weather(project_with_inputs)
    study = study_changes.add_study(store, name, metric="sun_hours")
    assert "quick" not in study.settings                   # exact until chosen
    assert study_changes.update_study(store, name, study.id, values={"quick": True}).settings["quick"] is True
    assert "quick" not in study_changes.update_study(store, name, study.id, metric="sky_view").settings
    with pytest.raises(ProjectError) as refused:
        study_changes.update_study(store, name, study.id, values={"quick": True})
    assert refused.value.status_code == 422


def test_duplicating_a_study_copies_its_metric_settings_and_files_under_a_new_number(project_with_inputs):
    store, name = _with_weather(project_with_inputs)
    surface_sets.add_criterion_test_surface(store, name, "1", "facade.ply", box_bytes([0, 20, 5], extents=(10, 0.0, 10)))
    source = study_changes.add_study(store, name, metric="sun_hours")
    surface_sets.use_study_test_surface(store, name, source.id, "facade.ply")
    study_changes.update_study(store, name, source.id, values={"geometry": "envelope", "end_hour": 13})
    copy = study_changes.duplicate_study(store, name, source.id)
    original = study_changes.studies(store, name)[0]
    assert copy.id == "2" and copy.metric == "sun_hours" and copy.settings == original.settings
    assert copy.test_surface_files == ["facade.ply"] and copy.name == f"{original.name} copy" and copy.named_by_user
    assert (store.open(name) / joined_study_surfaces_path(copy.id)).is_file()
    assert [study.id for study in study_changes.studies(store, name)] == ["1", "2"]
    # A copy of the copy, and a second copy of the original, count on from the same name
    assert study_changes.duplicate_study(store, name, copy.id).name == f"{original.name} copy 2"
    assert study_changes.duplicate_study(store, name, source.id).name == f"{original.name} copy 3"


def test_a_new_metric_that_does_not_take_the_time_basis_resets_it_to_standard(project_with_inputs):
    from urbansolarcarver.local_web_service.simulation import refusal_of
    store, name = _with_weather(project_with_inputs)
    study = study_changes.add_study(store, name, metric="sun_hours")
    surface_sets.use_study_test_surface(store, name, study.id, "surface.ply")
    assert study_changes.update_study(store, name, study.id, values={"time_basis": "solar"}).settings["time_basis"] == "solar"
    changed = study_changes.update_study(store, name, study.id, metric="solar_energy")
    assert changed.settings["time_basis"] == "standard" and study_changes.studies(store, name)[0].settings["time_basis"] == "standard"
    assert refusal_of(store, name, study_changes.studies(store, name)[0]) is None      # a study that can run
    study_changes.update_study(store, name, study.id, metric="sun_hours")
    assert study_changes.update_study(store, name, study.id, values={"time_basis": "daylight_saving"}).settings["time_basis"] == "daylight_saving"
    with pytest.raises(ProjectError) as refused:       # asked for together with a metric that refuses it
        study_changes.update_study(store, name, study.id, metric="useful_solar_energy", values={"time_basis": "solar"})
    assert refused.value.status_code == 422 and study_changes.studies(store, name)[0].metric == "sun_hours"


def test_studies_are_reordered_by_their_ids(project_with_inputs):
    store, name = project_with_inputs
    ids = [study_changes.add_study(store, name, metric="sky_view").id for _ in range(3)]
    study_changes.reorder_studies(store, name, ids[::-1])
    assert [study.id for study in study_changes.studies(store, name)] == ["3", "2", "1"]
    for bad in (["1", "2"], ["1", "2", "2"], ["1", "2", "4"]):
        with pytest.raises(ProjectError) as refused:
            study_changes.reorder_studies(store, name, bad)
        assert refused.value.status_code == 422
    assert [study.id for study in study_changes.studies(store, name)] == ["3", "2", "1"]


def test_a_study_change_leaves_inputs_revision_stage_records_and_criteria_alone(project_with_inputs):
    store, name = _with_weather(project_with_inputs)
    criterion_changes.add_criterion(store, name, "time-based")
    config_path = store.open(name) / "config.yaml"

    def untouched():
        project_json = store.read_project_json(name)
        return (project_json.model_dump(include={"criteria", "criterion_records", "stage_records", "inputs_revision", "next_criterion_id",
                                                 "input_files", "carving_chain"}), config_path.read_bytes())

    before = untouched()
    study = study_changes.add_study(store, name, metric="sun_hours")
    assert untouched() == before
    study_changes.add_study(store, name, from_criterion="2")
    assert untouched() == before
    study_changes.update_study(store, name, study.id, metric="solar_energy", name="Mine", target=3, values={"start_month": 2})
    assert untouched() == before
    study_changes.reorder_studies(store, name, ["2", "1"])
    assert untouched() == before
    study_changes.delete_study(store, name, study.id)
    assert untouched() == before


def test_deleting_a_study_moves_its_results_folder_to_the_recycle_bin(project_with_inputs, monkeypatch):
    store, name = project_with_inputs
    study = study_changes.add_study(store, name, metric="sky_view")
    kept = study_changes.add_study(store, name, metric="sky_view")
    for study_id in (study.id, kept.id):
        results = store.open(name) / "simulate" / study_id
        results.mkdir(parents=True)
        (results / "values.bin").write_bytes(b"1")
    bin_stub = FakeRecycleBin()
    monkeypatch.setattr(send2trash, "send2trash", bin_stub)
    study_changes.delete_study(store, name, study.id)
    assert bin_stub.folders == [(store.open(name) / "simulate" / study.id)]
    assert not (store.open(name) / "simulate" / study.id).exists() and (store.open(name) / "simulate" / kept.id / "values.bin").is_file()
    assert [other.id for other in study_changes.studies(store, name)] == [kept.id]
    study_changes.delete_study(store, name, kept.id)
    with pytest.raises(ProjectError) as gone:
        study_changes.delete_study(store, name, kept.id)
    assert gone.value.status_code == 404


def test_a_study_whose_folder_cannot_be_recycled_is_still_removed_from_the_list(project_with_inputs, monkeypatch):
    store, name = project_with_inputs
    study = study_changes.add_study(store, name, metric="sky_view")
    (store.open(name) / "simulate" / study.id).mkdir(parents=True)
    monkeypatch.setattr(send2trash, "send2trash", FakeRecycleBin(error=OSError("no bin")))
    study_changes.delete_study(store, name, study.id)
    assert study_changes.studies(store, name) == []


# ---- Routes ----

def test_study_routes(client_with_inputs):
    client = client_with_inputs
    listed = client.get("/api/projects/p/studies")
    assert listed.status_code == 200 and listed.json()["studies"] == []
    metrics = {metric["name"]: metric for metric in listed.json()["metrics"]}
    assert set(metrics) == {"sun_hours", "solar_energy", "useful_solar_energy", "sky_component", "cooling_sky", "sky_view",
                            "view_band", "view_horizontal", "view_sphere", "sky_exposure", "view_features"}
    assert metrics["sun_hours"]["available"] is False and metrics["sun_hours"]["needs_epw"] is True      # no weather file yet
    assert metrics["sky_component"]["available"] is True
    assert metrics["sun_hours"]["default_settings"] == {**PERIOD_21_DEC, "time_basis": "standard"} and metrics["sky_view"]["default_settings"] == {}
    assert {"label", "unit"} <= set(metrics["sun_hours"])
    upload = client.post("/api/projects/p/inputs/weather", files={"file": ("golden.epw", BUNDLED_EPW.read_bytes(), "application/octet-stream")})
    assert upload.status_code == 200
    assert {m["name"]: m["available"] for m in client.get("/api/projects/p/studies").json()["metrics"]}["sun_hours"] is True

    added = client.post("/api/projects/p/studies", json={"metric": "sun_hours"})
    assert added.status_code == 200 and added.json()["id"] == "1" and added.json()["name"] == "Sun hours, 21 Dec"
    like = client.post("/api/projects/p/studies", json={"from_criterion": "1"})
    assert like.status_code == 200 and like.json()["metric"] == "sky_component" and like.json()["test_surface_files"] == ["surface.ply"]
    assert [study["entry"]["id"] for study in client.get("/api/projects/p/studies").json()["studies"]] == ["1", "2"]

    assert client.post("/api/projects/p/studies", json={}).status_code == 422
    assert client.post("/api/projects/p/studies", json={"metric": "sun_hours", "from_criterion": "1"}).status_code == 422
    assert client.post("/api/projects/p/studies", json={"metric": "shininess"}).status_code == 422
    assert client.post("/api/projects/p/studies", json={"from_criterion": "9"}).status_code == 404

    patched = client.patch("/api/projects/p/studies/1", json={"name": "Dec sun", "target": 2.5, "values": {"end_hour": 15}})
    assert patched.status_code == 200
    assert (patched.json()["name"], patched.json()["target"], patched.json()["settings"]["end_hour"]) == ("Dec sun", 2.5, 15)
    assert client.patch("/api/projects/p/studies/1", json={"target": None}).json()["target"] is None
    assert client.patch("/api/projects/p/studies/1", json={"target_max": 6.5}).json()["target_max"] == 6.5
    assert client.patch("/api/projects/p/studies/1", json={"values": {"start_month": 13}}).status_code == 422
    assert client.patch("/api/projects/p/studies/9", json={"name": "x"}).status_code == 404

    assert client.put("/api/projects/p/studies/order", json={"ids": ["2", "1"]}).status_code == 200
    assert [study["entry"]["id"] for study in client.get("/api/projects/p/studies").json()["studies"]] == ["2", "1"]
    assert client.put("/api/projects/p/studies/order", json={"ids": ["2"]}).status_code == 422

    assert client.delete("/api/projects/p/studies/1").status_code == 204
    assert client.delete("/api/projects/p/studies/1").status_code == 404
    assert [study["entry"]["id"] for study in client.get("/api/projects/p/studies").json()["studies"]] == ["2"]
    assert client.get("/api/projects/nope/studies").status_code == 404


def test_study_changes_are_refused_while_a_run_is_active(client_with_blocking_run):
    client, _run_id = client_with_blocking_run
    assert client.post("/api/projects/p/studies", json={"metric": "sky_view"}).status_code == 409
    assert client.get("/api/projects/p/studies").status_code == 200


# A study's test surfaces: files from the project's shared store.

def _study_joined(store, name, study_id):
    return store.open(name) / joined_study_surfaces_path(study_id)


def _stored_files(store, name):
    return sorted(path.name for path in (store.open(name) / "inputs" / "test_surfaces").iterdir())


def _width(path):
    bounds = trimesh.load(path, force="mesh").bounds
    return bounds[1][0] - bounds[0][0]


def _with_recycle_bin(monkeypatch):
    recycle_bin = FakeRecycleBin()
    monkeypatch.setattr(send2trash, "send2trash", recycle_bin)
    return recycle_bin


def test_users_of_lists_the_criteria_and_the_studies_that_list_a_file(project_with_inputs):
    store, name = project_with_inputs
    criterion_changes.add_criterion(store, name, "daylight")
    study_changes.add_study(store, name, from_criterion="1")
    study_changes.add_study(store, name, metric="sky_view")
    project_json = store.read_project_json(name)
    assert test_surfaces.users_of(project_json, "surface.ply") == ["criterion:1", "study:1"]
    assert test_surfaces.users_of(project_json, "other.ply") == []
    assert joined_study_surfaces_path("3") == "inputs/joined/study_surfaces_3.ply"


def test_a_file_a_study_uses_stays_when_its_criterion_is_deleted(project_with_inputs, monkeypatch):
    store, name = project_with_inputs
    recycle_bin = _with_recycle_bin(monkeypatch)
    criterion_changes.add_criterion(store, name, "daylight")
    study_changes.add_study(store, name, from_criterion="1")
    criterion_changes.delete_criterion(store, name, "1")
    assert recycle_bin.files == [] and _stored_files(store, name) == ["surface.ply"]
    assert [file.name for file in input_file_changes.input_files(store, name, "test_surfaces")] == ["surface.ply"]
    assert study_changes.studies(store, name)[0].test_surface_files == ["surface.ply"]
    assert _study_joined(store, name, "1").is_file()


def test_a_file_a_study_uses_stays_when_it_is_taken_out_of_the_criterion(project_with_inputs, monkeypatch):
    store, name = project_with_inputs
    recycle_bin = _with_recycle_bin(monkeypatch)
    study_changes.add_study(store, name, from_criterion="1")
    surface_sets.remove_criterion_test_surface(store, name, "1", "surface.ply")
    assert recycle_bin.files == [] and _stored_files(store, name) == ["surface.ply"]
    assert [file.name for file in input_file_changes.input_files(store, name, "test_surfaces")] == ["surface.ply"]
    assert store.criteria(name)[0].test_surface_files == [] and not test_surfaces.joined_path(store.open(name), "1").exists()
    assert _study_joined(store, name, "1").is_file()


def test_a_file_a_criterion_uses_stays_when_the_study_is_deleted(project_with_inputs, monkeypatch):
    store, name = project_with_inputs
    recycle_bin = _with_recycle_bin(monkeypatch)
    study_changes.add_study(store, name, from_criterion="1")
    criterion_joined_before = test_surfaces.fingerprint(store.open(name), "1")
    study_changes.delete_study(store, name, "1")
    assert recycle_bin.files == [] and _stored_files(store, name) == ["surface.ply"]
    assert store.criteria(name)[0].test_surface_files == ["surface.ply"]
    assert not _study_joined(store, name, "1").exists()
    assert test_surfaces.fingerprint(store.open(name), "1") == criterion_joined_before


def test_a_file_a_study_takes_out_or_a_deleted_study_listed_stays_in_the_project(project_with_inputs, monkeypatch):
    """A study picks among the project's test surface files with switches (decided 2026-11-07): switching one off, or deleting the
    study, never puts the file in the recycle bin, even when no criterion and no other study lists it."""
    store, name = project_with_inputs
    recycle_bin = _with_recycle_bin(monkeypatch)
    study_changes.add_study(store, name, from_criterion="1")
    study_changes.add_study(store, name, from_criterion="1")
    surface_sets.remove_criterion_test_surface(store, name, "1", "surface.ply")
    surface_sets.remove_study_test_surface(store, name, "1", "surface.ply")
    study_changes.delete_study(store, name, "2")
    assert recycle_bin.files == [] and _stored_files(store, name) == ["surface.ply"]
    assert [file.name for file in input_file_changes.input_files(store, name, "test_surfaces")] == ["surface.ply"]
    assert not _study_joined(store, name, "1").exists() and not _study_joined(store, name, "2").exists()


def test_a_file_no_criterion_and_no_study_lists_stays_as_a_surface_set(project_with_inputs, monkeypatch):
    store, name = project_with_inputs
    recycle_bin = _with_recycle_bin(monkeypatch)
    surface_sets.remove_criterion_test_surface(store, name, "1", "surface.ply")
    assert recycle_bin.files == [] and _stored_files(store, name) == ["surface.ply"]


def test_a_study_joins_its_files_and_has_no_joined_file_without_any(project_with_inputs):
    store, name = project_with_inputs
    surface_sets.add_criterion_test_surface(store, name, "1", "roof.ply", box_bytes([20, 0, 0], extents=(2, 2, 0.1)))
    revision = store.read_project_json(name).inputs_revision
    criterion_fingerprint = test_surfaces.fingerprint(store.open(name), "1")
    empty = study_changes.add_study(store, name, metric="sky_view")
    assert empty.test_surface_files == [] and not _study_joined(store, name, empty.id).exists()
    like = study_changes.add_study(store, name, from_criterion="1")
    assert sorted(like.test_surface_files) == ["roof.ply", "surface.ply"]
    assert _width(_study_joined(store, name, like.id)) == pytest.approx(24)        # surface.ply spans x -3..3, roof.ply 19..21
    assert not any(path.name.endswith(".tmp.ply") for path in (store.open(name) / "inputs" / "joined").iterdir())
    only_roof = surface_sets.use_study_test_surface(store, name, empty.id, "roof.ply")
    assert only_roof.test_surface_files == ["roof.ply"] and _width(_study_joined(store, name, empty.id)) == pytest.approx(2)
    assert surface_sets.use_study_test_surface(store, name, empty.id, "roof.ply").test_surface_files == ["roof.ply"]      # again: no change
    both = surface_sets.use_study_test_surface(store, name, empty.id, "surface.ply")
    assert sorted(both.test_surface_files) == ["roof.ply", "surface.ply"]
    assert _width(_study_joined(store, name, empty.id)) == pytest.approx(24)
    surface_sets.remove_study_test_surface(store, name, empty.id, "surface.ply")
    assert _width(_study_joined(store, name, empty.id)) == pytest.approx(2)
    assert surface_sets.remove_study_test_surface(store, name, empty.id, "roof.ply").test_surface_files == []
    assert not _study_joined(store, name, empty.id).exists()
    assert store.read_project_json(name).inputs_revision == revision
    assert test_surfaces.fingerprint(store.open(name), "1") == criterion_fingerprint


def test_a_study_refuses_a_file_that_is_not_stored_or_not_listed(project_with_inputs):
    store, name = project_with_inputs
    study = study_changes.add_study(store, name, metric="sky_view")
    for call in (lambda: surface_sets.use_study_test_surface(store, name, study.id, "missing.ply"),
                 lambda: surface_sets.use_study_test_surface(store, name, "9", "surface.ply"),
                 lambda: surface_sets.remove_study_test_surface(store, name, study.id, "surface.ply"),
                 lambda: surface_sets.remove_study_test_surface(store, name, "9", "surface.ply")):
        with pytest.raises(ProjectError) as refused:
            call()
        assert refused.value.status_code == 404
    assert study_changes.studies(store, name)[0].test_surface_files == [] and not _study_joined(store, name, study.id).exists()


def test_replacing_a_stored_file_rebuilds_the_joined_file_of_a_study_that_uses_it(project_with_inputs):
    store, name = project_with_inputs
    study_changes.add_study(store, name, from_criterion="1")
    study_changes.add_study(store, name, metric="sky_view")        # lists nothing: no joined file
    study_before = test_surfaces.content_digest(_study_joined(store, name, "1"))
    assert _width(_study_joined(store, name, "1")) == pytest.approx(6)
    surface_sets.add_criterion_test_surface(store, name, "1", "surface.ply", box_bytes([0, 0, 0], extents=(9, 6, 0.1)))
    assert test_surfaces.content_digest(_study_joined(store, name, "1")) != study_before
    assert _width(_study_joined(store, name, "1")) == pytest.approx(9)
    assert _width(test_surfaces.joined_path(store.open(name), "1")) == pytest.approx(9)
    assert not _study_joined(store, name, "2").exists()


def test_replacing_a_stored_file_only_a_study_lists_rebuilds_the_study(project_with_inputs):
    store, name = project_with_inputs
    criterion_changes.add_criterion(store, name, "daylight")
    study_changes.add_study(store, name, from_criterion="1")
    surface_sets.remove_criterion_test_surface(store, name, "1", "surface.ply")
    surface_sets.add_criterion_test_surface(store, name, "2", "surface.ply", box_bytes([0, 0, 0], extents=(9, 6, 0.1)))
    assert _width(_study_joined(store, name, "1")) == pytest.approx(9)


def test_study_test_surface_routes(client_with_inputs):
    client = client_with_inputs
    study = client.post("/api/projects/p/studies", json={"from_criterion": "1"}).json()
    empty = client.post("/api/projects/p/studies", json={"metric": "sky_view"}).json()
    assert study["test_surface_files"] and empty["test_surface_files"] == []
    file_name = study["test_surface_files"][0]
    used = client.put(f"/api/projects/p/studies/{empty['id']}/test-surfaces/{file_name}")
    assert used.status_code == 200 and used.json()["test_surface_files"] == [file_name]
    assert client.put(f"/api/projects/p/studies/{empty['id']}/test-surfaces/missing.ply").status_code == 404
    assert client.put(f"/api/projects/p/studies/9/test-surfaces/{file_name}").status_code == 404
    removed = client.delete(f"/api/projects/p/studies/{empty['id']}/test-surfaces/{file_name}")
    assert removed.status_code == 200 and removed.json()["test_surface_files"] == []
    assert client.delete(f"/api/projects/p/studies/{empty['id']}/test-surfaces/{file_name}").status_code == 404


def test_a_study_takes_a_new_file_that_no_criterion_uses(project_with_inputs):
    store, name = project_with_inputs
    study = study_changes.add_study(store, name, from_criterion="1")
    criterion_joined = test_surfaces.content_digest(test_surfaces.joined_path(store.open(name), "1"))
    revision = store.read_project_json(name).inputs_revision
    roof = box_bytes([20, 0, 0], extents=(2, 2, 0.1))
    taken = surface_sets.add_study_test_surface(store, name, study.id, "roof.ply", roof)
    assert sorted(taken.test_surface_files) == ["roof.ply", "surface.ply"]
    assert _stored_files(store, name) == ["roof.ply", "surface.ply"]
    assert test_surfaces.users_of(store.read_project_json(name), "roof.ply") == [f"study:{study.id}"]
    assert _width(_study_joined(store, name, study.id)) == pytest.approx(24)
    assert test_surfaces.content_digest(test_surfaces.joined_path(store.open(name), "1")) == criterion_joined    # the criterion is left alone
    assert store.read_project_json(name).criteria[0].test_surface_files == ["surface.ply"]
    assert store.read_project_json(name).inputs_revision == revision
    assert not any(path.name.endswith(".tmp.ply") for path in (store.open(name) / "inputs" / "joined").iterdir())
    again = surface_sets.add_study_test_surface(store, name, study.id, "ROOF.ply", roof)       # the same name in other letters, the same content
    assert sorted(again.test_surface_files) == ["roof.ply", "surface.ply"] and _stored_files(store, name) == ["roof.ply", "surface.ply"]
    same_content = surface_sets.add_study_test_surface(store, name, study.id, "copy.ply", roof)    # another name, the same content
    assert sorted(same_content.test_surface_files) == ["roof.ply", "surface.ply"] and _stored_files(store, name) == ["roof.ply", "surface.ply"]
    with pytest.raises(ProjectError) as refused:
        surface_sets.add_study_test_surface(store, name, "9", "other.ply", box_bytes([0, 0, 0]))
    assert refused.value.status_code == 404
    with pytest.raises(ProjectError) as refused:
        surface_sets.add_study_test_surface(store, name, study.id, "notes.txt", b"not a mesh")
    assert refused.value.status_code == 422
    assert _stored_files(store, name) == ["roof.ply", "surface.ply"]


def test_a_new_file_with_a_stored_name_and_new_content_makes_criteria_and_studies_that_use_it_out_of_date(project_with_inputs):
    store, name = project_with_inputs
    study_changes.add_study(store, name, from_criterion="1")
    on_its_own = study_changes.add_study(store, name, metric="sky_view")
    surface_sets.add_study_test_surface(store, name, on_its_own.id, "roof.ply", box_bytes([20, 0, 0], extents=(2, 2, 0.1)))
    criterion_before = test_surfaces.fingerprint(store.open(name), "1")
    study_before = test_surfaces.content_digest(_study_joined(store, name, "1"))
    roof_before = test_surfaces.content_digest(_study_joined(store, name, on_its_own.id))
    surface_sets.add_study_test_surface(store, name, on_its_own.id, "surface.ply", box_bytes([0, 0, 0], extents=(9, 6, 0.1)))     # a stored name, other content
    assert test_surfaces.fingerprint(store.open(name), "1") != criterion_before
    assert _width(test_surfaces.joined_path(store.open(name), "1")) == pytest.approx(9)
    assert test_surfaces.content_digest(_study_joined(store, name, "1")) != study_before
    assert _width(_study_joined(store, name, "1")) == pytest.approx(9)
    assert test_surfaces.content_digest(_study_joined(store, name, on_its_own.id)) != roof_before
    assert sorted(study_changes.studies(store, name)[1].test_surface_files) == ["roof.ply", "surface.ply"]
    assert _stored_files(store, name) == ["roof.ply", "surface.ply"]


def test_study_test_surface_upload_route(client_with_inputs):
    client = client_with_inputs
    study = client.post("/api/projects/p/studies", json={"metric": "sky_view"}).json()
    url = f"/api/projects/p/studies/{study['id']}/test-surfaces"
    added = client.post(url, files={"file": ("roof.ply", box_bytes([20, 0, 0], extents=(2, 2, 0.1)), "application/octet-stream")})
    assert added.status_code == 200 and added.json()["test_surface_files"] == ["roof.ply"]
    assert client.get("/api/projects/p/studies").json()["studies"][0]["entry"]["test_surface_files"] == ["roof.ply"]
    missing = client.post("/api/projects/p/studies/9/test-surfaces", files={"file": ("a.ply", box_bytes([0, 0, 0]), "application/octet-stream")})
    assert missing.status_code == 404
    assert client.post(url, files={"file": ("notes.txt", b"x", "text/plain")}).status_code == 422


def test_a_metric_names_the_envelope_criterion_it_measures_when_the_names_differ():
    """Simulate's metric and Envelope's criterion name the same quantity differently in three cases; the metric says which criterion."""
    labels = {info.name: info.criterion_label for info in studies.metric_infos(True, True)}
    assert labels == {"sun_hours": None, "solar_energy": None, "useful_solar_energy": "Solar heating", "sky_component": "Daylight",
                      "cooling_sky": "Night cooling", "sky_view": None, "view_band": None, "view_horizontal": None, "view_sphere": None,
                      "sky_exposure": None, "view_features": None}


# --- view studies ---------------------------------------------------------------------------------------------------

def _paint(store, name, *features):
    """Store the project's distant features, each (id, name, squares)."""
    from urbansolarcarver.local_web_service.api_models import ViewFeatureJson, ViewFeaturesBody
    from urbansolarcarver.local_web_service.view_feature_changes import save_view_features
    save_view_features(store, name, ViewFeaturesBody(features=[
        ViewFeatureJson(id=number, name=title, colour="#3366aa", squares=squares) for number, title, squares in features]))


SEA, HILL, EMPTY = (1, "Sea", [(44, 15)]), (2, "Hill", [(100, 16)]), (3, "Not painted yet", [])


def test_add_a_view_study_of_each_kind_with_its_defaults_and_name(project_with_inputs):
    store, name = project_with_inputs
    surfaces = study_changes.add_study(store, name, view_from="surfaces")
    assert (surfaces.metric, surfaces.view_from, surfaces.settings, surfaces.test_surface_files) == ("view_band", "surfaces", {}, [])
    assert surfaces.name == "Open view, 30° band, from test surfaces"
    building = study_changes.add_study(store, name, view_from="building")
    assert (building.metric, building.view_from) == ("view_band", "building")
    assert building.settings == {"sample_geometry": True, "geometry": "max_volume"}
    assert building.name == "Open view, 30° band, from the maximum volume"
    assert study_changes.add_study(store, name, metric="sky_view").view_from is None
    with pytest.raises(ProjectError):
        study_changes.add_study(store, name, view_from="surfaces", metric="sky_view")


def test_a_view_study_is_named_by_its_metric_and_the_geometry_it_is_seen_from(project_with_inputs):
    store, name = project_with_inputs
    building = study_changes.add_study(store, name, view_from="building").id
    assert study_changes.update_study(store, name, building, metric="view_sphere").name == "Open view, all directions, from the maximum volume"
    assert study_changes.update_study(store, name, building, values={"geometry": "massing"}).name == "Open view, all directions, from the massing"
    assert [study.name for study in study_changes.studies(store, name)] == ["Open view, all directions, from the massing"]


def test_a_study_changes_only_between_the_metrics_of_its_own_group(project_with_inputs):
    store, name = project_with_inputs
    view, solar = study_changes.add_study(store, name, view_from="surfaces"), study_changes.add_study(store, name, metric="sky_view")
    for study, metric in ((view, "sky_view"), (solar, "view_band")):
        with pytest.raises(ProjectError) as refused:
            study_changes.update_study(store, name, study.id, metric=metric)
        assert refused.value.status_code == 422
    assert study_changes.studies(store, name) == [view, solar]


def test_each_kind_of_view_study_refuses_the_surfaces_of_the_other(project_with_inputs):
    store, name = project_with_inputs
    surfaces, building = study_changes.add_study(store, name, view_from="surfaces"), study_changes.add_study(store, name, view_from="building")
    for study, values in ((surfaces, {"sample_geometry": True}), (building, {"surfaces_from": ["context"]}), (building, {"geometry": "none"}),
                          (building, {"sample_geometry": False})):
        with pytest.raises(ProjectError) as refused:
            study_changes.update_study(store, name, study.id, values=values)
        assert refused.value.status_code == 422
    for refuse in (lambda: surface_sets.use_study_test_surface(store, name, building.id, "surface.ply"),
                   lambda: surface_sets.add_study_test_surface(store, name, building.id, "new.ply", box_bytes([0, 0, 0]))):
        with pytest.raises(ProjectError) as refused:
            refuse()
        assert refused.value.status_code == 422
    assert study_changes.studies(store, name) == [surfaces, building]
    assert surface_sets.use_study_test_surface(store, name, surfaces.id, "surface.ply").test_surface_files == ["surface.ply"]


def test_a_study_that_turns_to_distant_features_starts_with_every_painted_one(project_with_inputs):
    store, name = project_with_inputs
    _paint(store, name, SEA, HILL, EMPTY)
    study = study_changes.add_study(store, name, view_from="surfaces")
    changed = study_changes.update_study(store, name, study.id, metric="view_features")
    assert changed.settings == {"view_feature_ids": [1, 2]} and changed.name == "View of Sea and Hill, from test surfaces"
    assert study_changes.update_study(store, name, study.id, values={"view_feature_ids": [2]}).settings == {"view_feature_ids": [2]}
    assert study_changes.update_study(store, name, study.id, metric="view_band").settings == {}
    with pytest.raises(ProjectError):
        study_changes.update_study(store, name, study.id, values={"view_feature_ids": [2]})        # not a setting of an open view
    for wrong in ("2", [2, 2], ["sea"], None):
        with pytest.raises(ProjectError):
            study_changes.update_study(store, name, study.id, metric="view_features", values={"view_feature_ids": wrong})


def _views_criterion(store, name):
    from urbansolarcarver.local_web_service.view_feature_changes import pick_view_features
    criterion = criterion_changes.add_criterion(store, name, "view")
    surface_sets.use_test_surface(store, name, criterion.id, "surface.ply")
    pick_view_features(store, name, criterion.id, [2])
    return criterion.id


def test_like_a_views_criterion_of_features_makes_a_view_study_with_its_picks_and_files(project_with_inputs):
    store, name = project_with_inputs
    _paint(store, name, SEA, HILL)
    study = study_changes.add_study(store, name, from_criterion=_views_criterion(store, name))
    assert (study.metric, study.view_from, study.settings) == ("view_features", "surfaces", {"viewpoint": "surface", "view_feature_ids": [2]})
    assert study.test_surface_files == ["surface.ply"]


def test_like_a_views_criterion_of_a_standing_person_takes_its_viewpoint(project_with_inputs):
    store, name = project_with_inputs
    _paint(store, name, SEA, HILL)
    criterion = _views_criterion(store, name)
    criterion_changes.update_criterion(store, name, criterion, values={"viewpoint": "standing"})
    study = study_changes.add_study(store, name, from_criterion=criterion)
    assert study.settings["viewpoint"] == "standing"
    with pytest.raises(ProjectError, match="person_height_m"):          # the project's, not a study's
        study_changes.update_study(store, name, study.id, values={"person_height_m": 1.7})


def test_like_a_views_criterion_of_targets_still_makes_a_sky_view_factor_study(project_with_inputs):
    store, name = project_with_inputs
    _paint(store, name, SEA, HILL)
    project_json = store.read_project_json(name)
    criterion = _views_criterion(store, name)
    project_json = store.read_project_json(name)
    next(entry for entry in project_json.criteria if entry.id == criterion).view_look_at = "targets"
    store.write_project_json(name, project_json)
    study = study_changes.add_study(store, name, from_criterion=criterion)
    assert (study.metric, study.view_from, study.settings) == ("sky_view", None, {})


def test_duplicating_a_view_study_keeps_its_kind_and_picks(project_with_inputs):
    store, name = project_with_inputs
    _paint(store, name, SEA, HILL)
    study = study_changes.add_study(store, name, view_from="building")
    study_changes.update_study(store, name, study.id, metric="view_features", values={"view_feature_ids": [2]})
    copied = study_changes.duplicate_study(store, name, study.id)
    assert (copied.view_from, copied.metric, copied.settings["view_feature_ids"]) == ("building", "view_features", [2])


def test_the_metric_list_tells_the_groups_ladybugs_names_and_whether_a_feature_is_painted():
    def infos(painted):
        return {info.name: info for info in studies.metric_infos(True, True, painted)}
    assert infos(False)["sky_view"].group == "sky" and infos(False)["sky_view"].ladybug_name is None
    assert infos(False)["view_band"].group == "view" and infos(False)["view_band"].ladybug_name == "Horizontal 30-Degree Offset"
    assert infos(False)["view_features"].available is False and infos(True)["view_features"].available is True
    assert infos(False)["view_band"].available is True


def test_view_study_routes(client_with_inputs):
    client = client_with_inputs
    added = client.post("/api/projects/p/studies", json={"view_from": "building"})
    assert added.status_code == 200 and added.json()["view_from"] == "building"
    assert client.post("/api/projects/p/studies", json={"view_from": "roof"}).status_code == 422
    assert client.post("/api/projects/p/studies", json={"view_from": "building", "metric": "sky_view"}).status_code == 422
    assert client.post("/api/projects/p/studies", json={"metric": "view_band"}).status_code == 422
    listed = client.get("/api/projects/p/studies").json()
    assert [study["entry"]["id"] for study in listed["studies"]] == [added.json()["id"]]
    assert {metric["name"]: metric["available"] for metric in listed["metrics"]}["view_features"] is False


def test_a_study_of_distant_features_is_named_after_them():
    names = {1: "Sea", 2: "Hill", 3: "Tower"}
    assert default_study_name("view_features", {"view_feature_ids": [1]}, "surfaces", names) == "View of Sea, from test surfaces"
    assert default_study_name("view_features", {"view_feature_ids": [1, 2], "geometry": "envelope"}, "building", names) == "View of Sea and Hill, from the envelope"
    # More than two names do not fit a row of the list, and none is no name
    assert default_study_name("view_features", {"view_feature_ids": [1, 2, 3]}, "surfaces", names) == "Distant features in view, from test surfaces"
    assert default_study_name("view_features", {"view_feature_ids": []}, "surfaces", names) == "Distant features in view, from test surfaces"
