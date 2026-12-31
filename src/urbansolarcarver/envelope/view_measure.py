"""
UrbanSolarCarver View Measure Module

How much of each region's view every test point keeps for a voxel
occupancy. Preprocessing in the view mode writes a :class:`ViewMeasure` to
``view_measure.npz``: the view cells, the test points and their normals in
the grid's local frame, the grid, and the parts the carver traced with the
skip mask of each part's sub-rays (the sub-rays the context or the ground
before a region starts already block). :meth:`ViewMeasure.open_weight`
traces every sub-ray to its first occupied voxel and sums, per region and
test point, the weight of those that reach none; :meth:`ViewMeasure.open_curve`
traces every sub-ray to its end and sums its weight by the smallest bin it
crosses, which gives the view kept at every candidate cutoff in one trace
(:mod:`view_curve`); :meth:`ViewMeasure.open_by_cell` gives the open
weights of :meth:`ViewMeasure.open_weight` and also those of every view
cell, from the same trace with one bin. Preprocessing stores the open
weights of an empty site with the measure, per point (``open_empty``) and
per cell (``open_empty_of_cell``), since they depend on nothing
thresholding changes. :func:`view_summary` turns
three such arrays (an empty site, the max volume, a carved envelope) into
the view kept, per region and per height band.

A criterion that looks at targets (``view_targets``) gives a measure of the
same form with the target samples (:class:`view_targets.TargetSamples`) in
place of the cells: a target plays the part of a region, a sample that of a
cell, and a part is a range of samples. Its rays are the rays as given of
:func:`view_targets.target_ray_set`, one per (point, sample) pair, each with
its own length and no sub-rays, so its skip masks hold one entry per ray.

Core Functions
--------------
1. ViewMeasure.save(path) / ViewMeasure.load(path)
2. ViewMeasure.open_weight(occupancy, skin_occupancy, device) -> (regions, points)
3. ViewMeasure.open_curve(bin_of_voxel, bin_count, skin_occupancy, device) -> (histogram, (regions, points))
4. ViewMeasure.open_by_cell(occupancy, skin_occupancy, device) -> ((regions, points), (cells,))
5. view_summary(open_empty, open_start, open_now, point_z, region_names, band_m) -> dict
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

import numpy as np
import torch

from .carving import _resolve_batch_size, _run_batches, view_cell_ray_set
from ..compute_device import resolve_compute_device
from ..rays.ray_tracing import trace_min_bin_dda, trace_point_access_dda
from ..settings.view_regions import ViewCells
from .view_targets import TargetSamples, target_ray_set
from ..rays.warp_kernels import require_dda_backend

# Below this a test point's open weight counts as no view left.
NO_VIEW_TOLERANCE = 1e-12


@dataclass
class ViewMeasure:
    """What :meth:`open_weight` needs to measure the view kept, without a mesh or a frame shift.

    Exactly one of ``cells`` (the view cells of a criterion that looks at
    regions) and ``targets`` (the samples of one that looks at targets) is
    set; ``region_names`` holds the names of the regions or the targets.
    Everything said of cells below holds for the samples of a target run, and
    of sub-rays for its rays (one per point and sample, without sub-rays).
    ``points`` and ``normals`` are the test points and their normals in the
    grid's local frame, as the carver traced them. ``parts`` are the cell
    ranges the carver traced, and ``skip_bits`` holds per part the
    ``np.packbits`` of its sub-rays' skip mask, or None when nothing was
    tested. ``origin``, ``extent`` and ``resolution`` are the grid's minimum
    corner in the local frame, its cubic extent in metres and its voxels per
    side. ``skin_bits`` is the ``np.packbits`` of the solid mass scoring's
    skin rule read, flat in the grid's C order: the max volume plus the
    context and the ground when the run has them, else the max volume.
    ``sub_rays_of_part`` holds per part the number of its sub-rays, so a
    part rebuilt on another device is checked against it; None in a file
    written before it was stored. ``open_empty`` is the
    (regions, points) open weight of an empty site, or None when not
    measured yet; ``open_empty_of_cell`` the (C,) open weight per cell of an
    empty site (:meth:`open_by_cell`) and ``north_deg`` the run's
    north_deg setting, None in a file written before they were stored.
    ``frame`` is, for a target run, the world position of the local frame
    (add it to ``points`` or the samples for world coordinates); None for a
    cell run.

    Raises
    ------
    ValueError
        If both or neither of ``cells`` and ``targets`` are given.
    """

    cells: "ViewCells | None"
    region_names: list
    points: np.ndarray
    normals: np.ndarray
    point_weights: "np.ndarray | None"
    parts: list
    skip_bits: list
    ray_length: float
    rays_per_patch: int
    origin: np.ndarray
    extent: float
    resolution: int
    skin_bits: np.ndarray
    sub_rays_of_part: "list | None" = None
    open_empty: "np.ndarray | None" = None
    open_empty_of_cell: "np.ndarray | None" = None
    north_deg: "float | None" = None
    targets: "TargetSamples | None" = None
    frame: "np.ndarray | None" = None

    def __post_init__(self):
        if (self.cells is None) == (self.targets is None):
            raise ValueError("view measure: give cells or targets, exactly one of them")

    def skin_mass(self) -> np.ndarray:
        """The solid mass scoring's skin rule read, as an (X, Y, Z) uint8 array, 1 where solid."""
        count = int(self.resolution) ** 3
        return np.unpackbits(self.skin_bits, count=count).reshape((int(self.resolution),) * 3)

    def save(self, path) -> None:
        """Write the measure to one ``.npz`` file at *path*, readable without pickle.

        The cells go in as ``cells_<field>`` arrays, or the samples of a target run as ``targets_<field>`` arrays (the
        spacings as float64 scalars) with the ``frame``.
        """
        if self.cells is not None:
            arrays = {f"cells_{name}": np.asarray(getattr(self.cells, name)) for name in ViewCells._fields}
        else:
            arrays = {f"targets_{name}": np.asarray(getattr(self.targets, name)) for name in TargetSamples._fields}
        if self.frame is not None:
            arrays["frame"] = np.asarray(self.frame, dtype=np.float64)
        arrays.update(
            region_names=np.array(list(self.region_names), dtype=str),
            points=np.asarray(self.points),
            normals=np.asarray(self.normals),
            parts=np.array(self.parts, dtype=np.int64).reshape(-1, 2),
            ray_length=np.float64(self.ray_length),
            rays_per_patch=np.int64(self.rays_per_patch),
            origin=np.asarray(self.origin, dtype=np.float64),
            extent=np.float64(self.extent),
            resolution=np.int64(self.resolution),
            skin_bits=np.asarray(self.skin_bits, dtype=np.uint8),
        )
        if self.point_weights is not None:
            arrays["point_weights"] = np.asarray(self.point_weights)
        if self.sub_rays_of_part is not None:
            arrays["sub_rays_of_part"] = np.array(self.sub_rays_of_part, dtype=np.int64)
        if self.open_empty is not None:
            arrays["open_empty"] = np.asarray(self.open_empty, dtype=np.float64)
        if self.open_empty_of_cell is not None:
            arrays["open_empty_of_cell"] = np.asarray(self.open_empty_of_cell, dtype=np.float64)
        if self.north_deg is not None:
            arrays["north_deg"] = np.float64(self.north_deg)
        for index, bits in enumerate(self.skip_bits):
            if bits is not None:
                arrays[f"skip_bits_{index}"] = np.asarray(bits, dtype=np.uint8)
        np.savez_compressed(path, **arrays)

    @classmethod
    def load(cls, path) -> "ViewMeasure":
        """Read a measure written by :meth:`save`."""
        with np.load(Path(path), allow_pickle=False) as data:
            cells, targets = None, None
            if "targets_points" in data.files:
                targets = TargetSamples(
                    points=data["targets_points"], normals=data["targets_normals"],
                    triangles=data["targets_triangles"], quads=data["targets_quads"],
                    weights=data["targets_weights"], target_of_sample=data["targets_target_of_sample"],
                    spacing=float(data["targets_spacing"]), spacing_wanted=float(data["targets_spacing_wanted"]))
            else:
                cells = ViewCells(*(data[f"cells_{name}"] for name in ViewCells._fields))
            parts = [(int(low), int(high)) for low, high in data["parts"]]
            return cls(
                cells=cells,
                targets=targets,
                frame=data["frame"] if "frame" in data.files else None,
                region_names=[str(name) for name in data["region_names"]],
                points=data["points"],
                normals=data["normals"],
                point_weights=data["point_weights"] if "point_weights" in data.files else None,
                parts=parts,
                skip_bits=[data[f"skip_bits_{index}"] if f"skip_bits_{index}" in data.files else None
                           for index in range(len(parts))],
                ray_length=float(data["ray_length"]),
                rays_per_patch=int(data["rays_per_patch"]),
                origin=data["origin"],
                extent=float(data["extent"]),
                resolution=int(data["resolution"]),
                skin_bits=data["skin_bits"],
                sub_rays_of_part=([int(count) for count in data["sub_rays_of_part"]]
                                  if "sub_rays_of_part" in data.files else None),
                open_empty=data["open_empty"] if "open_empty" in data.files else None,
                open_empty_of_cell=data["open_empty_of_cell"] if "open_empty_of_cell" in data.files else None,
                north_deg=float(data["north_deg"]) if "north_deg" in data.files else None,
            )

    def open_weight(self, occupancy, skin_occupancy=None, device=None,
                    progress: Callable[[float], None] | None = None) -> np.ndarray:
        """The open weight of every region and test point through *occupancy*: (regions, points), float64.

        A sub-ray counts when the context and the ground leave it free and it
        reaches no occupied voxel of *occupancy*. The skin rule reads the
        solid mass the measure stores, the one scoring read; a
        *skin_occupancy* given here is read instead. Both grids are
        (X, Y, Z) arrays or tensors on the measure's grid, nonzero where
        occupied. An all-zero *occupancy* gives the view an empty site
        leaves. *device* defaults to ``'auto'``. The parts are traced one at
        a time, so only one part's rays are in memory at once.

        *progress*, when given, is called with the share of the trace done, from 0 to 1 and never falling, counted
        over all the parts and their batches; without it each part reports its own progress to the run context.

        Raises
        ------
        ValueError
            If *occupancy* or *skin_occupancy* does not have ``resolution ** 3``
            cells, or a rebuilt part does not have the sub-rays the carver
            traced (their count or its skip bits differ).
        """
        device = resolve_compute_device(device)
        require_dda_backend(device)
        self._check_cells(occupancy=occupancy, skin_occupancy=skin_occupancy)
        occ = _flat_occupancy(occupancy, device)
        skin = self._skin(skin_occupancy, device)
        num_points = len(self.points)
        open_weight = np.zeros((len(self.region_names), num_points), dtype=np.float64)

        def _trace(rays, start, end, buf, skip):
            trace_point_access_dda(
                *self._grid(), rays.origins[start:end], rays.directions[start:end], rays.patch_ids[start:end],
                rays.patch_weights, buf, float(self.ray_length), occ, rays.point_ids[start:end],
                point_weights=rays.point_weights, surface_normals=rays.surface_normals, skin_occupancy=skin,
                sub_rays=rays.sub_rays, incidence=rays.incidence, skip=skip,
                ray_lengths=None if rays.lengths is None else rays.lengths[start:end])

        for part, access in self._trace_parts(_trace, 2 * num_points, device, progress):
            open_weight[self._group_of(part)] += access[:num_points]
        return open_weight

    def open_curve(self, bin_of_voxel, bin_count: int, skin_occupancy=None, device=None,
                   progress: Callable[[float], None] | None = None) -> tuple[np.ndarray, np.ndarray]:
        """The weight of the sub-rays by the smallest bin they cross, and the open weight, from one trace.

        *bin_of_voxel* is an (X, Y, Z) int32 grid as
        :func:`view_curve.bins_of` returns it, with *bin_count* =
        ``len(candidates) + 1``: a voxel is occupied when its bin is below
        *bin_count*. Returns the float64 histogram of length
        ``bin_count + 1``, summed over the regions and parts: entry ``b``
        holds the weight of the sub-rays whose smallest bin is ``b``, entry
        ``bin_count`` those that cross no occupied voxel. Also returns the
        (regions, points) open weight of those last sub-rays, what
        :meth:`open_weight` gives for the occupied voxels. *skin_occupancy*,
        *device* and *progress* are as in :meth:`open_weight`.

        Raises
        ------
        ValueError
            As :meth:`open_weight`, for *bin_of_voxel* in place of the occupancy.
        """
        device = resolve_compute_device(device)
        require_dda_backend(device)
        self._check_cells(bin_of_voxel=bin_of_voxel, skin_occupancy=skin_occupancy)
        bins = bin_of_voxel if isinstance(bin_of_voxel, torch.Tensor) else torch.from_numpy(np.asarray(bin_of_voxel))
        histogram, open_weight, _ = self._trace_min_bin(bins, int(bin_count), skin_occupancy, device, progress,
                                                        by_cell=False)
        return histogram, open_weight

    def open_by_cell(self, occupancy, skin_occupancy=None, device=None,
                     progress: Callable[[float], None] | None = None) -> tuple[np.ndarray, np.ndarray]:
        """The open weight of every region and test point, and of every view cell, through *occupancy*.

        Returns the (regions, points) open weight :meth:`open_weight` gives
        and the open weight of every cell, shape (C,) in the order of
        ``cells`` (of every sample, in the order of ``targets``, for a target
        run): the weight of the cell's sub-rays, over all the test
        points, that the context and the ground leave free and that reach no
        occupied voxel. The cells of a region sum to that region's points.
        One trace with one bin (:meth:`open_curve`'s kernel, the occupied
        voxels in bin 0). The arguments are as in :meth:`open_weight`.

        Raises
        ------
        ValueError
            As :meth:`open_weight`.
        """
        device = resolve_compute_device(device)
        require_dda_backend(device)
        self._check_cells(occupancy=occupancy, skin_occupancy=skin_occupancy)
        # Bin 0 where occupied, 1 (the bin count: free) elsewhere.
        bins = 1 - _flat_occupancy(occupancy, device).to(torch.int32)
        _, open_weight, by_cell = self._trace_min_bin(bins, 1, skin_occupancy, device, progress, by_cell=True)
        return open_weight, by_cell

    def _trace_min_bin(self, bins, bin_count: int, skin_occupancy, device, progress, by_cell: bool):
        """The min-bin trace of every part: the histogram, the (regions, points) open weight, and with *by_cell* the
        (C,) open weight per cell (else None)."""
        bins = bins.to(device=device, dtype=torch.int32).reshape(-1).contiguous()
        skin = self._skin(skin_occupancy, device)
        num_points = len(self.points)
        # The rays' patch ids index the whole cell (or sample) list, so every part's buffer holds an entry for each.
        cell_count = self._patch_count() if by_cell else 0
        histogram = np.zeros(bin_count + 1, dtype=np.float64)
        open_weight = np.zeros((len(self.region_names), num_points), dtype=np.float64)
        open_of_cell = np.zeros(cell_count, dtype=np.float64)

        def _trace(rays, start, end, buf, skip):
            trace_min_bin_dda(
                *self._grid(), rays.origins[start:end], rays.directions[start:end], rays.patch_ids[start:end],
                rays.patch_weights, buf, float(self.ray_length), bins, bin_count, rays.point_ids[start:end],
                point_weights=rays.point_weights, surface_normals=rays.surface_normals, skin_occupancy=skin,
                sub_rays=rays.sub_rays, incidence=rays.incidence, skip=skip, cell_count=cell_count,
                ray_lengths=None if rays.lengths is None else rays.lengths[start:end])

        points_end = bin_count + 1 + num_points
        for part, out in self._trace_parts(_trace, points_end + cell_count, device, progress):
            histogram += out[:bin_count + 1]
            open_weight[self._group_of(part)] += out[bin_count + 1:points_end]
            open_of_cell += out[points_end:]
        return histogram, open_weight, open_of_cell if by_cell else None

    def _check_cells(self, **grids) -> None:
        """Raise ValueError when one of the named *grids* given does not have ``resolution ** 3`` cells."""
        cells = int(self.resolution) ** 3
        for name, grid in grids.items():
            if grid is not None and _cell_count(grid) != cells:
                raise ValueError(
                    f"view measure: {name} has {_cell_count(grid)} cells, the measure's grid has {cells} "
                    f"({int(self.resolution)} per side)")

    def _skin(self, skin_occupancy, device) -> torch.Tensor:
        """The skin mass the trace reads on *device*: *skin_occupancy* when given, else the stored one."""
        return _flat_occupancy(self.skin_mass() if skin_occupancy is None else skin_occupancy, device)

    def _patch_count(self) -> int:
        """The number of view cells, or of samples in a target run."""
        return len(self.cells.weights) if self.cells is not None else len(self.targets.weights)

    def _group_of(self, part) -> int:
        """The region (or target) of *part*: a part never spans two."""
        if self.cells is not None:
            return int(self.cells.region_of_cell[part[0]])
        return int(self.targets.target_of_sample[part[0]])

    def _rays_of_part(self, device, part):
        """The rays of *part*, built again as the carver built them: the cells' sub-rays or the samples' rays."""
        if self.cells is not None:
            return view_cell_ray_set(device, self.points, self.normals, self.cells, part, self.rays_per_patch,
                                     self.point_weights)
        return target_ray_set(device, self.points, self.normals, self.targets, part, self.point_weights)

    def _grid(self) -> tuple:
        """The grid arguments of the tracers: minimum corner, extent and resolution."""
        return tuple(float(v) for v in self.origin), float(self.extent), int(self.resolution)

    def _trace_parts(self, trace, size: int, device, progress):
        """Trace every part's sub-rays into a fresh float64 buffer of *size* entries; yield ``(part, buffer)``.

        Per part the rays are rebuilt, the sub-ray count (the ray count of a
        target run) and the skip bits checked, and ``trace(rays, start, end, buffer, skip)`` called for
        every batch of rays (:func:`trace_in_batches`), so the buffer must
        only receive sums. The buffer is yielded as a NumPy array.
        """
        traced_batch_size = _resolve_batch_size(device, ray_batch_size=0)
        counts = self.sub_rays_of_part or [None] * len(self.parts)
        for index, (part, bits, count) in enumerate(zip(self.parts, self.skip_bits, counts)):
            rays = self._rays_of_part(device, part)
            threads, unit = _threads_of(rays)
            if count is not None and threads != count:
                raise ValueError(
                    f"view measure: part {part} rebuilt on {device} has {threads} {unit}, the carver traced "
                    f"{count}; re-run preprocessing on this device.")
            yield part, trace_in_batches(
                rays, bits, trace, size, traced_batch_size, f"view measure: part {part}",
                progress=None if progress is None else
                (lambda done, batches, index=index: progress((index * batches + done) / (len(self.parts) * batches))))
            del rays


