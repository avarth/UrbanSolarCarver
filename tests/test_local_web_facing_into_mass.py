"""Inspect's on-demand check for test surfaces facing into a mass (local_web_service/facing_into_mass.py)."""
import os

import numpy as np
import pytest
import trimesh

from local_web_test_support import box_bytes, build_client, create_project, upload, upload_test_surfaces
from urbansolarcarver.local_web_service import facing_into_mass, input_file_changes, inspection, new_projects, surface_sets
from urbansolarcarver.local_web_service.facing_into_mass import check_test_surface_file, surfaces_facing_into
from urbansolarcarver.local_web_service.projects import ProjectStore

# A mass 10 x 10 x 10 m standing on the ground at the origin: sides at x, y = +-5, top at z = 10.
MASS = trimesh.creation.box(extents=(10, 10, 10))
MASS.apply_translation((0, 0, 5))


def _quad(corners) -> trimesh.Trimesh:
    """Two triangles over four corners given counterclockwise as seen from the side the quad faces."""
    return trimesh.Trimesh(vertices=np.asarray(corners, dtype=float), faces=[[0, 1, 2], [0, 2, 3]], process=False)


def _one_surface(mesh):
    return np.zeros(len(mesh.faces), dtype=np.int64)


def _roof(z, facing_up, x0=-1.0, size=2.0):
    corners = [(x0, -1, z), (x0 + size, -1, z), (x0 + size, 1, z), (x0, 1, z)]
    return _quad(corners if facing_up else corners[::-1])


def _flagged(mesh, masses):
    return surfaces_facing_into(mesh, _one_surface(mesh), 1, masses).tolist()


def test_a_roof_facing_down_on_a_mass_is_flagged_and_its_flip_is_not():
    assert _flagged(_roof(10.03, facing_up=False), [MASS]) == [True]
    assert _flagged(_roof(10.03, facing_up=True), [MASS]) == [False]


def test_a_facade_facing_into_the_mass_is_flagged():
    facade_facing_in = _quad([(5.02, -1, 2), (5.02, -1, 4), (5.02, 1, 4), (5.02, 1, 2)])     # normal -x, into the mass
    assert facade_facing_in.face_normals[0][0] < 0
    assert _flagged(facade_facing_in, [MASS]) == [True]


def test_a_buried_or_free_standing_surface_is_not_flagged():
    assert _flagged(_roof(5.0, facing_up=False), [MASS]) == [False]                   # inside the mass
    assert _flagged(_roof(5.0, facing_up=False, x0=30.0), [MASS]) == [False]          # far from it


def test_a_surface_on_a_party_wall_facing_out_is_not_flagged():
    facade_facing_out = _quad([(4.98, -1, 2), (4.98, 1, 2), (4.98, 1, 4), (4.98, -1, 4)])    # normal +x, out of the mass
    assert facade_facing_out.face_normals[0][0] > 0
    assert _flagged(facade_facing_out, [MASS]) == [False]


def test_a_mass_with_its_faces_turned_inward_gives_the_same_result():
    inward = MASS.copy()
    inward.invert()
    assert _flagged(_roof(10.03, facing_up=False), [inward]) == [True]
    assert _flagged(_roof(10.03, facing_up=True), [inward]) == [False]


def test_a_surface_is_flagged_only_when_more_than_half_its_area_faces_in():
    def two_triangles(inside_area, outside_area):
        # two triangles of one surface facing down: one over the mass's top, one far from it
        a, b = np.sqrt(2 * inside_area), np.sqrt(2 * outside_area)
        vertices = [(0, 0, 10.03), (0, a, 10.03), (a, 0, 10.03), (40, 0, 10.03), (40, b, 10.03), (40 + b, 0, 10.03)]
        return trimesh.Trimesh(vertices=vertices, faces=[[0, 1, 2], [3, 4, 5]], process=False)
    assert _flagged(two_triangles(1.0, 3.0), [MASS]) == [False]
    assert _flagged(two_triangles(3.0, 1.0), [MASS]) == [True]


def test_a_surface_facing_up_is_never_flagged():
    # ground under a building, or a courtyard floor: turned over, it would face down, which never helps
    ground_facing_up = _roof(0.0, facing_up=True)
    assert _flagged(ground_facing_up, [MASS]) == [False]


def test_no_mass_flags_nothing():
    assert _flagged(_roof(10.03, facing_up=False), []) == [False]


def _ply(mesh: trimesh.Trimesh) -> bytes:
    return mesh.export(file_type="ply")


def _roofs_file():
    """A roof facing down on the top of a context box at the origin (4 m2) and a roof facing up far away (1 m2): two surfaces."""
    far = _roof(3.0, facing_up=True, x0=60.0, size=1.0)
    return _ply(trimesh.util.concatenate([_roof(10.03, facing_up=False), far]))


@pytest.fixture
def store(tmp_path):
    store = ProjectStore(tmp_path / "projects")
    new_projects.create_project(store, "p", "daylight")
    return store


def test_the_check_of_a_file_names_its_flagged_surfaces_and_the_masses_tested(store):
    input_file_changes.add_input(store, "p", "max_volume", "volume.ply", box_bytes([40, 0, 5]))
    input_file_changes.add_input(store, "p", "context", "town.ply", box_bytes([0, 0, 5]))
    surface_sets.add_criterion_test_surface(store, "p", "1", "roofs.ply", _roofs_file())
    reply = check_test_surface_file(store, "p", "roofs.ply")
    assert reply.file_name == "roofs.ply" and reply.surface_count == 2
    assert len(reply.surfaces) == 1 and reply.area_m2 == pytest.approx(4.0)
    assert reply.masses == ["context"]
    inspected = next(f for f in inspection.project_inspection(store, "p").files if f.file_name == "roofs.ply")
    assert reply.version == inspected.version


