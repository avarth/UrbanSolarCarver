"""Criteria in project.json and the chain-form config.yaml generated from them (local web service)."""
import json
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from local_web_test_support import box_bytes
from urbansolarcarver.settings.chain_config import CRITERION_KEYS, is_chain_file, load_chain
from urbansolarcarver.errors import ConfigError
from urbansolarcarver.local_web_service import criterion_changes, input_file_changes, new_projects, project_config, surface_sets
from urbansolarcarver.local_web_service.api_models import CriterionEntry
from urbansolarcarver.local_web_service.criteria import CRITERION_COLOURS, MODE_LABELS, chain_config_document, default_criterion_name, split_settings
from urbansolarcarver.local_web_service.example_catalog import EXAMPLE_PROJECTS_FOLDER, EXAMPLE_WEATHER_FILE_NAME
from urbansolarcarver.local_web_service.project_config import CriterionConfigError
from urbansolarcarver.local_web_service.projects import ProjectError, ProjectStore
from urbansolarcarver.settings.mode_registry import MODES

COMMENT_LINE = "# Written by the UrbanSolarCarver app from project.json; change settings in the app."
# The names of the modes as the app shows them (step_summaries.ts reads them for the Mode step and the step summaries).
APP_MODE_TILES_PATH = Path(__file__).resolve().parent.parent / "app" / "src" / "mode_tiles.json"


def _config_path(store, name):
    return store.open(name) / "config.yaml"


def _stored(store, name):
    return yaml.safe_load(_config_path(store, name).read_text(encoding="utf-8"))


def _ids_in_config(store, name):
    return [criterion["id"] for criterion in _stored(store, name)["criteria"]]


def test_a_view_criterion_is_added_without_regions_and_the_rest_of_the_chain_is_still_checked(tmp_path, monkeypatch):
    """A new Views criterion picks no feature: it stores no view_regions and config.yaml gives it none (a run refuses it). The
    chain check leaves it out and still checks the other criteria; once it picks a feature with squares it is checked too."""
    store = ProjectStore(tmp_path / "projects")
    new_projects.create_project(store, "p", "daylight")
    entry = criterion_changes.add_criterion(store, "p", "view")
    assert "view_regions" not in entry.settings and entry.view_feature_ids == []
    assert "view_regions" not in project_config.read_settings(store, "p", entry.id)
    assert "view_regions" not in next(c for c in _stored(store, "p")["criteria"] if c["id"] == entry.id)
    checked = []
    original = project_config._check_chain_loads

    def recording(project_folder, config_text):
        checked.append([criterion["id"] for criterion in yaml.safe_load(config_text)["criteria"]])
        return original(project_folder, config_text)
    monkeypatch.setattr(project_config, "_check_chain_loads", recording)
    criterion_changes.update_criterion(store, "p", "1", values={"edge_taper": 1.0})
    assert checked == [["1"]]
    assert [c["id"] for c in _stored(store, "p")["criteria"]] == ["1", entry.id]     # the file still holds both
    from urbansolarcarver.local_web_service.api_models import ViewFeatureJson, ViewFeaturesBody
    from urbansolarcarver.local_web_service.view_feature_changes import pick_view_features, save_view_features
    save_view_features(store, "p", ViewFeaturesBody(features=[ViewFeatureJson(id=1, name="Sea", colour="#3366aa", squares=[(5, 15)])]))
    pick_view_features(store, "p", entry.id, [1])
    assert checked[-1] == ["1", entry.id]


def test_a_chain_without_views_criteria_is_written_as_before_whatever_the_features_and_targets(tmp_path):
    from urbansolarcarver.local_web_service.api_models import ProjectJson, ViewFeatureJson
    criteria = [CriterionEntry(id="1", name="a", colour="#7F77DD", settings={"mode": "daylight"}, view_feature_ids=[1],
                               view_look_at="targets", view_target_files=["church.ply"])]
    project_json = ProjectJson(name="p", created="2026-12-07T00:00:00Z", criteria=criteria,
                               input_files={"test_surfaces": {"church.ply": 2}},
                               view_features=[ViewFeatureJson(id=1, name="Sea", colour="#3366aa", squares=[(5, 15)])])
    assert chain_config_document({}, criteria, tmp_path, project_json) == chain_config_document({}, criteria, tmp_path)
    written = chain_config_document({}, criteria, tmp_path, project_json)["criteria"][0]
    assert "view_regions" not in written and "view_targets" not in written


def test_a_new_project_has_one_criterion_and_a_chain_config(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "p", "time-based")
    config_path = _config_path(store, "p")
    assert is_chain_file(str(config_path))
    stored = _stored(store, "p")
    assert [(criterion["id"], criterion["mode"]) for criterion in stored["criteria"]] == [("1", "time-based")]
    assert stored["criteria"][0]["test_surface_path"] == "inputs/joined/test_surfaces_1.ply"
    assert "mode" not in {key for key in stored if key != "criteria"}    # the mode is the criterion's, not shared
    chain = load_chain(str(config_path))
    assert [(criterion.id, criterion.config.mode) for criterion in chain.criteria] == [("1", "time-based")]
    [entry] = store.criteria("p")
    assert (entry.id, entry.name, entry.named_by_user, entry.bypassed) == ("1", "Sun hours", False, False)
    assert entry.colour == CRITERION_COLOURS[0] and entry.test_surface_files == []
    assert entry.settings["mode"] == "time-based" and "test_surface_path" not in entry.settings
    assert store.read_project_json("p").next_criterion_id == 2


