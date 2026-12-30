"""Moving the projects of the folder used before to the one chosen with Change folder."""
import errno
import os
import shutil
from types import SimpleNamespace

import pytest
import send2trash

from local_web_test_support import WaitsForCancel, build_client, create_project, create_project_with_inputs, read_events, start_run
from urbansolarcarver.local_web_service import new_projects, project_move, project_removal, user_preferences
from urbansolarcarver.local_web_service.projects import ProjectStore


@pytest.fixture
def folders(tmp_path, monkeypatch):
    monkeypatch.setattr(user_preferences, "preferences_file", lambda: tmp_path / "home" / "ui.json")
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    return old, new


@pytest.fixture
def client(folders):
    """The service after Change folder from a folder with the projects 'a' and 'b'."""
    old, new = folders
    client, _worker = build_client(old, choose_folder_function=lambda initial_folder: new)
    for name in ("a", "b"):
        create_project(client, name)
    (old / "notes.txt").write_text("mine", encoding="utf-8")
    return client


@pytest.fixture
def another_disk(monkeypatch, folders):
    """A rename from the old folder to the new one fails as one to another disk does."""
    rename = os.rename

    def rename_on_one_disk(source, destination):
        if os.path.dirname(source) != os.path.dirname(destination):
            raise OSError(errno.EXDEV, "another disk")
        rename(source, destination)

    monkeypatch.setattr(project_move.os, "rename", rename_on_one_disk)


@pytest.fixture
def recycled(monkeypatch, tmp_path):
    """The folders sent to the recycle bin, which here is a folder of the test."""
    sent = []

    def recycle(path):
        sent.append(path)
        os.replace(path, tmp_path / f"recycled {len(sent)}")

    monkeypatch.setattr(send2trash, "send2trash", recycle)
    monkeypatch.setattr(project_removal, "_check_folder_has_a_recycle_bin", lambda folder: None)
    return sent


def files_of(folder):
    return {str(path.relative_to(folder)): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def names_in(folder):
    return sorted(path.name for path in folder.iterdir())


def change_folder_and_move(client):
    assert client.post("/api/projects-folder/choose").json()["status"] == "changed"
    return client.post("/api/projects-folder/move-projects")


def test_the_projects_move_whole_and_nothing_else_does(client, folders):
    old, new = folders
    before = files_of(old / "a")
    reply = change_folder_and_move(client)
    assert reply.status_code == 200 and reply.json() == {"moved": ["a", "b"], "problems": []}
    assert names_in(old) == ["notes.txt"] and names_in(new) == ["a", "b"]
    assert files_of(new / "a") == before
    assert [project["name"] for project in client.get("/api/projects").json()] == ["a", "b"]


def test_a_project_whose_name_is_taken_stays_and_nothing_is_overwritten(client, folders):
    old, new = folders
    new_projects.create_project(ProjectStore(new), "A", "daylight")
    theirs, ours = files_of(new / "A"), files_of(old / "a")
    assert change_folder_and_move(client).json() == {"moved": ["b"], "problems": [{"name": "a", "reason": "The new folder has a project of this name."}]}
    assert files_of(new / "A") == theirs and files_of(old / "a") == ours


def test_to_another_disk_a_project_is_copied_and_the_original_recycled(client, folders, another_disk, recycled):
    old, new = folders
    before = files_of(old / "a")
    assert change_folder_and_move(client).json() == {"moved": ["a", "b"], "problems": []}
    assert files_of(new / "a") == before and names_in(new) == ["a", "b"] and names_in(old) == ["notes.txt"]
    assert [os.path.basename(path) for path in recycled] == ["a", "b"]


def test_a_copy_that_fails_or_is_not_complete_leaves_the_original_and_no_rest(client, folders, another_disk, recycled, monkeypatch):
    old, new = folders

    def disk_full_then_short_copy(source, destination):
        shutil.copytree(source, destination)
        if source.name == "a":
            raise OSError(errno.ENOSPC, "No space left on device")
        next(destination.rglob("project.json")).write_bytes(b"")

    monkeypatch.setattr(project_move, "shutil", SimpleNamespace(copytree=disk_full_then_short_copy, rmtree=shutil.rmtree))
    reply = change_folder_and_move(client).json()
    assert reply["moved"] == [] and [problem["name"] for problem in reply["problems"]] == ["a", "b"]
    assert "No space left" in reply["problems"][0]["reason"] and "not the same" in reply["problems"][1]["reason"]
    assert names_in(new) == [] and names_in(old) == ["a", "b", "notes.txt"] and recycled == []


def test_the_original_of_a_copied_project_stays_on_a_drive_without_a_recycle_bin(client, folders, another_disk, recycled, monkeypatch):
    def no_recycle_bin(folder):
        raise project_removal.ProjectRemovalRefused("This drive has no recycle bin.")

    old, new = folders
    monkeypatch.setattr(project_removal, "_check_folder_has_a_recycle_bin", no_recycle_bin)
    reply = change_folder_and_move(client).json()
    assert reply["moved"] == ["a", "b"] and recycled == []
    assert reply["problems"][0] == {"name": "a", "reason": "It was copied to the new folder, and the original is still there: This drive has no recycle bin."}
    assert files_of(new / "a") == files_of(old / "a")


def test_a_new_folder_inside_a_project_does_not_take_that_project(folders):
    old, _new = folders
    inside = old / "a" / "projects"
    client, _worker = build_client(old, choose_folder_function=lambda initial_folder: inside)
    create_project(client, "a")
    assert change_folder_and_move(client).json() == {"moved": [], "problems": [{"name": "a", "reason": "The new projects folder is inside this project."}]}


def test_without_a_change_of_folder_there_is_nothing_to_move(client, folders):
    assert client.post("/api/projects-folder/move-projects").status_code == 409
    client_of_same_folder, _worker = build_client(folders[0], choose_folder_function=lambda initial_folder: folders[0])
    assert change_folder_and_move(client_of_same_folder).status_code == 409


def test_a_moved_project_keeps_its_results_as_current(folders):
    old, new = folders
    client, _worker = build_client(old, choose_folder_function=lambda initial_folder: new)
    create_project_with_inputs(client)
    read_events(client, start_run(client)["run_id"])
    before = client.get("/api/projects/p").json()["stage_status"]
    assert set(before["stages"].values()) == {"current"}
    assert change_folder_and_move(client).json()["moved"] == ["p"]
    assert client.get("/api/projects/p").json()["stage_status"] == before
    assert start_run(client)["status"] == "up_to_date"


def test_projects_do_not_move_during_a_run(folders):
    old, new = folders
    handler = WaitsForCancel()
    client, worker = build_client(old, handle_request=handler, choose_folder_function=lambda initial_folder: new)
    create_project(client, "a")
    assert client.post("/api/projects-folder/choose").json()["status"] == "changed"
    create_project_with_inputs(client)
    run_id = start_run(client)["run_id"]
    assert handler.started.wait(10)
    try:
        assert client.post("/api/projects-folder/move-projects").status_code == 409
        assert names_in(old) == ["a"]
    finally:
        worker.cancel(run_id)
        read_events(client, run_id)
