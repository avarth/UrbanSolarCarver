"""Simulate a room over a year, and find if the sun of each hour helps.

The room is simulated with the simple hourly method of ISO 13790 (2008, Annex
C). The solar gain of each hour is then changed a little, to see what one more
watt-hour in that hour does over the year. The result is two series of 8760
values between 0 and 1. `benefit` is the heating that a watt-hour saves, and
`harm` the cooling that it adds. In a room without heating and cooling,
`benefit` comes from the degree-hours below a comfort band that the watt-hour
removes. `harm` comes from those above the band that it adds.

Contents
--------
- Heated and cooled: `simulate` and `attribute_solar_gains`.
- Without heating and cooling, called free-running: `simulate_free_running` and
  `attribute_free_running`.

Conventions
-----------
Index 0 of an hourly series is the first hour of 1 January, in a year of 365
days. Powers are in W, conductances in W/K and temperatures in °C. Heating power
is positive and cooling power negative.

Background
----------
The method treats the room as an electrical circuit with five conductances and
one heat capacity (5R1C). Three temperatures are unknown: those of the air, the
internal surfaces and the thermal mass. Only the mass stores heat.

The tests compare `simulate` with RC_BuildingSimulator of ETH Zurich. For three
rooms, annual heating and cooling agree within 1 Wh or one part in a million.
The tests give `simulate` the conductances of that program, so they do not check
`ZoneParams.from_archetype`.

ISO 13790 was withdrawn in 2017 and replaced by ISO 52016-1. More about the
method and its limits is in `docs/simulated-weights.md`.

References
----------
ISO 13790:2008. Energy performance of buildings - Calculation of energy use for
space heating and cooling.
Jayathissa, P., Luzzatto, M., Schmidli, J., Hofer, J., Nagy, Z. and Schlueter,
A. (2017). Optimising building net energy demand with dynamic BIPV shading.
Applied Energy 202, 726-735. doi:10.1016/j.apenergy.2017.05.083
RC_BuildingSimulator:
https://github.com/architecture-building-systems/RC_BuildingSimulator
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from typing import Tuple

import numpy as np

from ..settings.archetype_defaults import FREE_RUNNING_DEFAULTS
from .room_properties import H_MS, HOURS, ZoneParams, hourly_loss_coefficient

log = logging.getLogger(__name__)


@dataclass
class SimulationResult:
    """Simulated year of a heated and cooled room.

    Attributes
    ----------
    q_heating_wh, q_cooling_wh : float
        Annual heating and cooling demand in Wh. Both are positive.
    t_air : numpy.ndarray
        Air temperature of each hour in °C, with heating and cooling.
    t_m : numpy.ndarray
        Temperature of the mass at the end of each hour in °C.
    demand_w : numpy.ndarray
        Heating (positive) or cooling (negative) power of each hour in W.
    """
    q_heating_wh: float
    q_cooling_wh: float
    t_air: np.ndarray
    t_m: np.ndarray
    demand_w: np.ndarray


def _hourly_constants(p: ZoneParams):
    """Return the coefficients of the equations that `_air_temperature` solves.

    If `p.h_ve` is hourly, those that depend on it have the shape (8760,).

    Notes
    -----
    h1, h2 and h3 build up the conductance between the outdoor air and the mass,
    by way of the room (ISO 13790, C.6 to C.8):

        h1 = air change and air to surfaces, in series
        h2 = h1 and the windows, in parallel
        h3 = h2 and surfaces to mass, in series

    m_frac and st_frac are the shares that the mass and the surfaces receive of
    the solar gains and of half the internal gains. Their sum is below 1: the
    rest is lost through the windows.
    """
    h_ve = p.h_ve
    h1 = 1.0 / (1.0 / h_ve + 1.0 / p.h_tr_is)
    h2 = h1 + p.h_tr_w
    h3 = 1.0 / (1.0 / h2 + 1.0 / p.h_tr_ms)
    m_frac = p.a_m / p.a_t
    st_frac = 1.0 - m_frac - p.h_tr_w / (H_MS * p.a_t)
    c_h = p.c_m / 3600.0
    denom_m = c_h + 0.5 * (h3 + p.h_tr_em)
    coef_prev = c_h - 0.5 * (h3 + p.h_tr_em)
    return h_ve, h1, h2, h3, m_frac, st_frac, denom_m, coef_prev


def _constants_by_hour(consts):
    """Return the result of `_hourly_constants` as one tuple per hour.

    None if no constant changes from hour to hour.
    """
    if not any(np.ndim(c) for c in consts):
        return None
    columns = [np.broadcast_to(np.asarray(c, dtype=np.float64), (HOURS,)).tolist()
               for c in consts]
    return list(zip(*columns))


def _air_temperature(p, consts, t_m_prev, t_e, phi_int, phi_sol, phi_hc):
    """Return the air temperature of an hour and the mass temperature after it.

    The heat balance of the mass is solved with the mean of its temperatures at
    the start and the end of the hour (Crank-Nicolson). The surfaces and the air
    store no heat, so their temperatures follow directly.

    Parameters
    ----------
    p : ZoneParams
        The room.
    consts : tuple
        Constants of this hour, from `_hourly_constants`.
    t_m_prev : numpy.ndarray
        Temperature of the mass at the start of the hour.
    t_e : float
        Outdoor temperature.
    phi_int, phi_sol, phi_hc : float or numpy.ndarray
        Internal gains, solar gains, and heating (positive) or cooling
        (negative) power.

    Returns
    -------
    t_air, t_m_next : numpy.ndarray
        Air temperature of the hour, and temperature of the mass at its end.

    Notes
    -----
    Half of the internal gains and all of `phi_hc` go to the air. The solar
    gains and the other half go to the surfaces and the mass.

    The balance of the mass over one hour is:

        c_m / 3600 * (t_m_next - t_m_prev)
            = phi_m_tot - (h3 + h_tr_em) * (t_m_next + t_m_prev) / 2

    phi_m_tot is the heat flow to the mass, in W, if the mass were at 0 °C.
    Solved for t_m_next, this is equation C.4 of ISO 13790.
    """
    h_ve, h1, h2, h3, m_frac, st_frac, denom_m, coef_prev = consts
    gains = 0.5 * phi_int + phi_sol
    # ISO 13790, C.1 to C.3: the parts of the gains. The heating or cooling
    # power goes to the air.
    phi_ia = 0.5 * phi_int + phi_hc
    phi_st = st_frac * gains
    phi_m = m_frac * gains
    # C.5. The supply air has the outdoor temperature.
    phi_m_tot = phi_m + p.h_tr_em * t_e + h3 * (
        phi_st + p.h_tr_w * t_e + h1 * (phi_ia / h_ve + t_e)
    ) / h2
    # C.4
    t_m_next = (t_m_prev * coef_prev + phi_m_tot) / denom_m
    # C.9
    t_m_avg = 0.5 * (t_m_next + t_m_prev)
    # C.10
    t_s = (
        p.h_tr_ms * t_m_avg + phi_st + p.h_tr_w * t_e
        + h1 * (t_e + phi_ia / h_ve)
    ) / (p.h_tr_ms + p.h_tr_w + h1)
    # C.11
    t_air = (p.h_tr_is * t_s + h_ve * t_e + phi_ia) / (
        p.h_tr_is + h_ve
    )
    return t_air, t_m_next


# Simulated hours between two progress reports. One run of the year gives 20
# reports.
_PROGRESS_HOURS = HOURS // 20


def _rows_started(h: int, n: int, states) -> int:
    """Return how many of the `n` rows of `_march` are computed in hour `h`.

    Each row after row 0 is a year in which the solar gain of one hour is
    changed. Before that hour it equals row 0, so it is not computed, which
    halves the work. When its hour comes, the values of row 0 are copied to it
    here, in place, in each array of `states`.
    """
    if n == 1:
        return 1
    for state in states:
        state[1 + 2 * h:3 + 2 * h] = state[0]
    return 3 + 2 * h


def _effect_after_new_year(t_m, phi_sol_base, hour):
    """Return the effect of the changed solar gains after the end of the year.

    The rows are the simulated years of `_march`. At the end of 31 December
    their mass temperatures still differ, because the mass stores heat. All rows
    therefore continue into January, with the unchanged inputs of the same year.
    They stop when the range of their mass temperatures is at most 1 % of that
    on 31 December.

    Parameters
    ----------
    t_m : numpy.ndarray
        Mass temperature of each row at the end of the year in °C.
    phi_sol_base : array_like
        Solar gains of the year in W, without changes.
    hour : callable
        The function `hour` of `_march` or `_march_free`. For the rows in one
        hour it returns the next mass temperature and two results: heating and
        cooling demand, or the weighted degree-hours below and above the comfort
        band. Further values are ignored.

    Returns
    -------
    first, second : numpy.ndarray
        Sums of the two results of `hour` for each row, minus those of row 0.
    """
    first, second = np.zeros(t_m.size), np.zeros(t_m.size)
    enough = 0.01 * np.ptp(t_m)
    for h in range(HOURS):
        if h % 24 == 0 and np.ptp(t_m) <= enough:
            break
        t_m, a, b, *_ = hour(h, t_m, float(phi_sol_base[h]))
        first += a - a[0]
        second += b - b[0]
    return first, second


def _march(p, t_out, phi_int, phi_sol_base, *, deltas: float | None = None,
           t_m_init: float = 20.0, record_series: bool = False, progress=None):
    """Simulate a heated and cooled room over the 8760 hours of a year.

    With `deltas`, many years are simulated together, one per row. Row 0 is the
    year as given. In rows 1 + 2t and 2 + 2t, the solar gain of hour t is larger
    and smaller by `deltas`, in W.

    Parameters
    ----------
    p, t_out, phi_int, phi_sol_base, t_m_init
        As in `simulate`.
    deltas : float, optional
        None simulates only the year as given.
    record_series : bool
        Whether to return the hourly values of row 0.
    progress : callable, optional
        Called with the share of the year that is done, 0 to 1.

    Returns
    -------
    q_h, q_c : numpy.ndarray
        Annual heating and cooling demand of each row in Wh. In the changed rows
        it includes the effect of the change after 31 December.
    series_air, series_tm, series_demand : numpy.ndarray or None
        Hourly series of row 0, as in `SimulationResult`.

    Notes
    -----
    The demand of an hour follows ISO 13790, C.4.2. The air temperature is
    computed without heating and cooling (t_0) and with a test power of 10 W per
    m² of floor (t_10). If t_0 is outside the set points, the power that is
    needed is:

        phi_nd = phi_10 * (t_set - t_0) / (t_10 - t_0)

    This is exact, because the air temperature depends linearly on the power.
    The power has no upper limit.
    """
    consts = _hourly_constants(p)
    consts_by_hour = _constants_by_hour(consts)
    phi_10 = 10.0 * p.floor_area

    if deltas is None:
        n = 1
    else:
        n = 1 + 2 * HOURS
    t_m = np.full(n, float(t_m_init))
    q_h = np.zeros(n)
    q_c = np.zeros(n)
    series_air = np.empty(HOURS) if record_series else None
    series_tm = np.empty(HOURS) if record_series else None
    series_demand = np.empty(HOURS) if record_series else None

    def hour(h, t_m_start, phi_sol):
        c = consts if consts_by_hour is None else consts_by_hour[h]
        t_e = float(t_out[h])
        p_int = float(phi_int[h])
        t_air_0, _ = _air_temperature(p, c, t_m_start, t_e, p_int, phi_sol, 0.0)
        heat = t_air_0 < p.t_set_heating
        cool = t_air_0 > p.t_set_cooling

        t_air_10, _ = _air_temperature(p, c, t_m_start, t_e, p_int, phi_sol,
                                       phi_10)
        slope = t_air_10 - t_air_0
        t_set = np.where(heat, p.t_set_heating, p.t_set_cooling)
        with np.errstate(divide="ignore", invalid="ignore"):
            phi_nd = phi_10 * (t_set - t_air_0) / slope
        phi_nd = np.where(heat | cool, phi_nd, 0.0)

        t_air, t_m_next = _air_temperature(p, c, t_m_start, t_e, p_int, phi_sol,
                                           phi_nd)
        return t_m_next, np.maximum(phi_nd, 0.0), np.maximum(-phi_nd, 0.0), t_air, phi_nd

    for h in range(HOURS):
        if progress is not None and h and h % _PROGRESS_HOURS == 0:
            progress(h / HOURS)
        k = _rows_started(h, n, (t_m, q_h, q_c))
        if deltas is None:
            phi_sol = float(phi_sol_base[h])
        else:
            phi_sol = np.full(k, float(phi_sol_base[h]))
            phi_sol[1 + 2 * h] += deltas
            phi_sol[2 + 2 * h] -= deltas
        t_m[:k], heating, cooling, t_air, phi_nd = hour(h, t_m[:k], phi_sol)
        q_h[:k] += heating
        q_c[:k] += cooling
        if record_series:
            series_air[h], series_tm[h], series_demand[h] = t_air[0], t_m[0], phi_nd[0]

    if deltas is not None:
        heating, cooling = _effect_after_new_year(t_m, phi_sol_base, hour)
        q_h += heating
        q_c += cooling
    if progress is not None:
        progress(1.0)
    return q_h, q_c, series_air, series_tm, series_demand


def simulate(p: ZoneParams, t_out, phi_int, phi_sol,
             t_m_init: float = 20.0) -> SimulationResult:
    """Simulate a heated and cooled room over a year.

    The simple hourly method of ISO 13790 gives, in each hour, the heating or
    cooling power that keeps the air between the set points.

    Parameters
    ----------
    p : ZoneParams
        The room.
    t_out : array_like
        Outdoor air temperature in °C, shape (8760,).
    phi_int, phi_sol : array_like
        Internal gains, and solar gains through the windows, in W, shape
        (8760,).
    t_m_init : float
        Temperature of the mass at the start of the year in °C.

    Returns
    -------
    SimulationResult
        Annual demands and hourly series.

    Raises
    ------
    ValueError
        If a series does not have 8760 values.
    """
    t_out = np.asarray(t_out, dtype=np.float64)
    phi_int = np.asarray(phi_int, dtype=np.float64)
    phi_sol = np.asarray(phi_sol, dtype=np.float64)
    for name, arr in (("t_out", t_out), ("phi_int", phi_int),
                      ("phi_sol", phi_sol)):
        if arr.shape != (HOURS,):
            raise ValueError(f"{name} must have shape ({HOURS},), "
                             f"got {arr.shape}")
    q_h, q_c, s_air, s_tm, s_dem = _march(
        p, t_out, phi_int, phi_sol, t_m_init=t_m_init, record_series=True
    )
    return SimulationResult(
        q_heating_wh=float(q_h[0]),
        q_cooling_wh=float(q_c[0]),
        t_air=s_air, t_m=s_tm, demand_w=s_dem,
    )


def attribute_solar_gains(p: ZoneParams, t_out, phi_int, phi_sol,
                     eps: float = 1.0,
                     t_m_init: float = 20.0, progress=None) -> Tuple[np.ndarray, np.ndarray]:
    """Return the benefit and harm of the sun for a heated and cooled room.

    The benefit of an hour is the annual heating that one more watt-hour of sun
    in that hour saves. The harm is the annual cooling that it adds. Both are
    estimated by central differences: the year is simulated with a slightly
    larger and a slightly smaller gain.

    Parameters
    ----------
    p : ZoneParams
        The room.
    t_out, phi_int, phi_sol : array_like
        As in `simulate`. Their shapes are not checked.
    eps : float
        Change of the solar gain in W.
    t_m_init : float
        Temperature of the mass at the start of the year in °C.
    progress : callable, optional
        Called with the share of the year that is done, 0 to 1.

    Returns
    -------
    benefit, harm : numpy.ndarray
        Shape (8760,), 0 to 1. Values outside this range are clipped, with a
        warning in the log if one is outside by more than 0.02.

    Notes
    -----
    With Q(d) the annual demand in Wh if the solar gain of hour t changes by d:

        benefit[t] = (Q_heating(-eps) - Q_heating(+eps)) / (2 * eps)
        harm[t]    = (Q_cooling(+eps) - Q_cooling(-eps)) / (2 * eps)

    The mass stores part of the heat, so the sun at noon can save heating in the
    evening. The value stays below 1, because part of the gain leaves through
    the walls and windows. The largest is 0.88 for
    `configs/archetype_example.yaml`.

    The values hold for small changes only. If the air is just at a set point,
    the result is the mean of the slopes on both sides.

    Heat that the mass still holds on 31 December counts too. It is followed
    into January, with the weather of the same year.
    """
    benefit, harm, _ = _conditioned_weights(p, t_out, phi_int, phi_sol, eps, t_m_init, progress)
    return benefit, harm


def _conditioned_weights(p: ZoneParams, t_out, phi_int, phi_sol, eps: float = 1.0, t_m_init: float = 20.0,
                         progress=None) -> Tuple[np.ndarray, np.ndarray, SimulationResult]:
    """Return the benefit, the harm and the simulated year of `simulate`.

    The parameters are those of `attribute_solar_gains`. The year as given is
    row 0 of its simulation, so one run gives all three.
    """
    t_out, phi_int, phi_sol = (np.asarray(a, dtype=np.float64) for a in (t_out, phi_int, phi_sol))
    q_h, q_c, s_air, s_tm, s_dem = _march(p, t_out, phi_int, phi_sol, deltas=float(eps),
                                          t_m_init=t_m_init, record_series=True, progress=progress)
    base = SimulationResult(q_heating_wh=float(q_h[0]), q_cooling_wh=float(q_c[0]), t_air=s_air, t_m=s_tm, demand_w=s_dem)
    d_qh = (q_h[1::2] - q_h[2::2]) / (2.0 * eps)
    d_qc = (q_c[1::2] - q_c[2::2]) / (2.0 * eps)
    benefit = -d_qh
    harm = d_qc
    tol = 0.02
    for name, arr in (("benefit", benefit), ("harm", harm)):
        low, high = float(arr.min()), float(arr.max())
        if low < -tol or high > 1.0 + tol:
            log.warning(
                "attribute_solar_gains: %s outside [0, 1] beyond switching "
                "tolerance (min %.3f, max %.3f); check inputs.", name, low, high,
            )
    return np.clip(benefit, 0.0, 1.0), np.clip(harm, 0.0, 1.0), base


@dataclass
class FreeRunningResult:
    """Simulated year of a room without heating and cooling.

    Attributes
    ----------
    underheating_kh, overheating_kh : float
        Degree-hours below and above the comfort band, in K·h.
    hours_below, hours_above : int
        Number of hours below and above the comfort band.
    t_air, t_m : numpy.ndarray
        As in `SimulationResult`.
    window_share : numpy.ndarray
        How far the windows are open in each hour, 0 (closed) to 1.
    """
    underheating_kh: float
    overheating_kh: float
    hours_below: int
    hours_above: int
    t_air: np.ndarray
    t_m: np.ndarray
    window_share: np.ndarray


def _march_free(p, t_out, phi_int, phi_sol_base, h_open: float, vent_above: float, *, deltas: float | None = None,
                t_m_init: float = 20.0, record_series: bool = False, progress=None):
    """Simulate a room without heating and cooling over a year.

    Each hour is computed with closed and with fully open windows. If the air
    would be too warm, the result is interpolated between the two. The rows are
    those of `_march`.

    Parameters
    ----------
    p, t_out, phi_int, phi_sol_base, h_open, vent_above
        As in `simulate_free_running`.
    deltas, t_m_init, record_series, progress
        As in `_march`.

    Returns
    -------
    under, over : numpy.ndarray
        Degree-hours of each row below and above the comfort band, each times
        the `hourly_loss_coefficient` of its hour, in Wh. The Notes of
        `attribute_free_running` give the reason. In the changed rows they
        include the effect of the change after 31 December.
    series_air, series_tm, series_share : numpy.ndarray or None
        Hourly series of row 0, as in `FreeRunningResult`.

    Notes
    -----
    The windows open just enough to bring the air down to `vent_above`:

        share = (t_closed - vent_above) / (t_closed - t_open)

    The share is limited to 1. It is 0 if the air is not above `vent_above`, or
    if opening would not cool it.
    """
    open_p = replace(p, h_ve=p.h_ve + h_open)
    closed, opened = _hourly_constants(p), _hourly_constants(open_p)
    closed_by_hour, opened_by_hour = _constants_by_hour(closed), _constants_by_hour(opened)
    n = 1 if deltas is None else 1 + 2 * HOURS
    t_m = np.full(n, float(t_m_init))
    under, over = np.zeros(n), np.zeros(n)
    loss = hourly_loss_coefficient(p)
    series_air = np.empty(HOURS) if record_series else None
    series_tm = np.empty(HOURS) if record_series else None
    series_share = np.empty(HOURS) if record_series else None
    low, high = p.t_set_heating, p.t_set_cooling

    def hour(h, t_m_start, phi_sol):
        c = closed_by_hour[h] if closed_by_hour is not None else closed
        o = opened_by_hour[h] if opened_by_hour is not None else opened
        t_e = float(t_out[h])
        p_int = float(phi_int[h])
        t_closed, tm_closed = _air_temperature(p, c, t_m_start, t_e, p_int, phi_sol, 0.0)
        t_open, tm_open = _air_temperature(open_p, o, t_m_start, t_e, p_int, phi_sol, 0.0)
        drop = t_closed - t_open
        cools = drop > 0.0
        share = np.where((t_closed > vent_above) & cools,
                         np.clip((t_closed - vent_above) / np.where(cools, drop, 1.0), 0.0, 1.0), 0.0)
        t_air = t_closed - share * drop
        t_m_next = tm_closed - share * (tm_closed - tm_open)
        return t_m_next, loss[h] * np.maximum(low - t_air, 0.0), loss[h] * np.maximum(t_air - high, 0.0), t_air, share

    for h in range(HOURS):
        if progress is not None and h and h % _PROGRESS_HOURS == 0:
            progress(h / HOURS)
        k = _rows_started(h, n, (t_m, under, over))
        phi_sol = np.full(k, float(phi_sol_base[h]))
        if deltas is not None:
            phi_sol[1 + 2 * h] += deltas
            phi_sol[2 + 2 * h] -= deltas
        t_m[:k], colder, warmer, t_air, share = hour(h, t_m[:k], phi_sol)
        under[:k] += colder
        over[:k] += warmer
        if record_series:
            series_air[h], series_tm[h], series_share[h] = t_air[0], t_m[0], share[0]

    if deltas is not None:
        colder, warmer = _effect_after_new_year(t_m, phi_sol_base, hour)
        under += colder
        over += warmer
    if progress is not None:
        progress(1.0)
    return under, over, series_air, series_tm, series_share


def _free_running_result(p, t_air, t_m, window_share) -> FreeRunningResult:
    """Return the year, with hours and degree-hours outside the comfort band."""
    colder, warmer = p.t_set_heating - t_air, t_air - p.t_set_cooling
    return FreeRunningResult(underheating_kh=float(colder[colder > 0].sum()), overheating_kh=float(warmer[warmer > 0].sum()),
                             hours_below=int((colder > 0).sum()), hours_above=int((warmer > 0).sum()),
                             t_air=t_air, t_m=t_m, window_share=window_share)


def _hourly_arrays(t_out, phi_int, phi_sol):
    """Return the series as float arrays. ValueError if one is not hourly."""
    arrays = [np.asarray(a, dtype=np.float64) for a in (t_out, phi_int, phi_sol)]
    for name, arr in zip(("t_out", "phi_int", "phi_sol"), arrays):
        if arr.shape != (HOURS,):
            raise ValueError(f"{name} must have shape ({HOURS},), got {arr.shape}")
    return arrays


def _periodic_start(p, t_out, phi_int, phi_sol, h_open: float, vent_above: float) -> float:
    """Return a mass temperature with which the year begins as it ends.

    It is the temperature at the end of a year that starts at 20 °C. If the year
    itself started at 20 °C, the mass temperature would be wrong by more than
    0.1 K in the first 3 days for `configs/archetype_example.yaml`. For a very
    heavy, well insulated room it can be more than a week.
    """
    *_, series_tm, _ = _march_free(p, t_out, phi_int, phi_sol, h_open, vent_above, record_series=True)
    return float(series_tm[-1])


def simulate_free_running(p: ZoneParams, t_out, phi_int, phi_sol, h_open: float = 0.0,
                          vent_above: float = FREE_RUNNING_DEFAULTS["vent_above"],
                          t_m_init: "float | None" = None) -> FreeRunningResult:
    """Simulate a room without heating and cooling over a year.

    The simple hourly method of ISO 13790 gives the air temperature of each
    hour. The windows open if the room is too warm and the outdoor air can cool
    it.

    Parameters
    ----------
    p : ZoneParams
        The room. Its set points are the limits of the comfort band.
    t_out, phi_int, phi_sol : array_like
        As in `simulate`.
    h_open : float
        Conductance that fully open windows add, in W/K, from
        `window_conductance`. 0 keeps the windows closed.
    vent_above : float
        Air temperature in °C above which the windows open.
    t_m_init : float, optional
        Temperature of the mass at the start of the year in °C. If None, the
        year is first simulated from 20 °C, and its last mass temperature is
        taken (see `_periodic_start`).

    Returns
    -------
    FreeRunningResult
        Hours and degree-hours outside the comfort band, and hourly series.

    Raises
    ------
    ValueError
        If a series does not have 8760 values.
    """
    t_out, phi_int, phi_sol = _hourly_arrays(t_out, phi_int, phi_sol)
    if t_m_init is None:
        t_m_init = _periodic_start(p, t_out, phi_int, phi_sol, h_open, vent_above)
    _, _, *series = _march_free(p, t_out, phi_int, phi_sol, h_open, vent_above, t_m_init=t_m_init, record_series=True)
    return _free_running_result(p, *series)


def attribute_free_running(p: ZoneParams, t_out, phi_int, phi_sol, h_open: float = 0.0,
                           vent_above: float = FREE_RUNNING_DEFAULTS["vent_above"], eps: float = 10.0,
                           t_m_init: "float | None" = None, progress=None) -> Tuple[np.ndarray, np.ndarray]:
    """Return the benefit and harm of the sun for a free-running room.

    The benefit of an hour is the degree-hours below the comfort band that one
    more watt-hour of sun in that hour removes. The harm is the degree-hours
    above the band that it adds. Both are estimated by central differences. The
    degree-hours are multiplied by the heat loss coefficient of their hour, so
    that the value is a share of the gain.

    Parameters
    ----------
    p, t_out, phi_int, phi_sol, h_open, vent_above, t_m_init
        As in `simulate_free_running`.
    eps : float
        Change of the solar gain in W.
    progress : callable, optional
        Called with the share of the year that is done, 0 to 1.

    Returns
    -------
    benefit, harm : numpy.ndarray
        Shape (8760,), 0 to 1. Values outside this range are clipped, with a
        warning in the log if one is outside by more than 0.02.

    Raises
    ------
    ValueError
        If a series does not have 8760 values.

    Notes
    -----
    With H[h] the `hourly_loss_coefficient` in W/K, and cold[h] and hot[h] the
    kelvins below and above the band in the hour h:

        under = sum over h of H[h] * cold[h]
        over  = sum over h of H[h] * hot[h]
        benefit[t] = (under(-eps) - under(+eps)) / (2 * eps)
        harm[t]    = (over(+eps) - over(-eps)) / (2 * eps)

    If a room below the band loses H watts per degree, 1 Wh that all goes into
    warming it removes 1 / H degree-hours. This counts as 1. The sun warms the
    surfaces and the mass first, and part of its heat leaves without warming the
    air. The largest benefit is 0.93 for `configs/archetype_example.yaml`.

    H changes from hour to hour if the fresh air follows a schedule. At night
    without fresh air the room loses less heat per degree, so 1 Wh removes more
    degree-hours, and each of them counts less.

    The slope of the degree-hours jumps where the air crosses a limit of the
    band. The step of 10 W averages over such jumps.

    Heat that the mass still holds on 31 December counts too, as in
    `attribute_solar_gains`.
    """
    benefit, harm, _ = _free_running_weights(p, t_out, phi_int, phi_sol, h_open, vent_above, eps, t_m_init, progress)
    return benefit, harm


def _free_running_weights(p: ZoneParams, t_out, phi_int, phi_sol, h_open: float, vent_above: float, eps: float,
                          t_m_init: "float | None" = None, progress=None) -> Tuple[np.ndarray, np.ndarray, FreeRunningResult]:
    """Return the benefit, the harm and the year of `simulate_free_running`.

    The parameters are those of `attribute_free_running`. The year as given is
    row 0 of its simulation, so one run gives all three.
    """
    t_out, phi_int, phi_sol = _hourly_arrays(t_out, phi_int, phi_sol)
    if t_m_init is None:
        t_m_init = _periodic_start(p, t_out, phi_int, phi_sol, h_open, vent_above)
    under, over, *series = _march_free(p, t_out, phi_int, phi_sol, h_open, vent_above, deltas=float(eps), t_m_init=t_m_init,
                                       record_series=True, progress=progress)
    base = _free_running_result(p, *series)
    benefit = (under[2::2] - under[1::2]) / (2.0 * eps)
    harm = (over[1::2] - over[2::2]) / (2.0 * eps)
    tol = 0.02
    for name, arr in (("benefit", benefit), ("harm", harm)):
        low, high = float(arr.min()), float(arr.max())
        if low < -tol or high > 1.0 + tol:
            log.warning("attribute_free_running: %s outside [0, 1] beyond tolerance (min %.3f, max %.3f); check inputs.",
                        name, low, high)
    return np.clip(benefit, 0.0, 1.0), np.clip(harm, 0.0, 1.0), base
