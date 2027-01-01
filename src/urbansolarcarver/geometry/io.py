"""Read and write mesh files, and load the input meshes of preprocessing.

Contents
--------
- `load_mesh` and `load_optional_mesh` read a file. `load_meshes` and
  `load_view_targets` read the inputs of a run, and `validate_inputs` checks
  that the files exist.
- `save_mesh` and `save_glb` write files.

Conventions
-----------
Lengths are in metres and +Z is up. GLB files have +Y up, as the glTF standard
says, so their meshes are turned when they are read and written.

Background
----------
The maximum volume, the test surfaces, the context, the terrain and the view
targets are explained in the Background of carving.py. An issue is a message to
the user about something noticed during a run (see `Issue` in run_context.py).

A float32 number has about 7 digits. In national survey coordinates of several
million metres, neighbouring float32 numbers lie up to 0.5 m apart. Binary STL
files and GLB files store vertices as float32. PLY files can hold float32 or
float64. The functions here avoid this rounding when they write PLY and GLB
files. They report it when they write STL files, and when `load_meshes` reads
PLY or binary STL files. They do not report it for GLB files.
"""

import os
import numpy as np
import trimesh
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from ..errors import InputError
from ..settings.mode_registry import ALL_MODE_NAMES, MODES, MODES_NEEDING_EPW
from ..run_context import report_issue
from ..settings.stage_settings import PreprocessingSettings

# Turns the coordinates (x, y, z) of a GLB file into (x, -z, y). Blender and
# Rhino turn them the other way when they export. The matrix is a rotation by
# 90 degrees, so the triangles keep facing outwards.
GLTF_TO_USC = np.array([[1.0, 0.0, 0.0, 0.0], [0.0, 0.0, -1.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 0.0, 1.0]])
USC_TO_GLTF = GLTF_TO_USC.T

def _ensure_dir(path: str) -> None:
    """Create the folder of a file if it does not exist."""
    parent = os.path.dirname(path)
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)

def load_mesh(path: str, fix_normals: bool = True) -> trimesh.Trimesh:
    """Return the triangle mesh in a file.

    Vertices at the same place are merged, unless the file gives them different
    normals or texture coordinates. Vertices with coordinates that are not
    finite are removed with their triangles. In a GLB file, nothing is merged or
    removed. A closed solid whose vertices are not merged counts as open.

    Panels of test surfaces that share no vertices count as separate surfaces.
    This is why vertices with different normals stay separate.

    Parameters
    ----------
    path : str
        File in a format that trimesh can read, such as PLY, OBJ, STL or GLB, or
        a DXF file with faces.
    fix_normals : bool
        Make neighbouring triangles face the same way. If the whole mesh is
        closed, the triangles of each separate body also face outwards. This
        reverses the vertex order of some triangles and moves nothing. It takes
        seconds on a large mesh.

    Raises
    ------
    InputError
        If the file is missing, cannot be read or has no triangles. A DXF file
        with polylines but no faces raises the subclass `OutlinesNotFacesError`.
    """
    mesh = _read_triangles(path, fix_normals)
    if mesh is None:
        raise InputError(
            f"no triangle geometry found in {path!r}; the file is "
            f"empty, contains only points/curves, or could not be parsed as a mesh."
        )
    return mesh


def _read_triangles(path: str, fix_normals: bool = True):
    """Do the work of `load_mesh`, but return None if there are no triangles."""
    if not os.path.isfile(path):
        raise InputError(f"file not found: {path}")
    if os.path.getsize(path) == 0:
        return None
    try:
        if path.lower().endswith(".dxf"):
            # trimesh reads only the curves of a DXF file.
            from .outlines import dxf_faces
            mesh = dxf_faces(path)
        else:
            mesh = trimesh.load(path, force="mesh")
    except InputError:
        raise
    except Exception as exc:
        # The parsers raise many kinds of exceptions, such as IndexError and
        # struct.error.
        raise InputError(
            f"could not read {path!r} as a mesh "
            f"({type(exc).__name__}: {exc})"
        ) from exc
    if not isinstance(mesh, trimesh.Trimesh) or len(mesh.faces) == 0:
        return None
    if path.lower().endswith(".glb"):
        # trimesh has already moved each object to its place in the file.
        mesh.apply_transform(GLTF_TO_USC)
    if fix_normals:
        mesh.fix_normals(multibody=mesh.is_watertight)
    return mesh


