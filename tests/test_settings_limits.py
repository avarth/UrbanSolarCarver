"""Values that no run can use are refused when the settings are read, in a config and in the settings of a study."""
import math

import pytest

from urbansolarcarver.errors import ConfigError
from urbansolarcarver.settings.chain_config import is_chain_file
from urbansolarcarver.settings.check_settings import CheckSettings, build_check_settings
from urbansolarcarver.settings.load_config import load_config, user_config

DAY = dict(start_month=12, start_day=21, start_hour=10, end_month=12, end_day=21, end_hour=14)
SITE = [[0, 0], [10, 0], [10, 10]]


def _config(**settings):
    return user_config(**{"max_volume_path": "v.ply", "test_surface_path": "s.ply", "out_dir": "out", "mode": "daylight", **settings})


@pytest.mark.parametrize("value", [math.inf, math.nan])
@pytest.mark.parametrize("name", ["threshold", "dew_point_celsius", "balance_temperature", "balance_offset", "ray_length", "edge_taper",
                                  "height_limit", "floor_height", "ground_floor_height", "min_plate_dimension", "floor_area_ratio",
                                  "plot_area", "view_from_height_m", "bliss_k"])
def test_a_setting_that_is_not_a_finite_number_is_refused(name, value):
    with pytest.raises(ValueError, match="finite"):
        _config(**{name: value})


@pytest.mark.parametrize("settings", [
    {"threshold": {"method": "view_from_height", "value": math.inf}, "mode": "view"},
    {"site_rules": {"A": {"height_limit": math.inf}}},
    {"development_sites": [{"name": "A", "outline": [[0, 0], [10, 0], [10, math.nan]]}]},
    {"mode": "view", "view_regions": [{"name": "Sea", "outline": [[0, 0], [10, 0], [10, 5]], "starts_at_m": math.inf}]},
])
def test_a_number_inside_a_group_of_settings_must_be_finite(settings):
    with pytest.raises(ValueError, match="finite"):
        _config(**settings)


@pytest.mark.parametrize("name", ["ray_length", "dew_point_celsius", "balance_temperature", "sample_spacing", "origin_offset"])
def test_a_study_refuses_numbers_that_are_not_finite(name):
    with pytest.raises(ConfigError, match="finite"):
        build_check_settings({"metric": "sky_view", name: math.nan})


@pytest.mark.parametrize("angle", [-0.1, 90.1, math.nan, True, [45.0] * 7 + [120.0], [45.0] * 7 + [True]])
def test_the_angle_of_the_plane_lies_between_0_and_90_degrees(angle):
    with pytest.raises(ValueError, match="tilted_plane_angle_deg"):
        _config(mode="tilted_plane", tilted_plane_angle_deg=angle)


@pytest.mark.parametrize("angle", [0, 45.5, 90, [0, 10, 20, 30, 40, 50, 60, 90]])
def test_angles_within_the_range_are_accepted(angle):
    assert _config(mode="tilted_plane", tilted_plane_angle_deg=angle).tilted_plane_angle_deg == angle


@pytest.mark.parametrize("month, day, last", [(4, 31, 30), (2, 29, 28)])
def test_a_study_refuses_a_date_that_does_not_exist(month, day, last):
    with pytest.raises(ConfigError) as error:
        build_check_settings({"metric": "sun_hours", "epw_path": "w.epw", **DAY, "end_month": month, "end_day": day, "start_month": 1})
    [found] = error.value.errors
    assert found.code == "day_not_in_month" and found.settings == ("end_day",)
    assert found.values == {"day": day, "month": month, "days_in_month": last}


def test_a_study_for_a_config_refuses_a_setting_that_does_not_exist():
    with pytest.raises(ConfigError, match="sun_steps"):
        CheckSettings.for_config(_config(), sun_steps=4)


@pytest.mark.parametrize("read", [load_config, lambda path: load_config(path, ["voxel_size=2"])])
def test_a_config_that_is_not_in_utf_8_is_refused_with_its_name(tmp_path, read):
    path = tmp_path / "old.yaml"
    path.write_bytes("mode: daylight  # Θόλος\n".encode("cp1253"))
    with pytest.raises(ConfigError, match=r"old\.yaml.*UTF-8"):
        read(str(path))
    assert is_chain_file(str(path)) is False


@pytest.mark.parametrize("site", [{"outline": [[0], [1], [2]]}, {"outline": [*SITE, [1, 2, 3]]}, {"outline": SITE, "holes": [[[1, 1], [2], [2, 2]]]}])
def test_a_corner_of_a_site_has_two_numbers(site):
    with pytest.raises(ValueError, match="two numbers"):
        _config(development_sites=[{"name": "A", **site}])


@pytest.mark.parametrize("smooth, bytes_per_voxel", [(False, 42), (True, 100)])
def test_the_memory_estimate_uses_the_measured_bytes_per_voxel(smooth, bytes_per_voxel):
    """A smoothed mesh needs more memory than thresholding."""
    from urbansolarcarver.settings.grid_planning import estimate_grid_memory
    estimate = estimate_grid_memory(1.0, [[0, 0, 0], [100, 100, 100]], apply_smoothing=smooth)
    assert estimate["memory_mb"] * 1024 ** 2 / estimate["total_voxels"] == pytest.approx(bytes_per_voxel)
