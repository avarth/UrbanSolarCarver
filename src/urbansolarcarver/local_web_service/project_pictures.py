"""Pictures of the projects and of the packaged examples on the start screen.

The app draws the picture of a project while the project is open. It sends a
fingerprint with it: a code made from what the picture shows. A new picture is
drawn only if the fingerprint has changed.

The fingerprint is part of the file name, picture-<fingerprint>.jpg. Saving a
picture therefore changes neither project.json nor config.yaml, and the date of
the last change stays. The picture of an example is picture.jpg in its folder.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .base_image import image_size
from .example_catalog import EXAMPLE_PROJECTS_FOLDER
from .project_names import ProjectError
from .projects import ProjectStore, picture_files, write_bytes_atomically

EXAMPLE_PICTURE_FILE_NAME = "picture.jpg"
MAX_SIDE_PX = 2048
MAX_FILE_BYTES = 2 * 1024 * 1024
_FINGERPRINT = re.compile(r"[0-9a-f]{8,64}")


def save_picture(store: ProjectStore, name: str, fingerprint: str, data: bytes) -> None:
    """Store the picture of a project and remove the one before.

    The caller holds the lock of the project.

    Parameters
    ----------
    data : bytes
        Content of a JPEG file.

    Raises
    ------
    ProjectError
        If the fingerprint is not valid, or if the picture is too large or no
        JPEG (status 422).
    """
    if _FINGERPRINT.fullmatch(fingerprint) is None:
        raise ProjectError("The fingerprint of a picture is 8 to 64 hexadecimal digits.", status_code=422)
    if len(data) > MAX_FILE_BYTES:
        raise ProjectError("The picture of a project is at most 2 MB.", status_code=422)
    image_format, width, height = image_size(data)
    if image_format != "jpeg" or max(width, height) > MAX_SIDE_PX:
        raise ProjectError(f"The picture of a project is a JPEG of at most {MAX_SIDE_PX} pixels a side.", status_code=422)
    project_folder = store.open(name)
    earlier = picture_files(project_folder)
    path = project_folder / f"picture-{fingerprint}.jpg"
    write_bytes_atomically(path, data)
    for old in earlier:
        if old != path:
            old.unlink(missing_ok=True)


def picture_path(store: ProjectStore, name: str) -> Path:
    """Return the picture of a project.

    Raises
    ------
    ProjectError
        If it has none (status 404).
    """
    pictures = picture_files(store.open(name))
    if not pictures:
        raise ProjectError(f"The project '{name}' has no picture.", status_code=404)
    return pictures[-1]


def example_picture_path(example: str) -> Path:
    return EXAMPLE_PROJECTS_FOLDER / example / EXAMPLE_PICTURE_FILE_NAME


def example_picture_fingerprint(example: str) -> str | None:
    """Return a code made from the content of the picture of an example.

    None if the example has no picture.
    """
    path = example_picture_path(example)
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16] if path.is_file() else None
