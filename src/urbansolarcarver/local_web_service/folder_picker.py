"""The operating system's folder picker and file manager, shown on the computer the service runs on.

The browser never sends a path, so choosing a folder is done on this computer with Python's tkinter. The dialog runs in a
short-lived child process (``folder_picker_child.py``): a Tk root must live and die on one thread, the main thread on
macOS, which a request thread of the service cannot promise, and a Tk root freed on the wrong thread aborts the whole
Python process. A Python without tkinter, or a computer without a display, raises FolderPickerUnavailable and the rest of the
service is unaffected.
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
    """The folder picker cannot open here (tkinter is missing, there is no display, or the dialog program failed)."""


def _windows_profile_folder() -> Path | None:
    """The profile folder of the user this process runs as, asked of Windows itself; None when it does not say."""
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
    """The user's own folder, where the folder picker starts: C:\\Users\\<name>, /Users/<name> or /home/<name>.

    On Windows it is asked of the system, not read from USERPROFILE, which may name a folder that is not there.
    """
    profile = _windows_profile_folder() if sys.platform == "win32" else None
    return profile if profile is not None and profile.is_dir() else Path.home()


def _dialog_environment() -> dict[str, str]:
    """The environment of the dialog program. The Windows dialog looks for the Desktop under USERPROFILE as it opens, and shows an error
    when that is not there, so it gets the user's real folder."""
    environment = dict(os.environ)
    if sys.platform == "win32":
        environment["USERPROFILE"] = str(user_folder())
    return environment


def choose_folder(initial_folder: Path) -> Path | None:
    """Show the folder picker above the other windows, starting in *initial_folder*; None when the user cancels.

    Waits as long as the dialog stays open. Raises FolderPickerUnavailable, with the child's own message when it gave one.
    """
    # -I ignores every PYTHON* variable, so the child's UTF-8 streams are asked for with -X utf8 instead.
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
    """Open *folder* in Explorer (Windows), Finder (macOS) or the file manager of the desktop (Linux)."""
    if sys.platform == "win32":
        os.startfile(folder)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(folder)])
    else:
        subprocess.Popen(["xdg-open", str(folder)])
