"""Read closed polylines and faces from DXF files, and polylines from OBJ files.

A closed polyline can be the outline of a site or of a hole in it. Faces become
a mesh, because trimesh reads only the curves of a DXF file. `save_dxf_faces`
writes a mesh to a DXF file.

Conventions
-----------
Coordinates are returned in metres. A DXF file names its unit in the variable
$INSUNITS. Without a unit, or with one that ezdxf cannot convert, it is read as
metres. An OBJ file has no unit and is read as metres.

Background
----------
Outline
    A closed polyline with at least three vertices.
Block
    A group of objects that a DXF drawing can contain several times, each time
    at another place, size and angle. Objects in blocks are read at their place
    in the drawing.
Arc
    A curved part of a DXF polyline. It is replaced by straight segments.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..errors import InputError, OutlinesNotFacesError

# Largest distance between an arc and the segments that replace it, in the unit
# of the drawing. If the radius is above about 180 units, the distance can reach
# 0.03 % of the radius, because ezdxf first replaces the arc by another curve.
ARC_TOLERANCE = 0.05
# Part of the tolerance, in metres, within which the last vertex of a polyline
# counts as lying on the first. `np.allclose` adds 0.00001 times the coordinate.
# In survey coordinates this second part decides: 45 m at 4,500,000 m.
_SAME_POINT = 1e-9

# Names of DXF objects in the texts for the user, in the plural.
_KIND_NAMES = {"LINE": "lines", "ARC": "arcs", "CIRCLE": "circles", "ELLIPSE": "ellipses", "SPLINE": "splines", "HATCH": "hatches",
               "TEXT": "texts", "MTEXT": "texts", "POINT": "points", "3DFACE": "faces", "MESH": "meshes", "DIMENSION": "dimensions",
               "SOLID": "solids", "3DSOLID": "solids", "INSERT": "blocks"}


@dataclass(frozen=True)
class Outline:
    """Closed polyline with a name.

    Attributes
    ----------
    name : str
        Layer in a DXF file, object or group in an OBJ file. If several outlines
        of a file share a name, they are numbered. Empty if there is none.
    points : tuple of (float, float, float)
        Vertices in metres. The first one is not repeated at the end.
    """
    name: str
    points: tuple[tuple[float, float, float], ...]


@dataclass
class OutlineFile:
    """Closed polylines of a file, and what else the file contains.

    Attributes
    ----------
    outlines : list of Outline
    left_out : list of str
        Text for the user about each kind of object that was not read, such as
        "2 open polylines".
    unit : str
        Unit in which the file was read, such as "millimetres".
    """
    outlines: list[Outline]
    left_out: list[str] = field(default_factory=list)
    unit: str = "metres"


def read_outlines(path: str | Path) -> OutlineFile:
    """Return the closed polylines of a DXF or OBJ file.

    Parameters
    ----------
    path : str or Path

    Returns
    -------
    OutlineFile

    Raises
    ------
    InputError
        If the file cannot be opened, is not a DXF or OBJ file, or has no closed
        polyline. Some damage raises another error: `ezdxf.DXFValueError` or
        IndexError for a DXF file, and ValueError or IndexError for an OBJ file.
    """
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".dxf":
        found = _dxf_outlines(path)
    elif suffix == ".obj":
        found = _obj_outlines(path)
    else:
        raise InputError(f"Outlines are read from DXF or OBJ files, not {suffix or 'a file without an extension'}.")
    if not found.outlines:
        raise InputError(f"No closed polylines in {path.name}. Close them in your CAD program, or join the lines into polylines.")
    return found


def _read_dxf(path: Path):
    """Return the drawing in a DXF file, repaired where ezdxf can do so.

    Raises
    ------
    InputError
        If the file cannot be opened or its structure is damaged. Other damage,
        for example in the header, raises `ezdxf.DXFValueError` or IndexError.
    """
    import ezdxf
    from ezdxf import recover
    try:
        document, auditor = recover.readfile(str(path))
    except (OSError, ezdxf.DXFStructureError) as error:
        raise InputError(f"{path.name} could not be read as a DXF file ({error}).") from error
    return document


def _dxf_scale(document) -> tuple[float, str]:
    """Return the length of the drawing's unit in metres, and its name."""
    from ezdxf import units
    code = document.header.get("$INSUNITS", 0)
    if code in (0, units.M):
        return 1.0, "metres"
    try:
        factor = units.conversion_factor(code, units.M)
    except (KeyError, ValueError, TypeError):
        return 1.0, "metres"
    return float(factor), _UNIT_NAMES.get(code, str(units.unit_name(code)).lower())


