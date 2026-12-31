"""
UrbanSolarCarver: context and terrain on the maximum volume's lattice

Context (existing buildings, large trees) and terrain are optional meshes that
stay whatever is built on the site. Preprocessing uses them in two ways:

- the voxels: context removes every voxel column of the maximum volume it
  overlaps (a voxel overlaps when its centre lies inside the context), and
  terrain removes the voxels whose centre lies below the ground;
- the rays: a ray from a test point that hits context or terrain is dropped
  before scoring (the blocking mesh, below).

Band obstacles (sky_obstacles.py) drop rays by direction alone, before the
mesh test: :func:`drop_blocked_rays` and the sub-ray test take their table,
and the RayDrop counts what they took apart from what the context and
terrain took of the rest.

All coordinates are in the run's local frame (the one the max volume was
voxelized in).

Public API
----------
context_occupancy(vertices, faces, grid_origin, voxel_size, resolution, device)
    Cells of the grid whose centre lies inside the context.
remove_context_columns(occupancy, inside) -> ColumnRemoval
    The column rule.
ground_heights(vertices, faces, grid_origin, voxel_size, resolution, device)
    Ground height per column where the terrain crosses its centre line.
surface_below(vertices, faces, places, device)
    The height and the triangle of the terrain at any plan position.
remove_below_ground(occupancy, heights, grid_origin, voxel_size)
    Clear the voxels whose centre lies below the ground.
below_ground_cells(heights, grid_origin, voxel_size, resolution)
    The cells whose centre lies below the ground.
build_blocking_mesh(meshes, device) -> BlockingMesh | None
    One Warp BVH of the context and terrain, for
    :func:`ray_tracing.mesh_blocks_rays`.
drop_blocked_rays(blocking, origins, directions, point_ids, surface_normals, max_t, ray_weights, obstacles)
    The rays to keep and what the drop removed (RayDrop).
drop_blocked_sky_sub_rays(blocking, origins, patch_ids, point_ids, surface_normals, sub_rays, ...)
    The same for the jittered sky sub-rays: a skip mask per sub-ray and the RayDrop.
sub_ray_drop(rays_of_point, blocked_of_point, weight_of_point, blocked_weight_of_point, ...) -> RayDrop
    The RayDrop of sky sub-rays from their sums per test point, over one or more parts.
subtract_columns(polygons, removed_columns, grid_origin_world, voxel_size)
    The max volume's footprint without the removed columns, for massing.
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
    """A Warp BVH mesh of the triangles (float32 points, int32 indices)."""
    arrays = dict(
        points=wp.array(np.ascontiguousarray(vertices, dtype=np.float32), dtype=wp.vec3, device=device_str),
        indices=wp.array(np.ascontiguousarray(faces, dtype=np.int32).ravel(), dtype=wp.int32, device=device_str),
    )
    if bvh_constructor is not None:
        try:
            return wp.Mesh(**arrays, bvh_constructor=bvh_constructor)
        except TypeError:   # a Warp without the option
            pass
    return wp.Mesh(**arrays)


# How far (in voxels) a voxel centre must lie inside the context, or below the ground, to count: a face through voxel
# centres (whole-metre models on a whole-metre lattice, a party wall, flat ground) then takes no voxel by rounding.
CENTRE_MARGIN = 1e-3


def _bodies_meeting_grid(vertices: np.ndarray, faces: np.ndarray, grid_min: np.ndarray, grid_max: np.ndarray) -> np.ndarray:
    """The vertices (merged) and the faces of the connected bodies of the mesh whose bounds meet the grid's box.

    Only the context inside the grid matters for the voxels. A closed body
    outside the grid cannot change the parity inside it, but an open one, or
    many bodies along a grid line (each parity ray follows at most 256
    crossings), would.
    """
    mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
    mesh.merge_vertices()
    labels = trimesh.graph.connected_component_labels(mesh.face_adjacency, node_count=len(mesh.faces))
    corners = mesh.vertices[mesh.faces]                 # (F, 3, 3)
    count = int(labels.max()) + 1 if len(labels) else 0
    body_min = np.full((count, 3), np.inf)
    body_max = np.full((count, 3), -np.inf)
    np.minimum.at(body_min, labels, corners.min(axis=1))
    np.maximum.at(body_max, labels, corners.max(axis=1))
    meets = ((body_max >= grid_min) & (body_min <= grid_max)).all(axis=1)
    return mesh.vertices, mesh.faces[meets[labels]]


def context_occupancy(vertices: np.ndarray, faces: np.ndarray, grid_origin: np.ndarray, voxel_size: float,
                      resolution: int, device) -> np.ndarray:
    """The (R, R, R) bool cells of the grid whose centre lies inside the context mesh.

    The parity voxelizer runs with the centre-inside rule only (no surface
    through the voxel, and a centre on a face is outside), so a context face
    shared with the max volume (a party wall) takes no voxel of the site.
    Only the context's bodies whose bounds meet the grid are voxelized, and
    their rays start and end at those bodies' bounds, so a context far larger
    than the grid is classified correctly inside it whatever lies far away.
    An open body meeting the grid gives an incomplete or excessive result
    there (the caller warns).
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
    """*inside* without the cells whose centre lies within CENTRE_MARGIN voxels of the mesh surface.

    A centre on a face is outside: the parity rays that run in the face's
    plane (a party wall on voxel centres) decide it by rounding otherwise.
    Only the cells on the boundary of the inside region can lie on the
    surface, so only those are queried.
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
    """The max volume's occupancy after the column rule."""
    occupancy: np.ndarray        # uint8 (R, R, R)
    removed_columns: np.ndarray  # bool (R, R): columns that lost all their voxels to context
    voxels_removed: int


