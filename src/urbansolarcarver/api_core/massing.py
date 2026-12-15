"""Massing stage: stacked floor plates from the carved envelope.

Reads the thresholding manifest, builds floor plates that follow the
maximum volume's footprint, which preprocessing saved as ``footprint.json``
(``urbansolarcarver.floor_plates``), and writes them
as ``plates.json`` (outlines in world coordinates) and ``plates.obj`` (one
closed prism per plate), and as ``plates.<format>`` too when
``final_mesh_format`` is not OBJ, with a manifest, diagnostics and the run
report.
"""
from __future__ import annotations

import functools
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Union

import numpy as np
import shapely
import shapely.affinity
from shapely.errors import GEOSException

from .. import floor_plates as mg
from ..errors import StageChainError
from ..io import float32_resolution, save_glb, save_mesh
from ..load_config import user_config
from ..pydantic_schemas import MassingManifest
from ..run_context import Issue, RunContext, report_issue, report_progress, stage_context
from ..stage_settings import MassingSettings, RunOptions
from ._reporting import write_run_report
from ._stage_io import begin_stage, commit_manifest, new_run_id, stored_path
from ._util import ThresholdedGrid, _resolve_cfg, ensure_diag, load_thresholded_grid, write_json

# Everything massing writes into its folder, besides manifest.json; every
# mesh format is listed so that a change of final_mesh_format leaves no
# plates of the earlier format behind.
_MASSING_OUTPUTS = (
    "plates.json", "plates.obj", "plates.ply", "plates.stl", "plates.glb", "outside.obj", "room.obj", "received.obj",
    "diagnostics/diagnostic.json",
)

# Share of occupied voxel columns allowed to lie more than one voxel outside
# the mesh footprint before the footprint is taken as not matching the voxel
# grid (another mesh, a shifted origin) and the voxel footprint is used.
FOOTPRINT_MISMATCH_SHARE = 0.05


@dataclass(frozen=True)
class MassingResult:
    """Immutable record returned by :func:`massing`; path-like to ``plates.json``.

    ``mesh_path`` is ``plates.obj``; ``export_mesh_path`` is the plates in
    ``final_mesh_format`` (``mesh_path`` itself for OBJ).
    """
    out_dir: Path
    plates_path: Path
    mesh_path: Path
    export_mesh_path: Path
    floor_areas: List[float]
    total_floor_area: float
    n_plates: int
    issues: tuple[Issue, ...] = ()

    def __fspath__(self) -> str:
        return str(self.plates_path)


def _read_footprint(pre):
    """The footprint polygons preprocessing saved (world xy); empty when it saved none.

    Raises StageChainError, naming preprocessing as the stage to re-run, when
    the file is missing or cannot be read as a footprint.
    """
    path = pre.resolve(pre.manifest.footprint_path)
    if not path.is_file():
        raise StageChainError(
            f"Footprint file not found: {path} (named by the preprocessing manifest). "
            f"Re-run preprocessing."
        )
    try:
        return mg.footprint_from_dict(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError, GEOSException) as exc:
        raise StageChainError(
            f"Footprint file {path} is damaged ({type(exc).__name__}: {exc}). "
            f"Re-run preprocessing."
        ) from exc


def _write_plates_mesh(named_prisms, path: Path, mesh_format: str) -> None:
    """Write the plates to *path* in *mesh_format*.

    OBJ and GLB keep one part per plate, named as in *named_prisms*; PLY and
    STL have no named parts, so the plates are one mesh.  No plates give an
    empty file of the format.  ``save_mesh`` and ``save_glb`` keep
    georeferenced coordinates in PLY and GLB and report their rounding in
    STL.
    """
    import trimesh
    if not named_prisms:
        if mesh_format == "obj":
            path.write_text("", encoding="utf-8")
        else:
            save_mesh(trimesh.Trimesh(), str(path))
    elif mesh_format == "glb":
        save_glb(named_prisms, str(path))
    elif mesh_format == "obj":
        scene = trimesh.Scene()
        for name, prism in named_prisms:
            scene.add_geometry(prism, geom_name=name)
        scene.export(str(path), file_type=mesh_format)
    else:
        save_mesh(trimesh.util.concatenate([prism for _name, prism in named_prisms]), str(path))


def _footprint(world_polygons, origin, columns, voxel_size):
    """Footprint polygons (local xy) and their source ("mesh" or "voxels").

    *world_polygons* is the plan projection of the maximum volume that
    preprocessing saved, in world xy.  It is used only when it matches the
    voxel grid: at most FOOTPRINT_MISMATCH_SHARE of the occupied columns may
    have their centre more than one voxel outside it.  Otherwise (or when
    preprocessing saved none) the voxel footprint is used, with a warning.
    """
    polygons = [shapely.affinity.translate(p, -origin[0], -origin[1]) for p in world_polygons]
    if not polygons:
        report_issue(
            "footprint_unreadable",
            "massing: the maximum volume's footprint could not be read; "
            "using the voxel footprint",
        )
        return mg.footprint_from_columns(columns, voxel_size), "voxels"
    centres = (np.argwhere(columns) + 0.5) * voxel_size
    grown = shapely.union_all(polygons).buffer(voxel_size)
    outside = 1.0 - shapely.contains_xy(grown, centres[:, 0], centres[:, 1]).mean()
    if outside > FOOTPRINT_MISMATCH_SHARE:
        report_issue(
            "footprint_mismatch",
            f"massing: the maximum volume's footprint does not match the voxel grid "
            f"({100 * outside:.0f}% of the occupied columns lie outside it); "
            f"using the voxel footprint",
        )
        return mg.footprint_from_columns(columns, voxel_size), "voxels"
    return polygons, "mesh"


