"""Divide the carved envelope into floor plates and write them to files.

This is the stage after thresholding. `plan_of` cuts the footprint into bays.
`MassingPlan` in massing_plan.py decides which bays are built on each floor.
`massing` draws the built bays as plates and writes the results. docs/massing.md
describes the method and the output files.

Conventions
-----------
Lengths are in metres and areas in m². Local coordinates are measured from the
lower corner of the voxel grid. World coordinates are those of the model, and
the output files use them.

Background
----------
The Background of floor_plates.py explains maximum volume, envelope, column,
footprint, facade, face, bay, plate and stack. That of massing_plan.py explains
plot, site, rules, allocation, form, room, cut and received floors.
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

# Outputs of this stage besides manifest.json. `begin_stage` deletes them before
# a run. All mesh formats are listed, so that plates in another format do not
# stay when `final_mesh_format` changes.
_MASSING_OUTPUTS = (
    "plates.json", "plates.obj", "plates.ply", "plates.stl", "plates.glb", "outside.obj", "room.obj", "received.obj",
    "standing.obj",
    "diagnostics/diagnostic.json",
)

# Largest share of the columns that can lie more than one voxel outside the
# footprint of the mesh. Above this, `_footprint` takes the footprint from the
# voxels.
FOOTPRINT_MISMATCH_SHARE = 0.05


@dataclass(frozen=True)
class MassingResult:
    """Paths and floor areas of a massing run. As a path, it means plates.json.

    Attributes
    ----------
    out_dir : Path
        Folder of the stage.
    plates_path : Path
        Path of plates.json.
    mesh_path : Path
        Path of plates.obj.
    export_mesh_path : Path
        Path of the plates in the format `final_mesh_format`. For OBJ it is
        `mesh_path`.
    floor_areas : list of float
        Area of the drawn plates on each floor, in m².
    total_floor_area : float
        Sum of `floor_areas`.
    n_plates : int
        Number of drawn plates on all floors. A plate drawn in several pieces
        counts once for each piece.
    issues : tuple of Issue
        Warnings of this stage.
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
        """Return the path of plates.json."""
        return str(self.plates_path)


