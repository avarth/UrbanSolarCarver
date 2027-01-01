"""Turn the voxels that are kept into a mesh and write it to a file.

This stage reads the mask of thresholding and the voxel grid of preprocessing,
so the folders of both stages must exist. The mesh shows the envelope, which is
what carving leaves of the maximum volume. `geometry/meshing.py` describes the
two ways to make it: cubic, or smoothed with `apply_smoothing`.

Files
-----
- `export.ply`, or `.obj`, `.stl` or `.glb`: the mesh, in the coordinates of the
  model. A GLB file has Y up instead of Z (see `save_glb`). The setting
  `final_mesh_format` chooses the format.
- `diagnostics/diagnostic.json`: numbers and timings of the run.
- `manifest.json`: the path of the mesh and the thresholding run that it comes
  from.
- `run_report.md`: the run report (see `write_run_report`). If the folder of
  this stage is named `exporting`, the report is in the folder above it.
  Otherwise it is in the folder of this stage.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Optional, Union, overload

import numpy as np

log = logging.getLogger(__name__)
from ..settings.load_config import user_config
from ._util import (
    ThresholdedGrid, _resolve_cfg, ensure_diag, write_json, load_thresholded_grid,
)
from ._stage_io import begin_stage, commit_manifest, new_run_id, stored_path
from ._reporting import write_run_report
from ..settings.pydantic_schemas import ExportingManifest
from ..geometry.io import save_mesh
from ..compute_device import resolve_compute_device
from ..run_context import Issue, RunContext, stage_context
from ..settings.stage_settings import ExportingSettings, RunOptions
from ..geometry.meshing import finalize_mesh

if TYPE_CHECKING:
    from .thresholding import ThresholdingResult
import time

# Files that `begin_stage` deletes, besides manifest.json. All formats are
# listed, so that a mesh in another format is deleted too. The run report is not
# listed, because `write_run_report` replaces it later. If the run fails before
# that, the old report stays.
_EXPORTING_OUTPUTS = (
    "export.ply", "export.obj", "export.stl", "export.glb",
    "diagnostics/diagnostic.json",
)

@dataclass(frozen=True)
class ExportingResult:
    """Path and figures of a finished export.

    It can be used as the path of the mesh.

    Attributes
    ----------
    out_dir : Path
        Folder of the stage.
    export_path : Path
        Path of the mesh.
    retention_pct : float
        Voxels from which the mesh is made, in percent of those of the maximum
        volume. Parts that `min_face_count` removes are still counted.
    mesh_volume_m3 : float or None
        Volume of the mesh. None if the mesh is not closed.
    vertices, faces : int
        Numbers of vertices and triangles of the mesh.
    issues : tuple of Issue
        Warnings and notes for the user. They do not stop the run.
    """
    out_dir: Path
    export_path: Path
    retention_pct: float = 0.0
    mesh_volume_m3: Optional[float] = None
    vertices: int = 0
    faces: int = 0
    issues: tuple[Issue, ...] = ()
    def __fspath__(self) -> str:
        return str(self.export_path)

@overload
def exporting(threshold_manifest: "ThresholdingResult", cfg: Union[user_config, str, Path], out_dir: Union[str, Path]) -> ExportingResult: ...
@overload
def exporting(threshold_manifest: Union[str, Path], cfg: Union[user_config, str, Path], out_dir: Union[str, Path]) -> ExportingResult: ...

def exporting(
    threshold_manifest: Union["ThresholdingResult", str, Path],
    cfg: Union[user_config, str, Path],
    out_dir: Union[str, Path]
) -> ExportingResult:
    """Write the mesh of the voxels that thresholding kept.

    Parameters
    ----------
    threshold_manifest : ThresholdingResult, str or Path
        The result of `thresholding`, or the path of its folder or manifest.
    cfg : user_config, str or Path
        The settings, or the path of a YAML or JSON file with them. The voxel
        size is not read from here but from the preprocessing run.
    out_dir : str or Path
        Folder for the files, created if needed. Once the settings are read, the
        files of an earlier run in it are deleted, also if the run then fails.
        Only an old `run_report.md` stays in that case.

    Returns
    -------
    ExportingResult

    Raises
    ------
    StageChainError
        If a file of an earlier stage is missing, if the mask or the voxel grid
        has another shape than the manifest says, or if an earlier stage has
        been run again since. The message names the stage to run again.
    FileNotFoundError
        If the settings file does not exist.
    ConfigError
        If the settings in the file are not valid.

    Notes
    -----
    Parts with fewer than `min_voxels` voxels are removed before the mesh is
    made, and parts of the mesh with fewer than `min_face_count` faces after it.
    In the cubic way, voxels with fewer than two neighbours are removed too (see
    `prune_voxels_morph`). If every part of the mesh has too few faces, the
    largest one stays.

    The kept volume is the space that the user protects from carving (see
    thresholding.py). This cleaning can remove its voxels too, and no issue
    reports it.
    """
    with stage_context("exporting") as context:
        conf = _resolve_cfg(cfg)
        out_path = begin_stage(out_dir, _EXPORTING_OUTPUTS)
        chain = load_thresholded_grid(threshold_manifest)
        return _run_exporting(
            ExportingSettings.from_config(conf), RunOptions.from_config(conf),
            chain, out_path, context)


def _run_exporting(settings: ExportingSettings, options: RunOptions, upstream: ThresholdedGrid,
                   out_path: Path, context: RunContext) -> ExportingResult:
    """Run the stage with settings that are already checked.

    Parameters
    ----------
    settings : ExportingSettings
        Settings of this stage.
    options : RunOptions
        Gives the device.
    upstream : ThresholdedGrid
        Mask and voxel grid of the earlier stages.
    out_path : Path
        Folder for the files. `begin_stage` must have cleared it.
    context : RunContext
        Collects the issues that are reported during the run.

    Returns
    -------
    ExportingResult
    """
    _t0_wall = time.perf_counter()
    _t0_cpu = time.process_time()
    chain = upstream
    thr, pre_manifest = chain.thr, chain.pre.manifest
    mask = chain.mask

    import torch
    resolved_device = resolve_compute_device(options.device)
    mask_tensor = torch.as_tensor(mask, dtype=torch.bool, device=resolved_device)

    voxel_grid = torch.as_tensor(chain.occupancy, device=resolved_device)
    carve_grid = (voxel_grid.bool() & mask_tensor)
    origin = np.array(pre_manifest.origin, dtype=np.float64)

    # The mesh is made near the origin and then moved. Its vertices can be
    # float32, which rounds large map coordinates to about 0.5 m (see
    # `finalize_mesh`).
    cleaned_voxels, _, final_mesh = finalize_mesh(
        carve_grid, np.zeros(3), settings, chain.voxel_size)
    final_mesh.apply_translation(origin)

    ext = settings.final_mesh_format
    export_path = out_path / f"export.{ext}"

    save_mesh(final_mesh, str(export_path))

    v_count = int(len(final_mesh.vertices)) if hasattr(final_mesh, "vertices") else None
    f_count = int(len(final_mesh.faces)) if hasattr(final_mesh, "faces") else None
    try:
        watertight = bool(final_mesh.is_watertight)
    except Exception as exc:
        log.warning("Could not determine watertightness: %s", exc)
        watertight = None
    try:
        mesh_volume = float(final_mesh.volume) if watertight else None
    except Exception as exc:
        log.warning("Could not compute mesh volume: %s", exc)
        mesh_volume = None
    try:
        bbox = final_mesh.bounds  # None if the mesh is empty.
    except Exception as exc:
        log.warning("Could not compute mesh bounds: %s", exc)
        bbox = None
    bbox_dims = [float(bbox[1][i] - bbox[0][i]) for i in range(3)] if bbox is not None else None
    # The voxels are counted after `finalize_mesh` has removed small parts and,
    # in the cubic way, stray voxels. Parts of the mesh that `min_face_count`
    # removes are still counted.
    kept_by_mask = int(carve_grid.sum().item())
    retained_voxels = int(cleaned_voxels.sum().item())
    original_voxels = int(voxel_grid.sum().item())
    retention_pct = round(100.0 * retained_voxels / max(original_voxels, 1), 2)

    diag_dir = ensure_diag(out_path)
    diagnostic = {
        "mesh_path": str(export_path),
        "apply_smoothing": settings.apply_smoothing,
        "vertices": v_count,
        "triangles": f_count,
        "is_watertight": watertight,
        "mesh_volume_m3": mesh_volume,
        "bbox_dimensions_m": bbox_dims,
        "voxels_original": original_voxels,
        "voxels_retained": retained_voxels,
        "voxels_removed": original_voxels - retained_voxels,
        "voxels_removed_by_cleanup": kept_by_mask - retained_voxels,
        "voxel_retention_pct": retention_pct,
    }
    diagnostic["timings"] = {
        "wall_seconds": float(time.perf_counter() - _t0_wall),
        "cpu_seconds": float(time.process_time() - _t0_cpu),
    }
    write_json(diag_dir, "diagnostic.json", diagnostic)

    write_run_report("exporting", out_path, chain.pre.folder, thr.folder,
                     thr.manifest.run_id)

    # A manifest means that the stage is finished, so it is written last.
    commit_manifest(out_path, ExportingManifest(
        run_id=new_run_id(), mesh_path=stored_path(export_path, out_path),
        upstream_manifest=stored_path(thr.manifest_path, out_path),
        upstream_run_id=thr.manifest.run_id))

    return ExportingResult(
        out_dir=out_path,
        export_path=export_path,
        retention_pct=retention_pct,
        mesh_volume_m3=mesh_volume,
        vertices=v_count if v_count is not None else 0,
        faces=f_count if f_count is not None else 0,
        issues=context.issues_of("exporting"),
    )