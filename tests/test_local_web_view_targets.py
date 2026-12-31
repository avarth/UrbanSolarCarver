"""A Views criterion that looks at targets: surface sets ticked as targets, the config the service writes from them, the stage
status, the refusals, the removal of a set in use as a target and the results per target."""
import json

import numpy as np
import pytest
import trimesh
import yaml

from local_web_test_support import (
    box_bytes, make_worker, run_and_wait, upload, write_fake_chain_run, write_fake_run,
)
from urbansolarcarver.settings.chain_config import load_chain
from urbansolarcarver.local_web_service.api_models import ProjectJson
from urbansolarcarver.local_web_service.projects import ProjectStore
from urbansolarcarver.local_web_service import input_file_changes, new_projects, run_summary, surface_sets
from urbansolarcarver.local_web_service.run_summary import build_run_summary, build_view_squares
from urbansolarcarver.local_web_service.stage_records import criterion_status, inputs_fingerprint

# A target 6 m wide and 6 m high standing 20 m west of the maximum volume, facing east toward it (a quad of two triangles)
CHURCH_FACE = trimesh.Trimesh([[-20, -3, 0], [-20, 3, 0], [-20, 3, 6], [-20, -3, 6]], [[0, 1, 2], [0, 2, 3]])
CHURCH = ("church.ply", CHURCH_FACE.export(file_type="ply"))
ROOF = ("roof.ply", box_bytes([0, 30, 0], extents=(4, 4, 0.1)))
# A building 10 m wide centred on (20, 0, 5) in the surroundings: its north wall is the plane y = 5
BUILDING = ("block.ply", box_bytes([20, 0, 5]))
NORTH = {"point": [20, 5, 5], "ray": [0, -1, 0]}
# A facade 8 m east of the maximum volume's middle, facing west through it toward the church (test surfaces of a real run)
FACADE = ("facade.ply", trimesh.Trimesh([[8, 3, 0], [8, -3, 0], [8, -3, 6], [8, 3, 6]], [[0, 1, 2], [0, 2, 3]]).export(file_type="ply"))
SEA = {"id": 1, "name": "Sea", "colour": "#3366aa", "squares": [[100, 12]], "blocks_sun_and_sky": False}


def add_set(client, file):
    reply = upload(client, "p", "test_surfaces", file)
    assert reply.status_code == 200, reply.text


def add_view_criterion(client, test_surface="surface.ply"):
    """A Views criterion at the end of the chain that protects *test_surface*; its id."""
    reply = client.post("/api/projects/p/criteria", json={"mode": "view"})
    assert reply.status_code == 200, reply.text
    criterion_id = reply.json()["id"]
    assert client.put(f"/api/projects/p/criteria/{criterion_id}/test-surfaces/{test_surface}").status_code == 200
    return criterion_id


def set_targets(client, criterion_id, files, look_at="targets"):
    return client.put(f"/api/projects/p/criteria/{criterion_id}/view-targets", json={"look_at": look_at, "files": files})


def criterion_in_config(projects_folder, criterion_id):
    stored = yaml.safe_load((projects_folder / "p" / "config.yaml").read_text(encoding="utf-8"))
    return next(entry for entry in stored["criteria"] if entry["id"] == criterion_id)


def criterion_entry(client, criterion_id):
    return next(entry for entry in client.get("/api/projects/p").json()["criteria"] if entry["id"] == criterion_id)


# ---- The picks and config.yaml ----

def test_a_criterion_looking_at_targets_writes_them_and_no_regions_and_switching_back_keeps_both_picks(client_with_inputs, projects_folder):
    client = client_with_inputs
    criterion_id = add_view_criterion(client)
    add_set(client, CHURCH)
    assert client.put("/api/projects/p/surface-sets/church.ply/name", json={"name": "Church"}).status_code == 200
    assert client.put("/api/projects/p/view-features", json={"features": [SEA], "eye_height_m": None}).status_code == 200
    assert client.put(f"/api/projects/p/criteria/{criterion_id}/view-features", json={"ids": [1]}).status_code == 200
    assert criterion_entry(client, criterion_id)["view_look_at"] == "features"

    picked = set_targets(client, criterion_id, ["church.ply"])
    assert picked.status_code == 200, picked.text
    assert (picked.json()["view_look_at"], picked.json()["view_target_files"], picked.json()["view_feature_ids"]) == (
        "targets", ["church.ply"], [1])
    written = criterion_in_config(projects_folder, criterion_id)
    assert written["view_targets"] == [{"name": "Church", "path": "inputs/test_surfaces/church.ply"}]
    assert "view_regions" not in written
    load_chain(str(projects_folder / "p" / "config.yaml"))     # the engine reads the result

    back = set_targets(client, criterion_id, ["church.ply"], look_at="features")
    assert back.status_code == 200, back.text
    assert (back.json()["view_look_at"], back.json()["view_target_files"]) == ("features", ["church.ply"])
    written = criterion_in_config(projects_folder, criterion_id)
    assert [region["name"] for region in written["view_regions"]] == ["Sea"]
    assert "view_targets" not in written


