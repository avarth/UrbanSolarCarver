"""Sites and heights of a project, and the volumes that they give.

The maximum volume is the space that a building may fill at most. A run removes
voxels from it. A project takes it either from mesh files or from sites. In both
cases the engine reads the same file, inputs/joined/max_volume.ply.

Background
----------
Site
    A piece of land with an outline and a maximum height. Its volume reaches
    from the ground to a flat top (see sites.py).
Maximum height, base height
    Heights of a site in metres, measured from its lowest corner. A run keeps
    what is below the base height, except for some voxels at the walls (see Kept
    volume). Each of the two can be one value for all sites or a value per site.
    If the maximum volume comes from mesh files, only the base height counts. It
    is then measured from the lowest point of the mesh.
Base volume
    The part of the maximum volume below the base height. The app draws it, and
    a study can use it as the building.
Kept volume
    A simple body that contains the base volume and also reaches below the
    ground. The engine keeps all voxels with their centre inside it. A voxel at
    a wall can have its centre outside, and a run can remove it.

The name of the file with the kept volume contains a digest, which is a short
code calculated from the content. A new base height therefore gives a new path
in config.yaml, and thresholding is out of date. Preprocessing stays up to date,
because the scores do not depend on the kept volume.
"""
from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path

from shapely.geometry import Polygon

from ..geometry.io import save_mesh
from ..geometry.sites import Site, all_points, check_site, site_base_volume, site_polygon, site_rise, site_volume
from .api_models import HeightsJson, ProjectJson, SiteJson, SiteOverlap
from .criteria import KEPT_VOLUME_GLOB, KEPT_VOLUME_PATH
from .project_names import ProjectError

MAX_VOLUME_ROLE = "max_volume"
# Largest edge in metres in the mesh of sloping ground inside a site. A flat
# site does not use it. The edges are shorter if the site is less than 20 m
# wide, and can be longer above 20,000 m² (see `ground_spacing` in sites.py).
# The value does not depend on the voxel size. Otherwise a new voxel size would
# change the maximum volume.
SITE_GROUND_SPACING = 1.0
# Distance in metres from the lowest point of the sites or the mesh down to the
# lower face of the kept volume. The centres of the lowest voxels can lie below
# the maximum volume, and they must be inside the kept volume.
KEPT_VOLUME_BELOW = 2.0
BASE_VOLUME_PATH = "inputs/joined/base_volume.ply"


def uses_sites(project_json: ProjectJson) -> bool:
    """Return whether the maximum volume of a project comes from its sites."""
    return project_json.max_volume_source == "sites"


def sites_plot_area(project_json: ProjectJson) -> float:
    """Return the area of all sites in plan, without their holes, in m².

    The floor area ratio and the coverage refer to this area. Where two sites
    overlap, the common area counts twice.
    """
    return float(sum(site_polygon(site_of(entry)).area for entry in project_json.sites))


def development_sites(project_json: ProjectJson) -> list[dict]:
    """Return the names and outlines of the sites in plan.

    This is the value of the setting `development_sites`. If `rules_per_site` is
    on, massing applies the floor area ratio, coverage and height limit of each
    site inside its outline.
    """
    return [{"name": entry.name, "outline": [point[:2] for point in entry.points],
             "holes": [[point[:2] for point in hole] for hole in entry.holes]} for entry in project_json.sites]


def max_height_of(entry: SiteJson, heights: HeightsJson) -> float:
    """Return the maximum height of a site in metres.

    This is the height for all sites if the project has one. Otherwise it is the
    height of the site itself.
    """
    return heights.max.value if heights.max.for_all_sites and heights.max.value is not None else entry.height


def base_height_of(entry: SiteJson, heights: HeightsJson) -> float | None:
    """Return the base height of a site in metres, or None if it has none.

    This is the height for all sites, or that of the site itself if each site
    has its own. A height of 0 counts as none.
    """
    value = heights.base.value if heights.base.for_all_sites else entry.base_height
    return value if value else None


def site_of(entry: SiteJson, heights: HeightsJson | None = None) -> Site:
    """Return a site in the form that sites.py uses.

    Parameters
    ----------
    entry : SiteJson
    heights : HeightsJson or None
        If given, the result has the maximum height of `max_height_of`. If None,
        it has the height of the site itself.
    """
    height = entry.height if heights is None else max_height_of(entry, heights)
    return Site(entry.name, tuple(tuple(point) for point in entry.points), height,
                tuple(tuple(tuple(point) for point in hole) for hole in entry.holes))