_UNIT_NAMES = {1: "inches", 2: "feet", 4: "millimetres", 5: "centimetres", 6: "metres", 14: "decimetres"}


def _dxf_entities(document):
    """Return the objects of the model space, with those inside blocks.

    Dimensions, leaders and multilines are also divided into their parts, such
    as lines and texts.
    """
    from ezdxf import disassemble
    return disassemble.recursive_decompose(document.modelspace())


def _dxf_outlines(path: Path) -> OutlineFile:
    """Do the work of `read_outlines` for a DXF file."""
    from ezdxf import path as dxf_path
    document = _read_dxf(path)
    scale, unit = _dxf_scale(document)
    found: list[tuple[str, list[tuple[float, float, float]]]] = []
    left_out: Counter[str] = Counter()
    for entity in _dxf_entities(document):
        kind = entity.dxftype()
        if kind == "POLYLINE" and (entity.is_poly_face_mesh or entity.is_polygon_mesh):
            left_out["meshes"] += 1
            continue
        if kind not in ("LWPOLYLINE", "POLYLINE"):
            left_out[_KIND_NAMES.get(kind, "other entities")] += 1
            continue
        closed_flag = entity.closed if kind == "LWPOLYLINE" else entity.is_closed
        points = [tuple(float(value) * scale for value in vertex) for vertex in dxf_path.make_path(entity).flattening(ARC_TOLERANCE)]
        ring = _closed_ring(points, closed_flag)
        if ring is None:
            left_out["open polylines"] += 1
            continue
        found.append((str(entity.dxf.layer), ring))
    return OutlineFile(_named(found), _left_out_texts(left_out), unit)


def _obj_outlines(path: Path) -> OutlineFile:
    """Do the work of `read_outlines` for an OBJ file.

    Reads the lines "v" (vertex), "l" (polyline), "o" (object) and "g" (group).
    """
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        raise InputError(f"{path.name} could not be read ({error}).") from error
    vertices: list[tuple[float, float, float]] = []
    found: list[tuple[str, list[tuple[float, float, float]]]] = []
    left_out: Counter[str] = Counter()
    name = ""
    has_faces = False
    for line in text.splitlines():
        parts = line.split()
        if not parts:
            continue
        key = parts[0]
        if key == "v" and len(parts) >= 4:
            vertices.append((float(parts[1]), float(parts[2]), float(parts[3])))
        elif key in ("o", "g"):
            name = " ".join(parts[1:])
        elif key == "f":
            has_faces = True
        elif key == "l":
            indices = [_obj_index(part, len(vertices)) for part in parts[1:]]
            closed = len(indices) > 3 and indices[0] == indices[-1]
            ring = _closed_ring([vertices[index] for index in indices], closed)
            if ring is None:
                left_out["open polylines"] += 1
            else:
                found.append((name, ring))
    texts = _left_out_texts(left_out)
    if has_faces:
        texts.append(f"{path.name} has faces: it was read for its polylines only")
    return OutlineFile(_named(found), texts)


def _obj_index(part: str, count: int) -> int:
    """Return the vertex index, from 0, of an entry such as "3" or "3/1".

    OBJ files count from 1. A negative number counts back from the last vertex.
    Whether the vertex exists is not checked.

    Parameters
    ----------
    part : str
    count : int
        Number of vertices read so far.
    """
    index = int(part.split("/")[0])
    return index - 1 if index > 0 else count + index


def _closed_ring(points: list[tuple[float, ...]], closed_flag: bool) -> list[tuple[float, float, float]] | None:
    """Return the vertices of a polyline, or None if it is open.

    Parameters
    ----------
    points : list of tuples
        Vertices (x, y) or (x, y, z). A missing z becomes 0.
    closed_flag : bool
        True if a DXF file marks the polyline as closed, or if the last vertex
        number of an OBJ polyline repeats the first. It also counts as closed if
        its last vertex lies on the first, within the tolerance at
        `_SAME_POINT`. In survey coordinates this is many metres, so a real
        corner can be lost.

    Returns
    -------
    list of (float, float, float), or None
        Without the repeated last vertex. Also None if fewer than three vertices
        are left.
    """
    ring = [(float(point[0]), float(point[1]), float(point[2]) if len(point) > 2 else 0.0) for point in points]
    ends_on_start = len(ring) > 1 and np.allclose(ring[0], ring[-1], atol=_SAME_POINT)
    if ends_on_start:
        ring = ring[:-1]
    if not (closed_flag or ends_on_start) or len(ring) < 3:
        return None
    return ring