def test_settings_saved_while_looking_at_targets_keep_the_targets_and_take_no_region(client_with_inputs, projects_folder):
    client = client_with_inputs
    criterion_id = add_view_criterion(client)
    add_set(client, CHURCH)
    set_targets(client, criterion_id, ["church.ply"])
    patched = client.patch(f"/api/projects/p/criteria/{criterion_id}", json={"values": {"mode": "view", "edge_taper": 1.0}})
    assert patched.status_code == 200, patched.text
    assert "view_targets" not in patched.json()["settings"] and "view_regions" not in patched.json()["settings"]
    written = criterion_in_config(projects_folder, criterion_id)
    assert written["view_targets"] == [{"name": "church", "path": "inputs/test_surfaces/church.ply"}]
    assert "view_regions" not in written and written["edge_taper"] == 1.0
    assert client.put("/api/projects/p/shared-settings", json={"values": {"voxel_size": 0.5}}).status_code == 200
    duplicate = client.post(f"/api/projects/p/criteria/{criterion_id}/duplicate")
    assert duplicate.status_code == 200, duplicate.text
    assert (duplicate.json()["view_look_at"], duplicate.json()["view_target_files"]) == ("targets", ["church.ply"])
    assert criterion_in_config(projects_folder, duplicate.json()["id"])["view_targets"] == written["view_targets"]


def test_the_picks_are_refused_for_another_mode_an_unknown_or_repeated_file_and_a_test_surface_of_the_criterion(client_with_inputs):
    client = client_with_inputs
    criterion_id = add_view_criterion(client)
    add_set(client, CHURCH)
    before = criterion_entry(client, criterion_id)
    assert set_targets(client, "1", ["church.ply"]).status_code == 422                 # daylight
    assert set_targets(client, criterion_id, ["chapel.ply"]).status_code == 422        # no such set
    assert set_targets(client, criterion_id, ["church.ply", "church.ply"]).status_code == 422
    both = set_targets(client, criterion_id, ["surface.ply"])                         # its own test surface
    assert both.status_code == 422 and "test surface" in both.json()["detail"]
    assert set_targets(client, criterion_id, ["church.ply"], look_at="sideways").status_code == 422
    assert set_targets(client, "9", ["church.ply"]).status_code == 404
    assert criterion_entry(client, criterion_id) == before


def test_a_target_of_a_criterion_is_refused_as_its_test_surface(client_with_inputs):
    client = client_with_inputs
    criterion_id = add_view_criterion(client)
    add_set(client, CHURCH)
    assert set_targets(client, criterion_id, ["church.ply"]).status_code == 200
    refused = client.put(f"/api/projects/p/criteria/{criterion_id}/test-surfaces/church.ply")
    assert refused.status_code == 422 and "view target" in refused.json()["detail"]
    uploaded = client.post(f"/api/projects/p/criteria/{criterion_id}/test-surfaces",
                           files={"file": ("church.ply", CHURCH[1], "application/octet-stream")})
    assert uploaded.status_code == 422
    assert criterion_entry(client, criterion_id)["test_surface_files"] == ["surface.ply"]
    assert client.put("/api/projects/p/criteria/1/test-surfaces/church.ply").status_code == 200     # another criterion may


