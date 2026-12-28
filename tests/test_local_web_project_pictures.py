"""The pictures on the tiles of the start screen: a project's own, drawn by the app, and those of the packaged examples."""
import pytest

from local_web_test_support import build_client, create_project
from test_local_web_base_image import jpeg_header_bytes, png_bytes
from urbansolarcarver.local_web_service.base_image import image_size
from urbansolarcarver.local_web_service.example_catalog import read_examples
from urbansolarcarver.local_web_service.project_pictures import MAX_FILE_BYTES, MAX_SIDE_PX, example_picture_path

PICTURE = jpeg_header_bytes(640, 384)
FIRST, SECOND = "0123456789abcdef", "fedcba9876543210"


@pytest.fixture
def client(tmp_path):
    client, _worker = build_client(tmp_path)
    create_project(client, "p")
    return client


def send(client, fingerprint, data=PICTURE):
    return client.put(f"/api/projects/p/picture/{fingerprint}", files={"file": ("picture.jpg", data, "image/jpeg")})


def test_a_project_keeps_the_last_picture_sent_and_does_not_count_as_changed(client, tmp_path):
    before = client.get("/api/projects/p").json()
    assert before["picture"] is None
    assert client.get("/api/projects/p/picture").status_code == 404
    records = {name: (tmp_path / "p" / name).read_bytes() for name in ("project.json", "config.yaml") if (tmp_path / "p" / name).is_file()}
    assert send(client, FIRST).status_code == 204
    assert send(client, SECOND, jpeg_header_bytes(320, 192)).status_code == 204
    after = client.get("/api/projects/p").json()
    assert after == {**before, "picture": SECOND}
    assert client.get("/api/projects").json()[0]["picture"] == SECOND
    assert client.get("/api/projects/p/picture").content == jpeg_header_bytes(320, 192)
    assert [path.name for path in (tmp_path / "p").glob("picture-*")] == [f"picture-{SECOND}.jpg"]
    assert records == {name: (tmp_path / "p" / name).read_bytes() for name in records}


def test_the_picture_goes_with_a_renamed_project(client):
    send(client, FIRST)
    assert client.post("/api/projects/p/rename", json={"new_name": "q"}).json()["picture"] == FIRST
    assert client.get("/api/projects/q/picture").content == PICTURE


@pytest.mark.parametrize("fingerprint, data", [
    ("not-a-fingerprint", PICTURE), ("0123", PICTURE), ("0123456789ABCDEF", PICTURE),
    (FIRST, png_bytes(4, 4)), (FIRST, b"no picture"), (FIRST, jpeg_header_bytes(MAX_SIDE_PX + 1, 10)), (FIRST, PICTURE + b"\0" * MAX_FILE_BYTES),
])
def test_what_is_no_small_jpeg_is_refused_and_leaves_the_picture_before_it(client, tmp_path, fingerprint, data):
    send(client, SECOND)
    assert send(client, fingerprint, data).status_code == 422
    assert [path.name for path in (tmp_path / "p").glob("picture-*")] == [f"picture-{SECOND}.jpg"]


def test_every_example_has_a_picture_of_the_tiles_shape(client):
    for example in client.get("/api/examples").json():
        picture = client.get(f"/api/examples/{example['name']}/picture")
        assert picture.status_code == 200 and example["picture"], example["name"]
        assert picture.content == example_picture_path(example["name"]).read_bytes()
        assert image_size(picture.content) == ("jpeg", 640, 384)
    assert client.get("/api/examples/no_such_example/picture").status_code == 404
    assert client.get("/api/examples/weather/picture").status_code == 404


def test_the_examples_give_their_criteria_and_those_that_need_a_weather_file_say_so_in_their_description_too(client):
    listed = {example["name"]: example for example in client.get("/api/examples").json()}
    assert listed["tower_by_a_park"]["modes"] == ["time-based", "view", "daylight"]       # the Angle rule is switched off
    for example in read_examples():
        assert listed[example.name]["needs_weather_file"] == ("EPW" in example.description), example.name
