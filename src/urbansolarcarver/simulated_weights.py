"""Calculate how useful the sun is in each hour of the year for one room.

A typical room is simulated over a year with the simple hourly method of ISO
13790 (2008, Annex C). The solar gain of each hour is then changed a little, to
see what one more watt-hour in that hour does over the year. The result is two
series of 8760 values between 0 and 1. `benefit` is the heating that a
watt-hour saves, and `harm` the cooling that it adds. A room without heating and
cooling is judged by its degree-hours outside a comfort band.

Contents
--------
- Room: `ZoneParams` and `expand_shoebox`.
- Heated and cooled: `simulate` and `attribute_solar_gains`.
- Without heating and cooling, called free-running: `simulate_free_running` and
  `attribute_free_running`.
- Sun: `transmitted_solar_from_epw` and `sun_up_hours`.
- `generate_simulated_weights` does the whole calculation and writes the file.

Conventions
-----------
Index 0 of an hourly series is the first hour of 1 January, in a year of 365
days. Powers are in W, conductances in W/K, areas in m² and temperatures in
°C. Heating power is positive and cooling power negative. Azimuths are in
degrees clockwise from north.

The module can be imported without torch and Ladybug.

Background
----------
The method treats the room as an electrical circuit with five conductances and
one heat capacity (5R1C). Three temperatures are unknown: those of the air, the
internal surfaces and the thermal mass. Only the mass stores heat.

The tests compare `simulate` with RC_BuildingSimulator of ETH Zurich. For three
rooms, annual heating and cooling agree within 1 Wh or one part in a million.
The conductances come from that program, so `ZoneParams.from_archetype` is not
part of this comparison.

ISO 13790 was withdrawn in 2017 and replaced by ISO 52016-1. More about the
method, the file and its limits is in `docs/simulated-weights.md`.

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

import functools
import json
import logging
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Sequence, Tuple

import numpy as np

from .archetype_defaults import ARCHETYPE_DEFAULTS, FREE_RUNNING_DEFAULTS, OPERATIONS, SHOEBOX_EXPOSURE_DEFAULTS
from .site_location import SiteLocation, solar_irradiance_wea_at
from .weather_file import read_weather_file


class NoWindowsError(ValueError):
    """Error for a box in which no wall has a window.

    A room given by its areas gets a plain ValueError instead.
    """


class OpaqueHeatLossError(ValueError):
    """Error for walls that lose more heat than the thermal mass can pass on.

    The opaque parts are the walls, and the roof and floor if they are exposed.
    """


class NoAirChangeError(ValueError):
    """Error for a room without fresh air and infiltration in some hour."""


log = logging.getLogger(__name__)

HOURS = 8760

# Heat transfer between the air and the internal surfaces, and between the
# surfaces and the mass, in W/(m²K) (ISO 13790, 7.2.2.2 and 12.2.2).
H_IS = 3.45
H_MS = 9.1
# Area of all internal surfaces per m² of floor (ISO 13790, 7.2.2.2).
LAMBDA_AT = 4.5

# ISO 13790, Table 12, per m² of floor: the effective mass area A_m in m² and
# the heat capacity C_m in J/K.
MASS_CLASSES = {
    "very_light": (2.5, 80_000.0),
    "light":      (2.5, 110_000.0),
    "medium":     (2.5, 165_000.0),
    "heavy":      (3.0, 260_000.0),
    "very_heavy": (3.5, 370_000.0),
}


def nearest_mass_class(capacity_kj_m2k: float) -> str:
    """Return the mass class nearest to a heat capacity in kJ/(m²K) of floor.

    If two classes are equally near, the lighter one is returned.
    """
    return min(MASS_CLASSES, key=lambda name: abs(
        MASS_CLASSES[name][1] / 1000.0 - float(capacity_kj_m2k)))


@dataclass(frozen=True)
class ZoneParams:
    """Thermal properties of one room for the simple hourly method.

    Attributes
    ----------
    floor_area : float
        Floor area in m².
    h_tr_em : float
        Conductance between the outdoor air and the mass, in W/K.
    h_tr_w : float
        Conductance of the windows, between the outdoor air and the surfaces.
    h_tr_is : float
        Conductance between the internal surfaces and the air.
    h_tr_ms : float
        Conductance between the internal surfaces and the mass.
    h_ve : float or numpy.ndarray
        Conductance of the air change. One value, or one per hour, shape
        (8760,).
    c_m : float
        Heat capacity of the mass in J/K.
    a_m : float
        Effective area of the mass in m².
    a_t : float
        Area of all internal surfaces in m².
    t_set_heating, t_set_cooling : float
        Set points in °C. For a free-running room, the limits of the comfort
        band.
    """
    floor_area: float
    h_tr_em: float
    h_tr_w: float
    h_tr_is: float
    h_tr_ms: float
    h_ve: "float | np.ndarray"
    c_m: float
    a_m: float
    a_t: float
    t_set_heating: float = ARCHETYPE_DEFAULTS["t_set_heating"]
    t_set_cooling: float = ARCHETYPE_DEFAULTS["t_set_cooling"]

    @classmethod
    def from_archetype(
        cls,
        floor_area: float,
        volume: float,
        u_opaque: float,
        area_opaque: float,
        u_window: float,
        area_window: float,
        ach_vent: "float | Sequence[float]",
        ach_infiltration: float,
        heat_recovery: float = ARCHETYPE_DEFAULTS["heat_recovery"],
        mass_class: "str | None" = None,
        t_set_heating: float = ARCHETYPE_DEFAULTS["t_set_heating"],
        t_set_cooling: float = ARCHETYPE_DEFAULTS["t_set_cooling"],
        mass_capacity_kj_m2k: "float | None" = None,
    ) -> "ZoneParams":
        """Return the thermal properties of a room from its building data.

        The conductances follow ISO 13790. That of the opaque parts is split in
        two in series, with the mass between them.

        Parameters
        ----------
        floor_area : float
            Floor area in m².
        volume : float
            Air volume in m³.
        u_opaque : float
            U-value of the opaque parts in W/(m²K). Must be above 0, which is
            not checked.
        area_opaque : float
            Area of the opaque parts in m². Must be above 0, which is not
            checked.
        u_window : float
            U-value of the windows in W/(m²K).
        area_window : float
            Area of the windows in m².
        ach_vent : float or sequence of float
            Fresh air in air changes per hour: one value, or 8760 hourly values.
        ach_infiltration : float
            Infiltration in air changes per hour, the same in every hour.
        heat_recovery : float, optional
            Share of the heat recovered from the fresh air, 0 to 1. The range is
            not checked. If the infiltration is 0, it must be below 1.
        mass_class : str, optional
            A key of `MASS_CLASSES`. If neither this nor `mass_capacity_kj_m2k`
            is given, "medium".
        t_set_heating, t_set_cooling : float, optional
            Set points in °C.
        mass_capacity_kj_m2k : float, optional
            Heat capacity per m² of floor in kJ/(m²K), instead of a class. The
            effective mass area is then that of the nearest class.

        Returns
        -------
        ZoneParams
            `h_ve` has one value per hour if `ach_vent` has.

        Raises
        ------
        OpaqueHeatLossError
            If the opaque conductance is not below `h_tr_ms`.
        NoAirChangeError
            If the total air change is not above 0 in some hour.
        ValueError
            If the mass class is unknown, the capacity is not above 0, both are
            given, or `ach_vent` has another number of values.

        Notes
        -----
        With ach_total = ach_vent + ach_infiltration:

            a_t     = 4.5 * floor_area
            h_tr_is = 3.45 * a_t
            h_tr_ms = 9.1 * a_m
            h_tr_op = u_opaque * area_opaque
            h_tr_em = 1 / (1 / h_tr_op - 1 / h_tr_ms)
            h_tr_w  = u_window * area_window
            b_ek    = 1 - heat_recovery * ach_vent / ach_total
            h_ve    = 1200 * b_ek * volume * ach_total / 3600

        1200 J/(m³K) is the heat capacity of air per volume. The factor b_ek
        applies the heat recovery to the fresh air and not to the infiltration.
        RC_BuildingSimulator gives equation E.27 of ISO 13790 as its source.

        The formula of h_tr_em is that of ISO 13790, 12.2.2.
        """
        if mass_capacity_kj_m2k is not None:
            if mass_class is not None:
                raise ValueError("give either mass_class or "
                                 "mass_capacity_kj_m2k, not both")
            capacity = float(mass_capacity_kj_m2k)
            if not capacity > 0:
                raise ValueError(f"mass_capacity_kj_m2k must be positive, "
                                 f"got {mass_capacity_kj_m2k!r}")
            am_factor = MASS_CLASSES[nearest_mass_class(capacity)][0]
            cm_per_m2 = capacity * 1000.0
        else:
            if mass_class is None:
                mass_class = ARCHETYPE_DEFAULTS["mass_class"]
            if mass_class not in MASS_CLASSES:
                raise ValueError(
                    f"mass_class must be one of {sorted(MASS_CLASSES)}, "
                    f"got {mass_class!r}"
                )
            am_factor, cm_per_m2 = MASS_CLASSES[mass_class]
        a_t = LAMBDA_AT * floor_area
        a_m = am_factor * floor_area
        c_m = cm_per_m2 * floor_area
        h_tr_ms = H_MS * a_m
        h_tr_op = u_opaque * area_opaque
        if h_tr_op >= h_tr_ms:
            raise OpaqueHeatLossError(
                f"Opaque conductance H_tr,op = {h_tr_op:g} W/K must be "
                f"below H_tr,ms = {h_tr_ms:g} W/K for the serial split "
                f"(§12.2.2). Check U-values/areas or pick a heavier "
                f"mass class."
            )
        h_tr_em = 1.0 / (1.0 / h_tr_op - 1.0 / h_tr_ms)
        vent = np.asarray(ach_vent, dtype=np.float64)
        if vent.ndim == 0:
            ach_vent = float(vent)
            ach_tot = ach_vent + ach_infiltration
            if ach_tot <= 0:
                raise NoAirChangeError("Total air change rate must be positive")
            b_ek = 1.0 - (ach_vent / ach_tot) * heat_recovery
            h_ve = 1200.0 * b_ek * volume * ach_tot / 3600.0
        elif vent.shape == (HOURS,):
            ach_tot = vent + ach_infiltration
            if (ach_tot <= 0).any():
                raise NoAirChangeError("Total air change rate must be positive "
                                       "in every hour")
            b_ek = 1.0 - (vent / ach_tot) * heat_recovery
            h_ve = 1200.0 * b_ek * volume * ach_tot / 3600.0
        else:
            raise ValueError(f"ach_vent must be a single value or {HOURS} "
                             f"hourly values, got shape {vent.shape}")
        return cls(
            floor_area=floor_area,
            h_tr_em=h_tr_em,
            h_tr_w=u_window * area_window,
            h_tr_is=H_IS * a_t,
            h_tr_ms=h_tr_ms,
            h_ve=h_ve,
            c_m=c_m,
            a_m=a_m,
            a_t=a_t,
            t_set_heating=t_set_heating,
            t_set_cooling=t_set_cooling,
        )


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
    """Return the quantities that do not depend on temperatures or gains.

    If `p.h_ve` is hourly, those that depend on it have the shape (8760,).

    Notes
    -----
    h1, h2 and h3 combine the conductances from the outdoor air to the mass that
    lead through the air, the windows and the surfaces (ISO 13790, C.6 to C.8):

        h1 = air change and air to surfaces, in series
        h2 = h1 and the windows, in parallel
        h3 = h2 and surfaces to mass, in series

    m_frac and st_frac are the shares of the gains that reach the mass and the
    surfaces. Their sum is below 1: the rest is lost through the windows.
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
    """Return the temperatures of the air and the mass after one hour.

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

    phi_m_tot is all the heat that would flow to the mass at 0 °C. Solved for
    t_m_next, this is equation C.4 of ISO 13790.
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


# The simulation reports its progress 20 times a year.
_PROGRESS_HOURS = HOURS // 20


def _rows_started(h: int, n: int, states) -> int:
    """Return how many of the `n` rows the simulation computes in hour `h`.

    Until its own hour comes, a changed row has the same inputs as row 0. It is
    therefore not computed, but copied from row 0 when it starts. The copy is
    made here, in place, in each array of `states`. This halves the work and
    gives the same numbers.
    """
    if n == 1:
        return 1
    for state in states:
        state[1 + 2 * h:3 + 2 * h] = state[0]
    return 3 + 2 * h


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
        Annual heating and cooling demand of each row in Wh.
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

    for h in range(HOURS):
        if progress is not None and h and h % _PROGRESS_HOURS == 0:
            progress(h / HOURS)
        if consts_by_hour is not None:
            consts = consts_by_hour[h]
        t_e = float(t_out[h])
        p_int = float(phi_int[h])
        k = _rows_started(h, n, (t_m, q_h, q_c))
        if deltas is None:
            phi_sol = float(phi_sol_base[h])
        else:
            phi_sol = np.full(k, float(phi_sol_base[h]))
            phi_sol[1 + 2 * h] += deltas
            phi_sol[2 + 2 * h] -= deltas
        t_m_start = t_m[:k]

        t_air_0, _ = _air_temperature(p, consts, t_m_start, t_e, p_int, phi_sol, 0.0)
        heat = t_air_0 < p.t_set_heating
        cool = t_air_0 > p.t_set_cooling

        t_air_10, _ = _air_temperature(p, consts, t_m_start, t_e, p_int, phi_sol,
                                       phi_10)
        slope = t_air_10 - t_air_0
        t_set = np.where(heat, p.t_set_heating, p.t_set_cooling)
        with np.errstate(divide="ignore", invalid="ignore"):
            phi_nd = phi_10 * (t_set - t_air_0) / slope
        phi_nd = np.where(heat | cool, phi_nd, 0.0)

        t_air, t_m[:k] = _air_temperature(p, consts, t_m_start, t_e, p_int, phi_sol,
                                          phi_nd)
        q_h[:k] += np.maximum(phi_nd, 0.0)
        q_c[:k] += np.maximum(-phi_nd, 0.0)
        if record_series:
            series_air[h] = t_air if np.isscalar(t_air) else t_air[0]
            series_tm[h] = t_m if np.isscalar(t_m) else t_m[0]
            series_demand[h] = phi_nd if np.isscalar(phi_nd) else phi_nd[0]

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

    Each value is the derivative of the annual heating or cooling demand with
    respect to the solar gain of one hour. It is estimated by central
    differences: the year is simulated with a slightly larger and a slightly
    smaller gain.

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
    With Q the annual demand in Wh as a function of the gain phi_sol[t]:

        benefit[t] = (Q_heating(-eps) - Q_heating(+eps)) / (2 * eps)
        harm[t]    = (Q_cooling(+eps) - Q_cooling(-eps)) / (2 * eps)

    The mass stores part of the heat, so the sun at noon can save heating in the
    evening. The value stays below 1, because part of the gain leaves through
    the walls and windows. The largest is 0.88 for
    `configs/archetype_example.yaml`.

    The values hold for small changes only. If the air is just at a set point,
    the result is the mean of the slopes on both sides.

    The simulation ends on 31 December. Heat that the mass would release in
    January is not counted, so the benefit of the last days is too low. For a
    heavy and well insulated room it is too low by more than 0.01 in about the
    last 8 days.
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


def window_conductance(volume: float, vent_ach: float) -> float:
    """Return the conductance that fully open windows add, in W/K.

    `volume` is the air volume of the room in m³ and `vent_ach` the air changes
    per hour through the windows. The heat capacity of air is 1200 J/(m³K).
    """
    return 1200.0 * float(volume) * float(vent_ach) / 3600.0


def loss_coefficient(p: ZoneParams) -> float:
    """Return the heat loss of the room per degree, with closed windows, in W/K.

    It is the sum of the conductances of the windows, the opaque parts and the
    air change. If `h_ve` is hourly, its mean over the year counts.

    Notes
    -----
    The resistance between the air and the internal surfaces is left out. The
    loss in the simulation is therefore smaller: 248 instead of 262 W/K for
    `configs/archetype_example.yaml`.
    """
    h_tr_op = 1.0 / (1.0 / p.h_tr_em + 1.0 / p.h_tr_ms)
    return float(p.h_tr_w + h_tr_op + np.mean(p.h_ve))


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
        Degree-hours of each row below and above the comfort band, in K·h.
    below, above : numpy.ndarray
        Hours of each row below and above the comfort band.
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
    below, above = np.zeros(n, dtype=np.int64), np.zeros(n, dtype=np.int64)
    series_air = np.empty(HOURS) if record_series else None
    series_tm = np.empty(HOURS) if record_series else None
    series_share = np.empty(HOURS) if record_series else None
    low, high = p.t_set_heating, p.t_set_cooling

    for h in range(HOURS):
        if progress is not None and h and h % _PROGRESS_HOURS == 0:
            progress(h / HOURS)
        c = closed_by_hour[h] if closed_by_hour is not None else closed
        o = opened_by_hour[h] if opened_by_hour is not None else opened
        t_e = float(t_out[h])
        p_int = float(phi_int[h])
        k = _rows_started(h, n, (t_m, under, over, below, above))
        phi_sol = np.full(k, float(phi_sol_base[h]))
        if deltas is not None:
            phi_sol[1 + 2 * h] += deltas
            phi_sol[2 + 2 * h] -= deltas
        t_closed, tm_closed = _air_temperature(p, c, t_m[:k], t_e, p_int, phi_sol, 0.0)
        t_open, tm_open = _air_temperature(open_p, o, t_m[:k], t_e, p_int, phi_sol, 0.0)
        drop = t_closed - t_open
        cools = drop > 0.0
        share = np.where((t_closed > vent_above) & cools,
                         np.clip((t_closed - vent_above) / np.where(cools, drop, 1.0), 0.0, 1.0), 0.0)
        t_air = t_closed - share * drop
        t_m[:k] = tm_closed - share * (tm_closed - tm_open)
        under[:k] += np.maximum(low - t_air, 0.0)
        over[:k] += np.maximum(t_air - high, 0.0)
        below[:k] += t_air < low
        above[:k] += t_air > high
        if record_series:
            series_air[h], series_tm[h], series_share[h] = t_air[0], t_m[0], share[0]

    if progress is not None:
        progress(1.0)
    return under, over, below, above, series_air, series_tm, series_share


def _hourly_arrays(t_out, phi_int, phi_sol):
    """Return the series as float arrays. ValueError if one is not hourly."""
    arrays = [np.asarray(a, dtype=np.float64) for a in (t_out, phi_int, phi_sol)]
    for name, arr in zip(("t_out", "phi_int", "phi_sol"), arrays):
        if arr.shape != (HOURS,):
            raise ValueError(f"{name} must have shape ({HOURS},), got {arr.shape}")
    return arrays


def _periodic_start(p, t_out, phi_int, phi_sol, h_open: float, vent_above: float) -> float:
    """Return the temperature of the mass at the start of a typical year.

    It is the temperature at the end of a year that starts at 20 °C, so that the
    year begins as it ends. A fixed start at 20 °C would change the mass
    temperature by more than 0.1 K for 3 days with
    `configs/archetype_example.yaml`, and for 9 to 11 days if the room is heavy
    and well insulated.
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
        Temperature of the mass at the start of the year in °C. None takes the
        temperature at the end of the same year.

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
    under, over, below, above, s_air, s_tm, s_share = _march_free(
        p, t_out, phi_int, phi_sol, h_open, vent_above, t_m_init=t_m_init, record_series=True)
    return FreeRunningResult(underheating_kh=float(under[0]), overheating_kh=float(over[0]), hours_below=int(below[0]),
                             hours_above=int(above[0]), t_air=s_air, t_m=s_tm, window_share=s_share)


