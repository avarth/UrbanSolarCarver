"""
UrbanSolarCarver Sky Patch Weighting Module

Generates sky-patch direction vectors, solid angles, and per-patch weight
distributions for the voxel carving pipeline. P = 145 Tregenza patches.

Core Functions
--------------
1. fetch_tregenza_patch_directions(device) → torch.Tensor
   Lazily loads a Ladybug ViewSphere and returns a (P×3) tensor of unit
   vectors for the P Tregenza sky patches.

2. fetch_tregenza_patch_solid_angles(device) → torch.Tensor
   Returns a length-P tensor of solid angles (steradians) per patch.

   tregenza_patch_cells() and sub_ray_directions(point_ids, patch_ids,
   side, cells) define the jittered sub-rays that trace a patch as
   side × side rays (``rays_per_patch``), which the Warp kernels compute.

3. compute_EPW_based_weights(mode, epw_path, hoys, device, ...) → torch.Tensor
   Per-patch weights for the modes time-based (uniform), daylight (CIE
   overcast sky), irradiance and benefit (climate-based, from a Ladybug
   SkyMatrix built with the Perez all-weather model; units kWh/m²).

4. compute_radiative_cooling_weights(dewpoint_celsius, bliss_k, device,
   min_elevation_deg) → torch.Tensor
   Theoretical long-wave radiative cooling potential per patch
   (Martin-Berdahl sky emissivity with Bliss angular variation).
   Assumes a horizontal analysis surface.

5. sky_metric_patch_values(metric, rays_per_patch, dew_point_celsius,
   bliss_k) → (np.ndarray, float)
   Value per patch and scale of the check metrics given in percent of an
   unobstructed horizontal surface; read by the sun and sky check and the
   performance measure.

The weights are combined with per-voxel sky-patch visibility to accumulate
exposure scores. The Tregenza vectors and solid angles are also usable on
their own for diagnostics or custom weighting schemes.
"""

import tempfile

import numpy as np
import torch

from .compute_device import resolve_compute_device
from typing import TYPE_CHECKING, Sequence
import math
from urbansolarcarver.session import session_cache
from urbansolarcarver.run_context import report_issue
from urbansolarcarver.site_location import solar_irradiance_wea_at
from urbansolarcarver.weather_file import read_weather_file

if TYPE_CHECKING:
    from ladybug.viewsphere import ViewSphere
    from urbansolarcarver.site_location import SiteLocation

# Ladybug objects are imported on first use, so importing this module does
# not require Ladybug, and are then kept for reuse.
_view_sphere = None  # cached ladybug ViewSphere (sky dome geometry)
_sky_matrix_cls = None  # cached ladybug_radiance SkyMatrix class

def _load_view_sphere() -> "ViewSphere":
    """
    Return the shared Ladybug ViewSphere, creating it on first call.
    """
    global _view_sphere
    if _view_sphere is None:
        from ladybug.viewsphere import ViewSphere
        _view_sphere = ViewSphere()
    return _view_sphere

def gendaymtx_path() -> str:
    """The gendaymtx program the sky matrix runs: the one in the pyradiance package, a dependency.

    Before 0.12.2 Ladybug's SkyMatrix looked only for an installed Radiance
    (Ladybug Tools); on a computer without one, Solar energy and Solar
    heating stopped with "No Radiance installation was found". pyradiance's
    wheels carry Radiance's programs, so every installation runs the same
    gendaymtx. The package is located, not imported. Raises RuntimeError
    when pyradiance or its gendaymtx is missing.
    """
    import importlib.util
    import os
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


_LADYBUG_HEADER_LINES = 8   # SkyMatrix._parse_mtx_data skips 8 header lines and the ground patch (data_lines[9:-1])


def _with_ladybug_header(output: bytes) -> bytes:
    """gendaymtx's *output* with its header replaced by the 8 lines Ladybug's parser skips.

    Ladybug's SkyMatrix._parse_mtx_data drops a fixed 8 header lines and then
    the ground patch. Newer Radiance (pyradiance's) writes one more header
    line, ``NAVERAGED=8760``, so a fixed count read the ground patch as the
    first sky patch and moved every value one patch along (the sun 12 to 30°
    off in azimuth). The header ends at its first empty line; what follows
    (the ground patch, then the sky patches) is kept as it is. Raises
    RuntimeError when *output* has no header end.
    """
    lines = output.split(b"\n")
    end = next((index for index, line in enumerate(lines) if line.strip() == b""), None)
    if end is None or not lines[0].startswith(b"#?RADIANCE"):
        raise RuntimeError("gendaymtx's output has no Radiance header; its first bytes: " + repr(output[:80]))
    return b"\n".join([b""] * _LADYBUG_HEADER_LINES + lines[end + 1:])


