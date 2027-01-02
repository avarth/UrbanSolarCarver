"""Studies of a project: their names, their settings and how they change.

A study is a simulation of one metric at test points. It can compare the empty
site with a building on it. A metric is a quantity measured at a test point,
such as the sun hours or the sky view factor (see `CHECK_METRICS` in
check_settings.py).
project.json has a list of the studies. They do not take part in the carving.

The functions here change a `ProjectJson` in memory. study_changes.py reads and
writes the file.

Background
----------
Sun or sky study
    Study with a metric of the group "sun" or "sky".
View study
    Study with a metric of the group "view". Its field `view_from` says from
    which surfaces it looks (see `StudyEntry`).
"""
from __future__ import annotations

from pathlib import Path
from types import MappingProxyType
from typing import Mapping, Sequence

from ..settings.check_settings import CHECK_METRICS, DEFAULT_CHECK_METRIC, SHOWN_VIEWPOINT_SETTINGS, CheckSettings, build_check_settings
from ..errors import ConfigError
from ..settings.mode_registry import MODES
from ..settings.pydantic_schemas import UserConfig
from .api_models import CriterionEntry, MetricInfo, ProjectJson, StudyEntry
from .criteria import MODE_LABELS, free_colour
from .project_names import ProjectError
from .view_features import is_views_criterion

SIMULATE_FOLDER = "simulate"
# The ids of criteria and studies can be the same. The file of a criterion
# therefore has another name, test_surfaces_<id>.ply.
JOINED_STUDY_SURFACES_PATH = "inputs/joined/study_surfaces_{id}.ply"
PERIOD_KEYS = ("start_month", "start_day", "start_hour", "end_month", "end_day", "end_hour")
# Settings of a carving mode that a study of a metric can have too, besides the
# period and the time basis. Sun hours also depend on the lowest sun altitude
# and the steps per hour. A study always uses the defaults of `CheckSettings`
# for these two.
METRIC_MODE_SETTING_KEYS: Mapping[str, tuple[str, ...]] = {
    "useful_solar_energy": ("balance_temperature", "balance_offset", "include_harm"),
    "cooling_sky": ("dew_point_celsius", "bliss_k"),
}
# Settings of a metric that is a sum over an analysis period.
PERIOD_SETTING_KEYS = (*PERIOD_KEYS, "time_basis")
SURFACES_FROM = "surfaces_from"
# Settings that say which surfaces get test points and which building stands on
# the site. `CheckSettings` explains them. A new study has none of them, except
# that a view study from the building has `geometry` and `sample_geometry`.
# Without these two, the maximum volume stands on the site and its faces get no
# test points. Without `sample_spacing`, the test points have the same distance
# as those of the carving.
GEOMETRY, SAMPLE_GEOMETRY, SAMPLE_SPACING = "geometry", "sample_geometry", "sample_spacing"
# Setting to use the sun of every n-th day only, for a quick result.
QUICK = "quick"
QUICK_METRICS = ("sun_hours",)
SAMPLING_SETTING_KEYS = (SURFACES_FROM, GEOMETRY, SAMPLE_GEOMETRY, SAMPLE_SPACING)
# `view_feature_ids` lists the distant features that a study looks at. The
# engine reads view regions in their place (see `regions_of_picks`).
VIEW_FEATURE_IDS, FEATURES_METRIC = "view_feature_ids", "view_features"
# Settings that choose which results of a view study are shown. A view study
# without `viewpoint` cannot run. A new one has none, unless it is made from a
# criterion.
VIEWPOINT, INCLUDE_UNSUITABLE = "viewpoint", "include_unsuitable"
# Settings of the project and not of a study, so that all view studies have the
# same person.
PERSON_SETTING_KEYS = ("person_height_m", "standing_max_slope_deg")
VIEW_SETTING_KEYS = (VIEWPOINT, INCLUDE_UNSUITABLE)
DEFAULT_VIEW_METRIC = "view_band"
GEOMETRY_NAMES = {"max_volume": "the maximum volume", "base_volume": "the base volume", "envelope": "the envelope", "massing": "the massing"}
STUDY_SETTING_KEYS = (*PERIOD_SETTING_KEYS, "balance_temperature", "balance_offset", "include_harm", "dew_point_celsius", "bliss_k",
                      *SAMPLING_SETTING_KEYS, QUICK, VIEW_FEATURE_IDS, *VIEW_SETTING_KEYS)
