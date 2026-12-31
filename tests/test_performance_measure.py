"""The performance measure of the weighted modes (performance_measure.py): its weights and its empty-site values are those
of the check (solar_check), its curve is the open weight of every mask, and it survives saving."""
from types import SimpleNamespace

import numpy as np
import pytest
import torch
import trimesh

from _geometry import box_between
from urbansolarcarver.settings.check_settings import DEFAULT_CHECK_METRIC, CheckSettings
from urbansolarcarver.envelope.performance_measure import (
    PerformanceMeasure, build_performance_measure, performance_patch_values,
)
from urbansolarcarver.rays.warp_kernels import dda_backend_available

REQUIRES_WARP_CPU = pytest.mark.skipif(not dda_backend_available(torch.device("cpu")),
                                       reason="Warp CPU unavailable")
CPU = torch.device("cpu")
RES, EXTENT = 10, 10.0          # 1 m voxels, the grid's corner at the origin
MAX_VOLUME = ([0.0, 0.0, 0.0], [8.0, 8.0, 10.0])
# Seen from the facade, the band covers the sky over the maximum volume up to 40 degrees, on one side of south.
BAND = {"name": "Ridge", "outlines": [[[150, 0], [200, 0], [200, 40], [150, 40]]]}
WINTER = dict(start_month=1, start_day=1, start_hour=8, end_month=1, end_day=31, end_hour=17)


def _config(mode="daylight", **changes):
    from urbansolarcarver.settings.load_config import user_config
    values = dict(max_volume_path="unused", test_surface_path="unused", out_dir="unused", mode=mode,
                  voxel_size=1.0, grid_step=1.0, ray_length=200.0, device="cpu")
    return user_config(**{**values, **changes})


def _settings(config):
    from urbansolarcarver.settings.stage_settings import PreprocessingSettings
    return PreprocessingSettings.from_config(config)


def _carving_weights(settings):
    """The patch weights the carving of *settings* gives its rays."""
    from urbansolarcarver.settings.mode_registry import MODES_NEEDING_PERIOD
    from urbansolarcarver.envelope.scoring import get_weights
    from urbansolarcarver.sun_and_sky.sun import sample_period
    hoys = sample_period(settings, steps_per_hour=1)[1] if settings.mode in MODES_NEEDING_PERIOD else []
    return get_weights(
        settings.mode, CPU, settings.epw_path, hoys, dew_point_celsius=settings.dew_point_celsius,
        bliss_k=settings.bliss_k, balance_temperature=settings.balance_temperature,
        balance_offset=settings.balance_offset, north_deg=settings.north_deg,
        min_sky_elevation_deg=settings.min_sky_elevation_deg, include_harm=settings.include_harm).numpy()


def _facade():
    """A facade 6 m from the maximum volume that faces it, 8 m wide and 6 m high."""
    return trimesh.Trimesh(vertices=[[0.0, 14.0, 0.0], [8.0, 14.0, 0.0], [8.0, 14.0, 6.0], [0.0, 14.0, 6.0]],
                           faces=[[0, 1, 2], [0, 2, 3]], process=False)


def _context():
    """A building behind the maximum volume, seen from the facade, that hides part of the sky."""
    return box_between([-10.0, -12.0, 0.0], [5.0, -4.0, 14.0])


def _occupancy(depth=8, height=10):
    """The voxels of the maximum volume up to *depth* in y and *height* in z."""
    occupancy = np.zeros((RES,) * 3, dtype=np.uint8)
    occupancy[:8, :depth, :height] = 1
    return occupancy


def _scene(context=None, **changes):
    """The measure of the facade, with the config it was made from and the edge-taper weights of its test points."""
    from urbansolarcarver.rays.context_geometry import build_blocking_mesh
    from urbansolarcarver.rays.sky_obstacles import obstacle_table
    from urbansolarcarver.geometry.surface_sampling import sample_surface
    config = _config(**changes)
    settings = _settings(config)
    points, normals, _mesh, taper_weights, _stats = sample_surface(_facade(), settings)
    measure = build_performance_measure(
        mode=settings.mode, settings=settings, points=points, normals=normals,
        patch_weights=_carving_weights(settings),
        blocking_mesh=None if context is None else build_blocking_mesh([context], CPU),
        obstacles=obstacle_table(settings.sky_obstacles, settings.north_deg, CPU),
        skin_mass=_occupancy(), origin=np.zeros(3), extent=EXTENT, resolution=RES, device=CPU)
    return SimpleNamespace(measure=measure, config=config, taper_weights=taper_weights)


