"""The studies of a project: names, defaults, settings and the results folder.

A study (``StudyEntry``) is a metric of the sun and sky check on test surfaces, over a period; project.json keeps the
list beside the criteria and never mixes with them. The functions here change a ``ProjectJson`` in memory; the store
(``ProjectStore.add_study`` and the others) reads and writes it.
"""
from __future__ import annotations

from pathlib import Path
from types import MappingProxyType
from typing import Mapping, Sequence

from ..check_settings import CHECK_METRICS, DEFAULT_CHECK_METRIC, SHOWN_VIEWPOINT_SETTINGS, CheckSettings, build_check_settings
from ..errors import ConfigError
from ..mode_registry import MODES, canonical_mode_name
from ..pydantic_schemas import UserConfig
from .api_models import CriterionEntry, MetricInfo, ProjectJson, StudyEntry
from .criteria import MODE_LABELS, free_colour
from .project_names import ProjectError
from .view_features import is_views_criterion

SIMULATE_FOLDER = "simulate"        # in the project folder; the results of a study are in simulate/<id>
JOINED_STUDY_SURFACES_PATH = "inputs/joined/study_surfaces_{id}.ply"     # beside the criteria's test_surfaces_<id>.ply, never the same name
PERIOD_KEYS = ("start_month", "start_day", "start_hour", "end_month", "end_day", "end_hour")
# The mode settings each metric reads besides the period; a metric not listed reads none.
METRIC_MODE_SETTING_KEYS: Mapping[str, tuple[str, ...]] = {
    "useful_solar_energy": ("balance_temperature", "balance_offset", "include_harm"),
    "cooling_sky": ("dew_point_celsius", "bliss_k"),
}
# The settings of a metric that sums over a period: the period and the clock its hours are read in (a stored study without
# time_basis reads it as "standard", the CheckSettings default).
PERIOD_SETTING_KEYS = (*PERIOD_KEYS, "time_basis")
# The surfaces a study of any metric samples besides its files (CheckSettings.surfaces_from: "context", "terrain", "ground"). A
# study stores it once it is set; without it the study samples its files alone.
SURFACES_FROM = "surfaces_from"
# What stands on the plot in a study ("none", "max_volume", "envelope", "massing"), whether its faces are sampled, and the test point
# spacing (m). Stored once set, like surfaces_from: without them a study stands the maximum volume, samples none of its faces and
# follows the carving's spacing. A spacing of None removes it, so the study follows the carving again.
GEOMETRY, SAMPLE_GEOMETRY, SAMPLE_SPACING = "geometry", "sample_geometry", "sample_spacing"
# Sun hours only: the quick count (the sun on every n-th day, solar_check.QUICK_SUN_POSITIONS), stored once set; a new metric drops it.
QUICK = "quick"
QUICK_METRICS = ("sun_hours",)
# The settings of any metric that say what the study samples and what stands; a new metric keeps them.
SAMPLING_SETTING_KEYS = (SURFACES_FROM, GEOMETRY, SAMPLE_GEOMETRY, SAMPLE_SPACING)
# Distant features in view: the ids of the project's distant features it looks for (CheckSettings.view_regions are made from them).
VIEW_FEATURE_IDS, FEATURES_METRIC = "view_feature_ids", "view_features"
# The settings of any view study: the viewpoint shown (none until the user picks one, and no run without it), whether the surfaces that
# do not suit it are shown too. The person's height and the slope limit are the project's (PERSON_SETTING_KEYS, simulation.study_settings).
VIEWPOINT, INCLUDE_UNSUITABLE = "viewpoint", "include_unsuitable"
PERSON_SETTING_KEYS = ("person_height_m", "standing_max_slope_deg")
VIEW_SETTING_KEYS = (VIEWPOINT, INCLUDE_UNSUITABLE)
# A new view study, and the name of what each kind sees from.
DEFAULT_VIEW_METRIC = "view_band"
GEOMETRY_NAMES = {"max_volume": "the maximum volume", "base_volume": "the base volume", "envelope": "the envelope", "massing": "the massing"}
# Every key a study's settings can hold.
STUDY_SETTING_KEYS = (*PERIOD_SETTING_KEYS, "balance_temperature", "balance_offset", "include_harm", "dew_point_celsius", "bliss_k",
                      *SAMPLING_SETTING_KEYS, QUICK, VIEW_FEATURE_IDS, *VIEW_SETTING_KEYS)
