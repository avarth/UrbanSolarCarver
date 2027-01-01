"""Give each stage its settings and find the stages that must run again.

A stage is one of the four steps of a run: preprocessing, thresholding,
exporting and massing. Each has a class here with the settings that it reads.
`RunOptions` holds the settings that do not change a result.

The effective values of a stage are its settings, prepared for a comparison.
Most settings without an effect are left out, and most empty settings are
replaced by the values that the run uses for them. Two configs with the same
effective values give the same result for the same input files. The reverse does
not always hold: `edge_taper`, for example, stays for sun hours, which ignore
it. `stages_to_rerun` compares the effective values of two configs.

The module must not import `api_core`, which would import torch. The command
line and the local web service use this module and must start without torch.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable, List, Optional, Union

import numpy as np
from pydantic import BaseModel, ConfigDict

from .mode_registry import MODES
from .pydantic_schemas import (
    _MODE_SPECIFIC_FIELDS, AUTOMATIC_SMOOTHING_VOXELS, DevelopmentSite, SiteRules, SkyObstacle, ThresholdSpec, UserConfig,
    ViewRegion, ViewTarget,
    resolve_grid_step, resolve_max_slope_deg, resolve_threshold,
)
from .view_regions import outlines_of

PIPELINE_STAGES = ("preprocessing", "thresholding", "exporting", "massing")


def stage_folder(run_folder: Union[Path, str], stage: str) -> Path:
    """Return the folder of a stage inside the folder of a run."""
    return Path(run_folder) / stage

# Stages whose results no other stage reads.
_LEAF_STAGES = ("exporting", "massing")

# For each stage, itself and the earlier stages whose results it needs.
_STAGES_NEEDED_BY = {
    "preprocessing": ("preprocessing",),
    "thresholding": ("preprocessing", "thresholding"),
    "exporting": ("preprocessing", "thresholding", "exporting"),
    "massing": ("preprocessing", "thresholding", "massing"),
}


def stages_needed_for(produce: Iterable[str]) -> List[str]:
    """Return the stages needed for some results, in the order of a run.

    Parameters
    ----------
    produce : iterable of str
        Stages whose results are wanted.

    Returns
    -------
    list of str
        These stages and all stages before them whose results they read.

    Raises
    ------
    ValueError
        If a name is not in `PIPELINE_STAGES`.
    """
    produced = set(produce)
    unknown = produced - set(PIPELINE_STAGES)
    if unknown:
        raise ValueError(
            f"unknown stage(s) {sorted(unknown)}; expected names from {list(PIPELINE_STAGES)}")
    needed = set().union(*(_STAGES_NEEDED_BY[name] for name in produced)) if produced else set()
    return [name for name in PIPELINE_STAGES if name in needed]


def requested_smoothing_radius_m(kind: str, voxel_size: float, score_smoothing: Optional[float]) -> float:
    """Return the radius of the score smoothing that the settings ask for.

    Score smoothing replaces each score by a weighted mean of the scores around
    it (see `apply_score_smoothing`).

    Parameters
    ----------
    kind : {'weighted_sum', 'violation_count'}
        Kind of the scores. Scores that count rays are not smoothed.
    voxel_size : float
        Length of the side of a voxel in metres.
    score_smoothing : float or None
        The setting: a radius in metres, 0 for no smoothing, or None for
        `AUTOMATIC_SMOOTHING_VOXELS` times the voxel size.

    Returns
    -------
    float
        Radius in metres. It is the standard deviation of the normal
        distribution that gives the weights. 0 for no smoothing, also if
        `voxel_size` is not above 0.
    """
    if kind != "weighted_sum" or not voxel_size or voxel_size <= 0:
        return 0.0
    if score_smoothing is None:
        return AUTOMATIC_SMOOTHING_VOXELS * voxel_size
    if score_smoothing > 0:
        return float(score_smoothing)
    return 0.0


def applied_smoothing_radius_m(kind: str, voxel_size: float, score_smoothing: Optional[float]) -> float:
    """Return the radius of the score smoothing that a run applies.

    It is the radius of `requested_smoothing_radius_m`, limited to 0.5 to 8
    voxels. The source of these limits is not documented. The parameters are the
    same. The result is in metres, and 0 for no smoothing.
    """
    requested_m = requested_smoothing_radius_m(kind, voxel_size, score_smoothing)
    if requested_m <= 0:
        return 0.0
    requested_voxels = requested_m / voxel_size
    clipped_voxels = float(np.clip(requested_voxels, 0.5, 8.0))
    if clipped_voxels == requested_voxels:
        return requested_m
    return clipped_voxels * voxel_size


def has_performance_measure(mode: str) -> bool:
    """Return whether a mode can have a performance measure.

    The performance measure is a file of preprocessing. Thresholding calculates
    from it the share of sun or sky that is kept (see the section Files of
    api_core/preprocessing.py). The modes that can have one are daylight,
    irradiance, benefit and radiative cooling. The file is written if the
    setting `performance_readout` is on.
    """
    return MODES[mode].score_kind == "weighted_sum" and mode != "view"


class _StageSettings(BaseModel):
    """Base class of the settings of one stage."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    @classmethod
    def from_config(cls, config: UserConfig):
        """Return the settings of this class from a config."""
        return cls(**{name: getattr(config, name) for name in cls.model_fields})


