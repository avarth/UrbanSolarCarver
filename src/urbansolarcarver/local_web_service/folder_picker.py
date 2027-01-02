"""Folder picker and file manager of the computer that runs the service.

A browser does not tell a web page the path of a folder. The service therefore
shows the folder picker itself, with tkinter.

The picker runs in a process of its own (folder_picker_child.py). tkinter must
be started, ended and freed from memory in the same thread, on macOS in the main
thread. Otherwise it can stop the whole Python process. The service cannot meet
this condition. It answers requests outside the main thread, and Python can free
an object in any thread.
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
from pathlib import Path

from .folder_picker_child import EXIT_CANCELLED, EXIT_CHOSEN

CHILD_SCRIPT = Path(__file__).with_name("folder_picker_child.py")


class FolderPickerUnavailable(Exception):
    """Error for a folder picker that cannot open on this computer.

    For example, tkinter is not installed or there is no display. The rest of
    the service still works.
    """


def _windows_profile_folder() -> Path | None:
    """Return the user folder that Windows reports, or None."""
    from ctypes import wintypes
    kernel32, advapi32, userenv = (ctypes.WinDLL(name) for name in ("kernel32", "advapi32", "userenv"))
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    userenv.GetUserProfileDirectoryW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    token_query, token = 0x0008, wintypes.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), token_query, ctypes.byref(token)):
        return None
    try:
        size = wintypes.DWORD(1024)
        folder = ctypes.create_unicode_buffer(size.value)
        return Path(folder.value) if userenv.GetUserProfileDirectoryW(token, folder, ctypes.byref(size)) else None
    finally:
        kernel32.CloseHandle(token)


def user_folder() -> Path:
    """Return the user folder, where the folder picker starts.

    For example /home/<name> on Linux. On Windows, `Path.home()` reads the
    environment variable USERPROFILE. This can name a folder that does not
    exist, so the function asks the system first.
    """
    profile = _windows_profile_folder() if sys.platform == "win32" else None
    return profile if profile is not None and profile.is_dir() else Path.home()


def _dialog_environment() -> dict[str, str]:
    """Return the environment variables for the process of the folder picker.

    The Windows dialog looks for the desktop in the folder USERPROFILE. It shows
    an error if this folder does not exist, so the variable gets the real user
    folder.
    """
    environment = dict(os.environ)
    if sys.platform == "win32":
        environment["USERPROFILE"] = str(user_folder())
    return environment


def choose_folder(initial_folder: Path) -> Path | None:
    """Show the folder picker and wait until the user closes it.

    Returns
    -------
    Path or None
        None if the user cancels.

    Raises
    ------
    FolderPickerUnavailable
        If the picker cannot open or fails.
    """
    # -I makes Python ignore its environment variables. UTF-8 must therefore be
    # set with -X utf8.
    try:
        completed = subprocess.run([sys.executable, "-I", "-X", "utf8", str(CHILD_SCRIPT), str(initial_folder)],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace", env=_dialog_environment())
    except OSError as error:
        raise FolderPickerUnavailable(f"The folder picker program could not start: {error}") from error
    if completed.returncode == EXIT_CANCELLED:
        return None
    if completed.returncode == EXIT_CHOSEN:
        try:
            return Path(json.loads(completed.stdout)["folder"])
        except (ValueError, KeyError, TypeError) as error:
            raise FolderPickerUnavailable("The folder picker program gave an answer that cannot be read.") from error
    raise FolderPickerUnavailable(completed.stderr.strip() or f"The folder picker program stopped with exit code {completed.returncode}.")


def open_in_file_manager(folder: Path) -> None:
    """Open a folder in the file manager of the operating system."""
    if sys.platform == "win32":
        os.startfile(folder)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(folder)])
    else:
        subprocess.Popen(["xdg-open", str(folder)])