def test_a_run_of_a_criterion_looking_at_no_target_is_refused_and_the_shared_settings_are_still_read(client_with_inputs):
    client = client_with_inputs
    assert client.patch("/api/projects/p/criteria/1", json={"values": {"mode": "view"}}).status_code == 200
    assert set_targets(client, "1", []).status_code == 200
    assert client.get("/api/projects/p").json()["grid_plan"] is not None
    assert client.get("/api/projects/p/sun-path").status_code == 200
    refused = client.post("/api/projects/p/runs", json={"produce": ["exporting"]})
    assert refused.status_code == 422
    body = refused.json()
    assert body["criterion"] == "1"
    assert [(error["field"], error["message"]) for error in body["field_errors"]] == [("view_targets", "Pick at least one view target.")]


def test_a_target_ticked_as_a_test_surface_while_the_criterion_was_of_another_mode_refuses_the_run(client_with_inputs):
    """The save-time refusal holds for a Views criterion; a mode switch keeps the target picks, so view -> daylight -> tick the
    target as a test surface -> view passes every save and the run start refuses it, naming the set and the criterion."""
    client = client_with_inputs
    assert client.patch("/api/projects/p/criteria/1", json={"values": {"mode": "view"}}).status_code == 200
    add_set(client, CHURCH)
    assert client.put("/api/projects/p/surface-sets/church.ply/name", json={"name": "Church"}).status_code == 200
    assert set_targets(client, "1", ["church.ply"]).status_code == 200
    assert client.patch("/api/projects/p/criteria/1", json={"values": {"mode": "daylight"}}).status_code == 200
    assert client.put("/api/projects/p/criteria/1/test-surfaces/church.ply").status_code == 200
    assert client.patch("/api/projects/p/criteria/1", json={"values": {"mode": "view"}}).status_code == 200
    entry = criterion_entry(client, "1")
    assert (entry["view_look_at"], entry["view_target_files"]) == ("targets", ["church.ply"])
    assert "church.ply" in entry["test_surface_files"]

    refused = client.post("/api/projects/p/runs", json={"produce": ["exporting"]})
    assert refused.status_code == 422, refused.text
    body = refused.json()
    assert body["criterion"] == "1"
    sentence = f"Church is both a test surface and a view target of {entry['name']}. Switch one off."
    assert [(error["field"], error["message"]) for error in body["field_errors"]] == [("view_targets", sentence)]


def test_a_target_file_missing_from_the_folder_refuses_the_run_at_its_start(client_with_inputs, projects_folder):
    """A file used only as a target is checked with the test surfaces when a run starts, so the run does not fail in the engine."""
    client = client_with_inputs
    criterion_id = add_view_criterion(client)
    add_set(client, CHURCH)
    assert set_targets(client, criterion_id, ["church.ply"]).status_code == 200
    (projects_folder / "p" / "inputs" / "test_surfaces" / "church.ply").unlink()
    refused = client.post("/api/projects/p/runs", json={"produce": ["exporting"]})
    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"] == ("Missing from the project folder: the test surface file 'church.ply'. "
                                        "Put it back, or remove it from the project.")
    # A target pick kept while the criterion looks at distant features is not read by the run, so it does not refuse it
    assert set_targets(client, criterion_id, ["church.ply"], look_at="features").status_code == 200
    assert "Missing from the project folder" not in client.post("/api/projects/p/runs", json={"produce": ["exporting"]}).text


def test_a_project_saved_before_targets_loads_looking_at_features(project_with_inputs):
    store, name = project_with_inputs
    path = store.open(name) / "project.json"
    stored = json.loads(path.read_text(encoding="utf-8"))
    for entry in stored["criteria"]:
        entry.pop("view_look_at", None)
        entry.pop("view_target_files", None)
    path.write_text(json.dumps(stored), encoding="utf-8")
    [criterion] = store.read_project_json(name).criteria
    assert (criterion.view_look_at, criterion.view_target_files) == ("features", [])
    assert ProjectJson.model_validate(stored).criteria[0].view_look_at == "features"


# ---- What goes out of date ----

@pytest.fixture
def two_criteria_looking_at_targets(client_with_inputs):
    """Criterion 1 looks at the set picked on the surroundings (picked_1.ply), criterion 2 at the uploaded roof; both protect the
    test surface. Every stage is current after a run."""
    client = client_with_inputs
    assert upload(client, "p", "context", BUILDING).status_code == 200
    assert client.post("/api/projects/p/surface-sets/picked", json={"picks": [NORTH], "name": "North wall"}).status_code == 200
    add_set(client, ROOF)
    assert client.patch("/api/projects/p/criteria/1", json={"values": {"mode": "view"}}).status_code == 200
    assert set_targets(client, "1", ["picked_1.ply"]).status_code == 200
    second = add_view_criterion(client)
    assert set_targets(client, second, ["roof.ply"]).status_code == 200
    return client