def is_closed(mesh: trimesh.Trimesh) -> bool:
    """Return whether the bodies of a mesh are closed.

    A body is a set of triangles that are connected by shared edges. Unlike
    `is_watertight` of trimesh, this is also true if two closed solids touch
    along an edge, where four triangles meet.
    """
    return bool(np.all(np.bincount(mesh.edges_unique_inverse) % 2 == 0))


def turn_solids_outwards(mesh: trimesh.Trimesh) -> None:
    """Make the triangles of each closed body face outwards, in place.

    Vertices at the same place are merged if the mesh is not closed without it.
    A file for flat shading gives each face its own vertices, so a solid in it
    has no shared edges at first.

    Some bodies stay as they are: open ones, solids that share an edge with
    another one, and those in which neighbouring triangles face different sides.
    """
    _turn_bodies(mesh)
    if not is_closed(mesh):
        mesh.merge_vertices(merge_tex=True, merge_norm=True)
        _turn_bodies(mesh)


def _turn_bodies(mesh: trimesh.Trimesh) -> None:
    """Do the work of `turn_solids_outwards`, without merging vertices.

    Notes
    -----
    In a closed body, two triangles meet at each edge and use it in opposite
    directions. The volume of the body is the sum of

        a . (b x c) / 6

    over its triangles, where a, b and c are the corners of a triangle. It is
    negative if the triangles face inwards.
    """
    num_faces = len(mesh.faces)
    edges, edge_ids = mesh.edges, mesh.edges_unique_inverse
    face_ids = np.repeat(np.arange(num_faces), 3)
    direction = np.sign(edges[:, 1] - edges[:, 0])
    open_edge = (np.bincount(edge_ids, weights=direction) != 0) | (np.bincount(edge_ids) != 2)
    # Faces and edges are the nodes of a graph, and each face is linked to its
    # three edges. A body is a connected part of this graph.
    num_nodes = num_faces + len(open_edge)
    links = coo_matrix((np.ones(len(edge_ids)), (face_ids, num_faces + edge_ids)), shape=(num_nodes, num_nodes))
    body = connected_components(links, directed=False)[1]
    is_open = np.bincount(body[face_ids], weights=open_edge[edge_ids], minlength=num_nodes) > 0
    # Near the origin, where the products lose no digits.
    a, b, c = np.moveaxis(mesh.triangles - mesh.bounds[0], 1, 0)
    volume = np.bincount(body[:num_faces], weights=np.einsum("ij,ij->i", a, np.cross(b, c)), minlength=num_nodes)
    inwards = (~is_open & (volume < 0))[body[:num_faces]]
    if inwards.any():
        mesh.faces = np.where(inwards[:, None], mesh.faces[:, ::-1], mesh.faces)


def load_optional_mesh(path, name: str):
    """Return the mesh of an input that a run can do without, or None.

    The triangles of closed bodies face outwards (see `turn_solids_outwards`,
    which names the exceptions).

    Parameters
    ----------
    path : str or None
        None means that there is no such input.
    name : {'context', 'terrain', 'kept_volume'}
        Used in the code and the text of the issue.

    Returns
    -------
    trimesh.Trimesh or None
        Also None if the file has no triangles. This is reported as the issue
        `<name>_empty`, such as `context_empty`.

    Raises
    ------
    InputError
        If the file is missing or cannot be read.
    """
    if path is None:
        return None
    mesh = _read_triangles(path, fix_normals=False)
    if mesh is None:
        report_issue(f"{name}_empty", f"{os.path.basename(path)}: the {name} file has no triangles; it is ignored.")
        return None
    turn_solids_outwards(mesh)
    return mesh

# Largest distance from a float32 number to the next, as a share of the number.
FLOAT32_REL_SPACING = 2.0 ** -23


def float32_resolution(coords) -> float:
    """Return the distance between float32 numbers at the largest coordinate.

    Parameters
    ----------
    coords : array
        Coordinates in metres.

    Returns
    -------
    float
        Upper limit of the distance in metres. The real distance can be down to
        half of it. 0 if there are no coordinates.
    """
    c = np.asarray(coords, dtype=np.float64)
    return float(np.abs(c).max()) * FLOAT32_REL_SPACING if c.size else 0.0


