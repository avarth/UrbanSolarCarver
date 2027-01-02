"""Execute carving runs and simulations, one at a time.

A carving run executes the stages that `choose_stages` finds. A study is a
calculation of one quantity at the test points, such as the solar energy. A
simulation executes all studies that have no up-to-date result. A job is either
a carving run or a simulation. Each job runs on a thread of its own, so that the
service can answer requests meanwhile.

A job reports its progress, its issues and its end as events. An issue is
something that the user should know about a job that continues. `RunState` keeps
all events of a job. The app can therefore connect at any time, also after the
end, and still receives every event. The events are lost when the projects
folder changes or the service stops.

Importing this module does not import torch, which takes long. The first job
imports it, unless `GpuWarmUp` has done so already.
"""
from __future__ import annotations

import logging
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

from ..errors import ConfigError, InputError, RunCancelled, StageChainError, ViewRegionTooSmallError
from ..run_context import CRITERIA_PROGRESS, IssueValue, RunContext
from ..settings.stage_settings import PIPELINE_STAGES
from . import project_config, simulation, stored_files, study_changes, test_surfaces, typical_building, view_features
from .api_models import FieldErrorReply, StartRunReply
from .project_config import naming_criterion
from .projects import RUN_FOLDER, ProjectError, ProjectStore
from .studies import find_study
from .stage_records import (
    RunSettings, StageChoice, choose_stages, forget_stages, missing_inputs, record_finished_stages, record_stages,
    run_settings, stage_run_ids,
)

_log = logging.getLogger(__name__)

STAGE_CHAIN_MESSAGE = "Results are out of date; run again from the start."
EXPORTED_MESH_PATTERN = "export.*"
# plates.json, plates.obj and the storeys in the chosen format.
MASSING_RESULT_PATTERN = "plates.*"
RESULT_FILES = ("run_report.md",)


class RunConflict(ProjectError):
    """Error for a request that is refused because a job is active (status 409).

    Parameters
    ----------
    project : str
        Project of the active carving run or simulation.
    before : str or None
        What the user wants to do, such as "changing the projects folder". It
        ends the message.
    """

    def __init__(self, project: str, before: str | None = None):
        ending = "" if before is None else f" before {before}"
        super().__init__(f"A run of project '{project}' is active. Wait for it to finish or cancel it{ending}.", status_code=409)


class NoStudyCanRun(ProjectError):
    """Error for a simulation that has nothing to run (status 422).

    The message says why: there is no study, all are up to date, or the reason
    for each study that cannot run.
    """

    def __init__(self, message: str):
        super().__init__(message, status_code=422)


class MissingInputs(ProjectError):
    """Error for a run of a project that lacks an input (status 422).

    Attributes
    ----------
    roles : list of str
        What is missing, from `missing_inputs`.
    """

    def __init__(self, roles: list[str], criterion_names: dict[str, str] | None = None):
        super().__init__(_missing_inputs_message(roles, criterion_names or {}), status_code=422)
        self.roles = roles


def _missing_inputs_message(roles: list[str], criterion_names: dict[str, str]) -> str:
    """Return the message of `MissingInputs`, which says what to do."""
    test_surfaces_prefix = f"{test_surfaces.ROLE}:"
    files = [role for role in roles
             if role not in ("criteria", typical_building.MISSING_ROLE) and not role.startswith(test_surfaces_prefix)]
    sentences = [f"Upload the missing input files first: {', '.join(files)}."] if files else []
    if "criteria" in roles:
        sentences.append("Turn on a criterion to run.")
    if typical_building.MISSING_ROLE in roles:
        sentences.append("Choose a typical building for the energy-weighted criteria: Edit building, in the Settings of the criterion.")
    for role in roles:
        if role.startswith(test_surfaces_prefix):
            criterion_id = role.removeprefix(test_surfaces_prefix)
            sentences.append(f"Choose test surfaces for {criterion_names.get(criterion_id, criterion_id)}.")
    return " ".join(sentences)


