"""Decide which voxels of the maximum volume are kept and which are carved.

This is the second stage of a run. It reads the scores of preprocessing and
writes a mask of the voxels to keep. Another threshold needs no new scores, so
this stage can run again without preprocessing.

Contents
--------
- `thresholding` checks the input and calls `_run_thresholding`, which reads the
  scores and the voxels, clears the folder and does the work.
  `ThresholdingResult` says where the files are.
- `_threshold_shared.py` holds the steps that all modes need.
- `_threshold_performance.py` carves for daylight, irradiance, benefit and
  radiative cooling.
- `_threshold_view.py` carves for a view.

Background
----------
The Background of carving.py explains terms such as test point, context and
maximum volume. The modes are sun hours, the angle rule (nothing above a sloping
plane), daylight, irradiance (solar energy over a period, in the strict sense
irradiation), benefit (solar gains that are useful for heating), radiative
cooling (heat lost to the sky) and view.

The score of a voxel says how much sun, sky or view it blocks. All voxels with a
score above one number, the cutoff, are carved. A higher cutoff therefore carves
less. The setting `threshold` is either the cutoff itself or a target, such as
the share of the view to keep. This stage then finds the cutoff for the target.

Two rules then act on whole columns of voxels. `carve_above`, which is on by
default, carves what stands above a carved voxel, so that it does not float. The
slope limit (`max_slope_deg`) lowers columns that rise too steeply above their
neighbours.

A criterion is one demand of the user: a mode, its test surfaces and a rule for
carving. A chain is a list of criteria. Each criterion receives the voxels that
the one before it kept, and it can carve only those.

The kept volume is a space that must not be carved, given by the user as a
closed mesh. Its voxels are kept even if they then float. The name does not mean
what is left of the maximum volume after carving, which is the envelope.

An empty site has nothing of the maximum volume on it, but its surroundings
still block rays (see carving.py). For a view, `protect_hidden_views` leaves out
the context. If `context_blocks_rays` is off, the context and the terrain are
both left out for a view. The performance is the sun or sky that reaches the
test surfaces after carving, as a share of what reaches them on an empty site.
The view kept is the same share for a view.

Files
-----
- `mask.npy`: boolean array in the shape of the grid, True for the voxels that
  are kept.
- `scores_compared_with_cutoff.npy`: float32 array in the shape of the grid, the
  values that are compared with the cutoff. They are the scores after smoothing,
  or heights in metres under `view_from_height`. If `carve_above` is on, they
  include its effect (see `carve_above_scores`).
- `view_cells_open.npz`: how much of the view is open, for each view cell or
  each sample on a target (see `_save_view_cells`). View mode only.
- `kept_volume_voxels.npy`: boolean array in the shape of the grid, True for
  the voxels inside the kept volume. Only if there is one.
- `diagnostics/`: numbers and timings of the run, and a histogram if
  `diagnostic_plots` is on.
- `manifest.json`: the settings that were applied and the paths of the files. It
  also names the preprocessing run and, in a chain, the thresholding run of the
  previous criterion.
"""
from __future__ import annotations
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Optional, Union, overload
import numpy as np
from ..settings.load_config import user_config
from ..errors import StageChainError
from ..settings.pydantic_schemas import ThresholdingManifest, ThresholdSpec
from ..run_context import Issue, RunContext, stage_context
from ..settings.stage_settings import RunOptions, ThresholdingSettings
from ._performance_readout import earlier_curve
from ._reporting import remove_run_report
from ._util import _resolve_cfg, ensure_diag
from ._stage_io import (
    LoadedManifest, _manifest_path_of, begin_stage, check_scores_fit, commit_manifest, load_upstream, new_run_id, stored_path,
)
from ._diagnostics import ThresholdingPlotInputs, write_thresholding_diagnostics
from ._threshold_performance import carve_weighted
from ._threshold_shared import Criterion, Masking, apply_score_smoothing, carve_at_cutoff, load_scores, load_voxels, run_summary
from ._threshold_view import carve_view, load_view_heights

