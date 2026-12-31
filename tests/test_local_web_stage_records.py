"""Stage records of the local web service: stage status, the choice of stages to run, and the records a run leaves.

The engine is replaced by the fake of local_web_test_support.py, which writes a manifest with a new run_id (and the current
upstream run_id) for each stage it runs, as the real stages do. The fixture project_with_inputs is in conftest.py.
"""
import dataclasses
import json

import pytest

from _epw import BUNDLED_EPW
from local_web_test_support import (
    ALL_CURRENT, ALL_MISSING, FakeEngine, box_bytes, change_settings, make_worker, run_and_wait, run_id_in,
    write_fake_chain_run, write_fake_stage_output,
)
from urbansolarcarver.settings.stage_settings import PIPELINE_STAGES
from urbansolarcarver.local_web_service import (
    criterion_changes, input_file_changes, new_projects, project_config, surface_sets, test_surfaces,
)
from urbansolarcarver.local_web_service.api_models import ContextBlockJson, ViewFeatureJson, ViewFeaturesBody
from urbansolarcarver.local_web_service.context_block_changes import save_context_blocks
from urbansolarcarver.local_web_service.projects import ProjectStore
from urbansolarcarver.local_web_service.view_feature_changes import pick_view_features, save_view_features
from urbansolarcarver.local_web_service.stage_records import (
    choose_stages, criterion_status, envelope_voxel_size, forget_stages, inputs_fingerprint, missing_inputs, record_stages, run_settings,
    stage_status,
)

@pytest.fixture
def built_project(project_with_inputs):
    """The project after an analysis and a build: every stage current. Returns the store, the name and the worker."""
    store, name = project_with_inputs
    worker = make_worker(store)
    run_and_wait(worker, name, ["exporting", "massing"])
    assert stage_status(store, name) == ALL_CURRENT
    return store, name, worker


# ---- Stage choice across runs ----

def test_analysis_then_build_runs_only_the_missing_stages(project_with_inputs):
    store, name = project_with_inputs
    worker = make_worker(store)
    assert run_and_wait(worker, name, ["thresholding"]).stages == ["preprocessing", "thresholding"]
    assert worker.start(name, ["thresholding"]).status == "up_to_date"
    assert stage_status(store, name) == {
        "preprocessing": "current", "thresholding": "current", "exporting": "missing", "massing": "missing"}
    assert run_and_wait(worker, name, ["exporting", "massing"]).stages == ["exporting", "massing"]
    assert stage_status(store, name) == ALL_CURRENT


def test_a_run_from_outside_the_app_is_out_of_date_and_the_next_run_brings_it_current(built_project):
    """`usc run -c <project>/config.yaml` writes new manifests the records know nothing of. Those stages are out of date (their
    results are not the ones the records describe), and a run from the app brings them current again, not stuck."""
    store, name, worker = built_project
    run_folder = store.open(name) / "run"
    write_fake_stage_output(run_folder, "preprocessing")
    write_fake_stage_output(run_folder, "thresholding")
    status = stage_status(store, name)
    assert status["preprocessing"] == "out_of_date" and status["thresholding"] == "out_of_date"
    run_and_wait(worker, name, ["thresholding"])
    status = stage_status(store, name)
    assert status["preprocessing"] == "current" and status["thresholding"] == "current"


def test_a_weather_file_added_and_removed_again_leaves_a_daylight_criterion_current(built_project):
    """Removing the file types its location into the shared settings. Daylight reads no sun and no sky matrix, so the site's
    location is not a setting of its run, and the inputs are as they were: the criterion is current again."""
    store, name, _worker = built_project
    assert [entry.settings.get("mode") for entry in store.criteria(name)] == ["daylight"]
    input_file_changes.add_input(store, name, "weather", "weather.epw", BUNDLED_EPW.read_bytes())
    input_file_changes.remove_input(store, name, "weather", list(store.read_project_json(name).input_files["weather"])[0])
    assert project_config.read_settings(store, name, "1").get("latitude") is not None          # the file's location stays, typed
    assert stage_status(store, name) == ALL_CURRENT


def test_a_weather_file_added_or_replaced_leaves_a_daylight_criterion_current(built_project):
    """The weather file reaches only the criteria whose mode reads one: Daylight reads none, so a file added, and then another
    in its place, leaves its stages, the envelope and the massing current."""
    store, name, _worker = built_project
    input_file_changes.add_input(store, name, "weather", "weather.epw", BUNDLED_EPW.read_bytes())
    assert stage_status(store, name) == ALL_CURRENT
    input_file_changes.add_input(store, name, "weather", "weather.epw", BUNDLED_EPW.read_bytes() + b"\n")       # another file's content
    assert stage_status(store, name) == ALL_CURRENT


def test_a_weather_file_replaced_dates_a_criterion_whose_mode_reads_it(built_project):
    store, name, worker = built_project
    input_file_changes.add_input(store, name, "weather", "weather.epw", BUNDLED_EPW.read_bytes())
    sun_hours = criterion_changes.add_criterion(store, name, "time-based")
    surface_sets.add_criterion_test_surface(store, name, sun_hours.id, "roof.ply", box_bytes([0, 0, 12], extents=(4, 4, 0.1)))
    run_and_wait(worker, name, ["exporting", "massing"])
    assert stage_status(store, name) == ALL_CURRENT
    input_file_changes.add_input(store, name, "weather", "weather.epw", BUNDLED_EPW.read_bytes() + b"\n")
    status = criterion_status(store, name)
    assert status["1"] == {"preprocessing": "current", "thresholding": "current"}                    # Daylight, first in the chain
    assert status[sun_hours.id] == {"preprocessing": "out_of_date", "thresholding": "out_of_date"}
    assert stage_status(store, name)["exporting"] == "out_of_date"


