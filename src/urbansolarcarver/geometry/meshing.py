"""Clean the carved voxel grid and turn it into the output mesh.

There are two ways, chosen by the setting `apply_smoothing`. The cubic way draws
the voxel faces next to empty space. The smoothed way draws a surface through a
smoothed signed distance field. This field holds, for each voxel, the distance
to the nearest voxel on the other side of the surface, positive inside the
volume and negative outside.

Contents
--------
- `finalize_mesh`: the whole step, for both ways.
- Cubic way: `prune_voxels_morph`, `mesh_from_voxels`.
- Smoothed way: `prune_voxels`, `mesh_from_voxels_smoothed` and
  `polish_mesh_taubin`.
- Both ways: `cleanup_mesh`.

Conventions
-----------
A voxel grid has the shape (D, D, D), in the order X, Y, Z. Occupied voxels are
1. Lengths are in metres.

References
----------
Perona, P. and Malik, J. (1990). Scale-space and edge detection using
anisotropic diffusion. IEEE Transactions on Pattern Analysis and Machine
Intelligence 12(7), 629-639. doi:10.1109/34.56205
Taubin, G. (1995). A signal processing approach to fair surface design.
Proceedings of SIGGRAPH 95, 351-358. doi:10.1145/218380.218473
"""

import math
from typing import Callable, Optional, Tuple

import numpy as np
import torch
import trimesh
from numba import njit, prange
from scipy import ndimage as ndi
from scipy.ndimage import distance_transform_edt, gaussian_filter
from trimesh import repair

from ..run_context import report_issue
from ..settings.stage_settings import ExportingSettings


def finalize_mesh(carved_grid, grid_origin, settings: ExportingSettings, voxel_size: float,
                  protected: Optional[np.ndarray] = None):
    """Clean the carved grid and turn it into a mesh.

    Parameters
    ----------
    carved_grid : (D, D, D) torch.Tensor
        The voxels that remain after carving.
    grid_origin : (3,) np.ndarray
        The lowest corner of voxel (0, 0, 0). Use a value near 0 and move the
        mesh afterwards. The cubic mesh has float32 vertices, which round a
        map coordinate of 4,500,000 m to 0.5 m.
    settings : ExportingSettings
        Chooses the cubic or the smoothed way, and gives their limits.
    voxel_size : float
        In metres.
    protected : (D, D, D) bool array, optional
        Voxels that must stay. A part that holds one of them is not removed,
        however small it is.

    Returns
    -------
    cleaned_voxels : (D, D, D) torch.Tensor
        The grid without its small parts and, in the cubic way, without its
        stray voxels.
    initial_mesh : trimesh.Trimesh
        The mesh before `cleanup_mesh`.
    final_mesh : trimesh.Trimesh
        The cleaned mesh. In the smoothed way, `polish_mesh_taubin` has also
        been applied.
    """
    use_smooth = bool(settings.apply_smoothing)
    prune = prune_voxels if use_smooth else prune_voxels_morph
    cleaned_voxels = prune(carved_grid, settings.min_voxels, protected)
    stays = None
    if protected is not None:
        # All voxels of the parts that hold a protected voxel. The protected
        # voxel alone is not enough: inside a part, it has no face in the mesh.
        occupied = cleaned_voxels.detach().cpu().numpy().astype(bool)
        near = _without_small_parts(occupied, occupied.size + 1, protected)
        # A cubic face lies on the side of its voxel, so a step inwards from its
        # middle reaches the voxel. A smoothed face can lie up to about one voxel
        # away, so the voxels around the part are searched too.
        step = 0.0 if use_smooth else 0.25 * voxel_size
        if use_smooth:
            near = ndi.binary_dilation(near, structure=np.ones((3, 3, 3), dtype=bool))

        def stays(part: trimesh.Trimesh) -> bool:
            inside = part.triangles_center - step * part.face_normals - grid_origin
            cells = np.floor(inside / voxel_size).astype(int)
            return bool(near[tuple(np.clip(cells, 0, np.array(near.shape) - 1).T)].any())

    if use_smooth:
        raw_mesh = mesh_from_voxels_smoothed(cleaned_voxels, grid_origin, voxel_size, protected)
        initial_mesh = raw_mesh.copy()
        # Marching cubes makes some faces of zero area. cleanup_mesh removes
        # them, which leaves gaps unless the vertices have been merged before.
        raw_mesh.merge_vertices()
        # If every edge has exactly two faces, the mesh is closed and needs only
        # the light cleaning (see `cleanup_mesh`).
        light = bool(raw_mesh.is_watertight)
        filtered_mesh = cleanup_mesh(
            raw_mesh, settings.min_face_count, light=light, stays=stays, smallest_reported_m3=voxel_size ** 3)
        iters = int(settings.smooth_iters)
        final_mesh = polish_mesh_taubin(filtered_mesh, iters=iters)
    else:
        raw_mesh = mesh_from_voxels(cleaned_voxels, grid_origin, voxel_size)
        initial_mesh = raw_mesh.copy()
        final_mesh = cleanup_mesh(
            raw_mesh, settings.min_face_count, light=True, stays=stays, smallest_reported_m3=voxel_size ** 3)

    return cleaned_voxels, initial_mesh, final_mesh