def remove_context_columns(occupancy: np.ndarray, inside: np.ndarray) -> ColumnRemoval:
    """Remove every column (i, j) of the max volume that holds a context cell anywhere in the grid, over its full height.

    Nothing is built above, below or beside kept context within its columns:
    not on top of a kept building, nor under a tree crown.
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
    """The (R, R) float64 ground height (local z) of each grid column, NaN where the terrain does not cross it.

    The height is where the terrain crosses the column's vertical centre line,
    the highest crossing if there are several (an overhang). One downward ray
    per column from above the terrain's top; an open sheet works.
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
    """The float64 height of the surface at each plan position of *places* ((P, 2)) and the triangle there: the highest one if
    there are several.  NaN and -1 where the surface does not lie.  The rays are traced from the middle of *places*, so float32
    keeps its precision in survey coordinates."""
    require_dda_backend(device)
    device_str = warp_device_name(device)
    vertices, places = np.asarray(vertices, dtype=np.float64), np.asarray(places, dtype=np.float64).reshape(-1, 2)
    top, bottom = float(vertices[:, 2].max()), float(vertices[:, 2].min())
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
    """The (R, R, R) bool cells whose centre z lies below their column's ground height (none in NaN columns).

    A centre within CENTRE_MARGIN voxels of the ground counts as above it.
    """
    centres_z = float(grid_origin[2]) + (np.arange(resolution) + 0.5) * float(voxel_size)
    with np.errstate(invalid="ignore"):
        return centres_z[None, None, :] < np.asarray(heights, dtype=np.float64)[:, :, None] - CENTRE_MARGIN * float(voxel_size)


def remove_below_ground(occupancy: np.ndarray, heights: np.ndarray, grid_origin: np.ndarray,
                        voxel_size: float) -> tuple[np.ndarray, int]:
    """Clear the voxels whose centre z lies below their column's ground height (NaN columns keep all theirs).

    A centre within CENTRE_MARGIN voxels of the ground (the height is read in
    float32) counts as above it.

    Returns the new uint8 occupancy and the number of voxels removed. The
    column rule does not apply: the column stays buildable above the ground.
    """
    occupied = np.asarray(occupancy) != 0
    below = below_ground_cells(heights, grid_origin, voxel_size, occupied.shape[2])
    reduced = occupied & ~below
    return reduced.astype(np.uint8), int(occupied.sum() - reduced.sum())


@dataclass
class BlockingMesh:
    """The context and terrain as one Warp BVH, in the run's local frame."""
    mesh: "wp.Mesh"
    device: str
    triangle_count: int


def build_blocking_mesh(meshes: list[trimesh.Trimesh], device) -> BlockingMesh | None:
    """One BVH of *meshes* (already in the local frame) for the ray test; None when there are none.

    A surface-area-heuristic BVH is used where the Warp version offers it
    (faster to trace for large meshes such as terrain).
    """
    meshes = [mesh for mesh in meshes if mesh is not None and len(mesh.faces)]
    if not meshes:
        return None
    require_dda_backend(device)
    device_str = warp_device_name(device)
    combined = meshes[0] if len(meshes) == 1 else trimesh.util.concatenate(meshes)
    mesh = _warp_mesh(combined.vertices, combined.faces, device_str, bvh_constructor="sah")
    return BlockingMesh(mesh=mesh, device=device_str, triangle_count=int(len(combined.faces)))