def _load_sky_matrix() -> type:
    """
    Return a ladybug_radiance SkyMatrix class whose patch values turn with
    its ``north``, creating it on first call.

    Ladybug's SkyMatrix only records ``north`` for drawing (its RadiationDome
    turns the patch directions instead); it runs gendaymtx without it, so
    the values are those of a sky whose north is +Y.  USC traces the patches
    in the model's frame, so the values must be those of the turned sky.
    gendaymtx's ``-r`` turns the sky about the zenith, counterclockwise seen
    from above, which is Ladybug's sense of ``north``: the sun is binned into
    the patch it lies in after the turn.
    """
    global _sky_matrix_cls
    if _sky_matrix_cls is None:
        import subprocess
        from ladybug_radiance.skymatrix import SkyMatrix

        class TurnedSkyMatrix(SkyMatrix):
            __slots__ = ()

            def _run_gendaymtx(self, wea_file, wea_duration):
                # SkyMatrix._run_gendaymtx with -r added, run on gendaymtx_path() rather than an installed Radiance.
                gendaymtx = gendaymtx_path()
                density = 2 if self.high_density else 1
                values = []
                for component in ('-d', '-s'):
                    cmds = [gendaymtx, '-m', str(density), component, '-O1', '-A',
                            '-r', str(float(self.north)), wea_file]
                    completed = subprocess.run(cmds, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
                    if completed.returncode != 0:
                        raise RuntimeError(f"gendaymtx ({gendaymtx}) failed with exit code {completed.returncode}: "
                                           f"{completed.stderr.decode(errors='replace').strip()}")
                    values.append(self._parse_mtx_data(_with_ladybug_header(completed.stdout), wea_duration, density))
                return values[0], values[1]

        _sky_matrix_cls = TurnedSkyMatrix
    return _sky_matrix_cls

def _summed_patch_irradiance(sky_matrix, expected_patches: int, dtype) -> np.ndarray:
    """Direct plus diffuse cumulative irradiance per sky patch [kWh/m²] of a
    Ladybug SkyMatrix, computed in a temporary folder of its own.

    Ladybug writes the sky's Wea file to ``<Ladybug weather
    folder>/sky_matrices/<city>.wea`` and runs Radiance's gendaymtx on it.
    Every process on the machine shares that path, so two computations for
    the same city at the same time (the browser service and a CLI
    run, or parallel tests) could read each other's Wea.  A new
    folder per computation, removed afterwards, gives each its own file;
    the values do not depend on where the file is written.

    Negative values (gendaymtx numerical noise) are clipped to 0 in
    ``dtype`` before the sum.  Raises RuntimeError if Ladybug returns a
    different patch count than ``expected_patches``.
    """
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
    device: torch.device  # compute device for the output tensor
) -> torch.Tensor:
    """
    Return the 145 unit direction vectors of the Tregenza hemisphere
    subdivision (Tregenza, 1987). The dome divides the sky hemisphere
    into 145 patches of approximately equal solid angle, organized in
    7 altitude rings (30, 30, 24, 24, 18, 12 and 6 patches) plus a
    zenith cap.

    Returns a float32 tensor of shape [P, 3] (P = 145) on ``device``, one
    unit vector (x, y, z) per patch centre, with z pointing up (z = cos of
    the zenith angle). Uses Ladybug's ViewSphere; the result is cached
    per device for the session.
    """
    sphere = _load_view_sphere()
    vecs = sphere.tregenza_dome_vectors             # 145 ladybug Vector3D
    coords = np.array([[v.x, v.y, v.z] for v in vecs], dtype=np.float32)
    return torch.from_numpy(coords).to(device)

def tregenza_solid_angles() -> np.ndarray:
    """Solid angle of each of the 145 Tregenza patches in steradians (float64).

    Built from Ladybug's per-band constants rather than its
    ``ViewSphere.tregenza_solid_angles`` property, which (ladybug-core
    0.44) caches its result in the Reinhart attribute and so returns the
    Reinhart list once ``reinhart_solid_angles`` has been read.
    """
    from ladybug.viewsphere import ViewSphere
    counts = ViewSphere.TREGENZA_PATCHES_PER_ROW + (1,)  # + zenith patch
    return np.repeat(np.asarray(ViewSphere.TREGENZA_COEFFICIENTS, dtype=np.float64),
                     counts)


@session_cache("{args[0]}")
def fetch_tregenza_patch_solid_angles(
    device: torch.device  # compute device for the output tensor
) -> torch.Tensor:
    """
    Return a float32 tensor of shape [P] (P = 145) with the solid angle of
    each Tregenza sky patch in steradians, in the same order as
    :func:`fetch_tregenza_patch_directions` (see :func:`tregenza_solid_angles`).
    The result is cached per device for the session.
    """
    arr = tregenza_solid_angles().astype(np.float32)
    return torch.from_numpy(arr).to(device)


def tregenza_patch_cells() -> np.ndarray:
    """The extent of each of the 145 Tregenza patches, (145, 4) float64.

    Each row is ``(sin_alt_low, sin_alt_high, az_low, az_high)``: the patch
    spans its band of altitude (12° per row, the zenith cap from 84° up) and
    an equal share of azimuth around Ladybug's patch centre, azimuth in
    radians clockwise from +Y like the centres themselves (a direction is
    ``(cos alt sin az, cos alt cos az, sin alt)``).  The zenith cap spans
    azimuth 0 to 2 pi.  Equal steps of sin(altitude) and of azimuth inside a
    patch cut it into cells of equal solid angle (:func:`sub_ray_directions`).
    """
    from ladybug.viewsphere import ViewSphere
    rows = ViewSphere.TREGENZA_PATCHES_PER_ROW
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
    """:func:`tregenza_patch_cells` as a float32 (145, 4) tensor on *device*, cached for the session."""
    return torch.from_numpy(tregenza_patch_cells().astype(np.float32)).to(device)


