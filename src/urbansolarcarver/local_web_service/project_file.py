"""Reading the text of a project.json: the format check, then the model.

Kept apart from ``projects.py`` so that ``project_removal.py`` and ``projects.py`` can both use it.
"""
from __future__ import annotations

import json

from .api_models import PROJECT_FORMAT, ProjectJson
from .project_names import ProjectError


class ProjectFromNewerVersion(ProjectError):
    """The project was saved by a version of Urban Solar Carver with a later project format than this one reads."""

    def __init__(self, project_name: str):
        super().__init__(
            f"'{project_name}' was saved by a newer version of Urban Solar Carver. This version cannot open it without losing "
            f"some of its settings. Update Urban Solar Carver to open it. The project was not changed.", status_code=422)


def parse_project_json(text: str, project_name: str) -> ProjectJson:
    """The project the *text* of a project.json describes; pydantic's ValidationError when it is not one.

    The format number is read before the model is checked: a later format may also hold values this version does not accept, and
    the reason the user needs is the version, not those values.
    """
    try:
        stored = json.loads(text)
    except ValueError:
        stored = None               # not JSON: the model says so below
    written_as = stored.get("format_version") if isinstance(stored, dict) else None
    if isinstance(written_as, int) and written_as > PROJECT_FORMAT:
        raise ProjectFromNewerVersion(project_name)
    return ProjectJson.model_validate_json(text)
