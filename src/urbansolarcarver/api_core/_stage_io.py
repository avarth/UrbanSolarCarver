"""Start and finish a stage, and read the results of an earlier one.

Each stage has its own folder in the folder of the run. Its manifest is the file
`manifest.json` in that folder. It gives the paths of the main files of the
stage. Except in preprocessing, it also names the upstream run: the run of the
earlier stage whose results were used.

A stage begins with `begin_stage`, which deletes the manifest and the files of
an earlier run. It ends with `commit_manifest`. A folder without a manifest
therefore holds an unfinished run. `load_upstream` refuses results that no
longer belong together.

Conventions
-----------
The paths of files that a stage writes are relative to the folder of the
manifest, so that a run folder can be moved or copied. The paths of the
context, the terrain and the kept volume are those of the config.
"""
from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Union

import numpy as np
from pydantic import BaseModel

from ..errors import StageChainError
from ..package_version import __version__
from ..settings.pydantic_schemas import (
    ExportingManifest, MassingManifest, PreprocessingManifest, StageManifest, ThresholdingManifest,
    schema_from_json, schema_to_json,
)

MANIFEST_NAME = "manifest.json"

_MANIFEST_CLASSES = {
    "preprocessing": PreprocessingManifest,
    "thresholding": ThresholdingManifest,
    "exporting": ExportingManifest,
    "massing": MassingManifest,
}

# For each stage, the stage whose results it reads.
_UPSTREAM_STAGE = {
    "thresholding": "preprocessing",
    "exporting": "thresholding",
    "massing": "thresholding",
}


def new_run_id() -> str:
    """Return a random identifier for one run of a stage."""
    return uuid.uuid4().hex


def begin_stage(out_dir: Union[Path, str], output_names: Iterable[str]) -> Path:
    """Create the folder of a stage and delete the files of an earlier run.

    Without this, a file that the new run does not write would stay beside the
    new ones, such as a mesh in another format. Other files in the folder stay.

    Parameters
    ----------
    out_dir : Path or str
    output_names : iterable of str
        Every file that the stage can write, relative to `out_dir`. The manifest
        need not be named. It is always deleted, and before the other files, so
        that a failure never leaves a manifest in an incomplete folder.

    Returns
    -------
    Path
        The folder.

    Raises
    ------
    ValueError
        If `out_dir` is None.
    """
    if out_dir is None:
        raise ValueError("An explicit out_dir must be provided for a stage")
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / MANIFEST_NAME).unlink(missing_ok=True)
    for name in output_names:
        (folder / name).unlink(missing_ok=True)
    return folder


def commit_manifest(folder: Path, manifest: StageManifest) -> None:
    """Write the manifest of a stage, with the version of this package.

    This must be the last step of a stage, because a manifest means that the
    stage is finished.
    """
    manifest = manifest.model_copy(update={"usc_version": __version__})
    (Path(folder) / MANIFEST_NAME).write_text(schema_to_json(manifest), encoding="utf-8")


def stored_path(path: Union[Path, str], manifest_folder: Union[Path, str]) -> str:
    """Return the text that a manifest stores for a path.

    Returns
    -------
    str
        Path relative to `manifest_folder`, with forward slashes. On Windows, a
        file on another drive has no relative path and gives an absolute one.
    """
    try:
        return Path(os.path.relpath(path, manifest_folder)).as_posix()
    except ValueError:
        return Path(os.path.abspath(path)).as_posix()


@dataclass(frozen=True)
class LoadedManifest:
    """Manifest that has been read, with its place on the disk.

    Attributes
    ----------
    manifest : BaseModel
        The manifest of the stage, such as `ThresholdingManifest`.
    folder : Path
        Folder of the stage.
    manifest_path : Path
    """
    manifest: BaseModel
    folder: Path
    manifest_path: Path

    def resolve(self, relative_path: str) -> Path:
        """Return the path of a file from the path that the manifest stores.

        A relative path is joined to `folder`. An absolute path is returned as
        it is.
        """
        path = Path(relative_path)
        return path if path.is_absolute() else Path(os.path.normpath(self.folder / path))

    def grid_array(self, stored: str, shape, rerun: str) -> np.ndarray:
        """Load an array with one value per cell of the voxel grid.

        Parameters
        ----------
        stored : str
            Path of the file as the manifest stores it.
        shape : tuple of int
            Shape of the grid. A flat array of the same size gets this shape.
        rerun : str
            What to run again, for the message of the error.

        Raises
        ------
        StageChainError
            If the file is missing, damaged or of another size than the grid.
        """
        path, shape = self.resolve(stored), tuple(shape)
        if not path.is_file():
            raise StageChainError(f"File not found: {path} (named by {self.manifest_path}). Re-run {rerun}.")
        try:
            array = np.load(path, allow_pickle=False)
        except (OSError, ValueError, EOFError) as exc:
            raise StageChainError(f"{path} is damaged and cannot be read ({exc}). Re-run {rerun}.") from exc
        if array.ndim == 1 and array.size == np.prod(shape):
            return array.reshape(shape)
        if array.shape != shape:
            raise StageChainError(
                f"The array in {path} has the shape {array.shape}, which does not match the grid shape {shape} that "
                f"preprocessing recorded; the files are from different runs. Re-run {rerun}.")
        return array


