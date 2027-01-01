"""The optional context and terrain inputs: config keys, path resolution, validation and loading."""
import numpy as np
import pytest
import trimesh
import yaml

from urbansolarcarver.errors import InputError, UrbanSolarCarverWarning
from urbansolarcarver.geometry.io import is_closed, load_optional_mesh, validate_inputs
from urbansolarcarver.settings.load_config import build_config, load_config
from urbansolarcarver.settings.stage_settings import PreprocessingSettings


def _minimal_values(tmp_mesh_files, tmp_path):
    vol, srf = tmp_mesh_files
    return {"max_volume_path": str(vol), "test_surface_path": str(srf), "out_dir": str(tmp_path / "out"),
            "mode": "tilted_plane", "tilted_plane_angle_deg": 45.0}


def test_preprocessing_settings_carry_the_context_and_terrain_paths(tmp_mesh_files, tmp_path):
    values = _minimal_values(tmp_mesh_files, tmp_path)
    values.update(context_path=str(tmp_path / "ctx.ply"), terrain_path=str(tmp_path / "ground.ply"))
    settings = PreprocessingSettings.from_config(build_config(values))
    assert settings.context_path == str(tmp_path / "ctx.ply")
    assert settings.terrain_path == str(tmp_path / "ground.ply")


def test_relative_context_paths_resolve_against_the_yaml_folder(tmp_mesh_files, tmp_path):
    folder = tmp_path / "sub"
    folder.mkdir()
    values = _minimal_values(tmp_mesh_files, tmp_path)
    values.update(context_path="ctx.ply", terrain_path="ground.ply")
    config_path = folder / "config.yaml"
    config_path.write_text(yaml.safe_dump(values), encoding="utf-8")
    cfg = load_config(str(config_path))
    assert cfg.context_path == str(folder / "ctx.ply")
    assert cfg.terrain_path == str(folder / "ground.ply")


@pytest.mark.parametrize("key", ["context_path", "terrain_path"])
def test_missing_context_file_is_an_input_error(tmp_mesh_files, tmp_path, key):
    values = _minimal_values(tmp_mesh_files, tmp_path)
    values[key] = str(tmp_path / "absent.ply")
    settings = PreprocessingSettings.from_config(build_config(values))
    with pytest.raises(InputError, match=key):
        validate_inputs(settings)


def test_empty_context_file_counts_as_absent(tmp_path):
    path = tmp_path / "empty.ply"
    trimesh.Trimesh(vertices=np.zeros((3, 3)), faces=np.zeros((0, 3), dtype=np.int64)).export(str(path))
    with pytest.warns(UrbanSolarCarverWarning, match="context"):
        assert load_optional_mesh(str(path), "context") is None
    assert load_optional_mesh(None, "context") is None


def _box_volumes(mesh):
    """The signed volume of each box of a mesh, whose triangles come box by box."""
    a, b, c = np.moveaxis(mesh.triangles[:len(mesh.faces) // 12 * 12] - mesh.bounds[0], 1, 0)
    return (np.einsum("ij,ij->i", a, np.cross(b, c)) / 6).reshape(-1, 12).sum(axis=1)


OPEN_WALL = trimesh.Trimesh([[-9, 0, 0], [-9, 5, 0], [-9, 5, 3]], [[0, 1, 2]])


@pytest.mark.parametrize("others", [[], [OPEN_WALL]])
def test_each_closed_body_of_a_context_faces_outward(tmp_path, others):
    boxes = [trimesh.creation.box(extents=(1, 1, 1)).apply_translation((3 * i, 0, 0)) for i in range(3)]
    boxes[1].invert()
    path = tmp_path / "context.ply"
    trimesh.util.concatenate([*boxes, *others]).apply_translation((400_000, 4_500_000, 0)).export(str(path), encoding="ascii")
    context = load_optional_mesh(str(path), "context")
    np.testing.assert_allclose(_box_volumes(context), 1, rtol=1e-6)
    if others:
        np.testing.assert_allclose(context.face_normals[-1], OPEN_WALL.face_normals[0], atol=1e-9)


def _row_with_a_tall_box_inside_out():
    """A low box that faces outward, and a tall one at its side that faces inward."""
    tall = trimesh.creation.box(bounds=((1, 0, 0), (2, 1, 3)))
    tall.invert()
    return [trimesh.creation.box(bounds=((0, 0, 0), (1, 1, 1))), tall]


def test_boxes_at_each_others_side_are_turned_one_by_one_if_the_file_keeps_them_apart(tmp_path):
    scene = trimesh.Scene(_row_with_a_tall_box_inside_out())
    scene.export(str(tmp_path / "row.glb"))
    context = load_optional_mesh(str(tmp_path / "row.glb"), "context")
    assert sorted(_box_volumes(context).round(5)) == [1, 3]
    assert is_closed(context)


def test_boxes_that_share_corners_in_the_file_stay_as_they_are(tmp_path):
    trimesh.util.concatenate(_row_with_a_tall_box_inside_out()).export(str(tmp_path / "row.ply"))
    context = load_optional_mesh(str(tmp_path / "row.ply"), "context")
    assert sorted(_box_volumes(context).round(5)) == [-3, 1]


@pytest.mark.parametrize("meshes, closed", [
    ([trimesh.creation.box()], True),
    ([trimesh.creation.box(), trimesh.creation.box().apply_translation((1, 0, 0))], True),
    ([trimesh.creation.box(), OPEN_WALL], False),
])
def test_a_mesh_is_closed_also_if_its_solids_touch(meshes, closed):
    mesh = trimesh.util.concatenate(meshes)
    mesh.merge_vertices()
    assert is_closed(mesh) == closed