MONTH_ABBREVIATIONS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
NOT_SENT = object()     # an update that does not mention the target (None means: no target)
# A weather file name for the validation of settings, which does not read the file.
_VALIDATION_WEATHER_FILE = "weather.epw"
_VALIDATION_REGION = {"name": "region", "outline": [[0.0, 0.0], [2.0, 0.0], [2.0, 2.0], [0.0, 2.0]]}


def study_folder(project_folder: Path, study_id: str) -> Path:
    """The folder of a study's results, <project>/simulate/<id>."""
    return Path(project_folder) / SIMULATE_FOLDER / study_id


def joined_study_surfaces_path(study_id: str) -> str:
    """The joined test surface file of a study, relative to the project folder."""
    return JOINED_STUDY_SURFACES_PATH.format(id=study_id)


def checked_metric(metric: str) -> str:
    """The metric when the check knows it; ProjectError(422) otherwise."""
    if metric not in CHECK_METRICS:
        raise ProjectError(f"'{metric}' is not a metric: use one of {', '.join(CHECK_METRICS)}.", status_code=422)
    return metric


def checked_study_name(name: str) -> str:
    """The name without surrounding spaces; ProjectError(422) when nothing is left."""
    if not name.strip():
        raise ProjectError("A study needs a name.", status_code=422)
    return name.strip()


def settings_keys_of(metric: str) -> tuple[str, ...]:
    """The keys of the settings of a study of this metric: the period and its time basis when the metric needs a period, its
    mode settings, the surfaces it samples besides its files, what stands on the plot, whether its faces are sampled, and the
    spacing."""
    spec = CHECK_METRICS[metric]
    return (*(PERIOD_SETTING_KEYS if spec.needs_period else ()), *METRIC_MODE_SETTING_KEYS.get(metric, ()), *SAMPLING_SETTING_KEYS,
            *((QUICK,) if metric in QUICK_METRICS else ()), *((VIEW_FEATURE_IDS,) if metric == FEATURES_METRIC else ()),
            *(VIEW_SETTING_KEYS if spec.group == "view" else ()))


def default_study_settings(metric: str, painted: Sequence[int] = ()) -> dict:
    """The settings a new study of this metric starts with: the starting period of the mode the metric takes it from with the
    standard time basis, and the defaults of the mode settings it reads (the field defaults of CheckSettings); for distant features in view, every feature that
    has squares (*painted*, their ids); for a view study no viewpoint: the user picks it."""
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
    """The ids of the project's distant features that have squares, in order."""
    return [feature.id for feature in project_json.view_features if feature.squares]


def default_view_settings(view_from: str, envelope_built: bool) -> dict:
    """The settings a new view study starts with: one of the new building sees from the faces of the envelope, or of the maximum volume
    until the envelope is built; one of test surfaces has the maximum volume standing, as every study without the setting."""
    if view_from == "surfaces":
        return default_study_settings(DEFAULT_VIEW_METRIC)
    return {**default_study_settings(DEFAULT_VIEW_METRIC), SAMPLE_GEOMETRY: True, GEOMETRY: "envelope" if envelope_built else "max_volume"}


def criterion_label_of(metric: str) -> str | None:
    """The name of the Envelope criterion whose metric *metric* is ("Solar heating" for useful_solar_energy), when exactly one criterion
    has it and its name differs from the metric's; None otherwise (Sky view factor serves both Views and Angle rule)."""
    modes = [mode for mode, default in DEFAULT_CHECK_METRIC.items() if default == metric]
    if len(modes) != 1 or MODE_LABELS[modes[0]] == CHECK_METRICS[metric].label:
        return None
    return MODE_LABELS[modes[0]]


