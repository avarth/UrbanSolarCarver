"""The view kept the thresholding summary reports, measured on the voxel grid, against the same measure on meshes.

The plot scene (tests/_plot_scene.py), the SOUTH region and a cutoff that carves half of the score. The meshes side rebuilds the
view measure's sub-rays part by part (``carving.view_cell_ray_set``, as ``ViewMeasure.open_weight`` does) and tests
them with ``ray_tracing.mesh_blocks_sky_sub_rays`` against the context alone and against the context plus the
exported envelope mesh: view kept = open weight against both over open weight against the context.
"""
import json

import pytest
import torch
import trimesh

from _plot_scene import VIEW_CUTOFF_CARVING_LESS, plot_scene
from test_view_mode import SOUTH
from urbansolarcarver.envelope.carving import view_cell_ray_set
from urbansolarcarver.rays.context_geometry import build_blocking_mesh
from urbansolarcarver.rays.ray_tracing import mesh_blocks_sky_sub_rays
from urbansolarcarver.envelope.view_measure import ViewMeasure


def _open_weight_on_meshes(measure: ViewMeasure, meshes) -> float:
    """The weight of the measure's sub-rays that the *meshes* (in the grid's local frame) leave free."""
    device = torch.device("cpu")
    blocking = build_blocking_mesh(meshes, device)
    total = 0.0
    for part in measure.parts:
        rays = view_cell_ray_set(device, measure.points, measure.normals, measure.cells, part,
                                 measure.rays_per_patch, measure.point_weights)
        blocked = mesh_blocks_sky_sub_rays(blocking, rays.origins, rays.patch_ids, rays.point_ids,
                                           rays.surface_normals, rays.sub_rays, rays.patch_weights,
                                           measure.ray_length)
        total += float((blocked.weight_of_point - blocked.blocked_weight_of_point).sum())
    return total


def _both_measures(folder):
    """(view kept on the voxel grid as the summary reports it, view kept on meshes) of the plot scene."""
    from urbansolarcarver import run_pipeline
    scene = plot_scene(folder)
    config = scene.config(folder / "run", "view", view_regions=[SOUTH], threshold=VIEW_CUTOFF_CARVING_LESS)
    result = run_pipeline(config, folder / "run")
    summary = json.loads((result.thresholding.out_dir / "diagnostics" / "diagnostic.json").read_text("utf-8"))
    on_voxels = summary["view"]["view_kept"]

    pre_dir = result.preprocessing.out_dir
    manifest = json.loads((pre_dir / "manifest.json").read_text(encoding="utf-8"))
    measure = ViewMeasure.load(pre_dir / manifest["view_measure_path"])
    frame = trimesh.load(scene.volume, force="mesh").bounds[0]   # the grid's local frame starts at this corner

    def local(mesh):
        mesh = mesh.copy()
        mesh.vertices = mesh.vertices - frame
        return mesh

    context = local(trimesh.load(scene.context, force="mesh"))
    envelope = local(trimesh.load(result.exporting.export_path, force="mesh"))
    on_meshes = _open_weight_on_meshes(measure, [context, envelope]) / _open_weight_on_meshes(measure, [context])
    return on_voxels, on_meshes


@pytest.mark.slow
def test_view_kept_on_voxels_is_close_to_view_kept_on_meshes(tmp_path):
    """Plot scene, SOUTH region, half of the score carved: the view kept the thresholding summary reports against the same
    sub-rays tested with mesh_blocks_sky_sub_rays on the context plus the exported envelope mesh.

    Measured 2026-11-28 on CPU: 0.2637 on voxels, 0.2634 on meshes, a difference of 0.0003 (the bound is 0.05)."""
    on_voxels, on_meshes = _both_measures(tmp_path)
    assert abs(on_voxels - on_meshes) < 0.05