def _without_small_parts(occupied: np.ndarray, min_voxels: int, protected: Optional[np.ndarray]) -> np.ndarray:
    """Return the grid without the parts that `prune_voxels` removes."""
    struct26 = np.ones((3, 3, 3), dtype=bool)
    labeled, _ = ndi.label(occupied, structure=struct26)
    stays = np.bincount(labeled.ravel()) >= int(min_voxels)
    if protected is not None:
        stays[labeled[protected]] = True
    # Label 0 is the empty space.
    stays[0] = False
    return stays[labeled]


def prune_voxels(
    voxels: torch.Tensor,
    min_voxels: int,
    protected: Optional[np.ndarray] = None,
) -> torch.Tensor:
    """Remove the parts of a grid that have fewer than `min_voxels` voxels.

    Voxels that touch at a face, an edge or a corner belong to the same part.

    Parameters
    ----------
    voxels : (D, D, D) torch.Tensor
    min_voxels : int
    protected : (D, D, D) bool array, optional
        A part that holds one of these voxels stays.

    Returns
    -------
    (D, D, D) uint8 torch.Tensor
        A new grid on the same device (processor or graphics card).
    """
    arr = _without_small_parts(voxels.detach().cpu().numpy().astype(bool), min_voxels, protected)
    return torch.from_numpy(arr.astype(np.uint8)).to(voxels.device)

def prune_voxels_morph(
    voxels: torch.Tensor,
    min_voxels: int,
    protected: Optional[np.ndarray] = None,
) -> torch.Tensor:
    """Remove small parts and stray voxels from a grid, for the cubic mesh.

    A stray voxel has fewer than two occupied voxels among the 26 around it,
    such as the end of a thin rod. The small parts are removed first (see
    `prune_voxels`). No voxel is ever added, because that would undo carving.

    Parameters
    ----------
    voxels : (D, D, D) torch.Tensor
    min_voxels : int
        Parts with fewer voxels are removed. This is done before the stray
        voxels are removed, so a part that remains can end with fewer than
        `min_voxels`.
    protected : (D, D, D) bool array, optional
        Voxels that stay if they are occupied. A part that holds one of them is
        not removed as a small part.

    Returns
    -------
    (D, D, D) uint8 torch.Tensor
        A new grid on the same device (processor or graphics card).
    """
    arr = _without_small_parts(voxels.detach().cpu().numpy().astype(bool), min_voxels, protected)

    k = np.ones((3, 3, 3), dtype=np.int16)
    # cnt includes the voxel itself, so 3 means two occupied neighbours.
    cnt = ndi.convolve(arr.astype(np.int16), k, mode="constant", cval=0)
    stays = cnt >= 3
    if protected is not None:
        stays |= protected

    return torch.from_numpy((arr & stays).astype(np.uint8)).to(voxels.device)

