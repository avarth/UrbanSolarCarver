"""View studies (solar_check, check_settings.view_from): the view directions against closed forms and Ladybug's vectors, the
standing eye on surfaces that face up, the case without neighbors, the points left out and the figures by feature."""
import math

import numpy as np
import pytest
import torch
import trimesh

from _geometry import box_between
from urbansolarcarver.warp_kernels import dda_backend_available

REQUIRES_WARP_CPU = pytest.mark.skipif(not dda_backend_available(torch.device("cpu")), reason="Warp CPU unavailable")

UP, NORTH, EAST, WEST = [0.0, 0.0, 1.0], [0.0, 1.0, 0.0], [1.0, 0.0, 0.0], [-1.0, 0.0, 0.0]
EYE = 1.5
SUN_AND_SKY = ["sky_component", "cooling_sky", "sky_view"]


def _settings(metric, **values):
    from urbansolarcarver.check_settings import build_check_settings
    return build_check_settings({"metric": metric, "view_from": "surfaces", "rays_per_patch": 9, **values})


def _region(name, low, high, bottom=-2, top=2):
    return {"name": name, "outlines": [[[low, bottom], [high, bottom], [high, top], [low, top]]]}


def _evaluate(metric, points, normals, mesh=None, **settings):
    from urbansolarcarver.solar_check import check_directions, evaluate_test_points
    return evaluate_test_points(np.asarray(points, float), np.asarray(normals, float), check_directions(_settings(metric, **settings)),
                                mesh, device="cpu")


def _evaluate_feature(region, normals, **settings):
    from urbansolarcarver.solar_check import evaluate_test_points, feature_directions
    ((_name, _share, directions),) = feature_directions(_settings("view_features", view_regions=[region], **settings))
    return evaluate_test_points(np.zeros((len(normals), 3)), np.asarray(normals, float), directions, device="cpu")


# --- the directions -------------------------------------------------------------------------------------------------

@REQUIRES_WARP_CPU
@pytest.mark.parametrize("metric", ["view_band", "view_horizontal", "view_sphere", "sky_exposure"])
def test_open_view_of_a_facade_is_half_and_of_open_ground_whole(metric):
    assert _evaluate(metric, [[0, 0, 5], [0, 0, 0]], [EAST, UP]) == pytest.approx([50, 100], abs=0.5)


@REQUIRES_WARP_CPU
def test_the_horizontal_view_past_a_wall_is_the_angle_it_leaves():
    """A wall 10 m away that reaches 10 m to each side hides 45 degrees to each side: a quarter of the circle."""
    wall = box_between([10, -10, 0], [12, 10, 20])
    assert _evaluate("view_horizontal", [[0, 0, 5]], [EAST], wall)[0] == pytest.approx(25.0, abs=0.3)


@REQUIRES_WARP_CPU
def test_the_band_inside_a_ring_wall_loses_the_altitudes_it_hides():
    """A round wall from the eye's level to 15 degrees above it hides sin(15) of the band's height, 2 sin(30)."""
    height = 20 * math.tan(math.radians(15))
    ring = trimesh.creation.annulus(20, 21, height=height, sections=256)
    ring.apply_translation([0, 0, EYE + height / 2])
    expected = 100 * (1 - math.sin(math.radians(15)) / (2 * math.sin(math.radians(30))))
    assert _evaluate("view_band", [[0, 0, 0]], [UP], ring)[0] == pytest.approx(expected, abs=1.0)


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("metric, tolerance", [("view_sphere", 1.0), ("view_band", 1.5)])
def test_open_views_agree_with_ladybugs_vectors_and_weights(metric, tolerance):
    """Ladybug's own vectors and weights, traced with trimesh. Its band ends on a patch row, ours at exactly 30 degrees."""
    from ladybug.viewsphere import view_sphere
    box = box_between([6, -3, 0], [12, 9, 13.5])
    if metric == "view_sphere":
        vectors, weights = view_sphere.sphere_patches(3)[1], view_sphere.sphere_patch_weights(3)
    else:
        vectors, weights = view_sphere.horizontal_radial_patches(30, 3)[1], view_sphere.horizontal_radial_patch_weights(30, 3)
    rays = np.array([[vector.x, vector.y, vector.z] for vector in vectors])
    blocked = box.ray.intersects_any(np.tile([0.0, 0.0, EYE], (len(rays), 1)), rays)
    ladybug = 100 * float(np.sum(np.asarray(weights) * ~blocked)) / len(rays)
    assert _evaluate(metric, [[0, 0, 0]], [UP], box)[0] == pytest.approx(ladybug, abs=tolerance)


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("metric", ["view_band", "view_sphere", "sky_exposure"])
def test_one_ray_per_patch_gives_the_open_view_too(metric):
    assert _evaluate(metric, [[0, 0, 0]], [UP], rays_per_patch=1)[0] == pytest.approx(100, abs=0.01)