class PreprocessingSettings(_StageSettings):
    """Settings that preprocessing reads.

    They have the names and meanings of `UserConfig`, but `grid_step` is never
    empty.
    """
    max_volume_path: str
    test_surface_path: str
    context_path: Optional[str]
    terrain_path: Optional[str]
    context_blocks_rays: bool
    epw_path: Optional[str]
    start_month: Optional[int]
    start_day: Optional[int]
    start_hour: Optional[int]
    end_month: Optional[int]
    end_day: Optional[int]
    end_hour: Optional[int]
    mode: str
    voxel_size: float
    grid_step: float
    margin_frac: float
    edge_taper: float
    ray_length: float
    rays_per_patch: int
    min_altitude: float
    sun_steps_per_hour: int
    time_basis: str
    north_deg: float
    latitude: Optional[float]
    longitude: Optional[float]
    time_zone: Optional[float]
    dew_point_celsius: float
    bliss_k: float
    min_sky_elevation_deg: float
    balance_temperature: float
    balance_offset: float
    simulated_weights_path: Optional[str]
    include_harm: bool
    tilted_plane_angle_deg: Optional[Union[float, List[float]]]
    view_regions: Optional[List[ViewRegion]]
    view_targets: Optional[List[ViewTarget]]
    protect_hidden_views: bool
    viewpoint: str
    person_height_m: float
    standing_max_slope_deg: float
    sky_obstacles: Optional[List[SkyObstacle]]
    performance_readout: bool

    @classmethod
    def from_config(cls, config: UserConfig):
        """Return the settings of this class from a config.

        An empty `grid_step` is replaced by the value used for it.
        """
        values = {name: getattr(config, name) for name in cls.model_fields}
        values["grid_step"] = resolve_grid_step(config.grid_step, config.voxel_size)
        return cls(**values)

    def effective_values(self) -> dict:
        """Return the settings that can change the result, by name.

        Left out are:

        - settings that `ModeSpec.extra_params` names for other modes and not
          for this one;
        - `context_blocks_rays`, if there is no context and no terrain, or for
          the angle rule, which ignores them as obstacles;
        - `rays_per_patch` for view targets, where each sight line is a single
          ray;
        - `person_height_m` and `standing_max_slope_deg`, if the view is not
          that of a standing person. The height is then not used, and the slope
          only leads to a warning;
        - the location, for the modes without sun or weather;
        - `performance_readout`, for the modes without a performance measure;
        - `sky_obstacles`, for the view and the angle rule, which ignore them;
        - names and colours of view regions, view targets and obstacles.
        """
        unread = set(_MODE_SPECIFIC_FIELDS - MODES[self.mode].extra_params)
        if (self.context_path is None and self.terrain_path is None) or self.mode == "tilted_plane":
            unread.add("context_blocks_rays")
        if self.mode == "view" and self.view_targets:
            unread.add("rays_per_patch")
        if self.viewpoint != "standing":
            unread.update({"person_height_m", "standing_max_slope_deg"})
        if not MODES[self.mode].needs_epw:
            unread.update({"latitude", "longitude", "time_zone"})
        if not has_performance_measure(self.mode):
            unread.add("performance_readout")
        values = {name: value for name, value in self.model_dump().items() if name not in unread}
        if self.mode in ("view", "tilted_plane"):
            # These two modes ignore far obstacles.
            values.pop("sky_obstacles", None)
        elif values.get("sky_obstacles"):
            values["sky_obstacles"] = [{"outlines": obstacle["outlines"]} for obstacle in values["sky_obstacles"]]
        if values.get("view_regions"):
            # The outline of a region can be given as `outline` or in
            # `outlines`. Here it is always in `outlines`, so that both forms
            # compare as equal.
            values["view_regions"] = [
                {**{k: v for k, v in region.items() if k not in ("colour", "name", "outline", "outlines")},
                 "outlines": outlines_of(region)}
                for region in values["view_regions"]]
        if values.get("view_targets"):
            values["view_targets"] = [{"path": target["path"]} for target in values["view_targets"]]
        return values


