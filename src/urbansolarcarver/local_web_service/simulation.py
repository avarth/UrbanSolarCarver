"""Prepare the simulation of studies and read their results.

studies.py explains what a study is. `RunWorker.start_simulation` runs the
studies. The engine gets one `CheckRequest` for each study and writes its result
to the folder simulate/<id> of the project.

Background
----------
Result
    The test points, their values and a summary, each in a file of its own. The
    names of the files are in check_files.py. The summary also records the
    settings and the size and time of each input file.
Refusal
    Reason why a study cannot run with its inputs. `refusal_of` finds missing
    inputs before a run. The engine finds others, for example too many test
    points. A refusal by the engine is stored in the folder of the result, with
    the inputs that led to it. A result from an earlier run stays beside it.
State
    A result is current while the recorded inputs are the same as the present
    ones (see `study_state`).

The module must not import solar_check.py, because that imports torch.
"""
from __future__ import annotations

import json
import struct
from pathlib import Path

import numpy as np

from ..check_files import (COVERED_POINTS, DOWNWARD_NORMAL_Z, LEFT_OUT_POINTS, EXACT_SURFACE_TOLERANCE, FACE_CLIP_RULE, FACE_POINTS_RULE, POINTS_FILE, SKY_FILE, STANDING_PREFIX, STEEP_POINTS, SUMMARY_FILE, VALUES_FILE,
                           ground_cover_rule, run_geometry_files, slopes_of)
from ..settings.check_settings import CHECK_METRICS, CheckSettings, build_check_settings, settings_digest
from ..engine_requests import CheckRequest
from ..errors import ConfigError
from ..geometry.io import load_mesh
from ..settings.pydantic_schemas import UserConfig, resolve_grid_step
from .api_models import SkyDome, StudyEntry, StudyState
from .criteria import OPTIONAL_SERVICE_PATHS, SERVICE_PATHS, active_criteria
from .projects import RUN_FOLDER, ProjectStore
from .site_input import BASE_VOLUME_PATH
from . import input_file_changes, project_config, project_location, test_surfaces
from .stage_records import envelope_voxel_size
from .studies import (FEATURES_METRIC, GEOMETRY, PERSON_SETTING_KEYS, SAMPLE_GEOMETRY, SURFACES_FROM, VIEW_FEATURE_IDS,
                      joined_study_surfaces_path, study_folder)
from .view_features import regions_of_picks, sky_obstacles_of

# Name of the only stage of a simulation. It is not a stage of the carving.
SIMULATE_STAGE = "simulate"
REFUSAL_FILE = "refusal.json"
# Digests of the contents of the input files. A file that is written again with
# the same content, for example by an undo, has a new time. The digests show
# that the result is still current.
INPUTS_BY_CONTENT_FILE = "inputs_by_content.json"
# Name of the values on the empty site.
OPEN_COLUMN = "open"
# The app can read the float32 numbers in place only if they start at a
# multiple of 4 bytes.
HEADER_ALIGNMENT_BYTES = 4
# Settings of the project that each study uses. The location is there only if
# the user has typed it. Otherwise the engine reads that of the weather file.
SHARED_SETTING_KEYS = ("north_deg", "ray_length", "latitude", "longitude", "time_zone", "max_study_points")
DEFAULT_RAYS_PER_PATCH = CheckSettings.model_fields["rays_per_patch"].default
RECORDED_FILE_KEYS = ("test_surface", "max_volume", "weather", "context", "terrain")
# Reasons why a study cannot run, as the app shows them.
ADD_STUDY_SURFACES = "Add study surfaces"
ADD_MAX_VOLUME = "Add a maximum volume"
ADD_SOURCE_FILE = {"context": "Add context"}
ADD_WEATHER_FILE = "Add a weather file"
SET_LOCATION = "Set the location in Inputs"
BUILD_ENVELOPE = "Build the envelope first, in Envelope"
BUILD_MASSING = "Build the massing in Develop"
BUILD_GEOMETRY = {"envelope": BUILD_ENVELOPE, "massing": BUILD_MASSING}
SET_BASE_HEIGHT = "Set a base height in Project settings"
PAINT_FEATURE, PICK_FEATURE = "Paint a distant feature first", "Pick a distant feature"
CHOOSE_VIEWPOINT = "Choose where the view is taken from"
# Radius of the compass ring as a share of the longer side of the plan. It must
# be the same as `HEMISPHERE_RADIUS_SHARE` in sky_dome.ts of the app.
SCENE_RADIUS_SHARE = 0.75
TEST_SURFACES_ROLE = "test_surfaces"
NO_STUDY = "Add a study to run."


