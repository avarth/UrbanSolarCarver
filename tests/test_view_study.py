"""View studies (solar_check, check_settings.view_from): the view directions against closed forms and Ladybug's vectors, the
two viewpoints, the case without neighbors, the points left out or too steep, and the figures by feature."""
import json
import math

import numpy as np
import pytest
import torch
import trimesh

from _geometry import box_between
from urbansolarcarver.rays.warp_kernels import dda_backend_available

REQUIRES_WARP_CPU = pytest.mark.skipif(not dda_backend_available(torch.device("cpu")), reason="Warp CPU unavailable")

UP, NORTH, EAST, WEST = [0.0, 0.0, 1.0], [0.0, 1.0, 0.0], [1.0, 0.0, 0.0], [-1.0, 0.0, 0.0]
EYE = 1.5
SUN_AND_SKY = ["sky_component", "cooling_sky", "sky_view", "sky_exposure"]


def _settings(metric, **values):
    from urbansolarcarver.settings.check_settings import build_check_settings
    from urbansolarcarver.settings.check_settings import CHECK_METRICS
    view_from = "surfaces" if CHECK_METRICS[metric].group == "view" else None
    return build_check_settings({"metric": metric, "view_from": view_from, "rays_per_patch": 9, **values})


def _region(name, low, high, bottom=-2, top=2):
    return {"name": name, "outlines": [[[low, bottom], [high, bottom], [high, top], [low, top]]]}


def _evaluate(metric, points, normals, mesh=None, viewpoint="surface", **values):
    from urbansolarcarver.envelope.solar_check import check_directions, evaluate_test_points, standing_directions
    settings = _settings(metric, **values)
    directions = check_directions(settings)
    if viewpoint == "standing":
        directions = standing_directions(directions, settings)
    return evaluate_test_points(np.asarray(points, float), np.asarray(normals, float), directions, mesh, device="cpu")


def _evaluate_feature(region, normals, viewpoint="surface", **values):
    from urbansolarcarver.envelope.solar_check import evaluate_test_points, feature_directions, standing_directions
    settings = _settings("view_features", view_regions=[region], **values)
    ((_name, _share, directions),) = feature_directions(settings)
    if viewpoint == "standing":
        directions = standing_directions(directions, settings)
    return evaluate_test_points(np.zeros((len(normals), 3)), np.asarray(normals, float), directions, device="cpu")


# --- the directions -------------------------------------------------------------------------------------------------

@REQUIRES_WARP_CPU
@pytest.mark.parametrize("metric", ["view_band", "view_horizontal", "view_sphere"])
def test_the_open_view_of_a_surface_is_half_and_of_a_standing_person_whole(metric):
    """Whatever way the surface faces: the viewpoint decides, not the surface."""
    points, normals = [[0, 0, 5], [0, 0, 0]], [EAST, [0.0, 0.6, 0.8]]
    assert _evaluate(metric, points, normals) == pytest.approx([50, 50], abs=1.0)
    assert _evaluate(metric, points, normals, viewpoint="standing") == pytest.approx([100, 100], abs=0.5)


@REQUIRES_WARP_CPU
def test_sky_exposure_is_measured_from_the_surface_by_solid_angle_alone():
    assert _evaluate("sky_exposure", [[0, 0, 5], [0, 0, 0]], [EAST, UP]) == pytest.approx([50, 100], abs=0.5)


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
    assert _evaluate("view_band", [[0, 0, 0]], [UP], ring, "standing")[0] == pytest.approx(expected, abs=1.0)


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
    assert _evaluate(metric, [[0, 0, 0]], [UP], box, "standing")[0] == pytest.approx(ladybug, abs=tolerance)


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("metric, viewpoint", [("view_band", "standing"), ("view_sphere", "standing"), ("sky_exposure", "surface")])
def test_one_ray_per_patch_gives_the_open_view_too(metric, viewpoint):
    assert _evaluate(metric, [[0, 0, 0]], [UP], viewpoint=viewpoint, rays_per_patch=1)[0] == pytest.approx(100, abs=0.01)


# --- the standing eye -----------------------------------------------------------------------------------------------

@REQUIRES_WARP_CPU
def test_a_person_in_the_middle_of_a_large_roof_sees_the_roof_below_the_horizon():
    roof = box_between([-50, -50, 0], [50, 50, 10])
    assert 50 < _evaluate("view_band", [[0, 0, 10]], [UP], roof, "standing")[0] < 60
    assert _evaluate("view_horizontal", [[0, 0, 10]], [UP], roof, "standing")[0] == pytest.approx(100)


