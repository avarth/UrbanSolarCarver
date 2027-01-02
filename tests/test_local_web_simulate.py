"""Running the studies of the Simulate workspace: one job at a time with the pipeline runs, results and state per study.

The engine is the real ``handle_engine_request`` with the ray tracing replaced (every test point gets 1 per direction set), so the
check samples the test surfaces, lists the geometries of the run folder and writes its files and fingerprints as it does for real.
"""
import json
import shutil
import struct
import warnings
from pathlib import Path

import numpy as np
import pytest
import trimesh

from _epw import BUNDLED_EPW
from local_web_test_support import (
    WaitsForCancel, box_bytes, build_client, change_settings, create_project_with_inputs, read_events, start_run, upload,
    wait_until_finished, write_envelope_as_exported, write_fake_chain_run, write_fake_stage_output,
)
from urbansolarcarver.envelope import solar_check
from urbansolarcarver.engine_requests import handle_engine_request
from urbansolarcarver.local_web_service import (
    criterion_changes, input_file_changes, new_projects, project_config, simulation, study_changes, surface_sets,
)
from urbansolarcarver.local_web_service.api_models import ContextBlockJson
from urbansolarcarver.local_web_service.context_block_changes import save_context_blocks
from urbansolarcarver.local_web_service.criteria import split_settings
from urbansolarcarver.local_web_service.projects import ProjectStore
from urbansolarcarver.local_web_service.run_worker import RunConflict
from urbansolarcarver.local_web_service.stage_records import stage_status_reply


@pytest.fixture(autouse=True)
def tracing_gives_ones(monkeypatch):
    """Every test point sees 1 in every column; the rest of the check runs as it does."""
    def evaluate_test_points(points, normals, directions, mesh, *, progress=None, **_keywords):
        if progress is not None:
            progress(1)
        return np.ones(len(points))
    monkeypatch.setattr(solar_check, "evaluate_test_points", evaluate_test_points)


class CheckEngine:
    """The real engine handler; keeps the requests it received."""

    def __init__(self):
        self.requests = []

    def __call__(self, request, session, context):
        self.requests.append(request)
        return handle_engine_request(request, session, context)


def plane_bytes(z=0.5, size=6.0) -> bytes:
    """A flat square test surface facing up (the test surface of add_project_with_inputs is a thin box, which the check skips)."""
    half = size / 2
    plane = trimesh.Trimesh(vertices=[[-half, -half, z], [half, -half, z], [half, half, z], [-half, half, z]], faces=[[0, 1, 2], [0, 2, 3]])
    return plane.export(file_type="ply")


def add_study(store, name, metric="sky_view", files=("plane.ply",), **values):
    study = study_changes.add_study(store, name, metric=metric)
    for file_name in files:
        surface_sets.use_study_test_surface(store, name, study.id, file_name)
    if values:
        study_changes.update_study(store, name, study.id, values=values)
    return study.id


def simulate_and_wait(worker, name="p") -> list[dict]:
    state = worker.start_simulation(name)
    return wait_until_finished(worker, state.run_id)


def state_of(store, name, study_id):
    return simulation.study_state(store, name, next(study for study in study_changes.studies(store, name) if study.id == study_id))


def write_massing_as_built(project_folder):
    """Put a real massing mesh where the fake massing stage left its empty plates.obj (the file its manifest names)."""
    massing = trimesh.creation.box(extents=(4, 4, 3))
    massing.apply_translation([0, 0, 1.5])
    massing.export(project_folder / "run" / "massing" / "plates.obj")


@pytest.fixture
def service(tmp_path):
    """A client and worker with the check engine, and a daylight project 'p' with a max volume and the test surfaces surface.ply
    (criterion 1's) and plane.ply."""
    engine = CheckEngine()
    client, worker = build_client(tmp_path / "projects", handle_request=engine)
    create_project_with_inputs(client)
    surface_sets.add_criterion_test_surface(worker.store, "p", "1", "plane.ply", plane_bytes())
    return client, worker, engine


def test_simulate_runs_every_study_that_can_run_and_names_the_ones_that_cannot(service):
    client, worker, engine = service
    store = worker.store
    ready = add_study(store, "p")
    without_files = add_study(store, "p", files=())
    reply = client.post("/api/projects/p/simulate")
    assert reply.status_code == 200, reply.text
    started = reply.json()
    assert (started["status"], started["stages"], started["criterion_stages"]) == ("started", ["simulate"], {})
    events = read_events(client, started["run_id"])
    assert events[-1] == {"type": "run_finished", "stages": ["simulate"], "files": []}
    progress = [event for event in events if event["type"] == "stage_progress"]
    assert progress and all(event["stage"] == "simulate" and event["study"] == ready for event in progress)
    assert len(engine.requests) == 1
    request = engine.requests[0]
    project_folder = store.open("p")
    assert request.out_dir == str(project_folder / "simulate" / ready)
    assert request.test_surface_path == str(project_folder / "inputs" / "joined" / f"study_surfaces_{ready}.ply")
    assert request.max_volume_path == str(project_folder / "inputs" / "joined" / "max_volume.ply")
    assert request.run_folder == str(project_folder / "run") and request.device == "cpu"
    assert request.settings["sample_spacing"] == 0.5        # half the voxel size of 1 m, as the carving samples
    studies = {study["entry"]["id"]: study for study in client.get("/api/projects/p/studies").json()["studies"]}
    assert (studies[ready]["state"], studies[ready]["reason"], studies[ready]["geometries"]) == ("current", None, ["max_volume"])
    assert (studies[without_files]["state"], studies[without_files]["reason"]) == ("refused", "Add study surfaces")
    assert studies[without_files]["geometries"] == []


def test_a_study_without_files_runs_on_the_ground_it_names(service):
    _client, worker, engine = service
    store = worker.store
    study = add_study(store, "p", files=(), surfaces_from=["ground"])
    assert state_of(store, "p", study) == ("not_run", None)
    assert simulate_and_wait(worker)[-1]["type"] == "run_finished"
    assert engine.requests[-1].test_surface_path is None and engine.requests[-1].settings["surfaces_from"] == ["ground"]
    assert state_of(store, "p", study) == ("current", None)
    summary = json.loads((store.open("p") / "simulate" / study / "check_summary.json").read_text(encoding="utf-8"))
    assert summary["surfaces_from"] == ["ground"] and summary["point_count"] > 0


def test_a_study_that_samples_the_surroundings_waits_for_their_file(service):
    _client, worker, _engine = service
    store = worker.store
    on_context = add_study(store, "p", files=(), surfaces_from=["context"])
    assert state_of(store, "p", on_context) == ("refused", "Add context")
    input_file_changes.add_input(store, "p", "context", "context.ply", box_bytes([30, 0, 5]))
    assert state_of(store, "p", on_context) == ("not_run", None)


def test_the_ground_of_a_study_follows_a_terrain_once_the_project_has_one(service):
    _client, worker, _engine = service
    store = worker.store
    on_ground, on_files = add_study(store, "p", files=(), surfaces_from=["ground"]), add_study(store, "p")

    def result():
        assert simulate_and_wait(worker)[-1]["type"] == "run_finished"
        assert state_of(store, "p", on_ground) == state_of(store, "p", on_files) == ("current", None)
        data = simulation.study_values(store.open("p") / "simulate" / on_ground)
        return json.loads(data[4:4 + struct.unpack("<I", data[:4])[0]])["ground_on_terrain"]

    assert result() is False
    input_file_changes.add_input(store, "p", "terrain", "terrain.ply", box_bytes([0, 0, -1], extents=(80, 80, 0.5)))
    assert state_of(store, "p", on_ground) == ("out_of_date", None)
    assert result() is True
    summary_path = store.open("p") / "simulate" / on_ground / "check_summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    del summary["fingerprints"]["ground_on"]            # a flat disc measured with a terrain, by an earlier version
    summary_path.write_text(json.dumps(summary), encoding="utf-8")
    assert state_of(store, "p", on_ground) == ("out_of_date", None)


