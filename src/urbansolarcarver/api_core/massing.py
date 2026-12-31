"""Massing stage: stacked floor plates from the carved envelope.

Reads the thresholding manifest, builds floor plates that follow the
maximum volume's footprint, which preprocessing saved as ``footprint.json``
(``urbansolarcarver.geometry.floor_plates``), and writes them
as ``plates.json`` (outlines in world coordinates) and ``plates.obj`` (one
closed prism per plate), and as ``plates.<format>`` too when
``final_mesh_format`` is not OBJ, with a manifest, diagnostics and the run
report.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Union

import numpy as np
import shapely
import shapely.affinity
from shapely.errors import GEOSException

from ..geometry import floor_plates as mg
from ..errors import StageChainError
from ..geometry.io import float32_resolution, save_glb, save_mesh
from ..settings.load_config import user_config
from ..settings.pydantic_schemas import MassingManifest
from ..run_context import Issue, RunContext, report_issue, report_progress, stage_context
from ..settings.stage_settings import MassingSettings, RunOptions
from ._reporting import write_run_report
from ._stage_io import begin_stage, commit_manifest, new_run_id, stored_path
from .massing_plan import MassingPlan, bay_depths, short_of
from ._util import ThresholdedGrid, _resolve_cfg, ensure_diag, load_thresholded_grid, write_json

# Everything massing writes into its folder, besides manifest.json; every
# mesh format is listed so that a change of final_mesh_format leaves no
# plates of the earlier format behind.
_MASSING_OUTPUTS = (
    "plates.json", "plates.obj", "plates.ply", "plates.stl", "plates.glb", "outside.obj", "room.obj", "received.obj",
    "standing.obj",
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
            percent_outside=f"{100 * outside:.0f}",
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
                height_m=f"{base - z0:.2f}",
            )


def _ground_cells(chain, shape, device_name: str):
    """The cells of the grid below the terrain the preprocessing run used ((nx, ny, nz) bool), as preprocessing removed them from
    the maximum volume; None without a terrain.  A floor may reach into the ground (floor_plates.build_floors).  Traced on
    *device_name*, the run's device: its kernels are loaded by the stages before, and another device's would be compiled first."""
    terrain_path = chain.pre.manifest.terrain_path
    if terrain_path is None:
        return None
    from ..compute_device import resolve_compute_device
    from ..rays.context_geometry import below_ground_cells, ground_heights
    from ..geometry.io import load_mesh
    path = Path(terrain_path)
    if not path.is_absolute() and not path.is_file():
        path = chain.pre.folder / path
    terrain = load_mesh(str(path), fix_normals=False)
    origin = np.asarray(chain.origin, dtype=np.float64)
    resolution = shape[0]
    # The heights in the grid's own frame: the terrain shifted by the grid origin, so float32 keeps its precision far from zero.
    heights = ground_heights(np.asarray(terrain.vertices, dtype=np.float64) - origin, terrain.faces, np.zeros(3), chain.voxel_size,
                             resolution, resolve_compute_device(device_name))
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
    See :mod:`urbansolarcarver.geometry.floor_plates`.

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


# Raised when the figures of the development block change meaning, so a run does not reuse the steps an older version compared.
# Written as development.figures_version since 2: a floor that draws no plate is no storey. 3: nor does it keep a site from
# being named as empty. 4: what counts as short of FAR (counted_short_m2) is the engine's, with the 0.5 % the app allowed.
FIGURES_VERSION = 4


def _comparison_key(settings: MassingSettings, thresholding_run_id: str) -> str:
    """What the five steps compared depend on: the carving (its thresholding run) and every massing setting but the step itself and
    the mesh format. Two runs with the same key give the same rows, so a run that changes only the step reuses them."""
    values = settings.model_dump(mode="json", exclude={"allocation", "final_mesh_format"})
    return json.dumps({"figures": FIGURES_VERSION, "thresholding": thresholding_run_id, "settings": values}, sort_keys=True)


# The five steps of height or spread, from the tallest to the lowest
ALLOCATION_STEPS = (0.0, 0.25, 0.5, 0.75, 1.0)


def _step_figures(step, development):
    """One row of development.by_allocation: what the rules build at *step* of height or spread, what it misses of FAR (``short_m2``;
    with rules per site, what the sites that count as short miss) and what of that counts as short (``counted_short_m2``)."""
    sites = development["sites"]
    shorts = [short_of(development)] if not sites else [site["counted_short_m2"] for site in sites]
    shorts = [short for short in shorts if short is not None]
    cut = development["envelope_cut"]
    return {"allocation": step, "floor_area_m2": development["floor_area_m2"], "footprint_m2": development["footprint_m2"],
            "storeys": development["storeys"], "height_m": development["height_m"],
            "short_m2": float(sum(shorts)) if shorts else None, "counted_short_m2": development["counted_short_m2"],
            "cut_m2": 0.0 if cut is None else cut["floor_area_m2"],
            "empty_sites": development.get("empty_sites")}


def plan_of(settings: MassingSettings, chain: ThresholdedGrid, device: str = "auto"):
    """The :class:`MassingPlan` of a loaded thresholding chain (its footprint cut into modules, its floor levels) for
    *settings*, and the footprint's source ("mesh" or "voxels").  *device* is where the heights of a terrain are traced."""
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
    ground = _ground_cells(chain, occ.shape, device)
    if ground is None:      # with a terrain a part starts higher where the ground does, which the floors follow
        _warn_raised_parts(polygons, cells_ij, xy, occ, lowest_layer_bottom, origin[2], vs)
    # Floors stand between the maximum volume's lowest and highest points,
    # which the occupied voxel layers can overrun by up to one voxel at each
    # end.
    z0, z_top = chain.pre.manifest.max_volume_lowest_z, chain.pre.manifest.max_volume_highest_z
    all_levels = mg.floor_levels(z0, z_top, settings.ground_floor_height, settings.floor_height)
    return MassingPlan(
        settings, cells_ij=cells_ij, xy=xy, bay=bay, column_share=column_share, bay_columns=bay_columns,
        bay_depth=bay_depths(bay, faces.d, len(bay_face)), bay_shapes=bay_shapes, occupancy=occ, kept=kept, grid_origin=origin,
        voxel_size=vs, counted_layers=mg.layers_centred_within(origin[2], vs, occ.shape[2], z0, z_top), ground=ground,
        footprint=footprint, z0=z0, all_levels=all_levels), footprint_source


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
    plan, footprint_source = plan_of(settings, chain, options.device)
    sites, base, site_base = plan.sites, plan.base, plan.site_base
    vs, origin, z0 = plan.voxel_size, plan.grid_origin, plan.z0

    floors, development, room, cut, site_runs = plan.planned(settings)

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
                by_allocation.append(_step_figures(step, development))
            elif reused is not None:
                by_allocation.append(reused[index])
            else:
                step_development = plan.planned(settings.model_copy(update={"allocation": step}), with_room=False)[1]
                part_done()
                by_allocation.append(_step_figures(step, step_development))
        development["by_allocation"] = by_allocation
        development["compared_key"] = compared_key

    # Rules per site: what the sites short of FAR miss, moved onto the extra of the sites that receive (the most extra first)
    received = np.zeros_like(room)
    development["transfer"] = None
    if sites and settings.transfer_shortfall:
        received, room = plan.transfer(development, room, site_runs)
        part_done()

    room_meshes = plan.drawn_modules(base, room, "room")[0] if room.any() else []
    outside_meshes = plan.drawn_modules(site_base, cut, "outside")[0] if cut.any() else []
    received_meshes = plan.drawn_modules(base, received, "received")[0] if received.any() else []

    plates, meshes, floor_areas = [], [], []
    for n, floor in enumerate(floors):
        area_this_floor, count_this_floor = 0.0, 0
        for p in range(int(floor.plate.max()) + 1):
            in_plate = floor.plate == p
            bays_in = np.unique(plan.bay[in_plate])
            outside = float((floor.outside_share[bays_in] * plan.bay_columns[bays_in]).sum()
                            / plan.bay_columns[bays_in].sum())
            for poly in mg.plate_polygons(plan.cells_ij, in_plate, ~in_plate, vs, plan.footprint,
                                          min_dimension=settings.min_plate_dimension,
                                          bay=plan.bay, bay_shapes=plan.bay_shapes):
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
    extra_per_floor = plan.areas_per_floor(base, room) if room.any() else [0.0] * len(floors)
    cut_per_floor = plan.areas_per_floor(site_base, cut) if cut.any() else [0.0] * len(floors)
    received_per_floor = plan.areas_per_floor(base, received) if received.any() else [0.0] * len(floors)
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
        _write_plates_mesh(meshes + received_meshes, out_path / "standing.obj", "obj")      # what a study of the massing traces
    export_mesh_path = out_path / f"plates.{settings.final_mesh_format}"
    if export_mesh_path != mesh_path:
        _write_plates_mesh(meshes, export_mesh_path, settings.final_mesh_format)
    if not meshes:
        report_issue(
            "no_plates_fit",
            "massing: no floor plates fit the envelope with these settings",
        )
    plates_path = out_path / "plates.json"
    development["figures_version"] = FIGURES_VERSION
    development["build_seconds"] = float(time.perf_counter() - t0_wall)      # the app warns when a build was slow
    plates_path.write_text(json.dumps({"plates": plates, "floor_area_m2_per_floor": floor_areas,
                                       "total_floor_area_m2": total, "development": development}, indent=1),
                           encoding="utf-8")

    plate_volume = sum(q["area_m2"] * (q["z_top"] - q["z_bottom"]) for q in plates)
    inside = sum(q["area_m2"] * (q["z_top"] - q["z_bottom"]) * (1.0 - q["outside_share"]) for q in plates)
    envelope = float(plan.kept.sum()) * vs ** 3
    write_json(ensure_diag(out_path), "diagnostic.json", {
        # With rules per site the floors stand on every level (each site's own limit leaves its upper floors empty), whatever
        # height limit of the whole plot is still stored
        "floors": len(plan.all_levels if sites else plan.levels), "floors_built": int(sum(a > 0 for a in floor_areas)),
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
        standing_mesh_path=stored_path(out_path / "standing.obj", out_path) if received_meshes else None,
        upstream_manifest=stored_path(chain.thr.manifest_path, out_path),
        upstream_run_id=thr_run_id))

    return MassingResult(out_dir=out_path, plates_path=plates_path, mesh_path=mesh_path,
                         export_mesh_path=export_mesh_path, floor_areas=floor_areas, total_floor_area=total, n_plates=len(plates),
                         issues=context.issues_of("massing"))
