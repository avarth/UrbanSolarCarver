"""Pydantic schemas for YAML configuration validation and stage manifests.

Defines :class:`UserConfig` (the pipeline configuration model, imported
elsewhere as ``user_config``), :class:`ThresholdSpec` (the normalized
threshold setting), the four stage manifest schemas
(:class:`PreprocessingManifest`, :class:`ThresholdingManifest`,
:class:`ExportingManifest`, :class:`MassingManifest`) and the
project-specific warning class :class:`UrbanSolarCarverWarning`.

The config schemas use ``extra='forbid'`` so that typos in YAML keys are
caught at load time rather than silently ignored. The manifest schemas use
Pydantic's default and ignore unknown keys.
"""
from __future__ import annotations

import calendar
import math
import os
from pathlib import Path
from typing import Annotated, Optional, Union, List, Tuple, Literal
from pydantic import (BaseModel, BeforeValidator, ConfigDict, Field, ValidationError, field_serializer, field_validator,
                      model_validator)
from ..errors import ConfigFieldError, SettingsCheckError
from ..errors import UrbanSolarCarverWarning  # noqa: F401 (re-exported)
from ..run_context import report_issue
from .site_location import check_location_settings, check_sky_matrix_time_zone, site_of
from .view_regions import outline_crosses_itself, outlines_of
from .mode_registry import (
    ALL_MODE_NAMES, EXPERIMENTAL_MODES, MODES, MODES_NEEDING_EPW, MODES_NEEDING_PERIOD,
)

# Settings that only some modes read (each mode lists its own in the registry).
_MODE_SPECIFIC_FIELDS = frozenset().union(*(spec.extra_params for spec in MODES.values()))


# ---------- Pydantic v2 JSON helpers (public) ----------
def schema_from_json(cls, text: str):
    """Deserialize a JSON string into a Pydantic model instance."""
    return cls.model_validate_json(text)

def schema_to_json(model: BaseModel, *, indent: int = 2) -> str:
    """Serialize a Pydantic model to a JSON string."""
    return model.model_dump_json(indent=indent)

def config_field_errors(exc: ValidationError) -> List[ConfigFieldError]:
    """The problems pydantic found, each with its field (None for a check of the whole model) and, when one of this package's
    checks raised it (SettingsCheckError), its settings, code and values."""
    found = []
    for error in exc.errors():
        location = ".".join(map(str, error["loc"])) or None
        raised = error.get("ctx", {}).get("error")      # what a validator raised; None for pydantic's own checks
        message = error["msg"] if raised is None else str(raised)
        if isinstance(raised, SettingsCheckError):
            found.append(ConfigFieldError(location, message, raised.code, raised.settings, raised.values))
        else:
            found.append(ConfigFieldError(location, message))
    return found


# ---------- Viewpoint of a standing person (the view mode and the view studies) ----------
DEFAULT_PERSON_HEIGHT_M, MAX_PERSON_HEIGHT_M = 1.5, 10.0
DEFAULT_STANDING_SLOPE_DEG = 20.0

# What an unset score_smoothing (in voxels) and an unset max_slope_deg of the weighted modes mean, and the slope that means no limit.
# The schema gives them beside the descriptions, for the settings form.
AUTOMATIC_SMOOTHING_VOXELS = 1.1
AUTOMATIC_SLOPE_LIMIT_DEG, SLOPE_LIMIT_OFF_DEG = 75.0, 90.0

# Settings that were removed, each with the message that refuses a config that still carries it.
REMOVED_SETTINGS = {
    "carve_fraction": (
        "carve_fraction was removed. A weighted criterion is set by the performance to keep: use performance_kept "
        "(above 0, at most 1), or a number as threshold for a score cutoff."),
}


# ---------- Threshold specification ----------
# The threshold methods that were removed; a config that names one is refused with what to use instead.
_REMOVED_THRESHOLD_METHODS = ("carve_fraction", "headtail")


def _removed_method_named_by(threshold) -> Optional[str]:
    """The removed method that *threshold*, as a config writes it (a name, or a mapping with ``method``), names; None without one."""
    named = threshold.get("method") if isinstance(threshold, dict) else threshold
    name = named.strip().lower() if isinstance(named, str) else None
    return name if name in _REMOVED_THRESHOLD_METHODS else None


class ThresholdSpec(BaseModel):
    """Canonical thresholding strategy: how per-voxel scores become a mask.

    Every accepted config spelling of ``threshold`` (a bare number, a
    strategy name, or a mapping) is normalized into this one shape at load
    time, so downstream stages never re-interpret raw user input.

    Methods
    -------
    * ``performance_kept`` (the weighted modes but the view mode): the least
        carving after which the test surfaces keep ``value`` (above 0, at most
        1) of what reaches them on an empty site; it needs the performance
        measure that preprocessing writes under ``performance_readout``.
    * ``cutoff``: carve voxels scoring strictly above ``value``; for
        time-based this is the tolerated shading in m²·h.
    * ``view_kept`` (view mode only): the least carving whose test points
        keep ``value`` (above 0, at most 1) of the view an empty site leaves;
        one trace gives the view kept at every candidate cutoff and the
        cutoff is read from it.
    * ``view_from_height`` (view mode only): every test point at or above
        ``value`` (metres above the lowest test point, >= 0) keeps every
        sight line it has to the view regions.
    """
    model_config = ConfigDict(frozen=True, extra="forbid")

    method: Literal["performance_kept", "cutoff", "view_kept", "view_from_height"]
    value: Optional[float] = None

    @model_validator(mode="after")
    def _check_value(self) -> "ThresholdSpec":
        if self.method == "cutoff":
            if self.value is None:
                raise ValueError(
                    "threshold method 'cutoff' requires a value "
                    "(raw-score cutoff, >= 0)"
                )
            if self.value < 0:
                raise ValueError("cutoff threshold must be >= 0")
        elif self.method == "performance_kept":
            if self.value is not None and not (0.0 < self.value <= 1.0):
                raise ValueError("performance_kept threshold value must be above 0 and at most 1")
        elif self.method == "view_kept":
            if self.value is not None and not (0.0 < self.value <= 1.0):
                raise ValueError("view_kept threshold value must be above 0 and at most 1")
        elif self.method == "view_from_height":
            if self.value is not None and not self.value >= 0.0:
                raise ValueError("view_from_height threshold value must be a height >= 0 m")
        return self

    def __str__(self) -> str:
        return self.method if self.value is None else f"{self.method}={self.value:g}"


def _normalize_threshold(v):
    """Accept threshold shorthands and return the canonical form.

    * ``None``: left as is; :func:`resolve_threshold` gives the mode default.
    * number: ``{method: cutoff, value: n}``. Booleans are rejected.
    * ``'performance_kept'`` / ``'view_kept'`` / ``'view_from_height'``: ``{method: <name>}``.
    * mapping or :class:`ThresholdSpec`: passed on to :class:`ThresholdSpec`
      validation unchanged.

    A removed method, as a name or in a mapping, raises a ValueError that says what to use instead.
    """
    if v is None or isinstance(v, ThresholdSpec):
        return v
    if isinstance(v, bool):
        raise ValueError("threshold cannot be a boolean")
    if isinstance(v, (int, float)):
        return {"method": "cutoff", "value": float(v)}
    removed = _removed_method_named_by(v)
    if removed is not None:
        raise SettingsCheckError(
            f"threshold method '{removed}' was removed. Use 'performance_kept' (the weighted modes), a number "
            f"(a score cutoff), or in the view mode 'view_kept' or 'view_from_height'.",
            ("threshold",), "threshold_method_removed", method=removed,
        )
    if isinstance(v, str):
        key = v.strip().lower()
        if key == "numeric":
            raise ValueError(
                "threshold='numeric' requires an explicit number: set "
                "threshold to the raw-score cutoff itself (e.g. threshold: 0.35)."
            )
        if key in ("performance_kept", "view_kept", "view_from_height"):
            return {"method": key}
        raise ValueError(
            "threshold must be a number (raw-score cutoff), 'performance_kept', 'view_kept' or "
            "'view_from_height' (view mode), or a mapping like {method: performance_kept, value: 0.7}"
        )
    return v


