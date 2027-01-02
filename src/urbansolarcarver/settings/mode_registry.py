"""List the carving modes, with their inputs, units and settings.

A carving mode is a way to score voxels for removal, such as by the hours of sun
or the amount of sky that they block. `MODES` has one entry per mode, and the
sets below it follow from these entries. "The schema" is the class `UserConfig`
in pydantic_schemas.py, which checks the settings.

A new mode needs more than an entry here, for example its weights and its study
in Simulate. docs/adding-settings-and-modes.md lists all places, and those that
no test checks.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Dict, FrozenSet, Literal, Mapping, Optional, Set


@dataclass(frozen=True)
class ModeSpec:
    """Facts about one carving mode.

    The Background of envelope/carving.py explains the terms weight and score.

    Attributes
    ----------
    name : str
        Value of the setting `mode`.
    needs_epw : bool
        Whether the mode reads a weather file. See also `sun_position_only`.
    needs_period : bool
        Whether the mode uses the analysis period.
    score_kind : {'weighted_sum', 'violation_count'}
        Whether a score is calculated from the sum of ray weights or from the
        number of rays. The Notes of `_compute_raw_scores_and_ray_drop` in
        preprocessing.py give the formulas.
    weight_unit : str
        Unit of the weight of a sky patch, as shown to users.
    score_unit : str
        Unit of a score, and so of a cutoff. It is also written into the
        manifest of preprocessing, because scores in old results can have
        another unit.
    extra_params : frozenset of str
        Settings that this mode reads and some other modes do not. The schema
        warns about a setting that the chosen mode does not read.
    experimental : bool
        Whether the schema warns that the mode is experimental.
    description : str
        Description of the mode for users.
    starting_values : Mapping
        Settings of a new config of this mode that differ from the defaults of
        the schema. The example file of the mode in the folder configs has the
        same values. Only the view mode differs: one of its two files has
        another view region, and the other has a view target.
    incidence : bool
        Whether the weight of a ray is multiplied by cos θ, with θ the angle
        between the ray and the normal of the test surface. This is needed if
        the weights are radiation in kWh/m² on a surface that faces the sky
        patch. The product is the radiation on the test surface itself. For
        daylight, the weights are shares of the sky, and only the performance
        (see performance_measure.py) contains cos θ.
    sun_position_only : bool
        Whether the mode takes only the location from the weather file, to find
        the positions of the sun. A typed location can then replace the file.
    """

    name: str
    needs_epw: bool
    needs_period: bool
    score_kind: Literal["weighted_sum", "violation_count"]
    weight_unit: str
    score_unit: str
    extra_params: FrozenSet[str] = field(default_factory=frozenset)
    experimental: bool = False
    description: str = ""
    starting_values: Mapping[str, object] = field(default_factory=dict)
    incidence: bool = False
    sun_position_only: bool = False

    def __post_init__(self):
        # A read-only copy, because all callers share the registry.
        object.__setattr__(self, "starting_values", MappingProxyType(dict(self.starting_values)))


_PERIOD_FIELDS = frozenset({
    "start_month", "start_day", "start_hour",
    "end_month", "end_day", "end_hour",
})

_EPW_AND_PERIOD = frozenset({"epw_path"}) | _PERIOD_FIELDS

# Setting of all modes with weighted scores.
_SKY_PATCH_RAYS = frozenset({"rays_per_patch"})


def _period_values(start_month, start_day, start_hour, end_month, end_day, end_hour):
    """Return the six settings of an analysis period by name."""
    return {
        "start_month": start_month, "start_day": start_day, "start_hour": start_hour,
        "end_month": end_month, "end_day": end_day, "end_hour": end_hour,
    }


MODES: Dict[str, ModeSpec] = {
    "time-based": ModeSpec(
        name="time-based",
        needs_epw=True,
        needs_period=True,
        score_kind="violation_count",
        weight_unit="none (sun positions, no sky patches)",
        score_unit="m²·h",
        extra_params=_EPW_AND_PERIOD | {"min_altitude", "sun_steps_per_hour", "time_basis"},
        description=(
            "Classical solar envelope: traces actual sun-position rays for the "
            "selected hours of year and carves any voxel that shades a test "
            "point during those hours. Requires an analysis period and a location "
            "(a weather file, or latitude, longitude and time_zone)."
        ),
        starting_values=_period_values(12, 21, 10, 12, 21, 14),
        sun_position_only=True,
    ),
    "irradiance": ModeSpec(
        name="irradiance",
        needs_epw=True,
        needs_period=True,
        score_kind="weighted_sum",
        weight_unit="kWh/m²",
        score_unit="kWh",
        extra_params=_EPW_AND_PERIOD | _SKY_PATCH_RAYS,
        description=(
            "Cumulative solar irradiation. Patches weighted by direct + diffuse "
            "radiation from EPW (kWh/m²); a voxel's score is the solar energy it "
            "blocks from the test surfaces over the period (kWh). Requires EPW + "
            "analysis period."
        ),
        starting_values=_period_values(1, 1, 0, 12, 31, 23),
        incidence=True,
    ),
    "benefit": ModeSpec(
        name="benefit",
        needs_epw=True,
        needs_period=True,
        score_kind="weighted_sum",
        weight_unit="kWh/m² (heating benefit)",
        score_unit="kWh",
        extra_params=_EPW_AND_PERIOD | _SKY_PATCH_RAYS | {"balance_temperature",
                                        "balance_offset", "include_harm",
                                        "simulated_weights_path"},
        description=(
            "Solar gains that help heating: the sun of the hours colder than the "
            "balance point minus the dead band, or hourly weights from an ISO 13790 5R1C building "
            "simulation (simulated weights). With include_harm, the sun of warm "
            "hours is subtracted. A voxel's score is the heating-useful solar energy it "
            "blocks (kWh). Requires EPW + analysis period."
        ),
        starting_values=_period_values(10, 15, 7, 4, 15, 19),
        incidence=True,
    ),
    "daylight": ModeSpec(
        name="daylight",
        needs_epw=False,
        needs_period=False,
        score_kind="weighted_sum",
        weight_unit="share of the CIE overcast sky (sums to 1)",
        score_unit="m²",
        extra_params=_SKY_PATCH_RAYS,
        description=(
            "CIE overcast sky obstruction. A voxel's score is the overcast sky it "
            "hides from the test surfaces, in m² of fully hidden sky. "
            "Geometry-only model: no weather data needed. Good for daylight "
            "access studies."
        ),
    ),
    "radiative_cooling": ModeSpec(
        name="radiative_cooling",
        needs_epw=False,
        needs_period=False,
        score_kind="weighted_sum",
        weight_unit="share of the sky's cooling potential (sums to 1)",
        score_unit="m²",
        extra_params=_SKY_PATCH_RAYS | {"dew_point_celsius", "bliss_k", "min_sky_elevation_deg"},
        experimental=True,
        description=(
            "Long-wave radiative cooling potential. Patches weighted by how "
            "little long-wave radiation the clear sky sends back, from a dew "
            "point (no EPW needed); a voxel's "
            "score is the cooling sky it hides, in m² of fully hidden sky. "
            "[Experimental]"
        ),
    ),
    "tilted_plane": ModeSpec(
        name="tilted_plane",
        needs_epw=False,
        needs_period=False,
        score_kind="violation_count",
        weight_unit="none (plane rays, no sky patches)",
        score_unit="rays",
        extra_params=frozenset({"tilted_plane_angle_deg"}),
        description=(
            "Geometric daylight envelope sweep. Carves every voxel above a tilted "
            "plane at user-defined angles. Not a weighted evaluation: it "
            "produces a binary mask. Requires Tilted Plane params."
        ),
        starting_values={"tilted_plane_angle_deg": 45.0},
    ),
    "view": ModeSpec(
        name="view",
        needs_epw=False,
        needs_period=False,
        score_kind="weighted_sum",
        weight_unit="share of the view (sums to 1)",
        score_unit="m²",
        extra_params=_SKY_PATCH_RAYS | {"view_regions", "view_targets", "protect_hidden_views",
                                          "viewpoint", "person_height_m", "standing_max_slope_deg"},
        description=(
            "Views from the test surfaces toward distant features or nearby "
            "targets. A distant feature is a range of bearing and altitude, "
            "such as the sea or a ridge (view_regions). A target is a surface "
            "given as geometry, such as a church or a park (view_targets); its "
            "view is the share of its surface still seen. A voxel's score is "
            "the view it hides from the test surfaces. Geometry-only model: no "
            "weather data needed. Requires view_regions or view_targets, one "
            "kind per criterion."
        ),
        # The mode needs at least one view region or view target. This region is
        # the south quarter of the horizon, 10 degrees high.
        starting_values={"view_regions": [
            {"name": "Region 1", "outline": [[135.0, 0.0], [225.0, 0.0], [225.0, 10.0], [135.0, 10.0]]}]},
    ),
}


def mode_spec(name) -> Optional[ModeSpec]:
    """Return the facts about a mode, or None if there is no such mode.

    `name` can be of any type, because some callers use it before the schema has
    checked the settings.
    """
    return MODES.get(name) if isinstance(name, str) else None


ALL_MODE_NAMES: Set[str] = set(MODES)
EXPERIMENTAL_MODES: Set[str] = {k for k, v in MODES.items() if v.experimental}
MODES_NEEDING_EPW: Set[str] = {k for k, v in MODES.items() if v.needs_epw}
MODES_NEEDING_PERIOD: Set[str] = {k for k, v in MODES.items() if v.needs_period}


# Names of the modes in the app. app/src/mode_tiles.json has them too, and a
# test compares the two.
MODE_LABELS: Dict[str, str] = {
    "tilted_plane": "Angle rule",
    "time-based": "Sun hours",
    "irradiance": "Solar energy",
    "benefit": "Solar heating",
    "daylight": "Daylight",
    "view": "Views",
    "radiative_cooling": "Night cooling",
}
# Names of the carving rules in the run report, by threshold method. They are
# those of the app, except that the app says "Cutoff" for the fixed cutoff. No
# test compares them.
RULE_LABELS: Dict[str, str] = {
    "performance_kept": "Performance to keep",
    "cutoff": "Fixed cutoff",
    "view_kept": "Share of the view",
    "view_from_height": "Whole view",
}


def labelled(key: object, labels: Dict[str, str]) -> str:
    """Return the name in the app and the key in the config, for run reports.

    An example is "Solar energy (`irradiance`)". If `labels` has no name for the
    key, only the key is returned.
    """
    name = labels.get(str(key))
    return str(key) if name is None else f"{name} (`{key}`)"


def rule_label(method: object, mode: object = None) -> str:
    """Return the name of a carving rule in the form of `labelled`.

    For Sun hours, the app has another name for the fixed cutoff.
    """
    if str(method) == "cutoff" and str(mode) == "time-based":
        return f"Shade allowed per voxel (`{method}`)"
    return labelled(method, RULE_LABELS)