if TYPE_CHECKING:
    from .preprocessing import PreprocessingResult

# Files the stage writes, besides manifest.json.
_THRESHOLDING_OUTPUTS = (
    "mask.npy", "scores_compared_with_cutoff.npy", "view_cells_open.npz", "kept_volume_voxels.npy",
    "diagnostics/diagnostic.json", "diagnostics/threshold_histogram.png",
)

@dataclass(frozen=True)
class ThresholdingResult:
    """Paths and figures of a finished thresholding.

    It can be given to `exporting` in place of the path of the manifest.

    Attributes
    ----------
    out_dir : Path
        Folder of the stage.
    mask_path : Path
        Path of `mask.npy`.
    run_id : str
        Identifier of this run. It is new in every run.
    upstream_run_id : str
        Identifier of the preprocessing run that gave the scores.
    upstream_manifest : Path
        Path of the manifest of that run.
    threshold_method : str
        `cutoff`, `performance_kept`, `view_kept` or `view_from_height`.
    threshold_value : float
        The cutoff that was applied. Under `view_from_height`, the height in
        metres that the user asked for.
    voxels_kept, voxels_removed : int
        Numbers of voxels. Together they are the voxels that the criterion
        received.
    retention_pct : float
        Voxels kept, in percent of those received.
    issues : tuple of Issue
        Warnings and notes for the user. They do not stop the run.
    performance : float or None
        Performance after carving, between 0 and 1. None if it was not measured.
    volume : float or None
        Voxels kept as a share of the maximum volume. It is calculated together
        with the performance, and is None without it.
    """
    out_dir: Path
    mask_path: Path
    run_id: str
    upstream_run_id: str
    upstream_manifest: Path
    threshold_method: str = ""
    threshold_value: float = 0.0
    voxels_kept: int = 0
    voxels_removed: int = 0
    retention_pct: float = 0.0
    issues: tuple[Issue, ...] = ()
    performance: Optional[float] = None
    volume: Optional[float] = None
    @property
    def manifest_path(self) -> Path:
        """Return the path of the manifest, which the next stages read."""
        return self.out_dir / "manifest.json"
    def __fspath__(self) -> str:
        return str(self.manifest_path)

@overload
def thresholding(volume: "PreprocessingResult", cfg: Union[user_config, str, Path], out_dir: Union[str, Path],
                 after: Union[ThresholdingResult, str, Path, None] = None) -> ThresholdingResult: ...
@overload
def thresholding(volume: Union[str, Path], cfg: Union[user_config, str, Path], out_dir: Union[str, Path],
                 after: Union[ThresholdingResult, str, Path, None] = None) -> ThresholdingResult: ...

