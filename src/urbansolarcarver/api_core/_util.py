"""Help the stages with settings, files and percentages.

The functions load the settings, the voxel grid and the mask, and write JSON
files. `percent_below` and `asked_percent` write shares as text for messages and
the run report.
"""
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Union

import json

from ..errors import StageChainError
from ..settings.load_config import load_config, user_config
from ._stage_io import LoadedManifest, load_upstream

if TYPE_CHECKING:
    import numpy as np


def _resolve_cfg(cfg: Union[user_config, str, Path]) -> user_config:
    """Return the settings, read from a file if `cfg` is a path."""
    return load_config(str(cfg)) if not isinstance(cfg, user_config) else cfg


def percent_below(share: float, percent: float) -> str:
    """Return a share as a percentage that reads as less than a given one.

    A performance of 0.7996 with 80 % required rounds to "80.0", as if it were
    reached. This function gives "79.96".

    Parameters
    ----------
    share : float
        From 0 to 1.
    percent : float
        The percentage that was not reached.

    Returns
    -------
    str
        With one decimal, or with as many as needed to read below `percent`. At
        most 8 decimals, also if they do not suffice.
    """
    for decimals in range(1, 9):
        text = f"{100 * share:.{decimals}f}"
        if float(text) < percent:
            return text
    return text


def asked_percent(asked: float) -> str:
    """Return a required share as a percentage without trailing zeros.

    Examples
    --------
    >>> asked_percent(0.8)
    '80'
    >>> asked_percent(0.825)
    '82.5'
    """
    return f"{100 * asked:g}"


def ensure_diag(base_out_dir: Union[str, Path]) -> Path:
    """Return the folder `diagnostics` of a stage and create it if needed."""
    p = Path(base_out_dir) / "diagnostics"
    p.mkdir(parents=True, exist_ok=True)
    return p

def write_json(dirpath: Union[str, Path], filename: str, obj: dict) -> Path:
    """Write a dictionary to a JSON file and return its path.

    The folder is created if needed.
    """
    d = Path(dirpath); d.mkdir(parents=True, exist_ok=True)
    p = d / filename
    with p.open("w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)
    return p

def device_summary(device) -> str:
    """Return the name and memory of a torch device as text.

    Examples are "CUDA (NVIDIA GeForce RTX 3060, 12.0 GB)" and "CPU".
    """
    import torch
    if device.type == "cuda":
        try:
            name = torch.cuda.get_device_name(device)
            mem = torch.cuda.get_device_properties(device).total_memory / (1024**3)
            return f"CUDA ({name}, {mem:.1f} GB)"
        except Exception:
            return "CUDA"
    return "CPU"

def load_occupancy(pre):
    """Return the voxels of the maximum volume from a preprocessing run.

    Parameters
    ----------
    pre : LoadedManifest
        Manifest of the preprocessing run.

    Returns
    -------
    (res, res, res) bool array
        True for the voxels of the maximum volume that remain without context
        and ground.

    Raises
    ------
    StageChainError
        If the file is missing or its shape is not that in the manifest.
    """
    import numpy as np
    vg_path = pre.resolve(pre.manifest.voxel_grid_path)
    if not vg_path.is_file():
        raise StageChainError(
            f"Occupancy grid not found: {vg_path} (named by the preprocessing "
            f"manifest). Re-run preprocessing."
        )
    occ = np.load(vg_path, allow_pickle=False).astype(bool)
    if tuple(occ.shape) != tuple(pre.manifest.shape):
        raise StageChainError(
            f"Voxel grid shape {tuple(occ.shape)} does not match the grid shape "
            f"{tuple(pre.manifest.shape)} recorded in the preprocessing manifest; "
            f"the occupancy grid is from a different run. Re-run preprocessing."
        )
    return occ


def dump_config_snapshot(conf, diag_dir) -> Path:
    """Write all settings to `config_snapshot.json` and return its path.

    Preprocessing writes this file, with the settings of all stages. If a later
    stage runs again with other settings, the file does not change.

    A setting that the user left empty is written as empty, and not with the
    value that the run uses for it. The file can then be loaded as a config with
    the same meaning, if its paths are absolute. `load_config` would look for a
    relative path in the folder of the file.

    The manifests have some of the values that were used, such as the distance
    between the test points and the radius of the score smoothing.

    Parameters
    ----------
    conf : user_config
    diag_dir : Path
    """
    snapshot = conf.model_dump()
    return write_json(diag_dir, "config_snapshot.json", snapshot)


@dataclass(frozen=True)
class ThresholdedGrid:
    """Voxel grid with the mask of a thresholding run.

    Attributes
    ----------
    thr, pre : LoadedManifest
        Manifests of the thresholding run and of its preprocessing run.
    mask : (res, res, res) bool array
        True for the voxels that are kept.
    occupancy : (res, res, res) bool array
        The voxels of the maximum volume (see `load_occupancy`).
    origin : (3,) float64 array
        Lowest corner of the grid, in the coordinates of the model.
    voxel_size : float
        In metres.
    """
    thr: LoadedManifest
    pre: LoadedManifest
    mask: "np.ndarray"
    occupancy: "np.ndarray"
    origin: "np.ndarray"
    voxel_size: float


def load_thresholded_grid(threshold_manifest) -> ThresholdedGrid:
    """Load the mask and the voxel grid of a thresholding run.

    Parameters
    ----------
    threshold_manifest : ThresholdingResult, str or Path
        The result, or the path of its folder or manifest.

    Returns
    -------
    ThresholdedGrid

    Raises
    ------
    StageChainError
        If a manifest or file is missing, or if an earlier stage has been run
        again since (see `load_upstream`). Also if the mask or the grid has
        another shape than the manifest of preprocessing says.
    ValueError
        If the mask is a flat array of another length than the grid.
    """
    import numpy as np
    thr = load_upstream(threshold_manifest, "thresholding")
    pre = load_upstream(thr.resolve(thr.manifest.upstream_manifest), "preprocessing")
    grid_shape = tuple(pre.manifest.shape)
    mask_path = thr.resolve(thr.manifest.mask_path)
    if not mask_path.is_file():
        raise StageChainError(
            f"Mask file not found: {mask_path} (referenced by {thr.manifest_path}). "
            f"Re-run thresholding."
        )
    mask = np.load(mask_path, allow_pickle=False)
    if mask.ndim == 1:
        mask = mask.reshape(grid_shape)
    elif tuple(mask.shape) != grid_shape:
        raise StageChainError(
            f"Mask shape {tuple(mask.shape)} does not match the grid shape "
            f"{grid_shape} recorded in {pre.manifest_path}; the mask and manifest "
            f"are from different runs. Re-run thresholding."
        )
    return ThresholdedGrid(
        thr=thr, pre=pre, mask=mask, occupancy=load_occupancy(pre),
        origin=np.asarray(pre.manifest.origin, dtype=np.float64),
        voxel_size=float(pre.manifest.voxel_size),
    )
