"""Read a config with several criteria, which are carved one after the other.

Such a YAML file has a list `criteria`. Each entry holds the settings of one
criterion. The settings at the top level are shared by all criteria.
`load_chain` combines the two into one complete config per criterion. The
Background of api_core/thresholding.py explains criterion and chain.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Union

from ..errors import ConfigError, ConfigFieldError
from ..run_context import criterion_context
from .load_config import (
    _resolve_path_fields, _wrap_value_error, build_config, parse_overrides, read_yaml_mapping, user_config,
)
from .mode_registry import mode_spec
from .pydantic_schemas import _MODE_SPECIFIC_FIELDS, UserConfig, expand_analysis_period
from .stage_settings import ThresholdingSettings

# Settings that only some modes read, but that all criteria share. The weather,
# the number of rays per sky patch and the standing person are the same for all
# of them. A criterion does not get those that its mode does not read, because
# the schema would warn about them.
SHARED_MODE_SETTINGS = frozenset({"epw_path", "rays_per_patch", "person_height_m", "standing_max_slope_deg"})

# Settings that belong to one criterion. All others belong to the top level. The
# kept volume is a setting of thresholding, but all criteria share it.
CRITERION_KEYS = frozenset(
    {"name", "id", "mode", "test_surface_path"}
    | (set(ThresholdingSettings.model_fields) - {"kept_volume_path"})
    | (_MODE_SPECIFIC_FIELDS - SHARED_MODE_SETTINGS)
    | {"edge_taper"}
)

_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,40}")

# Names that Windows does not allow for a folder, in upper or lower case. The id
# of a criterion is the name of a folder.
_RESERVED_FOLDER_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{n}" for n in range(1, 10)}
    | {f"LPT{n}" for n in range(1, 10)}
)


@dataclass(frozen=True)
class Criterion:
    """One criterion of a chain.

    Attributes
    ----------
    id : str
        Name of its folder in the results.
    name : str
        Name shown to users.
    config : user_config
        Its own settings together with the shared ones.
    """
    id: str
    name: str
    config: user_config


@dataclass(frozen=True)
class ChainConfig:
    """Criteria of a chain, in the order in which they are carved.

    Attributes
    ----------
    criteria : tuple of Criterion
    shared : user_config
        Config of the last criterion. Exporting and massing read their settings
        from it. These are shared, so they are the same in every criterion.
    """
    criteria: tuple[Criterion, ...]
    shared: user_config


def is_chain_file(path: str) -> bool:
    """Return whether a YAML file has the key `criteria`.

    The value of the key is not checked. The result is False if the file is
    missing, is not valid YAML or is not in UTF-8. Loading it then gives the
    error.
    """
    try:
        return "criteria" in read_yaml_mapping(path)
    except (FileNotFoundError, ConfigError):
        return False


def _fail(message: str, field: Optional[str] = None) -> ConfigError:
    return ConfigError(message, [ConfigFieldError(field, message)])


def _checked_criteria(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, list) or not raw:
        raise _fail("criteria must be a non-empty list of mappings, one per criterion", "criteria")
    for position, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise _fail(f"criteria: criterion {position} must be a mapping of settings, got {type(item).__name__}", "criteria")
    return [dict(item) for item in raw]


def _criterion_id(position: int, item: Mapping[str, Any]) -> str:
    given = item.get("id")
    value = str(position) if given is None else str(given)
    if not _ID_PATTERN.fullmatch(value):
        raise _fail(f"criterion {position}: id {value!r} must be 1 to 40 letters, digits, '_' or '-' "
                    "(it names the criterion's output folder)", "id")
    if value.upper() in _RESERVED_FOLDER_NAMES:
        raise _fail(f"criterion {position}: id {value!r} is a name Windows reserves for devices, so it cannot "
                    "name the criterion's output folder; choose another id", "id")
    return value


def _criterion_name(item: Mapping[str, Any]) -> str:
    given = item.get("name")
    return str(given) if given is not None else str(item.get("mode") or "time-based")


def load_chain(
    path: str,
    overrides: Optional[Union[List[str], Mapping[str, Any]]] = None,
) -> ChainConfig:
    """Read a config with several criteria from a YAML file and check it.

    Parameters
    ----------
    path : str
        YAML file with a list `criteria`. Relative paths in it start at its
        folder.
    overrides : list of str or Mapping, optional
        Shared settings that replace those of the file (see `parse_overrides`).
        A setting that belongs to one criterion is refused here. Relative paths
        stay as they are, and so start at the working directory.

    Returns
    -------
    ChainConfig
        A criterion without `id` gets its position in the list, from 1. Without
        `name` it gets the name of its mode.

    Raises
    ------
    FileNotFoundError
        If there is no such file.
    ConfigError
        If the file is not valid YAML or has no criteria. If a shared setting is
        inside a criterion, or a setting of a criterion is at the top level. If
        an id is used twice or cannot name a folder. If the settings of a
        criterion are not valid.
    """
    raw = read_yaml_mapping(path)
    if "criteria" not in raw:
        raise _fail(f"{path} has no criteria: list; load it with load_config()", "criteria")
    criteria = _checked_criteria(raw["criteria"])
    top = {key: value for key, value in raw.items() if key != "criteria"}
    base_folder = Path(path).resolve().parent
    try:
        top = dict(expand_analysis_period(top))
    except ValueError as exc:
        raise _wrap_value_error(exc) from exc
    _resolve_path_fields(top, base_folder)
    if overrides:
        top.update(parse_overrides(overrides))
    for position, item in enumerate(criteria, start=1):
        try:
            criteria[position - 1] = dict(expand_analysis_period(item))
        except ValueError as exc:
            raise _fail(f"criterion {position}: {exc}", "analysis_period") from exc
        _resolve_path_fields(criteria[position - 1], base_folder)

    misplaced = sorted(set(top) & CRITERION_KEYS)
    if misplaced:
        raise _fail(f"{', '.join(misplaced)}: a criterion setting; with criteria: present, set it inside a criterion, "
                    f"not at the top level", misplaced[0])

    ids = [_criterion_id(position, item) for position, item in enumerate(criteria, start=1)]
    # Ids that differ only in case count as the same, because they name folders
    # and Windows and macOS ignore case in these names.
    first_use: Dict[str, int] = {}
    for position, value in enumerate(ids, start=1):
        earlier = first_use.setdefault(value.casefold(), position)
        if earlier != position:
            raise _fail(f"criterion {position}: id {value!r} is the same as the id {ids[earlier - 1]!r} of criterion "
                        f"{earlier}, ignoring case (the id names the criterion's output folder)", "id")

    built = []
    for item, criterion_id in zip(criteria, ids):
        label = f"criterion {criterion_id} ({_criterion_name(item)}): "
        shared_inside = sorted(key for key in item if key in UserConfig.model_fields and key not in CRITERION_KEYS)
        if shared_inside:
            raise _fail(f"{label}{', '.join(shared_inside)}: shared by every criterion; set it once at the top level",
                        shared_inside[0])
        settings = {**top, **{key: value for key, value in item.items() if key not in ("name", "id")}}
        spec = mode_spec(settings.get("mode") or "time-based")
        if spec is not None:
            for key in SHARED_MODE_SETTINGS - spec.extra_params:
                settings.pop(key, None)
        try:
            with criterion_context(criterion_id):
                config = build_config(settings)
        except ConfigError as exc:
            raise ConfigError(f"{label}{exc}", exc.errors) from exc
        built.append(Criterion(criterion_id, _criterion_name(item), config))
    return ChainConfig(tuple(built), built[-1].config)