def test_the_steep_share_before_a_run_is_read_from_the_terrain_within_the_circle(service):
    _client, worker, _engine = service
    store = worker.store
    study = study_changes.add_study(store, "p", view_from="surfaces").id
    study_changes.update_study(store, "p", study, values={"surfaces_from": ["ground"], "viewpoint": "standing"})
    entry = lambda: next(each for each in study_changes.studies(store, "p") if each.id == study)
    assert simulation.steep_share(store, "p", entry()) == 0.0
    x, y, radius = simulation.scene_circle(store, "p")
    # Level west of the middle of the circle and a bank of 45 degrees east of it, far past the circle to both sides
    far = 100.0 * radius
    bank = trimesh.Trimesh(vertices=[[x - far, y - far, 0], [x, y - far, 0], [x, y + far, 0], [x - far, y + far, 0], [x + 1.5 * far, y - far, 1.5 * far], [x + 1.5 * far, y + far, 1.5 * far]],
                           faces=[[0, 1, 2], [0, 2, 3], [1, 4, 5], [1, 5, 2]])
    input_file_changes.add_input(store, "p", "terrain", "terrain.ply", bank.export(file_type="ply"))
    assert simulation.steep_share(store, "p", entry()) == pytest.approx(0.5, abs=1e-3)


def test_choosing_or_dropping_a_source_makes_a_current_study_out_of_date(service):
    _client, worker, _engine = service
    store = worker.store
    study = add_study(store, "p")
    for sources in (["ground"], []):
        assert simulate_and_wait(worker)[-1]["type"] == "run_finished"
        assert state_of(store, "p", study) == ("current", None)
        study_changes.update_study(store, "p", study, values={"surfaces_from": sources})
        assert state_of(store, "p", study) == ("out_of_date", None), sources


def test_a_study_on_a_geometry_carve_has_not_built_waits_for_it_and_the_others_still_run(service):
    _client, worker, engine = service
    store = worker.store
    on_envelope = add_study(store, "p", geometry="envelope")
    on_massing = add_study(store, "p", geometry="massing")
    on_max_volume = add_study(store, "p")
    assert state_of(store, "p", on_envelope) == ("refused", "Build the envelope first, in Envelope")
    assert state_of(store, "p", on_massing) == ("refused", "Build the massing in Develop")
    assert simulate_and_wait(worker)[-1]["type"] == "run_finished"
    assert [request.out_dir.rsplit("\\", 1)[-1].rsplit("/", 1)[-1] for request in engine.requests] == [on_max_volume]


def test_a_study_on_the_base_volume_waits_for_a_base_height_and_hands_its_file_to_the_engine(service):
    client, worker, engine = service
    store = worker.store
    study = add_study(store, "p", geometry="base_volume")
    assert state_of(store, "p", study) == ("refused", "Set a base height in Project settings")
    reply = client.put("/api/projects/p/heights", json={"max": {"for_all_sites": False}, "base": {"for_all_sites": True, "value": 2}})
    assert reply.status_code == 200, reply.text
    assert state_of(store, "p", study) == ("not_run", None)
    assert simulate_and_wait(worker)[-1]["type"] == "run_finished"
    assert engine.requests[-1].base_volume_path.replace("\\", "/").endswith("inputs/joined/base_volume.ply")
    assert state_of(store, "p", study) == ("current", None)
    client.put("/api/projects/p/heights", json={"max": {"for_all_sites": False}, "base": {"for_all_sites": True, "value": 3}})
    assert state_of(store, "p", study) == ("out_of_date", None)


def test_a_study_of_its_geometrys_faces_alone_runs_and_counts_them(service):
    _client, worker, engine = service
    store = worker.store
    study = add_study(store, "p", files=(), sample_geometry=True)
    assert state_of(store, "p", study) == ("not_run", None)
    assert simulate_and_wait(worker)[-1]["type"] == "run_finished"
    assert engine.requests[-1].test_surface_path is None and engine.requests[-1].settings["sample_geometry"] is True
    summary = json.loads((store.open("p") / "simulate" / study / "check_summary.json").read_text(encoding="utf-8"))
    assert summary["geometry_point_count"] == summary["point_count"] > 0
    assert state_of(store, "p", study) == ("current", None)
    # Nothing on the plot has no faces to sample.
    study_changes.update_study(store, "p", study, values={"geometry": "none"})
    assert state_of(store, "p", study) == ("refused", "Add study surfaces")


def test_a_study_follows_the_carvings_spacing_until_it_has_its_own(service):
    _client, worker, _engine = service
    store = worker.store
    following = add_study(store, "p")
    own = add_study(store, "p", sample_spacing=2.0)
    assert simulation.study_settings(store, "p", study_changes.studies(store, "p")[1]).sample_spacing == 2.0
    assert simulate_and_wait(worker)[-1]["type"] == "run_finished"
    project_config.write_shared_settings(store, "p", {"voxel_size": 2.0})
    assert state_of(store, "p", following) == ("out_of_date", None)
    assert state_of(store, "p", own) == ("current", None)


def test_a_study_on_the_maximum_volume_stays_current_when_the_envelope_is_rebuilt(service):
    _client, worker, _engine = service
    store = worker.store
    project_folder = store.open("p")
    write_fake_chain_run(store, "p", ["1"])
    write_envelope_as_exported(project_folder)
    study = add_study(store, "p")
    assert simulate_and_wait(worker)[-1]["type"] == "run_finished"
    write_envelope_as_exported(project_folder, extents=(7, 7, 5))
    assert state_of(store, "p", study) == ("current", None)


@pytest.mark.parametrize("extension", [".ply", ".glb"])
def test_a_test_surface_file_counts_in_the_bounds_as_the_view_draws_it(tmp_path, extension):
    from local_web_test_support import box_bytes
    from urbansolarcarver.geometry.io import save_mesh
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    input_file_changes.add_input(store, "p", "max_volume", "a.ply", box_bytes([0, 0, 5]))
    tower = trimesh.creation.box(extents=(2.0, 3.0, 30.0))
    tower.apply_translation((0.0, 60.0, 15.0))
    save_mesh(tower, str(tmp_path / f"tower{extension}"))           # a GLB is written Y-up, and the view turns it back
    surface_sets.add_criterion_test_surface(store, "p", "1", f"tower{extension}", (tmp_path / f"tower{extension}").read_bytes())
    np.testing.assert_allclose(simulation.input_bounds(store, "p"), [[-5.0, -5.0, 0.0], [5.0, 61.5, 30.0]], atol=1e-4)


def test_the_ground_disc_is_the_compass_ring_and_a_wider_ring_makes_ground_studies_out_of_date(service):
    _client, worker, engine = service
    store = worker.store
    on_ground = add_study(store, "p", surfaces_from=["ground"])
    on_files = add_study(store, "p")
    assert simulate_and_wait(worker)[-1]["type"] == "run_finished"
    centre_x, centre_y, radius = simulation.scene_circle(store, "p")
    # The app's rule (viewer/sky_dome.ts, sceneHemisphere) on the bounds of the maximum volume and the test surface files.
    bounds = np.array(simulation.input_bounds(store, "p"))
    (x0, y0, z0), (x1, y1, z1) = bounds
    assert (centre_x, centre_y) == pytest.approx(((x0 + x1) / 2, (y0 + y1) / 2))
    assert radius == pytest.approx(max(0.75 * max(x1 - x0, y1 - y0), z1 - z0))
    request = next(request for request in engine.requests if request.out_dir.endswith(on_ground))
    assert request.ground_disc == pytest.approx((centre_x, centre_y, radius))
    assert next(request for request in engine.requests if request.out_dir.endswith(on_files)).ground_disc is None
    surface_sets.add_criterion_test_surface(store, "p", "1", "far.ply", plane_bytes(z=0.5, size=200.0))   # the ring grows
    assert simulation.scene_circle(store, "p")[2] > radius
    assert state_of(store, "p", on_ground) == ("out_of_date", None)
    assert state_of(store, "p", on_files) == ("current", None)


