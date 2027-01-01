"""
UrbanSolarCarver: sun and shade check
=====================================

Per test point, how much sun, solar energy or sky reaches it past each of
several geometries: the maximum volume before carving, the carved
envelope and the building massing after, and none of them ("open").  The
blocking meshes (context and terrain) block in every column.  The check
needs no carving run: it samples the test surfaces itself.  The meshes
are traced, not voxels, because voxel stair-steps and voxels up to one
edge beyond the true surface bias the values.

The metrics and their settings are in :mod:`check_settings`.  Directions
(:func:`check_directions`) are the sun positions of the period for sun
hours, and otherwise Tregenza's 145 sky patches.  With ``rays_per_patch``
1 a patch is traced through Ladybug's patch centre; above 1 it is traced as
the carving traces it, through ``rays_per_patch`` jittered sub-rays, one in
each cell of equal solid angle, placed by a hash of the test point's index,
the patch and the cell (:func:`sky_patches.sub_ray_directions`).  A
direction carries a value: an hour share for sun hours, the patch's
radiation for the solar energies (Ladybug sky matrix, Perez), or an
analytic sky weight for the sky metrics, which are normalised by an
unobstructed horizontal surface; a sub-ray carries an equal share of its
patch's value.  The metrics of the view studies weight every direction by
its solid angle alone; their directions lie in cells of their own
(:func:`_view_directions`, :func:`feature_directions`).  A view study
traces every point twice: from the surface, the directions in front of it,
and from the eyes of a person standing on it, in every direction.

:func:`evaluate_test_points` traces every direction a test point faces
against a mesh with Warp's BVH ray queries
(``warp_kernels.mesh_visible_weight_kernel``) and sums the values of the
visible ones, times the cosine of incidence except for sun hours.  A
carved envelope and massing are clipped by the maximum volume: they block
only inside it.  :func:`solar_check` does this for a list of
:class:`CheckGeometry` and writes ``check_points.npz``,
``check_values.npz`` and ``check_summary.json``.  :func:`run_geometries` lists
a run's maximum volume, envelope and massing.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Dict, NamedTuple, Optional, Union

import numpy as np

from ..check_files import (COVERED_POINTS, DOWNWARD_NORMAL_Z, EXACT_SURFACE_TOLERANCE, FACE_CLIP_RULE, FACE_POINTS_RULE, FACES_AWAY, INSIDE_NEIGHBOR, LEFT_OUT_POINTS, POINTS_FILE, SKY_FILE,
                           STANDING_PREFIX, STEEP_POINTS, SUMMARY_FILE, VALUES_FILE,
                           file_fingerprint, ground_cover_rule, run_geometry_files, slopes_of)
from ..settings.check_settings import CHECK_METRICS, CheckSettings, settings_digest
from ..compute_device import resolve_compute_device, warp_device_name
from ..package_version import __version__
from ..run_context import active_context, report_issue, report_progress
from ..settings.site_location import site_of
from ..rays.sky_obstacles import obstacle_table

if TYPE_CHECKING:
    import trimesh

# The geometry the other columns are compared with in the summary.
BASELINE = "max_volume"
# The column traced with none of the geometries (the blocking meshes still block).
OPEN_VARIANT = "open"
# The site without the new building and without its neighbors: the terrain alone (view studies of test surfaces).
WITHOUT_CONTEXT = "without_context"
# Rays per kernel launch, about: keeps every launch well under the GPU watchdog's time limit.
_RAYS_PER_LAUNCH = 1 << 25
# Hits closer than this to a ray's origin are ignored (m).
_MIN_HIT = 1e-3
# A quick sun hours study samples the sun on every n-th day, n chosen so that the period gives at most about this many positions.
QUICK_SUN_POSITIONS = 240
# The fewest segments of the ground disc's polygon (ground_disc).
GROUND_DISC_MIN_SEGMENTS = 64
# A point whose normal has an upward part above this is on ground a building can stand on (covered_points).
UPWARD_NORMAL_Z = 0.7
# The two viewpoints of a view study (CheckSettings.viewpoint).
VIEWPOINTS = ("surface", "standing")
# Under a standing person the ground is looked for this far below the surface (m), on surfaces more than this far from level and from a
# wall (degrees): a level surface hides nothing at eye height, and a wall has nothing under it.
GROUND_REACH, LEVEL_DEG = 0.5, 1.0
# The band of view_band, to each side of the horizon (degrees), and the columns and rows its cells are cut in.
VIEW_BAND_DEG, VIEW_BAND_COLUMNS, VIEW_BAND_ROWS = 30.0, 30, 6
# The directions of view_horizontal, evenly around the horizon.
HORIZONTAL_VIEW_DIRECTIONS = 360
# The widths the cells of distant features are tried at (degrees): the first at which all of them together need at most this many
# rays a point, the last whatever they need (the painted squares are 2 degrees wide).
FEATURE_CELL_DEGREES, MAX_FEATURE_RAYS = (0.5, 1.0, 2.0), 8192
# The distance (m) within which a ground point is on the outline of a building (covered_points).
ON_OUTLINE = 1e-3


class CheckDirections(NamedTuple):
    """The directions of a check and what each carries (:func:`check_directions`).

    With ``sub_side`` above 1, direction ``j`` is a slot: sub-ray
    ``j % sub_side**2`` of patch ``patch_ids[j]``, whose direction the kernel
    draws per test point (``directions`` then holds the patch centre)."""
    directions: np.ndarray   # (D, 3) float32 unit vectors toward the sun or the sky, model coordinates
    values: np.ndarray       # (D,) float64 value of each direction
    use_cosine: bool         # a visible direction adds value * cos(incidence), else value
    scale: float             # the visible sum times this is the metric (100 / horizontal sum for %, else 1)
    unit: str
    patch_ids: Optional[np.ndarray] = None   # (D,) int32 sky patch of each direction; None for the sun
    sub_side: int = 1                        # sub-rays per patch = sub_side**2; 1 traces `directions`
    day_step: int = 1                        # sun hours: the sun sampled on every day_step-th day (quick), 1 for every day
    cells: Optional[np.ndarray] = None       # (N, 4) the cells patch_ids names, as tregenza_patch_cells; None: Tregenza's patches
    eye_height: float = 0.0                  # above 0: trace from this height straight above the point, in every direction (m)


def check_directions(settings: CheckSettings) -> CheckDirections:
    """The directions and values of *settings*' metric.

    * sun_hours: the sun positions of the period at ``sun_steps_per_hour``,
      above ``min_altitude``, each worth 1 / ``sun_steps_per_hour`` h, no
      cosine.
    * solar_energy, useful_solar_energy: the sky patches, each carrying its
      cumulative radiation (kWh/m², Ladybug sky matrix over the period's
      hours, as in irradiance and benefit carving); with the cosine, a
      visible sum is the energy the surface receives.
    * sky_component: CIE overcast luminance (1 + 2 sin α) / 3 at the patch
      centre times the patch's solid angle; cooling_sky: the solid angle
      times the clear sky's emissivity deficit at the centre
      (:func:`sky_patches.sky_emissivity_deficit`); sky_view: the solid
      angle over π.  :func:`sky_patches.sky_metric_patch_values` gives the
      three.  These are percentages of an unobstructed horizontal
      surface: ``scale`` is 100 over the cosine-weighted sum of every patch
      for a normal pointing up, the cosine taken at the patch centre for one
      ray per patch and as its mean over the patch for sub-rays, so that
      jittered sub-rays reach 100 on average.

    The sky patches are not turned by ``north_deg``: as in the carving, they
    lie in the model's frame and the radiation of each is computed for the
    turned sky (:func:`sky_patches.compute_EPW_based_weights`).  With
    ``rays_per_patch`` above 1 each patch becomes ``rays_per_patch`` slots
    that share its value equally (``patch_ids``, ``sub_side``).

    * sky_exposure: the solid angle alone, no cosine; 100 is the whole dome.

    The metrics of the view studies: :func:`_view_directions`.
    """
    spec = CHECK_METRICS[settings.metric]
    if spec.group == "view":
        return _view_directions(settings)
    if settings.metric == "sun_hours":
        from ..sun_and_sky.sun import get_sun_vectors, sample_period
        datetimes, _hoys = sample_period(settings, steps_per_hour=settings.sun_steps_per_hour)
        # Quick: every day_step-th day of the period, each kept day counting for the days it stands for (the last group may be
        # shorter). The weights go by group, since get_sun_vectors drops the positions below the lowest altitude.
        days = list(dict.fromkeys((moment.month, moment.day) for moment in datetimes))
        day_step = max(1, math.ceil(len(datetimes) / QUICK_SUN_POSITIONS)) if settings.quick else 1
        groups: Dict[int, list] = {}
        for moment in datetimes:
            index = days.index((moment.month, moment.day)) if day_step > 1 else 0
            if index % day_step == 0:
                groups.setdefault(min(day_step, len(days) - index), []).append(moment)
        parts, weights = [], []
        for counted_days, moments in groups.items():
            found = get_sun_vectors(settings.epw_path, moments, settings.min_altitude,
                                    north_deg=settings.north_deg, time_basis=settings.time_basis,
                                    site=site_of(settings))
            found = np.asarray(found.cpu().numpy() if hasattr(found, "cpu") else found, dtype=np.float64).reshape(-1, 3)
            parts.append(found)
            weights.append(np.full(len(found), counted_days / settings.sun_steps_per_hour))
        suns = np.concatenate(parts) if parts else np.zeros((0, 3))
        values = np.concatenate(weights) if weights else np.zeros(0)
        if len(suns):
            suns /= np.linalg.norm(suns, axis=1, keepdims=True)
        else:
            report_issue("no_sun_positions",
                         f"No sun position of the check period is above {settings.min_altitude:g}°, "
                         f"so every test point has 0 sun hours.")
        return CheckDirections(suns.astype(np.float32), values, False, 1.0, spec.unit, day_step=day_step)

    from ladybug.viewsphere import view_sphere
    from ..sun_and_sky.sky_patches import sky_metric_patch_values, tregenza_patch_cells
    side = math.isqrt(settings.rays_per_patch)
    sub = side * side
    centres = np.array([[v.x, v.y, v.z] for v in view_sphere.tregenza_dome_vectors], dtype=np.float64)
    cells = tregenza_patch_cells()
    solid_angles = (cells[:, 1] - cells[:, 0]) * (cells[:, 3] - cells[:, 2])

    def slots(values, scale):
        patch_ids = np.repeat(np.arange(len(centres), dtype=np.int32), sub)
        return CheckDirections(centres[patch_ids].astype(np.float32), values[patch_ids] / sub, True, scale,
                               spec.unit, patch_ids, side)

    if settings.metric in ("solar_energy", "useful_solar_energy"):
        return slots(_patch_radiation(settings), 1.0)
    if settings.metric == "sky_exposure":
        return slots(solid_angles, 100.0 / float(solid_angles.sum()))._replace(use_cosine=False)
    # sky_component, cooling_sky and sky_view
    return slots(*sky_metric_patch_values(settings.metric, settings.rays_per_patch, settings.dew_point_celsius,
                                          settings.bliss_k))


def _cell_directions(cells: np.ndarray, side: int, unit: str) -> CheckDirections:
    """Directions over *cells* (sin altitude low and high, azimuth low and high clockwise from +y), *side* squared sub-rays in
    each, every direction weighted by the solid angle it stands for; all of them together are 100."""
    sub = side * side
    solid_angles = (cells[:, 1] - cells[:, 0]) * (cells[:, 3] - cells[:, 2])
    sin_alt, azimuth = (cells[:, 0] + cells[:, 1]) / 2.0, (cells[:, 2] + cells[:, 3]) / 2.0
    cos_alt = np.sqrt(1.0 - sin_alt ** 2)
    centres = np.stack([cos_alt * np.sin(azimuth), cos_alt * np.cos(azimuth), sin_alt], axis=1)
    ids = np.repeat(np.arange(len(cells), dtype=np.int32), sub)
    return CheckDirections(centres[ids].astype(np.float32), solid_angles[ids] / sub, False, 100.0 / float(solid_angles.sum()), unit,
                           ids, side, cells=cells)


def _view_directions(settings: CheckSettings) -> CheckDirections:
    """The directions of a view study's metric, each weighted by its solid angle, without a cosine. They follow the view types of
    Ladybug's View Percent (the definitions, not its code):

    * view_sphere: every direction, as Tregenza's patches and their mirror below the horizon.
    * view_band: from :data:`VIEW_BAND_DEG` below to as much above the horizon, in cells of equal solid angle.
    * view_horizontal: :data:`HORIZONTAL_VIEW_DIRECTIONS` level directions.

    100 is all of them, so a facade with nothing in front of it has 50.  They are traced from the surface; :func:`standing_directions`
    gives the same directions from a person's eyes.  Distant features have directions for each
    (:func:`feature_directions`) and raise ValueError here.
    """
    from ..sun_and_sky.sky_patches import tregenza_patch_cells
    spec = CHECK_METRICS[settings.metric]
    side = math.isqrt(settings.rays_per_patch)
    if settings.metric == "view_horizontal":
        azimuths = (np.arange(HORIZONTAL_VIEW_DIRECTIONS) + 0.5) * 2.0 * math.pi / HORIZONTAL_VIEW_DIRECTIONS
        level = np.stack([np.sin(azimuths), np.cos(azimuths), np.zeros_like(azimuths)], axis=1)
        return CheckDirections(level.astype(np.float32), np.ones(len(level)), False, 100.0 / len(level), spec.unit)
    if settings.metric == "view_band":
        sines = np.linspace(-1.0, 1.0, VIEW_BAND_ROWS + 1) * math.sin(math.radians(VIEW_BAND_DEG))
        edges = np.linspace(0.0, 2.0 * math.pi, VIEW_BAND_COLUMNS + 1)
        cells = np.array([[low, high, left, right] for low, high in zip(sines[:-1], sines[1:])
                          for left, right in zip(edges[:-1], edges[1:])])
    elif settings.metric == "view_sphere":
        cells = np.asarray(tregenza_patch_cells(), dtype=np.float64)
        cells = np.concatenate([cells, np.stack([-cells[:, 1], -cells[:, 0], cells[:, 2], cells[:, 3]], axis=1)])
    else:
        raise ValueError(f"'{settings.metric}' has directions for each feature: feature_directions")
    return _cell_directions(cells, side, spec.unit)


def standing_directions(directions: CheckDirections, settings: CheckSettings) -> CheckDirections:
    """*directions* from the eyes of a person standing at each point, ``settings.person_height_m`` above it, in every direction.
    From a level surface itself the level directions would lie in its plane and count as nothing."""
    return directions._replace(eye_height=float(settings.person_height_m))


def feature_directions(settings: CheckSettings) -> list[tuple[str, float, CheckDirections]]:
    """For each distant feature of *settings* (``view_regions``): its name, its share of the solid angle of them all, and its
    directions, scaled so that the whole feature is 100.  The value of view_features is the sum of share times value."""
    from ..settings.view_regions import view_cells
    side = max(2, math.isqrt(settings.rays_per_patch))
    for cell_deg in FEATURE_CELL_DEGREES:
        cells = [view_cells([region], settings.north_deg, cell_deg).cells for region in settings.view_regions]
        if sum(len(own) for own in cells) * side * side <= MAX_FEATURE_RAYS:
            break
    angles = np.array([float(((own[:, 1] - own[:, 0]) * (own[:, 3] - own[:, 2])).sum()) for own in cells])
    return [(region.name, float(angle / angles.sum()), _cell_directions(own, side, settings.spec.unit))
            for region, angle, own in zip(settings.view_regions, angles, cells)]


def sky_patch_values(directions: CheckDirections) -> Optional[np.ndarray]:
    """The value each sky patch carries (the sum of its slots' values), in the order of Ladybug's Tregenza patches; None when
    the directions are not the sky's patches (the sun positions of sun_hours, the cells of a view study)."""
    if directions.patch_ids is None or directions.cells is not None:
        return None
    return np.bincount(directions.patch_ids, weights=directions.values, minlength=int(directions.patch_ids.max()) + 1)


def _patch_radiation(settings: CheckSettings) -> np.ndarray:
    """Cumulative radiation per sky patch (kWh/m²) for the solar energy metrics."""
    import torch
    from ..sun_and_sky.sky_patches import compute_EPW_based_weights
    from ..sun_and_sky.sun import sample_period
    _datetimes, hoys = sample_period(settings, steps_per_hour=1)
    simulated = None
    if settings.metric == "useful_solar_energy" and settings.simulated_weights_path:
        from ..typical_room.simulated_weights import read_simulated_weights
        benefit, harm, _meta = read_simulated_weights(settings.simulated_weights_path)
        simulated = (benefit, harm)
    weights = compute_EPW_based_weights(
        "irradiance" if settings.metric == "solar_energy" else "benefit",
        settings.epw_path, hoys, device=torch.device("cpu"),
        balance_temperature=settings.balance_temperature, balance_offset=settings.balance_offset,
        north=settings.north_deg, include_harm=settings.include_harm, simulated_weights=simulated,
        site=site_of(settings),
    )
    return weights.cpu().numpy().astype(np.float64)


def evaluate_test_points(
    points,
    normals,
    directions: CheckDirections,
    mesh=None,
    *,
    clip_mesh=None,
    blocking=None,
    surface_tolerance: float = EXACT_SURFACE_TOLERANCE,
    clip_tolerance: float = EXACT_SURFACE_TOLERANCE,
    blocking_tolerance: float = EXACT_SURFACE_TOLERANCE,
    origin_offset: float = 0.01,
    ray_length: float = 3000.0,
    frame=None,
    device=None,
    progress=None,
    obstacles=None,
) -> np.ndarray:
    """The metric at every test point past *mesh* and *blocking* (either may be None).

    Every direction in front of a point (positive cosine to its normal)
    that nothing blocks adds its value, times the cosine when
    ``directions.use_cosine``; the sum is multiplied by
    ``directions.scale``.  With ``directions.sub_side`` above 1 a sky
    direction is traced as the carving's jittered sub-ray of its patch, the
    hash taking the point's index in *points* as its point id, and the
    cosine is that of the sub-ray.  A ray is blocked where it runs inside the
    mesh's solid and, with *clip_mesh*, inside that solid too: a carved
    envelope or massing is clipped by the maximum volume this way, so the
    part of a voxel or smoothed surface that lies past the maximum volume
    blocks nothing.  The blocking meshes block wherever the ray meets them.
    Ray origins move ``origin_offset`` along the normal and crossings
    within 1 mm of the origin are ignored.  A ray from an origin inside a
    solid but within the solid's tolerance of a face of it that faces the
    test surface's way, which leaves the solid at a height of at most that
    tolerance above the test surface's plane and within ten times that
    distance along the ray, starts outside it: the mesh then lies a little
    outside its own test surface, as a smoothed or voxel envelope does
    around the facades it was carved for.  A test surface deeper in a
    solid is blocked.  With ``directions.eye_height`` above 0, every point is
    traced from that height straight above it in every direction, behind its
    surface too, and an origin inside a solid is blocked.

    Parameters
    ----------
    points, normals : array, shape (P, 3)
        Test points (world coordinates) and outward unit normals.
    directions : CheckDirections
    mesh : trimesh.Trimesh or None
        Closed triangle mesh with outward normals, in the frame of *points*.
    clip_mesh : trimesh.Trimesh or None
        Closed mesh that *mesh* blocks inside of only.
    blocking : trimesh.Trimesh, path, or a list of them, or None
        Geometry that blocks on its own (context, terrain): meshes or mesh
        files, joined into one mesh.
    surface_tolerance, clip_tolerance, blocking_tolerance : float
        Each mesh's tolerance in meters: the run's voxel size suits a
        carved envelope, :data:`EXACT_SURFACE_TOLERANCE` drawn geometry.
    frame : array of 3 floats, optional
        Subtracted from every coordinate before the float32 tracing; default
        the points' minimum corner.
    device : torch.device or str, optional
        ``'auto'`` (default), ``'cpu'`` or ``'cuda'``; Warp traces on it.
    progress : callable(int), optional
        Called with the number of launches done, after each launch.
    obstacles : sky_obstacles.ObstacleTable, optional
        Band obstacles (far things drawn as directions): a direction, or a
        sky sub-ray, behind one adds nothing to any point.  None: no
        obstacles, and the lookup is skipped.

    Returns
    -------
    np.ndarray, shape (P,), float64
    """
    import warp as wp
    from ..rays.warp_kernels import mesh_visible_weight_kernel, require_dda_backend
    device = resolve_compute_device(device or "auto")
    require_dda_backend(device)
    wp_device = warp_device_name(device)
    points = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    normals = np.asarray(normals, dtype=np.float64).reshape(-1, 3)
    num_points = len(points)
    num_dirs = len(directions.directions)
    if num_points == 0 or num_dirs == 0:
        return np.zeros(num_points)
    frame = points.min(axis=0) if frame is None else np.asarray(frame, dtype=np.float64)
    normals = normals / np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    wp_points = wp.array((points - frame).astype(np.float32), dtype=wp.vec3, device=wp_device)
    wp_normals = wp.array(normals.astype(np.float32), dtype=wp.vec3, device=wp_device)
    wp_dirs = wp.array(np.ascontiguousarray(directions.directions, dtype=np.float32), dtype=wp.vec3, device=wp_device)
    wp_values = wp.array(np.asarray(directions.values, dtype=np.float32), dtype=float, device=wp_device)
    # Sky sub-rays: the kernel draws each slot's direction from the patch's extent, the point's index here and
    # the slot's place in its patch, as the carving does.  With sub_side 1 the arrays are placeholders.
    sub_side = int(directions.sub_side)
    if sub_side > 1:
        from ..sun_and_sky.sky_patches import tregenza_patch_cells
        cells = tregenza_patch_cells() if directions.cells is None else directions.cells
        patch_ids = directions.patch_ids
    else:
        cells, patch_ids = np.zeros((1, 4)), np.zeros(1)
    wp_cells = wp.array(cells.astype(np.float32), dtype=wp.vec4, device=wp_device)
    wp_patch_ids = wp.array(np.asarray(patch_ids, dtype=np.int32), dtype=int, device=wp_device)
    out = wp.zeros(num_points, dtype=wp.float64, device=wp_device)
    if obstacles is not None:
        use_obstacles = 1
        obstacle_tensor = obstacles.cells.to(device).contiguous()   # kept alive for the launches
        wp_obstacle_cells = wp.from_torch(obstacle_tensor, dtype=wp.uint8)
        north_rad = float(np.radians(obstacles.north_deg))
    else:
        use_obstacles, north_rad = 0, 0.0
        wp_obstacle_cells = wp.zeros(1, dtype=wp.uint8, device=wp_device)

    def _bvh(trimesh_mesh):
        if trimesh_mesh is None or not len(trimesh_mesh.faces):
            return None
        arrays = dict(
            points=wp.array((np.asarray(trimesh_mesh.vertices, dtype=np.float64) - frame).astype(np.float32),
                            dtype=wp.vec3, device=wp_device),
            indices=wp.array(np.asarray(trimesh_mesh.faces, dtype=np.int32).ravel(), dtype=wp.int32,
                             device=wp_device),
        )
        try:
            # A surface-area-heuristic BVH traces a 267k-triangle smoothed envelope about twice as fast as the
            # default one (District example, 2308 directions: 3.1 s against 7.4 s on an RTX 3060).
            return wp.Mesh(**arrays, bvh_constructor="sah")
        except TypeError:   # a Warp without the option
            return wp.Mesh(**arrays)

    # The BVHs stay referenced here until the launches are done.
    blocking_mesh, _blocking_paths = join_blocking(blocking)
    bvhs = [(_bvh(mesh), surface_tolerance), (_bvh(clip_mesh), clip_tolerance), (_bvh(blocking_mesh), blocking_tolerance)]
    mesh_args = [value for bvh, tolerance in bvhs
                 for value in (bvh.id if bvh else 0, int(bvh is not None), float(tolerance))]
    chunk = max(1, _RAYS_PER_LAUNCH // num_points)
    context = active_context()
    for launch, start in enumerate(range(0, num_dirs, chunk)):
        if context is not None:
            context.raise_if_cancelled()
        wp.launch(
            mesh_visible_weight_kernel, dim=num_points, device=wp_device,
            inputs=[*mesh_args, use_obstacles, wp_obstacle_cells, north_rad, wp_points, wp_normals, wp_dirs, wp_values, int(directions.use_cosine),
                    sub_side, wp_cells, wp_patch_ids,
                    start, min(start + chunk, num_dirs), float(origin_offset), float(directions.eye_height), _MIN_HIT, float(ray_length), out],
        )
        wp.synchronize_device(wp_device)
        if progress is not None:
            progress(launch + 1)
    return out.numpy() * directions.scale


def join_blocking(blocking):
    """The blocking meshes (context, terrain) as one mesh, and the paths they were read from.

    *blocking* is None, a mesh, a mesh file path, or a list of them; the
    meshes are joined into one (``None`` when there are no triangles).
    """
    import trimesh
    from ..geometry.io import load_mesh
    items = [] if blocking is None else (list(blocking) if isinstance(blocking, (list, tuple)) else [blocking])
    meshes, paths = [], []
    for item in items:
        if isinstance(item, (str, Path)):
            paths.append(str(item))
            item = load_mesh(str(item))
        if item is not None and len(item.faces):
            meshes.append(item)
    if not meshes:
        return None, paths
    return (meshes[0] if len(meshes) == 1 else trimesh.util.concatenate(meshes)), paths


def launch_count(num_points: int, num_directions: int) -> int:
    """How many kernel launches :func:`evaluate_test_points` makes, for progress totals."""
    if num_points == 0 or num_directions == 0:
        return 0
    chunk = max(1, _RAYS_PER_LAUNCH // num_points)
    return -(-num_directions // chunk)


# --- test points ---------------------------------------------------------------------------------------------------

class CheckPoints(NamedTuple):
    """The test points of a check (:func:`sample_test_surfaces`)."""
    points: np.ndarray    # (P, 3) float64 world coordinates
    normals: np.ndarray   # (P, 3) float64 outward unit normals
    quads: np.ndarray     # (P, 4, 3) float64 corners of the patch of test surface each point stands for


def sample_test_surfaces(test_surfaces, spacing: float, frame=None) -> CheckPoints:
    """Sample the test surfaces every *spacing* meters, as preprocessing samples them.

    Uses :func:`surface_sampling.discretize_surface_with_normals` in a local
    frame anchored at *frame* (default the surfaces' minimum corner) and
    rounded to 1 µm, as preprocessing does; with the maximum volume's
    minimum corner as *frame*, the points equal an analysis's at the same
    spacing.  *test_surfaces* is a trimesh.Trimesh or a mesh file path.

    Raises
    ------
    InputError
        When no point is sampled.
    """
    from ..errors import InputError
    from ..geometry.io import load_mesh
    from ..geometry.surface_sampling import discretize_surface_with_normals
    mesh = load_mesh(str(test_surfaces)) if isinstance(test_surfaces, (str, Path)) else test_surfaces
    frame = np.asarray(mesh.bounds[0] if frame is None else frame, dtype=np.float64)
    local = mesh.copy()
    local.vertices = np.round(local.vertices - frame, 6)
    points, normals, analysis_mesh, _weights, _taper = discretize_surface_with_normals(local, spacing)
    if len(points) == 0 or analysis_mesh is None:
        raise InputError(
            f"No test points were sampled from the test surfaces at a spacing of {spacing:g} m: check that they are "
            f"flat panels, each a single flat face; a folded or curved surface gives no point.")
    quads = np.asarray(analysis_mesh.vertices, dtype=np.float64)[np.asarray(analysis_mesh.faces)] + frame
    return CheckPoints(np.asarray(points, dtype=np.float64) + frame, np.asarray(normals, dtype=np.float64), quads)


def _no_points() -> CheckPoints:
    return CheckPoints(np.zeros((0, 3)), np.zeros((0, 3)), np.zeros((0, 4, 3)))


def _joined_points(parts) -> CheckPoints:
    """The points of *parts* (CheckPoints) one after another."""
    parts = [part for part in parts if part is not None and len(part.points)]
    if not parts:
        return _no_points()
    return CheckPoints(*(np.concatenate([getattr(part, name) for part in parts]) for name in ("points", "normals", "quads")))


def sample_triangles(mesh, spacing: float, seed: int = 0) -> CheckPoints:
    """Points spread over the triangles of *mesh*, about one per ``spacing**2`` of area: each triangle gets the whole part of its
    area over ``spacing**2`` and one more point with the chance of the rest, the points uniform in it, from a generator seeded
    with *seed* (a rerun gives the same points).  Each point has its triangle's normal and, for drawing, a square patch of side
    *spacing* in the triangle's plane centred on it.  For meshes whose flat pieces are mostly smaller than the spacing (a
    smoothed envelope), where :func:`sample_test_surfaces` would give almost no point."""
    rng = np.random.default_rng(seed)
    triangles = np.asarray(mesh.triangles, dtype=np.float64)
    if not len(triangles):
        return _no_points()
    expected = np.asarray(mesh.area_faces, dtype=np.float64) / (spacing * spacing)
    counts = np.floor(expected).astype(np.int64) + (rng.random(len(expected)) < expected % 1.0)
    owner = np.repeat(np.arange(len(triangles)), counts)
    if not len(owner):
        return _no_points()
    # Uniform in a triangle: fold the unit square's upper half onto the lower one.
    u, v = rng.random(len(owner)), rng.random(len(owner))
    folded = u + v > 1.0
    u[folded], v[folded] = 1.0 - u[folded], 1.0 - v[folded]
    a, b, c = triangles[owner, 0], triangles[owner, 1], triangles[owner, 2]
    points = a + (b - a) * u[:, None] + (c - a) * v[:, None]
    normals = np.asarray(mesh.face_normals, dtype=np.float64)[owner]
    # An axis in the plane: across the normal from up, or from x for a face that faces up or down.
    reference = np.where(np.abs(normals[:, 2:3]) > 0.9, [[1.0, 0.0, 0.0]], [[0.0, 0.0, 1.0]])
    first = np.cross(reference, normals)
    first /= np.linalg.norm(first, axis=1, keepdims=True)
    second = np.cross(normals, first)
    half = spacing / 2.0
    quads = np.stack([points + (sx * first + sy * second) * half
                      for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))], axis=1)
    return CheckPoints(points, normals, quads)


def points_inside(points, mesh, *, on_surface: float = 0.0, frame=None, device=None) -> np.ndarray:
    """Whether each of *points* lies inside the solid of *mesh* (bodies that touch or stack each count as their own solid), by
    the generalised winding number (``warp_kernels.points_inside_mesh_kernel``), or with *on_surface* above 0, within that
    distance of its surface (a point on a face plane, where the solid's edge cannot be told)."""
    import warp as wp
    from ..rays.warp_kernels import _near_mesh_kernel, points_inside_mesh_kernel, require_dda_backend
    points = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    if not len(points) or mesh is None or not len(mesh.faces):
        return np.zeros(len(points), dtype=bool)
    device = resolve_compute_device(device or "auto")
    require_dda_backend(device)
    wp_device = warp_device_name(device)
    frame = points.min(axis=0) if frame is None else np.asarray(frame, dtype=np.float64)
    bvh = wp.Mesh(points=wp.array((np.asarray(mesh.vertices, dtype=np.float64) - frame).astype(np.float32), dtype=wp.vec3,
                                  device=wp_device),
                  indices=wp.array(np.asarray(mesh.faces, dtype=np.int32).ravel(), dtype=wp.int32, device=wp_device),
                  support_winding_number=True)
    inside = wp.zeros(len(points), dtype=wp.uint8, device=wp_device)
    reach = float(np.linalg.norm(np.ptp(np.vstack([points, mesh.vertices]), axis=0))) * 2.0 + 1.0
    wp_points = wp.array((points - frame).astype(np.float32), dtype=wp.vec3, device=wp_device)
    wp.launch(points_inside_mesh_kernel, dim=len(points), device=wp_device, inputs=[bvh.id, wp_points, reach, inside])
    result = inside.numpy().astype(bool)
    if on_surface > 0.0:
        near = wp.zeros(len(points), dtype=wp.uint8, device=wp_device)
        wp.launch(_near_mesh_kernel, dim=len(points), device=wp_device, inputs=[bvh.id, wp_points, float(on_surface), near])
        result |= near.numpy().astype(bool)
    wp.synchronize_device(wp_device)
    return result


def covered_points(points: CheckPoints, geometry: "CheckGeometry", *, origin_offset: float = 0.01, device=None) -> np.ndarray:
    """Whether each of *points* is on ground that *geometry* stands on: it faces up (less than about 45 degrees from level) and,
    raised by *origin_offset* or by that and the geometry's surface tolerance, lies inside the geometry's mesh and its clip.  The second height is for a
    voxel mesh, whose bottom can stand up to a voxel above the ground.  Ground under an overhang higher than that is not covered.  A point on the outline
    (within :data:`ON_OUTLINE` of a wall) is: the points lie on a grid from the maximum volume's corner, so many do, and rounding
    would decide them."""
    covered = np.zeros(len(points.points), dtype=bool)
    mesh = geometry.mesh
    if not len(points.points) or not len(mesh.faces):
        return covered
    highest = origin_offset + geometry.surface_tolerance
    low, high = np.asarray(mesh.bounds[0], dtype=np.float64), np.asarray(mesh.bounds[1], dtype=np.float64)
    near = np.flatnonzero((points.normals[:, 2] > UPWARD_NORMAL_Z)
                          & np.all(points.points[:, :2] >= low[:2] - ON_OUTLINE, axis=1)
                          & np.all(points.points[:, :2] <= high[:2] + ON_OUTLINE, axis=1)
                          & (points.points[:, 2] >= low[2] - highest) & (points.points[:, 2] <= high[2]))
    for height in (origin_offset, highest):
        raised = points.points[near] + [0.0, 0.0, height]
        inside = points_inside(raised, mesh, on_surface=ON_OUTLINE, device=device)
        if geometry.clip is not None:
            inside &= points_inside(raised, geometry.clip, on_surface=ON_OUTLINE, device=device)
        covered[near] |= inside
    return covered


#: Test points of a geometry's faces this close, in meters, on surfaces that face the same way are one point given twice; two
#: points of one panel are a spacing apart.
REPEATED_WITHIN = 0.001


def _keep(points: CheckPoints, keep: np.ndarray) -> CheckPoints:
    return CheckPoints(points.points[keep], points.normals[keep], points.quads[keep])


def _each_once(points: CheckPoints) -> CheckPoints:
    """*points* without those that repeat an earlier one: within :data:`REPEATED_WITHIN` of it on a surface that faces the same way."""
    from scipy.spatial import cKDTree
    pairs = cKDTree(points.points).query_pairs(REPEATED_WITHIN, output_type="ndarray")      # the earlier of the two first
    same_way = np.einsum("ij,ij->i", points.normals[pairs[:, 0]], points.normals[pairs[:, 1]]) > 0.999
    keep = np.ones(len(points.points), dtype=bool)
    keep[pairs[same_way, 1]] = False
    return _keep(points, keep)


def sample_geometry_faces(mesh, spacing: float, frame, clip=None, origin_offset: float = 0.01, device=None,
                          clip_depth: Optional[float] = None) -> CheckPoints:
    """The test points on the faces of a study's geometry (*mesh*, closed, facing out), in *frame* (see
    :func:`sample_test_surfaces`).

    The faces that face down are left out (:func:`without_downward_faces`: they stand on the ground or face it).  The rest is
    sampled as flat panels (:func:`flat_pieces`, :func:`sample_test_surfaces`) when at least half its area lies in flat
    pieces of at least ``spacing**2``, else triangle by triangle (:func:`sample_triangles`; a smoothed envelope).  The sampler
    keeps the points on a panel's outline, so the walls of two floors both give the points on the line between them; each is
    kept once (:func:`_each_once`).  A point
    whose position moved *origin_offset* along its normal lies inside *mesh*, or within half that of its surface, is on a
    face covered by another (the top of a floor under the next floor of a massing, or the foot of the wall above it) and is
    dropped; with *clip* (the maximum volume, for the envelope and the massing), so is a point that lies outside *clip* further
    than *clip_depth* times √3 from its surface (*origin_offset* without a depth): a face further past the maximum volume than
    that.  A study gives the geometry's surface tolerance (the voxel size): a voxel envelope stands outside the maximum volume
    by up to a voxel's diagonal, as its voxels touch its surface.  The distance is the true one, not one along the point's
    normal: a facade on the voxel grid beside a slanted face of the maximum volume stands at an angle to it, and moved a voxel
    along its normal it can still lie outside (on the model examples/test_inputs/new_building that dropped 541 of the
    envelope's 1,723 m² of faces, 2026-12-17)."""
    faces = without_downward_faces(mesh)
    if not len(faces.faces):
        return _no_points()
    pieces = flat_pieces(faces)
    piece_areas = np.array([part.area for part in pieces.split(only_watertight=False)]) if len(pieces.faces) else np.zeros(0)
    large = float(piece_areas[piece_areas >= spacing * spacing].sum())
    if large >= 0.5 * float(faces.area):
        from ..errors import InputError
        try:
            points = _each_once(sample_test_surfaces(pieces, spacing, frame))
        except InputError:      # the sampler's refusal when no flat piece gives a point; another error is a bug and goes up
            points = _no_points()
    else:
        points = sample_triangles(faces, spacing)
    if not len(points.points):
        return points
    margin = origin_offset / 2.0
    keep = ~points_inside(points.points + points.normals * origin_offset, mesh, on_surface=margin, frame=frame, device=device)
    if clip is not None:
        reach = origin_offset if clip_depth is None else max(float(clip_depth) * math.sqrt(3.0), origin_offset)
        keep &= points_inside(points.points, clip, on_surface=reach, frame=frame, device=device)
    return _keep(points, keep)


# --- the check -----------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class CheckGeometry:
    """One geometry a check compares: a column of its results."""
    name: str                       # key in the values and the summary: "max_volume", "envelope", "massing"
    label: str                      # for people
    mesh: "trimesh.Trimesh"
    clip: "Optional[trimesh.Trimesh]" = None    # the maximum volume, for a carved envelope or massing
    surface_tolerance: float = EXACT_SURFACE_TOLERANCE
    path: Optional[str] = None      # the file it was read from, recorded with its size and time


class SolarCheckResult(NamedTuple):
    """What :func:`solar_check` computed and wrote."""
    settings: CheckSettings
    unit: str
    points: CheckPoints
    values: Dict[str, np.ndarray]   # "open" and each geometry's name -> (P,) float64 per test point
    summary: dict                   # the contents of check_summary.json
    folder: Optional[Path]          # where the files were written, None when not written
    covered: Optional[np.ndarray] = None    # (P,) bool: on ground under the study's building or a neighbor (covered_points); None when not told
    left_out: Optional[np.ndarray] = None   # (P,) uint8, a view study's marks (left_out_points); None for other studies
    # A view study: the values of a standing person (``values`` has those from the surface), and the points too steep for one
    standing_values: Optional[Dict[str, np.ndarray]] = None
    steep: Optional[np.ndarray] = None      # (P,) bool (steep_points)


#: How far below and above a surface that faces up the body of a neighbor is looked for, to tell its roof, in meters: a roof drawn
#: this much too low or too high is still the neighbor's roof.
ROOF_REACH = 0.2


def points_on_neighbors(points: CheckPoints, context, geometry_count: int = 0, *, device=None) -> np.ndarray:
    """(P,) bool: the points on the roof of a closed body of *context* (a mesh whose bodies face out, or None): they face up, the body
    is :data:`ROOF_REACH` below them and not the same distance above. Never the last *geometry_count* points, the building's own."""
    on = np.zeros(len(points.points), dtype=bool)
    if context is None:
        return on
    up = np.flatnonzero(points.normals[:len(on) - geometry_count, 2] > UPWARD_NORMAL_Z)
    below, above = (points.points[up] + [0.0, 0.0, height] for height in (-ROOF_REACH, ROOF_REACH))
    on[up] = points_inside(below, context, device=device) & ~points_inside(above, context, on_surface=ON_OUTLINE, device=device)
    return on


def left_out_points(points: CheckPoints, context, features, geometry_count: int = 0, *, origin_offset: float = 0.01,
                    on_neighbors: Optional[np.ndarray] = None, device=None) -> np.ndarray:
    """The points a view study has no figure for, (P,) uint8: :data:`check_files.INSIDE_NEIGHBOR` on ground inside a closed body
    of *context* (a mesh whose bodies face out, or None; :func:`covered_points`), not told for the last *geometry_count* points,
    the building's own, nor for the points *on_neighbors* (:func:`points_on_neighbors`: a roof drawn a little too low);
    :data:`check_files.FACES_AWAY` on a surface that faces none of *features* (:func:`feature_directions`;
    None for a metric without features)."""
    marks = np.zeros(len(points.points), dtype=np.uint8)
    if features is not None:
        marks[~np.any([_faces(points, directions) for _name, _share, directions in features], axis=0)] = FACES_AWAY
    if context is not None:
        inside = covered_points(points, CheckGeometry("context", "Context", context, surface_tolerance=0.0),
                                origin_offset=origin_offset, device=device)
        inside[len(inside) - geometry_count:] = False
        if on_neighbors is not None:
            inside &= ~on_neighbors
        marks[inside] = INSIDE_NEIGHBOR
    return marks


def _faces(points: CheckPoints, directions: CheckDirections) -> np.ndarray:
    """(P,) bool: whether the surface at each point faces the middle of one of the cells of *directions*."""
    centres = np.unique(directions.directions, axis=0).astype(np.float64)
    facing = np.zeros(len(points.normals), dtype=bool)
    for start in range(0, len(facing), 32768):          # in blocks: points times directions can take gigabytes
        block = slice(start, start + 32768)
        for first in range(0, len(centres), 256):
            facing[block] |= (points.normals[block] @ centres[first:first + 256].T > 0.0).any(axis=1)
    return facing


def steep_points(points: CheckPoints, max_slope_deg: float) -> np.ndarray:
    """(P,) bool: the points whose surface is more than *max_slope_deg* from level, which suit no standing person."""
    return slopes_of(points.normals) > max_slope_deg


def unsupported_slopes(points: CheckPoints, settings: CheckSettings, blocking=None, *, mesh=None, device=None) -> np.ndarray:
    """(P,) bool: the points on slopes facing up with nothing under them (*blocking*, *mesh*): such a slope does not block the view
    uphill of a standing person.  Level surfaces are not told, since they hide nothing at eye height, nor walls."""
    none_under = np.zeros(len(points.points), dtype=bool)
    slopes = slopes_of(points.normals)
    sloped = np.flatnonzero((slopes > LEVEL_DEG) & (slopes < 90.0 - LEVEL_DEG))
    if len(sloped):
        height = float(settings.person_height_m)
        down = CheckDirections(np.array([[0.0, 0.0, -1.0]], dtype=np.float32), np.ones(1), False, 1.0, "", eye_height=height)
        none_under[sloped] = evaluate_test_points(points.points[sloped], points.normals[sloped], down, mesh, blocking=blocking,
                                                  ray_length=height + GROUND_REACH, device=device) > 0.5
    return none_under


def _feature_means(points: CheckPoints, features, values_of_feature: dict, steep: np.ndarray, on_ground: np.ndarray) -> list:
    """For each of *features* its name and, for each viewpoint, the mean share of it in view per column of
    ``values_of_feature[viewpoint]`` (a list of ``{column: values}``): "suitable" over the points that suit the viewpoint and "all"
    over every point, without those *on_ground* under a building and, from the surface, those that do not face the feature; None
    without such a point."""
    means = []
    for part, (name, _share, directions) in enumerate(features):
        seen = {"surface": ~on_ground & _faces(points, directions), "standing": ~on_ground}
        suits = {"surface": steep, "standing": ~steep}
        means.append({"name": name, **{viewpoint: {
            which: {column: float(values[where].mean()) for column, values in values_of_feature[viewpoint][part].items()} if where.any() else None
            for which, where in (("suitable", seen[viewpoint] & suits[viewpoint]), ("all", seen[viewpoint]))}
            for viewpoint in VIEWPOINTS}})
    return means


def _statistics(values: np.ndarray, baseline: Optional[np.ndarray], tolerance: float) -> Optional[dict]:
    """None without values. Minimum, 10th percentile, mean and maximum of *values*; with *baseline*, the mean change and the shares of
    test points better and worse by more than *tolerance*.  Every point stands for about the same test area, so a
    share of points is a share of test area."""
    if not len(values):
        return None
    stats = {
        "min": float(np.min(values)),
        "p10": float(np.percentile(values, 10)),
        "mean": float(np.mean(values)),
        "max": float(np.max(values)),
    }
    if baseline is not None:
        change = values - baseline
        stats["mean_change"] = float(np.mean(change))
        stats["share_improved"] = float(np.mean(change > tolerance))
        stats["share_worse"] = float(np.mean(change < -tolerance))
    return stats


def solar_check(
    test_surfaces,
    geometries,
    settings: CheckSettings,
    *,
    blocking=None,
    sampling_frame=None,
    out_dir: Union[str, Path, None] = None,
    device=None,
    summary_extra: Optional[dict] = None,
    geometry_points: Optional[CheckPoints] = None,
    ground_points: Optional[CheckPoints] = None,
    reuse_points: Optional[tuple] = None,
    standing: Optional[CheckGeometry] = None,
    context=None,
    without_context: Optional[list] = None,
) -> SolarCheckResult:
    """The check's metric per test point for each of *geometries*, and with none of them ("open").

    Samples *test_surfaces* (a mesh or a mesh file) every
    ``settings.sample_spacing`` meters (:func:`sample_test_surfaces`, in
    *sampling_frame*; None for none) and appends *ground_points* (the points on the terrain, :func:`terrain_points`) and
    *geometry_points* (the points on a geometry's faces, :func:`sample_geometry_faces`) after them (or takes *reuse_points*, ``(points, geometry point count)`` read back from an
    earlier run whose surfaces and spacing were the same, and keeps its points file).  Test surfaces that give no point
    while the geometry's faces give some are reported (issue ``study_surfaces_without_points``) and the check runs on the
    geometry's points; with no point at all it raises InputError.  It then
    traces each geometry with :func:`evaluate_test_points`, clipped by its
    ``clip`` mesh and with its own surface tolerance.  *blocking* (meshes or
    mesh files, or None: the context and terrain), joined into one mesh,
    blocks in every column, "open" included.  The summary compares the
    other columns with the geometry named ``max_volume``.  With *standing*, the geometry a study stands on the site, the points on
    the ground under it are marked (:func:`covered_points`), and with *context* (the neighbors' mesh) those under a neighbor; their
    values and the summary's statistics stay as they are.

    A view study (``settings.view_from``) has its own cases.  Of test surfaces: "without_context" first, with the meshes of
    *without_context* blocking instead of *blocking* (None for no such column), then "open" and the geometries; of the new
    building: the geometries alone.  Each column is traced from both viewpoints, the surface (``values``) and a standing person
    (``standing_values``), so either can be shown without a run.  Its points without a figure are marked
    (:func:`left_out_points`, with *context*, the neighbors' mesh) and so are those too steep for a person (:func:`steep_points`);
    the summary's statistics are given for each viewpoint over the points that suit it, without the marked and the covered ones.
    ``view_features`` traces each feature on its own; the summary's ``features`` gives the mean view of each
    (:func:`_feature_means`) on the empty site and with the geometry of ``settings.geometry``, and ``method`` the rules and
    tolerances the result was computed with.

    With *out_dir*, writes there ``check_points.npz`` (the points, normals
    and the corner quads of their patches, float32 relative to ``frame``),
    ``check_values.npz`` (one float32 array per column, and the marks of *standing* as ``covered_points`` and of a view study as ``left_out_points``), for a sky
    metric ``check_sky.json`` (the value of each sky patch,
    :func:`sky_patch_values`; removed for sun hours) and last
    ``check_summary.json``: the metric, its unit, the settings, the columns
    with their meshes, times and statistics, and the size and time of every
    file read.

    Parameters
    ----------
    test_surfaces : trimesh.Trimesh or path
    geometries : sequence of CheckGeometry
    settings : CheckSettings
    blocking : trimesh.Trimesh, path, a list of them, or None
    sampling_frame : array of 3 floats, optional
        The frame the test surfaces are sampled in (see :func:`sample_test_surfaces`).
    out_dir : path, optional
    device : optional
        ``'auto'`` (default), ``'cpu'`` or ``'cuda'``.
    summary_extra : dict, optional
        Keys added to the summary as they are (see :func:`simulate_study`).
    """
    geometries = list(geometries)
    names = [geometry.name for geometry in geometries]
    if len(set(names)) != len(names) or OPEN_VARIANT in names:
        raise ValueError(f"solar_check: geometry names must be unique and not {OPEN_VARIANT!r}, got {names}")
    test_surface_path = str(test_surfaces) if isinstance(test_surfaces, (str, Path)) else None
    blocking_mesh, blocking_paths = join_blocking(blocking)
    device = resolve_compute_device(device or "auto")
    from ..errors import InputError
    if reuse_points is not None:
        check_points, geometry_count = reuse_points
        surfaces_gave_none = test_surfaces is not None and geometry_count == len(check_points.points)
    else:
        geometry_points = geometry_points if geometry_points is not None else _no_points()
        surfaces_gave_none = False
        surface_points = _no_points()
        if test_surfaces is not None:
            try:
                surface_points = sample_test_surfaces(test_surfaces, settings.sample_spacing, sampling_frame)
            except InputError:
                # The surfaces gave no point.  With points on the geometry's faces the study runs on those and says so;
                # with none it is refused with the sampler's message.
                if not len(geometry_points.points) and ground_points is None:
                    raise
                surfaces_gave_none = ground_points is None      # beside the ground's points, the sampler's warning says it
        check_points = _joined_points([surface_points, ground_points, geometry_points])
        geometry_count = len(geometry_points.points)
    if not len(check_points.points):
        raise InputError(f"No test points were sampled at a spacing of {settings.sample_spacing:g} m.")
    if surfaces_gave_none:
        # Said again when the points are read back (all of them on the geometry), so every run of the study says it.
        report_issue(
            "study_surfaces_without_points",
            f"The study surfaces gave no test point at a spacing of {settings.sample_spacing:g} m (each must be a single "
            f"flat face); the study ran on the {len(check_points.points):,} test points on the geometry's faces alone.",
            spacing_m=f"{settings.sample_spacing:g}", points=len(check_points.points))
    covered = None
    if standing is not None:
        covered = covered_points(check_points, standing, origin_offset=settings.origin_offset, device=device)
        covered[len(covered) - geometry_count:] = False         # the building's own faces
    frame = check_points.points.min(axis=0)
    view_study = settings.view_from is not None
    if context is not None and not view_study:                  # a view study marks this ground in left_out, below
        under_neighbor = left_out_points(check_points, context, None, geometry_count, origin_offset=settings.origin_offset, device=device,
                                         on_neighbors=points_on_neighbors(check_points, context, geometry_count, device=device)) == INSIDE_NEIGHBOR
        covered = under_neighbor if covered is None else covered | under_neighbor
    features = feature_directions(settings) if settings.metric == "view_features" else None
    # What each column sums: the metric's directions, or each feature's with its share of the value.
    parts = [(1.0, check_directions(settings))] if features is None else [(share, own) for _name, share, own in features]
    directions = parts[0][1]
    on_neighbors = points_on_neighbors(check_points, context, geometry_count, device=device) if view_study else None
    left_out = (left_out_points(check_points, context, features, geometry_count, origin_offset=settings.origin_offset,
                                on_neighbors=on_neighbors, device=device) if view_study else None)
    steep = steep_points(check_points, settings.standing_max_slope_deg) if view_study else None
    # What the statistics count: every point, or those that suit the viewpoint and have a figure from it
    counted = {"surface": np.ones(len(check_points.points), dtype=bool)}
    if view_study:
        on_ground = left_out == INSIDE_NEIGHBOR if covered is None else (left_out == INSIDE_NEIGHBOR) | covered
        counted = {"surface": steep & (left_out == 0) & ~on_ground, "standing": ~steep & ~on_ground}

    obstacles = obstacle_table(settings.sky_obstacles if settings.spec.reads_sky_obstacles else None, settings.north_deg, device)
    columns = [(geometry.name, geometry) for geometry in geometries]
    if settings.view_from != "building":
        columns.insert(0, (OPEN_VARIANT, None))
    if without_context is not None:
        columns.insert(0, (WITHOUT_CONTEXT, None))
    blocking_of = {name: blocking_mesh for name, _geometry in columns}
    if without_context is not None:
        blocking_of[WITHOUT_CONTEXT] = join_blocking(without_context)[0]
    feature_columns = (OPEN_VARIANT, settings.geometry)
    viewpoints = VIEWPOINTS if view_study else VIEWPOINTS[:1]
    values_of_feature = {viewpoint: [{} for _ in features or ()] for viewpoint in viewpoints}
    per_column = sum(launch_count(len(check_points.points), len(own.directions)) for _share, own in parts) * len(viewpoints)
    total = per_column * len(columns)
    of_viewpoint: Dict[str, Dict[str, np.ndarray]] = {viewpoint: {} for viewpoint in viewpoints}
    values = of_viewpoint["surface"]
    timings: Dict[str, float] = {}
    for index, (name, geometry) in enumerate(columns):
        started = time.perf_counter()
        done_before = index * per_column
        for viewpoint, part in ((viewpoint, part) for viewpoint in viewpoints for part in range(len(parts))):
            share, own = parts[part]
            column_values = of_viewpoint[viewpoint]
            traced = evaluate_test_points(
                check_points.points, check_points.normals, own if viewpoint == "surface" else standing_directions(own, settings),
                geometry.mesh if geometry else None,
                clip_mesh=geometry.clip if geometry else None, blocking=blocking_of[name],
                surface_tolerance=geometry.surface_tolerance if geometry else EXACT_SURFACE_TOLERANCE,
                origin_offset=settings.origin_offset, ray_length=settings.ray_length, frame=frame, device=device,
                obstacles=obstacles,
                progress=lambda launch, done_before=done_before: report_progress(done_before + launch, total),
            )
            done_before += launch_count(len(check_points.points), len(own.directions))
            if features is None:
                column_values[name] = traced
                continue
            column_values[name] = column_values.get(name, 0.0) + share * traced
            if name in feature_columns:
                values_of_feature[viewpoint][part][name] = traced
        timings[name] = time.perf_counter() - started


    def statistics_of(viewpoint: str, name: str) -> Optional[dict]:
        own, where = of_viewpoint[viewpoint], counted[viewpoint]
        open_values = own[columns[0][0]] if OPEN_VARIANT not in own else own[OPEN_VARIANT]
        compared = own[BASELINE][where] if BASELINE in own and name not in (WITHOUT_CONTEXT, OPEN_VARIANT, BASELINE) else None
        return _statistics(own[name][where], compared, 1e-3 * max(float(np.max(open_values)) if len(open_values) else 0.0, 1e-9))

    view_summary = {}
    if view_study:
        unsupported = ~on_ground & unsupported_slopes(check_points, settings, blocking_mesh, device=device,
                                                      mesh=standing.mesh if standing is not None else None)
        view_summary = {
            "view_from": settings.view_from, "left_out_point_count": int((left_out > 0).sum()),
            "steep_point_count": int(steep.sum()), "steep_share": float(steep[~on_ground].mean()) if (~on_ground).any() else None,
            "on_neighbors": bool(on_neighbors.any()),
            "unsupported_slope_count": {"suitable": int((unsupported & ~steep).sum()), "all": int(unsupported.sum())},
            "method": _method(settings, geometries, parts, features is not None)}

    column_summaries = {}
    for name, geometry in columns:
        column_summaries[name] = {
            "label": geometry.label if geometry else "Without neighbors" if name == WITHOUT_CONTEXT else "Without the building",
            "mesh": file_fingerprint(geometry.path) if geometry else None,
            "clipped": bool(geometry is not None and geometry.clip is not None),
            "surface_tolerance_m": geometry.surface_tolerance if geometry else None,
            "triangles": int(len(geometry.mesh.faces)) if geometry else 0,
            "seconds": round(timings[name], 3),
            "statistics": ({viewpoint: statistics_of(viewpoint, name) for viewpoint in viewpoints} if view_study
                           else statistics_of("surface", name)),
        }
    summary = {
        "usc_version": __version__,
        "metric": settings.metric,
        "label": settings.spec.label,
        "unit": directions.unit,
        "settings": settings.model_dump(),
        "baseline": BASELINE,
        "point_count": int(len(check_points.points)),
        "geometry_point_count": int(geometry_count),
        "covered_point_count": None if covered is None else int(covered.sum()),
        "points_reused": reuse_points is not None,
        "sun_day_step": int(directions.day_step),
        "sample_spacing_m": float(settings.sample_spacing),
        "direction_count": sum(len(own.directions) for _share, own in parts) * len(viewpoints),
        "device": str(device),
        "inputs": {
            "test_surfaces": file_fingerprint(test_surface_path),
            "blocking": [file_fingerprint(path) for path in blocking_paths],
            "weather": file_fingerprint(settings.epw_path) if settings.spec.needs_epw and settings.epw_path else None,
        },
        "blocking_triangles": int(len(blocking_mesh.faces)) if blocking_mesh is not None else 0,
        "columns": column_summaries,
        **view_summary,
        **({"features": _feature_means(check_points, features, values_of_feature, steep, on_ground)} if features is not None else {}),
        **(summary_extra or {}),
    }

    folder = None
    if out_dir is not None:
        folder = Path(out_dir)
        folder.mkdir(parents=True, exist_ok=True)
        summary_path = folder / SUMMARY_FILE
        summary_path.unlink(missing_ok=True)    # written last: a failed check leaves no summary
        if reuse_points is None:        # kept points are in the file already
            np.savez_compressed(
                folder / POINTS_FILE, frame=frame,
                points=(check_points.points - frame).astype(np.float32),
                normals=check_points.normals.astype(np.float32),
                quads=(check_points.quads - frame).astype(np.float32),
                geometry_point_count=np.int64(geometry_count))
        # Uncompressed: two float32 columns write in a fraction of the time compressing them takes (1.3 s on 1.5 million points).
        np.savez(folder / VALUES_FILE, **{name: array.astype(np.float32) for name, array in values.items()},
                 **({} if covered is None else {COVERED_POINTS: covered}),
                 **({} if not view_study else {LEFT_OUT_POINTS: left_out, STEEP_POINTS: steep,
                                               **{STANDING_PREFIX + name: array.astype(np.float32)
                                                  for name, array in of_viewpoint["standing"].items()}}))
        patch_values = sky_patch_values(directions)
        if patch_values is None:
            (folder / SKY_FILE).unlink(missing_ok=True)
        else:
            (folder / SKY_FILE).write_text(json.dumps({"weights": patch_values.tolist()}), encoding="utf-8")
        summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return SolarCheckResult(settings, directions.unit, check_points, values, summary, folder, covered, left_out,
                            of_viewpoint.get("standing"), steep)


def _method(settings: CheckSettings, geometries, parts, of_features: bool) -> dict:
    """The rules and tolerances a view study was computed with, which the app lists under "Calculation settings": *parts*, the
    directions of the metric or of each distant feature (*of_features*)."""
    cell = {"feature_cell_deg": None, "feature_cell_height_deg": None, "lines_per_cell": None}
    if of_features:
        directions = parts[0][1]
        cells = directions.cells
        cell = {"feature_cell_deg": round(float(np.degrees(cells[:, 3] - cells[:, 2]).max()), 3),
                "feature_cell_height_deg": round(float(np.degrees(np.arcsin(cells[:, 1]) - np.arcsin(cells[:, 0])).max()), 3),
                "lines_per_cell": directions.sub_side ** 2}
    return {"person_height_m": float(settings.person_height_m), "standing_max_slope_deg": float(settings.standing_max_slope_deg),
            "sample_spacing_m": float(settings.sample_spacing), "origin_offset_m": float(settings.origin_offset),
            "surface_tolerance_m": max([float(geometry.surface_tolerance) for geometry in geometries], default=None),
            "ray_length_m": float(settings.ray_length), "roof_reach_m": ROOF_REACH,
            "ground_max_slope_deg": round(math.degrees(math.acos(UPWARD_NORMAL_Z)), 1),
            "downward_within_deg": round(math.degrees(math.acos(-DOWNWARD_NORMAL_Z)), 1),
            "direction_count": sum(len(own.directions) for _share, own in parts), **cell}


def load_solar_check(folder: Union[str, Path]) -> Optional[SolarCheckResult]:
    """The check written in *folder* by :func:`solar_check`, or None when there is none."""
    folder = Path(folder)
    summary_path = folder / SUMMARY_FILE
    if not (summary_path.is_file() and (folder / VALUES_FILE).is_file() and (folder / POINTS_FILE).is_file()):
        return None
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    with np.load(folder / VALUES_FILE) as stored:
        values = {name: stored[name].astype(np.float64) for name in stored.files
                  if name not in (COVERED_POINTS, LEFT_OUT_POINTS, STEEP_POINTS) and not name.startswith(STANDING_PREFIX)}
        seen_standing = {name.removeprefix(STANDING_PREFIX): stored[name].astype(np.float64) for name in stored.files
                         if name.startswith(STANDING_PREFIX)}
        steep = stored[STEEP_POINTS] if STEEP_POINTS in stored.files else None
        covered = stored[COVERED_POINTS] if COVERED_POINTS in stored.files else None
        left_out = stored[LEFT_OUT_POINTS] if LEFT_OUT_POINTS in stored.files else None
    with np.load(folder / POINTS_FILE) as stored:
        frame = stored["frame"]
        points = CheckPoints(stored["points"].astype(np.float64) + frame, stored["normals"].astype(np.float64),
                             stored["quads"].astype(np.float64) + frame)
    return SolarCheckResult(CheckSettings(**summary["settings"]), summary["unit"], points, values, summary, folder, covered, left_out,
                            seen_standing or None, steep)


# --- the geometries of a run ---------------------------------------------------------------------------------------

def run_geometries(max_volume_path, run_folder=None, fallback_voxel_size: float = 1.0, only: Optional[str] = None) -> list:
    """The geometries of a run to check: the maximum volume, and the carved envelope and the building massing of
    *run_folder* when they were built (none without a run folder); with *only* ("envelope" or "massing"), the maximum volume
    and that one alone, the others not read; with any other *only*, the maximum volume alone.

    The envelope and the massing are clipped by the maximum volume, with the voxel size of the analysis they were
    built from as their surface tolerance (*fallback_voxel_size* when the chain of manifests does not tell it;
    :func:`check_files.run_geometry_files`, which the service reads too).
    """
    from ..geometry.io import load_mesh
    max_volume = load_mesh(str(max_volume_path))
    geometries = [CheckGeometry("max_volume", "Maximum volume", max_volume, path=str(max_volume_path))]
    if only is not None and only not in ("envelope", "massing"):
        return geometries
    for found in run_geometry_files(run_folder, fallback_voxel_size, report_unusable=only is None, only=only):
        geometries.append(CheckGeometry(found.name, found.label, load_mesh(str(found.path)), clip=max_volume,
                                        surface_tolerance=found.surface_tolerance, path=str(found.path)))
    return geometries


# --- one study of Simulate -----------------------------------------------------------------------------------------

def _refuse_too_many_points(test_surfaces, spacing: float, most_points: int, extra_area: float = 0.0) -> None:
    """Raise InputError when sampling *test_surfaces* (None for none) and *extra_area* m² more (a geometry's faces) every
    *spacing* m would give more than *most_points* points (estimated from their area), naming the spacing that
    fits."""
    from ..errors import InputError
    area = (float(test_surfaces.area) if test_surfaces is not None else 0.0) + float(extra_area)
    estimate = area / (spacing * spacing)
    if estimate <= most_points:
        return
    fitting = math.ceil(math.sqrt(area / most_points) * 100.0) / 100.0
    raise InputError(
        f"The test surfaces ({area:,.0f} m²) would need about {estimate:,.0f} test points at a spacing of "
        f"{spacing:g} m; a study takes at most {most_points:,}. A spacing of {fitting:g} m or more fits. "
        "Or raise Test point limit per study in Project settings (max_study_points).")


def _paths_of(value) -> list:
    """A mesh path or a list of them as a list of strings; none for None."""
    if value is None:
        return []
    return [str(path) for path in value] if isinstance(value, (list, tuple)) else [str(value)]


def flat_pieces(mesh):
    """*mesh* with no vertex shared between its flat pieces (trimesh's facets, the adjacent coplanar faces, and each other face
    alone), the faces wound as they were.  :func:`sample_test_surfaces` samples each connected part that is flat and skips the
    others, so a closed body gives points only once its pieces are apart.

    A piece whose faces cancel (their areas times their normals sum to nothing) is left out: the wall two touching bodies share, a
    face of each, back to back and joined along its foot once the bottoms are gone.  Nothing reaches it, and the sampler would
    report it as a surface with overlapping triangles."""
    import trimesh
    piece = np.full(len(mesh.faces), -1, dtype=np.int64)
    for index, facet in enumerate(mesh.facets):
        piece[facet] = index
    alone = piece < 0
    piece[alone] = len(mesh.facets) + np.arange(int(alone.sum()))
    summed = np.zeros((int(piece.max(initial=-1)) + 1, 3))
    np.add.at(summed, piece, np.asarray(mesh.face_normals) * np.asarray(mesh.area_faces)[:, None])
    areas = np.bincount(piece, weights=mesh.area_faces, minlength=len(summed))
    kept = (np.linalg.norm(summed, axis=1) > 1e-6 * areas)[piece]
    piece = piece[kept]
    keys = np.stack([np.repeat(piece, 3), np.asarray(mesh.faces)[kept].ravel()], axis=1)
    unique, inverse = np.unique(keys, axis=0, return_inverse=True)
    return trimesh.Trimesh(vertices=np.asarray(mesh.vertices)[unique[:, 1]], faces=np.asarray(inverse).reshape(-1, 3),
                           process=False)


def without_downward_faces(mesh):
    """*mesh* without the faces that face down (the bottoms of the surroundings' bodies, which stand on the ground and would read
    no sun or sky, pulling a study's statistics down)."""
    keep = mesh.face_normals[:, 2] > DOWNWARD_NORMAL_Z
    return mesh.submesh([np.flatnonzero(keep)], append=True, repair=False) if not keep.all() else mesh


def ground_disc(centre_xy, radius: float, z: float, spacing: float):
    """A flat disc facing up at height *z*: a polygon inscribed in the circle of *radius* around *centre_xy*, with enough
    segments (at least :data:`GROUND_DISC_MIN_SEGMENTS`) that its edge lies within *spacing* of the circle.  The service gives
    it the compass ring's centre and radius, so the ground a study samples is the one the view draws."""
    import trimesh
    radius = float(radius)
    sagitta = min(max(float(spacing), 1e-6), radius)
    segments = max(GROUND_DISC_MIN_SEGMENTS, math.ceil(math.pi / math.acos(1.0 - sagitta / radius)))
    angles = np.linspace(0.0, 2.0 * math.pi, segments, endpoint=False)
    cx, cy = float(centre_xy[0]), float(centre_xy[1])
    rim = np.column_stack([cx + radius * np.cos(angles), cy + radius * np.sin(angles), np.full(segments, float(z))])
    vertices = np.vstack([[cx, cy, float(z)], rim])
    faces = np.column_stack([np.zeros(segments, dtype=np.int64), 1 + np.arange(segments), 1 + (np.arange(segments) + 1) % segments])
    return trimesh.Trimesh(vertices=vertices, faces=faces, process=False)


def terrain_points(terrain, disc, spacing: float, frame, device=None) -> CheckPoints:
    """Points on the top of *terrain* (a mesh, facing either way) within the circle *disc* (centre x, centre y, radius): one in the
    middle of each square of a plan grid of *spacing* from *frame*, so every square metre of plan counts the same however the
    terrain is meshed.  Each has the normal of its triangle, facing up, and for drawing the patch of its square, whose corners
    follow the terrain (the triangle's plane past its edge).  Squares whose middle lies off the terrain have no point.

    Raises InputError when none has."""
    from ..rays.context_geometry import surface_below
    from ..errors import InputError
    centre, radius, origin = np.asarray(disc[:2], dtype=np.float64), float(disc[2]), np.asarray(frame, dtype=np.float64)[:2]
    device = resolve_compute_device(device or "auto")
    low, high = (np.floor((centre + side * radius - origin) / spacing).astype(np.int64) for side in (-1.0, 1.0))
    across, along = np.meshgrid(*(np.arange(low[axis], high[axis] + 1) for axis in (0, 1)), indexing="ij")
    places = origin + (np.column_stack([across.ravel(), along.ravel()]) + 0.5) * spacing
    places = places[np.hypot(*(places - centre).T) <= radius]
    heights, triangles = surface_below(terrain.vertices, terrain.faces, places, device) if len(places) else (np.zeros(0), np.zeros(0, int))
    found = triangles >= 0
    if not found.any():
        raise InputError("The study samples the ground, but the terrain does not lie around the site: check its position.")
    places, heights = places[found], heights[found]
    corners = np.asarray(terrain.vertices, dtype=np.float64)[np.asarray(terrain.faces)[triangles[found]]]
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    normals *= np.where(normals[:, 2:3] < 0.0, -1.0, 1.0) / np.linalg.norm(normals, axis=1, keepdims=True)
    half = np.array([(-1, -1), (1, -1), (1, 1), (-1, 1)], dtype=np.float64) * (spacing / 2.0)
    quads = np.empty((len(places), 4, 3))
    quads[:, :, :2] = places[:, None, :] + half
    at_corners, _faces_there = surface_below(terrain.vertices, terrain.faces, quads[:, :, :2].reshape(-1, 2), device)
    on_plane = heights[:, None] - (normals[:, None, :2] * half).sum(axis=2) / np.maximum(normals[:, 2:3], 0.2)
    at_corners = at_corners.reshape(-1, 4)
    quads[:, :, 2] = np.where(np.isnan(at_corners), on_plane, at_corners)
    return CheckPoints(np.column_stack([places, heights]), normals, quads)


def study_surfaces(test_surface_path, surfaces_from, max_volume, *, context_path=None, disc=None, spacing: float = 0.5):
    """The surfaces a Simulate study samples, joined into one mesh: its test surface file when it has one, and each source of
    *surfaces_from*: ``"context"`` the context files, their closed bodies turned to face out and without the faces that face
    down (:func:`without_downward_faces`), cut into their flat pieces (:func:`flat_pieces`); ``"ground"`` the disc *disc*
    (centre x, centre y, radius; :func:`ground_disc`, its edge within *spacing*) at the lowest z of *max_volume* (a mesh).  A study
    with a terrain samples its ground apart (:func:`terrain_points`).

    Raises
    ------
    InputError
        When a source has no file (or the ground no disc), or there is nothing to sample.
    """
    import trimesh
    from ..errors import InputError
    from ..geometry.io import load_mesh
    meshes = [] if test_surface_path is None else [load_mesh(str(test_surface_path))]
    for source in surfaces_from:
        if source == "context":
            paths = _paths_of(context_path)
            if not paths:
                raise InputError("The study samples the context, but there is no context file.")
            meshes += [flat_pieces(without_downward_faces(load_mesh(path, fix_normals=True))) for path in paths]
        elif source == "ground":
            if disc is None:
                raise InputError("The study samples the ground around the site, but it was given no ground disc.")
            cx, cy, radius = disc
            meshes.append(ground_disc((cx, cy), radius, float(max_volume.bounds[0][2]), spacing))
        else:
            raise InputError(f"'{source}' is not a surface a study can sample: use context or ground.")
    if not meshes:
        raise InputError("The study has no surface to sample: add study surface files, or choose the context or the "
                         "ground.")
    return meshes[0] if len(meshes) == 1 else trimesh.util.concatenate(meshes)


def simulate_study(
    test_surface_path,
    max_volume_path,
    settings: CheckSettings,
    *,
    run_folder=None,
    context_path=None,
    terrain_path=None,
    ground_disc=None,
    out_dir,
    voxel_size: float = 1.0,
    device=None,
    base_volume_path=None,
) -> SolarCheckResult:
    """Run one Simulate study: the check of its surfaces against a project's geometries, written to *out_dir*.

    The surfaces sampled are the test surface file (None for none) and the sources of ``settings.surfaces_from``
    (:func:`study_surfaces`: the context, the ground around the maximum volume); the summary lists those
    sources under ``surfaces_from``; *ground_disc* (centre x, centre y, radius) is the ground's circle.  With a terrain file the ground is
    the terrain within that circle (:func:`terrain_points`), which the summary says under ``ground_on_terrain``, and a flat disc without one.  The columns are "open"
    and the geometry of ``settings.geometry``: ``max_volume``, ``base_volume`` (*base_volume_path*, the part of the maximum volume
    a base height keeps), or the carved ``envelope`` or ``massing`` of *run_folder*
    (:func:`run_geometries`; *voxel_size* is their surface tolerance when the manifests do not record it); "open" alone for
    ``none``.  The context and terrain files block in both columns.  A view study of test surfaces has the column
    "without_context" before them, with the terrain alone, when it has a context file and does not measure the context itself; a
    view study of the new building has its geometry's column alone (:func:`solar_check`).  The test points are sampled in the maximum volume's
    frame, its minimum corner rounded to 1 µm, as preprocessing samples
    them.

    The summary also records under ``fingerprints`` what the result was
    computed from, so the service can tell when it is out of date:
    ``test_surface``, ``max_volume``, ``geometries`` (the envelope's and
    massing's meshes, only those built), ``weather``, ``context``,
    ``terrain`` (each :func:`file_fingerprint`, None when absent), ``ground_disc`` (the disc rounded to a millimetre when the
    ground is sampled, else None) and
    ``settings_digest`` (:func:`check_settings.settings_digest`: the
    settings without the weather file's path, which ``weather`` records).

    Raises
    ------
    InputError
        When the surfaces would need more than ``settings.max_study_points`` points at the settings' spacing, when a source of
        ``surfaces_from`` has no file, when there is no surface to sample, or when ``settings.geometry`` is the envelope or the
        massing and *run_folder* has not built it.
    """
    from ..errors import InputError
    from ..geometry.io import load_optional_mesh
    built = run_geometries(max_volume_path, run_folder, voxel_size, only=settings.geometry)
    if settings.geometry == "base_volume":
        if base_volume_path is None or not Path(base_volume_path).is_file():
            raise InputError("The study traces the base volume, but the project has no base height.")
        from ..geometry.io import load_mesh
        built.append(CheckGeometry("base_volume", "Base volume", load_mesh(str(base_volume_path)), path=str(base_volume_path)))
    max_volume = built[0]
    geometries = [geometry for geometry in built if geometry.name == settings.geometry]
    if settings.geometry in ("envelope", "massing") and not geometries:
        raise InputError(f"The study traces the {settings.geometry}, but Carve has not built the {settings.geometry}.")
    # A study on the envelope, the massing or the base volume traces the maximum volume too, as a column of its own, so its result
    # compares the two on the same points ("how much better than the full block"); the summary's geometry stays the study's.
    if settings.geometry in ("envelope", "massing", "base_volume") and settings.view_from != "building":
        geometries = [max_volume, *geometries]
    frame = np.round(max_volume.mesh.bounds[0], 6)
    chosen = [geometry for geometry in geometries if geometry.name == settings.geometry]
    sampled = chosen[0] if settings.sample_geometry and chosen else None
    points_key = _points_key(settings, test_surface_path, max_volume_path, context_path, terrain_path, ground_disc, sampled)
    reuse = _kept_points(out_dir, points_key)
    loaded = [(path, load_optional_mesh(path, name)) for path, name in ((context_path, "context"), (terrain_path, "terrain"))]
    blocking = [mesh for _path, mesh in loaded if mesh is not None]
    neighbors, terrain = (mesh if mesh is not None and len(mesh.faces) else None for _path, mesh in loaded)
    on_terrain = "ground" in settings.surfaces_from and terrain is not None
    if on_terrain and ground_disc is None:
        raise InputError("The study samples the ground around the site, but it was given no ground disc.")
    sources = [source for source in settings.surfaces_from if not (on_terrain and source == "ground")]
    has_other = test_surface_path is not None or bool(sources)
    test_surfaces = (study_surfaces(test_surface_path, sources, max_volume.mesh, context_path=context_path, disc=ground_disc,
                                    spacing=settings.sample_spacing)
                     if has_other or (sampled is None and not on_terrain) else None)
    # The geometry's faces that face down are not sampled, so they do not count toward the estimate either.
    _refuse_too_many_points(test_surfaces, settings.sample_spacing, settings.max_study_points,
                            extra_area=(float(without_downward_faces(sampled.mesh).area) if sampled is not None else 0.0)
                            + (math.pi * float(ground_disc[2]) ** 2 if on_terrain else 0.0))
    ground_points = (terrain_points(terrain, ground_disc, settings.sample_spacing, frame, device=device)
                     if on_terrain and reuse is None else None)
    geometry_points = (sample_geometry_faces(sampled.mesh, settings.sample_spacing, frame, clip=sampled.clip,
                                             origin_offset=settings.origin_offset, device=device,
                                             clip_depth=sampled.surface_tolerance)
                       if sampled is not None and reuse is None else None)
    view_extra, cases = {}, {}
    if settings.view_from is not None:
        view_extra = {"below_horizon_open": settings.metric in ("view_band", "view_sphere") and terrain is None}
    if neighbors is not None and (test_surfaces is not None or on_terrain) and settings.view_from != "building":
        # Only points that face up can be on ground inside a neighbor. Inside is told by bodies that face out, which takes
        # seconds on a large file; the blocking mesh is traced as it was drawn.
        if on_terrain or (test_surfaces.face_normals[:, 2] > UPWARD_NORMAL_Z).any():
            from ..geometry.io import load_mesh
            cases["context"] = join_blocking([load_mesh(path, fix_normals=True) for path in _paths_of(context_path)])[0]
        if settings.view_from == "surfaces" and "context" not in settings.surfaces_from:
            cases["without_context"] = [] if terrain is None else [terrain]
    digest = settings_digest(settings)
    fingerprints = {
        "test_surface": file_fingerprint(test_surface_path),
        "max_volume": file_fingerprint(max_volume_path),
        "geometries": {geometry.name: file_fingerprint(geometry.path) for geometry in geometries if geometry.name != "max_volume"},
        "weather": file_fingerprint(settings.epw_path) if settings.spec.needs_epw and settings.epw_path else None,
        "context": file_fingerprint(context_path),
        "terrain": file_fingerprint(terrain_path),
        "ground_disc": ([round(float(value), 3) for value in ground_disc]
                        if ground_disc is not None and "ground" in settings.surfaces_from else None),
        "ground_on": "terrain" if on_terrain else None,
        "settings_digest": digest,
        "face_clip": FACE_CLIP_RULE if sampled is not None and sampled.clip is not None else None,
        "face_points": FACE_POINTS_RULE if sampled is not None else None,
        "ground_cover": ground_cover_rule(settings.geometry, settings.surfaces_from,
                                          neighbors=settings.view_from is None and bool(_paths_of(context_path))),
    }
    # The meshes are passed loaded, so the summary's inputs are named here: the files read, those with triangles only.
    inputs = {"test_surfaces": fingerprints["test_surface"],
              "blocking": [file_fingerprint(path) for path, mesh in loaded if mesh is not None],
              "weather": fingerprints["weather"]}
    return solar_check(test_surfaces, geometries, settings, blocking=blocking, sampling_frame=frame, out_dir=out_dir,
                       device=device, summary_extra={"inputs": inputs, "fingerprints": fingerprints,
                                                     "surfaces_from": list(settings.surfaces_from), "ground_on_terrain": on_terrain,
                                                     "geometry": settings.geometry, "points_key": points_key, **view_extra},
                       geometry_points=geometry_points, ground_points=ground_points, reuse_points=reuse, standing=chosen[0] if chosen else None,
                       **cases)


def _points_key(settings: CheckSettings, test_surface_path, max_volume_path, context_path, terrain_path, ground_disc, sampled) -> str:
    """A digest of what a study's test points are sampled from: the files (size and time, not path), the sources and the ground
    disc, the geometry whose faces are sampled with its clip and tolerance, the spacing and the origin offset. Equal keys give
    equal points, so a run can read them back (_kept_points) rather than sample again."""
    import hashlib

    def state(path):
        found = file_fingerprint(path) if path is not None else None
        return None if found is None else [found["size"], found["modified_ns"]]

    sources = list(settings.surfaces_from)
    key = {
        "test_surface": state(test_surface_path),
        "max_volume": state(max_volume_path),
        "sources": sources,
        "context": [state(path) for path in _paths_of(context_path)] if "context" in sources else None,
        "terrain": state(terrain_path) if "ground" in sources else None,
        "ground_disc": [round(float(value), 3) for value in ground_disc] if "ground" in sources and ground_disc is not None else None,
        # "distance": the faces past the maximum volume are told by the true distance (2026-12-17); points sampled by the
        # earlier rule, along each point's normal, have keys without it and are sampled again; "once" likewise (2026-12-27)
        "geometry": None if sampled is None else [sampled.name, state(sampled.path), float(sampled.surface_tolerance), FACE_CLIP_RULE,
                                                  FACE_POINTS_RULE],
        "spacing": float(settings.sample_spacing),
        "origin_offset": float(settings.origin_offset),
    }
    return hashlib.sha256(json.dumps(key, sort_keys=True).encode("utf-8")).hexdigest()


def _kept_points(out_dir, points_key: str):
    """The points of the last run in *out_dir*, ``(CheckPoints, geometry point count)``, when its summary records *points_key*;
    None otherwise (no run, other surfaces or spacing, or a file that cannot be read)."""
    if out_dir is None:
        return None
    folder = Path(out_dir)
    try:
        summary = json.loads((folder / SUMMARY_FILE).read_text(encoding="utf-8"))
        if summary.get("points_key") != points_key:
            return None
        with np.load(folder / POINTS_FILE) as stored:
            frame = stored["frame"]
            points = CheckPoints(stored["points"].astype(np.float64) + frame, stored["normals"].astype(np.float64),
                                 stored["quads"].astype(np.float64) + frame)
            count = int(stored["geometry_point_count"]) if "geometry_point_count" in stored.files else 0
    except (OSError, ValueError, KeyError):
        return None
    return points, count
