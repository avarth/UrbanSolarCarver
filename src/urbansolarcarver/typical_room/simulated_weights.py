"""Calculate the weights of the sun for one room, and write or read their file.

The weights are two numbers from 0 to 1 for each hour of the year. `benefit` is
the share of one more watt-hour of sun that saves heating or removes
underheating. `harm` is the share that adds cooling or overheating.
`generate_simulated_weights` does the whole calculation: the solar gains of the
windows, the simulated year of the room, and the weights. The file holds the two
series of 8760 values and a description of the calculation.
`docs/simulated-weights.md` explains the method and the file.
"""
from __future__ import annotations

import functools
import json
from pathlib import Path
from typing import Sequence, Tuple

import numpy as np

from ..settings.archetype_defaults import ARCHETYPE_DEFAULTS, FREE_RUNNING_DEFAULTS, OPERATIONS
from ..settings.site_location import SiteLocation
from ..settings.weather_file import read_weather_file
from .room_properties import HOURS, ZoneParams, check_window_opening, expand_shoebox, loss_coefficient, window_conductance
from .room_simulation import _conditioned_weights, _free_running_weights
from .window_sun import _shading_factors, _summed_gains, _window_gains, sun_up_hours

SCHEMA_VERSION = 2
# Versions 1 and 2 hold the same two series. Version 2 files of 30 and 31
# October 2026 can also hold series for one room per facade direction
# (hourly.directions). The reader ignores these.
READABLE_SCHEMA_VERSIONS = (1, 2)


def _rounded(series) -> list:
    return [round(float(v), 6) for v in series]


def write_simulated_weights(path, benefit, harm, meta: dict) -> Path:
    """Write a weights file and return its path.

    The values are rounded to 6 decimals. A missing folder is created.

    Parameters
    ----------
    path : str or Path
        The file to write.
    benefit, harm : array_like
        Hourly series, shape (8760,), 0 to 1.
    meta : dict
        Description of the calculation. `docs/simulated-weights.md` lists the
        keys.

    Returns
    -------
    Path
        The path of the file.

    Raises
    ------
    ValueError
        If a series does not have 8760 finite values from 0 to 1.
    """
    benefit = np.asarray(benefit, dtype=np.float64)
    harm = np.asarray(harm, dtype=np.float64)
    _validate_series("benefit", benefit)
    _validate_series("harm", harm)
    hourly = {"benefit": _rounded(benefit), "harm": _rounded(harm)}
    payload = {
        "schema_version": SCHEMA_VERSION,
        "meta": meta,
        "hourly": hourly,
    }
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _read_payload(path: Path) -> dict:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Cannot read simulated-weights artifact {path}: {exc}") from exc
    version = payload.get("schema_version")
    if version not in READABLE_SCHEMA_VERSIONS:
        raise ValueError(
            f"{path}: unsupported simulated-weights schema_version {version!r} "
            f"(expected one of {list(READABLE_SCHEMA_VERSIONS)})"
        )
    return payload


def read_simulated_weights(path) -> Tuple[np.ndarray, np.ndarray, dict]:
    """Return the series and the description of a weights file.

    Parameters
    ----------
    path : str or Path
        The file to read.

    Returns
    -------
    benefit, harm : numpy.ndarray
        Hourly series, shape (8760,), 0 to 1.
    meta : dict
        Description of the calculation.

    Raises
    ------
    ValueError
        If the file cannot be read, has an unknown version, or a series does not
        have 8760 finite values from 0 to 1.
    """
    path = Path(path)
    payload = _read_payload(path)
    hourly = payload.get("hourly") or {}
    benefit = np.asarray(hourly.get("benefit", ()), dtype=np.float64)
    harm = np.asarray(hourly.get("harm", ()), dtype=np.float64)
    _validate_series(f"{path}: benefit", benefit)
    _validate_series(f"{path}: harm", harm)
    return benefit, harm, dict(payload.get("meta") or {})


