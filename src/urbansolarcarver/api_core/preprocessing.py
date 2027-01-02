"""Score each voxel of the maximum volume by the sun, sky or view it blocks.

This is the first stage of a run. It divides the maximum volume into voxels,
places test points on the test surfaces, and traces rays from them. The next
stage, thresholding, decides from the files written here which voxels to carve.
Thresholding does not need the meshes of this stage, so it can run again with
another threshold without new scores.

Contents
--------
- `preprocessing` checks the input, clears the folder and calls
  `_run_preprocessing`, which does the work. `PreprocessingResult` says where
  the files are.
- `_remove_context_voxels` removes the voxels below the ground and the columns
  that the context occupies.
- `_seen_from` gives the points from which a view is seen.
- `_compute_raw_scores_and_ray_drop` calls the carver of the mode.
- The functions that begin with `_warn_` or `_check_` test the input.

Conventions
-----------
Lengths are in metres and z points up. The calculation uses a local frame, a
coordinate system with its origin at the lowest corner of the box around the
maximum volume. The lowest corner is the one with the smallest x, y and z. The
grid is usually larger than this box, so its own lowest corner can have negative
coordinates. "Coordinates of the model" are those of the input files. Grids are
cubes with res voxels per side. P stands for test points, and V for sky patches,
view cells or samples on view targets. The Background of carving.py explains
these terms, and others such as context and skin.

Sun hours (the mode `time-based`) protects the direct sun on the test surfaces
during a chosen period. The angle rule is the mode `tilted_plane`. The angle
rule removes everything above a plane that rises from the test surfaces at a
given angle. Its rays mark this plane and do not lead to the sun. A sight line
is a ray of the view mode. It goes from a test point, or from the eyes of a
person above it, to a view region or a view target.

Files
-----
All coordinates are those of the model, except in `view_measure.npz` and
`performance_measure.npz`, which use the local frame. `manifest.json` gives the
grid, the unit of the scores, and the paths that later stages need.

- `scores.npy`: (res**3,) float32, the score of each voxel, in the order of
  `voxel_grid.npy` read as a flat array. Empty voxels have scores too.
- `voxel_grid.npy`: (res, res, res) uint8, 1 for the voxels of the maximum
  volume that remain without context and ground.
- `footprint.json`: outline of the maximum volume seen from above, without the
  columns that the context takes. Empty if it could not be computed.
- `test_points.npy`, `test_normals.npy`: (P, 3) arrays. The points lie on the
  test surfaces, also if the view is that of a standing person.
- `skipped_surfaces.json`: the test surfaces without test points. Written only
  if there are any.
- `patch_weights.npy`: (V,) array, the weight of each sky patch, view cell or
  sample. Not written for sun hours and the angle rule.
- `view_measure.npz`: the test points, the view cells or samples, and the sight
  lines that are blocked whatever is built. Thresholding calculates from them
  the view that is kept. View mode only.
- `view_heights.npy`: (res**3,) float32, the height of the highest test point
  with a sight line through the voxel, above the lowest test point. It is
  `carving.VIEW_HEIGHT_NONE` if there is no such line. View mode only.
- `performance_measure.npz`: the test points, the value of each sky patch, and
  the rays that are blocked whatever is built. Thresholding calculates from them
  the performance, the share of sun or sky that the test surfaces keep.
  Daylight, irradiance, benefit and radiative cooling only, and only with
  `performance_readout`.
- `diagnostics/`: numbers, timings and settings of the run, and plots if
  `diagnostic_plots` is on.
"""
from __future__ import annotations
import json, logging, time
from dataclasses import dataclass
from pathlib import Path
from typing import Tuple, Union
import numpy as np
from ..settings.load_config import user_config
from ._util import _resolve_cfg, dump_config_snapshot, ensure_diag, device_summary
from ..compute_device import resolve_compute_device
from ._reporting import remove_run_report
from ._stage_io import begin_stage, commit_manifest, new_run_id, stored_path
from ._diagnostics import (
    PreprocessingPlotInputs, score_statistics, warn_score_anomalies,
    write_preprocessing_diagnostics,
)
from ..geometry import floor_plates
from ..settings.pydantic_schemas import PreprocessingManifest
from ..errors import InputError
from ..run_context import Issue, RunContext, report_issue, stage_context
from ..settings.stage_settings import PreprocessingSettings, RunOptions, has_performance_measure
from ..check_files import slopes_of
from ..envelope.carving import carve_with_sky_patch_rays, carve_with_sun_rays, carve_with_planes
from ..rays.sky_obstacles import obstacle_table
from ..rays.context_geometry import (
    below_ground_cells, build_blocking_mesh, context_occupancy, ground_heights, remove_below_ground,
    remove_context_columns, subtract_columns,
)
from ..geometry.io import is_closed, load_meshes, load_optional_mesh, load_view_targets, validate_inputs
from ..sun_and_sky.sun import sample_period
from ..rays.voxelization import voxelize
from ..geometry.surface_sampling import SkippedSurfaces, sample_surface
from ..settings.mode_registry import MODES, MODES_NEEDING_PERIOD
from ..settings.view_regions import cells_of_run, outlines_of
from ..envelope.view_measure import ViewMeasure
from ..envelope.performance_measure import build_performance_measure
from ..envelope.view_targets import MAX_TARGET_SAMPLES, TARGET_END_OFFSET_M, target_samples

log = logging.getLogger(__name__)

# begin_stage deletes these files of an earlier run. A new output must be added
# here. analysis_mesh.json is no longer written, but old folders can hold one.
_PREPROCESSING_OUTPUTS = (
    "scores.npy", "voxel_grid.npy", "patch_weights.npy", "test_points.npy",
    "test_normals.npy", "analysis_mesh.json", "footprint.json", "skipped_surfaces.json", "view_measure.npz",
    "view_heights.npy", "performance_measure.npz",
    "diagnostics/diagnostic.json", "diagnostics/config_snapshot.json",
    "diagnostics/score_histogram.png", "diagnostics/sky_patch_weights.png",
    "diagnostics/sky_patch_weights_intensity.png", "diagnostics/sky_patch_comparison.png",
)

@dataclass(frozen=True)
class PreprocessingResult:
    """Paths and properties of a finished preprocessing.

    It can be given to `thresholding` in place of the path of the manifest.

    Attributes
    ----------
    out_dir : Path
        Folder of the stage.
    volume_path : Path
        Path of `scores.npy`.
    volume_shape : tuple of int
        Voxels of the grid along x, y and z.
    dtype : str
        Data type of the scores.
    run_id : str
        Identifier of this run. It is new in every run.
    device_info : str
        Description of the graphics card or processor.
    issues : tuple of Issue
        Warnings and notes for the user. They do not stop the run.
    """
    out_dir: Path
    volume_path: Path
    volume_shape: Tuple[int, int, int]
    dtype: str
    run_id: str
    device_info: str = ""
    issues: tuple[Issue, ...] = ()
    @property
    def manifest_path(self) -> Path:
       """Return the path of the manifest, which the next stage reads."""
       return self.out_dir / "manifest.json"
    def __fspath__(self) -> str:
        return str(self.manifest_path)