@REQUIRES_WARP_CPU
def test_an_eye_inside_a_solid_sees_nothing():
    low = box_between([-5, -5, 1], [5, 5, 4])
    assert _evaluate("view_sphere", [[0, 0, 0]], [UP], low, "standing")[0] == 0


@REQUIRES_WARP_CPU
def test_the_height_of_the_person_is_a_setting():
    """A 2 m wall around the point hides the level view of a person of 1.5 m and not of one of 2.5 m."""
    ring = trimesh.creation.annulus(5, 6, height=2.0, sections=64)
    ring.apply_translation([0, 0, 1.0])
    low, high = (_evaluate("view_horizontal", [[0, 0, 0]], [UP], ring, "standing", person_height_m=height)[0] for height in (1.5, 2.5))
    assert (low, high) == (0, pytest.approx(100))


def test_the_sun_and_sky_metrics_are_measured_from_the_surface_through_the_sky_patches():
    from urbansolarcarver.envelope.solar_check import check_directions, sky_patch_values
    for metric in SUN_AND_SKY:
        directions = check_directions(_settings(metric))
        assert directions.eye_height == 0 and directions.cells is None and sky_patch_values(directions) is not None


def test_a_view_metric_has_no_sky_patches_to_draw():
    from urbansolarcarver.envelope.solar_check import check_directions, sky_patch_values
    for metric in ("view_band", "view_horizontal", "view_sphere"):
        assert sky_patch_values(check_directions(_settings(metric))) is None


def test_what_is_shown_of_a_view_study_does_not_change_its_digest_and_the_person_does():
    from urbansolarcarver.settings.check_settings import settings_digest
    digest = settings_digest(_settings("view_band"))
    assert digest == settings_digest(_settings("view_band", viewpoint="standing", include_unsuitable=True))
    assert len({digest, settings_digest(_settings("view_band", person_height_m=1.7)),
                settings_digest(_settings("view_band", standing_max_slope_deg=10))}) == 3


def test_slopes_are_told_from_level_to_facing_down():
    from urbansolarcarver.envelope.solar_check import slopes_of
    tilted = [[0, math.sin(math.radians(a)), math.cos(math.radians(a))] for a in (0, 20, 45, 90, 180)]
    assert slopes_of(np.asarray(tilted, dtype=np.float32)).tolist() == [0, 20, 45, 90, 180]


# --- distant features -----------------------------------------------------------------------------------------------

@REQUIRES_WARP_CPU
def test_a_feature_is_100_percent_when_seen_whole_and_turns_with_north():
    sea = _region("Sea", 80, 100)
    assert _evaluate_feature(sea, [EAST, NORTH, WEST, UP]) == pytest.approx([100, 50, 0, 50], abs=0.5)
    assert _evaluate_feature(sea, [EAST, WEST, UP], "standing") == pytest.approx([100, 100, 100], abs=0.5)
    # North 90 degrees clockwise from +y: the east of the compass is the model's south
    assert _evaluate_feature(sea, [[0, -1, 0], EAST], north_deg=90.0) == pytest.approx([100, 50], abs=0.5)


def test_features_share_the_value_by_solid_angle():
    from urbansolarcarver.envelope.solar_check import feature_directions
    parts = feature_directions(_settings("view_features", view_regions=[_region("Sea", 80, 100), _region("Hill", 200, 210, 0, 4)]))
    assert [name for name, _share, _directions in parts] == ["Sea", "Hill"]
    sea = 20 * 2 * math.sin(math.radians(2))
    hill = 10 * math.sin(math.radians(4))
    assert [share for _name, share, _directions in parts] == pytest.approx([sea / (sea + hill), hill / (sea + hill)], rel=1e-6)


def test_features_around_the_whole_horizon_stay_within_a_bounded_number_of_rays():
    from urbansolarcarver.envelope.solar_check import feature_directions
    horizon = {"name": "Horizon", "outlines": [[[low, -10], [low + 90, -10], [low + 90, 10], [low, 10]] for low in (0, 90, 180, 270)]}
    ((_name, share, directions),) = feature_directions(_settings("view_features", view_regions=[horizon]))
    assert share == 1 and len(directions.directions) <= 180 * 20 * 9


