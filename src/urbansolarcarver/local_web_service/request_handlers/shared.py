"""What the files that answer requests have in common.

`ProjectsFolderInUse` holds the store and the run worker, and refuses changes
during a run.
"""
from __future__ import annotations

import contextlib
import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Union

from .. import project_move, user_preferences
from ..api_models import ConfigErrorReply, ErrorDetailReply, MoveProjectsReply, ProjectsFolderSource
from ..projects import ProjectError, ProjectStore, validate_project_name
from ..run_worker import RunConflict, RunWorker

_log = logging.getLogger(__name__)
NO_CACHE = {"Cache-Control": "no-cache"}    # a result file is rewritten by the next run, so the browser asks each time

ERROR_RESPONSES = {
    409: {"model": ErrorDetailReply, "description": "A run of this project is active."},
    422: {"model": ErrorDetailReply, "description": "The request cannot be served as sent."},
}
CRITERION_RESPONSES = {
    404: {"model": ErrorDetailReply, "description": "There is no such criterion."},
    **ERROR_RESPONSES,
}
CONFIG_OR_MESSAGE_ERROR = {
    "model": Union[ConfigErrorReply, ErrorDetailReply],
    "description": "Settings that do not validate (the fields), or a request that cannot be served as sent (a message).",
}


@dataclass(frozen=True)
class _FolderState:
    store: ProjectStore
    worker: RunWorker
    source: ProjectsFolderSource


class ProjectsFolderInUse:
    """The store and the run worker of the projects folder in use, and the switch to another folder.

    Routes read ``store`` and ``worker`` from here on every request, so they follow a switch. ``folder_lock`` makes
    starting a run and switching the folder exclusive: a run starts while holding it, and a switch checks for an active
    run and swaps while holding it.
    """

    def __init__(self, store: ProjectStore, worker: RunWorker, source: ProjectsFolderSource, device: str):
        self._current = _FolderState(store, worker, source)     # replaced whole, so a reader never sees a store of one folder with a worker of another
        self._device = device
        self._store_before: ProjectStore | None = None          # of the folder used before the last switch, whose projects can be moved here
        self.folder_lock = threading.Lock()
        self.picker_lock = threading.Lock()     # one folder picker at a time

    @property
    def store(self) -> ProjectStore:
        return self._current.store

    @property
    def worker(self) -> RunWorker:
        return self._current.worker

    @property
    def source(self) -> ProjectsFolderSource:
        return self._current.source

    def can_change(self) -> bool:
        return self._current.worker.active_project() is None

    def refuse_unless_changeable(self) -> None:
        """Raises ProjectError (409) when a run is active."""
        active_project = self._current.worker.active_project()
        if active_project is not None:
            raise ProjectError(f"A run of project '{active_project}' is active. Wait for it to finish or cancel it before changing the projects folder.",
                               status_code=409)

    def switch_to(self, folder: Path) -> None:
        """Remember *folder*, then use it: a new store, and a worker that keeps the engine handler and the compute session.

        Raises ProjectError: 409 when a run is active, 422 when the folder cannot be made or remembered. Nothing changes then.
        """
        with self.folder_lock:
            self.refuse_unless_changeable()
            try:
                user_preferences.write_projects_folder_preference(folder)
            except OSError as error:
                raise ProjectError(f"The folder {folder} cannot be used as the projects folder: {error}", status_code=422) from error
            store, earlier = ProjectStore(folder, self._device), self.store
            self._current = _FolderState(store, self._current.worker.for_store(store), "preference")
            if earlier.projects_folder.resolve() != folder.resolve():
                self._store_before = earlier

    def move_projects_here(self) -> MoveProjectsReply:
        """Move the projects of the folder used before to the one in use. No run starts and no switch happens meanwhile.

        ProjectError (409) when a run is active, or the folder was not changed since the start.
        """
        with self.folder_lock:
            self.refuse_unless_changeable()
            if self._store_before is None:
                raise ProjectError("The projects folder has not been changed, so there are no projects to move.", status_code=409)
            return project_move.move_projects(self._store_before, self.store)

    def refuse_while_running(self, name: str) -> None:
        """Call with the project lock held: the worker records the settings and inputs it starts with, so they stay fixed during its run."""
        active_project = self.worker.active_project()
        if active_project is not None and _same_project(active_project, name):
            raise RunConflict(active_project)

    @contextlib.contextmanager
    def writable_project(self, name: str):
        """Hold the project's lock and refuse (409) while a run of it is active; yields the store the change goes through."""
        store = self.store
        with store.project_lock(name):
            self.refuse_while_running(name)
            yield store

    def refresh_changed_inputs(self, name: str) -> None:
        """Build the stored files changed in the project folder into the joined files (stored_files.py), unless a run of the project
        is active (the run reads them; its end asks again). A file that cannot be read is left for a run to report."""
        store = self.store
        with store.project_lock(name):
            active_project = self.worker.active_project()
            if active_project is not None and _same_project(active_project, name):
                return
            try:
                store.refresh_changed_inputs(name)
            except ProjectError as error:
                _log.warning("Project '%s': a file changed in its folder was not built into the joined files: %s", name, error)


def _same_project(first_name: str, second_name: str) -> bool:
    """Whether two request names address one project folder (Windows folder names ignore letter case)."""
    return validate_project_name(first_name).lower() == validate_project_name(second_name).lower()


def leaves_the_folder(path: str) -> bool:
    """Whether *path*, sent by a client for a file under a folder, names a place outside it: a network path, a drive or a '..'.

    Told from the text alone, before anything looks the path up: Windows contacts the computer a network path names, and offers it
    the user's login, as soon as a program asks where the path leads."""
    return path.startswith(("/", "\\")) or ":" in path or ".." in path.replace("\\", "/").split("/")