def test_the_scene_circle_reads_the_files_once_while_they_are_unchanged(service, monkeypatch):
    _client, worker, _engine = service
    store = worker.store
    loads = []
    real_load = trimesh.load
    monkeypatch.setattr(trimesh, "load", lambda *args, **kwargs: loads.append(args[0]) or real_load(*args, **kwargs))
    first = simulation.scene_circle(store, "p")
    read = len(loads)
    assert read > 0 and simulation.scene_circle(store, "p") == first and len(loads) == read     # the list asks again and again
    surface_sets.add_criterion_test_surface(store, "p", "1", "far.ply", plane_bytes(z=0.5, size=200.0))
    assert simulation.scene_circle(store, "p")[2] > first[2] and len(loads) > read                 # a new file is read


def test_scene_circle_follows_the_rings_rule_on_known_bounds(monkeypatch):
    # A maximum volume 30 x 50 x 20 m from the origin and a test surface reaching x = 60: bounds x 0..60, y 0..50, z 0..20.
    monkeypatch.setattr(simulation, "input_bounds", lambda _store, _name: [[0.0, 0.0, 0.0], [60.0, 50.0, 20.0]])
    assert simulation.scene_circle(None, "p") == pytest.approx((30.0, 25.0, 45.0))
    monkeypatch.setattr(simulation, "input_bounds", lambda _store, _name: [[0.0, 0.0, 0.0], [10.0, 10.0, 40.0]])
    assert simulation.scene_circle(None, "p") == pytest.approx((5.0, 5.0, 40.0))      # at least the height
    monkeypatch.setattr(simulation, "input_bounds", lambda _store, _name: None)
    assert simulation.scene_circle(None, "p") is None


def test_a_study_whose_metric_needs_the_missing_weather_file_is_refused(service):
    _client, worker, _engine = service
    store = worker.store
    solar_energy = add_study(store, "p", metric="solar_energy")
    assert state_of(store, "p", solar_energy) == ("refused", "Add a weather file")
    input_file_changes.add_input(store, "p", "weather", "golden.epw", BUNDLED_EPW.read_bytes())
    assert state_of(store, "p", solar_energy) == ("not_run", None)


def test_a_sun_hours_study_with_neither_a_location_nor_a_weather_file_asks_for_the_location(service):
    _client, worker, _engine = service
    store = worker.store
    sun_hours = add_study(store, "p", metric="sun_hours")
    assert state_of(store, "p", sun_hours) == ("refused", "Set the location in Inputs")
    input_file_changes.add_input(store, "p", "weather", "golden.epw", BUNDLED_EPW.read_bytes())
    assert state_of(store, "p", sun_hours) == ("not_run", None)


def test_a_study_the_engine_refuses_stays_refused_until_its_inputs_change_and_the_others_still_run(service):
    client, worker, _engine = service
    store = worker.store
    surface_sets.add_criterion_test_surface(store, "p", "1", "small.ply", plane_bytes(size=2.0))
    large, small = add_study(store, "p"), add_study(store, "p", files=("small.ply",))
    project_config.write_shared_settings(store, "p", {"max_study_points": 50})     # the 6 m plane has 144 points at 0.5 m, the 2 m plane 16
    events = simulate_and_wait(worker)
    assert events[-1]["type"] == "run_finished"
    issues = [event for event in events if event["type"] == "issue"]
    assert [(issue["stage"], issue["study"], issue["code"]) for issue in issues] == [("simulate", large, "InputError")]
    assert issues[0]["values"] == {}
    state, reason = state_of(store, "p", large)
    assert state == "refused" and reason == issues[0]["message"] and "A spacing of" in reason
    assert state_of(store, "p", small) == ("current", None)
    listed = {study["entry"]["id"]: study for study in client.get("/api/projects/p/studies").json()["studies"]}
    assert (listed[large]["state"], listed[large]["reason"]) == ("refused", reason)
    assert simulation.study_state(ProjectStore(store.projects_folder), "p", study_changes.studies(store, "p")[0]) == ("refused", reason)  # read from disk

    project_config.write_shared_settings(store, "p", {"voxel_size": 2.0})     # a spacing of 1 m: 36 points
    assert state_of(store, "p", large) == ("not_run", None)
    assert state_of(store, "p", small) == ("out_of_date", None)
    assert simulate_and_wait(worker)[-1]["type"] == "run_finished"
    assert state_of(store, "p", large) == ("current", None)
    assert not (store.open("p") / "simulate" / large / "refusal.json").exists()


def test_a_higher_point_limit_lifts_a_refusal_and_leaves_the_results_current(service):
    _client, worker, _engine = service
    store = worker.store
    surface_sets.add_criterion_test_surface(store, "p", "1", "small.ply", plane_bytes(size=2.0))
    large, small = add_study(store, "p"), add_study(store, "p", files=("small.ply",))
    project_config.write_shared_settings(store, "p", {"max_study_points": 50})
    simulate_and_wait(worker)
    assert state_of(store, "p", large)[0] == "refused" and state_of(store, "p", small) == ("current", None)
    project_config.write_shared_settings(store, "p", {"max_study_points": 1000})
    assert state_of(store, "p", large) == ("not_run", None) and state_of(store, "p", small) == ("current", None)
    simulate_and_wait(worker)
    assert state_of(store, "p", large) == ("current", None)


def test_a_refusal_from_before_the_limit_was_a_setting_does_not_hold(service):
    _client, worker, _engine = service
    store = worker.store
    study = add_study(store, "p")
    project_config.write_shared_settings(store, "p", {"max_study_points": 50})
    simulate_and_wait(worker)
    refusal_path = store.open("p") / "simulate" / study / "refusal.json"
    refusal = json.loads(refusal_path.read_text(encoding="utf-8"))
    del refusal["inputs"]["max_study_points"]
    refusal_path.write_text(json.dumps(refusal), encoding="utf-8")
    assert state_of(store, "p", study) == ("not_run", None)


def test_deleting_a_refused_study_removes_its_refusal(service):
    _client, worker, _engine = service
    store = worker.store
    study = add_study(store, "p")
    project_config.write_shared_settings(store, "p", {"max_study_points": 50})
    simulate_and_wait(worker)
    assert (store.open("p") / "simulate" / study / "refusal.json").is_file()
    study_changes.delete_study(store, "p", study)
    assert not (store.open("p") / "simulate" / study).exists()


def test_a_moved_project_keeps_its_weather_study_current(service):
    _client, worker, _engine = service
    store = worker.store
    input_file_changes.add_input(store, "p", "weather", "golden.epw", BUNDLED_EPW.read_bytes())
    study = add_study(store, "p", metric="sun_hours")
    simulate_and_wait(worker)
    assert state_of(store, "p", study) == ("current", None)
    store.rename_project("p", "moved")
    assert state_of(store, "moved", study) == ("current", None)


def test_the_rays_per_patch_do_not_depend_on_the_first_criterions_mode(service):
    """The angle rule traces no sky patch, so its settings hold no rays per patch: a study still takes the project's."""
    _client, worker, _engine = service
    store = worker.store
    study = study_changes.add_study(store, "p", metric="sky_view")
    project_config.write_shared_settings(store, "p", {**split_settings(project_config.read_settings(store, "p", "1"))[0], "rays_per_patch": 9})
    angle_rule = criterion_changes.add_criterion(store, "p", "tilted_plane")
    criterion_changes.reorder_criteria(store, "p", [angle_rule.id, "1"])
    assert simulation.study_settings(store, "p", study).rays_per_patch == 9


def test_the_rays_per_patch_are_the_projects_shared_setting(service):
    _client, worker, _engine = service
    store = worker.store
    study = study_changes.add_study(store, "p", metric="sky_view")
    assert simulation.study_settings(store, "p", study).rays_per_patch == 4        # the default
    project_config.write_shared_settings(store, "p", {**split_settings(project_config.read_settings(store, "p", "1"))[0], "rays_per_patch": 9})
    settings = simulation.study_settings(store, "p", study)
    assert settings.rays_per_patch == 9 and settings.min_altitude == 5.0
    with store.project_lock("p"):
        project_json = store.read_project_json("p")
        project_json.criteria = []
        store.write_project_json("p", project_json)
    assert simulation.study_settings(store, "p", study).rays_per_patch == 9        # no criterion: still the project's


