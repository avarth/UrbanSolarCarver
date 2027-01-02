"""Read a YAML config, apply overrides and check the result.

A config is the file with the settings of a run. An override replaces one of
them, such as `voxel_size=0.5` on the command line. The checks are in the class
`UserConfig` of pydantic_schemas.py. The code here calls it `user_config`, and
the comments call it the schema.
"""

import json
import math
import os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Union

import yaml
from pydantic import ValidationError

from ..errors import ConfigError, ConfigFieldError
from ..errors import UrbanSolarCarverWarning  # noqa: F401 (re-exported)
from .mode_registry import mode_spec
from .pydantic_schemas import UserConfig as user_config
from .pydantic_schemas import config_field_errors, expand_analysis_period

# Settings that hold the path of a file or folder. In a YAML file, a relative
# path starts at the folder of this file. The file then means the same whatever
# the working directory is.
PATH_FIELDS = ("max_volume_path", "test_surface_path", "context_path", "terrain_path", "epw_path", "out_dir",
               "simulated_weights_path", "kept_volume_path")


def parse_override_value(raw: str) -> Any:
    """Convert the text of an override into a Python value.

    The first of these that fits is used: true or false, null or none (upper or
    lower case), a JSON list or object, a whole number, a decimal number. All
    other text stays a str.

    Examples
    --------
    >>> parse_override_value("true")
    True
    >>> parse_override_value("3.5")
    3.5
    >>> parse_override_value("foofoo")
    'foofoo'
    """
    lowered = raw.lower()
    if lowered in {"true", "false"}:
        return lowered == "true"
    if lowered in {"null", "none"}:
        return None
    stripped = raw.strip()
    if (stripped.startswith("[") and stripped.endswith("]")) or (
            stripped.startswith("{") and stripped.endswith("}")):
        try:
            return json.loads(stripped)
        except ValueError:
            pass
    try:
        return int(raw)
    except ValueError:
        pass
    try:
        value = float(raw)
        if math.isfinite(value):
            return value
    except ValueError:
        pass
    return raw


def _wrap_value_error(exc: ValueError) -> ConfigError:
    return ConfigError(str(exc), [ConfigFieldError(None, str(exc))])


def parse_overrides(overrides: Union[List[str], Mapping[str, Any]]) -> Dict[str, Any]:
    """Return overrides as a dict of settings.

    Parameters
    ----------
    overrides : list of str or Mapping
        Texts of the form `key=value` (see `parse_override_value`), or settings
        by name.

    Returns
    -------
    dict
        The settings. An `analysis_period` is replaced by its six single
        settings, so that each of them can replace one of the config.

    Raises
    ------
    ConfigError
        If a text has no `=` or if the `analysis_period` is not valid.
    """
    try:
        if isinstance(overrides, Mapping):
            return dict(expand_analysis_period(dict(overrides)))
        parsed = {}
        for item in overrides:
            if "=" not in item:
                raise ValueError(f"Invalid override '{item}', expecting key=value")
            key, val = item.split("=", 1)
            parsed[key.strip()] = parse_override_value(val.strip())
        return dict(expand_analysis_period(parsed))
    except ValueError as exc:
        raise _wrap_value_error(exc) from exc


def _resolve_path_fields(data: Dict[str, Any], base_folder: Path) -> None:
    """Make the relative paths in the settings `data` absolute.

    They start at `base_folder`. `data` itself is changed. Its view targets are
    replaced by changed copies, so that the originals of the caller stay as they
    are.
    """
    for key in PATH_FIELDS:
        value = data.get(key)
        if isinstance(value, str) and value and not os.path.isabs(value):
            data[key] = str(base_folder / value)
    targets = data.get("view_targets")
    if isinstance(targets, list):
        data["view_targets"] = [_with_resolved_path(target, base_folder) for target in targets]


def _with_resolved_path(target: Any, base_folder: Path) -> Any:
    """Return a view target with an absolute path.

    A target that is not a dict is returned as it is, because the schema reports
    it later.
    """
    if not isinstance(target, dict):
        return target
    path = target.get("path")
    if isinstance(path, str) and path and not os.path.isabs(path):
        return {**target, "path": str(base_folder / path)}
    return target


