"""Decide which bays of the carved envelope are built under the rules.

The envelope is first filled with all bays that fit into it below the height
limit. Bays are then removed until the floor area and the footprint respect the
rules. The same calculation also gives the floor area that is left unused and
the floor area that the carving prevents.

Conventions
-----------
Lengths are in metres, areas in m². Plan coordinates are local, as in
floor_plates.py. A mask is a boolean array of shape (F, B), with F floors and B
bays. N is the number of columns.

Background
----------
The Background of floor_plates.py explains maximum volume, envelope, column,
footprint, facade, bay, plate and stack.

Site
    A piece of land whose outline the user has drawn.
Plot
    The land whose area FAR and site coverage refer to. With rules per site,
    each site is a plot, with the area inside its outline. Otherwise there is
    one plot for everything. Its area is the setting `plot_area` or, if this is
    empty, the footprint of the maximum volume.
FAR
    Floor area ratio: floor area / plot area.
Site coverage
    Share of the plot that is built on: area of all bays with at least one built
    floor / plot area.
Rules
    The limits set for a plot: the largest FAR, the largest site coverage and
    the largest height. Each can be empty.
Target
    The floor area that FAR permits: floor area ratio * plot area.
Allocation
    A number from 0 to 1 that sets how far the floor area is spread over the
    plot. 0 gives the smallest footprint with the tallest stacks. 1 gives the
    largest footprint that is allowed, with lower stacks.
Full fill
    All bays that can be built in a volume, before FAR and site coverage remove
    any.
Form
    The bays that are built under the rules.
Room
    The bays of the envelope that could still be added to the form if FAR had no
    limit. Site coverage and height still limit them. The word means spare room
    in the envelope, not a room of a building.
Cut
    The bays of the maximum volume outside the envelope that the form would need
    to reach its target. They are the floors that the carving prevents. Site
    coverage and height still limit them, so the target can be missed even with
    them.
Received floors
    Bays that are added to one site after its form is decided, to hold floor
    area that another site lacks. They are not part of the form or its plates.
Bay area
    The area of the columns of a bay, each counted by its share inside the
    footprint. Bays are removed and added by this area.
Drawn area
    The area of the plates as they are drawn. It differs from the sum of the bay
    areas, for example where a strip of bays is too narrow to be drawn. FAR is
    measured with the drawn area.
"""
from __future__ import annotations

import functools

import numpy as np
import shapely

from ..geometry import floor_plates as mg
from ..settings.stage_settings import MassingSettings

# Largest number of batches of bays that `to_the_drawn_target` puts back. Each
# batch draws the plates again.
MAX_REFILL_ROUNDS = 12

# Figures that `planned` gives for each site, if the rules are per site.
_SITE_FIGURES = ("plot_area", "floor_area_target", "footprint_cap", "capacity_m2", "capacity_footprint_m2", "capacity_storeys",
                 "footprint_m2", "storeys", "height_m",
                 "binding", "floor_area_m2", "counted_short_m2", "room_floor_area_m2", "envelope_cut", "within_rules")

# A form that misses less than this share of its target counts as complete.
NEGLIGIBLE_SHORT_SHARE = 0.005


def prism_name(prefix, floor, plate, count):
    """Return the name of a mesh in room.obj, outside.obj or received.obj.

    `count` makes the name unique. A plate can have several pieces, and with
    rules per site the numbers of the plates start again on each site.
    """
    return f"{prefix}_floor_{floor}_plate_{plate}_{count}"


def under_height_limit(levels, z0, height_limit):
    """Return the floors that end at or below the height limit.

    Parameters
    ----------
    levels : list of tuple
        Bottom and top of each floor.
    z0 : float
        Height from which the limit is measured.
    height_limit : float or None
        Largest height above `z0`. None for no limit.

    Returns
    -------
    list of tuple
        The floors that remain.
    """
    if height_limit is None:
        return list(levels)
    return [(zb, zt) for zb, zt in levels if zt <= z0 + height_limit + 1e-6]


