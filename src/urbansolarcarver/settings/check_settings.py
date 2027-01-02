"""Define the metrics and the settings of a study in Simulate.

A study measures the sun, the sky or the view at test points, on the empty site
or with a building. The Background of envelope/solar_check.py, which does the
calculation, explains study, metric and case. The word check in the names here
means such a study.

The module can be imported without torch and Warp, so that the local web service
can list the metrics without them.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Dict, List, Literal, Mapping, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from ..errors import ConfigError
from .mode_registry import MODES
from .pydantic_schemas import (DEFAULT_PERSON_HEIGHT_M, DEFAULT_STANDING_SLOPE_DEG, MAX_PERSON_HEIGHT_M, SkyObstacle, ViewRegion,
                               DEFAULT_MAX_STUDY_POINTS, LARGEST_MAX_STUDY_POINTS, SUN_STEPS_PER_HOUR, check_calendar_dates, config_field_errors, resolve_grid_step)
from .site_location import check_location_settings, check_sky_matrix_time_zone, site_of


@dataclass(frozen=True)
class CheckMetric:
    """Quantity that a study can measure at a test point.

    Attributes
    ----------
    name : str
        Name in the settings and in the files of a study.
    label : str
        Name shown to users.
    unit : str
        Unit of the values.
    needs_epw : bool
        Whether the metric reads a weather file. See also `sun_position_only`.
    needs_period : bool
        Whether the metric is a sum over an analysis period.
    period_from_mode : str or None
        Carving mode with a suitable period for the metric. Its starting values
        are used if the config of the run has no period.
    description : str
        Meaning of a value, for users.
    sun_position_only : bool
        Whether the metric takes only the location from the weather file, to
        find the positions of the sun. A typed location can then replace the
        file.
    group : {'sun', 'sky', 'view'}
        Kind of metric. A metric of the group view needs the setting
        `view_from`.
    ladybug_name : str or None
        Name of the view type in the component View Percent of Ladybug that
        measures the same.
    reads_sky_obstacles : bool
        Whether far obstacles such as mountains block the rays of this metric.
    """

    name: str
    label: str
    unit: str
    needs_epw: bool
    needs_period: bool
    period_from_mode: Optional[str]
    description: str
    sun_position_only: bool = False
    group: Literal["sun", "sky", "view"] = "sky"
    ladybug_name: Optional[str] = None
    reads_sky_obstacles: bool = True


def _view_metric(name: str, label: str, description: str, ladybug_name: Optional[str] = None) -> CheckMetric:
    """Return a metric for a view.

    It is a percentage, and needs no weather file and no period.
    """
    return CheckMetric(name, label, "%", False, False, None, description, group="view", ladybug_name=ladybug_name,
                       reads_sky_obstacles=False)


_BEHIND_THE_SURFACE = ("From the viewpoint of a surface, the directions behind it count as blocked, so an open wall gives 50 %.")

CHECK_METRICS: Dict[str, CheckMetric] = {
    "sun_hours": CheckMetric(
        "sun_hours", "Sun hours", "h", True, True, "time-based",
        "Hours of direct sun on the surface in the period, counted at the sun positions of each hour "
        "that are above the lowest sun altitude and in front of the surface.",
        sun_position_only=True, group="sun",
    ),
    "solar_energy": CheckMetric(
        "solar_energy", "Solar energy", "kWh/m²", True, True, "irradiance",
        "Direct and diffuse solar energy the surface receives in the period (Perez sky from the weather "
        "file, cosine of incidence included, no ground reflection).",
        group="sun",
    ),
    "useful_solar_energy": CheckMetric(
        "useful_solar_energy", "Useful solar gains", "kWh/m²", True, True, "benefit",
        "Solar energy the surface receives in the hours that need heating (the gains that heat the building), "
        "with the balance temperature, dead band and weights of Solar heating.",
        group="sun",
    ),
    "sky_component": CheckMetric(
        "sky_component", "Overcast sky component", "%", False, False, None,
        "Light from a CIE overcast sky on the surface, as a share of what an unobstructed horizontal "
        "surface receives; on a vertical surface this is the vertical sky component (about 40 % at most).",
    ),
    "cooling_sky": CheckMetric(
        "cooling_sky", "Cooling sky", "%", False, False, None,
        "Long-wave cooling potential toward the clear night sky the surface sees, as a share of an "
        "unobstructed horizontal surface's.",
    ),
    "sky_view": CheckMetric(
        "sky_view", "Sky view factor", "%", False, False, None,
        "Share of the surface's view taken by the sky, cosine-weighted: 100 % for an unobstructed "
        "horizontal surface, 50 % for an unobstructed wall.",
    ),
    "sky_exposure": CheckMetric(
        "sky_exposure", "Sky exposure", "%", False, False, None,
        "Share of the sky dome that is visible from the surface, every part of the sky counting the same: 100 % for an "
        "unobstructed horizontal surface, 50 % for an unobstructed wall.",
        ladybug_name="Sky Exposure",
    ),
    "view_band": _view_metric(
        "view_band", "Open view, 30° band",
        "Share of the view around a point, from 30° below to 30° above the horizon, that nothing blocks. " + _BEHIND_THE_SURFACE,
        "Horizontal 30-Degree Offset",
    ),
    "view_horizontal": _view_metric(
        "view_horizontal", "Open view, horizontal",
        "Share of the horizontal directions around a point that nothing blocks. " + _BEHIND_THE_SURFACE,
        "Horizontal Radial",
    ),
    "view_sphere": _view_metric(
        "view_sphere", "Open view, all directions",
        "Share of all the directions around a point that nothing blocks. " + _BEHIND_THE_SURFACE,
        "Spherical",
    ),
    "view_features": _view_metric(
        "view_features", "Distant features in view",
        "Share of the chosen distant features that is visible.",
    ),
}

# Metric that a study starts with, for each carving mode.
DEFAULT_CHECK_METRIC: Mapping[str, str] = {
    "time-based": "sun_hours",
    "irradiance": "solar_energy",
    "benefit": "useful_solar_energy",
    "daylight": "sky_component",
    "view": "sky_view",
    "radiative_cooling": "cooling_sky",
    "tilted_plane": "sky_view",
}

_PERIOD_FIELDS = ("start_month", "start_day", "start_hour", "end_month", "end_day", "end_hour")


# Settings of a view study that choose which of its results are shown. They do
# not change the results.
SHOWN_VIEWPOINT_SETTINGS = ("viewpoint", "include_unsuitable")


class CheckSettings(BaseModel):
    """Settings of one study.

    A setting that `UserConfig` has too means the same here and has the same
    default, with two exceptions. `sun_steps_per_hour` is 1 by default and not
    12. `viewpoint` is empty by default and only chooses which result is shown.
    `for_config` takes the values from the config of a run.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    metric: Literal["sun_hours", "solar_energy", "useful_solar_energy", "sky_component", "cooling_sky", "sky_view",
                    "view_band", "view_horizontal", "view_sphere", "sky_exposure", "view_features"]
    epw_path: Optional[str] = None
    start_month: Optional[int] = Field(None, ge=1, le=12)
    start_day: Optional[int] = Field(None, ge=1, le=31)
    start_hour: Optional[int] = Field(None, ge=0, le=23)
    end_month: Optional[int] = Field(None, ge=1, le=12)
    end_day: Optional[int] = Field(None, ge=1, le=31)
    end_hour: Optional[int] = Field(None, ge=0, le=23)
    sun_steps_per_hour: int = Field(1, description="sun_hours: sun positions per hour (a Ladybug timestep)")
    time_basis: Literal["standard", "daylight_saving", "solar"] = "standard"
    min_altitude: float = Field(5.0, ge=0, le=90, description="sun_hours: lowest sun altitude counted (°)")
    north_deg: float = Field(0.0, ge=0.0, lt=360.0)
    latitude: Optional[float] = Field(None, ge=-90, le=90, description="Site latitude (°, north positive)")
    longitude: Optional[float] = Field(None, ge=-180, le=180, description="Site longitude (°, east positive)")
    time_zone: Optional[float] = Field(None, ge=-12, le=14, description="Site time zone (hours from UTC, standard time)")
    balance_temperature: float = 15.0
    balance_offset: float = Field(2.0, ge=0.0)
    include_harm: bool = False
    simulated_weights_path: Optional[str] = None
    dew_point_celsius: float = 14.0
    bliss_k: float = Field(1.8, gt=0)
    sky_density: Literal["tregenza"] = Field("tregenza", description="Sky subdivision: Tregenza's 145 patches")
    rays_per_patch: Literal[1, 4, 9, 16] = Field(
        4, description="Rays traced to each sky patch (1 = the patch centre), as the config's rays_per_patch; "
                       "view_features: to each cell of the view, at least 4")
    sample_spacing: float = Field(0.5, gt=0.0, description="Test points every this many meters, on the test surfaces and on the other surfaces sampled")
    max_study_points: int = Field(DEFAULT_MAX_STUDY_POINTS, ge=1, le=LARGEST_MAX_STUDY_POINTS, description=(
        "Simulate: a study that would sample more test points is refused, as the config's max_study_points"))
    origin_offset: float = Field(0.01, ge=0.0, description="Ray origins move this far along the test normal (m); not those of a standing person")
    ray_length: float = Field(3000.0, gt=0.0)
    # Surfaces that get test points, besides those in the file of test surfaces.
    # The list is sorted and has no repeats.
    surfaces_from: list[Literal["context", "ground"]] = Field(
        default_factory=list, description="Also sample the context, or the ground around the site: the terrain where there is one, else a flat disc")
    # The building of the study, and whether its own faces get test points.
    geometry: Literal["none", "max_volume", "base_volume", "envelope", "massing"] = Field(
        "max_volume", description="What stands on the plot and blocks: nothing, the maximum volume, the base volume (the part kept "
                                  "below the base heights), the envelope or the massing")
    sample_geometry: bool = Field(False, description="Also sample the faces of the geometry that stands (not for none)")
    quick: bool = Field(False, description="sun_hours: sample the sun on every n-th day, about 240 positions or fewer but at least one whole day "
                                           "(solar_check.QUICK_SUN_POSITIONS), each day counting for the days it stands for")
    sky_obstacles: Optional[List[SkyObstacle]] = Field(
        None, description="Directions that block sun and sky for every test point (the config key of the same name)")
    view_from: Optional[Literal["surfaces", "building"]] = Field(
        None, description="A view study of the test surfaces and surroundings, or of the faces of the geometry that stands")
    view_regions: Optional[List[ViewRegion]] = Field(None, description="view_features: the regions of the view looked for")
    # A view study always calculates the view from two viewpoints: that of a
    # standing person, in all directions, and that of the surface, in the
    # directions in front of it. The next two settings choose what is shown.
    viewpoint: Optional[Literal["standing", "surface"]] = Field(
        None, description="View studies: the viewpoint shown, a standing person or the surface (a facade or window)")
    include_unsuitable: bool = Field(False, description="View studies: also show the surfaces that do not suit the viewpoint")
    person_height_m: float = Field(DEFAULT_PERSON_HEIGHT_M, gt=0.0, le=MAX_PERSON_HEIGHT_M, description="View studies: the eyes of a standing person above the surface (m)")
    standing_max_slope_deg: float = Field(DEFAULT_STANDING_SLOPE_DEG, ge=0.0, le=90.0, description=(
        "View studies: surfaces at most this far from level suit a standing person, steeper ones a facade or window (°)"))

    @field_validator("sun_steps_per_hour")
    @classmethod
    def _ladybug_timestep(cls, value: int) -> int:
        if value not in SUN_STEPS_PER_HOUR:
            raise ValueError(f"sun_steps_per_hour must be one of {SUN_STEPS_PER_HOUR} (Ladybug timesteps)")
        return value

    @field_validator("surfaces_from")
    @classmethod
    def _sorted_sources(cls, value: list) -> list:
        return sorted(set(value))

    @model_validator(mode="after")
    def _metric_inputs(self) -> "CheckSettings":
        """Check that the other settings fit the metric."""
        spec = CHECK_METRICS[self.metric]
        check_location_settings(self.latitude, self.longitude, self.time_zone)
        check_calendar_dates(self)
        if self.metric in ("solar_energy", "useful_solar_energy"):
            check_sky_matrix_time_zone(self.time_zone, f"the check metric '{self.metric}'")
        if spec.needs_epw and not self.epw_path:
            if not spec.sun_position_only:
                raise ValueError(f"the check metric '{self.metric}' needs a weather file (epw_path)")
            if site_of(self) is None:
                raise ValueError(
                    f"the check metric '{self.metric}' needs a weather file (epw_path) or latitude, longitude and time_zone")
        if spec.needs_period:
            missing = [name for name in _PERIOD_FIELDS if getattr(self, name) is None]
            if missing:
                raise ValueError(f"the check metric '{self.metric}' needs the analysis period: {', '.join(missing)}")
        if self.quick and self.metric != "sun_hours":
            raise ValueError(f"quick is a setting of sun hours only, not of '{self.metric}'")
        if self.time_basis != "standard" and self.metric in ("solar_energy", "useful_solar_energy"):
            raise ValueError(
                f"time_basis '{self.time_basis}' is only valid for sun hours: the weather file's hourly "
                f"records are in local standard time")
        self._check_view_study()
        return self

    def _check_view_study(self) -> None:
        """Check that the settings of a view study fit together.

        A view metric needs `view_from`, and no other metric accepts it. With
        "building", the study measures the view only at the faces of the
        building. With "surfaces", it never measures it there.
        """
        if (self.spec.group == "view") != (self.view_from is not None):
            raise ValueError(f"view_from belongs to the view metrics, and each of them needs it; the metric is '{self.metric}'")
        if (self.metric == "view_features") != bool(self.view_regions):
            raise ValueError(f"view_regions belong to view_features, which needs at least one; the metric is '{self.metric}'")
        if self.view_from == "surfaces" and self.sample_geometry:
            raise ValueError("a study of views from test surfaces does not measure the faces of the new building (sample_geometry)")
        if self.view_from == "building" and (not self.sample_geometry or self.geometry == "none" or self.surfaces_from):
            raise ValueError("a study of views from the new building measures the faces of its geometry and nothing else "
                             "(sample_geometry on, a geometry, no surfaces_from)")

    @property
    def spec(self) -> CheckMetric:
        """Return the facts about the metric."""
        return CHECK_METRICS[self.metric]

    @classmethod
    def for_config(cls, config, metric: Optional[str] = None, **changes) -> "CheckSettings":
        """Return the settings of a study that fits a run.

        The study takes the settings of the run, with the same distance between
        the test points. It samples the sun once per hour. The steps per hour
        and the settings of a view (`view_regions`, `viewpoint`,
        `person_height_m` and `standing_max_slope_deg`) belong to the carving
        and are not taken over. `time_basis` is taken over only for sun hours.

        Parameters
        ----------
        config : UserConfig
            Config of the run. Other objects with the same attributes also work.
        metric : str, optional
            By default the metric in `DEFAULT_CHECK_METRIC` for the mode.
        **changes
            Settings that replace the others.

        Returns
        -------
        CheckSettings

        Raises
        ------
        ConfigError
            If the settings are not valid, or if a name in `changes` does not
            exist.

        Notes
        -----
        If the config has no complete period, the metric gets the starting
        period of the mode in `period_from_mode` (see mode_registry.py). For sun
        hours this is 21 December from 10 to 14 h.
        """
        metric = metric or DEFAULT_CHECK_METRIC[config.mode]
        spec = CHECK_METRICS[metric]
        values = {"metric": metric}
        for name in cls.model_fields:
            if name not in ("metric", "sun_steps_per_hour", "view_regions", "viewpoint", "person_height_m",
                            "standing_max_slope_deg") and hasattr(config, name):
                values[name] = getattr(config, name)
        if spec.needs_period and any(values.get(name) is None for name in _PERIOD_FIELDS):
            starting = MODES[spec.period_from_mode].starting_values
            values.update({name: starting[name] for name in _PERIOD_FIELDS})
        values["sample_spacing"] = resolve_grid_step(getattr(config, "grid_step", None), config.voxel_size)
        if metric != "sun_hours":
            values["time_basis"] = "standard"
        values.update(changes)
        return build_check_settings(values)