# --- the cases of a study, the points left out and the figures by feature --------------------------------------------

def _scene(tmp_path, test_surface=None, context=None, terrain=None):
    """A 10 m cube as the maximum volume, with the given meshes saved beside it: the paths simulate_study takes."""
    from urbansolarcarver.geometry.io import save_mesh
    save_mesh(box_between([0, 0, 0], [10, 10, 10]), str(tmp_path / "max_volume.ply"))
    paths = {"test_surface_path": None, "max_volume_path": tmp_path / "max_volume.ply"}
    for name, mesh in (("test_surface", test_surface), ("context", context), ("terrain", terrain)):
        if mesh is not None:
            save_mesh(mesh, str(tmp_path / f"{name}.ply"))
            paths[f"{name}_path"] = str(tmp_path / f"{name}.ply")
    return paths


def _study(tmp_path, paths, metric, **settings):
    from urbansolarcarver.envelope.solar_check import simulate_study
    disc = {"ground_disc": settings.pop("ground_disc")} if "ground_disc" in settings else {}
    return simulate_study(paths["test_surface_path"], paths["max_volume_path"],
                          _settings(metric, **{"sample_spacing": 2.0, "rays_per_patch": 4, **settings}),
                          context_path=paths.get("context_path"), terrain_path=paths.get("terrain_path"), out_dir=tmp_path / "study",
                          device="cpu", **disc)


def _stored(result):
    return np.load(result.folder / "check_values.npz")


def _wall(x=11.0, west=False):
    """A 6 m wall panel facing east at *x*, or west."""
    faces = [[0, 2, 1], [0, 3, 2]] if west else [[0, 1, 2], [0, 2, 3]]
    return trimesh.Trimesh(vertices=[[x, 0, 0], [x, 6, 0], [x, 6, 6], [x, 0, 6]], faces=faces)


NEIGHBOR = box_between([20, -5, 0], [25, 15, 30])
SEA = _region("Sea", 80, 100)
CITY = _region("City", 260, 280)


@REQUIRES_WARP_CPU
def test_a_view_study_of_test_surfaces_has_the_case_without_neighbors_first(tmp_path):
    result = _study(tmp_path, _scene(tmp_path, _wall(), NEIGHBOR), "view_band")
    assert list(result.values) == ["without_context", "open", "max_volume"] == list(result.summary["columns"])
    assert result.summary["columns"]["without_context"]["label"] == "Without neighbors"
    bare, empty, full = result.values.values()
    assert (bare >= empty - 1e-6).all() and (empty >= full - 1e-6).all() and bare.mean() > empty.mean() + 5
    assert bare == pytest.approx(50, abs=0.5)
    assert result.summary["view_from"] == "surfaces" and result.summary["below_horizon_open"] is True


@REQUIRES_WARP_CPU
def test_the_case_without_neighbors_keeps_the_terrain(tmp_path):
    hill = box_between([40, -200, -5], [60, 200, 40])
    result = _study(tmp_path, _scene(tmp_path, _wall(), NEIGHBOR, hill), "view_band")
    assert result.values["without_context"].mean() < 45
    assert result.summary["below_horizon_open"] is False


