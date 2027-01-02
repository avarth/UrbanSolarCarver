"""Run what the browser app asks for: a carving run or a study.

The service of the app describes the work in a `RunRequest` or a `CheckRequest`
and gives it to `handle_engine_request`. The results are files in the folder
that the request names. Progress and issues go to the `RunContext`.

Importing this module does not load torch. That happens when a request runs.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple, Union

from pydantic import BaseModel, ConfigDict, Field

from .settings.chain_config import ChainConfig, is_chain_file, load_chain
from .settings.load_config import load_config, user_config
from .run_context import RunContext, run_context
from .settings.stage_settings import PIPELINE_STAGES

Overrides = Union[List[str], Dict[str, Any]]


class _EngineRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RunRequest(_EngineRequest):
    """Request for a carving run, with one criterion or with a chain of several.

    Attributes
    ----------
    config : str
        Path of a YAML file. If it has a list `criteria`, `run_chain` runs, and
        otherwise `run_pipeline`.
    produce, start_from : list of str, str
        As in `run_pipeline`.
    run_folder : str
        Folder for the results.
    overrides : list of str or dict
        Settings that replace those of the file: texts of the form `key=value`,
        or settings by name. For a chain, only settings that all criteria share
        are allowed.
    trace_criteria, threshold_from_criterion : list of str, str or None
        As `trace` and `threshold_from` in `run_chain`. They have no effect if
        the config is not a chain.
    """
    config: str
    produce: List[str]
    run_folder: str
    start_from: str = PIPELINE_STAGES[0]
    overrides: Overrides = Field(default_factory=list)
    trace_criteria: Optional[List[str]] = None
    threshold_from_criterion: Optional[str] = None


class CheckRequest(_EngineRequest):
    """Request for a study of the Simulate workspace (see `simulate_study`).

    Attributes
    ----------
    test_surface_path : str or None
        Test surfaces that were drawn for the study. None if there are none.
    out_dir : str
    settings : dict
        Settings of `CheckSettings` by name.
    max_volume_path : str
    run_folder : str or None
        Folder of the carving run, for the envelope and the massing.
    context_path, terrain_path : str or None
    ground_disc : tuple of float or None
        X and Y of the centre, and radius, of the ground that is sampled, in
        metres. Needed if the settings choose the ground as a test surface.
    voxel_size : float
        Used for the envelope and the massing if the files of their run do not
        give it, in metres.
    device : str
        As in `resolve_compute_device`.
    base_volume_path : str or None
        Part of the maximum volume below the base height, for a study of it.
        None if the project has no base height.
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
    base_volume_path: Optional[str] = None


EngineRequest = Union[RunRequest, CheckRequest]


def handle_engine_request(request: EngineRequest, session, context: Optional[RunContext] = None) -> None:
    """Run a request.

    Parameters
    ----------
    request : RunRequest or CheckRequest
    session : CarverSession
        It keeps its stored values. Graphics memory that is not in use is
        released after every request, also after a failed one.
    context : RunContext, optional
        Receives the progress and the issues, and can cancel the run. Without
        it, the issues are lost.

    Notes
    -----
    The errors of the engine are passed on.
    """
    context = context if context is not None else RunContext()
    try:
        with run_context(context):
            # Reading the settings can report issues. It is therefore done
            # inside the context.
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
    """Run a study."""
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
