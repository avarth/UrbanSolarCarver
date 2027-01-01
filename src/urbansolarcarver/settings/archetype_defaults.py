"""Default values of the archetype, the typical room of the simulated weights.

An archetype describes one room. simulated_weights.py simulates a year in it, to
find when solar gains are useful. A room is given as a box, called a shoebox, or
by its areas (see `expand_shoebox` in room_properties.py).

The command `usc archetype` writes a file for a box, with the values from here
unless the user gives others. In a simulation, fewer values are filled in. If
the file lacks the heat recovery, the mass class, a set point or the internal
gains, the value from here is used. For a box, the same holds for `g_value`,
`orientation`, `roof_exposed` and `floor_exposed`, and for a free-running room
for `vent_above` and `vent_ach`. A file without the sizes, windows, U-values or
air change rates is refused. No source is recorded for the values.
"""
from __future__ import annotations

# Lengths are in metres, U-values in W/(m²K), temperatures in °C and air change
# rates per hour. `orientation` turns the box clockwise, in degrees.
ARCHETYPE_DEFAULTS = {
    "width": 10.0, "length": 10.0, "height": 3.0,
    "g_value": 0.6, "orientation": 0.0,
    "u_opaque": 0.6, "u_window": 1.6,
    "ach_vent": 0.8, "ach_infiltration": 0.3, "heat_recovery": 0.0,
    "mass_class": "medium",
    "t_set_heating": 20.0, "t_set_cooling": 26.0,
    "internal_gains_w_m2": 5.0,
}

# Window share of each wall. 0 means no window.
WINDOW_TO_WALL_DEFAULTS = {"south": 0.35, "east": 0.15, "west": 0.15, "north": 0.0}

# Values of the key `operation`. A conditioned room is heated and cooled to its
# two set points. A free-running room has no heating or cooling. Its set points
# are the limits of comfort. Without the key, the room is conditioned.
OPERATIONS = ("conditioned", "free_running")

# Window opening of a free-running room. The windows open if the room would
# otherwise be warmer than `vent_above`, in °C, and if opening them cools it.
# They open only as far as needed to reach this temperature. Fully open, they
# add `vent_ach` air changes per hour. A conditioned room must not have these
# keys.
FREE_RUNNING_DEFAULTS = {"vent_above": 25.0, "vent_ach": 4.0}

# Keys for the shading of the windows, explained in `_shading_factors` of
# window_sun.py. They have no default: without them there is no shading.
ARCHETYPE_OPTIONAL_KEYS = ("shading_permanent", "shading_hot", "hot_months")

# Whether the roof and the floor lose heat to the outdoor air, if the archetype
# does not say it.
SHOEBOX_EXPOSURE_DEFAULTS = {"roof_exposed": True, "floor_exposed": False}
