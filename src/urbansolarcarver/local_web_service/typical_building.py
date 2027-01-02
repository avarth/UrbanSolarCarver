"""Typical building of a project: values, library and hourly weights.

The typical building is a room whose simulation over a year tells how useful the
sun is in each hour. Each hour has two weights, both shares of one more
watt-hour of sun (see simulated_weights.py). The benefit is the share that
removes underheating. The harm is the share that adds overheating. An
energy-weighted Solar heating criterion multiplies the sun of each hour by the
benefit. With `include_harm`, it subtracts the sun multiplied by the harm. All
such criteria of a project share one building.

The user chooses a building from a library and can change its values. The
library has examples and the buildings that the user has saved. The project
keeps a copy of the values, so a later change in the library does not change the
project.

Background
----------
Average room
    The room "average" stands for the whole building. It has a square plan of
    side 4d, where d is the room depth. All four walls are facades. The floor
    area for each metre of facade is then the room depth:

        (4d * 4d) / (4 * 4d) = d

    The walls face north-east, south-east, south-west and north-west, so that no
    cardinal direction is preferred.
Box
    The room "box" has a width, a length and an orientation. The window share of
    each wall is given by north, east, south and west, before the rotation.
Key of the weights
    Digest of everything that the weights depend on (see `weights_key`). The
    project stores the key of the last calculation. The weights are out of date
    if the present key is another one.

The module can be imported without torch and Ladybug.
"""
from __future__ import annotations

import contextlib
import copy
import functools
import hashlib
import json
import math
import os
import re
import secrets
import shutil
import tempfile
import threading
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np
import yaml

from ..errors import ConfigError, ConfigFieldError
from ..settings.archetype_defaults import FREE_RUNNING_DEFAULTS
from ..typical_room.room_properties import (HOURS, NoAirChangeError, NoWindowsError,
                                            OpaqueHeatLossError, ZoneParams, expand_shoebox)
from ..typical_room.simulated_weights import read_simulated_weights
from ..typical_room.window_sun import _shading_factors
from ..settings.site_location import SiteLocation
from . import project_location, user_preferences
from .api_models import ProjectJson, TypicalBuildingEntry, TypicalBuildingLibraryEntry, TypicalBuildingReply, TypicalBuildingWeightsReply
from .criteria import WEIGHTS_PATH
from .project_names import ProjectError

NO_WEATHER_FILE_MESSAGE = "The project has no weather file: add one in Design (Inputs) to calculate the typical building."
# Name of the calculation in the progress of a carving run.
STAGE = "typical_building"
# An hour counts in `counted_hours` if its benefit weight is above this value
# and the sun is above the horizon.
COUNTED_WEIGHT = 0.01
WEIGHT_DECIMALS = 3
MAX_WINDOW_SHARE = 0.9
MAX_NAME_LENGTH = 80
NOT_CALCULATED_MESSAGE = "The typical building has not been calculated yet: press Calculate."
NO_BUILDING_MESSAGE = "The project has no typical building yet: choose one from the library."
# Entry in the list of `missing_inputs` (stage_records.py) if a criterion needs
# a typical building and the project has none.
MISSING_ROLE = "typical_building"
# Key of a project without a building.
NO_BUILDING_KEY = "none"

# Times of the day at which the use begins and ends, and whether the weekend is
# without use. Internal gains and fresh air occur only during use.
SCHEDULES = {
    "residential": (6, 24, False),
    "office": (8, 18, True),
    "always": (0, 24, False),
}
ROOMS = ("average", "box")
ROOM_KEYS = {"average": ("depth",), "box": ("width", "length", "orientation")}
WWR_SIDES = {"average": ("ne", "se", "sw", "nw"), "box": ("north", "east", "south", "west")}
# The average room is given to the engine as a box that is turned 45 degrees
# clockwise. Its north wall then faces north-east.
AVERAGE_ROOM_SIDES = {"ne": "north", "se": "east", "sw": "south", "nw": "west"}
AVERAGE_ROOM_TURN = 45.0
# Values that every building has. `ROOM_KEYS` gives those of each kind of room.
VALUE_KEYS = ("schedule", "t_set_heating", "t_set_cooling", "gains_w_m2", "fresh_air_m3h_m2", "heat_recovery",
              "u_wall", "u_window", "g_value", "mass_capacity_kj_m2k",
              "shading_factor", "shading_start", "shading_end",
              "room", "height", "wwr",
              "roof_exposed", "u_roof", "floor_exposed", "u_floor",
              "ach_infiltration", "vent_above", "vent_ach")
