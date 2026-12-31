"""The two requests the browser app's service sends to the engine.

:class:`RunRequest` runs the stages of a config or a chain, :class:`CheckRequest` runs one Simulate study.
:func:`handle_engine_request` runs a request inside a run context. The results are the files in the request's folder; the
progress and the issues go to the context, and engine errors propagate to the caller.

Importing this module does not import torch: the stage functions are imported when a request runs.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple, Union

from pydantic import BaseModel, ConfigDict, Field

from .settings.chain_config import ChainConfig, is_chain_file, load_chain
from .settings.load_config import load_config, user_config
from .run_context import RunContext, run_context
from .settings.stage_settings import PIPELINE_STAGES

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
    """Run one Simulate study (:func:`urbansolarcarver.envelope.solar_check.simulate_study`) into *out_dir*.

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


# ---- Handling ------------------------------------------------------------------

def handle_engine_request(request: EngineRequest, session, context: Optional[RunContext] = None) -> None:
    """Run *request*; engine errors propagate.

    *session* is the caller's CarverSession (anything with a
    ``release_memory`` method); unused GPU memory is released after every
    request, successful or not, while the session cache
    stays.  *context* receives progress, issues and cancellation; a new one
    is used when it is None.
    """
    context = context if context is not None else RunContext()
    try:
        with run_context(context):
            # The config is built inside the run context, so the issues its
            # validators report reach the context.
            if isinstance(request, CheckRequest):
                _check(request, context)
            elif is_chain_file(request.config):
                _run_chain(request, load_chain(request.config, request.overrides), context)
            else:
                _run(request, load_config(request.config, request.overrides), context)
    finally:
        session.release_memory()


def _run(request: RunRequest, config: user_config, context: RunContext) -> None:
    from . import api
    api.run_pipeline(config, request.run_folder, produce=request.produce, start_from=request.start_from, context=context)


def _run_chain(request: RunRequest, chain: ChainConfig, context: RunContext) -> None:
    from . import api
    api.run_chain(chain, request.run_folder, produce=request.produce, start_from=request.start_from, context=context,
                  trace=request.trace_criteria, threshold_from=request.threshold_from_criterion)


def _check(request: CheckRequest, context: RunContext) -> None:
    """Run the study; progress goes to the context's callback per kernel launch and a cancel raises RunCancelled
    between launches (solar_check.evaluate_test_points)."""
    from .settings.check_settings import build_check_settings
    from .run_context import stage_context
    from .envelope.solar_check import simulate_study
    settings = build_check_settings(request.settings)
    context.raise_if_cancelled()
    with stage_context("check"):
        simulate_study(request.test_surface_path, request.max_volume_path, settings, run_folder=request.run_folder,
                       context_path=request.context_path, terrain_path=request.terrain_path,
                       ground_disc=request.ground_disc, out_dir=request.out_dir,
                       voxel_size=request.voxel_size, device=request.device, base_volume_path=request.base_volume_path)
