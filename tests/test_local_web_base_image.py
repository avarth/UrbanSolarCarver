"""The base image: one PNG or JPEG per project, kept outside the input roles so that it never dates a result."""
import struct
import zlib

import pytest

from local_web_test_support import build_client, create_project
from urbansolarcarver.local_web_service.api_models import BaseImageAlignment
from urbansolarcarver.local_web_service.base_image import image_size
from urbansolarcarver.local_web_service.projects import ProjectError, ProjectStore

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _png_chunk(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))


def _png_header(width: int, height: int) -> bytes:
    return PNG_SIGNATURE + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))


def png_bytes(width: int, height: int) -> bytes:
    """A grey PNG of the size, decodable."""
    rows = b"".join(b"\x00" + b"\x80" * width for _ in range(height))
    return _png_header(width, height) + _png_chunk(b"IDAT", zlib.compress(rows)) + _png_chunk(b"IEND", b"")


def png_header_only(width: int, height: int) -> bytes:
    """The signature and IHDR only: a size check that decodes the image cannot read it."""
    return _png_header(width, height)


def jpeg_header_bytes(width: int, height: int) -> bytes:
    """SOI, an APP0 segment, SOF0 with the size, EOI (not a decodable picture: only its header is read)."""
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof0 = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + app0 + sof0 + b"\xff\xd9"


@pytest.fixture
def client_and_folder(tmp_path):
    client, _worker = build_client(tmp_path)
    create_project(client, "p")
    return client, tmp_path


@pytest.fixture
def client(client_and_folder):
    return client_and_folder[0]


@pytest.fixture
def project(client_and_folder):
    return "p"


@pytest.fixture
def projects_folder(client_and_folder):
    return client_and_folder[1]


def post_image(client, project, file_name, data):
    response = client.post(f"/api/projects/{project}/base-image", files={"file": (file_name, data, "application/octet-stream")})
    assert response.status_code == 200, response.text
    return response.json()


def project_folder(projects_folder, project):
    return projects_folder / project


def read_project_json(projects_folder, project):
    return ProjectStore(projects_folder).read_project_json(project)


def write_alignment(projects_folder, project, alignment: BaseImageAlignment) -> None:
    store = ProjectStore(projects_folder)
    project_json = store.read_project_json(project)
    project_json.base_image.alignment = alignment
    store.write_project_json(project, project_json)


def test_image_size_reads_png_and_jpeg_headers():
    assert image_size(png_bytes(37, 21)) == ("png", 37, 21)
    assert image_size(jpeg_header_bytes(640, 480)) == ("jpeg", 640, 480)


def test_image_size_refuses_other_files():
    with pytest.raises(ProjectError) as refusal:
        image_size(b"ply\nformat ascii 1.0\n")
    assert refusal.value.status_code == 422 and "PNG or JPEG" in str(refusal.value)


def test_image_size_refuses_a_jpeg_without_a_frame_header():
    with pytest.raises(ProjectError) as refusal:
        image_size(b"\xff\xd8\xff\xe0\x00\x04ab\xff\xd9")
    assert refusal.value.status_code == 422


def test_adding_stores_the_file_and_record_without_dating_results(client, project, projects_folder):
    before = read_project_json(projects_folder, project)
    reply = post_image(client, project, "plan.png", png_bytes(40, 20))
    assert reply["image"]["file_name"] == "plan.png" and (reply["image"]["width_px"], reply["image"]["height_px"]) == (40, 20)
    assert reply["image"]["alignment"] is None and reply["image"]["opacity"] == 0.7
    assert (project_folder(projects_folder, project) / "inputs" / "base_image" / "plan.png").is_file()
    after = read_project_json(projects_folder, project)
    assert after.inputs_revision == before.inputs_revision and after.stage_records == before.stage_records
    assert "base_image" not in (project_folder(projects_folder, project) / "config.yaml").read_text(encoding="utf-8")