def _rays_criterion(store: ProjectStore, name: str) -> str | None:
    """Return the id of the criterion to read with the project settings.

    It is the first one that is not bypassed, or the first if all are. None if
    the project has no criterion.
    """
    criteria = store.criteria(name)
    chosen = (active_criteria(criteria) or criteria or [None])[0]
    return chosen.id if chosen is not None else None


def study_settings(store: ProjectStore, name: str, study: StudyEntry) -> CheckSettings:
    """Return all settings that the engine needs for a study.

    They are those of the study and these of the project:

    - the direction of north, the ray length and a typed location
    - the height of a standing person and the steepest slope to stand on
    - the limit on the number of test points
    - the rays per sky patch
    - the distance between the test points of the carving, unless the study has
      its own
    - the weather file, if the metric uses it
    - the distant features that block sun and sky, if the metric uses them
    - the squares of the distant features that a view study looks at

    Raises
    ------
    ConfigError
        If a setting is not valid, or if the metric needs a weather file and the
        project has none. For sun hours, a typed location is enough.
    """
    criterion_id = _rays_criterion(store, name)
    project_settings = project_config.read_settings(store, name, criterion_id)
    voxel_size = float(project_settings.get("voxel_size") or UserConfig.model_fields["voxel_size"].default)
    values = {key: project_settings[key] for key in SHARED_SETTING_KEYS if project_settings.get(key) is not None}
    # The settings of a criterion contain the rays per sky patch only if its
    # mode uses sky patches. Old projects have the number only there.
    shared = project_config.stored_shared_settings(store.open(name), name)
    values.update({key: shared[key] for key in PERSON_SETTING_KEYS if shared.get(key) is not None})
    values["rays_per_patch"] = shared.get("rays_per_patch") or project_settings.get("rays_per_patch") or DEFAULT_RAYS_PER_PATCH
    values["sample_spacing"] = resolve_grid_step(project_settings.get("grid_step"), voxel_size)
    spec = CHECK_METRICS.get(study.metric)
    weather_path = store.weather_file_path(name)
    if spec is not None and spec.needs_epw and weather_path is not None:
        values["epw_path"] = str(weather_path)
    features = store.read_project_json(name).view_features
    obstacles = sky_obstacles_of(features)
    if obstacles and (spec is None or spec.reads_sky_obstacles):
        values["sky_obstacles"] = obstacles
    values.update(study.settings, metric=study.metric, view_from=study.view_from)
    feature_ids = values.pop(VIEW_FEATURE_IDS, None)
    if feature_ids is not None:
        values["view_regions"] = regions_of_picks(features, feature_ids)[0]
    return build_check_settings(values)


# Bounds of each file, by path, size and time. They are kept because the list of
# studies needs them at each request.
_FILE_BOUNDS: dict[tuple[str, int, int], np.ndarray | None] = {}


def _file_bounds(path: Path) -> np.ndarray | None:
    """Return the bounds of a mesh file.

    None if the file cannot be read or has no vertices. The mesh is loaded like
    in the engine, which turns the axes of a GLB file.
    """
    state = _file_state(path)
    if state is None:
        return None
    key = (str(path), state[0], state[1])
    if key not in _FILE_BOUNDS:
        try:
            mesh = load_mesh(str(path), fix_normals=False)
            _FILE_BOUNDS[key] = np.asarray(mesh.bounds, dtype=float) if len(getattr(mesh, "vertices", ())) else None
        except Exception:
            _FILE_BOUNDS[key] = None
    return _FILE_BOUNDS[key]


def input_bounds(store: ProjectStore, name: str) -> list[list[float]] | None:
    """Return the bounds of the maximum volume with all test surface files.

    None if there is no maximum volume or it cannot be read. Test surface files
    that cannot be read are left out. The app uses the same bounds for its
    compass ring.
    """
    max_volume = _file_bounds(store.open(name) / SERVICE_PATHS["max_volume_path"])
    if max_volume is None:
        return None
    bounds = max_volume
    for info in input_file_changes.input_files(store, name, TEST_SURFACES_ROLE):
        found = _file_bounds(input_file_changes.input_file_path(store, name, TEST_SURFACES_ROLE, info.name))
        if found is not None:
            bounds = np.array([np.minimum(bounds[0], found[0]), np.maximum(bounds[1], found[1])])
    return bounds.tolist()


