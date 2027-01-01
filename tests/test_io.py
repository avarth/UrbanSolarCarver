"""Mesh loading and saving (io.py)."""
import warnings
from types import SimpleNamespace

import numpy as np
import pytest
import trimesh

from urbansolarcarver.errors import InputError
from urbansolarcarver.geometry.io import USC_TO_GLTF, load_mesh, load_meshes, load_optional_mesh, save_mesh


def test_missing_file_is_an_input_error(tmp_path):
    with pytest.raises(InputError, match="not found"):
        load_mesh(str(tmp_path / "absent.ply"))


def test_file_without_triangles_is_an_input_error(tmp_path):
    path = tmp_path / "points_only.ply"
    trimesh.points.PointCloud(np.random.rand(10, 3)).export(str(path))
    with pytest.raises(InputError, match="no triangle geometry"):
        load_mesh(str(path))


def test_unreadable_file_is_an_input_error(tmp_path):
    path = tmp_path / "corrupt.ply"
    path.write_bytes(b"ply\nformat binary_little_endian 1.0\nelement vertex 3\n\x00\x01garbage")
    with pytest.raises(InputError, match="corrupt.ply"):
        load_mesh(str(path))


def test_inside_out_closed_mesh_is_turned_outward(tmp_path):
    box = trimesh.creation.box(extents=(2, 2, 2))
    box.invert()
    assert box.volume < 0
    path = tmp_path / "inverted.ply"
    save_mesh(box, str(path))
    loaded = load_mesh(str(path))
    assert loaded.volume > 0


def test_two_closed_bodies_one_inverted(tmp_path):
    a = trimesh.creation.box(extents=(1, 1, 1))
    b = trimesh.creation.box(extents=(1, 1, 1))
    b.apply_translation((3, 0, 0))
    b.invert()
    path = tmp_path / "pair.ply"
    save_mesh(trimesh.util.concatenate([a, b]), str(path))
    loaded = load_mesh(str(path))
    assert all(body.volume > 0 for body in loaded.split(only_watertight=True))


def _write_with_a_normal_per_face(mesh, path):
    """Write a mesh as CAD programs do for flat shading: each face has corners of its own, with the normal of the face."""
    flat = trimesh.Trimesh(mesh.triangles.reshape(-1, 3), np.arange(3 * len(mesh.faces)).reshape(-1, 3),
                           vertex_normals=np.repeat(mesh.face_normals, 3, axis=0), process=False)
    option = "vertex_normal" if path.suffix == ".ply" else "include_normals"
    flat.export(str(path), **{option: True})


@pytest.mark.parametrize("name", ["box.glb", "box.obj", "box.ply"])
def test_a_kept_volume_with_a_normal_per_face_is_closed_and_faces_outward(tmp_path, name):
    box = trimesh.creation.box(extents=(2, 2, 2))
    box.invert()
    _write_with_a_normal_per_face(box, tmp_path / name)
    loaded = load_optional_mesh(str(tmp_path / name), "kept_volume")
    assert loaded.is_watertight and loaded.volume == pytest.approx(8)


@pytest.mark.parametrize("name", ["box.glb", "box.obj", "box.ply"])
def test_the_panels_of_a_box_stay_separate_test_surfaces(tmp_path, name):
    _write_with_a_normal_per_face(trimesh.creation.box(extents=(2, 2, 2)), tmp_path / name)
    assert len(load_mesh(str(tmp_path / name)).vertices) > 8


def test_open_surface_keeps_its_side(tmp_path):
    quad = trimesh.Trimesh(vertices=[[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]],
                           faces=[[0, 1, 2], [0, 2, 3]])
    path = tmp_path / "quad.ply"
    save_mesh(quad, str(path))
    np.testing.assert_allclose(load_mesh(str(path)).face_normals[:, 2], 1.0)


def _georeferenced_box():
    box = trimesh.creation.box(extents=(30.0, 12.0, 20.0))
    box.apply_translation((500000.37, 4200000.61, 10.0))     # float32 spacing: 0.03 m at x, 0.5 m at y
    return box