# Values for buildings that were stored before these keys existed.
LATER_VALUE_DEFAULTS = {**FREE_RUNNING_DEFAULTS}
# The room has no heating or cooling. It is compared with a comfort band between
# `t_set_heating` and `t_set_cooling`. The value is one of `OPERATIONS` in
# archetype_defaults.py and part of the key of the weights.
WEIGHTS_METHOD = "free_running"
# Part of the key of the weights. Raise it when a change of the engine gives
# other weights for the same building. Revision 2 counts the heat that the
# building still holds on 31 December. Revision 3 multiplies each degree-hour by
# the heat loss of its own hour.
WEIGHTS_REVISION = "3"
DATE_PATTERN = re.compile(r"^(\d{2})-(\d{2})$")
DAY_NAMES = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def first_weekday(epw_path: Path | str | None) -> int:
    """Return the weekday of 1 January in a weather file, 0 for Monday.

    It is in the line DATA PERIODS of the file. If there is no file, no such
    line or no weekday in it, the result is 0.
    """
    if epw_path is None:
        return 0
    with contextlib.suppress(OSError):
        with open(epw_path, encoding="latin-1") as file:
            for _line_number, line in zip(range(20), file):
                if line.upper().startswith("DATA PERIODS"):
                    fields = [part.strip().lower() for part in line.split(",")]
                    if len(fields) > 4 and fields[4] in DAY_NAMES:
                        return DAY_NAMES.index(fields[4])
                    break
    return 0