def test_threshold_change_after_a_build_marks_envelope_and_massing_out_of_date(built_project):
    store, name, worker = built_project
    change_settings(store, name, performance_kept=0.3)
    assert stage_status(store, name) == {
        "preprocessing": "current", "thresholding": "out_of_date", "exporting": "out_of_date", "massing": "out_of_date"}
    assert run_and_wait(worker, name, ["thresholding"]).stages == ["thresholding"]
    # exporting and massing keep the output of the old thresholding run, which their manifests name as upstream
    assert stage_status(store, name) == {
        "preprocessing": "current", "thresholding": "current", "exporting": "out_of_date", "massing": "out_of_date"}
    assert run_and_wait(worker, name, ["exporting", "massing"]).stages == ["exporting", "massing"]
    assert stage_status(store, name) == ALL_CURRENT


def _record_runs_with_grid_step(store, name, grid_step):
    """Rewrites every stage record as if the runs had used config.yaml with *grid_step* set (an earlier version stored one)."""
    project_json = store.read_project_json(name)
    criterion_records = [record for records in project_json.criterion_records.values() for record in records.values()]
    for record in [*project_json.stage_records.values(), *criterion_records]:
        record.config["grid_step"] = grid_step
    store.write_project_json(name, project_json)


def test_a_run_with_a_stored_grid_step_is_out_of_date_only_when_its_spacing_was_not_half_the_voxel_size(built_project):
    """The service drops a stored grid_step, so the engine samples at half the voxel size; a run made with a spacing of half
    the voxel size stays current, one made with another spacing is out of date once."""
    store, name, _worker = built_project
    voxel_size = project_config.load_project_config(store, name).voxel_size
    _record_runs_with_grid_step(store, name, voxel_size / 2)
    assert stage_status(store, name) == ALL_CURRENT
    _record_runs_with_grid_step(store, name, voxel_size)
    assert stage_status(store, name) == {
        "preprocessing": "out_of_date", "thresholding": "out_of_date", "exporting": "out_of_date", "massing": "out_of_date"}


def test_floor_height_change_reruns_massing_only(built_project):
    store, name, worker = built_project
    change_settings(store, name, floor_height=4.0)
    assert stage_status(store, name)["massing"] == "out_of_date"
    assert run_and_wait(worker, name, ["exporting", "massing"]).stages == ["massing"]
    assert stage_status(store, name) == ALL_CURRENT


def test_a_massing_that_counts_a_storey_without_floor_area_is_out_of_date_until_it_is_built_again(built_project):
    """Versions before 2026-12-18 counted a floor whose modules are too narrow to draw a plate."""
    store, name, worker = built_project
    plates = store.open(name) / "run" / "massing" / "plates.json"

    def status_with(development, areas=(62.0, 0.0, 0.0)):
        plates.write_text(json.dumps({"plates": [], "floor_area_m2_per_floor": list(areas), "development": development}), encoding="utf-8")
        return stage_status(store, name)["massing"]

    assert status_with({"storeys": 1}) == "current"
    assert status_with({"storeys": 1, "figures_version": 2}) == "current"
    assert status_with({"storeys": 2}) == "out_of_date"
    assert stage_status(store, name) == {**ALL_CURRENT, "massing": "out_of_date"}
    assert run_and_wait(worker, name, ["massing"]).stages == ["massing"]


def test_a_massing_with_a_far_that_does_not_say_what_counts_as_short_is_out_of_date(built_project):
    """Versions before 2026-12-28 left it to the app to decide whether FAR is reached."""
    store, name, _worker = built_project
    plates = store.open(name) / "run" / "massing" / "plates.json"

    def status_with(**development):
        plates.write_text(json.dumps({"plates": [], "floor_area_m2_per_floor": [62.0],
                                      "development": {"storeys": 1, "figures_version": 3, **development}}), encoding="utf-8")
        return stage_status(store, name)["massing"]

    assert status_with(floor_area_target=None, sites=None) == "current"
    assert status_with(floor_area_target=100.0, sites=None) == "out_of_date"
    assert status_with(floor_area_target=None, sites=[{"floor_area_target": None}, {"floor_area_target": 50.0}]) == "out_of_date"
    assert status_with(floor_area_target=100.0, sites=None, counted_short_m2=0.0) == "current"


def test_a_massing_with_a_transfer_and_no_mesh_of_what_stands_is_out_of_date(built_project):
    """Versions before 2026-12-27 wrote no mesh of the form with the floors received, so a study would leave those out."""
    store, name, _worker = built_project
    massing = store.open(name) / "run" / "massing"
    plates, manifest = massing / "plates.json", json.loads((massing / "manifest.json").read_text(encoding="utf-8"))

    def status_with(transfer, **named):
        plates.write_text(json.dumps({"plates": [], "floor_area_m2_per_floor": [62.0],
                                      "development": {"storeys": 1, "figures_version": 2, "transfer": transfer}}), encoding="utf-8")
        (massing / "manifest.json").write_text(json.dumps({**manifest, **named}), encoding="utf-8")
        return stage_status(store, name)["massing"]

    assert status_with(None) == "current"
    assert status_with({"received_m2": 0.0}) == "current"
    assert status_with({"received_m2": 40.0}) == "out_of_date"
    (massing / "standing.obj").write_text("mesh", encoding="utf-8")
    assert status_with({"received_m2": 40.0}, standing_mesh_path="standing.obj") == "current"


def test_massing_alone_runs_while_the_envelope_is_out_of_date_and_the_envelope_keeps_its_mark(built_project):
    """Build massing and Build envelope each run their own stage; the other part keeps its out-of-date mark."""
    store, name, worker = built_project
    change_settings(store, name, performance_kept=0.3)
    assert run_and_wait(worker, name, ["thresholding"]).stages == ["thresholding"]
    assert run_and_wait(worker, name, ["massing"]).stages == ["massing"]
    assert stage_status(store, name) == {**ALL_CURRENT, "exporting": "out_of_date"}
    change_settings(store, name, floor_height=4.0)
    assert run_and_wait(worker, name, ["exporting"]).stages == ["exporting"]
    assert stage_status(store, name) == {**ALL_CURRENT, "massing": "out_of_date"}


