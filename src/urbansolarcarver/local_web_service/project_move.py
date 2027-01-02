"""Move the projects to the new projects folder after Change folder.

Each project is moved as a whole or stays as a whole. On the same disk its
folder is only renamed. On another disk it is moved in three steps:

1. The folder is copied under a temporary name.
2. If the copy has the same files with the same sizes, it gets the name of the
   project.
3. The original goes to the recycle bin. On a drive without one it stays.

A project also stays if the new folder has one of the same name. Nothing is
overwritten.
"""
from __future__ import annotations

import errno
import os
import shutil
import uuid
from pathlib import Path

from . import project_removal
from .api_models import MoveProjectsReply, ProjectNotMoved
from .project_names import ProjectError
from .projects import ProjectStore

# Windows error when a folder is renamed to a place on another disk
# (ERROR_NOT_SAME_DEVICE).
_WINDOWS_NOT_SAME_DEVICE = 17


class _Stays(Exception):
    """Error for a project that cannot be moved, with the reason."""


def move_projects(source: ProjectStore, target: ProjectStore) -> MoveProjectsReply:
    """Move the projects that `source` lists to `target`.

    A project that cannot be moved does not stop the others. `MoveProjectsReply`
    explains the result. A project that `ProjectStore.list` leaves out, for
    example because its project.json is damaged, stays without a message.
    """
    moved, problems = [], []
    for name in [summary.name for summary in source.list()]:
        try:
            left_behind = _move_project(source, target, name)
        except (_Stays, ProjectError) as error:
            problems.append(ProjectNotMoved(name=name, reason=str(error)))
            continue
        moved.append(name)
        if left_behind is not None:
            problems.append(ProjectNotMoved(name=name, reason=left_behind))
    return MoveProjectsReply(moved=moved, problems=problems)


def _move_project(source: ProjectStore, target: ProjectStore, name: str) -> str | None:
    """Move one project.

    Returns
    -------
    str or None
        Message if the project was copied but its original could not be removed.

    Raises
    ------
    _Stays, ProjectError
        If the project cannot be moved. Nothing is changed then.
    """
    with source.project_lock(name), target.project_lock(name):
        folder = source.open(name)
        target_folder = target.projects_folder.resolve()
        if target_folder.is_relative_to(folder):
            raise _Stays("The new projects folder is inside this project.")
        if any(entry.name.lower() == folder.name.lower() for entry in target_folder.iterdir()):
            raise _Stays("The new folder has a project of this name.")
        destination = target_folder / folder.name
        try:
            os.rename(folder, destination)
            return None
        except OSError as error:
            if error.errno != errno.EXDEV and getattr(error, "winerror", None) != _WINDOWS_NOT_SAME_DEVICE:
                raise _Stays(f"It cannot be moved: {error}. Close any program that has one of its files open.") from error
        _copy_whole(folder, destination)
        try:
            project_removal.recycle_folder(folder)
        except ProjectError as error:
            return f"It was copied to the new folder, and the original is still there: {error}"
        return None


def _copy_whole(folder: Path, destination: Path) -> None:
    """Copy a folder. `destination` appears only when the copy is complete.

    Raises
    ------
    _Stays
        If it cannot be copied. The unfinished copy is removed then.
    ProjectRemovalRefused
        If the folder contains a link (see `check_nothing_is_a_link`).
    """
    project_removal.check_nothing_is_a_link(folder)
    # No project name starts with a dot, so `ProjectStore.list` leaves this
    # folder out. `folders_not_listed` returns it as long as it exists.
    unfinished = destination.parent / f".moving-{uuid.uuid4().hex}"
    try:
        shutil.copytree(folder, unfinished)
        if _file_sizes(unfinished) != _file_sizes(folder):
            raise OSError("the copy is not the same as the original")
        os.rename(unfinished, destination)
    except OSError as error:  # Includes shutil.Error
        shutil.rmtree(unfinished, ignore_errors=True)
        raise _Stays(f"It cannot be copied to the new folder: {error}") from error


def _file_sizes(folder: Path) -> dict[str, int]:
    return {str(path.relative_to(folder)): path.stat().st_size for path in folder.rglob("*") if path.is_file()}
