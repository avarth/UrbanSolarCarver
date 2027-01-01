"""Measure how much sun or sky still reaches the test points past a building.

A criterion is one demand of the user: a mode, its test surfaces and a rule for
carving. The building is here a set of occupied voxels, for example those that
are kept after carving. The performance is the share of the sun or sky on the
test surfaces that remains when this building stands. It is found by tracing
rays from the test points to the sky through the voxels of the building.

A measure also stores which rays the context, the terrain and the far obstacles
block. It therefore needs no mesh. The thresholding, which decides later which
voxels are carved, can use it for any set of voxels.

The performance uses the metrics of `solar_check`, the simulation of sun and sky
at the test points. A metric is the quantity measured for a mode, such as solar
energy or the sky component. The points, rays and weights are also those of
`solar_check` with the settings of the run. The carving can weigh them
differently. For example, `edge_taper` lowers the weight of test points near an
edge there, but not here.

Contents
--------
- `performance_patch_values` gives the value of each sky patch for a mode.
- `build_performance_measure` makes a `PerformanceMeasure`.
- `PerformanceMeasure.open_weight` measures one building.
- `PerformanceMeasure.open_curve` measures the buildings of many cutoffs at
  once.

Conventions
-----------
Lengths are in metres. Coordinates are in the local frame of preprocessing.py.
Shapes are given with P for test points and res for voxels per axis. There are
145 sky patches (Tregenza).

Background
----------
A ray is open if nothing blocks it. The open weight of a test point is the sum
over its open rays, where N is the number of rays to each patch and θ is the
angle between the ray and the normal of the test surface:

    open weight = sum of (value of the patch / N * cos θ)

The value of a patch is what it contributes to the metric. It comes from
`performance_patch_values`.

The performance is the sum of the open weights of all test points, divided by
the same sum on the empty site. The empty site has nothing of the maximum volume
on it, but the context, the terrain and the far obstacles still block rays.

A cutoff is the score above which the thresholding removes a voxel.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
import torch

from .carving import SkyPatchRaySet, _resolve_batch_size, drop_blocked_patch_rays, tregenza_rays
from ..settings.check_settings import CHECK_METRICS, DEFAULT_CHECK_METRIC, CheckSettings
from ..compute_device import resolve_compute_device
from ..rays.ray_tracing import trace_min_bin_dda, trace_point_access_dda
from ..sun_and_sky.sky_patches import sky_metric_patch_values
from .view_measure import _cell_count, _flat_occupancy, trace_in_batches
from ..rays.warp_kernels import require_dda_backend


@dataclass
class PerformanceMeasure:
    """Test points, weights and grid to measure the performance of a building.

    Attributes
    ----------
    metric : str
        Key in `CHECK_METRICS`, such as "sky_component".
    unit : str
        Unit of the metric.
    patch_values : (145,) float64 array
        Value of each sky patch for the metric, without the cosine of incidence.
    scale : float
        Factor from an open weight to the unit of the metric.
    points, normals : (P, 3) float64 arrays
        All test points and their normals.
    skip_bits : uint8 array or None
        1 for each ray that is not traced, because it is blocked or because the
        test surface does not face it. Packed with `np.packbits`, in the order
        of the rays from `_rays`, or of their sub-rays. None if there is no
        context, terrain or far obstacle. The tracing then leaves out by itself
        the sub-rays that the surface does not face.
    ray_length : float
        Length of all rays.
    rays_per_patch : int
        1, or the number of sub-rays per patch.
    origin : (3,) float64 array
        Lower corner of the grid.
    extent : float
        Edge length of the grid.
    resolution : int
        Voxels per axis.
    skin_bits : uint8 array
        All solid mass before the carving, 1 where solid, packed with
        `np.packbits`. See `skin_mass` of `build_performance_measure`.
    open_empty : (P,) float64 array or None
        Open weight of each test point on the empty site.
    """
    metric: str
    unit: str
    patch_values: np.ndarray
    scale: float
    points: np.ndarray
    normals: np.ndarray
    skip_bits: "np.ndarray | None"
    ray_length: float
    rays_per_patch: int
    origin: np.ndarray
    extent: float
    resolution: int
    skin_bits: np.ndarray
    open_empty: "np.ndarray | None" = None

    def save(self, path) -> None:
        """Write the measure to one compressed `.npz` file."""
        arrays = dict(
            metric=np.array(self.metric, dtype=str),
            unit=np.array(self.unit, dtype=str),
            patch_values=np.asarray(self.patch_values, dtype=np.float64),
            scale=np.float64(self.scale),
            points=np.asarray(self.points, dtype=np.float64),
            normals=np.asarray(self.normals, dtype=np.float64),
            ray_length=np.float64(self.ray_length),
            rays_per_patch=np.int64(self.rays_per_patch),
            origin=np.asarray(self.origin, dtype=np.float64),
            extent=np.float64(self.extent),
            resolution=np.int64(self.resolution),
            skin_bits=np.asarray(self.skin_bits, dtype=np.uint8),
        )
        if self.skip_bits is not None:
            arrays["skip_bits"] = np.asarray(self.skip_bits, dtype=np.uint8)
        if self.open_empty is not None:
            arrays["open_empty"] = np.asarray(self.open_empty, dtype=np.float64)
        np.savez_compressed(path, **arrays)

    @classmethod
    def load(cls, path) -> "PerformanceMeasure":
        """Read a measure that `save` has written."""
        with np.load(Path(path), allow_pickle=False) as data:
            return cls(
                metric=str(data["metric"]),
                unit=str(data["unit"]),
                patch_values=data["patch_values"],
                scale=float(data["scale"]),
                points=data["points"],
                normals=data["normals"],
                skip_bits=data["skip_bits"] if "skip_bits" in data.files else None,
                ray_length=float(data["ray_length"]),
                rays_per_patch=int(data["rays_per_patch"]),
                origin=data["origin"],
                extent=float(data["extent"]),
                resolution=int(data["resolution"]),
                skin_bits=data["skin_bits"],
                open_empty=data["open_empty"] if "open_empty" in data.files else None,
            )

    def open_weight(self, occupancy, device=None, progress: Callable[[float], None] | None = None) -> np.ndarray:
        """Return the open weight of each test point past a building.

        Parameters
        ----------
        occupancy : (res, res, res) array or tensor
            The building, nonzero where occupied.
        device : torch.device or str, optional
            None means CUDA if it is available, and the CPU otherwise.
        progress : callable, optional
            Called with the finished share of the work, from 0 to 1. None
            reports to the active run.

        Returns
        -------
        (P,) float64 array
            Multiply it by `scale` for the unit of the metric. `solar_check`
            traces meshes and not voxels, so its values can differ where the
            building blocks.

        Raises
        ------
        ValueError
            If `occupancy` has another number of voxels than the grid.
        """
        device = self._device_for(device, occupancy=occupancy)
        occupied = _flat_occupancy(occupancy, device)
        skin = self._skin(device)
        num_points = len(self.points)

        def _trace(rays, start, end, buf, skip):
            trace_point_access_dda(
                *self._grid(), rays.origins[start:end], rays.directions[start:end], rays.patch_ids[start:end],
                rays.patch_weights, buf, float(self.ray_length), occupied, rays.point_ids[start:end],
                surface_normals=rays.surface_normals, skin_occupancy=skin, sub_rays=rays.sub_rays,
                incidence=rays.incidence, skip=skip)

        # The second half of the result is the blocked weight of each point.
        return self._trace_all(_trace, 2 * num_points, device, progress)[:num_points]

    def open_curve(self, bin_of_voxel, bin_count: int, device=None,
                   progress: Callable[[float], None] | None = None) -> np.ndarray:
        """Return the weight of the rays that each cutoff is the first to block.

        Gives the open weight for many cutoffs with one pass over the rays. The
        cutoffs are numbered from the lowest, from 0. The bin of a voxel is the
        number of the first cutoff that keeps it.

        Parameters
        ----------
        bin_of_voxel : (res, res, res) int array or tensor
            Bin of each voxel, from 0. `bin_count` or more means an empty voxel.
        bin_count : int
            Number of bins.
        device, progress
            As in `open_weight`.

        Returns
        -------
        (bin_count + 1,) float64 array
            Sums over all test points. The last entry is for the rays that no
            voxel blocks.

        Raises
        ------
        ValueError
            If `bin_of_voxel` has another number of voxels than the grid.

        Notes
        -----
        The building at cutoff j consists of the voxels with a bin of j or less.
        A ray counts in the entry of the smallest bin among the voxels that can
        block it. The open weight of the building is therefore the sum of the
        entries after j.
        """
        device = self._device_for(device, bin_of_voxel=bin_of_voxel)
        bin_count = int(bin_count)
        bins = bin_of_voxel if isinstance(bin_of_voxel, torch.Tensor) else torch.from_numpy(np.asarray(bin_of_voxel))
        bins = bins.to(device=device, dtype=torch.int32).reshape(-1).contiguous()
        skin = self._skin(device)

        def _trace(rays, start, end, buf, skip):
            trace_min_bin_dda(
                *self._grid(), rays.origins[start:end], rays.directions[start:end], rays.patch_ids[start:end],
                rays.patch_weights, buf, float(self.ray_length), bins, bin_count, rays.point_ids[start:end],
                surface_normals=rays.surface_normals, skin_occupancy=skin, sub_rays=rays.sub_rays,
                incidence=rays.incidence, skip=skip)

        # The tracer also writes the open weight of each test point, which is
        # left out here.
        return self._trace_all(_trace, bin_count + 1 + len(self.points), device, progress)[:bin_count + 1]

    def _device_for(self, device, **grid) -> torch.device:
        """Return the device to trace on, after checking Warp and the grid.

        Parameters
        ----------
        **grid
            One grid, under the name that the error message gives it.
        """
        device = resolve_compute_device(device)
        require_dda_backend(device)
        cells = int(self.resolution) ** 3
        for name, values in grid.items():
            if _cell_count(values) != cells:
                raise ValueError(f"performance measure: {name} has {_cell_count(values)} cells, the measure's grid has "
                                 f"{cells} ({int(self.resolution)} per side)")
        return device

    def _grid(self) -> tuple:
        """Return the lower corner, the edge length and the voxels per axis."""
        return tuple(float(v) for v in self.origin), float(self.extent), int(self.resolution)

    def _skin(self, device) -> torch.Tensor:
        """Return the solid mass before the carving, as a flat tensor."""
        return _flat_occupancy(np.unpackbits(self.skin_bits, count=int(self.resolution) ** 3), device)

    def _rays(self, device) -> SkyPatchRaySet:
        """Return the rays of all test points to the sky patches that they face.

        The rays are always chosen on the CPU. `skip_bits` depends on their
        order, and another device could round differently and keep other rays.
        """
        origins, directions, patch_ids, point_ids, sub_rays = tregenza_rays(
            torch.device("cpu"), self.points, self.normals, self.rays_per_patch)
        return SkyPatchRaySet(
            origins.to(device), directions.to(device), patch_ids.to(device), point_ids.to(device, torch.int32),
            surface_normals=torch.as_tensor(self.normals, dtype=torch.float32, device=device), point_weights=None,
            patch_weights=torch.as_tensor(self.patch_values, dtype=torch.float32, device=device),
            sub_rays=None if sub_rays is None else sub_rays._replace(patch_cells=sub_rays.patch_cells.to(device)),
            incidence=True)

    def _trace_all(self, trace, size: int, device, progress) -> np.ndarray:
        """Return the sums that a tracing function adds up over all rays.

        Parameters
        ----------
        trace : callable
            Called for each batch, as `trace_in_batches` describes.
        size : int
            Number of sums.
        """
        rays = self._rays(device)
        return trace_in_batches(
            rays, self.skip_bits, trace, size, _resolve_batch_size(device, ray_batch_size=0), "performance measure",
            progress=None if progress is None else lambda done, batches: progress(done / batches))


def performance_patch_values(mode: str, settings, patch_weights: np.ndarray) -> tuple[np.ndarray, float, str, str]:
    """Return the value of each sky patch for the metric that belongs to a mode.

    Parameters
    ----------
    mode : {'irradiance', 'benefit', 'daylight', 'radiative_cooling'}
    settings : PreprocessingSettings
    patch_weights : (145,) array
        Weights of the carving. Only used for irradiance and benefit, whose
        metrics have the same weights.

    Returns
    -------
    patch_values : (145,) float64 array
        Without the cosine of incidence.
    scale : float
        Factor from an open weight to the unit.
    metric : str
        Key in `CHECK_METRICS`.
    unit : str

    Raises
    ------
    ValueError
        If `mode` is another one.

    Notes
    -----
    For daylight and radiative cooling, the weights of the carving do not fit
    the metric, so the values are computed here. The carving leaves out the
    cosine of incidence and divides the weights by their sum. For radiative
    cooling, the carving also multiplies each patch by the sine of its altitude,
    and can leave out the lowest patches (`min_sky_elevation_deg`).
    """
    if mode not in ("irradiance", "benefit", "daylight", "radiative_cooling"):
        raise ValueError(f"performance measure: mode '{mode}' does not weigh the sky patches")
    metric = DEFAULT_CHECK_METRIC[mode]
    unit = CHECK_METRICS[metric].unit
    if mode in ("irradiance", "benefit"):
        return np.asarray(patch_weights, dtype=np.float64), 1.0, metric, unit
    check = CheckSettings.for_config(settings, metric=metric)
    values, scale = sky_metric_patch_values(metric, check.rays_per_patch, check.dew_point_celsius, check.bliss_k)
    return values, scale, metric, unit


def _skip_bits(rays: SkyPatchRaySet, blocking_mesh, obstacles, ray_length: float) -> "np.ndarray | None":
    """Return which rays need no tracing, packed with `np.packbits`.

    These are the rays that the context, the terrain or a far obstacle blocks,
    and the sub-rays that the test surface does not face.

    Returns
    -------
    uint8 array or None
        In the order of `rays`, or of their sub-rays. None if there is nothing
        that can block them.
    """
    if blocking_mesh is None and obstacles is None:
        return None
    kept, skip, _drop = drop_blocked_patch_rays(rays, blocking_mesh, ray_length, obstacles=obstacles)
    if skip is None:
        # Without sub-rays, the blocked rays are removed instead of marked. They
        # are found by comparing the rays before and after.
        num_points = int(rays.surface_normals.shape[0])
        every, left = (r.patch_ids.long() * num_points + r.point_ids.long() for r in (rays, kept))
        skip = ~torch.isin(every, left)
    return np.packbits((skip != 0).cpu().numpy())


def build_performance_measure(*, mode, settings, points, normals, patch_weights, blocking_mesh, obstacles, skin_mass,
                              origin, extent, resolution, device) -> PerformanceMeasure:
    """Return the measure of a criterion, with its values on the empty site.

    Parameters
    ----------
    mode : {'irradiance', 'benefit', 'daylight', 'radiative_cooling'}
    settings : PreprocessingSettings
    points, normals : (P, 3) arrays
        All test points and their normals, pointing outwards, also points with
        weight 0 from `edge_taper`.
    patch_weights : (145,) array
        Weights of the carving, see `performance_patch_values`.
    blocking_mesh : BlockingMesh or None
        Context and terrain. Give them also if the setting `context_blocks_rays`
        is off, because `solar_check` always counts them.
    obstacles : ObstacleTable or None
        Far obstacles.
    skin_mass : (res, res, res) array or tensor
        All solid mass before the carving, nonzero where solid: the maximum
        volume, the context and the ground. Vertical columns of voxels that
        contain context are left out of the maximum volume. The array decides
        whether there is mass behind a skin voxel (see the Background of
        carving.py), so it must be the one that the carving used.
    origin : (3,) array
        Lower corner of the grid.
    extent : float
        Edge length of the grid.
    resolution : int
        Voxels per axis.
    device : torch.device or str
        Device of `blocking_mesh` and of the tracing.

    Returns
    -------
    PerformanceMeasure

    Raises
    ------
    ValueError
        If `mode` is another one.
    """
    patch_values, scale, metric, unit = performance_patch_values(mode, settings, patch_weights)
    device = resolve_compute_device(device)
    resolution = int(resolution)
    measure = PerformanceMeasure(
        metric=metric, unit=unit, patch_values=patch_values, scale=scale,
        points=np.asarray(points, dtype=np.float64), normals=np.asarray(normals, dtype=np.float64), skip_bits=None,
        ray_length=float(settings.ray_length), rays_per_patch=int(settings.rays_per_patch),
        origin=np.asarray(origin, dtype=np.float64), extent=float(extent), resolution=resolution,
        skin_bits=np.packbits(_flat_occupancy(skin_mass, torch.device("cpu")).numpy()))
    measure.skip_bits = _skip_bits(measure._rays(device), blocking_mesh, obstacles, measure.ray_length)
    measure.open_empty = measure.open_weight(np.zeros((resolution,) * 3, dtype=np.uint8), device)
    return measure