def write_voxel_size_into_preprocessing_manifest(store, name, voxel_size):
    """The fake engine writes no voxel size; the real preprocessing manifest has the one it ran with."""
    manifest_path = store.open(name) / "run" / "criteria" / "1" / "preprocessing" / "manifest.json"
    manifest_path.write_text(json.dumps({**json.loads(manifest_path.read_text()), "voxel_size": voxel_size}), encoding="utf-8")


def test_the_envelope_voxel_size_is_the_one_exporting_last_completed_with(built_project):
    store, name, _worker = built_project
    built_voxel_size = project_config.load_project_config(store, name).voxel_size
    change_settings(store, name, voxel_size=built_voxel_size * 2)      # not built yet: the envelope on disk has the old voxels
    assert envelope_voxel_size(store, name) == built_voxel_size


def test_without_its_record_the_envelope_voxel_size_comes_from_the_manifest_chain(built_project):
    """A run removes the record of a stage it redoes; meanwhile the envelope on disk is the one its manifests name."""
    store, name, _worker = built_project
    write_voxel_size_into_preprocessing_manifest(store, name, 0.5)
    change_settings(store, name, voxel_size=2.0)
    forget_stages(store, name, ["exporting"])
    assert envelope_voxel_size(store, name) == 0.5


def test_mid_run_with_a_new_voxel_size_the_old_envelope_has_no_voxel_size(built_project):
    """A run with a new voxel size has redone preprocessing and thresholding, not yet exporting: the envelope on disk was built
    on grids that are gone, so its voxel size is not known and its volume is not given."""
    store, name, _worker = built_project
    change_settings(store, name, voxel_size=2.0)
    forget_stages(store, name, PIPELINE_STAGES)
    run_folder = store.open(name) / "run"
    for stage in ("preprocessing", "thresholding"):
        write_fake_stage_output(run_folder, stage)
    write_voxel_size_into_preprocessing_manifest(store, name, 2.0)
    assert envelope_voxel_size(store, name) is None
    write_fake_stage_output(run_folder, "exporting")                 # the run's exporting is done: the chain holds again
    assert envelope_voxel_size(store, name) == 2.0


def test_a_broken_manifest_chain_gives_no_envelope_voxel_size(built_project):
    store, name, _worker = built_project
    write_voxel_size_into_preprocessing_manifest(store, name, 0.5)
    forget_stages(store, name, ["exporting"])
    manifest_path = store.open(name) / "run" / "criteria" / "1" / "thresholding" / "manifest.json"
    manifest_path.write_text(json.dumps({**json.loads(manifest_path.read_text()), "upstream_run_id": "another"}), encoding="utf-8")
    assert envelope_voxel_size(store, name) is None


def test_mesh_format_change_marks_the_envelope_and_the_massing_out_of_date_and_each_build_reruns_its_own(built_project):
    """Both write a mesh in the chosen format; the analysis and the carving do not read it."""
    store, name, worker = built_project
    change_settings(store, name, final_mesh_format="obj")
    assert stage_status(store, name) == {**ALL_CURRENT, "exporting": "out_of_date", "massing": "out_of_date"}
    assert run_and_wait(worker, name, ["exporting"]).stages == ["exporting"]
    assert stage_status(store, name) == {**ALL_CURRENT, "massing": "out_of_date"}
    assert run_and_wait(worker, name, ["massing"]).stages == ["massing"]
    assert stage_status(store, name) == ALL_CURRENT


def test_upload_after_a_run_starts_again_at_preprocessing(built_project):
    store, name, worker = built_project
    input_file_changes.add_input(store, name, "max_volume", "second.ply", box_bytes([30, 0, 5]))
    assert stage_status(store, name) == {stage: "out_of_date" for stage in PIPELINE_STAGES}
    assert run_and_wait(worker, name, ["thresholding"]).stages == ["preprocessing", "thresholding"]
    assert stage_status(store, name) == {
        "preprocessing": "current", "thresholding": "current", "exporting": "out_of_date", "massing": "out_of_date"}


def test_a_drawn_block_undone_brings_every_stage_back(built_project):
    # Undo saves the list as it was: the joined context is the one the run read, though the inputs revision rose twice
    store, name, _worker = built_project
    save_context_blocks(store, name, [ContextBlockJson(name="Block 1", points=[[100, 100, 0], [110, 100, 0], [110, 110, 0], [100, 110, 0]],
                                                       height=12.0)])
    assert stage_status(store, name) == {stage: "out_of_date" for stage in PIPELINE_STAGES}
    save_context_blocks(store, name, [])
    assert stage_status(store, name) == ALL_CURRENT


def test_a_file_added_and_removed_again_brings_every_stage_back(built_project):
    store, name, _worker = built_project
    input_file_changes.add_input(store, name, "max_volume", "second.ply", box_bytes([30, 0, 5]))
    assert stage_status(store, name) == {stage: "out_of_date" for stage in PIPELINE_STAGES}
    input_file_changes.remove_input(store, name, "max_volume", "second.ply")
    assert stage_status(store, name) == ALL_CURRENT


def test_a_record_without_an_inputs_digest_is_dated_by_the_inputs_revision(built_project):
    # A record written before the digest existed: the revision decides, as it did then
    store, name, _worker = built_project
    project_json = store.read_project_json(name)
    for records in [project_json.stage_records, *project_json.criterion_records.values()]:
        for record in records.values():
            record.inputs_fingerprint = None
    store.write_project_json(name, project_json)
    assert stage_status(store, name) == ALL_CURRENT
    project_json.inputs_revision += 1
    store.write_project_json(name, project_json)
    assert stage_status(store, name) == {stage: "out_of_date" for stage in PIPELINE_STAGES}


def test_a_voxel_size_change_makes_every_stage_out_of_date(built_project):
    store, name, _worker = built_project
    change_settings(store, name, voxel_size=2.0)
    assert stage_status(store, name) == {stage: "out_of_date" for stage in PIPELINE_STAGES}