# What a save of these mixed values (shared and criterion keys, the way the current app sends them) on a project made from
# an example with the files below returned before criteria existed, and what reading it back returned.
MIXED_VALUES = {
    "mode": "irradiance", "voxel_size": 2.0, "threshold": "performance_kept", "performance_kept": 0.4, "north_deg": 20,
    "start_month": 5, "end_month": 8, "start_day": 1, "end_day": 31, "start_hour": 8, "end_hour": 16, "smooth_iters": 2,
    "final_mesh_format": "obj", "carve_above": True, "max_slope_deg": 60, "ground_floor_height": 3.0, "floor_height": 3.2,
    "out_dir": "elsewhere", "device": "cuda", "grid_step": 0.5, "epw_path": "x.epw", "max_volume_path": "y.ply",
}
SETTINGS_BEFORE_CRITERIA = {
    "carve_above": True, "performance_kept": 0.4, "end_day": 31, "end_hour": 16, "end_month": 8, "final_mesh_format": "obj",
    "floor_height": 3.2, "ground_floor_height": 3.0, "max_slope_deg": 60.0, "mode": "irradiance", "north_deg": 20.0,
    "smooth_iters": 2, "start_day": 1, "start_hour": 8, "start_month": 5, "threshold": {"method": "performance_kept"},
    "voxel_size": 2.0,
}


def test_the_apps_settings_save_reads_back_unchanged(tmp_path):
    store = ProjectStore(tmp_path, device="cpu")
    model = Path(__file__).resolve().parent.parent / "examples" / "test_inputs" / "new_building"
    new_projects.create_project(store, "p", "irradiance")
    input_file_changes.add_input(store, "p", "max_volume", "max_volume.ply", (model / "max_volume.ply").read_bytes())
    for name in ("neighbor_roofs.ply", "neighbor_windows.ply"):
        surface_sets.add_criterion_test_surface(store, "p", "1", name, (model / name).read_bytes())
    input_file_changes.add_input(store, "p", "weather", EXAMPLE_WEATHER_FILE_NAME, (EXAMPLE_PROJECTS_FOLDER / "weather" / EXAMPLE_WEATHER_FILE_NAME).read_bytes())
    reply = project_config.write_config_from_values(store, "p", MIXED_VALUES)
    assert reply.settings == SETTINGS_BEFORE_CRITERIA
    assert reply.grid_plan.voxel_size == 2.0
    assert project_config.read_settings(store, "p") == SETTINGS_BEFORE_CRITERIA
    assert project_config.read_settings(store, "p", "1") == SETTINGS_BEFORE_CRITERIA
    stored = _stored(store, "p")
    assert stored["voxel_size"] == 2.0 and stored["epw_path"] == "inputs/weather.epw" and stored["device"] == "cpu"
    assert stored["criteria"][0]["performance_kept"] == 0.4 and "voxel_size" not in stored["criteria"][0]
    config = project_config.load_project_config(store, "p")
    assert (config.mode, config.voxel_size, config.performance_kept) == ("irradiance", 2.0, 0.4)
    assert config.test_surface_path.endswith("test_surfaces_1.ply")
    again = project_config.write_config_from_values(store, "p", {**project_config.read_settings(store, "p")})      # the app saves what it read
    assert again.settings == SETTINGS_BEFORE_CRITERIA