@njit(cache=True, parallel=True)
def _pm_stencil_step(src, dst, k2, tau):
    """Write one step of Perona-Malik diffusion of `src` into `dst`.

    The formula is in `_voxel_presmooth`.

    Parameters
    ----------
    src, dst : float32 arrays of the same shape
        The field with one extra layer of cells on every side, so that every
        cell has six neighbours. The extra layer of `dst` is not written.
    k2 : float
        The square of k.
    tau : float
        Step size. The steps are stable up to 1/6.
    """
    # The axes hold X, Y, Z, so z here runs along X. The formula is the same
    # along every axis.
    nz, ny, nx = src.shape
    # The slices can run in parallel, because they read only src.
    for z in prange(1, nz - 1):
        for y in range(1, ny - 1):
            for x in range(1, nx - 1):
                c = src[z, y, x]
                # The differences to the next (p) and from the previous (m)
                # cell.
                dxp = src[z, y, x + 1] - c
                dxm = c - src[z, y, x - 1]
                dyp = src[z, y + 1, x] - c
                dym = c - src[z, y - 1, x]
                dzp = src[z + 1, y, x] - c
                dzm = c - src[z - 1, y, x]
                # The m differences are the cell minus its neighbour, so they
                # count with a minus.
                div = (math.exp(-(dxp * dxp) / k2) * dxp
                     - math.exp(-(dxm * dxm) / k2) * dxm
                     + math.exp(-(dyp * dyp) / k2) * dyp
                     - math.exp(-(dym * dym) / k2) * dym
                     + math.exp(-(dzp * dzp) / k2) * dzp
                     - math.exp(-(dzm * dzm) / k2) * dzm)
                dst[z, y, x] = c + tau * div


def _pm_anisotropic_diffuse(sdf: np.ndarray, iters: int = 16, k: float = 1.0, tau: float = 0.15) -> np.ndarray:
    """Return a field after some steps of Perona-Malik diffusion.

    The formula is in `_voxel_presmooth`.

    Parameters
    ----------
    sdf : (X, Y, Z) float32 array
    iters : int
        Number of steps. With 0 or less, a copy is returned.
    k : float
        Scale of the differences between neighbours. Differences much larger
        than k are hardly smoothed.
    tau : float
        Step size. The steps are stable up to 1/6.

    Returns
    -------
    (X, Y, Z) float32 array
    """
    iters = int(iters)
    if iters <= 0:
        return sdf.astype(np.float32, copy=True)

    k2 = float(k) * float(k)
    if k2 == 0.0:
        # Avoids a division by zero.
        k2 = 1e-12
    tau_f = float(tau)

    # The extra layer repeats the outermost cells, so nothing flows across the
    # border of the grid.
    src = np.pad(sdf.astype(np.float32), 1, mode="edge")
    dst = src.copy()

    for _ in range(iters):
        _pm_stencil_step(src, dst, k2, tau_f)
        # Fill the extra layer again from the new values.
        dst[0, :, :] = dst[1, :, :]
        dst[-1, :, :] = dst[-2, :, :]
        dst[:, 0, :] = dst[:, 1, :]
        dst[:, -1, :] = dst[:, -2, :]
        dst[:, :, 0] = dst[:, :, 1]
        dst[:, :, -1] = dst[:, :, -2]
        # The result becomes the input of the next step.
        src, dst = dst, src

    return src[1:-1, 1:-1, 1:-1].copy()