def test_a_study_takes_its_time_basis_from_its_own_settings(service):
    _client, worker, _engine = service
    store = worker.store
    input_file_changes.add_input(store, "p", "weather", "golden.epw", BUNDLED_EPW.read_bytes())
    study = study_changes.add_study(store, "p", metric="sun_hours")
    assert simulation.study_settings(store, "p", study).time_basis == "standard"
    study_changes.update_study(store, "p", study.id, values={"time_basis": "solar"})
    assert simulation.study_settings(store, "p", study_changes.studies(store, "p")[0]).time_basis == "solar"
    with store.project_lock("p"):       # as a study stored before time_basis was a study setting
        project_json = store.read_project_json("p")
        project_json.studies[0].settings.pop("time_basis")
        store.write_project_json("p", project_json)
    assert simulation.study_settings(store, "p", study_changes.studies(store, "p")[0]).time_basis == "standard"


def test_an_unreadable_envelope_manifest_leaves_the_envelope_out_with_an_issue(service):
    _client, worker, _engine = service
    store = worker.store
    project_folder = store.open("p")
    write_fake_chain_run(store, "p", ["1"])
    write_envelope_as_exported(project_folder)
    shutil.rmtree(project_folder / "run" / "massing")
    manifest_path = project_folder / "run" / "exporting" / "manifest.json"
    manifest_path.write_text("{not json", encoding="utf-8")
    on_envelope = add_study(store, "p", geometry="envelope")
    on_max_volume = add_study(store, "p")
    with warnings.catch_warnings():
        warnings.simplefilter("error")      # the state of a study reports nothing and raises nothing
        assert state_of(store, "p", on_envelope) == ("refused", simulation.BUILD_ENVELOPE)
    events = simulate_and_wait(worker)
    assert events[-1]["type"] == "run_finished"
    # The study on the maximum volume does not read the envelope's manifest, so nothing is reported about it.
    assert not [event for event in events if event["type"] == "issue"]
    assert simulation.result_geometries(store, "p", on_max_volume) == ["max_volume"]
    assert state_of(store, "p", on_max_volume) == ("current", None)


def test_a_result_traced_with_the_voxel_size_its_manifests_record_stays_current(service):
    _client, worker, _engine = service
    store = worker.store
    project_folder = store.open("p")
    run_folder = project_folder / "run"
    write_fake_chain_run(store, "p", ["1"])
    write_envelope_as_exported(project_folder)
    shutil.rmtree(run_folder / "massing")
    exporting_path = run_folder / "exporting" / "manifest.json"
    exporting = json.loads(exporting_path.read_text(encoding="utf-8"))
    upstream = exporting["upstream_run_id"]
    exporting_path.write_text(json.dumps({**exporting, "upstream_manifest": "../thresholding/manifest.json"}), encoding="utf-8")
    (run_folder / "thresholding").mkdir()      # the single-run layout, whose preprocessing records a voxel size of 2 m
    (run_folder / "thresholding" / "manifest.json").write_text(json.dumps({"run_id": upstream, "upstream_run_id": "pre", "upstream_manifest": "../preprocessing/manifest.json"}), encoding="utf-8")
    (run_folder / "preprocessing").mkdir()
    (run_folder / "preprocessing" / "manifest.json").write_text(json.dumps({"run_id": "pre", "voxel_size": 2.0}), encoding="utf-8")
    study = add_study(store, "p", geometry="envelope")
    simulate_and_wait(worker)
    summary = json.loads((project_folder / "simulate" / study / "check_summary.json").read_text(encoding="utf-8"))
    assert summary["columns"]["envelope"]["surface_tolerance_m"] == 2.0 and simulation.tracing_voxel_size(store, "p") == 1.0
    assert state_of(store, "p", study) == ("current", None)


def test_simulate_is_refused_while_a_pipeline_run_is_active_and_the_reverse(tmp_path):
    handler = WaitsForCancel()
    client, worker = build_client(tmp_path / "projects", handle_request=handler)
    create_project_with_inputs(client)
    create_project_with_inputs(client, "q")
    add_study(worker.store, "p", files=("surface.ply",))
    add_study(worker.store, "q", files=("surface.ply",))
    run_id = start_run(client)["run_id"]
    assert handler.started.wait(10)
    assert client.post("/api/projects/p/simulate").status_code == 409
    assert client.post("/api/projects/q/simulate").status_code == 409      # one job at a time, whatever the project
    worker.cancel(run_id)
    wait_until_finished(worker, run_id)

    handler.started.clear()
    simulation_reply = client.post("/api/projects/p/simulate")
    assert simulation_reply.status_code == 200, simulation_reply.text
    assert handler.started.wait(10)
    for project in ("p", "q"):
        refused = client.post(f"/api/projects/{project}/runs", json={"produce": ["exporting"]})
        assert refused.status_code == 409 and "'p'" in refused.json()["detail"]
    with pytest.raises(RunConflict):
        worker.start_simulation("q")
    simulation_id = simulation_reply.json()["run_id"]
    worker.cancel(simulation_id)
    wait_until_finished(worker, simulation_id)


def test_edits_are_refused_during_a_simulation(tmp_path):
    handler = WaitsForCancel()
    client, worker = build_client(tmp_path / "projects", handle_request=handler)
    create_project_with_inputs(client)
    study = add_study(worker.store, "p", files=("surface.ply",))
    run_id = client.post("/api/projects/p/simulate").json()["run_id"]
    assert handler.started.wait(10)
    assert client.patch(f"/api/projects/p/studies/{study}", json={"name": "Roofs"}).status_code == 409
    assert client.patch("/api/projects/p/criteria/1", json={"name": "Courtyard"}).status_code == 409
    assert upload(client, "p", "context", ("context.ply", box_bytes([30, 0, 5]))).status_code == 409
    assert client.get("/api/projects/p/studies").status_code == 200        # reading goes on
    worker.cancel(run_id)
    wait_until_finished(worker, run_id)
    assert client.patch(f"/api/projects/p/studies/{study}", json={"name": "Roofs"}).status_code == 200


def test_a_simulation_leaves_stage_records_and_inputs_revision_alone(service):
    _client, worker, _engine = service
    store = worker.store
    write_fake_chain_run(store, "p", ["1"])
    write_envelope_as_exported(store.open("p"))
    add_study(store, "p")
    project_json_before = store.read_project_json("p")
    config_before = (store.open("p") / "config.yaml").read_text(encoding="utf-8")
    status_before = stage_status_reply(store, "p")
    assert simulate_and_wait(worker)[-1]["type"] == "run_finished"
    project_json_after = store.read_project_json("p")
    assert project_json_after.stage_records == project_json_before.stage_records
    assert project_json_after.criterion_records == project_json_before.criterion_records
    assert project_json_after.inputs_revision == project_json_before.inputs_revision
    assert (store.open("p") / "config.yaml").read_text(encoding="utf-8") == config_before
    assert stage_status_reply(store, "p") == status_before