def _threads_of(rays) -> "tuple[int, str]":
    """How many threads trace *rays* (a SkyPatchRaySet), and what each traces: a sub-ray, or a ray traced as given."""
    if rays.sub_rays is None:
        return rays.origins.shape[0], "rays"
    return rays.origins.shape[0] * rays.sub_rays.count, "sub-rays"


def trace_in_batches(rays, skip_bits, trace, size: int, traced_batch_size: int, name: str, progress=None) -> np.ndarray:
    """Trace *rays* (a SkyPatchRaySet) into a fresh float64 buffer of *size* entries and return it as a NumPy array.

    ``trace(rays, start, end, buffer, skip)`` is called for every batch of
    rays through :func:`carving._run_batches`, so it must only add to the
    buffer.  *skip_bits* is the ``np.packbits`` of the skip mask, one entry
    per thread (sub-ray, or ray traced as given), or None; *traced_batch_size*
    counts threads.  *progress* is that of :func:`carving._run_batches`, and
    *name* starts the message of the error.

    Raises
    ------
    ValueError
        If *skip_bits* does not have the length the rays need.
    """
    device = rays.origins.device
    total = rays.origins.shape[0]
    per_ray = 1 if rays.sub_rays is None else rays.sub_rays.count
    skip = None
    if skip_bits is not None:
        threads, unit = _threads_of(rays)
        if len(skip_bits) != math.ceil(threads / 8):
            raise ValueError(f"{name} has {len(skip_bits)} bytes of skip bits for {threads} {unit}")
        skip = torch.from_numpy(np.unpackbits(skip_bits, count=threads)).to(device)
    buffer = torch.zeros(size, dtype=torch.float64, device=device)
    batch_size = max(1, traced_batch_size // per_ray)

    def _batch(start, end, buf):
        trace(rays, start, end, buf, None if skip is None else skip[start * per_ray:end * per_ray])

    with torch.no_grad():
        _run_batches([(start, min(start + batch_size, total)) for start in range(0, total, batch_size)],
                     _batch, buffer, device, parallel=True, progress=progress)
    if device.type == "cuda":
        torch.cuda.synchronize()
    return buffer.cpu().numpy()


def _cell_count(grid) -> int:
    """The number of cells of an array or a tensor."""
    return int(grid.numel()) if isinstance(grid, torch.Tensor) else int(np.asarray(grid).size)


def _flat_occupancy(grid, device) -> torch.Tensor:
    """Flat contiguous uint8 copy of *grid* on *device*, 1 where occupied."""
    tensor = grid if isinstance(grid, torch.Tensor) else torch.from_numpy(np.asarray(grid))
    return (tensor.to(device).reshape(-1) != 0).to(torch.uint8).contiguous()


def _figures(empty: np.ndarray, start: np.ndarray, now: np.ndarray) -> dict:
    """The view kept now and at the start, and the points with a view and without one left, of per-point weights."""
    total = float(empty.sum())
    with_view = empty > 0.0
    return {
        "view_kept": float(now.sum()) / total if total > 0.0 else None,
        "view_kept_start": float(start.sum()) / total if total > 0.0 else None,
        "points_with_view": int(with_view.sum()),
        "points_without_view_left": int((with_view & (now <= NO_VIEW_TOLERANCE)).sum()),
    }


def view_summary(open_empty, open_start, open_now, point_z, region_names: Sequence[str], band_m: float = 6.0,
                 counted_from_m: float | None = None) -> dict:
    """The view kept, overall, per region and per height band, and by the points counted from a height.

    *open_empty*, *open_start* and *open_now* are (regions, points) open
    weights (:meth:`ViewMeasure.open_weight`) on an empty site, at the
    start and now. The view kept is the sum of a weight over the sum of the
    empty-site weight, None when that sum is 0. A point has a view when its
    empty-site weight is above 0, summed over the regions for the totals and
    the bands, and its region's for a region; it has no view left when it
    had one and its weight now is 0. The bands are *band_m* high, from the
    lowest test point (*point_z*) up to the highest; ``from_m`` and ``to_m``
    are heights above the lowest point. The last band is closed at the top: a
    point exactly at its upper edge stays in it, so a 12 m facade gives the
    bands 0 to 6 m and 6 to 12 m, not a third for its top row.

    With *counted_from_m* (the view_from_height threshold) ``counted`` gives
    the points at or above that height that have a view (``points``) and
    their open weight now over their empty-site weight (``view_kept``, None
    when no such point has a view). The heights are taken in float32, as
    preprocessing takes them for the height field it cuts, with no
    tolerance. Without it ``counted`` is None.
    """
    empty, start, now = (np.asarray(a, dtype=np.float64).reshape(len(region_names), -1)
                         for a in (open_empty, open_start, open_now))
    z = np.asarray(point_z, dtype=np.float64).reshape(-1)
    summary = _figures(empty.sum(axis=0), start.sum(axis=0), now.sum(axis=0))
    summary["counted"] = None
    if counted_from_m is not None:
        z32 = np.asarray(point_z, dtype=np.float32).reshape(-1)
        point_empty, point_now = empty.sum(axis=0), now.sum(axis=0)
        counted = (z32 - z32.min() >= np.float32(counted_from_m)) if len(z32) else np.zeros(0, dtype=bool)
        counted &= point_empty > 0.0
        total = float(point_empty[counted].sum())
        summary["counted"] = {"from_m": float(counted_from_m), "points": int(counted.sum()),
                              "view_kept": float(point_now[counted].sum()) / total if total > 0.0 else None}
    summary["regions"] = [{"name": str(name), **_figures(empty[i], start[i], now[i])}
                          for i, name in enumerate(region_names)]
    bands = []
    if len(z):
        height = z - z.min()
        # The last band is closed at the top: a point at its upper edge stays in it.
        bands_count = max(1, math.ceil(float(height.max()) / band_m))
        band_of_point = np.minimum(np.floor(height / band_m).astype(np.int64), bands_count - 1)
        point_totals = empty.sum(axis=0), start.sum(axis=0), now.sum(axis=0)
        for band in range(bands_count):
            mine = band_of_point == band
            bands.append({"from_m": band * float(band_m), "to_m": (band + 1) * float(band_m),
                          **_figures(*(total[mine] for total in point_totals))})
    summary["by_height"] = bands
    return summary
