"""
UrbanSolarCarver scoring module

Sky-patch weight computation for voxel carving.

get_weights(mode, device, epw_file, hoys, …) → torch.Tensor
   Per-patch weight vector for the specified mode.  Delegates to
   compute_EPW_based_weights (sky_patches.py) for irradiance, benefit and
   daylight, and to compute_radiative_cooling_weights for radiative_cooling.
   Inside a CarverSession the result is cached, keyed by every argument
   and by the contents of the EPW and simulated-weights files, so a
   preprocessing run with unchanged weather settings skips the sky matrix.
"""
import hashlib
import inspect
import json
from pathlib import Path

import numpy as np
import torch

from ..compute_device import resolve_compute_device
from ..session import session_cache
from ..sun_and_sky.sky_patches import compute_EPW_based_weights, compute_radiative_cooling_weights
from typing import TYPE_CHECKING, Sequence

if TYPE_CHECKING:
    from ..settings.site_location import SiteLocation


def _file_contents_digest(path) -> str:
    """SHA-1 of a file's bytes ("none" without a path), so a file rewritten
    at the same path gets a new digest."""
    if not path:
        return "none"
    return hashlib.sha1(Path(path).read_bytes()).hexdigest()


def _weights_cache_key(args, kwargs) -> str:
    """Session cache key of a get_weights call: every argument, with the
    device resolved, the hour list hashed, and the EPW and simulated-weights
    files replaced by digests of their contents."""
    call = inspect.signature(get_weights).bind(*args, **kwargs)
    call.apply_defaults()
    values = dict(call.arguments)
    values["device"] = str(resolve_compute_device(values["device"]))
    values["epw_file"] = _file_contents_digest(values["epw_file"])
    values["simulated_weights_path"] = _file_contents_digest(values["simulated_weights_path"])
    if values["hoys"] is not None:
        values["hoys"] = hashlib.sha1(np.asarray(values["hoys"], dtype=np.int64).tobytes()).hexdigest()
    return json.dumps(values, sort_keys=True, default=str)


@session_cache(_weights_cache_key)
def get_weights(
    mode: str,
    device: "torch.device | str | None" = None,
    epw_file: str = None,
    hoys: Sequence[int] = None,
    dew_point_celsius: float = 14.0,
    bliss_k: float = 1.8,
    balance_temperature: float = 15.0,
    balance_offset: float = 2.0,
    north_deg: float = 0.0,
    min_sky_elevation_deg: float = 0.0,
    include_harm: bool = False,
    simulated_weights_path: str = None,
    site: "SiteLocation | None" = None,
) -> torch.Tensor:
    """
    Return one weight per Tregenza sky patch for the given analysis mode.

    - irradiance: cumulative direct + diffuse irradiance per patch over the
      hours in *hoys* (kWh/m²), from the EPW via a Ladybug sky matrix.
    - benefit: the same, counted only in hours below the heating balance
      point (*balance_temperature* minus *balance_offset*); with
      *include_harm*, irradiance in hours above *balance_temperature* plus
      *balance_offset* is subtracted (clipped at 0).
    - daylight: CIE standard overcast sky luminance; needs no EPW.
    - radiative_cooling: long-wave cooling potential from the dew point
      (emissivity of Li et al. 2017, Bliss angular law), normalized to sum to 1.

    'time-based' and 'tilted_plane' do not use sky-patch weights and raise
    ValueError here.

    Inside a CarverSession the weights are cached (see the module notes):
    the returned tensor may be shared, so callers must not modify it.

    Parameters
    ----------
    mode : str
        One of 'irradiance', 'benefit', 'daylight', 'radiative_cooling'
        (case and surrounding spaces are ignored).
    device : torch.device or str, optional
        Device of the returned tensor; default CUDA if available, else CPU.
    epw_file : str, optional
        EPW weather file; required for irradiance and benefit.
    hoys : Sequence[int], optional
        Hour-of-year indices (0..8759); required for irradiance and benefit.
    dew_point_celsius : float, default 14.0
        Dew-point temperature for radiative_cooling (°C).
    bliss_k : float, default 1.8
        Bliss angular-attenuation constant for radiative_cooling.
    balance_temperature : float, default 15.0
        Free-running balance-point temperature for benefit (°C).
    balance_offset : float, default 2.0
        Dead band around the balance point for benefit (°C).
    north_deg : float, default 0.0
        Model north, degrees clockwise from +Y (irradiance, benefit, daylight).
    min_sky_elevation_deg : float, default 0.0
        radiative_cooling only: patches below this elevation get weight 0.
    include_harm : bool, default False
        benefit only: subtract hot-hour irradiance, as described above.
    simulated_weights_path : str, optional
        benefit only: file of simulated hourly benefit/harm weights, read
        with :func:`read_simulated_weights`; each hour's sky is
        multiplied by its weight instead of the 0/1 temperature filter.
    site : SiteLocation, optional
        irradiance and benefit: the typed location where the sun and sky are
        computed, with the weather file's radiation; default the file's own
        location.

    Returns
    -------
    torch.Tensor
        Shape (P,), one non-negative weight per sky patch (P = 145).

    Raises
    ------
    TypeError
        If *mode* is not a non-empty string.
    ValueError
        If *mode* is not supported, or *epw_file* / *hoys* are missing for
        irradiance or benefit.
    FileNotFoundError
        If *epw_file* is given but does not exist (irradiance, benefit).
    """
    if not isinstance(mode, str) or not mode.strip():
        raise TypeError(f"get_weights: mode must be a non-empty string, got {mode!r}")
    mode_key = mode.strip().lower()
    device = resolve_compute_device(device)

    if mode_key == 'radiative_cooling':
        return compute_radiative_cooling_weights(
            dew_point_celsius, bliss_k, torch.device(device),
            min_elevation_deg=min_sky_elevation_deg,
        )

    # Daylight: the CIE overcast sky depends only on patch geometry, so no EPW.
    if mode_key == 'daylight':
        return compute_EPW_based_weights(
            mode_key,
            None,              # epw_path not used by daylight
            None,              # hoys not used by daylight
            torch.device(device),
            balance_temperature,
            balance_offset,
            north=north_deg,
        )

    if mode_key in {'irradiance', 'benefit'}:
        if not epw_file or hoys is None or len(hoys) == 0:
            raise ValueError(
                f"get_weights: epw_file and hoys list are required for mode '{mode}'"
            )
        sim_weights = None
        if simulated_weights_path and mode_key == 'benefit':
            from ..typical_room.simulated_weights import read_simulated_weights
            benefit_series, harm_series, _meta = read_simulated_weights(simulated_weights_path)
            sim_weights = (benefit_series, harm_series)
        return compute_EPW_based_weights(
            mode_key,
            epw_file,
            hoys,
            torch.device(device),
            balance_temperature,
            balance_offset,
            north=north_deg,
            include_harm=include_harm,
            simulated_weights=sim_weights,
            site=site,
        )

    raise ValueError(f"get_weights: unsupported mode '{mode}'")