def thresholding(
    volume: Union["PreprocessingResult", str, Path],
    cfg: Union[user_config, str, Path],
    out_dir: Union[str, Path],
    after: Union[ThresholdingResult, str, Path, None] = None,
) -> ThresholdingResult:
    """Decide which voxels are kept, from their scores and a threshold.

    Second stage of a run. Every voxel whose score is above a cutoff is carved.
    The cutoff is given by the user, or found as the one that carves the least
    while it reaches a target.

    Parameters
    ----------
    volume : PreprocessingResult, str or Path
        The result of `preprocessing`, or the path of its folder or manifest.
    cfg : user_config, str or Path
        The settings, or the path of a YAML or JSON file with them. The mode
        must be that of the preprocessing run.
    out_dir : str or Path
        Folder for the files, created if needed. The files of an earlier run in
        it are deleted once the earlier stages have been checked.
    after : ThresholdingResult, str, Path or None
        The thresholding of the previous criterion, if the run is part of a
        chain. Only voxels that it kept can be kept here.

    Returns
    -------
    ThresholdingResult

    Raises
    ------
    StageChainError
        If a file of an earlier stage is missing, or if that stage has been run
        again since. Also if `cfg` has another mode or voxel size than the
        preprocessing run, if `out_dir` is the folder of the previous criterion,
        if that criterion used another grid, or if `performance_kept` is used
        without a performance measure from preprocessing.
    InputError
        If the file of the kept volume is missing or cannot be read.
    FileNotFoundError
        If the settings file does not exist.
    ConfigError
        If the settings in the file are not valid.

    Notes
    -----
    The setting `threshold` chooses the method:

    - `cutoff`: a number in the unit of the scores, such as m²·h for sun hours,
      kWh for irradiance or m² for daylight. It is the only method for sun
      hours and the angle rule, because no performance is measured for them.
      For the angle rule it must be 0.
    - `performance_kept`: the least carving that keeps this performance.
      For daylight, irradiance, benefit and radiative cooling.
    - `view_kept`: the least carving that keeps this share of the view.
    - `view_from_height`: every test point from this height up keeps its
      whole view. Heights are measured from the lowest test point.

    If a target cannot be reached, the run reports an issue and comes as close
    as it can. docs/modes.md describes the methods and these cases.

    The scores are smoothed first, except for sun hours, the angle rule and
    `view_from_height`. After the cutoff come `carve_above` and the slope limit.
    The module docstring describes the files and the terms.
    """
    with stage_context("thresholding") as context:
        conf = _resolve_cfg(cfg)
        # `begin_stage` deletes the files of this stage in `out_dir`. If that is
        # the folder of the previous criterion, its mask would be lost.
        if after is not None and out_dir is not None:
            if _manifest_path_of(after).parent.resolve() == Path(out_dir).resolve():
                raise StageChainError(
                    f"The output folder {Path(out_dir)} is the previous criterion's thresholding folder; "
                    f"give this criterion its own output folder (--out). The previous output is untouched.")
        pre = load_upstream(volume, "preprocessing")
        previous = None if after is None else load_upstream(after, "thresholding")
        check_scores_fit(pre, conf)
        return _run_thresholding(
            ThresholdingSettings.from_config(conf), RunOptions.from_config(conf),
            pre, out_dir, context, previous)