def site_reasons(entry: SiteJson, heights: HeightsJson) -> list[str]:
    """Return the reasons why no volume can be made of a site.

    These are the reasons of `check_site`, and a base height that is not below
    the maximum height. The app checks the same rules while the user draws
    (`siteProblems` in site_geometry.ts). tests/data/site_check_cases.json has
    test cases for both.
    """
    reasons = check_site(site_of(entry, heights))
    base, top = base_height_of(entry, heights), max_height_of(entry, heights)
    if base is not None and base >= top:
        reasons.append(f"its base height ({base:g} m) must be less than its max height ({top:g} m)")
    return reasons


# Largest common area in m² that does not count as an overlap. Sites with a
# common edge can get a very small common area from rounding.
OVERLAP_AREA = 1e-3


def _outline_key(entry: SiteJson) -> tuple:
    """Return the outline and the holes of a site in plan, to compare them."""
    return (tuple(tuple(point[:2]) for point in entry.points), tuple(tuple(tuple(point[:2]) for point in hole) for hole in entry.holes))


def refused_overlaps(before: list[SiteJson], entries: list[SiteJson]) -> list[str]:
    """Return one sentence for each overlap that a change of the sites causes.

    An overlap is allowed if the outline and the holes of both sites were
    already stored. Only the plan is compared. A project that already has
    overlapping sites can therefore still be saved. Two sites with the same
    stored outline are allowed too.

    Parameters
    ----------
    before, entries : list of SiteJson
        Sites before and after the change.
    """
    unchanged = {_outline_key(entry) for entry in before}
    sentences = []
    for overlap in site_overlaps(entries):
        first, second = entries[overlap.first], entries[overlap.second]
        if _outline_key(first) in unchanged and _outline_key(second) in unchanged:
            continue
        sentences.append(f"{first.name} lies inside {second.name}: draw a hole in {second.name} instead." if overlap.inside
                         else f"{first.name} and {second.name} overlap: sites may share an edge, not an area.")
    return sentences


def site_overlaps(entries: list[SiteJson]) -> list[SiteOverlap]:
    """Return the pairs of sites that overlap in plan.

    A site in a hole of another one does not overlap it. Sites with an outline
    or a hole that is not valid are left out. The heights of the sites do not
    matter.
    """
    polygons = []
    for index, entry in enumerate(entries):
        site = site_of(entry)
        if not check_site(Site(site.name, site.points, site_rise(site) + 1.0, site.holes)):
            polygons.append((index, site_polygon(site)))
    overlaps = []
    for position, (first, polygon) in enumerate(polygons):
        for second, other in polygons[position + 1:]:
            if not polygon.intersects(other) or polygon.intersection(other).area <= OVERLAP_AREA:
                continue
            if other.contains(Polygon(polygon.exterior)):
                overlaps.append(SiteOverlap(first=first, second=second, inside=True))
            elif polygon.contains(Polygon(other.exterior)):
                overlaps.append(SiteOverlap(first=second, second=first, inside=True))
            else:
                overlaps.append(SiteOverlap(first=first, second=second, inside=False))
    return overlaps


def base_volume_path(store, name: str) -> Path:
    """Return the file with the base volume.

    Raises
    ------
    ProjectError
        With status 404 if there is none, for example without a base height.
    """
    path = store.open(name) / BASE_VOLUME_PATH
    if not path.is_file():
        raise ProjectError("The project has no base height.", status_code=404)
    return path


def joined_max_volume_path(store, name: str) -> Path:
    """Return the file with the maximum volume.

    Raises
    ------
    ProjectError
        With status 404 if the project has no maximum volume.
    """
    path = store.open(name) / "inputs" / "joined" / "max_volume.ply"
    if not path.is_file():
        raise ProjectError("The project has no maximum volume yet.", status_code=404)
    return path


def refused_sites(entries: list[SiteJson], heights: HeightsJson | None = None) -> list[str]:
    """Return one sentence for each site of which no volume can be made.

    An example is "Site 2: the outline crosses itself.". Without `heights`, each
    site has its own maximum height and no base height.
    """
    heights = HeightsJson() if heights is None else heights
    return [f"{entry.name}: {'; '.join(reasons)}." for entry in entries if (reasons := site_reasons(entry, heights))]


def refuse_mesh_files_while_sites(project_json: ProjectJson, role: str) -> None:
    """Refuse a mesh file for the maximum volume if this comes from the sites.

    Raises
    ------
    ProjectError
        With status 422.
    """
    if role == MAX_VOLUME_ROLE and uses_sites(project_json):
        raise ProjectError("This project makes its maximum volume from its sites: choose the maximum volume input first to add files.",
                           status_code=422)


