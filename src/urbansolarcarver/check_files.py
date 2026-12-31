"""The files of the sun and sky check: its result files, the fingerprint of a file it read, and the meshes of a run it traces.

Kept apart from :mod:`solar_check` (which imports torch and Warp) so the browser service can tell from the files alone whether a
study's result is out of date, with the same lookup the check makes.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import NamedTuple, Optional

import numpy as np

from .run_context import report_issue
from .settings.stage_settings import stage_folder

POINTS_FILE = "check_points.npz"
VALUES_FILE = "check_values.npz"
SUMMARY_FILE = "check_summary.json"
# The value of each Tregenza sky patch for the study's metric (JSON {"weights": [145 numbers]}); none for sun hours.
SKY_FILE = "check_sky.json"
MANIFEST_FILE = "manifest.json"
# The geometries a run builds: name, label, and the stage whose manifest names the mesh.
# The surface tolerance of drawn geometry (maximum volume, base volume, the blocking meshes), in meters: test surfaces drawn
# on it within this distance count as on its surface (solar_check; the service records it for a drawn geometry it hands over).
EXACT_SURFACE_TOLERANCE = 0.05
# How a study told the faces of a carved envelope or massing that stand past the maximum volume when it sampled them: by their
# true distance to it (2026-12-17; before, along each point's normal, which dropped facades beside a slanted face). The summary
# records it as fingerprints["face_clip"], so the service finds a result sampled by the earlier rule (none recorded) out of date.
FACE_CLIP_RULE = "distance"
# How a study counts the points its geometry's faces give: each once (2026-12-27; before, a point on the line between two floors
# counted twice). Recorded as fingerprints["face_points"], for the same reason.
FACE_POINTS_RULE = "once"

# The points of a study on ground under its building or under a neighbor are marked in check_values.npz under this name
# (solar_check.covered_points), and the app leaves them out of the study's figures. The study records the rule as
# fingerprints["ground_cover"], so a result from before the points were marked is out of date.
COVERED_POINTS = "covered_points"
# A view study marks under this name the points it has no figure for: ground inside a neighbor, and surfaces facing none of the chosen
# distant features (0 for every other point).
LEFT_OUT_POINTS = "left_out_points"
INSIDE_NEIGHBOR, FACES_AWAY = 1, 2
# A view study keeps the values from the surface under each column's name and those of a standing person under this and the name,
# and marks under STEEP_POINTS the points whose surface is steeper than its standing_max_slope_deg.
STANDING_PREFIX = "standing_"
STEEP_POINTS = "steep_points"
# A face of the context or the new building whose unit normal points down more than this is not measured.
DOWNWARD_NORMAL_Z = -0.9
GROUND_COVER_RULE, NEIGHBOR_COVER_RULE = "inside", "inside, neighbors too"


def slopes_of(normals: np.ndarray) -> np.ndarray:
    """How far each surface is from level and facing up, in degrees: 0 for a floor, 90 for a wall, 180 facing down. Rounded to a
    thousandth, so a surface drawn at the limit is not told by float32 noise."""
    normals = np.asarray(normals, dtype=np.float64)
    up = normals[:, 2] / np.maximum(np.linalg.norm(normals, axis=1), 1e-12)
    return np.round(np.degrees(np.arccos(np.clip(up, -1.0, 1.0))), 3)


def ground_cover_rule(geometry: str, surfaces_from, neighbors: bool = False) -> "str | None":
    """The rule a study on *geometry* that samples *surfaces_from* records.  *neighbors*: a study of sun or sky with a context file,
    where any of its surfaces may be ground under a neighbor (a view study marks that ground apart, LEFT_OUT_POINTS).  None when it
    has none, and stands nothing or samples no ground."""
    if neighbors:
        return NEIGHBOR_COVER_RULE
    return GROUND_COVER_RULE if geometry != "none" and "ground" in surfaces_from else None
RUN_GEOMETRY_STAGES = (("envelope", "Carved envelope", "exporting"), ("massing", "Massing", "massing"))


def file_fingerprint(path) -> Optional[dict]:
    """The path, size and modification time of a file, which the summary records for each file the check read;
    None for no path."""
    if path is None:
        return None
    status = Path(path).stat()
    return {"path": str(path), "size": status.st_size, "modified_ns": status.st_mtime_ns}


def read_manifest(folder: Path) -> Optional[dict]:
    """The manifest of a stage folder; None when it has none or it cannot be read."""
    try:
        manifest = json.loads((Path(folder) / MANIFEST_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return manifest if isinstance(manifest, dict) else None


def voxel_size_of(run_folder: Path, stage_manifest: dict) -> Optional[float]:
    """The voxel size of the preprocessing run a result was built on, through its thresholding run in *run_folder*
    (``thresholding``, ``preprocessing``); None when the chain is broken (a later run replaced one of them) or absent."""
    thresholding = read_manifest(stage_folder(run_folder, "thresholding"))
    preprocessing = read_manifest(stage_folder(run_folder, "preprocessing"))
    if (thresholding is None or preprocessing is None or stage_manifest.get("upstream_run_id") != thresholding.get("run_id")
            or thresholding.get("upstream_run_id") != preprocessing.get("run_id")):
        return None
    voxel_size = preprocessing.get("voxel_size")
    return float(voxel_size) if isinstance(voxel_size, (int, float)) else None


class RunGeometryFile(NamedTuple):
    """The mesh file of a geometry a run built, and the surface tolerance the check traces it with."""
    name: str
    label: str
    path: Path
    surface_tolerance: float


def run_geometry_files(run_folder, fallback_voxel_size: float = 1.0, report_unusable: bool = False,
                       only: str | None = None) -> list[RunGeometryFile]:
    """The carved envelope and the building massing of *run_folder* that were built (their manifest and mesh exist), in that
    order; none without a run folder; with *only*, that geometry alone (the other's manifest not read). The surface tolerance is the voxel size of the analysis they were built from
    (:func:`voxel_size_of`), *fallback_voxel_size* when the chain of manifests does not tell it.

    A geometry whose manifest exists but cannot be read or names no mesh is left out; with *report_unusable* (the check does
    this, the service's state of a study does not) that is reported as an issue of the active run context naming the geometry
    and the file, or as a warning without one.
    """
    if run_folder is None:
        return []
    run_folder = Path(run_folder)
    found = []
    for name, label, stage in RUN_GEOMETRY_STAGES:
        if only is not None and name != only:
            continue
        folder = stage_folder(run_folder, stage)
        manifest = read_manifest(folder)
        # A massing with floors received from other sites names the mesh of both: they stand on the site too
        mesh_name = (manifest.get("standing_mesh_path") or manifest.get("mesh_path")) if manifest is not None else None
        if not isinstance(mesh_name, str):
            if report_unusable and (folder / MANIFEST_FILE).is_file():
                report_issue("geometry_manifest_unusable",
                             f"{label} is left out of the check: its manifest {folder / MANIFEST_FILE} cannot be read or names no mesh.")
            continue
        if not (folder / mesh_name).is_file():
            continue
        tolerance = voxel_size_of(run_folder, manifest) or float(fallback_voxel_size)
        found.append(RunGeometryFile(name, label, folder / mesh_name, tolerance))
    return found
