"""Directions of the sun, and the hours of an analysis period.

Ladybug computes the position of the sun from the location and the time.

Conventions
-----------
A sun vector is a unit vector that points from the model towards the sun. Its
coordinates are those of the model: +Z is up, and north lies `north_deg` degrees
clockwise from +Y.

Background
----------
Standard time
    The clock time of a time zone without daylight saving. The hours of a
    weather file are in standard time.
Daylight saving time
    Standard time plus one hour.
True solar time
    Time counted from the position of the sun: it is 12:00 when the sun crosses
    the meridian of the place, on every date.
"""

from functools import lru_cache
from typing import Sequence
import torch
from ladybug.analysisperiod import AnalysisPeriod
from ladybug.dt import DateTime
from ladybug.sunpath import Sunpath

from ..settings.site_location import SiteLocation, ladybug_location
from ..settings.stage_settings import PreprocessingSettings

TIME_BASES = ("standard", "daylight_saving", "solar")
MINUTES_PER_YEAR = 525600

@lru_cache(maxsize=None)
def _initialize_sunpath(
    latitude: float, longitude: float, time_zone: float, north_angle: float = 0.0
) -> Sunpath:
    """Return the Ladybug sun path of a location.

    Each sun path is made once and then kept in memory.

    Parameters
    ----------
    latitude, longitude : float
        Location in degrees.
    time_zone : float
        Offset from UTC in hours.
    north_angle : float
        Direction of north in degrees, counterclockwise from +Y as in Ladybug.
        The setting `north_deg` is clockwise, so the caller changes its sign.

    Returns
    -------
    ladybug.sunpath.Sunpath

    Raises
    ------
    RuntimeError
        If Ladybug refuses the location.
    """
    try:
        sunpath_object = Sunpath(latitude, longitude, time_zone, north_angle=north_angle)
    except Exception as err:
        raise RuntimeError(f"_initialize_sunpath: failed to init Sunpath: {err}") from err
    return sunpath_object

