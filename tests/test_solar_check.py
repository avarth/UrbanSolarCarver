"""The sun and shade check (solar_check, check_settings): sky directions and sub-rays, analytic
values of unobstructed and half-obstructed surfaces, sun hours against an
independent ray-box test, test surfaces on and in a mesh, clipping by the
maximum volume, the check of a run, context and terrain, and Ladybug's
incident radiation."""
import json
import math
import warnings

import numpy as np
import pytest
import torch
import trimesh

from _geometry import box_between
from urbansolarcarver.rays.warp_kernels import dda_backend_available

REQUIRES_WARP_CPU = pytest.mark.skipif(not dda_backend_available(torch.device("cpu")),
                                       reason="Warp CPU unavailable")

UP, EAST = [0.0, 0.0, 1.0], [1.0, 0.0, 0.0]


def _settings(metric, **values):
    from urbansolarcarver.settings.check_settings import CheckSettings
    return CheckSettings(metric=metric, **values)


def _evaluate(metric_or_settings, points, normals, mesh=None, clip_mesh=None, tolerance=0.5, **settings):
    from urbansolarcarver.envelope.solar_check import check_directions, evaluate_test_points
    s = metric_or_settings if not isinstance(metric_or_settings, str) else _settings(metric_or_settings, **settings)
    return evaluate_test_points(np.asarray(points, float), np.asarray(normals, float), check_directions(s),
                                mesh, clip_mesh=clip_mesh, surface_tolerance=tolerance, device="cpu")


# --- sky directions and sub-rays -------------------------------------------------------------------------------

@pytest.mark.parametrize("rays", [1, 4, 16])
def test_sky_directions_are_ladybugs_patches_and_each_sub_ray_carries_a_share_of_its_patch(rays):
    from ladybug.viewsphere import ViewSphere, view_sphere
    from urbansolarcarver.envelope.solar_check import check_directions
    side = math.isqrt(rays)
    centres = np.array([[v.x, v.y, v.z] for v in view_sphere.tregenza_dome_vectors])
    solid_angles = np.repeat(ViewSphere.TREGENZA_COEFFICIENTS, list(ViewSphere.TREGENZA_PATCHES_PER_ROW) + [1])
    directions = check_directions(_settings("sky_view", rays_per_patch=rays))
    assert directions.sub_side == side
    np.testing.assert_array_equal(directions.patch_ids, np.repeat(np.arange(145), rays))
    np.testing.assert_allclose(directions.directions, np.repeat(centres, rays, axis=0), atol=1e-7)
    # Ladybug rounds its solid angles to 10 digits; the sub-rays of a patch share its value equally.
    np.testing.assert_allclose(directions.values * math.pi * rays, np.repeat(solid_angles, rays), rtol=1e-8)


@REQUIRES_WARP_CPU
def test_sub_rays_of_the_check_are_the_carvings_jittered_directions():
    """A box 2 mm wide 100 m out along one of the carving's sub-rays (sky_patches.sub_ray_directions) takes
    exactly that sub-ray's value from the test point whose index the hash was given: the kernel traced it to
    within 1e-5 rad."""
    from urbansolarcarver.sun_and_sky.sky_patches import sub_ray_directions, tregenza_patch_cells
    from urbansolarcarver.envelope.solar_check import check_directions, evaluate_test_points
    directions = check_directions(_settings("sky_view", rays_per_patch=4))
    # Four test points at one place, so only the point id tells their sub-rays apart; the last is checked.
    points, normals = np.zeros((4, 3)), np.tile(UP, (4, 1))
    point_id = 3
    expected = sub_ray_directions([point_id] * 145, np.arange(145), 2, tregenza_patch_cells())
    assert len(expected) == len(directions.directions) == 580
    origin = np.array([0.0, 0.0, 0.01])           # the default origin offset along the normal
    free = evaluate_test_points(points, normals, directions, device="cpu")
    for slot in (3, 77, 301, 452, 577):           # the lowest row, middle rows and the zenith cap
        box = trimesh.creation.box(extents=[2e-3] * 3)
        box.apply_translation(origin + 100.0 * expected[slot])
        shaded = evaluate_test_points(points, normals, directions, box, device="cpu")
        drop = free[point_id] - shaded[point_id]
        assert drop == pytest.approx(directions.values[slot] * expected[slot, 2] * directions.scale, rel=1e-4)


def _overcast_vertical_share():
    """CIE overcast illuminance on an unobstructed vertical surface over that on a horizontal one:
    (2/3)(pi/4 + 2/3) / (7 pi / 9), the 39.6 % of the vertical sky component."""
    return (2.0 / 3.0) * (math.pi / 4.0 + 2.0 / 3.0) / (7.0 * math.pi / 9.0)


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("rays", [1, 4, 16])
def test_more_sub_rays_keep_the_unobstructed_values(rays):
    points, normals = [[0, 0, 0], [5, 0, 0]], [UP, EAST]
    sky_view = _evaluate("sky_view", points, normals, rays_per_patch=rays)
    overcast = _evaluate("sky_component", points, normals, rays_per_patch=rays)
    cooling = _evaluate("cooling_sky", points, normals, rays_per_patch=rays)
    # Patch centres sum to the normaliser exactly; jittered sub-rays to it on average.
    exact = 1e-4 if rays == 1 else 0.5
    assert sky_view[0] == pytest.approx(100.0, abs=exact)
    assert overcast[0] == pytest.approx(100.0, abs=exact)
    assert cooling[0] == pytest.approx(100.0, abs=exact)
    # Tregenza's patches are 12 degrees apart: a wall's value is within 0.5 of the analytic one at any ray count.
    assert sky_view[1] == pytest.approx(50.0, abs=0.5)
    assert overcast[1] == pytest.approx(100.0 * _overcast_vertical_share(), abs=0.5)
    # The cooling sky is brightest at the zenith, so a wall sees well under half of it.
    assert 10.0 < cooling[1] < 40.0


@REQUIRES_WARP_CPU
def test_sub_rays_see_a_thin_mast_that_patch_centres_miss():
    """A mast 0.3 m wide, 40 m from the point at azimuth 4°: 4° or more from every patch centre's azimuth
    (0, 12, 15, 20, 30 and 60° apart in the rows it rises through), so no centre ray meets it."""
    azimuth = math.radians(4.0)
    centre = 40.0 * np.array([math.sin(azimuth), math.cos(azimuth)])
    mast = box_between([centre[0] - 0.15, centre[1] - 0.15, -1.0], [centre[0] + 0.15, centre[1] + 0.15, 100.0])
    blocked = {}
    for rays in (1, 16):
        free = _evaluate("sky_view", [[0, 0, 0]], [UP], rays_per_patch=rays)[0]
        blocked[rays] = 1.0 - _evaluate("sky_view", [[0, 0, 0]], [UP], mast, rays_per_patch=rays)[0] / free
    assert blocked[1] == 0.0
    assert blocked[16] > 0.0


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("height", [5.0, 10.0, 20.0])
def test_sky_view_factor_beside_an_infinite_wall(height):
    """A long wall 10 m away, of height h, rises to an elevation beta = atan(h / 10) from the point.
    Horizontal surface: (1 + cos beta) / 2.  Facade facing the wall: (1 - sin beta) / 2."""
    wall = box_between([10.0, -5000.0, 0.0], [12.0, 5000.0, height])
    beta = math.atan2(height, 10.0)
    values = _evaluate("sky_view", [[0, 0, 0], [0, 0, 0]], [UP, EAST], wall, rays_per_patch=9)
    assert values[0] == pytest.approx(100.0 * (1.0 + math.cos(beta)) / 2.0, abs=0.5)
    assert values[1] == pytest.approx(100.0 * (1.0 - math.sin(beta)) / 2.0, abs=0.5)


@REQUIRES_WARP_CPU
def test_a_roof_over_a_point_blocks_its_whole_sky():
    roof = box_between([-1000.0, -1000.0, 3.0], [1000.0, 1000.0, 4.0])
    # Patch centres: jittered sub-rays reach down to the horizon and some pass under the roof's edge, 0.17° up.
    assert _evaluate("sky_view", [[0, 0, 0]], [UP], roof, rays_per_patch=1)[0] == 0.0
    assert _evaluate("sky_view", [[0, 0, 0]], [UP], roof, rays_per_patch=4)[0] < 0.01


def _ray_hits_box(origin, directions, lower, upper):
    """Slab test, independent of Warp: which rays from *origin* hit the box."""
    with np.errstate(divide="ignore", invalid="ignore"):
        t1 = (np.asarray(lower) - origin) / directions
        t2 = (np.asarray(upper) - origin) / directions
    t_near = np.nanmax(np.minimum(t1, t2), axis=1)
    t_far = np.nanmin(np.maximum(t1, t2), axis=1)
    return (t_far >= np.maximum(t_near, 0.0)) & (t_far > 0)


