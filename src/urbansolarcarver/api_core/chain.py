"""Carve for several criteria, one after the other, on the same voxel grid.

A criterion is one demand of the user, such as sun hours on a facade. Each
criterion can carve only the voxels that the one before it kept. Exporting and
massing then use the result of the last one. The Background of thresholding.py
explains the terms.

Files
-----
The folder of the run contains:

- `criteria/<id>/preprocessing` and `criteria/<id>/thresholding`: the folders of
  each criterion, where `<id>` is its identifier.
- `criteria/chain.json`: a list with the identifier, name and mode of each
  criterion, and the `run_id` of its thresholding. The run report reads it.
- `exporting` and `massing`: the folders of these stages.
- `run_report.md`: the run report. Exporting and massing write it.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Collection, Iterable, Optional, Union

from ..settings.chain_config import ChainConfig, load_chain
from ..run_context import (
    CRITERIA_PROGRESS, Issue, RunContext, criterion_context, report_progress, run_context, stage_context,
)
from ..settings.stage_settings import PIPELINE_STAGES, stage_folder, stages_needed_for
from ._stage_io import load_upstream
from .exporting import ExportingResult, exporting
from .massing import MassingResult, massing
from .pipeline_result import PipelineResult
from .preprocessing import preprocessing
from .thresholding import thresholding

# Stages that run for each criterion.
_CRITERION_STAGES = ("preprocessing", "thresholding")
CRITERIA_FOLDER = "criteria"
CHAIN_FILE = "chain.json"


@dataclass(frozen=True)
class ChainResult:
    """Results of one call of `run_chain`.

    Attributes
    ----------
    criteria : tuple of PipelineResult
        One for each criterion, in order, with its preprocessing and
        thresholding and the issues of both. A stage that did not run has the
        result None.
    exporting : ExportingResult or None
    massing : MassingResult or None
        Built from the last criterion. None if the stage did not run.
    issues : tuple of Issue
        All issues of the call, in the order in which they were reported.
    """
    criteria: tuple[PipelineResult, ...]
    exporting: Optional[ExportingResult]
    massing: Optional[MassingResult]
    issues: tuple[Issue, ...]


def criterion_folder(run_folder: Union[Path, str], criterion_id: str, stage: str) -> Path:
    """Return the folder of a stage for one criterion of a chain."""
    return Path(run_folder) / CRITERIA_FOLDER / criterion_id / stage


@dataclass(frozen=True)
class _CriterionSteps:
    """Stages that a call of `run_chain` runs for one criterion.

    Attributes
    ----------
    traced : bool
        Run preprocessing, which traces the rays.
    thresholded : bool
        Run thresholding.
    """
    traced: bool
    thresholded: bool


def _criterion_steps(criteria, ran, start_from, trace, threshold_from) -> list[_CriterionSteps]:
    """Return which stages run for each criterion.

    If a criterion is thresholded again, the voxels that it keeps can change.
    Every criterion after it must then be thresholded again too.

    Parameters
    ----------
    criteria : sequence of Criterion
    ran : list of str
        Which of preprocessing and thresholding the call runs at all.
    start_from, trace, threshold_from
        As in `run_chain`.

    Returns
    -------
    list of _CriterionSteps
        One for each criterion, in order.
    """
    steps = []
    thresholding_started = start_from == "thresholding" and threshold_from is None
    for criterion in criteria:
        traced = "preprocessing" in ran and (trace is None or criterion.id in trace)
        if traced or criterion.id == threshold_from:
            thresholding_started = True
        steps.append(_CriterionSteps(traced=traced, thresholded="thresholding" in ran and thresholding_started))
    return steps


def _check_the_folders_it_reads(run_folder: Path, criteria, steps: list[_CriterionSteps], ran, stages_to_run) -> None:
    """Check the results of earlier runs that this run will read.

    The run would find an unusable folder only when it reaches it, after it has
    replaced the results of other criteria. This check finds it before anything
    is changed. The run writes none of these folders before it reads them, so
    the check sees what the run would see. This holds only if the criteria have
    the same order as in the earlier run. The order is not checked.

    These folders are read:

    - The preprocessing of a criterion that is thresholded but not traced.
    - The thresholding of a criterion that is not thresholded again, if a later
      one is.
    - The thresholding of the last criterion, if the run starts at exporting or
      massing.

    Only the manifests are checked. Each stage checks later whether the files
    that it reads exist, such as the scores. Thresholding also checks whether a
    criterion has the mode of its preprocessing, and whether it has the voxel
    grid of the criterion before it.

    Raises
    ------
    StageChainError
        For the first folder that cannot be used.
    """
    for criterion, step in zip(criteria, steps):
        if step.thresholded and not step.traced:
            load_upstream(criterion_folder(run_folder, criterion.id, "preprocessing"), "preprocessing")
        elif not step.thresholded and "thresholding" in ran:
            load_upstream(criterion_folder(run_folder, criterion.id, "thresholding"), "thresholding")
    builds_from_the_last = any(stage in stages_to_run for stage in ("exporting", "massing"))
    if builds_from_the_last and criteria and "thresholding" not in ran:
        load_upstream(criterion_folder(run_folder, criteria[-1].id, "thresholding"), "thresholding")


def run_chain(
    chain: Union[ChainConfig, str, Path],
    out_dir: Union[str, Path, None] = None,
    produce: Iterable[str] = ("exporting",),
    start_from: str = "preprocessing",
    context: Optional[RunContext] = None,
    trace: Optional[Collection[str]] = None,
    threshold_from: Optional[str] = None,
) -> ChainResult:
    """Carve for the criteria of a chain and build the envelope or the massing.

    Parameters
    ----------
    chain : ChainConfig, str or Path
        The chain, or the path of a YAML file with a list `criteria`.
    out_dir : str or Path, optional
        Folder of the run. Without it, `out_dir` from the settings of the chain.
    produce : iterable of str
        Stages whose results are wanted: `preprocessing`, `thresholding`,
        `exporting` or `massing`. The stages that they need run too.
    start_from : str
        First stage to run. The results of the stages before it are read from
        the folder of the run. The run does not check whether they were made
        with the settings of `chain`. Only the mode is compared, and only for
        the criteria that are thresholded again.

        If a criterion was moved or removed since the earlier run, all criteria
        must be thresholded again. Otherwise the envelope can be wrong without a
        message.
    context : RunContext, optional
        Receives the progress and the issues, and can cancel the run. Without
        it, issues become Python warnings. While a criterion runs, its `id` is
        in `context.current_criterion` and in each issue.
    trace : collection of str, optional
        Identifiers of the criteria whose rays are traced. The others use their
        existing preprocessing. Without it, all are traced. Used only if
        `start_from` is `preprocessing`.
    threshold_from : str, optional
        Identifier of a criterion. It is thresholded, and so are all after it.
        What happens to those before it depends on `start_from`:

        - `thresholding`: they keep their results. Without `threshold_from`, all
          criteria are thresholded.
        - `preprocessing`: the first traced criterion and all after it are
          thresholded in any case. `threshold_from` therefore has an effect only
          if it comes before the first traced criterion.
        - `exporting` or `massing`: `threshold_from` is not used.

    Returns
    -------
    ChainResult

    Raises
    ------
    ValueError
        If `produce` is empty or names an unknown stage, or if `start_from` is
        not needed for `produce`. Also if `trace` contains no identifier of a
        criterion of the chain, or if `threshold_from` is not such an
        identifier. Both are checked only if `start_from` uses them. An unknown
        identifier beside a known one in `trace` is ignored.
    StageChainError
        If earlier results that the run needs are missing, or if an earlier
        stage has been run again since. The manifests are checked before any
        stage runs. If this check fails, the folder is unchanged.

        Other faults are found later, when some results are already replaced or
        deleted. A stage stops if a file that it reads is missing. Thresholding
        also stops if a criterion has another mode than its preprocessing, or
        another voxel grid than the criterion before it.
    RunCancelled
        If the run is cancelled. Stages that have finished keep their files. The
        earlier results of the stage that was running are lost.

    Notes
    -----
    The errors of the stages and of loading the chain are passed on. Exporting
    and massing use the settings that the criteria share.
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

    issues_before = len(context.issues)
    criteria_results = []
    exporting_result = massing_result = None
    with run_context(context):
        if not isinstance(chain, ChainConfig):
            # Loading can report issues about the settings. They belong to this
            # call, so the chain is loaded inside the context.
            chain = load_chain(str(chain))
        run_folder = Path(out_dir) if out_dir is not None else Path(chain.shared.out_dir)
        criteria = chain.criteria
        stages_to_run = path[path.index(start_from):]
        ran = [stage for stage in _CRITERION_STAGES if stage in stages_to_run]
        if trace is not None and start_from == "preprocessing" and not {c.id for c in criteria} & set(trace):
            raise ValueError(f"trace names no criterion of the chain (ids {[c.id for c in criteria]}): {sorted(trace)}")
        if threshold_from is not None and start_from in _CRITERION_STAGES and threshold_from not in {c.id for c in criteria}:
            raise ValueError(f"threshold_from names no criterion of the chain (ids {[c.id for c in criteria]}): {threshold_from!r}")
        steps = _criterion_steps(criteria, ran, start_from, trace, threshold_from)
        _check_the_folders_it_reads(run_folder, criteria, steps, ran, stages_to_run)
        if "thresholding" in ran:
            # If the run stops early, the old list would describe results that
            # are partly replaced.
            (run_folder / CRITERIA_FOLDER / CHAIN_FILE).unlink(missing_ok=True)

        previous = None
        thresholding_run_ids = []
        for position, (criterion, step) in enumerate(zip(criteria, steps), start=1):
            with criterion_context(criterion.id), stage_context(CRITERIA_PROGRESS):
                context.raise_if_cancelled()
                report_progress(position - 1, len(criteria))
                first_new_issue = len(context.issues)
                pre = thr = None
                pre_folder = criterion_folder(run_folder, criterion.id, "preprocessing")
                thr_folder = criterion_folder(run_folder, criterion.id, "thresholding")
                if step.traced:
                    pre = preprocessing(criterion.config, pre_folder)
                if step.thresholded:
                    thr = thresholding(pre if pre is not None else pre_folder, criterion.config, thr_folder,
                                       after=previous)
                previous = thr if thr is not None else thr_folder
                if "thresholding" in ran:
                    thresholding_run_ids.append(
                        thr.run_id if thr is not None else load_upstream(thr_folder, "thresholding").manifest.run_id)
                report_progress(position, len(criteria))
            criteria_results.append(PipelineResult(
                preprocessing=pre, thresholding=thr, exporting=None, massing=None,
                issues=tuple(context.issues[first_new_issue:])))

        if "thresholding" in ran:
            _write_chain_file(run_folder, chain, thresholding_run_ids)

        last = previous
        for stage, function in (("exporting", exporting), ("massing", massing)):
            if stage not in stages_to_run:
                continue
            with stage_context(stage):
                report_progress(0, 1)
                context.raise_if_cancelled()
                result = function(last, chain.shared, stage_folder(run_folder, stage))
                report_progress(1, 1)
            if stage == "exporting":
                exporting_result = result
            else:
                massing_result = result
    return ChainResult(
        criteria=tuple(criteria_results),
        exporting=exporting_result,
        massing=massing_result,
        issues=tuple(context.issues[issues_before:]),
    )


def _write_chain_file(run_folder: Path, chain: ChainConfig, thresholding_run_ids) -> None:
    """Write `chain.json`, from which the run report finds the criteria."""
    listed = [{"id": criterion.id, "name": criterion.name, "mode": criterion.config.mode,
               "thresholding_run_id": run_id}
              for criterion, run_id in zip(chain.criteria, thresholding_run_ids)]
    folder = run_folder / CRITERIA_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    (folder / CHAIN_FILE).write_text(json.dumps({"criteria": listed}, indent=2), encoding="utf-8")