def test_criteria_can_be_added_renamed_reordered_bypassed_duplicated_and_deleted(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "p", "daylight")
    second = criterion_changes.add_criterion(store, "p", "time-based")
    third = criterion_changes.add_criterion(store, "p", "irradiance", criterion_name="Roofs")
    assert [(c.id, c.name, c.named_by_user) for c in store.criteria("p")] == [
        ("1", "Daylight", False), ("2", "Sun hours", False), ("3", "Roofs", True)]
    assert (second.colour, third.colour) == CRITERION_COLOURS[1:3]
    assert second.settings["mode"] == "time-based" and second.settings["start_month"] == 12
    assert set(second.settings) <= CRITERION_KEYS - {"name", "id", "test_surface_path"}
    assert _ids_in_config(store, "p") == ["1", "2", "3"]

    renamed = criterion_changes.update_criterion(store, "p", "2", name="Winter sun")
    assert (renamed.name, renamed.named_by_user) == ("Winter sun", True)
    assert criterion_changes.update_criterion(store, "p", "1", values={"mode": "irradiance"}).name == "Solar energy"   # unnamed: follows the mode
    assert criterion_changes.update_criterion(store, "p", "2", values={"mode": "daylight"}).name == "Winter sun"      # named: keeps its name
    criterion_changes.update_criterion(store, "p", "2", colour="#112233")
    assert store.criteria("p")[1].colour == "#112233"

    criterion_changes.reorder_criteria(store, "p", ["3", "1", "2"])
    assert [c.id for c in store.criteria("p")] == ["3", "1", "2"] and _ids_in_config(store, "p") == ["3", "1", "2"]
    for wrong in (["1", "2"], ["1", "1", "2"], ["1", "2", "3", "4"], ["1", "2", "9"]):
        with pytest.raises(ProjectError) as caught:
            criterion_changes.reorder_criteria(store, "p", wrong)
        assert caught.value.status_code == 422

    assert criterion_changes.update_criterion(store, "p", "1", bypassed=True).bypassed is True
    assert _ids_in_config(store, "p") == ["3", "2"]                      # only the criteria that are on, in order
    assert [c.id for c in store.criteria("p")] == ["3", "1", "2"]        # the bypassed one stays in the list
    criterion_changes.update_criterion(store, "p", "1", bypassed=False)
    assert _ids_in_config(store, "p") == ["3", "1", "2"]

    joined_folder = store.open("p") / "inputs" / "joined"
    copy = criterion_changes.duplicate_criterion(store, "p", "3")
    assert (copy.id, copy.name) == ("4", "Roofs copy")
    assert copy.settings == store.criteria("p")[0].settings and copy.settings is not store.criteria("p")[0].settings
    assert [c.id for c in store.criteria("p")] == ["3", "1", "2", "4"]

    (joined_folder / "test_surfaces_2.ply").write_bytes(b"ply")
    (store.open("p") / "run" / "criteria" / "2" / "thresholding").mkdir(parents=True)
    (store.open("p") / "run" / "criteria" / "1").mkdir(parents=True)
    criterion_changes.delete_criterion(store, "p", "2")
    assert [c.id for c in store.criteria("p")] == ["3", "1", "4"] and _ids_in_config(store, "p") == ["3", "1", "4"]
    assert not (joined_folder / "test_surfaces_2.ply").exists() and not (store.open("p") / "run" / "criteria" / "2").exists()
    assert (store.open("p") / "run" / "criteria" / "1").is_dir()           # another criterion's folder stays
    assert criterion_changes.add_criterion(store, "p", "daylight").id == "5"                  # an id is never used again
    assert store.read_project_json("p").next_criterion_id == 6
    for unknown in ("2", "nope"):
        for call in (lambda: criterion_changes.delete_criterion(store, "p", unknown), lambda: criterion_changes.duplicate_criterion(store, "p", unknown),
                     lambda: criterion_changes.update_criterion(store, "p", unknown, bypassed=True)):
            with pytest.raises(ProjectError) as caught:
                call()
            assert caught.value.status_code == 404
    load_chain(str(_config_path(store, "p")))                              # the engine reads the result


def test_the_mode_labels_are_the_names_the_app_shows():
    app_names = {tile["engine_name"]: tile["plain_name"] for tile in json.loads(APP_MODE_TILES_PATH.read_text(encoding="utf-8"))}
    assert MODE_LABELS == app_names and set(MODE_LABELS) == set(MODES)


def test_a_default_name_is_the_mode_label_and_the_surface_sets():
    assert default_criterion_name("benefit", []) == "Solar heating"
    assert default_criterion_name("radiative_cooling", ["roof.ply"]) == "Night cooling on roof"
    assert default_criterion_name("radiative_cooling", ["roof.ply", "b.ply"]) == "Night cooling on roof and b"
    assert default_criterion_name("radiative_cooling", ["roof.ply", "b.ply", "c.obj"]) == "Night cooling on 3 surface sets"
    assert default_criterion_name("no_such_mode", []) == "no_such_mode"      # a mode the engine does not know keeps its name


def test_the_only_criterion_cannot_be_deleted(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "p", "daylight")
    criterion_changes.add_criterion(store, "p", "time-based")
    criterion_changes.delete_criterion(store, "p", "1")
    json_before, config_before = (store.open("p") / "project.json").read_bytes(), _config_path(store, "p").read_bytes()
    with pytest.raises(ProjectError, match="^A project needs at least one criterion.$") as caught:
        criterion_changes.delete_criterion(store, "p", "2")
    assert caught.value.status_code == 422
    assert (store.open("p") / "project.json").read_bytes() == json_before and _config_path(store, "p").read_bytes() == config_before
    criterion_changes.update_criterion(store, "p", "2", bypassed=True)        # also when it is bypassed: the project still holds it
    with pytest.raises(ProjectError, match="at least one criterion"):
        criterion_changes.delete_criterion(store, "p", "2")
    assert [c.id for c in store.criteria("p")] == ["2"]


def test_a_criterion_left_after_a_delete_keeps_its_switch(tmp_path):
    # The app shows the switch of the only criterion too: one left that is off stays off (a run then asks to turn one on).
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "p", "daylight")
    criterion_changes.add_criterion(store, "p", "time-based")
    criterion_changes.update_criterion(store, "p", "1", bypassed=True)
    criterion_changes.delete_criterion(store, "p", "2")
    [left] = store.criteria("p")
    assert (left.id, left.bypassed) == ("1", True)
    assert _ids_in_config(store, "p") == []
    criterion_changes.update_criterion(store, "p", "1", bypassed=False)
    # with two or more left, a bypassed one stays bypassed
    criterion_changes.add_criterion(store, "p", "time-based")
    criterion_changes.add_criterion(store, "p", "daylight")
    criterion_changes.update_criterion(store, "p", "1", bypassed=True)
    criterion_changes.delete_criterion(store, "p", "3")
    assert [(c.id, c.bypassed) for c in store.criteria("p")] == [("1", True), ("4", False)]