def resolve_threshold(mode: str, threshold: Optional[ThresholdSpec],
                      view_kept: float = 0.75, view_from_height_m: float = 0.0,
                      performance_kept: float = 0.7) -> ThresholdSpec:
    """The complete thresholding strategy for *mode*.

    *threshold* is the config's field as written: None takes the mode
    default (view_from_height with the *view_from_height_m* value for the
    view mode, performance_kept with the *performance_kept* value for the
    other weighted modes, cutoff 0 for the violation-count modes); a method
    without a value takes its setting (``performance_kept``,
    ``view_kept``, ``view_from_height_m``).  Raises ValueError for a method
    the mode cannot use: violation-count scores take only a cutoff,
    tilted_plane only cutoff 0, view_kept and view_from_height only the view
    mode, and performance_kept every weighted mode but that one.
    """
    if MODES[mode].score_kind == "violation_count":
        spec = threshold if threshold is not None else ThresholdSpec(method="cutoff", value=0.0)
        if spec.method != "cutoff":
            raise SettingsCheckError(
                f"threshold method '{spec.method}' is not valid for mode "
                f"'{mode}': its scores count blocked rays instead of "
                f"weighting sky patches. Use a non-negative number (for "
                f"time-based, the tolerated shading in m²·h; 0 = none) or "
                f"leave threshold unset.",
                ("threshold",),
            )
        if mode == "tilted_plane" and spec.value != 0.0:
            # tilted_plane is binary: a voxel either protrudes above a
            # plane or it does not, so a tolerance has no meaning.
            raise SettingsCheckError(
                "tilted_plane mode is binary: threshold must be unset or 0. "
                "A voxel either protrudes above the daylight plane (culled) "
                "or it does not (kept).",
                ("threshold",),
            )
        return spec
    if threshold is not None and threshold.method in ("view_kept", "view_from_height") and mode != "view":
        raise SettingsCheckError(
            f"threshold method '{threshold.method}' is only for the view mode, not for mode '{mode}': "
            f"it measures the view the test points keep toward view regions.",
            ("threshold",),
        )
    if mode == "view" and threshold is not None and threshold.method == "performance_kept":
        raise SettingsCheckError(
            f"threshold method 'performance_kept' is not for mode '{mode}', which measures the view kept instead of a "
            f"performance: use view_from_height or view_kept.",
            ("threshold",),
        )
    if mode == "view" and (threshold is None or (threshold.method == "view_from_height" and threshold.value is None)):
        return ThresholdSpec(method="view_from_height", value=view_from_height_m)
    if mode == "view" and threshold.method == "view_kept" and threshold.value is None:
        return ThresholdSpec(method="view_kept", value=view_kept)
    if threshold is None or (threshold.method == "performance_kept" and threshold.value is None):
        return ThresholdSpec(method="performance_kept", value=performance_kept)
    return threshold


def resolve_max_slope_deg(mode: str, max_slope_deg: Optional[float]) -> Optional[float]:
    """The slope limit thresholding applies for *mode*, or None when it is off.

    An explicit *max_slope_deg* applies as given (90 = off).  Unset, it is 75
    degrees for the weighted modes, whose per-voxel score cutoffs can leave
    cliffs and spires, and off for the violation-count modes (time-based,
    tilted_plane) and for the view mode, whose corridors have vertical sides
    that a slope limit would turn into ramps.
    """
    if max_slope_deg is not None:
        return None if max_slope_deg >= SLOPE_LIMIT_OFF_DEG else float(max_slope_deg)
    return AUTOMATIC_SLOPE_LIMIT_DEG if MODES[mode].score_kind == "weighted_sum" and mode != "view" else None


# The most test points a Simulate study samples: the default of max_study_points, and the most it can be set to. A study keeps one sum
# per point and column, not one per point and direction: 4.3 million points took 2.9 GB of memory and 26 s on an RTX 3060, about 0.5 GB
# for each million more. The app's page holds and draws every point: 4.8 million took 1 GB of its memory (a browser allows about 4 GB)
# and turned at 29 frames a second, which sets the most.
DEFAULT_MAX_STUDY_POINTS = 5_000_000
LARGEST_MAX_STUDY_POINTS = 10_000_000
# An unset grid_step samples the test surfaces at this share of the voxel size.
GRID_STEP_PER_VOXEL_SIZE_WHEN_UNSET = 0.5
# The sun positions per hour a config and a study accept (Ladybug's timesteps); the settings schema lists them for the app
SUN_STEPS_PER_HOUR = (1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30, 60)


def resolve_grid_step(grid_step: Optional[float], voxel_size: float) -> float:
    """The sample spacing on the test surfaces, in meters: *grid_step* as given, or half the voxel size when it is unset.

    Measured on the district example (Solar usefulness, 1 m voxels), half the voxel size keeps the kept voxels within
    about 1 % of a 0.25 m reference at about twice the time of a spacing of one voxel (2 %).
    """
    return float(grid_step) if grid_step is not None else GRID_STEP_PER_VOXEL_SIZE_WHEN_UNSET * float(voxel_size)


# Keys of an analysis_period mapping: Ladybug's AnalysisPeriod.to_dict() keys
# map onto the six flat period fields; plain start_*/end_* spellings are
# accepted too. Ladybug's other keys (type, timestep, is_leap_year) are ignored.
_PERIOD_KEY_ALIASES = {
    "st_month": "start_month", "st_day": "start_day", "st_hour": "start_hour",
    "start_month": "start_month", "start_day": "start_day", "start_hour": "start_hour",
    "end_month": "end_month", "end_day": "end_day", "end_hour": "end_hour",
}
_PERIOD_IGNORED_KEYS = {"type", "timestep", "is_leap_year"}


def expand_analysis_period(data):
    """Expand an ``analysis_period`` mapping into the six flat period fields.

    Canonical form uses Ladybug's ``AnalysisPeriod.to_dict()`` keys
    (``st_month`` ... ``end_hour``), so a Ladybug period can be pasted or
    passed directly; ``start_month``-style keys work as well.  Returns a new
    dict. Raises ValueError if ``analysis_period`` is not a mapping, has an
    unknown key, or disagrees with a flat period field in the same dict.
    """
    if not isinstance(data, dict) or "analysis_period" not in data:
        return data
    data = dict(data)
    period = data.pop("analysis_period")
    if period is None:
        return data
    if not isinstance(period, dict):
        raise ValueError(
            "analysis_period must be a mapping, e.g. "
            "{st_month: 10, st_day: 15, st_hour: 7, "
            "end_month: 4, end_day: 15, end_hour: 19} "
            "(ladybug AnalysisPeriod.to_dict() works directly)"
        )
    for key, raw in period.items():
        if key in _PERIOD_IGNORED_KEYS:
            continue
        target = _PERIOD_KEY_ALIASES.get(key)
        if target is None:
            raise ValueError(
                f"analysis_period: unknown key '{key}'; expected "
                f"st_month/st_day/st_hour/end_month/end_day/end_hour "
                f"(or start_* spellings)"
            )
        if target in data and data[target] != raw:
            raise ValueError(
                f"analysis_period.{key}={raw!r} conflicts with top-level "
                f"{target}={data[target]!r}; specify the period once"
            )
        data[target] = raw
    return data