@pytest.mark.slow
def test_a_study_is_out_of_date_after_its_settings_its_files_the_weather_the_context_or_a_rebuilt_envelope_change(service):
    _client, worker, _engine = service
    store = worker.store
    project_folder = store.open("p")
    input_file_changes.add_input(store, "p", "weather", "golden.epw", BUNDLED_EPW.read_bytes())
    surface_sets.add_criterion_test_surface(store, "p", "1", "roof.ply", plane_bytes(z=3.0, size=4.0))
    write_fake_chain_run(store, "p", ["1"])
    write_envelope_as_exported(project_folder)
    write_massing_as_built(project_folder)
    study = add_study(store, "p", metric="sun_hours", geometry="envelope")
    on_massing = add_study(store, "p", metric="sun_hours", geometry="massing")
    assert state_of(store, "p", study) == ("not_run", None)

    def current_after_a_run():
        assert simulate_and_wait(worker)[-1]["type"] == "run_finished"
        assert state_of(store, "p", study) == ("current", None)

    def changes_make_it_out_of_date(change):
        current_after_a_run()
        change()
        assert state_of(store, "p", study) == ("out_of_date", None), change.__name__

    def its_settings():
        study_changes.update_study(store, "p", study, values={"end_hour": 13})

    def a_shared_setting():
        project_config.write_shared_settings(store, "p", {"north_deg": 20.0})

    def its_files():
        surface_sets.use_study_test_surface(store, "p", study, "roof.ply")

    def the_weather():
        # another comment line: other bytes, the same location and hours
        other = BUNDLED_EPW.read_bytes().replace(b"COMMENTS 2, -- Ground temps", b"COMMENTS 2, -- Ground temperatures", 1)
        input_file_changes.add_input(store, "p", "weather", "golden.epw", other)

    def the_context():
        input_file_changes.add_input(store, "p", "context", "context.ply", box_bytes([30, 0, 5]))

    def the_terrain():
        input_file_changes.add_input(store, "p", "terrain", "terrain.ply", box_bytes([0, 0, -1], extents=(80, 80, 0.5)))

    def the_max_volume():
        input_file_changes.add_input(store, "p", "max_volume", "volume.ply", box_bytes([0, 0, 6]))

    def a_rebuilt_envelope():
        write_envelope_as_exported(project_folder, extents=(7, 7, 5))

    def the_voxel_size_the_envelope_was_built_with():
        with store.project_lock("p"):
            project_json = store.read_project_json("p")
            project_json.stage_records["exporting"].config["voxel_size"] = 2.0
            store.write_project_json("p", project_json)

    for change in (its_settings, a_shared_setting, its_files, the_weather, the_context, the_terrain, the_max_volume,
                   a_rebuilt_envelope, the_voxel_size_the_envelope_was_built_with):
        changes_make_it_out_of_date(change)
    current_after_a_run()
    input_file_changes.add_input(store, "p", "weather", "golden.epw", (project_folder / "inputs" / "weather.epw").read_bytes())    # the same bytes again
    assert state_of(store, "p", study) == ("current", None)
    assert state_of(store, "p", on_massing) == ("current", None)
    shutil.rmtree(project_folder / "run" / "massing")                 # the massing removed: its study waits for it
    assert state_of(store, "p", on_massing) == ("refused", simulation.BUILD_MASSING)
    assert state_of(store, "p", study) == ("current", None)           # the envelope's study does not trace the massing
    write_fake_stage_output(project_folder / "run", "massing")       # the massing built again, the same
    write_massing_as_built(project_folder)
    assert state_of(store, "p", on_massing) == ("current", None)
    taller = trimesh.creation.box(extents=(4, 4, 6))                  # and built again, another
    taller.apply_translation([0, 0, 3])
    taller.export(project_folder / "run" / "massing" / "plates.obj")
    assert state_of(store, "p", on_massing) == ("out_of_date", None)


BLOCK = ContextBlockJson(name="Block 1", points=[[100, 100, 0], [110, 100, 0], [110, 110, 0], [100, 110, 0]], height=12.0)


def run_a_study_with_surroundings(worker) -> str:
    """A sky view study of a project with a context file, run: current."""
    input_file_changes.add_input(worker.store, "p", "context", "town.ply", box_bytes([20, 0, 5]))
    study = add_study(worker.store, "p", metric="sky_view")
    assert simulate_and_wait(worker)[-1]["type"] == "run_finished"
    assert state_of(worker.store, "p", study) == ("current", None)
    return study


def test_a_drawn_block_undone_leaves_a_study_current(service):
    # Undo saves the blocks as they were: the joined context is written again with the bytes the study read, at a new time
    _client, worker, _engine = service
    study = run_a_study_with_surroundings(worker)
    save_context_blocks(worker.store, "p", [BLOCK])
    assert state_of(worker.store, "p", study) == ("out_of_date", None)
    save_context_blocks(worker.store, "p", [])
    assert state_of(worker.store, "p", study) == ("current", None)


def test_a_context_file_added_and_removed_again_leaves_a_study_current(service):
    _client, worker, _engine = service
    study = run_a_study_with_surroundings(worker)
    input_file_changes.add_input(worker.store, "p", "context", "second.ply", box_bytes([40, 0, 5]))
    assert state_of(worker.store, "p", study) == ("out_of_date", None)
    input_file_changes.remove_input(worker.store, "p", "context", "second.ply")
    assert state_of(worker.store, "p", study) == ("current", None)


def test_a_result_without_the_record_of_its_inputs_content_is_dated_by_the_files_size_and_time(service):
    # A result computed before the service kept that record: a file written again is a change, as it was then
    _client, worker, _engine = service
    study = run_a_study_with_surroundings(worker)
    (worker.store.open("p") / "simulate" / study / simulation.INPUTS_BY_CONTENT_FILE).unlink()
    assert state_of(worker.store, "p", study) == ("current", None)
    save_context_blocks(worker.store, "p", [BLOCK])
    save_context_blocks(worker.store, "p", [])
    assert state_of(worker.store, "p", study) == ("out_of_date", None)


def test_the_record_of_an_earlier_result_is_not_read_with_a_later_summary(service):
    # The record is read only with the summary it was written beside: another summary falls back to the size and time
    _client, worker, _engine = service
    study = run_a_study_with_surroundings(worker)
    record_path = worker.store.open("p") / "simulate" / study / simulation.INPUTS_BY_CONTENT_FILE
    record = json.loads(record_path.read_text(encoding="utf-8"))
    record["summary_inputs"]["settings_digest"] = "another run"
    record_path.write_text(json.dumps(record), encoding="utf-8")
    assert state_of(worker.store, "p", study) == ("current", None)
    save_context_blocks(worker.store, "p", [BLOCK])
    save_context_blocks(worker.store, "p", [])
    assert state_of(worker.store, "p", study) == ("out_of_date", None)


def test_an_envelope_out_of_date_in_design_is_still_traced(service):
    client, worker, engine = service
    store = worker.store
    project_folder = store.open("p")
    write_fake_chain_run(store, "p", ["1"])
    write_envelope_as_exported(project_folder)
    shutil.rmtree(project_folder / "run" / "massing")
    change_settings(store, "p", performance_kept=0.3)
    assert stage_status_reply(store, "p").stages["exporting"] != "current"
    study = add_study(store, "p", geometry="envelope")
    assert simulate_and_wait(worker)[-1]["type"] == "run_finished"
    assert engine.requests[-1].run_folder == str(project_folder / "run")
    listed = client.get("/api/projects/p/studies").json()["studies"]
    assert listed[0]["entry"]["id"] == study and listed[0]["geometries"] == ["envelope"]
    summary = json.loads((project_folder / "simulate" / study / "check_summary.json").read_text(encoding="utf-8"))
    assert summary["columns"]["envelope"]["surface_tolerance_m"] == 1.0


