"""Compute the directions, solid angles and weights of the 145 sky patches.

The sky is divided into the 145 patches usually named after Tregenza (1987), as
Ladybug defines them. The weight of a patch is its share of the daylight or of
the heat lost to the sky. For solar energy, it is the energy that comes from the
patch.

Contents
--------
- Patches: `fetch_tregenza_patch_directions`, `tregenza_solid_angles` and
  `tregenza_patch_cells` give their centres, solid angles and extents.
- Sub-rays: `sub_ray_directions` spreads several rays over one patch.
  `patch_facing_margin` says how far behind a surface the centre of a patch can
  lie while a part of the patch is in front.
- Weights: `compute_EPW_based_weights` for daylight and the sun, and
  `compute_radiative_cooling_weights` for the heat lost to a clear sky.
- `sky_metric_patch_values`: contribution of each patch to a result that is
  given in percent of that of an open horizontal surface.

Conventions
-----------
Directions are x, y, z with z up. Shapes are given with V for sky patches and R
for rays. The patches come in rows from the horizon up, with 30, 30, 24, 24, 18,
12 and 6 patches, and the zenith patch is the last. In a row they run clockwise
from +Y. Solid angles are in steradians, solar energy is in kWh/m².

References
----------
Darula, S. and Kittler, R. (2002). CIE general sky standard defining luminance
distributions. Proceedings of eSim 2002, Montreal.
Tregenza, P. R. (1987). Subdivision of the sky hemisphere for luminance
measurements. Lighting Research and Technology 19(1), 13-14.
doi:10.1177/096032718701900103
"""

import os
import subprocess
import tempfile

import numpy as np
import torch

from ..compute_device import resolve_compute_device
from ..hash_constants import LOWBIAS32_M1, LOWBIAS32_M2, SUB_RAY_SEED
from typing import TYPE_CHECKING, Sequence
import math
from urbansolarcarver.session import session_cache
from urbansolarcarver.run_context import report_issue
from urbansolarcarver.settings.site_location import solar_irradiance_wea_at
from urbansolarcarver.settings.weather_file import read_weather_file

if TYPE_CHECKING:
    from ladybug.viewsphere import ViewSphere
    from urbansolarcarver.settings.site_location import SiteLocation

# Ladybug is imported at the first use, to import this module without it.
_view_sphere = None
_sky_matrix_cls = None

# Shares of red, green and blue in the total solar energy, as in Ladybug's
# SkyMatrix.
_COLOUR_SHARES = np.array([0.265074126, 0.670114631, 0.064811243])

# Range of dew points in °C in which Berdahl and Martin (1984) expect their
# formula to be useful. Their data were monthly means from -13 to 24.
_DEW_POINT_RANGE = (-20, 30)

def _load_view_sphere() -> "ViewSphere":
    """Return the Ladybug ViewSphere, which is created once."""
    global _view_sphere
    if _view_sphere is None:
        from ladybug.viewsphere import ViewSphere
        _view_sphere = ViewSphere()
    return _view_sphere

def gendaymtx_path() -> str:
    """Return the path of the program gendaymtx in the pyradiance package.

    gendaymtx is the part of Radiance that computes the sky matrix. This is the
    radiation from each sky patch, for each hour or as a mean over many hours. A
    Radiance installed on the computer is not used.

    Raises
    ------
    RuntimeError
        If pyradiance or its gendaymtx is missing.
    """
    import importlib.util
    from pathlib import Path

    spec = importlib.util.find_spec("pyradiance")
    if spec is None or spec.origin is None:
        raise RuntimeError("Solar energy and Solar heating need the pyradiance package, which brings Radiance's gendaymtx; "
                           "it is not installed. Run the setup again, or: pip install pyradiance")
    program = Path(spec.origin).parent / "bin" / ("gendaymtx.exe" if os.name == "nt" else "gendaymtx")
    if not program.is_file():
        raise RuntimeError(f"pyradiance is installed but has no gendaymtx at {program}; reinstall it: "
                           "pip install --force-reinstall pyradiance")
    return str(program)


