"""Read the text of a project.json and check its format.

This is not in projects.py, because project_removal.py needs it too and
projects.py imports project_removal.py.
"""
from __future__ import annotations

import json

from .api_models import PROJECT_FORMAT, ProjectJson
from .project_names import ProjectError


class ProjectFromNewerVersion(ProjectError):
    """Error for a project that a newer version of the program has saved."""

    def __init__(self, project_name: str):
        super().__init__(
            f"'{project_name}' was saved by a newer version of Urban Solar Carver. This version cannot open it without losing "
            f"some of its settings. Update Urban Solar Carver to open it. The project was not changed.", status_code=422)


def parse_project_json(text: str, project_name: str) -> ProjectJson:
    """Return the content of a project.json.

    The format number is checked first. A file of a newer version can also hold
    values that this version refuses. The user must then learn about the
    version, not about these values.

    Raises
    ------
    ProjectFromNewerVersion
        If the format number is higher than `PROJECT_FORMAT`.
    pydantic.ValidationError
        If the text is not a valid project.json.
    """
    try:
        stored = json.loads(text)
    except ValueError:
        stored = None  # The check below reports it
    written_as = stored.get("format_version") if isinstance(stored, dict) else None
    if isinstance(written_as, int) and written_as > PROJECT_FORMAT:
        raise ProjectFromNewerVersion(project_name)
    return ProjectJson.model_validate_json(text)
