"""Projects and input files named with letters other than A to Z."""
import io
import unicodedata
import zipfile

import pytest
import yaml

from local_web_test_support import SURFACE, VOLUME, box_bytes, create_project, read_events, start_run, upload, upload_test_surfaces

PROJECT = "Κτίριο Σέρρες (2)"


@pytest.fixture
def client(client):
    """The service with a project that has a Greek name and input files with Greek names."""
    create_project(client, PROJECT)
    assert upload(client, PROJECT, "max_volume", ("Όγκος.ply", VOLUME[1])).status_code == 200
    assert upload_test_surfaces(client, PROJECT, ("Όψη Α.ply", SURFACE[1])).status_code == 200
    return client


def test_a_project_with_a_greek_name_opens_and_runs(client):
    assert [project["name"] for project in client.get("/api/projects").json()] == [PROJECT]
    assert read_events(client, start_run(client, PROJECT)["run_id"])[-1]["type"] == "run_finished"


def test_two_files_that_differ_in_a_greek_letter_stay_two_files(client):
    for file_name in ("Οικόπεδο Α1.ply", "Οικόπεδο Β1.ply"):
        assert upload(client, PROJECT, "context", (file_name, box_bytes([0, 0, 0]))).status_code == 200
    stored = [file["name"] for file in client.get(f"/api/projects/{PROJECT}").json()["inputs"]["context"]]
    assert sorted(stored) == ["Οικόπεδο Α1.ply", "Οικόπεδο Β1.ply"]
    assert client.get(f"/api/projects/{PROJECT}/inputs/context/{stored[0]}").status_code == 200


def test_two_files_that_differ_in_a_space_stay_two_files(client):
    for file_name in ("plot 1.ply", "plot1.ply"):
        assert upload(client, PROJECT, "context", (file_name, box_bytes([0, 0, 0]))).status_code == 200
    files = client.get(f"/api/projects/{PROJECT}").json()["inputs"]["context"]
    assert sorted(file["name"] for file in files) == ["plot 1.ply", "plot1.ply"]
    assert client.get(f"/api/projects/{PROJECT}/inputs/context/plot 1.ply").status_code == 200
    assert client.delete(f"/api/projects/{PROJECT}/inputs/context/plot 1.ply").status_code == 200


def test_a_file_uploaded_again_replaces_itself(client):
    for _ in range(2):
        assert upload(client, PROJECT, "context", ("plot 1.ply", box_bytes([0, 0, 0]))).status_code == 200
    assert [file["name"] for file in client.get(f"/api/projects/{PROJECT}").json()["inputs"]["context"]] == ["plot 1.ply"]


def test_a_removed_file_with_a_greek_name_comes_back(client):
    upload(client, PROJECT, "context", ("Κτίρια.ply", box_bytes([0, 0, 0])))
    kept = client.delete(f"/api/projects/{PROJECT}/inputs/context/Κτίρια.ply").json()
    reply = client.post(f"/api/projects/{PROJECT}/inputs/context/restore", json={"kept_as": kept["kept_as"], "file_name": "Κτίρια.ply"})
    assert reply.status_code == 200, reply.text
    assert [file["name"] for file in client.get(f"/api/projects/{PROJECT}").json()["inputs"]["context"]] == ["Κτίρια.ply"]


def test_config_yaml_shows_the_letters(client):
    criterion_id = client.get(f"/api/projects/{PROJECT}").json()["criteria"][0]["id"]
    assert client.patch(f"/api/projects/{PROJECT}/criteria/{criterion_id}", json={"name": "Χειμερινός ήλιος"}).status_code == 200
    text = client.get(f"/api/projects/{PROJECT}/config.yaml").content.decode("utf-8")
    assert "name: Χειμερινός ήλιος" in text and yaml.safe_load(text)["criteria"][0]["name"] == "Χειμερινός ήλιος"


def test_the_download_keeps_the_names(client):
    reply = client.get(f"/api/projects/{PROJECT}/download")
    assert reply.status_code == 200
    assert any(name.endswith("inputs/max_volume/Όγκος.ply") for name in zipfile.ZipFile(io.BytesIO(reply.content)).namelist())


def test_a_name_typed_with_the_accents_apart_makes_the_same_project(client):
    typed = unicodedata.normalize("NFD", PROJECT)
    assert client.post("/api/projects", json={"name": typed, "mode": "daylight"}).status_code == 409
    assert client.post(f"/api/projects/{PROJECT}/rename", json={"new_name": unicodedata.normalize("NFD", "Γραφεία")}).json()["name"] == "Γραφεία"
    assert client.get("/api/projects/Γραφεία").status_code == 200


def test_a_folder_with_the_accents_apart_is_listed_and_can_be_deleted_by_the_name_typed(client, projects_folder):
    (projects_folder / PROJECT).rename(projects_folder / unicodedata.normalize("NFD", "Γραφεία"))
    [listed] = [project["name"] for project in client.get("/api/projects").json()]
    assert client.get(f"/api/projects/{listed}").status_code == 200
    assert client.delete(f"/api/projects/{listed}", params={"confirm_name": "Γραφεία"}).status_code == 204