# ---------- YAML config schema ----------
class SiteRules(BaseModel):
    """Develop's rules of one drawn site while they are set per site; each empty: no limit."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    floor_area_ratio: Optional[float] = Field(None, gt=0.0)
    site_coverage: Optional[float] = Field(None, gt=0.0, le=1.0)
    height_limit: Optional[float] = Field(None, gt=0.0)
    # With transfer_shortfall: whether this site takes floor area the sites short of FAR miss
    receives: bool = True


class DevelopmentSite(BaseModel):
    """A drawn site's outline in plan, in the input files' coordinates, for Develop's rules per site (written by the service)."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str = Field(min_length=1)
    outline: list[list[float]] = Field(min_length=3)        # [[x, y], ...]
    holes: list[list[list[float]]] = Field(default_factory=list)


def _check_outline(label: str, outline: List[Tuple[float, float]]) -> None:
    """Raise a ValueError naming *label* unless *outline* has at least three finite corners, each altitude within -90 to 90
    degrees, and does not cross itself."""
    if len(outline) < 3:
        raise ValueError(f"{label}: the outline needs at least three corners")
    if not all(math.isfinite(bearing) and math.isfinite(altitude) for bearing, altitude in outline):
        raise ValueError(f"{label}: a bearing or an altitude is not a finite number")
    if any(not -90.0 <= altitude <= 90.0 for _, altitude in outline):
        raise ValueError(f"{label}: an altitude must lie within -90 to 90 degrees")
    if outline_crosses_itself(outline):
        raise ValueError(f"{label}: the outline crosses itself")


class ViewRegion(BaseModel):
    """A region of the view that the view mode keeps: one outline, or several, in compass bearing and altitude (degrees)."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str = Field(min_length=1)
    outline: Optional[List[Tuple[float, float]]] = None     # [(bearing, altitude), ...]
    outlines: Optional[List[List[Tuple[float, float]]]] = None   # several outlines of one region
    starts_at_m: Optional[float] = None                     # nearer things do not count as this view
    level_m: Optional[float] = None
    colour: Optional[str] = None

    @field_validator("starts_at_m")
    @classmethod
    def _starts_at_is_positive(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and not v > 0:
            raise ValueError("starts_at_m must be above 0")
        return v

    @model_validator(mode="after")
    def _check_outlines(self) -> "ViewRegion":
        if (self.outline is None) == (self.outlines is None):
            raise ValueError(f"view region '{self.name}': give either outline or outlines, not both and not neither")
        if self.outlines is not None and not self.outlines:
            raise ValueError(f"view region '{self.name}': outlines needs at least one outline")
        for outline in outlines_of(self):
            _check_outline(f"view region '{self.name}'", outline)
        return self


class ViewTarget(BaseModel):
    """A surface the view mode keeps in sight, given as geometry: a name and a surface file read like a test surface file.

    Sight lines run from the test points to samples on its faces and end there. The file is loaded, and refused when it
    has no faces, at the start of preprocessing.
    """
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str = Field(min_length=1)
    path: Path

    @field_serializer("path")
    def _path_as_text(self, path: Path) -> str:
        # The config snapshot is written with json.dump, which does not take a Path.
        return str(path)


class SkyObstacle(BaseModel):
    """Something too far away to model as context, such as a mountain or a far tower, drawn as outlines in compass bearing and
    altitude (degrees). It blocks sun and sky for every test point."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str = Field(min_length=1)
    outlines: List[List[Tuple[float, float]]]               # [[(bearing, altitude), ...], ...]

    @model_validator(mode="after")
    def _check_outlines(self) -> "SkyObstacle":
        if not self.outlines:
            raise ValueError(f"sky obstacle '{self.name}': outlines needs at least one outline")
        for outline in self.outlines:
            _check_outline(f"sky obstacle '{self.name}'", outline)
        return self


class UserConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _refuse_removed_settings(cls, data):
        """Refuse a config that still carries a removed setting, with what to use instead. A threshold that names a removed method is
        named in the same message: its own check comes after this one, and would refuse the config a second time."""
        removed = [key for key in REMOVED_SETTINGS if isinstance(data, dict) and key in data]
        if removed:
            method = _removed_method_named_by(data.get("threshold"))
            also = "" if method is None else f" Take out threshold: {method} as well."
            raise SettingsCheckError(" ".join(REMOVED_SETTINGS[key] for key in removed) + also, tuple(removed), "setting_removed")
        return data

    @model_validator(mode="before")
    @classmethod
    def _expand_analysis_period(cls, data):
        return expand_analysis_period(data)

    # file paths
    max_volume_path: str = Field(..., description="Path to the maximum volume mesh (PLY)")
    test_surface_path: str = Field(..., description="Path to the insolation sampling surface mesh (PLY)")
    context_path: Optional[str] = Field(
        None,
        description="Path to a mesh of the existing surroundings that stay (buildings, large trees): it blocks rays, and "
                    "every voxel column of the maximum volume it overlaps is removed. Optional")
    terrain_path: Optional[str] = Field(
        None,
        description="Path to a terrain mesh (an open sheet is fine): it blocks rays, and the voxels below the ground are "
                    "removed. Optional")
    # A mesh and not a level, so any volume can be kept, such as an existing building on the plot
    kept_volume_path: Optional[str] = Field(
        None,
        description="Path to a closed mesh of a volume that is never carved, for example everything below a base height: "
                    "the occupied voxels whose centres lie inside it are kept by every criterion, and the threshold is taken "
                    "over the other voxels only. Read by thresholding, so a change re-runs thresholding and not the analysis. "
                    "Optional")
    context_blocks_rays: bool = Field(
        True,
        description="Whether rays from the test surfaces that hit the context or the terrain are dropped before scoring "
                    "(ray-based modes). Off: the context and terrain still remove their voxels and count as solid, but "
                    "block no ray, to compare with the carving that ignores them")
    epw_path: Optional[str] = Field(None, description="Path to EPW weather file (required for time-based, irradiance and benefit)")
    out_dir: str = Field(..., description="Output directory for carved meshes and diagnostics")
    final_mesh_format: Literal["ply", "obj", "stl", "glb"] = Field(
        "ply",
        description="Extension for the envelope mesh and the massing plates (massing writes plates.obj as well). One of {'ply','obj','stl','glb'}",
    )

    # analysis period (required for time-based, irradiance and benefit; unused
    # by the other modes). Can also be given as one `analysis_period:` mapping
    # with Ladybug AnalysisPeriod.to_dict() keys; see expand_analysis_period.
    start_month: Optional[int] = Field(None, ge=1, le=12, description="Start month (1-12)")
    start_day:   Optional[int] = Field(None, ge=1, le=31, description="Start day of month (1-31)")
    start_hour:  Optional[int] = Field(None, ge=0, le=23, description="Start hour of day (0-23)")
    end_month:   Optional[int] = Field(None, ge=1, le=12, description="End month (1-12)")
    end_day:     Optional[int] = Field(None, ge=1, le=31, description="End day of month (1-31)")
    end_hour:    Optional[int] = Field(None, ge=0, le=23, description="End hour of day (0-23)")

    # carving mode
    mode: str = Field(
        'time-based',
        description="Carving mode: time-based, irradiance, benefit, daylight, view, tilted_plane, or radiative_cooling [experimental]"
    )

    # radiative cooling options
    dew_point_celsius: float = Field(14.0, description="Dew-point temperature (°C) used to estimate sky emissivity in radiative_cooling mode")
    bliss_k: float = Field(1.8, gt=0, description=(
        "Bliss (1961) angular-attenuation constant for radiative_cooling. "
        "A physical constant (atmospheric diffusivity factor, ~1.5-2.0); "
        "leave at 1.8 unless you have a reason not to."
    ))
    min_sky_elevation_deg: float = Field(
        0.0, ge=0.0, le=85.0,
        description=(
            "radiative_cooling only: lower edge (degrees above the horizon) of "
            "the protected sky. Sky patches below this elevation are excluded "
            "from the cooling weights (the rest are renormalized), so only the "
            "dome above the cutoff is protected, similar to obstruction-angle "
            "rules in daylight codes. It shapes how steeply the envelope may "
            "rise around protected surfaces. 0 (default) = full hemisphere "
            "(pure physical model)."
        ),
    )

    # sky model parameters
    north_deg: float = Field(0.0, ge=0.0, lt=360.0, description="North direction in degrees clockwise from the +Y axis (0 = +Y points north)")

    # the site's location: when typed, it sets the sun in place of the weather file's location
    latitude: Optional[float] = Field(None, ge=-90, le=90, description="Site latitude in degrees, north positive; with longitude and time_zone it replaces the weather file's location")
    longitude: Optional[float] = Field(None, ge=-180, le=180, description="Site longitude in degrees, east positive")
    time_zone: Optional[float] = Field(None, ge=-12, le=14, description="Site time zone in hours from UTC, standard time, in steps of 0.25")

    # grid & ray parameters
    voxel_size:    float = Field(1.0, ge=0.01, le=100.0, description="Voxel edge length (m), 0.01–100")
    grid_step:     Optional[float] = Field(
        None, gt=0,
        description="Surface sampling spacing (m), at most voxel_size. None (default): half the voxel size.",
        json_schema_extra={"automatic_voxels": GRID_STEP_PER_VOXEL_SIZE_WHEN_UNSET},
    )
    edge_taper:    float = Field(
        0.0, ge=0.0,
        description=(
            "Design-constraint taper (meters) on test-surface sample weights: "
            "a point closer than this to its component's boundary counts "
            "proportionally less (linear ramp from 0 at the edge to full "
            "weight at edge_taper). Declares the perimeter strip as outside "
            "the protected program, so edge/corner samples don't force "
            "carving of the directly adjacent volume. 0 (default) = off. "
            "Weighted sky-patch modes only; ignored with a warning by "
            "time-based and tilted_plane. Requires planar test surfaces "
            "(already enforced by sampling)."
        ),
    )
    sun_steps_per_hour: int = Field(
        12,
        description=(
            "time-based only: sun positions sampled per hour of the analysis "
            f"period (Ladybug timestep: {', '.join(map(str, SUN_STEPS_PER_HOUR))}). "
            "The sun moves ~15° of azimuth per hour, so sparse sampling leaves "
            "gaps between ray sheets where mass survives while still shading "
            "the protected surface between samples. 12 (5 min) closes the gaps "
            "for 1 m voxels at ~40 m; ray count grows linearly with this value. "
            "Scores are divided by this value, so the m²·h scale (and a numeric "
            "threshold) does not depend on it."
        ),
        json_schema_extra={"enum": list(SUN_STEPS_PER_HOUR)},
    )
    time_basis: Literal["standard", "daylight_saving", "solar"] = Field(
        "standard",
        description=(
            "time-based only: the clock the analysis period's hours are read in. "
            "'standard' (default): the EPW's local standard time. "
            "'daylight_saving': standard time plus one hour on every date of the "
            "period (summer clock time; a period that crosses the switch date is "
            "one hour off outside summer time). 'solar': true solar time, in which "
            "the sun crosses the meridian (due south at northern mid-latitudes) at "
            "12:00 every day, as solar-fence rules and the Japanese shadow "
            "regulation define their hours. 'daylight_saving' and 'solar' are refused in irradiance and "
            "benefit, whose hourly EPW records are in standard time."
        ),
    )
    ray_length:    float = Field(
        3000.0, gt=0,
        description=(
            "Max ray cast distance (m). A ray stops where it leaves the voxel grid, "
            "so a length beyond the grid costs nothing; the default reaches across "
            "any grid the voxel budget allows at 1 m voxels."
        ),
    )
    rays_per_patch: Literal[1, 4, 9, 16] = Field(
        4,
        description=(
            "Sky-patch modes (irradiance, benefit, daylight, radiative_cooling): rays traced "
            "per Tregenza sky patch from each test point. 1 = one ray to the patch centre. "
            "4 (default), 9 or 16 = that many rays spread over the patch, one at a random "
            "place in each of its 2 × 2, 3 × 3 or 4 × 4 cells, each carrying that share of "
            "the patch weight; the places are drawn from the test point and the patch, so a "
            "run repeats exactly. Patch centres are 12° apart, so far from the test surfaces "
            "one ray per patch leaves voxels between the rays unscored, which shows as bands; "
            "more rays close the gaps. Tracing time grows about in proportion. "
            "View mode: the rays traced per view cell, at least 4 (1 traces 4); the cell is "
            "one voxel at the far side of the site times the rays per side, so more rays make "
            "fewer, larger cells."
        ),
    )
    min_altitude:  float = Field(5.0, ge=0, le=90, description="Minimum sun altitude (°)")
    margin_frac:   float = Field(0.01, ge=0, le=1.0, description="Grid padding on each side, as a fraction of the max volume's largest bounding-box side")
    ray_batch_size: int   = Field(0, ge=0, description="Rays per batch. 0 = auto: sized from free GPU memory, 300000 on CPU")
    max_study_points: int = Field(
        DEFAULT_MAX_STUDY_POINTS, ge=1, le=LARGEST_MAX_STUDY_POINTS,
        description=(
            "Simulate: the most test points a study samples; one that would need more is refused with the spacing that fits. "
            "Carving does not read it. More points take more time and memory, about 0.5 GB for each million."
        ),
    )

    # score smoothing (pre-threshold)
    score_smoothing: Optional[float] = Field(
        None, ge=0.0, le=20.0,
        description=(
            "Radius (meters) of the Gaussian blur applied to the score volume before "
            "thresholding; it is used as the Gaussian sigma and averages over occupied "
            "voxels only. Smooths resolution-dependent noise so the carved mesh is cleaner "
            "at fine voxel sizes. "
            f"None (default) = auto: {AUTOMATIC_SMOOTHING_VOXELS} × voxel_size, recommended for most runs. "
            "0 = disabled (no smoothing). "
            "Positive value = explicit radius in meters (rule of thumb: 1.0–1.2× voxel_size; "
            "above 2× voxel_size features get noticeably rounded). The radius is clipped "
            "to 0.5-8 voxels. "
            "Only affects weighted-score modes (irradiance, benefit, daylight, view, radiative_cooling). "
            "Violation-count modes (time-based, tilted_plane) are unaffected, and so is the "
            "view mode's view_from_height threshold, which cuts heights, not scores."
        ),
        json_schema_extra={"automatic_voxels": AUTOMATIC_SMOOTHING_VOXELS},
    )

    # postprocessing
    apply_smoothing: bool  = Field(False, description="If True, mesh with a smoothed signed-distance field and marching cubes instead of voxel cubes")
    min_voxels:      int   = Field(300, gt=0, description="Connected voxel clusters smaller than this are removed before meshing")
    min_face_count:  int   = Field(100, ge=0, description="Mesh fragments with fewer faces than this are removed")
    smooth_iters:    int   = Field(2, ge=0, le=6, description="Taubin polish passes, 0-6 (only with apply_smoothing)")

    # column post-processing
    carve_above: bool = Field(
        True,
        description=(
            "Carve all occupied voxels above the lowest sufficiently-carved region "
            "in each (x, y) column, so the envelope is a buildable height field "
            "(the classical solar-envelope definition) instead of keeping mass that "
            "floats above carved zones. Set False to keep floating mass that casts "
            "no violating shadow. Use carve_above_min_consecutive to control "
            "sensitivity."
        ),
    )
    carve_above_min_consecutive: int = Field(
        1, ge=1,
        description=(
            "Minimum number of consecutive carved voxels in a column before "
            "carve_above activates for that column. Higher values (2-3) prevent stray "
            "single-voxel carvings from triggering aggressive column removal; "
            "shorter runs stay carved but do not trigger."
        ),
    )
    max_slope_deg: Optional[float] = Field(
        None,
        gt=0.0,
        le=90.0,
        description=(
            "Steepest rise (degrees above horizontal) allowed between neighbouring "
            "columns of the kept volume, applied after carve_above. Taller columns are "
            "cut down until they rise at most this steeply above a median-filtered "
            "height map, which turns one-voxel spires and tall cliffs into ramps. It "
            f"only ever removes voxels. None (default): {AUTOMATIC_SLOPE_LIMIT_DEG:g} for the weighted modes "
            "(irradiance, benefit, daylight, radiative_cooling), off for view, time-based "
            f"and tilted_plane. {SLOPE_LIMIT_OFF_DEG:g}: off. Lower values give gentler ramps and remove "
            "more volume."
        ),
        json_schema_extra={"automatic_value": AUTOMATIC_SLOPE_LIMIT_DEG, "off_value": SLOPE_LIMIT_OFF_DEG},
    )

    # massing (floor plates; see docs/massing.md)
    ground_floor_height: float = Field(
        5.0, gt=0.0, description="Massing: height of the ground floor (m)")
    floor_height: float = Field(
        3.0, gt=0.0, description="Massing: height of every floor above the ground floor (m)")
    min_plate_dimension: float = Field(
        3.0, gt=0.0,
        description="Massing: side of the square module floors are built from, and the minimum width of any floor plate (m)")
    plate_tolerance: float = Field(
        0.2, ge=0.0, le=1.0,
        description=(
            "Massing: largest share (0-1) of a module's volume on a floor that may lie "
            "outside the carved envelope. Plates never leave the maximum volume."
        ),
    )
    plate_stacking: Literal["supported", "free"] = Field(
        "supported",
        description=(
            "Massing: 'supported' builds a module on a floor only where it is built on the "
            "floor below; 'free' decides each floor on its own."
        ),
    )
    # Develop: the massing trimmed to the rules of a plot
    floor_area_ratio: Optional[float] = Field(
        None, gt=0.0, description="Massing: floor area ratio (floor area / plot area); empty: no limit")
    site_coverage: Optional[float] = Field(
        None, gt=0.0, le=1.0,
        description="Massing: largest share (0-1] of the plot the building's footprint may cover; empty: no limit")
    height_limit: Optional[float] = Field(
        None, gt=0.0, description="Massing: no floor's top above this height over the maximum volume's lowest point (m); empty: none")
    allocation: float = Field(
        0.5, ge=0.0, le=1.0,
        description="Massing: from 0 (vertical: a small footprint of tall stacks) to 1 (spread: the widest footprint allowed)")
    keep_side: Literal["frontage", "interior"] = Field(
        "frontage",
        description="Massing: among equal stacks, 'frontage' removes those deepest behind their facade first, 'interior' those nearest it")
    rules_per_site: bool = Field(
        False, description="Massing: with drawn sites, each site is trimmed to its own rules (site_rules) on its own area; "
                           "false: the sites are one plot")
    site_rules: Optional[dict[str, SiteRules]] = Field(
        None, description="Massing: each drawn site's floor_area_ratio, site_coverage and height_limit by site name, while "
                          "rules_per_site is on; a site without an entry takes the shared ones")
    transfer_shortfall: bool = Field(
        False, description="Massing: with rules_per_site, the floor area the sites short of FAR miss is moved onto the extra the "
                           "envelope holds within the rules of the sites that receive (site_rules receives), the most extra first")
    development_sites: Optional[list[DevelopmentSite]] = Field(
        None, description="Massing: the drawn sites' outlines, for rules_per_site (written by the browser interface's service)")
    plot_area: Optional[float] = Field(
        None, gt=0.0,
        description="Massing: the plot's area (m2) that floor_area_ratio and site_coverage are read against; empty: the maximum "
                    "volume's footprint")

    # thresholding & classification
    threshold: Annotated[Optional[ThresholdSpec], BeforeValidator(_normalize_threshold)] = Field(
        None,
        description=(
            "How to decide which voxels to carve. Canonical form is a mapping "
            "{method: ..., value: ...}; shorthands are accepted and normalized: "
            "'performance_kept' (recommended): the least carving that keeps a share of what "
            "reaches the test surfaces on an empty site (value from the performance_kept "
            "parameter unless given; for the weighted modes but the view mode; needs performance_readout). "
            "A bare number (≥ 0): score cutoff; carve voxels scoring above it "
            "(inspect the score histogram first). It is in the mode's score unit: "
            "for time-based the tolerated shading in m²·h (shaded test-surface area "
            "x duration), for irradiance and benefit the kWh a voxel may block, for "
            "daylight, view and radiative_cooling the m² of fully hidden sky or view. "
            "Unset: mode default (performance_kept for the sky-patch weighted modes, "
            "view_from_height for the view mode, 0 for violation-count modes). "
            "'view_from_height' (view mode only): every test point at or above a height "
            "keeps every sight line to the view regions, value from the view_from_height_m "
            "parameter unless given. 'view_kept' "
            "(view mode only): the least carving that keeps a share of the view, "
            "value from the view_kept parameter unless given. The field keeps what was written (None or a "
            "ThresholdSpec); UserConfig.resolved_threshold() gives the strategy "
            "applied, which thresholding records in its manifest."
        ),
    )
    performance_kept: float = Field(
        0.7,
        gt=0.0,
        le=1.0,
        description=(
            "daylight, irradiance, benefit and radiative_cooling: the performance the carving "
            "must keep (above 0, at most 1): what reaches the test surfaces, as a share of what "
            "they would receive with the site empty. Higher values remove more volume. Used by "
            "the performance_kept threshold method when the threshold gives no value of its own, "
            "which includes the default of these modes: thresholding finds the least carving that "
            "keeps this share. Set explicitly where it is not used, it gives a warning."
        ),
    )
    view_kept: float = Field(
        0.75,
        gt=0.0,
        le=1.0,
        description=(
            "view mode: the share of the view to keep (above 0, at most 1), of the view the "
            "test points would have toward the view regions on an empty site. Used by the "
            "view_kept threshold method when the threshold gives no value of its own: "
            "thresholding finds the least carving that keeps this share."
        ),
    )
    view_from_height_m: float = Field(
        0.0,
        ge=0.0,
        description=(
            "view mode: the height (m above the lowest test point) from which every test point "
            "keeps every sight line it has to the view regions; the points below are not "
            "counted, and 0 counts every point. Used by the view_from_height threshold method "
            "when the threshold gives no value of its own, which includes the default of the "
            "view mode."
        ),
    )
    # benefit parameters
    balance_temperature: float = Field(
        15.0,
        description=(
            "Free-running balance-point temperature (°C) for benefit mode: "
            "solar gains are credited only in hours with outdoor temperature "
            "below balance_temperature - balance_offset. Default 15 follows "
            "Ladybug (typical range: ~12 commercial to ~18 residential; "
            "older, poorly insulated stock can sit higher). Derive "
            "project-specific values with the Honeybee/E+ balance-point "
            "workflow."
        ),
    )
    balance_offset: float = Field(
        2.0, ge=0.0,
        description=(
            "Half the width (°C) of the dead band for benefit mode, which lies "
            "on both sides of balance_temperature: hours colder than "
            "balance_temperature - balance_offset are credited, and with "
            "include_harm hours warmer than balance_temperature + "
            "balance_offset count against the sun; hours inside the band "
            "count neither way. Must be >= 0 (0 = no dead band)."
        ),
    )
    simulated_weights_path: Optional[str] = Field(
        None,
        description=(
            "benefit mode only: path to a simulated_weights.json artifact "
            "(generate with `usc simulate-weights`). When set, the balance-point "
            "hour filter is replaced by the artifact's physics-derived "
            "hourly weights: the sky of each hour is computed and "
            "multiplied by benefit[t], and with include_harm the same with "
            "harm[t] is subtracted (clipped at zero). "
            "balance_temperature and balance_offset are then unused. "
            "None (default) = the built-in balance-point filter."
        ),
    )
    include_harm: bool = Field(
        False,
        description=(
            "benefit mode only, experimental. False (default): weights use "
            "the heating-benefit formula: radiation of cold hours only; warm "
            "hours in the analysis period contribute nothing, so the result "
            "does not depend on how much warm season the period includes "
            "(recommended). True: follow Ladybug's composite radiation-benefit "
            "concept: hot-hour (T > balance + offset) radiation is subtracted "
            "per sky patch and the result clipped at zero. Results then depend "
            "on how much of the warm season the analysis period includes, and "
            "patches whose summer harm exceeds winter benefit drop to zero "
            "weight. Voxels that block the reduced patches score less, so they "
            "can stay. Weights never go negative, so a patch with more harm than "
            "benefit takes nothing from the score of the other patches."
        ),
    )

    # misc
    performance_readout: bool = Field(
        True,
        description=(
            "Write what thresholding needs to carve by the performance to keep and to report the "
            "performance and the volume of a carving (weighted modes)"
        ),
    )
    diagnostics: bool = Field(
        False,
        description=(
            "Include detailed score statistics (median, std, percentiles) in the "
            "per-stage diagnostics JSON. Basic statistics (count, min, max, mean) "
            "and timings are always written; the detailed set adds sorting passes "
            "over the full score volume, which is slow on large grids."
        ),
    )
    diagnostic_plots: bool = Field(
        False,
        description=(
            "Generate diagnostic plot images (score histogram, sky patch weight/intensity plots, "
            "threshold histogram). When False (default), only JSON diagnostics are written "
            "and matplotlib is not used."
        ),
    )
    device: str = Field('auto', description="Compute device: 'auto', 'cpu', or 'cuda'")

    # tilted_plane parameter
    tilted_plane_angle_deg: Optional[Union[float, List[float]]] = Field(
        None,
        description=(
            "tilted_plane mode: tilt of the limiting plane above the horizontal, in degrees. "
            "Either a single number applied to all test surfaces, or a list of 8 numbers "
            "[N, NE, E, SE, S, SW, W, NW] chosen by the compass direction each test "
            "surface faces (taking north_deg into account)."
        ),
    )

    # view parameter
    view_regions: Optional[List[ViewRegion]] = Field(
        None,
        description=(
            "view mode: the regions of the view to keep, each with a name and an outline of "
            "[bearing, altitude] corners in degrees (bearing clockwise from north, altitude "
            "-90 to 90). Optional starts_at_m (things nearer than this do not count as the "
            "view), level_m and colour."
        ),
    )
    view_targets: Optional[List[ViewTarget]] = Field(
        None,
        description=(
            "view mode: surfaces to keep in sight, given as geometry, in place of view_regions: each a name and the path "
            "of a surface file. Sight lines run from the test points to samples on the targets and end there; the view "
            "kept is the share of the targets' surface still seen. A face counts from the side its normal points to."
        ),
    )

    @field_validator("view_targets")
    @classmethod
    def _target_names_are_unique(cls, v: Optional[List[ViewTarget]]) -> Optional[List[ViewTarget]]:
        names = [target.name for target in v or []]
        twice = sorted({name for name in names if names.count(name) > 1})
        if twice:
            raise ValueError(f"view_targets: each target needs a name of its own; given more than once: {', '.join(twice)}")
        return v
    sky_obstacles: Optional[List[SkyObstacle]] = Field(
        None,
        description=(
            "Directions that block sun and sky for every test point in every mode but view and tilted_plane: things too far "
            "away to model as context. Each a name and outlines of [bearing, altitude] corners in degrees."
        ),
    )

    @field_validator("sky_obstacles")
    @classmethod
    def _no_obstacles_is_none(cls, v: Optional[List[SkyObstacle]]) -> Optional[List[SkyObstacle]]:
        return v or None

    viewpoint: Literal["standing", "surface"] = Field(
        "surface",
        description=(
            "view mode: where the sight lines start. surface: at the test surface, toward what is in front of it (a facade or "
            "a window). standing: at the eyes of a person standing on it, person_height_m above it, in every direction"
        ),
    )
    person_height_m: float = Field(
        DEFAULT_PERSON_HEIGHT_M,
        gt=0.0,
        le=MAX_PERSON_HEIGHT_M,
        description="view mode with viewpoint standing: the height of the person's eyes above the test surface (m)",
    )
    standing_max_slope_deg: float = Field(
        DEFAULT_STANDING_SLOPE_DEG,
        ge=0.0,
        le=90.0,
        description=(
            "view mode: test surfaces at most this far from level (degrees) suit a standing person, steeper ones a facade or "
            "window. With viewpoint standing the steeper ones are left out; with surface the flatter ones give a warning"
        ),
    )
    protect_hidden_views: bool = Field(
        False,
        description=(
            "view mode: also protect the views that existing buildings already hide. On: the context hides no sight "
            "line of this criterion, while the terrain and each region's starts_at_m still do. The context still "
            "removes its voxels and counts as solid. Off: a view the context already hides does not count"
        ),
    )

    @field_validator('mode')
    def _validate_mode(cls, v: str) -> str:
        if v not in ALL_MODE_NAMES:
            raise ValueError(f"mode must be one of {sorted(ALL_MODE_NAMES)}")
        if v in EXPERIMENTAL_MODES:
            report_issue(
                "experimental_mode",
                f"Mode '{v}' is experimental and may change or be removed in future versions.",
            )
        return v

    @field_validator('sun_steps_per_hour')
    def _validate_sun_steps(cls, v: int) -> int:
        if v not in SUN_STEPS_PER_HOUR:
            raise SettingsCheckError(f"sun_steps_per_hour must be one of {SUN_STEPS_PER_HOUR} (Ladybug timesteps)", ("sun_steps_per_hour",))
        return v

    @field_validator('device')
    def _validate_device(cls, v: str) -> str:
        opts = {'auto', 'cpu', 'cuda'}
        if v not in opts:
            raise SettingsCheckError(f"device must be one of {opts}", ("device",))
        return v

    def resolved_threshold(self) -> ThresholdSpec:
        """The thresholding strategy this config applies; see :func:`resolve_threshold`."""
        return resolve_threshold(self.mode, self.threshold, view_kept=self.view_kept, view_from_height_m=self.view_from_height_m,
                                 performance_kept=self.performance_kept)

    @model_validator(mode='after')
    def _check_threshold(self) -> 'UserConfig':
        """Check ``threshold`` against the mode and, under performance_kept,
        that ``performance_readout`` is on; warn about an unused
        ``performance_kept``, ``view_kept`` or ``view_from_height_m``, and
        about a ``score_smoothing`` above 0 under ``view_from_height``.

        ``threshold`` keeps the value as written (None = the mode default),
        so a dumped config loads back with the same meaning; the strategy
        is resolved by :meth:`resolved_threshold`.  An explicit
        ``performance_kept`` that the resolved strategy does not read gives
        a warning.
        """
        spec = self.resolved_threshold()  # raises for a method the mode cannot use
        if spec.method == "performance_kept" and not self.performance_readout:
            raise SettingsCheckError(
                f"mode '{self.mode}' carves by the performance to keep (performance_kept), which needs the performance "
                f"measure. Switch performance_readout on, or give a numeric threshold (a score cutoff).",
                ("performance_kept", "performance_readout"),
            )
        if (spec.method == "performance_kept" and self.threshold is not None and self.threshold.value is not None
                and "performance_kept" in self.model_fields_set and spec.value != self.performance_kept):
            report_issue(
                "threshold_value_disagrees",
                f"threshold value {spec.value} and performance_kept={self.performance_kept} "
                f"disagree; using the threshold value {spec.value}.",
                setting="performance_kept",
            )
        elif spec.method != "performance_kept" and "performance_kept" in self.model_fields_set:
            report_issue(
                "performance_kept_unused",
                f"performance_kept={self.performance_kept} is unused: mode '{self.mode}' "
                f"thresholds with '{spec}'.",
            )
        if (spec.method == "view_kept" and self.threshold is not None and self.threshold.value is not None
                and "view_kept" in self.model_fields_set and spec.value != self.view_kept):
            report_issue(
                "threshold_value_disagrees",
                f"threshold value {spec.value} and view_kept={self.view_kept} "
                f"disagree; using the threshold value {spec.value}.",
                setting="view_kept",
            )
        elif spec.method != "view_kept" and "view_kept" in self.model_fields_set:
            report_issue(
                "view_kept_unused",
                f"view_kept={self.view_kept} is unused: mode '{self.mode}' "
                f"thresholds with '{spec}'.",
            )
        height_set = "view_from_height_m" in self.model_fields_set and self.view_from_height_m != 0.0
        if (spec.method == "view_from_height" and self.threshold is not None and self.threshold.value is not None
                and height_set and spec.value != self.view_from_height_m):
            report_issue(
                "threshold_value_disagrees",
                f"threshold value {spec.value} and view_from_height_m={self.view_from_height_m} "
                f"disagree; using the threshold value {spec.value}.",
                setting="view_from_height_m",
            )
        elif spec.method != "view_from_height" and height_set:
            report_issue(
                "view_from_height_unused",
                f"view_from_height_m={self.view_from_height_m} is unused: mode '{self.mode}' "
                f"thresholds with '{spec}'.",
            )
        if spec.method == "view_from_height" and self.score_smoothing is not None and self.score_smoothing > 0:
            report_issue(
                "score_smoothing_unused",
                f"score_smoothing={self.score_smoothing} is unused: mode '{self.mode}' thresholds with '{spec}', "
                f"which cuts heights, not scores.",
            )
        return self

    @model_validator(mode='after')
    def _check_mode_requirements(self) -> 'UserConfig':
        """Require the EPW and the analysis period where the mode uses them."""
        check_location_settings(self.latitude, self.longitude, self.time_zone)
        if self.mode in ("irradiance", "benefit"):
            check_sky_matrix_time_zone(self.time_zone, f"mode '{self.mode}'")
        if self.mode in MODES_NEEDING_EPW and not self.epw_path:
            if MODES[self.mode].sun_position_only:
                if site_of(self) is None:
                    raise SettingsCheckError(f"mode '{self.mode}' requires epw_path or latitude, longitude and time_zone",
                                             code="location_missing", mode=self.mode)
            else:
                raise SettingsCheckError(f"mode '{self.mode}' requires epw_path", code="weather_file_missing", mode=self.mode)
        if self.mode in MODES_NEEDING_PERIOD:
            period_fields = {
                'start_month': self.start_month, 'start_day': self.start_day,
                'start_hour': self.start_hour, 'end_month': self.end_month,
                'end_day': self.end_day, 'end_hour': self.end_hour,
            }
            missing = [k for k, v in period_fields.items() if v is None]
            if missing:
                raise SettingsCheckError(
                    f"mode '{self.mode}' requires analysis period fields: {', '.join(missing)}",
                    tuple(missing), "analysis_period_incomplete", mode=self.mode,
                )
        return self

    @model_validator(mode='after')
    def _warn_ignored_fields(self) -> 'UserConfig':
        """Warn about mode-specific settings the chosen mode does not use."""
        used = MODES[self.mode].extra_params
        ignored = sorted((self.model_fields_set & _MODE_SPECIFIC_FIELDS) - used)
        if ignored:
            report_issue(
                "settings_unused_by_mode",
                f"mode '{self.mode}' does not use: {', '.join(ignored)} (ignored)",
                settings=ignored,
            )
        return self

    @model_validator(mode='after')
    def _check_time_basis(self) -> 'UserConfig':
        """Refuse a clock other than standard time in a mode whose analysis hours select EPW records.

        The EPW's hourly records are in local standard time, so irradiance and
        benefit cannot read their period in another clock. The modes with no
        analysis period ignore ``time_basis`` with the usual warning.
        """
        if (self.time_basis != "standard" and self.mode in MODES_NEEDING_PERIOD
                and "time_basis" not in MODES[self.mode].extra_params):
            raise SettingsCheckError(
                f"time_basis '{self.time_basis}' is only valid for mode 'time-based' (got mode "
                f"'{self.mode}', whose hourly EPW records are in local standard time)",
                ("time_basis",),
            )
        return self

    @model_validator(mode='after')
    def _check_simulated_weights_path(self) -> 'UserConfig':
        if self.simulated_weights_path is not None:
            if self.mode != "benefit":
                raise SettingsCheckError(
                    "simulated_weights_path is only valid for mode 'benefit' "
                    f"(got mode '{self.mode}')",
                    ("simulated_weights_path",),
                )
            if {"balance_temperature", "balance_offset"} & self.model_fields_set:
                report_issue(
                    "balance_point_unused",
                    "balance_temperature/balance_offset are unused when "
                    "simulated_weights_path is set; the artifact's hourly weights "
                    "replace the balance-point filter.",
                )
        return self

    @model_validator(mode='after')
    def _check_calendar_dates(self) -> 'UserConfig':
        """Validate that month/day combinations are real calendar dates."""
        for prefix in ("start", "end"):
            month = getattr(self, f"{prefix}_month")
            day = getattr(self, f"{prefix}_day")
            if month is not None and day is not None:
                max_day = calendar.monthrange(2001, month)[1]  # non-leap year
                if day > max_day:
                    raise SettingsCheckError(
                        f"{prefix}_day={day} is invalid for month {month} "
                        f"(max {max_day} days)",
                        (f"{prefix}_day",), "day_not_in_month", day=day, month=month, days_in_month=max_day,
                    )
        return self

    @model_validator(mode='after')
    def _check_tilted_plane(self) -> 'UserConfig':
        if self.mode == 'tilted_plane':
            spec = self.tilted_plane_angle_deg
            if spec is None:
                raise SettingsCheckError("tilted_plane requires tilted_plane_angle_deg as a float or a list of 8 floats",
                                         ("tilted_plane_angle_deg",))
            if isinstance(spec, (list, tuple)):
                if len(spec) != 8:
                    raise SettingsCheckError("tilted_plane_angle_deg must have length 8 [N, NE, E, SE, S, SW, W, NW]",
                                             ("tilted_plane_angle_deg",))
                try:
                    self.tilted_plane_angle_deg = [float(x) for x in spec]
                except (TypeError, ValueError):
                    raise SettingsCheckError("tilted_plane_angle_deg list must contain numeric values", ("tilted_plane_angle_deg",))
            elif not isinstance(spec, (int, float)):
                raise SettingsCheckError("tilted_plane_angle_deg must be a number or an 8-length list", ("tilted_plane_angle_deg",))
        return self

    @model_validator(mode='after')
    def _check_view_regions(self) -> 'UserConfig':
        """A view criterion looks either at regions (distant features) or at targets (surfaces), never both."""
        if self.mode != 'view':
            return self
        if self.view_regions and self.view_targets:
            raise SettingsCheckError("view mode takes view_regions or view_targets, not both: a criterion looks either at distant "
                                     "regions or at target surfaces; put the other kind in a criterion of its own",
                                     ("view_regions", "view_targets"))
        if not self.view_regions and not self.view_targets:
            raise SettingsCheckError("view mode requires view_regions (at least one region with an outline) or view_targets "
                                     "(at least one target surface)", ("view_regions", "view_targets"))
        return self

    @model_validator(mode='after')
    def _check_sampling_and_batches(self) -> 'UserConfig':
        if self.grid_step is not None and self.grid_step > self.voxel_size:
            raise SettingsCheckError(
                f"grid_step ({self.grid_step:g} m) must be ≤ voxel_size ({self.voxel_size:g} m). "
                "Increase voxel_size or decrease grid_step.",
                ("grid_step", "voxel_size"),
            )
        try:
            safe_max = int(os.environ.get("USC_MAX_RAY_BATCH", "2000000"))
        except ValueError:
            safe_max = 2_000_000
        if self.ray_batch_size > safe_max:
            report_issue(
                "ray_batch_size_clamped",
                f"ray_batch_size={self.ray_batch_size} is too large; clamping to {safe_max}.",
                lowered_to=safe_max,
            )
            self.ray_batch_size = safe_max
        return self