def scene_circle(store: ProjectStore, name: str) -> tuple[float, float, float] | None:
    """Return the circle in which a study of the ground places test points.

    It is the compass ring that the app draws around the model. Its centre is
    the middle of the plan of `input_bounds`. The radius is `SCENE_RADIUS_SHARE`
    of the longer side of the plan, but at least the height of the bounds.

    Returns
    -------
    (x, y, radius) or None
        None if there is no maximum volume or it cannot be read.

    Notes
    -----
    `sceneHemisphere` in sky_dome.ts of the app has the same rule.
    """
    bounds = input_bounds(store, name)
    if bounds is None:
        return None
    (x0, y0, z0), (x1, y1, z1) = bounds
    radius = max(SCENE_RADIUS_SHARE * max(x1 - x0, y1 - y0), z1 - z0)
    return ((x0 + x1) / 2.0, (y0 + y1) / 2.0, float(radius))


def tracing_voxel_size(store: ProjectStore, name: str) -> float:
    """Return the voxel size with which the envelope was built.

    If it is not known, return that of the settings. The engine needs it for the
    envelope and the massing if the manifests of the run do not give it (see
    `EXACT_SURFACE_TOLERANCE` in check_files.py).
    """
    built = envelope_voxel_size(store, name)
    if built is not None:
        return float(built)
    return float(project_config.read_settings(store, name).get("voxel_size") or UserConfig.model_fields["voxel_size"].default)


def refusal_of(store: ProjectStore, name: str, study: StudyEntry) -> str | None:
    """Return the reason why a study cannot run, or None if it can.

    The reason is a text for the user, such as "Add a maximum volume". Only
    missing inputs and settings that are not valid are found here. The engine
    can still refuse the study.
    """
    project_folder = store.open(name)
    sources = study.settings.get(SURFACES_FROM) or []
    geometry = study.settings.get(GEOMETRY, "max_volume")
    samples_geometry = bool(study.settings.get(SAMPLE_GEOMETRY)) and geometry != "none"
    has_files = bool(study.test_surface_files) and (project_folder / joined_study_surfaces_path(study.id)).is_file()
    if (study.test_surface_files and not has_files) or not (has_files or sources or samples_geometry):
        return ADD_STUDY_SURFACES
    for source, label in ADD_SOURCE_FILE.items():
        if source in sources and not (project_folder / OPTIONAL_SERVICE_PATHS[source][1]).is_file():
            return label
    if not (project_folder / SERVICE_PATHS["max_volume_path"]).is_file():
        return ADD_MAX_VOLUME
    if geometry in BUILD_GEOMETRY and not run_geometry_files(project_folder / RUN_FOLDER, only=geometry):
        return BUILD_GEOMETRY[geometry]
    if geometry == "base_volume" and not (project_folder / BASE_VOLUME_PATH).is_file():
        return SET_BASE_HEIGHT
    spec = CHECK_METRICS.get(study.metric)
    if spec is not None and spec.needs_epw and store.weather_file_path(name) is None:
        if not spec.sun_position_only:
            return ADD_WEATHER_FILE
        if project_location.site_location(store, name) is None:
            return SET_LOCATION
    if study.metric == FEATURES_METRIC:
        features = store.read_project_json(name).view_features
        if not any(feature.squares for feature in features):
            return PAINT_FEATURE
        if not regions_of_picks(features, study.settings.get(VIEW_FEATURE_IDS) or [])[0]:
            return PICK_FEATURE
    try:
        settings = study_settings(store, name, study)
    except ConfigError as error:
        return error.errors[0].message if error.errors else str(error)
    if study.view_from is not None and settings.viewpoint is None:
        return CHOOSE_VIEWPOINT
    return None


# Slopes and areas of the faces of each file, by path, size, time and `source`.
_FILE_SLOPES: dict[tuple[str, int, int, str], tuple[np.ndarray, np.ndarray] | None] = {}


def _file_slopes(path: Path, source: str) -> tuple[np.ndarray, np.ndarray] | None:
    """Return the slopes and the areas of the faces of a mesh file.

    Parameters
    ----------
    path : Path
    source : {'files', 'bodies'}
        "files" for test surfaces, of which all faces count. "bodies" for closed
        bodies such as the context, of which the faces that face down do not
        count.

    Returns
    -------
    tuple of two (F,) arrays, or None
        Slope in degrees, from 0 for a face that looks up to 180 for one that
        looks down, and area. None if the file cannot be read.
    """
    state = _file_state(path)
    if state is None:
        return None
    key = (str(path), state[0], state[1], source)
    if key not in _FILE_SLOPES:
        for older in [each for each in _FILE_SLOPES if each[0] == key[0] and each[3] == source]:
            del _FILE_SLOPES[older]
        try:
            mesh = load_mesh(str(path), fix_normals=source == "bodies")
            normals, areas = np.asarray(mesh.face_normals, dtype=float), np.asarray(mesh.area_faces, dtype=float)
            kept = normals[:, 2] > DOWNWARD_NORMAL_Z if source == "bodies" else np.ones(len(areas), dtype=bool)
            _FILE_SLOPES[key] = slopes_of(normals[kept]), areas[kept]
        except Exception:
            _FILE_SLOPES[key] = None
    return _FILE_SLOPES[key]


