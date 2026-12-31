"""The run worker of the local web service: one run at a time, events for late readers, cancel and failures."""
import json
import threading
from pathlib import Path

import pytest

from local_web_test_support import (
    ALL_CURRENT, ALL_MISSING, FakeEngine, WaitsForCancel, box_bytes, change_settings, make_worker, run_and_wait,
    run_id_in, wait_until_finished,
)
from urbansolarcarver.errors import ConfigError, ConfigFieldError, InputError, StageChainError, ViewRegionTooSmallError
from urbansolarcarver.local_web_service import (
    criterion_changes, input_file_changes, new_projects, project_config, run_worker as run_worker_module, surface_sets,
)
from urbansolarcarver.local_web_service.projects import ProjectStore
from urbansolarcarver.local_web_service.run_worker import MissingInputs, RunConflict, RunWorker
from urbansolarcarver.local_web_service.stage_records import choose_stages, criterion_status, stage_status
from urbansolarcarver.settings.stage_settings import PIPELINE_STAGES
from urbansolarcarver.run_context import criterion_context, report_issue, report_progress, run_context, stage_context


def start_blocked_run(worker, name, produce):
    handler = worker._handle_request
    reply = worker.start(name, produce)
    assert handler.started.wait(10)
    return reply


def test_interrupted_run_makes_the_next_run_complete(project_with_inputs):
    store, name = project_with_inputs
    worker = make_worker(store)
    run_and_wait(worker, name, ["thresholding"])
    change_settings(store, name, voxel_size=2.0)
    blocked_worker = make_worker(store, handle_request=WaitsForCancel())
    reply = start_blocked_run(blocked_worker, name, ["thresholding"])
    # as after a service stopped mid-run: the stages being run have no record
    assert store.read_project_json(name).stage_records == {}
    assert stage_status(store, name) == ALL_MISSING
    assert blocked_worker.cancel(reply.run_id)
    wait_until_finished(blocked_worker, reply.run_id)
    assert choose_stages(store, name, ["thresholding"]).stages == ["preprocessing", "thresholding"]


def test_second_start_while_running_is_a_conflict(project_with_inputs):
    store, name = project_with_inputs
    worker = make_worker(store, handle_request=WaitsForCancel())
    reply = start_blocked_run(worker, name, ["thresholding"])
    assert worker.active_project() == name
    with pytest.raises(RunConflict) as conflict:
        worker.start(name, ["thresholding"])
    assert conflict.value.status_code == 409
    worker.cancel(reply.run_id)
    wait_until_finished(worker, reply.run_id)
    assert worker.active_project() is None


def test_a_conflict_is_reported_before_missing_inputs_of_another_project(project_with_inputs):
    store, name = project_with_inputs
    new_projects.create_project(store, "empty", "daylight")
    worker = make_worker(store, handle_request=WaitsForCancel())
    reply = start_blocked_run(worker, name, ["thresholding"])
    with pytest.raises(RunConflict):
        worker.start("empty", ["thresholding"])
    worker.cancel(reply.run_id)
    wait_until_finished(worker, reply.run_id)


def test_missing_inputs_are_named(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "p", "time-based")
    worker = make_worker(store)
    with pytest.raises(MissingInputs) as missing:
        worker.start("p", ["thresholding"])
    assert missing.value.roles == ["max_volume", "test_surfaces:1", "weather"]
    assert missing.value.status_code == 422
    assert worker.active_project() is None
    assert store.read_project_json("p").stage_records == {}


def test_the_engine_is_asked_for_the_chosen_stages_with_the_device_of_the_worker(project_with_inputs):
    store, name = project_with_inputs
    engine = FakeEngine()
    worker = make_worker(store, handle_request=engine, device="cpu")
    assert project_config.read_stored_config(store, name)["device"] == "auto"     # the device stored at the last save is not the run's
    run_and_wait(worker, name, ["thresholding"])
    change_settings(store, name, floor_height=4.0)
    run_and_wait(worker, name, ["exporting", "massing"])
    first, second = engine.requests
    assert (first.produce, first.start_from, first.overrides) == (["thresholding"], "preprocessing", {"device": "cpu"})
    assert (second.produce, second.start_from) == (["exporting", "massing"], "exporting")
    assert first.config == str(store.open(name) / "config.yaml")
    assert first.run_folder == str(store.open(name) / "run")