MONTH_ABBREVIATIONS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
# Stands for a value that is not given, where None means to remove it.
NOT_SENT = object()
# Used only to check settings. The file is not read.
_VALIDATION_WEATHER_FILE = "weather.epw"
_VALIDATION_REGION = {"name": "region", "outline": [[0.0, 0.0], [2.0, 0.0], [2.0, 2.0], [0.0, 2.0]]}


def study_folder(project_folder: Path, study_id: str) -> Path:
    """Return the folder with the results of a study."""
    return Path(project_folder) / SIMULATE_FOLDER / study_id


def joined_study_surfaces_path(study_id: str) -> str:
    """Return the path of the joined test surfaces of a study.

    It is relative to the project folder.
    """
    return JOINED_STUDY_SURFACES_PATH.format(id=study_id)


def checked_metric(metric: str) -> str:
    """Return a metric if it exists.

    Raises
    ------
    ProjectError
        With status 422 if there is no such metric.
    """
    if metric not in CHECK_METRICS:
        raise ProjectError(f"'{metric}' is not a metric: use one of {', '.join(CHECK_METRICS)}.", status_code=422)
    return metric


def checked_study_name(name: str) -> str:
    """Return a name without spaces at its ends.

    Raises
    ------
    ProjectError
        With status 422 if the name is empty.
    """
    if not name.strip():
        raise ProjectError("A study needs a name.", status_code=422)
    return name.strip()


def settings_keys_of(metric: str) -> tuple[str, ...]:
    """Return the names of the settings that a study of a metric can have."""
    spec = CHECK_METRICS[metric]
    return (*(PERIOD_SETTING_KEYS if spec.needs_period else ()), *METRIC_MODE_SETTING_KEYS.get(metric, ()), *SAMPLING_SETTING_KEYS,
            *((QUICK,) if metric in QUICK_METRICS else ()), *((VIEW_FEATURE_IDS,) if metric == FEATURES_METRIC else ()),
            *(VIEW_SETTING_KEYS if spec.group == "view" else ()))


def default_study_settings(metric: str, painted: Sequence[int] = ()) -> dict:
    """Return the settings of a new study.

    The analysis period is the starting period of the mode in `period_from_mode`
    of the metric. The other values are the defaults of `CheckSettings`.

    Parameters
    ----------
    metric : str
    painted : sequence of int
        Ids of the distant features that have squares. A study of distant
        features looks at all of them at first.
    """
    spec = CHECK_METRICS[metric]
    settings: dict = {}
    if spec.needs_period:
        starting = MODES[spec.period_from_mode].starting_values
        settings.update({key: starting[key] for key in PERIOD_KEYS})
        settings["time_basis"] = CheckSettings.model_fields["time_basis"].default
    for key in METRIC_MODE_SETTING_KEYS.get(metric, ()):
        settings[key] = CheckSettings.model_fields[key].default
    if metric == FEATURES_METRIC:
        settings[VIEW_FEATURE_IDS] = list(painted)
    return settings


def painted_features(project_json: ProjectJson) -> list[int]:
    """Return the ids of the distant features that have squares."""
    return [feature.id for feature in project_json.view_features if feature.squares]


def default_view_settings(view_from: str, envelope_built: bool) -> dict:
    """Return the settings of a new view study.

    Parameters
    ----------
    view_from : {'surfaces', 'building'}
        With "building", the study looks from the faces of the envelope, or of
        the maximum volume if there is no envelope yet.
    envelope_built : bool
    """
    if view_from == "surfaces":
        return default_study_settings(DEFAULT_VIEW_METRIC)
    return {**default_study_settings(DEFAULT_VIEW_METRIC), SAMPLE_GEOMETRY: True, GEOMETRY: "envelope" if envelope_built else "max_volume"}


