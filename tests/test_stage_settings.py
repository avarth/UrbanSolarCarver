"""The per-stage settings models: every config field in exactly one, and stages_to_rerun."""
import pytest

from _stage_scene import CUBE_CUTOFF, daylight_cube_config
from urbansolarcarver.settings.pydantic_schemas import UserConfig
from urbansolarcarver.settings.stage_settings import (
    ExportingSettings, MassingSettings, PreprocessingSettings,
    RunOptions, ThresholdingSettings, applied_smoothing_radius_m, stages_to_rerun,
)


def test_every_config_field_belongs_to_exactly_one_settings_model_but_the_mesh_format():
    models = (PreprocessingSettings, ThresholdingSettings, ExportingSettings, MassingSettings, RunOptions)
    owners = {}
    for model in models:
        for name in model.model_fields:
            owners.setdefault(name, []).append(model.__name__)
    assert set(owners) == set(UserConfig.model_fields)
    # Exporting and massing both write a mesh in the chosen format.
    assert owners.pop("final_mesh_format") == ["ExportingSettings", "MassingSettings"]
    assert all(len(v) == 1 for v in owners.values())


def test_unset_and_explicit_defaults_compare_equal(tmp_path):
    a = daylight_cube_config(tmp_path)                       # max_slope_deg None, weighted mode
    b = daylight_cube_config(tmp_path, max_slope_deg=75.0, score_smoothing=1.1)
    assert stages_to_rerun(a, b, {"exporting"}) == []


def test_a_massing_setting_reruns_massing_only(tmp_path):
    a = daylight_cube_config(tmp_path)
    assert stages_to_rerun(a, daylight_cube_config(tmp_path, plate_tolerance=0.3),
                           {"exporting", "massing"}) == ["massing"]


def test_a_mesh_format_change_reruns_exporting_and_massing_only(tmp_path):
    a = daylight_cube_config(tmp_path)
    b = daylight_cube_config(tmp_path, final_mesh_format="glb")
    assert stages_to_rerun(a, b, {"exporting", "massing"}) == ["exporting", "massing"]
    assert stages_to_rerun(a, b, {"massing"}) == ["massing"]


def test_a_threshold_change_reruns_thresholding_and_the_produced_leaves(tmp_path):
    a = daylight_cube_config(tmp_path)
    assert stages_to_rerun(a, daylight_cube_config(tmp_path, threshold=CUBE_CUTOFF / 2),
                           {"exporting"}) == ["thresholding", "exporting"]


def test_a_preprocessing_change_reruns_everything_produced(tmp_path):
    a = daylight_cube_config(tmp_path)
    b = daylight_cube_config(tmp_path, voxel_size=2.0)
    assert stages_to_rerun(a, b, {"exporting", "massing"}) == [
        "preprocessing", "thresholding", "exporting", "massing"]


def test_producing_an_early_stage_stops_the_list_there(tmp_path):
    a = daylight_cube_config(tmp_path)
    b = daylight_cube_config(tmp_path, voxel_size=2.0)
    assert stages_to_rerun(a, b, {"preprocessing"}) == ["preprocessing"]
    assert stages_to_rerun(a, b, {"thresholding"}) == ["preprocessing", "thresholding"]
    c = daylight_cube_config(tmp_path, threshold=CUBE_CUTOFF / 2)
    assert stages_to_rerun(a, c, {"preprocessing"}) == []


def test_a_field_the_mode_does_not_read_reruns_nothing(tmp_path):
    a = daylight_cube_config(tmp_path)
    with pytest.warns(UserWarning):                      # settings_unused_by_mode
        b = daylight_cube_config(tmp_path, bliss_k=1.5)
    assert stages_to_rerun(a, b, {"exporting"}) == []


def test_run_options_never_cause_a_rerun(tmp_path):
    a = daylight_cube_config(tmp_path)
    assert stages_to_rerun(a, daylight_cube_config(tmp_path, ray_batch_size=1000, max_study_points=1000, diagnostics=True),
                           {"exporting"}) == []


def test_no_previous_config_runs_everything_needed(tmp_path):
    assert stages_to_rerun(None, daylight_cube_config(tmp_path), {"massing"}) == [
        "preprocessing", "thresholding", "massing"]