def test_events_reach_a_late_reader_in_order(project_with_inputs):
    store, name = project_with_inputs
    worker = make_worker(store)
    reply = run_and_wait(worker, name, ["thresholding"])
    state = worker.run_state(reply.run_id)
    assert state.finished and (state.run_id, state.project, state.stages) == (reply.run_id, name, ["preprocessing", "thresholding"])
    events = state.wait_for_events(0, 0)
    assert events == [
        {"type": "stage_progress", "stage": "preprocessing", "criterion": "1", "done": 0, "total": 1},
        {"type": "issue", "stage": "preprocessing", "criterion": "1", "code": "fake_issue", "message": "preprocessing noticed something",
         "values": {"count": 2}},
        {"type": "stage_progress", "stage": "preprocessing", "criterion": "1", "done": 1, "total": 1},
        {"type": "stage_progress", "stage": "thresholding", "criterion": "1", "done": 0, "total": 1},
        {"type": "stage_progress", "stage": "thresholding", "criterion": "1", "done": 1, "total": 1},
        {"type": "run_finished", "stages": ["preprocessing", "thresholding"], "files": []},
    ]
    assert state.wait_for_events(3, 0) == events[3:]        # a reader that saw three events gets the rest
    assert state.wait_for_events(len(events), 0) == []      # and nothing once it has seen them all


def test_a_reader_blocks_until_the_next_event(project_with_inputs):
    store, name = project_with_inputs
    worker = make_worker(store, handle_request=WaitsForCancel())
    reply = start_blocked_run(worker, name, ["thresholding"])
    state = worker.run_state(reply.run_id)
    assert state.wait_for_events(0, 0.05) == [] and not state.finished      # the timeout passes with nothing new
    reader_result = []
    reader = threading.Thread(target=lambda: reader_result.extend(state.wait_for_events(0, 10)))
    reader.start()
    worker.cancel(reply.run_id)
    reader.join(10)
    assert reader_result == [{"type": "run_cancelled"}]


def test_a_finished_run_lists_the_result_files_that_exist(project_with_inputs):
    store, name = project_with_inputs
    worker = make_worker(store)
    run_and_wait(worker, name, ["thresholding"])
    reply = run_and_wait(worker, name, ["exporting", "massing"])
    final_event = worker.run_state(reply.run_id).events[-1]
    assert final_event == {"type": "run_finished", "stages": ["exporting", "massing"], "files": [
        "exporting/export.ply", "massing/plates.json", "massing/plates.obj", "run_report.md"]}


def test_the_result_files_include_the_plates_in_the_chosen_format(project_with_inputs):
    store, name = project_with_inputs
    fake_engine = FakeEngine()

    def engine_writing_glb_plates(request, session, context):
        fake_engine(request, session, context)
        (Path(request.run_folder) / "massing" / "plates.glb").write_bytes(b"glTF")     # as massing does with final_mesh_format glb

    worker = make_worker(store, handle_request=engine_writing_glb_plates)
    reply = run_and_wait(worker, name, ["exporting", "massing"])
    final_event = worker.run_state(reply.run_id).events[-1]
    assert final_event["type"] == "run_finished" and final_event["files"] == [
        "exporting/export.ply", "massing/plates.glb", "massing/plates.json", "massing/plates.obj", "run_report.md"]


# ---- Runs of a chain ----

@pytest.fixture
def chain_of_two(project_with_inputs):
    """The project with criterion "1" and a criterion "2" that protects its own file, before any run: the store and the name."""
    store, name = project_with_inputs
    entry = criterion_changes.add_criterion(store, name, "daylight")
    surface_sets.add_criterion_test_surface(store, name, entry.id, "surface_2.ply", box_bytes([2, 0, 0], extents=(6, 6, 0.1)))
    return store, name


CURRENT = {"preprocessing": "current", "thresholding": "current"}


def test_a_run_of_two_criteria_records_both_and_builds_from_the_last(chain_of_two):
    store, name = chain_of_two
    engine = FakeEngine()
    reply = run_and_wait(make_worker(store, handle_request=engine), name, ["exporting", "massing"])
    both = ["preprocessing", "thresholding"]
    assert reply.stages == list(PIPELINE_STAGES) and reply.criterion_stages == {"1": both, "2": both}
    request, = engine.requests
    assert (request.start_from, request.trace_criteria, request.threshold_from_criterion) == ("preprocessing", ["1", "2"], None)
    assert criterion_status(store, name) == {"1": CURRENT, "2": CURRENT} and stage_status(store, name) == ALL_CURRENT
    run_folder = store.open(name) / "run"
    last_thresholding = run_id_in(run_folder / "criteria" / "2" / "thresholding")
    for stage in ("exporting", "massing"):         # built from the last criterion
        assert json.loads((run_folder / stage / "manifest.json").read_text(encoding="utf-8"))["upstream_run_id"] == last_thresholding
    project_json = store.read_project_json(name)
    assert sorted(project_json.criterion_records) == ["1", "2"]
    assert project_json.criterion_records["2"]["thresholding"].manifest_run_id == last_thresholding
    assert project_json.stage_records["massing"].config == project_config.read_stored_config(store, name, "2")


