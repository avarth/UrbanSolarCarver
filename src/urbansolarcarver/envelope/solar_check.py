"""Simulate how much sun, sky or view reaches the test points past a building.

The calculation follows rays from the test points and adds up the sun, the sky
or the view in the directions that nothing blocks. It places its own test points
and traces triangle meshes. The maximum volume is traced as the user drew it.
Voxels in its place would bias the values, because of their steps and because
they stand out of the true surface by up to their own size. The mesh of an
envelope or massing can still have such steps, or reach beyond the maximum
volume. It therefore blocks only inside the maximum volume.

Contents
--------
- `check_directions`, `standing_directions` and `feature_directions` give the
  directions to trace for a metric.
- `evaluate_test_points` traces them past one building.
- `sample_test_surfaces`, `sample_triangles`, `sample_geometry_faces` and
  `terrain_points` place the test points. `covered_points`, `left_out_points`,
  `steep_points` and `unsupported_slopes` find points that the figures leave out
  or warn about.
- `solar_check` compares several buildings on the same points and writes the
  result. `load_solar_check` reads it back.
- `simulate_study` prepares one study of the app and calls `solar_check`.

Conventions
-----------
Lengths are in metres, angles of settings in degrees and energies in kWh/m².
Points and meshes are in the coordinates of the model. Shapes are given with P
for test points, D for directions and N for cells of directions.

Background
----------
A study is a simulation of one metric at the test points, started in the
Simulate workspace of the app. A metric is a quantity measured at a test point,
such as the solar energy or the sky view factor. In this file, a test surface is
any flat surface with test points: a facade of a neighbour, the ground, or a
face of the building itself.

The building is the volume that stands on the site in a study. It can be the
maximum volume, the envelope, the massing or the base volume. The maximum volume
is the largest building volume allowed on the site. The envelope is the part of
it that is left after carving. The massing is a model of the floors that are
placed in the envelope. The base volume is the part of the maximum volume below
the base height, which is never carved.

The result of a study is a table with a row for each test point and a column for
each case. The cases differ in what blocks the rays. On the empty site only the
context, the terrain and the far obstacles do. In another case, for example, the
envelope stands on the site too. All cases use the same test points, so the
columns can be compared point by point. In the code, a column is an array with
one value per test point, stored under the name of its case. The column "open"
is the empty site. The column of a building has the name of the building, such
as "envelope".

The context is the existing buildings and large trees that remain. In this file,
the context and the terrain are called the blocking meshes. They block in all
columns, except that "without_context" in some view studies leaves out the
context. Far obstacles such as mountains block the sun and sky in all columns,
but not a view.

Each direction has a value, such as the radiation that comes from a part of the
sky. With θ the angle between the direction and the normal of the test surface,
the result of a test point is:

    result = scale * sum of (value of the direction * cos θ)

The sum goes over the directions in which nothing blocks the ray. Only
directions in front of the test surface count, except for a standing person, who
can look in every direction. The factor cos θ is left out for sun hours, for the
sky exposure and for the views. The scale converts the sum to the unit of the
metric. The metrics are listed in `CHECK_METRICS`.

The sky is divided into the 145 patches of Tregenza. A cell is one of these
patches or, for a view metric, a similar part of the field of view. With one ray
per patch, the ray goes to the centre of the patch. With more, the patch is
divided into parts of equal solid angle, and each part gets one sub-ray at a
pseudo-random place (see `sub_ray_directions` in sky_patches.py).

A view metric is the share of a set of directions in which nothing blocks the
view. The set can be all directions, a band along the horizon, the level
directions, or those to distant features. The names of these metrics begin with
`view_`. The sky view factor and the sky exposure are metrics of the sky. A
study with a view metric is called a view study. It has one table of results for
each of two viewpoints: from the surface, in the directions in front of it, and
from the eyes of a person who stands on it, in all directions.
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

# Column that the other buildings are compared with in the summary.
BASELINE = "max_volume"
# Column of the empty site. Only the context and the terrain block.
OPEN_VARIANT = "open"
# Column of the empty site without its context, for view studies of test
# surfaces. Only the terrain blocks.
WITHOUT_CONTEXT = "without_context"
# Largest number of rays that the graphics card traces in one call. The function
# that runs there is called a kernel, and a call of it a launch. The graphics
# driver stops a launch that takes too long.
_RAYS_PER_LAUNCH = 1 << 25
# Crossings closer to the start of a ray than this are ignored, in metres.
_MIN_HIT = 1e-3
# Approximate largest number of sun positions with the setting `quick`. There
# can be more with many steps per hour, because at least one whole day is
# sampled.
QUICK_SUN_POSITIONS = 240
# Smallest number of edges of the polygon from `ground_disc`.
GROUND_DISC_MIN_SEGMENTS = 64
# A surface counts as ground or a roof here only if the vertical component of
# its unit normal is above this. Its slope is then below about 46 degrees, so
# steeper roofs do not count.
UPWARD_NORMAL_Z = 0.7
# Viewpoints of a view study, explained in the Background above.
VIEWPOINTS = ("surface", "standing")
# For `unsupported_slopes`. First, how far below a slope the terrain or a
# building is looked for, in metres. Second, slopes within this many degrees of
# level or of upright are not tested.
GROUND_REACH, LEVEL_DEG = 0.5, 1.0
# Height of the band of `view_band` above and below the horizon, in degrees, and
# the columns and rows of its cells.
VIEW_BAND_DEG, VIEW_BAND_COLUMNS, VIEW_BAND_ROWS = 30.0, 30, 6
# Number of directions of `view_horizontal`, one per degree.
HORIZONTAL_VIEW_DIRECTIONS = 360
# For `feature_directions`. The widths that are tried for the cells, in degrees,
# and the largest number of rays per test point. The last width is used even if
# it needs more rays, because the app stores a painted feature in squares of 2
# degrees. Each width must divide 2 degrees, or a small feature gets a wrong
# size or no cell.
FEATURE_CELL_DEGREES, MAX_FEATURE_RAYS = (0.5, 1.0, 2.0), 8192
# A point this close to the surface of a building counts as inside it (see
# `covered_points`), in metres.
ON_OUTLINE = 1e-3


class CheckDirections(NamedTuple):
    """Directions that are traced for a metric, and their values.

    Attributes
    ----------
    directions : (D, 3) float32 array
        Unit vectors to the sun, the sky or the view. If `sub_side` is above 1,
        they point to the centre of the cell, and the kernel calculates the
        sub-rays for each test point.
    values : (D,) float64 array
        Value of each direction. The sub-rays of a cell share its value equally.
    use_cosine : bool
        True if each value is multiplied by the cosine of the angle between the
        direction and the normal.
    scale : float
        Factor from the sum to the unit of the metric.
    unit : str
    patch_ids : (D,) int32 array or None
        Number of the cell of each direction. None if the directions are single
        ones, such as positions of the sun.
    sub_side : int
        Each cell has `sub_side` squared sub-rays. Direction j is then sub-ray j
        % `sub_side`**2 of cell `patch_ids`[j].
    day_step : int
        The sun is sampled on every `day_step`-th day. 1 for all other metrics.
    cells : (N, 4) array or None
        Extent of each cell, in the form of `tregenza_patch_cells`. None if the
        cells are the 145 sky patches, or if there are no cells.
    eye_height : float
        Height of the eyes of a standing person above the test point, in metres.
        The rays start there and go in all directions. 0 if they start at the
        test surface.
    """
    directions: np.ndarray
    values: np.ndarray
    use_cosine: bool
    scale: float
    unit: str
    patch_ids: Optional[np.ndarray] = None
    sub_side: int = 1
    day_step: int = 1
    cells: Optional[np.ndarray] = None
    eye_height: float = 0.0


def check_directions(settings: CheckSettings) -> CheckDirections:
    """Return the directions of a metric and their values.

    The directions are the positions of the sun for sun hours, and single level
    directions for `view_horizontal`. Otherwise they go to cells that divide the
    sky or the field of view.

    Parameters
    ----------
    settings : CheckSettings

    Returns
    -------
    CheckDirections

    Raises
    ------
    ValueError
        If the metric is `view_features`. `feature_directions` gives its
        directions.

    Notes
    -----
    The value of a direction depends on the metric:

    - `sun_hours`: 1 / `sun_steps_per_hour` hours for each position of the sun
      above `min_altitude`. With `quick`, only every n-th day is sampled, and
      each sampled day counts for the days that it stands for.
    - `solar_energy`: the radiation from the patch over the period, in kWh/m² of
      a surface that faces it. The result is the direct and diffuse energy on
      the test surface, without reflections from the ground.
    - `useful_solar_energy`: the same, but only the part that helps to heat the
      building. With `include_harm`, the energy that overheats it is subtracted
      (see `compute_EPW_based_weights`).
    - `sky_component`, `cooling_sky` and `sky_view`: see
      `sky_metric_patch_values`. The result is a percentage of the value for an
      unobstructed horizontal surface.
    - `sky_exposure`: the solid angle of the patch. 100 % is the whole sky.
    - View metrics: see `_view_directions`.

    The sky patches do not turn with `north_deg`. They keep their place in the
    model, and the radiation from each of them is calculated for the turned sky.
    """
    spec = CHECK_METRICS[settings.metric]
    if spec.group == "view":
        return _view_directions(settings)
    if settings.metric == "sun_hours":
        from ..sun_and_sky.sun import get_sun_vectors, sample_period
        datetimes, _hoys = sample_period(settings, steps_per_hour=settings.sun_steps_per_hour)
        # A day that is sampled counts for the days up to the next one. The last
        # group of days can be shorter. The weights are set for each group,
        # because `get_sun_vectors` leaves out the positions at or below the
        # lowest altitude.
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
    return slots(*sky_metric_patch_values(settings.metric, settings.rays_per_patch, settings.dew_point_celsius,
                                          settings.bliss_k))


def _cell_directions(cells: np.ndarray, side: int, unit: str) -> CheckDirections:
    """Return the directions to cells, weighted by their solid angles.

    Parameters
    ----------
    cells : (N, 4) array
        Extent of each cell, in the form of `tregenza_patch_cells`.
    side : int
        Each cell gets `side` squared sub-rays.
    unit : str

    Returns
    -------
    CheckDirections
        All directions together give 100.
    """
    sub = side * side
    solid_angles = (cells[:, 1] - cells[:, 0]) * (cells[:, 3] - cells[:, 2])
    sin_alt, azimuth = (cells[:, 0] + cells[:, 1]) / 2.0, (cells[:, 2] + cells[:, 3]) / 2.0
    cos_alt = np.sqrt(1.0 - sin_alt ** 2)
    centres = np.stack([cos_alt * np.sin(azimuth), cos_alt * np.cos(azimuth), sin_alt], axis=1)
    ids = np.repeat(np.arange(len(cells), dtype=np.int32), sub)
    return CheckDirections(centres[ids].astype(np.float32), solid_angles[ids] / sub, False, 100.0 / float(solid_angles.sum()), unit,
                           ids, side, cells=cells)


def _view_directions(settings: CheckSettings) -> CheckDirections:
    """Return the directions of a view metric and their values.

    Parameters
    ----------
    settings : CheckSettings

    Returns
    -------
    CheckDirections
        All directions together give 100. An upright surface with nothing in
        front of it therefore gets about 50.

    Raises
    ------
    ValueError
        If the metric is `view_features`.

    Notes
    -----
    The metrics follow the definitions of the view types in the component View
    Percent of Ladybug, but not its code:

    - `view_sphere`: all directions. The cells are the sky patches and their
      mirror images below the horizon.
    - `view_band`: the directions up to `VIEW_BAND_DEG` above and below the
      horizon, in cells of equal solid angle.
    - `view_horizontal`: single level directions, `HORIZONTAL_VIEW_DIRECTIONS`
      in number.

    The value of a cell is its solid angle. The level directions all have the
    same value.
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
    """Return the same directions, seen by a person who stands on each point.

    The eyes are `person_height_m` above the point. For rays from a level
    surface itself, the level directions would lie in its plane and not count.
    """
    return directions._replace(eye_height=float(settings.person_height_m))