def test_a_thresholding_rerun_with_the_same_settings_still_outdates_what_was_built_from_the_old_one(built_project):
    store, name, worker = built_project
    forget_stages(store, name, ["thresholding"])     # e.g. an earlier run of it was cut off
    assert run_and_wait(worker, name, ["thresholding"]).stages == ["thresholding"]
    assert stage_status(store, name) == {
        "preprocessing": "current", "thresholding": "current", "exporting": "out_of_date", "massing": "out_of_date"}


def test_a_build_after_a_threshold_change_reruns_thresholding_and_both_leaves(built_project):
    store, name, worker = built_project
    change_settings(store, name, performance_kept=0.3)
    assert run_and_wait(worker, name, ["exporting", "massing"]).stages == ["thresholding", "exporting", "massing"]
    assert stage_status(store, name) == ALL_CURRENT


# ---- Status and choice without a run ----

def test_a_new_project_has_every_stage_missing_and_nothing_to_skip(project_with_inputs):
    store, name = project_with_inputs
    assert stage_status(store, name) == ALL_MISSING
    choice = choose_stages(store, name, ["exporting", "massing"])
    assert choice.stages == list(PIPELINE_STAGES)
    assert choice.produce_for_engine == ["exporting", "massing"]
    assert choose_stages(store, name, ["thresholding"]).produce_for_engine == ["thresholding"]


def test_a_stage_without_its_manifest_is_missing_and_its_dependants_out_of_date(built_project):
    store, name, _worker = built_project
    (store.open(name) / "run" / "criteria" / "1" / "thresholding" / "manifest.json").unlink()
    assert stage_status(store, name) == {
        "preprocessing": "current", "thresholding": "missing", "exporting": "out_of_date", "massing": "out_of_date"}


@pytest.mark.parametrize("stage, field_name", [
    ("thresholding", "mask_path"), ("exporting", "mesh_path"), ("massing", "plates_path"), ("massing", "mesh_path")])
def test_a_stage_with_an_output_file_gone_is_missing_so_a_run_writes_it_again(built_project, stage, field_name):
    store, name, worker = built_project
    run_folder = store.open(name) / "run"
    folder = run_folder / "criteria" / "1" / stage if stage == "thresholding" else run_folder / stage
    manifest_path = folder / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest[field_name] = "a_file_that_is_gone.dat"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    assert stage_status(store, name)[stage] == "missing"
    run_and_wait(worker, name, ["exporting", "massing"])
    assert stage_status(store, name) == ALL_CURRENT


@pytest.mark.parametrize("field_name", ["scores_path", "voxel_grid_path", "footprint_path", "patch_weights_path",
                                        "view_measure_path", "view_heights_path", "performance_measure_path"])
def test_preprocessing_with_an_output_file_gone_is_missing_so_a_run_writes_it_again(built_project, field_name):
    store, name, _worker = built_project
    manifest_path = store.open(name) / "run" / "criteria" / "1" / "preprocessing" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest[field_name] = "a_file_that_is_gone.npy"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    assert stage_status(store, name)["preprocessing"] == "missing"
    assert choose_stages(store, name, ["thresholding"]).trace_criteria == ["1"]


def test_a_run_without_sky_patches_is_current_though_its_manifest_names_no_patch_weights(built_project):
    store, name, _worker = built_project
    manifest_path = store.open(name) / "run" / "criteria" / "1" / "preprocessing" / "manifest.json"
    assert json.loads(manifest_path.read_text(encoding="utf-8")).get("patch_weights_path") is None
    assert stage_status(store, name) == ALL_CURRENT


def without_the_performance_measure(store, name):
    """Leave the first criterion's analysis as a version before the performance measure did: no key in the manifest. The records and
    config.yaml have none either unless a test set it."""
    manifest_path = store.open(name) / "run" / "criteria" / "1" / "preprocessing" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest.pop("performance_measure_path", None)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


def names_the_performance_readout(store, name) -> bool:
    """Whether config.yaml or the record of the first criterion's analysis has the setting."""
    record = store.read_project_json(name).criterion_records["1"]["preprocessing"]
    return "performance_readout" in record.config or "performance_readout" in (store.open(name) / "config.yaml").read_text(encoding="utf-8")


def test_a_weighted_analysis_from_before_the_performance_measure_is_out_of_date_and_run_again(built_project):
    store, name, worker = built_project
    without_the_performance_measure(store, name)
    assert not names_the_performance_readout(store, name)
    assert criterion_status(store, name) == {"1": {"preprocessing": "out_of_date", "thresholding": "out_of_date"}}
    assert choose_stages(store, name, ["thresholding"]).trace_criteria == ["1"]
    # Run analysis traces it again, and once: the new analysis has the measure
    assert run_and_wait(worker, name, ["thresholding"]).stages == ["preprocessing", "thresholding"]
    assert criterion_status(store, name) == {"1": {"preprocessing": "current", "thresholding": "current"}}
    assert worker.start(name, ["thresholding"]).status == "up_to_date"


def test_an_older_analysis_of_a_mode_without_a_performance_measure_stays_current(tmp_path):
    store, name = ProjectStore(tmp_path / "projects"), "p"
    new_projects.create_project(store, name, "tilted_plane")
    input_file_changes.add_input(store, name, "max_volume", "volume.ply", box_bytes([0, 0, 5]))
    surface_sets.add_criterion_test_surface(store, name, "1", "surface.ply", box_bytes([0, 0, 0], extents=(6, 6, 0.1)))
    run_and_wait(make_worker(store), name, ["thresholding"])
    without_the_performance_measure(store, name)
    assert not names_the_performance_readout(store, name)
    assert criterion_status(store, name) == {"1": {"preprocessing": "current", "thresholding": "current"}}


def test_a_weighted_analysis_without_the_measure_stays_current_with_the_performance_readout_off(project_with_inputs):
    store, name = project_with_inputs
    change_settings(store, name, threshold=0.5, performance_readout=False)
    run_and_wait(make_worker(store), name, ["thresholding"])
    manifest_path = store.open(name) / "run" / "criteria" / "1" / "preprocessing" / "manifest.json"
    assert "performance_measure_path" not in json.loads(manifest_path.read_text(encoding="utf-8"))
    assert names_the_performance_readout(store, name)
    assert criterion_status(store, name) == {"1": {"preprocessing": "current", "thresholding": "current"}}