def hours_in_use(schedule: str, weekday_of_first_day: int = 0) -> np.ndarray:
    """Return in which hours of the year a building is in use.

    Parameters
    ----------
    schedule : str
        Key of `SCHEDULES`.
    weekday_of_first_day : int
        Weekday of 1 January, 0 for Monday.

    Returns
    -------
    (8760,) bool array
        The first value is the hour from 0:00 to 1:00 on 1 January.
    """
    start, end, weekdays_only = SCHEDULES[schedule]
    hour = np.arange(HOURS)
    in_use = (hour % 24 >= start) & (hour % 24 < end)
    if weekdays_only:
        in_use &= (hour // 24 + weekday_of_first_day) % 7 < 5
    return in_use


def day_of_year(month_day: str) -> int:
    """Return the day of the year, from 1 to 365, of a date such as "05-15"."""
    month, day = (int(part) for part in month_day.split("-"))
    return date(2001, month, day).timetuple().tm_yday


def room_box(values: dict) -> tuple[float, float, float, dict]:
    """Return the room as a box for the engine.

    Returns
    -------
    width, length, orientation : float
        In metres, and degrees clockwise.
    wwr : dict
        Window share of each wall by north, east, south and west, before the
        rotation.
    """
    if values["room"] == "average":
        side = 4.0 * values["depth"]
        return side, side, AVERAGE_ROOM_TURN, {AVERAGE_ROOM_SIDES[side_name]: share for side_name, share in values["wwr"].items()}
    return values["width"], values["length"], values["orientation"], dict(values["wwr"])


def archetype_of(values: dict, epw_path: Path | str | None = None) -> dict:
    """Return the building as an archetype, the input of the engine.

    `generate_simulated_weights` explains the archetype. Fresh air is given in
    m³/h for each m² of floor. Divided by the height of the room, it gives the
    air changes per hour. Gains and fresh air are 0 in the hours without use.
    Infiltration occurs in every hour.

    Parameters
    ----------
    values : dict
        Result of `validate`. Values in `LATER_VALUE_DEFAULTS` can be missing.
    epw_path : path or None
        Weather file, for the weekday of 1 January.
    """
    values = {**LATER_VALUE_DEFAULTS, **values}
    width, length, orientation, wwr = room_box(values)
    height = values["height"]
    archetype = {"width": width, "length": length, "height": height, "orientation": orientation,
                 "wwr": {side: share for side, share in wwr.items() if share > 0},
                 "g_value": values["g_value"], "u_wall": values["u_wall"], "u_window": values["u_window"],
                 "roof_exposed": values["roof_exposed"], "u_roof": values["u_roof"],
                 "floor_exposed": values["floor_exposed"], "u_floor": values["u_floor"],
                 "ach_infiltration": values["ach_infiltration"],
                 "heat_recovery": values["heat_recovery"],
                 "t_set_heating": values["t_set_heating"], "t_set_cooling": values["t_set_cooling"],
                 "operation": WEIGHTS_METHOD, "vent_above": values["vent_above"], "vent_ach": values["vent_ach"],
                 "mass_capacity_kj_m2k": values["mass_capacity_kj_m2k"]}
    ach_vent = values["fresh_air_m3h_m2"] / height
    in_use = hours_in_use(values["schedule"], first_weekday(epw_path))
    if in_use.all():
        archetype["ach_vent"] = ach_vent
        archetype["internal_gains_w_m2"] = values["gains_w_m2"]
    else:
        archetype["ach_vent"] = [ach_vent if hour_in_use else 0.0 for hour_in_use in in_use.tolist()]
        archetype["internal_gains_w_m2"] = [values["gains_w_m2"] if hour_in_use else 0.0 for hour_in_use in in_use.tolist()]
    if values["shading_factor"] is not None:
        archetype["shading_hot"] = values["shading_factor"]
        archetype["shading_hot_period"] = [day_of_year(values["shading_start"]), day_of_year(values["shading_end"])]
    return archetype


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _checked_number(value, name: str, errors: list[ConfigFieldError], low: float | None = None, high: float | None = None,
                    above: float | None = None, optional: bool = False) -> float | None:
    """Return a value as a float if it is a number in the allowed range.

    Parameters
    ----------
    value
    name : str
        Name of the field in an error.
    errors : list of ConfigFieldError
        Gets an error if the value is not valid. The function then returns None.
    low, high : float or None
        Smallest and largest allowed value.
    above : float or None
        The value must be larger than this.
    optional : bool
        Whether the value can be None.
    """
    if value is None and optional:
        return None
    if not _is_number(value):
        errors.append(ConfigFieldError(name, "Give a number."))
        return None
    if above is not None and value <= above:
        errors.append(ConfigFieldError(name, f"Give a number above {above:g}."))
        return None
    if (low is not None and value < low) or (high is not None and value > high):
        bounds = (f"from {low:g} to {high:g}" if low is not None and high is not None
                  else f"of at least {low:g}" if low is not None else f"of at most {high:g}")
        errors.append(ConfigFieldError(name, f"Give a number {bounds}."))
        return None
    return float(value)


def _checked_choice(value, name: str, choices, errors: list[ConfigFieldError]):
    if isinstance(value, bool) or value not in choices:
        errors.append(ConfigFieldError(name, f"Choose one of {', '.join(str(choice) for choice in choices)}."))
        return None
    return value


def _checked_bool(value, name: str, errors: list[ConfigFieldError]) -> bool | None:
    if not isinstance(value, bool):
        errors.append(ConfigFieldError(name, "Give true or false."))
        return None
    return value


def _checked_date(value, name: str, errors: list[ConfigFieldError]) -> str | None:
    """Return a date such as "05-15" if it is valid, otherwise None.

    An error is then added to `errors`. 29 February is not valid.
    """
    match = DATE_PATTERN.match(value) if isinstance(value, str) else None
    if match is not None:
        with contextlib.suppress(ValueError):
            date(2001, int(match[1]), int(match[2]))
            return value
    errors.append(ConfigFieldError(name, "Give a day as MM-DD, for example 05-15 for 15 May (not 02-29)."))
    return None


def validate(values) -> dict:
    """Return the values of a building in the form in which they are stored.

    Numbers become floats. A wall without a window share gets 0. Missing values
    of `LATER_VALUE_DEFAULTS` get their default.

    Raises
    ------
    ConfigError
        With an error for each value that is missing or unknown. If there is no
        such value, with an error for each one that is not valid. The field is
        the name of the value, or for example "wwr.ne" for a window share. It is
        None if `values` is not a dict. If all values are valid, the engine
        checks the building as a whole.
    """
    if not isinstance(values, dict):
        raise ConfigError("The typical building's values must be a mapping.", [ConfigFieldError(None, "The values must be a mapping.")])
    values = {**LATER_VALUE_DEFAULTS, **values}
    room = values.get("room")
    all_room_keys = {key for keys in ROOM_KEYS.values() for key in keys}
    known_room = isinstance(room, str) and room in ROOMS
    # If the room is not known, it gives an error itself. The keys of both rooms
    # are then accepted, because it is not known which ones belong to it.
    room_keys = ROOM_KEYS[room] if known_room else ()
    allowed = set(VALUE_KEYS) | (set(room_keys) if known_room else all_room_keys)
    errors = [ConfigFieldError(key, f"Not a value of the {room} room." if key in all_room_keys
                               else "Not a value of the typical building.")
              for key in sorted(set(values) - allowed)]
    errors += [ConfigFieldError(key, "This value is missing.") for key in VALUE_KEYS + room_keys if key not in values]
    if errors:
        raise ConfigError("The typical building's values are not valid.", errors)
    checked = {
        "schedule": _checked_choice(values["schedule"], "schedule", tuple(SCHEDULES), errors),
        "t_set_heating": _checked_number(values["t_set_heating"], "t_set_heating", errors),
        "t_set_cooling": _checked_number(values["t_set_cooling"], "t_set_cooling", errors),
        "gains_w_m2": _checked_number(values["gains_w_m2"], "gains_w_m2", errors, low=0.0),
        "fresh_air_m3h_m2": _checked_number(values["fresh_air_m3h_m2"], "fresh_air_m3h_m2", errors, low=0.0),
        "heat_recovery": _checked_number(values["heat_recovery"], "heat_recovery", errors, 0.0, 1.0),
        "u_wall": _checked_number(values["u_wall"], "u_wall", errors, above=0.0),
        "u_window": _checked_number(values["u_window"], "u_window", errors, above=0.0),
        "g_value": _checked_number(values["g_value"], "g_value", errors, 0.0, 1.0),
        "mass_capacity_kj_m2k": _checked_number(values["mass_capacity_kj_m2k"], "mass_capacity_kj_m2k", errors, above=0.0),
        "shading_factor": _checked_number(values["shading_factor"], "shading_factor", errors, 0.0, 1.0, optional=True),
        "shading_start": _checked_date(values["shading_start"], "shading_start", errors),
        "shading_end": _checked_date(values["shading_end"], "shading_end", errors),
        "room": _checked_choice(room, "room", ROOMS, errors),
        "height": _checked_number(values["height"], "height", errors, above=0.0),
    }
    for key in room_keys:
        checked[key] = _checked_number(values[key], key, errors, **({} if key == "orientation" else {"above": 0.0}))
    sides = WWR_SIDES.get(checked["room"], ())
    wwr = values["wwr"]
    if checked["room"] is None:
        checked["wwr"] = None
    elif not isinstance(wwr, dict) or set(wwr) - set(sides):
        errors.append(ConfigFieldError("wwr", f"Give a window share for each of {', '.join(sides)}."))
        checked["wwr"] = None
    else:
        checked["wwr"] = {side: _checked_number(wwr.get(side, 0.0), f"wwr.{side}", errors, 0.0, MAX_WINDOW_SHARE) for side in sides}
    checked.update({
        "roof_exposed": _checked_bool(values["roof_exposed"], "roof_exposed", errors),
        "u_roof": _checked_number(values["u_roof"], "u_roof", errors, above=0.0),
        "floor_exposed": _checked_bool(values["floor_exposed"], "floor_exposed", errors),
        "u_floor": _checked_number(values["u_floor"], "u_floor", errors, above=0.0),
        "ach_infiltration": _checked_number(values["ach_infiltration"], "ach_infiltration", errors, low=0.0),
        "vent_above": _checked_number(values["vent_above"], "vent_above", errors),
        "vent_ach": _checked_number(values["vent_ach"], "vent_ach", errors, low=0.0),
    })
    if None not in (checked["t_set_heating"], checked["t_set_cooling"]) and checked["t_set_cooling"] <= checked["t_set_heating"]:
        errors.append(ConfigFieldError("t_set_cooling", "The upper limit of the comfort band must be above its lower limit."))
    if None not in (checked["t_set_heating"], checked["vent_above"]) and checked["vent_above"] <= checked["t_set_heating"]:
        errors.append(ConfigFieldError("vent_above", "Windows must open above the lower limit of the comfort band."))
    if errors:
        raise ConfigError("The typical building's values are not valid.", errors)
    _check_with_the_engine(checked)
    return checked


def _check_with_the_engine(values: dict) -> None:
    """Check a building with the functions of the engine that will read it.

    Raises
    ------
    ConfigError
        If the engine refuses the building. The field is the value to change, or
        None if the error does not show which one.
    """
    archetype = archetype_of(values)
    try:
        expanded = expand_shoebox({key: value for key, value in archetype.items()
                                   if key not in ("internal_gains_w_m2", "shading_hot", "shading_hot_period", "operation",
                                                  *FREE_RUNNING_DEFAULTS)})
    except NoWindowsError as error:
        raise ConfigError(str(error), [ConfigFieldError("wwr", "Give at least one side a window share.")]) from error
    except ValueError as error:
        raise ConfigError(str(error), [ConfigFieldError("wwr", str(error))]) from error
    windows = expanded.pop("windows")
    try:
        ZoneParams.from_archetype(**expanded)
    except OpaqueHeatLossError as error:
        raise ConfigError(str(error), [ConfigFieldError(
            "u_wall", "The walls, and the roof and floor when exposed, lose too much heat for the thermal mass: "
                      "lower their U values or give a larger thermal capacity.")]) from error
    except NoAirChangeError as error:
        raise ConfigError(str(error), [ConfigFieldError(
            "ach_infiltration", "In some hours the outdoor air takes no heat out of the room (no air change, or full heat "
                                "recovery): give the infiltration a value above 0.")]) from error
    except ValueError as error:
        raise ConfigError(str(error), [ConfigFieldError(None, str(error))]) from error
    try:
        _shading_factors(windows, None, archetype.get("shading_hot"), None, archetype.get("shading_hot_period"))
    except ValueError as error:
        raise ConfigError(str(error), [ConfigFieldError("shading_factor", str(error))]) from error


@dataclass(frozen=True)
class LibraryEntry:
    """Building in the library.

    Attributes
    ----------
    id, name : str
    group : str or None
        Heading for the examples from the same source. None for a building that
        the user has saved.
    values : dict
    source : str or None
        Publication that the values of an example come from.
    """
    id: str
    name: str
    group: str | None
    values: dict = field(default_factory=dict)
    source: str | None = None

    @property
    def read_only(self) -> bool:
        """Return whether the building is an example."""
        return self.group is not None

    def reply(self) -> TypicalBuildingLibraryEntry:
        """Return the building as a reply of the service."""
        return TypicalBuildingLibraryEntry(id=self.id, name=self.name, group=self.group, read_only=self.read_only, source=self.source,
                                           values=copy.deepcopy(self.values))


KENAK_GROUP = "Greece, KENAK reference building"
TOTEE_SOURCE = "ΤΟΤΕΕ 20701-1/2017 (ΦΕΚ Β' 4003/17.11.2017)"
# Reference building of the Greek energy code KENAK for each climate zone. For
# each zone: its letter, the U-values in W/(m²K) of the walls, of the roof and
# the floor, and of the windows, and the period of the summer shading. The
# U-values are from table 3.4α of ΤΟΤΕΕ 20701-1/2017 (§4.2.1). The floor is that
# over a pilotis, an open ground floor. The period is the cooling period of
# §2.4.2.
KENAK_ZONES = {
    "a": ("Α", 0.60, 0.50, 3.20, ("05-15", "09-15")),
    "b": ("Β", 0.50, 0.45, 3.00, ("05-15", "09-15")),
    "c": ("Γ", 0.45, 0.40, 2.80, ("06-01", "08-31")),
    "d": ("Δ", 0.40, 0.35, 2.60, ("06-01", "08-31")),
}
# For each use: its name, the schedule, the fresh air in m³/h for each m² (table
# 2.3), the heat recovery (§4.4.1) and the internal gains in W/m². Table 2.1
# gives the hours a day and the days a week of the schedule. It does not give
# the times of the day. The gains are the sum of people (table 2.7), equipment
# with its diversity factor (table 2.8) and lighting (tables 2.4 and 2.4α):
#
# - apartment: 4 + 2 = 6, lighting is not counted
# - office: 8 + 4.5 + 16 = 28.5
KENAK_USES = {
    "apartment": ("Apartment", "residential", 0.75, 0.0, 6.0),
    "office": ("Office", "office", 3.0, 0.5, 28.5),
}
# Thermal capacity in kJ/(m²K) of floor area (§4.2.4, ΚΕΝΑΚ article 9).
KENAK_CAPACITY = 250.0
# Infiltration in m³/h for each m² of window (§4.4.1).
KENAK_INFILTRATION = 5.5
# Depth and height in metres, and the window share of each wall.
KENAK_ROOM = {"depth": 6.0, "height": 3.0, "share": 0.4}


def _kenak_air_changes() -> float:
    """Return the infiltration of the examples in air changes per hour.

    It is the air through all windows divided by the volume of the average room.
    """
    side, height = 4.0 * KENAK_ROOM["depth"], KENAK_ROOM["height"]
    window_area = KENAK_ROOM["share"] * 4 * side * height
    return round(window_area * KENAK_INFILTRATION / (side * side * height), 2)


def _kenak_values(use: str, zone: str) -> dict:
    """Return the values of the KENAK reference building.

    Values that do not depend on the use or the zone:

    - The set points of 20 and 26 °C (table 2.2) are the limits of the comfort
      band.
    - The g-value of the windows is 0.76 for the glass, times 0.9 for the mean
      over the angles of the sun, times 0.8 for a frame of 20 % (§4.2.7).
    - The factor of the summer shading is the mean of the factors for windows
      to the north-east, south-east, south-west and north-west: 0.80, 0.73, 0.73
      and 0.80 (§4.3.1).
    - The opening of the windows is not from KENAK (see
      `FREE_RUNNING_DEFAULTS`).

    Parameters
    ----------
    use : str
        Key of `KENAK_USES`.
    zone : str
        Key of `KENAK_ZONES`.
    """
    _letter, u_wall, u_roof_and_floor, u_window, (shading_start, shading_end) = KENAK_ZONES[zone]
    _label, schedule, fresh_air, heat_recovery, gains = KENAK_USES[use]
    return {"schedule": schedule, "t_set_heating": 20.0, "t_set_cooling": 26.0, "gains_w_m2": gains, "fresh_air_m3h_m2": fresh_air,
            "heat_recovery": heat_recovery, "u_wall": u_wall, "u_window": u_window, "g_value": 0.55,
            "mass_capacity_kj_m2k": KENAK_CAPACITY,
            "shading_factor": 0.77, "shading_start": shading_start, "shading_end": shading_end,
            "room": "average", "height": KENAK_ROOM["height"], "depth": KENAK_ROOM["depth"],
            "wwr": {side: KENAK_ROOM["share"] for side in WWR_SIDES["average"]},
            "roof_exposed": False, "u_roof": u_roof_and_floor, "floor_exposed": False, "u_floor": u_roof_and_floor,
            "ach_infiltration": _kenak_air_changes(), **FREE_RUNNING_DEFAULTS}


def _kenak_source(letter: str) -> str:
    return (f"{TOTEE_SOURCE}, reference building, zone {letter}: U values table 3.4α, shading period the cooling period of §2.4.2, "
            f"use tables 2.1 (hours), 2.2 (set points), 2.3 (fresh air), 2.4, 2.4α, 2.7, 2.8 (gains), heat recovery §4.4.1, thermal "
            f"capacity 250 kJ/m²K §4.2.4 (ΚΕΝΑΚ article 9), g §4.2.7, shading factors §4.3.1. Infiltration 5.5 m³/h per m² of window "
            f"(§4.4.1), {_kenak_air_changes():g} air changes per hour in this room.")


def _examples() -> dict[str, LibraryEntry]:
    """Return the examples of the library by their ids."""
    examples = {}
    for use, (label, *_rest) in KENAK_USES.items():
        for zone, (letter, *_zone_rest) in KENAK_ZONES.items():
            examples[f"kenak-{use}-{zone}"] = LibraryEntry(
                f"kenak-{use}-{zone}", f"{label}, zone {letter}", KENAK_GROUP, validate(_kenak_values(use, zone)), _kenak_source(letter))
    return examples


EXAMPLES: dict[str, LibraryEntry] = _examples()
OWN_ID_PATTERN = re.compile(r"^own-[0-9a-f]{12}$")
# Held while a building is added to the library, changed or deleted, so that two
# requests cannot use the same name.
_library_lock = threading.Lock()


def library_folder() -> Path:
    """Return the folder with the buildings that the user has saved.

    It is beside the file of the user preferences and not in a project, so that
    all projects can use them.
    """
    return user_preferences.preferences_file().parent / "typical_buildings"


def _read_own_entry(path: Path) -> LibraryEntry | None:
    """Return a building that the user has saved.

    None if the file cannot be read or has no name or no valid values.
    """
    try:
        stored = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeDecodeError):
        return None
    if not isinstance(stored, dict) or not isinstance(stored.get("name"), str):
        return None
    try:
        values = validate(stored.get("values"))
    except ConfigError:
        return None
    return LibraryEntry(path.stem, stored["name"], None, values)