def metric_infos(has_weather_file: bool, has_site_location: bool, has_painted_features: bool = False) -> list[MetricInfo]:
    """Every metric with whether its inputs exist and the settings a new study of it starts with. A metric that needs the weather file
    is available with one, or, when it reads only the sun positions from it, with the site's location (typed or the file's). Distant features in view needs a distant feature that is painted."""
    return [MetricInfo(name=spec.name, label=spec.label, unit=spec.unit, needs_epw=spec.needs_epw, sun_position_only=spec.sun_position_only,
                       available=(has_painted_features if spec.name == FEATURES_METRIC else
                                  not spec.needs_epw or has_weather_file or (spec.sun_position_only and has_site_location)),
                       default_settings=default_study_settings(spec.name), criterion_label=criterion_label_of(spec.name),
                       group=spec.group, ladybug_name=spec.ladybug_name)
            for spec in CHECK_METRICS.values()]


def _day_and_month(month: int, day: int) -> str:
    return f"{day} {MONTH_ABBREVIATIONS[month - 1]}"


def feature_names_of(project_json: ProjectJson) -> dict[int, str]:
    """The name of each distant feature of the project, by its id."""
    return {feature.id: feature.name for feature in project_json.view_features}


def default_study_name(metric: str, settings: Mapping, view_from: str | None = None, feature_names: Mapping[int, str] = MappingProxyType({})) -> str:
    """The name a study has until the user names it: the metric's label, then the period when the metric needs one
    ("Sun hours, 21 Dec" for one day, "Sun hours, 1 Sep to 31 May" for a range), or what a view study sees from ("Open view, 30° band,
    from the envelope"; a study of one or two distant features names them: "View of Sea, from test surfaces")."""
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
    """The metric, settings, test surface file names and kind of view study (None for a sun and sky study) of a study like this criterion: the mode's default metric, the metric's
    defaults with the criterion's own values for the keys the metric reads, and a copy of its file names. A Views criterion that looks at distant features gives a view study of test surfaces that looks for the same
    features from the criterion's viewpoint. No link is kept."""
    if is_views_criterion(entry) and entry.view_look_at == "features":
        settings = {**default_study_settings(FEATURES_METRIC, entry.view_feature_ids),
                    VIEWPOINT: entry.settings.get(VIEWPOINT) or UserConfig.model_fields[VIEWPOINT].default}
        return FEATURES_METRIC, settings, list(entry.test_surface_files), "surfaces"
    metric = DEFAULT_CHECK_METRIC[canonical_mode_name(entry.settings.get("mode"))]
    settings = default_study_settings(metric)
    settings.update({key: entry.settings[key] for key in settings if entry.settings.get(key) is not None})
    return metric, settings, list(entry.test_surface_files), None


def _computed(settings: Mapping) -> dict:
    """The settings without those that only choose what is shown of a view study."""
    return {key: value for key, value in settings.items() if key not in SHOWN_VIEWPOINT_SETTINGS}


def _checked_feature_ids(ids) -> list[int]:
    if not isinstance(ids, list) or not all(type(number) is int for number in ids) or len(set(ids)) != len(ids):
        raise ProjectError(f"{VIEW_FEATURE_IDS}: give the number of each distant feature once.", status_code=422)
    return list(ids)