def _kept_volume_mesh(project_folder: Path, project_json: ProjectJson):
    """Return the kept volume as a mesh, or None if there is none.

    With sites, it is a prism over each site that has a base height. With mesh
    files, it is a box around the maximum volume up to the base height. There is
    none without a base height or without a maximum volume.
    """
    import trimesh

    heights = project_json.heights
    if uses_sites(project_json):
        entries = [(entry, base) for entry in project_json.sites if (base := base_height_of(entry, heights)) is not None]
        if not entries:
            return None
        # Below the ground of all sites, as `site_base_volume` needs it.
        bottom = min(float(all_points(site_of(entry))[:, 2].min()) for entry in project_json.sites) - KEPT_VOLUME_BELOW
        return trimesh.util.concatenate([site_base_volume(site_of(entry, heights), base, bottom) for entry, base in entries])
    base = heights.base.value
    joined = project_folder / "inputs" / "joined" / "max_volume.ply"
    if not base or not joined.is_file():
        return None
    low, high = trimesh.load(str(joined), force="mesh").bounds
    box = trimesh.creation.box(bounds=[[low[0] - 1.0, low[1] - 1.0, low[2] - KEPT_VOLUME_BELOW], [high[0] + 1.0, high[1] + 1.0, low[2] + base]])
    return box


def _base_volume_mesh(project_folder: Path, project_json: ProjectJson):
    """Return the base volume as a closed mesh, or None if there is none.

    Sites of which no volume can be made are left out.
    """
    import trimesh

    heights = project_json.heights
    if uses_sites(project_json):
        parts = []
        for entry in project_json.sites:
            base = base_height_of(entry, heights)
            if base is None or check_site(site_of(entry, heights)):
                continue
            site = site_of(entry, heights)
            # As in `site_base_volume`, which makes the kept volume.
            level = float(all_points(site)[:, 2].min()) + base
            parts.append(site_volume(site, SITE_GROUND_SPACING).slice_plane([0.0, 0.0, level], [0.0, 0.0, -1.0], cap=True))
        parts = [part for part in parts if len(part.faces)]
        return trimesh.util.concatenate(parts) if parts else None
    joined = project_folder / "inputs" / "joined" / "max_volume.ply"
    if not heights.base.value or not joined.is_file():
        return None
    mesh = trimesh.load(str(joined), force="mesh")
    cut = mesh.slice_plane([0.0, 0.0, float(mesh.bounds[0][2]) + heights.base.value], [0.0, 0.0, -1.0], cap=True)
    return cut if len(cut.faces) else None


def _write_base_volume(project_folder: Path, project_json: ProjectJson) -> None:
    """Write the file with the base volume, or delete it if there is none.

    The file is also deleted if the volume cannot be cut. A study of the base
    volume is then refused. A run does not need the file, because it reads the
    kept volume.
    """
    path = project_folder / BASE_VOLUME_PATH
    try:
        mesh = _base_volume_mesh(project_folder, project_json)
    except Exception:       # noqa: BLE001
        mesh = None
    if mesh is None:
        path.unlink(missing_ok=True)
        return
    descriptor, temporary_name = tempfile.mkstemp(dir=path.parent, prefix="base-", suffix=".tmp.ply")
    os.close(descriptor)
    try:
        save_mesh(mesh, temporary_name)
        os.replace(temporary_name, path)
    finally:
        Path(temporary_name).unlink(missing_ok=True)


def update_kept_volume(project_folder: Path, project_json: ProjectJson) -> bool:
    """Write the files with the kept volume and the base volume.

    Without a base height or a maximum volume, both are deleted. If the result
    is True, the caller must call `update_optional_paths` in project_config.py.
    It writes the path of the kept volume to config.yaml.

    Returns
    -------
    bool
        Whether config.yaml must name another file for the kept volume, or none
        any more.
    """
    joined_folder = project_folder / "inputs" / "joined"
    if joined_folder.is_dir():
        _write_base_volume(project_folder, project_json)
    earlier = sorted(joined_folder.glob(KEPT_VOLUME_GLOB))
    mesh = _kept_volume_mesh(project_folder, project_json)
    if mesh is None:
        for path in earlier:
            path.unlink(missing_ok=True)
        return bool(earlier)
    joined_folder.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(dir=joined_folder, prefix="kept-", suffix=".tmp.ply")
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    try:
        save_mesh(mesh, str(temporary_path))
        digest = hashlib.sha256(temporary_path.read_bytes()).hexdigest()[:12]
        target = project_folder / KEPT_VOLUME_PATH.format(digest=digest)
        if target in earlier:
            return False
        os.replace(temporary_path, target)
    finally:
        temporary_path.unlink(missing_ok=True)
    for path in earlier:
        path.unlink(missing_ok=True)
    return True
