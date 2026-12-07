"""Views with targets given as geometry (``view_targets``), through preprocessing and carving.

The hand-made scene, in metres, 1 m voxels: the maximum volume is a box 12 m wide (x 0 to 12), 6 m deep (y 2 to 8) and
12 m high; the test facade is a square at y = 0 (x and z 2 to 10) facing +y, toward the box; the target is a square of
the same size at y = 10, facing -y, back toward the facade. Every sight line from the facade to the target crosses the
box. The cubic grid is centred on the box and spans about y = -1.5 to 11.5, so it holds voxels behind the target too.
"""
import importlib
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest
import torch
import trimesh

from _plot_scene import FACADE_HEIGHT, FACADE_NORTHING, SCENE_SETTINGS, plot_scene
from urbansolarcarver.warp_kernels import dda_backend_available

pytestmark = pytest.mark.skipif(not dda_backend_available(torch.device("cpu")), reason="Warp CPU unavailable")

CPU = torch.device("cpu")
TARGET_Y = 10.0


def _square_facing_y(y, facing, x=(2.0, 10.0), z=(2.0, 10.0)):
    """A square in the plane at *y* spanning *x* and *z*, facing +y (*facing* 1) or -y (*facing* -1)."""
    (x0, x1), (z0, z1) = x, z
    vertices = [[x0, y, z0], [x1, y, z0], [x1, y, z1], [x0, y, z1]]
    faces = [[0, 2, 1], [0, 3, 2]] if facing > 0 else [[0, 1, 2], [0, 2, 3]]
    square = trimesh.Trimesh(vertices, faces, process=False)
    assert np.allclose(square.face_normals, [0.0, float(np.sign(facing)), 0.0])
    return square


def _square_facing_x(x, facing, y, z):
    """A square in the plane at *x* spanning *y* and *z*, facing +x (*facing* 1) or -x (*facing* -1)."""
    (y0, y1), (z0, z1) = y, z
    vertices = [[x, y0, z0], [x, y1, z0], [x, y1, z1], [x, y0, z1]]
    faces = [[0, 1, 2], [0, 2, 3]] if facing > 0 else [[0, 2, 1], [0, 3, 2]]
    square = trimesh.Trimesh(vertices, faces, process=False)
    assert np.allclose(square.face_normals, [float(np.sign(facing)), 0.0, 0.0])
    return square


def _box(lower, upper):
    return trimesh.creation.box(bounds=[lower, upper])


def _target_with_a_hidden_back():
    """A closed box (x and z 2 to 10, y 10 to 12) and, behind it, a small closed box (x and z 4 to 8, y 13 to 14) whose
    front face faces every test point but lies behind the large box from all of them."""
    return trimesh.util.concatenate([_box([2.0, 10.0, 2.0], [10.0, 12.0, 10.0]),
                                     _box([4.0, 13.0, 4.0], [8.0, 14.0, 8.0])])


def _write(folder, name, mesh) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.ply"
    mesh.export(path)
    return path


@dataclass
class TargetRun:
    """What one preprocessing run of the scene gave: the carver's call and result, the grid and the issues."""
    args: tuple
    kwargs: dict
    result: object
    scores: np.ndarray       # (X*Y*Z,) the whole grid's scores
    heights: np.ndarray      # (X*Y*Z,) the view height field
    occupied: np.ndarray     # (X*Y*Z,) bool, the voxels of the maximum volume
    centres: np.ndarray      # (X*Y*Z, 3) world voxel centres
    issues: list
    summary: dict
    frame: np.ndarray        # (3,) the world position of the run's local frame, in which the samples are given

    @property
    def samples(self):
        return self.kwargs["view_targets"]

    def sample_points_world(self):
        return self.samples.points + self.frame

    def open_and_built_rays_of_sample(self):
        """Per sample, the rays the run kept open (not skipped) and the rays it built, from its parts and skip masks."""
        from urbansolarcarver.view_targets import target_ray_set
        points, normals = self.args[4], self.args[5]
        opened = np.zeros(len(self.samples.points), dtype=np.int64)
        built = np.zeros(len(self.samples.points), dtype=np.int64)
        for part, bits, count in zip(self.result.view_parts, self.result.view_skip_bits, self.result.view_sub_rays):
            rays = target_ray_set(CPU, points, normals, self.samples, part, self.kwargs.get("point_weights"))
            assert rays.origins.shape[0] == count
            skipped = np.zeros(count, dtype=bool) if bits is None else np.unpackbits(bits, count=count).astype(bool)
            ids = rays.patch_ids.cpu().numpy()
            np.add.at(built, ids, 1)
            np.add.at(opened, ids[~skipped], 1)
        return opened, built