@REQUIRES_WARP_CPU
def test_sun_hours_past_a_box_match_an_independent_ray_box_test(example_epw_path):
    from urbansolarcarver.envelope.solar_check import check_directions
    settings = _settings("sun_hours", epw_path=str(example_epw_path), start_month=12, start_day=21, start_hour=8,
                         end_month=12, end_day=21, end_hour=16, sun_steps_per_hour=12)
    lower, upper = [-6.0, -20.0, 0.0], [6.0, -8.0, 9.0]          # a block south of the points
    points = np.array([[0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [0.0, -4.0, 2.0]])
    normals = np.array([UP, UP, [0.0, -1.0, 0.0]])
    values = _evaluate(settings, points, normals, box_between(lower, upper))
    directions = check_directions(settings)
    suns = directions.directions.astype(float)
    expected = []
    for point, normal in zip(points, normals):
        origin = point + 0.01 * normal
        faces = suns @ normal > 0
        expected.append(np.sum(faces & ~_ray_hits_box(origin, suns, lower, upper)) / 12.0)
    np.testing.assert_allclose(values, expected, atol=1e-9)
    assert 0.0 < values[0] < values[1]     # the block shades the point behind it for part of the day


@REQUIRES_WARP_CPU
@pytest.mark.slow     # a year of sky matrix
def test_quick_sun_hours_sample_every_nth_day_and_weigh_each_by_the_days_it_stands_for(example_epw_path):
    from urbansolarcarver.envelope.solar_check import QUICK_SUN_POSITIONS, check_directions
    assert QUICK_SUN_POSITIONS == 240
    period = dict(start_month=10, start_day=1, start_hour=0, end_month=4, end_day=30, end_hour=23)
    full = check_directions(_settings("sun_hours", epw_path=str(example_epw_path), **period))
    quick = check_directions(_settings("sun_hours", epw_path=str(example_epw_path), quick=True, **period))
    # 212 days of 24 hours: every 22nd day (5,088 hours over 240), about a tenth of the positions above the horizon.
    assert len(quick.directions) < len(full.directions) / 15
    assert quick.day_step == 22 and full.day_step == 1
    # Each kept day counts for the days it stands for, so the hours of sun the period has stay about the same.
    assert quick.values.sum() == pytest.approx(full.values.sum(), rel=0.03)
    # A short period needs no thinning.
    one_day = dict(start_month=12, start_day=21, start_hour=8, end_month=12, end_day=21, end_hour=16)
    assert check_directions(_settings("sun_hours", epw_path=str(example_epw_path), quick=True, **one_day)).day_step == 1


def test_quick_is_a_setting_of_sun_hours_only():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        _settings("sky_view", quick=True)


@pytest.mark.slow
def test_solar_energy_on_an_unobstructed_horizontal_surface_is_the_sky_matrix_cosine_sum(example_epw_path):
    from urbansolarcarver.sun_and_sky.sky_patches import compute_EPW_based_weights
    from urbansolarcarver.sun_and_sky.sun import sample_period
    settings = _settings("solar_energy", epw_path=str(example_epw_path), start_month=1, start_day=1, start_hour=0,
                         end_month=12, end_day=31, end_hour=23, rays_per_patch=1)
    _datetimes, hoys = sample_period(settings, steps_per_hour=1)
    patch_values = compute_EPW_based_weights("irradiance", str(example_epw_path), hoys, device=torch.device("cpu")).numpy()
    from ladybug.viewsphere import view_sphere
    z = np.array([v.z for v in view_sphere.tregenza_dome_vectors])
    value = _evaluate(settings, [[0, 0, 0]], [UP])[0]
    assert value == pytest.approx(float(np.sum(patch_values * z)), rel=1e-5)
    # Golden, Colorado gets about 1,800 kWh/m² a year on the horizontal.
    assert 1500.0 < value < 2100.0


# --- test surfaces on and in a mesh, and the clip by the maximum volume ---------------------------------------

@REQUIRES_WARP_CPU
def test_a_facade_of_the_mesh_itself_is_not_shaded_by_it():
    box = box_between([0, 0, 0], [10, 10, 10])
    points = [[10.0, 5.0, 5.0], [5.0, 5.0, 10.0]]       # on the east facade and on the roof
    values = _evaluate("sky_view", points, [EAST, UP], box)
    np.testing.assert_allclose(values, _evaluate("sky_view", points, [EAST, UP]), atol=1e-9)


@REQUIRES_WARP_CPU
def test_ground_under_a_mesh_is_shaded_although_it_lies_on_the_mesh():
    """The skin tolerance is for a test surface that faces the way the mesh's surface does, not into the solid."""
    box = box_between([0, 0, 0], [10, 10, 10])
    assert _evaluate("sky_view", [[5.0, 5.0, 0.0], [0.3, 5.0, 0.0]], [UP, UP], box, tolerance=1.0).max() == 0.0


@REQUIRES_WARP_CPU
def test_a_mesh_a_little_outside_its_facade_does_not_shade_it_but_a_buried_surface_stays_shaded():
    """A smoothed or voxel envelope lies up to about a voxel outside the facades it was carved around."""
    bulging = box_between([0, 0, 0], [10.3, 10, 10])
    facade, buried = [[10.0, 5.0, 5.0]], [[5.0, 5.0, 5.0]]
    open_sky = _evaluate("sky_view", facade, [EAST], rays_per_patch=9)[0]
    # Rays that run inside the 0.3 m skin for more than ten tolerances (cos < 0.3 / 5) stay blocked: at most
    # (0.3 / 5)^2 of the cosine-weighted sky, 0.18 of the facade's 50 %.
    within_skin = _evaluate("sky_view", facade, [EAST], bulging, tolerance=0.5, rays_per_patch=9)[0]
    assert open_sky - 0.18 - 0.02 <= within_skin <= open_sky + 1e-6
    # With no tolerance, the point is inside the mesh and the wall shades it.
    assert _evaluate("sky_view", facade, [EAST], bulging, tolerance=0.0)[0] < 1.0
    assert _evaluate("sky_view", buried, [EAST], bulging, tolerance=0.5)[0] == 0.0


@REQUIRES_WARP_CPU
def test_a_result_mesh_blocks_only_inside_the_maximum_volume():
    max_volume = box_between([0, 0, 0], [10, 10, 10])
    beyond = box_between([0, 0, 0], [10, 10, 30])      # a result mesh that reaches 20 m above the maximum volume
    point, normal = [[20.0, 5.0, 0.0]], [UP]
    clipped = _evaluate("sky_view", point, normal, beyond, clip_mesh=max_volume)[0]
    assert clipped == pytest.approx(_evaluate("sky_view", point, normal, max_volume)[0], abs=1e-9)
    assert _evaluate("sky_view", point, normal, beyond)[0] < clipped


@REQUIRES_WARP_CPU
def test_a_ground_point_under_a_voxel_overhang_is_shaded_only_by_the_maximum_volume():
    """A voxel envelope reaches up to a voxel past the maximum volume's facade, over the ground beside it."""
    max_volume = box_between([0, 0, 0], [10, 10, 20])
    voxel_result = box_between([-0.6, -0.6, -0.4], [10.6, 10.6, 20.6])
    point = [[10.3, 5.0, 0.0]]                    # beside the facade, under the overhang
    clipped = _evaluate("sky_view", point, [UP], voxel_result, clip_mesh=max_volume)[0]
    assert clipped == pytest.approx(_evaluate("sky_view", point, [UP], max_volume)[0], abs=0.05)
    assert clipped > 40.0


# --- settings ---------------------------------------------------------------------------------------------------

@pytest.mark.filterwarnings("ignore:mode .* does not use")
def test_check_settings_take_the_modes_metric_and_period_from_a_config():
    from urbansolarcarver.settings.check_settings import CheckSettings, metrics_available
    from urbansolarcarver.settings.load_config import user_config
    common = dict(max_volume_path="unused", test_surface_path="unused", out_dir="unused")
    time_based = user_config(**common, mode="time-based", epw_path="w.epw", start_month=12, start_day=21,
                             start_hour=10, end_month=12, end_day=21, end_hour=14, sun_steps_per_hour=12,
                             rays_per_patch=9)
    settings = CheckSettings.for_config(time_based)
    assert (settings.metric, settings.start_month, settings.end_hour) == ("sun_hours", 12, 14)
    assert time_based.sun_steps_per_hour == 12      # the carving's, left as it is
    assert settings.sun_steps_per_hour == 1
    assert settings.sky_density == "tregenza"
    assert settings.rays_per_patch == 9
    assert CheckSettings.for_config(time_based, sun_steps_per_hour=4).sun_steps_per_hour == 4
    energy = CheckSettings.for_config(time_based, "solar_energy")
    assert energy.time_basis == "standard" and energy.start_month == 12
    daylight = user_config(**common, mode="daylight", epw_path="w.epw")
    assert CheckSettings.for_config(daylight).metric == "sky_component"
    # A daylight project checked for sun hours takes Sun hours' starting period.
    sun = CheckSettings.for_config(daylight, "sun_hours")
    assert (sun.start_month, sun.start_day, sun.start_hour, sun.end_hour) == (12, 21, 10, 14)
    benefit = user_config(**common, mode="benefit", epw_path="w.epw", start_month=10, start_day=15,
                          start_hour=7, end_month=4, end_day=15, end_hour=19)
    assert CheckSettings.for_config(benefit).metric == "useful_solar_energy"
    assert metrics_available("tilted_plane", has_weather_file=False) == ["sky_view", "sky_component", "cooling_sky", "sky_exposure"]
    assert metrics_available("irradiance", has_weather_file=True)[0] == "solar_energy"


def test_check_settings_refuse_a_metric_without_its_inputs():
    from pydantic import ValidationError
    with pytest.raises(ValidationError, match="weather file"):
        _settings("sun_hours", start_month=1, start_day=1, start_hour=0, end_month=1, end_day=1, end_hour=23)
    with pytest.raises(ValidationError, match="analysis period"):
        _settings("solar_energy", epw_path="w.epw")
    with pytest.raises(ValidationError, match="only valid for sun hours"):
        _settings("solar_energy", epw_path="w.epw", start_month=1, start_day=1, start_hour=0, end_month=1,
                  end_day=1, end_hour=23, time_basis="solar")


# --- a run folder, context and terrain ---------------------------------------------------------------------

@REQUIRES_WARP_CPU
@pytest.mark.slow
def test_check_of_a_run_compares_the_maximum_volume_with_the_envelope_and_the_massing(tmp_path):
    from _plot_scene import plot_scene
    from urbansolarcarver.api import run_pipeline
    from urbansolarcarver.settings.check_settings import CheckSettings
    from urbansolarcarver.envelope.solar_check import load_solar_check, run_geometries, simulate_study, solar_check
    config = plot_scene(tmp_path).config(tmp_path / "run", "daylight")
    run_pipeline(config, config.out_dir, produce=("exporting", "massing"))
    settings = CheckSettings.for_config(config)
    frame = np.round(trimesh.load(str(config.max_volume_path)).bounds[0], 6)
    result = solar_check(config.test_surface_path, run_geometries(config.max_volume_path, config.out_dir, config.voxel_size),
                         settings, blocking=config.context_path, sampling_frame=frame, out_dir=tmp_path / "run" / "check",
                         device="cpu")
    assert list(result.values) == ["open", "max_volume", "envelope", "massing"]
    # The check samples the points the analysis did.
    np.testing.assert_allclose(result.points.points, np.load(tmp_path / "run" / "preprocessing" / "test_points.npy"),
                               atol=1e-6)
    assert result.points.quads.shape == (len(result.points.points), 4, 3)
    # Across the street the 18 m maximum volume hides part of the neighbour facade's sky at every point (sky
    # component 21 to 33 % against 40 % open, measured 2026-11-02); the envelope, carved on the plot's side toward the
    # facade, gives back at every point, and on average half of what the maximum volume hid (0.51). An envelope
    # carved on the far side, with the full height kept toward the facade, would give back nothing.
    open_sky, hidden, carved = (result.values[name] for name in ("open", "max_volume", "envelope"))
    assert (hidden < open_sky - 5.0).all()
    assert (carved > hidden).all()
    assert (carved - hidden).mean() > 0.4 * (open_sky - hidden).mean()
    assert (carved <= open_sky + 1e-6).all()
    summary = json.loads((tmp_path / "run" / "check" / "check_summary.json").read_text(encoding="utf-8"))
    assert summary["metric"] == "sky_component" and summary["unit"] == "%" and summary["baseline"] == "max_volume"
    envelope = summary["columns"]["envelope"]
    assert envelope["clipped"] and envelope["surface_tolerance_m"] == 1.0 and envelope["mesh"]["size"] > 0
    assert set(envelope["statistics"]) == {"min", "p10", "mean", "max", "mean_change", "share_improved", "share_worse"}
    assert envelope["statistics"]["share_worse"] == 0.0
    assert "mean_change" not in summary["columns"]["max_volume"]["statistics"]
    loaded = load_solar_check(tmp_path / "run" / "check")
    np.testing.assert_allclose(loaded.values["envelope"], result.values["envelope"], rtol=1e-6)
    np.testing.assert_allclose(loaded.points.quads, result.points.quads, atol=1e-4)
    # A study traces its geometry, the no-build case and, for comparison on the same points, the maximum volume; it records only
    # its geometry's mesh, and its summary names that geometry.
    study = simulate_study(config.test_surface_path, config.max_volume_path, settings.model_copy(update={"geometry": "envelope"}),
                           run_folder=config.out_dir, context_path=config.context_path, out_dir=tmp_path / "run" / "study",
                           voxel_size=config.voxel_size, device="cpu")
    assert list(study.values) == ["open", "max_volume", "envelope"]      # the maximum volume traced for comparison
    np.testing.assert_allclose(study.values["envelope"], result.values["envelope"], rtol=1e-5, atol=1e-5)
    assert set(study.summary["fingerprints"]["geometries"]) == {"envelope"}
    np.testing.assert_allclose(study.values["max_volume"], result.values["max_volume"], rtol=1e-5, atol=1e-5)
    assert study.summary["geometry"] == "envelope"


@REQUIRES_WARP_CPU
def test_context_and_terrain_shade_every_column():
    from urbansolarcarver.settings.check_settings import CheckSettings
    from urbansolarcarver.envelope.solar_check import CheckGeometry, solar_check
    ground = trimesh.Trimesh(vertices=[[0, 0, 0], [4, 0, 0], [4, 4, 0], [0, 4, 0]], faces=[[0, 1, 2], [0, 2, 3]])
    box = box_between([10, -50, 0], [20, 50, 30])
    building = box_between([-20, -50, 0], [-10, 50, 10])
    settings = CheckSettings(metric="sky_view", sample_spacing=1.0)
    alone = solar_check(ground, [CheckGeometry("max_volume", "Building", building)], settings, device="cpu")
    among = solar_check(ground, [CheckGeometry("max_volume", "Building", building)], settings, blocking=[box],
                        device="cpu")
    assert among.values["open"].mean() < alone.values["open"].mean() - 5.0
    np.testing.assert_allclose(among.values["open"] - among.values["max_volume"],
                               alone.values["open"] - alone.values["max_volume"], atol=0.5)
    assert among.summary["blocking_triangles"] == 12


@REQUIRES_WARP_CPU
def test_a_list_of_context_and_terrain_files_is_joined_and_both_block(tmp_path):
    from urbansolarcarver.settings.check_settings import CheckSettings
    from urbansolarcarver.geometry.io import save_mesh
    from urbansolarcarver.envelope.solar_check import CheckGeometry, solar_check
    point = trimesh.Trimesh(vertices=[[0, 0, 0], [2, 0, 0], [2, 2, 0], [0, 2, 0]], faces=[[0, 1, 2], [0, 2, 3]])
    roof_over_it = box_between([-1000, -1000, 30], [1000, 1000, 31])      # terrain-like cover, far above
    wall_east = box_between([10, -50, 0], [20, 50, 30])                   # a neighbour
    save_mesh(roof_over_it, str(tmp_path / "terrain.obj"))
    save_mesh(wall_east, str(tmp_path / "context.obj"))
    building = [CheckGeometry("max_volume", "Building", box_between([-20, -50, -5], [-10, 50, -1]))]
    # Patch centres, which all meet the cover; jittered sub-rays within 1.7° of the horizon pass under its edge.
    settings = CheckSettings(metric="sky_view", sample_spacing=1.0, rays_per_patch=1)
    free = solar_check(point, building, settings, device="cpu").values["open"]
    context_only = solar_check(point, building, settings, blocking=[tmp_path / "context.obj"], device="cpu")
    both = solar_check(point, building, settings, blocking=[str(tmp_path / "context.obj"), tmp_path / "terrain.obj"],
                       device="cpu")
    assert context_only.values["open"].mean() < free.mean() - 5.0
    assert both.values["open"].max() == 0.0                         # the cover over the point blocks the whole sky
    assert both.summary["blocking_triangles"] == 24
    assert len(both.summary["inputs"]["blocking"]) == 2


# --- one study of Simulate ---------------------------------------------------------------------------------

def _study_files(tmp_path):
    """A 10 m cube as the maximum volume, a wall panel 1 m east of it as the test surface (facing east), a block
    beside that as the context."""
    from urbansolarcarver.geometry.io import save_mesh
    save_mesh(box_between([0, 0, 0], [10, 10, 10]), str(tmp_path / "max_volume.ply"))
    wall = trimesh.Trimesh(vertices=[[11, 0, 0], [11, 6, 0], [11, 6, 6], [11, 0, 6]], faces=[[0, 1, 2], [0, 2, 3]])
    save_mesh(wall, str(tmp_path / "test_surface.ply"))
    save_mesh(box_between([20, -5, 0], [25, 15, 30]), str(tmp_path / "context.ply"))
    return tmp_path / "test_surface.ply", tmp_path / "max_volume.ply", tmp_path / "context.ply"


@pytest.mark.parametrize("rays", [1, 4])
def test_each_sky_patch_carries_the_sum_of_its_slots(rays):
    from urbansolarcarver.sun_and_sky.sky_patches import tregenza_solid_angles
    from urbansolarcarver.envelope.solar_check import check_directions, sky_patch_values
    patch_values = sky_patch_values(check_directions(_settings("sky_view", rays_per_patch=rays)))
    assert np.allclose(patch_values, tregenza_solid_angles() / np.pi)      # sky view: each patch's solid angle over pi


SUN_PERIOD = dict(start_month=12, start_day=21, start_hour=8, end_month=12, end_day=21, end_hour=16)


def test_sun_hours_have_no_sky_patches(example_epw_path):
    from urbansolarcarver.envelope.solar_check import check_directions, sky_patch_values
    assert sky_patch_values(check_directions(_settings("sun_hours", epw_path=str(example_epw_path), **SUN_PERIOD))) is None


@REQUIRES_WARP_CPU
@REQUIRES_WARP_CPU
def test_a_study_on_nothing_has_only_the_no_build_column(tmp_path):
    from urbansolarcarver.envelope.solar_check import simulate_study
    surface, max_volume, _context = _study_files(tmp_path)
    result = simulate_study(surface, max_volume, _settings("sky_view", sample_spacing=2.0, rays_per_patch=1, geometry="none"),
                            out_dir=tmp_path / "study", device="cpu")
    assert list(result.values) == ["open"] and list(result.summary["columns"]) == ["open"]
    assert result.summary["geometry"] == "none"


@pytest.mark.parametrize("geometry", ["envelope", "massing"])
def test_a_study_on_a_geometry_carve_has_not_built_is_refused(tmp_path, geometry):
    from urbansolarcarver.errors import InputError
    from urbansolarcarver.envelope.solar_check import simulate_study
    surface, max_volume, _context = _study_files(tmp_path)
    with pytest.raises(InputError, match=geometry):
        simulate_study(surface, max_volume, _settings("sky_view", sample_spacing=2.0, geometry=geometry),
                       run_folder=tmp_path / "no_run", out_dir=tmp_path / "study", device="cpu")
    assert not (tmp_path / "study").exists()


def test_a_study_on_the_base_volume_traces_it_and_needs_its_file(tmp_path):
    from urbansolarcarver.errors import InputError
    from urbansolarcarver.geometry.io import save_mesh
    from urbansolarcarver.envelope.solar_check import simulate_study
    surface, max_volume, _context = _study_files(tmp_path)
    settings = _settings("sky_view", sample_spacing=2.0, rays_per_patch=1, geometry="base_volume")
    with pytest.raises(InputError, match="base height"):
        simulate_study(surface, max_volume, settings, out_dir=tmp_path / "refused", device="cpu")
    save_mesh(box_between([0, 0, 0], [10, 10, 3]), str(tmp_path / "base_volume.ply"))
    result = simulate_study(surface, max_volume, settings, out_dir=tmp_path / "study", device="cpu",
                            base_volume_path=str(tmp_path / "base_volume.ply"))
    assert list(result.values) == ["open", "max_volume", "base_volume"]
    assert "base_volume" in result.summary["fingerprints"]["geometries"]


def test_the_geometry_of_a_study_is_one_of_four_and_defaults_to_the_maximum_volume():
    from pydantic import ValidationError
    assert _settings("sky_view").geometry == "max_volume" and _settings("sky_view").sample_geometry is False
    with pytest.raises(ValidationError):
        _settings("sky_view", geometry="plates")


def test_simulate_study_without_a_run_has_only_the_maximum_volume(tmp_path):
    from urbansolarcarver.envelope.solar_check import SUMMARY_FILE, simulate_study
    surface, max_volume, _context = _study_files(tmp_path)
    result = simulate_study(surface, max_volume, _settings("sky_view", sample_spacing=2.0, rays_per_patch=1),
                            out_dir=tmp_path / "study", device="cpu")
    assert list(result.values) == ["open", "max_volume"]
    assert list(result.summary["columns"]) == ["open", "max_volume"] and result.summary["baseline"] == "max_volume"
    assert result.summary["fingerprints"]["geometries"] == {}
    # The wall faces away from the cube: the cube hides nothing of its sky.
    assert result.values["max_volume"].mean() <= result.values["open"].mean() + 1e-6
    assert (tmp_path / "study" / SUMMARY_FILE).is_file()
    sky = json.loads((tmp_path / "study" / "check_sky.json").read_text(encoding="utf-8"))
    assert len(sky["weights"]) == 145


@REQUIRES_WARP_CPU
def test_a_sun_hours_study_removes_an_earlier_sky_file(tmp_path, example_epw_path):
    from urbansolarcarver.envelope.solar_check import simulate_study
    surface, max_volume, _context = _study_files(tmp_path)
    (tmp_path / "study").mkdir()
    (tmp_path / "study" / "check_sky.json").write_text('{"weights": []}', encoding="utf-8")
    simulate_study(surface, max_volume, _settings("sun_hours", epw_path=str(example_epw_path), sample_spacing=2.0, **SUN_PERIOD),
                   out_dir=tmp_path / "study", device="cpu")
    assert not (tmp_path / "study" / "check_sky.json").exists()       # its directions are sun positions


@REQUIRES_WARP_CPU
def test_simulate_study_samples_in_the_maximum_volumes_frame_rounded_to_a_micrometre(tmp_path):
    from urbansolarcarver.envelope.solar_check import sample_test_surfaces, simulate_study
    surface, max_volume, _context = _study_files(tmp_path)
    shifted = trimesh.load(str(max_volume))
    shifted.apply_translation([0.1234567, 0.2345674, 0.3])
    shifted.export(str(max_volume))
    settings = _settings("sky_view", sample_spacing=2.0, rays_per_patch=1)
    result = simulate_study(surface, max_volume, settings, out_dir=tmp_path / "study", device="cpu")
    frame = np.round(trimesh.load(str(max_volume)).bounds[0], 6)
    expected = sample_test_surfaces(str(surface), 2.0, frame)
    np.testing.assert_allclose(result.points.points, expected.points, atol=1e-8)


@REQUIRES_WARP_CPU
def test_simulate_study_records_the_fingerprints_and_the_settings_digest(tmp_path):
    import hashlib
    from urbansolarcarver.envelope.solar_check import file_fingerprint, simulate_study
    surface, max_volume, context = _study_files(tmp_path)
    settings = _settings("sky_view", sample_spacing=2.0, rays_per_patch=1)
    result = simulate_study(surface, max_volume, settings, context_path=str(context), out_dir=tmp_path / "study",
                            device="cpu")
    saved = json.loads((tmp_path / "study" / "check_summary.json").read_text(encoding="utf-8"))["fingerprints"]
    assert saved == result.summary["fingerprints"]
    assert saved["test_surface"] == file_fingerprint(surface)
    assert saved["max_volume"] == file_fingerprint(max_volume)
    assert saved["context"] == file_fingerprint(context) and saved["context"]["size"] > 0
    assert saved["terrain"] is None and saved["weather"] is None and saved["geometries"] == {}
    # An empty surfaces_from, an unset location and no obstacles are left out, and so is the limit on the points, so the results written before them keep their digest.
    left_out = {"epw_path", "surfaces_from", "latitude", "longitude", "time_zone", "sky_obstacles", "view_from", "view_regions",
                "viewpoint", "include_unsuitable", "person_height_m", "standing_max_slope_deg", "max_study_points"}
    assert saved["settings_digest"] == hashlib.sha256(
        json.dumps(settings.model_dump(exclude=left_out), sort_keys=True).encode("utf-8")).hexdigest()
    assert result.summary["inputs"]["blocking"] == [saved["context"]]
    # The digest follows the settings and the context follows the file.
    other = simulate_study(surface, max_volume, _settings("sky_view", sample_spacing=2.0, rays_per_patch=4),
                           out_dir=tmp_path / "other", device="cpu")
    assert other.summary["fingerprints"]["settings_digest"] != saved["settings_digest"]
    assert other.summary["fingerprints"]["context"] is None


def test_the_settings_digest_leaves_out_where_the_weather_file_is():
    from urbansolarcarver.settings.check_settings import settings_digest
    period = dict(start_month=12, start_day=21, start_hour=10, end_month=12, end_day=21, end_hour=14)
    here = settings_digest(_settings("sun_hours", epw_path="C:/a/weather.epw", **period))
    assert here == settings_digest(_settings("sun_hours", epw_path="D:/moved/weather.epw", **period))
    assert here != settings_digest(_settings("sun_hours", epw_path="C:/a/weather.epw", **{**period, "end_hour": 13}))
    assert here != settings_digest(_settings("sun_hours", epw_path="C:/a/weather.epw", surfaces_from=["ground"], **period))


def test_the_sources_of_a_study_are_kept_sorted_and_once_and_unknown_ones_are_refused():
    from pydantic import ValidationError
    assert _settings("sky_view", surfaces_from=["ground", "context", "ground"]).surfaces_from == ["context", "ground"]
    with pytest.raises(ValidationError):
        _settings("sky_view", surfaces_from=["roofs"])


def test_simulate_study_refuses_too_many_points_with_the_spacing_that_fits(tmp_path):
    from urbansolarcarver.envelope import solar_check
    from urbansolarcarver.errors import InputError
    surface, max_volume, _context = _study_files(tmp_path)
    # 36 m² at 0.5 m would be 144 points: 0.6 m fits (100 points).
    with pytest.raises(InputError, match=r"0\.6 m or more") as refused:
        solar_check.simulate_study(surface, max_volume, _settings("sky_view", sample_spacing=0.5, max_study_points=100),
                                   out_dir=tmp_path / "study", device="cpu")
    assert "144" in str(refused.value) and "max_study_points" in str(refused.value) and not (tmp_path / "study").exists()


def test_the_limit_on_the_test_points_is_the_configs_and_changes_no_result(tmp_path):
    from _stage_scene import daylight_cube_config
    from urbansolarcarver.settings.check_settings import CheckSettings, settings_digest
    assert _settings("sky_view").max_study_points == 5_000_000
    assert CheckSettings.for_config(daylight_cube_config(tmp_path, max_study_points=7_000_000)).max_study_points == 7_000_000
    assert settings_digest(_settings("sky_view", max_study_points=100)) == settings_digest(_settings("sky_view"))


@REQUIRES_WARP_CPU
def test_a_surface_just_inside_a_context_wall_reads_the_same_if_the_file_is_inside_out(tmp_path):
    from urbansolarcarver.envelope.solar_check import simulate_study
    _surface, max_volume, _context = _study_files(tmp_path)
    # The wall of the context is at x = 25 m, and the surface lies 3 cm inside it.
    surface = tmp_path / "facade.ply"
    trimesh.Trimesh([[24.97, 2, 2], [24.97, 8, 2], [24.97, 8, 8], [24.97, 2, 8]], [[0, 1, 2], [0, 2, 3]]).export(str(surface))
    open_wall = trimesh.Trimesh([[-80, 0, 0], [-80, 5, 0], [-80, 5, 3]], [[0, 1, 2]])
    values = []
    for inside_out in (False, True):
        context = box_between((20, 0, 0), (25, 10, 30))
        if inside_out:
            context.invert()
        path = tmp_path / f"context_{inside_out}.ply"
        trimesh.util.concatenate([context, open_wall]).export(str(path))
        result = simulate_study(surface, max_volume, _settings("sky_view", sample_spacing=2.0, rays_per_patch=1),
                                context_path=str(path), out_dir=tmp_path / f"study_{inside_out}", device="cpu")
        values.append(result.values["open"])
    assert values[0].min() > 40.0
    np.testing.assert_allclose(values[1], values[0])


@REQUIRES_WARP_CPU
def test_a_study_that_samples_the_context_has_points_on_it_and_none_without(tmp_path):
    from urbansolarcarver.envelope.solar_check import simulate_study
    surface, max_volume, context = _study_files(tmp_path)
    alone = simulate_study(surface, max_volume, _settings("sky_view", sample_spacing=2.0, rays_per_patch=1),
                           context_path=str(context), out_dir=tmp_path / "alone", device="cpu")
    with_context = simulate_study(surface, max_volume,
                                  _settings("sky_view", sample_spacing=2.0, rays_per_patch=1, surfaces_from=["context"]),
                                  context_path=str(context), out_dir=tmp_path / "with_context", device="cpu")
    points, normals = with_context.points.points, with_context.points.normals
    on_context = points[:, 0] >= 20.0 - 1e-6        # the block is 20 to 25 m in x, the wall at 11 m
    assert not (alone.points.points[:, 0] >= 20.0 - 1e-6).any()
    assert on_context.any() and (~on_context).sum() == len(alone.points.points)
    assert alone.summary["surfaces_from"] == [] and with_context.summary["surfaces_from"] == ["context"]
    # The closed block faces out: the points facing east are on its east side, those facing up on its roof, and the roof sees
    # the whole sky past the block.
    east = on_context & (normals[:, 0] > 0.99)
    roof = on_context & (normals[:, 2] > 0.99)
    assert east.any() and np.allclose(points[east, 0], 25.0)
    assert roof.any() and np.allclose(points[roof, 2], 30.0)
    assert with_context.values["open"][roof].min() > 95.0
    assert not (on_context & (normals[:, 2] < -0.9)).any()        # its bottom, on the ground, is left out


@REQUIRES_WARP_CPU
def test_a_study_that_samples_the_ground_has_points_on_the_disc_at_the_maximum_volumes_foot(tmp_path):
    from urbansolarcarver.envelope.solar_check import simulate_study
    _surface, max_volume, _context = _study_files(tmp_path)
    result = simulate_study(None, max_volume,
                            _settings("sky_view", sample_spacing=2.0, rays_per_patch=1, surfaces_from=["ground"]),
                            ground_disc=(5.0, 5.0, 30.0), out_dir=tmp_path / "study", device="cpu")
    points = result.points.points
    assert np.allclose(points[:, 2], 0.0) and np.allclose(result.points.normals, [0.0, 0.0, 1.0])
    # The disc of radius 30 m around (5, 5): every point within it, and points reaching near its edge.
    radii = np.hypot(points[:, 0] - 5.0, points[:, 1] - 5.0)
    assert radii.max() <= 30.0 + 1e-6 and radii.max() > 27.0
    assert result.summary["inputs"]["test_surfaces"] is None and result.summary["fingerprints"]["test_surface"] is None
    assert result.summary["fingerprints"]["ground_disc"] == [5.0, 5.0, 30.0]


@REQUIRES_WARP_CPU
def test_the_ground_under_a_studys_building_is_marked_and_read_back(tmp_path):
    from urbansolarcarver.envelope.solar_check import load_solar_check, simulate_study
    _surface, max_volume, _context = _study_files(tmp_path)
    import trimesh
    low, high = trimesh.load(max_volume, force="mesh").bounds
    settings = _settings("sky_view", sample_spacing=1.0, rays_per_patch=1, surfaces_from=["ground"], sample_geometry=True)
    result = simulate_study(None, max_volume, settings, ground_disc=(5.0, 5.0, 30.0), out_dir=tmp_path / "study", device="cpu")
    points, on_faces = result.points.points, result.summary["geometry_point_count"]
    under = np.all((points[:, :2] > low[:2] - 1e-3) & (points[:, :2] < high[:2] + 1e-3), axis=1)     # with those on the outline
    under[len(points) - on_faces:] = False              # the roof is the building's own
    assert on_faces > 0 and under.sum() > 0 and np.array_equal(result.covered, under)
    assert result.summary["covered_point_count"] == under.sum() and result.summary["fingerprints"]["ground_cover"] == "inside"
    stored = load_solar_check(tmp_path / "study")
    assert np.array_equal(stored.covered, under) and sorted(stored.values) == ["max_volume", "open"]
    nothing = simulate_study(None, max_volume, _settings("sky_view", sample_spacing=2.0, rays_per_patch=1, surfaces_from=["ground"], geometry="none"),
                             ground_disc=(5.0, 5.0, 30.0), out_dir=tmp_path / "empty", device="cpu")
    assert nothing.covered is None and nothing.summary["fingerprints"]["ground_cover"] is None


def _inside_out_neighbor(tmp_path, corners_per_face):
    """A file with a block that faces inward and an open wall 100 m away."""
    block = box_between((20, 0, 0), (25, 10, 30))
    block.invert()
    open_wall = trimesh.Trimesh([[-80, 0, 0], [-80, 5, 0], [-80, 5, 3]], [[0, 1, 2]])
    mesh = trimesh.util.concatenate([block, open_wall])
    path = tmp_path / "neighbors.ply"
    if corners_per_face:
        mesh = trimesh.Trimesh(mesh.triangles.reshape(-1, 3), np.arange(3 * len(mesh.faces)).reshape(-1, 3),
                               vertex_normals=np.repeat(mesh.face_normals, 3, axis=0), process=False)
        mesh.export(str(path), vertex_normal=True)
    else:
        mesh.export(str(path))
    return str(path)


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("corners_per_face", [False, True])
def test_the_ground_under_an_inside_out_neighbor_is_marked(tmp_path, corners_per_face):
    from urbansolarcarver.envelope.solar_check import simulate_study
    _surface, max_volume, _context = _study_files(tmp_path)
    result = simulate_study(None, max_volume, _settings("sky_view", sample_spacing=2.0, rays_per_patch=1, surfaces_from=["ground"], geometry="none"),
                            context_path=_inside_out_neighbor(tmp_path, corners_per_face), ground_disc=(22.0, 5.0, 20.0),
                            out_dir=tmp_path / "study", device="cpu")
    points = result.points.points
    under = (points[:, 0] > 20.1) & (points[:, 0] < 24.9) & (points[:, 1] > 0.1) & (points[:, 1] < 9.9)
    assert under.any() and result.covered[under].all()


@pytest.mark.parametrize("corners_per_face", [False, True])
def test_the_faces_of_an_inside_out_neighbor_are_sampled_on_their_outside(tmp_path, corners_per_face):
    from urbansolarcarver.envelope.solar_check import study_surfaces
    faces = study_surfaces(None, ["context"], box_between((0, 0, 0), (10, 10, 10)),
                           context_path=_inside_out_neighbor(tmp_path, corners_per_face))
    on_block = faces.triangles_center[:, 0] > 0
    outward = faces.triangles_center[on_block] - (22.5, 5, 15)
    assert on_block.sum() == 10 and (np.einsum("ij,ij->i", outward, faces.face_normals[on_block]) > 0).all()


@REQUIRES_WARP_CPU
def test_the_ground_under_a_neighbor_is_marked_with_and_without_a_building_on_the_site_and_the_neighbors_roof_is_not(tmp_path):
    from urbansolarcarver.envelope.solar_check import simulate_study
    _surface, max_volume, context = _study_files(tmp_path)
    low, high = trimesh.load(context, force="mesh").bounds
    for geometry, sources in (("none", ["ground"]), ("max_volume", ["ground", "context"])):
        result = simulate_study(None, max_volume, _settings("sky_view", sample_spacing=2.0, rays_per_patch=1, surfaces_from=sources, geometry=geometry),
                                context_path=str(context), ground_disc=(5.0, 5.0, 60.0), out_dir=tmp_path / geometry, device="cpu")
        points, normals = result.points.points, result.points.normals
        inside = np.all((points[:, :2] > low[:2] + 1e-3) & (points[:, :2] < high[:2] - 1e-3), axis=1) & (normals[:, 2] > 0.99)
        ground, roof = inside & (points[:, 2] < 1.0), inside & (points[:, 2] > 1.0)
        assert ground.any() and result.covered[ground].all()
        assert result.values["open"][ground].max() < 1e-3                      # no sky there, whatever is built
        assert not result.covered[roof].any() and roof.any() == ("context" in sources)
        assert result.summary["fingerprints"]["ground_cover"] == "inside, neighbors too"


@REQUIRES_WARP_CPU
def test_covered_points_are_ground_inside_the_building_not_under_an_overhang_or_past_its_clip():
    from urbansolarcarver.envelope.solar_check import CheckGeometry, CheckPoints, covered_points
    # A voxel mesh that starts 0.4 m above the ground and reaches 0.6 m past the maximum volume
    voxels = CheckGeometry("envelope", "Envelope", box_between([-0.6, -0.6, 0.4], [10.6, 10.6, 20.0]), clip=box_between([0, 0, 0], [10, 10, 20]),
                           surface_tolerance=1.0)
    places = np.array([[5.0, 5.0, 0.0], [10.3, 5.0, 0.0], [15.0, 5.0, 0.0], [5.0, 5.0, 3.0], [5.0, 5.0, 0.0]])
    normals = np.array([UP, UP, UP, UP, [1.0, 0.0, 0.0]])
    points = CheckPoints(places, normals, np.zeros((5, 4, 3)))
    assert covered_points(points, voxels, device="cpu").tolist() == [True, False, False, True, False]
    raised = CheckGeometry("massing", "Massing", box_between([0, 0, 4], [10, 10, 20]), surface_tolerance=1.0)
    assert not covered_points(points, raised, device="cpu")[0]


def test_ground_disc_is_a_flat_circle_facing_up():
    from urbansolarcarver.envelope.solar_check import ground_disc
    disc = ground_disc((10.0, -5.0), 30.0, 2.0, spacing=0.5)
    assert np.allclose(disc.vertices[:, 2], 2.0)
    assert (disc.face_normals[:, 2] > 0.999).all()
    radii = np.hypot(disc.vertices[:, 0] - 10.0, disc.vertices[:, 1] + 5.0)
    assert radii.max() <= 30.0 + 1e-9
    # The polygon's edge stays within the spacing of the true circle.
    assert disc.area == pytest.approx(math.pi * 30.0 ** 2, rel=0.5 / 30.0)


def test_a_study_that_samples_the_ground_needs_the_disc():
    from urbansolarcarver.errors import InputError
    from urbansolarcarver.envelope.solar_check import study_surfaces
    with pytest.raises(InputError, match="ground"):
        study_surfaces(None, ["ground"], box_between([0, 0, 0], [5, 5, 5]), disc=None)


def test_a_study_refuses_a_source_without_its_file_and_a_study_with_nothing_to_sample(tmp_path):
    from urbansolarcarver.errors import InputError
    from urbansolarcarver.envelope.solar_check import simulate_study
    surface, max_volume, _context = _study_files(tmp_path)
    with pytest.raises(InputError, match="samples the context, but there is no context file"):
        simulate_study(surface, max_volume, _settings("sky_view", surfaces_from=["context"]), out_dir=tmp_path / "study", device="cpu")
    with pytest.raises(InputError, match="no surface to sample"):
        simulate_study(None, max_volume, _settings("sky_view"), out_dir=tmp_path / "study", device="cpu")
    assert not (tmp_path / "study").exists()


# --- a study that samples the faces of its geometry ----------------------------------------------------------------

def _stacked_boxes():
    """A 2 x 2 x 1 m box with a 1 x 1 x 1 m box on its corner, as the massing stacks its floors: two closed bodies, the
    upper one's bottom on the lower one's top."""
    return trimesh.util.concatenate([box_between([0, 0, 0], [2, 2, 1]), box_between([0, 0, 1], [1, 1, 2])])


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("tolerance", [0.05, 0.5])
@pytest.mark.parametrize("clipped", [False, True])
def test_a_geometry_sampled_on_its_own_faces_does_not_shade_them(tolerance, clipped):
    from urbansolarcarver.envelope.solar_check import CheckGeometry, sample_geometry_faces, solar_check
    box = box_between([0, 0, 0], [1, 1, 1])
    clip = box_between([-1, -1, 0], [2, 2, 2]) if clipped else None
    points = sample_geometry_faces(box, 0.25, frame=np.zeros(3), clip=clip)
    geometry = CheckGeometry("envelope", "Envelope", box, clip=clip, surface_tolerance=tolerance)
    result = solar_check(None, [geometry], _settings("sky_view", sample_spacing=0.25, rays_per_patch=16),
                         geometry_points=points, device="cpu")
    values, normals = result.values["envelope"], result.points.normals
    roof = normals[:, 2] > 0.7
    assert roof.sum() > 0 and (~roof).sum() == 4 * roof.sum()
    assert values[roof].mean() == pytest.approx(100.0, abs=1.0)
    assert values[~roof].mean() == pytest.approx(50.0, abs=2.0)
    assert not (normals[:, 2] < -0.9).any()          # the bottom stands on the ground and is left out
    assert result.summary["geometry_point_count"] == len(points.points) == 5 * roof.sum()


def test_the_covered_part_of_a_lower_floors_top_is_not_sampled():
    from urbansolarcarver.envelope.solar_check import sample_geometry_faces
    from urbansolarcarver.envelope.solar_check import sample_test_surfaces
    points = sample_geometry_faces(_stacked_boxes(), 0.25, frame=np.zeros(3))
    lower_top = np.isclose(points.points[:, 2], 1.0) & (points.normals[:, 2] > 0.9)
    # The 2 x 2 m top sampled whole, less what lies under the upper box (its foot included): the 3 m² L of terrace.
    whole = sample_test_surfaces(trimesh.Trimesh([[0, 0, 1], [2, 0, 1], [2, 2, 1], [0, 2, 1]], [[0, 1, 2], [0, 2, 3]]),
                                 0.25, np.zeros(3)).points
    covered = (whole[:, 0] <= 1.0 + 1e-6) & (whole[:, 1] <= 1.0 + 1e-6)
    assert lower_top.sum() == (~covered).sum()
    assert not (lower_top & (points.points[:, 0] <= 1.0 + 1e-6) & (points.points[:, 1] <= 1.0 + 1e-6)).any()
    assert np.isclose(points.points[:, 2], 2.0).sum() > 0


def test_the_point_count_estimate_of_a_geometry_leaves_out_its_bottoms(tmp_path, monkeypatch):
    from urbansolarcarver.envelope import solar_check
    from urbansolarcarver.geometry.io import save_mesh
    # A 10 m cube sampled on its faces at 1 m: 500 m² of faces that are sampled, 600 m² with its bottom.
    save_mesh(box_between([0, 0, 0], [10, 10, 10]), str(tmp_path / "max_volume.ply"))
    monkeypatch.setattr(solar_check, "evaluate_test_points", lambda points, *_args, **_kwargs: np.ones(len(points)))
    result = solar_check.simulate_study(None, tmp_path / "max_volume.ply",
                                        _settings("sky_view", sample_spacing=1.0, rays_per_patch=1, sample_geometry=True, max_study_points=550),
                                        out_dir=tmp_path / "study", device="cpu")
    assert result.summary["geometry_point_count"] > 0


@REQUIRES_WARP_CPU
def test_touching_bays_of_stacked_floors_leave_only_their_outer_faces():
    """As the massing builds a floor: square bays side by side, each its own closed box, the floors stacked on each other. The
    faces where two boxes touch lie in one plane, which a probe ray meets at once on both; none of them is sampled."""
    from urbansolarcarver.envelope.solar_check import sample_geometry_faces
    boxes = [box_between([x, y, 3.0 * floor], [x + 2, y + 2, 3.0 * (floor + 1)])
             for x in (0, 2, 4) for y in (0, 2, 4) for floor in range(3)]
    points = sample_geometry_faces(trimesh.util.concatenate(boxes), 0.5, frame=np.zeros(3), device="cpu")
    up = points.normals[:, 2] > 0.9
    # Only the roof of the top floor faces up; every point lies on the outside of the 6 x 6 x 9 m block.
    assert up.any() and np.allclose(points.points[up, 2], 9.0)
    inner = ((points.points[:, 0] > 1e-6) & (points.points[:, 0] < 6 - 1e-6) & (points.points[:, 1] > 1e-6)
             & (points.points[:, 1] < 6 - 1e-6) & (points.points[:, 2] < 9 - 1e-6))
    assert not inner.any()


@REQUIRES_WARP_CPU
def test_the_wall_between_two_touching_buildings_is_left_out_without_a_warning():
    """Two buildings side by side have a face each on the wall they share. With their bottoms gone the two faces are joined along the
    foot of the wall, back to back, and the sampler used to report them as a degenerate surface that is not protected."""
    from urbansolarcarver.envelope.solar_check import flat_pieces, sample_geometry_faces, without_downward_faces
    touching = trimesh.util.concatenate([box_between([0, 0, 0], [2, 2, 2]), box_between([2, 0, 0], [4, 2, 2])])
    touching.merge_vertices()
    pieces = flat_pieces(without_downward_faces(touching))
    assert pieces.area == pytest.approx(2 * 4.0 + 6 * 4.0)      # the two roofs and the six outer walls, not the shared one
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        points = sample_geometry_faces(touching, 0.5, frame=np.zeros(3), device="cpu")
    assert not (np.isclose(points.points[:, 0], 2.0) & (np.abs(points.normals[:, 0]) > 0.9)).any()
    # the outer walls keep their points
    for x, normal in ((0.0, -1.0), (4.0, 1.0)):
        assert (np.isclose(points.points[:, 0], x) & np.isclose(points.normals[:, 0], normal)).sum() > 0


@REQUIRES_WARP_CPU
def test_stacked_floors_give_the_points_of_one_block_each_once():
    """The line between two floors lies on the sampling grid when the floor height is a whole number of spacings, and the walls of
    both floors give a point on it: it counted twice in a study's mean."""
    from urbansolarcarver.envelope.solar_check import sample_geometry_faces
    floors = trimesh.util.concatenate([box_between([0, 0, z], [4, 4, z + 3]) for z in (0, 3, 6)])
    stacked, block = (sample_geometry_faces(mesh, 0.5, frame=np.zeros(3), device="cpu")
                      for mesh in (floors, box_between([0, 0, 0], [4, 4, 9])))
    in_order = [np.unique(np.round(np.hstack([sampled.points, sampled.normals]), 3) + 0.0, axis=0) for sampled in (stacked, block)]
    np.testing.assert_allclose(in_order[0], in_order[1])
    assert len(stacked.points) == len(in_order[0]) == len(block.points)


def test_faces_of_a_geometry_further_past_its_clip_than_the_clip_depth_are_not_sampled():
    from urbansolarcarver.envelope.solar_check import sample_geometry_faces
    clip = box_between([0, 0, 0], [2, 2, 2])
    # A voxel envelope stands up to a voxel outside the maximum volume: its facades and roof 0.5 m out are kept at a depth of 1 m.
    near = sample_geometry_faces(box_between([-0.5, -0.5, 0], [2.5, 2.5, 2.5]), 0.25, frame=np.zeros(3), clip=clip, clip_depth=1.0)
    assert np.isclose(near.points[:, 2].max(), 2.5) and np.isclose(near.points[:, 0].min(), -0.5)
    # A body reaching 2 m above the maximum volume: its faces more than a voxel's diagonal (√3 m) past it are not sampled.
    far = sample_geometry_faces(box_between([0, 0, 0], [2, 2, 4]), 0.25, frame=np.zeros(3), clip=clip, clip_depth=1.0)
    assert len(far.points) > 0 and 3.5 <= far.points[:, 2].max() <= 2.0 + math.sqrt(3.0) + 1e-6
    assert not np.isclose(far.points[:, 2], 4.0).any()             # the roof 2 m above is not sampled


def test_a_voxel_facade_beside_a_slanted_face_of_the_maximum_volume_keeps_its_points():
    # The envelope's facades follow the voxel grid; a maximum volume turned 20 degrees stands at an angle to them. The grid-aligned
    # box around it stands up to 1.3 m outside it at its corners (within a voxel's diagonal), so with 1 m voxels every facade keeps its points over its whole width: moved
    # a voxel along their normal, points near the corners still lay outside the turned faces and were dropped before 2026-12-17.
    from urbansolarcarver.envelope.solar_check import sample_geometry_faces
    clip = box_between([-2, -2, 0], [2, 2, 3])
    clip.apply_transform(trimesh.transformations.rotation_matrix(math.radians(20), [0, 0, 1]))
    low, high = clip.bounds
    around = box_between([low[0], low[1], 0], [high[0], high[1], 3])
    outside = -trimesh.proximity.signed_distance(clip, around.vertices)
    assert 1.0 < outside.max() <= math.sqrt(3.0)
    points = sample_geometry_faces(around, 0.25, frame=np.zeros(3), clip=clip, clip_depth=1.0)
    unclipped = sample_geometry_faces(around, 0.25, frame=np.zeros(3))
    assert len(points.points) == len(unclipped.points)


def test_sample_triangles_spreads_points_by_area_and_repeats():
    from urbansolarcarver.envelope.solar_check import sample_triangles
    sphere = trimesh.creation.icosphere(subdivisions=4, radius=5.0)
    first, second = sample_triangles(sphere, 0.5), sample_triangles(sphere, 0.5)
    assert len(first.points) == pytest.approx(sphere.area / 0.25, rel=0.05)
    assert np.array_equal(first.points, second.points)
    # Each point lies on the sphere and faces out; its patch is a square of side 0.5 m in its triangle's plane.
    assert np.allclose(np.linalg.norm(first.points, axis=1), 5.0, atol=0.05)
    assert (np.einsum("ij,ij->i", first.normals, first.points) > 0).all()
    sides = np.linalg.norm(first.quads[:, 1] - first.quads[:, 0], axis=1)
    assert np.allclose(sides, 0.5, atol=1e-6)


@pytest.mark.slow
def test_a_mesh_of_small_triangles_is_sampled_triangle_by_triangle():
    from urbansolarcarver.envelope.solar_check import sample_geometry_faces
    sphere = trimesh.creation.icosphere(subdivisions=4, radius=5.0)
    sphere.apply_translation([0, 0, 5.0])
    points = sample_geometry_faces(sphere, 0.5, frame=np.zeros(3))
    # Flat-panel sampling would give almost none (every triangle is about 0.1 m²); the lower half faces down and is left out.
    assert len(points.points) > 0.3 * sphere.area / 0.25


@REQUIRES_WARP_CPU
def test_a_study_keeps_its_points_between_runs_while_its_surfaces_and_spacing_are_the_same(tmp_path, monkeypatch):
    from urbansolarcarver.envelope import solar_check
    surface, max_volume, context = _study_files(tmp_path)
    calls = []
    real_sample = solar_check.sample_test_surfaces
    monkeypatch.setattr(solar_check, "sample_test_surfaces", lambda *args, **kwargs: calls.append(1) or real_sample(*args, **kwargs))
    settings = _settings("sky_view", sample_spacing=2.0, rays_per_patch=1, surfaces_from=["context"], sample_geometry=True)
    first = solar_check.simulate_study(surface, max_volume, settings, context_path=str(context), out_dir=tmp_path / "study", device="cpu")
    sampled = len(calls)
    # Another metric, the same surfaces: the points are read back, not sampled again, and they are the same.
    second = solar_check.simulate_study(surface, max_volume, _settings("sky_component", sample_spacing=2.0, rays_per_patch=1,
                                                                      surfaces_from=["context"], sample_geometry=True),
                                        context_path=str(context), out_dir=tmp_path / "study", device="cpu")
    assert len(calls) == sampled
    np.testing.assert_allclose(second.points.points, first.points.points, atol=1e-4)
    assert second.summary["geometry_point_count"] == first.summary["geometry_point_count"]
    assert second.summary["points_reused"] is True and first.summary["points_reused"] is False
    # A new spacing samples again.
    solar_check.simulate_study(surface, max_volume, _settings("sky_view", sample_spacing=1.0, rays_per_patch=1, surfaces_from=["context"],
                                                              sample_geometry=True),
                               context_path=str(context), out_dir=tmp_path / "study", device="cpu")
    assert len(calls) > sampled


@REQUIRES_WARP_CPU
def test_a_study_samples_its_geometrys_faces_after_its_other_surfaces(tmp_path):
    from urbansolarcarver.envelope.solar_check import POINTS_FILE, simulate_study
    surface, max_volume, _context = _study_files(tmp_path)
    plain = simulate_study(surface, max_volume, _settings("sky_view", sample_spacing=2.0, rays_per_patch=1),
                           out_dir=tmp_path / "plain", device="cpu")
    both = simulate_study(surface, max_volume,
                          _settings("sky_view", sample_spacing=2.0, rays_per_patch=1, sample_geometry=True),
                          out_dir=tmp_path / "both", device="cpu")
    count = len(plain.points.points)
    # The 10 m cube: a roof and four sides with as many points each; its bottom is left out.
    added = both.summary["geometry_point_count"]
    assert added > 0 and added % 5 == 0 and len(both.points.points) == count + added
    assert not (both.points.normals[count:, 2] < -0.9).any()
    np.testing.assert_allclose(both.points.points[:count], plain.points.points)
    assert int(np.load(tmp_path / "both" / POINTS_FILE)["geometry_point_count"]) == added
    assert plain.summary["geometry_point_count"] == 0
    # A study with nothing but the geometry's faces runs.
    alone = simulate_study(None, max_volume, _settings("sky_view", sample_spacing=2.0, rays_per_patch=1, sample_geometry=True),
                           out_dir=tmp_path / "alone", device="cpu")
    assert len(alone.points.points) == added
    assert alone.values["max_volume"][alone.points.normals[:, 2] > 0.7].min() > 95.0


def test_sampling_a_geometrys_flat_faces_turns_only_the_samplers_refusal_into_no_points(monkeypatch):
    """The sampler refuses flat panels that give no point with an InputError: the geometry then has no points. Any other error
    is a bug and goes through."""
    from urbansolarcarver.envelope import solar_check
    from urbansolarcarver.errors import InputError
    box = box_between([0, 0, 0], [2, 2, 2])

    def refuse(*_args, **_kwargs):
        raise InputError("No test points were sampled from the test surfaces")

    monkeypatch.setattr(solar_check, "sample_test_surfaces", refuse)
    assert len(solar_check.sample_geometry_faces(box, 0.25, frame=np.zeros(3)).points) == 0

    def fail(*_args, **_kwargs):
        raise RuntimeError("a bug in the sampler")

    monkeypatch.setattr(solar_check, "sample_test_surfaces", fail)
    with pytest.raises(RuntimeError, match="a bug in the sampler"):
        solar_check.sample_geometry_faces(box, 0.25, frame=np.zeros(3))


def _folded_panel(tmp_path):
    """A wall and a roof joined along an edge, 1 m east of the 10 m cube of _study_files: one surface that is not flat, which the
    sampler skips, so it gives no point (a flat panel, however small, gives at least one)."""
    from urbansolarcarver.geometry.io import save_mesh
    panel = trimesh.Trimesh(vertices=[[11, 0, 0], [11, 2, 0], [11, 2, 2], [11, 0, 2], [13, 0, 2], [13, 2, 2]],
                            faces=[[0, 1, 2], [0, 2, 3], [3, 2, 5], [3, 5, 4]], process=False)
    save_mesh(panel, str(tmp_path / "folded_panel.ply"))
    return tmp_path / "folded_panel.ply"


@REQUIRES_WARP_CPU
def test_a_study_whose_surface_files_give_no_point_runs_on_its_geometrys_points_and_says_so(tmp_path):
    from urbansolarcarver.run_context import RunContext, run_context, stage_context
    from urbansolarcarver.envelope.solar_check import simulate_study
    _surface, max_volume, _context = _study_files(tmp_path)
    panel = _folded_panel(tmp_path)
    alone = simulate_study(None, max_volume, _settings("sky_view", sample_spacing=2.0, rays_per_patch=1, sample_geometry=True),
                           out_dir=tmp_path / "alone", device="cpu")
    context = RunContext()
    with run_context(context), stage_context("check"):
        result = simulate_study(panel, max_volume,
                                _settings("sky_view", sample_spacing=2.0, rays_per_patch=1, sample_geometry=True),
                                out_dir=tmp_path / "study", device="cpu")
    # The points and values are those of the geometry alone.
    np.testing.assert_allclose(result.points.points, alone.points.points)
    np.testing.assert_allclose(result.values["max_volume"], alone.values["max_volume"])
    assert result.summary["geometry_point_count"] == len(result.points.points) > 0
    notes = [issue for issue in context.issues if issue.code == "study_surfaces_without_points"]
    assert len(notes) == 1 and "2 m" in notes[0].message and notes[0].stage == "check"
    # A run that reads the points back (another metric) says it again.
    again = RunContext()
    with run_context(again), stage_context("check"):
        reused = simulate_study(panel, max_volume,
                                _settings("sky_component", sample_spacing=2.0, rays_per_patch=1, sample_geometry=True),
                                out_dir=tmp_path / "study", device="cpu")
    assert reused.summary["points_reused"] is True
    assert [issue.code for issue in again.issues].count("study_surfaces_without_points") == 1


def test_a_study_with_no_point_at_all_is_still_refused(tmp_path):
    from urbansolarcarver.errors import InputError
    from urbansolarcarver.envelope.solar_check import simulate_study
    _surface, max_volume, _context = _study_files(tmp_path)
    panel = _folded_panel(tmp_path)
    with pytest.raises(InputError, match="No test points were sampled from the test surfaces at a spacing of 2 m"):
        simulate_study(panel, max_volume, _settings("sky_view", sample_spacing=2.0, rays_per_patch=1),
                       out_dir=tmp_path / "study", device="cpu")


# --- Ladybug's incident radiation ------------------------------------------------------------------------------

def _radiance_available():
    try:
        from ladybug_radiance.config import folders
        return folders.radbin_path is not None
    except Exception:
        return False


@REQUIRES_WARP_CPU
@pytest.mark.slow
@pytest.mark.skipif(not _radiance_available(), reason="Radiance is not installed")
def test_solar_energy_matches_ladybugs_incident_radiation_with_one_ray_per_patch(tmp_path, example_epw_path):
    """Ladybug's RadiationStudy on the same Tregenza sky matrix with ground reflectance 0: the cosine of
    each patch centre seen past a box, summed; the check with one ray per patch computes the same."""
    from ladybug_geometry.geometry3d import Face3D, Mesh3D, Point3D
    from ladybug_radiance.study.radiation import RadiationStudy
    from urbansolarcarver.sun_and_sky.sky_patches import _load_sky_matrix
    from urbansolarcarver.settings.weather_file import read_weather_file

    SkyMatrix = _load_sky_matrix()   # Ladybug's SkyMatrix on pyradiance's gendaymtx (no Radiance of this computer)

    box = box_between([0, 0, 0], [12, 8, 15])
    # Sensors: a strip of ground east and south of the box, and the box's south facade.
    ground = [[x, y, 0.0] for x in np.arange(-4.5, 18, 3.0) for y in (-6.5, -2.5, 2.5)]
    facade = [[x, 0.0, z] for x in (2.0, 6.0, 10.0) for z in (2.0, 8.0, 14.0)]
    points = np.array(ground + facade)
    normals = np.array([UP] * len(ground) + [[0.0, -1.0, 0.0]] * len(facade))

    wea = read_weather_file(str(example_epw_path)).solar_irradiance_wea()
    hoys = list(range(0, 2160))          # January to March
    sky = SkyMatrix.from_components(wea.location, wea.direct_normal_irradiance, wea.diffuse_horizontal_irradiance,
                                    hoys=hoys, high_density=False, ground_reflectance=0.0)
    (tmp_path / "sky").mkdir()
    sky.folder = str(tmp_path / "sky")
    half = 0.05
    faces = []
    for p, n in zip(points, normals):
        u = np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
        v = np.cross(n, u)
        corners = [p - half * u - half * v, p + half * u - half * v, p + half * u + half * v, p - half * u + half * v]
        faces.append([Point3D(*c) for c in corners])
    vertices, indices = [], []
    for quad in faces:
        indices.append(tuple(range(len(vertices), len(vertices) + 4)))
        vertices.extend(quad)
    study_mesh = Mesh3D(vertices, indices)
    context = [Face3D([Point3D(*box.vertices[i]) for i in tri]) for tri in box.faces]
    study = RadiationStudy(sky, study_mesh, context, offset_distance=0.01, sim_folder=str(tmp_path / "study"))
    ladybug = np.array(study.radiation_values)

    settings = _settings("solar_energy", epw_path=str(example_epw_path), start_month=1, start_day=1, start_hour=0, end_month=3,
                         end_day=31, end_hour=23, rays_per_patch=1)
    sensors = np.array([[c.x, c.y, c.z] for c in study_mesh.face_centroids])
    sensor_normals = np.array([[n.x, n.y, n.z] for n in study_mesh.face_normals])
    np.testing.assert_allclose(sensor_normals, normals, atol=1e-9)
    ours = _evaluate(settings, sensors, sensor_normals, box)
    # The ground under the box gets nothing in both.
    np.testing.assert_allclose(ours, ladybug, rtol=1e-4, atol=1e-3)


# --- the site's location in the check settings -------------------------------------------------------------------

# settings_digest of {"metric": "sky_component"} before the location settings existed.
DIGEST_BEFORE_THE_LOCATION = "34ce48f33d263afd158ff2e3c3af1a6262c72b5d16456835eea91b520e49a3df"
_LOCATION = {"latitude": 40.6, "longitude": 22.95, "time_zone": 2.0}


def test_check_sun_hours_runs_from_a_typed_location():
    from urbansolarcarver.settings.check_settings import build_check_settings
    period = dict(start_month=12, start_day=21, start_hour=10, end_month=12, end_day=21, end_hour=14)
    build_check_settings({"metric": "sun_hours", **period, **_LOCATION})


def test_check_solar_energy_still_needs_the_weather_file_with_a_typed_location():
    from urbansolarcarver.settings.check_settings import build_check_settings
    from urbansolarcarver.errors import ConfigError
    period = dict(start_month=1, start_day=1, start_hour=0, end_month=12, end_day=31, end_hour=23)
    with pytest.raises(ConfigError, match="needs a weather file"):
        build_check_settings({"metric": "solar_energy", **period, **_LOCATION})


@pytest.mark.parametrize("metric", ["solar_energy", "useful_solar_energy"])
def test_check_refuses_a_time_zone_above_12_where_a_sky_matrix_is_built(metric, example_epw_path):
    from urbansolarcarver.settings.check_settings import build_check_settings
    from urbansolarcarver.errors import ConfigError
    period = dict(start_month=1, start_day=1, start_hour=0, end_month=12, end_day=31, end_hour=23)
    samoa = {"latitude": -13.8, "longitude": -172.0}
    build_check_settings({"metric": metric, "epw_path": str(example_epw_path), **period, **samoa, "time_zone": 12.0})
    with pytest.raises(ConfigError, match="time_zone 13 is above 12"):
        build_check_settings({"metric": metric, "epw_path": str(example_epw_path), **period, **samoa, "time_zone": 13.0})
    build_check_settings({"metric": "sun_hours", **period, **samoa, "time_zone": 13.0})


def test_settings_digest_leaves_out_an_unset_location():
    from urbansolarcarver.settings.check_settings import build_check_settings, settings_digest
    assert settings_digest(build_check_settings({"metric": "sky_component"})) == DIGEST_BEFORE_THE_LOCATION


def test_settings_digest_counts_a_typed_location():
    from urbansolarcarver.settings.check_settings import build_check_settings, settings_digest
    typed = build_check_settings({"metric": "sky_component", **_LOCATION})
    assert settings_digest(typed) != settings_digest(build_check_settings({"metric": "sky_component"}))


@REQUIRES_WARP_CPU
def test_a_sun_hours_study_from_a_typed_location_runs_without_a_weather_file_and_records_none(tmp_path):
    from urbansolarcarver.envelope.solar_check import simulate_study
    surface, max_volume, _context = _study_files(tmp_path)
    settings = _settings("sun_hours", sample_spacing=2.0, **SUN_PERIOD, **_LOCATION)
    result = simulate_study(surface, max_volume, settings, out_dir=tmp_path / "study", device="cpu")
    assert result.summary["fingerprints"]["weather"] is None
    assert result.summary["inputs"]["weather"] is None
    assert np.max(result.values["open"]) > 0


# --- band obstacles --------------------------------------------------------------------------------------------

def _band(name, bearing_from, bearing_to, low, high, step=90.0):
    """A SkyObstacle of one outline from *bearing_from* to *bearing_to*, with a corner at most *step* degrees apart."""
    from urbansolarcarver.settings.pydantic_schemas import SkyObstacle
    count = max(1, math.ceil((bearing_to - bearing_from) / step))
    marks = [bearing_from + (bearing_to - bearing_from) * k / count for k in range(count + 1)]
    outline = [(b, low) for b in marks] + [(b, high) for b in reversed(marks)]
    return SkyObstacle(name=name, outlines=[outline])


def _evaluate_behind(settings, points, normals, obstacles, mesh=None):
    """Like _evaluate, with the obstacles of *settings* put on the CPU."""
    from urbansolarcarver.rays.sky_obstacles import obstacle_table
    from urbansolarcarver.envelope.solar_check import check_directions, evaluate_test_points
    table = obstacle_table(settings.sky_obstacles, settings.north_deg, torch.device("cpu"))
    return evaluate_test_points(np.asarray(points, float), np.asarray(normals, float), check_directions(settings),
                                mesh, surface_tolerance=0.5, device="cpu", obstacles=table)


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("rays", [1, 4])
def test_an_obstacle_over_the_whole_sky_leaves_no_sky_view(rays):
    settings = _settings("sky_view", rays_per_patch=rays, sky_obstacles=[_band("all", 0.0, 360.0, 0.0, 90.0)])
    values = _evaluate_behind(settings, [[0, 0, 0]], [UP], settings.sky_obstacles)
    assert values[0] == 0.0
    assert _evaluate("sky_view", [[0, 0, 0]], [UP], rays_per_patch=rays)[0] > 50.0


@REQUIRES_WARP_CPU
def test_an_obstacle_shades_the_open_column_too(example_epw_path):
    base = dict(epw_path=str(example_epw_path), **SUN_PERIOD, sun_steps_per_hour=4)
    points, normals = [[0.0, 0.0, 0.0]], [UP]
    free = _evaluate_behind(_settings("sun_hours", **base), points, normals, None)[0]
    south = _settings("sun_hours", sky_obstacles=[_band("south", 90.0, 270.0, 0.0, 90.0)], **base)
    below = _settings("sun_hours", sky_obstacles=[_band("below", 0.0, 360.0, -90.0, -1.0)], **base)
    assert free > 0.0
    assert _evaluate_behind(south, points, normals, None)[0] < free
    assert _evaluate_behind(below, points, normals, None)[0] == free


@REQUIRES_WARP_CPU
def test_simulate_without_obstacles_is_unchanged():
    from urbansolarcarver.envelope.solar_check import check_directions, evaluate_test_points
    settings = _settings("sky_view", rays_per_patch=4)
    wall = box_between([10.0, -50.0, 0.0], [12.0, 50.0, 8.0])
    args = (np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]), np.array([UP, EAST]), check_directions(settings), wall)
    plain = evaluate_test_points(*args, surface_tolerance=0.5, device="cpu")
    explicit = evaluate_test_points(*args, surface_tolerance=0.5, device="cpu", obstacles=None)
    assert np.array_equal(plain, explicit)