def _manifest_path_of(source) -> Path:
    """Return the path of the manifest that a result, folder or path stands for.

    The file need not exist. A path that is not a folder is returned as it is.
    """
    manifest_path = getattr(source, "manifest_path", None)
    if manifest_path is not None:
        return Path(manifest_path)
    out_dir = getattr(source, "out_dir", None)
    if out_dir is not None:
        return Path(out_dir) / MANIFEST_NAME
    path = Path(os.fspath(source))
    return path / MANIFEST_NAME if path.is_dir() else path


def load_upstream(source, expected_stage: str) -> LoadedManifest:
    """Read the manifest of a stage and check that its results belong together.

    If a stage is run again, the results of the stages after it were built from
    a run that no longer exists. Each run has a random `run_id`. A manifest also
    stores the `run_id` of the upstream run. If the upstream folder now has
    another `run_id`, the results are refused, even if the settings are the
    same.

    Parameters
    ----------
    source : result of a stage, str or Path
        The result, or the path of the folder or the manifest.
    expected_stage : str
        Name of the stage. A manifest of another stage is refused.

    Returns
    -------
    LoadedManifest

    Raises
    ------
    StageChainError
        If a manifest is missing or cannot be read, or if an earlier stage has
        been run again since. The message names the stage to run again.

    Notes
    -----
    All earlier stages are checked, back to preprocessing. In a chain, the
    thresholding of each earlier criterion is checked in the same way, back to
    the first. Only the manifests are read. The function does not check whether
    the files that they name exist, or whether the settings have changed.
    """
    manifest_path = _manifest_path_of(source)
    try:
        manifest = schema_from_json(
            _MANIFEST_CLASSES[expected_stage], manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise StageChainError(
            f"{manifest_path} holds no valid {expected_stage} manifest (it may be the folder "
            f"of another stage, a damaged file, or one written by an older version). Pass the "
            f"{expected_stage} folder or re-run {expected_stage}."
        ) from exc
    loaded = LoadedManifest(manifest, manifest_path.parent, manifest_path)
    upstream_stage = _UPSTREAM_STAGE.get(expected_stage)
    if upstream_stage is not None:
        upstream = load_upstream(loaded.resolve(manifest.upstream_manifest), upstream_stage)
        if upstream.manifest.run_id != manifest.upstream_run_id:
            raise StageChainError(
                f"The {upstream_stage} output at {upstream.manifest_path} is not the run that "
                f"the {expected_stage} output at {manifest_path} was built from (it has been "
                f"re-run since). Re-run the stages after {upstream_stage}."
            )
    after_manifest = getattr(manifest, "after_manifest", None)
    if expected_stage == "thresholding" and after_manifest is not None:
        previous = load_upstream(loaded.resolve(after_manifest), "thresholding")
        if previous.manifest.run_id != manifest.after_run_id:
            raise StageChainError(
                f"The previous criterion's thresholding at {previous.folder} was re-run after "
                f"this one. Re-run thresholding of the criteria after it."
            )
    return loaded


def check_scores_fit(pre: LoadedManifest, conf) -> None:
    """Check that the scores of a preprocessing run fit the settings of a run.

    The unit of the cutoff depends on the mode. Without this check, a cutoff for
    one mode could be applied to the scores of another. Other settings that have
    changed since are not noticed.

    Parameters
    ----------
    pre : LoadedManifest
        Manifest of the preprocessing run.
    conf : user_config

    Raises
    ------
    StageChainError
        If the mode or the voxel size differs.
    """
    made = pre.manifest
    scores = f"The scores in {pre.resolve(made.scores_path)}"
    if made.mode != conf.mode:
        raise StageChainError(
            f"{scores} come from a '{made.mode}' run, but the config's mode is '{conf.mode}'. "
            f"Re-run preprocessing or use a config with mode '{made.mode}'.")
    if made.voxel_size != conf.voxel_size:
        raise StageChainError(
            f"{scores} have a voxel size of {made.voxel_size:g} m, but the config's voxel size is "
            f"{conf.voxel_size:g} m. Re-run preprocessing or use a config with voxel_size {made.voxel_size:g}.")