def test_glb_keeps_georeferenced_coordinates_by_placing_the_offset_in_the_node(tmp_path):
    box = _georeferenced_box()
    path = tmp_path / "box.glb"
    save_mesh(box, str(path))
    loaded = load_mesh(str(path))
    assert np.abs(np.sort(loaded.vertices, axis=0) - np.sort(box.vertices, axis=0)).max() < 1e-4
    scene = trimesh.load(str(path))
    transform, geometry = scene.graph[scene.graph.nodes_geometry[0]]
    assert np.abs(transform[[0, 2], 3]).min() > 1e5                       # the offset, a double in the JSON, in glTF axes
    assert np.abs(scene.geometry[geometry].vertices).max() < 100.0        # float32 vertices near the origin


def _usc_box():
    box = trimesh.creation.box(extents=(2.0, 3.0, 10.0))     # tall in USC's Z
    box.apply_translation((5.0, 6.0, 7.0))
    return box


def _write_raw_glb(meshes_and_translations, path):
    """A GLB as another program writes it: the given glTF (Y-up) coordinates, stored as they are."""
    scene = trimesh.Scene()
    for mesh, translation in meshes_and_translations:
        scene.add_geometry(mesh, transform=trimesh.transformations.translation_matrix(translation))
    scene.export(str(path), file_type="glb")


def _in_gltf_axes(mesh):
    stored = mesh.copy()
    stored.apply_transform(USC_TO_GLTF)
    return stored


def test_a_y_up_glb_loads_standing(tmp_path):
    box = _usc_box()
    _write_raw_glb([(_in_gltf_axes(box), (0, 0, 0))], tmp_path / "box.glb")
    loaded = load_mesh(str(tmp_path / "box.glb"))
    np.testing.assert_allclose(loaded.extents, (2.0, 3.0, 10.0), atol=1e-6)
    np.testing.assert_allclose(loaded.bounds, box.bounds, atol=1e-6)


def test_every_node_of_a_y_up_glb_loads_standing_in_place(tmp_path):
    # two objects, the second moved by its node 20 m along glTF -Z, which is USC +Y
    _write_raw_glb([(_in_gltf_axes(_usc_box()), (0, 0, 0)), (_in_gltf_axes(_usc_box()), (0, 0, -20.0))], tmp_path / "two.glb")
    loaded = load_mesh(str(tmp_path / "two.glb"))
    np.testing.assert_allclose(loaded.bounds, [[4.0, 4.5, 2.0], [6.0, 27.5, 12.0]], atol=1e-6)


def test_save_glb_stores_y_up_coordinates(tmp_path):
    box = _usc_box()
    save_mesh(box, str(tmp_path / "box.glb"))
    raw = trimesh.load(str(tmp_path / "box.glb"), force="mesh", process=False)
    np.testing.assert_allclose(raw.extents, (2.0, 10.0, 3.0), atol=1e-5)
    loaded = load_mesh(str(tmp_path / "box.glb"))
    np.testing.assert_allclose(loaded.bounds, box.bounds, atol=1e-5)
    assert (loaded.face_normals[:, 2] > 0.99).sum() == 2                  # the top still faces up


@pytest.mark.parametrize("name", ["box.stl", "box.glb", "box.ply"])
def test_only_stl_warns_that_georeferenced_coordinates_are_rounded_to_float32(tmp_path, name):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        save_mesh(_georeferenced_box(), str(tmp_path / name))
    rounded = [str(w.message) for w in caught if "float32" in str(w.message)]
    assert len(rounded) == (1 if name.endswith(".stl") else 0)
    assert all(name in message for message in rounded)


def test_stl_near_the_origin_does_not_warn(tmp_path):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        save_mesh(trimesh.creation.box(extents=(30.0, 12.0, 20.0)), str(tmp_path / "box.stl"))
    assert not [w for w in caught if "float32" in str(w.message)]


@pytest.mark.parametrize("file_type, reported", [("stl", True), ("stl_ascii", False)])
def test_a_run_reports_rounded_coordinates_in_a_binary_stl(tmp_path, file_type, reported):
    path = tmp_path / "box.stl"
    _georeferenced_box().export(str(path), file_type=file_type)
    settings = SimpleNamespace(max_volume_path=str(path), test_surface_path=str(path), voxel_size=1.0)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        load_meshes(settings)
    assert any("float32" in str(item.message) for item in caught) == reported
