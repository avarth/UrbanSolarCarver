import pytest
from urbansolarcarver.errors import ConfigError, UrbanSolarCarverWarning
from urbansolarcarver.load_config import build_config
from urbansolarcarver.mode_registry import MODES, canonical_mode_name
from urbansolarcarver.pydantic_schemas import ThresholdSpec, resolve_threshold
from urbansolarcarver.stage_settings import PreprocessingSettings, ThresholdingSettings, stages_to_rerun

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


def _thresholding_settings(base, **values):
    """The thresholding settings of a view config on the plot scene with *values*."""
    return ThresholdingSettings.from_config(build_config({**base, "view_regions": [SEA], **values}))


def test_view_mode_defaults_to_views_from_a_height():
    assert resolve_threshold("view", None, 0.5) == ThresholdSpec(method="view_from_height", value=0.0)


def test_view_from_height_takes_its_value_from_the_setting():
    spec = resolve_threshold("view", ThresholdSpec(method="view_from_height"), 0.5, 0.75, 12.0)
    assert spec.value == 12.0
    assert resolve_threshold("view", None, 0.5, 0.75, 6.0).value == 6.0
    assert resolve_threshold("view", ThresholdSpec(method="view_from_height", value=3.0), 0.5, 0.75, 6.0).value == 3.0


def test_view_kept_is_still_a_method_of_the_view_mode():
    assert resolve_threshold("view", ThresholdSpec(method="view_kept"), 0.5, 0.9).value == 0.9


def test_view_from_height_is_refused_in_other_modes():
    with pytest.raises(ValueError, match="only for the view mode"):
        resolve_threshold("daylight", ThresholdSpec(method="view_from_height", value=3.0), 0.5)


def test_a_negative_height_is_refused():
    with pytest.raises(ValueError):
        ThresholdSpec(method="view_from_height", value=-1.0)


def test_the_shorthand_names_the_height_rule(base):
    config = build_config({**base, "view_regions": [SEA], "threshold": "view_from_height", "view_from_height_m": 4.0})
    assert config.resolved_threshold() == ThresholdSpec(method="view_from_height", value=4.0)


def test_no_slope_limit_and_no_smoothing_by_default_under_the_height_rule(base):
    values = _thresholding_settings(base).effective_values("view", 1.0)
    assert values["max_slope_deg"] is None and values["score_smoothing_m"] == 0.0
    # A smoothing radius the user sets does not apply either: a blur of heights means nothing. It says so.
    with pytest.warns(UrbanSolarCarverWarning, match="score_smoothing=2.0 is unused"):
        settings = _thresholding_settings(base, score_smoothing=2.0)
    assert settings.effective_values("view", 1.0)["score_smoothing_m"] == 0.0


def test_a_slope_limit_the_user_sets_applies_under_the_height_rule(base):
    assert _thresholding_settings(base, max_slope_deg=60.0).effective_values("view", 1.0)["max_slope_deg"] == 60.0


def test_no_slope_limit_by_default_under_the_share_rule_and_the_smoothing_of_the_weighted_modes(base):
    values = _thresholding_settings(base, threshold="view_kept").effective_values("view", 1.0)
    assert values["max_slope_deg"] is None and values["score_smoothing_m"] == pytest.approx(1.1)


@pytest.mark.parametrize("threshold", ["view_from_height", "view_kept", "carve_fraction", "headtail", 0.5])
def test_a_slope_limit_the_user_sets_applies_under_every_rule_of_a_view_criterion(base, threshold):
    settings = _thresholding_settings(base, threshold=threshold, max_slope_deg=60.0)
    assert settings.effective_values("view", 1.0)["max_slope_deg"] == 60.0
    assert _thresholding_settings(base, threshold=threshold).effective_values("view", 1.0)["max_slope_deg"] is None
    assert _thresholding_settings(base, threshold=threshold, max_slope_deg=90.0).effective_values(
        "view", 1.0)["max_slope_deg"] is None


def test_another_weighted_mode_keeps_its_slope_limit_by_default(base):
    assert _thresholding_settings(base).effective_values("daylight", 1.0)["max_slope_deg"] == 75.0


def test_an_explicit_height_that_nothing_reads_warns(base):
    with pytest.warns(UrbanSolarCarverWarning, match="view_from_height_m"):
        build_config({**base, "view_regions": [SEA], "threshold": "view_kept", "view_from_height_m": 6.0})


def test_an_explicit_view_kept_under_the_height_rule_warns(base):
    with pytest.warns(UrbanSolarCarverWarning, match="view_kept=0.6 is unused"):
        build_config({**base, "view_regions": [SEA], "view_kept": 0.6})


def _issue_codes(config_values):
    """The codes of the issues building *config_values* reports."""
    from urbansolarcarver.run_context import RunContext, run_context
    with run_context(RunContext()) as context:
        build_config(config_values)
    return [issue.code for issue in context.issues]