def _open_column(config, context):
    """What the check gives every test point of the facade with nothing on the plot."""
    from urbansolarcarver.envelope.solar_check import CheckGeometry, solar_check
    max_volume = CheckGeometry("max_volume", "max", box_between(*MAX_VOLUME))
    check = solar_check(_facade(), [max_volume], CheckSettings.for_config(config), blocking=context,
                        sampling_frame=np.zeros(3), device="cpu")
    return check.values["open"]


# --- the weights ---------------------------------------------------------------------------------------------------

def _assert_the_checks_values(config):
    from urbansolarcarver.envelope.solar_check import check_directions, sky_patch_values
    settings = _settings(config)
    values, scale, metric, unit = performance_patch_values(settings.mode, settings, _carving_weights(settings))
    check_settings = CheckSettings.for_config(config)
    directions = check_directions(check_settings)
    assert values.shape == (145,) and values.dtype == np.float64 and values.sum() > 0
    assert (metric, unit) == (DEFAULT_CHECK_METRIC[settings.mode], check_settings.spec.unit)
    # A check direction is a sub-ray slot; its patch's value is the sum of its slots.
    np.testing.assert_allclose(values * scale, sky_patch_values(directions) * directions.scale, rtol=1e-9)
    return metric


@pytest.mark.filterwarnings("ignore:Mode 'radiative_cooling' is experimental")
@pytest.mark.parametrize("rays_per_patch", [1, 4])
@pytest.mark.parametrize("mode, metric, options", [
    ("daylight", "sky_component", {}),
    # The carving gives the lowest patches no weight here; the check, and so the measure, counts them.
    ("radiative_cooling", "cooling_sky", {"min_sky_elevation_deg": 20.0, "dew_point_celsius": 8.0}),
])
def test_patch_values_are_the_checks(mode, metric, options, rays_per_patch):
    assert _assert_the_checks_values(_config(mode, rays_per_patch=rays_per_patch, **options)) == metric


@pytest.mark.slow
@pytest.mark.parametrize("mode, metric", [("irradiance", "solar_energy"), ("benefit", "useful_solar_energy")])
def test_patch_values_of_the_solar_modes_are_the_checks(mode, metric, example_epw_path):
    config = _config(mode, epw_path=str(example_epw_path), north_deg=30.0, **WINTER)
    assert _assert_the_checks_values(config) == metric


@pytest.mark.parametrize("mode", ["time-based", "tilted_plane", "view"])
def test_a_mode_without_a_sky_metric_of_its_own_is_refused(mode):
    with pytest.raises(ValueError, match=mode):
        performance_patch_values(mode, _settings(_config()), np.ones(145))


# --- the measure ---------------------------------------------------------------------------------------------------

@REQUIRES_WARP_CPU
@pytest.mark.parametrize("context", [None, _context()], ids=["nothing blocked", "context"])
def test_save_and_load_give_the_same_measure(tmp_path, context):
    from dataclasses import fields
    measure = _scene(context).measure
    measure.save(tmp_path / "measure.npz")
    again = PerformanceMeasure.load(tmp_path / "measure.npz")
    assert (measure.skip_bits is None) == (context is None)
    for field in fields(PerformanceMeasure):
        before, after = getattr(measure, field.name), getattr(again, field.name)
        assert type(after) is type(before), field.name
        np.testing.assert_array_equal(after, before, err_msg=field.name)
    np.testing.assert_allclose(again.open_weight(_occupancy(), "cpu"), measure.open_weight(_occupancy(), "cpu"),
                               rtol=1e-12)


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("rays_per_patch", [1, 4])
def test_the_curve_is_the_open_weight_of_each_mask(rays_per_patch):
    measure = _scene(_context(), rays_per_patch=rays_per_patch).measure
    masks = [_occupancy(depth=3, height=4), _occupancy(depth=6, height=7), _occupancy()]
    bins = 3 - sum(mask.astype(np.int32) for mask in masks)       # a voxel's bin: the first mask that holds it, 3 for none
    histogram = measure.open_curve(bins, 3, device="cpu")
    assert histogram.shape == (4,)
    open_weights = [measure.open_weight(mask, device="cpu").sum() for mask in masks]
    for j, open_weight in enumerate(open_weights):
        assert histogram[j + 1:].sum() == pytest.approx(open_weight, rel=1e-9)
    assert histogram.sum() == pytest.approx(measure.open_empty.sum(), rel=1e-9)
    assert measure.open_empty.sum() > open_weights[0] > open_weights[1] > open_weights[2] > 0.0