class ThresholdingSettings(_StageSettings):
    """Settings that thresholding reads.

    All of them belong to one criterion, except `kept_volume_path`, which the
    criteria of a chain share.
    """
    threshold: Optional[ThresholdSpec]
    performance_kept: float
    view_kept: float
    view_from_height_m: float
    score_smoothing: Optional[float]
    carve_above: bool
    carve_above_min_consecutive: int
    max_slope_deg: Optional[float]
    kept_volume_path: Optional[str]

    def effective_values(self, mode: str, voxel_size: float) -> dict:
        """Return the values with which thresholding runs, by name.

        The threshold, the smoothing radius in metres and the slope limit are
        those that the run applies. The radius is 0 under `view_from_height`,
        which compares heights and not scores. The kept volume is included only
        if there is one.
        """
        threshold = resolve_threshold(mode, self.threshold, view_kept=self.view_kept,
                                      view_from_height_m=self.view_from_height_m, performance_kept=self.performance_kept)
        values = {
            "threshold": threshold.model_dump(),
            "score_smoothing_m": 0.0 if threshold.method == "view_from_height" else applied_smoothing_radius_m(
                MODES[mode].score_kind, voxel_size, self.score_smoothing),
            "max_slope_deg": resolve_max_slope_deg(mode, self.max_slope_deg),
            "carve_above": self.carve_above,
            "carve_above_min_consecutive": self.carve_above_min_consecutive,
        }
        if self.kept_volume_path is not None:
            values["kept_volume_path"] = self.kept_volume_path
        return values


class ExportingSettings(_StageSettings):
    """Settings that exporting reads."""
    final_mesh_format: str
    apply_smoothing: bool
    min_voxels: int
    min_face_count: int
    smooth_iters: int

    def effective_values(self) -> dict:
        """Return the settings that change the exported mesh, by name.

        `smooth_iters` is left out if `apply_smoothing` is off.
        """
        values = self.model_dump()
        if not self.apply_smoothing:
            del values["smooth_iters"]
        return values


class MassingSettings(_StageSettings):
    """Settings that massing reads.

    `final_mesh_format` is also a setting of exporting, because both stages
    write a mesh in this format. If it changes, both must run again.
    """
    final_mesh_format: str
    ground_floor_height: float
    floor_height: float
    min_plate_dimension: float
    plate_tolerance: float
    plate_stacking: str
    floor_area_ratio: float | None = None
    site_coverage: float | None = None
    height_limit: float | None = None
    allocation: float = 0.5
    keep_side: str = "frontage"
    plot_area: float | None = None
    rules_per_site: bool = False
    site_rules: dict[str, SiteRules] | None = None
    transfer_shortfall: bool = False
    development_sites: list[DevelopmentSite] | None = None

    def effective_values(self) -> dict:
        """Return all settings by name."""
        return self.model_dump()


class RunOptions(_StageSettings):
    """Settings that do not change the results of the stages.

    They are never compared. `max_study_points` applies only to the studies in
    Simulate.
    """
    out_dir: str
    device: str
    ray_batch_size: int
    max_study_points: int
    diagnostics: bool
    diagnostic_plots: bool


def stages_to_rerun(previous_config: Optional[UserConfig], new_config: UserConfig,
                    produce: Iterable[str]) -> List[str]:
    """Return the stages that must run to bring some results up to date.

    If the effective values of a stage differ between the two configs, the stage
    must run again, together with the later stages that use its result. The
    function does not check whether an input file has changed or whether a stage
    has ever run.

    Parameters
    ----------
    previous_config : UserConfig or None
        Config of the existing results. None if there are none, which makes all
        needed stages run.
    new_config : UserConfig
    produce : iterable of str
        Stages whose results are wanted.

    Returns
    -------
    list of str
        In the order of a run. A stage that is not needed for `produce` is never
        included.

    Raises
    ------
    ValueError
        If a name is not in `PIPELINE_STAGES`.
    """
    produced = set(produce)
    needed = set(stages_needed_for(produced))
    leaves = [name for name in _LEAF_STAGES if name in produced]

    if previous_config is None:
        to_run = needed
    else:
        previous, new = (_effective_values_by_stage(c) for c in (previous_config, new_config))
        if previous["preprocessing"] != new["preprocessing"]:
            to_run = {"preprocessing", "thresholding", *leaves}
        elif previous["thresholding"] != new["thresholding"]:
            to_run = {"thresholding", *leaves}
        else:
            to_run = {name for name in leaves if previous[name] != new[name]}
    return [name for name in PIPELINE_STAGES if name in to_run and name in needed]


def _effective_values_by_stage(config: UserConfig) -> dict:
    return {
        "preprocessing": PreprocessingSettings.from_config(config).effective_values(),
        "thresholding": ThresholdingSettings.from_config(config).effective_values(
            config.mode, config.voxel_size),
        "exporting": ExportingSettings.from_config(config).effective_values(),
        "massing": MassingSettings.from_config(config).effective_values(),
    }
