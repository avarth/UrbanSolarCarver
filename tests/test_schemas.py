"""Validation tests for the Pydantic config schema and load_config overrides and relative paths. The voxel grid
resolution cap is tested in test_voxelization.py."""
import re

import pytest
from pydantic import ValidationError

from urbansolarcarver.errors import ConfigError
from urbansolarcarver.load_config import build_config
from urbansolarcarver.mode_registry import MODES
from urbansolarcarver.pydantic_schemas import ThresholdSpec, threshold_reads_carve_fraction
from urbansolarcarver.run_context import RunContext, run_context


def _make_config(**overrides):
    """Build a minimal valid UserConfig dict, then apply overrides."""
    from urbansolarcarver.pydantic_schemas import UserConfig
    base = {
        "max_volume_path": "dummy.ply",
        "test_surface_path": "dummy_srf.ply",
        "out_dir": "out",
        "mode": "tilted_plane",
        "voxel_size": 2.0,
        "grid_step": 2.0,
        "ray_length": 50.0,
        "device": "cpu",
    }
    base.update(overrides)
    if base["mode"] == "tilted_plane":
        base.setdefault("tilted_plane_angle_deg", 45.0)
    return UserConfig(**base)


class TestVoxelSizeBounds:
    def test_voxel_size_too_small(self):
        with pytest.raises(ValidationError, match="voxel_size"):
            _make_config(voxel_size=0.005)

    def test_voxel_size_too_large(self):
        with pytest.raises(ValidationError, match="voxel_size"):
            _make_config(voxel_size=150.0)

    def test_voxel_size_at_lower_bound(self):
        cfg = _make_config(voxel_size=0.01, grid_step=0.01)
        assert cfg.voxel_size == 0.01

    def test_voxel_size_at_upper_bound(self):
        cfg = _make_config(voxel_size=100.0)
        assert cfg.voxel_size == 100.0


class TestModeRequirements:
    def test_irradiance_requires_epw(self):
        with pytest.raises(ValidationError, match="epw_path"):
            _make_config(mode="irradiance", epw_path=None,
                         start_month=1, start_day=1, start_hour=8,
                         end_month=1, end_day=1, end_hour=16)

    def test_benefit_requires_epw(self):
        with pytest.raises(ValidationError, match="epw_path"):
            _make_config(mode="benefit", epw_path=None,
                         start_month=1, start_day=1, start_hour=8,
                         end_month=1, end_day=1, end_hour=16)

    def test_tilted_plane_requires_angle(self):
        with pytest.raises(ValidationError, match="tilted_plane"):
            _make_config(mode="tilted_plane", tilted_plane_angle_deg=None)

    def test_time_based_requires_analysis_period(self):
        with pytest.raises(ValidationError, match="analysis period"):
            _make_config(mode="time-based", epw_path="dummy.epw")


class TestGridStepValidation:
    def test_grid_step_exceeds_voxel_size(self):
        with pytest.raises(ValidationError, match="grid_step"):
            _make_config(voxel_size=1.0, grid_step=2.0)

    def test_grid_step_unset_by_default_is_half_the_voxel_size(self):
        """The app does not read this rule from the engine: SAMPLE_SPACING_PER_VOXEL_SIZE = 0.5 is written into
        app/src/settings_form/SettingsStep.tsx, whose line says at what spacing the test surfaces are sampled. A change of the
        factor here must change it there too; this test and the description are what tell."""
        from urbansolarcarver.pydantic_schemas import resolve_grid_step
        cfg = _make_config(voxel_size=0.5, grid_step=None)
        assert cfg.grid_step is None
        assert resolve_grid_step(cfg.grid_step, cfg.voxel_size) == 0.25
        assert resolve_grid_step(None, 1.0) == 0.5
        assert resolve_grid_step(None, 0.25) == 0.125
        assert resolve_grid_step(0.3, 1.0) == 0.3
        from urbansolarcarver.pydantic_schemas import UserConfig
        assert UserConfig.model_fields["grid_step"].default is None
        assert "None (default): half the voxel size." in UserConfig.model_fields["grid_step"].description


