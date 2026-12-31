"""The viewpoint of a view criterion (viewpoint, person_height_m, standing_max_slope_deg): a standing person's eyes above the test
surface, looking every way, against the surface itself."""
import json
import math

import numpy as np
import pytest
import torch
import trimesh

from _geometry import box_between
from urbansolarcarver.rays.warp_kernels import dda_backend_available

pytestmark = pytest.mark.skipif(not dda_backend_available(torch.device("cpu")), reason="Warp CPU unavailable")

# A region to the east from 10 degrees below the horizon to 10 above it, and its part above.
EAST = {"name": "East", "outline": [[80, -10], [100, -10], [100, 10], [80, 10]]}
EAST_UP = {"name": "East", "outline": [[80, 0], [100, 0], [100, 10], [80, 10]]}


def _panel(corners):
    return trimesh.Trimesh(vertices=corners, faces=[[0, 1, 2], [0, 2, 3]], process=False)


def _street(x=-6.0, slope=0.0, width=4.0):
    """A 4 m wide street west of the volume, sloping up to the north by *slope* degrees, facing up."""
    rise = 8.0 * math.tan(math.radians(slope))
    return _panel([[x - width, 1, 1], [x, 1, 1], [x, 9, 1 + rise], [x - width, 9, 1 + rise]])


def _wall(x=-2.0):
    """A facade facing east, toward the volume."""
    return _panel([[x, 1, 1], [x, 9, 1], [x, 9, 7], [x, 1, 7]])


def _run(tmp_path, surfaces, name="run", **settings):
    from urbansolarcarver import preprocessing
    from urbansolarcarver.geometry.io import save_mesh
    from urbansolarcarver import user_config
    folder = tmp_path / name
    folder.mkdir()
    save_mesh(box_between([0, 0, 0], [10, 10, 10]), str(folder / "volume.ply"))
    save_mesh(trimesh.util.concatenate(surfaces), str(folder / "surfaces.ply"))
    config = {"max_volume_path": str(folder / "volume.ply"), "test_surface_path": str(folder / "surfaces.ply"), "mode": "view",
              "voxel_size": 1.0, "grid_step": 1.0, "out_dir": str(folder / "out"), "device": "cpu", "rays_per_patch": 4,
              "view_regions": [EAST_UP], **settings}
    if "view_targets" in settings:
        del config["view_regions"]
    result = preprocessing(user_config(**config), folder / "out" / "preprocessing")
    manifest = json.loads((result.out_dir / "manifest.json").read_text(encoding="utf-8"))
    from urbansolarcarver.envelope.view_measure import ViewMeasure
    return result, manifest, ViewMeasure.load(result.out_dir / manifest["view_measure_path"]), np.load(result.out_dir / "scores.npy")


def _issues(result):
    return {issue.code for issue in result.issues}


def _lowest_scored(scores):
    """The lowest layer of voxels of the cubic grid with a score."""
    return int(np.flatnonzero(scores.reshape((round(scores.size ** (1 / 3)),) * 3).sum(axis=(0, 1)) > 0).min())


def test_sight_lines_start_at_the_persons_eyes(tmp_path):
    """Views at and above the horizon go through the voxels from the eye up: none below it scores. The street is 1 m above the base
    and the grid starts a voxel below it, so eyes 2 m and 5 m high, 3 and 6 m above the base, look into the fifth and the eighth layer."""
    _r, _m, low, at_2 = _run(tmp_path, [_street()], "a", viewpoint="standing", person_height_m=2.0)
    _r, _m, high, at_5 = _run(tmp_path, [_street()], "b", viewpoint="standing", person_height_m=5.0)
    assert (_lowest_scored(at_2), _lowest_scored(at_5)) == (4, 7)
    assert (low.points[0, 2], high.points[0, 2]) == pytest.approx((3.0, 6.0), abs=1e-5)


def test_a_person_sees_below_the_horizon_and_a_level_surface_does_not(tmp_path):
    _r, _m, surface, _s = _run(tmp_path, [_street()], "a", view_regions=[EAST])
    _r, _m, standing, _s = _run(tmp_path, [_street()], "b", view_regions=[EAST], viewpoint="standing")
    assert (surface.open_empty / standing.open_empty) == pytest.approx(0.5, abs=0.02)


def test_the_test_points_written_and_the_datum_of_the_heights_stay_on_the_surface(tmp_path):
    result, manifest, _measure, _scores = _run(tmp_path, [_street()], viewpoint="standing")
    points = np.load(result.out_dir / "test_points.npy")
    assert points[:, 2] == pytest.approx(1.0) and np.load(result.out_dir / "test_normals.npy")[:, 2] == pytest.approx(1.0)
    diagnostic = json.loads(next(result.out_dir.rglob("*diagnostic*.json")).read_text(encoding="utf-8"))
    view = diagnostic["summary"]["view"] if "summary" in diagnostic else diagnostic["view"]
    assert view["points_lowest_z"] == pytest.approx(1.0)
    assert (view["viewpoint"], view["person_height_m"], view["points_left_out"]) == ("standing", 1.5, 0)