def criterion_label_of(metric: str) -> str | None:
    """Return the name of the mode that has a metric as its default.

    An example is "Solar heating" for the metric "Useful solar gains". None if
    the two names are the same, or if the metric is the default of no mode or of
    more than one (see `DEFAULT_CHECK_METRIC`).
    """
    modes = [mode for mode, default in DEFAULT_CHECK_METRIC.items() if default == metric]
    if len(modes) != 1 or MODE_LABELS[modes[0]] == CHECK_METRICS[metric].label:
        return None
    return MODE_LABELS[modes[0]]


def metric_infos(has_weather_file: bool, has_site_location: bool, has_painted_features: bool = False) -> list[MetricInfo]:
    """Return all metrics, and which of them are available in the project.

    Only the three inputs below decide this. The maximum volume and the test
    surfaces are not checked here.

    Parameters
    ----------
    has_weather_file : bool
    has_site_location : bool
        Whether a location is typed or is in the weather file. It is enough for
        a metric that needs only the position of the sun.
    has_painted_features : bool
        Whether a distant feature has squares.
    """
    return [MetricInfo(name=spec.name, label=spec.label, unit=spec.unit, needs_epw=spec.needs_epw, sun_position_only=spec.sun_position_only,
                       available=(has_painted_features if spec.name == FEATURES_METRIC else
                                  not spec.needs_epw or has_weather_file or (spec.sun_position_only and has_site_location)),
                       default_settings=default_study_settings(spec.name), criterion_label=criterion_label_of(spec.name),
                       group=spec.group, ladybug_name=spec.ladybug_name)
            for spec in CHECK_METRICS.values()]


def _day_and_month(month: int, day: int) -> str:
    return f"{day} {MONTH_ABBREVIATIONS[month - 1]}"


def feature_names_of(project_json: ProjectJson) -> dict[int, str]:
    """Return the name of each distant feature by its id."""
    return {feature.id: feature.name for feature in project_json.view_features}


def default_study_name(metric: str, settings: Mapping, view_from: str | None = None, feature_names: Mapping[int, str] = MappingProxyType({})) -> str:
    """Return the name of a study that the user has not named.

    Examples are "Sun hours, 21 Dec", "Sun hours, 1 Sep to 31 May" and "Open
    view, 30° band, from the envelope". A study that looks at one or two distant
    features names them, as in "View of Sea, from test surfaces".

    Parameters
    ----------
    metric : str
    settings : mapping
    view_from : str or None
        As in `StudyEntry`.
    feature_names : mapping
        Result of `feature_names_of`.
    """
    spec = CHECK_METRICS[metric]
    if view_from is not None:
        seen_from = "test surfaces" if view_from == "surfaces" else GEOMETRY_NAMES.get(settings.get(GEOMETRY, "max_volume"), "the new building")
        names = [feature_names[number] for number in settings.get(VIEW_FEATURE_IDS) or () if number in feature_names] if metric == FEATURES_METRIC else []
        viewed = f"View of {' and '.join(names)}" if 1 <= len(names) <= 2 else spec.label
        return f"{viewed}, from {seen_from}"
    if not spec.needs_period or any(settings.get(key) is None for key in ("start_month", "start_day", "end_month", "end_day")):
        return spec.label
    start = _day_and_month(settings["start_month"], settings["start_day"])
    end = _day_and_month(settings["end_month"], settings["end_day"])
    return f"{spec.label}, {end if start == end else f'{start} to {end}'}"


