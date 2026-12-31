"""Preprocessing stage: score every voxel of the maximum volume by what it blocks.

Voxelizes the maximum volume, samples the test surfaces into points with outward normals, traces rays from them
(toward the sky patches, the sun positions or the tilted planes, depending on the mode) through the voxel grid, and
writes each voxel's score to ``scores.npy`` with the grid, the footprint, the sample points, the manifest and the
diagnostics. Thresholding reads these files.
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
from ..geometry.io import load_meshes, load_optional_mesh, load_view_targets, validate_inputs
from ..sun_and_sky.sun import sample_period
from ..rays.voxelization import voxelize
from ..geometry.surface_sampling import SkippedSurfaces, sample_surface
from ..settings.mode_registry import MODES, MODES_NEEDING_PERIOD
from ..settings.view_regions import cells_of_run, outlines_of
from ..envelope.view_measure import ViewMeasure
from ..envelope.performance_measure import build_performance_measure
from ..envelope.view_targets import MAX_TARGET_SAMPLES, TARGET_END_OFFSET_M, target_samples

log = logging.getLogger(__name__)

# Everything preprocessing writes into its folder, besides manifest.json.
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
    """Immutable record returned by :func:`preprocessing`.

    Carries paths to persisted artifacts and grid metadata so that downstream
    stages (thresholding, exporting) can locate them without re-computation.
    ``volume_path`` is the ``scores.npy`` file. The ``manifest_path``
    property points to the JSON manifest that the next stage reads; the
    object also implements ``__fspath__`` (returning that manifest path) so
    it can be passed directly as a path-like to :func:`thresholding`.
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
       return self.out_dir / "manifest.json"
    def __fspath__(self) -> str:
        return str(self.manifest_path)

def _check_radiative_cooling_surface(norms: np.ndarray) -> None:
    """Raise InputError unless the test surfaces face mostly upward.

    The radiative_cooling view-factor weighting (cos θ / π) is only valid for
    surfaces facing the sky, so reject test surfaces whose mean normal is
    more than about 45° from vertical.
    """
    mean_normal = norms.mean(axis=0)
    mean_normal /= (np.linalg.norm(mean_normal) + 1e-12)
    z_component = float(mean_normal[2])
    if z_component < 0.7:  # cos(45.6°) = 0.7
        raise InputError(
            f"radiative_cooling mode requires a horizontal, upward-facing test surface "
            f"(mean normal Z-component = {z_component:.2f}, expected > 0.7). "
            f"This mode's view-factor weighting (cos θ / π) is only valid for "
            f"surfaces facing the sky. For vertical facades, use a different mode."
        )


def _max_volume_footprint(max_volume_mesh) -> list:
    """The plan projection of the max volume (world xy), for massing.

    Returns an empty list, and reports ``footprint_unreadable``, when the
    projection fails or covers no area; massing then uses the voxel footprint.
    """
    try:
        polygons = floor_plates.footprint_polygons(max_volume_mesh, (0.0, 0.0))
    except Exception as exc:  # a broken mesh must not fail the scoring run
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
    """Report ``view_below_horizon_without_ground`` for each region that goes below the horizon with no "starts at".

    Called only when no terrain blocks the sight lines (the run has none,
    or *terrain_blocks_nothing*: ``context_blocks_rays`` is off): such a
    region then has nothing to tell its land from what lies beyond it.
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
    """Report ``view_targets_coarsened`` when the targets were sampled more coarsely than one voxel apart."""
    if samples.spacing == samples.spacing_wanted:
        return
    report_issue(
        "view_targets_coarsened",
        f"preprocessing: the view targets ({', '.join(names)}) would need more than the {MAX_TARGET_SAMPLES} samples a run "
        f"takes at {samples.spacing_wanted:.3g} m apart (one voxel); they are sampled {samples.spacing:.3g} m apart "
        f"instead. Sight lines are then farther apart than one voxel next to the targets, so the scores can show bands. "
        f"A larger voxel_size or smaller targets avoid it.")


def _warn_targets_in_max_volume(names: list, samples, voxel_grid, origin, voxel_size: float) -> None:
    """Report ``view_target_in_max_volume`` for each target with a sample in an occupied voxel of *voxel_grid*.

    Each sample is looked up ``TARGET_END_OFFSET_M`` behind its face (against its normal), so a face lying on a voxel
    face is read on its back side: a face picked from a context body is read inside the body, where the max volume
    has no voxel left.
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
    """Report ``view_target_unseen`` for each target none of whose samples a test point sees on an empty site."""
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
    """The max volume's occupancy without the context columns and the voxels below the ground.

    *context_mesh* and *terrain_mesh* (either may be None) are in the local
    frame of *origin*.  Returns ``(voxel_grid, solid, removed_columns,
    report)``: the reduced grid (a new uint8 tensor on the device of
    *voxel_grid*); the solid mass the skin rule reads (the same, plus every
    cell inside the context and below the ground: both are solid); the
    (R, R) bool columns context took; and the voxel part of
    ``summary["context"]``.

    Raises InputError, naming the context or the terrain, when nothing of
    the max volume is left.
    """
    import torch
    occupancy = (voxel_grid.cpu().numpy() != 0).astype(np.uint8)
    filled_before = int(occupancy.sum())
    removed_columns = np.zeros(occupancy.shape[:2], dtype=bool)
    solid_outside = np.zeros(occupancy.shape, dtype=bool)     # context and ground cells
    by_context = below_ground = 0
    closed = None
    if context_mesh is not None:
        closed = bool(context_mesh.is_watertight)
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