def bay_depths(bay, column_depth, n_bays):
    """Return the mean distance of the columns of each bay from its facade.

    Parameters
    ----------
    bay : ndarray of int, shape (N,)
        Bay of each column.
    column_depth : array_like, shape (N,)
        Distance of each column behind its facade.
    n_bays : int
        Number of bays.

    Returns
    -------
    ndarray, shape (B,)
        Distances in metres.
    """
    counts = np.maximum(np.bincount(bay, minlength=n_bays), 1)
    return np.bincount(bay, weights=np.asarray(column_depth, dtype=np.float64), minlength=n_bays) / counts


def short_of(group):
    """Return by how much the floor area falls short of the target, in m².

    `group` holds the figures of one plot. The result is 0 if the target is
    reached, and None if there is no target.
    """
    target = group["floor_area_target"]
    return None if target is None else max(0.0, float(target) - float(group["floor_area_m2"]))


def counted_short(target, missing, module_area):
    """Return the missing floor area, or 0 if it is too small to count.

    Parameters
    ----------
    target : float or None
        Floor area that FAR permits, in m².
    missing : float
        Floor area by which the form falls short of `target`.
    module_area : float
        Area of one square bay.

    Returns
    -------
    float or None
        0 if at most `module_area`, or less than `NEGLIGIBLE_SHORT_SHARE` of the
        target, is missing. Otherwise `missing`. None without a target.

    Notes
    -----
    Only whole bays are built, so a form that FAR limits usually ends slightly
    below the target. The app shows this result and does not decide again.
    """
    if target is None:
        return None
    return 0.0 if missing <= module_area or missing < NEGLIGIBLE_SHORT_SHARE * target else float(missing)


def smallest_bay_area(bay_area):
    """Return the area of the smallest bay, in m².

    Bays without area are ignored. The result is 0 if no bay has an area. If
    less than half of this area is missing from a target, no more bays are
    added.
    """
    return float(np.min(bay_area[bay_area > 0])) if np.any(bay_area > 0) else 0.0


def trimmed_to_the_rules(floors, settings, *, bay_area, bay_depth, relabel, drawn_area, uncapped, footprint_area):
    """Remove bays until FAR and site coverage are respected.

    Parameters
    ----------
    floors : list of Floor
        Full fill of the envelope under the height limit.
    settings : MassingSettings
        Rules of the plot.
    bay_area, bay_depth : ndarray, shape (B,)
        Area of each bay, and its distance behind its facade.
    relabel : callable
        Returns the floors for a mask (see `MassingPlan.relabel_on`).
    drawn_area : callable
        Returns the drawn area of a list of floors.
    uncapped : callable
        Returns the full fill without the height limit.
    footprint_area : float
        Plot area in m² that is used if the setting `plot_area` is empty.
        Without rules per site, it is the footprint of the maximum volume.

    Returns
    -------
    floors : list of Floor
        Floors of the form. They are not changed if neither FAR nor a site
        coverage is set.
    development : dict
        Some figures of the "development" block of plates.json. `developed` adds
        the others.

    Notes
    -----
    The figure "binding" names the rule or volume that limits the form:

    - "envelope": the full fill has less floor area than the target.
    - "height_limit": the same, but the target would be reached without the
      height limit. Without a target, and if the site coverage removes nothing:
      the envelope has floors above the height limit.
    - "coverage": the site coverage keeps the floor area below the target.
      Without a target: the site coverage removes bays.
    - "far": bays are removed to keep to the target.
    - None: no rule removes bays. The form is the full fill of the envelope.

    These comparisons use bay areas and not drawn areas.
    """
    n_bays = len(bay_area)
    kept = np.array([f.kept_bays for f in floors], dtype=bool).reshape(len(floors), n_bays)
    plot = footprint_area if settings.plot_area is None else settings.plot_area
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
        # If neither FAR nor site coverage limits the form, the height limit
        # does, provided that the envelope has floors above it.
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
    """Bring the drawn area close to the target without exceeding it.

    `trim_bays` counts bay areas. The drawn area can therefore be above or below
    the target after it.

    Parameters
    ----------
    trimmed : ndarray of bool, shape (F, B)
        Bays that are left after trimming.
    removed : list of tuple
        Floor and bay of each bay that trimming removed, in this order.
    floors : list of Floor
        Floors of `trimmed`.
    target : float
        Largest drawn area in m².
    footprint_cap : float
        Largest footprint in m² that the site coverage allows.
    bay_area, bay_depth : ndarray, shape (B,)
        Area of each bay, and its distance behind its facade.
    keep_side : str
        "frontage" or "interior" (see `trim_bays`).
    relabel, drawn_area : callable
        As in `trimmed_to_the_rules`.

    Returns
    -------
    list of Floor
        Floors of the form.

    Notes
    -----
    1. While the drawn area is above the target, the top bay of the tallest
       stack is removed.
    2. The bays in `removed` are put back in the reverse order, in batches as
       large as the missing floor area. If a batch exceeds the target, its last
       bays are taken out again. The first bay that did not fit is not tried
       again, but those after it are.

    A bay that would start a new stack is put back only if the footprint stays
    within `footprint_cap`. The smaller footprint that `allocation` asks for can
    be exceeded here.

    A bay can be in a strip that is too narrow to be drawn. It stays in the
    mask, because a bay beside it can later make the strip wide enough.
    """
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
                    continue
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
            # Leave out the first bay that exceeds the target, and try those
            # after it again. A smaller one can still fit.
            to_put_back = tried[len(batch) + 1:] + to_put_back
        if batch:
            mask, floors, area = candidate, candidate_floors, candidate_area
    return floors