def _check_radiative_cooling_surface(norms: np.ndarray) -> None:
    """Raise InputError if the test surfaces do not face upwards.

    The weights of the radiative cooling mode are for a horizontal surface. They
    contain the cosine of the angle between the direction of a patch and the
    zenith.

    Parameters
    ----------
    norms : (P, 3) array
        Unit normals of the test points. Their mean is tested, so single
        surfaces can be steeper.
    """
    mean_normal = norms.mean(axis=0)
    mean_normal /= (np.linalg.norm(mean_normal) + 1e-12)
    z_component = float(mean_normal[2])
    # 0.7 is the cosine of 45.6 degrees. The source of this limit is not
    # documented.
    if z_component < 0.7:
        raise InputError(
            f"radiative_cooling mode requires a horizontal, upward-facing test surface "
            f"(mean normal Z-component = {z_component:.2f}, expected > 0.7). "
            f"This mode's view-factor weighting (cos θ / π) is only valid for "
            f"surfaces facing the sky. For vertical facades, use a different mode."
        )


def _max_volume_footprint(max_volume_mesh) -> list:
    """Return the outline of the maximum volume seen from above, as polygons.

    The polygons are in x and y of the model. If they cannot be computed, the
    list is empty and the issue `footprint_unreadable` is reported. The massing,
    a later stage that fills the carved volume with floors, then uses the
    outline of the voxels.
    """
    try:
        polygons = floor_plates.footprint_polygons(max_volume_mesh, (0.0, 0.0))
    except Exception as exc:  # only the massing needs the outline
        log.warning("preprocessing: could not project the maximum volume: %s", exc)
        polygons = []
    if not polygons:
        report_issue(
            "footprint_unreadable",
            "preprocessing: the maximum volume's footprint could not be computed; "
            "massing will use the voxel footprint",
        )
    return polygons


def _warn_regions_below_the_horizon_without_ground(regions, terrain_blocks_nothing: bool = False) -> None:
    """Report view regions that go below the horizon and have no start distance.

    A sight line below the horizon ends on land or on what lies behind it, such
    as the sea. Only the terrain, or the distance at which the region starts,
    tells which. If neither is given, a sight line that ends on nearby ground
    counts as a view of the region. Call this function only if no terrain blocks
    the sight lines.

    Parameters
    ----------
    regions : list
        View regions of the settings.
    terrain_blocks_nothing : bool, default False
        Whether there is a terrain but `context_blocks_rays` is off. This
        changes only what the issue says.
    """
    no_ground = ("the terrain blocks no sight line (context_blocks_rays is off)" if terrain_blocks_nothing
                 else "the run has no terrain")
    for region in regions:
        if region.starts_at_m is None and any(altitude < 0.0 for outline in outlines_of(region) for _bearing, altitude in outline):
            report_issue(
                "view_below_horizon_without_ground",
                f"preprocessing: view region '{region.name}' goes below the horizon, but {no_ground} and "
                f"the region has no \"starts at\" distance. A region below the horizon needs one of the two.",
                region=region.name, terrain_blocks_nothing=terrain_blocks_nothing,
            )


def _warn_coarsened_targets(names: list, samples) -> None:
    """Report if the samples on the targets are further apart than one voxel.

    `target_samples` increases their distance if there would be more than
    `MAX_TARGET_SAMPLES`.
    """
    if samples.spacing == samples.spacing_wanted:
        return
    report_issue(
        "view_targets_coarsened",
        f"preprocessing: the view targets ({', '.join(names)}) would need more than the {MAX_TARGET_SAMPLES} samples a run "
        f"takes at {samples.spacing_wanted:.3g} m apart (one voxel); they are sampled {samples.spacing:.3g} m apart "
        f"instead. Sight lines are then farther apart than one voxel next to the targets, so the scores can show bands. "
        f"A larger voxel_size or smaller targets avoid it.")


def _warn_targets_in_max_volume(names: list, samples, voxel_grid, origin, voxel_size: float) -> None:
    """Report each view target that has samples in voxels of the maximum volume.

    Parameters
    ----------
    names : list of str
        Names of the targets.
    samples : TargetSamples
    voxel_grid : (res, res, res) tensor or array
        Nonzero where the maximum volume is.
    origin : (3,) array
        Lowest corner of the grid.
    voxel_size : float

    Notes
    -----
    The voxel is looked up 1 cm behind each sample, against its normal. This
    matters for a face that lies exactly between two voxels, such as the wall of
    an existing building. The voxel behind it belongs to that building, where
    the maximum volume has no voxels left.
    """
    occupied = voxel_grid.cpu().numpy() != 0 if hasattr(voxel_grid, "cpu") else np.asarray(voxel_grid) != 0
    probes = samples.points - samples.normals * TARGET_END_OFFSET_M
    index = np.floor((probes - np.asarray(origin, dtype=np.float64)) / float(voxel_size)).astype(np.int64)
    inside_grid = np.all((index >= 0) & (index < np.asarray(occupied.shape)), axis=1)
    in_volume = np.zeros(len(probes), dtype=bool)
    in_volume[inside_grid] = occupied[tuple(index[inside_grid].T)]
    for target in np.unique(samples.target_of_sample[in_volume]):
        mine = samples.target_of_sample == target
        report_issue(
            "view_target_in_max_volume",
            f"preprocessing: view target '{names[int(target)]}' lies in the maximum volume ({int(in_volume[mine].sum())} "
            f"of its {int(mine.sum())} samples stand in its voxels). A target takes no space: the volume around it is not "
            f"carved for it; a real object on the site belongs in the context.")


def _warn_unseen_targets(names: list, samples, open_empty_of_sample: np.ndarray) -> None:
    """Report view targets that no test point sees, even if nothing is built.

    Parameters
    ----------
    names : list of str
        Names of the targets.
    samples : TargetSamples
    open_empty_of_sample : array
        Weight of the sight lines to each sample that nothing blocks when the
        maximum volume is empty.
    """
    for target, name in enumerate(names):
        mine = samples.target_of_sample == target
        if not float(np.asarray(open_empty_of_sample)[mine].sum()) > 0.0:
            report_issue(
                "view_target_unseen",
                f"preprocessing: no test point sees view target '{name}' on an empty site: every sight line to it is "
                f"hidden or no test surface faces its faces. The target adds nothing to the view kept. Check the side its "
                f"faces face and what stands between it and the test surfaces.")


