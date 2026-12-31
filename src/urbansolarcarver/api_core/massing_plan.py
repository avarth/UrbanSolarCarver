"""The form the massing stage builds from the modules of a carved envelope.

:class:`MassingPlan` holds the modules (bays) of one envelope and answers, for a set of massing settings, which modules
are built on which floor: the full fill trimmed to the floor area ratio, the site coverage and the height limit, on the
whole plot or on each drawn site with its own rules, with the room the rules leave around the form, the floors the
envelope cuts from it and the transfer between sites. ``api_core/massing.py`` reads the envelope, cuts the modules,
asks the plan and writes the files.

Floor area is counted in two ways, and the difference matters throughout:

- the *module* area of a mask of modules ((F, B) bool: floors by bays), each module counted by its bay's area. Trimming
  and growing (``floor_plates.trim_bays``, ``grow_bays``) work on it;
- the *drawn* area of a list of floors, the area of the plate polygons, which the narrow-part pass and the drawing of
  plates make smaller. The rules are read against it.
"""
from __future__ import annotations

import functools

import numpy as np
import shapely

from ..geometry import floor_plates as mg
from ..settings.stage_settings import MassingSettings

MAX_REFILL_ROUNDS = 12         # batches of modules put back after trimming (each draws the plates again)

# The figures of each site in development.sites (rules per site)
_SITE_FIGURES = ("plot_area", "floor_area_target", "footprint_cap", "capacity_m2", "capacity_footprint_m2", "capacity_storeys",
                 "footprint_m2", "storeys", "height_m",
                 "binding", "floor_area_m2", "counted_short_m2", "room_floor_area_m2", "envelope_cut", "within_rules")

# A shortfall under this share of the floor area FAR permits counts as FAR reached (counted_short)
NEGLIGIBLE_SHORT_SHARE = 0.005


def prism_name(prefix, floor, plate, count):
    """The name of a module's prism in room.obj or outside.obj (unique within the file)."""
    return f"{prefix}_floor_{floor}_plate_{plate}_{count}"


def under_height_limit(levels, z0, height_limit):
    """The floor levels whose top lies at or under *height_limit* over *z0* (all without a limit)."""
    if height_limit is None:
        return list(levels)
    return [(zb, zt) for zb, zt in levels if zt <= z0 + height_limit + 1e-6]


def bay_depths(bay, column_depth, n_bays):
    """(B,) mean distance behind its facade of each bay's columns (m)."""
    counts = np.maximum(np.bincount(bay, minlength=n_bays), 1)
    return np.bincount(bay, weights=np.asarray(column_depth, dtype=np.float64), minlength=n_bays) / counts


def short_of(group):
    """What *group* (a plot or a site) misses of its FAR (m2, never negative); None without a FAR."""
    target = group["floor_area_target"]
    return None if target is None else max(0.0, float(target) - float(group["floor_area_m2"]))


def counted_short(target, missing, module_area):
    """What counts as short of *target* (the floor area FAR permits, m2) when *missing* m2 of it are not built: 0, FAR is reached, up to
    one module's floor area (*module_area*: trimming lands on whole modules) or under NEGLIGIBLE_SHORT_SHARE of the target, else
    *missing*; None without a target. The app shows the results of this rule and has no rule of its own."""
    if target is None:
        return None
    return 0.0 if missing <= module_area or missing < NEGLIGIBLE_SHORT_SHARE * target else float(missing)


def smallest_bay_area(bay_area):
    """The area of the smallest bay that has any (m2; 0 without one): half of it is the tolerance of a floor area target."""
    return float(np.min(bay_area[bay_area > 0])) if np.any(bay_area > 0) else 0.0