# Slopes and areas of the terrain in a circle, by path, size, time and circle.
_TERRAIN_SLOPES: dict[tuple, tuple[np.ndarray, np.ndarray] | None] = {}


def _terrain_slopes(path: Path, circle: tuple[float, float, float]) -> tuple[np.ndarray, np.ndarray] | None:
    """Return the slopes and the areas of the terrain in a circle.

    There is one value for each triangle near the circle that is not vertical.
    The area is that of its part inside the circle, in plan, because the test
    points on the terrain have equal distances in plan.

    Parameters
    ----------
    path : Path
    circle : (x, y, radius)

    Returns
    -------
    tuple of two (F,) arrays, or None
        Slope in degrees, and area. None if the file cannot be read.
    """
    import shapely
    state = _file_state(path)
    if state is None:
        return None
    key = (str(path), *state, *_rounded_disc(circle))
    if key not in _TERRAIN_SLOPES:
        for older in [each for each in _TERRAIN_SLOPES if each[0] == key[0]]:
            del _TERRAIN_SLOPES[older]
        try:
            mesh = load_mesh(str(path), fix_normals=False)
            corners, (x, y, radius) = np.asarray(mesh.triangles, dtype=float), circle
            near = np.all((corners[:, :, :2].max(axis=1) >= [x - radius, y - radius]) & (corners[:, :, :2].min(axis=1) <= [x + radius, y + radius]), axis=1)
            normals = np.asarray(mesh.face_normals, dtype=float)
            normals = np.where(normals[:, 2:3] < 0.0, -normals, normals)
            # A vertical triangle has no area in plan.
            kept = near & (normals[:, 2] > 1e-6)
            within = shapely.intersection(shapely.polygons(corners[kept][:, :, :2]), shapely.Point(x, y).buffer(radius))
            _TERRAIN_SLOPES[key] = slopes_of(normals[kept]), shapely.area(within)
        except Exception:
            _TERRAIN_SLOPES[key] = None
    return _TERRAIN_SLOPES[key]


def steep_share(store: ProjectStore, name: str, study: StudyEntry, settings: CheckSettings | None = None) -> float | None:
    """Return the steep share of the surfaces of a view study, before it runs.

    It is the area that is too steep to stand on (`standing_max_slope_deg`)
    divided by the whole area. The app uses it to warn that the chosen viewpoint
    does not suit the surfaces.

    Returns
    -------
    float or None
        From 0 to 1. None if the study is not a view study, if it has no
        surfaces that can be read, or if a setting is not valid.
    """
    if study.view_from is None:
        return None
    if settings is None:
        try:
            settings = study_settings(store, name, study)
        except ConfigError:
            return None
    project_folder = store.open(name)
    files = [(project_folder / joined_study_surfaces_path(study.id), "files")] if study.test_surface_files else []
    files += [(project_folder / OPTIONAL_SERVICE_PATHS[source][1], "bodies")
              for source in settings.surfaces_from if source in OPTIONAL_SERVICE_PATHS]
    if settings.sample_geometry and settings.geometry != "none":
        own = {"max_volume": project_folder / SERVICE_PATHS["max_volume_path"], "base_volume": project_folder / BASE_VOLUME_PATH}
        files += [(Path(path), "bodies") for path in
                  ([own[settings.geometry]] if settings.geometry in own else
                   [geometry.path for geometry in run_geometry_files(project_folder / RUN_FOLDER, only=settings.geometry)])]
    faces = [found for path, source in files if (found := _file_slopes(path, source)) is not None]
    if "ground" in settings.surfaces_from and (circle := scene_circle(store, name)) is not None:
        terrain = project_folder / OPTIONAL_SERVICE_PATHS["terrain"][1]
        ground = _terrain_slopes(terrain, circle) if terrain.is_file() else (np.zeros(1), np.array([np.pi * circle[2] ** 2]))
        faces += [] if ground is None else [ground]
    if not faces:
        return None
    steep = np.concatenate([slopes for slopes, _areas in faces]) > settings.standing_max_slope_deg
    areas = np.concatenate([areas for _slopes, areas in faces])
    if not areas.sum() > 0.0 or steep.all() or not steep.any():
        return None if not areas.sum() > 0.0 else float(steep.all())
    return float(areas[steep].sum() / areas.sum())


