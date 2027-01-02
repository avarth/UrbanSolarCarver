"""Start NVIDIA Warp and define the functions that it compiles.

Warp compiles marked Python functions for the graphics card (CUDA) or the
processor (CPU). A kernel is a compiled function that many threads run at once.
Each thread does the work for one item, such as one ray or one test point. One
such run is called a launch. Most kernels here follow rays through a voxel grid
or a triangle mesh.

All of them are in this module, because Warp compiles the kernels of a module
together. `warmup_kernels` can therefore prepare them in one step. They exist
only if Warp could start (`_warp_available`).

Contents
--------
- Availability: `dda_backend_available`, `require_dda_backend` and
  `warmup_kernels`.
- Rays through the voxel grid: `_ray_start` gives the ray of a thread.
  `_dda_init` and `_dda_step` move it from voxel to voxel, and `_voxel_counts`
  says whether a voxel can block it. Seven kernels follow rays in this way. Only
  `_skin_follows_mass_behind_kernel` does not ask `_voxel_counts`.
- Sky: `_sky_sub_ray_direction` samples a sky patch, and `_behind_obstacle`
  looks up far obstacles that are given as directions.
- From a mesh to the grid: `_parity_voxelize_kernel` and
  `_ground_height_kernel`.
- Points and a mesh: `_surface_below_kernel`, `_near_mesh_kernel` and
  `points_inside_mesh_kernel`.
- Rays against a mesh: `_mesh_any_hit_kernel`, `_mesh_any_hit_sky_kernel` and
  `mesh_visible_weight_kernel`.

Conventions
-----------
Lengths are in metres and +Z points up. Directions and normals are unit vectors,
so the parameter t of a point o + t * d is its distance from o. A normal can
also be zero, for a person who looks in every direction. The grid is a cube with
`resolution` voxels per axis:

    cell_size = edge of the cube / resolution
    voxel index = floor((point - grid origin) / cell_size)
    flat index = x * resolution**2 + y * resolution + z

These names mean the same in every function:

- `o`, `d`, `n`: origin and direction of a ray, and normal of the test surface.
- `grid_origin`, `cell_size`, `resolution`: lower corner of the grid, voxel size
  and voxels per axis.
- `mesh_id`: number under which Warp knows a triangle mesh.
- `max_t`: length of a ray.
- `origin_offset`: distance from the test point to the start of its rays, along
  the normal. Only for rays against a mesh. With `min_hit`, it keeps a test
  surface that lies on a face of the context from being blocked by that face.
- `min_hit`: crossings closer than this to the start of a ray are ignored.

Shapes are given with P for test points, R for rays, V for sky patches and N for
other lists. In the view mode, V stands for the view cells, or for the samples
on the view targets. Flags are 0 or 1. An array that is switched off by its flag
can be a placeholder with one element. All coordinates of a launch are in the
same frame, usually a local one, because float32 is too coarse for survey
coordinates.

Threads that change the same array element use `wp.atomic_add` or
`wp.atomic_max`. This is safe on
CUDA, and within one launch on the CPU, where the threads run one after another.
It is not safe if several launches run on the CPU at the same time. Each of
them needs its own output array.

Background
----------
The Background of carving.py explains the terms of the project, such as maximum
volume, context, sky patch, sub-ray and view cell. The maximum volume is stored
as the occupied voxels of a grid. A test surface is here a flat surface whose
sun, sky or view is protected or only measured, such as a facade. A test point
is a point on it from which rays are traced.

The skin is the layer of voxels that the plane of a test surface cuts. If the
surface is a facade of the maximum volume, these are the outer voxels of its own
building. They would block every ray that starts there. A skin voxel therefore
blocks no ray if there is solid mass behind it. An occupied skin voxel with no
mass behind it belongs to something else than the building of the test surface.
It blocks rays, like an occupied voxel that lies completely in front of the
plane.

References
----------
Amanatides, J. and Woo, A. (1987). A Fast Voxel Traversal Algorithm for Ray
Tracing. Eurographics '87, pp. 3-10. doi:10.2312/egtp.19871000
"""

import logging
import os
from typing import Any

from ..errors import WarpBackendUnavailableError
from ..compute_device import resolve_compute_device, warp_device_name
from ..hash_constants import LOWBIAS32_M1, LOWBIAS32_M2, SUB_RAY_SEED
from .sky_obstacles import CELL_DEG, COLUMNS, ROWS

log = logging.getLogger(__name__)


_warp_available = False
# The text for the error of `require_dda_backend`. None if Warp started.
_warp_unavailable_reason: "str | None" = None
_warp_cpu_ok_cache: "bool | None" = None
try:
    import warp as wp
    if os.environ.get("URBANSOLARCARVER_QUIET"):  # Set by `usc --quiet`.
        wp.config.quiet = True  # For Warp versions without `log_level`.
        wp.config.log_level = logging.WARNING
    wp.init()
    _warp_available = True
except ImportError as _warp_err:
    _warp_unavailable_reason = f"Warp is not installed ({_warp_err})"
    log.warning("%s; ray tracing will not run", _warp_unavailable_reason)
except Exception as _warp_err:
    # Warp is installed, but the driver, CUDA or its compiler has a problem.
    _warp_unavailable_reason = f"Warp failed to initialise ({_warp_err})"
    log.warning("%s; ray tracing will not run", _warp_unavailable_reason)


def _warp_cpu_ok() -> bool:
    """Return whether Warp can run kernels on the CPU."""
    global _warp_cpu_ok_cache
    if _warp_cpu_ok_cache is None:
        try:
            _warp_cpu_ok_cache = bool(_warp_available and wp.is_cpu_available())
        except Exception:
            _warp_cpu_ok_cache = False
    return _warp_cpu_ok_cache


def warmup_kernels(device=None) -> bool:
    """Compile the kernels of this module now instead of at their first use.

    Warp stores the compiled kernels on disk, so they are compiled once per
    machine, device and version of the code. This can take half a minute.

    Parameters
    ----------
    device : torch.device, str or None
        None means CUDA if it is available, and the CPU otherwise.

    Returns
    -------
    bool
        True if the kernels are ready. False if Warp cannot run on the device,
        the device does not exist or the compilation failed. The last two are
        logged.
    """
    if not _warp_available:
        return False
    try:
        device = resolve_compute_device(device)
        if not dda_backend_available(device):
            return False
        import sys
        wp.load_module(module=sys.modules[__name__], device=warp_device_name(device))
        return True
    except Exception as exc:
        # Warp keeps the error of a failed compilation and does not try again.
        log.warning("The Warp kernels are not ready: %s. If the compilation failed, ray tracing on this "
                    "device fails until the program is restarted.", exc)
        return False


def dda_backend_available(device) -> bool:
    """Return whether Warp can run kernels on a device.

    Parameters
    ----------
    device : torch.device
        For a CUDA device, only the start of Warp is checked.
    """
    if not _warp_available:
        return False
    return device.type == "cuda" or _warp_cpu_ok()


def require_dda_backend(device) -> None:
    """Raise an error if Warp cannot run kernels on a device.

    Parameters
    ----------
    device : torch.device
        The device to check.

    Raises
    ------
    WarpBackendUnavailableError
        If Warp cannot run there. There is no other ray tracer to use instead.
        The message gives the cause and the repair.
    """
    if dda_backend_available(device):
        return
    reason = _warp_unavailable_reason or "Warp's CPU backend cannot compile kernels on this machine"
    raise WarpBackendUnavailableError(
        f"Ray tracing needs NVIDIA Warp, which cannot run on device {str(device)!r}: {reason}. "
        f"Repair the environment with `python install/setup_env.py` (or reinstall warp-lang)."
    )