def feature_directions(settings: CheckSettings) -> list[tuple[str, float, CheckDirections]]:
    """Return the directions to each distant feature.

    A distant feature is something far away whose visibility is measured, such
    as the sea or a mountain. It is given as a view region, which is the range
    of directions that it covers. The region is divided into view cells (see
    view_regions.py). The same mountain can also be a far obstacle for the sun
    and sky, but it does not block the views.

    Parameters
    ----------
    settings : CheckSettings
        Its `view_regions` are the features.

    Returns
    -------
    list of (str, float, CheckDirections)
        For each feature its name, its share of the solid angle of all features,
        and its directions. The whole feature gives 100. The metric
        `view_features` is the sum of share * value over the features.

    Raises
    ------
    ViewRegionTooSmallError
        If a feature contains the centre of no cell.
    ValueError
        If a feature has more than `MAX_VIEW_CELLS` cells at the first width.

    Notes
    -----
    All features have cells of the same width. It is the first of
    `FEATURE_CELL_DEGREES` with which they need at most `MAX_FEATURE_RAYS` rays
    per test point, or else the last.
    """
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
    """Return the value of each sky patch, added up over its sub-rays.

    Returns
    -------
    (145,) float64 array or None
        In the order of the Tregenza patches of Ladybug. None if the directions
        are not those of the sky patches, as for sun hours and views.
    """
    if directions.patch_ids is None or directions.cells is not None:
        return None
    return np.bincount(directions.patch_ids, weights=directions.values, minlength=int(directions.patch_ids.max()) + 1)