@pytest.mark.parametrize("bad_id", ["..", "../..", "1/2", "a", "", " 1"])
def test_a_criterion_id_is_digits_only(tmp_path, bad_id):
    with pytest.raises(ValidationError):
        CriterionEntry(id=bad_id, name="x", colour="#000000")
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "p", "daylight")
    project_json_path = store.open("p") / "project.json"
    stored = json.loads(project_json_path.read_text(encoding="utf-8"))
    stored["criteria"][0]["id"] = bad_id                     # a hand edit
    project_json_path.write_text(json.dumps(stored), encoding="utf-8")
    with pytest.raises(ProjectError) as caught:
        store.read_project_json("p")
    assert caught.value.status_code == 422


def test_deleting_a_criterion_never_removes_a_folder_outside_run_criteria(tmp_path, monkeypatch):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "p", "daylight")
    criterion_changes.add_criterion(store, "p", "daylight")
    project_json = store.read_project_json("p")
    project_json.criteria[1] = project_json.criteria[1].model_copy(update={"id": ".."})   # model_copy does not validate
    monkeypatch.setattr(store, "read_project_json", lambda name: project_json.model_copy(deep=True))
    (store.open("p") / "run" / "criteria").mkdir()
    (store.open("p") / "run" / "kept.txt").write_text("a result", encoding="utf-8")
    json_before = (store.open("p") / "project.json").read_bytes()
    with pytest.raises(ProjectError) as caught:
        criterion_changes.delete_criterion(store, "p", "..")
    assert caught.value.status_code == 422
    assert (store.open("p") / "run" / "kept.txt").is_file() and (store.open("p") / "project.json").read_bytes() == json_before


def test_mixed_settings_need_a_criterion_when_there_are_several(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "p", "daylight")
    criterion_changes.add_criterion(store, "p", "time-based")
    json_before, config_before = (store.open("p") / "project.json").read_bytes(), _config_path(store, "p").read_bytes()
    with pytest.raises(ProjectError, match=r"^No criterion was given for these settings\.$") as caught:
        project_config.write_config_from_values(store, "p", {"mode": "daylight", "voxel_size": 2.0})
    assert caught.value.status_code == 422
    assert (store.open("p") / "project.json").read_bytes() == json_before and _config_path(store, "p").read_bytes() == config_before
    project_config.write_config_from_values(store, "p", {"mode": "time-based", "voxel_size": 2.0, "start_month": 6}, criterion_id="2")
    stored = _stored(store, "p")
    assert stored["voxel_size"] == 2.0                                        # shared: at the top
    assert [criterion["id"] for criterion in stored["criteria"]] == ["1", "2"]
    assert stored["criteria"][1]["start_month"] == 6 and "start_month" not in stored["criteria"][0]
    assert project_config.read_settings(store, "p", "2")["voxel_size"] == 2.0 and project_config.read_settings(store, "p", "1")["voxel_size"] == 2.0
    assert project_config.read_settings(store, "p")["mode"] == "daylight"                      # the default is the first criterion
    assert project_config.load_project_config(store, "p", "2").start_month == 6
    with pytest.raises(ProjectError) as unknown:
        project_config.write_config_from_values(store, "p", {"mode": "daylight"}, criterion_id="7")
    assert unknown.value.status_code == 404


def test_an_invalid_criterion_setting_changes_nothing(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "p", "daylight")
    criterion_changes.add_criterion(store, "p", "time-based")
    project_json_path, config_path = store.open("p") / "project.json", _config_path(store, "p")
    json_before, config_before = project_json_path.read_bytes(), config_path.read_bytes()
    changes_of_criterion_2 = [
        lambda: criterion_changes.update_criterion(store, "p", "2", values={"mode": "time-based", "start_month": 13}),
        lambda: criterion_changes.update_criterion(store, "p", "2", values={"mode": "no-such-mode"}),
    ]
    other_attempts = [
        lambda: criterion_changes.add_criterion(store, "p", "no-such-mode"),
        lambda: project_config.write_config_from_values(store, "p", {"mode": "time-based", "performance_kept": -1}, criterion_id="2"),
    ]
    for attempt in changes_of_criterion_2 + other_attempts:
        with pytest.raises(ConfigError) as refused:
            attempt()
        assert project_json_path.read_bytes() == json_before and config_path.read_bytes() == config_before
        if attempt in changes_of_criterion_2:       # the app marks the criterion whose settings were refused
            assert isinstance(refused.value, CriterionConfigError) and refused.value.criterion == "2" and refused.value.errors
    with pytest.raises(ProjectError):
        criterion_changes.update_criterion(store, "p", "2", colour="red")
    with pytest.raises(ProjectError):
        criterion_changes.update_criterion(store, "p", "2", name="  ")
    assert project_json_path.read_bytes() == json_before and config_path.read_bytes() == config_before


def test_the_config_yaml_says_it_is_written_by_the_app(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "p", "daylight")
    config_path = _config_path(store, "p")
    for change in (lambda: None, lambda: criterion_changes.add_criterion(store, "p", "time-based"), lambda: criterion_changes.update_criterion(store, "p", "2", bypassed=True),
                   lambda: project_config.write_config_from_values(store, "p", {"mode": "daylight", "voxel_size": 3.0}, criterion_id="1"),
                   lambda: criterion_changes.reorder_criteria(store, "p", ["2", "1"]), lambda: criterion_changes.delete_criterion(store, "p", "2")):
        change()
        assert config_path.read_text(encoding="utf-8").splitlines()[0] == COMMENT_LINE
        assert load_chain(str(config_path)).criteria        # what `usc validate` reads
    input_file_changes.add_input(store, "p", "context", "ctx.ply", box_bytes([30, 0, 5]))      # an upload rewrites the file too
    assert config_path.read_text(encoding="utf-8").splitlines()[0] == COMMENT_LINE
    assert _stored(store, "p")["context_path"] == "inputs/joined/context.ply"


