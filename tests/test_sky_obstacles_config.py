"""The shared setting sky_obstacles: directions that block sun and sky for every test point."""
import pytest
import yaml

from urbansolarcarver.settings.check_settings import CheckSettings, settings_digest
from urbansolarcarver.settings.chain_config import CRITERION_KEYS, load_chain
from urbansolarcarver.errors import ConfigError, UrbanSolarCarverWarning
from urbansolarcarver.settings.load_config import build_config
from urbansolarcarver.settings.mode_registry import MODES
from urbansolarcarver.settings.stage_settings import PreprocessingSettings

RIDGE = {"name": "Ridge", "outlines": [[[170, 0], [190, 0], [190, 10], [170, 10]]]}
PERIOD = dict(start_month=12, start_day=21, start_hour=10, end_month=12, end_day=21, end_hour=14)
COMMON = dict(max_volume_path="unused", test_surface_path="unused", out_dir="unused")


def _config(mode, **more):
    """A valid config of *mode*, given only what the mode reads (a weather file and a period, view regions, a tilt angle)."""
    extra = {}
    if MODES[mode].needs_epw:
        extra = dict(epw_path="w.epw", **PERIOD)
    if mode == "view":
        extra = dict(view_regions=[{"name": "Sea", "outline": [[190, -6], [260, -6], [260, 0], [190, 0]]}])
    if mode == "tilted_plane":
        extra = dict(tilted_plane_angle_deg=45.0)
    values = {**COMMON, "mode": mode, **extra, **more}
    if MODES[mode].experimental:
        with pytest.warns(UrbanSolarCarverWarning, match="experimental"):    # the one warning this mode always gives
            return build_config(values)
    return build_config(values)


def _values(mode, **more):
    return PreprocessingSettings.from_config(_config(mode, **more)).effective_values()


def test_a_config_reads_sky_obstacles_at_the_top_of_a_chain(tmp_path):
    criteria = [
        {"mode": "daylight", "test_surface_path": "w.ply"},
        {"mode": "tilted_plane", "test_surface_path": "y.ply", "tilted_plane_angle_deg": 30},
    ]
    data = {"max_volume_path": "vol.ply", "voxel_size": 2.0, "out_dir": "run", "epw_path": "w.epw",
            "sky_obstacles": [RIDGE], "criteria": criteria}
    path = tmp_path / "chain.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    chain = load_chain(str(path))
    assert "sky_obstacles" not in CRITERION_KEYS
    for criterion in chain.criteria:
        assert [obstacle.name for obstacle in criterion.config.sky_obstacles] == ["Ridge"]


@pytest.mark.parametrize("outlines, word", [
    ([[[0, 0], [10, 0]]], "three"),
    ([[[0, 0], [10, 0], [10, 95]]], "altitude"),
    ([[[0, 0], [10, 5], [10, 0], [0, 5]]], "cross"),
    ([], "outlines"),
])
def test_an_obstacle_outline_is_checked_like_a_view_region(outlines, word):
    with pytest.raises(ConfigError, match=f"Mast.*{word}|{word}.*Mast"):
        _config("daylight", sky_obstacles=[{"name": "Mast", "outlines": outlines}])


def test_an_empty_list_is_no_obstacle():
    assert _config("daylight", sky_obstacles=[]).sky_obstacles is None
    assert _config("daylight").sky_obstacles is None


@pytest.mark.parametrize("mode", ["time-based", "irradiance", "benefit", "daylight", "radiative_cooling"])
def test_obstacles_change_the_effective_values_of_the_sky_and_sun_modes(mode):
    assert _values(mode) != _values(mode, sky_obstacles=[RIDGE])


@pytest.mark.parametrize("mode", ["view", "tilted_plane"])
def test_obstacles_are_not_part_of_view_and_tilted_plane_runs(mode):
    assert _values(mode) == _values(mode, sky_obstacles=[RIDGE])


def test_an_obstacle_name_is_not_part_of_a_run():
    renamed = dict(RIDGE, name="Another name")
    assert _values("daylight", sky_obstacles=[RIDGE]) == _values("daylight", sky_obstacles=[renamed])


def test_the_study_digest_leaves_out_no_obstacles_and_changes_with_one():
    base = dict(metric="sky_view")
    without = settings_digest(CheckSettings(**base))
    assert without == settings_digest(CheckSettings(**base, sky_obstacles=None))
    with_one = settings_digest(CheckSettings(**base, sky_obstacles=[RIDGE]))
    assert with_one != without


def test_the_study_digest_ignores_an_obstacle_name():
    renamed = dict(RIDGE, name="Another name")
    assert (settings_digest(CheckSettings(metric="sky_view", sky_obstacles=[RIDGE]))
            == settings_digest(CheckSettings(metric="sky_view", sky_obstacles=[renamed])))


def test_check_settings_from_a_config_carry_the_obstacles():
    config = _config("daylight", sky_obstacles=[RIDGE])
    settings = CheckSettings.for_config(config)
    assert [obstacle.name for obstacle in settings.sky_obstacles] == ["Ridge"]
    assert CheckSettings.for_config(_config("daylight")).sky_obstacles is None