class RunState:
    """Events of a job, during the job and after its end.

    One thread adds the events and others read them.

    Attributes
    ----------
    run_id, project : str
    stages : list of str
    events : list of dict
        The app receives them as they are. "type" is "stage_progress", "issue"
        or one of the three that end a job: "run_finished", "run_cancelled" and
        "run_failed".
    finished : bool
    """

    def __init__(self, run_id: str, project: str, stages: list[str]):
        self.run_id = run_id
        self.project = project
        self.stages = stages
        self.events: list[dict] = []
        self.finished = False
        self._changed = threading.Condition()

    def emit(self, event: dict) -> None:
        with self._changed:
            self.events.append(event)
            self._changed.notify_all()

    def finish(self, final_event: dict) -> None:
        """Add the last event and set `finished`.

        Both happen in one step, so that no reader sees the one without the
        other.
        """
        with self._changed:
            self.events.append(final_event)
            self.finished = True
            self._changed.notify_all()

    def wait_for_events(self, after: int, timeout: float) -> list[dict]:
        """Return the events that a reader has not seen yet.

        If there are none, wait until one comes, the job ends or the time is
        over.

        Parameters
        ----------
        after : int
            Number of events that the reader has seen.
        timeout : float
            Longest wait in seconds.

        Returns
        -------
        list of dict
            Empty if no new event has come.
        """
        with self._changed:
            self._changed.wait_for(lambda: len(self.events) > after or self.finished, timeout)
            return list(self.events[after:])


@dataclass
class _ActiveRun:
    state: RunState
    context: RunContext
    thread: threading.Thread