def test_a_criterions_config_equals_the_one_the_engine_builds_from_config_yaml(tmp_path):
    """The service builds each criterion's config from the flat mapping; the engine's loader reads the file: same result."""
    store = ProjectStore(tmp_path, device="cpu")
    new_projects.create_project(store, "p", "daylight")
    project_config.write_config_from_values(store, "p", {"mode": "daylight", "voxel_size": 2.0, "north_deg": 10, "performance_kept": 0.3,
                                                         "threshold": "performance_kept"})
    criterion_changes.add_criterion(store, "p", "time-based")
    criterion_changes.update_criterion(store, "p", "2", values={"mode": "time-based", "start_month": 6, "end_month": 7})
    criterion_changes.add_criterion(store, "p", "irradiance")
    criterion_changes.update_criterion(store, "p", "3", bypassed=True)
    input_file_changes.add_input(store, "p", "context", "ctx.ply", box_bytes([30, 0, 5]))
    chain = load_chain(str(_config_path(store, "p")))
    assert [criterion.id for criterion in chain.criteria] == ["1", "2"]
    for criterion in chain.criteria:
        assert project_config.load_project_config(store, "p", criterion.id).model_dump() == criterion.config.model_dump()
    assert chain.criteria[1].config.start_month == 6 and chain.criteria[0].config.voxel_size == 2.0


def test_a_chain_with_every_criterion_bypassed_is_still_written(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "p", "daylight")
    criterion_changes.update_criterion(store, "p", "1", bypassed=True)
    assert _stored(store, "p")["criteria"] == []
    with pytest.raises(ConfigError, match="criteria"):      # the engine wants a criterion: a run must say so in plain words
        load_chain(str(_config_path(store, "p")))
    assert project_config.read_settings(store, "p")["mode"] == "daylight"        # a bypassed criterion keeps its settings
    criterion_changes.update_criterion(store, "p", "1", bypassed=False)
    assert _ids_in_config(store, "p") == ["1"]


def test_split_settings_keeps_shared_and_criterion_keys_apart_and_never_takes_a_name_or_id():
    shared, criterion = split_settings({"voxel_size": 2.0, "mode": "daylight", "performance_kept": 0.3, "north_deg": 5,
                                        "name": "typed in the browser", "id": "9"})
    assert shared == {"voxel_size": 2.0, "north_deg": 5} and criterion == {"mode": "daylight", "performance_kept": 0.3}


def test_chain_config_document_lists_the_criteria_that_are_on(tmp_path):
    entries = [
        CriterionEntry(id="1", name="A", colour="#7F77DD", settings={"mode": "daylight"}),
        CriterionEntry(id="2", name="B", colour="#D85A30", bypassed=True, settings={"mode": "time-based"}),
        CriterionEntry(id="3", name="C", colour="#1D9E75", settings={"mode": "time-based", "start_month": 6}),
    ]
    document = chain_config_document({"voxel_size": 2.0, "device": "cpu"}, entries, tmp_path)
    assert document["voxel_size"] == 2.0 and document["device"] == "cpu" and document["out_dir"] == "run"
    assert document["max_volume_path"] == "inputs/joined/max_volume.ply" and document["epw_path"] == "inputs/weather.epw"
    assert document["criteria"] == [
        {"id": "1", "name": "A", "mode": "daylight", "test_surface_path": "inputs/joined/test_surfaces_1.ply"},
        {"id": "3", "name": "C", "mode": "time-based", "start_month": 6, "test_surface_path": "inputs/joined/test_surfaces_3.ply"},
    ]
    daylight_only = chain_config_document({}, entries[:1], tmp_path)
    assert "epw_path" not in daylight_only and "context_path" not in daylight_only
    (tmp_path / "inputs" / "joined").mkdir(parents=True)
    (tmp_path / "inputs" / "joined" / "terrain.ply").write_bytes(b"ply")
    assert chain_config_document({}, entries[:1], tmp_path)["terrain_path"] == "inputs/joined/terrain.ply"


# ---- Shared settings on their own ----

def _chain_of_two_with_a_max_volume(tmp_path):
    store = ProjectStore(tmp_path, device="cpu")
    new_projects.create_project(store, "p", "daylight")
    input_file_changes.add_input(store, "p", "max_volume", "volume.ply", box_bytes([30, 0, 5]))
    criterion_changes.add_criterion(store, "p", "time-based")
    return store