def shown_steep_share(store: ProjectStore, name: str, study: StudyEntry, state: StudyState) -> float | None:
    """Return the steep share that the app shows.

    If the result is current and has a steep share, this one is used, otherwise
    `steep_share`. The two can differ, because the engine counts test points and
    leaves out the ground under buildings.
    """
    if study.view_from is not None and state == "current":
        counted = (read_summary(study_folder(store.open(name), study.id)) or {}).get("steep_share")
        if counted is not None:
            return float(counted)
    return steep_share(store, name, study)


def study_request(store: ProjectStore, name: str, study: StudyEntry, device: str = "auto") -> CheckRequest:
    """Return the request with which the engine runs a study.

    The envelope or massing of the study is the one in the run folder, even if
    it is out of date.

    Raises
    ------
    ConfigError
        As in `study_settings`.
    """
    project_folder = store.open(name)
    optional_paths = {key: str(project_folder / path) for key, path in OPTIONAL_SERVICE_PATHS.values() if (project_folder / path).is_file()}
    test_surface_path = str(project_folder / joined_study_surfaces_path(study.id)) if study.test_surface_files else None
    settings = study_settings(store, name, study)
    ground_disc = scene_circle(store, name) if "ground" in settings.surfaces_from else None
    return CheckRequest(
        test_surface_path=test_surface_path,
        out_dir=str(study_folder(project_folder, study.id)), settings=settings.model_dump(), ground_disc=ground_disc,
        max_volume_path=str(project_folder / SERVICE_PATHS["max_volume_path"]), run_folder=str(project_folder / RUN_FOLDER),
        voxel_size=tracing_voxel_size(store, name), device=device,
        base_volume_path=str(project_folder / BASE_VOLUME_PATH) if (project_folder / BASE_VOLUME_PATH).is_file() else None, **optional_paths)


def study_state(store: ProjectStore, name: str, study: StudyEntry) -> tuple[StudyState, str | None]:
    """Return the state of a study.

    Returns
    -------
    state : str
        - "refused" if the study cannot run, or if the engine refused it with
          the present inputs
        - "not_run" if there is no complete result
        - "out_of_date" if a setting or an input of the result has changed. A
          file that was added or removed counts as a change. `settings_digest`
          in check_settings.py lists the settings that do not count, such as
          `viewpoint`. All others count, even if the metric does not use them.
        - "current" in all other cases
    reason : str or None
        Only for "refused".

    Notes
    -----
    The files of a result are compared by their digests if
    `INPUTS_BY_CONTENT_FILE` belongs to it, otherwise by size and time. Those of
    a refusal are always compared by size and time. A file that is written again
    with the same content therefore ends the refusal.
    """
    reason = refusal_of(store, name, study)
    if reason is not None:
        return "refused", reason
    folder = study_folder(store.open(name), study.id)
    request = study_request(store, name, study)
    inputs_now = _inputs_of_request(request)
    refusal = _read_json(folder / REFUSAL_FILE)
    if refusal is not None and refusal.get("inputs") == _inputs_of_refusal(request, inputs_now):
        return "refused", str(refusal.get("message", ""))
    return _result_state(folder, request, inputs_now), None


def _result_state(folder: Path, request: CheckRequest, inputs_now: dict) -> StudyState:
    """Return the state of the result in a folder for a request.

    It is "not_run", "out_of_date" or "current" (see `study_state`).

    Parameters
    ----------
    folder : Path
    request : CheckRequest
    inputs_now : dict
        Result of `_inputs_of_request`.
    """
    summary = read_summary(folder)
    if summary is None:
        return "not_run"
    inputs_then = _inputs_of_summary(summary)
    # Before 2027-01-02 a study without the ground as a test surface marked its
    # covered points but did not record the rule. Its result stays current. This
    # is wrong only for a study of sun or sky with a context from before
    # 2026-12-20, which did not mark ground under a neighbour.
    rule_not_recorded = (inputs_then is not None and inputs_then["ground_cover"] is None
                         and summary.get("covered_point_count") is not None)

    def matches(then, now: dict) -> bool:
        return then == ({**now, "ground_cover": None} if rule_not_recorded else now)

    recorded = _read_json(folder / INPUTS_BY_CONTENT_FILE)
    if recorded is not None and recorded.get("summary_inputs") == inputs_then:
        return "current" if matches(recorded.get("inputs"), inputs_by_content(request)) else "out_of_date"
    return "current" if matches(inputs_then, inputs_now) else "out_of_date"


