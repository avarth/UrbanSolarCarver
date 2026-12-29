"""Exception and warning classes shared across the package.

Standard library only. Configuration, input and stage-chain errors also
derive from ``ValueError`` so callers that already catch ``ValueError`` keep
working.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping


class UrbanSolarCarverError(Exception):
    """Base class of every error raised on purpose by this package."""


@dataclass(frozen=True)
class ConfigFieldError:
    """One configuration problem: the field it concerns and what is wrong.

    ``field`` is ``None`` for checks that involve several fields at once;
    ``settings`` then names them. ``message`` is for people. A program that
    says the problem in its own words (the browser app) goes by ``code`` and
    ``values``, as with an issue; ``code`` is empty for a problem without one.
    """
    field: str | None
    message: str
    code: str = ""
    settings: tuple[str, ...] = ()
    values: Mapping[str, int | str] = field(default_factory=dict, hash=False)


class SettingsCheckError(ValueError):
    """Raised by a check of a config's settings; ``ConfigFieldError`` says what *settings*, *code* and *values* are.

    Whoever builds a config gets it as an entry of ``ConfigError.errors``.
    """

    def __init__(self, message: str, settings: tuple[str, ...] = (), code: str = "", **values: int | str):
        super().__init__(message)
        self.settings = settings
        self.code = code
        self.values = values


class ConfigError(UrbanSolarCarverError, ValueError):
    """The configuration is invalid; ``errors`` lists each problem."""

    def __init__(self, message: str, errors: list[ConfigFieldError] | None = None):
        super().__init__(message)
        self.errors: list[ConfigFieldError] = list(errors) if errors else []


class InputError(UrbanSolarCarverError, ValueError):
    """An input file or input data is missing, unreadable or unusable."""


class OutlinesNotFacesError(InputError):
    """A DXF file given as a mesh has polylines but no faces: outlines, which can be imported as sites."""


class StageChainError(UrbanSolarCarverError, ValueError):
    """A stage's upstream output is missing, stale or from a different run."""


class ViewRegionTooSmallError(UrbanSolarCarverError, ValueError):
    """A view region is smaller than one direction cell, so a run could not look at it. ``values`` names it, for a program that
    says the failure in its own words, as the values of an issue do."""

    def __init__(self, message: str, region: str):
        super().__init__(message)
        self.values: dict[str, str] = {"region": region}


class WarpBackendUnavailableError(UrbanSolarCarverError, RuntimeError):
    """NVIDIA Warp cannot run on the device, so rays cannot be traced; the
    message says why and how to repair the installation."""


class RunCancelled(UrbanSolarCarverError):
    """The run was cancelled through its run context."""


class UrbanSolarCarverWarning(UserWarning):
    """Non-fatal configuration warning."""