def site_polygons(sites, origin):
    """Return the outline of each site in local coordinates.

    Parameters
    ----------
    sites : list
        Sites of the setting `development_sites`.
    origin : ndarray
        Origin of the voxel grid in the coordinates of the model.

    Returns
    -------
    list of Polygon
        One polygon per site, with its holes cut out.
    """
    shift = np.asarray(origin[:2], dtype=np.float64)
    return [shapely.Polygon(np.asarray(site.outline, dtype=np.float64)[:, :2] - shift,
                            [np.asarray(hole, dtype=np.float64)[:, :2] - shift for hole in site.holes]) for site in sites]


def bays_by_site(polygons, xy, bay, n_bays):
    """Return the site of each bay.

    A bay belongs to the site that contains the mean of its column centres. If
    no site contains it, the nearest one is taken.

    Parameters
    ----------
    polygons : list of Polygon
        Result of `site_polygons`.
    xy : ndarray, shape (N, 2)
        Centres of the columns.
    bay : ndarray of int, shape (N,)
        Bay of each column.
    n_bays : int
        Number of bays.

    Returns
    -------
    ndarray of int, shape (B,)
        Index into `polygons`.
    """
    counts = np.maximum(np.bincount(bay, minlength=n_bays), 1)
    centres = np.stack([np.bincount(bay, weights=xy[:, k], minlength=n_bays) / counts for k in range(2)], axis=1)
    points = shapely.points(centres)
    distance = np.stack([shapely.distance(polygon, points) for polygon in polygons], axis=1)
    return np.argmin(distance, axis=1)


