"""Moving projects from the projects folder used before to the one in use, after Change folder.

A project moves whole or stays whole. On one disk its folder is renamed into place in one step. To another disk it is copied under a
name no project can have, the copy is compared with the original, and only then does it take the project's name and the original go to
the recycle bin (on a drive without one the original stays, as with Delete). A project whose name is taken in the new folder stays
where it is: nothing is ever overwritten.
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

_WINDOWS_NOT_SAME_DEVICE = 17       # ERROR_NOT_SAME_DEVICE, the winerror of a rename to another disk


class _Stays(Exception):
    """A project that cannot be moved, with the reason."""


def move_projects(source: ProjectStore, target: ProjectStore) -> MoveProjectsReply:
    """Move every project of *source* to *target*; the ones moved, and those that stayed or left something behind, each with the reason."""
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
    """Move one project; what was left behind, or None. _Stays (or a ProjectError of the checks) when it stays."""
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
    """Copy *folder* to *destination*, which appears only once the copy is complete; _Stays when it cannot be, and nothing is left of it."""
    project_removal.check_nothing_is_a_link(folder)
    unfinished = destination.parent / f".moving-{uuid.uuid4().hex}"     # no project name starts with a dot, so it is never listed
    try:
        shutil.copytree(folder, unfinished)
        if _file_sizes(unfinished) != _file_sizes(folder):
            raise OSError("the copy is not the same as the original")
        os.rename(unfinished, destination)
    except OSError as error:        # shutil.Error is one
        shutil.rmtree(unfinished, ignore_errors=True)       # made by this call; the original is untouched
        raise _Stays(f"It cannot be copied to the new folder: {error}") from error


def _file_sizes(folder: Path) -> dict[str, int]:
    return {str(path.relative_to(folder)): path.stat().st_size for path in folder.rglob("*") if path.is_file()}
