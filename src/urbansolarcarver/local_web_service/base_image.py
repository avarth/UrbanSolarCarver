"""Map or plan that the app shows flat under the model.

A project has at most one base image, a PNG or JPEG file in inputs/base_image/.
No result depends on it. The app calculates where the image lies. The service
stores the position and the opacity. It reads only the size in pixels from the
file and does not decode the image.

A file that is removed or replaced moves to inputs/removed/base_image/. The user
can therefore undo the change.
"""
from __future__ import annotations

import contextlib
import math
import os
import struct
import tempfile
from pathlib import Path
from typing import Literal

from .api_models import BaseImageAlignment, BaseImageInfo, BaseImageJson, BaseImageReply, RestoreBaseImageRequest
from .project_names import ProjectError
from .projects import INPUTS_FOLDER, REMOVED_INPUTS_FOLDER, ProjectStore, keep_removed_file
from .uploads import sanitize_file_name

ROLE = "base_image"
MAX_SIDE_PX = 8192
MAX_FILE_BYTES = 100 * 1024 * 1024
# Number of bytes read from a stored file to find its size in pixels. In a JPEG
# file, the size comes after the data on the camera and the colour profile.
_HEADER_READ_BYTES = 1024 * 1024
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# A JPEG file is a sequence of segments, each with a marker of two bytes at its
# start. The second byte gives the kind. These kinds contain the size of the
# image. C4, C8 and CC have other uses.
_FRAME_MARKERS = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}
# Kinds without content. In all other segments, the length follows the marker.
_MARKERS_WITHOUT_LENGTH = frozenset({0x01, *range(0xD0, 0xDA)})
_NOT_AN_IMAGE = "The base image must be a PNG or JPEG file."


def _png_size(data: bytes) -> tuple[int, int]:
    """Return the width and height in the header of a PNG file, in pixels.

    The header is always the first part of the file, named IHDR. Its content
    starts at byte 16 with the width and the height, as integers of 4 bytes.

    Raises
    ------
    ProjectError
        With status 422 if the header is missing.
    """
    if len(data) < 24 or data[12:16] != b"IHDR":
        raise ProjectError(_NOT_AN_IMAGE, status_code=422)
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def _jpeg_size(data: bytes) -> tuple[int, int]:
    """Return the width and height of a JPEG file in pixels.

    Goes from segment to segment until one contains the size.

    Raises
    ------
    ProjectError
        With status 422 if no segment before the image data contains it.
    """
    position = 2
    while position + 4 <= len(data):
        if data[position] != 0xFF:
            break
        marker = data[position + 1]
        # An extra FF can stand before a marker.
        if marker == 0xFF:
            position += 1
            continue
        if marker in _MARKERS_WITHOUT_LENGTH:
            position += 2
            continue
        (length,) = struct.unpack(">H", data[position + 2:position + 4])
        if marker in _FRAME_MARKERS:
            # 1 byte for the bits per colour, then 2 for the height and 2 for
            # the width.
            payload = data[position + 4:position + 9]
            if len(payload) < 5:
                break
            _precision, height, width = struct.unpack(">BHH", payload)
            return width, height
        # The image data start here.
        if marker == 0xDA:
            break
        position += 2 + length
    raise ProjectError("The base image's JPEG header could not be read.", status_code=422)


def image_size(data: bytes) -> tuple[Literal["png", "jpeg"], int, int]:
    """Return the format, width and height of an image file.

    Raises
    ------
    ProjectError
        With status 422 if the data are not a PNG or JPEG file, or if the header
        cannot be read.
    """
    if data.startswith(PNG_SIGNATURE):
        width, height = _png_size(data)
        return "png", width, height
    if data.startswith(b"\xff\xd8"):
        width, height = _jpeg_size(data)
        return "jpeg", width, height
    raise ProjectError(_NOT_AN_IMAGE, status_code=422)


def _stored_path(project_folder: Path, file_name: str) -> Path:
    """Return the path of a base image in the project folder."""
    return project_folder / INPUTS_FOLDER / ROLE / file_name


def _info(project_folder: Path, record: BaseImageJson) -> BaseImageInfo | None:
    """Return the stored data of the base image with the version of its file.

    None if the file is missing.
    """
    path = _stored_path(project_folder, record.file_name)
    try:
        stat = path.stat()
    except OSError:
        return None
    return BaseImageInfo(**record.model_dump(), version=f"{stat.st_mtime_ns}-{stat.st_size}")