# The voxel part of ``summary["context"]`` for a run without context or terrain whose rays were still tested (the
# ground rule of the view regions).
_NO_CONTEXT_REPORT = {
    "context_used": False,
    "terrain_used": False,
    "voxels_removed_by_context": 0,
    "voxels_removed_below_ground": 0,
    "volume_removed_m3": 0.0,
    "share_of_max_volume_removed": 0.0,
}


def _protects_hidden_views(settings: PreprocessingSettings) -> bool:
    """Whether the context hides no sight line of this run: a view criterion with ``protect_hidden_views`` on."""
    return settings.mode == "view" and bool(settings.protect_hidden_views)


def _seen_from(settings: PreprocessingSettings, points, normals, point_weights):
    """Where the sight lines of a view criterion start: ``(points, normals, point weights)``, and the points left out.

    From the surface (a facade or window) the test points as they are, with a warning when some lie on surfaces that suit a
    standing person (``standing_max_slope_deg``).  Standing, the eyes ``person_height_m`` above each point with a zero normal,
    which stands for looking every way (``warp_kernels._faces_away``); a point on a steeper surface gets weight 0, so it sends no
    sight line, and is reported.  With every surface steeper the criterion protects nothing, which is a warning too.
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
    """The ray part of ``summary["context"]``; zeros for a mode that traces no rays against the context."""
    if ray_drop is None:
        return {"rays_total": 0, "rays_dropped": 0, "weight_dropped_share": 0.0, "test_points_fully_blocked": 0}
    return {
        "rays_total": int(ray_drop.rays_total),
        "rays_dropped": int(ray_drop.rays_dropped),
        "weight_dropped_share": float(ray_drop.weight_dropped_share),
        "test_points_fully_blocked": int(ray_drop.test_points_fully_blocked),
    }


def _obstacles_report(ray_drop) -> dict:
    """``summary["sky_obstacles"]``: the rays and the ray weight the band obstacles took."""
    return {
        "rays_total": int(ray_drop.rays_total),
        "rays_dropped": int(ray_drop.rays_behind_obstacles),
        "weight_dropped_share": float(ray_drop.weight_behind_obstacles_share),
    }


def _compute_raw_scores_and_ray_drop(voxel_grid, origin, extent, resolution, pts, norms,
                                     settings: PreprocessingSettings, options: RunOptions,
                                     point_weights=None, blocking_mesh=None, skin_occupancy=None,
                                     view_cells=None, obstacles=None, view_targets=None, target_blocking_mesh=None):
    """Run the carver for ``settings.mode`` and return the per-voxel scores.

    Parameters
    ----------
    point_weights : np.ndarray (N,) | None
        Per-sample-point design weights (edge_taper); weighted modes only.
    view_cells : view_regions.ViewCells | None
        The cells of the view regions; the view mode only.
    view_targets : view_targets.TargetSamples | None
        The samples on the view targets, in place of *view_cells*; the view
        mode only.
    target_blocking_mesh : context_geometry.BlockingMesh | None
        The view targets, which block their own target rays; only with
        *view_targets*.
    blocking_mesh : context_geometry.BlockingMesh | None
        Context and terrain: the ray carvers drop the rays that hit it;
        ``tilted_plane`` does not read it.
    obstacles : sky_obstacles.ObstacleTable | None
        The band obstacles: the sun and sky rays behind one are dropped. The
        view mode and ``tilted_plane`` are never given one.
    skin_occupancy : torch.Tensor | None
        The solid mass every carver's skin rule reads (max volume, context,
        ground); None: the max volume.

    Returns
    -------
    raw_scores : np.ndarray, float32, shape (X*Y*Z,)
        Flat scores in the grid's C order, in ``MODES[mode].score_unit``:
        time-based in m²·h, the weighted modes in patch-weight units times
        m² (kWh for irradiance and benefit, m² of fully hidden sky for
        daylight and radiative_cooling).
    scores_kind : {"violation_count", "weighted_sum"}
    patch_weights : np.ndarray | torch.Tensor | None
        Per-sky-patch weights, or per view cell (weighted modes only).
    ray_drop : context_geometry.RayDrop | None
        What the obstacles, the context and the terrain dropped, and in the
        view mode the ground before a region starts; None when no ray was
        tested (no *obstacles* or *blocking_mesh*, and in the view mode no
        region with a start) and for ``tilted_plane``.
    view_traces : tuple | None
        The view mode only: the carver's ``view_parts``, ``view_skip_bits``
        and ``view_sub_rays``, which the view measure needs, and its
        ``view_heights``; None otherwise.  With *view_targets* the parts are
        sample ranges and the skip masks have one entry per ray.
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

    # Without context or terrain the carvers are called exactly as before.
    solid = {} if skin_occupancy is None else {"skin_occupancy": skin_occupancy}
    with_context = {**solid, **({} if blocking_mesh is None else {"blocking_mesh": blocking_mesh})}
    if obstacles is not None:
        with_context["obstacles"] = obstacles

    # Route by the registry's score_kind so that a new violation-count mode
    # without a carver raises here instead of falling through to the
    # weighted sky-patch carver.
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
            # Each count is one (sample point, sun position) ray the voxel
            # blocks. A sample point stands for ~grid_step² of protected
            # surface and a sun position for 1/sun_steps_per_hour h, so the
            # score is shaded area x duration (m²·h): a numeric threshold
            # then means the same at any sampling density.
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

    # weighted_sum: all sky-patch modes and the view mode share one carver.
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
    # Each blocked ray adds its patch weight (times its point's edge_taper
    # weight) per m² of protected surface; a sample point stands for
    # ~grid_step² of it, as in time-based above. The score is then the
    # weighted quantity the voxel blocks (kWh, or m² of fully hidden sky),
    # which does not change with the sample spacing.
    sample_area = float(settings.grid_step) ** 2
    raw_scores = np.asarray(carve_out.raw_voxel_scores, dtype=np.float32) * np.float32(sample_area)
    # The view mode tests its sub-rays also with the ground rule alone (a region with a start and no blocking mesh), and
    # its target rays against the targets themselves.
    tested = blocking_mesh is not None or view_cells is not None or view_targets is not None or obstacles is not None
    view_traces = None if view_cells is None and view_targets is None else (
        carve_out.view_parts, carve_out.view_skip_bits, carve_out.view_sub_rays, carve_out.view_heights)
    return (raw_scores, spec.score_kind, carve_out.patch_weights, carve_out.ray_drop if tested else None,
            view_traces)