def _named(found: list[tuple[str, list[tuple[float, float, float]]]]) -> list[Outline]:
    """Return the outlines, with a number added to names that are repeated.

    Two polylines on the layer "Plots" become "Plots 1" and "Plots 2".

    Parameters
    ----------
    found : list of (str, list of points)
        Name and vertices of each polyline.
    """
    counts = Counter(name for name, _ in found)
    numbers: Counter[str] = Counter()
    outlines = []
    for name, ring in found:
        if name and counts[name] > 1:
            numbers[name] += 1
            shown = f"{name} {numbers[name]}"
        else:
            shown = name
        outlines.append(Outline(shown, tuple(ring)))
    return outlines


_SINGULAR = {"hatches": "hatch", "meshes": "mesh", "ellipses": "ellipse", "other entities": "other entity"}


def _left_out_texts(left_out: Counter[str]) -> list[str]:
    """Return one text per kind of object, such as "2 open polylines".

    Parameters
    ----------
    left_out : Counter
        Number of objects for each kind. The kinds are in the plural.
    """
    texts = []
    for kind, count in left_out.items():
        shown = kind if count != 1 else _SINGULAR.get(kind, kind[:-1] if kind.endswith("s") else kind)
        texts.append(f"{count} {shown}")
    return texts


def dxf_faces(path: str | Path):
    """Return the faces of a DXF file as one mesh, or None without any.

    Reads 3DFACE, MESH, and the two kinds of POLYLINE that hold faces (polyface
    and polygon mesh). A face with more than three corners is divided into
    triangles that share its first corner. This is right only for convex faces.

    Parameters
    ----------
    path : str or Path

    Returns
    -------
    trimesh.Trimesh or None
        In metres. None if the file has neither faces nor polylines.

    Raises
    ------
    InputError
        If the file cannot be read (see `_read_dxf`).
    OutlinesNotFacesError
        If the file has polylines but no faces. It is then probably a drawing of
        outlines, and not a mesh.
    """
    import trimesh
    from ezdxf.render import MeshBuilder
    path = Path(path)
    document = _read_dxf(path)
    scale, _ = _dxf_scale(document)
    vertices: list[tuple[float, float, float]] = []
    triangles: list[tuple[int, int, int]] = []
    polylines = 0

    def add_face(corners) -> None:
        corners = [tuple(float(value) * scale for value in corner) for corner in corners]
        unique = [corner for at, corner in enumerate(corners) if at == 0 or corner != corners[at - 1]]
        if len(unique) > 1 and unique[0] == unique[-1]:
            unique = unique[:-1]
        if len(unique) < 3:
            return
        start = len(vertices)
        vertices.extend(unique)
        triangles.extend((start, start + at, start + at + 1) for at in range(1, len(unique) - 1))

    for entity in _dxf_entities(document):
        kind = entity.dxftype()
        if kind == "3DFACE":
            add_face([entity.dxf.vtx0, entity.dxf.vtx1, entity.dxf.vtx2, entity.dxf.vtx3])
        elif kind == "POLYLINE" and (entity.is_poly_face_mesh or entity.is_polygon_mesh):
            mesh = MeshBuilder.from_polyface(entity)
            for face in mesh.faces_as_vertices():
                add_face(face)
        elif kind == "MESH":
            mesh = MeshBuilder.from_mesh(entity)
            for face in mesh.faces_as_vertices():
                add_face(face)
        elif kind in ("LWPOLYLINE", "POLYLINE"):
            polylines += 1
    if not triangles:
        if polylines:
            raise OutlinesNotFacesError(f"{path.name} has polylines but no faces (3DFACE, polyface or MESH): a mesh input needs faces.")
        return None
    return trimesh.Trimesh(vertices=np.asarray(vertices, dtype=float), faces=np.asarray(triangles, dtype=np.int64), process=True)


def save_dxf_faces(mesh, path: str | Path) -> None:
    """Write a mesh to a new DXF file, one 3DFACE per triangle, in metres."""
    import ezdxf
    document = ezdxf.new("R2010")
    document.header["$INSUNITS"] = ezdxf.units.M
    space = document.modelspace()
    for corners in mesh.vertices[mesh.faces].tolist():
        space.add_3dface(corners)
    document.saveas(path)