def test_a_side_over_8192_pixels_is_refused_and_nothing_is_kept(client, project, projects_folder):
    response = client.post(f"/api/projects/{project}/base-image", files={"file": ("big.png", png_header_only(8193, 10))})
    assert response.status_code == 422 and "8193" in response.json()["detail"] and "8,192" in response.json()["detail"]
    assert read_project_json(projects_folder, project).base_image is None
    assert not (project_folder(projects_folder, project) / "inputs" / "base_image").exists()


def test_a_file_over_100_megabytes_is_refused(client, project, monkeypatch):
    monkeypatch.setattr("urbansolarcarver.local_web_service.base_image.MAX_FILE_BYTES", 1000)
    response = client.post(f"/api/projects/{project}/base-image", files={"file": ("plan.png", png_bytes(60, 60) + b"x" * 1000)})
    assert response.status_code == 422 and "at most 100 MB" in response.json()["detail"]


def test_replacing_keeps_the_old_file_and_keeps_the_alignment_only_at_the_same_size(client, project, projects_folder):
    post_image(client, project, "a.png", png_bytes(40, 20))
    write_alignment(projects_folder, project, BaseImageAlignment(centre_x=5, centre_y=6, metres_per_pixel=0.5, turn_deg=10))
    same = post_image(client, project, "b.png", png_bytes(40, 20))
    assert same["image"]["alignment"]["centre_x"] == 5 and same["kept_as"] == "a.png"
    assert (project_folder(projects_folder, project) / "inputs" / "removed" / "base_image" / "a.png").is_file()
    assert not (project_folder(projects_folder, project) / "inputs" / "base_image" / "a.png").exists()
    other = post_image(client, project, "c.png", png_bytes(41, 20))
    assert other["image"]["alignment"] is None


def test_the_file_and_its_version_are_served_and_change_with_the_file(client, project):
    first = post_image(client, project, "a.png", png_bytes(40, 20))["image"]
    served = client.get(f"/api/projects/{project}/base-image/file")
    assert served.status_code == 200 and served.content == png_bytes(40, 20)
    assert client.get(f"/api/projects/{project}/base-image").json()["image"] == first
    second = post_image(client, project, "a.png", png_bytes(41, 20))["image"]
    assert second["version"] != first["version"]


def test_without_an_image_the_reply_is_empty_and_the_file_is_not_found(client, project):
    assert client.get(f"/api/projects/{project}/base-image").json() == {"image": None, "kept_as": None}
    assert client.get(f"/api/projects/{project}/base-image/file").status_code == 404


def test_removing_keeps_the_file_and_restore_brings_back_file_and_alignment(client, project, projects_folder):
    post_image(client, project, "a.png", png_bytes(40, 20))
    removed = client.delete(f"/api/projects/{project}/base-image").json()
    assert removed["image"] is None and removed["kept_as"] == "a.png"
    alignment = {"centre_x": 1, "centre_y": 2, "metres_per_pixel": 0.25, "turn_deg": -30}
    restored = client.post(f"/api/projects/{project}/base-image/restore",
                           json={"kept_as": "a.png", "file_name": "a.png", "alignment": alignment, "opacity": 0.4}).json()
    assert restored["image"]["alignment"] == alignment and restored["image"]["opacity"] == 0.4
    assert not (project_folder(projects_folder, project) / "inputs" / "removed" / "base_image" / "a.png").exists()


@pytest.mark.parametrize("kept_as", ["missing.png", "../a.png"])
def test_a_kept_file_that_is_not_there_is_not_restored(client, project, kept_as):
    post_image(client, project, "a.png", png_bytes(40, 20))
    response = client.post(f"/api/projects/{project}/base-image/restore",
                           json={"kept_as": kept_as, "file_name": "a.png", "alignment": None, "opacity": 0.7})
    assert response.status_code == 404


def test_an_alignment_must_be_finite_with_a_positive_pixel_size():
    with pytest.raises(ValueError):
        BaseImageAlignment(centre_x=0, centre_y=0, metres_per_pixel=0, turn_deg=0)
    with pytest.raises(ValueError):
        BaseImageAlignment(centre_x=float("inf"), centre_y=0, metres_per_pixel=1, turn_deg=0)
