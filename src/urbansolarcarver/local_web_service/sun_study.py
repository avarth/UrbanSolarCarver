"""Paths and positions of the sun at the site, for the workspace Simulate.

Ladybug calculates the position of the sun from the location and the time, as
for the carving (see sun.py, which also explains standard time, daylight saving
time and true solar time). The results are unit vectors that point to the sun in
the axes of the model.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import NamedTuple, Optional

from ..settings.site_location import SiteLocation, ladybug_location
from .api_models import SunChart, SunChartDay, SunHourLine, SunPosition, SunPositions
from .project_names import ProjectError

# March equinox, June solstice and December solstice. The September equinox is
# left out, because its path is nearly the same as that in March.
KEY_DATES = ((3, 21), (6, 21), (12, 21))
DAY_PATH_STEP_MINUTES = 5
HOUR_LINE_STEP_DAYS = 7
# If a range has more times than this, only every n-th day is used. Times at
# night count too. There can still be more positions, because the number of days
# is rounded up and the times of a day are never reduced.
MAX_POSITIONS = 240
DAYS_OF_MONTH = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
MINUTES_PER_DAY = 24 * 60
NO_LOCATION_MESSAGE = "The project has no location: set it in Inputs or add a weather file to see the sun."


class SunSite(NamedTuple):
    """Location, direction of north and time basis for the sun.

    Attributes
    ----------
    epw_path : str or None
        Weather file. Its location is used if `site` is None.
    north_deg : float
        Direction of north in degrees, clockwise from the +Y axis of the model.
    time_basis : {'standard', 'daylight_saving', 'solar'}
        Clock on which the times are read. With "daylight_saving", it is one
        hour ahead of standard time on every date, in winter too.
    site : SiteLocation or None
        Location for which the sun is calculated. None means that of `epw_path`.
    """
    epw_path: Optional[str]
    north_deg: float
    time_basis: str = "standard"
    site: Optional[SiteLocation] = None


def days_of_year() -> list[tuple[int, int]]:
    """Return month and day of the 365 days of a year without 29 February."""
    return [(month, day) for month, days in enumerate(DAYS_OF_MONTH, start=1) for day in range(1, days + 1)]


def parse_date(text: str) -> tuple[int, int]:
    """Return month and day of a date such as "06-21".

    Raises
    ------
    ProjectError
        With status 422 if the text is not a date of this form, or for 29
        February.
    """
    try:
        month_text, day_text = text.split("-")
        month, day = int(month_text), int(day_text)
    except ValueError:
        raise ProjectError(f"'{text}' is not a date as MM-DD.", status_code=422) from None
    if not (1 <= month <= 12 and 1 <= day <= DAYS_OF_MONTH[month - 1]):
        raise ProjectError(f"'{text}' is not a day of the year (MM-DD, without 29 February).", status_code=422)
    return month, day


def _sunpath(site: SunSite):
    """Return the sun path of Ladybug for a site.

    Raises
    ------
    ProjectError
        With status 404 if there is neither a typed location nor a weather file.
        With 422 if the time basis does not exist.
    """
    from ..sun_and_sky.sun import TIME_BASES, _initialize_sunpath
    if site.time_basis not in TIME_BASES:
        raise ProjectError(f"The time basis must be one of {', '.join(TIME_BASES)}.", status_code=422)
    has_weather_file = site.epw_path is not None and Path(site.epw_path).is_file()
    if site.site is None and not has_weather_file:
        raise ProjectError(NO_LOCATION_MESSAGE, status_code=404)
    location = ladybug_location(site.site, site.epw_path if has_weather_file else None)
    return _initialize_sunpath(location.latitude, location.longitude, location.time_zone, north_angle=-float(site.north_deg))


def _sun(sunpath, month: int, day: int, minute: int, time_basis: str):
    """Return the sun of Ladybug at a minute of a day.

    The minute is read on the clock of `time_basis`, as in `get_sun_vectors`.
    """
    from ladybug.dt import DateTime
    from ..sun_and_sky.sun import _one_hour_earlier
    date_time = DateTime(month, day, minute // 60, minute % 60)
    if time_basis == "daylight_saving":
        date_time = _one_hour_earlier(date_time)
    return sunpath.calculate_sun_from_date_time(date_time, is_solar_time=time_basis == "solar")


def _vector(sun) -> list[float]:
    """Return the unit vector that points to the sun."""
    reversed_vector = sun.sun_vector_reversed
    return [reversed_vector.x, reversed_vector.y, reversed_vector.z]


def _runs_above_horizon(suns) -> list[list[list[float]]]:
    """Return the parts of a path that are above the horizon.

    Each part is a list of vectors. A part with only one position is left out,
    because it gives no line.
    """
    runs: list[list[list[float]]] = []
    previous_above = False
    for sun in suns:
        above = sun.altitude > 0
        if above:
            if not previous_above:
                runs.append([])
            runs[-1].append(_vector(sun))
        previous_above = above
    return [run for run in runs if len(run) > 1]


def _day(sunpath, month: int, day: int, time_basis: str) -> SunChartDay:
    """Return the path of the sun on one day."""
    suns = [_sun(sunpath, month, day, minute, time_basis) for minute in range(0, MINUTES_PER_DAY, DAY_PATH_STEP_MINUTES)]
    return SunChartDay(date=f"{month:02d}-{day:02d}", runs=_runs_above_horizon(suns))


def sun_chart(site: SunSite, month: int, day: int) -> SunChart:
    """Return the sun path of the year and of one day.

    For the year there are the paths on `KEY_DATES` and the analemmas. An
    analemma is the line through the positions of the sun at the same hour
    throughout the year.

    Raises
    ------
    ProjectError
        As in `_sunpath`.
    """
    sunpath = _sunpath(site)
    year = days_of_year()
    sampled_days = year[::HOUR_LINE_STEP_DAYS] + [year[0]]
    hour_lines = []
    for hour in range(24):
        runs = _runs_above_horizon([_sun(sunpath, month_of_year, day_of_month, hour * 60, site.time_basis)
                                    for month_of_year, day_of_month in sampled_days])
        if runs:
            hour_lines.append(SunHourLine(hour=hour, runs=runs))
    return SunChart(key_days=[_day(sunpath, *date, site.time_basis) for date in KEY_DATES], hour_lines=hour_lines,
                    day=_day(sunpath, month, day, site.time_basis))


def sun_positions(site: SunSite, first: tuple[int, int], last: tuple[int, int], start_minute: int, end_minute: int,
                  step_minutes: int) -> SunPositions:
    """Return the positions of the sun above the horizon in a range of time.

    Parameters
    ----------
    site : SunSite
    first, last : (int, int)
        Month and day. If `last` is before `first`, the range runs over the new
        year.
    start_minute, end_minute : int
        Minutes of the day, from 0 to 1440. They apply to each day of the range.
        1440 is the end of the day and gives no position itself. If the end is
        before the start, both ends of the same day are used: from midnight to
        the end, and from the start to midnight.
    step_minutes : int

    Returns
    -------
    SunPositions
        If the range has more than `MAX_POSITIONS` times, only every
        `day_step`-th day is used.

    Raises
    ------
    ProjectError
        With status 422 if a minute is outside the day or the step is less than
        1. See `_sunpath` for the other errors.
    """
    if not (0 <= start_minute <= MINUTES_PER_DAY and 0 <= end_minute <= MINUTES_PER_DAY):
        raise ProjectError("The times of the range must lie within the day (0 to 1440 minutes).", status_code=422)
    if step_minutes < 1:
        raise ProjectError("The time step must be at least one minute.", status_code=422)
    sunpath = _sunpath(site)
    year = days_of_year()
    first_index, last_index = year.index(first), year.index(last)
    days = year[first_index:last_index + 1] if first_index <= last_index else year[first_index:] + year[:last_index + 1]
    last_minute = min(end_minute, MINUTES_PER_DAY - 1)
    minutes = (list(range(start_minute, last_minute + 1, step_minutes)) if start_minute <= end_minute
               else list(range(start_minute, MINUTES_PER_DAY, step_minutes)) + list(range(0, last_minute + 1, step_minutes)))
    day_step = max(1, math.ceil(len(days) * len(minutes) / MAX_POSITIONS))
    sampled = days[::day_step]
    positions = []
    for month, day in sampled:
        for minute in minutes:
            sun = _sun(sunpath, month, day, minute, site.time_basis)
            if sun.altitude > 0:
                positions.append(SunPosition(date=f"{month:02d}-{day:02d}", minute=minute, vector=_vector(sun),
                                             altitude=round(sun.altitude, 2), azimuth=round(sun.azimuth, 2)))
    return SunPositions(positions=positions, days_sampled=len(sampled), day_step=day_step, step_minutes=step_minutes)
