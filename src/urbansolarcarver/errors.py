"""Errors and warnings of the package.

This module uses only the standard library. Importing it therefore does not load
torch. Several errors are also a `ValueError`, so code that catches `ValueError`
catches them too.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping


class UrbanSolarCarverError(Exception):
    """Base class of the errors whose message is meant for the user.

    The package also raises plain `ValueError`, `TypeError` or `RuntimeError`,
    for example for wrong arguments of a function.
    """


@dataclass(frozen=True)
class ConfigFieldError:
    """One fault in the settings.

    Attributes
    ----------
    field : str or None
        The setting. None if the fault was found in the file, in the form of an
        override or in a check of the whole config.
    message : str
        Explanation for people. It can be reworded freely.
    code : str
        Identifier of the kind of fault, for a program that words it itself.
        Empty if the fault has none.
    settings : tuple of str
        The settings that the check names, also if `field` is None. Can be
        empty.
    values : dict
        Numbers and names that the program needs for its own wording.
    """
    field: str | None
    message: str
    code: str = ""
    settings: tuple[str, ...] = ()
    values: Mapping[str, int | str] = field(default_factory=dict, hash=False)


class SettingsCheckError(ValueError):
    """Error that a check of the settings raises inside the package.

    Reading the settings turns it into a `ConfigFieldError` in
    `ConfigError.errors`. The parameters are explained there.
    """

    def __init__(self, message: str, settings: tuple[str, ...] = (), code: str = "", **values: int | str):
        super().__init__(message)
        self.settings = settings
        self.code = code
        self.values = values


class ConfigError(UrbanSolarCarverError, ValueError):
    """Error for settings that are not valid.

    Attributes
    ----------
    errors : list of ConfigFieldError
        The single faults. Can be empty.
    """

    def __init__(self, message: str, errors: list[ConfigFieldError] | None = None):
        super().__init__(message)
        self.errors: list[ConfigFieldError] = list(errors) if errors else []


class InputError(UrbanSolarCarverError, ValueError):
    """Error for an input file or data that is missing or cannot be used."""


class OutlinesNotFacesError(InputError):
    """Error for a DXF file that was given as a mesh but has only polylines.

    The polylines of the file can be imported as the outlines of sites.
    """


class StageChainError(UrbanSolarCarverError, ValueError):
    """Error for results of an earlier stage that cannot be used.

    Examples are results that are missing, damaged, from another run or made
    with another voxel size.
    """


class ViewRegionTooSmallError(UrbanSolarCarverError, ValueError):
    """Error for a view region that is too small to get a view cell.

    A view region is a range of directions that the user draws. It is divided
    into cells, and a cell belongs to it if the centre of the cell lies inside.
    A region without any cell would get no rays.

    Attributes
    ----------
    values : dict
        The name of the region under "region", for a program that words the
        error itself.
    """

    def __init__(self, message: str, region: str):
        super().__init__(message)
        self.values: dict[str, str] = {"region": region}


class WarpBackendUnavailableError(UrbanSolarCarverError, RuntimeError):
    """Error if Warp, which traces the rays, cannot run on the device.

    The message gives the reason and how to repair the installation.
    """


class RunCancelled(UrbanSolarCarverError):
    """Exception that ends a run after `RunContext.cancel` has been called."""


class UrbanSolarCarverWarning(UserWarning):
    """Warning about an issue of a run (see `report_issue`)."""