@dataclass(frozen=True)
class RayDrop:
    """What the band obstacles, the context and the terrain removed of the rays, before scoring.

    The totals count every ray the test surfaces face. The obstacles take
    their rays first; *rays_dropped* and *weight_dropped* count only what the
    context, the terrain and the ground rule of the view regions blocked of
    the rays the obstacles left. A test point is fully blocked when it had
    rays and lost every one of them to either.

    For the target rays of a view criterion (no obstacles), *rays_dropped*
    and *weight_dropped* count what the context and terrain blocked, and
    *rays_blocked_by_targets* and *weight_blocked_by_targets* what the
    criterion's own targets blocked of the rest (a target hiding its own
    back); a test point is fully blocked when it lost every ray to either.
    """
    rays_total: int
    rays_dropped: int
    weight_total: float              # in the mode's weight unit (one per ray for time-based)
    weight_dropped: float
    test_points_fully_blocked: int   # test points that had rays and lost all of them
    rays_behind_obstacles: int = 0
    weight_behind_obstacles: float = 0.0
    rays_blocked_by_targets: int = 0
    weight_blocked_by_targets: float = 0.0

    @property
    def weight_dropped_share(self) -> float:
        return self.weight_dropped / self.weight_total if self.weight_total > 0 else 0.0

    @property
    def weight_behind_obstacles_share(self) -> float:
        return self.weight_behind_obstacles / self.weight_total if self.weight_total > 0 else 0.0

    @property
    def weight_blocked_by_targets_share(self) -> float:
        return self.weight_blocked_by_targets / self.weight_total if self.weight_total > 0 else 0.0


def drop_blocked_rays(blocking: "BlockingMesh | None", origins: torch.Tensor, directions: torch.Tensor,
                      point_ids: torch.Tensor, surface_normals: torch.Tensor, max_t: float,
                      ray_weights: "torch.Tensor | None" = None,
                      obstacles: "ObstacleTable | None" = None) -> tuple[torch.Tensor, RayDrop]:
    """The (R,) bool mask of rays to keep, and the RayDrop.

    A ray whose direction lies behind one of *obstacles* is dropped first;
    the blocking mesh then tests only the rays the obstacles left, and drops
    those that hit it. At least one of *blocking* and *obstacles* is given.
    *ray_weights* (R,) is each ray's weight; None counts each ray as 1.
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
    """:func:`drop_blocked_rays` for sky sub-rays: the uint8 skip mask (one entry per sub-ray) and the RayDrop.

    A sub-ray is skipped when the mesh blocks it or the surface does not face
    it; the RayDrop counts only the sub-rays the surfaces face, each with
    its share of its patch weight (times its point's *point_weights*, and
    with *incidence* times cos θ to its point's normal).  *ground* goes to
    :func:`ray_tracing.mesh_blocks_sky_sub_rays`: a sub-ray that lands
    before its region starts is skipped and counted as blocked.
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
    """The RayDrop of sky sub-rays from their counts and weights per test point.

    *blocked_of_point* and *blocked_weight_of_point* hold every blocked
    sub-ray, those behind band obstacles included; *obstacle_of_point* and
    *obstacle_weight_of_point* hold the share of the obstacles, which the
    RayDrop counts apart (None: no obstacle). Sums over several parts of the
    rays give the RayDrop of them all: a test point is fully blocked when
    every sub-ray it faces in every part is blocked.
    """
    fully_blocked = int(((rays_of_point > 0) & (blocked_of_point == rays_of_point)).sum())
    rays_blocked = int(blocked_of_point.sum())
    weight_blocked = float(blocked_weight_of_point.sum())
    rays_behind, weight_behind = 0, 0.0
    if obstacle_of_point is not None:
        rays_behind = int(obstacle_of_point.sum())
        weight_behind = float(obstacle_weight_of_point.sum())
    rays_dropped = rays_blocked - rays_behind
    # The kernel adds an obstacle's sub-ray to both sums through separate atomics, in a different order on a GPU,
    # so the difference can fall a few ulp below zero; the context's weight is then 0.
    weight_dropped = 0.0 if rays_dropped == 0 else max(0.0, weight_blocked - weight_behind)
    return RayDrop(rays_total=int(rays_of_point.sum()), rays_dropped=rays_dropped,
                   weight_total=float(weight_of_point.sum()), weight_dropped=weight_dropped,
                   test_points_fully_blocked=fully_blocked,
                   rays_behind_obstacles=rays_behind, weight_behind_obstacles=weight_behind)


def subtract_columns(polygons: list[Polygon], removed_columns: np.ndarray, grid_origin_world: np.ndarray,
                     voxel_size: float) -> list[Polygon]:
    """The footprint *polygons* (world xy) minus the plan squares of the removed columns.

    Massing builds plates inside the footprint, so they never stand in a
    column that context took. Returns the polygons of what is left.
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