@REQUIRES_WARP_CPU
def test_progress_rises_to_the_whole_trace():
    shares = []
    _scene().measure.open_weight(_occupancy(), device="cpu", progress=shares.append)
    assert shares == sorted(shares) and shares[-1] == 1.0


@REQUIRES_WARP_CPU
def test_a_grid_of_another_size_is_refused():
    measure = _scene().measure
    with pytest.raises(ValueError, match="occupancy has 125 cells"):
        measure.open_weight(np.zeros((5, 5, 5), dtype=np.uint8), device="cpu")
    with pytest.raises(ValueError, match="bin_of_voxel has 125 cells"):
        measure.open_curve(np.zeros((5, 5, 5), dtype=np.int32), 3, device="cpu")


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("rays_per_patch", [1, 4])
def test_a_context_around_the_facade_leaves_no_open_weight(rays_per_patch):
    around = box_between([-5.0, 9.0, -5.0], [13.0, 15.0, 12.0])
    measure = _scene(around, rays_per_patch=rays_per_patch).measure
    assert len(measure.open_empty) == len(measure.points) and not measure.open_empty.any()
    assert not measure.open_curve(np.zeros((RES,) * 3, dtype=np.int32), 1, device="cpu").any()


# --- the empty site against the check ------------------------------------------------------------------------------

def _assert_the_checks_open_column(scene, context):
    expected = _open_column(scene.config, context)
    values = scene.measure.open_empty * scene.measure.scale
    assert values.shape == expected.shape == (len(scene.measure.points),)
    assert values.mean() == pytest.approx(expected.mean(), rel=0.01)
    # Both trace the same rays from the same points, so every point agrees, not only their mean.
    np.testing.assert_allclose(values, expected, rtol=1e-4)


@REQUIRES_WARP_CPU
def test_the_empty_site_is_the_checks_open_column():
    scene = _scene(_context())
    _assert_the_checks_open_column(scene, _context())
    assert scene.measure.open_empty.sum() < 0.98 * _scene().measure.open_empty.sum()       # the context blocks some sky


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("surroundings", ["context", "terrain"])
@pytest.mark.parametrize("context_blocks_rays", [True, False])
def test_preprocessing_measures_with_the_surroundings_blocking_whatever_scoring_does(tmp_path, context_blocks_rays, surroundings):
    """The check blocks with the context and the terrain always, so the measure does too when the scores ignore them."""
    from urbansolarcarver import preprocessing
    paths = {"max_volume_path": box_between(*MAX_VOLUME), "test_surface_path": _facade(), f"{surroundings}_path": _context()}
    for name, mesh in paths.items():
        mesh.export(tmp_path / f"{name}.ply")
    config = _config(**{name: str(tmp_path / f"{name}.ply") for name in paths}, performance_readout=True,
                     context_blocks_rays=context_blocks_rays)
    preprocessing(config, tmp_path / "pre")
    measure = PerformanceMeasure.load(tmp_path / "pre" / "performance_measure.npz")
    _assert_the_checks_open_column(SimpleNamespace(measure=measure, config=config), _context())
    assert measure.open_empty.sum() < 0.98 * _scene().measure.open_empty.sum()       # the surroundings block some sky


@REQUIRES_WARP_CPU
@pytest.mark.parametrize("change", [dict(rays_per_patch=1), dict(edge_taper=2.0), dict(sky_obstacles=[BAND]),
                                    dict(rays_per_patch=1, sky_obstacles=[BAND])],
                         ids=["patch centres", "edge taper", "obstacles", "obstacles and patch centres"])
def test_ray_options_leave_out_what_the_check_leaves_out(change):
    scene = _scene(_context(), **change)
    _assert_the_checks_open_column(scene, _context())
    assert (scene.measure.open_empty > 0.0).all()
    if "edge_taper" in change:
        assert (scene.taper_weights == 0.0).any()       # the carving drops these points, the measure keeps them
    if "sky_obstacles" in change:
        without = _scene(_context(), **{**change, "sky_obstacles": None}).measure
        assert scene.measure.open_empty.sum() < 0.98 * without.open_empty.sum()