class RunWorker:
    """Executor of the jobs, one at a time for all projects.

    The first job creates the `CarverSession`. It keeps calculated values, such
    as the voxels of a mesh, so that later jobs need not calculate them again.

    Parameters
    ----------
    store : ProjectStore
    device : str
        As in `resolve_compute_device`.
    handle_request : callable or None
        Takes the place of `handle_engine_request` in tests.
    session_factory : callable or None
        Takes the place of `CarverSession` in tests.

    Notes
    -----
    `_start_lock` prevents two requests from starting a job at the same moment.
    The thread of a job sets `_active` to None at its end.
    """

    def __init__(self, store: ProjectStore, device: str, handle_request: Callable | None = None,
                 session_factory: Callable[[str], object] | None = None):
        self._store = store
        self._device = device
        self._handle_request = handle_request
        self._session_factory = session_factory
        self._session = None
        self._start_lock = threading.Lock()
        self._active: _ActiveRun | None = None
        self._run_states: dict[str, RunState] = {}

    @property
    def store(self) -> ProjectStore:
        """Return the store of the projects.

        The requests must use the same store, because it holds the lock of each
        project.
        """
        return self._store

    def for_store(self, store: ProjectStore) -> RunWorker:
        """Return a worker for another projects folder with the same session.

        No job may be active, because two workers would then use the session at
        once.
        """
        worker = RunWorker(store, self._device, self._handle_request, self._session_factory)
        worker._session = self._session
        return worker

    def active_project(self) -> str | None:
        """Return the project of the active job, or None.

        The function takes no lock. It can therefore be called while the lock of
        a project is held.
        """
        active = self._active
        return active.state.project if active is not None else None

    def run_state(self, run_id: str) -> RunState | None:
        return self._run_states.get(run_id)

    def cancel(self, run_id: str) -> bool:
        """Ask a job to stop.

        Returns
        -------
        bool
            False if this job is not active.
        """
        active = self._active
        if active is None or active.state.run_id != run_id:
            return False
        active.context.cancel()
        return True

    def start(self, name: str, produce: list[str]) -> StartRunReply:
        """Start a run that brings some results up to date.

        Parameters
        ----------
        name : str
        produce : list of str
            Stages whose results are wanted.

        Returns
        -------
        StartRunReply

        Raises
        ------
        RunConflict
            If a job is active, also one of another project.
        MissingInputs
            If the project lacks an input, or if all criteria are bypassed.
        ProjectError
            With status 404 if there is no such project. With 422 if an input
            file is missing from the project folder or cannot be read.
        CriterionConfigError
            If the settings of a criterion are not valid, or if one of its test
            surfaces is also its view target. Criteria that are bypassed are not
            checked.
        ValueError
            If a name in `produce` is not a stage.
        """
        with self._store.project_lock(name), self._start_lock:
            if self._active is not None:
                raise RunConflict(self._active.state.project)
            stored_files.refresh_changed_inputs(self._store, name)
            stored_files.refuse_missing_files(self._store, name, "run")
            settings = run_settings(self._store, name)
            project_json = self._store.read_project_json(name)
            entries = {criterion.id: criterion for criterion in project_json.criteria}
            for criterion_id, criterion_settings in settings.criteria.items():
                with naming_criterion(criterion_id):
                    entry = entries[criterion_id]
                    project_config.config_from_settings(self._store, name, criterion_settings, entry.view_look_at)
                    view_features.refuse_target_among_test_surfaces(project_json, entry)
            absent_roles = missing_inputs(self._store, name)
            if absent_roles:
                raise MissingInputs(absent_roles, {criterion.id: criterion.name for criterion in self._store.criteria(name)})
            choice = choose_stages(self._store, name, produce)
            if not choice.stages:
                return StartRunReply(status="up_to_date", run_id=None, stages=[], criterion_stages={})
            # The records are deleted before the engine starts. If the program
            # is closed during the run, these stages are "missing" and the next
            # run repeats them. `_final_event_of_run` handles a run that is
            # cancelled or fails.
            forget_stages(self._store, name, choice.stages, choice.criterion_stages)
            state = RunState(uuid.uuid4().hex, name, choice.stages)
            context = RunContext()
            thread = threading.Thread(
                target=self._run, args=(state, context, choice, settings),
                name=f"run-{state.run_id}", daemon=True)
            self._run_states[state.run_id] = state
            self._active = _ActiveRun(state, context, thread)
            thread.start()
            return StartRunReply(status="started", run_id=state.run_id, stages=choice.stages, criterion_stages=choice.criterion_stages)

    def start_simulation(self, name: str, study_id: str | None = None) -> RunState:
        """Start the studies that have no result or one that is out of date.

        Each study is a request to the engine. They run in the order that the
        studies have in the project.

        Parameters
        ----------
        name : str
        study_id : str or None
            Only this study is considered.

        Returns
        -------
        RunState

        Raises
        ------
        RunConflict
            If a job is active, also one of another project.
        NoStudyCanRun
            If there is no study, or if each one is up to date or cannot run.
        ProjectError
            With status 404 if there is no such project or study. With 422 if an
            input file is missing from the project folder or cannot be read.
        """
        with self._store.project_lock(name), self._start_lock:
            if self._active is not None:
                raise RunConflict(self._active.state.project)
            stored_files.refresh_changed_inputs(self._store, name)
            stored_files.refuse_missing_files(self._store, name, "simulation")
            studies = study_changes.studies(self._store, name)
            if study_id is not None:
                studies = [find_study(self._store.read_project_json(name), study_id)]
            requests, refusals = [], []
            for study in studies:
                state, reason = simulation.study_state(self._store, name, study)
                if state == "refused":
                    refusals.append((study, reason))
                elif state != "current":
                    request = simulation.study_request(self._store, name, study, self._device)
                    requests.append((study.id, request, simulation.inputs_by_content(request)))
            if not requests:
                raise NoStudyCanRun(simulation.nothing_to_run_message(studies, refusals))
            state = RunState(uuid.uuid4().hex, name, [simulation.SIMULATE_STAGE])
            context = RunContext()
            forwarder = _StudyEventsForwarder(state, context)
            thread = threading.Thread(
                target=self._run_job, args=(state, context, forwarder, lambda: self._final_event_of_simulation(context, requests, forwarder)),
                name=f"simulate-{state.run_id}", daemon=True)
            self._run_states[state.run_id] = state
            self._active = _ActiveRun(state, context, thread)
            thread.start()
            return state

    def _run(self, state: RunState, context: RunContext, choice: StageChoice, settings: RunSettings) -> None:
        """Execute a carving run. This is the function of its thread."""
        self._run_job(state, context, _IssuesForwarder(state, context), lambda: self._final_event_of_run(state, context, choice, settings))

    def _run_job(self, state: RunState, context: RunContext, forwarder, final_event_of_job: Callable[[], dict]) -> None:
        """Execute a job and report its progress, its issues and its end.

        Whatever goes wrong, `_active` is set to None and one last event is
        added. Otherwise no other job could start, and the app would wait for
        the end of this one.

        Parameters
        ----------
        state : RunState
        context : RunContext
        forwarder : _IssuesForwarder or _StudyEventsForwarder
        final_event_of_job : callable
            Does the work and returns the last event.
        """
        context.on_progress = forwarder.forward_progress
        final_event = None
        try:
            final_event = final_event_of_job()
            forwarder.forward_new_issues()
        except Exception as error:
            _log.exception("Finishing a job of project '%s' failed", state.project)
            if final_event is None:
                final_event = _run_failed_event(type(error).__name__, str(error))
        finally:
            self._release_session_memory()
            # Before the last event, because the app can start the next job as
            # soon as it receives this event.
            self._active = None
            state.finish(final_event or _run_failed_event("RunAborted", "The run stopped unexpectedly."))

    def _final_event_of_run(self, state: RunState, context: RunContext, choice: StageChoice, settings: RunSettings) -> dict:
        """Execute the stages of a run and return its last event.

        If the run is cancelled or fails, the stages that are complete are
        recorded. The next run does not repeat them. After a `StageChainError`,
        the stored results do not fit together. All records are then deleted.
        """
        run_ids_before = stage_run_ids(self._store, state.project, choice)
        try:
            self._calculate_typical_building(state, context, choice, settings)
            self._call_engine(state, context, choice)
            record_stages(self._store, state.project, choice, settings)
            return {"type": "run_finished", "stages": state.stages,
                    "files": _result_files(self._store.open(state.project) / RUN_FOLDER)}
        except RunCancelled:
            self._keep_finished_stages(state, choice, settings, run_ids_before)
            return {"type": "run_cancelled"}
        except StageChainError:
            _log.exception("A run of project '%s' found its earlier stages unusable", state.project)
            forget_stages(self._store, state.project, PIPELINE_STAGES)
            return _run_failed_event("StageChainError", STAGE_CHAIN_MESSAGE)
        except ConfigError as error:
            self._keep_finished_stages(state, choice, settings, run_ids_before)
            return _run_failed_event("ConfigError", str(error), [
                FieldErrorReply.model_validate(field_error).model_dump(mode="json") for field_error in error.errors])
        except Exception as error:
            _log.exception("A run of project '%s' failed", state.project)
            self._keep_finished_stages(state, choice, settings, run_ids_before)
            return _event_of_error(error)

    def _keep_finished_stages(self, state: RunState, choice: StageChoice, settings: RunSettings, run_ids_before: dict) -> None:
        """Record the stages that a stopped run has completed.

        An error here is only logged, because the user must see why the run
        stopped. The next run then repeats these stages.
        """
        try:
            record_finished_stages(self._store, state.project, choice, settings, run_ids_before)
        except Exception:
            _log.exception("The stages a stopped run of project '%s' finished could not be recorded", state.project)

    def _final_event_of_simulation(self, context: RunContext, requests: list, forwarder: _StudyEventsForwarder) -> dict:
        """Execute the studies of a simulation and return its last event.

        If the engine refuses a study, for example because it has too many test
        points, the others still run. The reason is stored with the study. Any
        other error ends the simulation, and so does a cancellation.

        Parameters
        ----------
        context : RunContext
        requests : list of tuple
            Id of each study, its request to the engine and its inputs by
            content, from `simulation.inputs_by_content`.
        forwarder : _StudyEventsForwarder
        """
        try:
            if self._session is None:
                self._session = self._create_session()
            handler = self._handler()
            for study_id, request, by_content in requests:
                forwarder.start_study(study_id)
                try:
                    handler(request, self._session, context)
                except (InputError, ConfigError) as error:
                    forwarder.refused_by_the_engine(type(error).__name__, str(error))
                    simulation.record_refusal(request, str(error))
                else:
                    simulation.forget_refusal(request)
                    simulation.record_inputs_by_content(request, by_content)
            return {"type": "run_finished", "stages": [simulation.SIMULATE_STAGE], "files": []}
        except RunCancelled:
            return {"type": "run_cancelled"}
        except Exception as error:
            _log.exception("A simulation failed")
            return _event_of_error(error)

    def _calculate_typical_building(self, state: RunState, context: RunContext, choice: StageChoice, settings: RunSettings) -> None:
        """Calculate the weights of the typical building if this run needs them.

        The weight of an hour says how much heating its sun saves in the
        building. Nothing happens unless the run executes the preprocessing of a
        criterion that uses the building. Stored weights are used again if they
        were calculated from the same values, weather file and typed location,
        with the same method (see `weights_key` in typical_building.py).

        The values are those at the start of the run. The progress is reported
        in percent, as a stage of its own.
        """
        keys = {settings.weights_keys[criterion_id] for criterion_id, stages in choice.criterion_stages.items()
                if "preprocessing" in stages and criterion_id in settings.weights_keys}
        if not keys or not typical_building.needs_calculation(self._store, state.project, next(iter(keys))):
            return
        percent_sent = [-1]

        def emit_percent(share: float) -> None:
            percent = round(share * 100)
            if percent != percent_sent[0]:
                percent_sent[0] = percent
                state.emit({"type": "stage_progress", "stage": typical_building.STAGE, "criterion": None, "done": percent, "total": 100})

        typical_building.calculate(self._store, state.project, settings.typical_building_values, progress=emit_percent)
        emit_percent(1.0)
        context.raise_if_cancelled()

    def _release_session_memory(self) -> None:
        """Release graphics memory that is not in use.

        An error is only logged, so that it does not change how the job ends.
        """
        if self._session is None:
            return
        try:
            self._session.release_memory()
        except Exception:
            _log.exception("Releasing the compute memory after a run failed")

    def _call_engine(self, state: RunState, context: RunContext, choice: StageChoice) -> None:
        from ..engine_requests import RunRequest

        if self._session is None:
            self._session = self._create_session()
        request = RunRequest(
            produce=choice.produce_for_engine, run_folder=str(self._store.open(state.project) / RUN_FOLDER),
            start_from=choice.start_from, config=str(self._store.open(state.project) / "config.yaml"),
            trace_criteria=choice.trace_criteria or None,
            threshold_from_criterion=choice.threshold_from,
            # config.yaml can name the device of an earlier start of the app.
            overrides={"device": self._device})
        self._handler()(request, self._session, context)

    def _create_session(self):
        if self._session_factory is not None:
            return self._session_factory(self._device)
        from ..session import CarverSession
        return CarverSession(self._device)

    def _handler(self) -> Callable:
        if self._handle_request is not None:
            return self._handle_request
        from ..engine_requests import handle_engine_request
        return handle_engine_request


