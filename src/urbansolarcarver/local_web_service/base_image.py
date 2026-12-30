"""The base image: the user's own map or plan image, lying flat under the model in the 3D view.

One PNG or JPEG per project, stored as inputs/base_image/<file name> with its record in ``ProjectJson.base_image``. It is not an
input role: adding, replacing or removing it never changes ``inputs_revision`` and dates no result. A replaced or removed file is
kept under inputs/removed/base_image/ (``projects.keep_removed_file``), so that an undo can bring it back. The app places the image
(``BaseImageAlignment``); the service stores the placement and the opacity and checks the file's size from its header, before any
decoding.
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
# How much of a stored file is read to compare its size with the record: enough for a PNG header and for a JPEG's segments (EXIF,
# an embedded profile) before its frame header.
_HEADER_READ_BYTES = 1024 * 1024
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# The JPEG markers that start a frame and carry its size: C0 to CF except the Huffman table (C4), the reserved JPG (C8) and the
# arithmetic coding conditioning (CC).
_FRAME_MARKERS = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}
# Markers with no length after them: TEM, the restarts and the start and end of the image.
_MARKERS_WITHOUT_LENGTH = frozenset({0x01, *range(0xD0, 0xDA)})
_NOT_AN_IMAGE = "The base image must be a PNG or JPEG file."


def _png_size(data: bytes) -> tuple[int, int]:
    # The first chunk is IHDR: 4 bytes of length, 4 of the name, then width and height as big-endian 32-bit integers.
    if len(data) < 24 or data[12:16] != b"IHDR":
        raise ProjectError(_NOT_AN_IMAGE, status_code=422)
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def _jpeg_size(data: bytes) -> tuple[int, int]:
    position = 2
    while position + 4 <= len(data):
        if data[position] != 0xFF:
            break
        marker = data[position + 1]
        if marker == 0xFF:                      # fill byte before a marker
            position += 1
            continue
        if marker in _MARKERS_WITHOUT_LENGTH:
            position += 2
            continue
        (length,) = struct.unpack(">H", data[position + 2:position + 4])
        if marker in _FRAME_MARKERS:
            # The frame's payload: precision (1 byte), height (2), width (2).
            payload = data[position + 4:position + 9]
            if len(payload) < 5:
                break
            _precision, height, width = struct.unpack(">BHH", payload)
            return width, height
        if marker == 0xDA:                      # the scan starts without a frame header before it
            break
        position += 2 + length
    raise ProjectError("The base image's JPEG header could not be read.", status_code=422)


def image_size(data: bytes) -> tuple[Literal["png", "jpeg"], int, int]:
    """The format, width and height of a PNG or JPEG file, read from its header; ProjectError(422) for any other file or a header
    that cannot be read."""
    if data.startswith(PNG_SIGNATURE):
        width, height = _png_size(data)
        return "png", width, height
    if data.startswith(b"\xff\xd8"):
        width, height = _jpeg_size(data)
        return "jpeg", width, height
    raise ProjectError(_NOT_AN_IMAGE, status_code=422)


def _stored_path(project_folder: Path, file_name: str) -> Path:
    return project_folder / INPUTS_FOLDER / ROLE / file_name


def _info(project_folder: Path, record: BaseImageJson) -> BaseImageInfo | None:
    """The record with the version of its stored file, or None when the file is not there."""
    path = _stored_path(project_folder, record.file_name)
    try:
        stat = path.stat()
    except OSError:
        return None
    return BaseImageInfo(**record.model_dump(), version=f"{stat.st_mtime_ns}-{stat.st_size}")


def _stored_size(path: Path) -> tuple[int, int] | None:
    """The width and height in the stored file's header, or None when the file cannot be read as an image."""
    try:
        with path.open("rb") as stored:
            header = stored.read(_HEADER_READ_BYTES)
        _format, width, height = image_size(header)
    except (OSError, ProjectError):
        return None
    return width, height


def base_image_reply(store: ProjectStore, name: str, kept_as: str | None = None) -> BaseImageReply:
    """The project's base image, or an empty reply when it has none.

    The stored file is compared with the record, because the user may have saved a file over it or deleted it. A file of another
    size in pixels makes the record that size with no alignment (the placement no longer fits it); a missing file clears the record.
    Either is written to project.json.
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
    """Set fields of the base image's record; 404 ProjectError without one."""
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
    """Save where the base image lies; None goes back to the starting placement. 404 without a base image."""
    return _change_record(store, name, alignment=alignment)


def save_opacity(store: ProjectStore, name: str, opacity: float) -> BaseImageReply:
    """Save the base image's opacity (0 to 1). 404 without a base image."""
    return _change_record(store, name, opacity=opacity)


def base_image_path(store: ProjectStore, name: str) -> Path:
    """The stored file of the base image; 404 ProjectError without one."""
    record = store.read_project_json(name).base_image
    path = None if record is None else _stored_path(store.open(name), record.file_name)
    if path is None or not path.is_file():
        raise ProjectError("The project has no base image.", status_code=404)
    return path


def _check_file(file_name: str, data: bytes) -> tuple[int, int]:
    """The width and height of an image that may be a base image; ProjectError(422) says why not."""
    if len(data) > MAX_FILE_BYTES:
        megabytes = math.ceil(len(data) / (1024 * 1024))
        raise ProjectError(f"{file_name} is {megabytes} MB; a base image can be at most 100 MB.", status_code=422)
    _format, width, height = image_size(data)
    if width < 1 or height < 1 or max(width, height) > MAX_SIDE_PX:
        raise ProjectError(f"{file_name} is {width} x {height} pixels; a base image can be at most {MAX_SIDE_PX:,} pixels a side.",
                           status_code=422)
    return width, height


def _store_image(store: ProjectStore, name: str, file_name: str, data: bytes) -> str | None:
    """Store *data* as the base image, keeping a file it replaces; the name the old file was kept under, or None. The new file is
    written beside its place and moved there last, so that a failure leaves the old image as it was."""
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
            new_record.opacity = old.opacity        # the opacity is the project's, not the file's
        project_json.base_image = new_record
        store.write_project_json(name, project_json)
        return kept_as


def add_base_image(store: ProjectStore, name: str, file_name: str, data: bytes) -> BaseImageReply:
    """Store an uploaded PNG or JPEG as the project's base image (422 for another file, a side over 8,192 pixels or a file over
    100 MB, and nothing changes). A file it replaces is kept under inputs/removed/base_image/ (``kept_as``); the alignment stays
    when the new image has the old one's size in pixels, and starts empty otherwise."""
    with store.project_lock(name):
        kept_as = _store_image(store, name, file_name, data)
        return base_image_reply(store, name, kept_as)


def remove_base_image(store: ProjectStore, name: str) -> BaseImageReply:
    """Take the base image out of the project, keeping its file under inputs/removed/base_image/ (``kept_as``); 404 without one."""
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
    """Bring a kept file back as the base image with the alignment and opacity of the request (the undo of a removal or a
    replacement), then drop the kept copy; 404 when there is no such kept file."""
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