def _run_thresholding(settings: ThresholdingSettings, options: RunOptions, upstream: LoadedManifest,
                      out_dir: Union[str, Path, None], context: RunContext,
                      previous: LoadedManifest | None = None) -> ThresholdingResult:
    """Run the stage with settings that are already checked.

    Parameters
    ----------
    settings : ThresholdingSettings
        Settings of this stage.
    options : RunOptions
        Device and diagnostics options.
    upstream : LoadedManifest
        Manifest of the preprocessing run.
    out_dir : str, Path or None
        Folder for the files (see `begin_stage`). The files of an earlier run in
        it are deleted once the scores and the voxels have been read.
    context : RunContext
        Collects the issues that are reported during the run.
    previous : LoadedManifest, optional
        Manifest of the thresholding of the previous criterion.

    Returns
    -------
    ThresholdingResult

    Raises
    ------
    StageChainError
        If a file of an earlier run is missing or belongs to another run.
    ValueError
        If the mode is sun hours or the angle rule, and the threshold is not a
        cutoff.
    """
    t0_wall, t0_cpu = time.perf_counter(), time.process_time()
    pre = upstream.manifest
    raw = load_scores(upstream)
    voxels = load_voxels(upstream, previous, settings, options)

    effective = settings.effective_values(pre.mode, pre.voxel_size)
    threshold = ThresholdSpec.model_validate(effective["threshold"])
    if pre.scores_kind == "violation_count" and threshold.method != "cutoff":
        raise ValueError(
            f"Scores in {upstream.resolve(pre.scores_path)} are violation counts (preprocessing mode "
            f"'{pre.mode}'), but the config requests threshold method "
            f"'{threshold.method}'. Use a numeric threshold (a raw-score cutoff) "
            f"or match the config mode to the preprocessing run."
        )
    # `view_from_height` compares heights and not scores, so the scores are not
    # smoothed.
    heights = load_view_heights(upstream, tuple(pre.shape)) if threshold.method == "view_from_height" else None

    # Performance at a series of cutoffs, from the last run in this folder. It is
    # used again if only the threshold has changed. `begin_stage` deletes the
    # file that holds it.
    earlier = None if out_dir is None else earlier_curve(Path(out_dir))
    out_path = begin_stage(out_dir, _THRESHOLDING_OUTPUTS)
    # In the usual layout, the report is in the folder above this one.
    if out_path.name == "thresholding":
        remove_run_report(out_path.parent)

    scores, smoothing = apply_score_smoothing(
        raw, pre.scores_kind, pre.voxel_size, settings.score_smoothing if heights is None else 0.0, voxels.received)
    scores = scores.astype(np.float32, copy=False)
    masking = Masking.of(voxels, scores if heights is None else heights, effective)
    # The app draws the cutoff in a histogram of these values.
    compared_path = out_path / "scores_compared_with_cutoff.npy"
    np.save(compared_path, masking.compared, allow_pickle=False)

    criterion = Criterion(upstream, previous, settings, options, effective, threshold, voxels, masking, out_path)
    if pre.mode == "view":
        carving = carve_view(criterion)
    elif pre.scores_kind == "weighted_sum":
        carving = carve_weighted(criterion, earlier)
    else:
        carving = carve_at_cutoff(criterion)

    mask_path = out_path / "mask.npy"
    np.save(mask_path, carving.masks.final, allow_pickle=False)
    protected_path = None
    if voxels.has_kept_volume:
        protected_path = out_path / "kept_volume_voxels.npy"
        np.save(protected_path, voxels.protected, allow_pickle=False)
    summary = run_summary(criterion, scores, smoothing, carving)
    summary["timings"] = {
        "wall_seconds": float(time.perf_counter() - t0_wall),
        "cpu_seconds": float(time.process_time() - t0_cpu),
    }
    write_thresholding_diagnostics(
        summary, ensure_diag(out_path),
        ThresholdingPlotInputs(
            occupied_scores=masking.values[voxels.received], threshold_value=carving.value, method=threshold.method,
            score_unit=carving.value_unit or summary["score_unit"]),
        options.diagnostic_plots and not voxels.nothing_left,
    )

    # The manifest must be written last. A folder without one holds an
    # unfinished run.
    run_id = new_run_id()
    commit_manifest(out_path, ThresholdingManifest(
        run_id=run_id,
        mask_path=stored_path(mask_path, out_path),
        scores_compared_with_cutoff_path=stored_path(compared_path, out_path),
        upstream_manifest=stored_path(upstream.manifest_path, out_path),
        upstream_run_id=pre.run_id,
        resolved_threshold=threshold,
        score_smoothing_m=smoothing.radius_m,
        max_slope_deg=masking.max_slope_deg,
        after_manifest=None if previous is None else stored_path(previous.manifest_path, out_path),
        after_run_id=None if previous is None else previous.manifest.run_id,
        kept_volume_path=settings.kept_volume_path if voxels.has_kept_volume else None,
        kept_volume_voxels_path=None if protected_path is None else stored_path(protected_path, out_path),
        view_cells_open_path=(None if carving.view_cells_open_path is None
                              else stored_path(carving.view_cells_open_path, out_path)),
    ))

    return ThresholdingResult(
        out_dir=out_path,
        mask_path=mask_path,
        run_id=run_id,
        upstream_run_id=pre.run_id,
        upstream_manifest=upstream.manifest_path,
        threshold_method=threshold.method,
        threshold_value=carving.value,
        voxels_kept=summary["voxels_kept"],
        voxels_removed=summary["voxels_removed"],
        retention_pct=summary["retention_pct"],
        issues=context.issues_of("thresholding"),
        performance=carving.performance,
        volume=carving.volume,
    )