def test_a_wall_is_left_out_for_a_standing_person_and_told(tmp_path):
    result, _m, measure, scores = _run(tmp_path, [_street(), _wall()], "a", viewpoint="standing")
    _r, _m, _measure, alone = _run(tmp_path, [_street()], "b", viewpoint="standing")
    assert "view_surfaces_too_steep" in _issues(result)
    assert ((measure.open_empty.sum(axis=0) == 0) == (measure.point_weights == 0)).all()
    assert scores.sum() == pytest.approx(alone.sum(), rel=0.02)


def test_the_highest_test_point_is_one_that_counts(tmp_path):
    """The wall reaches 6 m above the street and is left out, so the heights of the rule end at the street."""
    _result, manifest, _measure, _scores = _run(tmp_path, [_street(), _wall()], viewpoint="standing")
    assert manifest["view_points_top_m"] == pytest.approx(0.0, abs=1e-6)
    assert _run(tmp_path, [_street(), _wall()], "surface")[1]["view_points_top_m"] > 4


@pytest.mark.parametrize("rule", [{"threshold": "view_kept", "view_kept": 0.7}, {"threshold": "view_from_height", "view_from_height_m": 0.0}])
def test_only_walls_warn_for_a_standing_person_and_the_run_carves_nothing(tmp_path, rule):
    from urbansolarcarver import thresholding, user_config
    result, _m, _measure, scores = _run(tmp_path, [_wall()], viewpoint="standing", **rule)
    assert _issues(result) == {"view_no_surface_to_stand_on"} and not scores.any()
    folder = tmp_path / "run"
    config = user_config(max_volume_path=str(folder / "volume.ply"), test_surface_path=str(folder / "surfaces.ply"), mode="view", voxel_size=1.0,
                         grid_step=1.0, out_dir=str(folder / "out"), device="cpu", rays_per_patch=4, view_regions=[EAST_UP], viewpoint="standing", **rule)
    carved = thresholding(result, config, folder / "out" / "thresholding")
    assert "view_no_open_rays" in _issues(carved)
    mask = np.load(next((folder / "out" / "thresholding").glob("*mask*.npy")))
    assert mask.sum() == 10 ** 3        # every voxel of the maximum volume


def test_ground_seen_from_the_surface_still_counts_and_warns(tmp_path):
    result, _m, measure, _s = _run(tmp_path, [_street(), _wall()])
    assert "view_surfaces_suit_standing" in _issues(result)
    assert (measure.open_empty.sum(axis=0) > 0).all()
    assert not _issues(_run(tmp_path, [_wall()], "wall")[0]) & {"view_surfaces_suit_standing", "view_surfaces_too_steep"}


@pytest.mark.parametrize("slope, limit, stands", [(19.5, 20, True), (20, 20, True), (20.5, 20, False), (30, 35, True)])
def test_the_slope_limit_decides_what_suits_a_person(tmp_path, slope, limit, stands):
    if stands:
        result, *_ = _run(tmp_path, [_street(slope=slope)], viewpoint="standing", standing_max_slope_deg=limit)
        assert "view_surfaces_too_steep" not in _issues(result)
    else:
        assert "view_no_surface_to_stand_on" in _issues(_run(tmp_path, [_street(slope=slope)], viewpoint="standing", standing_max_slope_deg=limit)[0])


def test_a_person_sees_a_target_below_the_eyes(tmp_path):
    """A target past the volume whose face looks west, lower than the eyes and higher than the street."""
    from urbansolarcarver.geometry.io import save_mesh
    target = _panel([[14, 2, 1.2], [14, 2, 2.2], [14, 8, 2.2], [14, 8, 1.2]])
    if target.face_normals[0, 0] > 0:
        target.invert()
    save_mesh(target, str(tmp_path / "target.ply"))
    targets = dict(view_targets=[{"name": "Monument", "path": str(tmp_path / "target.ply")}])
    _r, _m, measure, scores = _run(tmp_path, [_street()], "a", viewpoint="standing", person_height_m=3.0, **targets)
    assert (measure.open_empty.sum(axis=0) > 0).all() and scores.sum() > 0
    below = dict(view_targets=[{"name": "Monument", "path": str(tmp_path / "target.ply")}])
    _r, _m, flat, _s = _run(tmp_path, [_panel([[-10, 1, 2.5], [-6, 1, 2.5], [-6, 9, 2.5], [-10, 9, 2.5]])], "b", **below)
    assert flat.open_empty.sum() == 0


def test_the_surface_viewpoint_is_the_default_and_its_unread_settings_rerun_nothing():
    from urbansolarcarver import user_config
    from urbansolarcarver.settings.stage_settings import PreprocessingSettings
    base = {"max_volume_path": "a.ply", "test_surface_path": "b.ply", "mode": "view", "view_regions": [EAST],
            "out_dir": "out"}

    def values(**more):
        return PreprocessingSettings.from_config(user_config(**{**base, **more})).effective_values()
    assert values()["viewpoint"] == "surface" and values() == values(person_height_m=1.7)
    assert values(viewpoint="standing") != values(viewpoint="standing", person_height_m=1.7)
