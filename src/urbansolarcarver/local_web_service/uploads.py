"""Checking an uploaded file name and mesh before the service keeps it (shared by the mesh roles and the test surfaces)."""
from __future__ import annotations

import os
import re
import tempfile
import unicodedata
from pathlib import Path

import trimesh

from ..errors import InputError, OutlinesNotFacesError
from ..geometry.io import load_mesh
from .project_names import ProjectError, check_not_a_windows_device_name, is_name_character, with_joined_accents

MESH_EXTENSIONS = (".ply", ".obj", ".stl", ".glb", ".dxf")
FILE_NAME_SEPARATORS = re.compile(r"[\\/]")


def sanitize_file_name(name: str) -> str:
    """The last part of an uploaded file name with only letters of any language, digits, spaces, '-', '_', '.' and brackets kept.

    Every kind of space becomes a plain one, and those around the name are dropped.
    Raises ProjectError(422) when nothing usable is left, the name would be hidden (starts with '.') or it is a
    Windows device name (CON, NUL, COM1, ...), also with an extension.
    """
    last_part = FILE_NAME_SEPARATORS.split(name)[-1]
    plain_spaces = "".join(" " if unicodedata.category(character) == "Zs" else character for character in with_joined_accents(last_part))
    clean_name = "".join(character for character in plain_spaces if is_name_character(character) or character in " .").strip(" ")
    if not clean_name or clean_name.startswith("."):
        raise ProjectError(f"'{name}' has no usable file name: use letters, digits, spaces, '-', '_', '.' and brackets.", status_code=422)
    check_not_a_windows_device_name(clean_name)
    return clean_name


# GLB is the exception to Z up: glTF is Y-up, every GLB is turned from Y-up (io.GLTF_TO_USC), and exporters write Y-up by default.
_EXPORT_A_MESH = ("export it as OBJ, PLY, STL or DXF, in metres, with Z up, or as GLB, in metres, with the exporter's default axes "
                  "(glTF is Y-up).")
_MODEL_FORMAT = "{file} is {kind} file, which USC cannot read. E" + _EXPORT_A_MESH[1:]
_NURBS = ("{file} is a NURBS (STEP or IGES) file, which USC cannot read. Mesh it in your modelling program first, then "
          + _EXPORT_A_MESH)
_GIS = ("{file} is GIS data, which USC cannot read. Build a mesh from it in projected metres (not degrees) in a GIS or "
        "modelling program, then " + _EXPORT_A_MESH)
# Formats people often have at hand that USC does not read, and what to export instead ({file} is the uploaded name).
UNREADABLE_FORMATS: dict[str, str] = {
    ".3dm": _MODEL_FORMAT.replace("{kind}", "a Rhino"),
    ".skp": _MODEL_FORMAT.replace("{kind}", "a SketchUp"),
    ".ifc": _MODEL_FORMAT.replace("{kind}", "an IFC"),
    ".fbx": _MODEL_FORMAT.replace("{kind}", "an FBX"),
    ".dae": _MODEL_FORMAT.replace("{kind}", "a COLLADA"),
    ".3ds": _MODEL_FORMAT.replace("{kind}", "a 3ds Max"),
    ".max": _MODEL_FORMAT.replace("{kind}", "a 3ds Max"),
    ".blend": _MODEL_FORMAT.replace("{kind}", "a Blender"),
    ".dwg": "{file} is a DWG drawing, which USC cannot read. Save it as DXF, which USC reads with its units.",
    ".step": _NURBS, ".stp": _NURBS, ".iges": _NURBS, ".igs": _NURBS,
    ".gltf": "{file} is a glTF file in its text form, which USC cannot read. Export the single-file GLB instead.",
    ".shp": _GIS, ".geojson": _GIS, ".kml": _GIS, ".kmz": _GIS, ".gml": _GIS,
}


def mesh_extension_refusal(file_name: str) -> str | None:
    """Why an upload named *file_name* is refused as a mesh, or None when its extension is one USC reads.

    A format in UNREADABLE_FORMATS is named, with what to export instead; any other gets the list of mesh formats."""
    extension = Path(file_name).suffix.lower()
    if extension in MESH_EXTENSIONS:
        return None
    if extension in UNREADABLE_FORMATS:
        return UNREADABLE_FORMATS[extension].replace("{file}", file_name)
    return f"A mesh file must be one of {', '.join(MESH_EXTENSIONS)}."


def matching_stored_name(recorded_names, clean_name: str) -> str | None:
    """The recorded file name that *clean_name* is, letter case ignored (one name, one file on Windows); None for a new name."""
    return next((recorded for recorded in recorded_names if recorded.lower() == clean_name.lower()), None)


def checked_upload(folder: Path, clean_name: str, data: bytes, fix_normals: bool = True) -> tuple[Path, trimesh.Trimesh]:
    """Write an upload to a temporary file in *folder* and read it with the engine's loader: (that file, its mesh).

    The folder is made when it does not exist (a project made before the role existed has none). The caller moves the file into
    place or removes it. ProjectError(422), and no temporary file left, when the engine's loader refuses the file; its message
    names the file as the person knows it, *clean_name*.
    """
    folder.mkdir(parents=True, exist_ok=True)
    descriptor, upload_name = tempfile.mkstemp(dir=folder, prefix="upload", suffix=Path(clean_name).suffix.lower())
    upload_path = Path(upload_name)
    try:
        with os.fdopen(descriptor, "wb") as upload_file:
            upload_file.write(data)
        try:
            mesh = load_mesh(str(upload_path), fix_normals=fix_normals)
        except InputError as error:
            # the engine message names the temporary file; the person knows the file by its own name
            message = str(error).replace(repr(str(upload_path)), repr(clean_name)).replace(str(upload_path), clean_name)
            message = message.replace(upload_path.name, clean_name)
            if isinstance(error, OutlinesNotFacesError):
                message += " To use its closed polylines as sites, use Import in the Sites box."
            raise ProjectError(message, status_code=422) from error
    except BaseException:
        upload_path.unlink(missing_ok=True)
        raise
    return upload_path, mesh
