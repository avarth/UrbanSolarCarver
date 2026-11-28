import pytest
from urbansolarcarver.errors import ConfigError, UrbanSolarCarverWarning
from urbansolarcarver.load_config import build_config
from urbansolarcarver.mode_registry import MODES, canonical_mode_name

from _plot_scene import plot_scene

SEA = {"name": "Sea", "outline": [[190, -6], [260, -6], [260, 0], [190, 0]], "starts_at_m": 400.0, "colour": "#1D9E75"}


@pytest.fixture
def base(tmp_path):
    scene = plot_scene(tmp_path)
    return dict(max_volume_path=str(scene.volume), test_surface_path=str(scene.facade), out_dir=str(tmp_path / "run"), mode="view")


def test_a_view_config_validates_and_keeps_its_regions(base):
    config = build_config({**base, "view_regions": [SEA]})
    assert config.view_regions[0].name == "Sea" and config.view_regions[0].starts_at_m == 400.0
    assert MODES["view"].score_kind == "weighted_sum" and not MODES["view"].needs_epw
    assert canonical_mode_name("Views") == "view"


@pytest.mark.parametrize("regions, word", [
    (None, "view_regions"),                                                         # the mode needs at least one
    ([], "view_regions"),
    ([{"name": "Two", "outline": [[0, 0], [10, 0]]}], "three"),                     # at least three corners
    ([{"name": "High", "outline": [[0, 0], [10, 0], [10, 95]]}], "altitude"),       # within -90 to 90
    ([{"name": "Bow", "outline": [[0, 0], [10, 5], [10, 0], [0, 5]]}], "cross"),    # an outline that crosses itself
    ([dict(SEA, starts_at_m=0)], "starts_at_m"),
    ([{"name": "Far", "outline": [[0, 0], [float("inf"), 0], [10, 5]]}], "not a finite number"),   # was OverflowError
    ([{"name": "Lost", "outline": [[0, 0], [float("nan"), 0], [10, 5]]}], "not a finite number"),
    ([{"name": "Up", "outline": [[0, 0], [10, float("nan")], [10, 5]]}], "not a finite number"),
])
def test_bad_regions_are_refused_by_name(base, regions, word):
    with pytest.raises(ConfigError, match=word):
        build_config({**base, "view_regions": regions})


def test_regions_in_another_mode_only_warn(base):
    with pytest.warns(UrbanSolarCarverWarning, match="does not use: view_regions"):
        config = build_config({**base, "mode": "daylight", "view_regions": [SEA]})
    assert config.mode == "daylight"


def test_an_explicit_view_kept_that_nothing_reads_warns(base):
    with pytest.warns(UrbanSolarCarverWarning, match="view_kept"):
        build_config({**base, "view_regions": [SEA], "threshold": "carve_fraction", "view_kept": 0.6})


def test_a_view_kept_value_beside_another_view_kept_warns(base):
    with pytest.warns(UrbanSolarCarverWarning, match="disagree"):
        build_config({**base, "view_regions": [SEA], "threshold": {"method": "view_kept", "value": 0.6}, "view_kept": 0.4})