class TestSlopeLimit:
    """The settings form shows the automatic slope limit by reading the number from the max_slope_deg description that GET schema
    sends (AUTOMATIC_SLOPE_LIMIT_IN_DESCRIPTION in app/src/settings_form/SettingField.tsx, the same pattern as below), and
    decides by the mode's score kind (GET modes) whether that number or "off" applies. These tests check that the description
    says what resolve_max_slope_deg does, for every mode the service lists."""

    # SettingField.tsx: AUTOMATIC_SLOPE_LIMIT_IN_DESCRIPTION. The parenthesised list after it names the weighted modes.
    AUTOMATIC_LIMIT = r"None \(default\): (\d+(?:\.\d+)?) for the weighted modes"

    @staticmethod
    def _description():
        from urbansolarcarver.pydantic_schemas import UserConfig
        return UserConfig.model_json_schema()["properties"]["max_slope_deg"]["description"]

    @pytest.mark.parametrize("mode", sorted(MODES))
    def test_an_unset_slope_limit_is_the_number_the_description_gives_in_the_weighted_modes_and_off_in_the_others(self, mode):
        from urbansolarcarver.pydantic_schemas import resolve_max_slope_deg
        found = re.search(self.AUTOMATIC_LIMIT, self._description())
        assert found, "the app's pattern no longer finds the automatic slope limit in the description"
        expected = float(found[1]) if MODES[mode].score_kind == "weighted_sum" and mode != "view" else None
        assert resolve_max_slope_deg(mode, None) == expected

    def test_the_description_names_exactly_the_weighted_modes_but_view(self):
        named = re.search(self.AUTOMATIC_LIMIT + r" \(([^)]*)\)", self._description())
        assert named
        assert {name.strip() for name in named[2].split(",")} == {
            name for name, spec in MODES.items() if spec.score_kind == "weighted_sum" and name != "view"}

    def test_an_explicit_slope_limit_applies_as_given_and_90_switches_it_off(self):
        from urbansolarcarver.pydantic_schemas import resolve_max_slope_deg
        for mode in MODES:
            assert resolve_max_slope_deg(mode, 30.0) == 30.0, mode
            assert resolve_max_slope_deg(mode, 90.0) is None, mode


class TestDateValidation:
    """Date field bounds and cross-field validation."""

    def test_month_zero_rejected(self):
        with pytest.raises(ValidationError):
            _make_config(mode="time-based", epw_path="dummy.epw",
                         start_month=0, start_day=1, start_hour=8,
                         end_month=1, end_day=1, end_hour=16)

    def test_month_13_rejected(self):
        with pytest.raises(ValidationError):
            _make_config(mode="time-based", epw_path="dummy.epw",
                         start_month=13, start_day=1, start_hour=8,
                         end_month=1, end_day=1, end_hour=16)

    def test_day_zero_rejected(self):
        with pytest.raises(ValidationError):
            _make_config(mode="time-based", epw_path="dummy.epw",
                         start_month=1, start_day=0, start_hour=8,
                         end_month=1, end_day=1, end_hour=16)

    def test_day_32_rejected(self):
        with pytest.raises(ValidationError):
            _make_config(mode="time-based", epw_path="dummy.epw",
                         start_month=1, start_day=32, start_hour=8,
                         end_month=1, end_day=1, end_hour=16)

    def test_hour_negative_rejected(self):
        with pytest.raises(ValidationError):
            _make_config(mode="time-based", epw_path="dummy.epw",
                         start_month=1, start_day=1, start_hour=-1,
                         end_month=1, end_day=1, end_hour=16)

    def test_hour_24_rejected(self):
        with pytest.raises(ValidationError):
            _make_config(mode="time-based", epw_path="dummy.epw",
                         start_month=1, start_day=1, start_hour=24,
                         end_month=1, end_day=1, end_hour=16)

    def test_feb_31_rejected(self):
        """February 31 should be rejected as an invalid calendar date."""
        with pytest.raises(ValidationError, match="invalid for month 2"):
            _make_config(mode="time-based", epw_path="dummy.epw",
                         start_month=2, start_day=31, start_hour=8,
                         end_month=3, end_day=1, end_hour=16)


class TestCarveFractionBounds:
    def test_zero_valid(self):
        cfg = _make_config(carve_fraction=0.0)
        assert cfg.carve_fraction == 0.0

    def test_one_valid(self):
        cfg = _make_config(carve_fraction=1.0)
        assert cfg.carve_fraction == 1.0

    def test_above_one_rejected(self):
        with pytest.raises(ValidationError):
            _make_config(carve_fraction=1.1)

    def test_negative_rejected(self):
        with pytest.raises(ValidationError):
            _make_config(carve_fraction=-0.1)


