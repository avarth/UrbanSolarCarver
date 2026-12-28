"""The two requests the browser app's service sends to the engine, and their replies.

:class:`RunRequest` runs the stages of a config or a chain, :class:`CheckRequest` runs one Simulate study.
:func:`handle_engine_request` runs a request inside a run context and returns its reply; engine errors propagate
to the caller.

Importing this module does not import torch: the stage functions are imported when a request runs.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, ConfigDict, Field

from .chain_config import ChainConfig, is_chain_file, load_chain
from .load_config import load_config, user_config
from .run_context import RunContext, run_context
from .stage_settings import PIPELINE_STAGES, stage_folder

# ``key=value`` strings, or a mapping of typed values.
Overrides = Union[List[str], Dict[str, Any]]


# ---- Requests ---------------------------------------------------------------

class _EngineRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RunRequest(_EngineRequest):
    """Run the stages needed to produce *produce* in *run_folder*
    (:func:`urbansolarcarver.api.run_pipeline`).  *config* is a YAML path;
    when it is a chain file (a ``criteria:`` list) the request runs :func:`urbansolarcarver.api.run_chain`
    and the overrides set shared settings only.  *trace_criteria* (chain only,
    ignored otherwise) lists the criterion ids to trace again when starting
    from preprocessing; the others reuse their existing preprocessing.
    *threshold_from_criterion* (chain only) names the criterion thresholding starts at:
    with *trace_criteria*, one that comes before the first traced one; when starting
    from thresholding, any one, the criteria before it keeping their thresholding."""
    config: str
    produce: List[str]
    run_folder: str
    start_from: str = PIPELINE_STAGES[0]
    overrides: Overrides = Field(default_factory=list)
    trace_criteria: Optional[List[str]] = None
    threshold_from_criterion: Optional[str] = None


class CheckRequest(_EngineRequest):
    """Run one Simulate study (:func:`urbansolarcarver.solar_check.simulate_study`) into *out_dir*.

    The columns are ``open`` and the geometry the settings name (``geometry``): ``max_volume`` (*max_volume_path*), or the
    ``envelope`` or ``massing`` from *run_folder*; ``open`` alone for ``none``.  *context_path* and *terrain_path* block in every
    column.  *settings* are CheckSettings values.
    *test_surface_path* is None for a study that samples only the sources of the settings' ``surfaces_from``.
    *voxel_size* is the envelope's and massing's surface tolerance when their run folder does not record it.
    *ground_disc* (centre x, centre y, radius) is the circle of ground a study samples when the settings' ``surfaces_from`` names it.
    """
    test_surface_path: Optional[str] = None
    out_dir: str
    settings: Dict[str, Any]
    max_volume_path: str
    run_folder: Optional[str] = None
    context_path: Optional[str] = None
    terrain_path: Optional[str] = None
    ground_disc: Optional[Tuple[float, float, float]] = None
    voxel_size: float = 1.0
    device: str = "auto"
    # The part of the maximum volume a base height keeps, for a study whose geometry is "base_volume"; None without a base height.
    base_volume_path: Optional[str] = None


EngineRequest = Union[RunRequest, CheckRequest]


# ---- Replies ----------------------------------------------------------------

class IssueReply(BaseModel):
    """A condition the run reported (see ``run_context.Issue``)."""
    stage: Optional[str]
    code: str
    message: str


class RunReply(BaseModel):
    """The folders of the stages that ran, the manifest of the last of them,
    the produced files, and the issues of the run."""
    status: Literal["ok"] = "ok"
    stage_folders: Dict[str, str]
    manifest: str
    issues: List[IssueReply]
    export_path: Optional[str] = None
    plates_path: Optional[str] = None
    mesh_path: Optional[str] = None
    export_mesh_path: Optional[str] = None     # the plates in final_mesh_format (mesh_path itself for OBJ)


class CheckReply(BaseModel):
    """Where the check wrote its summary, and the issues of the request."""
    status: Literal["ok"] = "ok"
    summary_path: str
    issues: List[IssueReply]


EngineReply = Union[RunReply, CheckReply]


# ---- Handling ------------------------------------------------------------------

def handle_engine_request(request: EngineRequest, session, context: Optional[RunContext] = None) -> EngineReply:
    """Run *request* and return its reply; engine errors propagate.

    *session* is the caller's CarverSession (anything with a
    ``release_memory`` method); unused GPU memory is released after every
    request, successful or not, while the session cache
    stays.  *context* receives progress, issues and cancellation; a new one
    is used when it is None.
    """
    context = context if context is not None else RunContext()
    try:
        with run_context(context):
            if isinstance(request, CheckRequest):
                return _check(request, context)
            # The config is built inside the run context, so the issues its
            # validators report reach the reply.
            if is_chain_file(request.config):
                return _run_chain(request, load_chain(request.config, request.overrides), context)
            return _run(request, load_config(request.config, request.overrides), context)
    finally:
        session.release_memory()


def _issue_replies(context: RunContext) -> List[IssueReply]:
    return [IssueReply(stage=issue.stage, code=issue.code, message=issue.message)
            for issue in context.issues]


def _run(request: RunRequest, config: user_config, context: RunContext) -> RunReply:
    from . import api
    result = api.run_pipeline(config, request.run_folder, produce=request.produce,
                              start_from=request.start_from, context=context)
    ran = [stage for stage in PIPELINE_STAGES if getattr(result, stage) is not None]
    return _run_reply({stage: stage_folder(request.run_folder, stage) for stage in ran}, result, context)


def _run_chain(request: RunRequest, chain: ChainConfig, context: RunContext) -> RunReply:
    """Run a chain; the reply is a normal run's, filled for each criterion stage from the folder of the last criterion
    that ran it (a run that traces only some criteria may leave the last one untouched) and from the chain's exporting
    and massing."""
    from . import api
    from .api_core.chain import criterion_folder
    result = api.run_chain(chain, request.run_folder, produce=request.produce,
                           start_from=request.start_from, context=context, trace=request.trace_criteria,
                           threshold_from=request.threshold_from_criterion)
    folders = {}
    for stage in ("preprocessing", "thresholding"):
        ran = [criterion.id for criterion, criterion_result in zip(chain.criteria, result.criteria)
               if getattr(criterion_result, stage) is not None]
        if ran:
            folders[stage] = criterion_folder(request.run_folder, ran[-1], stage)
    folders.update({stage: stage_folder(request.run_folder, stage)
                    for stage in ("exporting", "massing") if getattr(result, stage) is not None})
    return _run_reply(folders, result, context)


def _run_reply(folders: Dict[str, Path], result, context: RunContext) -> RunReply:
    """The reply for the stages that ran (*folders*, in stage order) of a result with ``exporting`` and ``massing``."""
    return RunReply(
        stage_folders={stage: str(folder) for stage, folder in folders.items()},
        manifest=str(list(folders.values())[-1] / "manifest.json"),
        issues=_issue_replies(context),
        export_path=str(result.exporting.export_path) if result.exporting else None,
        plates_path=str(result.massing.plates_path) if result.massing else None,
        mesh_path=str(result.massing.mesh_path) if result.massing else None,
        export_mesh_path=str(result.massing.export_mesh_path) if result.massing else None,
    )


def _check(request: CheckRequest, context: RunContext) -> CheckReply:
    """Run the study; progress goes to the context's callback per kernel launch and a cancel raises RunCancelled
    between launches (solar_check.evaluate_test_points)."""
    from .check_settings import build_check_settings
    from .run_context import stage_context
    from .solar_check import SUMMARY_FILE, simulate_study
    settings = build_check_settings(request.settings)
    context.raise_if_cancelled()
    with stage_context("check"):
        simulate_study(request.test_surface_path, request.max_volume_path, settings, run_folder=request.run_folder,
                       context_path=request.context_path, terrain_path=request.terrain_path,
                       ground_disc=request.ground_disc, out_dir=request.out_dir,
                       voxel_size=request.voxel_size, device=request.device, base_volume_path=request.base_volume_path)
    return CheckReply(summary_path=str(Path(request.out_dir) / SUMMARY_FILE), issues=_issue_replies(context))