def own_entries() -> list[LibraryEntry]:
    """Return the buildings that the user has saved, sorted by name.

    Files that `_read_own_entry` cannot use are left out. So are files whose
    name does not match `OWN_ID_PATTERN`.
    """
    folder = library_folder()
    paths = sorted(folder.glob("own-*.yaml")) if folder.is_dir() else []
    entries = [entry for entry in (_read_own_entry(path) for path in paths if OWN_ID_PATTERN.match(path.stem)) if entry is not None]
    return sorted(entries, key=lambda entry: (entry.name.casefold(), entry.id))


def library() -> list[LibraryEntry]:
    """Return the examples and then the buildings that the user has saved."""
    return list(EXAMPLES.values()) + own_entries()


def library_entry(entry_id: str | None) -> LibraryEntry | None:
    """Return the building with an id.

    None if there is none or if `_read_own_entry` cannot use its file.
    """
    if entry_id is None:
        return None
    if entry_id in EXAMPLES:
        return EXAMPLES[entry_id]
    if not OWN_ID_PATTERN.match(entry_id):
        return None
    return _read_own_entry(library_folder() / f"{entry_id}.yaml")


def _checked_name(name, entry_id: str | None = None) -> str:
    """Return a name without spaces at its ends, if it is allowed.

    Parameters
    ----------
    name : str
    entry_id : str or None
        Building that gets the name. It can keep its own.

    Raises
    ------
    ConfigError
        If the name is empty or too long.
    ProjectError
        With status 409 if another building has the name, apart from upper and
        lower case.
    """
    if not isinstance(name, str) or not name.strip():
        raise ConfigError("The building has no name.", [ConfigFieldError("name", "Give the building a name.")])
    name = name.strip()
    if len(name) > MAX_NAME_LENGTH:
        raise ConfigError("The name is too long.", [ConfigFieldError("name", f"Give a name of at most {MAX_NAME_LENGTH} characters.")])
    if any(entry.name.casefold() == name.casefold() and entry.id != entry_id for entry in library()):
        raise ProjectError(f"A building named '{name}' is already in the library: choose another name.", status_code=409)
    return name