def _export_ply_double(mesh: trimesh.Trimesh, path: str) -> None:
    """Write a binary PLY file with float64 vertices.

    The writer of trimesh always stores vertices as float32.
    """
    v = np.ascontiguousarray(mesh.vertices, dtype="<f8")
    f = np.asarray(mesh.faces, dtype="<i4")
    header = (
        "ply\nformat binary_little_endian 1.0\n"
        f"element vertex {len(v)}\n"
        "property double x\nproperty double y\nproperty double z\n"
        f"element face {len(f)}\n"
        "property list uchar int vertex_indices\nend_header\n"
    ).encode("ascii")
    faces = np.empty(len(f), dtype=[("n", "u1"), ("i", "<i4", (3,))])
    faces["n"] = 3
    faces["i"] = f
    with open(path, "wb") as fh:
        fh.write(header)
        fh.write(v.tobytes())
        fh.write(faces.tobytes())


def save_mesh(mesh: trimesh.Trimesh, path: str) -> str:
    """Write a mesh to a file, and return its absolute path.

    The folder is created if needed.

    Parameters
    ----------
    mesh : trimesh.Trimesh
    path : str
        The ending of the name sets the format. A PLY file gets float64 vertices
        if `float32_resolution` is above 1 mm, which is so for coordinates above
        about 8,400 m. An STL file gets float32 vertices, and the same limit
        gives the issue `float32_coordinates`. A GLB file keeps large
        coordinates by an offset (see `save_glb`).
    """
    _ensure_dir(path)
    extension = str(path).lower().rsplit(".", 1)[-1]
    if extension == "ply" and float32_resolution(mesh.vertices) > 1e-3:
        _export_ply_double(mesh, path)
    elif extension == "glb" and len(mesh.vertices):
        save_glb([(None, mesh)], path)
    else:
        if extension == "stl":
            _report_float32_rounding(path, mesh.vertices)
        mesh.export(path)
    return os.path.abspath(path)


def save_glb(named_meshes, path: str) -> None:
    """Write several meshes to one GLB file.

    Parameters
    ----------
    named_meshes : list of (str or None, trimesh.Trimesh)
        Name and mesh of each object. trimesh chooses a name in place of None.
    path : str

    Notes
    -----
    glTF stores vertices as float32. The meshes are therefore moved close to the
    origin. The offset is the same for all meshes, and a whole number of metres
    along each axis. The file stores it as a translation of each object, in
    float64. A program that opens the file adds it again, so the objects stand
    at their real coordinates.
    """
    import trimesh.transformations as tf
    _ensure_dir(path)
    offset = np.floor(np.min([mesh.vertices.min(axis=0) for _name, mesh in named_meshes], axis=0))
    node_translation = tf.translation_matrix(USC_TO_GLTF[:3, :3] @ offset)
    scene = trimesh.Scene()
    for name, mesh in named_meshes:
        near_origin = mesh.copy()
        near_origin.apply_translation(-offset)
        near_origin.apply_transform(USC_TO_GLTF)
        scene.add_geometry(near_origin, geom_name=name, transform=node_translation)
    scene.export(str(path), file_type="glb")


def _report_float32_rounding(path: str, vertices) -> None:
    """Report an issue if `float32_resolution` of the vertices is above 1 mm."""
    res = float32_resolution(vertices)
    if res > 1e-3:
        report_issue(
            "float32_coordinates",
            f"{os.path.basename(path)}: STL stores float32 vertices, so coordinates reaching "
            f"{float(np.abs(vertices).max()):,.0f} m are rounded to ~{res:.2g} m. Choose PLY, OBJ or GLB "
            f"to keep them, or move the model near the origin.",
        )