class TestThresholdValidation:
    def _benefit_base(self, **kw):
        """Use benefit mode (accepts all threshold types) for threshold tests."""
        return _make_config(
            mode="benefit", epw_path="dummy.epw",
            start_month=1, start_day=1, start_hour=8,
            end_month=1, end_day=1, end_hour=16,
            tilted_plane_angle_deg=None,
            **kw,
        )

    def test_string_shorthand_normalized(self):
        cfg = self._benefit_base(threshold="headtail")
        assert cfg.threshold.method == "headtail"
        assert cfg.threshold.value is None

    @pytest.mark.parametrize("method", ["bogus", "otsu"])     # otsu: a known method name the carver does not offer
    def test_invalid_string_rejected(self, method):
        with pytest.raises(ValidationError):
            self._benefit_base(threshold=method)

    def test_numeric_shorthand_becomes_cutoff(self):
        cfg = self._benefit_base(threshold=0.5)
        assert cfg.threshold.method == "cutoff"
        assert cfg.threshold.value == 0.5

    def test_none_resolves_to_mode_default(self):
        """Unset threshold resolves to performance_kept for weighted modes,
        picking up the performance_kept key as its value; the stored field
        stays unset."""
        cfg = self._benefit_base(threshold=None, performance_kept=0.6)
        assert cfg.threshold is None
        assert cfg.resolved_threshold().method == "performance_kept"
        assert cfg.resolved_threshold().value == 0.6

    def test_canonical_mapping_accepted(self):
        cfg = self._benefit_base(threshold={"method": "carve_fraction", "value": 0.4})
        assert cfg.threshold.method == "carve_fraction"
        assert cfg.threshold.value == 0.4

    def test_carve_fraction_shorthand_fills_value(self):
        cfg = self._benefit_base(threshold="carve_fraction", carve_fraction=0.3)
        assert cfg.threshold.method == "carve_fraction"
        assert cfg.threshold.value is None
        assert cfg.resolved_threshold().value == 0.3

    def test_headtail_with_value_rejected(self):
        with pytest.raises(ValidationError):
            self._benefit_base(threshold={"method": "headtail", "value": 0.5})

    def test_cutoff_requires_value(self):
        with pytest.raises(ValidationError):
            self._benefit_base(threshold={"method": "cutoff"})

    def test_bool_threshold_rejected(self):
        with pytest.raises(ValidationError):
            self._benefit_base(threshold=True)

    def test_numeric_placeholder_rejected(self):
        with pytest.raises(ValidationError):
            self._benefit_base(threshold="numeric")

    def _timebased_base(self, **kw):
        return _make_config(
            mode="time-based", epw_path="dummy.epw",
            start_month=1, start_day=1, start_hour=8,
            end_month=1, end_day=1, end_hour=16,
            tilted_plane_angle_deg=None,
            **kw,
        )

    def test_violation_mode_default_is_strict_cutoff(self):
        cfg = self._timebased_base(threshold=None)
        assert cfg.resolved_threshold().method == "cutoff"
        assert cfg.resolved_threshold().value == 0.0

    def test_violation_mode_rejects_strategy(self):
        with pytest.raises(ValidationError):
            self._timebased_base(threshold="carve_fraction")

    def test_tilted_plane_rejects_string_threshold(self):
        with pytest.raises(ValidationError):
            _make_config(threshold="headtail")

    def test_tilted_plane_rejects_nonzero_numeric(self):
        with pytest.raises(ValidationError):
            _make_config(threshold=0.5)

    def test_tilted_plane_accepts_zero(self):
        cfg = _make_config(threshold=0)
        assert cfg.threshold.method == "cutoff"
        assert cfg.threshold.value == 0.0


class TestThresholdRoundTrip:
    """A dumped config (config_snapshot.json, or one a client keeps) loads
    back with the same meaning: defaults stay unset, so a later change of
    performance_kept or mode applies."""

    _PERIOD = dict(epw_path="dummy.epw", start_month=1, start_day=1, start_hour=8,
                   end_month=1, end_day=1, end_hour=16)

    def _reload(self, cfg, **changes):
        from urbansolarcarver.pydantic_schemas import UserConfig
        import warnings
        dumped = cfg.model_dump()
        dumped.update(changes)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # dumps set every mode-specific field
            return UserConfig(**dumped)

    def test_a_dumped_config_follows_a_later_performance_kept(self):
        cfg = _make_config(mode="benefit", **self._PERIOD)
        reloaded = self._reload(cfg, performance_kept=0.2)
        assert reloaded.resolved_threshold().value == 0.2

    def test_a_dumped_weighted_config_switches_to_time_based(self):
        cfg = _make_config(mode="benefit", **self._PERIOD)
        reloaded = self._reload(cfg, mode="time-based")
        assert reloaded.resolved_threshold().method == "cutoff"
        assert reloaded.resolved_threshold().value == 0.0