def test_shared_settings_save_without_a_mode(tmp_path):
    store = _chain_of_two_with_a_max_volume(tmp_path)
    criteria_before = [entry.model_dump() for entry in store.criteria("p")]
    reply = project_config.write_shared_settings(store, "p", {"voxel_size": 2.0, "north_deg": 15})
    assert reply.settings["voxel_size"] == 2.0 and reply.settings["north_deg"] == 15.0 and "mode" not in reply.settings
    assert reply.grid_plan is not None and reply.grid_plan.voxel_size == 2.0
    assert [entry.model_dump() for entry in store.criteria("p")] == criteria_before     # every criterion's settings are as they were
    stored = _stored(store, "p")
    assert stored["voxel_size"] == 2.0 and stored["north_deg"] == 15.0 and stored["device"] == "cpu"
    assert [criterion["id"] for criterion in stored["criteria"]] == ["1", "2"]
    for criterion_id in ("1", "2"):
        assert project_config.read_settings(store, "p", criterion_id)["voxel_size"] == 2.0
        assert project_config.load_project_config(store, "p", criterion_id).north_deg == 15.0
    load_chain(str(_config_path(store, "p")))
    # a later save keeps the shared settings it does not send again
    again = project_config.write_shared_settings(store, "p", {"voxel_size": 3.0})
    assert again.settings["voxel_size"] == 3.0 and again.settings["north_deg"] == 15.0
    # the paths and the device are the service's, whatever is sent
    project_config.write_shared_settings(store, "p", {"voxel_size": 3.0, "out_dir": "elsewhere", "device": "cuda", "epw_path": "x.epw",
                                                      "grid_step": 0.5})
    stored = _stored(store, "p")
    assert stored["out_dir"] == "run" and stored["device"] == "cpu" and stored["epw_path"] == "inputs/weather.epw"
    assert "grid_step" not in stored


def test_shared_settings_are_stored_and_returned_as_the_engine_reads_them(tmp_path):
    store = _chain_of_two_with_a_max_volume(tmp_path)
    reply = project_config.write_shared_settings(store, "p", {"voxel_size": "2", "context_blocks_rays": "yes"})
    assert reply.settings["voxel_size"] == 2.0 and reply.settings["context_blocks_rays"] is True
    assert isinstance(reply.settings["voxel_size"], float)
    stored = _stored(store, "p")
    assert stored["voxel_size"] == 2.0 and isinstance(stored["voxel_size"], float) and stored["context_blocks_rays"] is True
    assert project_config.read_settings(store, "p")["voxel_size"] == 2.0 and project_config.read_settings(store, "p")["context_blocks_rays"] is True


def _write_scoring(store, criterion_id, seconds, resolution):
    stage = store.open("p") / "run" / "criteria" / criterion_id / "preprocessing"
    (stage / "diagnostics").mkdir(parents=True)
    (stage / "diagnostics" / "diagnostic.json").write_text(json.dumps({"timings": {"wall_seconds": seconds}}), encoding="utf-8")
    (stage / "manifest.json").write_text(json.dumps({"grid_resolution": resolution}), encoding="utf-8")


def test_the_grid_plan_gives_the_last_scoring_of_the_criteria_that_are_on(tmp_path):
    """For the estimate under Voxel size: the preprocessing time of the last run, summed over the criteria that are on, and the voxels
    it was scored at; None until every criterion that is on has scored."""
    store = _chain_of_two_with_a_max_volume(tmp_path)
    assert project_config.write_shared_settings(store, "p", {"voxel_size": 2.0}).grid_plan.last_scoring_seconds is None
    _write_scoring(store, "1", 3.25, 40)
    plan = project_config.write_shared_settings(store, "p", {"voxel_size": 2.0}).grid_plan
    assert plan.last_scoring_seconds is None and plan.last_scoring_voxels is None      # criterion 2 has not scored
    _write_scoring(store, "2", 1.5, 40)
    plan = project_config.stored_grid_plan(store, "p")
    assert plan.last_scoring_seconds == 4.8 and plan.last_scoring_voxels == 40 ** 3


def test_shared_settings_save_before_a_max_volume_has_no_grid_plan(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "p", "daylight")
    assert project_config.write_shared_settings(store, "p", {"voxel_size": 2.0}).grid_plan is None
    assert project_config.read_settings(store, "p")["voxel_size"] == 2.0


def test_shared_settings_refuse_criterion_keys(tmp_path):
    store = _chain_of_two_with_a_max_volume(tmp_path)
    project_json_path, config_path = store.open("p") / "project.json", _config_path(store, "p")
    json_before, config_before = project_json_path.read_bytes(), config_path.read_bytes()
    with pytest.raises(ConfigError) as refused:
        project_config.write_shared_settings(store, "p", {"voxel_size": 2.0, "threshold": "performance_kept", "mode": "daylight"})
    assert [error.field for error in refused.value.errors] == ["mode", "threshold"]
    assert "threshold" in str(refused.value) and "criterion" in str(refused.value)
    assert project_json_path.read_bytes() == json_before and config_path.read_bytes() == config_before


def test_a_shared_setting_that_breaks_a_criterion_is_refused(tmp_path, monkeypatch):
    store = _chain_of_two_with_a_max_volume(tmp_path)
    project_json_path, config_path = store.open("p") / "project.json", _config_path(store, "p")
    json_before, config_before = project_json_path.read_bytes(), config_path.read_bytes()
    with pytest.raises(ConfigError) as refused:
        project_config.write_shared_settings(store, "p", {"voxel_size": 0.0})
    assert [error.field for error in refused.value.errors] == ["voxel_size"]
    assert isinstance(refused.value, CriterionConfigError) and refused.value.criterion == "1"     # the first criterion checked
    assert project_json_path.read_bytes() == json_before and config_path.read_bytes() == config_before
    # every criterion that is on is checked, not only the first: a config that fails for the second one alone refuses the save
    # (monkeypatched, since no real shared value breaks only one criterion)
    original = project_config._config_from_browser_values

    def fails_for_the_second(store, project_folder, values, criterion_id, view_regions=()):
        if criterion_id == "2":
            raise ConfigError("criterion 2 does not accept this")
        return original(store, project_folder, values, criterion_id, view_regions)
    monkeypatch.setattr(project_config, "_config_from_browser_values", fails_for_the_second)
    with pytest.raises(CriterionConfigError, match="criterion 2") as refused_for_the_second:
        project_config.write_shared_settings(store, "p", {"voxel_size": 2.0})
    assert refused_for_the_second.value.criterion == "2"                  # the app shows it with that criterion's name
    assert project_json_path.read_bytes() == json_before and config_path.read_bytes() == config_before
    # a bypassed criterion takes no part in the check
    monkeypatch.undo()
    criterion_changes.update_criterion(store, "p", "2", bypassed=True)
    monkeypatch.setattr(project_config, "_config_from_browser_values", fails_for_the_second)
    assert project_config.write_shared_settings(store, "p", {"voxel_size": 2.0}).settings["voxel_size"] == 2.0