def test_values_route_packs_the_header_quads_and_columns(service):
    client, worker, _engine = service
    store = worker.store
    study = add_study(store, "p")
    not_run = add_study(store, "p", files=())
    assert client.get(f"/api/projects/p/studies/{study}/values").status_code == 404
    simulate_and_wait(worker)
    reply = client.get(f"/api/projects/p/studies/{study}/values")
    assert reply.status_code == 200 and reply.headers["content-type"] == "application/octet-stream"
    data = reply.content
    (header_length,) = struct.unpack_from("<I", data, 0)
    assert header_length % 4 == 0
    header = json.loads(data[4:4 + header_length])
    stored = solar_check.load_solar_check(store.open("p") / "simulate" / study)
    point_count = len(stored.points.points)
    assert header["point_count"] == point_count and header["columns"] == ["open", "max_volume"]
    assert header["geometry_point_count"] == 0 and header["geometry"] == "max_volume" and header["sun_day_step"] == 1
    assert header["unit"] == "%" and np.allclose(header["frame"], stored.points.points.min(axis=0), atol=1e-4)
    offset = 4 + header_length
    quads = np.frombuffer(data, "<f4", point_count * 12, offset).reshape(point_count, 4, 3)
    assert np.allclose(quads + np.asarray(header["frame"]), stored.points.quads, atol=1e-3)
    offset += quads.nbytes
    for column in header["columns"]:
        values = np.frombuffer(data, "<f4", point_count, offset)
        assert np.array_equal(values, stored.values[column].astype("<f4"))
        offset += values.nbytes
    assert header["covered"] is True
    assert not {"left_out", "view_from", "below_horizon_open", "features"} & set(header)        # a view study's alone
    assert np.array_equal(np.frombuffer(data, np.uint8, point_count, offset), stored.covered.astype(np.uint8))
    assert offset + point_count == len(data)
    assert client.get(f"/api/projects/p/studies/{not_run}/values").status_code == 404
    assert client.get("/api/projects/p/studies/99/values").status_code == 404


def test_the_values_reply_of_a_view_study_carries_the_points_left_out_and_the_features(tmp_path):
    from _geometry import box_between
    from urbansolarcarver.settings.check_settings import build_check_settings
    from urbansolarcarver.geometry.io import save_mesh
    save_mesh(box_between([0, 0, 0], [10, 10, 10]), str(tmp_path / "max_volume.ply"))
    settings = build_check_settings({"metric": "view_features", "view_from": "building", "sample_geometry": True, "sample_spacing": 2.0,
                                     "rays_per_patch": 4, "view_regions": [{"name": "Sea", "outline": [[80, -2], [100, -2], [100, 2], [80, 2]]}]})
    result = solar_check.simulate_study(None, tmp_path / "max_volume.ply", settings, out_dir=tmp_path / "study", device="cpu")
    data = simulation.study_values(tmp_path / "study")
    (header_length,) = struct.unpack_from("<I", data, 0)
    header = json.loads(data[4:4 + header_length])
    count = header["point_count"]
    assert (header["left_out"], header["view_from"], header["below_horizon_open"], header["on_neighbors"]) == (True, "building", False, False)
    assert header["features"] == result.summary["features"] and header["columns"] == ["max_volume"]
    assert len(data) == 4 + header_length + count * (48 + 4 + 4 + 1 + 1 + 1)    # corners, one column from each viewpoint, covered, left out, steep
    assert header["standing"] is True and header["method"] == result.summary["method"] and header["unsupported_slope_count"] == {"suitable": 0, "all": 0}
    standing = np.frombuffer(data, "<f4", count, 4 + header_length + count * 52)
    assert np.array_equal(standing, result.standing_values["max_volume"].astype("<f4"))
    assert np.array_equal(np.frombuffer(data, np.uint8, count, len(data) - count), result.steep.astype(np.uint8))
    marks = np.frombuffer(data, np.uint8, count, len(data) - 2 * count)
    assert np.array_equal(marks, result.left_out) and set(marks) == {0, 2}


def test_values_route_leaves_the_patches_out_when_the_page_already_holds_their_points_key(service):
    client, worker, _engine = service
    study = add_study(worker.store, "p")
    simulate_and_wait(worker)
    full = client.get(f"/api/projects/p/studies/{study}/values").content
    (header_length,) = struct.unpack_from("<I", full, 0)
    header = json.loads(full[4:4 + header_length])
    assert header["quads"] is True and isinstance(header["points_key"], str) and header["points_key"]
    count, columns = header["point_count"], header["columns"]
    lean = client.get(f"/api/projects/p/studies/{study}/values", params={"points_key": header["points_key"]}).content
    (lean_length,) = struct.unpack_from("<I", lean, 0)
    lean_header = json.loads(lean[4:4 + lean_length])
    assert lean_header["quads"] is False and lean_header["points_key"] == header["points_key"]
    assert len(lean) == 4 + lean_length + len(columns) * count * 4 + count          # the values and the covered marks only
    assert lean[4 + lean_length:] == full[4 + header_length + count * 48:]           # the same values as the full reply
    stale = client.get(f"/api/projects/p/studies/{study}/values", params={"points_key": "an older key"}).content
    assert len(stale) == len(full)


def test_sky_patches_route_gives_each_patch_its_value_null_for_a_result_without_them_and_404_without_a_result(service):
    client, worker, _engine = service
    store = worker.store
    study = add_study(store, "p")
    assert client.get(f"/api/projects/p/studies/{study}/sky-patches").status_code == 404     # no result yet
    simulate_and_wait(worker)
    reply = client.get(f"/api/projects/p/studies/{study}/sky-patches")
    assert reply.status_code == 200
    dome = reply.json()
    stored = json.loads((store.open("p") / "simulate" / study / "check_sky.json").read_text(encoding="utf-8"))
    assert len(dome["directions"]) == len(dome["solid_angles"]) == 145 and dome["weights"] == stored["weights"]
    (store.open("p") / "simulate" / study / "check_sky.json").unlink()                         # a result from before
    no_patches = client.get(f"/api/projects/p/studies/{study}/sky-patches")
    assert no_patches.status_code == 200 and no_patches.json() is None
    assert client.get("/api/projects/p/studies/99/sky-patches").status_code == 404


def test_simulate_with_no_study_that_can_run_is_422(service):
    client, worker, engine = service
    reply = client.post("/api/projects/p/simulate")
    assert reply.status_code == 422 and reply.json()["detail"] == "Add a study to run."
    add_study(worker.store, "p", files=())
    reply = client.post("/api/projects/p/simulate")
    assert reply.status_code == 422 and reply.json()["detail"] == "Nothing to run. Sky view factor: Add study surfaces."
    assert engine.requests == [] and worker.active_project() is None
    assert client.post("/api/projects/nope/simulate").status_code == 404


def test_simulate_leaves_out_the_studies_whose_result_is_current(service):
    client, worker, engine = service
    store = worker.store
    first, second = add_study(store, "p"), add_study(store, "p")
    simulate_and_wait(worker)
    assert len(engine.requests) == 2
    # Nothing changed: no study needs a run, and the refusal says so
    reply = client.post("/api/projects/p/simulate")
    assert reply.status_code == 422 and reply.json()["detail"] == "Every study is up to date."
    assert len(engine.requests) == 2 and worker.active_project() is None
    # One study changed: only that one runs
    study_changes.update_study(store, "p", second, values={"sample_spacing": 2.0})
    assert state_of(store, "p", second)[0] == "out_of_date" and state_of(store, "p", first)[0] == "current"
    simulate_and_wait(worker)
    assert len(engine.requests) == 3 and engine.requests[-1].out_dir.endswith(second)


def test_simulate_runs_one_study_when_asked_for_it(service):
    client, worker, engine = service
    store = worker.store
    first, second = add_study(store, "p"), add_study(store, "p")
    reply = client.post("/api/projects/p/simulate", params={"study_id": second})
    assert reply.status_code == 200, reply.text
    wait_until_finished(worker, reply.json()["run_id"])
    assert [request.out_dir.endswith(second) for request in engine.requests] == [True]
    assert state_of(store, "p", first)[0] == "not_run" and state_of(store, "p", second)[0] == "current"
    # The same study again: it is up to date; a study that cannot run says why; an unknown one is 404
    again = client.post("/api/projects/p/simulate", params={"study_id": second})
    assert again.status_code == 422 and again.json()["detail"] == "Sky view factor is up to date."
    without_files = add_study(store, "p", files=())
    refused = client.post("/api/projects/p/simulate", params={"study_id": without_files})
    assert refused.status_code == 422 and refused.json()["detail"] == "Nothing to run. Sky view factor: Add study surfaces."
    assert client.post("/api/projects/p/simulate", params={"study_id": "99"}).status_code == 404
    assert len(engine.requests) == 1