def _write_own_entry(entry_id: str, name: str, values: dict) -> None:
    """Write the file of a building that the user has saved.

    It is written under a temporary name first, so that an error leaves no
    damaged file.
    """
    folder = library_folder()
    folder.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix="writing-", suffix=".yaml.tmp", dir=folder)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as temporary_file:
            yaml.safe_dump({"name": name, "values": values}, temporary_file, allow_unicode=True, sort_keys=False)
        os.replace(temporary_name, folder / f"{entry_id}.yaml")
    except BaseException:
        Path(temporary_name).unlink(missing_ok=True)
        raise


def _own_entry_to_change(entry_id: str, verb: str) -> LibraryEntry:
    """Return a building that the user may change or delete.

    Raises
    ------
    ProjectError
        With status 404 if there is no such building. With 409 if it is an
        example.
    """
    entry = library_entry(entry_id)
    if entry is None:
        raise ProjectError(f"There is no building '{entry_id}' in the library.", status_code=404)
    if entry.read_only:
        raise ProjectError(f"'{entry.name}' is an example and cannot be {verb}: save a copy of it with Save as new.", status_code=409)
    return entry


def add_entry(name, values) -> LibraryEntry:
    """Save a new building in the library.

    Raises
    ------
    ConfigError
        If the name or a value is not valid.
    ProjectError
        With status 409 if the name is in use.
    """
    checked = validate(values)
    with _library_lock:
        name = _checked_name(name)
        entry_id = f"own-{secrets.token_hex(6)}"
        _write_own_entry(entry_id, name, checked)
    return LibraryEntry(entry_id, name, None, checked)


