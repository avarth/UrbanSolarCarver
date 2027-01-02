"""Collect the issues of a run, report its progress and let it be cancelled.

An issue is something that the user should know about a run that continues, such
as a setting without effect. `run_context` makes a `RunContext` the active one
for a block of code. `report_issue` and `report_progress` find it by themselves,
so the functions of the engine need no argument for it. Without an active
context, an issue becomes a Python warning.

This module uses only the standard library and `errors`. Importing it therefore
does not load torch.
"""
from __future__ import annotations

import contextlib
import contextvars
import threading
import warnings
from dataclasses import dataclass, field
from typing import Callable, Iterator, Mapping

from .errors import RunCancelled, UrbanSolarCarverWarning


# A count, a truth value, a name, names, or a rounded quantity as text.
IssueValue = int | bool | str | list[str]
# Takes the place of the stage name when a chain reports how many of its
# criteria are done.
CRITERIA_PROGRESS = "criteria"


@dataclass(frozen=True)
class Issue:
    """Something that the user should know about a run, but that is no error.

    Attributes
    ----------
    stage : str or None
        Stage that reported it. None for an issue from reading the settings.
    code : str
        Identifier of the kind of issue. The browser app chooses its own
        sentence by `code` and `values`.
    message : str
        Text for the command line and the log. It can be reworded freely.
    values : dict
        See `report_issue`.
    criterion : str or None
        Identifier of the criterion, in a chain. None for the stages that all
        criteria share. The settings are read once for each criterion, so an
        issue about a shared setting occurs once for each.
    """
    stage: str | None
    code: str
    message: str
    values: Mapping[str, IssueValue] = field(default_factory=dict, hash=False)
    criterion: str | None = None


class RunContext:
    """Issues, progress and cancellation of one run.

    Parameters
    ----------
    on_progress : callable, optional
        Called as on_progress(stage, done, total). Each stage counts in units of
        its own.
    forward_issues_to_warnings : bool
        Whether each issue is also given as a Python warning.

    Attributes
    ----------
    issues : list of Issue
        In the order in which they were reported.
    current_stage, current_criterion : str or None
        What is running. `stage_context` and `criterion_context` set them.
    cancel_event : threading.Event
        Set if the run should stop.
    """

    def __init__(
        self,
        on_progress: Callable[[str | None, int, int], None] | None = None,
        forward_issues_to_warnings: bool = False,
    ):
        self.on_progress = on_progress
        self.forward_issues_to_warnings = forward_issues_to_warnings
        self.issues: list[Issue] = []
        self.current_stage: str | None = None
        self.current_criterion: str | None = None
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        """Ask the run to stop. Another thread can call this.

        The run stops at the next `raise_if_cancelled`, for example between two
        groups of rays.
        """
        self.cancel_event.set()

    def raise_if_cancelled(self) -> None:
        """Raise `RunCancelled` if `cancel` has been called."""
        if self.cancel_event.is_set():
            raise RunCancelled("The run was cancelled.")

    def issues_of(self, stage: str) -> tuple[Issue, ...]:
        """Return the issues of a stage, for the current criterion if any."""
        return tuple(issue for issue in self.issues if issue.stage == stage and issue.criterion == self.current_criterion)


_ACTIVE_CONTEXT: contextvars.ContextVar[RunContext | None] = contextvars.ContextVar(
    "urbansolarcarver_run_context", default=None)


@contextlib.contextmanager
def run_context(context: RunContext) -> Iterator[RunContext]:
    """Make a context the active one for a `with` block.

    Only the current thread finds it, and not a thread that the block starts.
    There, `report_issue` gives a warning and `report_progress` does nothing. To
    notice a cancellation, such a thread must be given the context itself.
    """
    token = _ACTIVE_CONTEXT.set(context)
    try:
        yield context
    finally:
        _ACTIVE_CONTEXT.reset(token)


def active_context() -> RunContext | None:
    """Return the active context, or None."""
    return _ACTIVE_CONTEXT.get()


def report_issue(code: str, message: str, **values: IssueValue) -> None:
    """Add an issue to the active context, or give a warning if there is none.

    Parameters
    ----------
    code : str
        Identifier of the kind of issue.
    message : str
        Text for people.
    **values
        The numbers and names that the app needs for its own sentence. If one
        code covers several cases, also the case. Give a rounded quantity as the
        text that the message has, such as "62.3", so that both show the same
        digits. Give a count as an `int`. NumPy numbers cannot be sent to the
        app.
    """
    context = _ACTIVE_CONTEXT.get()
    if context is not None:
        context.issues.append(Issue(context.current_stage, code, message, values, context.current_criterion))
    if context is None or context.forward_issues_to_warnings:
        warnings.warn(message, UrbanSolarCarverWarning, stacklevel=3)


def report_progress(done: int, total: int) -> None:
    """Report to the active context that `done` of `total` units are ready."""
    context = _ACTIVE_CONTEXT.get()
    if context is not None and context.on_progress is not None:
        context.on_progress(context.current_stage, done, total)


@contextlib.contextmanager
def criterion_context(criterion_id: str) -> Iterator[None]:
    """Record a criterion in the issues of a `with` block."""
    context = _ACTIVE_CONTEXT.get()
    if context is None:
        yield
        return
    previous_criterion = context.current_criterion
    context.current_criterion = criterion_id
    try:
        yield
    finally:
        context.current_criterion = previous_criterion


@contextlib.contextmanager
def stage_context(stage: str) -> Iterator[RunContext]:
    """Record a stage in the issues and the progress of a `with` block.

    Yields
    ------
    RunContext
        The active context. Without one, a new context is active for the block,
        and its issues become Python warnings.
    """
    context = _ACTIVE_CONTEXT.get()
    if context is None:
        context = RunContext(forward_issues_to_warnings=True)
        token = _ACTIVE_CONTEXT.set(context)
    else:
        token = None
    previous_stage = context.current_stage
    context.current_stage = stage
    try:
        yield context
    finally:
        context.current_stage = previous_stage
        if token is not None:
            _ACTIVE_CONTEXT.reset(token)