def _patch_radiation(settings: CheckSettings) -> np.ndarray:
    """Return the radiation of each sky patch for a solar metric, in kWh/m²."""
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
    """Return a metric at each test point, with a building on the site.

    Parameters
    ----------
    points : (P, 3) array
        Test points. Their order matters with sub-rays, because the number of a
        point determines the places of its sub-rays.
    normals : (P, 3) array
        Normals of the test surfaces, pointing outwards.
    directions : CheckDirections
    mesh : trimesh.Trimesh or None
        The building. A closed mesh whose faces point outwards.
    clip_mesh : trimesh.Trimesh or None
        Maximum volume, if `mesh` is an envelope or massing made from it. The
        building then blocks only inside the maximum volume, because its voxels
        or smoothed surface can reach beyond it.
    blocking : trimesh.Trimesh, path, list of them, or None
        Context and terrain. They block a ray that crosses them, whichever way
        their faces point. The faces must point outwards only for the rule in
        the Notes, about rays that start inside a solid.
    surface_tolerance, clip_tolerance, blocking_tolerance : float
        Largest distance, in metres, at which a face of the mesh in front of the
        test surface still counts as the test surface itself. Their normals must
        also be less than 90 degrees apart (see Notes). For an envelope or
        massing this is the voxel size of the run.
    origin_offset : float
        Distance from the test surface to the start of the rays, in metres.
    ray_length : float
        Length of the rays in metres.
    frame : (3,) array, optional
        Point that is subtracted from all coordinates before the tracing. The
        tracing uses float32, which has only about 7 digits and would round
        large coordinates. By default the lowest coordinates of the points.
    device : torch.device or str, optional
        'auto' (default), 'cpu' or 'cuda'.
    progress : callable, optional
        Called after each launch with the number of launches so far.
    obstacles : ObstacleTable, optional
        Far obstacles, such as mountains. A direction behind one adds nothing.

    Returns
    -------
    (P,) float64 array

    Raises
    ------
    RunCancelled
        If the active run is cancelled. This is checked before each launch.

    Notes
    -----
    A ray is blocked if it runs inside the building and, with `clip_mesh`,
    inside the maximum volume at the same time.

    The mesh of a building can lie a little in front of its own test surface, if
    it was made from voxels or smoothed. A ray would then start inside its own
    building. `_check_start` in warp_kernels.py explains when such a start
    counts as outside. The same rule holds for the blocking meshes. For a
    standing person there is no such exception: a start inside a solid counts as
    inside.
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
    # The kernel calculates each sub-ray from the extent and number of its cell,
    # the number of the test point and the number of the sub-ray. With one ray
    # per cell it does not read the arrays, so they only hold zeros.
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
        # The Warp array uses the memory of this tensor, so it must exist until
        # the last launch.
        obstacle_tensor = obstacles.cells.to(device).contiguous()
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
            # A search tree built with the surface area heuristic ("sah") traces
            # a smoothed envelope with 267,000 triangles about twice as fast as
            # the default one: 3.1 s instead of 7.4 s, for 2,308 directions in
            # the example with a whole district, on an RTX 3060.
            return wp.Mesh(**arrays, bvh_constructor="sah")
        except TypeError:
            # This version of Warp does not have the option.
            return wp.Mesh(**arrays)

    # Warp deletes a search tree when nothing refers to it. This list keeps them
    # until the last launch.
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
    """Join the blocking meshes into one.

    Parameters
    ----------
    blocking : trimesh.Trimesh, path, list of them, or None

    Returns
    -------
    mesh : trimesh.Trimesh or None
        None if there are no triangles.
    paths : list of str
        The files that were read.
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
    """Return the number of launches that `evaluate_test_points` needs."""
    if num_points == 0 or num_directions == 0:
        return 0
    chunk = max(1, _RAYS_PER_LAUNCH // num_points)
    return -(-num_directions // chunk)


class CheckPoints(NamedTuple):
    """Test points, with their normals and the squares to draw.

    Attributes
    ----------
    points : (P, 3) float64 array
    normals : (P, 3) float64 array
        Unit vectors that point outwards.
    quads : (P, 4, 3) float64 array
        Corners of the square of surface that each point stands for. The app
        colours these squares.
    """
    points: np.ndarray
    normals: np.ndarray
    quads: np.ndarray


def sample_test_surfaces(test_surfaces, spacing: float, frame=None) -> CheckPoints:
    """Place test points on flat surfaces, by the same method as a carving run.

    Parameters
    ----------
    test_surfaces : trimesh.Trimesh or path
        Each connected part must be flat.
    spacing : float
        Distance between the points in metres.
    frame : (3,) array, optional
        Origin of the local coordinates in which the points are placed. By
        default the lowest coordinates of the surfaces. With the lower corner of
        the maximum volume, the points are those of a carving run with the same
        spacing.

    Returns
    -------
    CheckPoints

    Raises
    ------
    InputError
        If no surface gets a point.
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
    """Return an empty set of test points."""
    return CheckPoints(np.zeros((0, 3)), np.zeros((0, 3)), np.zeros((0, 4, 3)))


def _joined_points(parts) -> CheckPoints:
    """Join several sets of test points in the order given. Skip None."""
    parts = [part for part in parts if part is not None and len(part.points)]
    if not parts:
        return _no_points()
    return CheckPoints(*(np.concatenate([getattr(part, name) for part in parts]) for name in ("points", "normals", "quads")))


def sample_triangles(mesh, spacing: float, seed: int = 0) -> CheckPoints:
    """Place random test points on the triangles of a mesh, by their area.

    This is for meshes whose flat pieces are mostly smaller than the spacing,
    such as a smoothed envelope. `sample_test_surfaces` would place almost no
    points there.

    Parameters
    ----------
    mesh : trimesh.Trimesh
    spacing : float
        Square root of the area that one point stands for on average, in metres.
    seed : int
        Start of the random numbers. The same seed gives the same points.

    Returns
    -------
    CheckPoints
        The square of a point has sides of `spacing` and lies in the plane of
        its triangle.

    Notes
    -----
    A triangle should get n = area / spacing**2 points. It gets the whole part
    of n, and one more with a probability equal to the rest, which gives n on
    average. The points are uniformly distributed over the triangle.
    """
    rng = np.random.default_rng(seed)
    triangles = np.asarray(mesh.triangles, dtype=np.float64)
    if not len(triangles):
        return _no_points()
    expected = np.asarray(mesh.area_faces, dtype=np.float64) / (spacing * spacing)
    counts = np.floor(expected).astype(np.int64) + (rng.random(len(expected)) < expected % 1.0)
    owner = np.repeat(np.arange(len(triangles)), counts)
    if not len(owner):
        return _no_points()
    # The points are uniform in a parallelogram made of two such triangles.
    # Those in the second triangle are turned onto the first.
    u, v = rng.random(len(owner)), rng.random(len(owner))
    folded = u + v > 1.0
    u[folded], v[folded] = 1.0 - u[folded], 1.0 - v[folded]
    a, b, c = triangles[owner, 0], triangles[owner, 1], triangles[owner, 2]
    points = a + (b - a) * u[:, None] + (c - a) * v[:, None]
    normals = np.asarray(mesh.face_normals, dtype=np.float64)[owner]
    # One side of the square is horizontal. If the normal is within about 26
    # degrees of vertical, this side is at a right angle to the X axis instead.
    reference = np.where(np.abs(normals[:, 2:3]) > 0.9, [[1.0, 0.0, 0.0]], [[0.0, 0.0, 1.0]])
    first = np.cross(reference, normals)
    first /= np.linalg.norm(first, axis=1, keepdims=True)
    second = np.cross(normals, first)
    half = spacing / 2.0
    quads = np.stack([points + (sx * first + sy * second) * half
                      for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))], axis=1)
    return CheckPoints(points, normals, quads)


def points_inside(points, mesh, *, on_surface: float = 0.0, frame=None, device=None) -> np.ndarray:
    """Return which points lie inside the solid of a mesh.

    Parameters
    ----------
    points : (P, 3) array
    mesh : trimesh.Trimesh or None
        One or more closed bodies whose faces point outwards. They may touch
        each other.
    on_surface : float
        Above 0, a point within this distance of the surface also counts as
        inside, in metres.
    frame : (3,) array, optional
        As in `evaluate_test_points`.
    device : torch.device or str, optional
        As in `evaluate_test_points`.

    Returns
    -------
    (P,) bool array
        False everywhere if there is no mesh.

    Notes
    -----
    `points_inside_mesh_kernel` in warp_kernels.py explains the method, which
    uses the winding number.
    """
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
    """Return which test points lie on ground that a building stands on.

    With the building in place, such a point gets little or no sun or sky. The
    app leaves it out of its figures for all columns, so that they can be
    compared.

    Parameters
    ----------
    points : CheckPoints
    geometry : CheckGeometry
        The building.
    origin_offset : float
        As in `evaluate_test_points`.
    device : torch.device or str, optional

    Returns
    -------
    (P,) bool array

    Notes
    -----
    A point is covered if its surface faces up (see `UPWARD_NORMAL_Z`) and if
    the point, raised a little, lies inside the building and inside its `clip`.
    Two heights are tried: `origin_offset`, and `origin_offset` plus the surface
    tolerance of the building. The second one is for voxels, whose lowest faces
    can be up to one voxel above the ground. Ground under a higher overhang is
    not covered.

    Many points lie exactly on the outline of a building, because the grid of
    points starts at a corner of the maximum volume. Rounding would decide
    whether they are inside. A point within `ON_OUTLINE` of the surface
    therefore counts as inside.
    """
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


# Two test points this close, in metres, are the same point if their surfaces
# face the same way. Different points of one surface are at least about half a
# spacing apart.
REPEATED_WITHIN = 0.001


def _keep(points: CheckPoints, keep: np.ndarray) -> CheckPoints:
    """Return the test points that are marked with True."""
    return CheckPoints(points.points[keep], points.normals[keep], points.quads[keep])


def _each_once(points: CheckPoints) -> CheckPoints:
    """Return the test points without repetitions.

    A point is left out if an earlier one lies within `REPEATED_WITHIN` of it on
    a surface that faces the same way.
    """
    from scipy.spatial import cKDTree
    pairs = cKDTree(points.points).query_pairs(REPEATED_WITHIN, output_type="ndarray")
    # The first point of each pair is the earlier one.
    same_way = np.einsum("ij,ij->i", points.normals[pairs[:, 0]], points.normals[pairs[:, 1]]) > 0.999
    keep = np.ones(len(points.points), dtype=bool)
    keep[pairs[same_way, 1]] = False
    return _keep(points, keep)


def sample_geometry_faces(mesh, spacing: float, frame, clip=None, origin_offset: float = 0.01, device=None,
                          clip_depth: Optional[float] = None) -> CheckPoints:
    """Place test points on the outer faces of a building.

    Parameters
    ----------
    mesh : trimesh.Trimesh
        The building. Closed, with faces that point outwards.
    spacing : float
        Distance between the points in metres.
    frame : (3,) array
        As in `sample_test_surfaces`.
    clip : trimesh.Trimesh, optional
        Maximum volume, for an envelope or a massing.
    origin_offset : float
        As in `evaluate_test_points`.
    device : torch.device or str, optional
    clip_depth : float, optional
        Voxel size of the run that made the building. Points that are further
        outside the maximum volume than `clip_depth` * √3, the diagonal of a
        voxel, are left out. A voxel that is only partly inside the maximum
        volume can belong to the envelope, so its faces can lie outside, but not
        further than this limit. Without `clip_depth`, the limit is
        `origin_offset`.

    Returns
    -------
    CheckPoints

    Notes
    -----
    These points are left out as well:

    - Points on faces that look down, because they stand on the ground or face
      it.
    - Points on a face that another part of the building covers, such as the top
      of a floor below the next floor. Such a point, moved by `origin_offset`
      along its normal, is inside the building or within half that distance of
      its surface.
    - The second of two equal points. The walls of two floors both have points
      on the line between them.

    Flat faces are sampled with `sample_test_surfaces`. If flat pieces of at
    least spacing**2 make up less than half of the area, as in a smoothed
    envelope, `sample_triangles` is used for the whole building.

    The distance to the maximum volume is the shortest one, and not the one
    along the normal. Next to a slanted face of the maximum volume, a facade
    made of voxels stands at an angle to it. Measured along the normal, points
    on such a facade would be too far outside. In the example new_building, this
    would leave out 541 of 1,723 m² of the envelope.
    """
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
        except InputError:
            # No flat piece got a point.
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


@dataclass(frozen=True)
class CheckGeometry:
    """Building of a study. It gives one column of the result.

    Attributes
    ----------
    name : str
        Key in the values and in the summary, such as "max_volume", "envelope"
        or "massing".
    label : str
        Name that the user sees.
    mesh : trimesh.Trimesh
    clip : trimesh.Trimesh or None
        Maximum volume, for an envelope or a massing. See `clip_mesh` of
        `evaluate_test_points`.
    surface_tolerance : float
        As in `evaluate_test_points`.
    path : str or None
        File of the mesh. The summary records it with its size and time.
    """
    name: str
    label: str
    mesh: "trimesh.Trimesh"
    clip: "Optional[trimesh.Trimesh]" = None
    surface_tolerance: float = EXACT_SURFACE_TOLERANCE
    path: Optional[str] = None


class SolarCheckResult(NamedTuple):
    """Result of a study.

    Attributes
    ----------
    settings : CheckSettings
    unit : str
    points : CheckPoints
    values : dict of str to (P,) float64 array
        Values of all test points for each column. In a view study, those from
        the surface.
    summary : dict
        Content of check_summary.json.
    folder : Path or None
        Folder of the files. None if nothing was written.
    covered : (P,) bool array or None
        Points on ground under the building or under a neighbour. None if this
        was not tested. In a view study, ground under a neighbour is in
        `left_out` instead.
    left_out : (P,) uint8 array or None
        Marks of the points on ground under a neighbour and of those that face
        no distant feature (see `left_out_points`). Only for a view study.
    standing_values : dict or None
        As `values`, for a standing person. Only for a view study.
    steep : (P,) bool array or None
        True if the surface is too steep for a standing person (see
        `steep_points`). Only for a view study.
    """
    settings: CheckSettings
    unit: str
    points: CheckPoints
    values: Dict[str, np.ndarray]
    summary: dict
    folder: Optional[Path]
    covered: Optional[np.ndarray] = None
    left_out: Optional[np.ndarray] = None
    standing_values: Optional[Dict[str, np.ndarray]] = None
    steep: Optional[np.ndarray] = None


# Largest height difference, in metres, between a test surface and the roof of a
# neighbour that it stands for. Used by `points_on_neighbors`. With a larger
# difference, the surface does not count as that roof.
ROOF_REACH = 0.2


def points_on_neighbors(points: CheckPoints, context, geometry_count: int = 0, *, device=None) -> np.ndarray:
    """Return which test points lie on the roof of a neighbouring building.

    Parameters
    ----------
    points : CheckPoints
    context : trimesh.Trimesh or None
        Neighbouring buildings, as closed bodies whose faces point outwards.
    geometry_count : int
        Number of points on the building of the study. They are the last ones,
        and they never count.
    device : torch.device or str, optional

    Returns
    -------
    (P,) bool array

    Notes
    -----
    A point lies on a roof if its surface faces up, if a place `ROOF_REACH`
    below it is inside a neighbour, and if the place as far above it is not.
    """
    on = np.zeros(len(points.points), dtype=bool)
    if context is None:
        return on
    up = np.flatnonzero(points.normals[:len(on) - geometry_count, 2] > UPWARD_NORMAL_Z)
    below, above = (points.points[up] + [0.0, 0.0, height] for height in (-ROOF_REACH, ROOF_REACH))
    on[up] = points_inside(below, context, device=device) & ~points_inside(above, context, on_surface=ON_OUTLINE, device=device)
    return on


def left_out_points(points: CheckPoints, context, features, geometry_count: int = 0, *, origin_offset: float = 0.01,
                    on_neighbors: Optional[np.ndarray] = None, device=None) -> np.ndarray:
    """Mark ground under a neighbour, and points that face no distant feature.

    The statistics of a view study leave these points out. In a study of sun or
    sky only the app does. Their values are still calculated.

    Parameters
    ----------
    points : CheckPoints
    context, geometry_count
        As in `points_on_neighbors`.
    features : list or None
        Result of `feature_directions`. None for the other metrics.
    origin_offset : float
        As in `evaluate_test_points`.
    on_neighbors : (P,) bool array, optional
        Result of `points_on_neighbors`. These points do not count as ground
        under a neighbour. They can lie inside the neighbour, if their test
        surface is drawn a little below the roof.
    device : torch.device or str, optional

    Returns
    -------
    (P,) uint8 array
        `INSIDE_NEIGHBOR` for ground under a neighbour. `FACES_AWAY` for a
        surface that faces none of the features, if it is not such ground. This
        mark counts only for the view from the surface, because a standing
        person can turn around. 0 for all other points.
    """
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
    """Return which test surfaces face the centre of at least one cell.

    Returns
    -------
    (P,) bool array
    """
    centres = np.unique(directions.directions, axis=0).astype(np.float64)
    facing = np.zeros(len(points.normals), dtype=bool)
    # In blocks, because all points times all directions can take gigabytes.
    for start in range(0, len(facing), 32768):
        block = slice(start, start + 32768)
        for first in range(0, len(centres), 256):
            facing[block] |= (points.normals[block] @ centres[first:first + 256].T > 0.0).any(axis=1)
    return facing


def steep_points(points: CheckPoints, max_slope_deg: float) -> np.ndarray:
    """Return which surfaces are too steep for a standing person.

    Returns
    -------
    (P,) bool array
        True if the slope is more than `max_slope_deg` from level. This includes
        surfaces that face down.
    """
    return slopes_of(points.normals) > max_slope_deg


def unsupported_slopes(points: CheckPoints, settings: CheckSettings, blocking=None, *, mesh=None, device=None) -> np.ndarray:
    """Return which points lie on a slope with nothing under it.

    Test surfaces do not block rays themselves. If a slope has no terrain or
    building under it, its uphill part does not hide the view of a standing
    person, and the values are too high.

    Parameters
    ----------
    points : CheckPoints
    settings : CheckSettings
        Gives `person_height_m`.
    blocking
        Context and terrain, as in `evaluate_test_points`.
    mesh : trimesh.Trimesh, optional
        The building of the study.
    device : torch.device or str, optional

    Returns
    -------
    (P,) bool array
        Always False for level surfaces, for walls and for surfaces that face
        down. A level surface could hide only directions below the horizon.

    Notes
    -----
    One ray goes straight down from the eyes, to `GROUND_REACH` below the
    surface. If it meets nothing, the slope has nothing under it.
    """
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
    """Return the mean view of each distant feature for the summary.

    Parameters
    ----------
    points : CheckPoints
    features : list
        Result of `feature_directions`.
    values_of_feature : dict
        For each viewpoint a list with one entry per feature: a dict from column
        to values.
    steep : (P,) bool array
        Result of `steep_points`.
    on_ground : (P,) bool array
        Points on ground under a building. They are not counted.

    Returns
    -------
    list of dict
        For each feature its `name`, and for each viewpoint the means in
        percent, for the column "open" and for the building, if the study has
        them. `suitable` is the mean over the points that suit the viewpoint:
        steep ones for the surface, the others for a person. `all` is the mean
        over both. It is None if there are no such points. From the surface,
        only points that face the feature count.
    """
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
    """Return the statistics of one column for the summary.

    Parameters
    ----------
    values : (P,) array
    baseline : (P,) array or None
        Values that they are compared with.
    tolerance : float
        Changes up to this size do not count as better or worse.

    Returns
    -------
    dict or None
        `min`, `p10` (10th percentile), `mean` and `max`. With `baseline` also
        the mean change, and the shares of the points that are better and worse.
        These are about equal to shares of the area, because each point stands
        for about the same area. None if there are no values.
    """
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
    """Measure a metric at the test points for several buildings.

    Places the test points, traces the directions of the metric past each
    building, and compares the results.

    Parameters
    ----------
    test_surfaces : trimesh.Trimesh, path or None
    geometries : sequence of CheckGeometry
        The buildings, each with its own name. "open" is not allowed.
    settings : CheckSettings
    blocking : trimesh.Trimesh, path, list of them, or None
        Context and terrain.
    sampling_frame : (3,) array, optional
        `frame` of `sample_test_surfaces`.
    out_dir : path, optional
        Folder for the files. Without it, nothing is written.
    device : torch.device or str, optional
        As in `evaluate_test_points`.
    summary_extra : dict, optional
        Further entries of the summary. They replace entries with the same key.
    geometry_points : CheckPoints, optional
        Points on the building itself, from `sample_geometry_faces`.
    ground_points : CheckPoints, optional
        Points on the terrain, from `terrain_points`.
    reuse_points : tuple of (CheckPoints, int), optional
        All points of an earlier run, and how many of them are on the building.
        No other points are then placed, and the file of the points is kept.
    standing : CheckGeometry, optional
        The building that stands on the site, not a standing person. Points on
        the ground under it are marked as covered.
    context : trimesh.Trimesh, optional
        Neighbouring buildings, as closed bodies whose faces point outwards.
        Points on the ground under them are marked.
    without_context : list, optional
        Only for a view study. Meshes that block in the column
        "without_context", in place of `blocking`. Without this list there is no
        such column.

    Returns
    -------
    SolarCheckResult

    Raises
    ------
    ValueError
        If a name of a building is not allowed or occurs twice.
    InputError
        If there are no test points at all.
    RunCancelled
        As in `evaluate_test_points`.

    Notes
    -----
    The order of the points is: test surfaces, terrain, building. The order of
    the columns is: "without_context", "open", buildings. A view study of the
    building itself has only the columns of the buildings.

    In a study of sun or sky, the statistics of the summary count all points,
    also the covered ones. The figures in the app leave those out, so they can
    differ. In a view study the statistics are given for each viewpoint. Those
    from the surface count only steep surfaces, and those of a standing person
    count only the others (see `steep_points`). Ground under a building or a
    neighbour does not count. From the surface, points that face none of the
    features do not count either.

    The tolerance of `_statistics` is 0.1 % of the highest value on the empty
    site.

    These files are written:

    - check_points.npz: points, normals and squares as float32. Points and
      squares are relative to `frame`, the lowest coordinates of all points,
      which is in the file too.
    - check_values.npz: the values of each column as float32, and the marks of
      the points.
    - check_sky.json: the value of each sky patch, from `sky_patch_values`.
      Deleted if the metric does not use the sky patches.
    - check_summary.json: metric, settings, statistics and the files that were
      read. It is deleted at the start of the writing and written last, so a
      folder with a summary is complete.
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
                # Without any other points, the error of `sample_test_surfaces`
                # is passed on. Otherwise the study uses the other points. With
                # points on the terrain, the issue below would be wrong, because
                # it says that only the building has points.
                # `sample_test_surfaces` has already reported the surfaces that
                # it skipped.
                if not len(geometry_points.points) and ground_points is None:
                    raise
                surfaces_gave_none = ground_points is None
        check_points = _joined_points([surface_points, ground_points, geometry_points])
        geometry_count = len(geometry_points.points)
    if not len(check_points.points):
        raise InputError(f"No test points were sampled at a spacing of {settings.sample_spacing:g} m.")
    if surfaces_gave_none:
        # Also reported if the points come from an earlier run, so that each run
        # of the study says it.
        report_issue(
            "study_surfaces_without_points",
            f"The study surfaces gave no test point at a spacing of {settings.sample_spacing:g} m (each must be a single "
            f"flat face); the study ran on the {len(check_points.points):,} test points on the geometry's faces alone.",
            spacing_m=f"{settings.sample_spacing:g}", points=len(check_points.points))
    covered = None
    if standing is not None:
        covered = covered_points(check_points, standing, origin_offset=settings.origin_offset, device=device)
        # The last points are on the building itself, not on the ground.
        covered[len(covered) - geometry_count:] = False
    frame = check_points.points.min(axis=0)
    view_study = settings.view_from is not None
    # A view study marks the ground under a neighbour in `left_out` instead.
    if context is not None and not view_study:
        under_neighbor = left_out_points(check_points, context, None, geometry_count, origin_offset=settings.origin_offset, device=device,
                                         on_neighbors=points_on_neighbors(check_points, context, geometry_count, device=device)) == INSIDE_NEIGHBOR
        covered = under_neighbor if covered is None else covered | under_neighbor
    features = feature_directions(settings) if settings.metric == "view_features" else None
    # Pairs of a share and directions. A column is the sum of share * result
    # over these pairs. Only distant features can have more than one.
    parts = [(1.0, check_directions(settings))] if features is None else [(share, own) for _name, share, own in features]
    directions = parts[0][1]
    on_neighbors = points_on_neighbors(check_points, context, geometry_count, device=device) if view_study else None
    left_out = (left_out_points(check_points, context, features, geometry_count, origin_offset=settings.origin_offset,
                                on_neighbors=on_neighbors, device=device) if view_study else None)
    steep = steep_points(check_points, settings.standing_max_slope_deg) if view_study else None
    # Points that the statistics count. A standing person can turn around, so
    # for them a surface that faces away from all features counts too.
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
        summary_path.unlink(missing_ok=True)
        if reuse_points is None:
            np.savez_compressed(
                folder / POINTS_FILE, frame=frame,
                points=(check_points.points - frame).astype(np.float32),
                normals=check_points.normals.astype(np.float32),
                quads=(check_points.quads - frame).astype(np.float32),
                geometry_point_count=np.int64(geometry_count))
        # Not compressed, to save time. Compressing two columns of 1.5 million
        # points took 1.3 s.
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
    """Return the rules and tolerances of a view study, for the summary.

    The app shows them under "Calculation settings".

    Parameters
    ----------
    settings : CheckSettings
    geometries : list of CheckGeometry
    parts : list of (float, CheckDirections)
        The directions of the metric, or of each distant feature.
    of_features : bool
        True for the metric `view_features`. The size of the cells is then given
        too.
    """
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
    """Read the result of a study from its folder.

    Returns
    -------
    SolarCheckResult or None
        None if the file of the points, of the values or of the summary is
        missing. The values have the precision of float32.
    """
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


def run_geometries(max_volume_path, run_folder=None, fallback_voxel_size: float = 1.0, only: Optional[str] = None) -> list:
    """Return the buildings of a run, with the maximum volume first.

    Parameters
    ----------
    max_volume_path : path
    run_folder : path, optional
        Folder of the carving run. Without it, only the maximum volume is
        returned.
    fallback_voxel_size : float
        Surface tolerance of envelope and massing if the files of the run do not
        give the voxel size, in metres.
    only : str, optional
        "envelope" or "massing": only this building is added. Any other text:
        none is added.

    Returns
    -------
    list of CheckGeometry
        The envelope and the massing are included if the run has built them.
        Both have the maximum volume as `clip`.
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


def _refuse_too_many_points(test_surfaces, spacing: float, most_points: int, extra_area: float = 0.0) -> None:
    """Raise `InputError` if a study would get too many test points.

    The number is estimated from the area. The message gives a spacing that
    fits.

    Parameters
    ----------
    test_surfaces : trimesh.Trimesh or None
    spacing : float
        Distance between the points in metres.
    most_points : int
    extra_area : float
        Area of other surfaces that get points, in m².
    """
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
    """Return one path, a list of paths or None as a list of strings."""
    if value is None:
        return []
    return [str(path) for path in value] if isinstance(value, (list, tuple)) else [str(value)]


def flat_pieces(mesh):
    """Return a mesh whose flat pieces are not connected to each other.

    `sample_test_surfaces` takes each connected part as one surface and skips it
    if it is not flat. A closed body therefore gets points only if its faces are
    separated.

    Parameters
    ----------
    mesh : trimesh.Trimesh

    Returns
    -------
    trimesh.Trimesh
        A flat piece is a group of adjacent triangles in one plane, or a single
        triangle.

    Notes
    -----
    A piece is left out if the sum of its area * normal over the triangles is
    zero. This is the case for the wall between two bodies that touch, if their
    faces there have the same outline and are divided into triangles along
    different diagonals. They look in opposite directions. With the same
    diagonal, part of the wall is kept. The undersides must already be removed
    (see `without_downward_faces`), or the two faces are not one piece. Nothing
    reaches such a wall, and `sample_test_surfaces` would report it as
    overlapping triangles.
    """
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
    """Return a mesh without the faces that look down.

    These are mostly the undersides of buildings on the ground. They would get
    no sun or sky and lower the mean of a study. `DOWNWARD_NORMAL_Z` sets the
    limit, which is about 26 degrees from straight down.
    """
    keep = mesh.face_normals[:, 2] > DOWNWARD_NORMAL_Z
    return mesh.submesh([np.flatnonzero(keep)], append=True, repair=False) if not keep.all() else mesh


def ground_disc(centre_xy, radius: float, z: float, spacing: float):
    """Return a flat disc that faces up, as the ground around the site.

    Parameters
    ----------
    centre_xy : pair of float
    radius : float
    z : float
        Height of the disc.
    spacing : float
        Largest distance allowed between the edge of the disc and the circle.

    Returns
    -------
    trimesh.Trimesh
        A regular polygon with its corners on the circle.

    Notes
    -----
    The middle of an edge is radius * (1 - cos(pi / n)) inside the circle, for a
    polygon with n edges. The smallest n that keeps this within `spacing` is
    used, but at least `GROUND_DISC_MIN_SEGMENTS`.
    """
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
    """Place test points on the terrain around the site.

    The points form a square grid in plan and are projected onto the terrain.
    Each square metre of plan therefore counts the same, whatever the size of
    the triangles.

    Parameters
    ----------
    terrain : trimesh.Trimesh
        Its faces can point up or down.
    disc : tuple of float
        X and Y of the centre, and radius. Only points inside this circle are
        used.
    spacing : float
        Side of the squares in metres.
    frame : (3,) array
        Origin of the grid. Only X and Y are used.
    device : torch.device or str, optional

    Returns
    -------
    CheckPoints
        One point in the middle of each square, at the highest surface of the
        terrain. A square without terrain at its middle has none. The normals
        belong to the triangles and point up. The corners of the squares follow
        the terrain. Beyond its edge they continue the plane of the triangle,
        unless it is very steep.

    Raises
    ------
    InputError
        If no point lies on the terrain.
    """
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


def _outward_context(path):
    """Return the mesh of a context file with its faces pointing outwards.

    Also makes the neighbouring triangles of an open body face the same way,
    which `load_optional_mesh` does not do.
    """
    from ..geometry.io import load_mesh, turn_solids_outwards
    mesh = load_mesh(path, fix_normals=True)
    turn_solids_outwards(mesh)
    return mesh


def study_surfaces(test_surface_path, surfaces_from, max_volume, *, context_path=None, disc=None, spacing: float = 0.5):
    """Return the surfaces that a study samples, joined into one mesh.

    Parameters
    ----------
    test_surface_path : path or None
    surfaces_from : sequence of str
        Further surfaces. "context" stands for the faces of the context that do
        not look down. "ground" stands for a flat disc at the lowest height of
        the maximum volume.
    max_volume : trimesh.Trimesh
    context_path : path or list of paths, optional
    disc : tuple of float, optional
        X and Y of the centre, and radius.
    spacing : float
        As in `ground_disc`.

    Returns
    -------
    trimesh.Trimesh

    Raises
    ------
    InputError
        If there is no context file or no disc although it is asked for, if
        `surfaces_from` has an unknown name, or if there is nothing to sample.

    Notes
    -----
    If the site has a terrain, `terrain_points` samples the ground in place of
    the disc.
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
            meshes += [flat_pieces(without_downward_faces(_outward_context(path))) for path in paths]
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
    """Run one study of the Simulate workspace and write its result.

    Parameters
    ----------
    test_surface_path : path or None
    max_volume_path : path
    settings : CheckSettings
        `geometry` is the building, and `surfaces_from` names further surfaces
        to sample.
    run_folder : path, optional
        Folder of the carving run, for the envelope and the massing.
    context_path, terrain_path : str, optional
    ground_disc : tuple of float, optional
        X and Y of the centre, and radius, of the ground that is sampled.
    out_dir : path
    voxel_size : float
        `fallback_voxel_size` of `run_geometries`.
    device : torch.device or str, optional
        As in `evaluate_test_points`.
    base_volume_path : path, optional
        File of the base volume.

    Returns
    -------
    SolarCheckResult

    Raises
    ------
    InputError
        If the study would get more than `max_study_points` points, if a surface
        or the building that it needs is missing, or if it has nothing to
        sample.

    Notes
    -----
    The columns are "open" and the building. If the building is the envelope,
    the massing or the base volume, the maximum volume has a column too. View
    studies differ:

    - A study of test surfaces also has "without_context", if there is a context
      and the study does not sample it.
    - A study of the building itself has only the column of the building.

    The summary stores in `fingerprints` the size of each file, the time of its
    last change, and a hash of the settings. Of a file with simulated weights
    only the path is recorded. The local web service uses them to tell whether
    the result is out of date.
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
    # With the maximum volume on the same points, the app can show how much
    # better the building is than the maximum volume.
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
    # Faces of the building that look down get no points, so they do not count
    # here.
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
        # Only a surface that faces up can be ground under a neighbour. To test
        # this, the faces of the neighbours must point outwards. Reading them in
        # this way takes seconds for a large file, so it is done only if it is
        # needed.
        if on_terrain or (test_surfaces.face_normals[:, 2] > UPWARD_NORMAL_Z).any():
            cases["context"] = join_blocking([_outward_context(path) for path in _paths_of(context_path)])[0]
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
    # `solar_check` gets meshes and not files, so it cannot name the files
    # itself.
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
    """Return a hash of everything that the test points of a study depend on.

    If a study has the same key as the last run, `_kept_points` can use its
    points again.

    Parameters
    ----------
    settings : CheckSettings
    test_surface_path, max_volume_path, context_path, terrain_path, ground_disc
        As in `simulate_study`.
    sampled : CheckGeometry or None
        The building, if its faces are sampled.

    Returns
    -------
    str
        SHA-256 hash in hexadecimal digits. Files count with their size and
        time, and not with their path.
    """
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
        # `FACE_CLIP_RULE` and `FACE_POINTS_RULE` name the present rules for
        # placing points on a building. They are part of the key, so that points
        # placed by an earlier rule are not used again (see check_files.py).
        "geometry": None if sampled is None else [sampled.name, state(sampled.path), float(sampled.surface_tolerance), FACE_CLIP_RULE,
                                                  FACE_POINTS_RULE],
        "spacing": float(settings.sample_spacing),
        "origin_offset": float(settings.origin_offset),
    }
    return hashlib.sha256(json.dumps(key, sort_keys=True).encode("utf-8")).hexdigest()


def _kept_points(out_dir, points_key: str):
    """Read the test points of the last run, if they can be used again.

    Parameters
    ----------
    out_dir : path or None
    points_key : str
        Result of `_points_key` for the present run.

    Returns
    -------
    tuple of (CheckPoints, int) or None
        The points, and how many of them are on the building. None if there is
        no earlier run, if its key differs or if a file is missing. Most kinds
        of damage to the file of points raise an error.
    """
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