def test_a_second_run_traces_only_the_changed_criterion(chain_of_two):
    store, name = chain_of_two
    engine = FakeEngine()
    worker = make_worker(store, handle_request=engine)
    run_and_wait(worker, name, ["exporting", "massing"])
    run_folder = store.open(name) / "run"
    first_preprocessing = run_id_in(run_folder / "criteria" / "1" / "preprocessing")
    first_thresholding = run_id_in(run_folder / "criteria" / "1" / "thresholding")
    criterion_changes.update_criterion(store, name, "2", values={"edge_taper": 1.0})
    reply = run_and_wait(worker, name, ["exporting", "massing"])
    assert engine.requests[1].trace_criteria == ["2"] and engine.requests[1].start_from == "preprocessing"
    assert reply.criterion_stages == {"1": [], "2": ["preprocessing", "thresholding"]}
    assert run_id_in(run_folder / "criteria" / "1" / "preprocessing") == first_preprocessing
    assert run_id_in(run_folder / "criteria" / "1" / "thresholding") == first_thresholding    # decided before criterion 2: kept
    assert criterion_status(store, name) == {"1": CURRENT, "2": CURRENT} and stage_status(store, name) == ALL_CURRENT


def test_a_threshold_change_reruns_only_that_criterion_and_the_ones_after(chain_of_two):
    store, name = chain_of_two
    engine = FakeEngine()
    worker = make_worker(store, handle_request=engine)
    run_and_wait(worker, name, ["exporting", "massing"])
    run_folder = store.open(name) / "run"
    first_before = {stage: run_id_in(run_folder / "criteria" / "1" / stage) for stage in ("preprocessing", "thresholding")}
    records_before = store.read_project_json(name).criterion_records["1"]
    criterion_changes.update_criterion(store, name, "2", values={"performance_kept": 0.3})
    reply = run_and_wait(worker, name, ["exporting", "massing"])
    request = engine.requests[1]
    assert (request.start_from, request.trace_criteria, request.threshold_from_criterion) == ("thresholding", None, "2")
    assert reply.criterion_stages == {"1": [], "2": ["thresholding"]}
    assert {stage: run_id_in(run_folder / "criteria" / "1" / stage) for stage in first_before} == first_before
    assert store.read_project_json(name).criterion_records["1"] == records_before
    assert criterion_status(store, name) == {"1": CURRENT, "2": CURRENT} and stage_status(store, name) == ALL_CURRENT


def test_one_run_brings_back_an_earlier_thresholding_and_a_later_preprocessing(chain_of_two):
    store, name = chain_of_two
    engine = FakeEngine()
    worker = make_worker(store, handle_request=engine)
    run_and_wait(worker, name, ["exporting", "massing"])
    criterion_changes.update_criterion(store, name, "1", values={"performance_kept": 0.3})       # its thresholding, and so the one after it
    surface_sets.add_criterion_test_surface(store, name, "2", "surface_3.ply", box_bytes([3, 0, 0], extents=(6, 6, 0.1)))     # its preprocessing
    assert criterion_status(store, name) == {
        "1": {"preprocessing": "current", "thresholding": "out_of_date"},
        "2": {"preprocessing": "out_of_date", "thresholding": "out_of_date"}}
    first_preprocessing = run_id_in(store.open(name) / "run" / "criteria" / "1" / "preprocessing")
    reply = run_and_wait(worker, name, ["exporting", "massing"])
    request = engine.requests[1]
    assert (request.start_from, request.trace_criteria, request.threshold_from_criterion) == ("preprocessing", ["2"], "1")
    assert reply.criterion_stages == {"1": ["thresholding"], "2": ["preprocessing", "thresholding"]}
    assert run_id_in(store.open(name) / "run" / "criteria" / "1" / "preprocessing") == first_preprocessing
    assert criterion_status(store, name) == {"1": CURRENT, "2": CURRENT} and stage_status(store, name) == ALL_CURRENT


