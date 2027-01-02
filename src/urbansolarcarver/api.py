"""Run the calculation: all its stages with one call, or each stage by itself.

`run_pipeline` runs the stages for one criterion and `run_chain` for several. A
criterion is one requirement, such as daylight for the houses across the street.
The stages are also available as functions:

- `preprocessing` divides the maximum volume into voxels. The score of each says
  how much sun, sky or view it takes from the test surfaces.
- `thresholding` decides from the scores which voxels are removed. For a view,
  the method `view_from_height` uses the heights of the test points instead.
- `exporting` makes a mesh of the envelope from the voxels that are kept.
- `massing` fills the envelope with floor plates.

Importing this module loads torch and, if it is installed, Warp.
"""
from __future__ import annotations
from pathlib import Path
from typing import Iterable, Optional, Union

from .settings.chain_config import ChainConfig, Criterion, load_chain  # noqa: F401 (public names of this module)
from .settings.load_config import build_config, load_config, user_config
from .api_core import (
    preprocessing, thresholding, exporting, massing,
    PreprocessingResult, ThresholdingResult, ExportingResult, MassingResult,
)
from .api_core.chain import ChainResult, run_chain
from .api_core._stage_io import check_scores_fit, load_upstream
from .api_core.pipeline_result import PipelineResult
from .run_context import RunContext, report_progress, run_context, stage_context
from .settings.stage_settings import PIPELINE_STAGES, stage_folder, stages_needed_for, stages_to_rerun

# For each stage, the stage whose result it is given.
_UPSTREAM_STAGE = {
    "thresholding": "preprocessing",
    "exporting": "thresholding",
    "massing": "thresholding",
}


def run_pipeline(
    config: Union[user_config, str, Path],
    out_dir: Union[str, Path],
    produce: Iterable[str] = ("exporting",),
    start_from: str = "preprocessing",
    context: Optional[RunContext] = None,
    after: Union[ThresholdingResult, str, Path, None] = None,
) -> PipelineResult:
    """Run the stages that some results need, for one criterion.

    Parameters
    ----------
    config : user_config, str or Path
        The settings, or the path of a YAML file with them.
    out_dir : str or Path
        Folder of the run. Each stage writes to the subfolder with its name. The
        `out_dir` in the settings is not used.
    produce : iterable of str
        Stages whose results are wanted: `preprocessing`, `thresholding`,
        `exporting` or `massing`. The stages that they need run too, each once.
    start_from : str
        First stage to run. The stages before it do not run, even if `produce`
        names them. Their results are read from the folder of the run.
    context : RunContext, optional
        Receives the progress and the issues, and can cancel the run. Without
        it, issues become Python warnings.
    after : ThresholdingResult, str or Path, optional
        Result of thresholding for the previous criterion, or the path of its
        folder or manifest. Only if the run is one step of a chain.

    Returns
    -------
    PipelineResult

    Raises
    ------
    ValueError
        If `produce` is empty or names an unknown stage, or if `start_from` is
        not needed for `produce`.
    StageChainError
        If results of an earlier stage are missing or damaged, were replaced
        since, or were made with another mode or voxel size. Other changed
        settings are not noticed.
    RunCancelled
        If the run is cancelled. Stages that have finished keep their files. The
        earlier results of the stage that was running can be lost.

    Notes
    -----
    The errors of the stages and of reading the settings are passed on.
    """
    wanted = [produce] if isinstance(produce, str) else list(produce)
    if not wanted or not set(wanted) <= set(PIPELINE_STAGES):
        raise ValueError(
            f"produce must name at least one of {list(PIPELINE_STAGES)}, got {wanted}")
    path = stages_needed_for(wanted)
    if start_from not in path:
        raise ValueError(
            f"start_from must be one of the stages on the path to {wanted}: "
            f"{list(path)}; got {start_from!r}")
    if context is None:
        context = RunContext(forward_issues_to_warnings=True)

    stage_functions = {
        "preprocessing": lambda upstream, folder: preprocessing(config, folder),
        "thresholding": lambda upstream, folder: thresholding(upstream, config, folder, after=after),
        "exporting": lambda upstream, folder: exporting(upstream, config, folder),
        "massing": lambda upstream, folder: massing(upstream, config, folder),
    }
    results: dict = {}
    issues_before = len(context.issues)
    with run_context(context):
        if not isinstance(config, user_config):
            # Reading the settings can report issues. They belong to this call,
            # so the settings are read inside the context.
            config = load_config(str(config))
        context.raise_if_cancelled()
        if _UPSTREAM_STAGE.get(start_from) == "thresholding":
            # Exporting and massing do not compare the mode and the voxel size
            # of the stored results with the settings. Thresholding does.
            thr = load_upstream(stage_folder(out_dir, "thresholding"), "thresholding")
            check_scores_fit(load_upstream(thr.resolve(thr.manifest.upstream_manifest), "preprocessing"), config)
        for stage in path[path.index(start_from):]:
            with stage_context(stage):
                report_progress(0, 1)
                context.raise_if_cancelled()
                upstream_stage = _UPSTREAM_STAGE.get(stage)
                upstream = results.get(upstream_stage) or (
                    stage_folder(out_dir, upstream_stage) if upstream_stage else None)
                results[stage] = stage_functions[stage](upstream, stage_folder(out_dir, stage))
                report_progress(1, 1)
    return PipelineResult(
        preprocessing=results.get("preprocessing"),
        thresholding=results.get("thresholding"),
        exporting=results.get("exporting"),
        massing=results.get("massing"),
        issues=tuple(context.issues[issues_before:]),
    )


__all__ = [
    "run_pipeline",
    "PipelineResult",
    "run_chain",
    "ChainResult",
    "stages_to_rerun",
    "preprocessing",
    "thresholding",
    "exporting",
    "massing",
    "PreprocessingResult",
    "ThresholdingResult",
    "ExportingResult",
    "MassingResult",
    "load_config",
    "build_config",
    "user_config",
]