def _preprocess(folder, monkeypatch, targets, volume=None, facade=None, **values) -> TargetRun:
    """Preprocess the scene (or the *volume* and *facade* meshes given) in mode view with *targets*, a list of
    ``(name, mesh)``; *values* override any setting."""
    from urbansolarcarver import preprocessing
    from urbansolarcarver.load_config import user_config
    folder = Path(folder)
    volume = _box([0.0, 2.0, 0.0], [12.0, 8.0, 12.0]) if volume is None else volume
    facade = _square_facing_y(0.0, +1) if facade is None else facade
    stage = importlib.import_module("urbansolarcarver.api_core.preprocessing")
    carver, seen = stage.carve_with_sky_patch_rays, {}

    def spy(*args, **kwargs):
        seen.update(args=args, kwargs=kwargs, result=carver(*args, **kwargs))
        return seen["result"]

    monkeypatch.setattr(stage, "carve_with_sky_patch_rays", spy)
    settings = dict(SCENE_SETTINGS, max_volume_path=str(_write(folder, "volume", volume)),
                    test_surface_path=str(_write(folder, "facade", facade)), out_dir=str(folder / "run"), mode="view",
                    view_targets=[{"name": name, "path": str(_write(folder, f"target_{index}", mesh))}
                                  for index, (name, mesh) in enumerate(targets)])
    settings.update({key: str(value) if isinstance(value, Path) else value for key, value in values.items()})
    result = preprocessing(user_config(**settings), folder / "run" / "preprocessing")
    manifest = json.loads((result.out_dir / "manifest.json").read_text(encoding="utf-8"))
    grid = np.load(result.out_dir / "voxel_grid.npy")
    centres = (np.asarray(manifest["origin"], float)
               + (np.indices(grid.shape).reshape(3, -1).T + 0.5) * float(manifest["voxel_size"]))
    return TargetRun(seen["args"], seen["kwargs"], seen["result"], np.load(result.volume_path),
                     np.load(result.out_dir / manifest["view_heights_path"]), grid.reshape(-1) != 0, centres,
                     list(result.issues),
                     json.loads((result.out_dir / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8")),
                     np.asarray(manifest["origin"], float) - np.asarray(seen["args"][1], float))


def _between_the_squares(centres):
    """The voxels well inside the band of sight lines between facade and target (x and z 3 to 9)."""
    return np.all((centres[:, [0, 2]] > 3.0) & (centres[:, [0, 2]] < 9.0), axis=1)


# ---- The setting through preprocessing ----

def test_a_target_file_without_faces_is_refused_by_name(tmp_path):
    from urbansolarcarver import preprocessing
    from urbansolarcarver.errors import InputError
    from urbansolarcarver.load_config import user_config
    empty = tmp_path / "empty.ply"
    empty.write_bytes(b"")
    config = user_config(**SCENE_SETTINGS, mode="view", out_dir=str(tmp_path / "run"),
                         max_volume_path=str(_write(tmp_path, "volume", _box([0, 2, 0], [12, 8, 12]))),
                         test_surface_path=str(_write(tmp_path, "facade", _square_facing_y(0.0, +1))),
                         view_targets=[{"name": "Church", "path": str(empty)}])
    with pytest.raises(InputError, match=r"view_targets.*Church"):
        preprocessing(config, tmp_path / "run" / "preprocessing")


def test_a_missing_target_file_is_refused_by_name(tmp_path):
    from urbansolarcarver import preprocessing
    from urbansolarcarver.errors import InputError
    from urbansolarcarver.load_config import user_config
    config = user_config(**SCENE_SETTINGS, mode="view", out_dir=str(tmp_path / "run"),
                         max_volume_path=str(_write(tmp_path, "volume", _box([0, 2, 0], [12, 8, 12]))),
                         test_surface_path=str(_write(tmp_path, "facade", _square_facing_y(0.0, +1))),
                         view_targets=[{"name": "Church", "path": str(tmp_path / "nowhere.ply")}])
    with pytest.raises(InputError, match=r"view_targets.*Church"):
        preprocessing(config, tmp_path / "run" / "preprocessing")


def test_target_beyond_max_volume_carves_in_front_only(tmp_path, monkeypatch):
    run = _preprocess(tmp_path, monkeypatch, [("Target", _square_facing_y(TARGET_Y, -1))])
    on_lines = run.occupied & _between_the_squares(run.centres)
    assert on_lines.sum() > 50 and np.all(run.scores[on_lines] > 0.0)
    behind = run.centres[:, 1] - 0.5 >= TARGET_Y        # voxels whose near face lies at or past the target plane
    assert behind.any() and np.all(run.scores[behind] == 0.0)
    # The height field is set wherever a sight line scored.
    scored = run.scores > 0.0
    assert np.all(run.heights[scored] >= 0.0)
    assert run.result.view_parts == [(0, len(run.samples.points))]
    assert not any(issue.code.startswith("view_target") for issue in run.issues)


@pytest.mark.slow
def test_target_beyond_grid_scores_voxels_in_front(tmp_path, monkeypatch):
    """The target stands at y = 20, past the grid's far side (about y = 11.5). The ray length setting, 5 m, would end a
    ray before the box's far side (y = 8): a target ray runs to its own end."""
    run = _preprocess(tmp_path, monkeypatch, [("Far", _square_facing_y(20.0, -1))], ray_length=5.0)
    on_lines = run.occupied & _between_the_squares(run.centres)
    assert on_lines.sum() > 50 and np.all(run.scores[on_lines] > 0.0)
    assert np.any(run.scores[on_lines & (run.centres[:, 1] > 6.0)] > 0.0)


def test_picked_target_does_not_block_itself(tmp_path, monkeypatch):
    """The target is a part of the south face of a context block (y 10 to 14), as a set picked from the surroundings
    is; the test facade lies on the north face of another context block (y -4 to 0). Neither face blocks a ray."""
    context = trimesh.util.concatenate([_box([0.0, TARGET_Y, 0.0], [12.0, 14.0, 12.0]),
                                        _box([0.0, -4.0, 0.0], [12.0, 0.0, 12.0])])
    run = _preprocess(tmp_path, monkeypatch, [("Facade", _square_facing_y(TARGET_Y, -1))],
                      context_path=_write(tmp_path, "context", context))
    drop = run.result.ray_drop
    assert drop.rays_total > 1000
    assert drop.rays_dropped == 0 and drop.rays_blocked_by_targets == 0 and drop.test_points_fully_blocked == 0
    opened, _ = run.open_and_built_rays_of_sample()
    assert np.all(opened > 0)


@pytest.mark.parametrize("values", [{}, {"protect_hidden_views": True}, {"context_blocks_rays": False}],
                         ids=["default", "protect_hidden_views", "context_blocks_rays off"])
def test_target_hides_its_own_back(tmp_path, monkeypatch, values):
    """The target file holds a closed box and a small box behind it; it is not in the context (a box away from every
    sight line is). The small box's front faces every test point but gets no open ray; the large box's far face gets
    none either; its front keeps its rays."""
    away = _write(tmp_path, "context", _box([20.0, 20.0, 0.0], [22.0, 22.0, 2.0]))
    run = _preprocess(tmp_path, monkeypatch, [("Pavilion", _target_with_a_hidden_back())], context_path=away, **values)
    normals, y = run.samples.normals, run.sample_points_world()[:, 1]
    opened, built = run.open_and_built_rays_of_sample()
    facing_back = normals[:, 1] < -0.5
    hidden_front = facing_back & np.isclose(y, 13.0)
    seen_front = facing_back & np.isclose(y, TARGET_Y)
    far_face = (normals[:, 1] > 0.5) & np.isclose(y, 12.0)
    assert hidden_front.any() and np.all(built[hidden_front] > 0) and np.all(opened[hidden_front] == 0)
    assert far_face.any() and np.all(opened[far_face] == 0)
    assert np.all(opened[seen_front] > 0)
    assert run.result.ray_drop.rays_blocked_by_targets >= built[hidden_front].sum()
    assert run.result.ray_drop.rays_dropped == 0


@pytest.mark.slow
def test_context_behind_target_does_not_block(tmp_path, monkeypatch):
    """A context block stands 5 cm behind the target: each ray is tested only up to its own end, so the block drops
    nothing and the scores are those of the run without it."""
    target = [("Target", _square_facing_y(TARGET_Y, -1))]
    behind = _write(tmp_path, "context", _box([0.0, TARGET_Y + 0.05, 0.0], [12.0, 14.0, 12.0]))
    with_block = _preprocess(tmp_path / "a", monkeypatch, target, context_path=behind)
    without = _preprocess(tmp_path / "b", monkeypatch, target)
    assert with_block.result.ray_drop.rays_dropped == 0
    assert with_block.result.ray_drop.rays_total == without.result.ray_drop.rays_total > 0
    assert np.allclose(with_block.scores, without.scores, rtol=1e-5)


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:preprocessing.*have every ray blocked")
def test_ray_drop_adds_over_parts(tmp_path, monkeypatch):
    """A wall 6 m high between facade and box blocks part of the rays, the target's front box hides the small box behind
    it: with parts of 300 rays (three samples of 81 test points each) the ray drop adds up to that of one part."""
    wall = _write(tmp_path, "wall", _box([0.0, 0.5, 0.0], [12.0, 1.0, 6.0]))
    target = [("Pavilion", _target_with_a_hidden_back())]
    whole = _preprocess(tmp_path / "a", monkeypatch, target, context_path=wall)
    monkeypatch.setattr("urbansolarcarver.carving.VIEW_RAYS_PER_PART", 300)
    in_parts = _preprocess(tmp_path / "b", monkeypatch, target, context_path=wall)
    assert len(whole.result.view_parts) == 1 and len(in_parts.result.view_parts) > 10
    one, summed = whole.result.ray_drop, in_parts.result.ray_drop
    assert one.rays_dropped > 0 and one.rays_blocked_by_targets > 0
    for field in ("rays_total", "rays_dropped", "rays_blocked_by_targets", "test_points_fully_blocked"):
        assert getattr(summed, field) == getattr(one, field), field
    for field in ("weight_total", "weight_dropped", "weight_blocked_by_targets"):
        assert getattr(summed, field) == pytest.approx(getattr(one, field), rel=1e-9), field
    assert sum(in_parts.result.view_sub_rays) == sum(whole.result.view_sub_rays)
    assert np.allclose(in_parts.scores, whole.scores, rtol=1e-4, atol=1e-7)
    assert np.allclose(in_parts.heights, whole.heights)


@pytest.mark.filterwarnings("ignore:preprocessing. view target 'Statue' lies in the maximum volume")
def test_target_in_max_volume_warns(tmp_path, monkeypatch):
    run = _preprocess(tmp_path, monkeypatch, [("Statue", _square_facing_y(5.0, -1)),
                                               ("Church", _square_facing_y(TARGET_Y, -1))])
    [issue] = [issue for issue in run.issues if issue.code == "view_target_in_max_volume"]
    assert "Statue" in issue.message and "Church" not in issue.message
    assert "context" in issue.message


@pytest.mark.filterwarnings("ignore:preprocessing. the view targets")
def test_targets_coarsened_warns(tmp_path, monkeypatch):
    monkeypatch.setattr("urbansolarcarver.view_targets.MAX_TARGET_SAMPLES", 20)
    run = _preprocess(tmp_path, monkeypatch, [("Church", _square_facing_y(TARGET_Y, -1))])
    [issue] = [issue for issue in run.issues if issue.code == "view_targets_coarsened"]
    assert "Church" in issue.message and "voxel_size" in issue.message
    assert len(run.samples.points) <= 20
    view = run.summary["view"]
    assert view["targets"] == ["Church"] and view["samples"] == len(run.samples.points)
    assert view["spacing"] > view["spacing_wanted"] == 1.0


# ---- The plot scene (tests/_plot_scene.py), a target in place of a region ----

def _plot_run(folder, monkeypatch, target):
    """Preprocess the plot scene with *target* as its one target; the run and the plot's voxels in its frame."""
    scene = plot_scene(folder)
    volume, facade = trimesh.load(scene.volume), trimesh.load(scene.facade)
    run = _preprocess(folder, monkeypatch, [("Target", target)], volume=volume, facade=facade,
                      context_path=scene.context)
    return run, run.centres[run.occupied], run.scores[run.occupied]


def test_a_target_behind_the_plot_scores_the_side_toward_the_facade(tmp_path, monkeypatch):
    """A lawn on the ground 2 to 10 m south of the plot (y -16 to -8), facing up: the sight lines come down from the
    facade (up to 12 m high, at y = 16) across the plot, so they cross its north side, toward the facade, higher than
    its south side (up to 8.25 m at its north face, 3.75 m at its south face), and none passes above the line from the
    facade's top to the lawn's far edge."""
    far, near = -16.0, -8.0
    lawn = trimesh.Trimesh([[-6.0, far, 0.0], [6.0, far, 0.0], [6.0, near, 0.0], [-6.0, near, 0.0]],
                           [[0, 1, 2], [0, 2, 3]], process=False)
    assert np.allclose(lawn.face_normals, [0.0, 0.0, 1.0])
    run, centres, scores = _plot_run(tmp_path, monkeypatch, lawn)
    north, height = centres[:, 1], centres[:, 2]
    scored = scores > 0.0
    assert height[scored & (north > 4.0)].max() >= height[scored & (north < -4.0)].max() + 3.0
    # The highest sight line over a voxel's span, from the facade's top (y 16, z 12) to the lawn's far edge (y -16, z 0);
    # voxels wholly above it score 0.
    highest_line = FACADE_HEIGHT * (north + 0.5 - far) / (FACADE_NORTHING - far)
    wholly_above = height - 0.5 > highest_line
    assert wholly_above.sum() > 500 and np.all(scores[wholly_above] == 0.0)
    assert not any(issue.code == "view_target_in_max_volume" for issue in run.issues)


def test_a_target_away_from_the_plot_scores_nothing(tmp_path, monkeypatch):
    """A target east of the street, facing west: the sight lines run from the facade (y = 16) to it (y 8 to 16) and never
    reach the plot (y up to 6)."""
    target = _square_facing_x(20.0, -1, y=(8.0, FACADE_NORTHING), z=(0.0, FACADE_HEIGHT))
    run, _, scores = _plot_run(tmp_path, monkeypatch, target)
    assert run.result.ray_drop.rays_total > 0
    assert scores.max() == 0.0


# ---- Carving, small cases ----

def _rays_as_given(origins, directions, lengths, normals=None):
    """A SkyPatchRaySet of rays as given, one test point per ray, each with its length."""
    from urbansolarcarver.carving import SkyPatchRaySet
    origins = torch.as_tensor(origins, dtype=torch.float32)
    count = origins.shape[0]
    normals = torch.as_tensor(directions if normals is None else normals, dtype=torch.float32)
    return SkyPatchRaySet(origins=origins, directions=torch.as_tensor(directions, dtype=torch.float32),
                          patch_ids=torch.arange(count), point_ids=torch.arange(count, dtype=torch.int32),
                          surface_normals=normals, point_weights=None,
                          patch_weights=torch.full((count,), 1.0 / count), lengths=torch.as_tensor(lengths,
                                                                                                  dtype=torch.float32))


def _wall_at_y(y):
    """A blocking mesh: a square at *y* spanning x and z -10 to 10."""
    from urbansolarcarver.context_geometry import build_blocking_mesh
    return build_blocking_mesh([_square_facing_y(y, -1, x=(-10.0, 10.0), z=(-10.0, 10.0))], CPU)


def test_the_context_test_of_rays_as_given_keeps_the_lengths_of_the_rays_it_keeps():
    """A wall at y = 5; one ray 10 m long goes up +y into it, the other, 3 m long, down -y away from it."""
    from urbansolarcarver.carving import _drop_blocked
    rays = _rays_as_given([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]], [[0.0, 1.0, 0.0], [0.0, -1.0, 0.0]], [10.0, 3.0])
    kept, skip, _ = _drop_blocked(rays, _wall_at_y(5.0), ray_length=60.0)
    assert skip is None and kept.origins.shape[0] == 1
    assert kept.lengths.tolist() == [3.0]


def test_the_target_context_test_keeps_every_ray_and_marks_the_blocked_ones():
    """Three rays up +y, a wall at y = 5 in the context and one at y = 8 among the targets: a 4 m ray reaches neither,
    a 6 m one the context, a 9 m one the target. Every ray stays, the skip mask marks the two blocked, and the ray
    drop counts one for the context and one for the target."""
    from urbansolarcarver.carving import _drop_blocked_by_length
    rays = _rays_as_given([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [2.0, 6.0, 0.0]], [[0.0, 1.0, 0.0]] * 3,
                          [4.0, 6.0, 3.0])
    kept, skip, blocking = _drop_blocked_by_length(rays, _wall_at_y(5.0), _wall_at_y(8.0))
    assert kept is rays
    assert skip.dtype == torch.uint8 and skip.tolist() == [0, 1, 1]
    drop = blocking.ray_drop()
    assert (drop.rays_total, drop.rays_dropped, drop.rays_blocked_by_targets) == (3, 1, 1)
    assert drop.weight_total == pytest.approx(1.0) and drop.weight_blocked_by_targets == pytest.approx(1.0 / 3.0)
    assert drop.test_points_fully_blocked == 2


def test_a_target_ray_does_not_reach_the_face_it_ends_at():
    """Test points facing the target face head on, their rays ending 1 cm before it (as target_ray_set builds them):
    the mesh test starts 1 cm off the test surface and still stops short of the face."""
    from urbansolarcarver.carving import _drop_blocked_by_length
    from urbansolarcarver.view_targets import TARGET_END_OFFSET_M
    distances = np.linspace(0.5, 40.0, 200)
    origins = np.column_stack([np.linspace(-5.0, 5.0, 200), 8.0 - distances, np.zeros(200)])
    rays = _rays_as_given(origins, [[0.0, 1.0, 0.0]] * 200, distances - TARGET_END_OFFSET_M)
    _, skip, blocking = _drop_blocked_by_length(rays, _wall_at_y(8.0), _wall_at_y(8.0))
    assert int(skip.sum()) == 0 and blocking.ray_drop().rays_dropped == 0


def test_the_target_context_test_in_small_launches_gives_what_one_launch_gives(monkeypatch):
    """Rays up +y at many lengths, every other one starting past the context wall at y = 5, and a target wall at y = 8:
    launched 7 rays at a time, the skip mask and the sums per test point are those of one launch."""
    from urbansolarcarver.carving import _drop_blocked_by_length
    count = 200
    starts = np.where(np.arange(count) % 2 == 0, 0.0, 6.0)
    origins = np.column_stack([np.linspace(-5.0, 5.0, count), starts, np.zeros(count)])
    rays = _rays_as_given(origins, [[0.0, 1.0, 0.0]] * count, np.linspace(1.0, 12.0, count))
    _, one_skip, one = _drop_blocked_by_length(rays, _wall_at_y(5.0), _wall_at_y(8.0))
    import urbansolarcarver.carving as carving
    launch_sizes, launch = [], carving.mesh_blocks_rays

    def counting_launch(mesh, origins, *args, **kwargs):
        launch_sizes.append(int(origins.shape[0]))
        return launch(mesh, origins, *args, **kwargs)

    monkeypatch.setattr(carving, "mesh_blocks_rays", counting_launch)
    monkeypatch.setattr("urbansolarcarver.ray_tracing._SUB_RAYS_PER_MESH_LAUNCH", 7)
    _, sliced_skip, sliced = _drop_blocked_by_length(rays, _wall_at_y(5.0), _wall_at_y(8.0))
    assert max(launch_sizes) == 7 and sum(launch_sizes) > count
    assert 0 < int(one.context_of_point.sum()) < count and int(one.targets_of_point.sum()) > 0
    assert torch.equal(sliced_skip, one_skip)
    for mine, theirs in zip(sliced, one):
        assert torch.equal(mine, theirs)


def test_cells_and_targets_together_are_refused():
    from urbansolarcarver.carving import carve_with_sky_patch_rays
    from urbansolarcarver.load_config import user_config
    from urbansolarcarver.stage_settings import PreprocessingSettings
    from urbansolarcarver.view_regions import ViewCells
    from urbansolarcarver.view_targets import target_samples
    settings = PreprocessingSettings.from_config(user_config(
        max_volume_path="unused", test_surface_path="unused", out_dir="unused", mode="daylight", device="cpu"))
    cells = ViewCells(cells=np.array([[0.0, 0.1, 0.0, 0.1]]), centres=np.array([[1.0, 0.0, 0.0]]),
                      weights=np.array([1.0]), region_of_cell=np.array([0], dtype=np.int32),
                      starts_at_m=np.array([0.0]), level_m=np.array([np.nan]))
    samples = target_samples([_square_facing_y(TARGET_Y, -1)], 1.0)
    with pytest.raises(ValueError, match="view_cells.*view_targets|view_targets.*view_cells"):
        carve_with_sky_patch_rays(torch.zeros((4, 4, 4), dtype=torch.uint8), np.zeros(3), 4.0, 4,
                                  np.zeros((1, 3)), np.array([[0.0, 1.0, 0.0]]), settings, None, ray_batch_size=0,
                                  view_cells=cells, view_targets=samples)


@pytest.mark.skipif(not torch.cuda.is_available(), reason="needs a CUDA device")
def test_lengths_on_another_device_than_the_rays_are_refused():
    from urbansolarcarver.ray_tracing import mesh_blocks_rays
    from urbansolarcarver.context_geometry import build_blocking_mesh
    cuda = torch.device("cuda")
    mesh = build_blocking_mesh([_square_facing_y(5.0, -1, x=(-10.0, 10.0), z=(-10.0, 10.0))], cuda)
    origins = torch.zeros((1, 3), device=cuda)
    directions = torch.tensor([[0.0, 1.0, 0.0]], device=cuda)
    with pytest.raises(ValueError, match="device"):
        mesh_blocks_rays(mesh, origins, directions, torch.zeros(1, dtype=torch.int32, device=cuda), directions, 60.0,
                         ray_lengths=torch.tensor([10.0]))