def test_score_smoothing_under_the_height_rule_is_unused_and_says_so(base):
    codes = _issue_codes({**base, "view_regions": [SEA], "score_smoothing": 1.5})
    assert codes.count("score_smoothing_unused") == 1


@pytest.mark.parametrize("values", [
    {"score_smoothing": 0.0},                                 # off: nothing to ignore
    {},                                                       # unset
    {"threshold": "view_kept", "score_smoothing": 1.5},       # the share rule smooths
])
def test_score_smoothing_is_not_said_unused_where_it_applies_or_is_off(base, values):
    assert "score_smoothing_unused" not in _issue_codes({**base, "view_regions": [SEA], **values})


LEFT, RIGHT = [[10, 0], [20, 0], [20, 10], [10, 10]], [[20, 0], [30, 0], [30, 10], [20, 10]]


def _view_config(base, region):
    return build_config({**base, "view_regions": [region]})


def test_name_colour_and_the_spelling_of_one_outline_do_not_ask_for_a_rerun(base):
    recorded = _view_config(base, {"name": "Sea", "outline": LEFT, "colour": "#1D9E75"})
    current = _view_config(base, {"name": "Water", "outlines": [LEFT], "colour": "#000000"})
    assert stages_to_rerun(recorded, current, {"exporting", "massing"}) == []


def test_a_changed_outline_asks_for_preprocessing_again(base):
    recorded = _view_config(base, {"name": "Sea", "outlines": [LEFT]})
    current = _view_config(base, {"name": "Sea", "outlines": [LEFT, RIGHT]})
    assert stages_to_rerun(recorded, current, {"exporting"})[0] == "preprocessing"


# ---- View targets: surfaces given as geometry, in place of the regions ----

def _target(name="Church", path="church.ply"):
    return {"name": name, "path": path}


def test_a_config_with_targets_validates_and_keeps_them(base, tmp_path):
    config = build_config({**base, "view_targets": [_target(path=str(tmp_path / "church.ply"))]})
    assert config.view_targets[0].name == "Church" and config.view_regions is None
    assert str(config.view_targets[0].path) == str(tmp_path / "church.ply")


@pytest.mark.parametrize("values", [
    {"view_regions": [SEA], "view_targets": [_target()]},              # both
    {},                                                                # neither
    {"view_targets": []},                                              # an empty list is neither
    {"view_targets": [_target(), _target(path="other.ply")]},          # two targets of one name
])
def test_targets_beside_regions_none_or_a_name_twice_are_refused_naming_view_targets(base, values):
    with pytest.raises(ConfigError, match="view_targets"):
        build_config({**base, **values})


def test_a_target_without_a_name_is_refused(base):
    with pytest.raises(ConfigError, match="name"):
        build_config({**base, "view_targets": [_target(name="")]})


def test_a_relative_target_path_is_resolved_against_the_config_folder(base, tmp_path):
    config = build_config({**base, "view_targets": [_target(path="church.ply")]}, base_folder=tmp_path)
    assert str(config.view_targets[0].path) == str(tmp_path / "church.ply")


def test_the_config_snapshot_of_targets_is_plain_text():
    """The snapshot of a config is written with json.dump: a target's path is a string there."""
    from urbansolarcarver.pydantic_schemas import ViewTarget
    assert ViewTarget(name="Church", path="church.ply").model_dump() == {"name": "Church", "path": "church.ply"}


def test_a_target_name_and_rays_per_patch_do_not_ask_for_a_rerun(base):
    recorded = build_config({**base, "view_targets": [_target("Church")], "rays_per_patch": 4})
    current = build_config({**base, "view_targets": [_target("Old church")], "rays_per_patch": 16})
    assert stages_to_rerun(recorded, current, {"exporting", "massing"}) == []
    assert (PreprocessingSettings.from_config(recorded).effective_values()
            == PreprocessingSettings.from_config(current).effective_values())


def test_another_target_file_asks_for_preprocessing_again(base):
    recorded = build_config({**base, "view_targets": [_target(path="church.ply")]})
    current = build_config({**base, "view_targets": [_target(path="tower.ply")]})
    assert stages_to_rerun(recorded, current, {"exporting"})[0] == "preprocessing"


def test_the_example_config_of_view_targets_validates(base, tmp_path):
    """configs/config_view_targets.yaml, with its three placeholder paths replaced."""
    import pathlib
    import yaml
    text = (pathlib.Path(__file__).resolve().parents[1] / "configs" / "config_view_targets.yaml").read_text(encoding="utf-8")
    values = yaml.safe_load(text)
    values.update(max_volume_path=base["max_volume_path"], test_surface_path=base["test_surface_path"], out_dir=base["out_dir"])
    values["view_targets"] = [dict(values["view_targets"][0], path=str(tmp_path / "church.ply"))]
    config = build_config(values)
    assert config.mode == "view" and config.view_regions is None
    assert [target.name for target in config.view_targets] == ["Church"]