def _voxel_presmooth(field_bool: np.ndarray) -> np.ndarray:
    """Return a smoothed signed distance field of a voxel grid.

    Reduces the voxel steps on the surface before it is meshed, by
    edge-preserving diffusion (Perona and Malik 1990) of the signed distance
    field. An edge is a sharp change of the field.

    Parameters
    ----------
    field_bool : (X, Y, Z) bool array
        True in the occupied voxels.

    Returns
    -------
    (X, Y, Z) float32 array
        Distances in voxels. The level is the value of the field at which the
        surface is drawn. Before smoothing it is 0. Smoothing lowers the values
        in thin parts, so the caller must choose another level.

    Notes
    -----
    The field d is measured between voxel centres. Inside the volume it is the
    distance to the nearest empty voxel, and outside it is minus the distance
    to the nearest occupied voxel. After a Gaussian blur of 0.3 voxels, it takes
    16 steps of size tau = 0.15:

        d <- d + tau * sum over the 6 neighbours of exp(-(D / k)²) * D

    D is the value of the neighbour minus that of the voxel. This is a heat
    equation whose conductivity falls where d changes sharply: differences much
    larger than k are hardly smoothed. k is 1.05 times the median gradient
    magnitude in the voxels near the surface, where the blurred d is between -2
    and 2. Only these voxels take the result. The others keep the distance from
    before the blur. The source of the constants is not documented.
    """
    occ = field_bool.astype(bool)

    # The two distances are computed at the same time, which is faster.
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as _pool:
        _f_in = _pool.submit(distance_transform_edt, occ)
        _f_out = _pool.submit(distance_transform_edt, ~occ)
        d_in, d_out = _f_in.result(), _f_out.result()
    sdf0 = (d_in - d_out).astype(np.float32)

    sdf = gaussian_filter(sdf0, sigma=0.3, mode="nearest")

    band = np.abs(sdf) < 2.0
    if np.any(band):
        g = np.gradient(sdf)
        mag = np.sqrt(g[0]**2 + g[1]**2 + g[2]**2)
        # The minimum of 1e-6 avoids a division by zero in exp(-(D / k)²).
        k = max(1.05 * float(np.median(mag[band])), 1e-6)
        sdf_band = _pm_anisotropic_diffuse(sdf, iters=16, k=k, tau=0.15)
        sdf = np.where(band, sdf_band, sdf0)
    else:
        sdf = sdf0
    return sdf

def _volume_matched_threshold(sdf: np.ndarray, target_inside_voxels: int) -> float:
    """Return the level at which a given number of voxels lie inside.

    A voxel is inside the surface if its value in the field is at least the
    level. If several voxels have the value of the level, more than asked for
    can be inside.

    Parameters
    ----------
    sdf : (X, Y, Z) float32 array
    target_inside_voxels : int

    Returns
    -------
    float
    """
    flat = sdf.ravel()
    n = flat.size
    tgt = int(max(0, min(n, target_inside_voxels)))
    idx = n - tgt
    if idx <= 0:
        # Every voxel is inside.
        return float(np.min(flat))
    if idx >= n:
        # No voxel is inside.
        return float(np.nextafter(np.max(flat), flat.dtype.type(np.inf)))
    return float(np.partition(flat, idx)[idx])

def _median_edge_length(m: trimesh.Trimesh) -> float:
    """Return the median edge length of a mesh, or 1.0 if it has no edges."""
    el = m.edges_unique_length
    return float(np.median(el)) if len(el) else 1.0