def summed_development(per_site, settings, footprint_area, form_figures):
    """Return the figures of all sites together.

    Parameters
    ----------
    per_site : list of dict
        Figures of each site.
    settings : MassingSettings
        Settings of the stage.
    footprint_area : float
        Footprint of the maximum volume.
    form_figures : dict
        Result of `MassingPlan.stack_figures` for the forms of all sites.

    Returns
    -------
    dict
        Areas are sums over the sites, except the footprints of the maximum
        volume and of the form. The target and the largest footprint are None if
        one of the sites has none. `counted_short_m2` is 0 if the sum is too
        small to count, and None without a target (see `counted_short`).
        "binding" is None if the sites are limited by different rules.
    """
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
    """Bays and floors of one envelope, from which a form can be built.

    The bays are the same for all rules. `planned` can therefore be called again
    for another value of `allocation`.

    Parameters
    ----------
    settings : MassingSettings
        Settings of the stage.
    cells_ij : ndarray of int, shape (N, 2)
        Indices of the columns in the grid.
    xy : ndarray, shape (N, 2)
        Centres of the columns.
    bay : ndarray of int, shape (N,)
        Bay of each column.
    column_share : ndarray, shape (N,)
        Share of each column inside the footprint.
    bay_columns : ndarray, shape (B,)
        Number of columns of each bay, each counted by its share.
    bay_depth : ndarray, shape (B,)
        Distance of each bay behind its facade.
    bay_shapes : list
        Outline of each bay, from `bay_polygons`.
    occupancy, kept : ndarray of bool, shape (nx, ny, nz)
        Voxels of the maximum volume and of the envelope.
    grid_origin : ndarray, shape (3,)
        Origin of the grid in the coordinates of the model.
    voxel_size : float
        Side of a voxel.
    counted_layers, ground : ndarray of bool
        As in `build_floors`. `ground` can be None.
    footprint : Polygon or MultiPolygon
        Footprint of the maximum volume.
    z0 : float
        Lowest point of the maximum volume.
    all_levels : list of tuple
        Bottom and top of each floor up to the top of the maximum volume.

    Attributes
    ----------
    levels : list of tuple
        Floors under the height limit of `settings`.
    full_fill : list of Floor
        Full fill of the envelope on `levels`.
    base, site_base : list of Floor
        Full fill of the envelope and of the maximum volume. In the names
        `site_base`, `site_fill_on` and `site_kept`, "site" means the maximum
        volume and not a drawn site. With rules per site, `base` and `site_base`
        use `all_levels`, because each site has its own height limit. Otherwise
        both use `levels`.
    sites : list or None
        The sites, if the rules are per site.
    smallest : float
        Area of the smallest bay.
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
            # Each site is trimmed to its own rules. The floors reach up to the
            # top of the maximum volume, because each site has its own height
            # limit.
            self.base, self.site_base = self.floors_on(all_levels), self.site_fill_on(all_levels)
            self.envelope_all, self.max_volume_all = self.mask_of(self.base), self.mask_of(self.site_base)
            polygons = site_polygons(self.sites, grid_origin)
            self.site_of_bay, self.site_areas = bays_by_site(polygons, xy, bay, self.n_bays), [float(p.area) for p in polygons]
            self.relabel_all = self.relabel_on(self.base)
        else:
            self.base, self.site_base = self.full_fill, self.site_fill_on(self.levels)
        # If several sites share one set of rules, the form can leave a site
        # empty. `empty_sites_of` needs the sites on which the envelope has
        # floors.
        self.drawn_sites = settings.development_sites or []
        self.pooled = not self.sites and len(self.drawn_sites) > 1
        if self.pooled:
            self.drawn_site_polygons = site_polygons(self.drawn_sites, grid_origin)
            self.sites_with_envelope = self.sites_with_floors(self.full_fill)


    def _fill(self, inside, floor_levels):
        """Return the full fill of the voxels `inside` on the given floors."""
        settings = self.settings
        return mg.build_floors(self.cells_ij, self.bay, self.occupancy, inside, self.grid_origin[2], self.voxel_size, floor_levels,
                               settings.plate_tolerance, settings.plate_stacking, settings.min_plate_dimension,
                               counted_layers=self.counted_layers, column_share=self.column_share, ground=self.ground)

    def floors_on(self, floor_levels):
        """Return the full fill of the envelope on the given floors."""
        return self._fill(self.kept, floor_levels)

    def site_fill_on(self, floor_levels):
        """Return the full fill of the maximum volume on the given floors."""
        return self._fill(self.occupancy, floor_levels)

    def relabel_on(self, base):
        """Return a function that gives the floors for a mask.

        The mask selects bays of the floors `base`.
        """
        def relabel(kept_bays):
            # `with_kept_bays` tests the support again on all floors, and the
            # width on the floors that lose bays.
            settings = self.settings
            return mg.with_kept_bays(base, kept_bays, self.cells_ij, self.bay, self.grid_shape,
                                     max(1, int(round(settings.min_plate_dimension / self.voxel_size))), self.column_share,
                                     self.bay_columns, stacking=settings.plate_stacking)
        return relabel

    def mask_of(self, some_floors):
        """Return the mask of the bays that are built on the given floors."""
        return np.array([f.kept_bays for f in some_floors], dtype=bool).reshape(len(some_floors), self.n_bays)

    def uncapped_fill(self, site_index=None):
        """Return the full fill of the envelope without the height limit.

        With `site_index`, only the bays of this site are used. Each result is
        stored, because every value of `allocation` needs it.
        """
        if site_index not in self._uncapped_fills:
            if site_index is None:
                fill = self.floors_on(self.all_levels)
            else:
                fill = self.relabel_all(self.envelope_all & (self.site_of_bay == site_index)[None, :])
            self._uncapped_fills[site_index] = fill
        return self._uncapped_fills[site_index]


    def polygons_of(self, floor):
        """Return each piece of the plates of a floor, with its plate number.

        Pieces of the same plate have the same number.
        """
        return [(p, poly) for p in range(int(floor.plate.max()) + 1)
                for poly in mg.plate_polygons(self.cells_ij, floor.plate == p, floor.plate != p, self.voxel_size, self.footprint,
                                              min_dimension=self.settings.min_plate_dimension, bay=self.bay,
                                              bay_shapes=self.bay_shapes)]

    def drawn_areas(self, some_floors):
        """Return the drawn area of each floor, in m²."""
        return [sum(float(poly.area) for _p, poly in self.polygons_of(floor)) for floor in some_floors]

    def drawn_area(self, some_floors):
        """Return the drawn area of all given floors together, in m²."""
        return float(sum(self.drawn_areas(some_floors)))

    def _floors_of_each_site(self, base, mask):
        """Return the floors of `base` with the bays of a mask, for each site.

        With rules per site, each site has a list of its own, so that no plate
        reaches over two sites. Otherwise there is one list. Sites without bays
        in the mask are left out.
        """
        masks = [mask] if not self.sites else [mask & (self.site_of_bay == index)[None, :] for index in range(len(self.sites))]
        return [mg.floors_of_mask(base, part, self.cells_ij, self.bay, self.grid_shape) for part in masks if part.any()]

    def drawn_modules(self, base, mask, prefix):
        """Draw the bays of a mask as plates.

        Parameters
        ----------
        base : list of Floor
            Floors that give the heights.
        mask : ndarray of bool, shape (F, B)
            Bays to draw.
        prefix : str
            Beginning of the name of each mesh.

        Returns
        -------
        meshes : list of tuple
            Name and mesh of each piece.
        area : float
            Drawn area of all pieces, in m².
        """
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
        """Return the drawn area of the bays in `mask` on each floor, in m²."""
        areas = [0.0] * len(base)
        for floors in self._floors_of_each_site(base, mask):
            for n, floor in enumerate(floors):
                areas[n] += sum(float(poly.area) for _p, poly in self.polygons_of(floor))
        return areas

    @staticmethod
    def on_drawn_floors(mask, areas):
        """Return a mask without the floors that have no drawn area.

        All bays of such a floor are in strips that are too narrow to be drawn.
        The floor then counts neither as a storey nor for the height or the
        footprint. `areas` gives the drawn area of each floor.
        """
        return mask & (np.asarray(areas, dtype=np.float64) > 0.0)[:, None]

    def stack_figures(self, base, mask):
        """Return footprint, storeys and height of the bays of a mask.

        The storeys are the number of floors with at least one of these bays.
        The height is measured from the lowest point of the maximum volume to
        the top of the highest floor.
        """
        rows = np.flatnonzero(mask.any(axis=1))
        return {"footprint_m2": float(self.bay_area[mask.any(axis=0)].sum()),
                "storeys": int(rows.size), "height_m": float(max(base[n].zt for n in rows) - self.z0) if rows.size else 0.0}


    def developed(self, group_full, group_settings, uncapped, site_kept, site_base, footprint_area, with_room=True):
        """Build the form on one plot and calculate its figures.

        Parameters
        ----------
        group_full : list of Floor
            Full fill of the envelope on the plot.
        group_settings : MassingSettings
            Rules of the plot.
        uncapped : callable
            Returns the full fill of the plot without the height limit.
        site_kept : ndarray of bool, shape (F, B)
            Mask of the full fill of the maximum volume on the plot.
        site_base : list of Floor
            Floors that give the heights for drawing the cut. With rules per
            site, they cover all sites.
        footprint_area : float
            Plot area, if the settings have none.
        with_room : bool
            Whether to calculate the room.

        Returns
        -------
        group_floors : list of Floor
            Floors of the form.
        development : dict
            Figures of the plot.
        room, cut : ndarray of bool, shape (F, B)
            Masks of the room and of the cut.
        form, inside : ndarray of bool, shape (F, B)
            Masks of the form, and of the form with its room. Floors without
            drawn area are left out.

        Notes
        -----
        For the room, the form grows with bays of the envelope until the site
        coverage or the envelope stops it. For the cut, it grows with bays of
        the maximum volume until it reaches the target. The bays that are added
        outside the envelope are the cut. Room and cut both respect site
        coverage and the height limit.
        """
        settings, bay_area, bay_depth = self.settings, self.bay_area, self.bay_depth
        group_floors, development = trimmed_to_the_rules(
            group_full, group_settings, bay_area=bay_area, bay_depth=bay_depth, relabel=self.relabel_on(group_full),
            drawn_area=self.drawn_area, uncapped=uncapped, footprint_area=footprint_area)
        target, cap = development["floor_area_target"], development["footprint_cap"]
        # The capacity of the envelope is its drawn area, as for the form. If
        # the form is the full fill, the two figures are therefore equal.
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
            # The figure is also written without a cut, if the form counts as
            # short of its target and something other than FAR stops it.
            # Example: the maximum volume itself is too small for the target.
            stopped_short = development["binding"] != "far" and still_short > 0.0
            if cut_area > 0.0 or stopped_short:
                development["envelope_cut"] = {"floor_area_m2": cut_area, "still_short_m2": still_short}
        return group_floors, development, room, cut, form, inside

    def sites_with_floors(self, some_floors):
        """Return on which sites the given floors have a plate.

        A site counts if the plates cover part of it that is at least as large
        as the smallest bay of the plan. A smaller part can belong to a plate of
        the next site that reaches a few centimetres over the boundary.

        Returns
        -------
        ndarray of bool
            One value for each drawn site.
        """
        areas = np.zeros(len(self.drawn_site_polygons))
        for floor in some_floors:
            for _p, poly in self.polygons_of(floor):
                areas += shapely.area(shapely.intersection(self.drawn_site_polygons, poly))
            if (areas >= self.smallest).all():
                break
        return areas >= self.smallest

    def empty_sites_of(self, plan_floors):
        """Return the names of the sites that the form leaves empty.

        Only sites on which the envelope has floors are named. A site can stay
        empty if several sites share one set of rules, because the other sites
        can use up FAR or site coverage. The result is None with rules per site
        or with fewer than two sites.
        """
        if not self.pooled:
            return None
        empty = self.sites_with_envelope & ~self.sites_with_floors(plan_floors)
        return [site.name for site, is_empty in zip(self.drawn_sites, empty) if is_empty]

    def planned(self, plan_settings, with_room=True):
        """Build the form for the given settings.

        Parameters
        ----------
        plan_settings : MassingSettings
            Settings of the stage. Only `allocation` can differ from those of
            this object.
        with_room : bool
            Whether to calculate the room.

        Returns
        -------
        plan_floors : list of Floor
            Floors of the form.
        development : dict
            Figures for the "development" block of plates.json.
        room, cut : ndarray of bool, shape (F, B)
            Masks of the room and of the cut.
        site_runs : list of dict
            For each site: the masks of its form, its room and its full fill,
            its largest footprint, and whether it may receive floor area. Empty
            without rules per site.
        """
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
        # The plates of each site stay separate, because the figures of the site
        # are measured on them. Plates joined over the line between two sites
        # could contain pieces that are too narrow on one site alone.
        plan_floors = mg.floors_side_by_side(self.base, floors_of_sites)
        development = summed_development(per_site, plan_settings, float(self.footprint.area), self.stack_figures(self.base, form))
        development["within_rules"] = {"floor_area_m2": float(sum(site["within_rules"]["floor_area_m2"] for site in per_site)),
                                       **self.stack_figures(self.base, inside)}
        development["sites"] = per_site
        development["empty_sites"] = None
        return plan_floors, development, room, cut, site_runs

    def transfer(self, development, room, site_runs):
        """Build the floor area that some sites lack on sites with room.

        A site receives floor area if its setting `receives` is on and it has
        room. Its own target must count as reached (see `counted_short`), unless
        it has none. The site with the most room receives first. The added bays
        stay within its envelope, its site coverage and its height limit.

        Parameters
        ----------
        development : dict
            Figures from `planned`. The figures of the transfer are written into
            it.
        room : ndarray of bool, shape (F, B)
            Room of all sites.
        site_runs : list of dict
            Result of `planned`.

        Returns
        -------
        received : ndarray of bool, shape (F, B)
            Bays that are added.
        room : ndarray of bool, shape (F, B)
            Room that is left.
        """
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