def test_progress_events_name_the_criterion(chain_of_two):
    store, name = chain_of_two
    worker = make_worker(store)
    reply = run_and_wait(worker, name, ["exporting"])
    events = worker.run_state(reply.run_id).events
    assert not [event for event in events if event.get("stage") == "criteria"]       # the engine's count of the criteria is not forwarded
    progress = [(event["stage"], event["criterion"]) for event in events if event["type"] == "stage_progress" and event["done"] == 0]
    assert progress == [("preprocessing", "1"), ("thresholding", "1"), ("preprocessing", "2"), ("thresholding", "2"), ("exporting", None)]
    issues = [event for event in events if event["type"] == "issue"]
    assert [(event["stage"], event["criterion"]) for event in issues] == [("preprocessing", "1"), ("preprocessing", "2")]
    assert events[-1]["type"] == "run_finished"


def test_an_event_outside_the_criteria_names_none_and_any_stage_is_forwarded(project_with_inputs):
    store, name = project_with_inputs

    def engine_with_an_unknown_stage(request, session, context):
        with run_context(context):
            with stage_context("thresholding"):
                report_issue("early", "Before any criterion.")
            with criterion_context("2"), stage_context("something else"):
                report_progress(1, 2)
                report_issue("odd", "Of a stage the service does not know.")
            with stage_context("exporting"):
                report_issue("leaf", "Of the whole chain.")
        raise RuntimeError("stop here")

    worker = make_worker(store, handle_request=engine_with_an_unknown_stage)
    reply = run_and_wait(worker, name, ["thresholding"])
    events = worker.run_state(reply.run_id).events
    assert [(event["type"], event["stage"], event["criterion"]) for event in events[:-1]] == [
        ("issue", "thresholding", None), ("stage_progress", "something else", "2"), ("issue", "something else", "2"),
        ("issue", "exporting", None)]
    assert events[-1]["type"] == "run_failed"


def test_a_run_refuses_without_test_surfaces_in_an_active_criterion(chain_of_two):
    store, name = chain_of_two
    criterion_changes.update_criterion(store, name, "2", name="East facade")
    surface_sets.remove_criterion_test_surface(store, name, "2", "surface_2.ply")
    engine = FakeEngine()
    worker = make_worker(store, handle_request=engine)
    with pytest.raises(MissingInputs) as refused:
        worker.start(name, ["thresholding"])
    assert str(refused.value) == "Choose test surfaces for East facade." and refused.value.status_code == 422
    assert refused.value.roles == ["test_surfaces:2"]
    assert engine.requests == [] and worker.active_project() is None
    assert store.read_project_json(name).criterion_records == {}
    criterion_changes.update_criterion(store, name, "2", bypassed=True)       # a criterion that is off protects nothing and needs nothing
    assert run_and_wait(worker, name, ["thresholding"]).status == "started"


def test_a_run_refuses_with_no_criterion_on(chain_of_two):
    store, name = chain_of_two
    for criterion_id in ("1", "2"):
        criterion_changes.update_criterion(store, name, criterion_id, bypassed=True)
    engine = FakeEngine()
    worker = make_worker(store, handle_request=engine)
    with pytest.raises(MissingInputs) as refused:
        worker.start(name, ["thresholding"])
    assert str(refused.value) == "Turn on a criterion to run." and refused.value.status_code == 422
    assert refused.value.roles == ["criteria"]
    assert engine.requests == [] and worker.active_project() is None


def test_the_refusals_name_every_missing_input(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "p", "time-based")
    with pytest.raises(MissingInputs) as refused:
        make_worker(store).start("p", ["thresholding"])
    assert str(refused.value) == ("Upload the missing input files first: max_volume, weather. "
                                  f"Choose test surfaces for {store.criteria('p')[0].name}.")


def _break_the_stored_settings_of(store, name, criterion_id):
    """Give a criterion stored settings that do not validate, as a hand edit of project.json would."""
    project_json = store.read_project_json(name)
    next(entry for entry in project_json.criteria if entry.id == criterion_id).settings["start_month"] = 13
    store.write_project_json(name, project_json)


def test_a_run_needs_the_weather_file_when_a_later_criterion_reads_one(project_with_inputs):
    store, name = project_with_inputs
    worker = make_worker(store)
    run_and_wait(worker, name, ["thresholding"])
    records_before = store.read_project_json(name).criterion_records
    entry = criterion_changes.add_criterion(store, name, "benefit")
    surface_sets.add_criterion_test_surface(store, name, entry.id, "surface_2.ply", box_bytes([0, 0, 20], extents=(2, 2, 0.1)))
    engine = FakeEngine()
    with pytest.raises(MissingInputs) as refused:
        make_worker(store, handle_request=engine).start(name, ["exporting"])
    assert refused.value.roles == ["weather"] and str(refused.value) == "Upload the missing input files first: weather."
    assert engine.requests == [] and store.read_project_json(name).criterion_records == records_before    # nothing was forgotten


