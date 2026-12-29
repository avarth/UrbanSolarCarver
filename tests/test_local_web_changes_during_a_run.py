"""Which requests that change something are refused during a run.

A run reads the settings and the input files it started with. A request that
changes them must therefore be refused while a run of the project is active.
Every address that is not a plain read is in one of the three tables below.
A new address fails the first test until it is placed in one of them.
"""
import json
import threading

import pytest
from local_web_test_support import SURFACE, VOLUME, WaitsForCancel, build_client, create_project, create_project_with_inputs, start_run

from urbansolarcarver.local_web_service.request_handlers.shared import ProjectsFolderInUse
from urbansolarcarver.local_web_service.run_worker import RunConflict
from urbansolarcarver.local_web_service.server import openapi_document

SQUARE = [[0, 0, 0], [5, 0, 0], [5, 5, 0], [0, 5, 0]]
VOLUME_FILE = {"files": {"file": VOLUME}}
SURFACE_FILE = {"files": {"file": SURFACE}}

# The keys of the tables are the names of the functions that answer. The values
# are what the request sends beside its address.
REFUSED = {
    "rename_project": {"json": {"new_name": "q"}},
    "delete_project": {"params": {"confirm_name": "p"}},
    "reset_project_to_example": {},
    "mode_chosen": {},
    "save_shared_settings": {"json": {"values": {}}},
    "add_input": VOLUME_FILE,
    "remove_input": {},
    "restore_removed_input": {"json": {"kept_as": "volume.ply", "file_name": "volume.ply"}},
    "pick_surface_set": {"json": {"picks": [{"point": [0, 0, 0], "ray": [0, 0, -1]}]}},
    "draw_surface_set": {"json": {"outline": {"points": SQUARE}}},
    "rename_surface_set": {"json": {"name": "Facade"}},
    "save_sites": {"json": {"sites": []}},
    "save_context_blocks": {"json": {"blocks": []}},
    "save_view_features": {"json": {"features": []}},
    "read_outlines": {"files": {"file": ("plots.dxf", b"")}},
    "set_heights": {"json": {}},
    "set_max_volume_source": {"json": {"source": "sites"}},
    "add_criterion": {"json": {"mode": "daylight"}},
    "update_criterion": {"json": {"name": "Morning"}},
    "delete_criterion": {},
    "duplicate_criterion": {},
    "reorder_criteria": {"json": {"ids": ["1"]}},
    "add_criterion_test_surface": SURFACE_FILE,
    "use_test_surface": {},
    "remove_criterion_test_surface": {},
    "pick_view_features": {"json": {"ids": []}},
    "set_view_targets": {"json": {"look_at": "targets", "files": []}},
    "save_typical_building": {"json": {"values": {}}},
    "calculate_typical_building": {},
    "add_study": {"json": {"metric": "sun_hours"}},
    "update_study": {"json": {"name": "Morning"}},
    "delete_study": {},
    "duplicate_study": {},
    "reorder_studies": {"json": {"ids": []}},
    "add_study_test_surface": SURFACE_FILE,
    "use_study_test_surface": {},
    "remove_study_test_surface": {},
    "turn_test_surfaces": {"json": {"surfaces": [0], "version": "1"}},
    "restore_test_surface_original": {"json": {"version": "1"}},
}
# These start a run or change the projects folder. A run of any project
# refuses them.
REFUSED_BY_A_RUN_OF_ANY_PROJECT = {
    "start_run": {"json": {"produce": ["exporting"]}},
    "simulate": {},
    "choose_projects_folder": {},
    "move_projects": {},
}
# No result depends on what these change, or they change no existing project.
# Cancelling is last because it ends the run.
ALLOWED = {
    "add_base_image": {"files": {"file": ("plan.png", b"")}},
    "save_base_image_alignment": {"json": {"alignment": None}},
    "save_base_image_opacity": {"json": {"opacity": 0.5}},
    "remove_base_image": {},
    "restore_base_image": {"json": {"kept_as": "plan.png", "file_name": "plan.png", "alignment": None, "opacity": 0.5}},
    "save_project_picture": {"files": {"file": ("picture.jpg", b"")}},
    "set_carving_updates": {"json": {"on": False}},
    "set_report_view": {"json": {"view": None}},
    "inspect_prompt_answered": {},
    "dismiss_input_changes": {},
    "terrain_heights": {"json": {"points": [[0, 0]]}},
    "open_project_folder": {},
    "open_removed_inputs_folder": {},
    "create_project": {"json": {"name": "other"}},
    "create_example_project": {},
    "add_typical_building_library_entry": {"json": {"name": "Office", "values": {}}},
    "update_typical_building_library_entry": {"json": {"name": "Office"}},
    "delete_typical_building_library_entry": {},
    "cancel_run": {},
}