def test_a_record_whose_settings_no_longer_build_a_config_is_out_of_date(built_project):
    store, name, _worker = built_project
    project_json = store.read_project_json(name)
    project_json.stage_records["massing"].config["floor_height"] = -3.0     # a value the engine now refuses
    store.write_project_json(name, project_json)
    assert stage_status(store, name) == {**ALL_CURRENT, "massing": "out_of_date"}


def test_a_stage_whose_manifest_is_not_json_is_missing(built_project):
    store, name, _worker = built_project
    (store.open(name) / "run" / "massing" / "manifest.json").write_text("{not json", encoding="utf-8")
    assert stage_status(store, name)["massing"] == "missing"


def test_forgetting_stages_removes_only_their_records(built_project):
    store, name, _worker = built_project
    forget_stages(store, name, ["exporting", "massing"])
    project_json = store.read_project_json(name)
    assert project_json.stage_records == {} and sorted(project_json.criterion_records["1"]) == ["preprocessing", "thresholding"]
    assert stage_status(store, name) == {
        "preprocessing": "current", "thresholding": "current", "exporting": "missing", "massing": "missing"}


def test_recording_stages_stores_settings_revision_test_surfaces_and_the_manifest_run_id(project_with_inputs):
    store, name = project_with_inputs
    run_folder = store.open(name) / "run"
    choice = choose_stages(store, name, ["preprocessing"])
    settings = dataclasses.replace(run_settings(store, name), inputs_revision=7)    # what the run started with is recorded
    write_fake_stage_output(run_folder, "preprocessing")
    record_stages(store, name, choice, settings)
    record = store.read_project_json(name).criterion_records["1"]["preprocessing"]
    assert record.config == project_config.read_stored_config(store, name, "1") and record.inputs_revision == 7
    assert record.inputs_fingerprint == inputs_fingerprint(store.open(name)) is not None
    assert record.test_surfaces_fingerprint == test_surfaces.fingerprint(store.open(name), "1") is not None
    assert record.manifest_run_id == run_id_in(run_folder / "criteria" / "1" / "preprocessing")
    assert store.read_project_json(name).stage_records == {}


def test_the_status_ignores_a_change_of_device(built_project, tmp_path):
    store, name, _worker = built_project
    other_device_store = ProjectStore(tmp_path / "projects", device="cpu")   # a service on another device saves the settings
    change_settings(other_device_store, name)
    assert project_config.read_stored_config(store, name)["device"] == "cpu"
    assert stage_status(store, name) == ALL_CURRENT


# ---- Criteria: each criterion's analysis and carving, and the chain they make ----

CURRENT = {"preprocessing": "current", "thresholding": "current"}
THRESHOLDING_OUT_OF_DATE = {"preprocessing": "current", "thresholding": "out_of_date"}
ANALYSIS_OUT_OF_DATE = {"preprocessing": "out_of_date", "thresholding": "out_of_date"}


@pytest.fixture
def chain_of_three(project_with_inputs):
    """The project with criteria "1", "2" and "3", each protecting its own file, after a run of every stage: the store and the name."""
    store, name = project_with_inputs
    for number in (2, 3):
        entry = criterion_changes.add_criterion(store, name, "daylight")
        surface_sets.add_criterion_test_surface(store, name, entry.id, f"surface_{number}.ply", box_bytes([number, 0, 0], extents=(6, 6, 0.1)))
    write_fake_chain_run(store, name, ["1", "2", "3"])
    assert criterion_status(store, name) == {"1": CURRENT, "2": CURRENT, "3": CURRENT}
    assert stage_status(store, name) == ALL_CURRENT
    return store, name


def change_shared_setting(store, name, **changes):
    project_config.write_config_from_values(store, name, {**project_config.read_settings(store, name, "1"), **changes}, criterion_id="1")


def test_changing_a_criterions_settings_dates_it_and_the_ones_after(chain_of_three):
    store, name = chain_of_three
    criterion_changes.update_criterion(store, name, "2", values={"edge_taper": 1.0})     # a setting of its analysis
    assert criterion_status(store, name) == {"1": CURRENT, "2": ANALYSIS_OUT_OF_DATE, "3": THRESHOLDING_OUT_OF_DATE}
    assert stage_status(store, name) == {stage: "out_of_date" for stage in PIPELINE_STAGES}


def test_changing_a_criterions_carving_rule_dates_its_carving_and_the_ones_after(chain_of_three):
    store, name = chain_of_three
    criterion_changes.update_criterion(store, name, "2", values={"performance_kept": 0.3})
    assert criterion_status(store, name) == {"1": CURRENT, "2": THRESHOLDING_OUT_OF_DATE, "3": THRESHOLDING_OUT_OF_DATE}


def test_reordering_dates_thresholding_from_the_first_moved_position(chain_of_three):
    store, name = chain_of_three
    criterion_changes.reorder_criteria(store, name, ["1", "3", "2"])
    status = criterion_status(store, name)
    assert list(status) == ["1", "3", "2"]
    assert status == {"1": CURRENT, "3": THRESHOLDING_OUT_OF_DATE, "2": THRESHOLDING_OUT_OF_DATE}


def test_bypassing_a_criterion_dates_the_thresholding_after_it(chain_of_three):
    store, name = chain_of_three
    criterion_changes.update_criterion(store, name, "2", bypassed=True)
    assert criterion_status(store, name) == {"1": CURRENT, "3": THRESHOLDING_OUT_OF_DATE}
    criterion_changes.update_criterion(store, name, "2", bypassed=False)    # back where it was: the chain on disk is the chain again
    assert criterion_status(store, name) == {"1": CURRENT, "2": CURRENT, "3": CURRENT}


