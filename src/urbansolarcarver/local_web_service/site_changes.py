"""Save the drawn sites and the heights of a project, and build what they make.

site_input.py says what the sites and the heights are.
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
    project_json = store.read_project_json(name)
    return SitesReply(source=project_json.max_volume_source, sites=project_json.sites, joined_bounds=joined_bounds(store, name),
                      grid_plan=project_config.stored_grid_plan(store, name), heights=project_json.heights, overlaps=site_overlaps(project_json.sites))


def _volumes_of(entries: list[SiteJson], heights: HeightsJson) -> list[Site]:
    return [site_of(entry, heights) for entry in entries]


def save_sites(store: ProjectStore, name: str, entries: list[SiteJson]) -> SitesReply:
    """Store the whole list of sites; while the project uses them, build the joined max volume again when a site's volume changed
    (a change of base heights alone keeps it, and the analysis stays current) and write the kept volume. ProjectError 422 names every
    site that cannot make a volume, and every new overlap (refused_overlaps), and then nothing changes."""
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
    """Store the max height and the base height of the sites; ProjectError 422 names every site the new heights refuse, and then
    nothing changes. A change of the max height builds the maximum volume again (everything goes out of date); a change of the base
    height writes the kept volume only (thresholding goes out of date)."""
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
    """Build what the stored sites and heights make while the project uses them, and write project.json and config.yaml; the test
    surfaces picked on the sites of *volumes_before* follow them."""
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
    """Make the maximum volume from the sites or from the mesh files, building the joined file from that input (none when it is
    empty); the other input's data stays. Nothing changes when the source is already *source*. ProjectError 422 names every site
    the stored heights refuse when switching to the sites, and then nothing changes."""
    with store.project_lock(name):
        project_json = store.read_project_json(name)
        if project_json.max_volume_source == source:
            return sites_reply(store, name)
        if source == "sites":
            # The heights were not checked against the sites while the mesh was the source (set_heights)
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
    """Write the joined max volume from the sites, or remove it when there is none; ProjectError 500 when it cannot be built."""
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