def get_sun_vectors(
    epw_file: str | None,
    date_list: Sequence[DateTime],
    min_altitude: float = 5.0,
    device: torch.device = torch.device('cpu'),
    north_deg: float = 0.0,
    time_basis: str = "standard",
    site: SiteLocation | None = None,
) -> torch.Tensor:
    """Return the unit vectors towards the sun at the given times.

    Parameters
    ----------
    epw_file : str or None
        Weather file, from which only the location is read. Can be None if
        `site` is given.
    date_list : sequence of ladybug DateTime
        Dates and times of day, on the clock that `time_basis` names.
    min_altitude : float
        Altitude of the sun in degrees. Times at which the sun is at this
        altitude or lower, or below the horizon, are left out.
    device : torch.device
        Device of the returned tensor.
    north_deg : float
        Direction of north in degrees, clockwise from +Y.
    time_basis : {'standard', 'daylight_saving', 'solar'}
        Meaning of the times (see Background). Daylight saving time applies to
        every date, in winter too.
    site : SiteLocation, optional
        Location to use in place of that of the weather file.

    Returns
    -------
    (N, 3) float32 torch.Tensor
        One vector for each time that is kept. The times that are left out are
        not reported. The tensor is empty if no time is kept.

    Raises
    ------
    ValueError
        If there is neither a site nor a weather file, if `date_list` is empty
        or holds something else than DateTime, if `min_altitude` is not a finite
        number, or if `time_basis` is unknown.
    FileNotFoundError, IOError
        If the weather file cannot be read, or if it is missing and there is no
        `site`.
    RuntimeError
        If Ladybug cannot compute the position of the sun.
    """
    location_info = ladybug_location(site, epw_file)

    if not hasattr(date_list, '__iter__'):
        raise ValueError("get_sun_vectors: date_list must be iterable")
    date_list = list(date_list)
    if not date_list:
        raise ValueError("get_sun_vectors: date_list must not be empty")
    for date_time in date_list:
        if not isinstance(date_time, DateTime):
            raise ValueError(
                "get_sun_vectors: each element must be a Ladybug DateTime"
            )

    if not isinstance(min_altitude, (int, float)):
        raise ValueError(
            f"get_sun_vectors: min_altitude must be a number, got {type(min_altitude).__name__}"
        )
    import math as _math
    if _math.isnan(min_altitude) or _math.isinf(min_altitude):
        raise ValueError(
            f"get_sun_vectors: min_altitude must be finite, got {min_altitude}"
        )

    if time_basis not in TIME_BASES:
        raise ValueError(
            f"get_sun_vectors: time_basis must be one of {TIME_BASES}, got {time_basis!r}"
        )
    is_solar_time = time_basis == "solar"
    if time_basis == "daylight_saving":
        # 13:00 daylight saving time is 12:00 standard time.
        date_list = [_one_hour_earlier(date_time) for date_time in date_list]

    sunpath_calculator = _initialize_sunpath(
        location_info.latitude,
        location_info.longitude,
        location_info.time_zone,
        north_angle=-float(north_deg),
    )

    sun_vectors = []
    for date_time in date_list:
        try:
            sun_data = sunpath_calculator.calculate_sun_from_date_time(
                date_time,
                is_solar_time=is_solar_time,
            )
        except Exception as err:
            raise RuntimeError(
                f"get_sun_vectors: error computing sun for {date_time}: {err}"
            ) from err

        # Near the horizon, the light crosses a long path through the
        # atmosphere. Little direct irradiance is left.
        if sun_data.is_during_day and sun_data.altitude > min_altitude:
            # The `sun_vector` of Ladybug points from the sun to the ground.
            inverted_vector = sun_data.sun_vector_reversed
            if inverted_vector is not None:
                sun_vectors.append(
                    (inverted_vector.x, inverted_vector.y, inverted_vector.z)
                )

    result_array = (
        torch.tensor(
            sun_vectors, dtype=torch.float32, device=device
        ) if sun_vectors else torch.empty(
            (0, 3), dtype=torch.float32, device=device
        )
    )
    return result_array


def _one_hour_earlier(date_time: DateTime) -> DateTime:
    """Return the DateTime one hour earlier.

    The first hour of 1 January gives the last hour of 31 December.
    """
    year_minutes = MINUTES_PER_YEAR + (1440 if date_time.leap_year else 0)
    return DateTime.from_moy((date_time.moy - 60) % year_minutes, date_time.leap_year)


def sample_period(settings: PreprocessingSettings, steps_per_hour: int = 1):
    """Return the times and the hours of the year of an analysis period.

    The period is a range of dates with a range of hours that is the same on
    every day, such as 9:00 to 17:00 from 1 October to 31 March. It can run over
    the new year.

    If the first hour is later than the last, the hours run over midnight, such
    as 22:00 to 2:00. The first and last date must then be different. With one
    date for both, the period covers the whole year.

    Parameters
    ----------
    settings : PreprocessingSettings
        Gives the first and last month, day and hour. All are included.
    steps_per_hour : int
        Number of times per hour, at equal steps. Must be a divisor of 60. The
        last hour gives only its first time, so 9 to 17 ends at 17:00. A period
        with the hours 0 to 23 continues to the end of its last day.

    Returns
    -------
    datetimes : sequence of ladybug DateTime
        Times at which the position of the sun is computed.
    hoys : sequence of int
        Hours of the year, where 0 is 1 January 00:00. Always one per hour,
        because they select records of the weather file, which are hourly.
    """
    def _ap(timestep):
        return AnalysisPeriod(
            st_month=settings.start_month, st_day=settings.start_day, st_hour=settings.start_hour,
            end_month=settings.end_month,   end_day=settings.end_day,   end_hour=settings.end_hour,
            timestep=timestep,
        )
    hourly = _ap(1)
    if steps_per_hour == 1:
        return hourly.datetimes, hourly.hoys_int
    return _ap(steps_per_hour).datetimes, hourly.hoys_int
