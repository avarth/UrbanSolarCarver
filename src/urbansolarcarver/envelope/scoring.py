"""Return the weights of the sky patches for a mode, from a cache if possible.

`get_weights` checks the inputs and calls the function in sky_patches.py that
computes the weights. For irradiance and benefit this runs gendaymtx, a program
of Radiance, which takes 1 to 2 seconds for all hours of a year. A CarverSession
keeps results in memory between runs, so a call with the same inputs then
returns the stored weights.

The Background of carving.py explains mode and sky patch.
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
    """Return the SHA-1 hash of a file, or "none" if there is no path.

    The contents are used and not the path, because a program can write another
    file at the same path.
    """
    if not path:
        return "none"
    return hashlib.sha1(Path(path).read_bytes()).hexdigest()


def _weights_cache_key(args, kwargs) -> str:
    """Return the key under which a CarverSession stores the weights of a call.

    It contains every argument of `get_weights`. The weather file and the file
    of simulated weights are replaced by hashes of their contents, and the list
    of hours by its hash.
    """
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
    """Return the weight of each of the 145 sky patches for a mode.

    The weight of a patch is its contribution to what the mode protects: solar
    energy or light that comes from it, or heat that is lost to it.

    Parameters
    ----------
    mode : {'irradiance', 'benefit', 'daylight', 'radiative_cooling'}
        What the weights stand for (see Notes). Capitals and spaces around the
        word are ignored.
    device : torch.device or str, optional
        Device of the returned tensor. Without it, `resolve_compute_device`
        chooses.
    epw_file : str
        Weather file. Needed for irradiance and benefit.
    hoys : sequence of int
        Hours of the year, from 0 to 8759. Needed for irradiance and benefit.
    dew_point_celsius : float
        Outdoor dew point in °C, for radiative_cooling.
    bliss_k : float
        Diffusivity factor of the atmosphere, for radiative_cooling.
    balance_temperature : float
        Outdoor temperature in °C below which a building needs heat, for
        benefit.
    balance_offset : float
        Half the width of the neutral band around `balance_temperature`, in K,
        for benefit. In this band the sun is neither useful nor harmful.
    north_deg : float
        Direction of north in degrees, clockwise from +Y. It has no effect on
        daylight and radiative_cooling, whose skies are the same in all compass
        directions.
    min_sky_elevation_deg : float
        For radiative_cooling. Patches whose centre is below this altitude, in
        degrees, get weight 0.
    include_harm : bool
        For benefit. Subtract the solar energy of the hours in which the sun is
        harmful.
    simulated_weights_path : str, optional
        For benefit. File from `typical_room/simulated_weights.py` with two
        numbers from 0 to 1 for each hour: how much the sun helps to heat a
        typical room, and how much it overheats the room. They replace the
        balance temperature.
    site : SiteLocation, optional
        For irradiance and benefit. Location for which the sun and the sky are
        computed, in place of that of the weather file. The radiation always
        comes from the file.

    Returns
    -------
    (145,) float32 torch.Tensor
        Never negative. In a CarverSession, several callers can receive the same
        tensor, so it must not be changed.

    Raises
    ------
    TypeError
        If `mode` is not a text or is empty.
    ValueError
        If `mode` has no weights of sky patches, such as time-based, if a needed
        input is missing, or if a value is not valid.
    FileNotFoundError, IOError
        If the weather file is missing or cannot be read. In a CarverSession,
        also if any path that is given names a missing file, even if the mode
        does not use it. Without a session, a missing file of simulated weights
        raises ValueError.
    RuntimeError
        If gendaymtx is missing or fails.

    Notes
    -----
    irradiance
        Solar energy from the patch over the hours, direct and diffuse, in
        kWh/m² on a plane that faces the patch.
    benefit
        The same, but only for the hours in which the sun helps to heat a
        building. Without simulated weights, these are the hours with an outdoor
        temperature below `balance_temperature` - `balance_offset`. The sun is
        harmful above `balance_temperature` + `balance_offset`.
    daylight
        Light from the patch under the CIE overcast sky, as a share of the whole
        sky.
    radiative_cooling
        Heat that a horizontal surface loses to the patch as long-wave
        radiation, as a share of the heat lost to all patches that count (see
        `min_sky_elevation_deg`).

    The formulas are in `compute_EPW_based_weights` and
    `compute_radiative_cooling_weights`.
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

    if mode_key == 'daylight':
        return compute_EPW_based_weights(
            mode_key,
            # The overcast sky needs no weather file and no hours.
            None,
            None,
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