def test_smooth_iters_is_ignored_without_smoothing(tmp_path):
    a = daylight_cube_config(tmp_path)
    assert stages_to_rerun(a, daylight_cube_config(tmp_path, smooth_iters=4), {"exporting"}) == []
    with_smoothing = daylight_cube_config(tmp_path, apply_smoothing=True)
    assert stages_to_rerun(with_smoothing, daylight_cube_config(
        tmp_path, apply_smoothing=True, smooth_iters=4), {"exporting"}) == ["exporting"]


def test_an_unknown_produce_stage_is_a_value_error(tmp_path):
    with pytest.raises(ValueError, match="nonsense"):
        stages_to_rerun(None, daylight_cube_config(tmp_path), {"nonsense"})


def test_thresholding_effective_values_are_resolved(tmp_path):
    config = daylight_cube_config(tmp_path, threshold=None, performance_readout=True)
    values = ThresholdingSettings.from_config(config).effective_values("daylight", 1.0)
    assert values == {
        "threshold": {"method": "performance_kept", "value": 0.7},
        "score_smoothing_m": 1.1,
        "max_slope_deg": 75.0,
        "carve_above": True,
        "carve_above_min_consecutive": 1,
    }


def test_preprocessing_effective_values_leave_out_unread_mode_fields(tmp_path):
    with pytest.warns(UserWarning):
        config = daylight_cube_config(tmp_path, bliss_k=1.5)
    values = PreprocessingSettings.from_config(config).effective_values()
    assert "bliss_k" not in values and "epw_path" not in values
    assert values["mode"] == "daylight" and values["voxel_size"] == 1.0
    assert values["performance_readout"] is False


@pytest.mark.filterwarnings("ignore:Mode 'radiative_cooling' is experimental")
def test_the_performance_readout_reruns_preprocessing_only_in_the_modes_that_write_its_measure(tmp_path):
    from _epw import BUNDLED_EPW
    period = dict(epw_path=str(BUNDLED_EPW), start_month=1, start_day=1, start_hour=8, end_month=1, end_day=1, end_hour=16)
    region = dict(name="Sky", outline=[[0, 20], [90, 20], [90, 60], [0, 60]])
    modes = {"daylight": {}, "radiative_cooling": {}, "irradiance": period, "benefit": period, "time-based": period,
             "tilted_plane": dict(tilted_plane_angle_deg=45.0), "view": dict(view_regions=[region])}
    reruns = {mode for mode, settings in modes.items() if stages_to_rerun(
        daylight_cube_config(tmp_path, mode=mode, **settings),
        daylight_cube_config(tmp_path, mode=mode, performance_readout=True, **settings), {"preprocessing"})}
    assert reruns == {"daylight", "radiative_cooling", "irradiance", "benefit"}


@pytest.mark.parametrize("kind, voxel_size, smoothing, expected", [
    ("violation_count", 1.0, None, 0.0),
    ("violation_count", 1.0, 2.0, 0.0),
    ("weighted_sum", 1.0, None, 1.1),
    ("weighted_sum", 2.0, None, 2.2),
    ("weighted_sum", 1.0, 0.0, 0.0),
    ("weighted_sum", 1.0, 3.0, 3.0),
    ("weighted_sum", 1.0, 0.1, 0.5),      # clipped up to 0.5 voxel
    ("weighted_sum", 0.5, 10.0, 4.0),     # clipped down to 8 voxels
    ("weighted_sum", 0.0, 1.0, 0.0),      # no voxel size: nothing applies
])
def test_applied_smoothing_radius(kind, voxel_size, smoothing, expected):
    assert applied_smoothing_radius_m(kind, voxel_size, smoothing) == pytest.approx(expected)


def test_stages_needed_for_lists_the_path_in_pipeline_order():
    from urbansolarcarver.settings.stage_settings import stages_needed_for
    assert stages_needed_for(["preprocessing"]) == ["preprocessing"]
    assert stages_needed_for(("massing",)) == ["preprocessing", "thresholding", "massing"]
    assert stages_needed_for({"massing", "exporting"}) == ["preprocessing", "thresholding", "exporting", "massing"]
    assert stages_needed_for(stage for stage in ["exporting"]) == [
        "preprocessing", "thresholding", "exporting"]


def test_stages_needed_for_refuses_an_unknown_stage():
    from urbansolarcarver.settings.stage_settings import stages_needed_for
    with pytest.raises(ValueError, match="rendering"):
        stages_needed_for(["exporting", "rendering"])


