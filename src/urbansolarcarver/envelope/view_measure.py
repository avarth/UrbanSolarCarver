"""Measure how much of their view the test points keep past a building.

A `ViewMeasure` is the data from which the view past any building can be
calculated, for one criterion of the view mode. It contains the test points, the
directions or samples to look at, and the sight lines that the surroundings
block. It therefore needs no mesh. The thresholding, which decides later which
voxels are carved, can use it for any set of voxels. `PerformanceMeasure` in
performance_measure.py does the same for the sun and sky.

Contents
--------
- `ViewMeasure.open_weight` measures the view past one building, and
  `ViewMeasure.open_by_cell` also gives it for each view cell.
- `ViewMeasure.open_curve` measures the view at many cutoffs at once.
- `view_summary` turns these results into the view kept by region and by height.
- `trace_in_batches` traces a set of rays and adds up the results.

Conventions
-----------
Lengths are in metres. Coordinates are in the local frame of preprocessing.py.
Shapes are given with P for test points, G for view regions, V for view cells
and res for voxels per axis.

Background
----------
The Background of carving.py explains view region, view cell, view target,
sample, sub-ray and skin. That of thresholding.py explains criterion, cutoff and
empty site.

A sight line is a sub-ray to a view cell, or a ray to a sample on a view target.
It is open if it lies in front of the test surface, and if neither the
surroundings nor an occupied voxel blocks it. Voxels of the skin do not count,
unless there is no mass behind them.

The building is the set of occupied voxels, for example those that are kept
after carving. The surroundings are the context, the terrain, the land in front
of a view region (see `ViewCells`) and the view targets. Existing buildings
belong to the context. With the setting `protect_hidden_views`, the context
blocks no sight line. If `context_blocks_rays` is off, neither the context nor
the terrain does.

With N sub-rays per cell, the open weight of a test point for a region is:

    open weight = sum over open sight lines of (point weight * cell weight / N)
    view kept   = open weight past the building / open weight on an empty site

The weight of a cell is its share of the solid angle of all cells. The weight of
a test point is 1, or less near an edge if the setting `edge_taper` is on. With
the setting `viewpoint` at "standing", the view is that of a person who stands
on the test surface. The weight is then 0 where the surface is too steep to
stand on.

If the criterion looks at targets, these take the place of the regions, and
their samples take the place of the cells. Each sample has the same weight, and
N is 1. What is said below of regions and cells then holds for targets and
samples.

Not all rays of a large run fit in memory. The cells are therefore divided into
parts, which are traced one after the other. A part has cells of one region
only, because the open weight is added up by region.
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

# A test point whose open weight is at most this has no view left.
NO_VIEW_TOLERANCE = 1e-12


@dataclass
class ViewMeasure:
    """Data from which the view past any building can be calculated.

    Exactly one of `cells` and `targets` must be given. Files written by earlier
    versions of the program lack some fields, which are then None.

    Attributes
    ----------
    cells : ViewCells or None
        Cells of the view regions.
    region_names : list of str
        Names of the view regions, or of the view targets.
    points, normals : (P, 3) arrays
        Points from which the sight lines start, and their normals: the test
        points or, for a standing person, the eyes above them. A normal of zero
        stands for a person, who can look in every direction.
    point_weights : (P,) array or None
        Weight of each test point, explained in the Background above. None means
        1.
    parts : list of tuple of int
        First cell of each part, and the cell after its last.
    skip_bits : list of (uint8 array or None)
        For each part, 1 for every sight line that is not traced, because it is
        blocked or because the test surface does not face it. Packed with
        `np.packbits`. None if there was nothing to test against.
    ray_length : float
        Length of all rays to view cells, from the setting `ray_length`. It has
        to reach across the grid, the context and the terrain, but not as far as
        the region. A ray to a sample has its own length.
    rays_per_patch : int
        Sub-rays per cell. At least 4 are used.
    origin : (3,) array
        Lower corner of the grid.
    extent : float
        Edge length of the grid.
    resolution : int
        Voxels per axis.
    skin_bits : uint8 array
        All solid mass before any criterion carves, not only the skin, packed
        with `np.packbits`: the maximum volume, with the context and the terrain
        if there are any. It shows whether there is mass behind a skin voxel.
    sub_rays_of_part : list of int or None
        Number of sight lines in each part, including those that are skipped.
        None in files of earlier versions.
    open_empty : (G, P) array or None
        Open weight on an empty site. None if it was not measured yet, and in
        files of earlier versions.
    open_empty_of_cell : (V,) array or None
        Open weight of each cell on an empty site, added over the test points.
        None if it was not measured yet, and in files of earlier versions.
    north_deg : float or None
        Direction of north in degrees, clockwise from the +Y axis. The azimuths
        of `cells` already include it. None in files of earlier versions.
    targets : TargetSamples or None
        Samples on the view targets.
    frame : (3,) array or None
        Position of the local frame in the model. Added to local coordinates, it
        gives those of the model. None without targets.

    Raises
    ------
    ValueError
        If both or neither of `cells` and `targets` are given.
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
        """Return the unpacked `skin_bits`, as a (res, res, res) uint8 array."""
        count = int(self.resolution) ** 3
        return np.unpackbits(self.skin_bits, count=count).reshape((int(self.resolution),) * 3)

    def save(self, path) -> None:
        """Write the measure to one compressed `.npz` file."""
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
        """Read a measure that `save` has written."""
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
        """Return the open weight of each region and test point past a building.

        Parameters
        ----------
        occupancy : (res, res, res) array or tensor
            The building, nonzero where occupied. All zeros stand for an empty
            site.
        skin_occupancy : (res, res, res) array or tensor, optional
            Solid mass that is used to find the skin, instead of `skin_bits`.
        device : torch.device or str, optional
            None means CUDA if it is available, and the CPU otherwise.
        progress : callable, optional
            Called with the finished share of the work, from 0 to 1. With None,
            each part reports its own progress to the active run, from 0 to 1.

        Returns
        -------
        (G, P) float64 array

        Raises
        ------
        ValueError
            If a grid has another number of voxels than that of the measure, or
            if the number of rays in a part differs from that of the carver.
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
        """Add sight line weights to the smallest bin of their blocking voxels.

        Gives the open weight for many cutoffs with one pass over the rays. The
        cutoffs are numbered from the lowest, from 0. The bin of a voxel is the
        number of the first cutoff that keeps it (see `bins_of` in
        view_curve.py).

        Parameters
        ----------
        bin_of_voxel : (res, res, res) int array or tensor
            Bin of each voxel, from 0. `bin_count` or more means an empty voxel.
        bin_count : int
            Number of bins: one for each cutoff, and one for the voxels that no
            cutoff keeps.
        skin_occupancy, device, progress
            As in `open_weight`.

        Returns
        -------
        histogram : (bin_count + 1,) float64 array
            Weight of the sight lines per smallest bin, added over all regions
            and test points. The last entry is for the sight lines that no voxel
            blocks.
        open_weight : (G, P) float64 array
            Open weight past all occupied voxels, as from `open_weight`.

        Raises
        ------
        ValueError
            As in `open_weight`.

        Notes
        -----
        A building of the voxels with a bin up to j blocks every sight line
        whose smallest bin is j or less. Its open weight is therefore the sum of
        the entries after j.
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
        """Return the open weight by test point and by view cell.

        Parameters
        ----------
        occupancy, skin_occupancy, device, progress
            As in `open_weight`.

        Returns
        -------
        open_weight : (G, P) float64 array
            As from `open_weight`.
        open_of_cell : (V,) float64 array
            Open weight of each cell, added up over the test points.

        Raises
        ------
        ValueError
            As in `open_weight`.
        """
        device = resolve_compute_device(device)
        require_dda_backend(device)
        self._check_cells(occupancy=occupancy, skin_occupancy=skin_occupancy)
        # With a single bin, an occupied voxel has bin 0. Bin 1 means an empty
        # one.
        bins = 1 - _flat_occupancy(occupancy, device).to(torch.int32)
        _, open_weight, by_cell = self._trace_min_bin(bins, 1, skin_occupancy, device, progress, by_cell=True)
        return open_weight, by_cell

    def _trace_min_bin(self, bins, bin_count: int, skin_occupancy, device, progress, by_cell: bool):
        """Trace all parts for `open_curve` and `open_by_cell`.

        Returns
        -------
        histogram : (bin_count + 1,) float64 array
        open_weight : (G, P) float64 array
        open_of_cell : (V,) float64 array or None
            None if `by_cell` is False.
        """
        bins = bins.to(device=device, dtype=torch.int32).reshape(-1).contiguous()
        skin = self._skin(skin_occupancy, device)
        num_points = len(self.points)
        # The rays of a part carry the number of their cell in the list of all
        # cells. Each part therefore needs entries for all of them.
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
        """Raise `ValueError` if a grid has a wrong number of voxels.

        Parameters
        ----------
        **grids
            Grids under the names that the error message gives them. None is
            skipped.
        """
        cells = int(self.resolution) ** 3
        for name, grid in grids.items():
            if grid is not None and _cell_count(grid) != cells:
                raise ValueError(
                    f"view measure: {name} has {_cell_count(grid)} cells, the measure's grid has {cells} "
                    f"({int(self.resolution)} per side)")

    def _skin(self, skin_occupancy, device) -> torch.Tensor:
        """Return the solid mass before the carving, as a flat tensor.

        It is `skin_occupancy` if that is given, and the stored mass otherwise.
        """
        return _flat_occupancy(self.skin_mass() if skin_occupancy is None else skin_occupancy, device)

    def _patch_count(self) -> int:
        """Return the number of view cells, or of samples."""
        return len(self.cells.weights) if self.cells is not None else len(self.targets.weights)

    def _group_of(self, part) -> int:
        """Return the number of the region or target that a part belongs to."""
        if self.cells is not None:
            return int(self.cells.region_of_cell[part[0]])
        return int(self.targets.target_of_sample[part[0]])

    def _rays_of_part(self, device, part):
        """Make the rays of a part, in the way the carver made them."""
        if self.cells is not None:
            return view_cell_ray_set(device, self.points, self.normals, self.cells, part, self.rays_per_patch,
                                     self.point_weights)
        return target_ray_set(device, self.points, self.normals, self.targets, part, self.point_weights)

    def _grid(self) -> tuple:
        """Return the lower corner, the edge length and the voxels per axis."""
        return tuple(float(v) for v in self.origin), float(self.extent), int(self.resolution)

    def _trace_parts(self, trace, size: int, device, progress):
        """Trace the parts one after the other.

        The rays of each part are made again, because the measure does not store
        them. `skip_bits` fits only if they are the same rays in the same order
        as those of the carver. The processor and the graphics card can round
        differently and so choose different rays. The number of rays is
        therefore compared, which cannot find all such cases.

        Parameters
        ----------
        trace : callable
            Called for each batch, as `trace_in_batches` describes.
        size : int
            Number of sums that `trace` writes.
        device : torch.device
        progress : callable or None
            As in `open_weight`.

        Yields
        ------
        part : tuple of int
        buffer : (size,) float64 array
            The sums of this part.

        Raises
        ------
        ValueError
            If a part has another number of sight lines than the carver made, or
            if its skip bits have the wrong length. Without `sub_rays_of_part`
            the number is not compared.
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
    """Return the number of rays or sub-rays, and the word for them.

    If the rays are divided, the sub-rays are counted. Those that are skipped
    count too.
    """
    if rays.sub_rays is None:
        return rays.origins.shape[0], "rays"
    return rays.origins.shape[0] * rays.sub_rays.count, "sub-rays"


def trace_in_batches(rays, skip_bits, trace, size: int, traced_batch_size: int, name: str, progress=None) -> np.ndarray:
    """Trace rays in batches and return the sums of the results.

    Parameters
    ----------
    rays : SkyPatchRaySet
    skip_bits : uint8 array or None
        1 for every ray that is not traced, or for every sub-ray if the rays are
        divided. Packed with `np.packbits`.
    trace : callable
        Called as `trace(rays, start, end, buffer, skip)` for the rays from
        `start` to before `end`. It must only add to `buffer`, because several
        threads can each fill a buffer of their own (see `_run_batches` in
        carving.py).
    size : int
        Length of the buffer.
    traced_batch_size : int
        Largest number of rays per batch, or of sub-rays if the rays are
        divided.
    name : str
        Start of the error message.
    progress : callable, optional
        As in `_run_batches`.

    Returns
    -------
    (size,) float64 array

    Raises
    ------
    ValueError
        If `skip_bits` has the wrong length for the rays.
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
    """Return the number of voxels of a grid."""
    return int(grid.numel()) if isinstance(grid, torch.Tensor) else int(np.asarray(grid).size)


