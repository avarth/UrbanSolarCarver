"""Rules for the names of projects, and the error for refused requests.

These are not in projects.py, because project_removal.py needs them too and
projects.py imports project_removal.py.
"""
from __future__ import annotations

import re
import unicodedata

PROJECT_NAME_MAXIMUM_LENGTH = 64
PROJECT_JSON_FILE_NAME = "project.json"
# Windows reserves these names for devices, also when an extension follows. Some
# versions of Windows cannot make a file or folder with such a name.
WINDOWS_DEVICE_NAME_PATTERN = re.compile(r"(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])", re.IGNORECASE)


class ProjectError(Exception):
    """Error for a refused request, with a message for the user.

    Attributes
    ----------
    status_code : int
        HTTP status of the reply.
    """

    def __init__(self, message: str, status_code: int):
        super().__init__(message)
        self.status_code = status_code


def check_not_a_windows_device_name(name: str) -> None:
    """Refuse a name that Windows reserves for a device, such as CON or COM1.

    Only the part before the first dot counts. Windows ignores spaces at its
    end.

    Raises
    ------
    ProjectError
        If the name is reserved (status 422).
    """
    if WINDOWS_DEVICE_NAME_PATTERN.fullmatch(name.split(".")[0].rstrip(" ")) is not None:
        raise ProjectError(f"'{name}' is a Windows device name, which Windows does not allow for a file or folder: "
                           "choose another name.", status_code=422)


def is_letter_or_digit(character: str) -> bool:
    """Return whether a character is a digit or a letter of any language."""
    category = unicodedata.category(character)
    return category.startswith("L") or category == "Nd"


def is_name_character(character: str) -> bool:
    """Return whether a character is allowed in a project or input file name.

    Allowed are letters, digits, "-", "_", "(" and ")". Marks that belong to a
    letter are allowed too. Some languages write vowels in this way, and an
    accent can be stored as a separate mark.

    A space and a dot give False. The functions that check a whole name allow
    them separately: a space in every name, a dot only in a file name.
    """
    return is_letter_or_digit(character) or unicodedata.category(character).startswith("M") or character in "-_()"


def validate_project_name(name: str) -> str:
    """Return the name without spaces at its ends, if it is allowed.

    The app has the same rule in ProjectDialogs.tsx. Both are tested with
    tests/data/project_name_cases.json.

    Raises
    ------
    ProjectError
        If the name is not allowed (status 422).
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
    """Return whether a project may have exactly this name."""
    try:
        return validate_project_name(name) == name
    except ProjectError:
        return False


def with_joined_accents(name: str) -> str:
    """Return the name with each accented letter as one character.

    Some computers store the letter and its accent as two characters.
    """
    return unicodedata.normalize("NFC", name)


def new_project_name(name: str) -> str:
    """Return an allowed name in the form for a new project folder.

    Each accented letter is one character. Spaces at the ends are removed.

    Raises
    ------
    ProjectError
        If the name is not allowed (status 422).
    """
    return validate_project_name(with_joined_accents(name))


def project_key(name: str) -> str:
    """Return the same text for all names that lead to the same folder.

    Windows ignores upper and lower case in the name of a folder. macOS ignores
    how accents are stored.
    """
    return with_joined_accents(validate_project_name(name)).lower()