def study_from_criterion(entry: CriterionEntry) -> tuple[str, dict, list[str], str | None]:
    """Return the metric, settings and surfaces of a study for a criterion.

    The study measures the quantity of the criterion, with these exceptions:

    - For an Angle rule, and for a Views criterion that looks at view targets,
      it measures the sky view factor.
    - For an energy-weighted criterion, it finds the useful hours by the balance
      temperature. A study does not read the weights of the typical building.

    Later changes of the criterion do not change the study.

    Parameters
    ----------
    entry : CriterionEntry

    Returns
    -------
    metric : str
        The metric of the mode in `DEFAULT_CHECK_METRIC`. For a Views criterion
        that looks at distant features, the metric is "view_features".
    settings : dict
        Those of the criterion that a study of this metric can have, and
        defaults for the others. The lowest sun altitude and the steps per hour
        of a Sun hours criterion are not taken over.
    files : list of str
        File names of the test surfaces of the criterion.
    view_from : str or None
        "surfaces" for a Views criterion that looks at distant features. None
        for all others, because their study is one of sun or sky.
    """
    if is_views_criterion(entry) and entry.view_look_at == "features":
        settings = {**default_study_settings(FEATURES_METRIC, entry.view_feature_ids),
                    VIEWPOINT: entry.settings.get(VIEWPOINT) or UserConfig.model_fields[VIEWPOINT].default}
        return FEATURES_METRIC, settings, list(entry.test_surface_files), "surfaces"
    metric = DEFAULT_CHECK_METRIC[entry.settings["mode"]]
    settings = default_study_settings(metric)
    settings.update({key: entry.settings[key] for key in settings if entry.settings.get(key) is not None})
    return metric, settings, list(entry.test_surface_files), None


def _computed(settings: Mapping) -> dict:
    """Return the settings on which the values of a study depend."""
    return {key: value for key, value in settings.items() if key not in SHOWN_VIEWPOINT_SETTINGS}


def _checked_feature_ids(ids) -> list[int]:
    """Return a list of ids of distant features if it is valid.

    It is not checked whether the features exist.

    Raises
    ------
    ProjectError
        With status 422 if `ids` is not a list, or if an id is not an integer or
        is there twice.
    """
    if not isinstance(ids, list) or not all(type(number) is int for number in ids) or len(set(ids)) != len(ids):
        raise ProjectError(f"{VIEW_FEATURE_IDS}: give the number of each distant feature once.", status_code=422)
    return list(ids)


def checked_study_settings(metric: str, settings: Mapping, view_from: str | None = None) -> dict:
    """Return the settings of a study in the types of `CheckSettings`.

    A study of distant features is also valid if no feature is chosen yet.

    Parameters
    ----------
    metric : str
    settings : mapping
    view_from : str or None
        As in `StudyEntry`.

    Raises
    ------
    ProjectError
        With status 422 if a value is not valid or if a study of this metric
        does not have the setting. The message names the setting.
    """
    allowed = settings_keys_of(metric)
    foreign = [key for key in settings if key not in allowed]
    if foreign:
        raise ProjectError(f"{', '.join(foreign)}: not a setting of {CHECK_METRICS[metric].label}; it has {', '.join(allowed) or 'none'}.",
                           status_code=422)
    read = {key: value for key, value in settings.items() if key != VIEW_FEATURE_IDS}
    # The view regions are made from the ids when the study runs. This one only
    # stands in their place for the check.
    regions = {"view_regions": [_VALIDATION_REGION]} if metric == FEATURES_METRIC else {}
    try:
        check = build_check_settings({"metric": metric, "epw_path": _VALIDATION_WEATHER_FILE, "view_from": view_from, **regions, **read})
    except ConfigError as error:
        raise ProjectError(str(error), status_code=422) from error
    return {key: _checked_feature_ids(value) if key == VIEW_FEATURE_IDS else getattr(check, key) for key, value in settings.items()}


def _takes_time_basis(metric: str, time_basis) -> bool:
    """Return whether a metric of sun or sky accepts a time basis.

    The result is always False for a view metric.
    """
    try:
        build_check_settings({"metric": metric, "epw_path": _VALIDATION_WEATHER_FILE, **default_study_settings(metric), "time_basis": time_basis})
    except ConfigError:
        return False
    return True


def append_study(project_json: ProjectJson, metric: str, settings: dict, files: list[str],
                 view_from: str | None = None) -> StudyEntry:
    """Add a study at the end of the list and return it.

    Raises
    ------
    ProjectError
        With status 422 if the metric or a setting is not valid. Nothing is
        changed then.
    """
    checked_metric(metric)
    number = project_json.next_study_id
    entry = StudyEntry(id=str(number), name=default_study_name(metric, settings, view_from, feature_names_of(project_json)), metric=metric, view_from=view_from,
                       colour=free_colour([study.colour for study in project_json.studies]),
                       settings=checked_study_settings(metric, settings, view_from), test_surface_files=list(files))
    project_json.studies.append(entry)
    project_json.next_study_id = number + 1
    return entry