def test_without_a_context_nothing_is_tested(store):
    input_file_changes.add_input(store, "p", "max_volume", "volume.ply", box_bytes([0, 0, 5]))      # the roof faces down on its top: not a mass
    surface_sets.add_criterion_test_surface(store, "p", "1", "roofs.ply", _roofs_file())
    reply = check_test_surface_file(store, "p", "roofs.ply")
    assert reply.masses == [] and reply.surfaces == []


def test_a_new_context_gives_a_new_result(store):
    input_file_changes.add_input(store, "p", "max_volume", "volume.ply", box_bytes([0, 0, 5]))
    roof_over_the_future_context = _roof(20.03, facing_up=False, x0=49.0)
    surface_sets.add_criterion_test_surface(store, "p", "1", "roofs.ply", _ply(roof_over_the_future_context))
    assert check_test_surface_file(store, "p", "roofs.ply").surfaces == []
    input_file_changes.add_input(store, "p", "context", "tower.ply", box_bytes([50, 0, 10], extents=(10, 10, 20)))
    reply = check_test_surface_file(store, "p", "roofs.ply")
    assert reply.surfaces == [0] and reply.masses == ["context"]


def test_a_neighbours_facade_facing_the_maximum_volume_is_not_flagged(store):
    # the maximum volume is what a run carves, not an obstruction: a window on the plot line facing it is the usual case
    input_file_changes.add_input(store, "p", "max_volume", "volume.ply", box_bytes([0, 0, 5]))
    input_file_changes.add_input(store, "p", "context", "town.ply", box_bytes([40, 0, 5]))          # the neighbour itself is not in the context
    window = _quad([(5.02, -1, 2), (5.02, -1, 4), (5.02, 1, 4), (5.02, 1, 2)])          # on the neighbour's face, facing -x
    surface_sets.add_criterion_test_surface(store, "p", "1", "windows.ply", _ply(window))
    assert check_test_surface_file(store, "p", "windows.ply").surfaces == []


def test_a_courtyard_floor_inside_the_maximum_volume_is_not_flagged(store):
    input_file_changes.add_input(store, "p", "max_volume", "volume.ply", box_bytes([0, 0, 5]))
    input_file_changes.add_input(store, "p", "context", "town.ply", box_bytes([40, 0, 5]))
    surface_sets.add_criterion_test_surface(store, "p", "1", "courtyard.ply", _ply(_roof(0.0, facing_up=True)))
    assert check_test_surface_file(store, "p", "courtyard.ply").surfaces == []


def test_the_route_answers_the_check_and_404_for_an_unknown_file(tmp_path):
    client, _ = build_client(tmp_path / "projects")
    create_project(client)
    assert client.get("/api/projects/p/inspect/test_surfaces/none.ply/facing-into-mass").status_code == 404
    assert upload(client, "p", "context", ("town.ply", box_bytes([0, 0, 5]))).status_code == 200
    assert upload_test_surfaces(client, "p", ("roofs.ply", _roofs_file())).status_code == 200
    reply = client.get("/api/projects/p/inspect/test_surfaces/roofs.ply/facing-into-mass")
    assert reply.status_code == 200 and len(reply.json()["surfaces"]) == 1 and reply.json()["masses"] == ["context"]


def test_a_context_replaced_in_the_folder_is_what_the_check_reads(tmp_path):
    client, _ = build_client(tmp_path / "projects")
    create_project(client)
    assert upload(client, "p", "context", ("town.ply", box_bytes([40, 0, 5]))).status_code == 200      # not under the roof
    assert upload_test_surfaces(client, "p", ("roofs.ply", _roofs_file())).status_code == 200
    url = "/api/projects/p/inspect/test_surfaces/roofs.ply/facing-into-mass"
    assert client.get(url).json()["surfaces"] == []
    stored = tmp_path / "projects" / "p" / "inputs" / "context" / "town.ply"
    old_time = stored.stat().st_mtime_ns
    stored.write_bytes(box_bytes([0, 0, 5]))
    os.utime(stored, ns=(old_time + 10 ** 9, old_time + 10 ** 9))
    assert len(client.get(url).json()["surfaces"]) == 1


def test_a_failure_of_the_inside_test_answers_503_with_a_sentence(tmp_path, monkeypatch):
    client, _ = build_client(tmp_path / "projects")
    create_project(client)
    assert upload(client, "p", "context", ("town.ply", box_bytes([0, 0, 5]))).status_code == 200
    assert upload_test_surfaces(client, "p", ("roofs.ply", _roofs_file())).status_code == 200

    def fail(*_arguments, **_keywords):
        raise RuntimeError("CUDA error: out of memory")

    monkeypatch.setattr("urbansolarcarver.envelope.solar_check.points_inside", fail)
    reply = client.get("/api/projects/p/inspect/test_surfaces/roofs.ply/facing-into-mass")
    assert reply.status_code == 503
    assert reply.json()["detail"] == facing_into_mass.INSIDE_TEST_FAILED_TEXT
