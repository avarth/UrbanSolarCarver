"""Read EPW weather files and keep them in memory for later calls.

One run uses the same weather file several times, for example for the sun, the
sky and the temperatures. Ladybug needs about 0.2 s to read it. Therefore
`read_weather_file` keeps the last files that were used. It reads a file again
if the file has changed.

The objects of Ladybug can be modified. If a caller modified a shared one, all
later callers would get wrong data. `ParsedWeatherFile` therefore gives each
caller a copy.
"""

import os
from functools import lru_cache

import numpy as np

# Number of weather files that are kept. Each takes about 7 MB.
CACHED_WEATHER_FILE_COUNT = 8


class ParsedWeatherFile:
    """Weather file that has been read. Its methods return copies.

    Attributes
    ----------
    path : str
        Absolute path of the file.
    """

    __slots__ = ("path", "_epw")

    def __init__(self, path: str, epw) -> None:
        self.path = path
        self._epw = epw

    @property
    def location(self):
        """Return the location in the file as a Ladybug `Location`."""
        return self._epw.location.duplicate()

    def dry_bulb_temperature(self) -> np.ndarray:
        """Return the air temperature of each hour of the year in °C.

        It is the dry-bulb temperature, a float64 array with 8760 values, or
        8784 if the file is for a leap year.
        """
        return np.array(self._epw.dry_bulb_temperature.values, dtype=np.float64)

    def solar_irradiance_wea(self, location=None):
        """Return the solar radiation of each hour as a Ladybug `Wea`.

        It holds the direct normal and the diffuse horizontal irradiance in
        W/m². The result is the same as that of `Wea.from_epw_file`, except that
        the metadata are shorter.

        Parameters
        ----------
        location : ladybug.location.Location, optional
            Location to write into the result. By default it is that of the
            file. The irradiance does not change with it.
        """
        from ladybug.wea import Wea
        return Wea.from_annual_values(
            location.duplicate() if location is not None else self._epw.location.duplicate(),
            self._epw.direct_normal_radiation.values,
            self._epw.diffuse_horizontal_radiation.values,
            timestep=1,
            is_leap_year=self._epw.is_leap_year,
        )


@lru_cache(maxsize=CACHED_WEATHER_FILE_COUNT)
def _parse_weather_file(absolute_path: str, modification_time_ns: int, size_bytes: int) -> ParsedWeatherFile:
    """Read a weather file.

    `lru_cache` keeps the result and returns it for the same parameters without
    a new reading. The time of the last change and the size are parameters only
    for this purpose: if one of them differs, the file is read again.
    """
    from ladybug.epw import EPW
    try:
        epw = EPW(absolute_path)
        # Ladybug reads the data only when a value is first used. This line uses
        # one, so that a damaged file gives its error here. Two calls at the
        # same time can then not both start the reading later.
        epw.dry_bulb_temperature
    except Exception as error:
        raise IOError(f"Cannot read the EPW weather file '{absolute_path}': {error}") from error
    return ParsedWeatherFile(absolute_path, epw)


def read_weather_file(epw_path) -> ParsedWeatherFile:
    """Return the content of an EPW weather file.

    The file is read again if its size or the time of its last change is
    different, or if `CACHED_WEATHER_FILE_COUNT` other files were used since.

    Parameters
    ----------
    epw_path : str or Path
        Relative and absolute paths to the same file count as the same.

    Returns
    -------
    ParsedWeatherFile

    Raises
    ------
    ValueError
        If the path is empty, or not a str or Path.
    FileNotFoundError
        If there is no such file.
    OSError
        If Ladybug cannot read the file.
    """
    if not isinstance(epw_path, (str, os.PathLike)) or not str(epw_path):
        raise ValueError(f"read_weather_file: invalid path: {epw_path!r}")
    absolute_path = os.path.normpath(os.path.abspath(epw_path))
    if not os.path.isfile(absolute_path):
        raise FileNotFoundError(f"read_weather_file: file not found: {epw_path}")
    file_status = os.stat(absolute_path)
    return _parse_weather_file(absolute_path, file_status.st_mtime_ns, file_status.st_size)