def _validate_series(name: str, arr: np.ndarray) -> None:
    if arr.shape != (HOURS,):
        raise ValueError(f"{name}: expected {HOURS} hourly values, "
                         f"got shape {arr.shape}")
    if not np.isfinite(arr).all():
        raise ValueError(f"{name}: contains non-finite values")
    if arr.min() < 0.0 or arr.max() > 1.0:
        raise ValueError(f"{name}: values must lie in [0, 1] "
                         f"(min {arr.min():.4f}, max {arr.max():.4f})")


_HEATMAP_TITLES = {
    "conditioned": ("benefit: marginal solar offsets HEATING", "harm: marginal solar becomes COOLING load"),
    "free_running": ("benefit: marginal solar removes UNDERHEATING", "harm: marginal solar adds OVERHEATING"),
}


def _save_heatmaps(benefit: np.ndarray, harm: np.ndarray, path, operation: str = "conditioned") -> "Path | None":
    """Save a picture of the weights by day and hour, and return its path.

    None if matplotlib is not installed. `operation` decides the titles.
    """
    try:
        # pyplot is avoided, because it chooses a backend that may need a
        # screen. Figure needs none.
        from matplotlib.figure import Figure
    except ImportError:
        return None
    days = HOURS // 24
    fig = Figure(figsize=(13, 3.6))
    ax1, ax2 = fig.subplots(1, 2, sharey=True)
    benefit_title, harm_title = _HEATMAP_TITLES[operation]
    for ax, series, title, cmap in (
        (ax1, benefit, benefit_title, "YlOrRd"),
        (ax2, harm, harm_title, "PuBu"),
    ):
        im = ax.imshow(series.reshape(days, 24).T, aspect="auto",
                       origin="lower", cmap=cmap, vmin=0.0, vmax=1.0)
        ax.set_title(title, fontsize=10)
        ax.set_xlabel("day of year")
        fig.colorbar(im, ax=ax)
    ax1.set_ylabel("hour of day")
    fig.tight_layout()
    path = Path(path)
    fig.savefig(str(path), bbox_inches="tight", dpi=120)
    return path


# Share of the time of each step, for the progress report. Measured on 3
# November 2026: 0.7 s for the weather and windows, 3.2 s for the weights.
_ROOM_STEP_SHARES = {"windows": 0.17, "attribution": 0.83}