class TestUnusedCarveFraction:
    """carve_fraction set explicitly where the threshold method or the mode
    does not read it gives a warning."""

    _PERIOD = TestThresholdRoundTrip._PERIOD

    def test_headtail_warns(self):
        from urbansolarcarver.pydantic_schemas import UrbanSolarCarverWarning
        with pytest.warns(UrbanSolarCarverWarning, match="carve_fraction"):
            _make_config(mode="benefit", threshold="headtail", carve_fraction=0.5, **self._PERIOD)

    def test_numeric_cutoff_warns(self):
        from urbansolarcarver.pydantic_schemas import UrbanSolarCarverWarning
        with pytest.warns(UrbanSolarCarverWarning, match="carve_fraction"):
            _make_config(mode="benefit", threshold=2.0, carve_fraction=0.5, **self._PERIOD)

    def test_time_based_warns(self):
        from urbansolarcarver.pydantic_schemas import UrbanSolarCarverWarning
        with pytest.warns(UrbanSolarCarverWarning, match="carve_fraction"):
            _make_config(mode="time-based", carve_fraction=0.5, **self._PERIOD)

    def test_used_value_does_not_warn(self):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            _make_config(mode="benefit", threshold="carve_fraction", carve_fraction=0.5, **self._PERIOD)

    def test_an_unset_threshold_warns(self):
        from urbansolarcarver.pydantic_schemas import UrbanSolarCarverWarning
        with pytest.warns(UrbanSolarCarverWarning, match="carve_fraction=0.5 is unused.*performance_kept=0.7"):
            _make_config(mode="benefit", carve_fraction=0.5, **self._PERIOD)


# --- the performance to keep ---------------------------------------------------------------------------------------

SEA = {"name": "Sea", "outline": [[90, 0], [180, 0], [180, 10], [90, 10]]}


def _config(mode, **values):
    """A config of *mode* with what the mode needs, built as from a config file: a problem is a ConfigError."""
    base = {"max_volume_path": "dummy.ply", "test_surface_path": "dummy_srf.ply", "out_dir": "out", "mode": mode,
            "device": "cpu"}
    if MODES[mode].needs_epw:
        base.update(TestThresholdRoundTrip._PERIOD)
    if mode == "tilted_plane":
        base["tilted_plane_angle_deg"] = 45.0
    if mode == "view":
        base["view_regions"] = [SEA]
    return build_config({**base, **values})


def _issues_of(mode, **values):
    """The issues that building the config reports, as (code, message)."""
    context = RunContext()
    with run_context(context):
        _config(mode, **values)
    return [(issue.code, issue.message) for issue in context.issues]


@pytest.mark.filterwarnings("ignore:Mode 'radiative_cooling' is experimental")
def test_performance_kept_is_the_rule_of_a_weighted_mode_left_unset():
    for mode in ("daylight", "irradiance", "benefit", "radiative_cooling"):
        assert _config(mode).resolved_threshold() == ThresholdSpec(method="performance_kept", value=0.7)
        assert _config(mode, threshold="performance_kept", performance_kept=0.4).resolved_threshold().value == 0.4
    assert _config("daylight", performance_kept=0.85).resolved_threshold().value == 0.85
    assert _config("daylight", performance_kept=1.0).resolved_threshold().value == 1.0


@pytest.mark.parametrize("value", [0.0, 1.01, -0.2])
def test_performance_kept_is_above_0_and_at_most_1(value):
    with pytest.raises(ConfigError, match="performance_kept") as raised:
        _config("daylight", performance_kept=value)
    assert [error.field for error in raised.value.errors] == ["performance_kept"]
    with pytest.raises(ConfigError, match="performance_kept threshold value must be above 0 and at most 1"):
        _config("daylight", threshold={"method": "performance_kept", "value": value})


@pytest.mark.parametrize("mode", ["time-based", "tilted_plane", "view"])
def test_performance_kept_is_for_the_weighted_modes_only(mode):
    with pytest.raises(ConfigError, match=f"'performance_kept'.*mode '{mode}'"):
        _config(mode, threshold="performance_kept")


def test_performance_kept_needs_the_performance_readout():
    message = ("mode 'daylight' carves by the performance to keep (performance_kept), which needs the performance measure. "
               "Switch performance_readout on, or give a numeric threshold (a score cutoff).")
    for threshold in ("performance_kept", None):
        with pytest.raises(ConfigError, match=re.escape(message)):
            _config("daylight", threshold=threshold, performance_readout=False)