def _remove_context_voxels(voxel_grid, origin, resolution, voxel_size: float, context_mesh, terrain_mesh,
                           device):
    """Take away the voxels of the maximum volume where nothing can be built.

    These are the voxels below the ground, and all columns in which the context
    has a voxel. The columns are taken away over their full height, because
    nothing is built on top of an existing building or under a tree crown.

    Parameters
    ----------
    voxel_grid : (res, res, res) tensor
        Nonzero where the maximum volume is.
    origin : (3,) array
        Lowest corner of the grid in the local frame.
    resolution : int
        Voxels per side of the grid.
    voxel_size : float
    context_mesh, terrain_mesh : trimesh.Trimesh or None
        In the local frame.
    device : torch.device

    Returns
    -------
    occupancy : (res, res, res) uint8 tensor
        A new grid with the voxels that remain.
    solid : (res, res, res) uint8 tensor
        These voxels together with the context and the ground. The carvers need
        it to correct the skin.
    removed_columns : (res, res) bool array
        True for the columns that the context takes.
    report : dict
        Numbers for the section `context` of the diagnostics.

    Raises
    ------
    InputError
        If no voxel remains.
    """
    import torch
    occupancy = (voxel_grid.cpu().numpy() != 0).astype(np.uint8)
    filled_before = int(occupancy.sum())
    removed_columns = np.zeros(occupancy.shape[:2], dtype=bool)
    solid_outside = np.zeros(occupancy.shape, dtype=bool)
    by_context = below_ground = 0
    closed = None
    if context_mesh is not None:
        closed = is_closed(context_mesh)
        if not closed:
            report_issue(
                "context_not_closed",
                "preprocessing: the context mesh is not closed (watertight), so where an open body reaches the voxel "
                "grid the columns removed may be too few or too many; it still blocks rays",
            )
        inside = context_occupancy(context_mesh.vertices, context_mesh.faces, origin, voxel_size, resolution,
                                   device)
        solid_outside |= inside
        removal = remove_context_columns(occupancy, inside)
        occupancy, removed_columns, by_context = removal.occupancy, removal.removed_columns, removal.voxels_removed
        if not occupancy.any():
            raise InputError(
                "Nothing of the maximum volume is left to carve: the context (context_path) overlaps every "
                "column of it, and the columns context overlaps are not buildable")
    if terrain_mesh is not None:
        heights = ground_heights(terrain_mesh.vertices, terrain_mesh.faces, origin, voxel_size, resolution, device)
        occupancy, below_ground = remove_below_ground(occupancy, heights, origin, voxel_size)
        solid_outside |= below_ground_cells(heights, origin, voxel_size, resolution)
        if not occupancy.any():
            if by_context:
                raise InputError(
                    f"Nothing of the maximum volume is left to carve: the context (context_path) takes the columns of "
                    f"{by_context} of its {filled_before} voxels, and the rest lies below the terrain (terrain_path)")
            raise InputError(
                "Nothing of the maximum volume is left to carve: all of it lies below the terrain (terrain_path)")
    removed = by_context + below_ground
    report = {
        "context_used": context_mesh is not None,
        "terrain_used": terrain_mesh is not None,
        "context_closed": closed,
        "voxels_removed_by_context": int(by_context),
        "voxels_removed_below_ground": int(below_ground),
        "volume_removed_m3": float(removed * float(voxel_size) ** 3),
        "share_of_max_volume_removed": float(removed / filled_before) if filled_before else 0.0,
    }
    solid = ((occupancy != 0) | solid_outside).astype(np.uint8)
    return (torch.from_numpy(occupancy).to(voxel_grid.device), torch.from_numpy(solid).to(voxel_grid.device),
            removed_columns, report)


# Section `context` of the diagnostics for a run without context and terrain. It
# is used if a view region starts at a distance, such as a sea that begins 400 m
# away. The land in front of the region then blocks sight lines, although the
# run has no terrain mesh.
_NO_CONTEXT_REPORT = {
    "context_used": False,
    "terrain_used": False,
    "voxels_removed_by_context": 0,
    "voxels_removed_below_ground": 0,
    "volume_removed_m3": 0.0,
    "share_of_max_volume_removed": 0.0,
}


def _protects_hidden_views(settings: PreprocessingSettings) -> bool:
    """Return whether the run also protects views that the context hides today.

    This is the setting `protect_hidden_views` of the view mode. The context,
    such as existing buildings, then blocks no sight lines. The terrain still
    blocks sight lines, unless `context_blocks_rays` is off.
    """
    return settings.mode == "view" and bool(settings.protect_hidden_views)


def _seen_from(settings: PreprocessingSettings, points, normals, point_weights):
    """Return the points from which a view is seen.

    For `viewpoint` "surface", such as a window, these are the test points. For
    "standing", they are the eyes of people who stand on the test surfaces.

    Parameters
    ----------
    settings : PreprocessingSettings
    points, normals : (P, 3) arrays
        Test points and their unit normals.
    point_weights : (P,) array or None

    Returns
    -------
    points : (P, 3) array
        For a person, `person_height_m` above the test points.
    normals : (P, 3) array
        For a person zero, which stands for looking in every direction.
    point_weights : (P,) array or None
        For a person, 0 where the surface is steeper than
        `standing_max_slope_deg`. No sight line starts there.
    left_out : int
        Number of test points on surfaces that are too steep to stand on.

    Notes
    -----
    Two cases are reported as issues: surfaces too steep for a person to stand
    on, and level surfaces that are used like a window. A level surface sees
    nothing below the horizon, because only what lies in front of a surface
    counts.
    """
    steep = slopes_of(normals) > settings.standing_max_slope_deg
    limit_deg = f"{settings.standing_max_slope_deg:g}"
    limit = f"{limit_deg} degrees"
    if settings.viewpoint != "standing":
        flat = int((~steep).sum())
        if flat:
            report_issue(
                "view_surfaces_suit_standing",
                f"preprocessing: {flat} of {len(steep)} test points lie on surfaces at most {limit} from level, such as ground "
                f"or a flat roof, and this criterion looks from a facade or window: only what is in front of the surface counts, so "
                f"a level one sees nothing below the horizon. For the view of people there, choose a standing person.",
                points=flat, all_points=len(steep), max_slope_deg=limit_deg)
        return points, normals, point_weights, 0
    left_out = int(steep.sum())
    if left_out == len(steep):
        report_issue(
            "view_no_surface_to_stand_on",
            f"preprocessing: every test surface is steeper than {limit}, so there is no surface for a standing person. All of them "
            f"are left out: this criterion protects no view and carves nothing. Choose a facade or window as its viewpoint, or "
            f"raise the slope limit.",
            max_slope_deg=limit_deg)
    elif left_out:
        report_issue(
            "view_surfaces_too_steep",
            f"preprocessing: {left_out} of {len(steep)} test points lie on surfaces steeper than {limit}, where nobody stands. "
            f"They are left out of this criterion: their view is not protected.",
            points=left_out, all_points=len(steep), max_slope_deg=limit_deg)
    if left_out:
        point_weights = np.where(steep, 0.0, 1.0 if point_weights is None else np.asarray(point_weights)).astype(np.float32)
    eyes = points + np.array([0.0, 0.0, settings.person_height_m], dtype=points.dtype)
    return eyes, np.zeros_like(normals), point_weights, left_out


