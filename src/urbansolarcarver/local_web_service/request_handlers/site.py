"""Requests about what stands on and around the site.

These are the sites, the drawn context blocks, the distant features and the
heights.
"""
from __future__ import annotations

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import FileResponse

from .. import context_block_changes, context_blocks, site_changes, site_import, site_input, view_feature_changes, view_features
from ..api_models import (
    ContextBlocksReply, ContextBlocksRequest, HeightsJson, MaxVolumeSourceRequest, OutlinesReply, SitesReply, SitesRequest,
    TerrainHeightsReply, TerrainHeightsRequest, ViewFeaturesBody, ViewFeaturesReply,
)
from .shared import ERROR_RESPONSES, NO_CACHE, ProjectsFolderInUse


def build_router(folder_in_use: ProjectsFolderInUse) -> APIRouter:
    """Return the routes of this file."""
    router = APIRouter()

    @router.get("/projects/{name}/sites", responses=ERROR_RESPONSES)
    def sites(name: str) -> SitesReply:
        """What the maximum volume is made from (the mesh files or the sites), the sites, and the joined max volume's bounds and grid."""
        return site_changes.sites_reply(folder_in_use.store, name)

    @router.get("/projects/{name}/max-volume", responses=ERROR_RESPONSES)
    def joined_max_volume(name: str) -> FileResponse:
        """The joined max volume the engine carves (built from the mesh files or from the sites); 404 before there is one."""
        path = site_input.joined_max_volume_path(folder_in_use.store, name)
        return FileResponse(path, headers=NO_CACHE)

    @router.get("/projects/{name}/base-volume", responses=ERROR_RESPONSES)
    def base_volume(name: str) -> FileResponse:
        """The part of the maximum volume below the base heights, which the view draws solid; 404 without a base height."""
        path = site_input.base_volume_path(folder_in_use.store, name)
        return FileResponse(path, headers=NO_CACHE)

    @router.put("/projects/{name}/sites", responses=ERROR_RESPONSES)
    def save_sites(name: str, request: SitesRequest) -> SitesReply:
        """Store the whole list of sites; while the maximum volume is made from them, it is built again (the criteria go out of date).
        422 names every site that cannot make a volume, and nothing is stored."""
        with folder_in_use.writable_project(name) as store:
            return site_changes.save_sites(store, name, request.sites)

    @router.put("/projects/{name}/heights", responses=ERROR_RESPONSES)
    def set_heights(name: str, request: HeightsJson) -> SitesReply:
        """Store the max height and the base height of the sites, each one for all sites or each site's own.
        422 names every site the heights refuse, and nothing is stored. A base height change puts thresholding out of date only."""
        with folder_in_use.writable_project(name) as store:
            return site_changes.set_heights(store, name, request)

    @router.put("/projects/{name}/max-volume-source", responses=ERROR_RESPONSES)
    def set_max_volume_source(name: str, request: MaxVolumeSourceRequest) -> SitesReply:
        """Make the maximum volume from the mesh files or from the sites; the other input's data is kept."""
        with folder_in_use.writable_project(name) as store:
            return site_changes.set_max_volume_source(store, name, request.source)

    @router.post("/projects/{name}/outlines", responses=ERROR_RESPONSES)
    def read_outlines(name: str, file: UploadFile = File(...)) -> OutlinesReply:
        """Read the closed polylines of a DXF or OBJ file as outlines placed in the model and keep the file in
        inputs/sites/; no site is added (the page adds them with PUT sites). 422 for a file with none, or that cannot be read."""
        data = file.file.read()
        with folder_in_use.writable_project(name) as store:
            return site_import.read_outline_file(store, name, file.filename or "", data)

    @router.post("/projects/{name}/terrain-heights", responses=ERROR_RESPONSES)
    def terrain_heights(name: str, request: TerrainHeightsRequest) -> TerrainHeightsReply:
        """The height of the top of the project's terrain at each plan point (Place on terrain); null where there is none. 404 without
        terrain. Reads only."""
        return site_import.terrain_heights(folder_in_use.store, name, request.points)

    @router.get("/projects/{name}/context-blocks", responses=ERROR_RESPONSES)
    def context_blocks_list(name: str) -> ContextBlocksReply:
        """The drawn context blocks, and whether their mesh can be read."""
        return context_blocks.blocks_reply(folder_in_use.store, name)

    @router.put("/projects/{name}/context-blocks", responses=ERROR_RESPONSES)
    def save_context_blocks(name: str, request: ContextBlocksRequest) -> ContextBlocksReply:
        """Store the whole list of drawn context blocks; the joined context is built again with the context files, which are never
        written (the criteria go out of date). 422 names every block that is refused (overlaps, names, outlines), and nothing is stored."""
        with folder_in_use.writable_project(name) as store:
            return context_block_changes.save_context_blocks(store, name, request.blocks)

    @router.get("/projects/{name}/context-blocks/mesh", responses=ERROR_RESPONSES)
    def context_blocks_mesh(name: str) -> FileResponse:
        """The drawn blocks alone as one mesh, for the 3D view; 404 without blocks."""
        return FileResponse(context_blocks.blocks_mesh_path(folder_in_use.store, name), headers=NO_CACHE)

    @router.get("/projects/{name}/view-features", responses=ERROR_RESPONSES)
    def view_features_list(name: str) -> ViewFeaturesReply:
        """The project's view features, the eye height of the window that paints them, and the id a new feature takes."""
        return view_features.features_reply(folder_in_use.store.read_project_json(name))

    @router.put("/projects/{name}/view-features", responses=ERROR_RESPONSES)
    def save_view_features(name: str, request: ViewFeaturesBody) -> ViewFeaturesReply:
        """Store the whole list of view features and the eye height; the Views criteria that pick a changed feature go out of date
        (a rename or a colour change dates none), and a deleted feature leaves the picks. 422 names every problem, and nothing is
        stored."""
        with folder_in_use.writable_project(name) as store:
            return view_feature_changes.save_view_features(store, name, request)

    return router
