"""Preferences of the user that hold for all projects.

They are in the file ~/.urbansolarcarver/ui.json. At present it holds only the
projects folder that the user has chosen with Change folder. `usc ui` opens this
folder at the next start, unless `--projects-folder` names another one.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

PROJECTS_FOLDER_KEY = "projects_folder"


def preferences_file() -> Path:
    return Path.home() / ".urbansolarcarver" / "ui.json"


def _read_preferences() -> dict:
    """Return the preferences. Empty if the file is missing or damaged."""
    try:
        stored = json.loads(preferences_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return stored if isinstance(stored, dict) else {}


def read_projects_folder_preference() -> Path | None:
    """Return the projects folder that the user has chosen, or None."""
    stored_folder = _read_preferences().get(PROJECTS_FOLDER_KEY)
    if not isinstance(stored_folder, str) or not stored_folder.strip():
        return None
    return Path(stored_folder)


def write_projects_folder_preference(folder: Path) -> None:
    """Store the projects folder that the user has chosen.

    The folder is made if it does not exist. Other preferences stay. The file is
    replaced in one step, so that an interrupted write does not damage it.

    Raises
    ------
    OSError
        If the folder or the file cannot be written.
    """
    Path(folder).mkdir(parents=True, exist_ok=True)
    file_path = preferences_file()
    file_path.parent.mkdir(parents=True, exist_ok=True)
    preferences = _read_preferences()
    preferences[PROJECTS_FOLDER_KEY] = str(folder)
    descriptor, temporary_name = tempfile.mkstemp(prefix="ui-", suffix=".json.tmp", dir=file_path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as temporary_file:
            json.dump(preferences, temporary_file, indent=2)
        os.replace(temporary_name, file_path)
    except BaseException:
        Path(temporary_name).unlink(missing_ok=True)
        raise