def _gendaymtx_output(options: list, wea_file: str) -> bytes:
    """Run gendaymtx on a weather file and return what it writes.

    Raises
    ------
    RuntimeError
        If gendaymtx is missing or fails.
    """
    gendaymtx = gendaymtx_path()
    completed = subprocess.run([gendaymtx, *options, wea_file], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if completed.returncode != 0:
        raise RuntimeError(f"gendaymtx ({gendaymtx}) failed with exit code {completed.returncode}: "
                           f"{completed.stderr.decode(errors='replace').strip()}")
    return completed.stdout


# The number of header lines that SkyMatrix._parse_mtx_data skips.
_LADYBUG_HEADER_LINES = 8


def _with_ladybug_header(output: bytes) -> bytes:
    """Return the output of gendaymtx with a header that Ladybug can skip.

    Ladybug always skips 8 header lines, but newer versions of Radiance write 9.
    Ladybug would then read the ground patch as the first sky patch, and every
    value would move one patch along.

    Parameters
    ----------
    output : bytes
        What gendaymtx printed.

    Returns
    -------
    bytes
        8 empty lines, then the ground patch and the sky patches as they were.

    Raises
    ------
    RuntimeError
        If `output` has no Radiance header.
    """
    lines = output.split(b"\n")
    # The header ends at the first empty line.
    end = next((index for index, line in enumerate(lines) if line.strip() == b""), None)
    if end is None or not lines[0].startswith(b"#?RADIANCE"):
        raise RuntimeError("gendaymtx's output has no Radiance header; its first bytes: " + repr(output[:80]))
    return b"\n".join([b""] * _LADYBUG_HEADER_LINES + lines[end + 1:])


def _load_sky_matrix() -> type:
    """Return a Ladybug SkyMatrix class whose sky is turned to a given north.

    Ladybug's own class always computes the patch values for a north along +Y,
    so its user has to turn the patches. Here the patches stay fixed in the axes
    of the model, so the sky is turned instead.
    """
    global _sky_matrix_cls
    if _sky_matrix_cls is None:
        from ladybug_radiance.skymatrix import SkyMatrix

        class TurnedSkyMatrix(SkyMatrix):
            __slots__ = ()

            def _run_gendaymtx(self, wea_file, wea_duration):
                # Ladybug calls this method by its name. It replaces the one of
                # SkyMatrix.
                density = 2 if self.high_density else 1
                values = []
                # -d gives the sun only and -s the sky only. -O1 gives solar
                # energy instead of light, -A the mean over all hours. -r turns
                # the sky, and counts counterclockwise like Ladybug's north.
                for component in ('-d', '-s'):
                    output = _gendaymtx_output(
                        ['-m', str(density), component, '-O1', '-A', '-r', str(float(self.north))], wea_file)
                    values.append(self._parse_mtx_data(_with_ladybug_header(output), wea_duration, density))
                return values[0], values[1]

        _sky_matrix_cls = TurnedSkyMatrix
    return _sky_matrix_cls

def _summed_patch_irradiance(sky_matrix, expected_patches: int, dtype) -> np.ndarray:
    """Return the direct plus diffuse solar energy of each patch.

    Parameters
    ----------
    sky_matrix : SkyMatrix
        Its attribute `folder`, where Ladybug writes its files, is changed.
    expected_patches : int
    dtype : NumPy dtype

    Returns
    -------
    (expected_patches,) array
        In kWh/m². Negative values count as 0.

    Raises
    ------
    RuntimeError
        If Ladybug returns another number of patches.
    """
    # Ladybug writes the weather of a city always to the same file. Two
    # computations at the same time could read each other's file, so each gets a
    # folder of its own.
    with tempfile.TemporaryDirectory(prefix="usc_sky_matrix_") as folder:
        sky_matrix.folder = folder
        direct = np.clip(np.asarray(sky_matrix.direct_values, dtype=dtype), 0.0, None)
        diffuse = np.clip(np.asarray(sky_matrix.diffuse_values, dtype=dtype), 0.0, None)
    summed = direct + diffuse
    if summed.shape[0] != expected_patches:
        raise RuntimeError(
            f"SkyMatrix returned {summed.shape[0]} patches, "
            f"expected {expected_patches}"
        )
    return summed

@session_cache("{args[0]}")
def fetch_tregenza_patch_directions(
    device: torch.device
) -> torch.Tensor:
    """Return the unit vectors to the centres of the 145 sky patches.

    Parameters
    ----------
    device : torch.device

    Returns
    -------
    (145, 3) float32 torch.Tensor
        Later calls can return the same tensor, so do not change its values.
    """
    sphere = _load_view_sphere()
    vecs = sphere.tregenza_dome_vectors
    coords = np.array([[v.x, v.y, v.z] for v in vecs], dtype=np.float32)
    return torch.from_numpy(coords).to(device)

def tregenza_solid_angles() -> np.ndarray:
    """Return the solid angle of each of the 145 sky patches.

    Returns
    -------
    (145,) float64 array
        In steradians.
    """
    from ladybug.viewsphere import ViewSphere
    # ViewSphere.tregenza_solid_angles is not used: after a call to
    # reinhart_solid_angles it returns those 577 values instead (seen in
    # ladybug-core 0.45).
    counts = ViewSphere.TREGENZA_PATCHES_PER_ROW + (1,)
    return np.repeat(np.asarray(ViewSphere.TREGENZA_COEFFICIENTS, dtype=np.float64),
                     counts)


@session_cache("{args[0]}")
def fetch_tregenza_patch_solid_angles(
    device: torch.device
) -> torch.Tensor:
    """Return `tregenza_solid_angles` as a float32 tensor.

    Parameters
    ----------
    device : torch.device

    Returns
    -------
    (145,) float32 torch.Tensor
        Later calls can return the same tensor, so do not change its values.
    """
    arr = tregenza_solid_angles().astype(np.float32)
    return torch.from_numpy(arr).to(device)


def tregenza_patch_cells() -> np.ndarray:
    """Return the extent of each of the 145 sky patches.

    The extent is given in the sine of the altitude and in the azimuth. Equal
    steps of these two divide a patch into parts of equal solid angle.

    Returns
    -------
    (145, 4) float64 array
        Sine of the lowest and of the highest altitude, then the smallest and
        the largest azimuth in radians, clockwise from +Y.
    """
    from ladybug.viewsphere import ViewSphere
    rows = ViewSphere.TREGENZA_PATCHES_PER_ROW
    # Each of the 7 rows is 12 degrees high. The zenith patch begins at 84.
    band = math.radians(90.0 / 7.5)
    centres = np.asarray(fetch_tregenza_patch_directions(torch.device("cpu")), dtype=np.float64)
    cells = np.empty((len(centres), 4), dtype=np.float64)
    patch = 0
    for row, count in enumerate(rows):
        width = 2.0 * math.pi / count
        az = np.arctan2(centres[patch:patch + count, 0], centres[patch:patch + count, 1])
        cells[patch:patch + count] = np.stack([
            np.full(count, math.sin(row * band)), np.full(count, math.sin((row + 1) * band)),
            az - width / 2.0, az + width / 2.0], axis=1)
        patch += count
    cells[patch] = (math.sin(len(rows) * band), 1.0, 0.0, 2.0 * math.pi)
    return cells


@session_cache("{args[0]}")
def fetch_tregenza_patch_cells(device: torch.device) -> torch.Tensor:
    """Return `tregenza_patch_cells` as a float32 tensor.

    Parameters
    ----------
    device : torch.device

    Returns
    -------
    (145, 4) float32 torch.Tensor
        Later calls can return the same tensor, so do not change its values.
    """
    return torch.from_numpy(tregenza_patch_cells().astype(np.float32)).to(device)


def patch_facing_margin(cells: np.ndarray, centres: np.ndarray) -> float:
    """Return the sine of the largest angle between a patch centre and its edge.

    A surface can see a part of a patch whose centre lies behind the surface.
    This is possible only if the dot product of the surface normal and the
    centre is larger than minus this value.

    Parameters
    ----------
    cells : (V, 4) array
        Extent of each patch, from `tregenza_patch_cells`, or of each view cell
        (see Background in envelope/carving.py).
    centres : (V, 3) array
        Directions of the patch centres.

    Returns
    -------
    float
        One value for all patches. It is 0.158 (9.1 degrees) for the 145
        patches.
    """
    # 33 points along each of the four edges.
    t = np.linspace(0.0, 1.0, 33)
    worst = 0.0
    for (s0, s1, a0, a1), c in zip(cells, centres):
        sin_alt = np.concatenate([np.full_like(t, s0), np.full_like(t, s1), s0 + t * (s1 - s0), s0 + t * (s1 - s0)])
        az = np.concatenate([a0 + t * (a1 - a0), a0 + t * (a1 - a0), np.full_like(t, a0), np.full_like(t, a1)])
        cos_alt = np.sqrt(np.clip(1.0 - sin_alt ** 2, 0.0, None))
        edge = np.stack([cos_alt * np.sin(az), cos_alt * np.cos(az), sin_alt], axis=1)
        cos_angle = np.clip(edge @ (c / np.linalg.norm(c)), -1.0, 1.0)
        worst = max(worst, float(np.arccos(cos_angle.min())))
    return math.sin(worst)


def _lowbias32(x: np.ndarray) -> np.ndarray:
    """Return the integer hash lowbias32 (Chris Wellons) of uint32 numbers.

    It turns numbers that follow each other into numbers that look random.
    Source: https://github.com/skeeto/hash-prospector
    """
    x = np.asarray(x, dtype=np.uint32).copy()
    # The products overflow on purpose and keep 32 bits, as in warp_kernels.py.
    x ^= x >> np.uint32(16)
    x *= np.uint32(LOWBIAS32_M1)
    x ^= x >> np.uint32(15)
    x *= np.uint32(LOWBIAS32_M2)
    x ^= x >> np.uint32(16)
    return x


def sub_ray_directions(point_ids, patch_ids, side: int, cells: np.ndarray) -> np.ndarray:
    """Return the directions of the sub-rays that replace each ray to a patch.

    Uses stratified sampling: a patch is divided into side x side parts of equal
    solid angle, and each part gets one direction at a pseudo-random place.

    `_sky_sub_ray_direction` in warp_kernels.py computes the same directions for
    the ray tracing, and has to change together with this function.

    Parameters
    ----------
    point_ids, patch_ids : (R,) int arrays
        Test point and sky patch of each ray.
    side : int
        Parts per side of a patch, at most 16. With more than 256 parts,
        neighbouring patches would share pseudo-random numbers.
    cells : (V, 4) array
        Extent of each patch, from `tregenza_patch_cells`.

    Returns
    -------
    (R * side², 3) float64 array
        The sub-ray in part k of ray r is in row r * side² + k. The parts are
        counted along the azimuth first, then upwards.

    Notes
    -----
    The places come from a hash of the test point, the patch and the part. A run
    can therefore be repeated exactly. Different points get different places,
    because equal ones would leave the same gaps between the rays of all points.
    """
    point_ids = np.asarray(point_ids, dtype=np.int64)
    patch_ids = np.asarray(patch_ids, dtype=np.int64)
    sub = side * side
    k = np.tile(np.arange(sub, dtype=np.int64), len(point_ids))
    pts = np.repeat(point_ids, sub)
    pids = np.repeat(patch_ids, sub)
    h = _lowbias32(pts.astype(np.uint32) ^ np.uint32(SUB_RAY_SEED))
    # With up to 256 parts per patch, this number is different for every part of
    # every patch.
    h = _lowbias32(h ^ (pids * 256 + k).astype(np.uint32))
    # u and v are the place in the part, from 0 up to but not including 1.
    u = (h >> np.uint32(8)).astype(np.float64) / 16777216.0
    h = _lowbias32(h)
    v = (h >> np.uint32(8)).astype(np.float64) / 16777216.0
    c = np.asarray(cells, dtype=np.float64)[pids]
    sin_alt = c[:, 0] + (k // side + u) / side * (c[:, 1] - c[:, 0])
    az = c[:, 2] + (k % side + v) / side * (c[:, 3] - c[:, 2])
    cos_alt = np.sqrt(np.clip(1.0 - sin_alt ** 2, 0.0, None))
    return np.stack([cos_alt * np.sin(az), cos_alt * np.cos(az), sin_alt], axis=1)

def sky_emissivity_deficit(dewpoint_celsius: float, bliss_k: float, cos_zenith) -> np.ndarray:
    """Return 1 minus the emissivity of the clear sky in the given directions.

    This is the share of the long-wave emission of a black surface at air
    temperature that the sky does not send back. It is equations 1 and 2 of
    `compute_radiative_cooling_weights`.

    Parameters
    ----------
    dewpoint_celsius : float
        Outdoor dew point in °C.
    bliss_k : float
        Diffusivity factor of the atmosphere, k in equation 2.
    cos_zenith : float or array
        Cosines of the zenith angles. Values under 0.001 count as 0.001, to
        avoid a division by zero.

    Returns
    -------
    float64 array
    """
    x = dewpoint_celsius / 100.0
    eps_global = min(max(0.758 + 0.521 * x + 0.625 * x * x, 0.0), 0.999)
    cos_zen = np.maximum(np.asarray(cos_zenith, dtype=np.float64), 1e-3)
    return np.power(1.0 - eps_global, 1.0 / (bliss_k * cos_zen))


def sky_metric_patch_values(metric: str, rays_per_patch: int, dew_point_celsius: float,
                            bliss_k: float) -> "tuple[np.ndarray, float]":
    """Return the contribution of each sky patch to a metric, and its scale.

    Multiply each value by the cosine of incidence, add those of the patches
    that a surface sees, and multiply by the scale. The result is a percentage
    of the sum for an open horizontal surface.

    Parameters
    ----------
    metric : {'sky_component', 'cooling_sky', 'sky_view'}
        Light from the CIE overcast sky, heat lost to the clear sky, or the sky
        view factor.
    rays_per_patch : int
        1 or the number of sub-rays.
    dew_point_celsius, bliss_k : float
        For `cooling_sky` only, see `sky_emissivity_deficit`.

    Returns
    -------
    values : (145,) float64 array
        Without the cosine of incidence.
    scale : float

    Raises
    ------
    ValueError
        If `metric` is another one.

    Notes
    -----
    With omega the solid angle of the patch and alpha the altitude of its
    centre:

        sky_component   omega * (1 + 2 sin(alpha)) / 3
        cooling_sky     omega * (1 - emissivity of the sky)
        sky_view        omega / pi

    The factor (1 + 2 sin(alpha)) / 3 is the luminance of the CIE overcast sky
    relative to the zenith (Darula and Kittler 2002, equation 1).
    """
    cells = tregenza_patch_cells()
    solid_angles = (cells[:, 1] - cells[:, 0]) * (cells[:, 3] - cells[:, 2])
    sin_alt = np.array([v.z for v in _load_view_sphere().tregenza_dome_vectors], dtype=np.float64)
    if metric == "sky_component":
        values = solid_angles * (1.0 + 2.0 * sin_alt) / 3.0
    elif metric == "cooling_sky":
        values = solid_angles * sky_emissivity_deficit(dew_point_celsius, bliss_k, sin_alt)
    elif metric == "sky_view":
        values = solid_angles / math.pi
    else:
        raise ValueError(f"sky_metric_patch_values: '{metric}' is not a percentage of a horizontal surface's sky")
    # One ray goes to the centre of the patch. Sub-rays are spread evenly over
    # its solid angle, so their mean sine is halfway between the two edges.
    horizontal_cosine = sin_alt if math.isqrt(rays_per_patch) == 1 else (cells[:, 0] + cells[:, 1]) / 2.0
    return values, 100.0 / float(np.sum(values * horizontal_cosine))


def compute_radiative_cooling_weights(
    dewpoint_celsius: float,
    bliss_k: float,
    device: torch.device,
    min_elevation_deg: float = 0.0,
) -> torch.Tensor:
    """Return the radiative cooling weight of each of the 145 sky patches.

    Weights the sky by the net long-wave loss of a horizontal black surface at
    air temperature to a clear sky. A fit on the dew point gives the emissivity
    of the whole sky, and a plane-parallel atmosphere gives its value in each
    direction.

    Parameters
    ----------
    dewpoint_celsius : float
        Outdoor dew point in °C. A value outside -20 to 30 °C is reported.
    bliss_k : float
        Diffusivity factor of the atmosphere, k in equation 2. Must be positive.
    device : torch.device
        Device of the returned tensor.
    min_elevation_deg : float
        Lowest altitude that counts, in degrees above the horizon. A patch whose
        centre is lower gets weight 0. Only the sky above this angle is then
        protected, as with the obstruction angles of daylight codes. This is a
        design choice, not part of the physics.

    Returns
    -------
    (145,) float32 torch.Tensor
        Shares of the total, which sum to 1.

    Raises
    ------
    ValueError
        If `bliss_k` is not positive, or `min_elevation_deg` leaves no patch.

    Notes
    -----
    The emissivity of the whole clear sky, with x = dew point / 100, limited
    to 0.999:

        eps = 0.758 + 0.521 x + 0.625 x²                        (1)

    The path through the atmosphere grows as 1 / cos(theta), with theta the
    zenith angle, so the sky is most transparent at the zenith:

        1 - eps(theta) = (1 - eps) ^ (1 / (k cos(theta)))       (2)

    The weight of a patch with solid angle omega, before the division by the
    sum:

        w = cos(theta) / pi * omega * (1 - eps(theta))          (3)

    Equation 3 holds only for a horizontal surface that faces up. Clouds are
    not included.

    The form of equation 1 is from Berdahl and Martin (1984), with the
    recalibrated coefficients of Li et al. (2017, Table 6). Equation 2 is
    credited to Bliss (1961).

    References
    ----------
    Berdahl, P. and Martin, M. (1984). Emissivity of clear skies. Solar
    Energy 32(5), 663-664.
    Bliss, R. W. (1961). Atmospheric radiation near the surface of the
    ground. Solar Energy 5(3), 103-120.
    Li, M., Jiang, Y. and Coimbra, C. F. M. (2017). On the determination of
    atmospheric longwave irradiance under all-sky conditions. Solar Energy
    144, 40-48.
    """
    if bliss_k <= 0.0:
        raise ValueError(
            f"bliss_k must be positive (typical range 1.5–2.0), got {bliss_k}"
        )
    lowest, highest = _DEW_POINT_RANGE
    if not lowest <= dewpoint_celsius <= highest:
        report_issue(
            "dew_point_outside_fit",
            f"Dew point {dewpoint_celsius:.1f} °C is outside the range of the sky emissivity formula "
            f"({lowest} to {highest} °C); radiative cooling weights may be inaccurate.",
            dew_point_celsius=f"{dewpoint_celsius:.1f}",
            lowest_celsius=f"{lowest}", highest_celsius=f"{highest}",
        )
    # Equation 1. The limit of 0.999 keeps 1 - eps positive for equation 2.
    x = torch.as_tensor(dewpoint_celsius / 100.0, dtype=torch.float32, device=device)
    eps_global = 0.758 + 0.521 * x + 0.625 * x * x
    eps_global = torch.clamp(eps_global, min=0.0, max=0.999)
    dirs = fetch_tregenza_patch_directions(device)
    solid_angles = fetch_tregenza_patch_solid_angles(device)
    # The minimum avoids a division by zero in equation 2. It changes no patch,
    # because the lowest centre is about 6 degrees above the horizon.
    cos_zen = dirs[:, 2].clamp(min=1e-3)

    # Equation 2.
    eps_dir = 1.0 - torch.pow((1.0 - eps_global), 1.0 / (bliss_k * cos_zen))

    # Equation 3.
    view_factor = cos_zen / math.pi
    raw = view_factor * (1.0 - eps_dir) * solid_angles

    if min_elevation_deg > 0.0:
        elevation_deg = torch.rad2deg(torch.asin(dirs[:, 2].clamp(-1.0, 1.0)))
        raw = torch.where(elevation_deg >= min_elevation_deg, raw,
                          torch.zeros_like(raw))
        if not (raw > 0.0).any():
            raise ValueError(
                f"min_sky_elevation_deg={min_elevation_deg:g} excludes every "
                f"sky patch (highest Tregenza patch center is at 90°). "
                f"Lower the cutoff."
            )

    total = raw.sum()
    if total <= 0.0:
        # Every patch gets the same weight if 1 - eps_dir is rounded to 0 for
        # all of them, for example with a dew point of 14 °C and k = 0.1.
        return torch.full_like(raw, fill_value=1.0 / raw.numel())
    return (raw / total).to(torch.float32)

def _hourly_patch_energy(epw_path: str, lb_north: float, expected_patches: int,
                         site: "SiteLocation | None" = None) -> np.ndarray:
    """Return the solar energy of each patch in each hour of the year.

    Parameters
    ----------
    epw_path : str
        Weather file.
    lb_north : float
        North in degrees counterclockwise from +Y, as in Ladybug.
    expected_patches : int
    site : SiteLocation, optional
        Location for which the sun and the sky are computed. None means that of
        the weather file. The radiation always comes from the file.

    Returns
    -------
    (expected_patches, 8760) float64 array
        Direct plus diffuse energy in kWh/m². Negative values count as 0.

    Raises
    ------
    RuntimeError
        If gendaymtx fails or returns another number of patches.
    """
    wea = solar_irradiance_wea_at(epw_path, site)
    energy = np.zeros((expected_patches, 8760))
    with tempfile.TemporaryDirectory(prefix="usc_sky_matrix_") as folder:
        wea_file = os.path.join(folder, "sky.wea")
        wea.write(wea_file)
        for component in ("-d", "-s"):
            # Without -A, gendaymtx returns every hour. -of writes binary
            # numbers, which are faster to read than text.
            output = _gendaymtx_output(["-m", "1", component, "-O1", "-of", "-r", str(float(lb_north))], wea_file)
            _, _, numbers = output.partition(b"\n\n")
            colours = np.frombuffer(numbers, dtype=np.float32)
            if colours.size != (expected_patches + 1) * 8760 * 3:
                raise RuntimeError(f"gendaymtx returned {colours.size} values for {expected_patches} patches and 8760 hours")
            # The first patch is the ground.
            sky = colours.reshape(expected_patches + 1, 8760, 3)[1:]
            energy += np.clip(sky @ _COLOUR_SHARES, 0.0, None)
    # Convert W/m² per steradian, over one hour, to kWh/m².
    return energy * tregenza_solid_angles()[:, None] / 1000.0


def _period_mask(hoys_list) -> np.ndarray:
    """Return 8760 values, 1 for the hours of the period and 0 for others."""
    mask = np.zeros(8760)
    for h in hoys_list:
        if int(h) < 8760:
            mask[int(h)] = 1.0
    return mask


def _report_no_sun(mode: str) -> None:
    """Report that there is no solar radiation in the hours that count.

    For irradiance these are the hours of the period. For benefit they are only
    those hours of it in which the sun is useful.
    """
    report_issue(
        "zero_patch_weights",
        f"{mode} mode: the weather file has no solar radiation in the hours that count, so all patch weights are zero "
        f"and nothing is carved. Change the analysis period.",
        cause="no_sun",
    )


def _simulated_patch_weights(epw_path: str, benefit, harm, hoys_list, lb_north: float, expected_patches: int,
                             include_harm: bool, site: "SiteLocation | None" = None) -> np.ndarray:
    """Return the benefit weights of the patches from simulated hourly weights.

    This is the formula of `compute_EPW_based_weights` for the mode benefit with
    `simulated_weights`.

    Parameters
    ----------
    epw_path : str
        Weather file.
    benefit, harm : (8760,) arrays
        How much the sun of each hour helps to heat a typical room, and how much
        it overheats the room, from 0 to 1.
    hoys_list : list
        Hours of the period.
    lb_north : float
        North in degrees counterclockwise from +Y, as in Ladybug.
    expected_patches : int
    include_harm : bool
        Subtract the harm. Negative results become 0.
    site : SiteLocation, optional
        Location for which the sun and the sky are computed. None means that of
        the weather file. The radiation always comes from the file.

    Returns
    -------
    (expected_patches,) float64 array
        In kWh/m². If all are 0, the reason is reported.
    """
    period = _period_mask(hoys_list)
    w_ben = np.asarray(benefit, dtype=np.float64) * period
    if not w_ben.any():
        report_issue(
            "zero_patch_weights",
            "benefit mode (simulated_weights_path): the artifact's benefit "
            "weights are zero everywhere in the analysis period, so "
            "all patch weights are zero and the carve will be "
            "degenerate. Widen the period or check the artifact.",
            cause="no_benefit",
        )
        return np.zeros(expected_patches)
    energy = _hourly_patch_energy(epw_path, lb_north, expected_patches, site)
    weights = energy @ w_ben
    if not weights.any():
        _report_no_sun("benefit")
        return weights
    if include_harm:
        weights = np.clip(weights - energy @ (np.asarray(harm, dtype=np.float64) * period), 0.0, None)
        if not weights.any():
            report_issue(
                "zero_patch_weights",
                "benefit mode (simulated_weights_path, include_harm): "
                "harm exceeds benefit for every sky patch, so all "
                "weights are zero and the carve will be "
                "degenerate.",
                cause="harm_exceeds_benefit",
            )
    return weights


def compute_EPW_based_weights(
    mode: str,
    epw_path: str,
    hoys: Sequence[float],
    device: torch.device = None,
    balance_temperature: float = 15.0,
    balance_offset: float = 2.0,
    north: float = 0.0,
    include_harm: bool = False,
    simulated_weights: "tuple | None" = None,
    site: "SiteLocation | None" = None,
) -> torch.Tensor:
    """Return the weight of each of the 145 sky patches for one of four modes.

    The carving removes first the voxels that block the most weight. The weights
    come from the CIE overcast sky, or from the direct and diffuse irradiance of
    the chosen hours, with a Perez sky.

    Parameters
    ----------
    mode : {'time-based', 'daylight', 'irradiance', 'benefit'}
        What the weights stand for: daylight, solar energy (irradiance), or the
        solar energy that helps to heat a building (benefit). In time-based,
        which counts hours of sun, all weights are 1. Capitals and spaces around
        the word are ignored.
    epw_path : str
        Weather file. Needed for irradiance and benefit.
    hoys : sequence of float
        Hours of the year, 0 to 8759. Needed for irradiance and benefit.
    device : torch.device, optional
        Without it, `resolve_compute_device` chooses.
    balance_temperature : float
        Balance point of a building in °C, for benefit: the outdoor temperature
        below which it needs heat, so that the sun is useful. Above it the sun
        is harmful, because it overheats the building.
    balance_offset : float
        Half the width of the neutral band around `balance_temperature`, in K,
        for benefit. In this band the sun is neither useful nor harmful.
    north : float
        Direction of north in degrees clockwise from +Y. The patches stay in the
        axes of the model, and the sky turns.
    include_harm : bool
        For benefit. Subtract the energy of the harmful hours. Experimental.
    simulated_weights : tuple of two (8760,) arrays, optional
        For benefit. Two series, from 0 to 1: how much the sun of each hour
        helps to heat a typical room, and how much it overheats the room. The
        module `typical_room/simulated_weights.py` computes them. They replace
        the balance temperature.
    site : SiteLocation, optional
        Location for which the sun and the sky are computed. None means that of
        the weather file. The radiation always comes from the file.

    Returns
    -------
    (145,) float32 torch.Tensor
        Never negative. Daylight weights sum to 1. Those of irradiance and
        benefit are in kWh/m² on a plane that faces the patch. If the
        weights of irradiance or benefit are all 0, the reason is reported.

    Raises
    ------
    TypeError
        If `mode` is not a text or is empty.
    FileNotFoundError
        If a needed weather file does not exist.
    ValueError
        If `mode` is unknown, or if needed hours are missing or outside 0 to
        8759.
    RuntimeError
        If gendaymtx is missing or fails, or returns no valid sky.

    Notes
    -----
    With omega the solid angle of a patch and theta the zenith angle of its
    centre:

        time-based   w = 1 (the carving does not use it)
        daylight     w = omega * (1 + 2 cos(theta)) / 3, divided by the sum
        irradiance   w = sum over the hours of (direct + diffuse)
        benefit      the same sum over the hours in which the sun is useful

    The factor (1 + 2 cos(theta)) / 3 is the luminance of the CIE overcast sky
    relative to the zenith (Darula and Kittler 2002, equation 1).

    Direct is the direct normal irradiance of the weather file, which gendaymtx
    divides between the four patches nearest to the sun. Diffuse is its diffuse
    irradiance, spread over the sky by the model of Perez et al. (1993). Both
    already include the solid angle. The diffuse values give the horizontal
    irradiance of the file only if each is multiplied by cos(theta) before they
    are added up.

    With `include_harm`, the sum over the harmful hours is subtracted. The
    result then depends on how much of the summer the period contains. Negative
    weights become 0. Otherwise a patch with more harm than benefit would lower
    the score that a voxel gets from other patches.

    With `simulated_weights`, the energy of each hour in each patch is
    multiplied by the benefit or harm of the hour. The sky is computed first,
    from the full irradiance, because the Perez distribution depends on it.

    References
    ----------
    Perez, R., Seals, R. and Michalsky, J. (1993). All-weather model for sky
    luminance distribution: preliminary configuration and validation. Solar
    Energy 50(3), 235-245. doi:10.1016/0038-092X(93)90017-I
    """
    device = resolve_compute_device(device)

    if not isinstance(mode, str) or not mode.strip():
        raise TypeError(f"mode must be a non-empty string, got {mode!r}")

    # Ladybug counts north counterclockwise.
    lb_north = -float(north)

    key = mode.strip().lower()
    P = fetch_tregenza_patch_directions(device).shape[0]


    if key == 'time-based':
        return torch.ones(P, device=device)

    if key == 'daylight':
        dirs = fetch_tregenza_patch_directions(device)
        angles = fetch_tregenza_patch_solid_angles(device)
        cosz = dirs[:, 2].clamp(min=0.0)
        overcast_brightness = angles * (1.0 + 2.0 * cosz) / 3.0
        return overcast_brightness / overcast_brightness.sum()
    
    if key in ('irradiance', 'benefit'):
        if not epw_path or not os.path.isfile(epw_path):
            raise FileNotFoundError(
                f"compute_EPW_based_weights: EPW file required for mode "
                f"'{key}', got {epw_path!r}"
            )
        hoys_list = list(hoys) if hoys is not None else []
        if not hoys_list:
            raise ValueError(f"mode '{key}' requires a non-empty hoys sequence")
        # Leap years are not supported.
        if not all(0 <= idx <= 8759 for idx in hoys_list):
            raise ValueError("Hour-of-year indices must lie between 0 and 8759.")

    if key == 'irradiance':
        SkyMatrix = _load_sky_matrix()

        wea = solar_irradiance_wea_at(epw_path, site)
        sky = SkyMatrix.from_components(
            wea.location,
            wea.direct_normal_irradiance,
            wea.diffuse_horizontal_irradiance,
            hoys=hoys,
            north=lb_north,
            high_density=False,
        )
        weights = _summed_patch_irradiance(sky, P, np.float32)
        if not weights.any():
            _report_no_sun(key)
        return torch.from_numpy(weights).to(device)

    if key == 'benefit':
        weather = read_weather_file(epw_path)

        if simulated_weights is not None:
            weights_np = _simulated_patch_weights(epw_path, *simulated_weights, hoys_list, lb_north, P, include_harm, site)
            return torch.from_numpy(weights_np.astype(np.float32)).to(device)

        dry_bulb = weather.dry_bulb_temperature()
        t_cutoff = float(balance_temperature) - float(balance_offset)
        cold_hoys = [
            h for h in hoys_list
            if int(h) < len(dry_bulb) and dry_bulb[int(h)] < t_cutoff
        ]
        # Ladybug would take an empty list of hours as the whole year, here and
        # for the hot hours below.
        if not cold_hoys:
            report_issue(
                "zero_patch_weights",
                f"benefit mode: no hours in the analysis period are below "
                f"balance_temperature - balance_offset = {t_cutoff:g} °C, "
                f"so all patch weights are zero and the carve will be "
                f"degenerate. Widen the analysis period or check "
                f"balance_temperature.",
                cause="no_cold_hours",
            )
            return torch.zeros(P, device=device)

        SkyMatrix = _load_sky_matrix()
        wea = solar_irradiance_wea_at(epw_path, site)

        def _cumulative_patch_matrix(sel_hoys):
            sky = SkyMatrix.from_components(
                wea.location,
                wea.direct_normal_irradiance,
                wea.diffuse_horizontal_irradiance,
                hoys=sel_hoys, north=lb_north, high_density=False,
            )
            return _summed_patch_irradiance(sky, P, np.float32)

        weights_np = _cumulative_patch_matrix(cold_hoys)
        if not weights_np.any():
            _report_no_sun(key)
            return torch.from_numpy(weights_np).to(device)

        if include_harm:
            t_hot = float(balance_temperature) + float(balance_offset)
            hot_hoys = [
                h for h in hoys_list
                if int(h) < len(dry_bulb) and dry_bulb[int(h)] > t_hot
            ]
            if hot_hoys:
                weights_np = np.clip(
                    weights_np - _cumulative_patch_matrix(hot_hoys), 0.0, None
                )
                if not weights_np.any():
                    report_issue(
                        "zero_patch_weights",
                        "benefit mode (include_harm=true): hot-hour harm "
                        "exceeds cold-hour benefit for every sky patch, so all "
                        "weights are zero and the carve will be degenerate. "
                        "Narrow the analysis period or use "
                        "include_harm=false.",
                        cause="harm_exceeds_benefit",
                    )

        return torch.from_numpy(weights_np).to(device)

    raise ValueError(f"Unsupported weighting mode '{mode}' requested.")