@pytest.mark.parametrize("threshold", [0.5, "carve_fraction", "headtail"])
def test_a_rule_that_is_named_needs_no_performance_readout(threshold):
    assert _config("daylight", threshold=threshold, performance_readout=False).threshold is not None


@pytest.mark.parametrize("mode, threshold, applied", [("daylight", 0.5, "cutoff=0.5"), ("time-based", None, "cutoff=0"),
                                                      ("view", None, "view_from_height=0")])
def test_a_performance_kept_the_rule_does_not_read_is_warned_about(mode, threshold, applied):
    assert _issues_of(mode, threshold=threshold, performance_kept=0.6) == [
        ("performance_kept_unused", f"performance_kept=0.6 is unused: mode '{mode}' thresholds with '{applied}'.")]
    assert _issues_of("daylight", performance_kept=0.6) == []


def test_a_performance_kept_that_disagrees_with_the_threshold_is_warned_about():
    threshold = {"method": "performance_kept", "value": 0.8}
    assert _issues_of("daylight", threshold=threshold, performance_kept=0.6) == [
        ("threshold_value_disagrees",
         "threshold value 0.8 and performance_kept=0.6 disagree; using the threshold value 0.8.")]
    assert _issues_of("daylight", threshold=threshold, performance_kept=0.8) == []


@pytest.mark.parametrize("threshold, reads", [(None, False), ("carve_fraction", True), ({"method": "carve_fraction"}, True),
                                              ({"method": "carve_fraction", "value": 0.4}, False), ("performance_kept", False)])
def test_only_the_carve_fraction_rule_reads_a_carve_amount(threshold, reads):
    assert threshold_reads_carve_fraction(threshold) is reads


class TestAnalysisPeriodMapping:
    """analysis_period mapping (ladybug AnalysisPeriod.to_dict() keys)
    expands into the six flat period fields."""

    _PERIOD = {"st_month": 10, "st_day": 15, "st_hour": 7,
               "end_month": 4, "end_day": 15, "end_hour": 19}

    def test_ladybug_keys_expand(self):
        cfg = _make_config(
            mode="benefit", epw_path="dummy.epw",
            tilted_plane_angle_deg=None,
            analysis_period=self._PERIOD,
        )
        assert (cfg.start_month, cfg.start_day, cfg.start_hour) == (10, 15, 7)
        assert (cfg.end_month, cfg.end_day, cfg.end_hour) == (4, 15, 19)

    def test_ladybug_to_dict_extras_tolerated(self):
        """type/timestep/is_leap_year from AnalysisPeriod.to_dict() are ignored."""
        period = dict(self._PERIOD, type="AnalysisPeriod", timestep=1, is_leap_year=False)
        cfg = _make_config(
            mode="benefit", epw_path="dummy.epw",
            tilted_plane_angle_deg=None,
            analysis_period=period,
        )
        assert cfg.start_month == 10

    def test_start_spellings_accepted(self):
        cfg = _make_config(
            mode="benefit", epw_path="dummy.epw",
            tilted_plane_angle_deg=None,
            analysis_period={"start_month": 1, "start_day": 1, "start_hour": 8,
                             "end_month": 12, "end_day": 31, "end_hour": 16},
        )
        assert cfg.start_hour == 8
        assert cfg.end_hour == 16

    def test_unknown_key_rejected(self):
        with pytest.raises(ValidationError, match="analysis_period"):
            _make_config(
                mode="benefit", epw_path="dummy.epw",
                tilted_plane_angle_deg=None,
                analysis_period=dict(self._PERIOD, st_minute=30),
            )

    def test_conflict_with_flat_field_rejected(self):
        with pytest.raises(ValidationError, match="conflicts"):
            _make_config(
                mode="benefit", epw_path="dummy.epw",
                tilted_plane_angle_deg=None,
                start_month=1,
                analysis_period=self._PERIOD,
            )

    def test_matching_flat_field_allowed(self):
        cfg = _make_config(
            mode="benefit", epw_path="dummy.epw",
            tilted_plane_angle_deg=None,
            start_month=10,
            analysis_period=self._PERIOD,
        )
        assert cfg.start_month == 10