def _ray_drop_report(ray_drop) -> dict:
    """Return the numbers of blocked rays, or zeros for None."""
    if ray_drop is None:
        return {"rays_total": 0, "rays_dropped": 0, "weight_dropped_share": 0.0, "test_points_fully_blocked": 0}
    return {
        "rays_total": int(ray_drop.rays_total),
        "rays_dropped": int(ray_drop.rays_dropped),
        "weight_dropped_share": float(ray_drop.weight_dropped_share),
        "test_points_fully_blocked": int(ray_drop.test_points_fully_blocked),
    }


def _obstacles_report(ray_drop) -> dict:
    """Return the numbers of rays that far obstacles block."""
    return {
        "rays_total": int(ray_drop.rays_total),
        "rays_dropped": int(ray_drop.rays_behind_obstacles),
        "weight_dropped_share": float(ray_drop.weight_behind_obstacles_share),
    }


def _compute_raw_scores_and_ray_drop(voxel_grid, origin, extent, resolution, pts, norms,
                                     settings: PreprocessingSettings, options: RunOptions,
                                     point_weights=None, blocking_mesh=None, skin_occupancy=None,
                                     view_cells=None, obstacles=None, view_targets=None, target_blocking_mesh=None):
    """Return the score of each voxel for the mode of the run.

    The score of a voxel is the number of rays that it would block, or the sum
    of their weights. Except for the angle rule, it is multiplied by the area
    that a test point stands for.

    Parameters
    ----------
    voxel_grid : (res, res, res) tensor
        Nonzero where the maximum volume is.
    origin : (3,) array
        Lowest corner of the grid in the local frame.
    extent : float
        Side of the grid.
    resolution : int
        Voxels per side of the grid.
    pts, norms : (P, 3) arrays
        Points from which the rays start, and the normals of the test surfaces
        there. For a view, see `_seen_from`.
    settings : PreprocessingSettings
    options : RunOptions
        Gives `ray_batch_size`.
    point_weights : (P,) array or None
        Weight of each test point. Sun hours and the angle rule ignore it.
    blocking_mesh : BlockingMesh or None
        Context and terrain that block rays. The angle rule ignores it.
    skin_occupancy : (res, res, res) tensor or None
        All solid mass before the carving: the maximum volume, the context and
        the ground. None means the maximum volume.
    view_cells : ViewCells or None
        Small cells of direction into which the view regions are divided.
    obstacles : ObstacleTable or None
        Far obstacles. Must be None in the view mode.
    view_targets : TargetSamples or None
        Samples on the view targets, instead of `view_cells`.
    target_blocking_mesh : BlockingMesh or None
        The view targets, because a target can hide its own back or another
        target.

    Returns
    -------
    raw_scores : (res**3,) float32 array
        In the `score_unit` of the mode, see the Notes.
    scores_kind : str
        How the scores were found: "violation_count" by counting rays, for sun
        hours and the angle rule, "weighted_sum" by adding up ray weights, for
        the other modes.
    patch_weights : (V,) array, tensor or None
        Weight of each sky patch, view cell or sample. None for a
        "violation_count".
    ray_drop : RayDrop or None
        What the surroundings block. None if there was nothing to test against.
    view_traces : tuple or None
        The fields `view_parts`, `view_skip_bits`, `view_sub_rays` and
        `view_heights` of `SkyPatchCarvingResult`. View mode only.

    Notes
    -----
    With n the number of rays that a voxel would block, a = `grid_step`**2 and s
    = `sun_steps_per_hour`:

        sun hours      score = n * a / s                      in m²·h
        angle rule     score = n                              in rays
        other modes    score = a * (sum of the ray weights)   in kWh or m²

    The unit is kWh for irradiance and benefit, and m² for daylight, radiative
    cooling and view. For the angle rule, a voxel also gets the count of any
    voxel below it, if that is larger, because everything above the plane is
    removed. A score in m² is an equivalent area: 1 m² stands for 1 m² of test
    surface that loses the whole sky, or the whole view. In the daylight mode, 1
    m² of facade can lose only about 0.5 m², because it sees about half the sky.

    Every test point counts as `grid_step`² of surface, also the extra points
    along the edges. Together they count as more than the real area, and scores
    therefore rise with `grid_step`.
    """
    mode = settings.mode
    spec = MODES.get(mode)
    if spec is None:
        raise ValueError(
            f"Unknown mode '{mode}': not registered in mode_registry.MODES"
        )
    if mode in MODES_NEEDING_PERIOD:
        steps = settings.sun_steps_per_hour if mode == "time-based" else 1
        datetimes, hoys = sample_period(settings, steps_per_hour=steps)
    else:
        datetimes, hoys = [], []

    solid = {} if skin_occupancy is None else {"skin_occupancy": skin_occupancy}
    with_context = {**solid, **({} if blocking_mesh is None else {"blocking_mesh": blocking_mesh})}
    if obstacles is not None:
        with_context["obstacles"] = obstacles

    # A new mode that counts rays needs its own carver here. Without one it must
    # raise an error, because the carver further below gives weighted scores.
    if spec.score_kind == "violation_count":
        ray_drop = None
        if mode == "time-based":
            if blocking_mesh is not None or obstacles is not None:
                with_context["return_ray_drop"] = True
            _carved, _ro, _rd, counts, *drop = carve_with_sun_rays(
                voxel_grid, origin, extent, resolution, pts, norms, settings,
                datetimes, return_counts=True, ray_batch_size=options.ray_batch_size, **with_context,
            )
            ray_drop = drop[0] if drop else None
            # Each ray stands for grid_step² of the test surface and for one
            # time step of the sun.
            counts = counts * (float(settings.grid_step) ** 2 / float(settings.sun_steps_per_hour))
        elif mode == "tilted_plane":
            _carved, _ro, _rd, counts = carve_with_planes(
                voxel_grid, origin, extent, resolution, pts, norms, settings,
                return_counts=True, ray_batch_size=options.ray_batch_size, **solid,
            )
        else:
            raise NotImplementedError(
                f"mode '{mode}' declares score_kind='violation_count' but has "
                f"no carver wired in _compute_raw_scores_and_ray_drop"
            )
        return counts.astype(np.float32), spec.score_kind, None, ray_drop, None

    if view_cells is not None:
        with_context["view_cells"] = view_cells
    if view_targets is not None:
        with_context["view_targets"] = view_targets
        if target_blocking_mesh is not None:
            with_context["target_blocking_mesh"] = target_blocking_mesh
    carve_out = carve_with_sky_patch_rays(
        voxel_grid, origin, extent, resolution, pts, norms, settings, hoys,
        point_weights=point_weights, ray_batch_size=options.ray_batch_size, **with_context,
    )
    # Each test point stands for grid_step² of the test surface.
    sample_area = float(settings.grid_step) ** 2
    raw_scores = np.asarray(carve_out.raw_voxel_scores, dtype=np.float32) * np.float32(sample_area)
    # If a view region starts at a distance, the land in front of it can block
    # sight lines without a mesh, see _NO_CONTEXT_REPORT.
    tested = blocking_mesh is not None or view_cells is not None or view_targets is not None or obstacles is not None
    view_traces = None if view_cells is None and view_targets is None else (
        carve_out.view_parts, carve_out.view_skip_bits, carve_out.view_sub_rays, carve_out.view_heights)
    return (raw_scores, spec.score_kind, carve_out.patch_weights, carve_out.ray_drop if tested else None,
            view_traces)