def update_entry(entry_id: str, name=None, values=None) -> LibraryEntry:
    """Change the name or the values of a building in the library.

    None for one of them keeps it. Projects that have a copy of the values do
    not change.

    Raises
    ------
    ConfigError
        If the name or a value is not valid. Nothing is changed.
    ProjectError
        With status 404 if there is no such building. With 409 if it is an
        example or if the name is in use. Nothing is changed in these cases.
    """
    checked = validate(values) if values is not None else None
    with _library_lock:
        entry = _own_entry_to_change(entry_id, "changed")
        name = _checked_name(name, entry_id) if name is not None else entry.name
        checked = checked if checked is not None else entry.values
        _write_own_entry(entry_id, name, checked)
    return LibraryEntry(entry_id, name, None, checked)


def delete_entry(entry_id: str) -> None:
    """Delete a building from the library.

    Projects keep their copy of its values.

    Raises
    ------
    ProjectError
        With status 404 if there is no such building. With 409 if it is an
        example.
    """
    with _library_lock:
        _own_entry_to_change(entry_id, "deleted")
        (library_folder() / f"{entry_id}.yaml").unlink(missing_ok=True)


@functools.lru_cache(maxsize=64)
def _valid_values_text(values_text: str) -> bool:
    """Return whether the values of a building are valid.

    They are given as JSON text, so that the result can be kept for the next
    call.
    """
    try:
        validate(json.loads(values_text))
    except ConfigError:
        return False
    return True