def patch_facing_margin(cells: np.ndarray, centres: np.ndarray) -> float:
    """sin of the largest angle between a patch's centre and any point of the patch.

    A surface faces part of a patch only if dot(normal, centre) exceeds minus
    this value, so the sky-patch rays split into sub-rays keep every such
    patch (the sub-rays that face away are skipped in the kernels).  Measured
    on 33 points along each edge of every patch.
    """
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


# Mixing constants of the sub-ray hash; the Warp kernels use the same ones
# (warp_kernels._sky_sub_ray_direction).
SUB_RAY_SEED = 0x5EED1234
_HASH_M1 = 0x7FEB352D
_HASH_M2 = 0x846CA68B


def _lowbias32(x: np.ndarray) -> np.ndarray:
    """The lowbias32 integer hash (C. Wellons) on uint32 arrays, wrapping like C."""
    x = np.asarray(x, dtype=np.uint32).copy()
    x ^= x >> np.uint32(16)
    x *= np.uint32(_HASH_M1)
    x ^= x >> np.uint32(15)
    x *= np.uint32(_HASH_M2)
    x ^= x >> np.uint32(16)
    return x


def sub_ray_directions(point_ids, patch_ids, side: int, cells: np.ndarray) -> np.ndarray:
    """The ``side**2`` sub-ray directions of each (sample point, sky patch) ray, (R * side**2, 3) float64.

    The reference for the Warp kernels, which compute the same directions in
    float32 (``warp_kernels._sky_sub_ray_direction``): ray ``r`` becomes
    sub-rays ``r * side**2 + k``.  The patch is cut into side × side cells
    of equal solid angle (equal steps of sin(altitude) and of azimuth, see
    :func:`tregenza_patch_cells`), cell ``k`` being row ``k // side`` and
    column ``k % side``, and each sub-ray points at a place in its cell
    drawn from a hash of the sample point, the patch and ``k``: the same
    point and patch give the same directions on every run, device and batch
    size, and neighbouring points draw different ones, so their rays do not
    line up into bands.
    """
    point_ids = np.asarray(point_ids, dtype=np.int64)
    patch_ids = np.asarray(patch_ids, dtype=np.int64)
    sub = side * side
    k = np.tile(np.arange(sub, dtype=np.int64), len(point_ids))
    pts = np.repeat(point_ids, sub)
    pids = np.repeat(patch_ids, sub)
    h = _lowbias32(pts.astype(np.uint32) ^ np.uint32(SUB_RAY_SEED))
    h = _lowbias32(h ^ (pids * 256 + k).astype(np.uint32))
    u = (h >> np.uint32(8)).astype(np.float64) / 16777216.0
    h = _lowbias32(h)
    v = (h >> np.uint32(8)).astype(np.float64) / 16777216.0
    c = np.asarray(cells, dtype=np.float64)[pids]
    sin_alt = c[:, 0] + (k // side + u) / side * (c[:, 1] - c[:, 0])
    az = c[:, 2] + (k % side + v) / side * (c[:, 3] - c[:, 2])
    cos_alt = np.sqrt(np.clip(1.0 - sin_alt ** 2, 0.0, None))
    return np.stack([cos_alt * np.sin(az), cos_alt * np.cos(az), sin_alt], axis=1)

def sky_emissivity_deficit(dewpoint_celsius: float, bliss_k: float, cos_zenith) -> np.ndarray:
    """``1 - ε_dir``, the share of a surface's long-wave emission the clear sky
    does not return, toward directions at the zenith cosines *cos_zenith*
    (float64).

    Eq. 1 (Martin & Berdahl) and Eq. 2 (Bliss) of
    :func:`compute_radiative_cooling_weights`, in NumPy and per direction,
    for the sun and sky check: ``(1 - ε_sky) ** (1 / (k cos θ))`` with
    ε_sky clamped to [0, 0.999] and cos θ to at least 1e-3.
    """
    x = dewpoint_celsius / 100.0
    eps_global = min(max(0.758 + 0.521 * x + 0.625 * x * x, 0.0), 0.999)
    cos_zen = np.maximum(np.asarray(cos_zenith, dtype=np.float64), 1e-3)
    return np.power(1.0 - eps_global, 1.0 / (bliss_k * cos_zen))


def sky_metric_patch_values(metric: str, rays_per_patch: int, dew_point_celsius: float,
                            bliss_k: float) -> "tuple[np.ndarray, float]":
    """The value of each Tregenza patch for a sky metric of the check, (145,) float64 before the cosine, and the scale.

    * sky_component: CIE overcast luminance (1 + 2 sin α) / 3 at the patch
      centre times the patch's solid angle.
    * cooling_sky: the solid angle times the clear sky's emissivity deficit
      at the centre (:func:`sky_emissivity_deficit`, which alone reads
      *dew_point_celsius* and *bliss_k*).
    * sky_view: the solid angle over π.

    The scale turns a sum of values times cosines into a percentage of an
    unobstructed horizontal surface: 100 over the cosine-weighted sum of
    every patch for a normal pointing up, the cosine taken at the patch
    centre for one ray per patch and as its mean over the patch for
    sub-rays, so that jittered sub-rays reach 100 on average.

    Raises
    ------
    ValueError
        If *metric* is another one.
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
    # Sub-rays are uniform in solid angle over their patch, so sin(altitude) averages (low + high) / 2 there.
    horizontal_cosine = sin_alt if math.isqrt(rays_per_patch) == 1 else (cells[:, 0] + cells[:, 1]) / 2.0
    return values, 100.0 / float(np.sum(values * horizontal_cosine))


def compute_radiative_cooling_weights(
    dewpoint_celsius: float,   # outdoor dew point in °C (input to Eq. 1)
    bliss_k: float,            # Bliss (1961) angular constant k (Eq. 2)
    device: torch.device,      # compute device for output tensor
    min_elevation_deg: float = 0.0,  # protection-cone cutoff (design constraint)
) -> torch.Tensor:
    """
    Return a long-wave "cooling potential" weight for each
    Tregenza sky patch, given an outdoor dew-point temperature.

    Scientific background
    ---------------------
    • Sky (hemispherical) emissivity, εₛky
      The clear-sky emissivity, integrated over the whole long-wave
      (thermal infrared) spectrum and the whole hemisphere, can be
      estimated from near-surface water-vapour content.  Martin & Berdahl
      (1984) fit a quadratic in x = T_dp / 100, with the dew point T_dp
      in °C, to radiometer measurements of clear skies:

          εₛky(x) = 0.758 + 0.521 x + 0.625 x²                (Eq. 1)

      A larger εₛky means the sky behaves more like a blackbody,
      sending more long-wave radiation back to the surface and therefore
      offering less cooling potential.

    • Directional emissivity (ε_dir)
      Sky emissivity also depends on the zenith angle θ.  Looking up,
      the line of sight crosses the thinnest layer of atmosphere, so the
      zenith has the lowest emissivity.  Towards the horizon the path
      through the humid lower air grows like 1/cos θ and the emissivity
      approaches 1 (a blackbody).  Bliss (1961) relates the hemispherical
      value of Eq. 1 to a direction-dependent value:

          ε_dir(θ) = 1 - (1 - εₛky)^(1 /(k · cos θ))          (Eq. 2)

      with k ≈ 1.8 for clear night skies.  The code clamps cos θ to at
      least 1e-3 to avoid division by zero at the horizon (the lowest
      Tregenza patch centre is at 6° elevation, so the clamp does not
      change the result in practice).

    • Radiative cooling potential
      Take a horizontal surface that is nearly black in the long wave and
      at about the air temperature.  Its net long-wave loss towards
      patch p is proportional to the view factor of the patch times the
      emissivity deficit of that patch:

          w_p ∝ (cos θ_p / π) · Ω_p · (1 - ε_dir(θ_p))      (Eq. 3)

      (cos θ_p / π) · Ω_p is the view factor from the horizontal surface
      to a small patch of solid angle Ω_p.  (1 - ε_dir) is the part of
      the surface's own emission that the sky does not return.


    Parameters
    ----------
    dewpoint_celsius : float
        Outdoor dew-point temperature [°C].  Acts as a proxy for
        absolute humidity in Eq. 1.  A warning is issued outside
        [-15, 25] °C, the range treated as valid for the fit.
    bliss_k : float
        Empirical constant k from Bliss (1961) in Eq. 2.  Must be
        positive; 1.8 is typical for clear skies, and values usually lie
        between 1.5 and 2.0.  A larger k lowers the emissivity near the
        zenith, which increases the zenith-to-horizon contrast.
    device : torch.device
        Target compute device for the returned tensor.
    min_elevation_deg : float, default=0.0
        Design-constraint protection cone: sky patches whose centre
        elevation is below this angle are excluded (weight 0) and the
        remaining weights renormalized.  This is not part of the physical
        model.  It declares which portion of the sky dome the design
        protects, similar to obstruction-angle rules in daylight codes.
        0 (default) keeps the full hemisphere (pure physical model).

    Returns
    -------
    torch.Tensor  (shape [P], P = 145 sky patches, dtype float32)
        Cooling weights wᵢ ≥ 0 with Σ wᵢ = 1.

    Raises
    ------
    ValueError
        If ``bliss_k`` is not positive, or if ``min_elevation_deg``
        excludes every sky patch.

    Notes
    -----
    * **Assumes a horizontal analysis surface** (flat roof).  The view
      factor cos(θ)/π in Eq. 3 is only correct for an upward-facing
      horizontal surface.  For tilted or vertical surfaces the cosine is
      taken to the surface normal instead, so applying these weights to
      them over-weights the zenith and under-weights low-altitude patches.
    * Valid for clear nights; clouds would raise εₛky toward unity and
      flatten the weight distribution.
    * The weights are normalized, dimensionless fractions; they can
      multiply any radiative heat-transfer quantity in further
      calculations.

    References
    ----------
    * Bliss, R.W. 1961. "Atmospheric Radiation near the Surface of the
      Ground." *Solar Energy* 5 (3): 103-120.
    * Martin, M. & Berdahl, P. 1984. "Characteristics of Infrared Sky
      Radiation in the United States." Solar Energy 33 (3-4): 321-336.
    """
    
    if bliss_k <= 0.0:
        raise ValueError(
            f"bliss_k must be positive (typical range 1.5–2.0), got {bliss_k}"
        )
    # The Martin-Berdahl fit (Eq. 1) is treated as valid for dew points from
    # -15 to +25 °C; outside that range warn, but still compute the weights.
    if dewpoint_celsius < -15.0 or dewpoint_celsius > 25.0:
        report_issue(
            "dew_point_outside_fit",
            f"Dew point {dewpoint_celsius:.1f} °C is outside the Martin-Berdahl fit "
            f"range [−15, 25] °C; radiative cooling weights may be inaccurate.",
            dew_point_celsius=f"{dewpoint_celsius:.1f}",
        )
    # Eq. 1: clear-sky hemispherical emissivity, x = T_dp / 100 with T_dp in °C.
    # The upper clamp keeps (1 - eps_global) positive for the power in Eq. 2.
    x = torch.as_tensor(dewpoint_celsius / 100.0, dtype=torch.float32, device=device)
    eps_global = 0.758 + 0.521 * x + 0.625 * x * x
    eps_global = torch.clamp(eps_global, min=0.0, max=0.999)
    dirs = fetch_tregenza_patch_directions(device)  # [145,3]
    solid_angles = fetch_tregenza_patch_solid_angles(device)  # [145]
    cos_zen = dirs[:, 2].clamp(min=1e-3)               # avoid zero division

    # Eq. 2, directional emissivity per Bliss (1961):
    #   eps_dir(theta) = 1 - (1 - eps_global)^(1 / (k * cos_zen))
    # Near the zenith (cos_zen ~ 1) eps_dir is below the hemispherical value;
    # towards the horizon the exponent grows and eps_dir approaches 1, so
    # low patches emit almost like a blackbody and offer little cooling.
    eps_dir = 1.0 - torch.pow((1.0 - eps_global), 1.0 / (bliss_k * cos_zen))

    # Eq. 3: (cos(theta) / pi) * solid_angle is the view factor from a
    # horizontal surface to the patch (horizontal surface assumed);
    # (1 - eps_dir) is the emissivity deficit: the less the atmosphere
    # emits in a direction, the more heat the surface loses towards it.
    view_factor = cos_zen / math.pi                     # [145]
    raw = view_factor * (1.0 - eps_dir) * solid_angles

    # Design-constraint protection cone: exclude patches below the declared
    # elevation.  Applied after the physical weights so that
    # min_elevation_deg=0 gives exactly the unmodified physical model.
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
        # Guard only: eps_global <= 0.999 keeps the zenith patch's deficit
        # positive, so this is not expected to run.  Fall back to uniform.
        return torch.full_like(raw, fill_value=1.0 / raw.numel())
    return (raw / total).to(torch.float32)

def _scaled_cumulative_matrix(epw_path: str, hourly_weights, lb_north: float,
                              expected_patches: int, site: "SiteLocation | None" = None) -> np.ndarray:
    """Cumulative Tregenza sky matrix with each hour's direct normal (DNI)
    and diffuse horizontal (DHI) irradiance scaled by ``hourly_weights``
    (length 8760, non-negative).

    Hours outside the analysis period are excluded by giving them weight
    0, so the Wea (Ladybug weather object) keeps its full-year length
    instead of being filtered by hour.

    Returns a float64 array of shape (expected_patches,) with the
    weighted cumulative direct + diffuse irradiance per patch [kWh/m²].
    Raises RuntimeError if Ladybug returns a different patch count.
    """
    from ladybug.wea import Wea

    w = np.asarray(hourly_weights, dtype=np.float64)
    wea = solar_irradiance_wea_at(epw_path, site)
    dni = wea.direct_normal_irradiance
    dhi = wea.diffuse_horizontal_irradiance
    dni.values = [float(v) * float(s) for v, s in zip(dni.values, w)]
    dhi.values = [float(v) * float(s) for v, s in zip(dhi.values, w)]
    SkyMatrix = _load_sky_matrix()
    sky = SkyMatrix(Wea(wea.location, dni, dhi), north=lb_north,
                    high_density=False)
    return _summed_patch_irradiance(sky, expected_patches, np.float64)


def _period_mask(hoys_list) -> np.ndarray:
    """(8760,) array of 1 for the hours of the analysis period and 0 for the others."""
    mask = np.zeros(8760)
    for h in hoys_list:
        if int(h) < 8760:
            mask[int(h)] = 1.0
    return mask


def _simulated_patch_weights(epw_path: str, benefit, harm, hoys_list, lb_north: float, expected_patches: int,
                             include_harm: bool, site: "SiteLocation | None" = None) -> np.ndarray:
    """Benefit-mode patch weights [kWh/m²] of hourly simulated weights: the
    cumulative sky matrix with each hour of the period scaled by benefit[t];
    with ``include_harm`` minus the same with harm[t], clipped at 0.  Zeros
    when no hour of the period has a benefit; float64, shape
    (expected_patches,).  See compute_EPW_based_weights."""
    period = _period_mask(hoys_list)
    w_ben = np.asarray(benefit, dtype=np.float64) * period
    if not w_ben.any():
        return np.zeros(expected_patches)
    weights = _scaled_cumulative_matrix(epw_path, w_ben, lb_north, expected_patches, site)
    if include_harm:
        w_harm = np.asarray(harm, dtype=np.float64) * period
        if w_harm.any():
            weights = np.clip(weights - _scaled_cumulative_matrix(epw_path, w_harm, lb_north, expected_patches, site),
                              0.0, None)
    return weights


# Main function: compute weights per sky patch

def compute_EPW_based_weights(
    mode: str,                                              # weighting mode: 'time-based','daylight','irradiance','benefit'
    epw_path: str,                                          # file path to EPW weather data
    hoys: Sequence[float],                                   # hour-of-year indices
    device: torch.device = None,                               # output tensor device (default: auto-detect)
    balance_temperature: float = 15.0,                      # benefit model balance temperature (°C)
    balance_offset: float = 2.0,                            # benefit model +/- offset (°C)
    north: float = 0.0,                                     # north direction (degrees CW from +Y, USC convention)
    include_harm: bool = False,                             # benefit only: subtract hot-hour radiation (clipped at 0)
    simulated_weights: "tuple | None" = None,               # benefit only: (benefit[8760], harm[8760]) hourly weights
    site: "SiteLocation | None" = None,                     # irradiance, benefit: typed location of the sun and sky (default: the file's)
) -> torch.Tensor:
    """
    Return a vector of sky-patch weights (length P = 145) derived from
    EnergyPlus Weather (EPW) data, or from the CIE overcast sky (daylight)
    or a uniform sky (time-based).
    Each weight expresses the relative importance of the
    corresponding Tregenza sky patch for a chosen metric:

        ┌──────────────┬──────────────────────────────────────────────┐
        │ mode         │ physical meaning of the weight wᵢ            │
        ├──────────────┼──────────────────────────────────────────────┤
        │ time-based   │ uniform weight 1 for every patch             │
        │ daylight     │ CIE overcast luminance Ω·(1+2 cos θ)/3       │
        │ irradiance   │ cumulative solar energy (direct+diffuse)     │
        │ benefit      │ net *heating benefit* of solar gains         │
        └──────────────┴──────────────────────────────────────────────┘

    Scientific background
    ---------------------
    * Sky patch geometry: Tregenza subdivides the hemisphere into
      145 patches of nearly equal solid angle.
      `fetch_tregenza_patch_directions` returns the unit vectors
      d̂ᵢ = (xᵢ, yᵢ, zᵢ) with zᵢ = cos θᵢ (θ = zenith angle);
      `fetch_tregenza_patch_solid_angles` returns the solid angles Ωᵢ.

    * time-based: uninformative baseline, wᵢ = 1 for every patch.
      Used for carving with traditional time-based solar envelope
      methods, where every unobstructed sun or sky direction counts
      equally.

    * daylight: the CIE Standard Overcast Sky (see Darula & Kittler
      2002) prescribes a relative luminance L(θ) ∝ (1 + 2 cos θ)/3,
      three times brighter at the zenith than at the horizon.  The
      weight is that luminance times the patch solid angle Ωᵢ, divided
      by its sum over the 145 patches: each weight is the patch's share
      of the overcast sky, and the weights sum to 1 (as the
      radiative_cooling ones do).  A sample point whose whole sky is
      hidden then counts its whole area, so a daylight score is in m² of
      fully hidden sky.

    * irradiance: 'SkyMatrix.from_epw' (Ladybug Tools) builds a
      Perez all-weather sky for every hour, then sums the selected
      hours ('hoys') to obtain the cumulative short-wave energy per
      patch:

          wᵢ = Σₜ (E_dirᵢₜ + E_difᵢₜ) [kWh m⁻²]

      where E_dirᵢₜ is the direct-beam contribution and E_difᵢₜ the
      diffuse sky contribution of patch i in hour t.

    * benefit: heating-benefit filter.  Only solar gains in hours cold
      enough to offset heating demand are credited,

          wᵢ = Σₜ (E_dirᵢₜ + E_difᵢₜ) · H( T_bal - ΔT - Tₐₜ )

      with the Heaviside step H (1 for a positive argument, else 0) and
      Tₐₜ the outdoor dry-bulb temperature.  The code selects the cold
      hours from the EPW dry-bulb series and builds a plain cumulative
      irradiance SkyMatrix over exactly those hours, so the formula above
      is what is computed.  Warm hours in the analysis period contribute
      nothing, so a longer period does not dilute the result.
      With ``include_harm=True`` (opt-in, experimental) the weights
      instead follow Ladybug's composite radiation-benefit concept:
      hot-hour (Tₐ > T_bal + ΔT) radiation is subtracted per patch and
      the result clipped at zero,

          wᵢ = max( Σ_cold E − Σ_hot E , 0 )

      Results then depend on how much of the warm season the analysis
      period includes.  A patch's weight can drop to zero but not below,
      because a negative weight (the value of shade) cannot be expressed
      as a carving force.
      'balance_temperature' (T_bal) is the building's free-running
      balance point; derive project-specific values with the
      Honeybee/EnergyPlus balance-point workflow.  'balance_offset' (ΔT)
      is the half-width of the dead band around it (hours inside the band
      count for neither side).
      With ``simulated_weights`` the Heaviside step is replaced by hourly
      weights in [0, 1] from an ISO 13790 zone model (see
      :mod:`urbansolarcarver.simulated_weights`): each hour's irradiance
      is scaled by benefit[t] (and, with ``include_harm``, harm[t] is
      subtracted the same way) before the sky matrix is summed.

    Parameters
    ----------
    mode : {'time-based', 'daylight', 'irradiance', 'benefit'}
        Weighting strategy (see table above).  Case and surrounding
        whitespace are ignored.
    epw_path : str
        Path to an EPW file.  Required for *irradiance* and *benefit*.
    hoys : Sequence[float]
        Hour-of-year indices (0 to 8759) to sample.  Required and
        non-empty for *irradiance* and *benefit*; ignored otherwise.  For
        *benefit*, a full-year period is a sensible default: the balance
        filter selects the beneficial hours by itself.
    device : torch.device, default 'cuda' if available else 'cpu'
        Compute device for the returned tensor.
    balance_temperature : float, default 15 °C
        Free-running balance-point temperature T_bal for the benefit
        filter.
    balance_offset : float, default 2 °C
        Dead-band half-width ΔT: cold hours are below T_bal - ΔT; with
        ``include_harm``, hot hours are above T_bal + ΔT.
    north : float, default 0
        North direction in degrees clockwise from +Y (USC convention).
        The weights are those of the sky turned by it, indexed by the
        patches in the model's frame (irradiance and benefit; the other
        skies are the same in every direction).
    include_harm : bool, default False
        Benefit mode only.  Subtract hot-hour radiation per patch and
        clip at zero (experimental, see above).
    simulated_weights : tuple of two arrays, optional
        Benefit mode only.  ``(benefit, harm)`` hourly series of length
        8760 with values in [0, 1] (the first two items returned by
        :func:`urbansolarcarver.simulated_weights.read_simulated_weights`).
        When given, they replace the balance-point filter and
        ``balance_temperature`` / ``balance_offset`` are not used.

    Returns
    -------
    torch.Tensor
        Shape (P,), dtype float32, on ``device``.
        Weights are non-negative.  irradiance and benefit keep the
        physical scale returned by Ladybug (kWh/m²); daylight weights are
        shares of the overcast sky and sum to 1, as the weights of
        :func:`compute_radiative_cooling_weights` do.  The rule
        performance_kept does not depend on the scale; a numeric cutoff
        does.
        In benefit mode an all-zero vector is returned, with a warning,
        when no hour in the period qualifies.

    Raises
    ------
    TypeError
        If ``mode`` is not a non-empty string.
    FileNotFoundError
        If *irradiance* or *benefit* is requested without an existing
        EPW file.
    ValueError
        If ``hoys`` is empty or outside 0 to 8759 for those modes, or if
        ``mode`` is not supported.
    RuntimeError
        If Ladybug's SkyMatrix does not return P patches.

    Notes
    -----
    * The EPW-driven modes assume typical meteorology; rare events
      (e.g. > 99th percentile irradiance) may be under-represented.
    * Without ``simulated_weights``, the benefit filter is purely
      temperature-based; construction, occupancy and HVAC control logic
      are not considered.

    References
    ----------
    * Perez, R. et al. 1990. "Modeling daylight availability and
      irradiance components from direct and global irradiance."
      *Solar Energy* 44(5): 271-289.
    * Darula, S. & Kittler, R. 2002. "CIE general sky standard defining
      luminance distributions." *Proceedings eSim* 11: 13.
    * Ladybug Tools. "SkyMatrix": cumulative Radiance sky matrix
      (gendaymtx / Perez all-weather).
      https://www.ladybug.tools/ladybug-radiance/docs/
    """
    
    # --- 0. resolve device --------------------------------------------------------
    device = resolve_compute_device(device)

    # --- 1. input validation ------------------------------------------------------
    if not isinstance(mode, str) or not mode.strip():
        raise TypeError(f"mode must be a non-empty string, got {mode!r}")

    # USC's north is degrees clockwise from +Y; Ladybug's SkyMatrix north is
    # counterclockwise ("90 is West"), so negate to convert.  The sky matrix
    # class turns its patch values by it (_load_sky_matrix).
    lb_north = -float(north)

    key = mode.strip().lower()
    P = fetch_tregenza_patch_directions(device).shape[0]  # 145 patches


    # --- 2. mode selection ------------------------------------------------------

    if key == 'time-based':
        return torch.ones(P, device=device)

    if key == 'daylight':
        dirs = fetch_tregenza_patch_directions(device)  # [145, 3]
        angles = fetch_tregenza_patch_solid_angles(device) # [145]
        cosz = dirs[:, 2].clamp(min=0.0)
        overcast_brightness = angles * (1.0 + 2.0 * cosz) / 3.0  # Ωᵢ · (1 + 2 cos θᵢ) / 3 (CIE overcast luminance)
        return overcast_brightness / overcast_brightness.sum()   # each patch's share of the overcast sky
    
    # Modes that need an EPW file and hoys: validate before the slow file I/O.
    if key in ('irradiance', 'benefit'):
        import os as _os
        if not epw_path or not _os.path.isfile(epw_path):
            raise FileNotFoundError(
                f"compute_EPW_based_weights: EPW file required for mode "
                f"'{key}', got {epw_path!r}"
            )
        hoys_list = list(hoys) if hoys is not None else []
        if not hoys_list:
            raise ValueError(f"mode '{key}' requires a non-empty hoys sequence")
        # EPW files hold 8760 hours; leap-year periods are not supported.
        if not all(0 <= idx <= 8759 for idx in hoys_list):
            raise ValueError("Hour-of-year indices must lie between 0 and 8759.")

    if key == 'irradiance':
        SkyMatrix = _load_sky_matrix()

        # Ladybug's SkyMatrix already integrates solid angles into the
        # kWh/m² values it returns, so we do not multiply by Ωᵢ here
        # (unlike daylight mode, which builds weights from raw CIE
        # luminance and must apply solid angles explicitly).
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
        return torch.from_numpy(weights).to(device)

    if key == 'benefit':
        weather = read_weather_file(epw_path)

        if simulated_weights is not None:
            # Hourly weights from the zone model (simulated_weights_path
            # artifact): scale each hour's DNI/DHI by benefit[t] before
            # building the cumulative sky matrix.  The sky model then assigns
            # each hour's weight to the patches its sun and sky occupied.
            # The balance-point filter below is the special case where every
            # hourly weight is 0 or 1.  Hours outside the analysis period get
            # weight 0 through period_mask.
            benefit_series, harm_series = simulated_weights
            if not (np.asarray(benefit_series, dtype=np.float64) * _period_mask(hoys_list)).any():
                report_issue(
                    "zero_patch_weights",
                    "benefit mode (simulated_weights_path): the artifact's benefit "
                    "weights are zero everywhere in the analysis period, so "
                    "all patch weights are zero and the carve will be "
                    "degenerate. Widen the period or check the artifact.",
                    cause="no_benefit",
                )
                return torch.zeros(P, device=device)
            weights_np = _simulated_patch_weights(epw_path, benefit_series, harm_series, hoys_list,
                                                  lb_north, P, include_harm, site)
            if include_harm and not weights_np.any():
                report_issue(
                    "zero_patch_weights",
                    "benefit mode (simulated_weights_path, include_harm): "
                    "harm exceeds benefit for every sky patch, so all "
                    "weights are zero and the carve will be "
                    "degenerate.",
                    cause="harm_exceeds_benefit",
                )
            return torch.from_numpy(
                weights_np.astype(np.float32)).to(device)

        # Heating-benefit filter, computed exactly as documented:
        #     wᵢ = Σₜ (E_dirᵢₜ + E_difᵢₜ) · H(T_bal − ΔT − Tₐₜ)
        # The cold hours are selected here from the EPW dry-bulb series; the
        # sky matrix is then a plain cumulative irradiance matrix over those
        # hours.  By default, hot-hour radiation does not enter the weights:
        # a carving force cannot express the value of shade without
        # producing physically meaningless "shade volumes".  Evaluate it as
        # a separate irradiance analysis over hot hours instead.
        dry_bulb = weather.dry_bulb_temperature()  # hourly °C, len 8760
        t_cutoff = float(balance_temperature) - float(balance_offset)
        cold_hoys = [
            h for h in hoys_list
            if int(h) < len(dry_bulb) and dry_bulb[int(h)] < t_cutoff
        ]
        if not cold_hoys:
            # Return here: passing an empty hoys list to Ladybug would not
            # give zeros, because SkyMatrix treats [] as the whole year.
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
            # Ladybug's SkyMatrix already includes solid angles in the
            # kWh/m² values, no Ωᵢ multiply needed (same as irradiance).
            # from_components filters copies of the collections by hour,
            # so one Wea serves the cold and the hot hours.
            sky = SkyMatrix.from_components(
                wea.location,
                wea.direct_normal_irradiance,
                wea.diffuse_horizontal_irradiance,
                hoys=sel_hoys, north=lb_north, high_density=False,
            )
            return _summed_patch_irradiance(sky, P, np.float32)

        weights_np = _cumulative_patch_matrix(cold_hoys)

        if include_harm:
            # Opt-in composite (Ladybug's radiation-benefit concept):
            # subtract hot-hour radiation per patch and clip at zero.
            # Experimental, as stated in the config docs:
            #   * results depend on how much of the warm season the
            #     analysis period includes;
            #   * harm lowers a patch's weight to zero at most, never below
            #     (the value of shade cannot be a carving force, see above).
            t_hot = float(balance_temperature) + float(balance_offset)
            hot_hoys = [
                h for h in hoys_list
                if int(h) < len(dry_bulb) and dry_bulb[int(h)] > t_hot
            ]
            if hot_hoys:  # Ladybug would read an empty list as the full year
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