def trimmed_to_the_rules(floors, settings, *, bay_area, bay_depth, relabel, drawn_area, uncapped, footprint_area):
    """*floors* trimmed to the floor area ratio and site coverage of *settings* (unchanged when neither is set), and the
    figures of the ``development`` block of plates.json.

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
            floors = to_the_drawn_target(trimmed, removed, floors, target, np.inf if cap is None else cap, bay_area, bay_depth,
                                         settings.keep_side, relabel, drawn_area)
    if binding is None and settings.height_limit is not None:
        # No FAR, and no coverage cap that trims: the height limit is the limit when the envelope holds floors above it,
        # that is when the full fill on every floor level holds more than the fill under the limit.
        uncapped_capacity = sum(float(bay_area[f.kept_bays].sum()) for f in uncapped())
        if uncapped_capacity > capacity + 1e-6:
            binding = "height_limit"
    development = {
        "plot_area": plot, "max_volume_footprint_m2": footprint_area,
        "floor_area_target": target, "footprint_cap": cap,
        "module_m": settings.min_plate_dimension, "binding": binding,
    }
    return floors, development


def to_the_drawn_target(trimmed, removed, floors, target, footprint_cap, bay_area, bay_depth, keep_side, relabel, drawn_area):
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
    smallest = smallest_bay_area(bay_area)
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
        if len(batch) < len(tried):
            # The first module after those that fit draws more than the target: it is left out for good (the area only grows),
            # and the ones after it are tried again, since a smaller one may still fit.
            to_put_back = tried[len(batch) + 1:] + to_put_back
        if batch:
            mask, floors, area = candidate, candidate_floors, candidate_area
    return floors


def site_polygons(sites, origin):
    """The outline of each drawn site minus its holes, in local coordinates."""
    shift = np.asarray(origin[:2], dtype=np.float64)
    return [shapely.Polygon(np.asarray(site.outline, dtype=np.float64)[:, :2] - shift,
                            [np.asarray(hole, dtype=np.float64)[:, :2] - shift for hole in site.holes]) for site in sites]


def bays_by_site(polygons, xy, bay, n_bays):
    """(B,) index of the drawn site each bay lies in (by its columns' centre; a bay in none goes to the nearest site).
    *polygons* are the sites' (:func:`site_polygons`), *xy* the columns' centres in local coordinates."""
    counts = np.maximum(np.bincount(bay, minlength=n_bays), 1)
    centres = np.stack([np.bincount(bay, weights=xy[:, k], minlength=n_bays) / counts for k in range(2)], axis=1)
    points = shapely.points(centres)
    distance = np.stack([shapely.distance(polygon, points) for polygon in polygons], axis=1)
    return np.argmin(distance, axis=1)


def summed_development(per_site, settings, footprint_area, form_figures):
    """The development block of all sites from each site's figures (rules per site): areas and capacities added up, a target
    or cap only when every site has one, the binding limit when every site names the same. *form_figures* are the footprint,
    storeys and height of all the sites' floors together (MassingPlan.stack_figures)."""
    def total(key):
        values = [site[key] for site in per_site]
        return None if any(value is None for value in values) else float(sum(values))
    cuts = [site["envelope_cut"] for site in per_site if site["envelope_cut"] is not None]
    bindings = {site["binding"] for site in per_site}
    target = total("floor_area_target")
    return {
        "plot_area": total("plot_area"), "max_volume_footprint_m2": footprint_area,
        "floor_area_target": target, "footprint_cap": total("footprint_cap"),
        "capacity_m2": total("capacity_m2"), "capacity_footprint_m2": total("capacity_footprint_m2"),
        "capacity_storeys": max(site["capacity_storeys"] for site in per_site),
        **form_figures,
        "module_m": settings.min_plate_dimension, "binding": bindings.pop() if len(bindings) == 1 else None,
        "floor_area_m2": float(sum(site["floor_area_m2"] for site in per_site)),
        "counted_short_m2": counted_short(target, sum(site["counted_short_m2"] or 0.0 for site in per_site),
                                          settings.min_plate_dimension ** 2),
        "room_floor_area_m2": float(sum(site["room_floor_area_m2"] for site in per_site)),
        "envelope_cut": None if not cuts else {"floor_area_m2": float(sum(c["floor_area_m2"] for c in cuts)),
                                               "still_short_m2": float(sum(c["still_short_m2"] for c in cuts))},
    }


class MassingPlan:
    """The modules of one carved envelope, and the form a set of massing settings builds from them (:meth:`planned`).

    Built once per run from the grid and the modules cut on the footprint:

    - *cells_ij* ((N, 2)) the grid's occupied columns, *xy* their centres (local, m), *bay* ((N,)) each column's bay,
      *column_share* ((N,)) each column's share inside the footprint, *bay_columns* ((B,)) each bay's columns counted by it,
      *bay_depth* ((B,)) each bay's distance behind its facade (m), *bay_shapes* the bays' outlines;
    - *occupancy* and *kept* ((nx, ny, nz) bool) the maximum volume and the carved envelope, *grid_origin* and *voxel_size*
      their grid, *counted_layers* and *ground* as ``floor_plates.build_floors`` reads them;
    - *footprint* the footprint polygon (local), *z0* the maximum volume's lowest point, *all_levels* every floor level.

    ``floors`` is the envelope's full fill under the settings' height limit; ``base`` and ``site_base`` are the floors the
    form and the maximum volume stand on (every level with rules per site, where each site's own limit leaves its upper
    floors empty). ``sites`` are the drawn sites with rules per site, None otherwise.
    """

    def __init__(self, settings: MassingSettings, *, cells_ij, xy, bay, column_share, bay_columns, bay_depth, bay_shapes,
                 occupancy, kept, grid_origin, voxel_size, counted_layers, ground, footprint, z0, all_levels):
        self.settings = settings
        self.cells_ij, self.bay, self.column_share, self.bay_columns = cells_ij, bay, column_share, bay_columns
        self.bay_depth, self.bay_shapes = bay_depth, bay_shapes
        self.occupancy, self.kept = occupancy, kept
        self.grid_origin, self.voxel_size = grid_origin, voxel_size
        self.counted_layers, self.ground = counted_layers, ground
        self.footprint, self.z0, self.all_levels = footprint, z0, all_levels
        self.grid_shape = occupancy.shape[:2]
        self.bay_area = bay_columns * voxel_size ** 2
        self.n_bays = len(self.bay_area)
        self.smallest = smallest_bay_area(self.bay_area)
        self.levels = under_height_limit(all_levels, z0, settings.height_limit)
        self.full_fill = self.floors_on(self.levels)
        self._uncapped_fills = {}

        self.sites = settings.development_sites if settings.rules_per_site else None
        if self.sites:
            # Each drawn site trimmed to its own rules on its own area; the floors stand on every level, each site's height limit
            # leaves its own upper floors empty.
            self.base, self.site_base = self.floors_on(all_levels), self.site_fill_on(all_levels)
            self.envelope_all, self.max_volume_all = self.mask_of(self.base), self.mask_of(self.site_base)
            polygons = site_polygons(self.sites, grid_origin)
            self.site_of_bay, self.site_areas = bays_by_site(polygons, xy, bay, self.n_bays), [float(p.area) for p in polygons]
            self.relabel_all = self.relabel_on(self.base)
        else:
            self.base, self.site_base = self.full_fill, self.site_fill_on(self.levels)
        # With one set of rules over two drawn sites or more, the sites the envelope draws a floor on, to name those the form leaves empty
        self.drawn_sites = settings.development_sites or []
        self.pooled = not self.sites and len(self.drawn_sites) > 1
        if self.pooled:
            self.drawn_site_polygons = site_polygons(self.drawn_sites, grid_origin)
            self.sites_with_envelope = self.sites_with_floors(self.full_fill)

    # ------------------------------------------------------------- floors of the envelope and of the maximum volume

    def _fill(self, inside, floor_levels):
        settings = self.settings
        return mg.build_floors(self.cells_ij, self.bay, self.occupancy, inside, self.grid_origin[2], self.voxel_size, floor_levels,
                               settings.plate_tolerance, settings.plate_stacking, settings.min_plate_dimension,
                               counted_layers=self.counted_layers, column_share=self.column_share, ground=self.ground)

    def floors_on(self, floor_levels):
        """The full fill of the carved envelope on *floor_levels*."""
        return self._fill(self.kept, floor_levels)

    def site_fill_on(self, floor_levels):
        """The full fill of the maximum volume (the site without the carving) on *floor_levels*."""
        return self._fill(self.occupancy, floor_levels)

    def relabel_on(self, base):
        """A function giving the floors of *base* with the bays of a (F, B) mask."""
        def relabel(kept_bays):
            # Only a floor trimming changed has its narrow parts dropped again: the base floors keep their plates. With
            # supported stacking a module the narrow-part pass leaves on nothing is dropped as well (floor_plates.with_kept_bays).
            settings = self.settings
            return mg.with_kept_bays(base, kept_bays, self.cells_ij, self.bay, self.grid_shape,
                                     max(1, int(round(settings.min_plate_dimension / self.voxel_size))), self.column_share,
                                     self.bay_columns, stacking=settings.plate_stacking)
        return relabel

    def mask_of(self, some_floors):
        """(F, B) bool: the bays each floor of *some_floors* keeps."""
        return np.array([f.kept_bays for f in some_floors], dtype=bool).reshape(len(some_floors), self.n_bays)

    def uncapped_fill(self, site_index=None):
        """The envelope's full fill on every floor level, without the height limit: on all sites (*site_index* None) or on
        drawn site *site_index* (rules per site). Kept once built, as each step of height or spread compared asks for it."""
        if site_index not in self._uncapped_fills:
            if site_index is None:
                fill = self.floors_on(self.all_levels)
            else:
                fill = self.relabel_all(self.envelope_all & (self.site_of_bay == site_index)[None, :])
            self._uncapped_fills[site_index] = fill
        return self._uncapped_fills[site_index]

    # ------------------------------------------------------------- drawing: polygons and drawn floor area

    def polygons_of(self, floor):
        """(plate number, polygon) of each plate drawn on *floor*, in local coordinates."""
        return [(p, poly) for p in range(int(floor.plate.max()) + 1)
                for poly in mg.plate_polygons(self.cells_ij, floor.plate == p, floor.plate != p, self.voxel_size, self.footprint,
                                              min_dimension=self.settings.min_plate_dimension, bay=self.bay,
                                              bay_shapes=self.bay_shapes)]

    def drawn_areas(self, some_floors):
        """The floor area of each of *some_floors* as drawn (m2)."""
        return [sum(float(poly.area) for _p, poly in self.polygons_of(floor)) for floor in some_floors]

    def drawn_area(self, some_floors):
        """The floor area of *some_floors* as drawn (m2)."""
        return float(sum(self.drawn_areas(some_floors)))

    def _floors_of_each_site(self, base, mask):
        """The floors of *base* with the modules of *mask*, one list per drawn site with rules per site (one list otherwise):
        each site's modules are drawn alone, as its figures measure them, so pieces of two sites never join across the line
        between them."""
        masks = [mask] if not self.sites else [mask & (self.site_of_bay == index)[None, :] for index in range(len(self.sites))]
        return [mg.floors_of_mask(base, part, self.cells_ij, self.bay, self.grid_shape) for part in masks if part.any()]

    def drawn_modules(self, base, mask, prefix):
        """The meshes and drawn floor area of the modules of *mask* on the floors of *base*."""
        meshes_of, area_of = [], 0.0
        for floors in self._floors_of_each_site(base, mask):
            for n, floor in enumerate(floors):
                for p, poly in self.polygons_of(floor):
                    prism = mg.prism_mesh(poly, floor.zb, floor.zt)
                    prism.apply_translation([self.grid_origin[0], self.grid_origin[1], 0.0])
                    meshes_of.append((prism_name(prefix, n, p, len(meshes_of)), prism))
                    area_of += float(poly.area)
        return meshes_of, area_of

    def areas_per_floor(self, base, mask):
        """The drawn floor area of the modules of *mask* on each floor of *base* (m2)."""
        areas = [0.0] * len(base)
        for floors in self._floors_of_each_site(base, mask):
            for n, floor in enumerate(floors):
                areas[n] += sum(float(poly.area) for _p, poly in self.polygons_of(floor))
        return areas

    @staticmethod
    def on_drawn_floors(mask, areas):
        """*mask* ((F, B)) without the floors that draw no plate (*areas*, each floor's drawn m2): modules too narrow to draw one
        add no floor area, so they are no storey either and add no height or footprint."""
        return mask & (np.asarray(areas, dtype=np.float64) > 0.0)[:, None]

    def stack_figures(self, base, mask):
        """The footprint, the number of storeys and the height of the modules of *mask* ((F, B)) on the floors of *base*."""
        rows = np.flatnonzero(mask.any(axis=1))
        return {"footprint_m2": float(self.bay_area[mask.any(axis=0)].sum()),
                "storeys": int(rows.size), "height_m": float(max(base[n].zt for n in rows) - self.z0) if rows.size else 0.0}

    # ------------------------------------------------------------- the form of one plot, and of all

    def developed(self, group_full, group_settings, uncapped, site_kept, site_base, footprint_area, with_room=True):
        """One plot (all sites, or one site) trimmed to *group_settings*: its floors, its development figures, the room it leaves
        the modules the envelope cuts from it, the form on the floors that draw a plate, and that form with its room ((F, B) masks).
        *group_full* is the envelope's full fill on the plot, *site_kept*
        the maximum volume's on it, on the floors of *site_base*.

        What the rules leave around the form: the room, the envelope's modules the form could still
        take within coverage and the height limit if FAR allowed it (room.obj); and the cut, the floors the form would need beyond
        the envelope to reach FAR, still within coverage, the height limit and the maximum volume (outside.obj)."""
        settings, bay_area, bay_depth = self.settings, self.bay_area, self.bay_depth
        group_floors, development = trimmed_to_the_rules(
            group_full, group_settings, bay_area=bay_area, bay_depth=bay_depth, relabel=self.relabel_on(group_full),
            drawn_area=self.drawn_area, uncapped=uncapped, footprint_area=footprint_area)
        target, cap = development["floor_area_target"], development["footprint_cap"]
        # The envelope's floor area as drawn, as the form's is: the sum of its modules' bay areas differs from the drawn plates by
        # a few m², which read as a form without rules holding more than the envelope it fills
        envelope_areas, form_areas = self.drawn_areas(group_full), self.drawn_areas(group_floors)
        reached, envelope_kept = self.mask_of(group_floors), self.mask_of(group_full)
        form = self.on_drawn_floors(reached, form_areas)
        capacity = self.stack_figures(group_full, self.on_drawn_floors(envelope_kept, envelope_areas))
        development.update(capacity_m2=float(sum(envelope_areas)), capacity_footprint_m2=capacity["footprint_m2"],
                           capacity_storeys=capacity["storeys"], **self.stack_figures(group_full, form))
        inside = form
        room = np.zeros_like(reached)
        cut = np.zeros_like(reached)
        development["room_floor_area_m2"] = 0.0
        development["envelope_cut"] = None
        if with_room and (target is not None or cap is not None):
            room = mg.grow_bays(reached, envelope_kept, bay_area, bay_depth, None, cap, settings.keep_side) & ~reached
            room_areas = self.areas_per_floor(group_full, room)
            development["room_floor_area_m2"] = float(sum(room_areas))
            inside = form | self.on_drawn_floors(room, room_areas)
        reached_area = float(sum(form_areas))
        development["floor_area_m2"] = reached_area
        module_area = settings.min_plate_dimension ** 2
        development["counted_short_m2"] = counted_short(target, short_of(development), module_area)
        development["within_rules"] = {"floor_area_m2": reached_area + development["room_floor_area_m2"],
                                       **self.stack_figures(group_full, inside)}
        if target is not None and reached_area < target - 0.5 * self.smallest:
            grown = mg.grow_bays(reached, site_kept, bay_area, bay_depth, float((reached * bay_area).sum()) + target - reached_area,
                                 cap, settings.keep_side)
            added = grown & ~reached
            cut_area = self.drawn_modules(site_base, added & ~envelope_kept, "outside")[1]
            added_inside = self.drawn_modules(site_base, added & envelope_kept, "inside")[1]
            if cut_area > 0.0:
                cut = added & ~envelope_kept
            still_short = counted_short(target, max(0.0, target - reached_area - cut_area - added_inside), module_area)
            # With nothing cut it is still written when something other than FAR stops the form (the maximum volume, the
            # coverage cap or the height limit holds no more) and the form counts as short: all of that is still short,
            # and a reader must not take it for cut. A form FAR trimmed landed on whole bays under its target and misses nothing.
            stopped_short = development["binding"] != "far" and still_short > 0.0
            if cut_area > 0.0 or stopped_short:
                development["envelope_cut"] = {"floor_area_m2": cut_area, "still_short_m2": still_short}
        return group_floors, development, room, cut, form, inside

    def sites_with_floors(self, some_floors):
        """(S,) bool: the drawn sites on which the plates of *some_floors* draw at least a module (its smallest). A module can be
        kept and draw nothing, when it is narrower than a plate may be; a plate can reach a few centimeters into the next site."""
        areas = np.zeros(len(self.drawn_site_polygons))
        for floor in some_floors:
            for _p, poly in self.polygons_of(floor):
                areas += shapely.area(shapely.intersection(self.drawn_site_polygons, poly))
            if (areas >= self.smallest).all():
                break                                      # every site has floors: the floors above need no drawing
        return areas >= self.smallest

    def empty_sites_of(self, plan_floors):
        """With the rules over all drawn sites as one plot, the sites where the form draws no floor although the envelope holds
        some (the other sites took up the coverage or FAR first); None with rules per site or fewer than two sites."""
        if not self.pooled:
            return None
        empty = self.sites_with_envelope & ~self.sites_with_floors(plan_floors)
        return [site.name for site, is_empty in zip(self.drawn_sites, empty) if is_empty]

    def planned(self, plan_settings, with_room=True):
        """The massing of *plan_settings* (the plan's own settings, or the same with another step of height or spread): its
        floors, its development figures, the extra and cut masks ((F, B)) and, with rules per site, what the transfer needs of
        each site (its form, extra and envelope masks, its coverage cap, whether it receives)."""
        if not self.sites:
            plan_floors, development, room, cut, _form, _inside = self.developed(
                self.full_fill, plan_settings, self.uncapped_fill, self.mask_of(self.site_base), self.site_base,
                float(self.footprint.area), with_room)
            development["sites"] = None
            development["empty_sites"] = self.empty_sites_of(plan_floors)
            return plan_floors, development, room, cut, []
        envelope_all = self.envelope_all
        form, inside, room, cut = (np.zeros_like(envelope_all) for _ in range(4))
        per_site, site_runs, floors_of_sites = [], [], []
        for index, site in enumerate(self.sites):
            rules = (plan_settings.site_rules or {}).get(site.name)
            values = ({"floor_area_ratio": plan_settings.floor_area_ratio, "site_coverage": plan_settings.site_coverage,
                       "height_limit": plan_settings.height_limit} if rules is None
                      else rules.model_dump(include={"floor_area_ratio", "site_coverage", "height_limit"}))
            in_site = self.site_of_bay == index
            limit = values["height_limit"]
            under = np.array([limit is None or f.zt <= self.z0 + limit + 1e-6 for f in self.base])
            plot = under[:, None] & in_site[None, :]
            group_full = self.relabel_all(envelope_all & plot)
            group_settings = plan_settings.model_copy(update={**values, "plot_area": self.site_areas[index]})
            group_floors, site_development, site_room, site_cut, site_form, site_inside = self.developed(
                group_full, group_settings, functools.partial(self.uncapped_fill, index),
                self.max_volume_all & plot, self.site_base, self.site_areas[index], with_room)
            site_reached = self.mask_of(group_floors)
            floors_of_sites.append(group_floors)
            form |= site_form
            inside |= site_inside
            room |= site_room
            cut |= site_cut
            per_site.append({"name": site.name, **{key: site_development[key] for key in _SITE_FIGURES}})
            site_runs.append({"reached": site_reached, "room": site_room, "envelope": self.mask_of(group_full),
                              "cap": site_development["footprint_cap"], "receives": rules is None or rules.receives})
        # Each site's plates as it has them alone: the sites' figures are measured on them. Labelling the sites' bays together
        # would join plates across the line between two sites (drawing pieces a site alone leaves out as too narrow), and a
        # second narrow-part pass would drop modules a site's own pass kept.
        plan_floors = mg.floors_side_by_side(self.base, floors_of_sites)
        development = summed_development(per_site, plan_settings, float(self.footprint.area), self.stack_figures(self.base, form))
        development["within_rules"] = {"floor_area_m2": float(sum(site["within_rules"]["floor_area_m2"] for site in per_site)),
                                       **self.stack_figures(self.base, inside)}
        development["sites"] = per_site
        development["empty_sites"] = None
        return plan_floors, development, room, cut, site_runs

    def transfer(self, development, room, site_runs):
        """Rules per site: what the sites short of FAR miss, moved onto the extra of the sites that receive (the most extra
        first). Writes ``development["transfer"]``, each site's ``received_m2`` and remaining room, and what still counts as short
        of the FAR of all sites; returns the modules received and the room left ((F, B) masks)."""
        settings, bay_area = self.settings, self.bay_area
        received = np.zeros_like(room)
        per_site = development["sites"]
        shorts = [site["counted_short_m2"] or 0.0 for site in per_site]
        remaining = total_short = float(sum(shorts))
        for site in per_site:
            site["received_m2"] = 0.0
        receivers = sorted((i for i, run in enumerate(site_runs)
                            if run["receives"] and shorts[i] == 0.0 and per_site[i]["room_floor_area_m2"] > 0.0),
                           key=lambda i: -per_site[i]["room_floor_area_m2"])
        for i in receivers:
            if remaining < 0.5 * self.smallest:
                break
            run = site_runs[i]
            give = min(remaining, per_site[i]["room_floor_area_m2"])
            grown = mg.grow_bays(run["reached"], run["envelope"], bay_area, self.bay_depth,
                                 float((run["reached"] * bay_area).sum()) + give, run["cap"], settings.keep_side) & ~run["reached"]
            area = self.drawn_modules(self.base, grown, "received")[1]
            received |= grown
            per_site[i]["received_m2"] = area
            per_site[i]["room_floor_area_m2"] = self.drawn_modules(self.base, run["room"] & ~grown, "room")[1]
            remaining = max(0.0, remaining - area)
        development["room_floor_area_m2"] = float(sum(site["room_floor_area_m2"] for site in per_site))
        received_total = float(sum(site["received_m2"] for site in per_site))
        still_short = max(0.0, total_short - received_total)
        development["transfer"] = {"short_m2": total_short, "received_m2": received_total, "still_short_m2": still_short}
        development["counted_short_m2"] = counted_short(development["floor_area_target"], still_short, settings.min_plate_dimension ** 2)
        return received, room & ~received