class TestDesignConstraintFields:
    def test_edge_taper_default_off(self):
        cfg = _make_config()
        assert cfg.edge_taper == 0.0

    def test_edge_taper_negative_rejected(self):
        with pytest.raises(ValidationError, match="edge_taper"):
            _make_config(edge_taper=-1.0)

    def test_min_sky_elevation_bounds(self):
        cfg = _make_config(min_sky_elevation_deg=30.0)
        assert cfg.min_sky_elevation_deg == 30.0
        with pytest.raises(ValidationError, match="min_sky_elevation_deg"):
            _make_config(min_sky_elevation_deg=90.0)
        with pytest.raises(ValidationError, match="min_sky_elevation_deg"):
            _make_config(min_sky_elevation_deg=-5.0)


class TestTimeBasis:
    """time_basis: standard by default, daylight_saving or solar for
    time-based, refused where the analysis hours select EPW records
    (irradiance, benefit)."""

    _PERIOD = TestThresholdRoundTrip._PERIOD

    def test_default_is_standard(self):
        assert _make_config(mode="time-based", **self._PERIOD).time_basis == "standard"

    @pytest.mark.parametrize("time_basis", ["daylight_saving", "solar"])
    def test_time_based_accepts_the_other_clocks(self, time_basis):
        assert _make_config(mode="time-based", time_basis=time_basis, **self._PERIOD).time_basis == time_basis

    def test_unknown_value_rejected(self):
        with pytest.raises(ValidationError, match="time_basis"):
            _make_config(mode="time-based", time_basis="local", **self._PERIOD)

    @pytest.mark.parametrize("time_basis", ["daylight_saving", "solar"])
    @pytest.mark.parametrize("mode", ["irradiance", "benefit"])
    def test_other_clocks_refused_in_epw_hour_modes(self, mode, time_basis):
        with pytest.raises(ValidationError, match=f"time_basis '{time_basis}' is only valid for mode 'time-based'"):
            _make_config(mode=mode, time_basis=time_basis, **self._PERIOD)

    @pytest.mark.parametrize("mode", ["irradiance", "benefit"])
    def test_standard_is_ignored_with_a_warning_in_epw_hour_modes(self, mode):
        from urbansolarcarver.pydantic_schemas import UrbanSolarCarverWarning
        with pytest.warns(UrbanSolarCarverWarning, match="does not use: time_basis"):
            _make_config(mode=mode, time_basis="standard", **self._PERIOD)

    def test_ignored_with_a_warning_in_a_mode_without_a_period(self):
        from urbansolarcarver.pydantic_schemas import UrbanSolarCarverWarning
        with pytest.warns(UrbanSolarCarverWarning, match="does not use: time_basis"):
            _make_config(mode="daylight", time_basis="solar")


class TestDaylightMode:
    def test_daylight_needs_no_epw_and_no_period(self):
        """Daylight mode uses the CIE overcast sky, so it requires neither an EPW nor analysis period fields."""
        cfg = _make_config(
            mode="daylight",
            tilted_plane_angle_deg=None,
        )
        assert cfg.mode == "daylight"
        assert cfg.epw_path is None and cfg.start_month is None

    def test_daylight_with_period_accepted(self):
        """Daylight with explicit period should also work."""
        cfg = _make_config(
            mode="daylight",
            tilted_plane_angle_deg=None,
            start_month=1, start_day=1, start_hour=8,
            end_month=12, end_day=31, end_hour=17,
        )
        assert cfg.mode == "daylight"


class TestNorthDegAndGroundReflectance:
    def test_north_deg_default(self):
        cfg = _make_config()
        assert cfg.north_deg == 0.0

    def test_north_deg_negative_rejected(self):
        with pytest.raises(ValidationError):
            _make_config(north_deg=-1.0)

    def test_north_deg_360_rejected(self):
        with pytest.raises(ValidationError):
            _make_config(north_deg=360.0)


class TestBenefitParams:
    def test_balance_defaults_follow_ladybug(self):
        cfg = _make_config()
        assert cfg.balance_temperature == 15.0
        assert cfg.balance_offset == 2.0

    def test_negative_balance_offset_rejected(self):
        """A negative offset would silently invert the dead-band."""
        with pytest.raises(ValidationError, match="balance_offset"):
            _make_config(balance_offset=-1.0)

    def test_zero_offset_allowed(self):
        cfg = _make_config(balance_offset=0.0)
        assert cfg.balance_offset == 0.0

    def test_include_harm_default_false(self):
        cfg = _make_config()
        assert cfg.include_harm is False

    def test_simulated_weights_path_requires_benefit_mode(self):
        cfg = _make_config(mode="benefit", epw_path="w.epw",
                           start_month=1, start_day=1, start_hour=0,
                           end_month=12, end_day=31, end_hour=23,
                           simulated_weights_path="u.json")
        assert cfg.simulated_weights_path == "u.json"
        with pytest.raises(ValidationError, match="only valid for mode"):
            _make_config(simulated_weights_path="u.json")  # base config: tilted_plane

    def test_simulated_weights_path_warns_on_customized_balance(self):
        import warnings as _w
        kwargs = dict(mode="benefit", epw_path="w.epw",
                      start_month=1, start_day=1, start_hour=0,
                      end_month=12, end_day=31, end_hour=23,
                      simulated_weights_path="u.json")
        with pytest.warns(UserWarning, match="unused when"):
            _make_config(balance_temperature=18.0, **kwargs)
        with _w.catch_warnings():
            _w.simplefilter("error")  # defaults must NOT warn
            _make_config(**kwargs)


