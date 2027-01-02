"""Check the name and the content of an uploaded mesh file."""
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
    """Return an allowed file name made from the name of an uploaded file.

    Only the part after the last slash or backslash counts. Letters of all
    languages, digits, spaces, "-", "_", "." and round brackets stay. Special
    spaces become plain ones, and spaces at the ends are removed. All other
    characters are removed too.

    Raises
    ------
    ProjectError
        If nothing is left, if what is left starts with a dot, or if Windows
        reserves the name for a device, such as CON or CON.ply (status 422).
    """
    last_part = FILE_NAME_SEPARATORS.split(name)[-1]
    plain_spaces = "".join(" " if unicodedata.category(character) == "Zs" else character for character in with_joined_accents(last_part))
    clean_name = "".join(character for character in plain_spaces if is_name_character(character) or character in " .").strip(" ")
    if not clean_name or clean_name.startswith("."):
        raise ProjectError(f"'{name}' has no usable file name: use letters, digits, spaces, '-', '_', '.' and brackets.", status_code=422)
    check_not_a_windows_device_name(clean_name)
    return clean_name


# The advice for GLB differs from that for the other formats. The glTF standard
# puts the Y axis of a GLB file upwards, and the loader turns every GLB file.
_EXPORT_A_MESH = ("export it as OBJ, PLY, STL or DXF, in metres, with Z up, or as GLB, in metres, with the exporter's default axes "
                  "(glTF is Y-up).")
_MODEL_FORMAT = "{file} is {kind} file, which USC cannot read. E" + _EXPORT_A_MESH[1:]
_NURBS = ("{file} is a NURBS (STEP or IGES) file, which USC cannot read. Mesh it in your modelling program first, then "
          + _EXPORT_A_MESH)
_GIS = ("{file} is GIS data, which USC cannot read. Build a mesh from it in projected metres (not degrees) in a GIS or "
        "modelling program, then " + _EXPORT_A_MESH)
# Messages for known formats that the service refuses. "{file}" stands for the
# name of the uploaded file.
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
    """Return the reason why a file is refused as a mesh, or None.

    Only the extension of the name is checked.
    """
    extension = Path(file_name).suffix.lower()
    if extension in MESH_EXTENSIONS:
        return None
    if extension in UNREADABLE_FORMATS:
        return UNREADABLE_FORMATS[extension].replace("{file}", file_name)
    return f"A mesh file must be one of {', '.join(MESH_EXTENSIONS)}."


def matching_stored_name(recorded_names, clean_name: str) -> str | None:
    """Return the stored file name that equals a name, or None.

    Upper and lower case count as the same, because Windows does not keep two
    files that differ only in this.
    """
    return next((recorded for recorded in recorded_names if recorded.lower() == clean_name.lower()), None)


def checked_upload(folder: Path, clean_name: str, data: bytes, fix_normals: bool = True) -> tuple[Path, trimesh.Trimesh]:
    """Write an uploaded mesh to a temporary file and read it.

    Parameters
    ----------
    folder : Path
        Folder for the temporary file. It is created if it does not exist.
    clean_name : str
        Name of the file, as `sanitize_file_name` returns it.
    data : bytes
    fix_normals : bool
        As in `load_mesh`.

    Returns
    -------
    Path
        The temporary file. The caller must move or delete it.
    trimesh.Trimesh

    Raises
    ------
    ProjectError
        If the file cannot be read as a mesh (status 422). No temporary file is
        left then.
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
            # The message names the temporary file. The user knows only the name
            # of the uploaded file.
            message = str(error).replace(repr(str(upload_path)), repr(clean_name)).replace(str(upload_path), clean_name)
            message = message.replace(upload_path.name, clean_name)
            if isinstance(error, OutlinesNotFacesError):
                message += " To use its closed polylines as sites, use Import in the Sites box."
            raise ProjectError(message, status_code=422) from error
    except BaseException:
        upload_path.unlink(missing_ok=True)
        raise
    return upload_path, mesh