@pytest.fixture(scope="module")
def addresses_that_change_something() -> dict[str, tuple[str, str]]:
    """Return the method and the address of each function that is not a read."""
    return {operation["operationId"]: (method, address)
            for address, operations in openapi_document()["paths"].items()
            for method, operation in operations.items() if method != "get"}


def test_every_request_that_changes_something_is_in_one_table(addresses_that_change_something):
    placed = [*REFUSED, *REFUSED_BY_A_RUN_OF_ANY_PROJECT, *ALLOWED]
    assert len(placed) == len(set(placed)), "a request is in two tables"
    assert set(placed) == set(addresses_that_change_something), (
        "place each new request in a table: is it refused while a run of the project is active?")


def test_requests_during_a_run_are_refused_or_allowed_as_the_tables_say(projects_folder, tmp_path, addresses_that_change_something):
    handler = WaitsForCancel()
    opened_folders = []
    client, worker = build_client(projects_folder, handle_request=handler, choose_folder_function=lambda initial_folder: tmp_path / "chosen",
                                  open_folder_function=opened_folders.append)
    create_project_with_inputs(client)
    run_id = start_run(client)["run_id"]
    assert handler.started.wait(10)
    in_the_address = {"name": "p", "role": "max_volume", "file_name": "surface.ply", "criterion_id": "1", "study_id": "1",
                      "example": "sun_hours", "entry_id": "none", "fingerprint": "0", "run_id": run_id}

    def send(function_name, sent, **changed):
        method, address = addresses_that_change_something[function_name]
        return client.request(method, address.format(**{**in_the_address, **changed}), **sent)

    stored_files = [projects_folder / "p" / file_name for file_name in ("project.json", "config.yaml")]
    before = [path.read_bytes() for path in stored_files]
    try:
        for function_name, sent in REFUSED.items():
            reply = send(function_name, sent)
            assert (reply.status_code, reply.json()) == (409, {"detail": str(RunConflict("p")), "run_active": True}), function_name
        for function_name, sent in REFUSED_BY_A_RUN_OF_ANY_PROJECT.items():
            reply = send(function_name, sent)
            assert (reply.status_code, reply.json().get("run_active")) == (409, True), function_name
        assert [path.read_bytes() for path in stored_files] == before
        for function_name, sent in ALLOWED.items():
            # A new project needs a name that is free.
            changed = {"name": "from-example"} if function_name == "create_example_project" else {}
            reply = send(function_name, sent, **changed)
            assert reply.status_code != 409, f"{function_name}: {reply.text}"
        assert len(opened_folders) == 2
    finally:
        worker.cancel(run_id)
        worker.run_state(run_id).wait_for_events(10 ** 9, 10)


def test_a_conflict_that_is_not_a_run_does_not_say_that_a_run_is_active(projects_folder):
    client, _ = build_client(projects_folder)
    create_project(client, "p")
    create_project(client, "q")
    for address, sent in (("/api/projects", {"name": "p"}), ("/api/projects/p/examples/apartment_infill", None),
                          ("/api/projects/p/rename", {"new_name": "q"}), ("/api/projects-folder/move-projects", None)):
        reply = client.post(address, json=sent)
        assert (reply.status_code, list(reply.json())) == (409, ["detail"]), address


def test_the_requests_that_a_run_refuses_declare_that_reply():
    """The types of the app are made from what each request declares."""
    declared = {operation["operationId"] for operations in openapi_document()["paths"].values() for operation in operations.values()
                if "RunActiveReply" in json.dumps(operation["responses"].get("409"))}
    assert {*REFUSED, *REFUSED_BY_A_RUN_OF_ANY_PROJECT} <= declared
    assert not {"create_project", "create_example_project", "update_typical_building_library_entry"} & declared


def test_a_change_holds_the_lock_of_its_project(projects_folder):
    """Without the lock, a run could start between the refusal and the change."""
    client, worker = build_client(projects_folder)
    create_project_with_inputs(client)
    folder_in_use = ProjectsFolderInUse(worker.store, worker, "default", "cpu")
    free_for_others = []

    def try_the_lock():
        lock = worker.store.project_lock("p")
        free_for_others.append(lock.acquire(blocking=False))
        if free_for_others[-1]:
            lock.release()

    def try_the_lock_from_another_thread():
        thread = threading.Thread(target=try_the_lock)
        thread.start()
        thread.join()

    with folder_in_use.writable_project("p"):
        try_the_lock_from_another_thread()
    try_the_lock_from_another_thread()
    assert free_for_others == [False, True]