def building_of(project_json: ProjectJson) -> TypicalBuildingEntry | None:
    """Return the typical building of a project.

    None if none is chosen or if the stored values are not valid in this
    version. Values of `LATER_VALUE_DEFAULTS` are added if they are missing.
    """
    building = project_json.typical_building
    if building is None or not _valid_values_text(json.dumps(building.values, sort_keys=True)):
        return None
    missing = {key: value for key, value in LATER_VALUE_DEFAULTS.items() if key not in building.values}
    if not missing:
        return building
    return building.model_copy(update={"values": {**building.values, **missing}})


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def weights_key(values: dict, weather_path: Path | str | None, site: SiteLocation | None = None) -> str:
    """Return the key of the weights that a calculation would give.

    Parameters
    ----------
    values : dict
        Values of the building. Values of `LATER_VALUE_DEFAULTS` at their
        default do not change the key. A building from before these values
        existed therefore keeps its key.
    weather_path : path or None
    site : SiteLocation or None
        Typed location.

    Returns
    -------
    str
        SHA-256 digest of the values, the content of the weather file, the typed
        location, `WEIGHTS_METHOD` and `WEIGHTS_REVISION`.
    """
    hashed = {key: value for key, value in values.items() if key not in LATER_VALUE_DEFAULTS or value != LATER_VALUE_DEFAULTS[key]}
    digest = hashlib.sha256(json.dumps(hashed, sort_keys=True).encode("utf-8"))
    digest.update(b"\0method:" + WEIGHTS_METHOD.encode("ascii"))
    digest.update(b"\0revision:" + WEIGHTS_REVISION.encode("ascii"))
    digest.update(b"\0weather:")
    digest.update(_file_digest(Path(weather_path)).encode("ascii") if weather_path is not None else b"none")
    if site is not None:
        digest.update(b"\0site:" + repr(site).encode("utf-8"))
    return digest.hexdigest()


def current_key(store, name: str, project_json: ProjectJson | None = None) -> str:
    """Return the key of the weights for the present state of a project.

    `NO_BUILDING_KEY` if the project has no building.
    """
    project_json = store.read_project_json(name) if project_json is None else project_json
    building = building_of(project_json)
    if building is None:
        return NO_BUILDING_KEY
    return weights_key(building.values, store.weather_file_path(name), project_location.typed_site_location(store, name))


def weights_file(project_folder: Path) -> Path:
    """Return the path of the weights file of a project."""
    return Path(project_folder) / WEIGHTS_PATH


def needs_calculation(store, name: str, key: str) -> bool:
    """Return whether the stored weights are missing or do not have `key`.

    Also True if the project has no building. The content of the weights file is
    not checked.
    """
    building = building_of(store.read_project_json(name))
    return building is None or building.calculated_key != key or not weights_file(store.open(name)).is_file()


def _sun_up(meta: dict) -> np.ndarray:
    """Return in which hours the sun is above the horizon."""
    return np.asarray(meta["sun_up"], dtype=bool)


# Results of a room without heating and cooling that `reply` copies from the
# weights file (see `TypicalBuildingReply`).
FREE_RUNNING_REPLY_KEYS = ("underheating_kh", "overheating_kh", "hours_below", "hours_above")


def reply(store, name: str) -> TypicalBuildingReply:
    """Return the building of a project with the state of its weights.

    The results in the reply are those of the last calculation. If the weights
    are out of date, that calculation used other values, another weather file,
    another location or an earlier method.
    """
    with store.project_lock(name):
        project_json = store.read_project_json(name)
        building = building_of(project_json)
        if building is None:
            return TypicalBuildingReply(values=None, library_id=None, library_name=None, changed=False, state="not_chosen")
        path = weights_file(store.open(name))
        heating = cooling = counted = None
        free = {}
        if not path.is_file():
            state = "missing"
        else:
            state = "current" if building.calculated_key == current_key(store, name, project_json) else "out_of_date"
            try:
                benefit, _harm, meta = read_simulated_weights(path)
            except ValueError:
                state = "missing"
            else:
                heating, cooling = meta.get("heating_kwh_m2"), meta.get("cooling_kwh_m2")
                free = {key: meta.get(key) for key in FREE_RUNNING_REPLY_KEYS}
                counted = int(((benefit > COUNTED_WEIGHT) & _sun_up(meta)).sum())
    entry = library_entry(building.library_id)
    return TypicalBuildingReply(values=building.values, library_id=building.library_id,
                                library_name=entry.name if entry is not None else building.library_name,
                                changed=entry is not None and entry.values != {**LATER_VALUE_DEFAULTS, **building.values},
                                state=state, heating_kwh_m2=heating, cooling_kwh_m2=cooling, **free, counted_hours=counted)