# ---------- Stage manifests ----------
# Manifests hold only the fields a downstream stage reads. Provenance and
# statistics go to each stage's diagnostics/diagnostic.json instead.
#
# Every manifest has a ``run_id`` (random, new on every run of that stage);
# a downstream manifest also records the ``run_id`` of the upstream manifest
# it was built from, so a consumer can tell that the upstream was re-run.
# Paths are stored relative to the manifest's own folder with forward
# slashes (the absolute path when no relative one exists).

class StageManifest(BaseModel):
    """What the manifest of every stage holds."""

    run_id: str
    # The version of the package that ran the stage, filled in when the manifest is written (_stage_io.commit_manifest); None in a
    # manifest from before 0.12.4. For tracing a result back: no stage reads it.
    usc_version: Optional[str] = None


class PreprocessingManifest(StageManifest):
    """Manifest written by preprocessing, read by thresholding and exporting."""

    scores_path: str
    scores_kind: Literal["weighted_sum", "violation_count"]
    shape: Tuple[int, int, int]
    origin: Tuple[float, float, float]
    voxel_size: float
    mode: str
    voxel_grid_path: str
    # Absent in the violation-count modes, which have no sky patches.
    patch_weights_path: Optional[str] = None
    sample_point_count: int
    # The sample spacing on the test surfaces the run used (resolve_grid_step).
    grid_step: float
    # The unit of the scores (mode_registry score_unit: "kWh", "m²", "m²·h").
    score_unit: str
    # The max volume's plan projection in world xy; massing reads it.
    footprint_path: str
    # The test surfaces the sampling left out, with the reason (world coordinates); None when none was.
    skipped_surfaces_path: Optional[str] = None
    # The view mode's view measure (view_measure.ViewMeasure); None in the other modes.
    view_measure_path: Optional[str] = None
    # The performance measure (performance_measure.PerformanceMeasure) of daylight, irradiance, benefit and
    # radiative_cooling; None in the other modes and with performance_readout off.
    performance_measure_path: Optional[str] = None
    # The view mode's height field (per voxel, the height of the highest test point whose sight line crosses it) and
    # the highest test point above the lowest, in metres; None in the other modes.
    view_heights_path: Optional[str] = None
    view_points_top_m: Optional[float] = None
    # The max volume's lowest and highest points (world z): massing starts the
    # ground floor at the lowest and ends the floors at or below the highest.
    max_volume_lowest_z: float
    max_volume_highest_z: float
    # The optional context and terrain meshes the run used; None when absent.
    context_path: Optional[str] = None
    terrain_path: Optional[str] = None