class TestEnvVarFallback:
    def test_garbage_ray_batch_env(self, monkeypatch):
        monkeypatch.setenv("USC_MAX_RAY_BATCH", "not_a_number")
        cfg = _make_config(ray_batch_size=999999999)
        # An unparseable env value falls back to the 2,000,000 cap; the
        # oversized batch is clamped to it instead of raising.
        assert cfg.ray_batch_size == 2_000_000


class TestExtraFieldsRejected:
    @pytest.mark.parametrize("key, value", [
        ("score_scale", "linear"),
        ("vocel_size", 0.5),                # a typo of voxel_size
        ("ground_reflectance", 0.2),        # a field the schema used to have
    ])
    def test_unknown_key_rejected(self, key, value):
        """Unknown YAML keys must raise, naming the key, not be silently swallowed."""
        with pytest.raises(ValidationError, match=rf"(?s){key}.*extra"):
            _make_config(**{key: value})


class TestCarveAboveConfig:
    def test_defaults(self):
        cfg = _make_config()
        assert cfg.carve_above is True   # height-field envelope by default
        assert cfg.carve_above_min_consecutive == 1

    def test_min_consecutive_must_be_positive(self):
        with pytest.raises(ValidationError):
            _make_config(carve_above_min_consecutive=0)

    def test_min_consecutive_must_be_int(self):
        """A count of voxels: a fractional value is refused, not rounded."""
        with pytest.raises(ValidationError, match="carve_above_min_consecutive"):
            _make_config(carve_above_min_consecutive=2.5)


class TestLoadConfigOverridesAndPaths:
    _YAML = (
        "max_volume_path: v.ply\n"
        "test_surface_path: s.ply\n"
        "out_dir: out\n"
        "mode: time-based\n"
        "epw_path: w.epw\n"
        "analysis_period: {st_month: 12, st_day: 21, st_hour: 10,"
        " end_month: 12, end_day: 21, end_hour: 14}\n"
    )

    def _write(self, tmp_path):
        sub = tmp_path / "sub"
        sub.mkdir()
        path = sub / "cfg.yaml"
        path.write_text(self._YAML, encoding="utf-8")
        return path

    def test_flat_period_overrides_win_over_yaml_block(self, tmp_path):
        """Grasshopper's Period component sends flat start_*/end_* overrides."""
        from urbansolarcarver.load_config import load_config
        cfg = load_config(str(self._write(tmp_path)), ["start_month=11", "end_hour=15"])
        assert (cfg.start_month, cfg.end_hour, cfg.end_month) == (11, 15, 12)

    def test_relative_yaml_paths_resolve_against_yaml_folder(self, tmp_path, monkeypatch):
        from pathlib import Path
        from urbansolarcarver.load_config import load_config
        path = self._write(tmp_path)
        monkeypatch.chdir(tmp_path)  # a different working directory
        cfg = load_config(str(path))
        assert Path(cfg.out_dir) == path.parent / "out"
        assert Path(cfg.max_volume_path) == path.parent / "v.ply"
        assert Path(cfg.epw_path) == path.parent / "w.epw"


