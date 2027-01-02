"""Read and name the files of a study, and describe the state of its inputs.

A study measures sun, sky or view at test points, on the empty site, with a
building, or both. `solar_check.py` runs it and needs torch and Warp. This
module does not, so a program can quickly tell whether the result of a study is
out of date.

For this purpose the summary of a result has a part `fingerprints`. It records
the state of each mesh and weather file (see `file_fingerprint`), a hash of the
settings and the names of the rules below. `simulation.py` of the web service
compares them with the present state.

Lengths are in metres. The context is the existing buildings and large trees
around the site. A neighbour is a building of the context.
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
# The weight of each of the 145 sky patches in the study, such as its radiation,
# as {"weights": [...]}. Studies of sun hours or a view have no such file.
SKY_FILE = "check_sky.json"
MANIFEST_FILE = "manifest.json"
# Largest distance at which a face in front of a test surface still counts as
# this surface and does not block its rays. The normals of the two must be less
# than 90 degrees apart (see `evaluate_test_points`). The value is for drawn
# volumes: the maximum volume, the base volume, the context and the terrain. For
# an envelope or a massing the voxel size is used. Their mesh is made from
# voxels and can lie a little in front of the surface that it represents.
EXACT_SURFACE_TOLERANCE = 0.05
# Names of two rules for placing test points on a building. If a rule changes,
# its name must change too, so that results of the earlier rule count as out of
# date. Results from before these rules have no name.
#
# Points on an envelope or a massing are left out if their shortest distance to
# the maximum volume is more than the diagonal of a voxel. The faces of a voxel
# that is partly inside can lie up to this far outside.
FACE_CLIP_RULE = "distance"
# Of two points at the same place that face the same way, one is left out. The
# walls of two floors both have points on the line between them.
FACE_POINTS_RULE = "once"

# Names of arrays in `VALUES_FILE` that mark test points, with one value per
# point. The app leaves points with one of the first two marks out of its means.
#
# True for ground under the building of the study. In a study of sun or sky also
# for ground under a neighbour.
COVERED_POINTS = "covered_points"
# Only in a view study. `INSIDE_NEIGHBOR` for ground under a neighbour,
# `FACES_AWAY` for a surface that faces none of the chosen distant features, and
# 0 for all other points. `FACES_AWAY` concerns only the view from the surface,
# because a standing person can turn around.
LEFT_OUT_POINTS = "left_out_points"
INSIDE_NEIGHBOR, FACES_AWAY = 1, 2
# Only in a view study, which has values for two viewpoints. The columns for a
# standing person have this text before their name. The other columns hold the
# view from the surface itself. `STEEP_POINTS` marks surfaces steeper than the
# setting `standing_max_slope_deg`, on which a person cannot stand.
STANDING_PREFIX = "standing_"
STEEP_POINTS = "steep_points"
# Faces of a building get no test points if they look down, within about 26
# degrees of straight down. Most are undersides on the ground, which get no
# sun or sky and would lower the mean. The value is the vertical component of
# the unit normal at this limit.
DOWNWARD_NORMAL_Z = -0.9
# Names of the rules for `COVERED_POINTS`: ground under the building of the
# study, and also ground under a neighbour.
GROUND_COVER_RULE, NEIGHBOR_COVER_RULE = "inside", "inside, neighbors too"


def slopes_of(normals: np.ndarray) -> np.ndarray:
    """Return the slope of each surface in degrees.

    Parameters
    ----------
    normals : (N, 3) array
        Normals of any length.

    Returns
    -------
    (N,) array
        0 for a level surface that looks up, 90 for a wall, 180 for a surface
        that looks straight down. Rounded to 0.001 degrees. The error of 32-bit
        numbers could otherwise make a surface drawn at 20 degrees steeper than
        a limit of 20 degrees.
    """
    normals = np.asarray(normals, dtype=np.float64)
    up = normals[:, 2] / np.maximum(np.linalg.norm(normals, axis=1), 1e-12)
    return np.round(np.degrees(np.arccos(np.clip(up, -1.0, 1.0))), 3)


def ground_cover_rule(geometry: str, neighbors: bool = False) -> "str | None":
    """Return the name of the rule by which a study marks covered ground.

    Parameters
    ----------
    geometry : str
        The building of the study, or "none".
    neighbors : bool
        True for a study of sun or sky with a context. Only such a study marks
        ground under a neighbour in `COVERED_POINTS`.

    Returns
    -------
    str or None
        None if the study has no building and `neighbors` is False. It then
        marks no points.
    """
    if neighbors:
        return NEIGHBOR_COVER_RULE
    return GROUND_COVER_RULE if geometry != "none" else None


# The buildings that a carving run can make: name, label for the user, and the
# stage that writes the mesh.
RUN_GEOMETRY_STAGES = (("envelope", "Carved envelope", "exporting"), ("massing", "Massing", "massing"))


def file_fingerprint(path) -> Optional[dict]:
    """Return the path, the size and the time of the last change of a file.

    If size and time are the same later, the file is taken to be unchanged. None
    for no path. A missing file raises `FileNotFoundError`.
    """
    if path is None:
        return None
    status = Path(path).stat()
    return {"path": str(path), "size": status.st_size, "modified_ns": status.st_mtime_ns}


def read_manifest(folder: Path) -> Optional[dict]:
    """Return the manifest of a stage, the record that it writes of its results.

    None if the folder has no manifest or it cannot be read.
    """
    try:
        manifest = json.loads((Path(folder) / MANIFEST_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return manifest if isinstance(manifest, dict) else None


def _upstream_of(folder: Path, manifest: dict) -> "tuple[Path, dict] | None":
    """Return the folder and the manifest of the run that a stage has read.

    None if the manifest is missing or belongs to a later run.
    """
    stored_path = manifest.get("upstream_manifest")
    if not isinstance(stored_path, str):
        return None
    upstream_folder = (Path(folder) / stored_path).parent
    upstream = read_manifest(upstream_folder)
    if upstream is None or upstream.get("run_id") != manifest.get("upstream_run_id"):
        return None
    return upstream_folder, upstream


def voxel_size_of(folder: Path) -> Optional[float]:
    """Return the voxel size with which an envelope or a massing was made.

    The voxel size is in the manifest of preprocessing. This manifest belongs to
    the building only if neither preprocessing nor thresholding has run again
    since. The identifiers of the runs show this. In a chain, these are the two
    stages of the last criterion.

    Parameters
    ----------
    folder : Path
        Folder of exporting or massing.

    Returns
    -------
    float or None
        In metres. None if a manifest is missing or belongs to another run.
    """
    manifest = read_manifest(folder)
    thresholding = None if manifest is None else _upstream_of(folder, manifest)
    preprocessing = None if thresholding is None else _upstream_of(*thresholding)
    if preprocessing is None:
        return None
    voxel_size = preprocessing[1].get("voxel_size")
    return float(voxel_size) if isinstance(voxel_size, (int, float)) else None


class RunGeometryFile(NamedTuple):
    """File of a building that a carving run has made.

    Attributes
    ----------
    name : str
        "envelope" or "massing".
    label : str
        Name that the user sees.
    path : Path
        The mesh.
    surface_tolerance : float
        Voxel size of the run in metres, or `fallback_voxel_size` if it is not
        known (see `EXACT_SURFACE_TOLERANCE`).
    """
    name: str
    label: str
    path: Path
    surface_tolerance: float


def run_geometry_files(run_folder, fallback_voxel_size: float = 1.0, report_unusable: bool = False,
                       only: str | None = None) -> list[RunGeometryFile]:
    """Return the envelope and the massing of a run, as far as they exist.

    Parameters
    ----------
    run_folder : Path, str or None
        None gives an empty list.
    fallback_voxel_size : float
        Voxel size to use if the manifests do not give it.
    report_unusable : bool
        Report an issue if a manifest exists but cannot be read or names no
        mesh. A missing mesh file is never reported.
    only : str, optional
        "envelope" or "massing", to look for this one alone.

    Returns
    -------
    list of RunGeometryFile
        The envelope first.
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
        # Floors can be moved from one site to another. `standing_mesh_path` is
        # then the mesh of all floors, and `mesh_path` lacks the moved ones.
        mesh_name = (manifest.get("standing_mesh_path") or manifest.get("mesh_path")) if manifest is not None else None
        if not isinstance(mesh_name, str):
            if report_unusable and (folder / MANIFEST_FILE).is_file():
                report_issue("geometry_manifest_unusable",
                             f"{label} is left out of the check: its manifest {folder / MANIFEST_FILE} cannot be read or names no mesh.")
            continue
        if not (folder / mesh_name).is_file():
            continue
        tolerance = voxel_size_of(folder) or float(fallback_voxel_size)
        found.append(RunGeometryFile(name, label, folder / mesh_name, tolerance))
    return found
