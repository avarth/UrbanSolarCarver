"""Calculate the thermal properties of a room, given by its areas or as a box.

`expand_shoebox` turns a box with a share of window on each wall into areas and
windows. `ZoneParams.from_archetype` turns areas and U-values into the
conductances and the heat capacity of the simple hourly method of ISO 13790 (see
Background in room_simulation.py).

Conventions
-----------
Conductances are in W/K, areas in m² and temperatures in °C. Azimuths are in
degrees clockwise from north.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np

from ..settings.archetype_defaults import ARCHETYPE_DEFAULTS, FREE_RUNNING_DEFAULTS, SHOEBOX_EXPOSURE_DEFAULTS


class NoWindowsError(ValueError):
    """Error for a box in which no wall has a window.

    If a room given by its areas has no windows, a plain ValueError is raised
    instead.
    """


class OpaqueHeatLossError(ValueError):
    """Error for opaque parts whose conductance is too high for the method.

    The conductance must be below `h_tr_ms`, the one between the thermal mass
    and the internal surfaces. Otherwise no positive `h_tr_em` exists (see
    `ZoneParams.from_archetype`). The opaque parts are the walls, and the roof
    and floor if they are exposed.
    """


class NoAirChangeError(ValueError):
    """Error for a room whose air change takes no heat out in some hour.

    Either there is no air change, or all of its heat is recovered. The method
    divides by the conductance of the air change, so it must be above 0.
    """


HOURS = 8760

# Heat transfer coefficients between the air and the internal surfaces, and
# between the surfaces and the mass, in W/(m²K) (ISO 13790, 7.2.2.2 and 12.2.2).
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
        Conductance of the ventilation and infiltration, between the outdoor air
        and the room air, after heat recovery. One value, or one per hour, shape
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
            Air volume in m³, above 0.
        u_opaque : float
            U-value of the opaque parts in W/(m²K), above 0.
        area_opaque : float
            Area of the opaque parts in m², above 0.
        u_window : float
            U-value of the windows in W/(m²K).
        area_window : float
            Area of the windows in m².
        ach_vent : float or sequence of float
            Fresh air in air changes per hour: one value, or 8760 hourly values.
        ach_infiltration : float
            Infiltration in air changes per hour, the same in every hour.
        heat_recovery : float, optional
            Efficiency of the heat recovery: the share of the ventilation heat
            loss that is recovered from the exhaust air, 0 to 1. A value of 1
            needs an infiltration above 0 (see `NoAirChangeError`).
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
            If `h_ve` is not above 0 in some hour.
        ValueError
            If `volume`, `u_opaque`, `area_opaque` or `heat_recovery` is out of
            range. If the mass class is unknown, the capacity is not above 0, or
            both are given. If `ach_vent` has neither 1 nor 8760 values.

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
        For the formula of b_ek, the program RC_BuildingSimulator (see
        room_simulation.py) cites equation E.27 of ISO 13790.

        The formula of h_tr_em is that of ISO 13790, 12.2.2.
        """
        for name, value in (("volume", volume), ("u_opaque", u_opaque), ("area_opaque", area_opaque)):
            if not value > 0:
                raise ValueError(f"{name} must be above 0, got {value!r}")
        if not 0.0 <= heat_recovery <= 1.0:
            raise ValueError(f"heat_recovery must be from 0 to 1, got {heat_recovery!r}")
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
        if np.any(h_ve <= 0):
            raise NoAirChangeError("The air change must take some heat out of the room in every hour: "
                                   "with heat_recovery 1, ach_infiltration must be above 0")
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


def window_conductance(volume: float, vent_ach: float) -> float:
    """Return the conductance of the air flow through open windows, in W/K.

    `volume` is the air volume of the room in m³ and `vent_ach` the air changes
    per hour through the windows. The heat capacity of air is 1200 J/(m³K).
    """
    return 1200.0 * float(volume) * float(vent_ach) / 3600.0


def hourly_loss_coefficient(p: ZoneParams) -> np.ndarray:
    """Return the heat loss coefficient of each hour in W/K, windows closed.

    It is the sum of the conductances of the windows, the opaque parts and the
    air change. The shape is (8760,), also if `h_ve` is one value.

    Notes
    -----
    The resistance between the air and the internal surfaces is left out. The
    loss in the simulation is therefore smaller: 248 instead of 262 W/K for
    `configs/archetype_example.yaml`.
    """
    h_tr_op = 1.0 / (1.0 / p.h_tr_em + 1.0 / p.h_tr_ms)
    return np.broadcast_to(p.h_tr_w + h_tr_op + p.h_ve, (HOURS,))


def loss_coefficient(p: ZoneParams) -> float:
    """Return the mean of `hourly_loss_coefficient` over the year, in W/K."""
    return float(np.mean(hourly_loss_coefficient(p)))


_SHOEBOX_KEYS = frozenset({"width", "length", "height"})
_SHOEBOX_EXTRA_KEYS = frozenset({"wwr", "g_value", "orientation", "u_wall",
                                 "u_roof", "u_floor", "roof_exposed",
                                 "floor_exposed"})
_EXPLICIT_KEYS = frozenset({"floor_area", "volume", "area_opaque",
                            "area_window", "windows"})
# For each wall: its azimuth in degrees, and the side of the box that it runs
# along, `width` or `length`.
_FACADES = {
    "north": (0.0, "width"),
    "east": (90.0, "length"),
    "south": (180.0, "width"),
    "west": (270.0, "length"),
}


def expand_shoebox(archetype: dict) -> dict:
    """Turn a room given as a box into a room given by its areas and windows.

    Parameters
    ----------
    archetype : dict
        The room. If it is given by its areas instead of a box, it is copied
        unchanged. `u_opaque` can occur in both forms. The keys of a box are:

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
            U-values of the parts, instead of `u_opaque`. With `u_wall`, an
            exposed roof or floor needs its own.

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
        and neither is that of `u_opaque`, which `ZoneParams.from_archetype`
        checks.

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


def check_internal_gains(gains) -> np.ndarray:
    """Return the heat that people, lights and devices give off, checked.

    `gains` is one number, 24 numbers for the hours of every day, or `HOURS`
    numbers for the hours of the year, in W per m² of floor area.

    Raises
    ------
    ValueError
        If there is another number of values, or if a value is not a number, not
        finite or negative.
    """
    gains = np.asarray(gains, dtype=np.float64)
    if gains.shape not in ((), (24,), (HOURS,)):
        raise ValueError(f"the internal gains must be a single value, a 24-value daily profile or {HOURS} hourly values, "
                         f"got shape {gains.shape}")
    if not np.isfinite(gains).all():
        raise ValueError("the internal gains must be finite numbers")
    if (gains < 0.0).any():
        raise ValueError(f"the internal gains must not be negative, got {gains.min():g}")
    return gains


def check_window_opening(operation: str, vent: dict) -> dict:
    """Return the settings for opening the windows, checked.

    `operation` is one of `OPERATIONS`, and `vent` holds the keys of
    `FREE_RUNNING_DEFAULTS` that the user gave. For a free-running room, the
    result has all keys, with defaults for the missing ones. For a heated and
    cooled room it is empty, because its simulation does not open the windows.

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