def polish_mesh_taubin(mesh: trimesh.Trimesh, iters: int = 2) -> trimesh.Trimesh:
    """Smooth a mesh in place with a few Taubin steps.

    Reduces small ripples with little shrinking. A step that moves each vertex
    towards the mean of its neighbours alternates with a slightly larger step
    in the opposite direction (Taubin 1995).

    Parameters
    ----------
    mesh : trimesh.Trimesh
    iters : int
        Number of single steps. More than 6 count as 6. An even number keeps the
        volume better, because every second step undoes the shrinking of the one
        before. With 0 or less, the mesh stays as it is.

    Returns
    -------
    trimesh.Trimesh
        The same object, without faces of zero area.

    Notes
    -----
    The first step, and every second one after it, moves each vertex v by

        v <- v + lambda * L(v)

    and the others by

        v <- v - nu * L(v)

    L(v) is the mean position of the neighbours of v, minus v. At the edge of a
    hole, trimesh leaves out one neighbour. lambda is 0.28 and nu is 0.31. The
    source of these two values is not documented.
    """
    if iters <= 0 or len(mesh.vertices) == 0:
        return mesh

    # trimesh subtracts the second step, so nu is positive. Taubin writes the
    # same step with mu = -nu.
    lamb, nu = 0.28, 0.31

    # V is not a copy: the lines below that change V move the mesh too.
    V = mesh.vertices.view(np.ndarray)
    c = V.mean(axis=0)
    V -= c
    s = _median_edge_length(mesh)
    if not np.isfinite(s) or s <= 0:
        s = 1.0
    V /= s

    from trimesh.smoothing import filter_taubin
    filter_taubin(mesh, lamb=lamb, nu=nu, iterations=int(min(iters, 6)))

    # Do not use mesh.rezero() here: it would move the mesh to the origin.
    mesh.vertices[:] = mesh.vertices * s + c
    mesh.update_faces(mesh.nondegenerate_faces())
    return mesh


def mesh_from_voxels(
    voxels: torch.Tensor,
    min_corner: np.ndarray,
    voxel_size: float
) -> trimesh.Trimesh:
    """Return the cubic mesh of a voxel grid: voxel faces next to empty space.

    Parameters
    ----------
    voxels : (D, D, D) torch.Tensor
    min_corner : (3,) array
        The lowest corner of voxel (0, 0, 0). Use a value near 0 (see
        `finalize_mesh`).
    voxel_size : float
        In metres.

    Returns
    -------
    trimesh.Trimesh
        Not cleaned yet (see `cleanup_mesh`).
    """
    verts, faces = _cubic_mesh_from_occupancy(voxels, min_corner, voxel_size)
    return trimesh.Trimesh(vertices=verts, faces=faces, process=False)