def test_a_bypassed_criterion_takes_no_part_in_the_checks_a_run_starts_with(project_with_inputs):
    store, name = project_with_inputs
    criterion_changes.update_criterion(store, name, "1", values={"mode": "benefit"})
    entry = criterion_changes.add_criterion(store, name, "daylight")
    surface_sets.add_criterion_test_surface(store, name, entry.id, "surface_2.ply", box_bytes([0, 0, 20], extents=(2, 2, 0.1)))
    criterion_changes.update_criterion(store, name, "1", bypassed=True)
    _break_the_stored_settings_of(store, name, "1")
    reply = run_and_wait(make_worker(store), name, ["exporting"])     # no weather file, and criterion 1 does not validate
    assert reply.status == "started" and reply.criterion_stages == {"2": ["preprocessing", "thresholding"]}


def test_a_criterion_that_is_on_and_does_not_validate_refuses_the_run(chain_of_two):
    store, name = chain_of_two
    _break_the_stored_settings_of(store, name, "2")
    engine = FakeEngine()
    with pytest.raises(ConfigError) as refused:
        make_worker(store, handle_request=engine).start(name, ["thresholding"])
    assert [error.field for error in refused.value.errors] == ["start_month"]
    assert refused.value.criterion == "2"       # the refusal names the criterion whose settings it comes from
    assert engine.requests == []


def test_with_no_criterion_on_the_run_says_so_whatever_the_stored_settings(chain_of_two):
    store, name = chain_of_two
    for criterion_id in ("1", "2"):
        criterion_changes.update_criterion(store, name, criterion_id, bypassed=True)
    _break_the_stored_settings_of(store, name, "1")
    with pytest.raises(MissingInputs) as refused:
        make_worker(store).start(name, ["thresholding"])
    assert str(refused.value) == "Turn on a criterion to run." and refused.value.roles == ["criteria"]


class CountingSession:
    """A session that counts its releases; ``instances`` collects every one created."""

    def __init__(self, instances):
        self.released = 0
        instances.append(self)

    def release_memory(self):
        self.released += 1


def test_cancel_gives_run_cancelled_and_leaves_the_stages_missing(project_with_inputs):
    store, name = project_with_inputs
    released_sessions = []
    worker = RunWorker(store, "cpu", handle_request=WaitsForCancel(),
                       session_factory=lambda device: CountingSession(released_sessions))
    reply = start_blocked_run(worker, name, ["thresholding"])
    assert worker.cancel(reply.run_id)
    events = wait_until_finished(worker, reply.run_id)
    assert events[-1] == {"type": "run_cancelled"}
    assert stage_status(store, name) == ALL_MISSING
    assert released_sessions[0].released == 1


class StopsAfter(FakeEngine):
    """FakeEngine that runs *stop* (given the context) the first time the progress of *label* counts something done."""

    def __init__(self, label, stop=lambda context: context.cancel()):
        super().__init__()
        self._label, self._stop = label, stop

    def __call__(self, request, session, context):
        forward_progress = context.on_progress

        def on_progress(stage, done, total):
            forward_progress(stage, done, total)
            if stage == self._label and done > 0 and self._stop is not None:
                stop, self._stop = self._stop, None
                stop(context)

        context.on_progress = on_progress
        super().__call__(request, session, context)


def fail_the_run(context):
    raise RuntimeError("out of memory")


MISSING = {"preprocessing": "missing", "thresholding": "missing"}


@pytest.mark.parametrize("stop, final_event", [(lambda context: context.cancel(), "run_cancelled"), (fail_the_run, "run_failed")])
def test_a_run_that_stops_keeps_the_records_of_the_criteria_it_finished(chain_of_two, stop, final_event):
    store, name = chain_of_two
    engine = StopsAfter("criteria", stop)       # the first criterion is done
    worker = make_worker(store, handle_request=engine)
    reply = run_and_wait(worker, name, ["exporting", "massing"])
    assert worker.run_state(reply.run_id).events[-1]["type"] == final_event
    assert criterion_status(store, name) == {"1": CURRENT, "2": MISSING}
    run_folder = store.open(name) / "run"
    finished = {stage: run_id_in(run_folder / "criteria" / "1" / stage) for stage in ("preprocessing", "thresholding")}
    next_reply = run_and_wait(worker, name, ["exporting", "massing"])
    assert engine.requests[1].trace_criteria == ["2"]
    assert next_reply.criterion_stages == {"1": [], "2": ["preprocessing", "thresholding"]}
    assert {stage: run_id_in(run_folder / "criteria" / "1" / stage) for stage in finished} == finished
    assert stage_status(store, name) == ALL_CURRENT