def attribute_free_running(p: ZoneParams, t_out, phi_int, phi_sol, h_open: float = 0.0,
                           vent_above: float = FREE_RUNNING_DEFAULTS["vent_above"], eps: float = 10.0,
                           t_m_init: "float | None" = None, progress=None) -> Tuple[np.ndarray, np.ndarray]:
    """Return the benefit and harm of the sun for a free-running room.

    Each value is the derivative of the annual degree-hours outside the comfort
    band with respect to the solar gain of one hour, by central differences. It
    is multiplied by the heat loss coefficient to become a share of the gain.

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
    With H the `loss_coefficient` in W/K, and under and over the annual
    degree-hours below and above the band in K·h:

        benefit[t] = H * (under(-eps) - under(+eps)) / (2 * eps)
        harm[t]    = H * (over(+eps) - over(-eps)) / (2 * eps)

    If a room below the band loses H watts per degree, 1 Wh that all goes into
    warming it removes 1 / H degree-hours. This counts as 1. The sun warms the
    surfaces and the mass first, and part of its heat leaves without warming the
    air. The largest benefit is 0.93 for `configs/archetype_example.yaml`.

    If the air change follows a schedule, H is a mean over the year, and a value
    can be above 1 before it is clipped. For the same room with fresh air only
    from 8:00 to 18:00 on weekdays, the largest is 1.06 at 0.8 air changes per
    hour and 1.50 at 4.

    The slope of the degree-hours jumps where the air crosses a limit of the
    band. The step of 10 W averages over such jumps.

    The simulation ends on 31 December, so the benefit of the last days is too
    low. For a heavy and well insulated room it is too low by more than 0.01 in
    about the last 18 days, or 22 days if the windows stay closed.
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
    under, over, below, above, s_air, s_tm, s_share = _march_free(
        p, t_out, phi_int, phi_sol, h_open, vent_above, deltas=float(eps), t_m_init=t_m_init, record_series=True,
        progress=progress)
    base = FreeRunningResult(underheating_kh=float(under[0]), overheating_kh=float(over[0]), hours_below=int(below[0]),
                             hours_above=int(above[0]), t_air=s_air, t_m=s_tm, window_share=s_share)
    scale = loss_coefficient(p) / (2.0 * eps)
    benefit = (under[2::2] - under[1::2]) * scale
    harm = (over[1::2] - over[2::2]) * scale
    tol = 0.02
    for name, arr in (("benefit", benefit), ("harm", harm)):
        low, high = float(arr.min()), float(arr.max())
        if low < -tol or high > 1.0 + tol:
            log.warning("attribute_free_running: %s outside [0, 1] beyond tolerance (min %.3f, max %.3f); check inputs.",
                        name, low, high)
    return np.clip(benefit, 0.0, 1.0), np.clip(harm, 0.0, 1.0), base


def transmitted_solar_from_epw(
    epw_path: str,
    windows: Sequence[Sequence[float]],
    hourly_factors: "Sequence[np.ndarray] | None" = None,
    site: SiteLocation | None = None,
) -> np.ndarray:
    """Return the solar gain through a set of windows in each hour.

    The radiation of the weather file is transposed to the plane of each window
    with an isotropic sky, and multiplied by the area and the g-value.

    Parameters
    ----------
    epw_path : str
        Path of the EPW weather file.
    windows : sequence of sequence of float
        For each window: azimuth in degrees, area in m², g-value from 0 to 1
        and, optionally, the altitude of its normal in degrees. The altitude is
        0 for a vertical window, which is the default, and 90 for a flat
        skylight.
    hourly_factors : sequence of numpy.ndarray, optional
        For each window, 8760 shares of the sun that pass its shading. 1 is no
        shading and 0 is no sun. None means no shading.
    site : SiteLocation, optional
        Location that places the sun. None takes that of the weather file.

    Returns
    -------
    numpy.ndarray
        Sum of the gains of all windows in W, shape (8760,).

    Notes
    -----
    Obstructions around the building are not considered. The ground reflects a
    fifth of the radiation. The g-value does not change with the angle of the
    sun.
    """
    return _summed_gains(_window_gains(epw_path, windows, site), hourly_factors)


def _window_gains(epw_path: str, windows, site: SiteLocation | None = None) -> list:
    """Return the hourly gain of each window in W, without shading.

    The parameters are those of `transmitted_solar_from_epw`.
    """
    wea = solar_irradiance_wea_at(epw_path, site)
    hours = _sun_hours(wea)
    gains = []
    for window in windows:
        azimuth, area, g = window[:3]
        altitude = float(window[3]) if len(window) > 3 else 0.0
        gains.append(float(area) * float(g) * _plane_irradiance(hours, altitude, float(azimuth)))
    return gains


def _sun_hours(wea) -> list:
    """Return the position of the sun and the radiation of each hour of `wea`.

    Each tuple holds the altitude of the sun in degrees, the unit vector to the
    sun, and the direct normal, diffuse horizontal and global horizontal
    irradiance in W/m².
    """
    import math
    from ladybug.sunpath import Sunpath
    # Wea.directional_irradiance would compute the sun again for every window,
    # about 0.2 s each time.
    sunpath = Sunpath.from_location(wea.location)
    sunpath.is_leap_year = wea.is_leap_year
    hours = []
    for moment, dnr, dhr in zip(wea.datetimes, wea.direct_normal_irradiance, wea.diffuse_horizontal_irradiance):
        sun = sunpath.calculate_sun_from_date_time(moment)
        direction = _polar_to_vector(math.radians(sun.azimuth), math.radians(sun.altitude))
        hours.append((sun.altitude, direction, dnr, dhr, dhr + dnr * math.cos(math.radians(90 - sun.altitude))))
    return hours


def _polar_to_vector(azimuth: float, altitude: float):
    """Return the unit vector for an azimuth and an altitude in radians."""
    import math
    from ladybug_geometry.geometry3d.pointvector import Vector3D
    mult = math.cos(altitude)
    return Vector3D(math.sin(azimuth) * mult, math.cos(azimuth) * mult, math.sin(altitude))


def _plane_irradiance(hours, altitude: float, azimuth: float, ground_reflectance: float = 0.2) -> np.ndarray:
    """Return the hourly irradiance in W/m² on a plane with the given normal.

    `hours` is the result of `_sun_hours`. `altitude` and `azimuth` are in
    degrees.

    Notes
    -----
    With gamma the angle between the sun and the normal, and a the altitude of
    the normal:

        total = direct * cos(gamma)
                + diffuse * (1 + sin(a)) / 2
                + global * ground_reflectance * (1 - sin(a)) / 2

    The direct part is 0 if the sun is below the horizon or behind the plane.
    The other two assume a sky and a ground of uniform brightness.

    The steps have the same order as in Wea.directional_irradiance of Ladybug,
    so the results are exactly equal.
    """
    import math
    normal = _polar_to_vector(math.radians(azimuth), math.radians(altitude))
    sky_view = (math.sin(math.radians(altitude)) / 2) + 0.5
    ground_view = 0.5 - (math.sin(math.radians(altitude)) / 2)
    total = np.empty(len(hours))
    for i, (sun_altitude, direction, dnr, dhr, e_glob) in enumerate(hours):
        vec_angle = direction.angle(normal)
        srf_dir = 0
        if sun_altitude > 0 and vec_angle < math.pi / 2:
            srf_dir = dnr * math.cos(vec_angle)
        total[i] = srf_dir + dhr * sky_view + e_glob * ground_reflectance * ground_view
    return total


def _summed_gains(window_gains, hourly_factors=None) -> np.ndarray:
    """Return the sum of the window gains, each times its hourly factors."""
    total = np.zeros(HOURS)
    for i, contribution in enumerate(window_gains):
        if hourly_factors is not None:
            contribution = contribution * hourly_factors[i]
        total += contribution
    return total


def sun_up_hours(epw_path: str, site: SiteLocation | None = None) -> np.ndarray:
    """Return 1 for the hours with the sun above the horizon, otherwise 0.

    The position of the sun is that of the middle of the hour, as for the gains
    of the windows.

    Parameters
    ----------
    epw_path : str
        Path of the EPW weather file.
    site : SiteLocation, optional
        Location that places the sun. None takes that of the weather file.

    Returns
    -------
    numpy.ndarray
        Shape (8760,).
    """
    from ladybug.sunpath import Sunpath
    wea = solar_irradiance_wea_at(epw_path, site)
    sunpath = Sunpath.from_location(wea.location)
    sunpath.is_leap_year = wea.is_leap_year
    return np.array([1 if sunpath.calculate_sun_from_date_time(moment).altitude > 0 else 0
                     for moment in wea.datetimes], dtype=np.int8)


# Day of the year, counted from 0, on which each month starts.
_MONTH_START_DAY = np.cumsum([0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30])

_CARDINALS = ("north", "east", "south", "west")


def _nearest_cardinal(azimuth_deg: float) -> str:
    """Return the side of the compass that an azimuth is nearest to.

    Halfway between two sides, the next one clockwise counts: 45 degrees is
    east.
    """
    a = float(azimuth_deg) % 360.0
    return _CARDINALS[int(((a + 45.0) % 360.0) // 90.0)]


def _normalize_shading(value, name: str) -> dict:
    """Return a shading factor for each side of the compass.

    `value` is one factor for all sides, or a dictionary by side, in which a
    missing side means 1. ValueError if a side is unknown or a factor is outside
    0 to 1.
    """
    if isinstance(value, dict):
        unknown = set(value) - set(_CARDINALS)
        if unknown:
            raise ValueError(f"{name}: facade keys must be one of "
                             f"{list(_CARDINALS)}, got {sorted(unknown)}")
        out = {side: float(value.get(side, 1.0)) for side in _CARDINALS}
    else:
        out = {side: float(value) for side in _CARDINALS}
    for side, v in out.items():
        if not 0.0 <= v <= 1.0:
            raise ValueError(f"{name}[{side}] must be a transmission "
                             f"multiplier in [0, 1], got {v}")
    return out


def _hot_months_mask(hot_months: Sequence[int]) -> np.ndarray:
    """Return a mask of 8760 hours that is True in the given months.

    ValueError if there is no month, or one is outside 1 to 12.
    """
    months = sorted({int(m) for m in hot_months})
    if not months or not all(1 <= m <= 12 for m in months):
        raise ValueError(f"hot_months must be month numbers 1-12, "
                         f"got {list(hot_months)}")
    day_of_year = np.arange(HOURS) // 24
    month_of_day = np.searchsorted(_MONTH_START_DAY[1:], day_of_year,
                                   side="right") + 1
    return np.isin(month_of_day, months)


def _hot_period_mask(period: Sequence[int]) -> np.ndarray:
    """Return a mask of 8760 hours that is True in a period of the year.

    `period` holds the first and the last day, 1 to 365, both included. If the
    first is later than the last, the period passes the new year: [335, 59] is 1
    December to 28 February. ValueError if it is not two whole numbers from 1 to
    365.
    """
    try:
        first, last = period
    except (TypeError, ValueError):
        raise ValueError(f"shading_hot_period must be [first_day, last_day], "
                         f"got {period!r}") from None
    if not all(isinstance(day, (int, np.integer)) and not isinstance(day, bool)
               and 1 <= day <= HOURS // 24 for day in (first, last)):
        raise ValueError(f"shading_hot_period days must be whole days of the "
                         f"year 1-{HOURS // 24}, got {list(period)}")
    day_of_year = np.arange(HOURS) // 24 + 1
    if first <= last:
        return (day_of_year >= first) & (day_of_year <= last)
    return (day_of_year >= first) | (day_of_year <= last)


def _shading_factors(windows, shading_permanent, shading_hot, hot_months,
                     hot_period=None):
    """Return the hourly share of sun that passes the shading of each window.

    Parameters
    ----------
    windows : sequence of sequence of float
        Windows as in `transmitted_solar_from_epw`.
    shading_permanent : float or dict or None
        Factor for the whole year, one or by side of the compass.
    shading_hot : float or dict or None
        Factor for the hot period. It multiplies the permanent one.
    hot_months : sequence of int or None
        Months of the hot period.
    hot_period : sequence of int or None
        First and last day of the hot period, instead of `hot_months`.

    Returns
    -------
    list of numpy.ndarray or None
        For each window, 8760 factors. None if there is no shading.

    Raises
    ------
    ValueError
        If `shading_hot` and a period are not given together, if both kinds of
        period are given, or if a value is not valid.

    Notes
    -----
    A window belongs to the side of the compass that it really faces. If the
    room is turned by 45 degrees, its north wall faces north-east and takes the
    factor of the east side.
    """
    if hot_months is not None and hot_period is not None:
        raise ValueError("give either hot_months or shading_hot_period, "
                         "not both")
    if shading_hot is not None and hot_months is None and hot_period is None:
        raise ValueError("shading_hot requires hot_months (the calendar "
                         "months when the seasonal shading is deployed) or "
                         "shading_hot_period (its first and last day)")
    if hot_months is not None and shading_hot is None:
        raise ValueError("hot_months has no effect without shading_hot")
    if hot_period is not None and shading_hot is None:
        raise ValueError("shading_hot_period has no effect without "
                         "shading_hot")
    if shading_permanent is None and shading_hot is None:
        return None

    permanent = _normalize_shading(
        shading_permanent if shading_permanent is not None else 1.0,
        "shading_permanent")
    factors = []
    hot_mask = None
    if shading_hot is not None:
        hot_mask = (_hot_months_mask(hot_months) if hot_months is not None
                    else _hot_period_mask(hot_period))
    hot = (_normalize_shading(shading_hot, "shading_hot")
           if shading_hot is not None else None)
    for window in windows:
        side = _nearest_cardinal(window[0])
        series = np.full(HOURS, permanent[side])
        if hot is not None:
            series = np.where(hot_mask, series * hot[side], series)
        factors.append(series)
    return factors


SCHEMA_VERSION = 2
# Version 2 files of 30 and 31 October 2026 can also hold rooms per facade
# direction (hourly.directions). The reader ignores them.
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


_SHOEBOX_KEYS = frozenset({"width", "length", "height"})
_SHOEBOX_EXTRA_KEYS = frozenset({"wwr", "g_value", "orientation", "u_wall",
                                 "u_roof", "u_floor", "roof_exposed",
                                 "floor_exposed"})
_EXPLICIT_KEYS = frozenset({"floor_area", "volume", "area_opaque",
                            "area_window", "windows"})
# For each wall: its azimuth in degrees and the key of its length.
_FACADES = {
    "north": (0.0, "width"),
    "east": (90.0, "length"),
    "south": (180.0, "width"),
    "west": (270.0, "length"),
}


def expand_shoebox(archetype: dict) -> dict:
    """Return the room with areas and windows in place of a simple box.

    Parameters
    ----------
    archetype : dict
        The room. If it has none of these keys except `u_opaque`, it is copied
        unchanged:

        width, length, height : float
            Size of the box in m, from west to east, from south to north, and
            from floor to ceiling. All three are needed.
        wwr : dict
            Window share of each wall, from 0 to below 1, by north, east, south
            and west. A missing wall has no window.
        g_value : float, optional
            g-value of all windows.
        orientation : float, optional
            Clockwise rotation of the box in degrees.
        roof_exposed, floor_exposed : bool, optional
            Whether the roof and the floor lose heat to the outdoor air. By
            default only the roof does.
        u_opaque : float
            U-value of all opaque parts in W/(m²K).
        u_wall, u_roof, u_floor : float
            U-values of the parts, instead of `u_opaque`. A part that is exposed
            needs one.

    Returns
    -------
    dict
        The other keys, with `floor_area`, `volume`, `area_opaque`,
        `area_window` and `windows`. If `u_wall` was given, also `u_opaque`, the
        mean U-value weighted by area.

    Raises
    ------
    NoWindowsError
        If no wall has a window.
    ValueError
        If a size or the U-value of an exposed roof or floor is missing, if keys
        contradict each other, or if the box is mixed with keys for areas. Also
        if another value is not valid. The range of `g_value` is not checked,
        and neither is `u_opaque`.

    Notes
    -----
    Through a part that is not exposed no heat flows, as between two storeys
    with the same temperature.
    """
    keys = set(archetype)
    if not keys & (_SHOEBOX_KEYS | _SHOEBOX_EXTRA_KEYS):
        return dict(archetype)
    if not keys >= _SHOEBOX_KEYS:
        missing = sorted(_SHOEBOX_KEYS - keys)
        raise ValueError(f"shoebox archetype is missing {missing}")
    if keys & _EXPLICIT_KEYS:
        raise ValueError(
            "give either shoebox geometry (width/length/height/wwr) or "
            f"explicit areas ({sorted(keys & _EXPLICIT_KEYS)}), not both"
        )

    arch = dict(archetype)
    width = float(arch.pop("width"))
    length = float(arch.pop("length"))
    height = float(arch.pop("height"))
    if min(width, length, height) <= 0:
        raise ValueError("shoebox width, length and height must be positive")
    wwr = arch.pop("wwr", None) or {}
    g_value = float(arch.pop("g_value", ARCHETYPE_DEFAULTS["g_value"]))
    orientation = float(arch.pop("orientation", ARCHETYPE_DEFAULTS["orientation"]))
    exposed = {}
    for part in ("roof", "floor"):
        value = arch.pop(f"{part}_exposed", SHOEBOX_EXPOSURE_DEFAULTS[f"{part}_exposed"])
        if not isinstance(value, bool):
            raise ValueError(f"{part}_exposed must be true or false, got {value!r}")
        exposed[part] = value
    u_wall = arch.pop("u_wall", None)
    u_roof = arch.pop("u_roof", None)
    u_floor = arch.pop("u_floor", None)
    if u_wall is not None and "u_opaque" in arch:
        raise ValueError("give either u_opaque (one U for walls, roof and "
                         "floor) or u_wall with u_roof and u_floor, not both")
    if u_wall is None and (u_roof is not None or u_floor is not None):
        raise ValueError("u_roof and u_floor go with u_wall (use u_opaque "
                         "for one U of the whole opaque envelope)")
    if u_wall is not None:
        for part, value in (("roof", u_roof), ("floor", u_floor)):
            if exposed[part] and value is None:
                raise ValueError(f"u_{part} is needed when {part}_exposed is "
                                 f"true (or set {part}_exposed: false)")
        for name, value in (("u_wall", u_wall), ("u_roof", u_roof), ("u_floor", u_floor)):
            if value is not None and not float(value) > 0:
                raise ValueError(f"{name} must be positive, got {value!r}")

    unknown = set(wwr) - set(_FACADES)
    if unknown:
        raise ValueError(f"wwr keys must be one of {sorted(_FACADES)}, "
                         f"got {sorted(unknown)}")

    dims = {"width": width, "length": length}
    windows, window_area, gross_walls = [], 0.0, 0.0
    for name, (azimuth, extent_key) in _FACADES.items():
        facade_area = dims[extent_key] * height
        gross_walls += facade_area
        ratio = float(wwr.get(name, 0.0))
        if not 0.0 <= ratio < 1.0:
            raise ValueError(f"wwr[{name}] must be in [0, 1), got {ratio}")
        if ratio > 0.0:
            area = ratio * facade_area
            windows.append([(azimuth + orientation) % 360.0, area, g_value])
            window_area += area
    if not windows:
        raise NoWindowsError("shoebox archetype has no windows: set wwr for at "
                             "least one facade")

    floor_area = width * length
    arch["floor_area"] = floor_area
    arch["volume"] = floor_area * height
    arch["area_window"] = window_area
    opaque_walls = gross_walls - window_area
    arch["area_opaque"] = (opaque_walls
                           + (floor_area if exposed["roof"] else 0.0)
                           + (floor_area if exposed["floor"] else 0.0))
    if u_wall is not None:
        h_tr_op = (float(u_wall) * opaque_walls
                   + (float(u_roof) * floor_area if exposed["roof"] else 0.0)
                   + (float(u_floor) * floor_area if exposed["floor"] else 0.0))
        arch["u_opaque"] = h_tr_op / arch["area_opaque"]
    arch["windows"] = windows
    return arch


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


def check_window_opening(operation: str, vent: dict) -> dict:
    """Return the settings for opening the windows, checked.

    `operation` is one of `OPERATIONS`, and `vent` holds the keys of
    `FREE_RUNNING_DEFAULTS` that the user gave. A free-running room gets all
    keys, with defaults for the missing ones. Another room gets none.

    Raises
    ------
    ValueError
        If `vent_ach` is negative, or if a heated and cooled room has any key.
    """
    if operation == "free_running":
        vent = {key: float(vent.get(key, default)) for key, default in FREE_RUNNING_DEFAULTS.items()}
        if vent["vent_ach"] < 0.0:
            raise ValueError(f"vent_ach must not be negative, got {vent['vent_ach']:g}")
        return vent
    if vent:
        raise ValueError(f"archetype: {', '.join(sorted(vent))} apply to a free-running zone only (operation: free_running)")
    return vent


def _room_weights(epw_path: str, arch: dict, internal_gains_w_m2, eps: float, outdoor_temperature,
                  progress=None, operation: str = "conditioned", site: SiteLocation | None = None) -> dict:
    """Return the weights of one room and the results of its simulated year.

    `arch` is a room from `expand_shoebox`. `outdoor_temperature` is a function
    that returns the hourly series.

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
    is simulated over the year, and the effect of the gain of each hour is
    attributed to that hour.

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
        free-running room always takes 10 W.
    progress : callable, optional
        Called about 20 times with the share of the calculation that is done. It
        can get 1 more than once. Only the last call comes after the files are
        written.
    site : SiteLocation, optional
        Location that places the sun. None takes that of the weather file. The
        weather is always that of the file.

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