@pytest.mark.parametrize("change", [
    lambda store, name: criterion_changes.update_criterion(store, name, "1", bypassed=True),
    lambda store, name: criterion_changes.delete_criterion(store, name, "1"),
    lambda store, name: criterion_changes.reorder_criteria(store, name, ["2", "3", "1"]),
])
def test_a_criterion_that_becomes_the_first_was_carved_after_another_and_is_out_of_date(chain_of_three, change):
    """The first criterion that is on carves the whole maximum volume: a thresholding decided after another criterion is not its result."""
    store, name = chain_of_three
    change(store, name)
    status = criterion_status(store, name)
    assert list(status)[0] == "2" and status["2"] == THRESHOLDING_OUT_OF_DATE and status["3"] == THRESHOLDING_OUT_OF_DATE


def test_deleting_the_last_criterion_makes_the_new_last_feed_the_envelope(chain_of_three):
    store, name = chain_of_three
    criterion_changes.delete_criterion(store, name, "3")
    assert criterion_status(store, name) == {"1": CURRENT, "2": CURRENT}
    assert stage_status(store, name) == {**ALL_CURRENT, "exporting": "out_of_date", "massing": "out_of_date"}
    choice = choose_stages(store, name, ["exporting", "massing"])
    assert (choice.stages, choice.start_from, choice.trace_criteria) == (["exporting", "massing"], "exporting", [])


def test_a_test_surface_change_dates_only_the_criteria_using_it(chain_of_three):
    store, name = chain_of_three
    revision = store.read_project_json(name).inputs_revision
    # another file under the stored name of criterion 2's file: it replaces it
    surface_sets.add_criterion_test_surface(store, name, "2", "surface_2.ply", box_bytes([2, 1, 0], extents=(4, 4, 0.1)))
    assert store.read_project_json(name).inputs_revision == revision
    assert criterion_status(store, name) == {"1": CURRENT, "2": ANALYSIS_OUT_OF_DATE, "3": THRESHOLDING_OUT_OF_DATE}


def test_a_shared_setting_dates_everything(chain_of_three):
    store, name = chain_of_three
    change_shared_setting(store, name, voxel_size=2.0)
    assert criterion_status(store, name) == {"1": ANALYSIS_OUT_OF_DATE, "2": ANALYSIS_OUT_OF_DATE, "3": ANALYSIS_OUT_OF_DATE}
    assert stage_status(store, name) == {stage: "out_of_date" for stage in PIPELINE_STAGES}


def test_a_new_maximum_volume_dates_everything(chain_of_three):
    store, name = chain_of_three
    input_file_changes.add_input(store, name, "max_volume", "second.ply", box_bytes([30, 0, 5]))
    assert criterion_status(store, name) == {"1": ANALYSIS_OUT_OF_DATE, "2": ANALYSIS_OUT_OF_DATE, "3": ANALYSIS_OUT_OF_DATE}


def test_the_flat_status_aggregates_the_criteria(chain_of_three):
    store, name = chain_of_three
    criterion_changes.update_criterion(store, name, "3", values={"performance_kept": 0.3})
    assert stage_status(store, name) == {
        "preprocessing": "current", "thresholding": "out_of_date", "exporting": "out_of_date", "massing": "out_of_date"}
    (store.open(name) / "run" / "criteria" / "2" / "preprocessing" / "manifest.json").unlink()
    assert criterion_status(store, name) == {
        "1": CURRENT, "2": {"preprocessing": "missing", "thresholding": "out_of_date"}, "3": THRESHOLDING_OUT_OF_DATE}
    assert stage_status(store, name) == {
        "preprocessing": "missing", "thresholding": "out_of_date", "exporting": "out_of_date", "massing": "out_of_date"}


def test_with_no_criterion_on_there_is_no_criterion_status_and_the_analysis_is_missing(chain_of_three):
    store, name = chain_of_three
    for criterion_id in ("1", "2", "3"):
        criterion_changes.update_criterion(store, name, criterion_id, bypassed=True)
    assert criterion_status(store, name) == {}
    assert stage_status(store, name) == {
        "preprocessing": "missing", "thresholding": "missing", "exporting": "out_of_date", "massing": "out_of_date"}


def test_choose_stages_traces_only_the_changed_criteria(chain_of_three):
    store, name = chain_of_three
    criterion_changes.update_criterion(store, name, "2", values={"edge_taper": 1.0})
    choice = choose_stages(store, name, ["exporting", "massing"])
    assert (choice.stages, choice.start_from, choice.trace_criteria) == (list(PIPELINE_STAGES), "preprocessing", ["2"])
    assert choice.criterion_stages == {"1": [], "2": ["preprocessing", "thresholding"], "3": ["thresholding"]}
    assert choice.produce_for_engine == ["exporting", "massing"]
    assert choice.threshold_from is None        # thresholding starts at the first traced criterion anyway


def test_choose_stages_rethresholds_an_earlier_criterion_while_tracing_a_later_one(chain_of_three):
    store, name = chain_of_three
    criterion_changes.update_criterion(store, name, "1", values={"performance_kept": 0.3})       # its thresholding, then the ones after it
    surface_sets.add_criterion_test_surface(store, name, "3", "surface_3.ply", box_bytes([3, 1, 0], extents=(4, 4, 0.1)))     # its preprocessing
    choice = choose_stages(store, name, ["thresholding"])
    assert (choice.stages, choice.start_from, choice.trace_criteria, choice.threshold_from) == (
        ["preprocessing", "thresholding"], "preprocessing", ["3"], "1")
    assert choice.criterion_stages == {"1": ["thresholding"], "2": ["thresholding"], "3": ["preprocessing", "thresholding"]}


def test_choose_stages_rethresholds_from_the_last_criterion_when_only_its_carving_rule_changed(chain_of_three):
    store, name = chain_of_three
    criterion_changes.update_criterion(store, name, "3", values={"performance_kept": 0.3})
    choice = choose_stages(store, name, ["thresholding"])
    assert (choice.stages, choice.start_from, choice.trace_criteria, choice.threshold_from) == (
        ["thresholding"], "thresholding", [], "3")
    assert choice.criterion_stages == {"1": [], "2": [], "3": ["thresholding"]}
    assert choose_stages(store, name, ["preprocessing"]).stages == []