def inputs_by_content(request: CheckRequest) -> dict:
    """Return the inputs of a request with a digest for each file.

    The form is that of `_inputs_of_request`.
    """
    return _inputs_of_request(request, test_surfaces.cached_content_digest)


def record_inputs_by_content(request: CheckRequest, by_content: dict) -> None:
    """Store the digests of the input files beside a new result.

    The inputs in the summary are stored too. They show later whether the
    digests belong to the same result.

    Parameters
    ----------
    request : CheckRequest
    by_content : dict
        Result of `inputs_by_content` from before the engine ran. A file that
        changes during the run then makes the result out of date.
    """
    folder = Path(request.out_dir)
    summary = read_summary(folder)
    if summary is None:
        return
    record = {"summary_inputs": _inputs_of_summary(summary), "inputs": by_content}
    (folder / INPUTS_BY_CONTENT_FILE).write_text(json.dumps(record), encoding="utf-8")


def _inputs_of_refusal(request: CheckRequest, inputs: dict) -> dict:
    """Return the inputs on which a refusal depends.

    The limit on the number of test points is one of them. A result does not
    depend on it.
    """
    return {**inputs, "max_study_points": CheckSettings(**request.settings).max_study_points}


def record_refusal(request: CheckRequest, message: str) -> None:
    """Store the refusal of a study: the message and the inputs."""
    folder = Path(request.out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / REFUSAL_FILE).write_text(json.dumps({"message": message, "inputs": _inputs_of_refusal(request, _inputs_of_request(request))}), encoding="utf-8")


def forget_refusal(request: CheckRequest) -> None:
    """Delete the stored refusal of a study."""
    (Path(request.out_dir) / REFUSAL_FILE).unlink(missing_ok=True)


def result_geometries(store: ProjectStore, name: str, study_id: str) -> list[str]:
    """Return the building that the last result of a study is about.

    The list is empty for a study on the empty site or without a result. It does
    not contain the maximum volume if this was calculated only for comparison.
    """
    summary = read_summary(study_folder(store.open(name), study_id))
    if summary is None:
        return []
    columns = [column for column in summary.get("columns", {}) if column != OPEN_COLUMN]
    geometry = summary.get("geometry")
    return [geometry] if geometry in columns else columns


def _read_json(path: Path) -> dict | None:
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return content if isinstance(content, dict) else None


def read_summary(folder: Path) -> dict | None:
    """Return the summary of a result.

    None if one of its three files is missing or the summary cannot be read.
    """
    if not all((folder / file_name).is_file() for file_name in (POINTS_FILE, VALUES_FILE, SUMMARY_FILE)):
        return None
    return _read_json(folder / SUMMARY_FILE)


def _file_state(path: str | Path | None) -> list[int] | None:
    """Return the size and the modification time of a file.

    None if there is no file. The result is a list, because JSON has no tuples.
    """
    if path is None:
        return None
    try:
        status = Path(path).stat()
    except OSError:
        return None
    return [status.st_size, status.st_mtime_ns]


def _recorded_state(fingerprint) -> list[int] | None:
    """Return the size and the time of a file from the summary of a result.

    The path is not compared, so that results stay current when the project
    folder is moved.
    """
    if not isinstance(fingerprint, dict):
        return None
    return [fingerprint.get("size"), fingerprint.get("modified_ns")]


def _inputs_of_request(request: CheckRequest, file_state=_file_state) -> dict:
    """Return everything on which the result of a request would depend.

    The result has the same form as that of `_inputs_of_summary`, so that the
    two can be compared.

    Parameters
    ----------
    request : CheckRequest
    file_state : callable
        Gives for a path what is compared: size and time, or a digest.
    """
    settings = CheckSettings(**request.settings)
    paths = {"test_surface": request.test_surface_path, "max_volume": request.max_volume_path,
             "weather": settings.epw_path if settings.spec.needs_epw else None,
             "context": request.context_path, "terrain": request.terrain_path}
    geometries = (run_geometry_files(request.run_folder, request.voxel_size, only=settings.geometry)
                  if settings.geometry in BUILD_GEOMETRY else [])
    states = {geometry.name: file_state(geometry.path) for geometry in geometries}
    tolerances = {geometry.name: float(geometry.surface_tolerance) for geometry in geometries}
    if settings.geometry == "base_volume" and request.base_volume_path is not None:
        states["base_volume"] = file_state(request.base_volume_path)
        tolerances["base_volume"] = float(EXACT_SURFACE_TOLERANCE)
    return {"settings_digest": settings_digest(settings),
            "files": {key: file_state(paths[key]) for key in RECORDED_FILE_KEYS},
            "geometries": states,
            "surface_tolerances": tolerances,
            "ground_disc": _rounded_disc(request.ground_disc),
            "ground_on": "terrain" if "ground" in settings.surfaces_from and request.terrain_path is not None else None,
            # The rules say how the engine places points on the building and
            # which ground it counts as covered. A result from an older rule is
            # out of date.
            "face_clip": FACE_CLIP_RULE if settings.sample_geometry and settings.geometry in BUILD_GEOMETRY else None,
            "face_points": FACE_POINTS_RULE if settings.sample_geometry and settings.geometry != "none" else None,
            "ground_cover": ground_cover_rule(settings.geometry,
                                              neighbors=settings.view_from is None and request.context_path is not None)}


