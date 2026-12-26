"""Metrics and settings of the sun and sky check.

The check (:mod:`urbansolarcarver.solar_check`) measures per test point
how much sun, solar energy or sky reaches it past a mesh: the maximum
volume before carving, the carved envelope and the building massing
after.  This module defines the metrics it can show and their settings,
with the standard library and Pydantic only, so the browser service can
list them without importing torch or Warp.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Dict, List, Literal, Mapping, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from .errors import ConfigError, ConfigFieldError
from .mode_registry import MODES
from .pydantic_schemas import (DEFAULT_PERSON_HEIGHT_M, DEFAULT_STANDING_SLOPE_DEG, MAX_PERSON_HEIGHT_M, SkyObstacle, ViewRegion,
                               DEFAULT_MAX_STUDY_POINTS, LARGEST_MAX_STUDY_POINTS, resolve_grid_step)
from .site_location import check_location_settings, check_sky_matrix_time_zone, site_of


@dataclass(frozen=True)
class CheckMetric:
    """One quantity the check can show per test point.

    Attributes
    ----------
    name : str
        Key used in settings and files.
    label : str
        Plain name for people.
    unit : str
        Unit of the per-point values.
    needs_epw : bool
        The metric reads the weather file.
    needs_period : bool
        The metric sums over an analysis period.
    period_from_mode : str or None
        The carving mode whose starting period the metric takes when the
        carving itself has no period (for example sun hours in a daylight
        project).
    description : str
        One sentence on what a value means.
    sun_position_only : bool
        The metric reads only the location from the weather file (the sun
        positions), so a typed location serves in its place.
    group : str
        ``"sun"``, ``"sky"``, or ``"view"`` for a metric of the view studies
        (``CheckSettings.view_from``).
    ladybug_name : str or None
        The view type of Ladybug's View Percent that the metric follows.
    reads_sky_obstacles : bool
        Distant features that block sun and sky block it too.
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
    """A metric of the view studies: a percentage that needs no weather file and no period."""
    return CheckMetric(name, label, "%", False, False, None, description, group="view", ladybug_name=ladybug_name,
                       reads_sky_obstacles=False)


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
        "surface receives; on a vertical surface this is the vertical sky component (39.6 % at most).",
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
        "Share of the view around a point, from 30° below to 30° above the horizon, that nothing blocks.",
        "Horizontal 30-Degree Offset",
    ),
    "view_horizontal": _view_metric(
        "view_horizontal", "Open view, horizontal",
        "Share of the horizontal directions around a point that nothing blocks.",
        "Horizontal Radial",
    ),
    "view_sphere": _view_metric(
        "view_sphere", "Open view, all directions",
        "Share of all the directions around a point that nothing blocks.",
        "Spherical",
    ),
    "view_features": _view_metric(
        "view_features", "Distant features in view",
        "Share of the chosen distant features that is visible.",
    ),
}

# The metric each carving mode's check shows unless another is chosen.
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


# The settings of a view study that choose what is shown of its result and change no value of it.
SHOWN_VIEWPOINT_SETTINGS = ("viewpoint", "include_unsuitable")