def test_a_stopped_run_does_not_record_the_output_of_an_earlier_run(chain_of_two):
    store, name = chain_of_two
    run_and_wait(make_worker(store), name, ["exporting", "massing"])
    criterion_changes.update_criterion(store, name, "1", values={"edge_taper": 1.0})
    criterion_changes.update_criterion(store, name, "2", values={"edge_taper": 1.0})
    run_and_wait(make_worker(store, handle_request=StopsAfter("criteria")), name, ["exporting", "massing"])
    assert criterion_status(store, name) == {"1": CURRENT, "2": MISSING}


def test_a_run_cancelled_after_exporting_keeps_the_envelope(chain_of_two):
    store, name = chain_of_two
    run_and_wait(make_worker(store, handle_request=StopsAfter("exporting")), name, ["exporting", "massing"])
    assert stage_status(store, name) == {**ALL_CURRENT, "massing": "missing"}


def test_cancel_of_an_unknown_or_finished_run_is_false(project_with_inputs):
    store, name = project_with_inputs
    worker = make_worker(store)
    assert not worker.cancel("nothing")
    reply = run_and_wait(worker, name, ["thresholding"])
    assert not worker.cancel(reply.run_id)
    assert worker.run_state("nothing") is None


def test_the_session_is_created_once_and_released_after_every_run(project_with_inputs):
    store, name = project_with_inputs
    created_devices = []
    released = []

    class CountingSession:
        def __init__(self, device):
            created_devices.append(device)

        def release_memory(self):
            released.append(True)

    worker = RunWorker(store, "cpu", handle_request=FakeEngine(), session_factory=CountingSession)
    run_and_wait(worker, name, ["thresholding"])
    change_settings(store, name, performance_kept=0.3)
    run_and_wait(worker, name, ["thresholding"])
    assert created_devices == ["cpu"] and len(released) == 2


@pytest.mark.parametrize("error, error_type", [
    (ConfigError("m", [ConfigFieldError("voxel_size", "too small", "too_small", ("voxel_size",), {"least": 1})]), "ConfigError"),
    (InputError("broken mesh"), "InputError"),
    (StageChainError("rerun preprocessing"), "StageChainError"),
    (ViewRegionTooSmallError("view region 'Sea' holds no cell", region="Sea"), "ViewRegionTooSmallError"),
    (RuntimeError("boom"), "RuntimeError"),
])
def test_failures_become_run_failed_events(project_with_inputs, error, error_type):
    store, name = project_with_inputs
    run_and_wait(make_worker(store), name, ["thresholding"])
    change_settings(store, name, performance_kept=0.3)

    def failing_engine(request, session, context):
        raise error

    worker = make_worker(store, handle_request=failing_engine)
    reply = run_and_wait(worker, name, ["thresholding"])
    last_event = worker.run_state(reply.run_id).events[-1]
    assert last_event["type"] == "run_failed" and last_event["error_type"] == error_type
    if isinstance(error, ConfigError):
        assert last_event["field_errors"] == [{"field": "voxel_size", "message": "too small", "code": "too_small",
                                               "settings": ["voxel_size"], "values": {"least": 1}}]
        assert last_event["message"] == "m"
    else:
        assert last_event["field_errors"] == []
    assert last_event["values"] == ({"region": "Sea"} if error_type == "ViewRegionTooSmallError" else {})
    if isinstance(error, StageChainError):
        assert last_event["message"] == "Results are out of date; run again from the start."
        assert stage_status(store, name) == ALL_MISSING
    else:
        assert last_event["message"] == str(error)
        assert stage_status(store, name)["thresholding"] == "missing" and stage_status(store, name)["preprocessing"] == "current"
    assert worker.active_project() is None
    next_run = worker.start(name, ["thresholding"])      # a failed run does not block the next one
    assert next_run.status == "started"
    wait_until_finished(worker, next_run.run_id)