# --- the settings of view studies ----------------------------------------------------------------------------------

VIEW_METRICS = ["view_band", "view_horizontal", "view_sphere", "view_features"]
SEA = {"name": "Sea", "outlines": [[[80, -2], [100, -2], [100, 2], [80, 2]]]}


def _built(**values):
    from urbansolarcarver.settings.check_settings import build_check_settings
    return build_check_settings(values)


def test_the_view_metrics_are_a_group_of_their_own_and_a_carving_mode_offers_none_of_them():
    from urbansolarcarver.settings.check_settings import CHECK_METRICS, metrics_available
    assert [name for name, spec in CHECK_METRICS.items() if spec.group == "view"] == VIEW_METRICS
    assert not any(CHECK_METRICS[name].reads_sky_obstacles for name in VIEW_METRICS) and CHECK_METRICS["sky_exposure"].reads_sky_obstacles
    assert [name for name, spec in CHECK_METRICS.items() if spec.group == "sun"] == ["sun_hours", "solar_energy", "useful_solar_energy"]
    assert not set(VIEW_METRICS) & set(metrics_available("daylight", True))


def test_view_metrics_need_a_kind_and_the_others_refuse_one():
    from urbansolarcarver.errors import ConfigError
    with pytest.raises(ConfigError, match="view_from"):
        _built(metric="view_band")
    with pytest.raises(ConfigError, match="view_from"):
        _built(metric="sky_view", view_from="surfaces")