# --- the standing eye -----------------------------------------------------------------------------------------------

@REQUIRES_WARP_CPU
def test_a_person_in_the_middle_of_a_large_roof_sees_the_roof_below_the_horizon():
    roof = box_between([-50, -50, 0], [50, 50, 10])
    assert 50 < _evaluate("view_band", [[0, 0, 10]], [UP], roof)[0] < 60
    assert _evaluate("view_horizontal", [[0, 0, 10]], [UP], roof)[0] == pytest.approx(100)


@REQUIRES_WARP_CPU
def test_an_eye_inside_a_solid_sees_nothing():
    low = box_between([-5, -5, 1], [5, 5, 4])
    assert _evaluate("view_sphere", [[0, 0, 0]], [UP], low)[0] == 0


def test_the_sun_and_sky_metrics_do_not_take_the_eye_or_cells_of_their_own():
    from urbansolarcarver.solar_check import EYE_HEIGHT_M, check_directions
    for metric in SUN_AND_SKY:
        directions = check_directions(_settings(metric, view_from=None))
        assert directions.eye_height == 0 and directions.cells is None
    assert EYE_HEIGHT_M == EYE and check_directions(_settings("view_band")).eye_height == EYE
    assert check_directions(_settings("sky_exposure")).eye_height == 0


def test_a_view_metric_has_no_sky_patches_to_draw():
    from urbansolarcarver.solar_check import check_directions, sky_patch_values
    for metric in ("view_band", "view_horizontal", "view_sphere", "sky_exposure"):
        assert sky_patch_values(check_directions(_settings(metric))) is None


# --- distant features -----------------------------------------------------------------------------------------------

@REQUIRES_WARP_CPU
def test_a_feature_is_100_percent_when_seen_whole_and_turns_with_north():
    sea = _region("Sea", 80, 100)
    assert _evaluate_feature(sea, [EAST, NORTH, WEST, UP]) == pytest.approx([100, 50, 0, 100], abs=0.5)
    # North 90 degrees clockwise from +y: the east of the compass is the model's south
    assert _evaluate_feature(sea, [[0, -1, 0], EAST], north_deg=90.0) == pytest.approx([100, 50], abs=0.5)


def test_features_share_the_value_by_solid_angle():
    from urbansolarcarver.solar_check import feature_directions
    parts = feature_directions(_settings("view_features", view_regions=[_region("Sea", 80, 100), _region("Hill", 200, 210, 0, 4)]))
    assert [name for name, _share, _directions in parts] == ["Sea", "Hill"]
    sea = 20 * 2 * math.sin(math.radians(2))
    hill = 10 * math.sin(math.radians(4))
    assert [share for _name, share, _directions in parts] == pytest.approx([sea / (sea + hill), hill / (sea + hill)], rel=1e-6)


def test_features_around_the_whole_horizon_stay_within_a_bounded_number_of_rays():
    from urbansolarcarver.solar_check import feature_directions
    horizon = {"name": "Horizon", "outlines": [[[low, -10], [low + 90, -10], [low + 90, 10], [low, 10]] for low in (0, 90, 180, 270)]}
    ((_name, share, directions),) = feature_directions(_settings("view_features", view_regions=[horizon]))
    assert share == 1 and len(directions.directions) <= 180 * 20 * 9