def test_a_failing_release_of_memory_does_not_block_the_worker(project_with_inputs):
    store, name = project_with_inputs

    class SessionThatFailsToRelease:
        def release_memory(self):
            raise RuntimeError("CUDA error")

    worker = RunWorker(store, "cpu", handle_request=FakeEngine(), session_factory=lambda device: SessionThatFailsToRelease())
    reply = run_and_wait(worker, name, ["thresholding"])
    assert worker.run_state(reply.run_id).events[-1]["type"] == "run_finished"     # the run itself succeeded
    assert worker.active_project() is None
    assert run_and_wait(worker, name, ["exporting"]).status == "started"


def test_a_failure_while_finishing_still_ends_the_run_and_frees_the_worker(project_with_inputs, monkeypatch):
    store, name = project_with_inputs
    run_and_wait(make_worker(store), name, ["thresholding"])
    change_settings(store, name, performance_kept=0.3)

    def engine_with_broken_chain(request, session, context):
        raise StageChainError("rerun preprocessing")

    forget_all_stages = run_worker_module.forget_stages

    def forget_stages_failing_for_the_whole_pipeline(store_, name_, stages, *criterion_stages):
        if len(stages) == len(PIPELINE_STAGES):
            raise OSError("disk error")
        forget_all_stages(store_, name_, stages, *criterion_stages)

    monkeypatch.setattr(run_worker_module, "forget_stages", forget_stages_failing_for_the_whole_pipeline)
    worker = make_worker(store, handle_request=engine_with_broken_chain)
    reply = run_and_wait(worker, name, ["thresholding"])
    last_event = worker.run_state(reply.run_id).events[-1]
    assert (last_event["type"], last_event["error_type"], last_event["message"]) == ("run_failed", "OSError", "disk error")
    assert worker.active_project() is None
    next_run = worker.start(name, ["thresholding"])
    assert next_run.status == "started"
    wait_until_finished(worker, next_run.run_id)


def test_issues_reported_before_a_failure_are_sent_before_run_failed(project_with_inputs):
    store, name = project_with_inputs
    def failing_after_an_issue(request, session, context):
        with run_context(context), stage_context("preprocessing"):
            report_issue("grid_coarse", "The grid is coarse.")
            raise RuntimeError("boom")

    worker = make_worker(store, handle_request=failing_after_an_issue)
    reply = run_and_wait(worker, name, ["thresholding"])
    assert [event["type"] for event in worker.run_state(reply.run_id).events] == ["issue", "run_failed"]


def test_an_engine_that_returns_without_manifests_is_not_recorded_as_current(project_with_inputs):
    store, name = project_with_inputs
    worker = make_worker(store, handle_request=lambda request, session, context: None)
    reply = run_and_wait(worker, name, ["thresholding"])
    assert worker.run_state(reply.run_id).events[-1]["type"] == "run_failed"
    assert stage_status(store, name) == ALL_MISSING


@pytest.mark.slow
def test_real_two_phase_run_on_the_basic_perimeter_block(tmp_path):
    example_folder = Path(__file__).resolve().parent.parent / "examples" / "test_inputs" / "basic_perimeter_block"
    store = ProjectStore(tmp_path / "projects", device="cpu")
    new_projects.create_project(store, "block", "tilted_plane")
    input_file_changes.add_input(store, "block", "max_volume", "maxVolume.ply", (example_folder / "maxVolume.ply").read_bytes())
    surface_sets.add_criterion_test_surface(store, "block", "1", "testSrfs.ply", (example_folder / "testSrfs.ply").read_bytes())
    change_settings(store, "block", voxel_size=2.0)
    worker = RunWorker(store, "cpu")
    run_folder = store.open("block") / "run"

    analysis = worker.start("block", ["thresholding"])
    analysis_events = wait_until_finished(worker, analysis.run_id)
    assert analysis_events[-1]["type"] == "run_finished", analysis_events[-1]
    first_progress = next(event for event in analysis_events if event["type"] == "stage_progress")
    assert (first_progress["stage"], first_progress["criterion"]) == ("preprocessing", "1")
    assert not [event for event in analysis_events if str(event.get("stage")).startswith("criterion")]

    build = worker.start("block", ["exporting", "massing"])
    assert build.stages == ["exporting", "massing"]
    build_events = wait_until_finished(worker, build.run_id)
    assert build_events[-1]["type"] == "run_finished", build_events[-1]
    assert "massing/plates.json" in build_events[-1]["files"]
    assert stage_status(store, "block") == ALL_CURRENT

    change_settings(store, "block", carve_above_min_consecutive=2)
    rerun = worker.start("block", ["thresholding"])
    assert rerun.stages == ["thresholding"]
    assert wait_until_finished(worker, rerun.run_id)[-1]["type"] == "run_finished"
    assert (run_folder / "exporting" / "manifest.json").is_file() and (run_folder / "massing" / "plates.json").is_file()
    assert stage_status(store, "block") == {
        "preprocessing": "current", "thresholding": "current", "exporting": "out_of_date", "massing": "out_of_date"}