def _room_weights(epw_path: str, arch: dict, internal_gains_w_m2, eps: float, outdoor_temperature,
                  progress=None, operation: str = "conditioned", site: SiteLocation | None = None) -> dict:
    """Return the weights of one room and the results of its simulated year.

    `arch` is a room from `expand_shoebox`. `outdoor_temperature` is a function
    that returns the hourly series. It is called after most checks of the room,
    so that most errors are found before the weather file is read.

    Returns
    -------
    dict
        `benefit`, `harm`, `archetype` (the room as the file records it) and the
        keys of `_OUTCOME_KEYS` for this operation.
    """
    report = progress if progress is not None else (lambda share: None)
    arch = dict(arch)
    vent = {key: arch.pop(key) for key in FREE_RUNNING_DEFAULTS if key in arch}
    vent = check_window_opening(operation, vent)
    profile = arch.pop("internal_gains_profile_w_m2", None)
    flat = arch.pop("internal_gains_w_m2", None)
    if internal_gains_w_m2 is None:
        if profile is not None and flat is not None:
            raise ValueError(
                "archetype: specify either internal_gains_w_m2 or "
                "internal_gains_profile_w_m2, not both"
            )
        internal_gains_w_m2 = (profile if profile is not None
                               else flat if flat is not None
                               else ARCHETYPE_DEFAULTS["internal_gains_w_m2"])
    shading_permanent = arch.pop("shading_permanent", None)
    shading_hot = arch.pop("shading_hot", None)
    hot_months = arch.pop("hot_months", None)
    hot_period = arch.pop("shading_hot_period", None)
    windows = arch.pop("windows", None)
    if not windows:
        raise ValueError(
            "archetype must define 'windows' ([azimuth_deg, area_m2, g_value] "
            "entries) or shoebox geometry (width/length/height/wwr)"
        )
    shading = _shading_factors(windows, shading_permanent, shading_hot,
                               hot_months, hot_period)
    params = ZoneParams.from_archetype(**arch)
    t_out = outdoor_temperature()

    window_gains = _window_gains(epw_path, windows, site)
    report(_ROOM_STEP_SHARES["windows"])
    phi_sol = _summed_gains(window_gains, shading)
    if shading is not None:
        unshaded = _summed_gains(window_gains)
        # The weights are later multiplied by the radiation of the open sky,
        # without the shading of the windows. They are therefore reduced by the
        # share of the sun that the shading lets through.
        f_eff = np.divide(phi_sol, unshaded,
                          out=np.ones(HOURS), where=unshaded > 0.0)

    gains = np.asarray(internal_gains_w_m2, dtype=np.float64)
    if gains.ndim == 0:
        phi_int = np.full(HOURS, float(gains) * params.floor_area)
    elif gains.shape == (24,):
        phi_int = np.tile(gains, HOURS // 24) * params.floor_area
    elif gains.shape == (HOURS,):
        phi_int = gains * params.floor_area
    else:
        raise ValueError(
            "internal_gains_w_m2 must be a single value, a 24-value "
            f"daily profile or {HOURS} hourly values, got shape {gains.shape}"
        )

    def attribution_progress(share: float) -> None:
        report(_ROOM_STEP_SHARES["windows"] + _ROOM_STEP_SHARES["attribution"] * share)

    if operation == "free_running":
        h_open = window_conductance(arch["volume"], vent["vent_ach"])
        benefit, harm, free = _free_running_weights(params, t_out, phi_int, phi_sol, h_open, vent["vent_above"],
                                                    _FREE_RUNNING_EPS, progress=attribution_progress)
        outcome = {"underheating_kh": free.underheating_kh, "overheating_kh": free.overheating_kh,
                   "hours_below": free.hours_below, "hours_above": free.hours_above,
                   "comfort_band_c": [params.t_set_heating, params.t_set_cooling],
                   "loss_coefficient_w_k": loss_coefficient(params)}
    else:
        benefit, harm, base = _conditioned_weights(params, t_out, phi_int, phi_sol, eps, progress=attribution_progress)
        outcome = {"heating_kwh_m2": base.q_heating_wh / 1000.0 / params.floor_area,
                   "cooling_kwh_m2": base.q_cooling_wh / 1000.0 / params.floor_area}
    report(1.0)
    if shading is not None:
        benefit = benefit * f_eff
        harm = harm * f_eff

    gains_meta = (float(gains) if gains.ndim == 0
                  else [float(v) for v in gains])
    arch_meta = {**arch, "windows": [list(w) for w in windows],
                 "internal_gains_w_m2": gains_meta}
    if np.ndim(arch.get("ach_vent")):
        arch_meta["ach_vent"] = [float(v) for v in arch["ach_vent"]]
    if shading_permanent is not None:
        arch_meta["shading_permanent"] = shading_permanent
    if shading_hot is not None:
        arch_meta["shading_hot"] = shading_hot
        if hot_months is not None:
            arch_meta["hot_months"] = [int(m) for m in hot_months]
        else:
            arch_meta["shading_hot_period"] = [int(d) for d in hot_period]
    if operation == "free_running":
        arch_meta.update(vent)
    return {"benefit": benefit, "harm": harm, "archetype": arch_meta, **outcome}


# Results of the simulated year that are written to the file.
_OUTCOME_KEYS = {"conditioned": ("heating_kwh_m2", "cooling_kwh_m2"),
                 "free_running": ("underheating_kh", "overheating_kh", "hours_below", "hours_above", "comfort_band_c",
                                  "loss_coefficient_w_k")}
_METHODS = {"conditioned": "iso13790-5r1c-perturbation", "free_running": "iso13790-5r1c-free-running-perturbation"}
# In W. The Notes of attribute_free_running give the reason for this step.
_FREE_RUNNING_EPS = 10.0


def generate_simulated_weights(
    epw_path: str,
    archetype: dict,
    out_path,
    internal_gains_w_m2: "float | Sequence[float] | None" = None,
    eps: float = 1.0,
    progress=None,
    site: SiteLocation | None = None,
) -> Path:
    """Calculate the weights of a room and write them to a file.

    The solar gains of the windows are computed from the weather file. The room
    is simulated over the year. Each hour gets two values from 0 to 1, for one
    more watt-hour of sun in that hour. `benefit` is the heating or underheating
    that it saves, and `harm` the cooling or overheating that it adds. Effects
    in later hours count too.

    Parameters
    ----------
    epw_path : str
        Path of the EPW weather file.
    archetype : dict
        The room: the arguments of `ZoneParams.from_archetype` and `windows`
        (see `transmitted_solar_from_epw`), or the box of `expand_shoebox`.
        Optional keys:

        operation : str
            "conditioned" (heated and cooled, the default) or "free_running".
        vent_above, vent_ach : float
            For a free-running room: the air temperature in °C above which the
            windows open, and the air changes per hour that fully open windows
            add.
        internal_gains_w_m2 : float or sequence of float
            Internal gains in W per m² of floor: one value, 24 values for the
            hours of each day, or 8760 values.
        internal_gains_profile_w_m2 : sequence of float
            Another name for the same key. Give only one of the two.
        shading_permanent, shading_hot, hot_months, shading_hot_period
            See `_shading_factors`.
    out_path : str or Path
        The JSON file to write.
    internal_gains_w_m2 : float or sequence of float, optional
        Internal gains that replace those of `archetype`. If neither is given, 5
        W/m².
    eps : float
        Change of the solar gain in W for a heated and cooled room. A
        free-running room always takes 10 W (see `attribute_free_running`).
    progress : callable, optional
        Called about 20 times with the share of the calculation that is done. It
        can get 1 more than once. Only the last call comes after the files are
        written.
    site : SiteLocation, optional
        Location for which the position of the sun is computed. None means that
        of the weather file. The weather is always that of the file.

    Returns
    -------
    Path
        The path of the JSON file. If matplotlib is installed, a picture with
        the same name and the ending .png is written beside it.

    Raises
    ------
    ValueError
        If a check refuses a value of the room.
    FileNotFoundError
        If the weather file does not exist.
    """
    archetype = dict(archetype)
    operation = archetype.pop("operation", "conditioned")
    if operation not in OPERATIONS:
        raise ValueError(f"operation must be one of {', '.join(OPERATIONS)}, got {operation!r}")

    def report(share: float) -> None:
        if progress is not None:
            progress(min(share, 1.0))

    outdoor_temperature = functools.lru_cache(maxsize=1)(lambda: read_weather_file(epw_path).dry_bulb_temperature())
    main = _room_weights(epw_path, expand_shoebox(archetype), internal_gains_w_m2, eps, outdoor_temperature,
                         progress=report, operation=operation, site=site)

    from datetime import datetime, timezone
    meta = {
        "method": _METHODS[operation],
        "operation": operation,
        "epw": str(epw_path),
        "archetype": main["archetype"],
        "eps_w": eps if operation == "conditioned" else _FREE_RUNNING_EPS,
        **{key: main[key] for key in _OUTCOME_KEYS[operation]},
        "sun_up": [int(v) for v in sun_up_hours(epw_path, site)],
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": "usc simulate-weights (iso13790-5r1c)",
    }
    artifact = write_simulated_weights(out_path, main["benefit"], main["harm"], meta)
    _save_heatmaps(main["benefit"], main["harm"], artifact.with_suffix(".png"), operation)
    report(1.0)
    return artifact