def test_cancel_stops_a_simulation(tmp_path):
    handler = WaitsForCancel()
    client, worker = build_client(tmp_path / "projects", handle_request=handler)
    create_project_with_inputs(client)
    add_study(worker.store, "p", files=("surface.ply",))
    add_study(worker.store, "p", files=("surface.ply",))
    run_id = client.post("/api/projects/p/simulate").json()["run_id"]
    assert handler.started.wait(10)
    assert client.post(f"/api/runs/{run_id}/cancel").json() == {"cancelled": True}
    assert read_events(client, run_id)[-1] == {"type": "run_cancelled"}
    assert worker.active_project() is None
    handler.started.clear()
    again = client.post("/api/projects/p/simulate")        # the worker is free again
    assert again.status_code == 200 and handler.started.wait(10)
    worker.cancel(again.json()["run_id"])
    wait_until_finished(worker, again.json()["run_id"])


def test_a_study_takes_the_projects_obstacles(service):
    from urbansolarcarver.settings.check_settings import settings_digest
    from urbansolarcarver.local_web_service.api_models import ViewFeatureJson, ViewFeaturesBody
    from urbansolarcarver.local_web_service.view_feature_changes import save_view_features
    from urbansolarcarver.local_web_service.view_features import outline_of_rectangle
    _client, worker, _engine = service
    store = worker.store
    input_file_changes.add_input(store, "p", "weather", "golden.epw", BUNDLED_EPW.read_bytes())
    study = study_changes.add_study(store, "p", metric="sun_hours")
    before = simulation.study_settings(store, "p", study)
    assert before.sky_obstacles is None

    def save_hills(name, ticked):
        save_view_features(store, "p", ViewFeaturesBody(features=[
            ViewFeatureJson(id=1, name=name, colour="#81b29a", squares=[(20, 16), (21, 16)], blocks_sun_and_sky=ticked),
            ViewFeatureJson(id=2, name="Sea", colour="#3366aa", squares=[(100, 12)])]))

    save_hills("Hills", ticked=False)
    assert settings_digest(simulation.study_settings(store, "p", study)) == settings_digest(before)
    save_hills("Hills", ticked=True)
    ticked = simulation.study_settings(store, "p", study)
    assert settings_digest(ticked) != settings_digest(before)
    save_hills("Ridge", ticked=True)
    assert settings_digest(simulation.study_settings(store, "p", study)) == settings_digest(ticked)
    save_hills("Hills", ticked=True)
    obstacles = simulation.study_settings(store, "p", study).sky_obstacles
    assert [(obstacle.name, [[list(corner) for corner in outline] for outline in obstacle.outlines]) for obstacle in obstacles] == [
        ("Hills", [outline_of_rectangle(40.0, 44.0, 2.0, 4.0)])]


def test_the_result_of_a_study_on_the_envelope_names_the_envelope_not_the_maximum_volume_it_traced_for_comparison(monkeypatch):
    class Store:
        def open(self, name):
            return Path("unused")
    summaries = {"envelope": {"geometry": "envelope", "columns": {"open": {}, "max_volume": {}, "envelope": {}}},
                 "none": {"geometry": "none", "columns": {"open": {}}},
                 "older": {"columns": {"open": {}, "massing": {}}}}        # a summary from before it named its geometry
    for case, expected in (("envelope", ["envelope"]), ("none", []), ("older", ["massing"])):
        monkeypatch.setattr(simulation, "read_summary", lambda _folder, case=case: summaries[case])
        assert simulation.result_geometries(Store(), "p", "1") == expected


@pytest.mark.parametrize(("rule", "recorded"), [("face_clip", "distance"), ("face_points", "once")])
def test_a_study_of_the_envelopes_faces_sampled_by_an_earlier_rule_is_out_of_date(service, rule, recorded):
    # Before 2026-12-17 the faces of the envelope past the maximum volume were told along each point's normal, which dropped
    # facades beside a slanted face, and before 2026-12-27 a point on the line between two floors counted twice; a result sampled so
    # does not record the rule and is run again, one that samples no face is not.
    _client, worker, _engine = service
    store = worker.store
    project_folder = store.open("p")
    input_file_changes.add_input(store, "p", "weather", "golden.epw", BUNDLED_EPW.read_bytes())
    surface_sets.add_criterion_test_surface(store, "p", "1", "roof.ply", plane_bytes(z=3.0, size=4.0))
    write_fake_chain_run(store, "p", ["1"])
    write_envelope_as_exported(project_folder)
    faces = add_study(store, "p", metric="sun_hours", geometry="envelope", sample_geometry=True)
    no_faces = add_study(store, "p", metric="sun_hours", geometry="envelope")
    assert simulate_and_wait(worker)[-1]["type"] == "run_finished"
    assert state_of(store, "p", faces) == ("current", None) and state_of(store, "p", no_faces) == ("current", None)
    for study, expected in ((faces, "out_of_date"), (no_faces, "current")):
        summary_path = project_folder / "simulate" / study / "check_summary.json"
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        assert summary["fingerprints"][rule] == (recorded if study == faces else None)
        del summary["fingerprints"][rule]                   # as a summary written before the rule was recorded
        summary_path.write_text(json.dumps(summary), encoding="utf-8")
        assert state_of(store, "p", study) == (expected, None)


def test_a_result_from_before_the_covered_ground_was_marked_is_out_of_date(service):
    _client, worker, _engine = service
    store = worker.store
    ground, files = add_study(store, "p", files=(), surfaces_from=["ground"]), add_study(store, "p")
    simulate_and_wait(worker)
    for study in (ground, files):
        path = store.open("p") / "simulate" / study / "check_summary.json"
        summary = json.loads(path.read_text(encoding="utf-8"))
        assert summary["fingerprints"].pop("ground_cover") == "inside"
        summary.pop("covered_point_count", None)
        path.write_text(json.dumps(summary), encoding="utf-8")
    assert [state_of(store, "p", study)[0] for study in (ground, files)] == ["out_of_date", "out_of_date"]


def test_a_result_that_marked_the_covered_points_without_recording_the_rule_stays_current(service):
    # Before 2027-01-02 a study of drawn surfaces alone marked its covered points, but its summary named no rule.
    _client, worker, _engine = service
    study = run_a_study_with_surroundings(worker)
    folder = worker.store.open("p") / "simulate" / study
    summary_path, record_path = folder / "check_summary.json", folder / simulation.INPUTS_BY_CONTENT_FILE
    summary, record = (json.loads(path.read_text(encoding="utf-8")) for path in (summary_path, record_path))
    summary["covered_point_count"] = 0
    summary["fingerprints"]["ground_cover"] = record["summary_inputs"]["ground_cover"] = record["inputs"]["ground_cover"] = None
    summary_path.write_text(json.dumps(summary), encoding="utf-8")
    assert state_of(worker.store, "p", study) == ("current", None)          # by size and time
    record_path.write_text(json.dumps(record), encoding="utf-8")
    save_context_blocks(worker.store, "p", [BLOCK])
    assert state_of(worker.store, "p", study) == ("out_of_date", None)
    save_context_blocks(worker.store, "p", [])
    assert state_of(worker.store, "p", study) == ("current", None)          # by content, though the files were written again


# --- view studies ---------------------------------------------------------------------------------------------------

def paint(store, name, *features):
    from urbansolarcarver.local_web_service.api_models import ViewFeatureJson, ViewFeaturesBody
    from urbansolarcarver.local_web_service.view_feature_changes import save_view_features
    save_view_features(store, name, ViewFeaturesBody(features=[
        ViewFeatureJson(id=number, name=title, colour="#3366aa", squares=squares, blocks_sun_and_sky=blocks)
        for number, title, squares, blocks in features]))


def view_study(store, name, view_from, metric="view_band", files=(), **values):
    study = study_changes.add_study(store, name, view_from=view_from)
    chosen = {"viewpoint": "surface", "include_unsuitable": True} if metric != "sky_exposure" else {}
    study_changes.update_study(store, name, study.id, metric=metric, values={**chosen, **values})
    for file_name in files:
        surface_sets.use_study_test_surface(store, name, study.id, file_name)
    return study.id