class TestBuildConfig:
    def test_relative_paths_resolve_against_the_base_folder(self, tmp_path):
        from urbansolarcarver.load_config import build_config
        conf = build_config({"max_volume_path": "vol.ply", "test_surface_path": "srf.ply",
                             "out_dir": "out", "mode": "daylight"}, base_folder=tmp_path)
        assert conf.max_volume_path == str(tmp_path / "vol.ply")

    def test_field_errors_are_structured(self):
        from urbansolarcarver.load_config import build_config
        from urbansolarcarver.errors import ConfigError
        with pytest.raises(ConfigError) as caught:
            build_config({"max_volume_path": "v", "test_surface_path": "s", "out_dir": "o",
                          "mode": "daylight", "voxel_size": 0.0})
        assert [e.field for e in caught.value.errors] == ["voxel_size"]

    def test_whole_config_checks_have_no_field(self):
        from urbansolarcarver.load_config import build_config
        from urbansolarcarver.errors import ConfigError
        with pytest.raises(ConfigError) as caught:
            build_config({"max_volume_path": "v", "test_surface_path": "s", "out_dir": "o",
                          "mode": "daylight", "voxel_size": 1.0, "grid_step": 2.0})
        assert caught.value.errors[0].field is None and "grid_step" in caught.value.errors[0].message

    def test_parse_overrides_reads_key_value_items_and_mappings(self):
        from urbansolarcarver.load_config import parse_overrides
        assert parse_overrides(["voxel_size=2.5", "mode = daylight"]) == {
            "voxel_size": 2.5, "mode": "daylight"}
        assert parse_overrides({"voxel_size": 2.5}) == {"voxel_size": 2.5}

    def test_parse_overrides_expands_an_analysis_period_mapping(self):
        from urbansolarcarver.load_config import parse_overrides
        period = {"st_month": 12, "st_day": 21, "st_hour": 10,
                  "end_month": 12, "end_day": 21, "end_hour": 14}
        values = parse_overrides({"analysis_period": period})
        assert "analysis_period" not in values
        assert (values["start_month"], values["end_hour"]) == (12, 14)

    @pytest.mark.parametrize("overrides", [
        ["voxel_size"],
        {"analysis_period": "not a mapping"},
        ["analysis_period={\"st_month\": 1, \"st_minute\": 3}"],
    ])
    def test_parse_overrides_reports_a_malformed_item_as_a_config_error(self, overrides):
        from urbansolarcarver.errors import ConfigError
        from urbansolarcarver.load_config import parse_overrides
        with pytest.raises(ConfigError) as caught:
            parse_overrides(overrides)
        assert caught.value.errors[0].field is None


# --- the site's location: latitude, longitude and time_zone -----------------------------------------------------

_SUN_PERIOD = dict(start_month=12, start_day=21, start_hour=10, end_month=12, end_day=21, end_hour=14)
_PLACE = dict(latitude=40.6, longitude=22.95, time_zone=2.0)


def test_location_is_all_three_or_none():
    with pytest.raises(ValidationError, match="latitude, longitude and time_zone"):
        _make_config(mode="daylight", latitude=40.6, longitude=22.95)


def test_time_zone_is_in_quarter_hours():
    _make_config(mode="daylight", latitude=27.7, longitude=85.3, time_zone=5.75)
    with pytest.raises(ValidationError, match="0.25"):
        _make_config(mode="daylight", latitude=27.7, longitude=85.3, time_zone=5.6)


@pytest.mark.parametrize("mode", ["irradiance", "benefit"])
def test_a_time_zone_above_12_is_refused_where_a_sky_matrix_is_built(mode):
    # Radiance's gendaymtx refuses a meridian beyond 180 degrees, so the run would fail after tracing ("Bad time zone").
    _make_config(mode=mode, epw_path="weather.epw", **_SUN_PERIOD, latitude=-13.8, longitude=-172.0, time_zone=12.0)
    with pytest.raises(ValidationError, match="time_zone 13 is above 12"):
        _make_config(mode=mode, epw_path="weather.epw", **_SUN_PERIOD, latitude=-13.8, longitude=-172.0, time_zone=13.0)


def test_a_time_zone_above_12_is_taken_where_only_the_sun_position_is_used():
    _make_config(mode="time-based", **_SUN_PERIOD, latitude=-13.8, longitude=-172.0, time_zone=13.0)
    _make_config(mode="daylight", latitude=-13.8, longitude=-172.0, time_zone=14.0)


def test_sun_hours_runs_from_a_typed_location_without_a_weather_file():
    config = _make_config(mode="time-based", epw_path=None, **_SUN_PERIOD, **_PLACE)
    assert config.epw_path is None


def test_sun_hours_without_a_location_or_a_weather_file_is_refused():
    with pytest.raises(ValidationError, match="requires epw_path or latitude, longitude and time_zone"):
        _make_config(mode="time-based", epw_path=None, **_SUN_PERIOD)


def test_solar_energy_still_requires_the_weather_file_with_a_typed_location():
    with pytest.raises(ValidationError, match="requires epw_path"):
        _make_config(mode="irradiance", epw_path=None, **_SUN_PERIOD, **_PLACE)