if _warp_available:
    @wp.struct
    class _DDAState:
        """Position of a ray in the voxel grid.

        Attributes
        ----------
        active : int
            1 while the ray is in the grid and has not reached its end.
        vx, vy, vz : int
            Index of the current voxel.
        step_x, step_y, step_z : int
            Change of the index at a step, 1 or -1.
        t_max_x, t_max_y, t_max_z : float
            Distance from the origin of the ray to the next voxel face
            perpendicular to the axis, in metres.
        t_delta_x, t_delta_y, t_delta_z : float
            Distance along the ray between two such faces, in metres.
        """
        active: int
        vx: int
        vy: int
        vz: int
        step_x: int
        step_y: int
        step_z: int
        t_max_x: float
        t_max_y: float
        t_max_z: float
        t_delta_x: float
        t_delta_y: float
        t_delta_z: float

    @wp.func
    def _dda_init(
        o: wp.vec3,
        d: wp.vec3,
        grid_origin: wp.vec3,
        cell_size: float,
        resolution: int,
        max_t: float,
    ) -> _DDAState:
        """Find the voxel in which a ray enters the grid.

        The ray is cut to the part inside the cube with the slab method. Then
        the traversal of Amanatides and Woo (1987) is prepared.

        Returns
        -------
        _DDAState
            `active` is 0 if the ray does not meet the grid within its length.

        Notes
        -----
        The cube is the common part of three slabs, each between two parallel
        planes. On each axis, the ray passes the planes `lo` and `hi` at:

            t1 = (lo - o) / d
            t2 = (hi - o) / d

        The smaller of the two is the entry into the slab, and the larger is the
        exit. The ray is in the cube from the largest of the three entries
        (`t_near`) to the smallest of the three exits (`t_far`). `t_near` is at
        least 0, and `t_far` at most the length of the ray.
        """
        s = _DDAState()
        s.active = 0

        # If the origin is inside the grid, the ray starts there.
        t_near = 0.0
        t_far = max_t
        for axis in range(3):
            o_a = o[axis]
            d_a = d[axis]
            lo = grid_origin[axis]
            hi = lo + float(resolution) * cell_size
            # The ray is parallel to these two planes. It misses the grid unless
            # it starts between them.
            if wp.abs(d_a) < 1.0e-12:
                if o_a < lo or o_a >= hi:
                    return s
            else:
                inv_d = 1.0 / d_a
                t1 = (lo - o_a) * inv_d
                t2 = (hi - o_a) * inv_d
                if t1 > t2:
                    tmp = t1
                    t1 = t2
                    t2 = tmp
                if t1 > t_near:
                    t_near = t1
                if t2 < t_far:
                    t_far = t2
                if t_near > t_far:
                    return s
        if t_near < 0.0:
            t_near = 0.0

        inv_cell = 1.0 / cell_size
        entry = wp.vec3(
            o[0] + d[0] * t_near,
            o[1] + d[1] * t_near,
            o[2] + d[2] * t_near,
        )
        vx = int(wp.floor((entry[0] - grid_origin[0]) * inv_cell))
        vy = int(wp.floor((entry[1] - grid_origin[1]) * inv_cell))
        vz = int(wp.floor((entry[2] - grid_origin[2]) * inv_cell))

        # A ray that enters exactly on an upper face, or a rounding error, can
        # give an index outside the grid.
        if vx >= resolution:
            vx = resolution - 1
        if vy >= resolution:
            vy = resolution - 1
        if vz >= resolution:
            vz = resolution - 1
        if vx < 0:
            vx = 0
        if vy < 0:
            vy = 0
        if vz < 0:
            vz = 0
        s.vx = vx
        s.vy = vy
        s.vz = vz

        s.step_x = 1
        s.step_y = 1
        s.step_z = 1
        if d[0] < 0.0:
            s.step_x = -1
        if d[1] < 0.0:
            s.step_y = -1
        if d[2] < 0.0:
            s.step_z = -1

        # A component of the direction with an absolute value up to EPS counts
        # as zero. The ray then reaches no voxel face perpendicular to that
        # axis, and 1e30 stands for an infinite distance.
        EPS = 1.0e-20

        abs_dx = wp.abs(d[0])
        abs_dy = wp.abs(d[1])
        abs_dz = wp.abs(d[2])

        if abs_dx > EPS:
            if s.step_x > 0:
                s.t_max_x = (grid_origin[0] + float(vx + 1) * cell_size - o[0]) / d[0]
            else:
                s.t_max_x = (grid_origin[0] + float(vx) * cell_size - o[0]) / d[0]
            s.t_delta_x = cell_size / abs_dx
        else:
            s.t_max_x = 1.0e30
            s.t_delta_x = 1.0e30

        if abs_dy > EPS:
            if s.step_y > 0:
                s.t_max_y = (grid_origin[1] + float(vy + 1) * cell_size - o[1]) / d[1]
            else:
                s.t_max_y = (grid_origin[1] + float(vy) * cell_size - o[1]) / d[1]
            s.t_delta_y = cell_size / abs_dy
        else:
            s.t_max_y = 1.0e30
            s.t_delta_y = 1.0e30

        if abs_dz > EPS:
            if s.step_z > 0:
                s.t_max_z = (grid_origin[2] + float(vz + 1) * cell_size - o[2]) / d[2]
            else:
                s.t_max_z = (grid_origin[2] + float(vz) * cell_size - o[2]) / d[2]
            s.t_delta_z = cell_size / abs_dz
        else:
            s.t_max_z = 1.0e30
            s.t_delta_z = 1.0e30

        s.active = 1
        return s

    @wp.func
    def _dda_step(s: _DDAState, resolution: int, max_t: float) -> _DDAState:
        """Move a ray to the next voxel.

        Returns
        -------
        _DDAState
            `active` is 0 if the ray ends in the current voxel or leaves the
            grid. The voxel of an active state is always inside the grid, so the
            kernels use it as an index without a check.

        Notes
        -----
        The ray leaves a voxel through the face with the smallest `t_max`. The
        index of that axis changes by one, and its `t_max` grows by `t_delta`.

        An index only grows or only shrinks along a straight ray. A ray
        therefore crosses at most 3 * (resolution - 1) + 1 voxels. The kernels
        allow 3 * resolution steps, which is always enough.
        """
        if s.t_max_x < s.t_max_y:
            if s.t_max_x < s.t_max_z:
                if s.t_max_x > max_t:
                    s.active = 0
                    return s
                s.vx = s.vx + s.step_x
                s.t_max_x = s.t_max_x + s.t_delta_x
            else:
                if s.t_max_z > max_t:
                    s.active = 0
                    return s
                s.vz = s.vz + s.step_z
                s.t_max_z = s.t_max_z + s.t_delta_z
        else:
            if s.t_max_y < s.t_max_z:
                if s.t_max_y > max_t:
                    s.active = 0
                    return s
                s.vy = s.vy + s.step_y
                s.t_max_y = s.t_max_y + s.t_delta_y
            else:
                if s.t_max_z > max_t:
                    s.active = 0
                    return s
                s.vz = s.vz + s.step_z
                s.t_max_z = s.t_max_z + s.t_delta_z

        if (s.vx < 0 or s.vx >= resolution or s.vy < 0 or s.vy >= resolution
                or s.vz < 0 or s.vz >= resolution):
            s.active = 0
        return s

    @wp.func
    def _voxel_centre(vx: int, vy: int, vz: int, grid_origin: wp.vec3, cell_size: float) -> wp.vec3:
        """Return the centre of a voxel, in the frame of `grid_origin`."""
        return wp.vec3(
            grid_origin[0] + (float(vx) + 0.5) * cell_size,
            grid_origin[1] + (float(vy) + 0.5) * cell_size,
            grid_origin[2] + (float(vz) + 0.5) * cell_size,
        )

    @wp.func
    def _half_extent(n: wp.vec3, cell_size: float) -> float:
        """Return half the thickness of a voxel along a unit vector.

        Returns
        -------
        float
            From 0.5 to 0.87 times the voxel size.

        Notes
        -----
        This is half the length of the projection of a cube on the direction:

            0.5 * cell_size * (|nx| + |ny| + |nz|)

        A plane with the normal `n` passes through a voxel if the centre of the
        voxel is at most this far from the plane.
        """
        return 0.5 * cell_size * (wp.abs(n[0]) + wp.abs(n[1]) + wp.abs(n[2]))

    @wp.func
    def _faces_away(n: wp.vec3, d: wp.vec3) -> int:
        """Return 1 if a surface does not face a direction, else 0.

        A normal of zero means that no surface limits the view, as for a person
        at the test point. The result is then 0.
        """
        if wp.dot(n, d) <= 0.0 and wp.length_sq(n) > 0.0:
            return 1
        return 0

    @wp.func
    def _in_front(s: _DDAState, grid_origin: wp.vec3, cell_size: float,
                  o: wp.vec3, n: wp.vec3) -> int:
        """Return 1 if a voxel is completely in front of a test surface, else 0.

        A normal of zero means that there is no surface. The result is then 1.
        """
        if wp.length_sq(n) == 0.0:
            return 1
        c = _voxel_centre(s.vx, s.vy, s.vz, grid_origin, cell_size)
        half_extent = _half_extent(n, cell_size)
        if wp.dot(n, c - o) > half_extent:
            return 1
        return 0

    @wp.func
    def _voxel_behind_skin(vx: int, vy: int, vz: int, grid_origin: wp.vec3,
                           cell_size: float, resolution: int,
                           o: wp.vec3, n: wp.vec3) -> int:
        """Return the voxel behind a skin voxel (`vx`, `vy`, `vz`).

        The search goes from the centre of the skin voxel against the normal, in
        steps of one voxel size. It ends at the first voxel that is completely
        behind the plane of the test surface.

        Returns
        -------
        int
            Flat index, or -1 if the voxel is outside the grid.
        """
        c = _voxel_centre(vx, vy, vz, grid_origin, cell_size)
        half_extent = _half_extent(n, cell_size)
        bx = int(0)
        by = int(0)
        bz = int(0)
        # Three steps are always enough. The search has to go back at most three
        # times half the thickness of a voxel along the normal, which is 2.6
        # voxel sizes.
        for k in range(1, 4):
            q = c - n * (float(k) * cell_size)
            bx = int(wp.floor((q[0] - grid_origin[0]) / cell_size))
            by = int(wp.floor((q[1] - grid_origin[1]) / cell_size))
            bz = int(wp.floor((q[2] - grid_origin[2]) / cell_size))
            bc = _voxel_centre(bx, by, bz, grid_origin, cell_size)
            if wp.dot(n, bc - o) <= -half_extent:
                break
        if (bx < 0 or bx >= resolution or by < 0 or by >= resolution
                or bz < 0 or bz >= resolution):
            return -1
        return bx * resolution * resolution + by * resolution + bz

    @wp.func
    def _skin_without_mass_behind(s: _DDAState, grid_origin: wp.vec3, cell_size: float,
                                  resolution: int, o: wp.vec3, n: wp.vec3,
                                  skin_rule: int, occupancy: wp.array(dtype=wp.uint8)) -> int:
        """Return 1 if a voxel is occupied skin with no mass behind it.

        No mass means that the voxel behind it is empty or outside the grid. The
        Background of the module explains why such a skin voxel blocks rays.

        Parameters
        ----------
        skin_rule : int
            0 if there is no `occupancy`. The result is then 0.
        occupancy : (resolution**3,) array of uint8
            All solid mass before the carving, nonzero where solid: the maximum
            volume, the context and the ground.

        Returns
        -------
        int
            1 or 0. An empty voxel gives 0, because it blocks nothing. If it
            counted, the tilted_plane mode would wrongly remove the voxels above
            it.
        """
        if skin_rule == 0:
            return 0
        if occupancy[s.vx * resolution * resolution + s.vy * resolution + s.vz] == wp.uint8(0):
            return 0
        c = _voxel_centre(s.vx, s.vy, s.vz, grid_origin, cell_size)
        half_extent = _half_extent(n, cell_size)
        dist = wp.dot(n, c - o)
        if dist > half_extent or dist <= -half_extent:
            return 0
        b = _voxel_behind_skin(s.vx, s.vy, s.vz, grid_origin, cell_size, resolution, o, n)
        if b < 0:
            return 1
        if occupancy[b] == wp.uint8(0):
            return 1
        return 0

    _SUB_RAY_SEED = wp.constant(wp.uint32(SUB_RAY_SEED))
    _HASH_M1 = wp.constant(wp.uint32(LOWBIAS32_M1))
    _HASH_M2 = wp.constant(wp.uint32(LOWBIAS32_M2))
    _OBSTACLE_COLUMNS = wp.constant(COLUMNS)
    _OBSTACLE_ROWS = wp.constant(ROWS)
    _OBSTACLE_CELL_DEG = wp.constant(CELL_DEG)

    @wp.func
    def _lowbias32(x: wp.uint32) -> wp.uint32:
        """Return the integer hash lowbias32 (Chris Wellons) of a number.

        It turns numbers that follow each other into numbers that look random.
        Source: https://github.com/skeeto/hash-prospector
        """
        x = x ^ (x >> wp.uint32(16))
        x = x * _HASH_M1
        x = x ^ (x >> wp.uint32(15))
        x = x * _HASH_M2
        x = x ^ (x >> wp.uint32(16))
        return x

    @wp.func
    def _sub_ray_count(sub_side: int) -> int:
        """Return the number of sub-rays per ray.

        It is `sub_side` squared, or 1 if `sub_side` is 0 and the rays are not
        split.
        """
        if sub_side > 0:
            return sub_side * sub_side
        return 1

    @wp.func
    def _sky_sub_ray_direction(cell: wp.vec4, sub_side: int, point_id: int,
                               patch_id: int, k: int) -> wp.vec3:
        """Return the direction of one sub-ray to a sky patch.

        Uses stratified sampling: the patch is divided into parts of equal solid
        angle, and each part gets one direction at a pseudo-random place.

        `sub_ray_directions` in sky_patches.py computes the same directions with
        NumPy, and has to change together with this function.

        Parameters
        ----------
        cell : wp.vec4
            Extent of the whole patch or view cell: the sines of its lowest and
            highest altitude, then its first and last azimuth in radians,
            clockwise from +Y.
        sub_side : int
            Parts per side of the patch, at most 16. With more than 256 parts,
            neighbouring patches would share pseudo-random numbers.
        point_id, patch_id : int
            Test point and patch. The same numbers always give the same place.
        k : int
            Number of the part, counted along the azimuth first and then
            upwards.

        Returns
        -------
        wp.vec3
            Unit vector.

        Notes
        -----
        For an altitude alt and an azimuth az, a small solid angle is:

            d_omega = cos(alt) * d_alt * d_az = d(sin(alt)) * d_az

        Equal steps in the sine of the altitude and in the azimuth therefore
        give equal solid angles.
        """
        h = _lowbias32(wp.uint32(point_id) ^ _SUB_RAY_SEED)
        # With up to 256 parts per patch, this number is different for every
        # part of every patch.
        h = _lowbias32(h ^ wp.uint32(patch_id * 256 + k))
        # u and v are the place in the part, from 0 up to but not including 1.
        # They use 24 bits, which a float32 holds exactly.
        u = float(h >> wp.uint32(8)) * (1.0 / 16777216.0)
        h = _lowbias32(h)
        v = float(h >> wp.uint32(8)) * (1.0 / 16777216.0)
        row = k // sub_side
        col = k - row * sub_side
        sin_alt = cell[0] + (float(row) + u) / float(sub_side) * (cell[1] - cell[0])
        az = cell[2] + (float(col) + v) / float(sub_side) * (cell[3] - cell[2])
        cos_alt = wp.sqrt(wp.max(1.0 - sin_alt * sin_alt, 0.0))
        return wp.vec3(cos_alt * wp.sin(az), cos_alt * wp.cos(az), sin_alt)

    @wp.func
    def _behind_obstacle(cells: wp.array(dtype=wp.uint8), north_rad: float, d: wp.vec3) -> int:
        """Return 1 if a direction points at a far obstacle, else 0.

        A far obstacle, such as a mountain, blocks the same directions for every
        test point. It is therefore stored as a table of directions and not as a
        mesh.

        Parameters
        ----------
        cells : (COLUMNS * ROWS,) array of uint8
            1 where the obstacles block, from `sky_obstacles.obstacle_cells`. A
            cell is 0.5 degrees wide and high. Columns count clockwise from
            north, and rows upwards from -90 degrees. The index is column * ROWS
            + row.
        north_rad : float
            Direction of north in the model, clockwise from +Y, in radians.
        d : wp.vec3
            Direction in the model.
        """
        # One radian is 57.29578 degrees.
        two_pi = 6.2831853
        bearing = wp.atan2(d[0], d[1]) - north_rad
        bearing = bearing - two_pi * wp.floor(bearing / two_pi)
        altitude = wp.asin(wp.clamp(d[2], -1.0, 1.0))
        column = int(wp.floor(bearing * 57.29578 / _OBSTACLE_CELL_DEG))
        row = int(wp.floor((altitude * 57.29578 + 90.0) / _OBSTACLE_CELL_DEG))
        column = wp.clamp(column, 0, _OBSTACLE_COLUMNS - 1)
        row = wp.clamp(row, 0, _OBSTACLE_ROWS - 1)
        if cells[column * _OBSTACLE_ROWS + row] != wp.uint8(0):
            return 1
        return 0

    @wp.kernel
    def _behind_obstacle_kernel(
        cells: wp.array(dtype=wp.uint8),
        north_rad: float,
        directions: wp.array(dtype=wp.vec3),
        out: wp.array(dtype=wp.uint8),
    ):
        """Find which directions point at a far obstacle, one thread each.

        Parameters
        ----------
        cells, north_rad
            As in `_behind_obstacle`.
        directions : (N,) array of vec3
            Directions in the model.
        out : (N,) array of uint8
            Result, 1 if the direction points at an obstacle.
        """
        tid = wp.tid()
        out[tid] = wp.uint8(_behind_obstacle(cells, north_rad, directions[tid]))

    @wp.func
    def _traced_direction(ray_dirs: wp.array(dtype=wp.vec3), r: int, sub_side: int,
                          patch_cells: wp.array(dtype=wp.vec4), point_id: int,
                          patch_id: int, k: int) -> wp.vec3:
        """Return the direction that a thread traces.

        It is the direction of ray `r`, or the direction of its sub-ray `k` if
        `sub_side` is above 0.
        """
        if sub_side > 0:
            return _sky_sub_ray_direction(patch_cells[patch_id], sub_side, point_id, patch_id, k)
        return ray_dirs[r]

    @wp.kernel
    def _sky_sub_ray_directions_kernel(
        ray_point_ids: wp.array(dtype=int),
        ray_patch_ids: wp.array(dtype=int),
        sub_side: int,
        patch_cells: wp.array(dtype=wp.vec4),
        directions: wp.array(dtype=wp.vec3),
    ):
        """Compute the directions of all sub-rays, one thread each.

        Parameters
        ----------
        ray_point_ids, ray_patch_ids : (R,) arrays of int
            Test point and sky patch of each ray.
        sub_side : int
            Parts per side of a patch.
        patch_cells : (V,) array of vec4
            Extent of each patch, as in `_sky_sub_ray_direction`.
        directions : (R * sub_side**2,) array of vec3
            Result. Sub-ray k of ray r is at r * sub_side**2 + k.
        """
        tid = wp.tid()
        sub = sub_side * sub_side
        r = tid // sub
        pid = ray_patch_ids[r]
        directions[tid] = _sky_sub_ray_direction(patch_cells[pid], sub_side, ray_point_ids[r],
                                                 pid, tid - r * sub)

    @wp.struct
    class _Grid:
        """Cubic voxel grid.

        Attributes
        ----------
        origin : wp.vec3
            Lower corner.
        cell_size : float
            Voxel size in metres.
        resolution : int
            Voxels per axis.
        """
        origin: wp.vec3
        cell_size: float
        resolution: int

    @wp.struct
    class _Rays:
        """Rays of one launch, with their test surfaces and weights.

        Attributes
        ----------
        origins : (R,) array of vec3
            Start of each ray.
        directions : (R,) array of vec3
            Unit vectors. Not read if `sub_side` is above 0.
        point_ids : (R,) array of int
            Test point of each ray.
        use_patch_ids : int
            0 if the rays do not belong to sky patches.
        patch_ids : (R,) array of int
            Sky patch of each ray.
        max_t : float
            Length of every ray in metres.
        use_ray_lengths : int
            1 if each ray has its own length in `ray_lengths` instead of
            `max_t`.
        ray_lengths : (R,) array of float
            Length of each ray in metres.
        front_test : int
            1 to count only voxels that can block the test surface, see
            `_voxel_counts`. Needs `normals`. 0 means that every voxel counts.
        normals : (P,) array of vec3
            Unit normal of each test point, or zero for a person who looks in
            every direction.
        skin_rule : int
            1 to count skin voxels with no mass behind them.
        skin_occupancy : (resolution**3,) array of uint8
            All solid mass before the carving, nonzero where solid: the maximum
            volume, the context and the ground.
        patch_weights : (V,) array of float
            Weight of each sky patch.
        point_weights : (P,) array of float
            Weight of each test point.
        use_point_weights : int
            1 to multiply by `point_weights`. Two of the kernels that add
            weights do not read it: `_dda_fused_score_kernel` never multiplies,
            and `_dda_fused_score_pw_kernel` always does.
        incidence : int
            1 to multiply a weight by the cosine of the angle between the ray
            and the normal. Needs `front_test`.
        sub_side : int
            0 to trace `directions`. Otherwise each ray is split into `sub_side`
            squared sub-rays to its patch.
        patch_cells : (V,) array of vec4
            Extent of each patch, as in `_sky_sub_ray_direction`.
        use_skip : int
            1 to read `skip`.
        skip : (R * sub-rays per ray,) array of uint8
            Nonzero for a sub-ray that is not traced. Sub-ray k of ray r is at
            r * (sub-rays per ray) + k.
        """
        origins: wp.array(dtype=wp.vec3)
        directions: wp.array(dtype=wp.vec3)
        point_ids: wp.array(dtype=int)
        use_patch_ids: int
        patch_ids: wp.array(dtype=int)
        max_t: float
        use_ray_lengths: int
        ray_lengths: wp.array(dtype=float)
        front_test: int
        normals: wp.array(dtype=wp.vec3)
        skin_rule: int
        skin_occupancy: wp.array(dtype=wp.uint8)
        patch_weights: wp.array(dtype=float)
        point_weights: wp.array(dtype=float)
        use_point_weights: int
        incidence: int
        sub_side: int
        patch_cells: wp.array(dtype=wp.vec4)
        use_skip: int
        skip: wp.array(dtype=wp.uint8)

    @wp.struct
    class _RayStart:
        """Ray or sub-ray that one thread traces.

        Attributes
        ----------
        traced : int
            0 if there is nothing to trace. Then only `sub_rays` is certain to
            be set, so do not read the other fields.
        sub_rays : int
            Number of sub-rays that share the weight of the ray.
        point, patch : int
            Test point and sky patch.
        origin : wp.vec3
            Start of the ray.
        normal : wp.vec3
            Normal of the test point, or zero without `front_test`.
        direction : wp.vec3
            Unit vector.
        cosine : float
            Factor for the angle of incidence, or 1 if `incidence` is 0.
        length : float
            Length in metres.
        """
        traced: int
        sub_rays: int
        point: int
        patch: int
        origin: wp.vec3
        normal: wp.vec3
        direction: wp.vec3
        cosine: float
        length: float

    @wp.func
    def _ray_start(rays: _Rays, thread: int) -> _RayStart:
        """Return the ray or sub-ray that a thread traces.

        Returns
        -------
        _RayStart
            `traced` is 0 if `skip` excludes the thread, or if the test surface
            does not face the sub-ray. Whole rays are not checked, so the caller
            must leave out those that the surface does not face.

        Notes
        -----
        For R rays, thread i traces sub-ray k = i // R of ray r = i % R. Rays to
        the sky are ordered by patch, so threads with neighbouring numbers trace
        the same part of the sky from neighbouring points. They visit nearby
        voxels, which the graphics card then finds in its cache.

        By Lambert's cosine law, the irradiance from one direction is cos θ
        times that on a surface perpendicular to the direction. θ is the angle
        between the direction and the normal.
        """
        start = _RayStart()
        start.traced = 0
        start.sub_rays = _sub_ray_count(rays.sub_side)
        k = thread // rays.origins.shape[0]
        r = thread - k * rays.origins.shape[0]
        if rays.use_skip == 1:
            if rays.skip[r * start.sub_rays + k] != wp.uint8(0):
                return start
        start.point = rays.point_ids[r]
        if rays.use_patch_ids == 1:
            start.patch = rays.patch_ids[r]
        start.origin = rays.origins[r]
        if rays.front_test == 1:
            start.normal = rays.normals[start.point]
        start.direction = _traced_direction(rays.directions, r, rays.sub_side, rays.patch_cells,
                                            start.point, start.patch, k)
        if rays.sub_side > 0 and _faces_away(start.normal, start.direction) == 1:
            return start
        start.cosine = 1.0
        if rays.incidence == 1:
            start.cosine = wp.max(wp.dot(start.normal, start.direction), 0.0)
        start.length = rays.max_t
        if rays.use_ray_lengths == 1:
            start.length = rays.ray_lengths[r]
        start.traced = 1
        return start

    @wp.func
    def _voxel_counts(s: _DDAState, grid: _Grid, rays: _Rays, start: _RayStart) -> int:
        """Return 1 if a voxel can block a ray from its test surface, else 0.

        The voxel counts if it lies completely in front of the surface, or if it
        is occupied skin with no mass behind it. An empty voxel in front of the
        surface counts too. The kernels that look for solid mass check that
        themselves. Without `front_test` every voxel counts.

        Every kernel that scores, counts or measures must use this function.
        Otherwise a result would be measured by another rule than the one that
        made the scores.
        """
        if rays.front_test == 0:
            return 1
        if _in_front(s, grid.origin, grid.cell_size, start.origin, start.normal) == 1:
            return 1
        return _skin_without_mass_behind(s, grid.origin, grid.cell_size, grid.resolution,
                                         start.origin, start.normal,
                                         rays.skin_rule, rays.skin_occupancy)

    @wp.func
    def _flat_index(s: _DDAState, resolution: int) -> int:
        """Return the flat index of the current voxel of a ray."""
        return s.vx * resolution * resolution + s.vy * resolution + s.vz

    @wp.kernel
    def _dda_fused_score_kernel(
        rays: _Rays,
        grid: _Grid,
        scores: wp.array(dtype=float),
    ):
        """Add the weight of each ray to every voxel that can block it.

        The score of a voxel is the total weight of the rays that it blocks if
        it is solid.

        Parameters
        ----------
        rays : _Rays
            One thread per ray or sub-ray. `point_weights` is not used.
        scores : (resolution**3,) array of float
            Scores, changed in place.

        Notes
        -----
        Each of the N sub-rays of a ray adds this weight. N is 1 for a ray that
        is not divided, and cos θ is 1 if `incidence` is 0:

            w = patch weight / N * cos θ
        """
        start = _ray_start(rays, wp.tid())
        if start.traced == 0:
            return
        w = rays.patch_weights[start.patch] / float(start.sub_rays)
        w = w * start.cosine
        s = _dda_init(start.origin, start.direction, grid.origin,
                      grid.cell_size, grid.resolution, start.length)
        for _step in range(3 * grid.resolution):
            if s.active == 0:
                return
            if _voxel_counts(s, grid, rays, start) == 1:
                wp.atomic_add(scores, _flat_index(s, grid.resolution), w)
            s = _dda_step(s, grid.resolution, start.length)

    @wp.kernel
    def _dda_fused_score_pw_kernel(
        rays: _Rays,
        grid: _Grid,
        scores: wp.array(dtype=float),
    ):
        """Add the weight of each ray times the weight of its test point.

        The rest is as in `_dda_fused_score_kernel`. `point_weights` must be
        given.
        """
        start = _ray_start(rays, wp.tid())
        if start.traced == 0:
            return
        w = rays.patch_weights[start.patch] * rays.point_weights[start.point] / float(start.sub_rays)
        w = w * start.cosine
        s = _dda_init(start.origin, start.direction, grid.origin,
                      grid.cell_size, grid.resolution, start.length)
        for _step in range(3 * grid.resolution):
            if s.active == 0:
                return
            if _voxel_counts(s, grid, rays, start) == 1:
                wp.atomic_add(scores, _flat_index(s, grid.resolution), w)
            s = _dda_step(s, grid.resolution, start.length)

    @wp.kernel
    def _dda_fused_score_max_kernel(
        rays: _Rays,
        grid: _Grid,
        scores: wp.array(dtype=float),
        max_values: wp.array(dtype=float),
        point_values: wp.array(dtype=float),
    ):
        """Add the weights, and keep the largest point value per voxel.

        The scores are those of `_dda_fused_score_kernel`, times the weight of
        the test point if `use_point_weights` is 1.

        Parameters
        ----------
        scores : (resolution**3,) array of float
            Scores, changed in place.
        max_values : (resolution**3,) array of float
            Changed in place to the largest value of the test points whose rays
            the voxel can block, if that is above the value already there.
            Arrays of several launches must be combined by their maximum, not by
            their sum.
        point_values : (P,) array of float
            Value of each test point. The view mode gives the heights, to find
            the highest test point that sees through a voxel.
        """
        start = _ray_start(rays, wp.tid())
        if start.traced == 0:
            return
        w = rays.patch_weights[start.patch] / float(start.sub_rays)
        if rays.use_point_weights == 1:
            w = rays.patch_weights[start.patch] * rays.point_weights[start.point] / float(start.sub_rays)
        w = w * start.cosine
        value = point_values[start.point]
        s = _dda_init(start.origin, start.direction, grid.origin,
                      grid.cell_size, grid.resolution, start.length)
        for _step in range(3 * grid.resolution):
            if s.active == 0:
                return
            if _voxel_counts(s, grid, rays, start) == 1:
                flat = _flat_index(s, grid.resolution)
                wp.atomic_add(scores, flat, w)
                wp.atomic_max(max_values, flat, value)
            s = _dda_step(s, grid.resolution, start.length)

    @wp.kernel
    def _dda_fused_count_kernel(
        rays: _Rays,
        grid: _Grid,
        counts: wp.array(dtype=wp.int32),
    ):
        """Count the rays that each voxel can block.

        Parameters
        ----------
        rays : _Rays
            One thread per ray. Weights are not used.
        counts : (resolution**3,) array of int32
            Counts, changed in place.
        """
        start = _ray_start(rays, wp.tid())
        if start.traced == 0:
            return
        s = _dda_init(start.origin, start.direction, grid.origin,
                      grid.cell_size, grid.resolution, start.length)
        for _step in range(3 * grid.resolution):
            if s.active == 0:
                return
            if _voxel_counts(s, grid, rays, start) == 1:
                wp.atomic_add(counts, _flat_index(s, grid.resolution), 1)
            s = _dda_step(s, grid.resolution, start.length)

    @wp.kernel
    def _dda_first_hit_access_kernel(
        rays: _Rays,
        grid: _Grid,
        occupancy: wp.array(dtype=wp.uint8),
        access: wp.array(dtype=wp.float64),
        num_points: int,
    ):
        """Add the weight of each ray to the open or blocked sum of its point.

        A ray is followed to the first occupied voxel that can block it. If it
        meets none, it is open.

        Parameters
        ----------
        rays : _Rays
            `skin_occupancy` must be the solid mass before the carving, also if
            `occupancy` is already carved. A skin voxel that is left in front of
            carved mass is still part of the building of the test surface, and
            must not block its rays.
        occupancy : (resolution**3,) array of uint8
            The grid to evaluate, nonzero where occupied.
        access : (2 * num_points,) array of float64
            Changed in place: the open weight of each test point, then the
            blocked weight of each.
        num_points : int
            Number of test points.

        Notes
        -----
        The sums are float64. In float32, the rounding of a sum would depend
        visibly on the order in which the threads add. A ray that is not traced
        is added to neither sum.
        """
        start = _ray_start(rays, wp.tid())
        if start.traced == 0:
            return
        w = rays.patch_weights[start.patch] / float(start.sub_rays)
        if rays.use_point_weights == 1:
            w = w * rays.point_weights[start.point]
        w = w * start.cosine
        s = _dda_init(start.origin, start.direction, grid.origin,
                      grid.cell_size, grid.resolution, start.length)
        for _step in range(3 * grid.resolution):
            if s.active == 0:
                break
            if occupancy[_flat_index(s, grid.resolution)] != wp.uint8(0):
                if _voxel_counts(s, grid, rays, start) == 1:
                    wp.atomic_add(access, num_points + start.point, wp.float64(w))
                    return
            s = _dda_step(s, grid.resolution, start.length)
        wp.atomic_add(access, start.point, wp.float64(w))

    @wp.kernel
    def _dda_min_bin_kernel(
        rays: _Rays,
        grid: _Grid,
        bin_of_voxel: wp.array(dtype=wp.int32),
        bin_count: int,
        out: wp.array(dtype=wp.float64),
        cell_start: int,
        cell_count: int,
    ):
        """Add each ray's weight to the smallest bin among its blocking voxels.

        A cutoff is a limit on the score: the voxels with a higher score are
        carved. A bin is a group of voxels that exactly the same cutoffs carve.
        Bins are numbered from the lowest scores up. As the cutoff is lowered,
        more voxels are carved. The smallest bin of a ray belongs to the
        blocking voxel that is carved last. One pass over the rays therefore
        gives the open weight for every cutoff, which is the weight of the rays
        that nothing blocks.

        Parameters
        ----------
        bin_of_voxel : (resolution**3,) array of int32
            Bin of each occupied voxel, and `bin_count` for an empty voxel.
        bin_count : int
            Number of bins.
        out : array of float64
            Changed in place. The first `bin_count` entries are the weight of
            the rays per smallest bin. The next entry is the weight of the rays
            that no voxel blocks. Then follows the weight of these open rays per
            test point, and then per sky patch.
        cell_start : int
            Index in `out` of the first entry per sky patch.
        cell_count : int
            Number of sky patches in `out`, or 0 to leave out these entries.

        Notes
        -----
        The bin of a voxel is the number of possible cutoffs below its value.
        There is therefore one bin more than cutoffs. The cutoff j, counted from
        0 and from low to high, keeps the voxels of the bins up to j. A ray is
        then open only if its smallest bin is above j, so the open weight for
        this cutoff is the sum of the entries above j.
        """
        start = _ray_start(rays, wp.tid())
        if start.traced == 0:
            return
        w = rays.patch_weights[start.patch] / float(start.sub_rays)
        if rays.use_point_weights == 1:
            w = w * rays.point_weights[start.point]
        w = w * start.cosine
        smallest = int(bin_count)
        s = _dda_init(start.origin, start.direction, grid.origin,
                      grid.cell_size, grid.resolution, start.length)
        for _step in range(3 * grid.resolution):
            if s.active == 0 or smallest == 0:
                break
            b = int(bin_of_voxel[_flat_index(s, grid.resolution)])
            if b < smallest:
                if _voxel_counts(s, grid, rays, start) == 1:
                    smallest = b
            s = _dda_step(s, grid.resolution, start.length)
        wp.atomic_add(out, smallest, wp.float64(w))
        if smallest == bin_count:
            wp.atomic_add(out, bin_count + 1 + start.point, wp.float64(w))
            if cell_count > 0:
                wp.atomic_add(out, cell_start + start.patch, wp.float64(w))

    @wp.kernel
    def _skin_follows_mass_behind_kernel(
        rays: _Rays,
        grid: _Grid,
        values_in: wp.array(dtype=Any),
        values_out: wp.array(dtype=Any),
    ):
        """Raise the value of skin voxels to that of the mass behind them.

        The skin is not counted for rays from its own building, so a skin voxel
        would stay after the mass behind it is carved. With the larger of the
        two values, it is carved together with that mass.

        Parameters
        ----------
        rays : _Rays
            The rays that made the values. They must have normals and
            `skin_occupancy`.
        values_in : (resolution**3,) array of int32 or float32
            Finished counts or scores.
        values_out : (resolution**3,) array, same type
            Must start as a copy of `values_in`. Changed in place.

        Notes
        -----
        Only occupied skin voxels with an occupied voxel behind them are
        changed.

        A ray is followed only near the plane of the test surface. At distance t
        it is t * dot(n, d) in front of the plane, for the normal n and the
        direction d. No point of a skin voxel is further from the plane than the
        thickness of a voxel along the normal, twice `_half_extent`. The search
        therefore ends when the ray leaves a voxel beyond that distance. It
        cannot end at the first voxel in front of the plane, because an oblique
        ray can cross skin again after it.
        """
        start = _ray_start(rays, wp.tid())
        if start.traced == 0:
            return
        o = start.origin
        n = start.normal
        half_extent = _half_extent(n, grid.cell_size)
        rise_per_t = wp.dot(n, start.direction)
        s = _dda_init(o, start.direction, grid.origin,
                      grid.cell_size, grid.resolution, start.length)
        for _step in range(3 * grid.resolution):
            if s.active == 0:
                return
            c = _voxel_centre(s.vx, s.vy, s.vz, grid.origin, grid.cell_size)
            dist = wp.dot(n, c - o)
            if dist > half_extent:
                t_exit = wp.min(s.t_max_x, wp.min(s.t_max_y, s.t_max_z))
                # The small addition covers rounding errors.
                if t_exit * rise_per_t > 2.0 * half_extent + 1.0e-4 * grid.cell_size:
                    return
            elif dist > -half_extent:
                flat = _flat_index(s, grid.resolution)
                if rays.skin_occupancy[flat] != wp.uint8(0):
                    b = _voxel_behind_skin(s.vx, s.vy, s.vz, grid.origin, grid.cell_size,
                                           grid.resolution, o, n)
                    if b >= 0:
                        if rays.skin_occupancy[b] != wp.uint8(0):
                            wp.atomic_max(values_out, flat, values_in[b])
            s = _dda_step(s, grid.resolution, start.length)

    for _dtype in (wp.int32, wp.float32):
        wp.overload(_skin_follows_mass_behind_kernel,
                    {"values_in": wp.array(dtype=_dtype), "values_out": wp.array(dtype=_dtype)})

    @wp.func
    def _faces_touch_at(mesh_id: wp.uint64, ro: wp.vec3, rd: wp.vec3, t_hit: float, hit_face: int, hit_normal: wp.vec3,
                        tolerance: float) -> int:
        """Return 1 if a ray crosses two opposite faces at one place, else 0.

        This happens where two bodies touch and their surfaces coincide. The ray
        leaves one body and enters the other, so it stays inside. A ray query
        finds only one of the two faces. The result is also 1 at an edge where
        the ray only touches a body. The ray then stays outside.

        Parameters
        ----------
        ro, rd : wp.vec3
            Origin and direction of the ray.
        t_hit : float
            Distance to the face that the query found, in metres.
        hit_face : int
            Number of that face.
        hit_normal : wp.vec3
            Normal of that face.
        tolerance : float
            Largest distance along the ray between the two faces, in metres.

        Notes
        -----
        For a triangle with the corners a, b and c, the values u, v and w are
        the barycentric coordinates of the place where the ray crosses its
        plane. The ray passes through the triangle if none of them is negative.
        """
        hit = ro + rd * t_hit
        reach = wp.vec3(tolerance, tolerance, tolerance)
        across = wp.dot(rd, hit_normal)
        query = wp.mesh_query_aabb(mesh_id, hit - reach, hit + reach)
        face = int(0)
        while wp.mesh_query_aabb_next(query, face):
            if face == hit_face:
                continue
            a = wp.mesh_eval_position(mesh_id, face, 1.0, 0.0)
            b = wp.mesh_eval_position(mesh_id, face, 0.0, 1.0)
            c = wp.mesh_eval_position(mesh_id, face, 0.0, 0.0)
            normal = wp.cross(b - a, c - a)
            slope = wp.dot(rd, normal)
            # The ray must enter through one of the two faces and leave through
            # the other.
            if slope * across >= 0.0:
                continue
            if wp.abs(wp.dot(normal, a - ro) / slope - t_hit) > tolerance:
                continue
            u = wp.dot(rd, wp.cross(a - hit, b - hit)) / slope
            v = wp.dot(rd, wp.cross(b - hit, c - hit)) / slope
            w = wp.dot(rd, wp.cross(c - hit, a - hit)) / slope
            # A ray through an edge counts, also with a small rounding error.
            if wp.min(u, wp.min(v, w)) >= -1.0e-6:
                return 1
        return 0

    @wp.func
    def _voxel_of(p: wp.vec3, grid_origin: wp.vec3, cell_size: float, resolution: int) -> int:
        """Return the flat index of the voxel that contains a point.

        A point outside the grid gives a voxel at the border.
        """
        x = wp.clamp(int(wp.floor((p[0] - grid_origin[0]) / cell_size)), 0, resolution - 1)
        y = wp.clamp(int(wp.floor((p[1] - grid_origin[1]) / cell_size)), 0, resolution - 1)
        z = wp.clamp(int(wp.floor((p[2] - grid_origin[2]) / cell_size)), 0, resolution - 1)
        return x * resolution * resolution + y * resolution + z

    @wp.kernel
    def _parity_voxelize_kernel(
        mesh_id: wp.uint64,
        axis: int,
        grid_origin: wp.vec3,
        cell_size: float,
        resolution: int,
        start_before: wp.vec3,
        end_after: wp.vec3,
        votes: wp.array(dtype=wp.int32),
        surface: wp.array(dtype=wp.int32),
    ):
        """Find the voxels inside a mesh, with one ray along each row of voxels.

        Uses the parity rule: a ray from outside a closed body is inside it
        after an odd number of crossings with its surface, and outside after an
        even number.

        Parameters
        ----------
        mesh_id : wp.uint64
            Closed mesh.
        axis : int
            Axis of the rays: 0 for x, 1 for y, 2 for z.
        start_before, end_after : wp.vec3
            How far the mesh reaches beyond the lower and the upper end of the
            grid, per axis, in metres. The rays must start and end outside the
            mesh.
        votes : (resolution**3,) array of int32
            Changed in place: 1 is added if this ray finds the centre of the
            voxel inside. After the launches for x, y and z, the caller takes
            the centre as inside if at least two agree.
        surface : (resolution**3,) array of int32
            Changed in place: 1 in the voxel where a ray meets the surface. Each
            voxel is tested along three lines through its centre. A surface that
            only cuts off a corner or an edge of the voxel is not found there.
            Only valid for a mesh inside the grid, because a crossing outside
            marks a voxel at the border.

        Notes
        -----
        At most 256 crossings per ray are followed. Voxels after them get no
        vote from this ray. The launches for the three axes must run one after
        another. Each thread then writes only to its own row of voxels, and
        needs no atomic operations.
        """
        tid = wp.tid()
        i = tid // resolution
        j = tid % resolution

        res_sq = resolution * resolution
        ci = (float(i) + 0.5) * cell_size
        cj = (float(j) + 0.5) * cell_size

        # Voxel k along the ray has the flat index base + k * stride. i and j
        # count along the next two axes, in the circular order x, y, z.
        if axis == 0:
            ro = wp.vec3(grid_origin[0] - cell_size - start_before[0], grid_origin[1] + ci, grid_origin[2] + cj)
            rd = wp.vec3(1.0, 0.0, 0.0)
            base = i * resolution + j
            stride = res_sq
        elif axis == 1:
            ro = wp.vec3(grid_origin[0] + cj, grid_origin[1] - cell_size - start_before[1], grid_origin[2] + ci)
            rd = wp.vec3(0.0, 1.0, 0.0)
            base = j * res_sq + i
            stride = resolution
        else:
            ro = wp.vec3(grid_origin[0] + ci, grid_origin[1] + cj, grid_origin[2] - cell_size - start_before[2])
            rd = wp.vec3(0.0, 0.0, 1.0)
            base = i * res_sq + j * resolution
            stride = 1

        span = (float(resolution) + 2.0) * cell_size + start_before[axis] + end_after[axis]
        eps = 1.0e-4 * cell_size

        t_off = float(0.0)
        inside = int(0)
        entry_pos = float(0.0)
        origin_a = grid_origin[axis]

        for _hit in range(256):
            if t_off >= span:
                break
            q = wp.mesh_query_ray(mesh_id, ro + rd * t_off, rd, span - t_off)
            if not q.result:
                break
            t_hit = t_off + q.t
            # The next query starts a little beyond the crossing. A fixed
            # distance would be lost in float32 beyond about 2000 voxels, and
            # the query would find the same crossing again. The distance
            # therefore grows with t_hit. At any t_hit, 1e-6 of it is at least 8
            # times the spacing of float32 numbers there.
            eps_t = wp.max(eps, t_hit * 1.0e-6)

            if _faces_touch_at(mesh_id, ro, rd, t_hit, q.face, q.normal, eps_t) == 1:
                if inside == 1:
                    surface[_voxel_of(ro + rd * (t_hit - eps_t), grid_origin, cell_size, resolution)] = 1
                    surface[_voxel_of(ro + rd * (t_hit + eps_t), grid_origin, cell_size, resolution)] = 1
                t_off = t_hit + eps_t
                continue

            # Mark the voxel on the inner side of the surface. If the surface
            # lies exactly between two voxels, the outer one could be marked
            # otherwise.
            if inside == 0:
                p = ro + rd * (t_hit + eps_t)
            else:
                p = ro + rd * (t_hit - eps_t)
            surface[_voxel_of(p, grid_origin, cell_size, resolution)] = 1

            pos = ro[axis] + t_hit
            if inside == 1:
                # The centre of voxel k is at origin_a + (k + 0.5) * cell_size.
                k0 = int(wp.ceil((entry_pos - origin_a) / cell_size - 0.5))
                k1 = int(wp.floor((pos - origin_a) / cell_size - 0.5))
                if k0 < 0: k0 = 0
                if k1 >= resolution: k1 = resolution - 1
                for k in range(k0, k1 + 1):
                    idx = base + k * stride
                    votes[idx] = votes[idx] + 1
            else:
                entry_pos = pos
            inside = 1 - inside
            t_off = t_hit + eps_t

    @wp.kernel
    def _ground_height_kernel(
        mesh_id: wp.uint64,
        grid_origin: wp.vec3,
        cell_size: float,
        resolution: int,
        start_z: float,
        max_t: float,
        heights: wp.array(dtype=wp.float32),
    ):
        """Find the height of the terrain in each column of the grid.

        One ray per column goes down along the vertical line through its centre.
        The first crossing is the highest one.

        Parameters
        ----------
        mesh_id : wp.uint64
            Terrain. The mesh can be open.
        start_z : float
            Height at which the rays start. It must be above the terrain.
        heights : (resolution**2,) array of float32
            Result. Column (x, y) is at x * resolution + y. NaN if the ray does
            not meet the terrain.
        """
        tid = wp.tid()
        i = tid // resolution
        j = tid % resolution
        ro = wp.vec3(grid_origin[0] + (float(i) + 0.5) * cell_size,
                     grid_origin[1] + (float(j) + 0.5) * cell_size, start_z)
        q = wp.mesh_query_ray(mesh_id, ro, wp.vec3(0.0, 0.0, -1.0), max_t)
        if q.result:
            heights[tid] = start_z - q.t
        else:
            heights[tid] = wp.nan

    @wp.kernel
    def _surface_below_kernel(
        mesh_id: wp.uint64,
        starts: wp.array(dtype=wp.vec3),
        max_t: float,
        heights: wp.array(dtype=wp.float32),
        faces: wp.array(dtype=wp.int32),
    ):
        """Find the highest point of a surface below each start.

        Parameters
        ----------
        mesh_id : wp.uint64
            Surface.
        starts : (N,) array of vec3
            Starts of the downward rays. They must be above the surface.
        heights : (N,) array of float32
            Result: height of the first crossing, or NaN if there is none.
        faces : (N,) array of int32
            Result: number of the triangle there, or -1.
        """
        tid = wp.tid()
        start = starts[tid]
        q = wp.mesh_query_ray(mesh_id, start, wp.vec3(0.0, 0.0, -1.0), max_t)
        if q.result:
            heights[tid] = start[2] - q.t
            faces[tid] = q.face
        else:
            heights[tid] = wp.nan
            faces[tid] = -1

    @wp.func
    def _mesh_blocks_ray(mesh_id: wp.uint64, o: wp.vec3, d: wp.vec3,
                         min_hit: float, max_t: float) -> wp.uint8:
        """Return 1 if a ray hits a mesh between `min_hit` and `max_t`, else 0.

        At most 15 hits closer than `min_hit` are passed over. With more of
        them, the result is 0.
        """
        t_off = float(0.0)
        for _skip in range(16):
            if t_off >= max_t:
                break
            q = wp.mesh_query_ray(mesh_id, o + d * t_off, d, max_t - t_off)
            if not q.result:
                break
            t_hit = t_off + q.t
            if t_hit >= min_hit:
                return wp.uint8(1)
            # The distance grows with t_hit, so that float32 does not lose it.
            t_off = t_hit + wp.max(1.0e-5, t_hit * 1.0e-6)
        return wp.uint8(0)

    @wp.kernel
    def _mesh_any_hit_kernel(
        mesh_id: wp.uint64,
        origins: wp.array(dtype=wp.vec3),
        directions: wp.array(dtype=wp.vec3),
        point_ids: wp.array(dtype=int),
        normals: wp.array(dtype=wp.vec3),
        origin_offset: float,
        min_hit: float,
        max_t: float,
        use_ray_lengths: int,
        ray_lengths: wp.array(dtype=float),
        blocked: wp.array(dtype=wp.uint8),
    ):
        """Find which rays hit a mesh, one thread each.

        Parameters
        ----------
        mesh_id : wp.uint64
            Context and terrain, or the view targets.
        origins : (R,) array of vec3
            Test point of each ray.
        point_ids : (R,) array of int
            Number of that test point.
        normals : (P,) array of vec3
            Unit normal of each test point, pointing outwards.
        min_hit : float
            Crossings closer than this to the start of a ray are ignored.
        use_ray_lengths : int
            1 if each ray has its own length instead of `max_t`.
        ray_lengths : (R,) array of float
            Length of each ray in metres, from its start after `origin_offset`.
        blocked : (R,) array of uint8
            Result, 1 if the ray hits the mesh.
        """
        i = wp.tid()
        o = origins[i] + normals[point_ids[i]] * origin_offset
        t_end = max_t
        if use_ray_lengths == 1:
            t_end = ray_lengths[i]
        blocked[i] = _mesh_blocks_ray(mesh_id, o, directions[i], min_hit, t_end)

    @wp.kernel
    def _mesh_any_hit_sky_kernel(
        mesh_id: wp.uint64,
        use_mesh: int,
        use_ground: int,
        ground_reach: wp.array(dtype=float),
        ground_level: wp.array(dtype=float),
        use_obstacles: int,
        obstacle_cells: wp.array(dtype=wp.uint8),
        north_rad: float,
        origins: wp.array(dtype=wp.vec3),
        patch_ids: wp.array(dtype=int),
        point_ids: wp.array(dtype=int),
        normals: wp.array(dtype=wp.vec3),
        sub_side: int,
        patch_cells: wp.array(dtype=wp.vec4),
        patch_weights: wp.array(dtype=float),
        use_point_weights: int,
        point_weights: wp.array(dtype=float),
        incidence: int,
        origin_offset: float,
        min_hit: float,
        max_t: float,
        status: wp.array(dtype=wp.uint8),
        rays_of_point: wp.array(dtype=wp.int32),
        blocked_of_point: wp.array(dtype=wp.int32),
        weight_of_point: wp.array(dtype=wp.float64),
        blocked_weight_of_point: wp.array(dtype=wp.float64),
        obstacle_of_point: wp.array(dtype=wp.int32),
        obstacle_weight_of_point: wp.array(dtype=wp.float64),
    ):
        """Find which sub-rays to the sky are blocked, and add up their weights.

        A sub-ray can be blocked by a far obstacle, by the land in front of a
        view region, or by the mesh. They are tried in this order. The rays,
        weights and flags are as in `_Rays`.

        Parameters
        ----------
        use_mesh, use_ground, use_obstacles : int
            1 to test the mesh, the land and the far obstacles.
        ground_reach : (V,) array of float
            Horizontal distance in metres, per view cell, from the test point to
            what its view region shows, such as the sea behind a coast.
            Everything nearer counts as land. 0 if the region has no such
            distance.
        ground_level : (V,) array of float
            Height of what the view region shows, such as the sea, in the frame
            of `origins`. The land in front of it is taken to be flat at this
            height.
        obstacle_cells, north_rad
            As `cells` and `north_rad` in `_behind_obstacle`.
        sub_side : int
            Each ray is split into `sub_side` squared sub-rays. Must be above 0.
        status : (R * sub_side**2,) array of uint8
            Result: 0 if the sub-ray is free, 1 if it is blocked, 2 if the test
            surface does not face it. The order is that of `skip` in `_Rays`.
        rays_of_point, weight_of_point : (P,) arrays of int32 and float64
            Changed in place: number and weight of the sub-rays that the surface
            faces.
        blocked_of_point, blocked_weight_of_point : (P,) arrays, same types
            The blocked ones among them.
        obstacle_of_point, obstacle_weight_of_point : (P,) arrays, same types
            Those blocked by a far obstacle. The blocked ones include them.

        Notes
        -----
        `drop` is the height of the start of a sub-ray above the land. A sub-ray
        that points down reaches the land after the horizontal distance `drop` /
        tan(angle below the horizon). It is blocked by land if this is less than
        `ground_reach`. If it starts at or below the height of the land, it is
        always blocked.
        """
        tid = wp.tid()
        sub = sub_side * sub_side
        k = tid // origins.shape[0]
        r = tid - k * origins.shape[0]
        pt = point_ids[r]
        pid = patch_ids[r]
        n = normals[pt]
        d = _sky_sub_ray_direction(patch_cells[pid], sub_side, pt, pid, k)
        if _faces_away(n, d) == 1:
            status[r * sub + k] = wp.uint8(2)
            return
        w = patch_weights[pid] / float(sub)
        if use_point_weights == 1:
            w = w * point_weights[pt]
        if incidence == 1:
            w = w * wp.max(wp.dot(n, d), 0.0)
        o = origins[r] + n * origin_offset
        hit = wp.uint8(0)
        behind = 0
        if use_obstacles == 1:
            behind = _behind_obstacle(obstacle_cells, north_rad, d)
            if behind == 1:
                hit = wp.uint8(1)
        if hit == wp.uint8(0) and use_ground == 1 and ground_reach[pid] > 0.0 and d[2] < 0.0:
            drop = o[2] - ground_level[pid]
            if drop <= 0.0:
                hit = wp.uint8(1)
            elif drop / (-d[2]) * wp.sqrt(d[0] * d[0] + d[1] * d[1]) < ground_reach[pid]:
                hit = wp.uint8(1)
        if hit == wp.uint8(0) and use_mesh == 1:
            hit = _mesh_blocks_ray(mesh_id, o, d, min_hit, max_t)
        status[r * sub + k] = hit
        wp.atomic_add(rays_of_point, pt, 1)
        wp.atomic_add(weight_of_point, pt, wp.float64(w))
        if hit == wp.uint8(1):
            wp.atomic_add(blocked_of_point, pt, 1)
            wp.atomic_add(blocked_weight_of_point, pt, wp.float64(w))
        if behind == 1:
            wp.atomic_add(obstacle_of_point, pt, 1)
            wp.atomic_add(obstacle_weight_of_point, pt, wp.float64(w))

    @wp.kernel
    def _near_mesh_kernel(
        mesh_id: wp.uint64,
        points: wp.array(dtype=wp.vec3),
        max_distance: float,
        near: wp.array(dtype=wp.uint8),
    ):
        """Find which points are close to the surface of a mesh.

        Parameters
        ----------
        points : (N,) array of vec3
            Points to test.
        max_distance : float
            Largest distance in metres.
        near : (N,) array of uint8
            Result, 1 if the surface is within that distance.
        """
        i = wp.tid()
        q = wp.mesh_query_point_no_sign(mesh_id, points[i], max_distance)
        if q.result:
            near[i] = wp.uint8(1)
        else:
            near[i] = wp.uint8(0)

    # A ray that starts inside a solid counts as starting outside only if it
    # leaves the solid within 10 times `tolerance` (see `_check_start`). Without
    # this limit, a ray almost parallel to the test surface could cross a whole
    # building and count as open. If the mesh lies s in front of the test
    # surface, the limit blocks the rays with cos θ < s / (10 * tolerance),
    # where θ is the angle of incidence. As s is at most `tolerance`, these are
    # at most 1 % of a uniform sky, weighted by cos θ.
    CHECK_START_REACH = wp.constant(10.0)

    @wp.func
    def _check_next_event(mesh_id: wp.uint64, o: wp.vec3, d: wp.vec3, t_from: float, max_t: float):
        """Find the next crossing of a ray with a mesh.

        Returns
        -------
        wp.vec2
            Distance of the crossing, or -1 if there is none. Then 1 if the ray
            leaves the solid there, or 0 if it enters.
        """
        if t_from < max_t:
            q = wp.mesh_query_ray(mesh_id, o + d * t_from, d, max_t - t_from)
            if q.result:
                leaving = float(0.0)
                if wp.dot(q.normal, d) > 0.0:
                    leaving = 1.0
                return wp.vec2(t_from + q.t, leaving)
        return wp.vec2(-1.0, 0.0)

    @wp.func
    def _check_step(t: float, min_hit: float):
        """Return a distance a little beyond `t`, for the next search.

        The step grows with `t`, so that float32 does not lose it.
        """
        return t + wp.max(min_hit, t * 1.0e-6)

    @wp.func
    def _check_near_surface(mesh_id: wp.uint64, o: wp.vec3, n: wp.vec3, tolerance: float):
        """Return 1 if a face of a mesh almost coincides with a test surface.

        The nearest face must be within `tolerance` of the start of the rays,
        and the angle between its normal and `n` must be below 90 degrees. This
        is so for a facade and the mesh of its own building. It is not so for
        ground under a building, because the underside of the building faces
        down. Rays from there must stay blocked.
        """
        q = wp.mesh_query_point_no_sign(mesh_id, o, tolerance)
        near = int(0)
        if q.result:
            if (wp.length(wp.mesh_eval_position(mesh_id, q.face, q.u, q.v) - o) <= tolerance
                    and wp.dot(wp.mesh_eval_face_normal(mesh_id, q.face), n) > 0.0):
                near = 1
        return near

    @wp.func
    def _check_start(mesh_id: wp.uint64, o: wp.vec3, d: wp.vec3, c: float, max_t: float,
                     min_hit: float, tolerance: float, near_surface: int):
        """Find out whether a ray starts inside a solid.

        The mesh of a building, if made from voxels or smoothed, can lie a
        little in front of its own test surface. A ray from the surface then
        starts inside its own building. Such a start counts as outside if the
        ray leaves the solid soon.

        Parameters
        ----------
        c : float
            Cosine of the angle between the ray and the normal of the test
            surface.
        tolerance : float
            How far the mesh can lie in front of the test surface, in metres.
        near_surface : int
            Result of `_check_near_surface`. With 0, as for ground under a
            building, a start inside always counts as inside.

        Returns
        -------
        wp.vec3
            1 if the ray starts inside, else 0. Then the next crossing, as from
            `_check_next_event`.

        Notes
        -----
        At distance t, the ray is t * c in front of the plane of the test
        surface. A start inside counts as outside if the ray leaves the solid at
        most `tolerance` in front of the plane, and within `CHECK_START_REACH`
        times `tolerance` along the ray. That crossing is then passed over.
        """
        e = _check_next_event(mesh_id, o, d, 0.0, max_t)
        for _skip in range(8):
            if e[0] < 0.0 or e[0] > min_hit:
                break
            e = _check_next_event(mesh_id, o, d, _check_step(e[0], min_hit), max_t)
        inside = int(0)
        # If the first crossing leads out, the ray started inside.
        if e[0] >= 0.0 and e[1] > 0.5:
            if near_surface == 1 and e[0] * c <= tolerance and e[0] <= CHECK_START_REACH * tolerance:
                e = _check_next_event(mesh_id, o, d, _check_step(e[0], min_hit), max_t)
            else:
                inside = 1
        return wp.vec3(float(inside), e[0], e[1])

    @wp.func
    def _check_solid_blocks(mesh_id: wp.uint64, o: wp.vec3, d: wp.vec3, c: float, max_t: float,
                            min_hit: float, tolerance: float, near_surface: int):
        """Return 1 if a solid blocks a ray.

        This is so if the ray starts inside the solid, as judged by
        `_check_start`, or meets it later. The parameters are those of
        `_check_start`.
        """
        s = _check_start(mesh_id, o, d, c, max_t, min_hit, tolerance, near_surface)
        blocks = int(0)
        if s[0] > 0.5 or s[1] >= 0.0:
            blocks = 1
        return blocks

    @wp.kernel
    def mesh_visible_weight_kernel(
        mesh_id: wp.uint64,
        has_mesh: int,
        mesh_tolerance: float,
        clip_id: wp.uint64,
        has_clip: int,
        clip_tolerance: float,
        blocking_id: wp.uint64,
        has_blocking: int,
        blocking_tolerance: float,
        use_obstacles: int,
        obstacle_cells: wp.array(dtype=wp.uint8),
        north_rad: float,
        points: wp.array(dtype=wp.vec3),
        normals: wp.array(dtype=wp.vec3),
        directions: wp.array(dtype=wp.vec3),
        values: wp.array(dtype=float),
        use_cosine: int,
        sub_side: int,
        patch_cells: wp.array(dtype=wp.vec4),
        patch_ids: wp.array(dtype=int),
        d_start: int,
        d_end: int,
        origin_offset: float,
        eye_height: float,
        min_hit: float,
        max_t: float,
        out: wp.array(dtype=wp.float64),
    ):
        """Add up the values of the directions that each test point can see.

        A direction points to a position of the sun, or to a part of the sky or
        of a view. It is seen if the test surface faces it and nothing blocks
        the ray.

        Parameters
        ----------
        mesh_id, has_mesh, mesh_tolerance
            Closed mesh that blocks, 0 if there is none, and its tolerance as in
            `_check_start`. Its faces must point outwards, because their
            direction tells whether a ray enters or leaves.
        clip_id, has_clip, clip_tolerance
            The same for the maximum volume, if `mesh_id` is an envelope or
            massing made from it. The envelope is what the carving leaves of the
            maximum volume. The massing is a model of the floors placed in the
            envelope. Their meshes can reach beyond the maximum volume, because
            of voxels or smoothing. They therefore block only inside it.
        blocking_id, has_blocking, blocking_tolerance
            The same for context and terrain, which block also outside the
            maximum volume. They can be open, because any crossing with them
            blocks the ray.
        use_obstacles : int
            1 to test the far obstacles.
        obstacle_cells, north_rad
            As `cells` and `north_rad` in `_behind_obstacle`.
        points, normals : (P,) arrays of vec3
            Test points and their unit normals, pointing outwards.
        directions : array of vec3
            Unit vectors to the sun or the sky. If `sub_side` is above 1, they
            are read but not used, so the array must still have all its entries.
        values : array of float
            Value of each direction.
        use_cosine : int
            1 to multiply each value by the cosine of the angle of incidence.
        sub_side : int
            Above 1, direction k is sub-ray k % `sub_side`**2 of the patch
            `patch_ids`[k], as in `_sky_sub_ray_direction`. The place of a test
            point in `points` is its number, which determines its pseudo-random
            sub-rays. They are those of the carving only if the points are the
            same and in the same order.
        patch_cells : (V,) array of vec4
            Extent of each patch.
        patch_ids : array of int
            Sky patch of each direction.
        d_start, d_end : int
            First direction of this launch, and the one after its last.
        eye_height : float
            Above 0, a person stands on the test point. The rays start this far
            above it, in metres, and go in every direction. A start inside a
            solid is then always blocked, and the cosine is 1.
        out : (P,) array of float64
            Changed in place: the sum of each test point.

        Notes
        -----
        The function follows a ray from crossing to crossing, and keeps in
        memory whether it is inside the mesh and inside the maximum volume
        (`clip_id`). The ray is blocked as soon as it is inside both. If this
        has not happened after 127 crossings of the two meshes together, the
        mesh counts as not blocking.
        """
        i = wp.tid()
        n = normals[i]
        o = points[i] + n * origin_offset
        standing = int(0)
        if eye_height > 0.0:
            standing = 1
            o = points[i] + wp.vec3(0.0, 0.0, eye_height)
        near_mesh = int(0)
        near_clip = int(0)
        near_blocking = int(0)
        if has_mesh != 0 and standing == 0:
            near_mesh = _check_near_surface(mesh_id, o, n, mesh_tolerance)
        if has_clip != 0 and standing == 0:
            near_clip = _check_near_surface(clip_id, o, n, clip_tolerance)
        if has_blocking != 0 and standing == 0:
            near_blocking = _check_near_surface(blocking_id, o, n, blocking_tolerance)
        sub = sub_side * sub_side
        acc = wp.float64(0.0)
        for k in range(d_start, d_end):
            d = directions[k]
            if sub_side > 1:
                pid = patch_ids[k]
                d = _sky_sub_ray_direction(patch_cells[pid], sub_side, i, pid, k - (k // sub) * sub)
            c = wp.dot(n, d)
            if standing == 1:
                c = 1.0
            if c <= 0.0:
                continue
            if use_obstacles == 1:
                if _behind_obstacle(obstacle_cells, north_rad, d) == 1:
                    continue
            visible = int(1)
            if has_mesh != 0:
                sm = _check_start(mesh_id, o, d, c, max_t, min_hit, mesh_tolerance, near_mesh)
                in_mesh = int(sm[0])
                em = wp.vec2(sm[1], sm[2])
                # To save time, the maximum volume is not searched until the ray
                # is inside the mesh.
                clip_ready = 1 - has_clip
                in_clip = int(1)
                ec = wp.vec2(-1.0, 0.0)
                t_now = float(0.0)
                refresh_mesh = int(0)
                refresh_clip = int(0)
                for _event in range(128):
                    if in_mesh == 1 and clip_ready == 0:
                        sc = _check_start(clip_id, o, d, c, max_t, min_hit, clip_tolerance, near_clip)
                        in_clip = int(sc[0])
                        ec = wp.vec2(sc[1], sc[2])
                        clip_ready = 1
                        # Pass over its crossings up to the current place.
                        for _catch_up in range(64):
                            if ec[0] < 0.0 or ec[0] > t_now:
                                break
                            in_clip = 1 - int(ec[1])
                            ec = _check_next_event(clip_id, o, d, _check_step(ec[0], min_hit), max_t)
                    if in_mesh == 1 and in_clip == 1:
                        visible = 0
                        break
                    if refresh_mesh == 1:
                        em = _check_next_event(mesh_id, o, d, _check_step(em[0], min_hit), max_t)
                        refresh_mesh = 0
                    if refresh_clip == 1:
                        ec = _check_next_event(clip_id, o, d, _check_step(ec[0], min_hit), max_t)
                        refresh_clip = 0
                    # Go to the nearer of the two next crossings.
                    clip_next = clip_ready == 1 and has_clip != 0 and ec[0] >= 0.0
                    if em[0] >= 0.0 and (not clip_next or em[0] <= ec[0]):
                        t_now = em[0]
                        in_mesh = 1 - int(em[1])
                        refresh_mesh = 1
                    elif clip_next:
                        t_now = ec[0]
                        in_clip = 1 - int(ec[1])
                        refresh_clip = 1
                    else:
                        break
            if visible == 1 and has_blocking != 0:
                if _check_solid_blocks(blocking_id, o, d, c, max_t, min_hit, blocking_tolerance,
                                       near_blocking) == 1:
                    visible = 0
            if visible == 1:
                w = values[k]
                if use_cosine != 0:
                    w = w * c
                acc = acc + wp.float64(w)
        out[i] = out[i] + acc

    @wp.kernel
    def points_inside_mesh_kernel(
        mesh_id: wp.uint64,
        points: wp.array(dtype=wp.vec3),
        max_distance: float,
        inside: wp.array(dtype=wp.uint8),
    ):
        """Find which points are inside the solid of a mesh.

        Uses the generalised winding number of Jacobson et al. (2013), which
        also works for bodies that touch and for a mesh with small gaps.

        Parameters
        ----------
        mesh_id : wp.uint64
            Mesh built with `support_winding_number=True`. Without it, Warp uses
            another method and gives no warning.
        points : (N,) array of vec3
            Points to test.
        max_distance : float
            Must be larger than the distance from any point to the mesh. A point
            further away counts as outside.
        inside : (N,) array of uint8
            Result, 1 if the point is inside.

        Notes
        -----
        The winding number of a point is the solid angle of the whole surface
        seen from it, divided by 4 pi. Faces seen from their back count as
        positive, and faces seen from their front as negative. For a closed body
        it is 1 inside and 0 outside. A gap changes it only a little, so a value
        above 0.5 counts as inside. Warp computes an approximation of it.

        A test with a ray would be uncertain for the stacked floors of a
        building. The ray meets the top of one floor and the bottom of the next
        at the same distance, and finds only one of them.

        References
        ----------
        Jacobson, A., Kavan, L. and Sorkine-Hornung, O. (2013). Robust
        inside-outside segmentation using generalized winding numbers. ACM
        Transactions on Graphics 32(4), 1-12. doi:10.1145/2461912.2461916
        """
        i = wp.tid()
        q = wp.mesh_query_point_sign_winding_number(mesh_id, points[i], max_distance)
        if q.result and q.sign < 0.0:
            inside[i] = wp.uint8(1)
        else:
            inside[i] = wp.uint8(0)