def _flat_occupancy(grid, device) -> torch.Tensor:
    """Return a grid as a flat uint8 tensor, 1 where it is not zero."""
    tensor = grid if isinstance(grid, torch.Tensor) else torch.from_numpy(np.asarray(grid))
    return (tensor.to(device).reshape(-1) != 0).to(torch.uint8).contiguous()


def _figures(empty: np.ndarray, start: np.ndarray, now: np.ndarray) -> dict:
    """Return the view kept and the number of test points with a view.

    Parameters
    ----------
    empty, start, now : arrays of the same length
        Open weight of each test point on an empty site, before and after this
        criterion carves.
    """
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
    """Return the view kept in total, by region and by height.

    Parameters
    ----------
    open_empty, open_start, open_now : (G, P) arrays
        Open weights on an empty site, before and after carving.
    point_z : (P,) array
        Height of each test point in metres, in the local frame. Heights from
        another zero level could round differently, and `counted` could then
        contain other points.
    region_names : sequence of str
    band_m : float, default 6.0
        Height of the bands in metres.
    counted_from_m : float, optional
        Height of the rule `view_from_height`, in metres above the lowest test
        point. This rule carves the voxels that block the view from test points
        at or above this height. Voxels of the kept volume are never carved, so
        these points can still lose view.

    Returns
    -------
    dict
        With these keys:

        - `view_kept`, `view_kept_start`: after and before carving, as shares of
          the view on an empty site. None if there is no view on an empty site.
        - `points_with_view`: test points that have a view on an empty site.
        - `points_without_view_left`: those of them that have none after
          carving.
        - `regions`: the same four figures for each region, with its `name`.
        - `by_height`: the same four figures for each band, from `from_m` to
          `to_m` above the lowest test point.
        - `counted`: for the test points at or above `counted_from_m` that have
          a view on an empty site, their number (`points`) and the view that
          they keep (`view_kept`). None without `counted_from_m`.
    """
    empty, start, now = (np.asarray(a, dtype=np.float64).reshape(len(region_names), -1)
                         for a in (open_empty, open_start, open_now))
    z = np.asarray(point_z, dtype=np.float64).reshape(-1)
    summary = _figures(empty.sum(axis=0), start.sum(axis=0), now.sum(axis=0))
    summary["counted"] = None
    if counted_from_m is not None:
        # `carve_with_sky_patch_rays` rounds the local heights to float32
        # and then subtracts the lowest. The same steps here select the same
        # test points.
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
        # A test point at the upper edge of the last band belongs to it. A
        # facade of 12 m then has two bands of 6 m, and not a third one for its
        # top row.
        bands_count = max(1, math.ceil(float(height.max()) / band_m))
        band_of_point = np.minimum(np.floor(height / band_m).astype(np.int64), bands_count - 1)
        point_totals = empty.sum(axis=0), start.sum(axis=0), now.sum(axis=0)
        for band in range(bands_count):
            mine = band_of_point == band
            bands.append({"from_m": band * float(band_m), "to_m": (band + 1) * float(band_m),
                          **_figures(*(total[mine] for total in point_totals))})
    summary["by_height"] = bands
    return summary
