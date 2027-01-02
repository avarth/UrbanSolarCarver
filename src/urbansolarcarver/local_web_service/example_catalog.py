"""Packaged example projects: the folder with their files and their list."""
from __future__ import annotations

import json
from pathlib import Path

from .api_models import ExampleProject

EXAMPLE_PROJECTS_FOLDER = Path(__file__).resolve().parent.parent / "example_projects"
# Weather file for the examples. It is in the folder example_projects/weather/.
EXAMPLE_WEATHER_FILE_NAME = "USA_CO_Golden-NREL.724666_TMY3.epw"


def read_examples() -> list[ExampleProject]:
    """Return the packaged examples in the order of examples.json."""
    entries = json.loads((EXAMPLE_PROJECTS_FOLDER / "examples.json").read_text(encoding="utf-8"))
    return [ExampleProject.model_validate(entry) for entry in entries]