@pytest.mark.slow
def test_a_real_daylight_analysis_keeps_its_performance_measure_and_is_current(tmp_path):
    example_folder = Path(__file__).resolve().parent.parent / "examples" / "test_inputs" / "basic_perimeter_block"
    store, name = ProjectStore(tmp_path / "projects", device="cpu"), "block"
    new_projects.create_project(store, name, "daylight")
    input_file_changes.add_input(store, name, "max_volume", "maxVolume.ply", (example_folder / "maxVolume.ply").read_bytes())
    surface_sets.add_criterion_test_surface(store, name, "1", "testSrfs.ply", (example_folder / "testSrfs.ply").read_bytes())
    change_settings(store, name, voxel_size=4.0)
    worker = RunWorker(store, "cpu")
    events = wait_until_finished(worker, worker.start(name, ["thresholding"]).run_id)
    assert events[-1]["type"] == "run_finished", events[-1]
    folder = store.open(name) / "run" / "criteria" / "1" / "preprocessing"
    assert json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["performance_measure_path"] == "performance_measure.npz"
    assert criterion_status(store, name) == {"1": {"preprocessing": "current", "thresholding": "current"}}
    assert worker.start(name, ["thresholding"]).status == "up_to_date"


@pytest.mark.slow
def test_real_run_of_two_criteria_and_one_run_after_a_change_in_each(tmp_path):
    example_folder = Path(__file__).resolve().parent.parent / "examples" / "test_inputs" / "basic_perimeter_block"
    store = ProjectStore(tmp_path / "projects", device="cpu")
    new_projects.create_project(store, "block", "tilted_plane")
    input_file_changes.add_input(store, "block", "max_volume", "maxVolume.ply", (example_folder / "maxVolume.ply").read_bytes())
    surface_sets.add_criterion_test_surface(store, "block", "1", "testSrfs.ply", (example_folder / "testSrfs.ply").read_bytes())
    change_settings(store, "block", voxel_size=2.0)
    criterion_changes.duplicate_criterion(store, "block", "1")
    worker = RunWorker(store, "cpu")
    run_folder = store.open("block") / "run"

    first = worker.start("block", ["exporting"])
    assert first.criterion_stages == {"1": ["preprocessing", "thresholding"], "2": ["preprocessing", "thresholding"]}
    events = wait_until_finished(worker, first.run_id)
    assert events[-1]["type"] == "run_finished", events[-1]
    criteria_in_progress = [event["criterion"] for event in events if event["type"] == "stage_progress" and event["stage"] == "preprocessing"]
    assert criteria_in_progress and criteria_in_progress == sorted(criteria_in_progress) and set(criteria_in_progress) == {"1", "2"}
    assert all(event["criterion"] is None for event in events if event["type"] == "stage_progress" and event["stage"] == "exporting")
    assert (run_folder / "criteria" / "2" / "thresholding" / "manifest.json").is_file() and (run_folder / "exporting" / "manifest.json").is_file()
    assert stage_status(store, "block") == {"preprocessing": "current", "thresholding": "current", "exporting": "current", "massing": "missing"}

    # Criterion 1 is thresholded with another rule, criterion 2 gets another test surface file: one run brings both back.
    criterion_changes.update_criterion(store, "block", "1", values={"carve_above_min_consecutive": 2})
    surface_sets.add_criterion_test_surface(store, "block", "2", "extra.ply", box_bytes([0, 0, 40], extents=(4, 4, 0.1)))
    assert criterion_status(store, "block") == {"1": {"preprocessing": "current", "thresholding": "out_of_date"},
                                                "2": {"preprocessing": "out_of_date", "thresholding": "out_of_date"}}
    second = worker.start("block", ["exporting"])
    assert second.criterion_stages == {"1": ["thresholding"], "2": ["preprocessing", "thresholding"]}
    assert wait_until_finished(worker, second.run_id)[-1]["type"] == "run_finished"
    assert stage_status(store, "block") == {"preprocessing": "current", "thresholding": "current", "exporting": "current", "massing": "missing"}
    assert criterion_status(store, "block") == {"1": {"preprocessing": "current", "thresholding": "current"},
                                                "2": {"preprocessing": "current", "thresholding": "current"}}