class _IssuesForwarder:
    """Converter of the progress and the issues of a run into events.

    New issues are sent before the progress. An event names the criterion that
    is running. It names none for exporting and massing. The engine also counts
    the criteria that are complete. This count is not sent, because the app
    counts the stages itself.
    """

    def __init__(self, state: RunState, context: RunContext):
        self._state = state
        self._context = context
        self._issues_sent = 0
        # The lock has no effect as long as the engine reports progress only
        # from the thread of the job.
        self._lock = threading.Lock()

    def forward_progress(self, stage: str | None, done: int, total: int) -> None:
        with self._lock:
            self._send_new_issues()
            if stage != CRITERIA_PROGRESS:
                self._state.emit({"type": "stage_progress", "stage": stage, "criterion": self._context.current_criterion,
                                  "done": done, "total": total})

    def forward_new_issues(self) -> None:
        with self._lock:
            self._send_new_issues()

    def _send_new_issues(self) -> None:
        for issue in self._context.issues[self._issues_sent:]:
            self._state.emit({"type": "issue", "stage": issue.stage, "criterion": issue.criterion, "code": issue.code,
                              "message": issue.message, "values": dict(issue.values)})
        self._issues_sent = len(self._context.issues)


class _StudyEventsForwarder:
    """Converter of the progress and the issues of a simulation into events.

    The events name the study that is running. Their stage is "simulate",
    although the engine reports another name.
    """

    def __init__(self, state: RunState, context: RunContext):
        self._state = state
        self._context = context
        self._issues_sent = 0
        self._study: str | None = None
        # As in `_IssuesForwarder`.
        self._lock = threading.Lock()

    def start_study(self, study_id: str) -> None:
        with self._lock:
            self._send_new_issues()
            self._study = study_id

    def forward_progress(self, _stage: str | None, done: int, total: int) -> None:
        with self._lock:
            self._send_new_issues()
            self._state.emit({"type": "stage_progress", "stage": simulation.SIMULATE_STAGE, "criterion": None, "study": self._study,
                              "done": done, "total": total})

    def forward_new_issues(self) -> None:
        with self._lock:
            self._send_new_issues()

    def refused_by_the_engine(self, code: str, message: str) -> None:
        with self._lock:
            self._send_new_issues()
            self._emit_issue(code, message, {})

    def _send_new_issues(self) -> None:
        for issue in self._context.issues[self._issues_sent:]:
            self._emit_issue(issue.code, issue.message, issue.values)
        self._issues_sent = len(self._context.issues)

    def _emit_issue(self, code: str, message: str, values: Mapping[str, IssueValue]) -> None:
        self._state.emit({"type": "issue", "stage": simulation.SIMULATE_STAGE, "criterion": None, "study": self._study,
                          "code": code, "message": message, "values": dict(values)})


def _run_failed_event(error_type: str, message: str, field_errors: list[dict] | None = None,
                      values: Mapping[str, IssueValue] | None = None) -> dict:
    """Return the last event of a run that has failed.

    Parameters
    ----------
    error_type, message : str
    field_errors : list of dict or None
        Settings that are not valid, as `FieldErrorReply`.
    values : dict or None
        Names and numbers with which the app words the message itself.
    """
    return {"type": "run_failed", "error_type": error_type, "message": message, "field_errors": field_errors or [], "values": dict(values or {})}


def _event_of_error(error: Exception) -> dict:
    return _run_failed_event(type(error).__name__, str(error), values=error.values if isinstance(error, ViewRegionTooSmallError) else None)


def _result_files(run_folder: Path) -> list[str]:
    """Return the result files that the user can download.

    These are the envelope, the storeys and the report. The paths are relative
    to the folder of the run.
    """
    candidates = [*sorted((run_folder / "exporting").glob(EXPORTED_MESH_PATTERN)), *sorted((run_folder / "massing").glob(MASSING_RESULT_PATTERN)),
                  *(run_folder / path for path in RESULT_FILES)]
    return [path.relative_to(run_folder).as_posix() for path in candidates if path.is_file()]
