"""Requests about what stands on and around the site.

These are the sites and their heights, the drawn blocks of the context, and the
distant features.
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
        """Return the sites and heights of a project.

        The reply also has the overlaps, and the bounds and the voxel grid of
        the maximum volume.
        """
        return site_changes.sites_reply(folder_in_use.store, name)

    @router.get("/projects/{name}/max-volume", responses=ERROR_RESPONSES)
    def joined_max_volume(name: str) -> FileResponse:
        """Return the mesh of the maximum volume as the engine reads it.

        Status 404 if the project has none.
        """
        path = site_input.joined_max_volume_path(folder_in_use.store, name)
        return FileResponse(path, headers=NO_CACHE)

    @router.get("/projects/{name}/base-volume", responses=ERROR_RESPONSES)
    def base_volume(name: str) -> FileResponse:
        """Return the mesh of the base volume.

        This is the part of the maximum volume below the base heights. Status
        404 if there is none.
        """
        path = site_input.base_volume_path(folder_in_use.store, name)
        return FileResponse(path, headers=NO_CACHE)

    @router.put("/projects/{name}/sites", responses=ERROR_RESPONSES)
    def save_sites(name: str, request: SitesRequest) -> SitesReply:
        """Replace all sites of a project.

        If the maximum volume is made from the sites and the change affects it,
        it is built again. Status 422 if no volume can be made of a site or if
        the change makes two sites overlap.
        """
        with folder_in_use.writable_project(name) as store:
            return site_changes.save_sites(store, name, request.sites)

    @router.put("/projects/{name}/heights", responses=ERROR_RESPONSES)
    def set_heights(name: str, request: HeightsJson) -> SitesReply:
        """Replace the maximum height and the base height of a project.

        A new base height puts thresholding and the later stages out of date. A
        new maximum height of the sites puts all results out of date. Status 422
        if no volume can be made of a site with these heights.
        """
        with folder_in_use.writable_project(name) as store:
            return site_changes.set_heights(store, name, request)

    @router.put("/projects/{name}/max-volume-source", responses=ERROR_RESPONSES)
    def set_max_volume_source(name: str, request: MaxVolumeSourceRequest) -> SitesReply:
        """Take the maximum volume from the mesh files or from the sites.

        The data of the other source is kept. Status 422 if no volume can be
        made of a site or if a mesh file cannot be read.
        """
        with folder_in_use.writable_project(name) as store:
            return site_changes.set_max_volume_source(store, name, request.source)

    @router.post("/projects/{name}/outlines", responses=ERROR_RESPONSES)
    def read_outlines(name: str, file: UploadFile = File(...)) -> OutlinesReply:
        """Return the closed polylines of a DXF or OBJ file as outlines.

        The outlines are moved up or down together to the level of the stored
        sites (see Placing in site_import.py). The file is kept in
        inputs/sites/, but no site is added. Status 422 if the file cannot be
        read or has no outline that can be a site.
        """
        data = file.file.read()
        with folder_in_use.writable_project(name) as store:
            return site_import.read_outline_file(store, name, file.filename or "", data)

    @router.post("/projects/{name}/terrain-heights", responses=ERROR_RESPONSES)
    def terrain_heights(name: str, request: TerrainHeightsRequest) -> TerrainHeightsReply:
        """Return the elevation of the terrain at points in plan.

        It is null for a point outside the terrain. Status 404 if the project
        has no terrain.
        """
        return site_import.terrain_heights(folder_in_use.store, name, request.points)

    @router.get("/projects/{name}/context-blocks", responses=ERROR_RESPONSES)
    def context_blocks_list(name: str) -> ContextBlocksReply:
        """Return the drawn blocks of the context."""
        return context_blocks.blocks_reply(folder_in_use.store, name)

    @router.put("/projects/{name}/context-blocks", responses=ERROR_RESPONSES)
    def save_context_blocks(name: str, request: ContextBlocksRequest) -> ContextBlocksReply:
        """Replace all drawn blocks of the context.

        The joined context is built again, except after a change of names alone.
        Status 422 if no volume can be made of a block, if two blocks have the
        same name, if two blocks overlap, or if a context file cannot be read.
        """
        with folder_in_use.writable_project(name) as store:
            return context_block_changes.save_context_blocks(store, name, request.blocks)

    @router.get("/projects/{name}/context-blocks/mesh", responses=ERROR_RESPONSES)
    def context_blocks_mesh(name: str) -> FileResponse:
        """Return the mesh of the drawn blocks without the context files.

        Status 404 if there are no blocks.
        """
        return FileResponse(context_blocks.blocks_mesh_path(folder_in_use.store, name), headers=NO_CACHE)

    @router.get("/projects/{name}/view-features", responses=ERROR_RESPONSES)
    def view_features_list(name: str) -> ViewFeaturesReply:
        """Return the distant features of a project."""
        return view_features.features_reply(folder_in_use.store.read_project_json(name))

    @router.put("/projects/{name}/view-features", responses=ERROR_RESPONSES)
    def save_view_features(name: str, request: ViewFeaturesBody) -> ViewFeaturesReply:
        """Replace all distant features of a project, and the eye height.

        `save_view_features` in view_feature_changes.py says which results are
        then out of date. A deleted feature is also removed from the criteria.
        Status 422 if a feature is not valid (see `refused_features` in
        view_features.py), or if a new feature has an id below `next_id`.
        """
        with folder_in_use.writable_project(name) as store:
            return view_feature_changes.save_view_features(store, name, request)

    return router
