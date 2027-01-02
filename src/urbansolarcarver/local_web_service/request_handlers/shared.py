"""What the files that answer requests have in common.

`ProjectsFolderInUse` holds the store and the run worker, and refuses changes
during a run. In this file, a simulation counts as a run.
"""
from __future__ import annotations

import contextlib
import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Union

from .. import project_move, stored_files, user_preferences
from ..api_models import ConfigErrorReply, ErrorDetailReply, MoveProjectsReply, ProjectsFolderSource, RunActiveReply
from ..project_names import project_key
from ..projects import ProjectError, ProjectStore
from ..run_worker import RunConflict, RunWorker

_log = logging.getLogger(__name__)
# The browser must ask for a file each time, because the next run replaces it.
NO_CACHE = {"Cache-Control": "no-cache"}

ERROR_RESPONSES = {
    409: {"model": RunActiveReply, "description": "A run of this project is active."},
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
    """Store and run worker of the projects folder that is in use.

    The user can change the folder while the service runs. Each request must
    therefore read `store` and `worker` from here.

    Attributes
    ----------
    folder_lock : threading.Lock
        Held while a run or a simulation starts, while the folder changes and
        while projects are moved, so that no two of these happen together.
    picker_lock : threading.Lock
        Held while the window for choosing a folder is open, so that there is
        only one.
    """

    def __init__(self, store: ProjectStore, worker: RunWorker, source: ProjectsFolderSource, device: str):
        # One object for the three values, so that they change in one step. A
        # request that reads `store` and then `worker` can still get those of
        # two folders if the folder changes in between.
        self._current = _FolderState(store, worker, source)
        self._device = device
        # Store of the folder before the last change. Its projects can be moved.
        self._store_before: ProjectStore | None = None
        self.folder_lock = threading.Lock()
        self.picker_lock = threading.Lock()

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
        """Return whether the projects folder can change now."""
        return self._current.worker.active_project() is None

    def refuse_unless_changeable(self) -> None:
        """Raise `RunConflict` if a run is active."""
        active_project = self._current.worker.active_project()
        if active_project is not None:
            raise RunConflict(active_project, before="changing the projects folder")

    def switch_to(self, folder: Path) -> None:
        """Use another projects folder, also at the next start of the app.

        Raises
        ------
        RunConflict
            If a run is active (status 409).
        ProjectError
            If the folder cannot be created or the choice cannot be stored
            (status 422). The folder in use then stays the same.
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
        """Move the projects of the folder used before to the one in use.

        Raises
        ------
        RunConflict
            If a run is active (status 409).
        ProjectError
            If the folder has not been changed since the start (status 409).
        """
        with self.folder_lock:
            self.refuse_unless_changeable()
            if self._store_before is None:
                raise ProjectError("The projects folder has not been changed, so there are no projects to move.", status_code=409)
            return project_move.move_projects(self._store_before, self.store)

    def refuse_while_running(self, name: str) -> None:
        """Raise `RunConflict` if a run of a project is active.

        The settings and inputs of the project must not change during its run,
        because they are recorded with the results. The caller must hold the
        lock of the project.
        """
        active_project = self.worker.active_project()
        if active_project is not None and _same_project(active_project, name):
            raise RunConflict(active_project)

    @contextlib.contextmanager
    def writable_project(self, name: str):
        """Hold the lock of a project and give the store for a change.

        Raises
        ------
        RunConflict
            If a run of the project is active (status 409).
        """
        store = self.store
        with store.project_lock(name):
            self.refuse_while_running(name)
            yield store

    def refresh_changed_inputs(self, name: str) -> None:
        """Update a project whose input files were changed in its folder.

        The service joins the input files of one kind into one mesh. This mesh
        is built again (see `refresh_changed_inputs` in stored_files.py).

        Nothing happens during a run of the project, because the run reads these
        files. If a file cannot be read, this is only logged. The next run
        reports it.
        """
        store = self.store
        with store.project_lock(name):
            active_project = self.worker.active_project()
            if active_project is not None and _same_project(active_project, name):
                return
            try:
                stored_files.refresh_changed_inputs(store, name)
            except ProjectError as error:
                _log.warning("Project '%s': a file changed in its folder was not built into the joined files: %s", name, error)


def _same_project(first_name: str, second_name: str) -> bool:
    """Return whether two names stand for the same project folder."""
    return project_key(first_name) == project_key(second_name)


def leaves_the_folder(path: str) -> bool:
    """Return whether a path that a client has sent can lead out of a folder.

    This is so for an absolute path, a path with a colon (as after the letter of
    a drive) and one with ".." as a folder.

    Only the text is checked. If the path named another computer in the network,
    Windows would send it the login of the user as soon as the path is looked
    up.
    """
    return path.startswith(("/", "\\")) or ":" in path or ".." in path.replace("\\", "/").split("/")