def _rounded_disc(disc) -> list[float] | None:
    """Return a circle on the ground, rounded to millimetres.

    `simulate_study` records it with the same rounding. The two must agree, or
    each study of the ground is out of date.
    """
    return None if disc is None else [round(float(value), 3) for value in disc]


def _inputs_of_summary(summary: dict) -> dict | None:
    """Return everything on which the result with a summary depended.

    None if the summary does not record it.
    """
    fingerprints = summary.get("fingerprints")
    columns = summary.get("columns")
    if not isinstance(fingerprints, dict) or not isinstance(fingerprints.get("geometries"), dict) or not isinstance(columns, dict):
        return None
    geometries = fingerprints["geometries"]
    return {"settings_digest": fingerprints.get("settings_digest"),
            "files": {key: _recorded_state(fingerprints.get(key)) for key in RECORDED_FILE_KEYS},
            "geometries": {name: _recorded_state(fingerprint) for name, fingerprint in geometries.items()},
            "surface_tolerances": {name: (columns.get(name) or {}).get("surface_tolerance_m") for name in geometries},
            "ground_disc": fingerprints.get("ground_disc"),
            "ground_on": fingerprints.get("ground_on"),
            "face_clip": fingerprints.get("face_clip"),
            "face_points": fingerprints.get("face_points"),
            "ground_cover": fingerprints.get("ground_cover")}