def find_study_with_surfaces(project_json: ProjectJson, study_id: str) -> StudyEntry:
    """Return a study that can have test surfaces.

    Raises
    ------
    ProjectError
        With status 404 if there is no such study. With 422 if it looks from the
        new building.
    """
    entry = find_study(project_json, study_id)
    if entry.view_from == "building":
        raise ProjectError(f"'{entry.name}' measures the faces of the new building and takes no test surfaces.", status_code=422)
    return entry


def find_study(project_json: ProjectJson, study_id: str) -> StudyEntry:
    """Return the study with an id.

    Raises
    ------
    ProjectError
        With status 404 if there is none.
    """
    for study in project_json.studies:
        if study.id == study_id:
            return study
    raise ProjectError(f"There is no study '{study_id}'.", status_code=404)


def change_study(entry: StudyEntry, *, name: str | None = None, metric: str | None = None, values: Mapping | None = None,
                 target: object = NOT_SENT, target_max: object = NOT_SENT, painted: Sequence[int] = (),
                 feature_names: Mapping[int, str] = MappingProxyType({})) -> None:
    """Change a study in place.

    What is not given stays, with these exceptions:

    - A new metric gets its default settings. Settings that the old metric has
      too keep their values. Those on the test points, the building and the
      viewpoint always stay. A time basis that the new metric cannot use becomes
      standard time.
    - `target` and `target_max` are removed if the metric or a setting that
      affects the values changes. They are the ends of the colour scale and
      would not fit the new values.
    - A study that the user has not named gets a new default name.

    Parameters
    ----------
    entry : StudyEntry
    name, metric : str or None
    values : mapping or None
        New values of settings. None for `sample_spacing` removes this setting.
    target, target_max : float or None
        None removes the stored value.
    painted : sequence of int
        Ids of the distant features with squares, for a change to the metric
        "view_features".
    feature_names : mapping
        Result of `feature_names_of`.

    Raises
    ------
    ProjectError
        With status 422 if the name is empty or a setting is not valid. Also if
        the metric does not exist, or if a view study would become a sun or sky
        study or the other way round. Nothing is changed then.
    """
    new_name = None if name is None else checked_study_name(name)
    new_metric = entry.metric if metric is None else checked_metric(metric)
    if (CHECK_METRICS[new_metric].group == "view") != (entry.view_from is not None):
        kind = "view study" if entry.view_from is not None else "sun and sky study"
        raise ProjectError(f"{CHECK_METRICS[new_metric].label} is not a metric of a {kind}. Add another study for it.", status_code=422)
    settings = dict(entry.settings)
    if new_metric != entry.metric:
        defaults = default_study_settings(new_metric, painted)
        settings = {**{key: settings.get(key, default) for key, default in defaults.items()},
                    **{key: settings[key] for key in (*SAMPLING_SETTING_KEYS, *VIEW_SETTING_KEYS) if key in settings}}
        if "time_basis" in settings and not _takes_time_basis(new_metric, settings["time_basis"]):
            settings["time_basis"] = defaults["time_basis"]
    if new_metric != entry.metric or values is not None:
        merged = {**settings, **(values or {})}
        if merged.get(SAMPLE_SPACING, NOT_SENT) is None:
            del merged[SAMPLE_SPACING]
        settings = checked_study_settings(new_metric, merged, entry.view_from)
    if new_metric != entry.metric or _computed(settings) != _computed(entry.settings):
        entry.target = entry.target_max = None
    entry.metric, entry.settings = new_metric, settings
    if new_name is not None:
        entry.name, entry.named_by_user = new_name, True
    elif not entry.named_by_user:
        entry.name = default_study_name(new_metric, settings, entry.view_from, feature_names)
    if target is not NOT_SENT:
        entry.target = target
    if target_max is not NOT_SENT:
        entry.target_max = target_max
