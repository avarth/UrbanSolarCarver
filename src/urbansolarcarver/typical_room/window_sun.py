"""Calculate the sun that enters a room through its windows in each hour.

The radiation of a weather file is transposed to the plane of each window with
Ladybug's method. Shading is given by a factor: the share of the sun that passes
it, for the whole year or for a hot period. No shading device is modelled.

Conventions
-----------
Index 0 of an hourly series is the first hour of 1 January, in a year of 365
days. Solar gains are in W and irradiance in W/m². Azimuths are in degrees
clockwise from north.

The module can be imported without Ladybug.
"""
from __future__ import annotations

from typing import Sequence

import numpy as np

from ..settings.site_location import SiteLocation, solar_irradiance_wea_at
from .room_properties import HOURS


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
        Location for which the position of the sun is computed. None means that
        of the weather file.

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
        Location for which the position of the sun is computed. None means that
        of the weather file.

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
    """Return the cardinal direction that is nearest to an azimuth.

    Halfway between two directions, the next one clockwise counts: 45 degrees is
    east.
    """
    a = float(azimuth_deg) % 360.0
    return _CARDINALS[int(((a + 45.0) % 360.0) // 90.0)]


def _normalize_shading(value, name: str) -> dict:
    """Return a shading factor for each cardinal direction.

    The factor is the share of the sun that passes the shading. `value` is one
    factor for all directions, or a dictionary by direction, in which a missing
    direction means 1. ValueError if a direction is unknown or a factor is
    outside 0 to 1.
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
        Share of the sun that passes in the whole year: one value, or one for
        each cardinal direction.
    shading_hot : float or dict or None
        The same for seasonal shading, which is in use only in the hot period.
        It multiplies the permanent factor.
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
    A window takes the factor of the cardinal direction nearest to its azimuth.
    If the room is turned by 45 degrees, its north wall faces north-east and
    takes the factor of east.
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