def build_config(
    values: Mapping[str, Any],
    base_folder: Optional[Union[Path, str]] = None,
) -> user_config:
    """Check settings and return them as a config.

    Parameters
    ----------
    values : Mapping
        Settings by name. The text "null" does not mean None, unlike in
        `parse_override_value`. An `analysis_period` is replaced by its six
        single settings.
    base_folder : Path or str, optional
        Folder at which relative paths start. By default paths stay as they are.

    Returns
    -------
    user_config

    Raises
    ------
    ConfigError
        If a value is not valid. Its `errors` has one entry for each value that
        is not valid on its own. If there is none, the whole config is checked,
        and `errors` has one entry for the first check that fails. The `field`
        of this entry is None. A removed setting or a wrong `analysis_period` is
        found before all other checks and is then the only entry, also without a
        `field`.
    """
    try:
        data = dict(expand_analysis_period(dict(values)))
    except ValueError as exc:
        raise _wrap_value_error(exc) from exc
    if base_folder is not None:
        _resolve_path_fields(data, Path(base_folder))
    try:
        return user_config(**data)
    except ValidationError as exc:
        field_errors = config_field_errors(exc)
        lines = [f"{error.field}: {error.message}" if error.field else error.message for error in field_errors]
        raise ConfigError(
            "Configuration validation error:\n  " + "\n  ".join(lines), field_errors
        ) from exc


def build_config_from_mode_starting_values(
    values: Mapping[str, Any],
    base_folder: Optional[Union[Path, str]] = None,
) -> user_config:
    """Fill missing settings with the starting values of the mode.

    Each mode has starting values in mode_registry.py for a new config. All
    other missing settings take the default of the schema. The result is checked
    as in `build_config`. If only some of the six settings of the analysis
    period are given, the others still come from the mode.

    Parameters
    ----------
    values : Mapping
        Settings by name, with `mode`.
    base_folder : Path or str, optional
        See `build_config`.

    Returns
    -------
    user_config

    Raises
    ------
    ConfigError
        If `mode` is missing, or for the reasons given in `build_config`.
    """
    given = parse_overrides(values)
    if given.get("mode") is None:
        message = "mode: required to choose the starting values"
        raise ConfigError(message, [ConfigFieldError("mode", "required to choose the starting values")])
    spec = mode_spec(given["mode"])
    if spec is None:
        return build_config(given, base_folder)  # the schema reports the unknown mode
    return build_config({**spec.starting_values, **given}, base_folder)


def read_yaml_mapping(path: str) -> Dict[str, Any]:
    """Return the settings in a YAML file as a dict, empty for an empty file.

    Raises
    ------
    FileNotFoundError
        If there is no such file.
    ConfigError
        If the file is not in UTF-8, is not valid YAML or does not hold settings
        by name.
    """
    if not os.path.isfile(path):
        raise FileNotFoundError(
            f"Configuration file not found at {path!r}. "
            "Please check the file path and try again."
        )
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f)
    except UnicodeDecodeError as exc:
        message = f"{path!r} is not a text file in UTF-8 ({exc.reason}). Save it with the encoding UTF-8."
        raise ConfigError(message, [ConfigFieldError(None, message)]) from exc
    except yaml.YAMLError as exc:
        message = f"Malformed YAML in {path!r}: {exc}"
        raise ConfigError(message, [ConfigFieldError(None, message)]) from exc
    if raw is None:
        raw = {}
    elif not isinstance(raw, dict):
        message = f"Expected a YAML mapping at the top level, got {type(raw).__name__}"
        raise ConfigError(message, [ConfigFieldError(None, message)])
    return raw


def load_config(
    path: str,
    overrides: Optional[Union[List[str], Mapping[str, Any]]] = None,
) -> user_config:
    """Read a config with one criterion from a YAML file and check it.

    Parameters
    ----------
    path : str
        YAML file. Relative paths in it start at its folder.
    overrides : list of str or Mapping, optional
        Settings that replace those of the file (see `parse_overrides`).
        Relative paths in them stay as they are, and so start at the working
        directory.

    Returns
    -------
    user_config

    Raises
    ------
    FileNotFoundError
        If there is no such file.
    ConfigError
        If the file is not valid YAML, if it has several criteria (see
        `load_chain`), or if an override or a value is not valid.
    """
    raw = read_yaml_mapping(path)
    if "criteria" in raw:
        message = f"{path} lists criteria; load it with load_chain() or run it with `usc run`"
        raise ConfigError(message, [ConfigFieldError("criteria", message)])
    try:
        # The period of the file is split into single settings before the
        # overrides are applied. An override such as `start_hour` can then
        # replace one of them.
        data = dict(expand_analysis_period(raw))
        _resolve_path_fields(data, Path(path).resolve().parent)
    except ValueError as exc:
        raise _wrap_value_error(exc) from exc
    if overrides:
        data.update(parse_overrides(overrides))
    return build_config(data)
