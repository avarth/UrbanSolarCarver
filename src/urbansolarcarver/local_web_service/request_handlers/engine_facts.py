"""Requests for what the engine offers: its settings, modes and state."""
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
    """The settings that only other modes read. The standing person is not among them: view studies read it whatever the mode."""
    read_by_some_modes = {setting for spec in MODES.values() for setting in spec.extra_params}
    return sorted(read_by_some_modes - mode.extra_params - set(PERSON_SETTING_KEYS))


def build_router(warm_up: GpuWarmUp) -> APIRouter:
    """Return the routes of this file."""
    router = APIRouter()

    @router.get("/health")
    def health() -> HealthReply:
        return HealthReply(version=__version__, warm_up=warm_up.state())

    @router.get("/schema")
    def schema() -> dict:
        return UserConfig.model_json_schema()

    @router.get("/modes")
    def modes() -> list[ModeInfo]:
        return [ModeInfo(name=mode.name, description=mode.description, needs_epw=mode.needs_epw, needs_period=mode.needs_period,
                         sun_position_only=mode.sun_position_only, experimental=mode.experimental, score_kind=mode.score_kind,
                         weight_unit=mode.weight_unit, score_unit=mode.score_unit, starting_values=dict(mode.starting_values),
                         ignored_settings=_settings_ignored_in(mode))
                for mode in MODES.values()]

    @router.get("/criterion-keys")
    def criterion_keys() -> list[str]:
        """The names of the settings that belong to a criterion; every other setting is shared by the criteria."""
        return sorted(CRITERION_SETTINGS)

    return router