def test_a_shared_setting_over_the_grid_budget_is_refused_with_the_plan(tmp_path):
    from urbansolarcarver.local_web_service.project_config import GridOverBudget
    store = _chain_of_two_with_a_max_volume(tmp_path)
    config_before = _config_path(store, "p").read_bytes()
    with pytest.raises(GridOverBudget) as refused:
        project_config.write_shared_settings(store, "p", {"voxel_size": 0.0125})
    assert refused.value.grid_plan.total_voxels > refused.value.grid_plan.budget_voxels
    assert _config_path(store, "p").read_bytes() == config_before


# ---- Rays per sky patch: a criterion setting until 2026-11-09, now shared by the chain ------------------------------------------

def _store_rays_in_criteria_as_before(store, name, values_by_id):
    """A project as an earlier version left it: each criterion's rays per patch in project.json and in its config.yaml entry."""

    with store.project_lock(name):
        project_json = store.read_project_json(name)
        for entry in project_json.criteria:
            if entry.id in values_by_id:
                entry.settings["rays_per_patch"] = values_by_id[entry.id]
        store.write_project_json(name, project_json)
        config_path = store.open(name) / "config.yaml"
        document = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        document.pop("rays_per_patch", None)
        for item in document["criteria"]:
            if item["id"] in values_by_id:
                item["rays_per_patch"] = values_by_id[item["id"]]
        config_path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")


def test_rays_per_patch_is_a_shared_setting_written_once_at_the_top_of_the_chain(project_with_inputs):

    store, name = project_with_inputs
    criterion_changes.add_criterion(store, name, "daylight")
    project_config.write_shared_settings(store, name, {**split_settings(project_config.read_settings(store, name, "1"))[0], "rays_per_patch": 9})
    document = yaml.safe_load((store.open(name) / "config.yaml").read_text(encoding="utf-8"))
    assert document["rays_per_patch"] == 9
    assert all("rays_per_patch" not in item for item in document["criteria"])
    assert project_config.read_settings(store, name, "2")["rays_per_patch"] == 9
    load_chain(store.open(name) / "config.yaml")           # the engine takes it


def test_an_earlier_projects_rays_per_patch_comes_from_its_first_criterion_that_is_on_and_survives_a_criterion_save(project_with_inputs):

    store, name = project_with_inputs
    second = criterion_changes.add_criterion(store, name, "daylight")
    _store_rays_in_criteria_as_before(store, name, {"1": 1, second.id: 9})
    assert project_config.read_settings(store, name, second.id)["rays_per_patch"] == 1            # the first criterion's, for every criterion
    criterion_changes.update_criterion(store, name, "1", values={**project_config.read_settings(store, name, "1"), "performance_kept": 0.5})
    document = yaml.safe_load((store.open(name) / "config.yaml").read_text(encoding="utf-8"))
    assert document["rays_per_patch"] == 1
    assert all("rays_per_patch" not in item for item in document["criteria"])
    assert "rays_per_patch" not in store.read_project_json(name).criteria[0].settings     # the copy is dropped
    load_chain(store.open(name) / "config.yaml")


def test_a_criterion_whose_mode_does_not_trace_the_sky_is_given_no_rays_per_patch(project_with_inputs):
    store, name = project_with_inputs
    entry = criterion_changes.add_criterion(store, name, "time-based")
    project_config.write_shared_settings(store, name, {**split_settings(project_config.read_settings(store, name, "1"))[0], "rays_per_patch": 9})
    assert "rays_per_patch" not in project_config.read_stored_config(store, name, entry.id)
    assert "rays_per_patch" not in project_config.load_project_config(store, name, entry.id).model_fields_set
    assert project_config.read_stored_config(store, name, "1")["rays_per_patch"] == 9          # daylight reads it


def test_rays_per_patch_is_kept_and_checked_when_the_first_criterion_does_not_trace_the_sky(project_with_inputs):
    store, name = project_with_inputs
    criterion_changes.update_criterion(store, name, "1", values={"mode": "time-based"})
    criterion_changes.add_criterion(store, name, "daylight")
    shared = split_settings(project_config.read_settings(store, name, "1"))[0]
    project_config.write_shared_settings(store, name, {**shared, "rays_per_patch": 16})
    assert yaml.safe_load((store.open(name) / "config.yaml").read_text(encoding="utf-8"))["rays_per_patch"] == 16
    criterion_changes.update_criterion(store, name, "2", bypassed=True)                     # only the Sun hours criterion is checked now
    project_config.write_shared_settings(store, name, {**shared, "rays_per_patch": 9})
    assert yaml.safe_load((store.open(name) / "config.yaml").read_text(encoding="utf-8"))["rays_per_patch"] == 9
    with pytest.raises(ConfigError, match="rays_per_patch"):
        project_config.write_shared_settings(store, name, {**shared, "rays_per_patch": 5})