def _straight_tolerance(polygons, origin, voxel_size):
    """How far (m) the vertices of a facade may lie off the line from its first to its last vertex for it to count as
    straight: 1 cm, or four float32 steps at the footprint's world coordinates when that is more (a mesh stored in
    float32 far from the origin rounds them by that much), and at most half a voxel, below what the carving
    resolves.  A real bend, such as 6 degrees over a few metres, stays a bend near the origin."""
    world = shapely.get_coordinates(polygons) + np.asarray(origin, dtype=np.float64)[:2]
    return min(0.5 * voxel_size, max(0.01, 4.0 * float32_resolution(world)))


def _warn_raised_parts(polygons, cells_ij, xy, occ, z0, origin_z, voxel_size):
    part = mg.part_of_points(shapely.points(xy), polygons)
    lowest = occ.argmax(axis=2)[cells_ij[:, 0], cells_ij[:, 1]]
    for k in range(len(polygons)):
        mine = part == k
        if not mine.any():
            continue
        base = origin_z + lowest[mine].min() * voxel_size
        if base > z0 + 1e-6:
            report_issue(
                "raised_part",
                f"massing: part {k} starts {base - z0:.2f} m above the lowest point; "
                f"floors count from the lowest point",
            )


def _ground_cells(chain, shape):
    """The cells of the grid below the terrain the preprocessing run used ((nx, ny, nz) bool), as preprocessing removed them from
    the maximum volume; None without a terrain.  A floor may reach into the ground (floor_plates.build_floors)."""
    terrain_path = chain.pre.manifest.terrain_path
    if terrain_path is None:
        return None
    import torch
    from ..context_geometry import below_ground_cells, ground_heights
    from ..io import load_mesh
    path = Path(terrain_path)
    if not path.is_absolute() and not path.is_file():
        path = chain.pre.folder / path
    terrain = load_mesh(str(path), fix_normals=False)
    origin = np.asarray(chain.origin, dtype=np.float64)
    resolution = shape[0]
    # The heights in the grid's own frame: the terrain shifted by the grid origin, so float32 keeps its precision far from zero.
    heights = ground_heights(np.asarray(terrain.vertices, dtype=np.float64) - origin, terrain.faces, np.zeros(3), chain.voxel_size,
                             resolution, torch.device("cpu"))
    return below_ground_cells(heights, np.zeros(3), chain.voxel_size, resolution)[:shape[0], :shape[1], :shape[2]]


def massing(threshold_manifest, cfg: Union[user_config, str, Path],
            out_dir: Union[str, Path]) -> MassingResult:
    """Fourth stage: floor plates that follow the footprint, from the carved envelope.

    Floors are ``ground_floor_height`` then ``floor_height`` tall, counted
    from the lowest point of the maximum volume.  The footprint (the plan
    projection of the maximum volume that preprocessing saved as
    ``footprint.json``, not the mesh named in *cfg*) is split into faces, one per
    facade, and each face into square modules of ``min_plate_dimension``, cut
    along its facade and in depth behind it.  A module is built on a floor when it stays in
    the maximum volume over the floor's full height, at most
    ``plate_tolerance`` of its volume lies outside the carved envelope, and
    (with ``plate_stacking: supported``) it is built on the floor below.
    See :mod:`urbansolarcarver.floor_plates`.

    Parameters
    ----------
    threshold_manifest : ThresholdingResult | str | Path
        Thresholding result, or a path to its folder or manifest.json.
    cfg : user_config | str | Path
        Validated config or path to config file.
    out_dir : str | Path
        Output directory for this stage; created if it does not exist.

    Returns
    -------
    MassingResult

    Persisted artifacts
    -------------------
    ``plates.json``
        One entry per plate: floor, z bottom and top, outline and holes in
        world coordinates, floor area, bay count and outside share; plus
        floor areas per floor and in total.
    ``plates.obj``
        One closed mesh per plate, named ``floor_<n>_plate_<m>``; written
        whatever the format chosen.
    ``plates.<format>``
        The same plates in ``final_mesh_format`` when it is not OBJ: one mesh
        for PLY and STL, one named part per plate for GLB.
    ``manifest.json``, ``diagnostics/diagnostic.json``, ``run_report.md``
        The report goes to the parent folder when *out_dir* is named
        ``massing``, otherwise into *out_dir*; it keeps an Export section
        when the run's exporting folder was built from the same
        thresholding run.  The outputs of an earlier run in *out_dir* are
        deleted first and the manifest is written last.

    Raises
    ------
    StageChainError
        If a manifest cannot be read, preprocessing was re-run after the
        thresholding run, or the mask, occupancy grid or footprint is missing
        or damaged (a ValueError; the message names the stage to re-run).
    ValueError
        If a massing size is smaller than the preprocessing run's voxel size.
    """
    with stage_context("massing") as context:
        conf = _resolve_cfg(cfg)
        earlier = _earlier_comparison(Path(out_dir))      # read before begin_stage clears the folder
        out_path = begin_stage(out_dir, _MASSING_OUTPUTS)
        chain = load_thresholded_grid(threshold_manifest)
        return _run_massing(
            MassingSettings.from_config(conf), RunOptions.from_config(conf),
            chain, out_path, context, earlier)