def test_no_module_but_stage_settings_reads_the_private_stage_table():
    from pathlib import Path
    import urbansolarcarver
    package = Path(urbansolarcarver.__file__).parent
    readers = [path.name for path in package.rglob("*.py")
               if path.name != "stage_settings.py"
               and "_STAGES_NEEDED_BY" in path.read_text(encoding="utf-8")]
    assert readers == []


@pytest.mark.parametrize("kind, voxel_size, smoothing, expected", [
    ("violation_count", 1.0, 2.0, 0.0),
    ("weighted_sum", 2.0, None, 2.2),
    ("weighted_sum", 1.0, 0.0, 0.0),
    ("weighted_sum", 1.0, 0.1, 0.1),      # the request, before any clipping
    ("weighted_sum", 0.5, 10.0, 10.0),
    ("weighted_sum", 0.0, 1.0, 0.0),
])
def test_requested_smoothing_radius_is_the_radius_before_clipping(kind, voxel_size, smoothing, expected):
    from urbansolarcarver.settings.stage_settings import requested_smoothing_radius_m
    assert requested_smoothing_radius_m(kind, voxel_size, smoothing) == pytest.approx(expected)


def test_an_unset_grid_step_samples_at_half_the_voxel_size(tmp_path):
    unset = daylight_cube_config(tmp_path, grid_step=None, voxel_size=2.0)
    assert unset.grid_step is None
    assert PreprocessingSettings.from_config(unset).grid_step == 1.0
    explicit = daylight_cube_config(tmp_path, grid_step=0.5, voxel_size=2.0)
    assert PreprocessingSettings.from_config(explicit).grid_step == 0.5


def test_the_effective_grid_step_decides_a_rerun(tmp_path):
    unset = daylight_cube_config(tmp_path, grid_step=None)                   # voxel_size 1: samples every 0.5 m
    assert stages_to_rerun(daylight_cube_config(tmp_path, grid_step=0.5), unset, {"preprocessing"}) == []
    assert stages_to_rerun(daylight_cube_config(tmp_path, grid_step=1.0), unset, {"preprocessing"}) == ["preprocessing"]
    # A voxel size change moves the unset spacing with it, and reruns preprocessing anyway.
    assert stages_to_rerun(unset, daylight_cube_config(tmp_path, grid_step=None, voxel_size=2.0), {"preprocessing"}) == ["preprocessing"]


def test_time_basis_reruns_time_based_preprocessing(tmp_path):
    from _epw import BUNDLED_EPW
    period = dict(mode="time-based", epw_path=str(BUNDLED_EPW), start_month=12, start_day=21, start_hour=10,
                  end_month=12, end_day=21, end_hour=14)
    standard = daylight_cube_config(tmp_path, **period)
    assert stages_to_rerun(standard, daylight_cube_config(tmp_path, time_basis="standard", **period),
                           {"exporting"}) == []
    assert stages_to_rerun(standard, daylight_cube_config(tmp_path, time_basis="solar", **period),
                           {"preprocessing"}) == ["preprocessing"]


def test_context_blocks_rays_reruns_preprocessing_only_when_it_has_an_effect(tmp_path):
    """The switch matters with context or terrain in a mode that traces rays to the sky: elsewhere it reruns nothing."""
    without = daylight_cube_config(tmp_path)
    assert without.context_blocks_rays is True
    assert stages_to_rerun(without, daylight_cube_config(tmp_path, context_blocks_rays=False), {"exporting"}) == []
    context = str(tmp_path / "ctx.ply")
    on = daylight_cube_config(tmp_path, context_path=context)
    off = daylight_cube_config(tmp_path, context_path=context, context_blocks_rays=False)
    assert stages_to_rerun(on, off, {"exporting"}) == ["preprocessing", "thresholding", "exporting"]
    terrain_on = daylight_cube_config(tmp_path, terrain_path=context)
    terrain_off = daylight_cube_config(tmp_path, terrain_path=context, context_blocks_rays=False)
    assert stages_to_rerun(terrain_on, terrain_off, {"exporting"}) == ["preprocessing", "thresholding", "exporting"]
    angle = dict(mode="tilted_plane", tilted_plane_angle_deg=45.0, context_path=context)
    assert stages_to_rerun(daylight_cube_config(tmp_path, **angle),
                           daylight_cube_config(tmp_path, **angle, context_blocks_rays=False), {"exporting"}) == []