def preprocessing(
    cfg: Union[user_config, str, Path],
    out_dir: Union[str, Path]
) -> PreprocessingResult:
    """Score each voxel of the maximum volume by the sun, sky or view it blocks.

    First stage of a run. The maximum volume becomes a grid of voxels. Rays go
    from test points on the test surfaces to the sun, the sky or the view, and
    each voxel adds up the rays that it would block.

    Parameters
    ----------
    cfg : user_config, str or Path
        The settings, or the path of a YAML or JSON file with them.
    out_dir : str or Path
        Folder for the files, created if needed. The files of an earlier run in
        it are deleted first.

    Returns
    -------
    PreprocessingResult

    Raises
    ------
    InputError
        If a mesh or weather file is missing, or if the maximum volume, the test
        surfaces or a view target have no triangles. A context or terrain
        without triangles is only reported as an issue. Also if nothing of the
        maximum volume remains beside the context and above the terrain, if no
        test surface gets a test point, or if the test surfaces do not face
        upwards in the radiative cooling mode.
    FileNotFoundError
        If the settings file does not exist.
    ConfigError
        If the settings in the file are not valid, or if the grid would have
        more than `grid_planning.MAX_GRID_VOXELS` voxels.

    Notes
    -----
    The steps are:

    1. The maximum volume is divided into voxels. Voxels where nothing can be
       built are taken away (see `_remove_context_voxels`).
    2. Test points are placed on the test surfaces, `grid_step` apart. The file
       can hold several surfaces, such as facades and a square. Their rays add
       to the same scores.
    3. Rays that the surroundings block are left out, because their sun or view
       is lost whatever is built. If the setting `context_blocks_rays` is off,
       the context and the terrain block no rays. In the view mode with
       `protect_hidden_views`, the context blocks no rays. The angle rule leaves
       out no rays.
    4. The other rays are traced through the voxels and give the scores (see
       `_compute_raw_scores_and_ray_drop`).

    The module docstring describes the files. The manifest is written last, so a
    folder without a manifest holds an unfinished run.
    """
    with stage_context("preprocessing") as context:
        conf = _resolve_cfg(cfg)
        settings = PreprocessingSettings.from_config(conf)
        options = RunOptions.from_config(conf)
        validate_inputs(settings)
        # This deletes the manifest of an earlier run. A run that fails then
        # leaves no manifest that points to a mixture of old and new files.
        out_path = begin_stage(out_dir, _PREPROCESSING_OUTPUTS)
        # In the usual layout, the report is in the folder above this one.
        if out_path.name == "preprocessing":
            remove_run_report(out_path.parent)
        # All settings are saved, also those of other stages.
        dump_config_snapshot(conf, ensure_diag(out_path))
        return _run_preprocessing(settings, options, out_path, context)


def _to_local(mesh, frame: np.ndarray):
    """Return a copy of a mesh in the local frame, or None for None.

    The coordinates are rounded to 1 µm. `_run_preprocessing` gives the reason.
    """
    if mesh is None:
        return None
    mesh = mesh.copy()
    mesh.vertices = np.round(mesh.vertices - frame, 6)
    return mesh