@REQUIRES_WARP_CPU
def test_the_case_without_neighbors_is_left_out_without_a_context_and_when_the_context_is_measured(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    assert list(_study(tmp_path / "a", _scene(tmp_path / "a", _wall()), "view_band").values) == ["open", "max_volume"]
    measured = _study(tmp_path / "b", _scene(tmp_path / "b", _wall(), NEIGHBOR), "view_band", surfaces_from=["context"])
    assert list(measured.values) == ["open", "max_volume"]
    assert not measured.left_out.any()          # the neighbor's own roof is not inside it


@REQUIRES_WARP_CPU
def test_a_view_study_of_the_building_traces_its_geometry_alone(tmp_path):
    result = _study(tmp_path, _scene(tmp_path, context=NEIGHBOR), "view_band", view_from="building", sample_geometry=True)
    assert list(result.values) == ["max_volume"]
    assert result.summary["geometry_point_count"] == result.summary["point_count"] == len(result.points.points)
    roof = result.points.normals[:, 2] > 0.7
    assert roof.any() and (result.standing_values["max_volume"][roof] > 40).all()
    assert (result.steep == ~roof).all() and result.summary["steep_point_count"] == int((~roof).sum())


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("inverted", [False, True])
def test_ground_inside_a_neighbor_is_marked_in_view_studies_only(tmp_path, inverted):
    neighbor = NEIGHBOR.copy()
    if inverted:
        neighbor.invert()
    paths = _scene(tmp_path, context=neighbor)
    ground = dict(surfaces_from=["ground"], ground_disc=(5.0, 5.0, 40.0))
    result = _study(tmp_path, paths, "view_horizontal", **ground)
    x, y = result.points.points[:, 0], result.points.points[:, 1]
    inside = (x > 20.01) & (x < 24.99) & (y > -4.99) & (y < 14.99)
    clear = (x < 19.99) | (x > 25.01) | (y < -5.01) | (y > 15.01)
    marks = _stored(result)["left_out_points"]
    assert inside.sum() > 10 and (marks[inside] == 1).all() and (marks[clear] == 0).all()
    assert result.summary["columns"]["open"]["statistics"]["standing"]["min"] > 0       # the ground under the neighbor, 0, is left out of the figures
    solar = _study(tmp_path, paths, "sky_view", view_from=None, **ground)
    assert "left_out_points" not in _stored(solar).files and solar.left_out is None


def _roof(height):
    """A panel facing up over the neighbor's roof (NEIGHBOR, 30 m high), at *height*."""
    return trimesh.Trimesh(vertices=[[20.5, -4, height], [24.5, -4, height], [24.5, 14, height], [20.5, 14, height]], faces=[[0, 1, 2], [0, 2, 3]])


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("height", [29.95, 30.0, 30.1])
def test_a_roof_of_a_neighbor_given_as_a_file_is_told_and_keeps_its_figures(tmp_path, height):
    """Without its neighbor the roof would hang in the air: the result says the surfaces stand on a neighbor, so the loss of the roof
    itself is not read as one to neighbors. A roof drawn a little too low is not ground inside the neighbor."""
    result = _study(tmp_path, _scene(tmp_path, trimesh.util.concatenate([_roof(height), _wall()]), NEIGHBOR), "view_band")
    assert result.summary["on_neighbors"] is True
    assert not result.left_out.any()
    up = result.points.normals[:, 2] > 0.7
    assert (result.standing_values["open"][up] > 50).all()


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("base", [0, -5])
def test_ground_around_a_neighbor_does_not_stand_on_it(tmp_path, base):
    neighbor = box_between([20, -5, base], [25, 15, 30])
    result = _study(tmp_path, _scene(tmp_path, context=neighbor), "view_band", surfaces_from=["ground"], ground_disc=(5.0, 5.0, 40.0))
    assert result.summary["on_neighbors"] is False and (result.left_out == 1).any()


def test_telling_what_faces_a_feature_does_not_grow_with_points_times_directions():
    import tracemalloc
    from urbansolarcarver.envelope.solar_check import CheckPoints, _faces, feature_directions
    ((_name, _share, directions),) = feature_directions(_settings("view_features", view_regions=[SEA]))
    angles = np.linspace(0, 2 * np.pi, 300_000)
    normals = np.column_stack([np.cos(angles), np.sin(angles), np.zeros_like(angles)])
    tracemalloc.start()
    facing = _faces(CheckPoints(np.zeros_like(normals), normals, np.zeros((len(normals), 4, 3))), directions)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert facing[0] and not facing[len(facing) // 2]
    assert peak < 250e6


@REQUIRES_WARP_CPU
def test_a_facade_facing_away_from_every_feature_is_marked_and_a_hidden_one_reads_zero(tmp_path):
    walls = trimesh.util.concatenate([_wall(11.0), _wall(-1.0, west=True)])
    hill = box_between([40, -200, -5], [60, 200, 40])
    result = _study(tmp_path, _scene(tmp_path, walls, terrain=hill), "view_features", view_regions=[SEA])
    east = result.points.normals[:, 0] > 0
    marks = _stored(result)["left_out_points"]
    assert east.any() and (marks[east] == 0).all() and (marks[~east] == 2).all()
    assert (result.values["open"][east] == 0).all()


@REQUIRES_WARP_CPU
def test_the_means_by_feature_count_the_points_that_face_it(tmp_path):
    from urbansolarcarver.envelope.solar_check import evaluate_test_points, feature_directions, standing_directions
    result = _study(tmp_path, _scene(tmp_path, context=NEIGHBOR), "view_features", view_from="building", sample_geometry=True,
                    view_regions=[SEA, CITY])
    assert [feature["name"] for feature in result.summary["features"]] == ["Sea", "City"]
    points, normals = result.points.points, result.points.normals
    cube, total = box_between([0, 0, 0], [10, 10, 10]), np.zeros(len(points))
    up, standing_total = normals[:, 2] > 0.7, np.zeros(len(points))
    for feature, (_name, share, directions) in zip(result.summary["features"], feature_directions(result.settings)):
        values = evaluate_test_points(points, normals, directions, cube, blocking=NEIGHBOR, device="cpu")
        eyes = evaluate_test_points(points, normals, standing_directions(directions, result.settings), cube, blocking=NEIGHBOR, device="cpu")
        facing = (normals @ directions.directions.T).max(axis=1) > 0
        for viewpoint, seen, faces, suits in (("surface", values, facing, ~up), ("standing", eyes, np.ones_like(up), up)):
            assert feature[viewpoint]["suitable"]["max_volume"] == pytest.approx(seen[faces & suits].mean(), abs=1e-3)
            assert feature[viewpoint]["all"]["max_volume"] == pytest.approx(seen[faces].mean(), abs=1e-3)
        total += share * values
        standing_total += share * eyes
    assert result.values["max_volume"] == pytest.approx(total, abs=1e-3)
    assert result.standing_values["max_volume"] == pytest.approx(standing_total, abs=1e-3)


@REQUIRES_WARP_CPU
def test_every_point_facing_away_gives_no_figures_and_no_nan(tmp_path):
    result = _study(tmp_path, _scene(tmp_path, _wall(-1.0, west=True)), "view_features", view_regions=[SEA])
    assert (_stored(result)["left_out_points"] == 2).all()
    json.dumps(result.summary, allow_nan=False)
    assert result.summary["columns"]["open"]["statistics"] == {"surface": None, "standing": None}
    (sea,) = result.summary["features"]
    assert sea["surface"] == {"suitable": None, "all": None}
    assert sea["standing"]["suitable"] is None and sea["standing"]["all"]["open"] == pytest.approx(100, abs=0.5)


def _street(slope):
    """A 4 m by 8 m street east of the volume that climbs to the north by *slope* degrees."""
    rise = 8 * math.tan(math.radians(slope))
    return trimesh.Trimesh(vertices=[[12, 0, 0], [16, 0, 0], [16, 8, rise], [12, 8, rise]], faces=[[0, 1, 2], [0, 2, 3]])


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("slope, limit, steep", [(0, 20, False), (19, 20, False), (21, 20, True), (21, 25, False)])
def test_the_slope_limit_tells_what_suits_a_standing_person(tmp_path, slope, limit, steep):
    result = _study(tmp_path, _scene(tmp_path, _street(slope)), "view_band", standing_max_slope_deg=limit)
    statistics = result.summary["columns"]["open"]["statistics"]
    assert (result.steep == steep).all()
    assert (statistics["surface"] is None, statistics["standing"] is None) == (not steep, steep)


@REQUIRES_WARP_CPU
def test_a_slope_with_nothing_under_it_is_told_and_a_level_one_or_one_on_the_terrain_is_not(tmp_path):
    run = 40 * math.tan(math.radians(10))
    hill = trimesh.Trimesh(vertices=[[0, -20, -run / 2 - 0.05], [40, -20, -run / 2 - 0.05], [40, 20, run / 2 - 0.05], [0, 20, run / 2 - 0.05]],
                           faces=[[0, 1, 2], [0, 2, 3]])
    told = []
    for name, street, terrain in (("hanging", _street(10), None), ("level", _street(0), None), ("on terrain", _street(10), hill)):
        (tmp_path / name).mkdir()
        told.append(_study(tmp_path / name, _scene(tmp_path / name, street, terrain=terrain), "view_band").summary)
    count = told[0]["point_count"]
    assert count > 0 and told[0]["unsupported_slope_count"] == {"suitable": count, "all": count}
    assert [summary["unsupported_slope_count"] for summary in told[1:]] == [{"suitable": 0, "all": 0}] * 2


@REQUIRES_WARP_CPU
def test_a_steep_slope_with_nothing_under_it_is_told_for_when_it_is_included_and_a_wall_is_not(tmp_path):
    for name, surface, hangs in (("slope", _street(30), True), ("wall", _wall(), False)):
        (tmp_path / name).mkdir()
        summary = _study(tmp_path / name, _scene(tmp_path / name, surface), "view_band").summary
        assert summary["unsupported_slope_count"] == {"suitable": 0, "all": summary["point_count"] if hangs else 0}
        assert summary["steep_share"] == 1.0


@REQUIRES_WARP_CPU
def test_the_rules_of_the_calculation_are_recorded_with_their_values(tmp_path):
    result = _study(tmp_path, _scene(tmp_path, _wall()), "view_features", view_regions=[SEA], person_height_m=1.7)
    assert result.summary["method"] == {"person_height_m": 1.7, "standing_max_slope_deg": 20.0, "sample_spacing_m": 2.0,
                                        "origin_offset_m": result.settings.origin_offset, "surface_tolerance_m": pytest.approx(0.05),
                                        "ray_length_m": result.settings.ray_length, "roof_reach_m": 0.2, "ground_max_slope_deg": 45.6,
                                        "downward_within_deg": 25.8, "direction_count": result.summary["direction_count"] // 2,
                                        "feature_cell_deg": 0.5, "feature_cell_height_deg": pytest.approx(0.25, abs=0.01),
                                        "lines_per_cell": 4}


@REQUIRES_WARP_CPU
def test_a_view_of_distant_features_is_not_blocked_by_an_obstacle_and_sky_exposure_is(tmp_path):
    mountain = {"name": "Mountain", "outlines": [[[60, 0], [120, 0], [120, 45], [60, 45]]]}
    paths = _scene(tmp_path, _wall())
    seen = _study(tmp_path, paths, "view_features", view_regions=[SEA], sky_obstacles=[mountain])
    assert seen.values["open"] == pytest.approx(100, abs=0.5)
    assert _study(tmp_path, paths, "sky_exposure", sky_obstacles=[mountain]).values["open"].max() < 45


@REQUIRES_WARP_CPU
def test_a_stored_view_study_reads_back_with_its_marks(tmp_path):
    from urbansolarcarver.envelope.solar_check import load_solar_check
    result = _study(tmp_path, _scene(tmp_path, _wall(-1.0, west=True)), "view_features", view_regions=[SEA])
    stored = load_solar_check(result.folder)
    assert list(stored.values) == ["open", "max_volume"] and np.array_equal(stored.left_out, result.left_out)
    assert list(stored.standing_values) == ["open", "max_volume"] and np.array_equal(stored.steep, result.steep)


@pytest.mark.slow
@REQUIRES_WARP_CPU
def test_the_view_of_a_feature_kept_past_the_maximum_volume_is_the_view_kept_of_views(tmp_path):
    """The plot scene: the share of the view of SOUTH that the neighbor's facade keeps with the maximum volume standing, as this
    study gives it and with the sub-rays of Views' own measure (test_view_measure_against_meshes)."""
    import trimesh as tm
    from _plot_scene import plot_scene
    from test_view_measure_against_meshes import _open_weight_on_meshes
    from test_view_mode import SOUTH
    from urbansolarcarver import preprocessing
    from urbansolarcarver.envelope.solar_check import simulate_study
    from urbansolarcarver.envelope.view_measure import ViewMeasure
    scene = plot_scene(tmp_path)
    run = preprocessing(scene.config(tmp_path / "run", "view", view_regions=[SOUTH]), tmp_path / "run" / "preprocessing")
    manifest = json.loads((run.out_dir / "manifest.json").read_text(encoding="utf-8"))
    measure = ViewMeasure.load(run.out_dir / manifest["view_measure_path"])
    volume, context = (tm.load(path, force="mesh") for path in (scene.volume, scene.context))
    frame = volume.bounds[0].copy()
    volume.apply_translation(-frame)
    context.apply_translation(-frame)
    of_views = _open_weight_on_meshes(measure, [context, volume]) / _open_weight_on_meshes(measure, [context])
    result = simulate_study(scene.facade, scene.volume, _settings("view_features", view_regions=[SOUTH], sample_spacing=1.0),
                            context_path=str(scene.context), out_dir=tmp_path / "study", device="cpu")
    assert 0 < of_views < 1
    assert result.values["max_volume"].sum() / result.values["open"].sum() == pytest.approx(of_views, abs=0.02)