def settings_digest(settings: CheckSettings) -> str:
    """Return a code for the settings, to see whether a result is up to date.

    The code is the SHA-256 hash of the settings as JSON with sorted keys. It is
    compared with the code stored in a result. Most settings that the metric
    does not read are also in the hash, so the codes can differ although the
    results are equal.

    These settings are left out: names and colours, the limit on test points and
    what a view study shows. The path of the weather file is also left out,
    because a result records the file separately. Some settings are left out if
    they are empty, and the two settings of a standing person if the study is
    not a view study. Results from before these settings existed then keep their
    code.
    """
    left_out = {"epw_path", "max_study_points"}
    if not settings.surfaces_from:
        left_out.add("surfaces_from")
    if site_of(settings) is None:
        left_out.update({"latitude", "longitude", "time_zone"})
    if not settings.sky_obstacles:
        left_out.add("sky_obstacles")
    left_out.update(name for name in ("view_from", "view_regions") if not getattr(settings, name))
    left_out.update(SHOWN_VIEWPOINT_SETTINGS)
    if settings.view_from is None:
        left_out.update(("person_height_m", "standing_max_slope_deg"))
    values = settings.model_dump(exclude=left_out)
    if settings.sky_obstacles:
        values["sky_obstacles"] = [{"outlines": obstacle["outlines"]} for obstacle in values["sky_obstacles"]]
    if settings.view_regions:
        values["view_regions"] = [{key: value for key, value in region.items() if key not in ("name", "colour")}
                                  for region in values["view_regions"]]
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode("utf-8")).hexdigest()


def build_check_settings(values: Mapping[str, object]) -> CheckSettings:
    """Check the settings of a study and return them.

    Raises
    ------
    ConfigError
        If a value is not valid. Its `errors` has an entry for each value that
        is not valid on its own, or else for the first check that fails.
    """
    try:
        return CheckSettings(**dict(values))
    except ValidationError as exc:
        field_errors = config_field_errors(exc)
        lines = [f"{error.field}: {error.message}" if error.field else error.message for error in field_errors]
        raise ConfigError("Study settings are not valid:\n  " + "\n  ".join(lines), field_errors) from exc


def metrics_available(mode: str, has_weather_file: bool) -> list[str]:
    """Return the metrics for the sun and the sky that a project can use.

    The metric that fits the carving mode `mode` comes first. Without a weather
    file, all metrics that need one are left out, even if a location is typed.
    """
    default = DEFAULT_CHECK_METRIC[mode]
    names = [default] + [name for name, spec in CHECK_METRICS.items() if name != default and spec.group != "view"]
    return [name for name in names if has_weather_file or not CHECK_METRICS[name].needs_epw]