def _earlier_comparison(out_dir: Path):
    """(key, rows) of the five steps an earlier run in *out_dir* compared (development.by_allocation and the key of what they
    were built from), or None without one."""
    try:
        development = json.loads((out_dir / "plates.json").read_text(encoding="utf-8"))["development"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    key, rows = development.get("compared_key"), development.get("by_allocation")
    return (key, rows) if isinstance(key, str) and isinstance(rows, list) and len(rows) == len(ALLOCATION_STEPS) else None


def _comparison_key(settings: MassingSettings, thresholding_run_id: str) -> str:
    """What the five steps compared depend on: the carving (its thresholding run) and every massing setting but the step itself and
    the mesh format. Two runs with the same key give the same rows, so a run that changes only the step reuses them."""
    values = settings.model_dump(mode="json", exclude={"allocation", "final_mesh_format"})
    return json.dumps({"thresholding": thresholding_run_id, "settings": values}, sort_keys=True)


def prism_name(prefix, floor, plate, count):
    """The name of a module's prism in room.obj or outside.obj (unique within the file)."""
    return f"{prefix}_floor_{floor}_plate_{plate}_{count}"


def _under_height_limit(levels, z0, height_limit):
    """The floor levels whose top lies at or under *height_limit* over *z0* (all without a limit)."""
    if height_limit is None:
        return list(levels)
    return [(zb, zt) for zb, zt in levels if zt <= z0 + height_limit + 1e-6]


def _bay_depth(bay, column_depth, n_bays):
    """(B,) mean distance behind its facade of each bay's columns (m)."""
    counts = np.maximum(np.bincount(bay, minlength=n_bays), 1)
    return np.bincount(bay, weights=np.asarray(column_depth, dtype=np.float64), minlength=n_bays) / counts


MAX_REFILL_ROUNDS = 12         # batches of modules put back after trimming (each draws the plates again)


def _trimmed_to_the_rules(floors, settings, *, bay_area, bay_depth, relabel, drawn_area, uncapped, z0, footprint_area):
    """*floors* trimmed to the floor area ratio and site coverage of *settings* (unchanged when neither is set), and the
    figures of the ``development`` block of plates.json (design/develop-workspace.md).

    The trimming orders modules by their bay area (floor_plates.trim_bays); the floor area that counts is that of the plates
    as drawn (*drawn_area* of a list of floors), which the narrow-part pass and the drawing of plates make differ. So after
    trimming, modules are removed one by one while the drawn floor area exceeds the target, and then put back one by one, on
    top of the stacks kept (the lowest first) or as new stacks within the footprint target, while it stays at or under it.
    *relabel* gives the floors of a (F, B) mask of bays; *uncapped* the envelope's full fill on every floor level, without the
    height limit, which names the height limit as the binding limit when it keeps the envelope's upper floors out."""
    n_bays = len(bay_area)
    kept = np.array([f.kept_bays for f in floors], dtype=bool).reshape(len(floors), n_bays)
    plot = footprint_area if settings.plot_area is None else settings.plot_area      # no plot area: the maximum volume's footprint
    target = None if settings.floor_area_ratio is None else settings.floor_area_ratio * plot
    cap = None if settings.site_coverage is None else settings.site_coverage * plot
    capacity = float((kept * bay_area).sum())
    capacity_footprint = float(bay_area[kept.any(axis=0)].sum())
    binding = None
    if target is not None or cap is not None:
        footprint_target = mg.footprint_for_allocation(kept, bay_area, bay_depth, target, cap, settings.allocation,
                                                       settings.keep_side)
        footprint_only = mg.trim_bays(kept, bay_area, bay_depth, None, footprint_target, settings.keep_side)
        trimmed = mg.trim_bays(kept, bay_area, bay_depth, target, footprint_target, settings.keep_side)
        coverage_removed = cap is not None and float(bay_area[footprint_only.any(axis=0)].sum()) < capacity_footprint - 1e-9
        if target is not None and capacity < target - 1e-6:
            if coverage_removed and footprint_target <= cap + 1e-9 and capacity_footprint > cap + 1e-9:
                binding = "coverage"
            else:
                uncapped_floors = uncapped() if settings.height_limit is not None else []
                uncapped_capacity = sum(float(bay_area[f.kept_bays].sum()) for f in uncapped_floors)
                binding = "height_limit" if uncapped_capacity >= target - 1e-6 else "envelope"
        elif target is not None:
            binding = "coverage" if float((footprint_only * bay_area).sum()) < target - 1e-6 else "far"
        elif cap is not None and capacity_footprint > cap + 1e-9:
            binding = "coverage"
        trimmed, removed = mg.trim_with_order(kept, bay_area, bay_depth, target, footprint_target, settings.keep_side)
        floors = relabel(trimmed)
        if target is not None:
            floors = _to_the_drawn_target(trimmed, removed, floors, target, np.inf if cap is None else cap, bay_area, bay_depth,
                                          settings.keep_side, relabel, drawn_area)
    if binding is None and settings.height_limit is not None:
        # No FAR, and no coverage cap that trims: the height limit is the limit when the envelope holds floors above it,
        # that is when the full fill on every floor level holds more than the fill under the limit.
        uncapped_capacity = sum(float(bay_area[f.kept_bays].sum()) for f in uncapped())
        if uncapped_capacity > capacity + 1e-6:
            binding = "height_limit"
    built = [f for f in floors if f.kept_bays.any()]
    reached = np.array([f.kept_bays for f in floors], dtype=bool).reshape(len(floors), n_bays)
    development = {
        "plot_area": plot, "max_volume_footprint_m2": footprint_area,
        "floor_area_target": target, "footprint_cap": cap,
        "capacity_m2": capacity, "capacity_footprint_m2": capacity_footprint,
        "capacity_storeys": int(kept.any(axis=1).sum()),
        "footprint_m2": float(bay_area[reached.any(axis=0)].sum()), "storeys": len(built),
        "height_m": float(max(f.zt for f in built) - z0) if built else 0.0,
        "module_m": settings.min_plate_dimension, "binding": binding,
    }
    return floors, development


# The five steps of height or spread (app/src/settings_form/widgets/ShapeSteps.tsx), from the tallest to the lowest
ALLOCATION_STEPS = (0.0, 0.25, 0.5, 0.75, 1.0)


def _short_of(group):
    """What *group* (a plot or a site) misses of its FAR (m2, never negative); None without a FAR."""
    target = group["floor_area_target"]
    return None if target is None else max(0.0, float(target) - float(group["floor_area_m2"]))


def _step_figures(step, development, module_area):
    """One row of development.by_allocation: what the rules build at *step* of height or spread and what it misses. With rules per
    site, a site within *module_area* of its FAR misses nothing (trimming lands on whole modules, as the app reads it)."""
    groups = development["sites"] or [development]
    shorts = [short for short in (_short_of(group) for group in groups) if short is not None]
    if development["sites"]:
        shorts = [0.0 if short <= module_area else short for short in shorts]
    cut = development["envelope_cut"]
    return {"allocation": step, "floor_area_m2": development["floor_area_m2"], "footprint_m2": development["footprint_m2"],
            "storeys": development["storeys"], "height_m": development["height_m"],
            "short_m2": float(sum(shorts)) if shorts else None, "cut_m2": 0.0 if cut is None else cut["floor_area_m2"],
            "empty_sites": development.get("empty_sites")}


# The figures of each site in development.sites (rules per site)
_SITE_FIGURES = ("plot_area", "floor_area_target", "footprint_cap", "capacity_m2", "capacity_footprint_m2", "capacity_storeys",
                 "footprint_m2", "storeys", "height_m",
                 "binding", "floor_area_m2", "room_floor_area_m2", "envelope_cut", "within_rules")


def _bays_by_site(sites, origin, xy, bay, n_bays):
    """(B,) index of the drawn site each bay lies in (by its columns' centre; a bay in none goes to the nearest site), and each
    site's plot area (its outline minus its holes, m2). *xy* are the columns' centres in local coordinates."""
    shift = np.asarray(origin[:2], dtype=np.float64)
    polygons = [shapely.Polygon(np.asarray(site.outline, dtype=np.float64)[:, :2] - shift,
                                [np.asarray(hole, dtype=np.float64)[:, :2] - shift for hole in site.holes]) for site in sites]
    counts = np.maximum(np.bincount(bay, minlength=n_bays), 1)
    centres = np.stack([np.bincount(bay, weights=xy[:, k], minlength=n_bays) / counts for k in range(2)], axis=1)
    points = shapely.points(centres)
    distance = np.stack([shapely.distance(polygon, points) for polygon in polygons], axis=1)
    return np.argmin(distance, axis=1), [float(polygon.area) for polygon in polygons]


def _summed_development(per_site, settings, footprint_area, z0, floors, bay_area, reached):
    """The development block of all sites from each site's figures (rules per site): areas and capacities added up, a target
    or cap only when every site has one, the binding limit when every site names the same."""
    def total(key):
        values = [site[key] for site in per_site]
        return None if any(value is None for value in values) else float(sum(values))
    cuts = [site["envelope_cut"] for site in per_site if site["envelope_cut"] is not None]
    bindings = {site["binding"] for site in per_site}
    built = [f for f in floors if f.kept_bays.any()]
    return {
        "plot_area": total("plot_area"), "max_volume_footprint_m2": footprint_area,
        "floor_area_target": total("floor_area_target"), "footprint_cap": total("footprint_cap"),
        "capacity_m2": total("capacity_m2"), "capacity_footprint_m2": total("capacity_footprint_m2"),
        "capacity_storeys": max(site["capacity_storeys"] for site in per_site),
        "footprint_m2": float(bay_area[reached.any(axis=0)].sum()), "storeys": len(built),
        "height_m": float(max(f.zt for f in built) - z0) if built else 0.0,
        "module_m": settings.min_plate_dimension, "binding": bindings.pop() if len(bindings) == 1 else None,
        "floor_area_m2": float(sum(site["floor_area_m2"] for site in per_site)),
        "room_floor_area_m2": float(sum(site["room_floor_area_m2"] for site in per_site)),
        "envelope_cut": None if not cuts else {"floor_area_m2": float(sum(c["floor_area_m2"] for c in cuts)),
                                               "still_short_m2": float(sum(c["still_short_m2"] for c in cuts))},
    }


def _to_the_drawn_target(trimmed, removed, floors, target, footprint_cap, bay_area, bay_depth, keep_side, relabel, drawn_area):
    """The floors of *trimmed* brought to the floor area *target* as drawn (*drawn_area*): modules removed (the top of the
    tallest stack) while above it; then the modules trimming *removed* put back in the reverse order, in batches sized to what
    is missing, while the drawn floor area stays at or under it (the last module of a batch that goes over is taken out again;
    a module that goes over by itself is skipped and the ones after it are still tried).
    A module put back that the narrow-part pass drops is kept in the mask: a later one beside it may make the part wide enough.
    A module that would start a stack is put back only while the footprint stays within *footprint_cap* (the coverage cap holds,
    also when FAR cannot be reached; the allocation's footprint is a preference the narrow-part pass may have to give way on)."""
    mask = trimmed.copy()
    area = drawn_area(floors)
    while area > target + 1e-6 and mask.any():
        mask = mg.trim_bays(mask, bay_area, bay_depth, float((mask * bay_area).sum()) - 1e-6, None, keep_side)
        floors = relabel(mask)
        area = drawn_area(floors)
    to_put_back = [cell for cell in reversed(removed) if not mask[cell]]
    smallest = float(np.min(bay_area[bay_area > 0])) if np.any(bay_area > 0) else 0.0
    for _ in range(MAX_REFILL_ROUNDS):
        missing = target - area
        if not to_put_back or missing < 0.5 * smallest:
            break
        batch, estimate = [], 0.0
        stacks = mask.any(axis=0)
        footprint = float(bay_area[stacks].sum())
        while to_put_back and (not batch or estimate + bay_area[to_put_back[0][1]] <= missing):
            cell = to_put_back.pop(0)
            if not stacks[cell[1]]:
                if footprint + bay_area[cell[1]] > footprint_cap + 1e-9:
                    continue                                  # a new stack would break the coverage cap
                stacks = stacks.copy()
                stacks[cell[1]] = True
                footprint += bay_area[cell[1]]
            batch.append(cell)
            estimate += bay_area[cell[1]]
        candidate = mask.copy()
        for cell in batch:
            candidate[cell] = True
        tried = list(batch)
        candidate_floors = relabel(candidate)
        candidate_area = drawn_area(candidate_floors)
        while candidate_area > target + 1e-6 and batch:
            candidate[batch.pop()] = False
            candidate_floors = relabel(candidate)
            candidate_area = drawn_area(candidate_floors)
        if not batch:
            # Even the first module of the batch draws more than the target: it is left out for good (the area only grows),
            # and the others are tried again, since a smaller one may still fit.
            to_put_back = tried[1:] + to_put_back
            continue
        mask, floors, area = candidate, candidate_floors, candidate_area
    return floors


def _run_massing(settings: MassingSettings, options: RunOptions, upstream: ThresholdedGrid,
                 out_path: Path, context: RunContext, earlier=None) -> MassingResult:
    """The computation of :func:`massing`, from its own settings only.

    *upstream* is the loaded thresholding chain (manifests, mask, occupancy
    grid).  *out_path* is the stage folder, already cleared by
    :func:`begin_stage`.  *earlier* is the (key, rows) of the five steps the
    run before compared (:func:`_earlier_comparison`), reused when only the
    step changed since.
    """
    t0_wall, t0_cpu = time.perf_counter(), time.process_time()
    chain = upstream
    vs, origin = chain.voxel_size, chain.origin
    for name in ("min_plate_dimension", "ground_floor_height", "floor_height"):
        if getattr(settings, name) < vs - 1e-9:
            raise ValueError(f"{name} ({getattr(settings, name):g} m) is smaller than the voxel "
                             f"size of the preprocessing run ({vs:g} m)")

    occ = chain.occupancy.astype(bool)
    kept = occ & chain.mask.astype(bool)
    columns = occ.any(axis=2)
    cells_ij = np.argwhere(columns)
    xy = (cells_ij + 0.5) * vs
    polygons, footprint_source = _footprint(_read_footprint(chain.pre), origin, columns, vs)
    facades, corners = mg.split_facades(polygons, straight_tolerance=_straight_tolerance(polygons, origin, vs))
    # A facade shorter than two bays (a chamfer, a small step) would get a
    # face of at most one bay; its columns go to the neighbouring facades.
    faces = mg.assign_faces(xy, facades, corners, polygons, vs,
                            min_facade_length=2.0 * settings.min_plate_dimension)
    bay, bay_face = mg.cut_bays(faces, facades, polygons, settings.min_plate_dimension, vs)
    bay_shapes = mg.bay_polygons(xy, faces, bay, bay_face, facades, polygons,
                                 settings.min_plate_dimension, vs)
    footprint = shapely.union_all(polygons)
    # A column along a facade not aligned with the grid counts by its share inside the footprint.
    column_share = mg.column_shares_inside(cells_ij, vs, footprint)
    bay_columns = mg.bay_column_counts(bay, len(bay_face), column_share)

    layers = np.flatnonzero(occ.any(axis=(0, 1)))
    lowest_layer_bottom = origin[2] + layers.min() * vs
    ground = _ground_cells(chain, occ.shape)
    if ground is None:      # with a terrain a part starts higher where the ground does, which the floors follow
        _warn_raised_parts(polygons, cells_ij, xy, occ, lowest_layer_bottom, origin[2], vs)
    # Floors stand between the maximum volume's lowest and highest points,
    # which the occupied voxel layers can overrun by up to one voxel at each
    # end.
    z0, z_top = chain.pre.manifest.max_volume_lowest_z, chain.pre.manifest.max_volume_highest_z
    all_levels = mg.floor_levels(z0, z_top, settings.ground_floor_height, settings.floor_height)
    levels = _under_height_limit(all_levels, z0, settings.height_limit)
    counted_layers = mg.layers_centred_within(origin[2], vs, occ.shape[2], z0, z_top)

    def floors_on(floor_levels):
        return mg.build_floors(cells_ij, bay, occ, kept, origin[2], vs, floor_levels,
                               settings.plate_tolerance, settings.plate_stacking, settings.min_plate_dimension,
                               counted_layers=counted_layers, column_share=column_share, ground=ground)
    floors = floors_on(levels)
    full_fill = floors

    def relabel_on(base):
        def relabel(kept_bays):
            # Only a floor trimming changed has its narrow parts dropped again: the base floors keep their plates. With
            # supported stacking a module the narrow-part pass leaves on nothing is dropped as well (floor_plates.with_kept_bays).
            return mg.with_kept_bays(base, kept_bays, cells_ij, bay, occ.shape[:2],
                                     max(1, int(round(settings.min_plate_dimension / vs))), column_share, bay_columns,
                                     stacking=settings.plate_stacking)
        return relabel

    def polygons_of(floor):
        """(plate number, polygon) of each plate drawn on *floor*, in local coordinates."""
        return [(p, poly) for p in range(int(floor.plate.max()) + 1)
                for poly in mg.plate_polygons(cells_ij, floor.plate == p, floor.plate != p, vs, footprint,
                                              min_dimension=settings.min_plate_dimension, bay=bay, bay_shapes=bay_shapes)]

    def drawn_area(some_floors):
        return sum(float(poly.area) for floor in some_floors for _p, poly in polygons_of(floor))

    bay_area, bay_depth = bay_columns * vs ** 2, _bay_depth(bay, faces.d, len(bay_face))
    n_bays = len(bay_area)

    def mask_of(some_floors):
        return np.array([f.kept_bays for f in some_floors], dtype=bool).reshape(len(some_floors), n_bays)

    def site_fill_on(floor_levels):
        """The full fill of the maximum volume (the site without the carving) on *floor_levels*."""
        return mg.build_floors(cells_ij, bay, occ, occ, origin[2], vs, floor_levels,
                               settings.plate_tolerance, settings.plate_stacking, settings.min_plate_dimension,
                               counted_layers=counted_layers, column_share=column_share, ground=ground)

    def drawn_modules(base, mask, prefix):
        """The meshes and drawn floor area of the modules of *mask* on the floors of *base*."""
        meshes_of, area_of = [], 0.0
        for n, floor in enumerate(mg.floors_of_mask(base, mask, cells_ij, bay, occ.shape[:2])):
            for p, poly in polygons_of(floor):
                prism = mg.prism_mesh(poly, floor.zb, floor.zt)
                prism.apply_translation([origin[0], origin[1], 0.0])
                meshes_of.append((prism_name(prefix, n, p, len(meshes_of)), prism))
                area_of += float(poly.area)
        return meshes_of, area_of

    smallest = float(np.min(bay_area[bay_area > 0])) if np.any(bay_area > 0) else 0.0       # as in _to_the_drawn_target

    def areas_per_floor(base, mask):
        """The drawn floor area of the modules of *mask* on each floor of *base* (m2)."""
        return [sum(float(poly.area) for _p, poly in polygons_of(floor)) if floor.kept_bays.any() else 0.0
                for floor in mg.floors_of_mask(base, mask, cells_ij, bay, occ.shape[:2])]

    def within_rules(base, inside, floor_area):
        """The figures of what the envelope holds within the rules: the form and the extra it could still take (*inside*)."""
        rows = np.flatnonzero(inside.any(axis=1))
        return {"floor_area_m2": floor_area, "footprint_m2": float(bay_area[inside.any(axis=0)].sum()), "storeys": int(rows.size),
                "height_m": float(max(base[n].zt for n in rows) - z0) if rows.size else 0.0}

    def developed(group_full, group_settings, uncapped, site_kept, site_base, footprint_area, with_room=True):
        """One plot (all sites, or one site) trimmed to *group_settings*: its floors, its development figures, the room it leaves
        and the modules the envelope cuts from it ((F, B) masks). *group_full* is the envelope's full fill on the plot, *site_kept*
        the maximum volume's on it, on the floors of *site_base*.

        What the rules leave around the form (design/develop-workspace.md): the room, the envelope's modules the form could still
        take within coverage and the height limit if FAR allowed it (room.obj); and the cut, the floors the form would need beyond
        the envelope to reach FAR, still within coverage, the height limit and the maximum volume (outside.obj)."""
        group_floors, development = _trimmed_to_the_rules(
            group_full, group_settings, bay_area=bay_area, bay_depth=bay_depth, relabel=relabel_on(group_full),
            drawn_area=drawn_area, uncapped=uncapped, z0=z0, footprint_area=footprint_area)
        target, cap = development["floor_area_target"], development["footprint_cap"]
        reached, envelope_kept = mask_of(group_floors), mask_of(group_full)
        room = np.zeros_like(reached)
        cut = np.zeros_like(reached)
        development["room_floor_area_m2"] = 0.0
        development["envelope_cut"] = None
        if with_room and (target is not None or cap is not None):
            room = mg.grow_bays(reached, envelope_kept, bay_area, bay_depth, None, cap, settings.keep_side) & ~reached
            development["room_floor_area_m2"] = drawn_modules(group_full, room, "room")[1]
        reached_area = drawn_area(group_floors)
        development["floor_area_m2"] = reached_area
        # An extra module too small to draw a plate adds no floor area, and no footprint either
        inside = reached | room if development["room_floor_area_m2"] > 0.0 else reached
        development["within_rules"] = within_rules(group_full, inside, reached_area + development["room_floor_area_m2"])
        if target is not None and reached_area < target - 0.5 * smallest:
            grown = mg.grow_bays(reached, site_kept, bay_area, bay_depth, float((reached * bay_area).sum()) + target - reached_area,
                                 cap, settings.keep_side)
            added = grown & ~reached
            cut_area = drawn_modules(site_base, added & ~envelope_kept, "outside")[1]
            added_inside = drawn_modules(site_base, added & envelope_kept, "inside")[1]
            if cut_area > 0.0:
                cut = added & ~envelope_kept
            still_short = max(0.0, target - reached_area - cut_area - added_inside)
            # With nothing cut it is still written when something other than FAR stops the form (the maximum volume, the
            # coverage cap or the height limit holds no more) and more than a module is missing: all of that is still short,
            # and a reader must not take it for cut. A form FAR trimmed landed on whole bays under its target and misses nothing.
            stopped_short = development["binding"] != "far" and still_short > settings.min_plate_dimension ** 2
            if cut_area > 0.0 or stopped_short:
                development["envelope_cut"] = {"floor_area_m2": cut_area, "still_short_m2": still_short}
        return group_floors, development, room, cut

    sites = settings.development_sites if settings.rules_per_site else None
    if sites:
        # Each drawn site trimmed to its own rules on its own area; the floors stand on every level, each site's height limit
        # leaves its own upper floors empty.
        base, site_base = floors_on(all_levels), site_fill_on(all_levels)
        envelope_all, max_volume_all = mask_of(base), mask_of(site_base)
        site_of_bay, site_areas = _bays_by_site(sites, origin, xy, bay, n_bays)
        relabel_all = relabel_on(base)
    else:
        base, site_base = full_fill, site_fill_on(levels)
    # With one set of rules over two drawn sites or more, which site each bay lies in, to name the sites the form leaves empty
    drawn_sites = settings.development_sites or []
    pooled = not sites and len(drawn_sites) > 1
    if pooled:
        pooled_site_of_bay = _bays_by_site(drawn_sites, origin, xy, bay, n_bays)[0]
        envelope_bays = mask_of(full_fill).any(axis=0)

    def empty_sites_of(plan_floors):
        """With the rules over all drawn sites as one plot, the sites where the form keeps no floor although the envelope holds
        some (the other sites took up the coverage or FAR first); None with rules per site or fewer than two sites."""
        if not pooled:
            return None
        kept = mask_of(plan_floors).any(axis=0)
        return [site.name for index, site in enumerate(drawn_sites)
                if envelope_bays[pooled_site_of_bay == index].any() and not kept[pooled_site_of_bay == index].any()]

    @functools.cache
    def uncapped_fill(site_index=None):
        """The envelope's full fill on every floor level, without the height limit: on all sites (*site_index* None) or on
        drawn site *site_index* (rules per site). Kept once built, as each step of height or spread compared asks for it."""
        if site_index is None:
            return floors_on(all_levels)
        return relabel_all(envelope_all & (site_of_bay == site_index)[None, :])

    def planned(plan_settings, with_room=True):
        """The massing of *plan_settings*: its floors, its development figures, the extra and cut masks ((F, B)) and, with rules
        per site, what the transfer needs of each site (its form, extra and envelope masks, its coverage cap, whether it receives)."""
        if not sites:
            plan_floors, development, room, cut = developed(full_fill, plan_settings, uncapped_fill,
                                                            mask_of(site_base), site_base, float(footprint.area), with_room)
            development["sites"] = None
            development["empty_sites"] = empty_sites_of(plan_floors)
            return plan_floors, development, room, cut, []
        reached, room, cut = np.zeros_like(envelope_all), np.zeros_like(envelope_all), np.zeros_like(envelope_all)
        per_site, site_runs, floors_of_sites = [], [], []
        for index, site in enumerate(sites):
            rules = (plan_settings.site_rules or {}).get(site.name)
            values = ({"floor_area_ratio": plan_settings.floor_area_ratio, "site_coverage": plan_settings.site_coverage,
                       "height_limit": plan_settings.height_limit} if rules is None
                      else rules.model_dump(include={"floor_area_ratio", "site_coverage", "height_limit"}))
            in_site = site_of_bay == index
            limit = values["height_limit"]
            under = np.array([limit is None or f.zt <= z0 + limit + 1e-6 for f in base])
            plot = under[:, None] & in_site[None, :]
            group_full = relabel_all(envelope_all & plot)
            group_settings = plan_settings.model_copy(update={**values, "plot_area": site_areas[index]})
            group_floors, site_development, site_room, site_cut = developed(
                group_full, group_settings, functools.partial(uncapped_fill, index),
                max_volume_all & plot, site_base, site_areas[index], with_room)
            site_reached = mask_of(group_floors)
            floors_of_sites.append(group_floors)
            reached |= site_reached
            room |= site_room
            cut |= site_cut
            per_site.append({"name": site.name, **{key: site_development[key] for key in _SITE_FIGURES}})
            site_runs.append({"reached": site_reached, "room": site_room, "envelope": mask_of(group_full),
                              "cap": site_development["footprint_cap"], "receives": rules is None or rules.receives})
        # Each site's plates as it has them alone: the sites' figures are measured on them. Labelling the sites' bays together
        # would join plates across the line between two sites (drawing pieces a site alone leaves out as too narrow), and a
        # second narrow-part pass would drop modules a site's own pass kept.
        plan_floors = mg.floors_side_by_side(base, floors_of_sites)
        development = _summed_development(per_site, plan_settings, float(footprint.area), z0, plan_floors, bay_area, reached)
        development["within_rules"] = within_rules(base, reached | room,
                                                   float(sum(site["within_rules"]["floor_area_m2"] for site in per_site)))
        development["sites"] = per_site
        development["empty_sites"] = None
        return plan_floors, development, room, cut, site_runs

    floors, development, room, cut, site_runs = planned(settings)

    # Progress (the run's bar): the form, each other step of height or spread compared, the transfer, the files
    compared = any(group["floor_area_target"] is not None or group["footprint_cap"] is not None
                   for group in development["sites"] or [development])
    # The five steps an earlier run compared with the same carving and settings but the step: only the step built is new
    compared_key = _comparison_key(settings, chain.thr.manifest.run_id)
    reused = earlier[1] if compared and earlier is not None and earlier[0] == compared_key else None
    other_steps = sum(abs(step - settings.allocation) >= 1e-9 for step in ALLOCATION_STEPS) if compared and reused is None else 0
    total_parts = 2 + other_steps + (1 if sites and settings.transfer_shortfall else 0)
    done_parts = 0

    def part_done():
        nonlocal done_parts
        done_parts += 1
        report_progress(done_parts, total_parts)
        context.raise_if_cancelled()

    part_done()

    # The same rules with each of the five steps of height or spread: what each builds and what it misses
    development["by_allocation"] = None
    development["compared_key"] = None
    if compared:
        by_allocation = []
        for index, step in enumerate(ALLOCATION_STEPS):
            if abs(step - settings.allocation) < 1e-9:
                by_allocation.append(_step_figures(step, development, settings.min_plate_dimension ** 2))
            elif reused is not None:
                by_allocation.append(reused[index])
            else:
                step_development = planned(settings.model_copy(update={"allocation": step}), with_room=False)[1]
                part_done()
                by_allocation.append(_step_figures(step, step_development, settings.min_plate_dimension ** 2))
        development["by_allocation"] = by_allocation
        development["compared_key"] = compared_key

    # Rules per site: what the sites short of FAR miss, moved onto the extra of the sites that receive (the most extra first)
    received = np.zeros_like(room)
    development["transfer"] = None
    if sites and settings.transfer_shortfall:
        per_site = development["sites"]
        # Trimming lands on whole modules, so a site within one module's floor area of its FAR reaches it (as the app reads it)
        module_area = settings.min_plate_dimension ** 2
        short_of = [_short_of(site) for site in per_site]
        short_of = [0.0 if short is None or short <= module_area else short for short in short_of]
        remaining = total_short = float(sum(short_of))
        for site in per_site:
            site["received_m2"] = 0.0
        receivers = sorted((i for i, run in enumerate(site_runs)
                            if run["receives"] and short_of[i] == 0.0 and per_site[i]["room_floor_area_m2"] > 0.0),
                           key=lambda i: -per_site[i]["room_floor_area_m2"])
        for i in receivers:
            if remaining < 0.5 * smallest:
                break
            run = site_runs[i]
            give = min(remaining, per_site[i]["room_floor_area_m2"])
            grown = mg.grow_bays(run["reached"], run["envelope"], bay_area, bay_depth,
                                 float((run["reached"] * bay_area).sum()) + give, run["cap"], settings.keep_side) & ~run["reached"]
            area = drawn_modules(base, grown, "received")[1]
            received |= grown
            per_site[i]["received_m2"] = area
            per_site[i]["room_floor_area_m2"] = drawn_modules(base, run["room"] & ~grown, "room")[1]
            remaining = max(0.0, remaining - area)
        room &= ~received
        development["room_floor_area_m2"] = float(sum(site["room_floor_area_m2"] for site in per_site))
        received_total = float(sum(site["received_m2"] for site in per_site))
        development["transfer"] = {"short_m2": total_short, "received_m2": received_total,
                                   "still_short_m2": max(0.0, total_short - received_total)}
        part_done()

    room_meshes = drawn_modules(base, room, "room")[0] if room.any() else []
    outside_meshes = drawn_modules(site_base, cut, "outside")[0] if cut.any() else []
    received_meshes = drawn_modules(base, received, "received")[0] if received.any() else []

    plates, meshes, floor_areas = [], [], []
    for n, floor in enumerate(floors):
        area_this_floor, count_this_floor = 0.0, 0
        for p in range(int(floor.plate.max()) + 1):
            in_plate = floor.plate == p
            bays_in = np.unique(bay[in_plate])
            outside = float((floor.outside_share[bays_in] * bay_columns[bays_in]).sum()
                            / bay_columns[bays_in].sum())
            for poly in mg.plate_polygons(cells_ij, in_plate, ~in_plate, vs, footprint,
                                          min_dimension=settings.min_plate_dimension,
                                          bay=bay, bay_shapes=bay_shapes):
                world = shapely.affinity.translate(poly, origin[0], origin[1])
                plates.append({
                    "floor": n, "plate": count_this_floor,
                    "z_bottom": floor.zb, "z_top": floor.zt, "area_m2": float(poly.area),
                    "bays": int(len(bays_in)), "outside_share": round(outside, 4),
                    "outline": np.asarray(world.exterior.coords).tolist(),
                    "holes": [np.asarray(r.coords).tolist() for r in world.interiors],
                })
                prism = mg.prism_mesh(poly, floor.zb, floor.zt)
                prism.apply_translation([origin[0], origin[1], 0.0])
                meshes.append((f"floor_{n}_plate_{count_this_floor}", prism))
                area_this_floor += float(poly.area)
                count_this_floor += 1
        floor_areas.append(area_this_floor)
    total = float(sum(floor_areas))
    # Each storey's floor area: the form's, the extra the envelope still holds within the rules, the floors the envelope cuts and,
    # with a transfer, the floors received; storeys with none of them are left out
    extra_per_floor = areas_per_floor(base, room) if room.any() else [0.0] * len(floors)
    cut_per_floor = areas_per_floor(site_base, cut) if cut.any() else [0.0] * len(floors)
    received_per_floor = areas_per_floor(base, received) if received.any() else [0.0] * len(floors)
    development["per_storey"] = [
        {"storey": n, "bottom_m": float(floor.zb - z0), "top_m": float(floor.zt - z0), "floor_m2": floor_areas[n],
         "extra_m2": extra_per_floor[n], "cut_m2": cut_per_floor[n], "received_m2": received_per_floor[n]}
        for n, floor in enumerate(floors)
        if floor_areas[n] + extra_per_floor[n] + cut_per_floor[n] + received_per_floor[n] > 0.0]

    # The meshes first: plates.json, which clients read for the results, then
    # appears only once the meshes beside it were written.
    mesh_path = out_path / "plates.obj"
    _write_plates_mesh(meshes, mesh_path, "obj")
    if outside_meshes:
        _write_plates_mesh(outside_meshes, out_path / "outside.obj", "obj")
    if room_meshes:
        _write_plates_mesh(room_meshes, out_path / "room.obj", "obj")
    if received_meshes:
        _write_plates_mesh(received_meshes, out_path / "received.obj", "obj")
    export_mesh_path = out_path / f"plates.{settings.final_mesh_format}"
    if export_mesh_path != mesh_path:
        _write_plates_mesh(meshes, export_mesh_path, settings.final_mesh_format)
    if not meshes:
        report_issue(
            "no_plates_fit",
            "massing: no floor plates fit the envelope with these settings",
        )
    plates_path = out_path / "plates.json"
    development["build_seconds"] = float(time.perf_counter() - t0_wall)      # the app warns when a build was slow
    plates_path.write_text(json.dumps({"plates": plates, "floor_area_m2_per_floor": floor_areas,
                                       "total_floor_area_m2": total, "development": development}, indent=1),
                           encoding="utf-8")

    plate_volume = sum(q["area_m2"] * (q["z_top"] - q["z_bottom"]) for q in plates)
    inside = sum(q["area_m2"] * (q["z_top"] - q["z_bottom"]) * (1.0 - q["outside_share"]) for q in plates)
    envelope = float(kept.sum()) * vs ** 3
    write_json(ensure_diag(out_path), "diagnostic.json", {
        # With rules per site the floors stand on every level (each site's own limit leaves its upper floors empty), whatever
        # height limit of the whole plot is still stored
        "floors": len(all_levels if sites else levels), "floors_built": int(sum(a > 0 for a in floor_areas)),
        "plates": len(plates), "floor_area_m2_per_floor": floor_areas,
        "total_floor_area_m2": total, "envelope_volume_m3": envelope,
        "envelope_share_in_plates": inside / envelope if envelope > 0 else None,
        "volume_outside_envelope_m3": plate_volume - inside,
        "footprint_source": footprint_source, "settings": settings.model_dump(),
        "timings": {"wall_seconds": float(time.perf_counter() - t0_wall),
                    "cpu_seconds": float(time.process_time() - t0_cpu)},
    })
    thr_run_id = chain.thr.manifest.run_id
    write_run_report("massing", out_path, chain.pre.folder, chain.thr.folder, thr_run_id)

    # Manifest last (see begin_stage at the start).
    commit_manifest(out_path, MassingManifest(
        run_id=new_run_id(), plates_path=stored_path(plates_path, out_path),
        mesh_path=stored_path(mesh_path, out_path),
        export_mesh_path=stored_path(export_mesh_path, out_path),
        upstream_manifest=stored_path(chain.thr.manifest_path, out_path),
        upstream_run_id=thr_run_id))

    return MassingResult(out_dir=out_path, plates_path=plates_path, mesh_path=mesh_path,
                         export_mesh_path=export_mesh_path, floor_areas=floor_areas, total_floor_area=total, n_plates=len(plates),
                         issues=context.issues_of("massing"))
