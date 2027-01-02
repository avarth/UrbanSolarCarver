"""Answer requests on the modes, the settings and the state of the engine."""
from __future__ import annotations

from fastapi import APIRouter

from ... import __version__
from ...settings.mode_registry import MODES, ModeSpec
from ...settings.pydantic_schemas import UserConfig
from ..api_models import HealthReply, ModeInfo
from ..criteria import CRITERION_SETTINGS
from ..gpu_warm_up import GpuWarmUp
from ..studies import PERSON_SETTING_KEYS


def _settings_ignored_in(mode: ModeSpec) -> list[str]:
    """Return the settings that other modes read and this one does not.

    Two settings are left out: the height of a standing person and the steepest
    surface on which one can stand. The view studies in Simulate read them,
    whatever the modes of the criteria are.
    """
    read_by_some_modes = {setting for spec in MODES.values() for setting in spec.extra_params}
    return sorted(read_by_some_modes - mode.extra_params - set(PERSON_SETTING_KEYS))


def build_router(warm_up: GpuWarmUp) -> APIRouter:
    """Return the routes of this file."""
    router = APIRouter()

    @router.get("/health")
    def health() -> HealthReply:
        """Return the program version and the state of the compute device."""
        return HealthReply(version=__version__, warm_up=warm_up.state())

    @router.get("/schema")
    def schema() -> dict:
        """Return the JSON schema of all settings."""
        return UserConfig.model_json_schema()

    @router.get("/modes")
    def modes() -> list[ModeInfo]:
        """Return the description and the properties of each mode."""
        return [ModeInfo(name=mode.name, description=mode.description, needs_epw=mode.needs_epw, needs_period=mode.needs_period,
                         sun_position_only=mode.sun_position_only, experimental=mode.experimental, score_kind=mode.score_kind,
                         weight_unit=mode.weight_unit, score_unit=mode.score_unit, starting_values=dict(mode.starting_values),
                         ignored_settings=_settings_ignored_in(mode))
                for mode in MODES.values()]

    @router.get("/criterion-keys")
    def criterion_keys() -> list[str]:
        """Return the names of the settings that each criterion has for itself.

        All other settings are shared by the criteria. The list also has `id`,
        `name` and settings of older versions that the engine refuses.
        """
        return sorted(CRITERION_SETTINGS)

    return router