def weights_reply(store, name: str) -> TypicalBuildingWeightsReply:
    """Return the hourly weights, rounded to `WEIGHT_DECIMALS` decimals.

    Raises
    ------
    ProjectError
        With status 404 if there is no weights file or it cannot be read.
    """
    path = weights_file(store.open(name))
    try:
        benefit, harm, meta = read_simulated_weights(path)
    except ValueError as error:
        raise ProjectError(NOT_CALCULATED_MESSAGE, status_code=404) from error
    return TypicalBuildingWeightsReply(benefit=[round(float(value), WEIGHT_DECIMALS) for value in benefit],
                                       harm=[round(float(value), WEIGHT_DECIMALS) for value in harm],
                                       sun_up=[int(value) for value in _sun_up(meta)])


# Stands for a value that is not given, because None has a meaning of its own.
_KEEP = object()


def save(store, name: str, values, library_id=_KEEP) -> TypicalBuildingReply:
    """Store the typical building of a project.

    The weights are not calculated again. They stay and are out of date if the
    new values give another key.

    Parameters
    ----------
    store : ProjectStore
    name : str
    values : dict
    library_id : str or None
        Building in the library that the values came from. None for no building
        of the library. If it is not given, the stored one stays.

    Raises
    ------
    ConfigError
        If a value is not valid or if the library has no such building. Nothing
        is changed then.
    """
    checked = validate(values)
    entry = None
    if library_id is not _KEEP and library_id is not None:
        entry = library_entry(library_id)
        if entry is None:
            raise ConfigError(f"'{library_id}' is not a building in the library.",
                              [ConfigFieldError("library_id", "Not a building in the library.")])
    with store.project_lock(name):
        project_json = store.read_project_json(name)
        building = building_of(project_json)
        if library_id is _KEEP and building is not None:
            origin = {"library_id": building.library_id, "library_name": building.library_name}
        else:
            origin = {"library_id": entry.id if entry else None, "library_name": entry.name if entry else None}
        project_json.typical_building = TypicalBuildingEntry(
            values=checked, calculated_key=building.calculated_key if building is not None else None, **origin)
        store.write_project_json(name, project_json)
    return reply(store, name)


# Share of each running calculation that is done, by project folder.
_progress: dict[Path, float] = {}
_progress_lock = threading.Lock()


def calculation_progress(store, name: str) -> float | None:
    """Return the share of a running calculation that is done, from 0 to 1.

    None if no calculation is running for this project.

    Raises
    ------
    ProjectError
        With status 404 if there is no such project.
    """
    folder = store.open(name)
    with _progress_lock:
        return _progress.get(folder)


def calculate(store, name: str, values: dict | None = None, progress=None) -> str:
    """Calculate the weights of the typical building and store them.

    The project is not locked during the calculation. It is locked at the end,
    while the weights file and the stored key are replaced. The key is that of
    the building, the weather file and the typed location at the start. If the
    user changes one of them meanwhile, the weights are out of date. During a
    carving run the service refuses such changes.

    Parameters
    ----------
    store : ProjectStore
    name : str
    values : dict or None
        Values to use in place of those stored now. A carving run gives those
        from its start.
    progress : callable, optional
        Called with the share that is done, from 0 to 1.

    Returns
    -------
    str
        The key of the weights.

    Raises
    ------
    ProjectError
        With status 404 if the project has no building or no weather file. With
        422 if the calculation fails.
    """
    from ..typical_room.simulated_weights import generate_simulated_weights
    if values is None:
        building = building_of(store.read_project_json(name))
        if building is None:
            raise ProjectError(NO_BUILDING_MESSAGE, status_code=404)
        values = building.values
    weather_path = store.weather_file_path(name)
    if weather_path is None:
        raise ProjectError(NO_WEATHER_FILE_MESSAGE, status_code=404)
    site = project_location.typed_site_location(store, name)
    key = weights_key(values, weather_path, site)
    target = weights_file(store.open(name))
    target.parent.mkdir(parents=True, exist_ok=True)
    work_folder = Path(tempfile.mkdtemp(dir=target.parent, prefix="calculating-"))
    folder = store.open(name)

    def report(share: float) -> None:
        with _progress_lock:
            _progress[folder] = share
        if progress is not None:
            progress(share)

    report(0.0)
    try:
        try:
            written = Path(generate_simulated_weights(str(weather_path), archetype_of(values, weather_path), work_folder / target.name,
                                                      progress=report, site=site))
        except Exception as error:
            raise ProjectError(f"The typical building could not be calculated: {error}", status_code=422) from error
        with store.project_lock(name):
            project_json = store.read_project_json(name)
            building = building_of(project_json)
            if building is None:
                raise ProjectError(NO_BUILDING_MESSAGE, status_code=404)
            os.replace(written, target)
            picture = written.with_suffix(".png")
            if picture.is_file():
                os.replace(picture, target.with_suffix(".png"))
            project_json.typical_building = building.model_copy(update={"calculated_key": key})
            store.write_project_json(name, project_json)
    finally:
        with _progress_lock:
            _progress.pop(folder, None)
        with contextlib.suppress(OSError):
            shutil.rmtree(work_folder)
    return key