class ThresholdingManifest(StageManifest):
    """Manifest written by thresholding, read by exporting and massing."""

    mask_path: str
    # The values the cutoff is applied to (float32, the grid shape).
    scores_compared_with_cutoff_path: str
    upstream_manifest: str
    upstream_run_id: str
    # The settings this run applied after resolving the config's "None =
    # auto" values: the threshold strategy (not the score-dependent
    # cutoff), the score smoothing radius in meters (0 = none) and the
    # slope limit (None = off).
    resolved_threshold: ThresholdSpec
    score_smoothing_m: float
    max_slope_deg: Optional[float]
    # The previous criterion's thresholding manifest (relative to this manifest's folder) and run id when this run
    # decided only among the voxels it kept; None for a first or only criterion.
    after_manifest: Optional[str] = None
    after_run_id: Optional[str] = None
    # The kept volume this run never carved (kept_volume_path), None for none.
    kept_volume_path: Optional[str] = None
    # The view mode's open weight per view cell on an empty site and through the mask, with each cell's directions;
    # None in the other modes and from a preprocessing run that did not store the empty site's per cell.
    view_cells_open_path: Optional[str] = None

class ExportingManifest(StageManifest):
    """Manifest written by exporting."""

    mesh_path: str
    upstream_manifest: str
    upstream_run_id: str

class MassingManifest(StageManifest):
    """Manifest written by massing."""

    plates_path: str
    # The plates as OBJ with one named part per plate, written in every run.
    mesh_path: str
    # The plates in final_mesh_format; the same file as mesh_path for OBJ.
    export_mesh_path: str
    # With a transfer between sites, the plates and the floors received in one mesh, which a study of the massing traces;
    # None without floors received, when the plates are all that stands.
    standing_mesh_path: Optional[str] = None
    upstream_manifest: str
    upstream_run_id: str
