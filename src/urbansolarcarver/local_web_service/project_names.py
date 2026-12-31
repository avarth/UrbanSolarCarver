"""The project-name rule and the error type of the project requests of the local web service.

Kept apart from ``projects.py`` so that ``project_removal.py`` and ``projects.py`` can both use them; ``projects.py`` re-exports them.
"""
from __future__ import annotations

import re
import unicodedata

PROJECT_NAME_MAXIMUM_LENGTH = 64
PROJECT_JSON_FILE_NAME = "project.json"
# Windows reserves these names for devices: a file or folder named so, with or without an extension, cannot be made there.
WINDOWS_DEVICE_NAME_PATTERN = re.compile(r"(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])", re.IGNORECASE)


class ProjectError(Exception):
    """A project request that cannot be served; ``status_code`` is the HTTP status."""

    def __init__(self, message: str, status_code: int):
        super().__init__(message)
        self.status_code = status_code


def check_not_a_windows_device_name(name: str) -> None:
    """Raise ProjectError(422) when the part of the name before its first '.' is a Windows device name (CON, NUL, COM1, ...).

    Windows ignores spaces at the end of that part.
    """
    if WINDOWS_DEVICE_NAME_PATTERN.fullmatch(name.split(".")[0].rstrip(" ")) is not None:
        raise ProjectError(f"'{name}' is a Windows device name, which Windows does not allow for a file or folder: "
                           "choose another name.", status_code=422)


def is_letter_or_digit(character: str) -> bool:
    """Whether *character* is a letter of any language or a decimal digit."""
    category = unicodedata.category(character)
    return category.startswith("L") or category == "Nd"


def is_name_character(character: str) -> bool:
    """Whether a project or input file name may hold *character*: a letter, a mark of a letter, a digit, '-', '_', '(' or ')'.

    Some languages write vowels as marks after the letter, and an accent may be stored as one.
    """
    return is_letter_or_digit(character) or unicodedata.category(character).startswith("M") or character in "-_()"


def validate_project_name(name: str) -> str:
    """Return the name without surrounding spaces, or raise ProjectError(422).

    The app has the same rule (ProjectDialogs.tsx); tests/data/project_name_cases.json holds both to it.
    """
    stripped_name = name.strip(" ")
    if not (0 < len(stripped_name) <= PROJECT_NAME_MAXIMUM_LENGTH and is_letter_or_digit(stripped_name[0])
            and all(is_name_character(character) or character == " " for character in stripped_name)):
        raise ProjectError(
            f"A project name has 1 to {PROJECT_NAME_MAXIMUM_LENGTH} characters: letters of any language, digits, spaces, "
            "'-', '_' and brackets, starting with a letter or digit.",
            status_code=422,
        )
    check_not_a_windows_device_name(stripped_name)
    return stripped_name


def is_project_name(name: str) -> bool:
    """Whether a project may have exactly this name, with no space at either end."""
    try:
        return validate_project_name(name) == name
    except ProjectError:
        return False


def with_joined_accents(name: str) -> str:
    """The name with each accented letter as one character. A computer may store it as two, the letter and its accent."""
    return unicodedata.normalize("NFC", name)


def new_project_name(name: str) -> str:
    """The name for a new project folder: a valid name, with joined accents."""
    return validate_project_name(with_joined_accents(name))


def project_key(name: str) -> str:
    """The same text for every name that may address one folder: Windows ignores letter case, macOS how accents are stored."""
    return with_joined_accents(validate_project_name(name)).lower()