def test_a_building_study_starts_on_the_envelope_once_it_is_built_and_waits_for_one_that_is_not(service):
    _client, worker, _engine = service
    store = worker.store
    project_folder = store.open("p")
    early = view_study(store, "p", "building", geometry="envelope")
    assert state_of(store, "p", early) == ("refused", simulation.BUILD_ENVELOPE)
    write_fake_chain_run(store, "p", ["1"])
    write_envelope_as_exported(project_folder)
    study = study_changes.add_study(store, "p", view_from="building")
    study_changes.update_study(store, "p", study.id, values={"viewpoint": "standing"})
    assert study.settings["geometry"] == "envelope" and study.name == "Open view, 30° band, from the envelope"
    assert simulate_and_wait(worker)[-1]["type"] == "run_finished"
    assert state_of(store, "p", study.id) == ("current", None)
    shutil.rmtree(project_folder / "run" / "exporting")
    assert state_of(store, "p", study.id) == ("refused", simulation.BUILD_ENVELOPE)


def test_view_studies_of_both_kinds_run_with_their_cases(service):
    client, worker, _engine = service
    store = worker.store
    paint(store, "p", (1, "Sea", [(44, 15), (45, 15)], False))
    surfaces = view_study(store, "p", "surfaces", files=("plane.ply",))
    building = view_study(store, "p", "building", metric="view_features")
    assert simulate_and_wait(worker)[-1]["type"] == "run_finished"

    def header(study):
        data = client.get(f"/api/projects/p/studies/{study}/values").content
        (length,) = struct.unpack_from("<I", data, 0)
        return json.loads(data[4:4 + length])
    assert header(surfaces)["columns"] == ["open", "max_volume"] and header(surfaces)["view_from"] == "surfaces"
    assert header(building)["columns"] == ["max_volume"] and [feature["name"] for feature in header(building)["features"]] == ["Sea"]
    assert all(state_of(store, "p", study) == ("current", None) for study in (surfaces, building))


def test_a_deleted_or_emptied_feature_is_skipped_and_none_left_refuses_the_study(service):
    _client, worker, _engine = service
    store = worker.store
    sea, hill = (1, "Sea", [(44, 15)], False), (2, "Hill", [(100, 16)], False)
    paint(store, "p", sea, hill)
    study = view_study(store, "p", "building", metric="view_features")
    entry = study_changes.studies(store, "p")[0]
    assert [region.name for region in simulation.study_settings(store, "p", entry).view_regions] == ["Sea", "Hill"]
    paint(store, "p", sea)
    assert [region.name for region in simulation.study_settings(store, "p", entry).view_regions] == ["Sea"]
    paint(store, "p", (1, "Sea", [], False), (3, "Tower", [(10, 15)], False))
    assert state_of(store, "p", study) == ("refused", simulation.PICK_FEATURE)
    paint(store, "p")
    assert state_of(store, "p", study) == ("refused", simulation.PAINT_FEATURE)


def test_a_repainted_feature_makes_the_result_out_of_date_and_a_renamed_one_does_not(service):
    _client, worker, _engine = service
    store = worker.store
    paint(store, "p", (1, "Sea", [(44, 15)], False))
    study = view_study(store, "p", "building", metric="view_features")
    simulate_and_wait(worker)
    paint(store, "p", (1, "Bay", [(44, 15)], False))
    assert state_of(store, "p", study) == ("current", None)
    paint(store, "p", (1, "Bay", [(44, 15), (45, 15)], False))
    assert state_of(store, "p", study) == ("out_of_date", None)


def test_ticking_a_feature_as_an_obstacle_puts_sky_exposure_out_of_date_and_not_an_open_view(service):
    _client, worker, _engine = service
    store = worker.store
    paint(store, "p", (1, "Hill", [(44, 16)], False))
    band = view_study(store, "p", "building")
    sky = add_study(store, "p", metric="sky_exposure")
    simulate_and_wait(worker)
    paint(store, "p", (1, "Hill", [(44, 16)], True))
    assert state_of(store, "p", band) == ("current", None) and state_of(store, "p", sky) == ("out_of_date", None)


def test_a_new_view_study_waits_for_a_viewpoint_and_tells_what_suits_it(service):
    """The maximum volume of the project is a box: its roof suits a standing person and its walls a facade or window."""
    client, worker, _engine = service
    store = worker.store
    study = study_changes.add_study(store, "p", view_from="building").id
    assert study_changes.studies(store, "p")[0].settings.get("viewpoint") is None
    assert state_of(store, "p", study) == ("refused", simulation.CHOOSE_VIEWPOINT)
    share = client.get("/api/projects/p/studies").json()["studies"][0]["steep_share"]
    assert 0 < share < 1
    for viewpoint in ("standing", "surface"):
        study_changes.update_study(store, "p", study, values={"viewpoint": viewpoint})
        assert state_of(store, "p", study)[0] == "not_run"


def test_a_study_with_no_surface_that_suits_its_viewpoint_runs(service):
    """The page warns that nothing is counted (simulate/view_study_words.ts); the run computes both viewpoints all the same."""
    _client, worker, _engine = service
    store = worker.store
    study = view_study(store, "p", "surfaces", files=("plane.ply",), viewpoint="surface", include_unsuitable=False)
    assert simulation.steep_share(store, "p", study_changes.studies(store, "p")[0]) == 0.0
    assert state_of(store, "p", study) == ("not_run", None)
    simulate_and_wait(worker)
    assert state_of(store, "p", study) == ("current", None)
    study_changes.update_study(store, "p", study, values={"viewpoint": "standing"})
    assert state_of(store, "p", study) == ("current", None)


def test_switching_the_viewpoint_keeps_the_result_and_its_range_and_the_projects_person_needs_a_run(service):
    _client, worker, _engine = service
    store = worker.store
    study = view_study(store, "p", "building", viewpoint="standing")
    simulate_and_wait(worker)
    study_changes.update_study(store, "p", study, target=10.0, target_max=60.0)
    study_changes.update_study(store, "p", study, values={"viewpoint": "surface"})
    assert state_of(store, "p", study) == ("current", None)
    assert (study_changes.studies(store, "p")[0].target, study_changes.studies(store, "p")[0].target_max) == (10.0, 60.0)
    project_config.write_shared_settings(store, "p", {"person_height_m": 1.7, "standing_max_slope_deg": 15})
    settings = simulation.study_settings(store, "p", study_changes.studies(store, "p")[0])
    assert (settings.person_height_m, settings.standing_max_slope_deg) == (1.7, 15.0)
    assert state_of(store, "p", study) == ("out_of_date", None)
    study_changes.update_study(store, "p", study, metric="view_sphere")
    assert study_changes.studies(store, "p")[0].settings["viewpoint"] == "surface"


def test_a_view_study_that_stored_its_own_person_follows_the_projects_and_can_be_changed(service):
    _client, worker, _engine = service
    store = worker.store
    study = view_study(store, "p", "building", viewpoint="standing")
    path = store.open("p") / "project.json"
    stored = json.loads(path.read_text(encoding="utf-8"))
    stored["studies"][0]["settings"].update(person_height_m=1.5, standing_max_slope_deg=20.0)
    path.write_text(json.dumps(stored), encoding="utf-8")
    project_config.write_shared_settings(store, "p", {"person_height_m": 1.7})
    assert simulation.study_settings(store, "p", study_changes.studies(store, "p")[0]).person_height_m == 1.7
    assert "person_height_m" not in study_changes.update_study(store, "p", study, values={"viewpoint": "surface"}).settings


def test_a_project_written_before_view_studies_opens_with_its_studies_current(service):
    _client, worker, _engine = service
    store = worker.store
    study = add_study(store, "p")
    simulate_and_wait(worker)
    path = store.open("p") / "project.json"
    stored = json.loads(path.read_text(encoding="utf-8"))
    for entry in stored["studies"]:
        del entry["view_from"]
    path.write_text(json.dumps(stored), encoding="utf-8")
    assert study_changes.studies(store, "p")[0].view_from is None and state_of(store, "p", study) == ("current", None)