def test_the_standing_person_is_the_projects_and_is_kept_and_checked_without_a_views_criterion(project_with_inputs):
    """Studies read it too, so Project settings shows and saves it whatever the criteria are."""
    store, name = project_with_inputs
    project_config.write_shared_settings(store, name, {"person_height_m": 1.7})
    assert project_config.read_settings(store, name, "1")["person_height_m"] == 1.7
    assert "person_height_m" not in project_config.load_project_config(store, name, "1").model_fields_set        # daylight does not read it
    with pytest.raises(ConfigError, match="person_height_m"):
        project_config.write_shared_settings(store, name, {"person_height_m": -1})
    views = criterion_changes.add_criterion(store, name, "view")
    assert project_config.load_project_config(store, name, views.id).person_height_m == 1.7


def test_the_carving_switch_is_kept_in_project_json_and_set_during_a_run_too(client_with_inputs):
    client = client_with_inputs
    assert client.get("/api/projects/p").json()["carving_updates_itself"] is True          # on until the user turns it off
    assert client.put("/api/projects/p/carving-updates", json={"on": False}).status_code == 204
    assert client.get("/api/projects/p").json()["carving_updates_itself"] is False


def test_the_report_view_is_kept_in_project_json_and_null_takes_it_away(client_with_inputs):
    client = client_with_inputs
    assert client.get("/api/projects/p").json()["report_view"] is None                    # the standard view until one is chosen
    view = {"position": [10.0, -20.5, 30.0], "target": [0.0, 0.0, 5.0]}
    assert client.put("/api/projects/p/report-view", json={"view": view}).status_code == 204
    assert client.get("/api/projects/p").json()["report_view"] == view
    for refused in ({"position": [1, 2, 3], "target": [1, 2, 3]}, {"position": [1, 2], "target": [0, 0, 0]}):
        assert client.put("/api/projects/p/report-view", json={"view": refused}).status_code == 422
    assert client.get("/api/projects/p").json()["report_view"] == view
    assert client.put("/api/projects/p/report-view", json={"view": None}).status_code == 204
    assert client.get("/api/projects/p").json()["report_view"] is None


def test_the_inspect_prompt_is_answered_once_per_project_and_kept_in_project_json(client_with_inputs):
    client = client_with_inputs
    assert client.get("/api/projects/p").json()["inspect_prompt_answered"] is False     # asked after the first test surface file
    assert client.post("/api/projects/p/inspect-prompt-answered").status_code == 204
    assert client.get("/api/projects/p").json()["inspect_prompt_answered"] is True
    assert client.post("/api/projects/p/inspect-prompt-answered").status_code == 204     # answering again changes nothing


def test_no_criterion_colour_is_grey_like_the_context():
    """The context is drawn grey: a criterion's colour must differ in hue, so each has channels at least 0x40 apart."""
    for colour in CRITERION_COLOURS:
        channels = [int(colour[at:at + 2], 16) for at in (1, 3, 5)]
        assert max(channels) - min(channels) >= 0x40, colour


def test_a_copy_is_named_once_and_numbered_while_the_name_is_taken():
    from urbansolarcarver.local_web_service.criteria import copy_name
    assert copy_name("Roofs", ["Roofs"]) == "Roofs copy"
    assert copy_name("Roofs copy", ["Roofs", "Roofs copy"]) == "Roofs copy 2"
    assert copy_name("Roofs copy 2", ["Roofs", "Roofs copy", "Roofs copy 2"]) == "Roofs copy 3"
    assert copy_name("Roofs copy 2", ["Roofs copy 2"]) == "Roofs copy"          # the plain copy name is free again
    assert copy_name(" copy", []) == " copy copy"                                # nothing is left to count from: kept whole


def test_a_new_criterion_takes_a_palette_colour_no_other_criterion_has(tmp_path):
    # Ids are never reused: the colour comes from the colours in use, not from the id, so a short chain repeats none
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "p", "daylight")
    added = [criterion_changes.add_criterion(store, "p", "time-based") for _ in range(9)]
    for criterion in added[1:]:
        criterion_changes.delete_criterion(store, "p", criterion.id)
    criterion_changes.update_criterion(store, "p", "1", colour=CRITERION_COLOURS[2].lower())     # a colour set by hand counts, in any case
    tenth = criterion_changes.add_criterion(store, "p", "irradiance")
    assert tenth.id == "11"
    assert [c.colour.upper() for c in store.criteria("p")] == [CRITERION_COLOURS[2], CRITERION_COLOURS[1], CRITERION_COLOURS[0]]
    for _ in range(5):          # the other five colours: every colour is taken once
        criterion_changes.add_criterion(store, "p", "time-based")
    assert sorted(c.colour.upper() for c in store.criteria("p")) == sorted(CRITERION_COLOURS)
    # with every colour taken, the one fewest criteria have, the first such in palette order
    assert [criterion_changes.add_criterion(store, "p", "time-based").colour for _ in range(2)] == [CRITERION_COLOURS[0], CRITERION_COLOURS[1]]