def preprocessing_states(store):
    return {criterion_id: states["preprocessing"] for criterion_id, states in criterion_status(store, "p").items()}


def test_rebuilt_picked_target_puts_its_criteria_out_of_date(two_criteria_looking_at_targets, projects_folder):
    """The surroundings change and the picked set is built again with other faces: the criterion that looks at it goes out of date by
    its targets, the other does not. (Every criterion goes out of date by the new surroundings too, so the records are given the
    inputs as they are now, which leaves the targets as the one difference.)"""
    store = ProjectStore(projects_folder)
    write_fake_chain_run(store, "p", ["1", "2"])
    assert set(preprocessing_states(store).values()) == {"current"}
    longer = trimesh.creation.box(extents=(14, 10, 10))        # the north wall grows from 10 m to 14 m long
    longer.apply_translation([20, 0, 5])
    assert upload(two_criteria_looking_at_targets, "p", "context", ("block.ply", longer.export(file_type="ply"))).status_code == 200
    with store.project_lock("p"):
        project_json = store.read_project_json("p")
        for records in project_json.criterion_records.values():
            for record in records.values():
                record.inputs_fingerprint = inputs_fingerprint(store.open("p"))
        store.write_project_json("p", project_json)
    assert preprocessing_states(store) == {"1": "out_of_date", "2": "current"}


def test_a_replaced_target_file_puts_only_the_criteria_that_look_at_it_out_of_date(two_criteria_looking_at_targets, projects_folder):
    store = ProjectStore(projects_folder)
    write_fake_chain_run(store, "p", ["1", "2"])
    add_set(two_criteria_looking_at_targets, ("roof.ply", box_bytes([0, 30, 0], extents=(6, 6, 0.1))))
    assert preprocessing_states(store) == {"1": "current", "2": "out_of_date"}


def test_a_renamed_target_puts_nothing_out_of_date_and_is_written_by_its_new_name(two_criteria_looking_at_targets, projects_folder):
    store = ProjectStore(projects_folder)
    write_fake_chain_run(store, "p", ["1", "2"])
    renamed = two_criteria_looking_at_targets.put("/api/projects/p/surface-sets/roof.ply/name", json={"name": "Garden roof"})
    assert renamed.status_code == 200, renamed.text
    assert preprocessing_states(store) == {"1": "current", "2": "current"}
    assert criterion_in_config(projects_folder, "2")["view_targets"] == [{"name": "Garden roof", "path": "inputs/test_surfaces/roof.ply"}]


# ---- Removing a set in use as a target ----

def test_removing_a_set_in_use_as_a_target_asks_first_and_then_drops_the_pick(client_with_inputs, projects_folder):
    client = client_with_inputs
    criterion_id = add_view_criterion(client)
    add_set(client, CHURCH)
    set_targets(client, criterion_id, ["church.ply"])
    asked = client.delete("/api/projects/p/inputs/test_surfaces/church.ply")
    assert asked.status_code == 422
    assert "church" in asked.json()["detail"] and "Views" in asked.json()["detail"]
    assert "church.ply" in {file["name"] for file in client.get("/api/projects/p").json()["inputs"]["test_surfaces"]}
    removed = client.delete("/api/projects/p/inputs/test_surfaces/church.ply", params={"drop_target_picks": True})
    assert removed.status_code == 200, removed.text
    assert "church.ply" not in {file["name"] for file in removed.json()["files"]}
    entry = criterion_entry(client, criterion_id)
    assert (entry["view_look_at"], entry["view_target_files"]) == ("targets", [])
    assert "view_targets" not in criterion_in_config(projects_folder, criterion_id)


def test_a_set_in_use_as_a_test_surface_is_still_refused_whatever_its_targets(client_with_inputs):
    client = client_with_inputs
    criterion_id = add_view_criterion(client)
    add_set(client, CHURCH)
    set_targets(client, criterion_id, ["church.ply"])
    client.put("/api/projects/p/criteria/1/test-surfaces/church.ply")
    refused = client.delete("/api/projects/p/inputs/test_surfaces/church.ply", params={"drop_target_picks": True})
    assert refused.status_code == 422 and "Switch it off there first" in refused.json()["detail"]
    assert criterion_entry(client, criterion_id)["view_target_files"] == ["church.ply"]


