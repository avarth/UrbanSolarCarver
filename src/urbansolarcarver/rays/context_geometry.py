"""Remove the voxels and rays that are lost to the context or the terrain.

The maximum volume loses the columns in which the context stands, and the voxels
below the terrain. Rays that the context or the terrain blocks are left out,
because this sun, sky or view is lost whatever is built.

Contents
--------
- `context_occupancy` and `remove_context_columns` remove the columns of the
  maximum volume that the context occupies. `subtract_columns` removes them from
  the footprint.
- `ground_heights`, `below_ground_cells` and `remove_below_ground` remove the
  voxels below the terrain. `surface_below` gives the height of a surface at any
  place in plan.
- `build_blocking_mesh`, `drop_blocked_rays` and `drop_blocked_sky_sub_rays`
  find the rays that are blocked. `RayDrop` counts them, and `sub_ray_drop`
  builds it from sums per test point.

Conventions
-----------
Lengths are in metres. Coordinates are in the frame of the voxel grid, unless a
function says that they are those of the model ("world"). R is the number of
voxels along each axis of the grid, or the number of rays. P is the number of
test points.

Background
----------
Context
    The existing buildings and large trees that will remain, as a mesh.
Terrain
    The surface of the ground, as a mesh. The mesh need not be closed.
Column
    All voxels above one square of the grid.
Far obstacle
    An obstacle that is too distant for the context mesh, such as a mountain,
    given as the range of directions that it covers. It blocks the sun and sky
    in these directions, but no view. sky_obstacles.py calls it a sky obstacle,
    and the messages to the user call it a band obstacle.

The Background of carving.py explains maximum volume, test point, sub-ray, view
region and view target.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import shapely
import torch
import trimesh
from scipy import ndimage as ndi
from shapely.geometry import Polygon, box

from ..compute_device import warp_device_name
from .sky_obstacles import ObstacleTable, behind_obstacles
from .voxelization import voxelize_solid_warp
from .warp_kernels import _warp_available, require_dda_backend

if _warp_available:
    import warp as wp
    from .warp_kernels import _ground_height_kernel, _near_mesh_kernel, _surface_below_kernel


def _warp_mesh(vertices: np.ndarray, faces: np.ndarray, device_str: str,
               bvh_constructor: str | None = None) -> "wp.Mesh":
    """Return a mesh for Warp, the library that traces the rays.

    `bvh_constructor` chooses how Warp builds its search tree (BVH). It is
    ignored if the installed version of Warp does not have this option.
    """
    arrays = dict(
        points=wp.array(np.ascontiguousarray(vertices, dtype=np.float32), dtype=wp.vec3, device=device_str),
        indices=wp.array(np.ascontiguousarray(faces, dtype=np.int32).ravel(), dtype=wp.int32, device=device_str),
    )
    if bvh_constructor is not None:
        try:
            return wp.Mesh(**arrays, bvh_constructor=bvh_constructor)
        except TypeError:
            pass
    return wp.Mesh(**arrays)


# Distance in voxels. A voxel centre this close to a surface counts as outside
# the context, or as above the ground. In models with whole metres, walls and
# flat ground often pass exactly through voxel centres. Rounding would otherwise
# decide on which side they are.
CENTRE_MARGIN = 1e-3


def _bodies_meeting_grid(vertices: np.ndarray, faces: np.ndarray, grid_min: np.ndarray, grid_max: np.ndarray) -> np.ndarray:
    """Return the bodies of a mesh that can reach into the grid.

    A body is a group of triangles connected by shared edges. It is kept if its
    bounding box meets that of the grid.

    Parameters
    ----------
    vertices, faces : ndarray
        The mesh.
    grid_min, grid_max : ndarray, shape (3,)
        Lower and upper corner of the grid.

    Returns
    -------
    vertices : ndarray
        Vertices of the mesh, with equal ones merged.
    faces : ndarray
        Triangles of the bodies that are kept.

    Notes
    -----
    `voxelize_solid_warp` counts where lines cross the surface of the whole
    mesh, up to 256 crossings on each line. An open body outside the grid, or
    many bodies on one line, could therefore give a wrong result inside the
    grid.
    """
    mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
    mesh.merge_vertices()
    labels = trimesh.graph.connected_component_labels(mesh.face_adjacency, node_count=len(mesh.faces))
    corners = mesh.vertices[mesh.faces]
    count = int(labels.max()) + 1 if len(labels) else 0
    body_min = np.full((count, 3), np.inf)
    body_max = np.full((count, 3), -np.inf)
    np.minimum.at(body_min, labels, corners.min(axis=1))
    np.maximum.at(body_max, labels, corners.max(axis=1))
    meets = ((body_max >= grid_min) & (body_min <= grid_max)).all(axis=1)
    return mesh.vertices, mesh.faces[meets[labels]]


def context_occupancy(vertices: np.ndarray, faces: np.ndarray, grid_origin: np.ndarray, voxel_size: float,
                      resolution: int, device) -> np.ndarray:
    """Return the voxels with their centre inside a closed mesh.

    Parameters
    ----------
    vertices, faces : ndarray
        The mesh, for example the context. It can be much larger than the grid.
    grid_origin : ndarray, shape (3,)
        Lower corner of the grid.
    voxel_size : float
        Side of a voxel.
    resolution : int
        Number of voxels along each axis.
    device : torch.device
        Device for the calculation.

    Returns
    -------
    ndarray of bool, shape (R, R, R)
        True if the centre is inside. An open body that reaches into the grid
        gives a wrong result there.

    Notes
    -----
    A centre on the surface counts as outside. A neighbouring building that
    touches the maximum volume, as at a party wall, therefore removes no voxel
    along this wall.
    """
    require_dda_backend(device)
    grid_min = np.asarray(grid_origin, dtype=np.float64)
    grid_max = grid_min + resolution * float(voxel_size)
    vertices, near_faces = _bodies_meeting_grid(np.asarray(vertices, dtype=np.float64), np.asarray(faces), grid_min, grid_max)
    if len(near_faces) == 0:
        return np.zeros((resolution, resolution, resolution), dtype=bool)
    used = vertices[np.unique(near_faces)]
    inside = voxelize_solid_warp(vertices, near_faces, grid_origin, voxel_size, resolution, device, centre_only=True,
                                 span_min=used.min(axis=0), span_max=used.max(axis=0))
    return _without_centres_on_the_surface(inside, vertices, near_faces, grid_min, voxel_size, device)


def _without_centres_on_the_surface(inside: np.ndarray, vertices: np.ndarray, faces: np.ndarray, grid_min: np.ndarray,
                                    voxel_size: float, device) -> np.ndarray:
    """Return `inside` without the voxels whose centre is on the surface.

    On the surface means within `CENTRE_MARGIN` voxels of it. Only voxels at the
    edge of the inside region can lie there, so only these are tested.
    """
    shell = inside & ~ndi.binary_erosion(inside)
    cells = np.argwhere(shell)
    if not len(cells):
        return inside
    device_str = warp_device_name(device)
    mesh = _warp_mesh(vertices, faces, device_str)
    centres = grid_min + (cells + 0.5) * float(voxel_size)
    near = wp.zeros(len(cells), dtype=wp.uint8, device=device_str)
    wp.launch(_near_mesh_kernel, dim=len(cells),
              inputs=[mesh.id, wp.array(centres.astype(np.float32), dtype=wp.vec3, device=device_str),
                      CENTRE_MARGIN * float(voxel_size), near],
              device=device_str)
    wp.synchronize()
    on_surface = cells[near.numpy() != 0]
    result = inside.copy()
    result[tuple(on_surface.T)] = False
    return result


@dataclass(frozen=True)
class ColumnRemoval:
    """Maximum volume without the columns that the context occupies.

    Attributes
    ----------
    occupancy : ndarray of uint8, shape (R, R, R)
        Voxels that are left.
    removed_columns : ndarray of bool, shape (R, R)
        Columns of the maximum volume that were removed.
    voxels_removed : int
        Number of voxels that were removed.
    """
    occupancy: np.ndarray
    removed_columns: np.ndarray
    voxels_removed: int


def remove_context_columns(occupancy: np.ndarray, inside: np.ndarray) -> ColumnRemoval:
    """Remove the columns of the maximum volume in which the context stands.

    A column is removed over its full height, even if the context fills only one
    voxel of it. Nothing is therefore built on top of an existing building or
    below the crown of a tree.

    Parameters
    ----------
    occupancy : ndarray, shape (R, R, R)
        Voxels of the maximum volume.
    inside : ndarray of bool, shape (R, R, R)
        Voxels of the context, from `context_occupancy`.

    Returns
    -------
    ColumnRemoval
        What is left, and what was removed.
    """
    occupied = np.asarray(occupancy) != 0
    removed_columns = np.asarray(inside, dtype=bool).any(axis=2) & occupied.any(axis=2)
    reduced = occupied.copy()
    reduced[removed_columns, :] = False
    voxels_removed = int(occupied.sum() - reduced.sum())
    return ColumnRemoval(occupancy=reduced.astype(np.uint8), removed_columns=removed_columns,
                         voxels_removed=voxels_removed)


def ground_heights(vertices: np.ndarray, faces: np.ndarray, grid_origin: np.ndarray, voxel_size: float,
                   resolution: int, device) -> np.ndarray:
    """Return the height of the terrain in each column of the grid.

    It is the height where the terrain meets the vertical line through the
    centre of the column. If it meets the line more than once, as at an
    overhang, the highest point counts.

    Parameters
    ----------
    vertices, faces : ndarray
        The terrain.
    grid_origin : ndarray, shape (3,)
        Lower corner of the grid.
    voxel_size : float
        Side of a voxel.
    resolution : int
        Number of voxels along each axis.
    device : torch.device
        Device for the calculation.

    Returns
    -------
    ndarray of float64, shape (R, R)
        Heights in the frame of the grid. NaN where there is no terrain.
    """
    require_dda_backend(device)
    device_str = warp_device_name(device)
    vertices = np.asarray(vertices, dtype=np.float64)
    mesh = _warp_mesh(vertices, faces, device_str)
    top, bottom = float(vertices[:, 2].max()), float(vertices[:, 2].min())
    start_z = top + float(voxel_size)
    heights = wp.zeros(resolution * resolution, dtype=wp.float32, device=device_str)
    wp.launch(_ground_height_kernel, dim=resolution * resolution,
              inputs=[mesh.id, wp.vec3(*(float(value) for value in grid_origin)), float(voxel_size),
                      int(resolution), start_z, start_z - bottom + float(voxel_size), heights],
              device=device_str)
    wp.synchronize()
    return heights.numpy().astype(np.float64).reshape(resolution, resolution)


def surface_below(vertices: np.ndarray, faces: np.ndarray, places: np.ndarray, device) -> tuple[np.ndarray, np.ndarray]:
    """Return the height of a surface at given places in plan.

    If the surface has several heights at a place, the highest one counts.

    Parameters
    ----------
    vertices, faces : ndarray
        The surface.
    places : ndarray, shape (P, 2)
        Places in plan, in the coordinates of `vertices`. P is here the number
        of places.
    device : torch.device
        Device for the calculation.

    Returns
    -------
    heights : ndarray of float64, shape (P,)
        Heights, or NaN where there is no surface.
    triangles : ndarray of int32, shape (P,)
        Index of the triangle at each place, or -1.
    """
    require_dda_backend(device)
    device_str = warp_device_name(device)
    vertices, places = np.asarray(vertices, dtype=np.float64), np.asarray(places, dtype=np.float64).reshape(-1, 2)
    top, bottom = float(vertices[:, 2].max()), float(vertices[:, 2].min())
    # Coordinates are measured from the middle of the places, because float32 is
    # too coarse for those of a model far from its origin.
    frame = np.array([*((places.min(axis=0) + places.max(axis=0)) / 2.0), bottom])
    mesh = _warp_mesh(vertices - frame, faces, device_str)
    start_z = top - bottom + 1.0
    starts = np.column_stack([places - frame[:2], np.full(len(places), start_z)]).astype(np.float32)
    heights = wp.zeros(len(places), dtype=wp.float32, device=device_str)
    triangles = wp.zeros(len(places), dtype=wp.int32, device=device_str)
    wp.launch(_surface_below_kernel, dim=len(places),
              inputs=[mesh.id, wp.array(starts, dtype=wp.vec3, device=device_str), start_z + 1.0, heights, triangles], device=device_str)
    wp.synchronize()
    return heights.numpy().astype(np.float64) + bottom, triangles.numpy()


def below_ground_cells(heights: np.ndarray, grid_origin: np.ndarray, voxel_size: float, resolution: int) -> np.ndarray:
    """Return the voxels with their centre below the ground.

    Parameters
    ----------
    heights : ndarray, shape (R, R)
        Result of `ground_heights`. A column with NaN has no voxel below the
        ground.
    grid_origin : ndarray, shape (3,)
        Lower corner of the grid.
    voxel_size : float
        Side of a voxel.
    resolution : int
        Number of voxels along each axis.

    Returns
    -------
    ndarray of bool, shape (R, R, R)
        True if the centre is more than `CENTRE_MARGIN` voxels below the ground.
    """
    centres_z = float(grid_origin[2]) + (np.arange(resolution) + 0.5) * float(voxel_size)
    with np.errstate(invalid="ignore"):
        return centres_z[None, None, :] < np.asarray(heights, dtype=np.float64)[:, :, None] - CENTRE_MARGIN * float(voxel_size)


def remove_below_ground(occupancy: np.ndarray, heights: np.ndarray, grid_origin: np.ndarray,
                        voxel_size: float) -> tuple[np.ndarray, int]:
    """Remove the voxels of the maximum volume that are below the ground.

    The rest of each column stays, so it can be built on above the ground.

    Parameters
    ----------
    occupancy : ndarray, shape (R, R, R)
        Voxels of the maximum volume.
    heights, grid_origin, voxel_size
        As in `below_ground_cells`.

    Returns
    -------
    occupancy : ndarray of uint8, shape (R, R, R)
        Voxels that are left.
    voxels_removed : int
        Number of voxels that were removed.
    """
    occupied = np.asarray(occupancy) != 0
    below = below_ground_cells(heights, grid_origin, voxel_size, occupied.shape[2])
    reduced = occupied & ~below
    return reduced.astype(np.uint8), int(occupied.sum() - reduced.sum())


@dataclass
class BlockingMesh:
    """Mesh that blocks rays, in the form that Warp needs.

    Attributes
    ----------
    mesh : wp.Mesh
        The triangles with their search tree.
    device : str
        Device that holds the mesh, as Warp names it.
    triangle_count : int
        Number of triangles.
    """
    mesh: "wp.Mesh"
    device: str
    triangle_count: int


def build_blocking_mesh(meshes: list[trimesh.Trimesh], device) -> BlockingMesh | None:
    """Join meshes into one that blocks rays.

    Parameters
    ----------
    meshes : list of trimesh.Trimesh
        For example context and terrain, in the frame of the grid. None and
        empty meshes are ignored.
    device : torch.device
        Device for the rays.

    Returns
    -------
    BlockingMesh or None
        None if no mesh is left.
    """
    meshes = [mesh for mesh in meshes if mesh is not None and len(mesh.faces)]
    if not meshes:
        return None
    require_dda_backend(device)
    device_str = warp_device_name(device)
    combined = meshes[0] if len(meshes) == 1 else trimesh.util.concatenate(meshes)
    # "sah" (surface area heuristic) gives a tree that is faster to trace for
    # large meshes such as a terrain.
    mesh = _warp_mesh(combined.vertices, combined.faces, device_str, bvh_constructor="sah")
    return BlockingMesh(mesh=mesh, device=device_str, triangle_count=int(len(combined.faces)))


@dataclass(frozen=True)
class RayDrop:
    """Number and weight of the rays that are blocked before scoring.

    Only rays in front of their test surface are counted. Each blocked ray is
    counted once. The weight of a ray depends on the mode. It can be the solar
    energy from its direction, for example. Without weights, each ray counts as
    1.

    Attributes
    ----------
    rays_total, weight_total : int, float
        All rays.
    rays_dropped, weight_dropped : int, float
        Rays that the context or the terrain blocks, without those behind far
        obstacles. This includes rays that come down on land before a view
        region that begins at a distance, such as the sea behind a coast.
    test_points_fully_blocked : int
        Test points that had rays and lost all of them.
    rays_behind_obstacles, weight_behind_obstacles : int, float
        Rays that a far obstacle blocks, even if the context blocks them too.
    rays_blocked_by_targets, weight_blocked_by_targets : int, float
        Rays to a view target that only a target blocks, for example the front
        of a monument for a ray to its back.
    """
    rays_total: int
    rays_dropped: int
    weight_total: float
    weight_dropped: float
    test_points_fully_blocked: int
    rays_behind_obstacles: int = 0
    weight_behind_obstacles: float = 0.0
    rays_blocked_by_targets: int = 0
    weight_blocked_by_targets: float = 0.0

    @property
    def weight_dropped_share(self) -> float:
        """Return `weight_dropped` as a share of `weight_total`."""
        return self.weight_dropped / self.weight_total if self.weight_total > 0 else 0.0

    @property
    def weight_behind_obstacles_share(self) -> float:
        """Return the share of the weight behind far obstacles."""
        return self.weight_behind_obstacles / self.weight_total if self.weight_total > 0 else 0.0

    @property
    def weight_blocked_by_targets_share(self) -> float:
        """Return the share of the weight blocked only by targets."""
        return self.weight_blocked_by_targets / self.weight_total if self.weight_total > 0 else 0.0


def drop_blocked_rays(blocking: "BlockingMesh | None", origins: torch.Tensor, directions: torch.Tensor,
                      point_ids: torch.Tensor, surface_normals: torch.Tensor, max_t: float,
                      ray_weights: "torch.Tensor | None" = None,
                      obstacles: "ObstacleTable | None" = None) -> tuple[torch.Tensor, RayDrop]:
    """Find the rays that context, terrain and far obstacles leave open.

    At least one of `blocking` and `obstacles` must be given.

    Parameters
    ----------
    blocking : BlockingMesh or None
        Context and terrain.
    origins, directions, point_ids, surface_normals, max_t
        Rays and test points, as in `mesh_blocks_rays`.
    ray_weights : (R,) tensor, optional
        Weight of each ray. By default each ray counts as 1.
    obstacles : ObstacleTable, optional
        Far obstacles. Rays behind them are not tested against the mesh.

    Returns
    -------
    keep : (R,) bool tensor
        True for the rays that are open.
    drop : RayDrop
        Number and weight of the blocked rays.

    Raises
    ------
    ValueError
        If both `blocking` and `obstacles` are None.
    """
    from .ray_tracing import mesh_blocks_rays
    if blocking is None and obstacles is None:
        raise ValueError("drop_blocked_rays needs a blocking mesh or obstacles")
    num_rays = int(origins.shape[0])
    behind = torch.zeros(num_rays, dtype=torch.bool, device=origins.device)
    if obstacles is not None:
        behind = behind_obstacles(obstacles, directions).to(origins.device)
    blocked = torch.zeros(num_rays, dtype=torch.bool, device=origins.device)
    if blocking is not None:
        if obstacles is None:
            blocked = mesh_blocks_rays(blocking, origins, directions, point_ids, surface_normals, max_t)
        else:
            left = torch.nonzero(~behind).squeeze(1)
            blocked[left] = mesh_blocks_rays(blocking, origins[left], directions[left], point_ids[left],
                                             surface_normals, max_t)
    lost = behind | blocked
    weights = (torch.ones(num_rays, dtype=torch.float64, device=origins.device) if ray_weights is None
               else ray_weights.to(torch.float64))
    ids = point_ids.long()
    num_points = int(surface_normals.shape[0])
    rays_of_point = torch.bincount(ids, minlength=num_points)
    lost_of_point = torch.bincount(ids[lost], minlength=num_points)
    fully_blocked = int(((rays_of_point > 0) & (lost_of_point == rays_of_point)).sum())
    drop = RayDrop(rays_total=num_rays, rays_dropped=int(blocked.sum()),
                   weight_total=float(weights.sum()), weight_dropped=float(weights[blocked].sum()),
                   test_points_fully_blocked=fully_blocked,
                   rays_behind_obstacles=int(behind.sum()), weight_behind_obstacles=float(weights[behind].sum()))
    return ~lost, drop


def drop_blocked_sky_sub_rays(blocking: BlockingMesh, origins: torch.Tensor, patch_ids: torch.Tensor,
                              point_ids: torch.Tensor, surface_normals: torch.Tensor, sub_rays, patch_weights,
                              max_t: float, point_weights: "torch.Tensor | None" = None, incidence: bool = False,
                              ground=None) -> tuple[torch.Tensor, RayDrop]:
    """Find the sub-rays to the sky that the context and terrain block.

    Parameters
    ----------
    blocking : BlockingMesh
        Context and terrain.
    origins, patch_ids, point_ids, surface_normals, sub_rays, patch_weights,
    max_t
        As in `mesh_blocks_sky_sub_rays`.
    point_weights, incidence, ground
        As in `mesh_blocks_sky_sub_rays`.

    Returns
    -------
    skip : uint8 tensor
        One value per sub-ray. It is not 0 if the sub-ray is blocked or lies
        behind the test surface.
    drop : RayDrop
        Number and weight of the blocked sub-rays.
    """
    from .ray_tracing import mesh_blocks_sky_sub_rays
    b = mesh_blocks_sky_sub_rays(blocking, origins, patch_ids, point_ids, surface_normals, sub_rays,
                                 patch_weights, max_t, point_weights=point_weights, incidence=incidence,
                                 ground=ground)
    return b.status, sub_ray_drop(b.rays_of_point, b.blocked_of_point, b.weight_of_point, b.blocked_weight_of_point,
                                  b.obstacle_of_point, b.obstacle_weight_of_point)


def sub_ray_drop(rays_of_point: torch.Tensor, blocked_of_point: torch.Tensor, weight_of_point: torch.Tensor,
                 blocked_weight_of_point: torch.Tensor, obstacle_of_point: "torch.Tensor | None" = None,
                 obstacle_weight_of_point: "torch.Tensor | None" = None) -> RayDrop:
    """Return the `RayDrop` of all test points, from sums per test point.

    If the rays are traced in several parts, add the sums of all parts first. A
    test point is fully blocked only if it loses its rays in every part.

    Parameters
    ----------
    rays_of_point, weight_of_point : (P,) tensors
        Number and weight of the sub-rays in front of each test surface.
    blocked_of_point, blocked_weight_of_point : (P,) tensors
        Number and weight of all blocked sub-rays, including those behind far
        obstacles.
    obstacle_of_point, obstacle_weight_of_point : (P,) tensors, optional
        Number and weight of the sub-rays behind far obstacles.

    Returns
    -------
    RayDrop
        Totals over all test points.
    """
    fully_blocked = int(((rays_of_point > 0) & (blocked_of_point == rays_of_point)).sum())
    rays_blocked = int(blocked_of_point.sum())
    weight_blocked = float(blocked_weight_of_point.sum())
    rays_behind, weight_behind = 0, 0.0
    if obstacle_of_point is not None:
        rays_behind = int(obstacle_of_point.sum())
        weight_behind = float(obstacle_weight_of_point.sum())
    rays_dropped = rays_blocked - rays_behind
    # The two sums are added up in a different order on a GPU. Rounding can
    # therefore make their difference slightly negative.
    weight_dropped = 0.0 if rays_dropped == 0 else max(0.0, weight_blocked - weight_behind)
    return RayDrop(rays_total=int(rays_of_point.sum()), rays_dropped=rays_dropped,
                   weight_total=float(weight_of_point.sum()), weight_dropped=weight_dropped,
                   test_points_fully_blocked=fully_blocked,
                   rays_behind_obstacles=rays_behind, weight_behind_obstacles=weight_behind)


def subtract_columns(polygons: list[Polygon], removed_columns: np.ndarray, grid_origin_world: np.ndarray,
                     voxel_size: float) -> list[Polygon]:
    """Remove the squares of columns from the footprint.

    Massing builds only inside the footprint. Without this step, plates could
    stand in columns that the context occupies.

    Parameters
    ----------
    polygons : list of Polygon
        Footprint in world coordinates.
    removed_columns : ndarray of bool, shape (R, R)
        Columns to remove, from `remove_context_columns`.
    grid_origin_world : ndarray
        Origin of the grid in world coordinates.
    voxel_size : float
        Side of a voxel.

    Returns
    -------
    list of Polygon
        What is left of the footprint.
    """
    cells = np.argwhere(np.asarray(removed_columns, dtype=bool))
    if not len(cells) or not polygons:
        return list(polygons)
    x0, y0 = float(grid_origin_world[0]), float(grid_origin_world[1])
    size = float(voxel_size)
    squares = shapely.union_all([box(x0 + i * size, y0 + j * size, x0 + (i + 1) * size, y0 + (j + 1) * size)
                                 for i, j in cells])
    left = []
    for polygon in polygons:
        rest = polygon.difference(squares)
        left.extend(part for part in getattr(rest, "geoms", [rest])
                    if isinstance(part, Polygon) and not part.is_empty and part.area > 0)
    return left