def study_values(folder: Path, known_points_key: str | None = None) -> bytes | None:
    """Return the test points and values of a result in a binary format.

    Parameters
    ----------
    folder : Path
    known_points_key : str, optional
        `points_key` of the test points that the app has already. If the result
        has the same key, their squares are left out. A square takes 48 bytes, a
        value only 4.

    Returns
    -------
    bytes or None
        None if there is no complete result. A damaged file of points or values
        gives None or raises `EOFError` or `zipfile.BadZipFile`.

    Notes
    -----
    A column has the values of all test points for one case of what blocks the
    rays, such as the empty site or the maximum volume. Each test point stands
    for a square of the surface. All numbers are little-endian. The parts are,
    in this order:

    1. uint32: length of the header in bytes.
    2. Header as JSON in UTF-8, with spaces at the end up to a multiple of 4
       bytes.
    3. float32, if `quads`: x, y and z of the four corners of each square.
    4. float32: a value for each point, column after column.
    5. float32, if `standing`: the same for a standing person. Part 4 then has
       the values from the surface itself.
    6. uint8, if `covered`: 1 for ground under the building of the study,
       otherwise 0. In a study of sun or sky, ground under a neighbour is
       marked too.
    7. uint8, if `left_out`: 1 for ground under a neighbour, 2 for a surface
       that faces none of the distant features, otherwise 0.
    8. uint8, if `standing`: 1 for a surface too steep to stand on, otherwise 0.

    Header of all results:

    - `frame`: point of the model from which the corners are measured.
    - `point_count`, `unit`.
    - `points_key`: hash of everything that the test points depend on. None for
      an old result without one. Its squares are always sent.
    - `columns`: names of the columns in their order.
    - `geometry`: building of the study, or "none".
    - `geometry_point_count`: number of points on this building. They are the
      last ones.
    - `sun_day_step`: the sun hours were counted on every n-th day.
    - `quads`, `covered`: whether these parts follow.
    - `ground_on_terrain`: whether there are test points on the terrain.

    Further entries for a view study:

    - `view_from`: as in `StudyEntry`.
    - `left_out`, `standing`: whether these parts follow.
    - `below_horizon_open`: whether the metric is `view_band` or `view_sphere`
      and there is no terrain to block the view below the horizon. False for
      distant features, also if they are below the horizon.
    - `on_neighbors`: whether some points are on the roof of a neighbour. The
      column "without_context", if there is one, is the empty site without its
      neighbours. These points then have nothing under them. The column cannot
      show how much view the neighbours take away.
    - `unsupported_slope_count`: two numbers of points on a slope with nothing
      under it (see `unsupported_slopes` in solar_check.py). "suitable" counts
      those that are not too steep to stand on, "all" also the steeper ones.
      Ground under a building is not counted.
    - `method`: rules and tolerances of the calculation.
    - `features`: mean view of each distant feature (see `_feature_means` in
      solar_check.py). None for other metrics.
    """
    summary = read_summary(folder)
    if summary is None:
        return None
    try:
        with np.load(folder / POINTS_FILE) as points, np.load(folder / VALUES_FILE) as values:
            frame = points["frame"].astype(float).tolist()
            quads = points["quads"].astype("<f4")
            geometry_point_count = int(points["geometry_point_count"]) if "geometry_point_count" in points.files else 0
            columns = [column for column in summary.get("columns", {}) if column in values.files]
            arrays = [values[column].astype("<f4") for column in columns]
            covered = values[COVERED_POINTS].astype(np.uint8) if COVERED_POINTS in values.files else None
            left_out = values[LEFT_OUT_POINTS].astype(np.uint8) if LEFT_OUT_POINTS in values.files else None
            steep = values[STEEP_POINTS].astype(np.uint8) if STEEP_POINTS in values.files else None
            standing = [values[STANDING_PREFIX + column].astype("<f4") for column in columns] if steep is not None else []
    except (OSError, ValueError, KeyError):
        return None
    points_key = summary.get("points_key")
    send_quads = points_key is None or known_points_key != points_key
    header = {"frame": frame, "point_count": int(len(quads)), "columns": columns, "unit": summary.get("unit"),
              "geometry": summary.get("geometry", "max_volume"), "geometry_point_count": geometry_point_count,
              "sun_day_step": int(summary.get("sun_day_step", 1)), "points_key": points_key, "quads": send_quads, "covered": covered is not None,
              "ground_on_terrain": bool(summary.get("ground_on_terrain"))}
    if summary.get("view_from") is not None:
        header |= {"left_out": left_out is not None, "standing": steep is not None, "view_from": summary["view_from"],
                   "below_horizon_open": bool(summary.get("below_horizon_open")),
                   "on_neighbors": bool(summary.get("on_neighbors")), "features": summary.get("features"),
                   "unsupported_slope_count": summary.get("unsupported_slope_count"), "method": summary.get("method")}
    header_bytes = json.dumps(header).encode("utf-8")
    header_bytes += b" " * (-len(header_bytes) % HEADER_ALIGNMENT_BYTES)
    patches = [quads.tobytes()] if send_quads else []
    return b"".join([struct.pack("<I", len(header_bytes)), header_bytes, *patches, *(array.tobytes() for array in (*arrays, *standing)),
                     *(marks.tobytes() for marks in (covered, left_out, steep) if marks is not None)])


def study_sky_patches(folder: Path) -> SkyDome | None:
    """Return the weight of each of the 145 Tregenza sky patches in a result.

    The weight is for example the radiation from the patch in the period. It
    does not depend on the building or the context.

    None if the metric does not use the sky patches.
    """
    try:
        weights = json.loads((folder / SKY_FILE).read_text(encoding="utf-8"))["weights"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    import torch
    from ..sun_and_sky.sky_patches import fetch_tregenza_patch_directions, tregenza_solid_angles
    directions = fetch_tregenza_patch_directions(torch.device("cpu")).numpy().tolist()
    if not isinstance(weights, list) or len(weights) != len(directions):
        return None
    return SkyDome(directions=directions, solid_angles=tregenza_solid_angles().tolist(), weights=[float(weight) for weight in weights])


def nothing_to_run_message(studies: list[StudyEntry], refusals: list[tuple[StudyEntry, str]]) -> str:
    """Return the message for a simulation that has nothing to run.

    Parameters
    ----------
    studies : list of StudyEntry
        Studies that the user wanted to run.
    refusals : list of (StudyEntry, str)
        Those that cannot run, and why.
    """
    if not studies:
        return NO_STUDY
    if refusals:
        return "Nothing to run. " + " ".join(f"{study.name}: {reason}." for study, reason in refusals)
    return f"{studies[0].name} is up to date." if len(studies) == 1 else "Every study is up to date."