def validate_inputs(settings: PreprocessingSettings):
    """Check that the input files of a run exist and that the mode is known.

    The contents of the files are not checked.

    Raises
    ------
    InputError
        If a file is missing: the maximum volume, the test surfaces, a context
        or terrain that the settings name, a view target in the view mode, or a
        weather file that the mode needs. Time-based needs none, but if the
        settings name one, it must exist. Whether there is a location without it
        is not checked here.
    ValueError
        If `settings.mode` is unknown.
    """
    for filepath, name in [
        (settings.max_volume_path, 'max_volume'),
        (settings.test_surface_path,    'test_surface'),
    ]:
        if not filepath or not os.path.isfile(filepath):
            raise InputError(f"{name} file missing: {filepath!r}")
    for filepath, key in [(settings.context_path, 'context_path'), (settings.terrain_path, 'terrain_path')]:
        if filepath is not None and not os.path.isfile(filepath):
            raise InputError(f"{key}: file missing: {filepath!r}")
    if settings.mode == "view":
        for target in settings.view_targets or []:
            if not os.path.isfile(target.path):
                raise InputError(f"view_targets: the file of target '{target.name}' is missing: {str(target.path)!r}")
    # A mode that only needs the position of the sun can do without a file.
    if settings.mode in MODES_NEEDING_EPW and (settings.epw_path or not MODES[settings.mode].sun_position_only):
        if not settings.epw_path or not os.path.isfile(settings.epw_path):
            raise InputError(f"EPW file missing: {settings.epw_path!r}")
    if settings.mode not in ALL_MODE_NAMES:
        raise ValueError(f"Unsupported mode: {settings.mode!r}")


def load_view_targets(settings: PreprocessingSettings) -> list:
    """Return the meshes of the view targets, in the order of the settings.

    Raises
    ------
    InputError
        If a file is missing, cannot be read or has no triangles. The message
        names the target.
    """
    meshes = []
    for target in settings.view_targets or []:
        try:
            meshes.append(load_mesh(str(target.path)))
        except InputError as exc:
            raise InputError(f"view_targets: target '{target.name}': {exc}") from exc
    return meshes


def load_meshes(settings: PreprocessingSettings):
    """Return the mesh of the maximum volume and that of the test surfaces.

    If a PLY or binary STL file stores float32 numbers that are too far apart
    for the voxels, the issue `float32_coordinates` is reported. The rounding
    happened when the file was written, so it cannot be undone here.

    Returns
    -------
    envelope_mesh : trimesh.Trimesh
        The maximum volume. Despite the name, this is not the envelope, which is
        what is left after the carving.
    insolation_mesh : trimesh.Trimesh
        The test surfaces.

    Raises
    ------
    InputError
        If a file is missing, cannot be read or has no triangles.
    """
    envelope_mesh = load_mesh(settings.max_volume_path)
    insolation_mesh = load_mesh(settings.test_surface_path)
    for path, mesh in ((settings.max_volume_path, envelope_mesh),
                       (settings.test_surface_path, insolation_mesh)):
        _warn_float32_input(path, mesh, settings.voxel_size)
    return envelope_mesh, insolation_mesh


def _stores_float32_vertices(path: str) -> bool:
    """Return whether a file is a binary STL, or a PLY with float32 vertices."""
    if str(path).lower().endswith(".stl"):
        # A binary STL file has a header of 80 bytes, the number of triangles,
        # and 50 bytes per triangle.
        with open(path, "rb") as fh:
            count = int.from_bytes(fh.read(84)[80:], "little")
        return os.path.getsize(path) == 84 + 50 * count
    if not str(path).lower().endswith(".ply"):
        return False
    with open(path, "rb") as fh:
        header = fh.read(4096).split(b"end_header")[0].decode("ascii", errors="replace")
    return any(line.split()[:3] in (["property", "float", "x"], ["property", "float32", "x"])
               for line in header.splitlines())


def _warn_float32_input(path: str, mesh, voxel_size: float) -> None:
    """Report a file whose float32 numbers are too far apart for the voxels.

    The limit for `float32_resolution` is 1 % of a voxel. Only PLY and binary
    STL files are checked.

    Parameters
    ----------
    path : str
    mesh : trimesh.Trimesh
        The mesh in the file.
    voxel_size : float
        In metres.
    """
    res = float32_resolution(mesh.vertices)
    if res > 0.01 * float(voxel_size) and _stores_float32_vertices(path):
        report_issue(
            "float32_coordinates",
            f"{os.path.basename(path)}: coordinates reach "
            f"{float(np.abs(mesh.vertices).max()):,.0f} m and the file stores "
            f"float32 vertices, so its geometry is rounded to ~{res:.2g} m on disk "
            f"({100 * res / voxel_size:.0f}% of a voxel). Move the model near the "
            f"origin before export, or export PLY with double-precision vertices.",
        )