def _cubic_mesh_from_occupancy(
    voxels: torch.Tensor,
    min_corner: np.ndarray,
    voxel_size: float,
) -> Tuple[np.ndarray, np.ndarray]:
    """Return the vertices and triangles of the cubic mesh of a voxel grid.

    Faces that meet share their vertices. The parameters are those of
    `mesh_from_voxels`.

    Returns
    -------
    vertices : (V, 3) float32 array
    faces : (F, 3) int32 array
        Three vertex numbers per triangle.
    """
    occ = voxels.detach().cpu().numpy().astype(bool)
    D = occ.shape[0]
    s = float(voxel_size)

    # A layer of empty voxels gives the voxels at the border a neighbour too.
    padded = np.pad(occ, 1, mode='constant', constant_values=False)

    # The voxel corners form a grid of (D+1)³ points. Corner (i, j, k) has the
    # number i*(D+1)² + j*(D+1) + k.
    D1 = D + 1
    D1sq = D1 * D1

    # For each side of a voxel: the step to the neighbour, and the four corners
    # of the face, counter-clockwise seen from outside.
    face_defs = [
        # +X
        ((1, 0, 0), [(1,0,0), (1,1,0), (1,1,1), (1,0,1)]),
        # -X
        ((-1, 0, 0), [(0,0,1), (0,1,1), (0,1,0), (0,0,0)]),
        # +Y
        ((0, 1, 0), [(0,1,0), (0,1,1), (1,1,1), (1,1,0)]),
        # -Y
        ((0, -1, 0), [(1,0,0), (1,0,1), (0,0,1), (0,0,0)]),
        # +Z
        ((0, 0, 1), [(0,0,1), (1,0,1), (1,1,1), (0,1,1)]),
        # -Z
        ((0, 0, -1), [(0,0,0), (0,1,0), (1,1,0), (1,0,0)]),
    ]

    all_faces = []

    for (si, sj, sk), corners in face_defs:
        # Occupied voxels whose neighbour on this side is empty. Voxel i of occ
        # is voxel i+1 of padded.
        exposed = occ & ~padded[1+si:D+1+si, 1+sj:D+1+sj, 1+sk:D+1+sk]
        if not exposed.any():
            continue

        ei, ej, ek = np.nonzero(exposed)

        # v holds the four corner numbers of each face.
        v = np.empty((ei.shape[0], 4), dtype=np.int32)
        for c, (di, dj, dk) in enumerate(corners):
            v[:, c] = (ei + di) * D1sq + (ej + dj) * D1 + (ek + dk)

        tri1 = v[:, [0, 1, 2]]
        tri2 = v[:, [0, 2, 3]]
        all_faces.append(tri1)
        all_faces.append(tri2)

    if not all_faces:
        return np.zeros((0, 3), dtype=np.float32), np.zeros((0, 3), dtype=np.int32)

    faces_all = np.vstack(all_faces)

    # Keep only the corners that belong to a face.
    used = np.unique(faces_all)

    # From the corner number back to i, j, k.
    gi = used // D1sq
    gj = (used % D1sq) // D1
    gk = used % D1
    verts = np.column_stack([
        min_corner[0] + gi * s,
        min_corner[1] + gj * s,
        min_corner[2] + gk * s,
    ]).astype(np.float32)

    # Number the corners that are left from 0.
    remap = np.empty(used.max() + 1, dtype=np.int32)
    remap[used] = np.arange(used.size, dtype=np.int32)
    faces_compact = remap[faces_all]

    return verts, faces_compact

def mesh_from_voxels_smoothed(
    voxels: torch.Tensor,
    min_corner: np.ndarray,
    voxel_size: float,
    protected: Optional[np.ndarray] = None,
) -> trimesh.Trimesh:
    """Return a smooth mesh of a voxel grid.

    Draws triangles where the smoothed distance field of `_voxel_presmooth`
    crosses a chosen level (marching cubes). The level is chosen so that as many
    voxel centres lie inside the surface as there are occupied voxels (see
    `_volume_matched_threshold`).

    Parameters
    ----------
    voxels : (D, D, D) torch.Tensor
    min_corner : (3,) array
        The lowest corner of voxel (0, 0, 0).
    voxel_size : float
        In metres.
    protected : (D, D, D) bool array, optional
        Voxels whose centres must lie inside the surface if they are occupied.

    Returns
    -------
    trimesh.Trimesh
        Not cleaned yet (see `cleanup_mesh`). Empty if no voxel is occupied.

    Notes
    -----
    The volume of the mesh is not exactly that of the voxels. For parts only a
    few voxels thick, the two can differ by tens of percent.
    """
    occ = voxels.detach().to('cpu').numpy().astype(bool)
    if not occ.any():
        return trimesh.Trimesh()
    field = _voxel_presmooth(occ)
    # Smoothing makes thin parts thinner. At level 0, a plate 2 voxels thick
    # would disappear.
    iso = _volume_matched_threshold(field, int(occ.sum()))
    if protected is not None:
        # The level suits the whole grid, and thin parts can lie below it or only
        # just above it. Half a voxel above it puts the surface well outside the
        # centre of the voxel.
        thin = protected & occ & (field < iso + 0.5)
        field[thin] = iso + 0.5

    s = float(voxel_size)
    # A layer outside the volume closes the surface at the border of the grid.
    pad_val = float(field.min()) - 1.0
    padded = np.pad(field, 1, mode="constant", constant_values=pad_val)
    lo, hi = float(padded.min()), float(padded.max())
    if hi <= lo:
        return trimesh.Trimesh()
    # scikit-image fails if the level is outside the values of the field, or
    # equal to the highest one.
    iso = float(np.clip(iso, lo + 1e-6 * max(abs(lo), 1.0), hi - 1e-6 * max(abs(hi), 1.0)))

    # matrix_to_marching_cubes of trimesh is not used, because it turns the
    # field into 0 and 1 and so loses the smoothing.
    from skimage import measure
    verts, faces, _normals, _values = measure.marching_cubes(
        padded, level=iso, spacing=(s, s, s),
    )
    # A value belongs to the centre of its voxel, half a voxel from the corner.
    # The extra layer moved it by one voxel: 0.5 - 1 = -0.5.
    verts = verts - 0.5 * s
    # The faces of scikit-image point inward here. Reversed, they point outward.
    faces = faces[:, ::-1]
    mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
    mesh.apply_translation(min_corner)
    return mesh