def _stored_size(path: Path) -> tuple[int, int] | None:
    """Return the width and height of a stored image in pixels.

    None if the file cannot be read or is not an image. None also if the size is
    not in the first `_HEADER_READ_BYTES` bytes.
    """
    try:
        with path.open("rb") as stored:
            header = stored.read(_HEADER_READ_BYTES)
        _format, width, height = image_size(header)
    except (OSError, ProjectError):
        return None
    return width, height


def base_image_reply(store: ProjectStore, name: str, kept_as: str | None = None) -> BaseImageReply:
    """Return the base image of a project.

    The user can also replace or delete the file in the project folder. If the
    file is missing, the project has no base image any more. If the size in
    pixels is different, the new size is stored and the position is removed,
    because it does not fit the new image. If the size cannot be read, nothing
    is changed.

    Parameters
    ----------
    store : ProjectStore
    name : str
    kept_as : str or None
        Goes into the reply unchanged (see `BaseImageReply`).
    """
    with store.project_lock(name):
        project_json = store.read_project_json(name)
        record = project_json.base_image
        if record is None:
            return BaseImageReply(image=None, kept_as=kept_as)
        project_folder = store.open(name)
        path = _stored_path(project_folder, record.file_name)
        if not path.is_file():
            project_json.base_image = None
            store.write_project_json(name, project_json)
            return BaseImageReply(image=None, kept_as=kept_as)
        size = _stored_size(path)
        if size is not None and size != (record.width_px, record.height_px):
            record.width_px, record.height_px = size
            record.alignment = None
            store.write_project_json(name, project_json)
        return BaseImageReply(image=_info(project_folder, record), kept_as=kept_as)


def _change_record(store: ProjectStore, name: str, **changes: BaseImageAlignment | float | None) -> BaseImageReply:
    """Change stored values of the base image.

    The file is compared with project.json afterwards (see `base_image_reply`).
    The reply can therefore be without an image or without the new position.

    Raises
    ------
    ProjectError
        With status 404 if the project has no base image.
    """
    with store.project_lock(name):
        project_json = store.read_project_json(name)
        record = project_json.base_image
        if record is None:
            raise ProjectError("The project has no base image.", status_code=404)
        for field, value in changes.items():
            setattr(record, field, value)
        store.write_project_json(name, project_json)
        return base_image_reply(store, name)


def save_alignment(store: ProjectStore, name: str, alignment: BaseImageAlignment | None) -> BaseImageReply:
    """Store the position of the base image.

    With None, the app calculates a position again. Raises the error of
    `_change_record`.
    """
    return _change_record(store, name, alignment=alignment)


def save_opacity(store: ProjectStore, name: str, opacity: float) -> BaseImageReply:
    """Store the opacity of the base image, from 0 to 1.

    Raises the error of `_change_record`.
    """
    return _change_record(store, name, opacity=opacity)


def base_image_path(store: ProjectStore, name: str) -> Path:
    """Return the file of the base image.

    Raises
    ------
    ProjectError
        With status 404 if the project has no base image or its file is missing.
    """
    record = store.read_project_json(name).base_image
    path = None if record is None else _stored_path(store.open(name), record.file_name)
    if path is None or not path.is_file():
        raise ProjectError("The project has no base image.", status_code=404)
    return path


def _check_file(file_name: str, data: bytes) -> tuple[int, int]:
    """Return the width and height of an image that is allowed as a base image.

    Raises
    ------
    ProjectError
        With status 422 if it is not a PNG or JPEG file, if it is larger than
        `MAX_FILE_BYTES` or `MAX_SIDE_PX`, or if its width or height is 0.
    """
    if len(data) > MAX_FILE_BYTES:
        megabytes = math.ceil(len(data) / (1024 * 1024))
        raise ProjectError(f"{file_name} is {megabytes} MB; a base image can be at most 100 MB.", status_code=422)
    _format, width, height = image_size(data)
    if width < 1 or height < 1 or max(width, height) > MAX_SIDE_PX:
        raise ProjectError(f"{file_name} is {width} x {height} pixels; a base image can be at most {MAX_SIDE_PX:,} pixels a side.",
                           status_code=422)
    return width, height