class CheckSettings(BaseModel):
    """What the check computes and how finely.

    The mode settings a metric reads (weather file, north, balance
    temperature and the rest) have the meaning and the defaults of the
    config keys of the same name; :meth:`for_config` takes them from a
    run's config, so the check starts from the carving's settings and can
    then differ from them (another metric, another period).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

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
        4, description="Rays traced to each sky patch (1 = the patch centre), as the config's rays_per_patch")
    sample_spacing: float = Field(0.5, gt=0.0, description="Test points every this many meters on the test surfaces")
    max_study_points: int = Field(DEFAULT_MAX_STUDY_POINTS, ge=1, le=LARGEST_MAX_STUDY_POINTS, description=(
        "Simulate: a study that would sample more test points is refused, as the config's max_study_points"))
    origin_offset: float = Field(0.01, ge=0.0, description="Ray origins move this far along the test normal (m)")
    ray_length: float = Field(3000.0, gt=0.0)
    # Simulate: the surfaces a study samples besides its own file, sorted and each once (solar_check.study_surfaces).
    surfaces_from: list[Literal["context", "ground"]] = Field(
        default_factory=list, description="Also sample the context, or the ground around the site: the terrain where there is one, else a flat disc")
    # Simulate: what stands on the plot in a study (solar_check.simulate_study), and whether its faces are sampled too.
    geometry: Literal["none", "max_volume", "base_volume", "envelope", "massing"] = Field(
        "max_volume", description="What stands on the plot and blocks: nothing, the maximum volume, the base volume (the part kept "
                                  "below the base heights), the envelope or the massing")
    sample_geometry: bool = Field(False, description="Also sample the faces of the geometry that stands (not for none)")
    quick: bool = Field(False, description="sun_hours: sample the sun on every n-th day, at most about 240 positions "
                                           "(solar_check.QUICK_SUN_POSITIONS), each day counting for the days it stands for")
    sky_obstacles: Optional[List[SkyObstacle]] = Field(
        None, description="Directions that block sun and sky for every test point (the config key of the same name)")
    # View studies: what the view is measured from, and the distant features view_features looks for.
    view_from: Optional[Literal["surfaces", "building"]] = Field(
        None, description="A view study of the test surfaces and surroundings, or of the faces of the geometry that stands")
    view_regions: Optional[List[ViewRegion]] = Field(None, description="view_features: the regions of the view looked for")
    # A view study is computed from both viewpoints: a standing person above each point, looking every way, and the surface itself,
    # looking in front of it. These two say which one is shown and whether the surfaces that do not suit it are; they change no value.
    viewpoint: Optional[Literal["standing", "surface"]] = Field(
        None, description="View studies: the viewpoint shown, a standing person or the surface (a facade or window)")
    include_unsuitable: bool = Field(False, description="View studies: also show the surfaces that do not suit the viewpoint")
    person_height_m: float = Field(DEFAULT_PERSON_HEIGHT_M, gt=0.0, le=MAX_PERSON_HEIGHT_M, description="View studies: the eyes of a standing person above the surface (m)")
    standing_max_slope_deg: float = Field(DEFAULT_STANDING_SLOPE_DEG, ge=0.0, le=90.0, description=(
        "View studies: surfaces at most this far from level suit a standing person, steeper ones a facade or window (°)"))

    @field_validator("sun_steps_per_hour")
    @classmethod
    def _ladybug_timestep(cls, value: int) -> int:
        allowed = (1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30, 60)
        if value not in allowed:
            raise ValueError(f"sun_steps_per_hour must be one of {allowed} (Ladybug timesteps)")
        return value

    @field_validator("surfaces_from")
    @classmethod
    def _sorted_sources(cls, value: list) -> list:
        return sorted(set(value))

    @model_validator(mode="after")
    def _metric_inputs(self) -> "CheckSettings":
        spec = CHECK_METRICS[self.metric]
        check_location_settings(self.latitude, self.longitude, self.time_zone)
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
        """A view metric and its kind of study go together, and each kind measures only its own surfaces."""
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
        return CHECK_METRICS[self.metric]

    @classmethod
    def for_config(cls, config, metric: Optional[str] = None, **changes) -> "CheckSettings":
        """The check settings of a run's *config* (a UserConfig or any object with its attributes).

        *metric* defaults to the mode's (:data:`DEFAULT_CHECK_METRIC`).  The
        period is the config's when it has one, else the starting period of
        the mode the metric belongs to (sun hours: 21 December, 10 to 14 h;
        the solar energies: the whole year or the heating season).  The
        sample spacing is the analysis's (``grid_step``, or half the voxel
        size when unset), so the check samples the points the carving did.  The
        check samples the sun once an hour unless *changes* say otherwise:
        the config's ``sun_steps_per_hour`` and ``view_regions`` are the
        carving's and are not copied.  *changes* override any field.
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
        return build_check_settings({name: value for name, value in values.items() if name in cls.model_fields})


def settings_digest(settings: CheckSettings) -> str:
    """The sha256 of the settings' JSON (sorted keys) without the weather file's path, which a result records apart (with its
    size and time), so moving the project's folder leaves the digest as it was. An empty ``surfaces_from``, an unset location
    no obstacles and the settings of view studies elsewhere are left out too, so the results written before those settings existed keep their digest.
    The limit on the test points is left out as well: it changes no result."""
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
        # An obstacle's name is only a label: its outlines are what block, so a rename leaves the digest as it was.
        values["sky_obstacles"] = [{"outlines": obstacle["outlines"]} for obstacle in values["sky_obstacles"]]
    if settings.view_regions:       # a feature's name and colour are labels too
        values["view_regions"] = [{key: value for key, value in region.items() if key not in ("name", "colour")}
                                  for region in values["view_regions"]]
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode("utf-8")).hexdigest()


def build_check_settings(values: Mapping[str, object]) -> CheckSettings:
    """Validate *values* into CheckSettings; raises ConfigError with one ConfigFieldError per problem, as
    ``load_config.build_config`` does for a config."""
    try:
        return CheckSettings(**dict(values))
    except ValidationError as exc:
        field_errors = [ConfigFieldError(".".join(map(str, error["loc"])) or None, error["msg"].removeprefix("Value error, "))
                        for error in exc.errors()]
        lines = [f"{error.field}: {error.message}" if error.field else error.message for error in field_errors]
        raise ConfigError("Study settings are not valid:\n  " + "\n  ".join(lines), field_errors) from exc


def metrics_available(mode: str, has_weather_file: bool) -> list[str]:
    """The sun and sky metrics a project in *mode* can show, the mode's default first."""
    default = DEFAULT_CHECK_METRIC[mode]
    names = [default] + [name for name, spec in CHECK_METRICS.items() if name != default and spec.group != "view"]
    return [name for name in names if has_weather_file or not CHECK_METRICS[name].needs_epw]