def cleanup_mesh(
    mesh: trimesh.Trimesh,
    min_face_count: int = 100,
    light: bool = False,
    stays: Optional[Callable[[trimesh.Trimesh], bool]] = None,
    smallest_reported_m3: float = 0.0,
) -> trimesh.Trimesh:
    """Clean a mesh and remove its small parts.

    Parameters
    ----------
    mesh : trimesh.Trimesh
        Is changed too. Use the returned mesh.
    min_face_count : int
        A connected part with fewer faces is removed. If every part has fewer,
        the largest one stays, and the removal of the others is reported.
    light : bool
        True skips two repairs: the direction of the faces (which side is
        outside) and duplicate vertices. This is faster, and is for meshes
        that are already correct in both. Small holes are filled in both cases.
    stays : callable, optional
        Returns True for a part that must not be removed, however few faces it
        has.
    smallest_reported_m3 : float
        The removed parts are reported if their volume together is at least
        this. The smoothed way can leave tiny parts that stand for no voxel.

    Returns
    -------
    trimesh.Trimesh
    """
    if light:
        mesh.update_faces(mesh.nondegenerate_faces())
        mesh.update_faces(mesh.unique_faces())
        mesh.remove_unreferenced_vertices()
    else:
        repair.fix_winding(mesh)
        repair.fix_normals(mesh, multibody=True)
        repair.fix_inversion(mesh, multibody=True)
        repair.fill_holes(mesh)
        mesh.update_faces(mesh.nondegenerate_faces())
        mesh.update_faces(mesh.unique_faces())
        mesh.merge_vertices()
        mesh.remove_unreferenced_vertices()
    parts = mesh.split(only_watertight=False)
    if not parts:
        return mesh
    largest = max(parts, key=lambda p: len(p.faces))
    too_small_all = len(largest.faces) < min_face_count
    kept, removed = [], []
    for part in parts:
        enough = part is largest if too_small_all else len(part.faces) >= min_face_count
        (kept if enough or (stays is not None and stays(part)) else removed).append(part)
    # The surface of a cavity is a part too, with a volume below 0. Without it, the
    # cavity is filled.
    lost = [part for part in removed if part.volume > 0.0]
    if too_small_all and lost:
        report_issue(
            "mesh_cleanup_kept_largest_part",
            f"cleanup_mesh: no mesh part has min_face_count={min_face_count} faces; "
            f"{len(kept)} of {len(parts)} parts stay, the largest with {len(largest.faces)} faces.",
        )
    elif lost:
        volume = sum(float(part.volume) for part in lost)
        if volume >= 0.999 * smallest_reported_m3:
            report_issue(
                "mesh_parts_removed",
                f"cleanup_mesh: {len(lost)} parts of the mesh with fewer than min_face_count={min_face_count} faces were "
                f"removed, together {volume:.1f} m³.",
                parts=len(lost), volume_m3=f"{volume:.1f}", min_face_count=min_face_count,
            )
    return trimesh.util.concatenate(kept)
