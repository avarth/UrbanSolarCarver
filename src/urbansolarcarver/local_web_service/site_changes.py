"""Change the sites and heights of a project, and build its maximum volume.

site_input.py explains the sites, the heights and the kept volume.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from ..geometry.io import save_mesh
from ..geometry.sites import Site, sites_volume
from . import project_config, surface_sets
from .api_models import HeightsJson, MaxVolumeSource, ProjectJson, SiteJson, SitesReply
from .joined_files import joined_bounds, load_stored_meshes, replace_joined_file, write_joined_temporary_file
from .picked_surfaces import follow_sites
from .projects import ProjectError, ProjectStore
from .site_input import MAX_VOLUME_ROLE, SITE_GROUND_SPACING, refused_overlaps, refused_sites, site_of, site_overlaps, update_kept_volume, uses_sites


def sites_reply(store: ProjectStore, name: str) -> SitesReply:
    """Return the sites and heights of a project.

    The reply also has the overlaps, and the bounds and the voxel grid of the
    maximum volume.
    """
    project_json = store.read_project_json(name)
    return SitesReply(source=project_json.max_volume_source, sites=project_json.sites, joined_bounds=joined_bounds(store, name),
                      grid_plan=project_config.stored_grid_plan(store, name), heights=project_json.heights, overlaps=site_overlaps(project_json.sites))


def _volumes_of(entries: list[SiteJson], heights: HeightsJson) -> list[Site]:
    """Return the sites with their maximum heights, as sites.py uses them."""
    return [site_of(entry, heights) for entry in entries]


def save_sites(store: ProjectStore, name: str, entries: list[SiteJson]) -> SitesReply:
    """Replace all sites of a project.

    If the project uses the sites, a change of their volumes or their order
    changes the maximum volume. All results are then out of date. A new name
    puts only massing out of date, because the mesh stays the same. A new base
    height puts thresholding and the later stages out of date. The sites are
    checked even if the project uses mesh files.

    Raises
    ------
    ProjectError
        With status 422 if no volume can be made of a site or if the change
        makes two sites overlap. With 500 if the maximum volume cannot be built.
        Nothing is changed in these cases.

        Also with 422 if a criterion or a study uses a picked surface set
        together with a set that cannot be read. The file of the maximum volume
        is then replaced already, but the new sites are not stored.
    """
    with store.project_lock(name):
        project_json = store.read_project_json(name)
        refused = refused_sites(entries, project_json.heights) or refused_overlaps(project_json.sites, entries)
        if refused:
            raise ProjectError(" ".join(refused), status_code=422)
        project_folder = store.open(name)
        if [entry.model_dump() for entry in entries] == [entry.model_dump() for entry in project_json.sites]:
            return sites_reply(store, name)
        volumes_before = _volumes_of(project_json.sites, project_json.heights)
        project_json.sites = list(entries)
        _apply(store, name, project_folder, project_json, volumes_before)
    return sites_reply(store, name)


def set_heights(store: ProjectStore, name: str, heights: HeightsJson) -> SitesReply:
    """Replace the maximum height and the base height of a project.

    A new maximum height of the sites changes the maximum volume, which puts all
    results out of date. A new base height puts thresholding and the later
    stages out of date, but not preprocessing. If the project uses mesh files,
    the heights are not checked against the sites.

    Raises
    ------
    ProjectError
        With status 422 if no volume can be made of a site with these heights.
        Nothing is changed then. See `save_sites` for the other errors.
    """
    with store.project_lock(name):
        project_json = store.read_project_json(name)
        if heights.model_dump() == project_json.heights.model_dump():
            return sites_reply(store, name)
        if uses_sites(project_json):
            refused = refused_sites(project_json.sites, heights)
            if refused:
                raise ProjectError(" ".join(refused), status_code=422)
        project_folder = store.open(name)
        volumes_before = _volumes_of(project_json.sites, project_json.heights)
        project_json.heights = heights
        _apply(store, name, project_folder, project_json, volumes_before)
    return sites_reply(store, name)


def _apply(store: ProjectStore, name: str, project_folder: Path, project_json: ProjectJson, volumes_before: list[Site]) -> None:
    """Build the volumes after a change of sites or heights, and save all.

    The picks of test surfaces on the sites are moved to the new volumes (see
    `follow_sites` in picked_surfaces.py).

    Parameters
    ----------
    store : ProjectStore
    name : str
    project_folder : Path
    project_json : ProjectJson
        With the new sites and heights.
    volumes_before : list of Site
        Sites before the change, with their maximum heights.
    """
    volumes = _volumes_of(project_json.sites, project_json.heights)
    if uses_sites(project_json) and volumes_before != volumes:
        _build_joined_from_sites(store, project_folder, project_json)
        follow_sites(project_json, volumes_before, volumes)
        surface_sets.rebuild_picked_sets(project_folder, project_json)
        project_json.inputs_revision += 1
    update_kept_volume(project_folder, project_json)
    store.write_project_json(name, project_json)
    project_config.update_optional_paths(store, project_folder, name)


def set_max_volume_source(store: ProjectStore, name: str, source: MaxVolumeSource) -> SitesReply:
    """Take the maximum volume of a project from its sites or its mesh files.

    The data of the other source is kept. If the new source is empty, the
    project has no maximum volume.

    Raises
    ------
    ProjectError
        With status 422 if no volume can be made of a site with the stored
        heights, or if a mesh file cannot be read. With 500 if the maximum
        volume cannot be built. Nothing is changed in these cases.

        Also with 422 if a criterion or a study uses a picked surface set
        together with a set that cannot be read. The file of the maximum volume
        is then replaced already, but the source is not changed in project.json.
    """
    with store.project_lock(name):
        project_json = store.read_project_json(name)
        if project_json.max_volume_source == source:
            return sites_reply(store, name)
        if source == "sites":
            # `set_heights` does not check the sites while the project uses mesh
            # files.
            refused = refused_sites(project_json.sites, project_json.heights)
            if refused:
                raise ProjectError(" ".join(refused), status_code=422)
        project_folder = store.open(name)
        project_json.max_volume_source = source
        if source == "sites":
            _build_joined_from_sites(store, project_folder, project_json)
        else:
            file_names = list(project_json.input_files.get(MAX_VOLUME_ROLE, {}))
            meshes = load_stored_meshes(project_folder, MAX_VOLUME_ROLE, file_names)
            temporary_path = write_joined_temporary_file(project_folder, MAX_VOLUME_ROLE, [meshes[n] for n in sorted(meshes)])
            try:
                replace_joined_file(project_folder, MAX_VOLUME_ROLE, temporary_path)
            finally:
                if temporary_path is not None:
                    temporary_path.unlink(missing_ok=True)
        surface_sets.rebuild_picked_sets(project_folder, project_json)
        project_json.inputs_revision += 1
        update_kept_volume(project_folder, project_json)
        store.write_project_json(name, project_json)
        project_config.update_optional_paths(store, project_folder, name)
    return sites_reply(store, name)


def _build_joined_from_sites(store: ProjectStore, project_folder: Path, project_json: ProjectJson) -> None:
    """Write the file with the maximum volume, made from the sites.

    Without sites, the file is deleted.

    Raises
    ------
    ProjectError
        With status 500 if the volume cannot be built.
    """
    joined_folder = project_folder / "inputs" / "joined"
    if not project_json.sites:
        replace_joined_file(project_folder, MAX_VOLUME_ROLE, None)
        return
    descriptor, temporary_name = tempfile.mkstemp(dir=joined_folder, prefix=f"{MAX_VOLUME_ROLE}-", suffix=".tmp.ply")
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    try:
        try:
            save_mesh(sites_volume(_volumes_of(project_json.sites, project_json.heights), SITE_GROUND_SPACING), str(temporary_path))
        except Exception as error:
            raise ProjectError(f"The maximum volume could not be built from the sites: {error}", status_code=500) from error
        replace_joined_file(project_folder, MAX_VOLUME_ROLE, temporary_path)
    finally:
        temporary_path.unlink(missing_ok=True)