def _read_footprint(pre):
    """Return the footprint that preprocessing saved.

    Parameters
    ----------
    pre : object
        Loaded preprocessing run, with its manifest.

    Returns
    -------
    list of Polygon
        Footprint in world coordinates. Empty if preprocessing found none.

    Raises
    ------
    StageChainError
        If the file is missing or damaged. The message names preprocessing as
        the stage to run again.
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
    """Write plates to a mesh file.

    OBJ and GLB keep each plate as a part with its name. PLY and STL have no
    named parts, so all plates form one mesh.

    Parameters
    ----------
    named_prisms : list of tuple
        Name and mesh of each plate. An empty list gives a file without
        geometry.
    path : Path
        File to write.
    mesh_format : str
        "obj", "glb", "ply" or "stl".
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
    """Return the footprint in local coordinates, and its source.

    Parameters
    ----------
    world_polygons : list of Polygon
        Footprint that preprocessing saved, in world coordinates.
    origin : array_like
        Origin of the voxel grid in world coordinates.
    columns : ndarray of bool, shape (nx, ny)
        Columns with a voxel of the maximum volume.
    voxel_size : float
        Side of a voxel.

    Returns
    -------
    polygons : list of Polygon
        The footprint.
    source : str
        "mesh" for the saved footprint, or "voxels" for one drawn from the
        columns.

    Notes
    -----
    The footprint is drawn from the columns if none was saved, or if the saved
    one does not fit the voxels. It does not fit if more than
    `FOOTPRINT_MISMATCH_SHARE` of the columns have their centre more than one
    voxel outside it. Both cases are reported as an issue.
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
    """Return how far the vertices of a straight facade can lie off its line.

    The result is in metres. `split_facades` uses it to tell straight facades
    from curved ones.

    Notes
    -----
    The tolerance is 1 cm, because the vertices of a mesh are not exactly on a
    straight wall. Far from the origin, a mesh in float32 rounds its coordinates
    to larger steps. The tolerance is then four of these steps, if that is more
    than 1 cm. It is never more than half a voxel.
    """
    world = shapely.get_coordinates(polygons) + np.asarray(origin, dtype=np.float64)[:2]
    return min(0.5 * voxel_size, max(0.01, 4.0 * float32_resolution(world)))


def _warn_raised_parts(polygons, cells_ij, xy, occ, z0, origin_z, voxel_size):
    """Report each part of the footprint that starts above the lowest point.

    The floors of all parts are counted from the lowest point of the maximum
    volume. They can therefore be at the wrong heights for such a part.
    """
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
    """Return the voxels below the terrain, or None without a terrain.

    Parameters
    ----------
    chain : ThresholdedGrid
        Loaded results of the earlier stages.
    shape : tuple of int
        Number of voxels in x, y and z.
    device_name : str
        Device for the calculation. If the earlier stages used the same device
        in the same process, its compiled functions are loaded already.

    Returns
    -------
    ndarray of bool, shape (nx, ny, nz), or None
        Voxels with their centre below the terrain, found as in preprocessing. A
        floor can lie partly below the ground, so `build_floors` counts them as
        filled.
    """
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
    # The terrain is moved to local coordinates, because float32 is too coarse
    # for the coordinates of a model far from its origin.
    heights = ground_heights(np.asarray(terrain.vertices, dtype=np.float64) - origin, terrain.faces, np.zeros(3), chain.voxel_size,
                             resolution, resolve_compute_device(device_name))
    return below_ground_cells(heights, np.zeros(3), chain.voxel_size, resolution)[:shape[0], :shape[1], :shape[2]]


def massing(threshold_manifest, cfg: Union[user_config, str, Path],
            out_dir: Union[str, Path]) -> MassingResult:
    """Divide the carved envelope into floor plates and write them to files.

    Each floor is built from bays that follow the facades. First, all bays that
    fit into the envelope below the height limit are built. If a floor area
    ratio or a site coverage is set, bays are then removed until both are
    respected.

    Parameters
    ----------
    threshold_manifest : ThresholdingResult, str or Path
        Result of the thresholding stage, or the path of its folder or manifest.
    cfg : user_config, str or Path
        Settings, or the path of the file with them.
    out_dir : str or Path
        Folder for the outputs. It is created if needed. The outputs of an
        earlier run in it are deleted.

    Returns
    -------
    MassingResult
        Paths of the files, and the floor areas.

    Raises
    ------
    StageChainError
        If a result of an earlier stage is missing or damaged, or if
        preprocessing was run again after thresholding. The message names the
        stage to run again.
    ValueError
        If `min_plate_dimension`, `ground_floor_height` or `floor_height` is
        smaller than a voxel.
    InputError
        If the terrain file is missing or has no triangles.

    Notes
    -----
    The footprint is the one that preprocessing saved. A change of the maximum
    volume in `cfg` has no effect until preprocessing is run again.
    docs/massing.md lists the output files. The run report is written to the
    parent folder if `out_dir` is named "massing", and to `out_dir` otherwise.
    """
    with stage_context("massing") as context:
        conf = _resolve_cfg(cfg)
        chain = load_thresholded_grid(threshold_manifest)
        # Read first, because `begin_stage` deletes plates.json.
        earlier = _earlier_comparison(Path(out_dir))
        out_path = begin_stage(out_dir, _MASSING_OUTPUTS)
        return _run_massing(
            MassingSettings.from_config(conf), RunOptions.from_config(conf),
            chain, out_path, context, earlier)


def _earlier_comparison(out_dir: Path):
    """Return the comparison of allocations that an earlier run saved.

    Parameters
    ----------
    out_dir : Path
        Folder of the stage.

    Returns
    -------
    tuple or None
        Key of the comparison (see `_comparison_key`) and its rows, one for each
        of `ALLOCATION_STEPS`. None if plates.json has no complete comparison.
    """
    try:
        development = json.loads((out_dir / "plates.json").read_text(encoding="utf-8"))["development"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    key, rows = development.get("compared_key"), development.get("by_allocation")
    return (key, rows) if isinstance(key, str) and isinstance(rows, list) and len(rows) == len(ALLOCATION_STEPS) else None


# Version of the figures in the "development" block of plates.json. Raise it
# when a figure changes its meaning. Otherwise a run could reuse rows of
# `_earlier_comparison` that an older version calculated in another way.
FIGURES_VERSION = 4


def _comparison_key(settings: MassingSettings, thresholding_run_id: str) -> str:
    """Return a text with all that a comparison of allocations depends on.

    It holds `FIGURES_VERSION`, the thresholding run and all massing settings
    except `allocation` and `final_mesh_format`. Two runs with the same key give
    the same rows. If only the allocation changes, a run can therefore reuse the
    rows of the run before.
    """
    values = settings.model_dump(mode="json", exclude={"allocation", "final_mesh_format"})
    return json.dumps({"figures": FIGURES_VERSION, "thresholding": thresholding_run_id, "settings": values}, sort_keys=True)


# Values of the setting `allocation` that are compared, from tall stacks on a
# small footprint to low ones on a large footprint.
ALLOCATION_STEPS = (0.0, 0.25, 0.5, 0.75, 1.0)


def _step_figures(step, development):
    """Return one row of the comparison of allocations.

    Parameters
    ----------
    step : float
        Value of `allocation`.
    development : dict
        Figures of the form that is built with it, from `MassingPlan.planned`.

    Returns
    -------
    dict
        Figures of the row. `short_m2` is the floor area by which the form falls
        short of its target, or None without a target. With rules per site, it
        is the sum over the sites that count as short of their target.
        `counted_short_m2` is the same area, or 0 if it is too small to count
        (see `counted_short`). It is None if any plot has no target.
    """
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
    """Cut the footprint into bays and prepare the calculation of the form.

    Parameters
    ----------
    settings : MassingSettings
        Settings of the stage.
    chain : ThresholdedGrid
        Loaded results of the earlier stages.
    device : str
        Device on which the terrain is traced.

    Returns
    -------
    plan : MassingPlan
        Bays and floor levels, from which a form can be built.
    footprint_source : str
        "mesh" or "voxels" (see `_footprint`).

    Raises
    ------
    ValueError
        If `min_plate_dimension`, `ground_floor_height` or `floor_height` is
        smaller than a voxel.
    StageChainError
        If the footprint file is missing or damaged.
    InputError
        If the terrain file is missing or has no triangles.
    """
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
    # A facade shorter than two bays, such as a chamfer, would get a face of at
    # most one bay. Its columns go to the facades beside it.
    faces = mg.assign_faces(xy, facades, corners, polygons, vs,
                            min_facade_length=2.0 * settings.min_plate_dimension)
    bay, bay_face = mg.cut_bays(faces, facades, polygons, settings.min_plate_dimension, vs)
    bay_shapes = mg.bay_polygons(xy, faces, bay, bay_face, facades, polygons,
                                 settings.min_plate_dimension, vs)
    footprint = shapely.union_all(polygons)
    # A column that a facade passes through counts by its share inside the
    # footprint.
    column_share = mg.column_shares_inside(cells_ij, vs, footprint)
    bay_columns = mg.bay_column_counts(bay, len(bay_face), column_share)

    layers = np.flatnonzero(occ.any(axis=(0, 1)))
    lowest_layer_bottom = origin[2] + layers.min() * vs
    ground = _ground_cells(chain, occ.shape, device)
    # On a slope, a part can start higher because the ground does. This is no
    # reason for a warning.
    if ground is None:
        _warn_raised_parts(polygons, cells_ij, xy, occ, lowest_layer_bottom, origin[2], vs)
    # The heights come from the mesh, because the highest voxel layer can reach
    # up to one voxel above it. In runs of an older version, the lowest layer
    # can also reach below it.
    z0, z_top = chain.pre.manifest.max_volume_lowest_z, chain.pre.manifest.max_volume_highest_z
    all_levels = mg.floor_levels(z0, z_top, settings.ground_floor_height, settings.floor_height)
    return MassingPlan(
        settings, cells_ij=cells_ij, xy=xy, bay=bay, column_share=column_share, bay_columns=bay_columns,
        bay_depth=bay_depths(bay, faces.d, len(bay_face)), bay_shapes=bay_shapes, occupancy=occ, kept=kept, grid_origin=origin,
        voxel_size=vs, counted_layers=mg.layers_centred_within(origin[2], vs, occ.shape[2], z0, z_top), ground=ground,
        footprint=footprint, z0=z0, all_levels=all_levels), footprint_source


def _report_rules_without_their_site(settings: MassingSettings) -> None:
    """Report rules for a site that is not drawn, and rules that two sites share.

    The setting `site_rules` finds a site by its name.
    """
    names = [site.name for site in settings.development_sites]
    missing = sorted(set(settings.site_rules or {}) - set(names))
    if missing:
        report_issue(
            "site_rules_without_a_site",
            f"massing: site_rules has rules for {', '.join(missing)}, but no drawn site has this name. They are not used.",
            names=missing)
    shared = sorted({name for name in names if names.count(name) > 1} & set(settings.site_rules or {}))
    if shared:
        report_issue(
            "sites_with_one_name",
            f"massing: more than one site is named {', '.join(shared)}. They all take the same rules from site_rules.",
            names=shared)


def _run_massing(settings: MassingSettings, options: RunOptions, upstream: ThresholdedGrid,
                 out_path: Path, context: RunContext, earlier=None) -> MassingResult:
    """Calculate the massing and write its files.

    Parameters
    ----------
    settings : MassingSettings
        Settings of the stage.
    options : RunOptions
        Settings that hold for all stages, such as the device.
    upstream : ThresholdedGrid
        Loaded results of the earlier stages.
    out_path : Path
        Folder of the stage. `begin_stage` has deleted the outputs of an earlier
        run in it.
    context : RunContext
        Collects the issues, and stops the run if the user cancels it.
    earlier : tuple, optional
        Result of `_earlier_comparison`.

    Returns
    -------
    MassingResult
        Paths of the files, and the floor areas.
    """
    t0_wall, t0_cpu = time.perf_counter(), time.process_time()
    chain = upstream
    plan, footprint_source = plan_of(settings, chain, options.device)
    sites, base, site_base = plan.sites, plan.base, plan.site_base
    vs, origin, z0 = plan.voxel_size, plan.grid_origin, plan.z0

    if sites:
        _report_rules_without_their_site(settings)

    floors, development, room, cut, site_runs = plan.planned(settings)

    # The progress is counted in parts: the form, each other allocation that is
    # compared, the transfer and the files.
    compared = any(group["floor_area_target"] is not None or group["footprint_cap"] is not None
                   for group in development["sites"] or [development])
    # If nothing but the allocation has changed since the earlier run, its rows
    # are still valid.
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

    # Build the form with each allocation, to compare their figures.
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

    # Floor area that some sites lack is built on sites with room.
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
    # Floor areas of each floor: built, room, cut and received. Floors with none
    # of them are left out.
    extra_per_floor = plan.areas_per_floor(base, room) if room.any() else [0.0] * len(floors)
    cut_per_floor = plan.areas_per_floor(site_base, cut) if cut.any() else [0.0] * len(floors)
    received_per_floor = plan.areas_per_floor(base, received) if received.any() else [0.0] * len(floors)
    development["per_storey"] = [
        {"storey": n, "bottom_m": float(floor.zb - z0), "top_m": float(floor.zt - z0), "floor_m2": floor_areas[n],
         "extra_m2": extra_per_floor[n], "cut_m2": cut_per_floor[n], "received_m2": received_per_floor[n]}
        for n, floor in enumerate(floors)
        if floor_areas[n] + extra_per_floor[n] + cut_per_floor[n] + received_per_floor[n] > 0.0]

    # plates.json is written after the meshes. A program that finds it can
    # therefore read the meshes too.
    mesh_path = out_path / "plates.obj"
    _write_plates_mesh(meshes, mesh_path, "obj")
    if outside_meshes:
        _write_plates_mesh(outside_meshes, out_path / "outside.obj", "obj")
    if room_meshes:
        _write_plates_mesh(room_meshes, out_path / "room.obj", "obj")
    if received_meshes:
        _write_plates_mesh(received_meshes, out_path / "received.obj", "obj")
        # The Simulate workspace uses this file for a study of the massing.
        _write_plates_mesh(meshes + received_meshes, out_path / "standing.obj", "obj")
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
    # The app shows a note if this was long.
    development["build_seconds"] = float(time.perf_counter() - t0_wall)
    plates_path.write_text(json.dumps({"plates": plates, "floor_area_m2_per_floor": floor_areas,
                                       "total_floor_area_m2": total, "development": development}, indent=1),
                           encoding="utf-8")

    plate_volume = sum(q["area_m2"] * (q["z_top"] - q["z_bottom"]) for q in plates)
    inside = sum(q["area_m2"] * (q["z_top"] - q["z_bottom"]) * (1.0 - q["outside_share"]) for q in plates)
    envelope = float(plan.kept.sum()) * vs ** 3
    write_json(ensure_diag(out_path), "diagnostic.json", {
        # With rules per site, each site has its own height limit. The floors
        # therefore reach up to the top of the maximum volume.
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

    # The manifest is written last, so that an interrupted run leaves none.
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