def test_inspect_checks_a_set_used_only_as_a_target_for_surfaces_facing_into_the_context(client_with_inputs):
    client = client_with_inputs
    criterion_id = add_view_criterion(client)
    add_set(client, CHURCH)
    set_targets(client, criterion_id, ["church.ply"])
    assert upload(client, "p", "context", ("block.ply", box_bytes([-25, 0, 5]))).status_code == 200    # the church's back
    checked = client.get("/api/projects/p/inspect/test_surfaces/church.ply/facing-into-mass")
    assert checked.status_code == 200, checked.text
    assert checked.json()["masses"] == ["context"] and checked.json()["surfaces"] == []


# ---- The results of a run ----

def write_target_run(store, name, criterion_id, samples):
    """A finished run of *criterion_id* as the engine writes it for a criterion looking at targets: the preprocessing and
    thresholding diagnostics' view blocks, and view_cells_open.npz of the target form with the *samples* (target, open_empty,
    open_now), each a 1 m square at x = sample number."""
    run = store.open(name) / "run" / "criteria" / criterion_id
    targets = [target for target, _empty, _now in samples]
    names = ["Church", "Roof"]
    (run / "preprocessing" / "diagnostics").mkdir(parents=True, exist_ok=True)
    (run / "preprocessing" / "diagnostics" / "diagnostic.json").write_text(json.dumps({"view": {
        "targets": names, "samples": len(samples), "spacing": 1.0, "protect_hidden_views": False, "rays_total": 30,
        "rays_dropped_by_context": 0, "weight_dropped_by_context_share": 0.0, "rays_blocked_by_targets": 0,
        "weight_blocked_by_targets_share": 0.0, "points_top_m": 2.0, "points_lowest_z": 0.0}}), encoding="utf-8")
    figures = {"view_kept": 0.5, "view_kept_start": 1.0, "points_with_view": 10, "points_without_view_left": 2}
    thresholding = {"threshold_value": 1.0, "voxels_occupied": 100, "voxels_at_start": 100, "voxels_kept": 60, "voxels_removed": 40,
                    "retention_pct": 60.0, "carve_above_extra_voxels_removed": 0, "slope_limit_extra_voxels_removed": 0,
                    "view": {**figures, "looks_at": "targets", "by_height": [],
                             "regions": [{**figures, "name": target_name} for target_name in names]}}
    (run / "thresholding" / "diagnostics").mkdir(parents=True, exist_ok=True)
    (run / "thresholding" / "diagnostics" / "diagnostic.json").write_text(json.dumps(thresholding), encoding="utf-8")
    quads = np.array([[[x, 0, 0], [x + 1, 0, 0], [x + 1, 0, 1], [x, 0, 1]] for x in range(len(samples))], dtype=float)
    np.savez_compressed(run / "thresholding" / "view_cells_open.npz", kind=np.array("targets"),
                        points=quads.mean(axis=1), normals=np.tile([0.0, -1.0, 0.0], (len(samples), 1)), quads=quads,
                        target_of_sample=np.array(targets, np.int32),
                        open_empty=np.array([empty for _target, empty, _now in samples], float),
                        open_now=np.array([now for _target, _empty, now in samples], float))
    manifest_path = run / "thresholding" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest.update(mask_path="mask.npy", scores_compared_with_cutoff_path="scores_compared_with_cutoff.npy",
                    resolved_threshold={"method": "cutoff", "value": 1.0}, score_smoothing_m=0.0, max_slope_deg=None,
                    view_cells_open_path="view_cells_open.npz")
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


@pytest.fixture
def run_looking_at_church_and_roof(client_with_inputs, projects_folder):
    client = client_with_inputs
    add_set(client, CHURCH)
    add_set(client, ROOF)
    client.put("/api/projects/p/surface-sets/church.ply/name", json={"name": "Church"})
    client.put("/api/projects/p/surface-sets/roof.ply/name", json={"name": "Roof"})
    assert client.patch("/api/projects/p/criteria/1", json={"values": {"mode": "view"}}).status_code == 200
    assert set_targets(client, "1", ["church.ply", "roof.ply"]).status_code == 200
    store = ProjectStore(projects_folder)
    write_fake_chain_run(store, "p", ["1"])
    write_target_run(store, "p", "1", [(0, 2.0, 1.0), (0, 0.0, 0.0), (1, 1.0, 1.2)])
    return client, store


