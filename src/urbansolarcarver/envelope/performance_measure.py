"""
UrbanSolarCarver Performance Measure Module

How much of what the check measures (daylight, solar energy, useful solar
gains, cooling sky) reaches the test points of a weighted criterion through
a voxel occupancy. :func:`build_performance_measure` makes a
:class:`PerformanceMeasure` from what preprocessing has at hand: the test
points and their normals in the grid's local frame, the value the mode's
check metric gives each Tregenza patch, the grid, the mass the skin rule
reads, and which rays the context, the terrain and the band obstacles block.
It needs no mesh afterwards, so thresholding can trace it on voxels alone:
:meth:`PerformanceMeasure.open_weight` gives each point's weight through an
occupancy, and :meth:`PerformanceMeasure.open_curve` the weight by the
smallest bin crossed, which gives the performance at every candidate cutoff
in one trace (as :meth:`view_measure.ViewMeasure.open_curve` does for views).

The rays are the check's (:mod:`solar_check`): every test point toward every
patch it faces, each ray times the cosine to its surface. The edge taper of
the carving does not weigh or remove any of them.

Core Functions
--------------
1. performance_patch_values(mode, settings, patch_weights) -> (patch_values, scale, metric, unit)
2. build_performance_measure(...) -> PerformanceMeasure
3. PerformanceMeasure.save(path) / PerformanceMeasure.load(path)
4. PerformanceMeasure.open_weight(occupancy, device) -> (points,)
5. PerformanceMeasure.open_curve(bin_of_voxel, bin_count, device) -> (bin_count + 1,)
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
    """What :meth:`open_weight` and :meth:`open_curve` need to measure a criterion's performance, without a mesh.

    ``metric`` is the check metric (a key of ``check_settings.CHECK_METRICS``)
    and ``unit`` its unit; ``patch_values`` holds the metric's value per
    Tregenza patch before the cosine, and ``scale`` turns a sum of weights
    into the metric's unit. ``points`` and ``normals`` are all the test
    points and their normals in the grid's local frame. ``skip_bits`` is the
    ``np.packbits`` of the rays' skip mask, one entry per sub-ray (per ray
    with ``rays_per_patch`` 1) in the order the rays are built in, 1 where it
    is not traced (blocked, or facing away); None when nothing blocks any.
    ``origin``, ``extent`` and ``resolution`` are the grid's minimum corner,
    its cubic extent in metres and its voxels per side, and ``skin_bits`` the
    ``np.packbits`` of the solid mass the skin rule reads, flat in the grid's
    C order. ``open_empty`` is each point's open weight on an empty site, in
    the same units as :meth:`open_weight` (times ``scale``: the metric).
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
        """Write the measure to one ``.npz`` file at *path*, readable without pickle."""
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
        """Read a measure written by :meth:`save`."""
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
        """The open weight of every test point through *occupancy*: (points,), float64.

        A ray counts, with its patch's value times the cosine to its
        surface, when nothing of the site blocks it and it reaches no
        occupied voxel. *occupancy* is an (X, Y, Z) array or tensor on the
        measure's grid, nonzero where occupied. Times ``scale``, the result
        is the check metric at each point. *device* defaults to ``'auto'``.

        *progress*, when given, is called with the share of the trace done,
        from 0 to 1; without it the run context gets the progress.

        Raises
        ------
        ValueError
            If *occupancy* does not have ``resolution ** 3`` cells, or the
            skip bits do not match the measure's rays.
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

        # The buffer holds each point's open weight, then each point's blocked weight.
        return self._trace_all(_trace, 2 * num_points, device, progress)[:num_points]

    def open_curve(self, bin_of_voxel, bin_count: int, device=None,
                   progress: Callable[[float], None] | None = None) -> np.ndarray:
        """The weight of the rays, over all the test points, by the smallest bin they cross: (bin_count + 1,), float64.

        *bin_of_voxel* is an (X, Y, Z) integer grid; a voxel is occupied when
        its bin is below *bin_count*. Entry ``b`` is the weight of the rays
        whose smallest bin is ``b``, the last entry that of the rays that
        cross no occupied voxel. So the open weight of the voxels whose bin
        is at most ``j`` is the sum of the entries after ``j``. *device* and
        *progress* are as in :meth:`open_weight`.

        Raises
        ------
        ValueError
            As :meth:`open_weight`, for *bin_of_voxel* in place of the occupancy.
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

        # The histogram, then the open weight of each point, which the tracer always writes.
        return self._trace_all(_trace, bin_count + 1 + len(self.points), device, progress)[:bin_count + 1]

    def _device_for(self, device, **grid) -> torch.device:
        """The device to trace on; ValueError when the named *grid* does not have the measure's number of cells."""
        device = resolve_compute_device(device)
        require_dda_backend(device)
        cells = int(self.resolution) ** 3
        for name, values in grid.items():
            if _cell_count(values) != cells:
                raise ValueError(f"performance measure: {name} has {_cell_count(values)} cells, the measure's grid has "
                                 f"{cells} ({int(self.resolution)} per side)")
        return device

    def _grid(self) -> tuple:
        """The grid arguments of the tracers: minimum corner, extent and resolution."""
        return tuple(float(v) for v in self.origin), float(self.extent), int(self.resolution)

    def _skin(self, device) -> torch.Tensor:
        """The solid mass the skin rule reads, flat on *device*."""
        return _flat_occupancy(np.unpackbits(self.skin_bits, count=int(self.resolution) ** 3), device)

    def _rays(self, device) -> SkyPatchRaySet:
        """Every test point's rays toward the patches it faces, on *device*, with the metric's values and the cosine.

        They are chosen on the CPU whatever *device* is: rounding could keep
        another ray on another device, and the skip bits go by the rays' order.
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
        """The sums *trace* adds to a buffer of *size* entries over every ray (:func:`view_measure.trace_in_batches`)."""
        rays = self._rays(device)
        return trace_in_batches(
            rays, self.skip_bits, trace, size, _resolve_batch_size(device, ray_batch_size=0), "performance measure",
            progress=None if progress is None else lambda done, batches: progress(done / batches))


def performance_patch_values(mode: str, settings, patch_weights: np.ndarray) -> tuple[np.ndarray, float, str, str]:
    """``(patch_values, scale, metric, unit)`` of the check metric of *mode*.

    *patch_values* is the metric's value per Tregenza patch before the
    cosine, (145,) float64, and *scale* turns a sum of them into *unit*. For
    irradiance and benefit the values are *patch_weights*, the carving's own,
    which the check computes with the same function. For daylight and
    radiative_cooling they are the check's for *settings* (a
    PreprocessingSettings), from :func:`sky_patches.sky_metric_patch_values`:
    the carving scales its weights differently and can leave out the lowest
    patches (``min_sky_elevation_deg``).

    Raises
    ------
    ValueError
        If *mode* is not one of these four.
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
    """The packed skip mask of *rays*: what the context, the terrain and the band obstacles block, as the carver finds it
    (:func:`carving.drop_blocked_patch_rays`), or None when there is nothing to block them."""
    if blocking_mesh is None and obstacles is None:
        return None
    kept, skip, _drop = drop_blocked_patch_rays(rays, blocking_mesh, ray_length, obstacles=obstacles)
    if skip is None:
        # Rays without sub-rays leave the set when blocked: the ones missing from it are those to skip.
        num_points = int(rays.surface_normals.shape[0])
        every, left = (r.patch_ids.long() * num_points + r.point_ids.long() for r in (rays, kept))
        skip = ~torch.isin(every, left)
    return np.packbits((skip != 0).cpu().numpy())