def test_choose_stages_rethresholds_the_whole_chain_when_the_first_criterions_carving_rule_changed(chain_of_three):
    store, name = chain_of_three
    criterion_changes.update_criterion(store, name, "1", values={"performance_kept": 0.3})
    choice = choose_stages(store, name, ["thresholding"])
    assert (choice.stages, choice.start_from, choice.trace_criteria, choice.threshold_from) == (
        ["thresholding"], "thresholding", [], None)         # run_chain thresholds every criterion without threshold_from
    assert choice.criterion_stages == {"1": ["thresholding"], "2": ["thresholding"], "3": ["thresholding"]}


def test_a_run_of_the_chosen_stages_brings_every_criterion_back(chain_of_three):
    store, name = chain_of_three
    criterion_changes.update_criterion(store, name, "2", values={"edge_taper": 1.0})
    engine = FakeEngine()
    run_and_wait(make_worker(store, handle_request=engine), name, ["exporting", "massing"])
    assert (engine.requests[0].start_from, engine.requests[0].trace_criteria) == ("preprocessing", ["2"])
    assert criterion_status(store, name) == {"1": CURRENT, "2": CURRENT, "3": CURRENT}
    assert stage_status(store, name) == ALL_CURRENT


def test_recording_stages_keeps_each_criterions_settings_and_test_surfaces(chain_of_three):
    store, name = chain_of_three
    criterion_changes.update_criterion(store, name, "3", values={"performance_kept": 0.3})
    choice = choose_stages(store, name, ["thresholding"])
    settings = run_settings(store, name)
    run_folder = store.open(name) / "run"
    assert choice.criterion_stages == {"1": [], "2": [], "3": ["thresholding"]}
    write_fake_stage_output(run_folder, "thresholding", criterion_ids=["3"])     # as the engine rethresholds from criterion 3
    record_stages(store, name, choice, settings)
    records = store.read_project_json(name).criterion_records
    assert records["3"]["thresholding"].config == project_config.read_stored_config(store, name, "3")
    assert records["3"]["thresholding"].config["performance_kept"] == 0.3
    assert records["2"]["thresholding"].test_surfaces_fingerprint == test_surfaces.fingerprint(store.open(name), "2")
    assert records["2"]["thresholding"].manifest_run_id == run_id_in(run_folder / "criteria" / "2" / "thresholding")
    assert criterion_status(store, name) == {"1": CURRENT, "2": CURRENT, "3": CURRENT}


def test_forgetting_a_criterion_stage_removes_it_for_the_criteria_named(chain_of_three):
    store, name = chain_of_three
    forget_stages(store, name, ["thresholding"], {"2": ["thresholding"], "3": ["thresholding"]})
    assert criterion_status(store, name) == {"1": CURRENT, "2": {"preprocessing": "current", "thresholding": "missing"},
                                             "3": {"preprocessing": "current", "thresholding": "missing"}}
    forget_stages(store, name, ["preprocessing"])        # no criteria named: every criterion
    assert {criterion_id: sorted(records) for criterion_id, records in store.read_project_json(name).criterion_records.items()} == {
        "1": ["thresholding"], "2": [], "3": []}


# ---- Missing inputs ----

def test_missing_inputs_lists_the_roles_without_a_joined_file(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "p", "daylight")
    assert missing_inputs(store, "p") == ["max_volume", "test_surfaces:1"]
    surface_sets.add_criterion_test_surface(store, "p", "1", "surface.ply", box_bytes([0, 0, 0], extents=(6, 6, 0.1)))
    assert missing_inputs(store, "p") == ["max_volume"]


def test_missing_inputs_names_the_weather_file_for_a_mode_that_reads_one(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "p", "time-based")
    assert missing_inputs(store, "p") == ["max_volume", "test_surfaces:1", "weather"]
    input_file_changes.add_input(store, "p", "weather", "weather.epw", BUNDLED_EPW.read_bytes())
    assert missing_inputs(store, "p") == ["max_volume", "test_surfaces:1"]


# ---- The optional context and terrain inputs ----

def test_optional_roles_are_not_missing_inputs(project_with_inputs):
    store, name = project_with_inputs
    assert missing_inputs(store, name) == []


def test_removing_the_context_drops_the_path_and_marks_the_run_out_of_date(project_with_inputs):
    store, name = project_with_inputs
    input_file_changes.add_input(store, name, "context", "ctx.ply", box_bytes([30, 0, 5]))
    worker = make_worker(store)
    run_and_wait(worker, name, ["preprocessing"])
    assert stage_status(store, name)["preprocessing"] == "current"
    input_file_changes.remove_input(store, name, "context", "ctx.ply")
    assert project_config.load_project_config(store, name).context_path is None
    assert stage_status(store, name)["preprocessing"] == "out_of_date"
    assert run_and_wait(worker, name, ["preprocessing"]).stages == ["preprocessing"]
    assert stage_status(store, name)["preprocessing"] == "current"


def _features(sea_squares, sea_name="Sea", sea_colour="#3366aa"):
    return ViewFeaturesBody(features=[
        ViewFeatureJson(id=1, name="Hills", colour="#81b29a", squares=[(20, 16), (21, 16)]),
        ViewFeatureJson(id=2, name=sea_name, colour=sea_colour, squares=sea_squares)])