def test_the_targets_of_a_run_give_one_quad_and_one_share_per_sample_named_as_now(run_looking_at_church_and_roof):
    client, store = run_looking_at_church_and_roof
    client.put("/api/projects/p/surface-sets/church.ply/name", json={"name": "St Mary"})
    reply = client.get("/api/projects/p/run/view-targets", params={"criterion": "1"})
    assert reply.status_code == 200, reply.text
    church, roof = reply.json()["targets"]
    assert (church["file"], church["name"], roof["file"], roof["name"]) == ("church.ply", "St Mary", "roof.ply", "Roof")
    assert church["quads"] == [[[0, 0, 0], [1, 0, 0], [1, 0, 1], [0, 0, 1]], [[1, 0, 0], [2, 0, 0], [2, 0, 1], [1, 0, 1]]]
    assert church["still_seen"] == [0.5, None]          # no test point sees the second sample on an empty site
    assert len(roof["quads"]) == 1 and roof["still_seen"] == [1.0]      # rounding above 1 is clipped
    assert build_view_squares(store, "p", "1") is None                     # the squares are the features' form


def test_the_summary_of_a_run_looking_at_targets_names_them_as_now(run_looking_at_church_and_roof):
    client, store = run_looking_at_church_and_roof
    client.put("/api/projects/p/surface-sets/church.ply/name", json={"name": "St Mary"})
    [criterion] = build_run_summary(store, "p").criteria
    assert criterion.carving.view.looks_at == "targets"
    assert [region.name for region in criterion.carving.view.regions] == ["St Mary", "Roof"]
    assert criterion.view_cells is None
    assert (criterion.view_targets.targets, criterion.view_targets.samples, criterion.view_targets.spacing) == (["St Mary", "Roof"], 3, 1.0)


def test_a_run_looking_at_features_has_no_targets_and_no_run_is_404(project_with_inputs):
    store, name = project_with_inputs
    with pytest.raises(Exception) as error:
        run_summary.build_view_targets(store, name)
    assert getattr(error.value, "status_code", None) == 404
    write_fake_run(store.open(name))                    # a run of another mode: its thresholding manifest names no cells file
    assert run_summary.build_view_targets(store, name) is None
    folder = store.open(name) / "run" / "criteria" / "1" / "thresholding"
    np.savez_compressed(folder / "view_cells_open.npz", kind=np.array("cells"))
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    (folder / "manifest.json").write_text(json.dumps({**manifest, "view_cells_open_path": "view_cells_open.npz"}), encoding="utf-8")
    assert run_summary.build_view_targets(store, name) is None


@pytest.mark.slow
def test_a_real_run_looking_at_a_target_gives_one_quad_and_one_share_per_sample(tmp_path):
    """The engine runs the config the service writes for a criterion looking at a target, and the route reads what it wrote."""
    from urbansolarcarver.engine_requests import handle_engine_request
    store = ProjectStore(tmp_path / "projects", device="cpu")
    new_projects.create_project(store, "p", "view")
    input_file_changes.add_input(store, "p", "max_volume", "volume.ply", box_bytes([0, 0, 5]))
    surface_sets.add_criterion_test_surface(store, "p", "1", *FACADE)
    surface_sets.add_surface_set(store, "p", *CHURCH)
    surface_sets.set_view_targets(store, "p", "1", "targets", ["church.ply"])
    worker = make_worker(store, handle_request=handle_engine_request)
    run_and_wait(worker, "p", ["thresholding"])
    assert criterion_status(store, "p")["1"] == {"preprocessing": "current", "thresholding": "current"}
    [criterion] = build_run_summary(store, "p").criteria
    [church] = run_summary.build_view_targets(store, "p", "1").targets
    assert church.file == "church.ply" and church.name == "church"
    assert len(church.quads) == len(church.still_seen) == criterion.view_targets.samples > 0
    assert all(len(quad) == 4 for quad in church.quads)
    assert all(share is None or 0.0 <= share <= 1.0 for share in church.still_seen)
