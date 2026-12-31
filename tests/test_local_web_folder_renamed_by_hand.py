"""A project folder that the user renamed or copied in the file manager: the folder's name is the project's name."""
import json
import os
import shutil

import pytest
import send2trash

from local_web_test_support import create_project_with_inputs, read_events, start_run


@pytest.fixture
def recycled(monkeypatch, tmp_path):
    """The names of the folders sent to the recycle bin, which here is a folder of the test."""
    sent = []

    def recycle(path):
        sent.append(os.path.basename(path))
        os.replace(path, tmp_path / f"recycled {len(sent)}")

    monkeypatch.setattr(send2trash, "send2trash", recycle)
    return sent


@pytest.fixture
def client(client, projects_folder):
    """The service with the project 'A', which has input files."""
    create_project_with_inputs(client, "A")
    return client


def listed_names(client):
    return [project["name"] for project in client.get("/api/projects").json()]


def stored_name(folder):
    return json.loads((folder / "project.json").read_text(encoding="utf-8"))["name"]


def test_a_renamed_folder_is_listed_and_opened_by_its_new_name(client, projects_folder):
    os.rename(projects_folder / "A", projects_folder / "B")
    assert listed_names(client) == ["B"]
    reply = client.get("/api/projects/B")
    assert reply.status_code == 200 and reply.json()["name"] == "B"
    assert len(reply.json()["inputs"]["test_surfaces"]) == 1


def test_a_project_folder_with_a_name_not_allowed_is_reported(client, projects_folder):
    os.mkdir(projects_folder / "Photos, 2026")
    assert client.get("/api/projects-folder").json()["folders_not_listed"] == []       # it holds no project
    shutil.copytree(projects_folder / "A", projects_folder / "Plot, version 2.1")
    assert client.get("/api/projects-folder").json()["folders_not_listed"] == ["Plot, version 2.1"]
    assert listed_names(client) == ["A"]
    os.rename(projects_folder / "Plot, version 2.1", projects_folder / "Plot version 2")
    assert client.get("/api/projects-folder").json()["folders_not_listed"] == []
    assert listed_names(client) == ["A", "Plot version 2"]


def test_a_renamed_folder_runs_and_the_next_save_stores_its_name(client, projects_folder):
    os.rename(projects_folder / "A", projects_folder / "B")
    assert read_events(client, start_run(client, "B")["run_id"])[-1]["type"] == "run_finished"
    assert stored_name(projects_folder / "B") == "B"


def test_a_renamed_folder_can_be_renamed_in_the_app(client, projects_folder):
    os.rename(projects_folder / "A", projects_folder / "B")
    assert client.post("/api/projects/B/rename", json={"new_name": "C"}).status_code == 200
    assert listed_names(client) == ["C"] and stored_name(projects_folder / "C") == "C"


def test_a_renamed_folder_is_deleted_by_its_new_name_only(client, projects_folder, recycled):
    os.rename(projects_folder / "A", projects_folder / "B")
    assert client.delete("/api/projects/B", params={"confirm_name": "A"}).status_code == 422
    assert recycled == [] and listed_names(client) == ["B"]
    assert client.delete("/api/projects/B", params={"confirm_name": "B"}).status_code == 204
    assert recycled == ["B"]


def test_a_copy_beside_the_original_is_a_project_of_its_own(client, projects_folder, recycled):
    shutil.copytree(projects_folder / "A", projects_folder / "A - Copy")
    assert listed_names(client) == ["A", "A - Copy"]
    assert client.get("/api/projects/A - Copy").json()["name"] == "A - Copy"
    assert client.delete("/api/projects/A - Copy", params={"confirm_name": "A - Copy"}).status_code == 204
    assert recycled == ["A - Copy"] and listed_names(client) == ["A"]
    assert client.get("/api/projects/A").status_code == 200


@pytest.mark.skipif(os.name != "nt", reason="folder names ignore letter case on Windows only")
def test_a_project_asked_for_in_another_letter_case_has_the_name_of_its_folder(client):
    assert client.get("/api/projects/a").json()["name"] == "A"