def checked_study_settings(metric: str, settings: Mapping, view_from: str | None = None) -> dict:
    """The settings as the check reads them (numbers of the right type); ProjectError(422), naming the fields, when one is not valid
    or not a setting of this metric, or not one of this kind of view study."""
    allowed = settings_keys_of(metric)
    foreign = [key for key in settings if key not in allowed]
    if foreign:
        raise ProjectError(f"{', '.join(foreign)}: not a setting of {CHECK_METRICS[metric].label}; it has {', '.join(allowed) or 'none'}.",
                           status_code=422)
    read = {key: value for key, value in settings.items() if key != VIEW_FEATURE_IDS}
    # The features' regions are made from their ids when the study runs; a study that picks none is stored and waits for one.
    regions = {"view_regions": [_VALIDATION_REGION]} if metric == FEATURES_METRIC else {}
    try:
        check = build_check_settings({"metric": metric, "epw_path": _VALIDATION_WEATHER_FILE, "view_from": view_from, **regions, **read})
    except ConfigError as error:
        raise ProjectError(str(error), status_code=422) from error
    return {key: _checked_feature_ids(value) if key == VIEW_FEATURE_IDS else getattr(check, key) for key, value in settings.items()}


def _takes_time_basis(metric: str, time_basis) -> bool:
    """Whether the check accepts *time_basis* for *metric* (with the metric's default settings otherwise)."""
    try:
        build_check_settings({"metric": metric, "epw_path": _VALIDATION_WEATHER_FILE, **default_study_settings(metric), "time_basis": time_basis})
    except ConfigError:
        return False
    return True


def append_study(project_json: ProjectJson, metric: str, settings: dict, files: list[str],
                 view_from: str | None = None) -> StudyEntry:
    """Add a study at the end of the list of *project_json*, with the next id and a palette colour no other study has, named by default."""
    checked_metric(metric)
    number = project_json.next_study_id
    entry = StudyEntry(id=str(number), name=default_study_name(metric, settings, view_from, feature_names_of(project_json)), metric=metric, view_from=view_from,
                       colour=free_colour([study.colour for study in project_json.studies]),
                       settings=checked_study_settings(metric, settings, view_from), test_surface_files=list(files))
    project_json.studies.append(entry)
    project_json.next_study_id = number + 1
    return entry


def find_study_with_surfaces(project_json: ProjectJson, study_id: str) -> StudyEntry:
    """The study with this id that a test surface file is to be added to (find_study); ProjectError(422) for a view study of the new
    building, which measures the building's faces alone."""
    entry = find_study(project_json, study_id)
    if entry.view_from == "building":
        raise ProjectError(f"'{entry.name}' measures the faces of the new building and takes no test surfaces.", status_code=422)
    return entry


def find_study(project_json: ProjectJson, study_id: str) -> StudyEntry:
    """The study with this id; ProjectError(404) when there is none."""
    for study in project_json.studies:
        if study.id == study_id:
            return study
    raise ProjectError(f"There is no study '{study_id}'.", status_code=404)


def change_study(entry: StudyEntry, *, name: str | None = None, metric: str | None = None, values: Mapping | None = None,
                 target: object = NOT_SENT, target_max: object = NOT_SENT, painted: Sequence[int] = (),
                 feature_names: Mapping[int, str] = MappingProxyType({})) -> None:
    """Change a study in place; what is not given stays. A ProjectError(422) leaves it as it was.

    A view study takes only the view metrics, another study only the others. *painted* are the ids of the project's painted distant
    features, which a study that turns to distant features in view starts with. A new metric resets the settings to its defaults, keeping the values of the keys both metrics have and the sampling settings
    (SAMPLING_SETTING_KEYS), except a time basis the new metric does not take (only sun hours reads another clock than standard time), which
    becomes the default. *values* then change
    those keys; a sample_spacing of None removes it (the study follows the carving's spacing again). The settings are checked after a metric change or with *values*, so no study is stored with settings its metric
    refuses. A study the user did not name is named again by its metric and period, or by the features of *feature_names* it looks for. New settings or a new metric clear target and
    target_max (the colour range of the last result), unless they are given here.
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
    # The ends of the colour range are in the study's unit and fit its last result: new settings or a new metric clear them, so
    # the next run shows its own range (user, 2026-11-01). An end sent with the change is set below.
    # The viewpoint shown changes no value, so the range stays.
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