def preprocessing(
    cfg: Union[user_config, str, Path],
    out_dir: Union[str, Path]
) -> PreprocessingResult:
    """First stage of the 3-stage envelope pipeline: per-voxel obstruction scoring.

    Converts a maximum-volume mesh and a set of insolation test surfaces into
    a 3-D scalar field where each voxel carries a score indicating how much it
    blocks sun or sky from the test surfaces.  The steps are:

    1. Voxelization: the maximum-volume mesh is rasterized into a cubic
       occupancy grid with edge length ``cfg.voxel_size``.  This and the
       next two steps run in a local frame whose origin is the max volume's
       minimum corner; persisted coordinates are shifted back to world space.
    2. Surface sampling: the test surfaces are point-sampled (spacing
       ``cfg.grid_step``), giving test points with outward normals.  The
       test surface PLY file may contain several disjoint mesh components
       (e.g. separate facade panels, a ground plane and a courtyard, or a
       PV array).  All components are sampled and their ray contributions
       added into a single score grid.
    3. Ray casting: for every test point, rays are cast through the voxel
       grid according to the configured mode.  Each voxel that blocks a ray
       accumulates a weight that depends on the mode:

       * ``time-based``: sun-position rays for the configured analysis period;
         a voxel's score is the protected-surface area it shades times the
         duration, in m²·h (each sample point stands for ~grid_step² m²).
       * ``tilted_plane``: one ray per sample point at the plane angle; a
         non-zero score means the voxel lies on or above at least one plane.
       * sky-patch modes (``irradiance``, ``benefit``, ``daylight``,
         ``radiative_cooling``): rays go toward the sky patches, each
         patch carrying a mode-specific weight; a voxel's score is the sum
         of the weights of the rays it blocks times the area each sample
         point stands for (grid_step²): the solar energy it blocks in kWh
         (irradiance, benefit), or the sky it hides in m² of fully hidden
         sky (daylight, radiative_cooling; their weights sum to 1).

    With the optional context (``cfg.context_path``) and terrain
    (``cfg.terrain_path``) meshes, step 1 also removes every voxel column the
    context overlaps and the voxels below the ground, and in the ray-based
    modes step 3 drops every ray that hits the context or the terrain before
    scoring (unless ``cfg.context_blocks_rays`` is off; a view run with
    ``cfg.protect_hidden_views`` on drops only the rays that hit the terrain).
    ``tilted_plane`` loses the voxels only.

    Parameters
    ----------
    cfg : user_config | str | Path
        A validated ``user_config`` instance, or a filesystem path to a YAML /
        JSON configuration file that will be loaded and validated.
    out_dir : str | Path
        Output directory for this stage; created if it does not exist.
        Artifacts are written directly into it, diagnostics into its
        ``diagnostics/`` subfolder.

    Returns
    -------
    PreprocessingResult
        Frozen dataclass with paths and metadata for the completed stage.

    Raises
    ------
    InputError
        If the mesh or required EPW file is missing, the voxel grid is empty,
        the context or the terrain leaves nothing of it, no test-surface
        points are sampled, or, in radiative_cooling mode, the test surfaces
        do not face up.
    ConfigError
        If the grid is too large (more than
        ``grid_planning.MAX_GRID_VOXELS``, 500,000,000, checked before it is
        allocated).

    Persisted artifacts
    -------------------
    ``scores.npy``
        Flat ``float32`` array of length X*Y*Z (C order of the voxel grid)
        with raw obstruction scores; thresholding reshapes it.
    ``voxel_grid.npy``
        Occupancy grid (uint8, 1 = inside the max volume, without the voxels
        context and terrain removed) so downstream stages can skip
        re-voxelization.
    ``footprint.json``
        The max volume's plan projection in world xy (``{"polygons": [{"exterior":
        [[x, y], ...], "holes": [...]}, ...]}``), without the columns context
        took, which massing reads instead of the input mesh.  An empty list when the projection failed; massing then
        uses the voxel footprint.
    ``test_points.npy``, ``test_normals.npy``, ``analysis_mesh.json``
        Sample points (world coordinates), their normals, and the analysis
        mesh, for diagnostics and display.
    ``patch_weights.npy``
        Per-sky-patch weights (sky-patch modes), or per view cell (view mode).
    ``view_measure.npz``
        The view mode only: the view cells (or the target samples and the
        local frame's world position), the test points and the grid in
        the local frame, and the parts the carver traced with their skip
        masks (``view_measure.ViewMeasure``), so thresholding can measure
        the view kept without a mesh.
    ``view_heights.npy``
        The view mode only: flat ``float32`` like ``scores.npy``, per voxel
        the height above the lowest test point of the highest one whose
        sight line crosses it, -1.0 where none does
        (``carving.VIEW_HEIGHT_NONE``).
    ``performance_measure.npz``
        daylight, irradiance, benefit and radiative_cooling, with
        ``cfg.performance_readout``: the test points and the grid in the
        local frame, the check metric's value per sky patch, the rays that
        the context, the terrain and the band obstacles block (also with
        ``context_blocks_rays`` off) and what reaches each test point on an empty site
        (``performance_measure.PerformanceMeasure``), so thresholding can
        measure the performance without a mesh.
    ``manifest.json``
        Machine-readable manifest (``PreprocessingManifest``) recording a
        random ``run_id`` (new on every run), grid shape, world origin, voxel
        size, mode, score kind and score unit, and file paths relative to the
        manifest's folder.  Written last, so a failed run leaves no manifest.
    ``diagnostics/``
        ``diagnostic.json`` (summary statistics and wall/CPU timings),
        ``config_snapshot.json``, and, with ``cfg.diagnostic_plots``, the
        score histogram and sky-patch weight plots.
    """
    with stage_context("preprocessing") as context:
        conf = _resolve_cfg(cfg)
        settings = PreprocessingSettings.from_config(conf)
        options = RunOptions.from_config(conf)
        validate_inputs(settings)  # fail fast on missing mesh/EPW files
        # A run that fails midway must not leave the previous manifest pointing
        # at half-overwritten arrays: the manifest is written last.
        out_path = begin_stage(out_dir, _PREPROCESSING_OUTPUTS)
        # The snapshot holds the whole config, which the stage itself does not read.
        dump_config_snapshot(conf, ensure_diag(out_path))
        return _run_preprocessing(settings, options, out_path, context)


