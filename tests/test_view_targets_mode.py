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
from urbansolarcarver.rays.warp_kernels import dda_backend_available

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
    settings: dict           # the config values the run was made with
    out_dir: Path            # the preprocessing folder

    @property
    def samples(self):
        return self.kwargs["view_targets"]

    def sample_points_world(self):
        return self.samples.points + self.frame

    def open_and_built_rays_of_sample(self):
        """Per sample, the rays the run kept open (not skipped) and the rays it built, from its parts and skip masks."""
        from urbansolarcarver.envelope.view_targets import target_ray_set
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
    from urbansolarcarver.settings.load_config import user_config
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
                     np.asarray(manifest["origin"], float) - np.asarray(seen["args"][1], float), settings,
                     result.out_dir)


@dataclass
class Thresholded:
    """What one thresholding run gave."""
    mask: np.ndarray
    summary: dict
    issues: list
    out_dir: Path


def _threshold(run, folder, threshold, **values) -> Thresholded:
    """Threshold the preprocessed *run* with *threshold* (and *values* overriding its settings) into *folder*."""
    from urbansolarcarver import thresholding
    from urbansolarcarver.settings.load_config import user_config
    settings = {**run.settings, "threshold": threshold}
    settings.update({key: str(value) if isinstance(value, Path) else value for key, value in values.items()})
    result = thresholding(run.out_dir, user_config(**settings), Path(folder) / "thresholding")
    summary = json.loads((result.out_dir / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8"))
    return Thresholded(np.load(result.mask_path), summary, list(result.issues), result.out_dir)


def _between_the_squares(centres):
    """The voxels well inside the band of sight lines between facade and target (x and z 3 to 9)."""
    return np.all((centres[:, [0, 2]] > 3.0) & (centres[:, [0, 2]] < 9.0), axis=1)


# ---- The setting through preprocessing ----

def test_a_target_file_without_faces_is_refused_by_name(tmp_path):
    from urbansolarcarver import preprocessing
    from urbansolarcarver.errors import InputError
    from urbansolarcarver.settings.load_config import user_config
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
    from urbansolarcarver.settings.load_config import user_config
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
    monkeypatch.setattr("urbansolarcarver.envelope.carving.VIEW_RAYS_PER_PART", 300)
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
# Statue stands in front of Church and hides it from every test point.
@pytest.mark.filterwarnings("ignore:preprocessing. no test point sees view target 'Church'")
def test_target_in_max_volume_warns(tmp_path, monkeypatch):
    run = _preprocess(tmp_path, monkeypatch, [("Statue", _square_facing_y(5.0, -1)),
                                               ("Church", _square_facing_y(TARGET_Y, -1))])
    [issue] = [issue for issue in run.issues if issue.code == "view_target_in_max_volume"]
    assert "Statue" in issue.message and "Church" not in issue.message
    assert "context" in issue.message


@pytest.mark.filterwarnings("ignore:preprocessing. the view targets")
def test_targets_coarsened_warns(tmp_path, monkeypatch):
    monkeypatch.setattr("urbansolarcarver.envelope.view_targets.MAX_TARGET_SAMPLES", 20)
    run = _preprocess(tmp_path, monkeypatch, [("Church", _square_facing_y(TARGET_Y, -1))])
    [issue] = [issue for issue in run.issues if issue.code == "view_targets_coarsened"]
    assert "Church" in issue.message and "voxel_size" in issue.message
    assert len(run.samples.points) <= 20
    view = run.summary["view"]
    assert view["targets"] == ["Church"] and view["samples"] == len(run.samples.points)
    assert view["spacing"] > view["spacing_wanted"] == 1.0


# ---- The measure, the two threshold rules and the report ----

def _two_targets():
    """The target square at y = 10 cut in two at x = 6: West (x 2 to 6) and East (x 6 to 10)."""
    return [("West", _square_facing_y(TARGET_Y, -1, x=(2.0, 6.0))), ("East", _square_facing_y(TARGET_Y, -1, x=(6.0, 10.0)))]


@pytest.mark.filterwarnings("ignore:preprocessing.*have every ray blocked")
def test_a_target_run_writes_a_measure_of_its_samples_that_reads_back_the_same(tmp_path, monkeypatch):
    """Two targets, parts of ten samples (81 test points each) and a wall 6 m high in front of the facade, so the parts
    carry skip masks: the measure holds the run's samples, names and frame, and reads back the same."""
    from urbansolarcarver.envelope.view_measure import ViewMeasure
    monkeypatch.setattr("urbansolarcarver.envelope.carving.VIEW_RAYS_PER_PART", 81 * 10)
    wall = _write(tmp_path, "wall", _box([0.0, 0.5, 0.0], [12.0, 1.0, 6.0]))
    run = _preprocess(tmp_path, monkeypatch, _two_targets(), context_path=wall)
    measure = ViewMeasure.load(run.out_dir / "view_measure.npz")
    assert measure.cells is None and measure.region_names == ["West", "East"]
    for name in run.samples._fields:
        assert np.array_equal(getattr(measure.targets, name), getattr(run.samples, name)), name
    assert np.allclose(measure.frame, run.frame)
    assert measure.parts == run.result.view_parts and len(measure.parts) > 2
    assert all(bits is not None for bits in measure.skip_bits)
    assert measure.sub_rays_of_part == list(run.result.view_sub_rays)
    occupancy = np.load(run.out_dir / "voxel_grid.npy")
    measure.save(tmp_path / "again.npz")
    again = ViewMeasure.load(tmp_path / "again.npz")
    assert np.array_equal(again.open_weight(occupancy, device="cpu"), measure.open_weight(occupancy, device="cpu"))
    # The sums per sample add up to the sums per point, target by target, empty or not.
    for grid in (np.zeros_like(occupancy), occupancy):
        by_point, by_sample = measure.open_by_cell(grid, device="cpu")
        assert by_sample.shape == (len(run.samples.points),)
        assert np.allclose(by_point, measure.open_weight(grid, device="cpu"), rtol=1e-9, atol=1e-12)
        for target in range(2):
            assert np.isclose(by_sample[run.samples.target_of_sample == target].sum(), by_point[target].sum(),
                              rtol=1e-9)
    # Preprocessing measured the empty site per point and per sample; the wall leaves some of it closed.
    by_point, by_sample = measure.open_by_cell(np.zeros_like(occupancy), device="cpu")
    assert np.allclose(measure.open_empty, by_point, rtol=1e-9, atol=1e-12)
    assert np.allclose(measure.open_empty_of_cell, by_sample, rtol=1e-9, atol=1e-12)
    assert 0.0 < measure.open_empty.sum() < len(measure.points)
    view = run.summary["view"]
    assert view["rays_dropped_by_context"] == run.result.ray_drop.rays_dropped > 0
    assert view["weight_dropped_by_context_share"] == pytest.approx(run.result.ray_drop.weight_dropped_share)
    from urbansolarcarver.api_core._reporting import _view_setup_lines
    targets_line, rays_line, viewpoint_line = _view_setup_lines(view)
    assert "in front of it" in viewpoint_line
    assert "West, East" in targets_line and f"{run.result.ray_drop.rays_total:,}" in rays_line


@pytest.mark.filterwarnings("ignore:preprocessing. no test point sees view target 'Back'")
def test_target_no_point_sees_warns(tmp_path, monkeypatch):
    """Back stands behind Church and faces away from the facade: no sight line reaches it."""
    run = _preprocess(tmp_path, monkeypatch, [("Church", _square_facing_y(TARGET_Y, -1)),
                                               ("Back", _square_facing_y(TARGET_Y + 1.0, +1))])
    [issue] = [issue for issue in run.issues if issue.code == "view_target_unseen"]
    assert "Back" in issue.message and "Church" not in issue.message


@pytest.fixture(scope="module")
def target_run(tmp_path_factory):
    """The scene with the one target, preprocessed."""
    with pytest.MonkeyPatch.context() as patch:
        return _preprocess(tmp_path_factory.mktemp("target"), patch, [("Target", _square_facing_y(TARGET_Y, -1))])


@pytest.fixture(scope="module")
def whole_view_from_0(target_run, tmp_path_factory):
    """The scene thresholded under view_from_height at 0 m: every test point counted."""
    return _threshold(target_run, tmp_path_factory.mktemp("whole"), {"method": "view_from_height", "value": 0.0})


def test_whole_view_from_the_lowest_point_keeps_every_open_sight_line(target_run, whole_view_from_0):
    view = whole_view_from_0.summary["view"]
    assert view["counted"]["points"] == 81 and view["counted"]["view_kept"] == pytest.approx(1.0, abs=1e-6)
    assert view["view_kept"] == pytest.approx(1.0, abs=1e-6) and view["view_kept_start"] == 0.0
    assert view["looks_at"] == "targets" and [target["name"] for target in view["regions"]] == ["Target"]
    occupied = int(target_run.occupied.sum())
    assert 0 < whole_view_from_0.mask.sum() < occupied
    assert not any(issue.code == "view_counted_points_lose_view" for issue in whole_view_from_0.issues)


def test_the_open_weights_file_of_a_target_run_has_one_row_per_sample(target_run, whole_view_from_0):
    samples = target_run.samples
    count = len(samples.points)
    with np.load(whole_view_from_0.out_dir / "view_cells_open.npz") as stored:
        assert str(stored["kind"]) == "targets"
        assert stored["points"].shape == (count, 3) and stored["normals"].shape == (count, 3)
        assert stored["quads"].shape == (count, 4, 3)
        assert stored["target_of_sample"].shape == stored["open_empty"].shape == stored["open_now"].shape == (count,)
        # In world coordinates, the frame added back.
        assert np.allclose(stored["points"], samples.points + target_run.frame)
        assert np.allclose(stored["quads"], samples.quads + target_run.frame)
        assert np.array_equal(stored["normals"], samples.normals)
        assert np.array_equal(stored["target_of_sample"], samples.target_of_sample)
        # The whole view is kept: every sample is as open as on an empty site.
        assert np.all(stored["open_empty"] > 0.0)
        assert np.allclose(stored["open_now"], stored["open_empty"], rtol=1e-6)


def test_the_share_rule_reaches_the_share_asked(target_run, tmp_path):
    thresholded = _threshold(target_run, tmp_path, {"method": "view_kept", "value": 0.75})
    view = thresholded.summary["view"]
    assert view["view_kept"] >= 0.75 - 1e-6 and view["curve"] is not None
    assert 0 < thresholded.mask.sum() < int(target_run.occupied.sum())
    whole = _threshold(target_run, tmp_path / "whole", {"method": "view_kept", "value": 1.0})
    assert thresholded.mask.sum() > whole.mask.sum()


@pytest.mark.filterwarnings("ignore:preprocessing", "ignore:thresholding. no test point sees any view target")
def test_a_target_that_faces_away_carves_nothing_and_says_so(tmp_path, monkeypatch):
    run = _preprocess(tmp_path, monkeypatch, [("Target", _square_facing_y(TARGET_Y, +1))])
    thresholded = _threshold(run, tmp_path, {"method": "view_kept", "value": 0.75})
    assert thresholded.mask.sum() == run.occupied.sum()
    assert [(issue.code, issue.values) for issue in thresholded.issues] == [("view_no_open_rays", {"looking_at": "targets"})]


def test_the_cut_at_a_height_matches_a_run_with_only_the_points_above_it(target_run, tmp_path, monkeypatch):
    """The facade's rows stand at z 2 to 10; the cut at 3.5 m above the lowest counts the rows at z 6 to 10. A second run
    whose test surface is the facade from z 6 up alone, carved at a score cutoff of 0 with no smoothing and no slope
    limit, carves every voxel those points' sight lines cross. The ends of the sight lines are jittered by point number,
    which differs between the two runs, so the masks agree closely, not voxel for voxel."""
    from_height = _threshold(target_run, tmp_path / "height", {"method": "view_from_height", "value": 3.5})
    assert from_height.summary["view"]["counted"]["points"] == 5 * 9
    upper = _preprocess(tmp_path / "upper", monkeypatch, [("Target", _square_facing_y(TARGET_Y, -1))],
                        facade=_square_facing_y(0.0, +1, z=(6.0, 10.0)))
    only_upper = _threshold(upper, tmp_path / "upper", 0.0, score_smoothing=0.0, max_slope_deg=90.0)
    occupied = int(target_run.occupied.sum())
    assert 0 < from_height.mask.sum() < occupied
    assert (from_height.mask != only_upper.mask).sum() <= 0.01 * occupied


def test_the_report_gives_the_targets_their_samples_and_what_was_dropped():
    from urbansolarcarver.api_core._reporting import _view_setup_lines
    view = {"targets": ["Church", "Fountain"], "samples": 1200, "spacing": 1.5, "spacing_wanted": 1.0,
            "protect_hidden_views": True, "rays_total": 10000, "rays_dropped_by_context": 2000,
            "weight_dropped_by_context_share": 0.25, "rays_blocked_by_targets": 500,
            "weight_blocked_by_targets_share": 0.05, "points_top_m": 8.0, "points_lowest_z": 2.0}
    text = "\n".join(_view_setup_lines(view))
    assert "Church, Fountain" in text and "1,200 samples 1.5 m apart" in text and "coarsened from 1 m" in text
    assert "10,000" in text
    assert "2,000 (20.0%, 25.0% of the ray weight)" in text and "500 (5.0%, 5.0% of the ray weight)" in text
    assert "targets themselves" in text and "Protect hidden views" in text
    assert "region" not in text


def test_the_report_gives_the_view_kept_of_the_target_surface():
    from urbansolarcarver.api_core._reporting import _view_lines
    view = {"looks_at": "targets", "view_kept": 0.5, "view_kept_start": 0.25, "points_with_view": 10,
            "points_without_view_left": 2, "regions": [{"name": "Church", "view_kept": 0.5, "view_kept_start": 0.25}],
            "by_height": [], "counted": None, "curve": None}
    text = "\n".join(_view_lines(view, "view_kept"))
    assert "of the target surface" in text and "Church" in text and "toward" not in text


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
    # Kept whole from the lowest point: every voxel on a sight line goes.
    thresholded = _threshold(run, tmp_path, {"method": "view_from_height", "value": 0.0})
    assert thresholded.summary["view"]["counted"]["view_kept"] == pytest.approx(1.0, abs=1e-6)
    assert not thresholded.mask.reshape(-1)[run.occupied][scored].any()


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
    from urbansolarcarver.envelope.carving import SkyPatchRaySet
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
    from urbansolarcarver.rays.context_geometry import build_blocking_mesh
    return build_blocking_mesh([_square_facing_y(y, -1, x=(-10.0, 10.0), z=(-10.0, 10.0))], CPU)


def test_the_context_test_of_rays_as_given_keeps_the_lengths_of_the_rays_it_keeps():
    """A wall at y = 5; one ray 10 m long goes up +y into it, the other, 3 m long, down -y away from it."""
    from urbansolarcarver.envelope.carving import drop_blocked_patch_rays
    rays = _rays_as_given([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]], [[0.0, 1.0, 0.0], [0.0, -1.0, 0.0]], [10.0, 3.0])
    kept, skip, _ = drop_blocked_patch_rays(rays, _wall_at_y(5.0), ray_length=60.0)
    assert skip is None and kept.origins.shape[0] == 1
    assert kept.lengths.tolist() == [3.0]


def test_the_target_context_test_keeps_every_ray_and_marks_the_blocked_ones():
    """Three rays up +y, a wall at y = 5 in the context and one at y = 8 among the targets: a 4 m ray reaches neither,
    a 6 m one the context, a 9 m one the target. Every ray stays, the skip mask marks the two blocked, and the ray
    drop counts one for the context and one for the target."""
    from urbansolarcarver.envelope.carving import _drop_blocked_by_length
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
    from urbansolarcarver.envelope.carving import _drop_blocked_by_length
    from urbansolarcarver.envelope.view_targets import TARGET_END_OFFSET_M
    distances = np.linspace(0.5, 40.0, 200)
    origins = np.column_stack([np.linspace(-5.0, 5.0, 200), 8.0 - distances, np.zeros(200)])
    rays = _rays_as_given(origins, [[0.0, 1.0, 0.0]] * 200, distances - TARGET_END_OFFSET_M)
    _, skip, blocking = _drop_blocked_by_length(rays, _wall_at_y(8.0), _wall_at_y(8.0))
    assert int(skip.sum()) == 0 and blocking.ray_drop().rays_dropped == 0


def test_the_target_context_test_in_small_launches_gives_what_one_launch_gives(monkeypatch):
    """Rays up +y at many lengths, every other one starting past the context wall at y = 5, and a target wall at y = 8:
    launched 7 rays at a time, the skip mask and the sums per test point are those of one launch."""
    from urbansolarcarver.envelope.carving import _drop_blocked_by_length
    count = 200
    starts = np.where(np.arange(count) % 2 == 0, 0.0, 6.0)
    origins = np.column_stack([np.linspace(-5.0, 5.0, count), starts, np.zeros(count)])
    rays = _rays_as_given(origins, [[0.0, 1.0, 0.0]] * count, np.linspace(1.0, 12.0, count))
    _, one_skip, one = _drop_blocked_by_length(rays, _wall_at_y(5.0), _wall_at_y(8.0))
    import urbansolarcarver.envelope.carving as carving
    launch_sizes, launch = [], carving.mesh_blocks_rays

    def counting_launch(mesh, origins, *args, **kwargs):
        launch_sizes.append(int(origins.shape[0]))
        return launch(mesh, origins, *args, **kwargs)

    monkeypatch.setattr(carving, "mesh_blocks_rays", counting_launch)
    monkeypatch.setattr("urbansolarcarver.rays.ray_tracing._SUB_RAYS_PER_MESH_LAUNCH", 7)
    _, sliced_skip, sliced = _drop_blocked_by_length(rays, _wall_at_y(5.0), _wall_at_y(8.0))
    assert max(launch_sizes) == 7 and sum(launch_sizes) > count
    assert 0 < int(one.context_of_point.sum()) < count and int(one.targets_of_point.sum()) > 0
    assert torch.equal(sliced_skip, one_skip)
    for mine, theirs in zip(sliced, one):
        assert torch.equal(mine, theirs)


def test_cells_and_targets_together_are_refused():
    from urbansolarcarver.envelope.carving import carve_with_sky_patch_rays
    from urbansolarcarver.settings.load_config import user_config
    from urbansolarcarver.settings.stage_settings import PreprocessingSettings
    from urbansolarcarver.settings.view_regions import ViewCells
    from urbansolarcarver.envelope.view_targets import target_samples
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
    from urbansolarcarver.rays.ray_tracing import mesh_blocks_rays
    from urbansolarcarver.rays.context_geometry import build_blocking_mesh
    cuda = torch.device("cuda")
    mesh = build_blocking_mesh([_square_facing_y(5.0, -1, x=(-10.0, 10.0), z=(-10.0, 10.0))], cuda)
    origins = torch.zeros((1, 3), device=cuda)
    directions = torch.tensor([[0.0, 1.0, 0.0]], device=cuda)
    with pytest.raises(ValueError, match="device"):
        mesh_blocks_rays(mesh, origins, directions, torch.zeros(1, dtype=torch.int32, device=cuda), directions, 60.0,
                         ray_lengths=torch.tensor([10.0]))