@pytest.mark.parametrize("changes", [
    {"view_from": "surfaces", "sample_geometry": True},
    {"view_from": "building", "sample_geometry": False},
    {"view_from": "building", "sample_geometry": True, "geometry": "none"},
    {"view_from": "building", "sample_geometry": True, "surfaces_from": ["context"]},
])
def test_a_view_study_measures_only_what_its_kind_allows(changes):
    from urbansolarcarver.errors import ConfigError
    with pytest.raises(ConfigError, match="Study settings are not valid"):
        _built(metric="view_band", **changes)
    assert _built(metric="view_band", view_from="surfaces", surfaces_from=["context"]).view_from == "surfaces"
    assert _built(metric="view_band", view_from="building", sample_geometry=True).view_from == "building"


def test_distant_features_need_regions_and_no_other_metric_takes_them():
    from urbansolarcarver.errors import ConfigError
    with pytest.raises(ConfigError, match="view_regions"):
        _built(metric="view_features", view_from="surfaces")
    with pytest.raises(ConfigError, match="view_regions"):
        _built(metric="view_band", view_from="surfaces", view_regions=[SEA])


def test_the_digest_of_an_existing_study_is_unchanged_by_the_view_settings():
    """The digest these settings had before view studies: a change of it would make every stored result out of date."""
    from urbansolarcarver.settings.check_settings import settings_digest
    assert settings_digest(_built(metric="sky_view")) == "edc3a36dfb556959bdd7f5cf04f47a181e7e2ff09166d8cb0322cf6db94b0f3d"


def test_renaming_or_recolouring_a_feature_keeps_the_digest_and_repainting_changes_it():
    from urbansolarcarver.settings.check_settings import settings_digest

    def digest(region):
        return settings_digest(_built(metric="view_features", view_from="surfaces", view_regions=[region]))
    assert digest(SEA) == digest({**SEA, "name": "Bay", "colour": "#112233"})
    assert digest(SEA) != digest({**SEA, "outlines": [[[80, -2], [120, -2], [120, 2], [80, 2]]]})


def test_a_study_without_sun_reports_it_once(example_epw_path):
    from urbansolarcarver.envelope.solar_check import check_directions
    from urbansolarcarver.run_context import RunContext, run_context
    settings = _settings("sun_hours", epw_path=str(example_epw_path), start_month=1, start_day=1, start_hour=1,
                         end_month=1, end_day=1, end_hour=3)
    with run_context(RunContext()) as context:
        directions = check_directions(settings)
    assert len(directions.directions) == 0
    assert [issue.code for issue in context.issues] == ["no_sun_positions"]