def _to_local(mesh, frame: np.ndarray):
    """A copy of *mesh* shifted into the local frame as the max volume is (rounded to 1 µm); None stays None."""
    if mesh is None:
        return None
    mesh = mesh.copy()
    mesh.vertices = np.round(mesh.vertices - frame, 6)
    return mesh


def _run_preprocessing(settings: PreprocessingSettings, options: RunOptions, out_path: Path,
                       context: RunContext) -> PreprocessingResult:
    """The computation of :func:`preprocessing`, from its own settings only.

    *out_path* is the stage folder, already cleared by :func:`begin_stage`.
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
    # Work in a local frame anchored at the max volume's min corner.  Rays,
    # voxelization and sampling run in float32; georeferenced coordinates
    # (UTM northings ~4.5e6 m) leave float32 a resolution of ~0.5 m.  Every
    # persisted coordinate is shifted back to world space below.
    # Local coordinates are rounded to 1 µm: subtracting a large frame leaves
    # ~1e-9 m of rounding noise, enough to flip sampling decisions for points
    # that lie exactly on panel edges, so the same scene placed elsewhere
    # would sample (and carve) slightly differently.
    frame = np.asarray(mesh_env.bounds[0], dtype=np.float64)
    max_volume_highest_z = float(mesh_env.bounds[1][2])     # world z, for massing
    footprint = _max_volume_footprint(mesh_env)   # world xy, before the shift
    mesh_env = mesh_env.copy()
    mesh_env.vertices = np.round(mesh_env.vertices - frame, 6)
    mesh_insol = mesh_insol.copy()
    mesh_insol.vertices = np.round(mesh_insol.vertices - frame, 6)
    # The optional context and terrain, in the same local frame.
    context_mesh, terrain_mesh = (_to_local(load_optional_mesh(path, name), frame) for path, name in (
        (settings.context_path, "context"), (settings.terrain_path, "terrain")))
    # The view targets, in the same local frame; refused by name when a file has no faces.
    target_names = [target.name for target in settings.view_targets or []] if settings.mode == "view" else []
    target_meshes = [_to_local(mesh, frame) for mesh in load_view_targets(settings)] if target_names else []
    _mark("load_meshes")

    # voxelize checks the grid size against grid_planning.MAX_GRID_VOXELS
    # before allocating anything.
    voxel_grid, origin, extent, resolution = voxelize(mesh_env, settings, device=resolved_device)
    context_report, removed_columns, blocking_mesh, solid = None, None, None, None
    if context_mesh is not None or terrain_mesh is not None:
        voxel_grid, solid, removed_columns, context_report = _remove_context_voxels(
            voxel_grid, origin, resolution, settings.voxel_size, context_mesh, terrain_mesh, resolved_device)
        # The angle rule traces no rays to the sky; with context_blocks_rays off the rays are not tested. A view
        # criterion that protects hidden views tests its rays against the terrain only.
        if settings.mode != "tilted_plane" and settings.context_blocks_rays:
            blocking_mesh = build_blocking_mesh(
                [terrain_mesh] if _protects_hidden_views(settings) else [context_mesh, terrain_mesh], resolved_device)
    # A view criterion's targets hide their own back: they block its target rays always, also with protect_hidden_views
    # or context_blocks_rays off. They take no space: the voxels and the skin mass above do not read them.
    target_blocking_mesh = build_blocking_mesh(target_meshes, resolved_device) if target_meshes else None
    # Band obstacles block sun and sky, with or without context. A sight line and the angle rule are never blocked by them.
    obstacles = None
    if settings.mode not in ("view", "tilted_plane"):
        obstacles = obstacle_table(settings.sky_obstacles, settings.north_deg, resolved_device)
    _mark("voxelize")
    skipped_surfaces = SkippedSurfaces()
    pts, norms, analysis_mesh, sample_weights, taper_stats = sample_surface(mesh_insol, settings, skipped_surfaces)
    _mark("sample_surface")
    if pts.shape[0] == 0:
        raise InputError(
            "No sample points were generated from the test surface. "
            "Check that test_surface_path contains valid geometry and that "
            "grid_step is not larger than the surface extent."
        )

    mode = settings.mode
    if mode == "radiative_cooling":
        _check_radiative_cooling_surface(norms)

    # edge_taper weights each sample point's contribution to the scores. The
    # violation-count modes count rays without weights, so there it is
    # ignored with a warning.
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

    # A view criterion's sight lines start at its viewpoint; the test points written stay on the surfaces.
    surface_points, surface_normals, points_left_out = pts, norms, 0
    if mode == "view":
        pts, norms, point_weights, points_left_out = _seen_from(settings, pts, norms, point_weights)

    view_cells, run_cells, view_targets = None, None, None
    if mode == "view" and target_meshes:
        # Samples about one voxel apart on the targets, the ends of the sight lines.
        view_targets = target_samples(target_meshes, spacing=float(settings.voxel_size), seed=0)
        _warn_coarsened_targets(target_names, view_targets)
        _warn_targets_in_max_volume(target_names, view_targets, voxel_grid, origin, float(extent) / int(resolution))
    elif mode == "view":
        # The view regions' cells, sized from the run's voxels and its farthest grid corner.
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

    # The view measure stays in the local frame: thresholding traces it on this grid without a mesh.
    view_measure_path, view_heights_path, view_points_top_m, view_points_lowest_z = None, None, None, None
    if view_traces is not None:
        view_parts, view_skip_bits, view_sub_rays, view_heights = view_traces
        # Per voxel, the height above the lowest test point of the highest one whose sight line crosses it.
        view_heights_path = out_path / "view_heights.npy"
        np.save(view_heights_path, np.asarray(view_heights, dtype=np.float32), allow_pickle=False)
        # The highest test point whose view counts: one left out for a standing person protects nothing at any height.
        counted = np.ones(len(pts), dtype=bool) if point_weights is None else np.asarray(point_weights) > 0
        view_points_top_m = float(pts[counted if counted.any() else slice(None), 2].max() - pts[:, 2].min())
        # The lowest test point in the model's coordinates: the datum of the heights, which the app names where a height is set.
        view_points_lowest_z = float(surface_points[:, 2].min() + frame[2])
    if view_cells is not None or view_targets is not None:
        view_measure_path = out_path / "view_measure.npz"
        # The mass the skin rule read: the max volume plus context and ground when the run has them.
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
            # The samples stay in the local frame with the rest; its world position turns them back for drawing.
            frame=np.asarray(frame, dtype=np.float64) if view_targets is not None else None,
        )
        # The view an empty site leaves depends on preprocessing only: measured once here, per test point and per
        # view cell (or target sample), read by every thresholding.
        measure.open_empty, measure.open_empty_of_cell = measure.open_by_cell(
            np.zeros((int(resolution),) * 3, dtype=np.uint8), device=resolved_device)
        measure.save(view_measure_path)
        if view_targets is not None:
            _warn_unseen_targets(target_names, view_targets, measure.open_empty_of_cell)

    # Back to world coordinates for everything persisted.
    world_origin = np.asarray(origin, dtype=np.float64) + frame
    if removed_columns is not None and removed_columns.any():
        # Massing must not put plates in the columns context took.
        footprint = subtract_columns(footprint, removed_columns, world_origin, float(settings.voxel_size))

    # Persist patch weights for downstream performance reporting
    if patch_weights is not None:
        pw_path = out_path / "patch_weights.npy"
        pw_np = patch_weights.cpu().numpy() if hasattr(patch_weights, 'cpu') else np.asarray(patch_weights)
        np.save(pw_path, pw_np, allow_pickle=False)
    else:
        pw_path = None
        pw_np = None

    # The performance measure, in the local frame like the view measure: every test point, with the obstacles and the solid
    # mass the scores were made with. The context and the terrain always block its rays, as they do in the check
    # (solar_check): through scoring's mesh, or one built here when context_blocks_rays is off and scoring has none.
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

    # Persist test points and normals for diagnostics and GH visualization
    test_points_path = out_path / "test_points.npy"
    test_normals_path = out_path / "test_normals.npy"
    np.save(test_points_path, surface_points.astype(np.float64) + frame, allow_pickle=False)
    np.save(test_normals_path, surface_normals, allow_pickle=False)

    # Persist voxel grid so thresholding and exporting can reuse it without
    # re-voxelizing
    import torch
    voxel_grid_path = out_path / "voxel_grid.npy"
    np.save(voxel_grid_path, voxel_grid.cpu().numpy() if isinstance(voxel_grid, torch.Tensor) else voxel_grid, allow_pickle=False)

    # Persist analysis mesh for downstream visualization and diagnostics
    if analysis_mesh is not None:
        analysis_mesh.vertices = analysis_mesh.vertices + frame
        analysis_mesh_path = out_path / "analysis_mesh.json"
        analysis_mesh_path.write_text(
            json.dumps(analysis_mesh.to_dict()), encoding="utf-8"
        )
    else:
        analysis_mesh_path = None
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

    # Per-stage diagnostics: the stage builds the summary and the writer puts
    # it (and the plots) on disk. The public preprocessing function writes
    # the config snapshot.
    diag_dir = ensure_diag(out_path)
    rs = np.asarray(raw_scores)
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
        "analysis_mesh_path": str(analysis_mesh_path) if analysis_mesh_path else None,
        "test_normals_path": str(test_normals_path),
        "scores_path": str(scores_path),
        "score_stats": score_statistics(rs, detailed=options.diagnostics),
    }
    # In the view mode a region with a start drops the rays that land before it starts, with or without context.
    ground_rule_used = view_cells is not None and bool(np.any(view_cells.starts_at_m > 0.0))
    # The Context section reports the rays tested against the context, the terrain or the ground rule; a run whose only
    # tested rays met band obstacles has none.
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
        # Taper transparency: record what the design constraint excluded.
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
            # Per region, the level of its ground rule in model coordinates; None for a region without a start.
            "levels": [None if region.starts_at_m is None
                       else float(region.level_m if region.level_m is not None else default_level + frame[2])
                       for region in settings.view_regions],
            "protect_hidden_views": bool(settings.protect_hidden_views),
            # The highest test point above the lowest, in metres: the range of the height field.
            "points_top_m": view_points_top_m,
            # The z of the lowest test point in the model's coordinates, from which those heights are measured.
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
            # The rays to the samples; of them those the context and the terrain blocked (as in "context", which a run
            # without context and terrain does not have), and of the rest those the targets themselves blocked.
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
        # Provenance: which physics-derived schedule weighted this carve.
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
    # Plots are drawn by the writer after this point, so the timings below
    # cover the computation; the step label is kept for readers of the report.
    _mark("diagnostic_plots_done")
    # One diagnostic file per stage. Step timings are cumulative (seconds
    # since the stage started); subtract consecutive entries to get the
    # duration of each step.
    summary["timings"] = {
        "wall_seconds": float(time.perf_counter() - _t0_wall),
        "cpu_seconds": float(time.process_time() - _t0_cpu),
        "steps": {k: round(v, 3) for k, v in _step_times.items()},
    }
    write_preprocessing_diagnostics(
        summary, diag_dir, settings, options,
        PreprocessingPlotInputs(raw_scores=rs, patch_weights=pw_np, weight_unit=weight_unit, score_unit=score_unit),
    )
    # Manifest last (see begin_stage at the start).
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