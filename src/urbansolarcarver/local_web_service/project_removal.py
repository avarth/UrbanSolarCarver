"""Check that a project folder may be removed, and move it to the recycle bin.

Deleting or resetting a project must remove nothing but its own folder. The
folder goes to the recycle bin (Windows) or the trash (macOS, Linux), so that
the user can undo a mistake.
"""
from __future__ import annotations

import ctypes
import ntpath
import os
import shutil
import stat
import sys
from pathlib import Path

import send2trash
from pydantic import ValidationError

from .project_file import parse_project_json
from .project_names import PROJECT_JSON_FILE_NAME, ProjectError, validate_project_name


# Result of the Windows function GetDriveTypeW for a fixed disk. The service
# expects a recycle bin only there.
DRIVE_FIXED = 3


class ProjectRemovalRefused(ProjectError):
    """Error for a project folder that must not or cannot be removed."""

    def __init__(self, message: str):
        super().__init__(message, status_code=422)


def _is_link(path: Path | str) -> bool:
    """Return whether a path is a link to another place.

    On Windows, junctions and mounted volumes count as links too.
    """
    if os.path.islink(path):
        return True
    # Windows marks links, junctions and mounted volumes as reparse points. Each
    # of them can lead outside the project. Files that OneDrive keeps online are
    # reparse points too. They do not count as links here, because `os.lstat`
    # does not report their mark since Python 3.8.
    return bool(getattr(os.lstat(path), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _windows_volume_root(path: str) -> str:
    """Return the root of the volume that holds a path.

    This is the root of a drive, or a folder where another volume is mounted.
    """
    buffer = ctypes.create_unicode_buffer(1024)
    if not ctypes.windll.kernel32.GetVolumePathNameW(path, buffer, len(buffer)):
        raise ctypes.WinError()
    return buffer.value


def _windows_drive_type(volume_root: str) -> int:
    return ctypes.windll.kernel32.GetDriveTypeW(volume_root)


def _check_folder_has_a_recycle_bin(project_folder: Path) -> None:
    """Refuse a folder on Windows that is not on a fixed disk.

    Windows deletes for good what it cannot put into the recycle bin, for
    example on a network drive or a USB stick. It would ask the user first, but
    send2trash switches this question off. A network or removable volume that is
    mounted in a folder of a fixed disk is refused too.

    A fixed disk is accepted even if the user has switched off its recycle bin.

    Raises
    ------
    ProjectRemovalRefused
    """
    if sys.platform != "win32":
        return
    try:
        on_a_fixed_volume = not ntpath.splitdrive(str(project_folder))[0].startswith("\\\\") and (
            _windows_drive_type(_windows_volume_root(str(project_folder))) == DRIVE_FIXED)
    except OSError:
        on_a_fixed_volume = False
    if not on_a_fixed_volume:
        raise ProjectRemovalRefused(
            f"The folder {project_folder} is not on a fixed disk of this computer (it is on a network, removable or other drive), which has "
            "no recycle bin, so UrbanSolarCarver leaves it in place instead of deleting it for good. You can delete it in the file manager.")


def check_nothing_is_a_link(project_folder: Path) -> None:
    """Refuse a folder that is a link or contains one.

    A link can lead to files outside the project. No link is followed in this
    check: `os.walk` enters a folder only after the loop below has checked it.

    Raises
    ------
    ProjectRemovalRefused
        Also if a folder cannot be read.
    """
    try:
        if _is_link(project_folder):
            raise ProjectRemovalRefused(f"The project folder {project_folder} is a link to another place, so it is left as it is.")
        for current_folder, folder_names, file_names in os.walk(project_folder, onerror=_raise_unreadable_folder):
            for entry_name in (*folder_names, *file_names):
                if _is_link(os.path.join(current_folder, entry_name)):
                    raise ProjectRemovalRefused(
                        f"{os.path.join(current_folder, entry_name)} is a link to another place, which a project folder must not contain: "
                        "the project is left as it is. Remove the link first if you want to remove the project.")
    except OSError as error:
        raise ProjectRemovalRefused(f"The project folder {project_folder} cannot be checked for links ({error}), so it is left as it is.") from error


def _raise_unreadable_folder(error: OSError) -> None:
    raise error


def check_project_folder_can_be_removed(projects_folder: Path, name: str) -> Path:
    """Return the folder of a project if it may be removed.

    All of these must be true:

    - The name is allowed.
    - The folder lies directly in the projects folder.
    - It has a project.json that can be read.
    - It is no link and contains none.
    - On Windows, it is on a fixed disk.

    The caller checks that no run of the project is active.

    Raises
    ------
    ProjectError
        If there is no such project (status 404). If the name is not allowed or
        a newer version of the program has saved the project (422).
    ProjectRemovalRefused
        If another condition is not met (status 422).
    """
    project_name = validate_project_name(name)
    real_projects_folder = Path(projects_folder).resolve()
    project_folder = (Path(projects_folder) / project_name).resolve()
    if project_folder.parent != real_projects_folder or project_folder == real_projects_folder:
        raise ProjectRemovalRefused(f"'{project_name}' is not a folder directly inside the projects folder, so it is left as it is.")
    if not project_folder.is_dir():
        raise ProjectError(f"There is no project named '{project_name}'.", status_code=404)
    try:
        parse_project_json((project_folder / PROJECT_JSON_FILE_NAME).read_text(encoding="utf-8"), project_name)
    except FileNotFoundError:
        raise ProjectRemovalRefused(f"'{project_name}' has no {PROJECT_JSON_FILE_NAME}, so it is not a project of this app and is left as it is.") from None
    except (ValidationError, OSError, UnicodeDecodeError) as error:
        raise ProjectRemovalRefused(f"{PROJECT_JSON_FILE_NAME} of '{project_name}' cannot be read as a project ({error}), so it is left as it is.") from error
    _check_folder_has_a_recycle_bin(project_folder)
    check_nothing_is_a_link(Path(projects_folder) / project_name)
    return project_folder


def discard_folder(path: Path) -> None:
    """Move a folder to the recycle bin, or delete it on a drive without one.

    Use this function only for folders with results, such as that of a removed
    study. It is not safe for a project folder, because it does not check for
    links. Nothing happens if the folder does not exist.

    Raises
    ------
    OSError
        If the folder cannot be removed. On a drive without a recycle bin, some
        of its files can be deleted already.
    """
    if not path.is_dir():
        return
    try:
        _check_folder_has_a_recycle_bin(path.parent)
    except ProjectRemovalRefused:
        shutil.rmtree(path)
        return
    send2trash.send2trash(str(path))


def recycle_folder(folder: Path) -> None:
    """Move a folder to the recycle bin if its drive has one.

    Raises
    ------
    ProjectRemovalRefused
        If there is no recycle bin or the folder cannot be moved. It then stays.
    """
    _check_folder_has_a_recycle_bin(folder)
    move_to_recycle_bin(folder)


def move_to_recycle_bin(folder: Path) -> None:
    """Move a folder to the recycle bin without a check of its drive.

    Raises
    ------
    ProjectRemovalRefused
        If the folder cannot be moved. It then stays.
    """
    try:
        send2trash.send2trash(str(folder))
    except OSError as error:  # Includes TrashPermissionError of send2trash
        raise ProjectRemovalRefused(f"The folder {folder} could not be moved to the recycle bin: {error}") from error