def build_performance_measure(*, mode, settings, points, normals, patch_weights, blocking_mesh, obstacles, skin_mass,
                              origin, extent, resolution, device) -> PerformanceMeasure:
    """The measure of a weighted criterion, with its blocked rays found and its empty-site values traced.

    Parameters
    ----------
    mode : str
        ``"daylight"``, ``"irradiance"``, ``"benefit"`` or ``"radiative_cooling"``.
    settings : PreprocessingSettings
        Gives ``ray_length``, ``rays_per_patch`` and what the metric reads.
    points, normals : array, shape (P, 3)
        Every test point and its outward unit normal, in the grid's local
        frame, also the points the edge taper gives no weight.
    patch_weights : array, shape (145,)
        The carving's weight per sky patch (:func:`performance_patch_values`).
    blocking_mesh : context_geometry.BlockingMesh or None
        The context and terrain, on *device*; they block here also when the
        scoring leaves them out (``context_blocks_rays`` off), as in the check.
    obstacles : sky_obstacles.ObstacleTable or None
        The band obstacles.
    skin_mass : array or tensor, shape (X, Y, Z)
        The solid mass the carver's skin rule read, nonzero where solid.
    origin, extent, resolution
        The grid's minimum corner, its cubic extent in metres and its voxels per side.
    device : torch.device or str
        The device to trace on.

    Raises
    ------
    ValueError
        If *mode* is another one.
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