def _store_image(store: ProjectStore, name: str, file_name: str, data: bytes) -> str | None:
    """Store an image as the base image of a project.

    The image keeps the opacity of the one that it replaces. It keeps the
    position too if both have the same size in pixels.

    Returns
    -------
    str or None
        Name of the earlier file in inputs/removed/base_image/. None if there
        was none.

    Raises
    ------
    ProjectError
        With status 422 if the image is not allowed or if the earlier file
        cannot be moved. Nothing is changed then.
    OSError
        If the new file cannot be written. It is first written under a temporary
        name. If only the change to its final name fails, the earlier file is
        already in inputs/removed/base_image/. The project then has no base
        image.
    """
    width, height = _check_file(file_name, data)
    clean_name = sanitize_file_name(file_name)
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        old = project_json.base_image
        folder = _stored_path(project_folder, clean_name).parent
        folder.mkdir(parents=True, exist_ok=True)
        handle, temporary_name = tempfile.mkstemp(dir=folder, suffix=".part")
        temporary = Path(temporary_name)
        try:
            with os.fdopen(handle, "wb") as temporary_file:
                temporary_file.write(data)
            kept_as = None
            if old is not None:
                try:
                    kept = keep_removed_file(project_folder, ROLE, _stored_path(project_folder, old.file_name), old.file_name)
                except OSError as error:
                    raise ProjectError(f"The earlier base image {old.file_name} could not be kept: {error}", status_code=422) from error
                kept_as = None if kept is None else kept.name
            os.replace(temporary, _stored_path(project_folder, clean_name))
        except BaseException:
            with contextlib.suppress(OSError):
                temporary.unlink(missing_ok=True)
            raise
        same_size = old is not None and (old.width_px, old.height_px) == (width, height)
        new_record = BaseImageJson(file_name=clean_name, width_px=width, height_px=height,
                                   alignment=old.alignment if same_size else None)
        if old is not None:
            new_record.opacity = old.opacity
        project_json.base_image = new_record
        store.write_project_json(name, project_json)
        return kept_as


def add_base_image(store: ProjectStore, name: str, file_name: str, data: bytes) -> BaseImageReply:
    """Store an uploaded image as the base image of a project.

    Raises the errors of `_store_image`.
    """
    with store.project_lock(name):
        kept_as = _store_image(store, name, file_name, data)
        return base_image_reply(store, name, kept_as)


def remove_base_image(store: ProjectStore, name: str) -> BaseImageReply:
    """Take the base image out of a project.

    Its file moves to inputs/removed/base_image/.

    Raises
    ------
    ProjectError
        With status 404 if the project has no base image. With 422 if the file
        cannot be moved.
    """
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        record = project_json.base_image
        if record is None:
            raise ProjectError("The project has no base image.", status_code=404)
        try:
            kept = keep_removed_file(project_folder, ROLE, _stored_path(project_folder, record.file_name), record.file_name)
        except OSError as error:
            raise ProjectError(f"{record.file_name} could not be removed: {error}", status_code=422) from error
        project_json.base_image = None
        store.write_project_json(name, project_json)
        return BaseImageReply(image=None, kept_as=None if kept is None else kept.name)


def restore_base_image(store: ProjectStore, name: str, request: RestoreBaseImageRequest) -> BaseImageReply:
    """Use a removed or replaced image as the base image again.

    It gets the position and opacity in the request. Its file is deleted from
    inputs/removed/base_image/. If the project has a base image now, this one is
    replaced.

    Raises
    ------
    ProjectError
        With status 404 if the file is not in inputs/removed/base_image/. See
        `_store_image` for the other errors.
    """
    with store.project_lock(name):
        project_folder = store.open(name)
        kept = project_folder / INPUTS_FOLDER / REMOVED_INPUTS_FOLDER / ROLE / request.kept_as
        if Path(request.kept_as).name != request.kept_as or not kept.is_file():
            raise ProjectError(f"There is no removed base image file named '{request.kept_as}'.", status_code=404)
        kept_as = _store_image(store, name, request.file_name, kept.read_bytes())
        project_json = store.read_project_json(name)
        project_json.base_image.alignment = request.alignment
        project_json.base_image.opacity = request.opacity
        store.write_project_json(name, project_json)
        with contextlib.suppress(OSError):
            kept.unlink(missing_ok=True)
        return base_image_reply(store, name, kept_as)
