"""Find the cold period of a site from its weather file.

The cold period is the longest part of the year in which the outdoor
temperature, averaged over 31 days, stays below a base temperature.

Conventions
-----------
Temperatures are dry-bulb temperatures in °C. Days are counted from 0, which is
1 January, in a year of 365 days.

Background
----------
Base temperature
    The outdoor temperature below which a day counts as cold. The caller chooses
    it. For the benefit mode it is `balance_temperature` - `balance_offset`,
    which is 13 °C with the default settings.
Cold day
    A day whose running mean temperature is below the base temperature. The
    running mean is the mean of 31 days, with the day itself in the middle.
Cold period
    The longest run of cold days without a gap. It can run over the new year,
    for example from October to April.

The running mean is used because single weeks can be unusual. Without it, a mild
week would divide the winter into two periods, and a cold week in summer could
count as a cold period.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np

from ..settings.weather_file import read_weather_file

DAYS_IN_YEAR = 365
HOURS_IN_DAY = 24
# Days in the running mean, about a month.
SMOOTHING_WINDOW_DAYS = 31
# 29 February, if 1 January is 0.
LEAP_DAY_INDEX = 59
# The value that the EPW format uses for a missing temperature.
MISSING_DRY_BULB = 99.9
DAYS_IN_MONTH = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


@dataclass(frozen=True)
class ColdPeriod:
    """First and last day of a cold period, both included.

    If the period runs over the new year, the first day is later in the calendar
    than the last day. The dates are those of a year without 29 February.

    Attributes
    ----------
    start_month, start_day : int
        Date of the first day, from 1.
    end_month, end_day : int
        Date of the last day, from 1.
    """
    start_month: int
    start_day: int
    end_month: int
    end_day: int


def daily_mean_temperatures(hourly_dry_bulb: Sequence[float]) -> np.ndarray:
    """Return the mean temperature of each day of the year.

    Parameters
    ----------
    hourly_dry_bulb : sequence of float
        Temperature of each hour in °C: 8,760 values, or 8,784 for a leap year.
        A value of 99.9 or more means that the hour is missing.

    Returns
    -------
    (365,) float64 array
        Mean of the hours of each day that are not missing. If all hours of a
        day are missing, its value is interpolated between the nearest days that
        have one. 29 February is left out.

    Raises
    ------
    ValueError
        If there are not 8,760 or 8,784 values, or if all hours are missing.
    """
    hourly = np.asarray(hourly_dry_bulb, dtype=float)
    if hourly.shape not in ((DAYS_IN_YEAR * HOURS_IN_DAY,), ((DAYS_IN_YEAR + 1) * HOURS_IN_DAY,)):
        raise ValueError(f"Expected one year of hourly values (8760, or 8784 in a leap year), got {hourly.size}.")
    by_day = np.where(hourly >= MISSING_DRY_BULB, np.nan, hourly).reshape(-1, HOURS_IN_DAY)
    given_hours = np.sum(~np.isnan(by_day), axis=1)
    daily = np.full(by_day.shape[0], np.nan)
    daily[given_hours > 0] = np.nanmean(by_day[given_hours > 0], axis=1)
    if daily.size == DAYS_IN_YEAR + 1:
        daily = np.delete(daily, LEAP_DAY_INDEX)
    if np.isnan(daily).all():
        raise ValueError("The weather file gives no dry-bulb temperature.")
    missing_days = np.isnan(daily)
    if missing_days.any():
        days = np.arange(DAYS_IN_YEAR)
        daily[missing_days] = np.interp(days[missing_days], days[~missing_days], daily[~missing_days], period=DAYS_IN_YEAR)
    return daily


def _running_mean_around_the_year(daily: np.ndarray, window_days: int) -> np.ndarray:
    """Return the mean of the days around each day, across the new year.

    Parameters
    ----------
    daily : 1-D array
        One value per day of the year.
    window_days : int
        Number of days, with the day itself in the middle. An even number is
        raised by 1.
    """
    half = window_days // 2
    wrapped = np.take(daily, np.arange(-half, daily.size + half), mode="wrap")
    return np.convolve(wrapped, np.full(2 * half + 1, 1.0 / (2 * half + 1)), mode="valid")


def cold_day_span(daily_mean: Sequence[float], base_temperature: float,
                  smoothing_days: int = SMOOTHING_WINDOW_DAYS) -> tuple[int, int] | None:
    """Return the first and last day of the longest run of cold days.

    Parameters
    ----------
    daily_mean : (365,) sequence of float
        Mean temperature of each day in °C.
    base_temperature : float
        Base temperature in °C.
    smoothing_days : int
        Number of days in the running mean.

    Returns
    -------
    tuple of int, or None
        First and last day, from 0. The first is larger than the last if the run
        crosses the new year. If all days are cold, the result is (0, 364). None
        means that no day is cold.

    Raises
    ------
    ValueError
        If `daily_mean` does not have 365 values.

    Notes
    -----
    If two runs have the same length, the colder one is returned: the one with
    the larger sum of (base temperature - running mean) over its days.
    """
    daily = np.asarray(daily_mean, dtype=float)
    if daily.shape != (DAYS_IN_YEAR,):
        raise ValueError(f"Expected one value for each of the {DAYS_IN_YEAR} days of a non-leap year, got {daily.size}.")
    smoothed = _running_mean_around_the_year(daily, smoothing_days)
    cold = smoothed < base_temperature
    if not cold.any():
        return None
    if cold.all():
        return 0, DAYS_IN_YEAR - 1
    # The search starts at a day that is not cold. No run is then divided by the
    # new year.
    first_warm_day = int(np.argmin(cold))
    order = np.roll(np.arange(DAYS_IN_YEAR), -first_warm_day)
    # Length, sum of degrees below the base temperature, first and last day.
    best: tuple[int, float, int, int] | None = None
    run_start = None
    for position, day in enumerate(order):
        if cold[day] and run_start is None:
            run_start = position
        ends_here = run_start is not None and (position == DAYS_IN_YEAR - 1 or not cold[order[position + 1]])
        if ends_here:
            run_days = order[run_start:position + 1]
            candidate = (len(run_days), float(np.sum(base_temperature - smoothed[run_days])), int(run_days[0]), int(run_days[-1]))
            if best is None or candidate[:2] > best[:2]:
                best = candidate
            run_start = None
    return best[2], best[3]


def month_and_day(day_index: int) -> tuple[int, int]:
    """Return the calendar month and day for a day counted from 0.

    Parameters
    ----------
    day_index : int
        Day of a year of 365 days, from 0. Negative values are not checked.

    Raises
    ------
    ValueError
        If `day_index` is above 364.
    """
    for month_index, days in enumerate(DAYS_IN_MONTH):
        if day_index < days:
            return month_index + 1, day_index + 1
        day_index -= days
    raise ValueError("day_index must be between 0 and 364.")


def cold_period_from_weather_file(epw_path: str, base_temperature: float) -> ColdPeriod | None:
    """Return the cold period in a weather file, or None if no day is cold.

    Parameters
    ----------
    epw_path : str
        EnergyPlus weather file (EPW).
    base_temperature : float
        Base temperature in °C. For the benefit mode, use `balance_temperature`
        - `balance_offset`: below this temperature, that mode counts the sun of
        an hour as useful.

    Raises
    ------
    FileNotFoundError, IOError
        If the file is missing or cannot be read.
    ValueError
        If the file gives no temperature.
    """
    span = cold_day_span(daily_mean_temperatures(read_weather_file(epw_path).dry_bulb_temperature()), base_temperature)
    if span is None:
        return None
    (start_month, start_day), (end_month, end_day) = month_and_day(span[0]), month_and_day(span[1])
    return ColdPeriod(start_month, start_day, end_month, end_day)