def _run_preprocessing(settings: PreprocessingSettings, options: RunOptions, out_path: Path,
                       context: RunContext) -> PreprocessingResult:
    """Do the work of `preprocessing`, with the settings of this stage only.

    Parameters
    ----------
    settings : PreprocessingSettings
    options : RunOptions
        Device, size of the ray batches and diagnostics.
    out_path : Path
        Folder of the stage, already cleared by `begin_stage`.
    context : RunContext
        Collects the issues.
    """
    _t0_wall = time.perf_counter()
    _t0_cpu = time.process_time()
    _step_times = {}
    def _mark(label):
        _step_times[label] = time.perf_counter() - _t0_wall

    resolved_device = resolve_compute_device(options.device)
    device_info = device_summary(resolved_device)
    _mark("config_and_device")

    mesh_env, mesh_insol = load_meshes(settings)
    # The rays, the voxels and the test points use float32. With coordinates of
    # a map grid, such as 4,500,000 m to the north, float32 has steps of 0.5 m.
    # The local frame avoids this. The coordinates are rounded to 1 µm, because
    # the subtraction leaves errors of about 1e-9 m. Such an error can decide
    # whether a point on the edge of a surface counts. The same scene at another
    # place would then give a slightly different result.
    frame = np.asarray(mesh_env.bounds[0], dtype=np.float64)
    max_volume_highest_z = float(mesh_env.bounds[1][2])  # for the massing
    footprint = _max_volume_footprint(mesh_env)  # before the shift
    mesh_env = mesh_env.copy()
    mesh_env.vertices = np.round(mesh_env.vertices - frame, 6)
    mesh_insol = mesh_insol.copy()
    mesh_insol.vertices = np.round(mesh_insol.vertices - frame, 6)
    context_mesh, terrain_mesh = (_to_local(load_optional_mesh(path, name), frame) for path, name in (
        (settings.context_path, "context"), (settings.terrain_path, "terrain")))
    target_names = [target.name for target in settings.view_targets or []] if settings.mode == "view" else []
    target_meshes = [_to_local(mesh, frame) for mesh in load_view_targets(settings)] if target_names else []
    _mark("load_meshes")

    voxel_grid, origin, extent, resolution = voxelize(mesh_env, settings, device=resolved_device)
    context_report, removed_columns, blocking_mesh, solid = None, None, None, None
    if context_mesh is not None or terrain_mesh is not None:
        voxel_grid, solid, removed_columns, context_report = _remove_context_voxels(
            voxel_grid, origin, resolution, settings.voxel_size, context_mesh, terrain_mesh, resolved_device)
        # The rays of the angle rule only mark a plane, so nothing blocks them.
        if settings.mode != "tilted_plane" and settings.context_blocks_rays:
            blocking_mesh = build_blocking_mesh(
                [terrain_mesh] if _protects_hidden_views(settings) else [context_mesh, terrain_mesh], resolved_device)
    # The targets always block sight lines, whatever the settings say about the
    # context. They take no voxels away.
    target_blocking_mesh = build_blocking_mesh(target_meshes, resolved_device) if target_meshes else None
    # Views and the angle rule ignore far obstacles.
    obstacles = None
    if settings.mode not in ("view", "tilted_plane"):
        obstacles = obstacle_table(settings.sky_obstacles, settings.north_deg, resolved_device)
    _mark("voxelize")
    skipped_surfaces = SkippedSurfaces()
    pts, norms, _analysis_mesh, sample_weights, taper_stats = sample_surface(mesh_insol, settings, skipped_surfaces)
    _mark("sample_surface")

    mode = settings.mode
    if mode == "radiative_cooling":
        _check_radiative_cooling_surface(norms)

    # Sun hours and the angle rule count rays, without weights.
    point_weights = None
    if settings.edge_taper > 0.0:
        if MODES[mode].score_kind == "violation_count":
            report_issue(
                "edge_taper_ignored",
                f"edge_taper={settings.edge_taper:g} m is ignored by mode "
                f"'{mode}': violation-count carving is binary per ray and "
                f"has no per-point weighting.",
            )
        else:
            point_weights = sample_weights

    # The points on the surfaces are kept, because the files give these and not
    # the eyes of a person.
    surface_points, surface_normals, points_left_out = pts, norms, 0
    if mode == "view":
        pts, norms, point_weights, points_left_out = _seen_from(settings, pts, norms, point_weights)

    view_cells, run_cells, view_targets = None, None, None
    if mode == "view" and target_meshes:
        view_targets = target_samples(target_meshes, spacing=float(settings.voxel_size), seed=0)
        _warn_coarsened_targets(target_names, view_targets)
        _warn_targets_in_max_volume(target_names, view_targets, voxel_grid, origin, float(extent) / int(resolution))
    elif mode == "view":
        # If the user gives no level for a view region, it is the lowest point
        # of the terrain. Without a terrain it is the lowest point of the
        # maximum volume, which is 0 in the local frame.
        default_level = float(terrain_mesh.bounds[0][2]) if terrain_mesh is not None else 0.0
        run_cells = cells_of_run(settings, pts, origin, extent, frame_z=float(frame[2]), default_level=default_level)
        view_cells = run_cells.cells
        if run_cells.cell_deg != run_cells.cell_deg_wanted:
            report_issue(
                "view_cells_coarsened",
                f"preprocessing: the view regions would need direction cells {run_cells.cell_deg_wanted:.3g} degrees "
                f"wide, more than one run traces; they are cut {run_cells.cell_deg:.3g} degrees wide instead. Sight "
                f"lines are then farther apart than one voxel at the far side of the site, so the scores can show "
                f"bands. A larger voxel_size or smaller regions avoid it.")
        if terrain_mesh is None or not settings.context_blocks_rays:
            _warn_regions_below_the_horizon_without_ground(
                settings.view_regions or [], terrain_blocks_nothing=terrain_mesh is not None)

    raw_scores, scores_kind, patch_weights, ray_drop, view_traces = _compute_raw_scores_and_ray_drop(
        voxel_grid, origin, extent, resolution, pts, norms, settings, options,
        point_weights=point_weights, blocking_mesh=blocking_mesh, skin_occupancy=solid, view_cells=view_cells,
        obstacles=obstacles, view_targets=view_targets, target_blocking_mesh=target_blocking_mesh,
    )
    if ray_drop is not None and ray_drop.test_points_fully_blocked:
        blocked_points, all_points = int(ray_drop.test_points_fully_blocked), int(pts.shape[0])
        blocked = f"preprocessing: {blocked_points} of {all_points} test points have every ray "
        if view_targets is not None:
            blockers = ("the terrain or the targets themselves (existing buildings do not hide sight lines in this "
                        "criterion)" if _protects_hidden_views(settings)
                        else "the context, the terrain or the targets themselves")
            message = (blocked + f"blocked by {blockers}: they lie inside a mass, or every part of a target they "
                       f"face is hidden from them, so they keep no view of the targets. Check the test surfaces there "
                       f"and the side the targets' faces face.")
        elif _protects_hidden_views(settings):
            message = (blocked + "blocked by the terrain or the ground before a region starts: they lie below the "
                       "terrain or at a region's level, or every region they face is hidden by the terrain or lands on "
                       "land before it starts, so they keep no view. Existing buildings do not hide sight lines in this "
                       "criterion. Check the test surfaces there and the regions' \"starts at\" and level.")
        elif mode == "view":
            message = (blocked + "blocked by the context, the terrain or the ground before a region starts: they lie "
                       "inside a context mass, below the terrain or at a region's level, or every region they face is "
                       "hidden or lands on land before it starts, so they keep no view. Check the test surfaces there "
                       "and the regions' \"starts at\" and level.")
        else:
            message = (blocked + "blocked by the context or the terrain: they lie inside a context mass or below the "
                       "terrain, or face into it, so they protect nothing. Check the test surfaces there.")
            if obstacles is not None:
                message = (blocked + "blocked by the context, the terrain or band obstacles: they lie inside a context "
                           "mass or below the terrain, face into it, or every direction they face is behind a band "
                           "obstacle, so they protect nothing. Check the test surfaces and the band obstacles there.")
        report_issue(
            "test_points_blocked", message, points=blocked_points, all_points=all_points,
            looking_at="targets" if view_targets is not None else "regions" if mode == "view" else "sky",
            context_hides=not _protects_hidden_views(settings))
    warn_score_anomalies(raw_scores, context="preprocessing")
    _mark("ray_tracing")

    scores_path = out_path / "scores.npy"
    np.save(scores_path, raw_scores, allow_pickle=False)

    view_measure_path, view_heights_path, view_points_top_m, view_points_lowest_z = None, None, None, None
    if view_traces is not None:
        view_parts, view_skip_bits, view_sub_rays, view_heights = view_traces
        view_heights_path = out_path / "view_heights.npy"
        np.save(view_heights_path, np.asarray(view_heights, dtype=np.float32), allow_pickle=False)
        # Points with weight 0 do not count for the highest point, such as those
        # on surfaces too steep for a person to stand on. The lowest is taken
        # from all points, as in view_heights.npy.
        counted = np.ones(len(pts), dtype=bool) if point_weights is None else np.asarray(point_weights) > 0
        view_points_top_m = float(pts[counted if counted.any() else slice(None), 2].max() - pts[:, 2].min())
        # The user can choose from which height above the lowest test point a
        # view counts. The app shows the elevation of that point beside this
        # setting.
        view_points_lowest_z = float(surface_points[:, 2].min() + frame[2])
    if view_cells is not None or view_targets is not None:
        view_measure_path = out_path / "view_measure.npz"
        skin_mass = voxel_grid if solid is None else solid
        skin_mass = skin_mass.cpu().numpy() if hasattr(skin_mass, "cpu") else np.asarray(skin_mass)
        measure = ViewMeasure(
            cells=view_cells, targets=view_targets,
            region_names=target_names if view_targets is not None else [region.name for region in settings.view_regions],
            points=pts, normals=norms, point_weights=point_weights, parts=view_parts, skip_bits=view_skip_bits,
            sub_rays_of_part=view_sub_rays,
            ray_length=float(settings.ray_length), rays_per_patch=int(settings.rays_per_patch),
            origin=np.asarray(origin, dtype=np.float64), extent=float(extent), resolution=int(resolution),
            skin_bits=np.packbits(skin_mass.reshape(-1) != 0), north_deg=float(settings.north_deg),
            # Added to local coordinates, this gives those of the model.
            frame=np.asarray(frame, dtype=np.float64) if view_targets is not None else None,
        )
        # The view with nothing built in the maximum volume does not depend on
        # the threshold. It is found once here, and every thresholding reads it.
        measure.open_empty, measure.open_empty_of_cell = measure.open_by_cell(
            np.zeros((int(resolution),) * 3, dtype=np.uint8), device=resolved_device)
        measure.save(view_measure_path)
        if view_targets is not None:
            _warn_unseen_targets(target_names, view_targets, measure.open_empty_of_cell)

    world_origin = np.asarray(origin, dtype=np.float64) + frame
    if removed_columns is not None and removed_columns.any():
        # The massing must not place floors where the context is.
        footprint = subtract_columns(footprint, removed_columns, world_origin, float(settings.voxel_size))

    if patch_weights is not None:
        pw_path = out_path / "patch_weights.npy"
        pw_np = patch_weights.cpu().numpy() if hasattr(patch_weights, 'cpu') else np.asarray(patch_weights)
        np.save(pw_path, pw_np, allow_pickle=False)
    else:
        pw_path = None
        pw_np = None

    # The context and the terrain always block the rays of the performance
    # measure. It can then be compared with `solar_check`, which simulates the
    # sun and sky at the test points. If the scoring uses no blocking mesh,
    # because context_blocks_rays is off, one is made here.
    performance_measure_path = None
    if settings.performance_readout and has_performance_measure(mode):
        performance_measure_path = out_path / "performance_measure.npz"
        measure_blocking_mesh = blocking_mesh if blocking_mesh is not None else build_blocking_mesh(
            [context_mesh, terrain_mesh], resolved_device)
        build_performance_measure(
            mode=mode, settings=settings, points=pts, normals=norms, patch_weights=pw_np,
            blocking_mesh=measure_blocking_mesh,
            obstacles=obstacles, skin_mass=voxel_grid if solid is None else solid, origin=origin, extent=extent,
            resolution=resolution, device=resolved_device,
        ).save(performance_measure_path)

    test_points_path = out_path / "test_points.npy"
    test_normals_path = out_path / "test_normals.npy"
    np.save(test_points_path, surface_points.astype(np.float64) + frame, allow_pickle=False)
    np.save(test_normals_path, surface_normals, allow_pickle=False)

    import torch
    voxel_grid_path = out_path / "voxel_grid.npy"
    np.save(voxel_grid_path, voxel_grid.cpu().numpy() if isinstance(voxel_grid, torch.Tensor) else voxel_grid, allow_pickle=False)

    footprint_path = out_path / "footprint.json"
    footprint_path.write_text(json.dumps(floor_plates.footprint_to_dict(footprint)), encoding="utf-8")
    skipped_surfaces_path = None
    if skipped_surfaces.surfaces:
        skipped_surfaces_path = out_path / "skipped_surfaces.json"
        skipped_surfaces_path.write_text(json.dumps({
            "surface_count": skipped_surfaces.surface_count,
            "surfaces": [{"reason": surface["reason"], "vertices": (surface["triangles"].reshape(-1, 3) + frame).tolist()}
                         for surface in skipped_surfaces.surfaces]}), encoding="utf-8")
    _mark("save_npy_and_mesh")

    run_id = new_run_id()
    pm = PreprocessingManifest(
        run_id=run_id,
        scores_path=stored_path(scores_path, out_path),
        scores_kind=scores_kind,
        shape=tuple(voxel_grid.shape),
        origin=tuple(map(float, world_origin)),
        voxel_grid_path=stored_path(voxel_grid_path, out_path),
        voxel_size=float(settings.voxel_size),
        mode=mode,
        patch_weights_path=stored_path(pw_path, out_path) if pw_path else None,
        sample_point_count=int(pts.shape[0]),
        grid_step=float(settings.grid_step),
        score_unit=MODES[mode].score_unit,
        footprint_path=stored_path(footprint_path, out_path),
        skipped_surfaces_path=stored_path(skipped_surfaces_path, out_path) if skipped_surfaces_path else None,
        view_measure_path=stored_path(view_measure_path, out_path) if view_measure_path else None,
        view_heights_path=stored_path(view_heights_path, out_path) if view_heights_path else None,
        view_points_top_m=view_points_top_m,
        performance_measure_path=stored_path(performance_measure_path, out_path) if performance_measure_path else None,
        max_volume_lowest_z=float(frame[2]),
        max_volume_highest_z=max_volume_highest_z,
        context_path=settings.context_path,
        terrain_path=settings.terrain_path,
    )

    diag_dir = ensure_diag(out_path)
    # Cells outside the maximum volume have scores too, because rays cross them.
    # They decide nothing and would blur the figures.
    occupied = np.asarray(voxel_grid.cpu() if hasattr(voxel_grid, "cpu") else voxel_grid).astype(bool)
    rs = np.asarray(raw_scores).reshape(occupied.shape)[occupied]
    summary = {
        "mode": mode,
        "scores_kind": scores_kind,
        "voxel_size": float(settings.voxel_size),
        "grid_shape": [int(x) for x in voxel_grid.shape],
        "grid_origin": [float(o) for o in world_origin],
        "grid_extent": float(extent),
        "grid_resolution": int(resolution),
        "voxels_total": int(np.prod(voxel_grid.shape)),
        "voxels_filled": int(voxel_grid.sum().item() if hasattr(voxel_grid, 'sum') else np.sum(voxel_grid)),
        "test_surface_points": int(pts.shape[0]),
        "test_points_path": str(test_points_path),
        "test_normals_path": str(test_normals_path),
        "scores_path": str(scores_path),
        "score_stats": score_statistics(rs, detailed=options.diagnostics),
    }
    # True if land in front of a view region can block sight lines.
    ground_rule_used = view_cells is not None and bool(np.any(view_cells.starts_at_m > 0.0))
    # Without a blocking mesh and view regions, only far obstacles or the view
    # targets block rays. The sections `sky_obstacles` and `view` report these.
    context_ray_drop = ray_drop if blocking_mesh is not None or view_cells is not None else None
    if context_report is not None:
        summary["context"] = {**context_report, "context_blocks_rays": bool(settings.context_blocks_rays),
                              **_ray_drop_report(context_ray_drop)}
    elif context_ray_drop is not None:
        summary["context"] = {**_NO_CONTEXT_REPORT, **_ray_drop_report(context_ray_drop)}
    if obstacles is not None and ray_drop is not None:
        summary["sky_obstacles"] = _obstacles_report(ray_drop)
    if "context" in summary and mode == "view":
        summary["context"]["ground_rule_used"] = ground_rule_used
    if settings.edge_taper > 0.0:
        sw = np.asarray(sample_weights)
        summary["edge_taper"] = {
            "meters": float(settings.edge_taper),
            "applied": point_weights is not None,
            "mean_weight": round(float(sw.mean()), 4) if sw.size else None,
            "near_zero_fraction": round(float((sw < 0.1).mean()), 4) if sw.size else None,
            "components": taper_stats,
        }
    if view_cells is not None:
        summary["view"] = {
            "regions": [region.name for region in settings.view_regions],
            "cells": int(len(view_cells.weights)),
            "cell_deg": round(float(np.degrees(view_cells.cells[0, 3] - view_cells.cells[0, 2])), 6),
            # Level of each region, as a height in the coordinates of the model.
            # None if the region has no distance at which it starts.
            "levels": [None if region.starts_at_m is None
                       else float(region.level_m if region.level_m is not None else default_level + frame[2])
                       for region in settings.view_regions],
            "protect_hidden_views": bool(settings.protect_hidden_views),
            "context_blocks_rays": bool(settings.context_blocks_rays),
            "terrain_used": settings.terrain_path is not None,
            "ground_rule_used": ground_rule_used,
            # Highest test point above the lowest, the range of
            # view_heights.npy.
            "points_top_m": view_points_top_m,
            # Height of the lowest test point in the coordinates of the model.
            "points_lowest_z": view_points_lowest_z,
        }
        if run_cells.cell_deg != run_cells.cell_deg_wanted:
            summary["view"]["cell_deg_wanted"] = round(run_cells.cell_deg_wanted, 6)
    if view_targets is not None:
        summary["view"] = {
            "targets": target_names,
            "samples": int(len(view_targets.points)),
            "spacing": float(view_targets.spacing),
            "protect_hidden_views": bool(settings.protect_hidden_views),
            "context_blocks_rays": bool(settings.context_blocks_rays),
            "terrain_used": settings.terrain_path is not None,
            # The targets are tested only for rays that context and terrain do
            # not block, so no ray is counted twice.
            "rays_total": int(ray_drop.rays_total) if ray_drop is not None else 0,
            "rays_dropped_by_context": int(ray_drop.rays_dropped) if ray_drop is not None else 0,
            "weight_dropped_by_context_share": float(ray_drop.weight_dropped_share) if ray_drop is not None else 0.0,
            "rays_blocked_by_targets": int(ray_drop.rays_blocked_by_targets) if ray_drop is not None else 0,
            "weight_blocked_by_targets_share": float(ray_drop.weight_blocked_by_targets_share) if ray_drop is not None
            else 0.0,
            "points_top_m": view_points_top_m,
            "points_lowest_z": view_points_lowest_z,
        }
        if view_targets.spacing != view_targets.spacing_wanted:
            summary["view"]["spacing_wanted"] = float(view_targets.spacing_wanted)
    if mode == "view":
        summary["view"] |= {"viewpoint": settings.viewpoint, "points_left_out": points_left_out}
        if settings.viewpoint == "standing":
            summary["view"] |= {"person_height_m": float(settings.person_height_m),
                                "standing_max_slope_deg": float(settings.standing_max_slope_deg)}
    if settings.mode == "radiative_cooling" and settings.min_sky_elevation_deg > 0.0:
        summary["min_sky_elevation_deg"] = float(settings.min_sky_elevation_deg)
    if settings.mode == "benefit" and settings.simulated_weights_path:
        from ..typical_room.simulated_weights import read_simulated_weights
        _b, _h, u_meta = read_simulated_weights(settings.simulated_weights_path)
        summary["simulated_weights"] = {
            "path": str(settings.simulated_weights_path),
            "method": u_meta.get("method"),
            "generated": u_meta.get("generated"),
            "archetype": u_meta.get("archetype"),
        }
    summary["device"] = device_info
    _mark("build_summary")
    weight_unit, score_unit = MODES[mode].weight_unit, MODES[mode].score_unit
    # The plots are drawn later, so the timings do not include them.
    _mark("diagnostic_plots_done")
    # Each time counts from the start of the stage, not from the step before.
    summary["timings"] = {
        "wall_seconds": float(time.perf_counter() - _t0_wall),
        "cpu_seconds": float(time.process_time() - _t0_cpu),
        "steps": {k: round(v, 3) for k, v in _step_times.items()},
    }
    write_preprocessing_diagnostics(
        summary, diag_dir, settings, options,
        PreprocessingPlotInputs(raw_scores=rs, patch_weights=pw_np, weight_unit=weight_unit, score_unit=score_unit),
    )
    # A manifest means that the stage is finished, so it is written last.
    commit_manifest(out_path, pm)

    return PreprocessingResult(
        out_dir=out_path,
        volume_path=scores_path,
        volume_shape=tuple(voxel_grid.shape),
        dtype=str(raw_scores.dtype),
        run_id=run_id,
        device_info=device_info,
        issues=context.issues_of("preprocessing"),
    )