def test_a_features_squares_date_only_the_criteria_that_pick_it_and_a_rename_or_colour_dates_none(project_with_inputs):
    """Two Views criteria after a recorded run, the second picking the sea: one more square of the sea dates the second's
    analysis and leaves the first current; a rename and a colour change of the sea date nothing. The run records the picks."""
    store, name = project_with_inputs
    sea = [(100, 12), (101, 12)]
    save_view_features(store, name, _features(sea))
    for number, picks in ((2, [1]), (3, [2])):
        entry = criterion_changes.add_criterion(store, name, "view")
        surface_sets.add_criterion_test_surface(store, name, entry.id, f"surface_{number}.ply", box_bytes([number, 0, 0], extents=(6, 6, 0.1)))
        pick_view_features(store, name, entry.id, picks)
    write_fake_chain_run(store, name, ["1", "2", "3"])
    assert criterion_status(store, name) == {"1": CURRENT, "2": CURRENT, "3": CURRENT}
    records = store.read_project_json(name).criterion_records
    assert (records["2"]["preprocessing"].view_feature_ids, records["3"]["preprocessing"].view_feature_ids) == ([1], [2])
    assert records["1"]["preprocessing"].view_feature_ids is None and records["3"]["thresholding"].view_feature_ids is None
    save_view_features(store, name, _features(sea, sea_name="Bay", sea_colour="#1D9E75"))
    assert criterion_status(store, name) == {"1": CURRENT, "2": CURRENT, "3": CURRENT}
    assert stage_status(store, name) == ALL_CURRENT
    save_view_features(store, name, _features([*sea, (102, 12)]))
    assert criterion_status(store, name) == {"1": CURRENT, "2": CURRENT, "3": ANALYSIS_OUT_OF_DATE}


@pytest.mark.parametrize("left_without", ["deleted", "unticked"])
def test_a_criterion_left_without_a_feature_with_squares_is_out_of_date(project_with_inputs, left_without):
    """A Views criterion that picks only the sea, after a recorded run: the sea deleted, or unticked, leaves it without a region, and
    its analysis is out of date (a run then refuses it); the criterion that picks the hills stays current."""
    store, name = project_with_inputs
    save_view_features(store, name, _features([(100, 12), (101, 12)]))
    for number, picks in ((2, [1]), (3, [2])):
        entry = criterion_changes.add_criterion(store, name, "view")
        surface_sets.add_criterion_test_surface(store, name, entry.id, f"surface_{number}.ply", box_bytes([number, 0, 0], extents=(6, 6, 0.1)))
        pick_view_features(store, name, entry.id, picks)
    write_fake_chain_run(store, name, ["1", "2", "3"])
    assert criterion_status(store, name) == {"1": CURRENT, "2": CURRENT, "3": CURRENT}
    if left_without == "deleted":
        save_view_features(store, name, ViewFeaturesBody(features=_features([]).features[:1]))
        assert store.read_project_json(name).criteria[2].view_feature_ids == []
    else:
        pick_view_features(store, name, "3", [])
    assert criterion_status(store, name) == {"1": CURRENT, "2": CURRENT, "3": ANALYSIS_OUT_OF_DATE}


def test_a_run_records_the_features_it_wrote_with_the_preprocessing_of_a_views_criterion(project_with_inputs):
    store, name = project_with_inputs
    save_view_features(store, name, _features([(100, 12)]))
    criterion_changes.update_criterion(store, name, "1", values={"mode": "view"})
    pick_view_features(store, name, "1", [2, 1])
    settings = run_settings(store, name)
    assert settings.view_feature_ids == {"1": [2, 1]}
    choice = choose_stages(store, name, ["thresholding"])
    for stage in choice.stages:
        write_fake_stage_output(store.open(name) / "run", stage)
    record_stages(store, name, choice, settings)
    records = store.read_project_json(name).criterion_records["1"]
    assert records["preprocessing"].view_feature_ids == [2, 1] and records["thresholding"].view_feature_ids is None


def test_a_tick_puts_a_sun_based_criterion_out_of_date_and_not_a_views_one(project_with_inputs):
    """A Views criterion (picking the sea) and a daylight criterion after it, after a recorded run: ticking the painted hills dates
    the daylight criterion and leaves the Views one current; renaming the ticked hills dates nothing; painting them dates the
    daylight criterion again and not the Views one."""
    store, name = project_with_inputs
    hills = [(20, 16), (21, 16)]
    save_view_features(store, name, _features([(100, 12)]))
    criterion_changes.update_criterion(store, name, "1", values={"mode": "view"})
    pick_view_features(store, name, "1", [2])
    entry = criterion_changes.add_criterion(store, name, "daylight")
    surface_sets.add_criterion_test_surface(store, name, entry.id, "surface_2.ply", box_bytes([2, 0, 0], extents=(6, 6, 0.1)))
    write_fake_chain_run(store, name, ["1", "2"])
    assert criterion_status(store, name) == {"1": CURRENT, "2": CURRENT}

    def save_hills(squares, hills_name="Hills", ticked=True):
        body = _features([(100, 12)])
        body.features[0] = ViewFeatureJson(id=1, name=hills_name, colour="#81b29a", squares=squares, blocks_sun_and_sky=ticked)
        save_view_features(store, name, body)

    save_hills(hills)
    assert criterion_status(store, name) == {"1": CURRENT, "2": ANALYSIS_OUT_OF_DATE}
    write_fake_chain_run(store, name, ["1", "2"])
    save_hills(hills, hills_name="Ridge")
    assert criterion_status(store, name) == {"1": CURRENT, "2": CURRENT}
    save_hills([*hills, (22, 16)])
    assert criterion_status(store, name) == {"1": CURRENT, "2": ANALYSIS_OUT_OF_DATE}


def test_an_unticked_feature_no_criterion_picks_dates_nothing_when_painted_renamed_or_recoloured(project_with_inputs):
    store, name = project_with_inputs
    save_view_features(store, name, _features([(100, 12)]))
    criterion_changes.update_criterion(store, name, "1", values={"mode": "view"})
    pick_view_features(store, name, "1", [2])
    entry = criterion_changes.add_criterion(store, name, "daylight")
    surface_sets.add_criterion_test_surface(store, name, entry.id, "surface_2.ply", box_bytes([2, 0, 0], extents=(6, 6, 0.1)))
    write_fake_chain_run(store, name, ["1", "2"])
    body = _features([(100, 12)])
    body.features[0] = ViewFeatureJson(id=1, name="Ridge", colour="#f2cc8f", squares=[(20, 16), (21, 16), (22, 16)])
    save_view_features(store, name, body)
    assert criterion_status(store, name) == {"1": CURRENT, "2": CURRENT}
    assert stage_status(store, name) == ALL_CURRENT
