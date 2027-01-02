"""Running the studies of the Simulate workspace: their settings and engine requests, their state, and the values the 3D view draws.

A simulation is a job of the run worker (``RunWorker.start_simulation``) of one stage, ``simulate``, outside the pipeline's stages:
it sends one ``check`` request per study that can run and never reads or writes a stage record. A study's result is in
``simulate/<id>`` (``check_points.npz``, ``check_values.npz`` and, written last, ``check_summary.json``); the summary records the
files and settings it was computed from (``solar_check.simulate_study``), which ``study_state`` compares with the files now. A study
the engine refused leaves ``refusal.json`` there instead, with the message and the same record of what it was given.
The file names and the lookup of a run's geometries are ``check_files``'s, which the engine uses too; this module does not import
``solar_check``, which imports torch.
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

SIMULATE_STAGE = "simulate"     # the one stage of a simulation, not one of PIPELINE_STAGES
REFUSAL_FILE = "refusal.json"   # in simulate/<id>: the engine refused the study with these inputs
# In simulate/<id>, beside the engine's summary: what the files of the result held (record_inputs_by_content), so a file written
# again with the same bytes, as an undo does, leaves the result current
INPUTS_BY_CONTENT_FILE = "inputs_by_content.json"
OPEN_COLUMN = "open"            # the column without any geometry; the others are geometries
HEADER_ALIGNMENT_BYTES = 4      # the values header is padded so the float32 arrays after it start aligned
# The check settings that come from the project's shared settings; the spacing comes from voxel_size and grid_step. The site's
# location is there only when it is typed (with the weather file's location the check reads the file's, as it always did).
SHARED_SETTING_KEYS = ("north_deg", "ray_length", "latitude", "longitude", "time_zone", "max_study_points")
# The rays per sky patch when the project has no criterion to take them from.
DEFAULT_RAYS_PER_PATCH = CheckSettings.model_fields["rays_per_patch"].default
# The input files a result records by key (fingerprints in the summary), besides the geometries of the run.
RECORDED_FILE_KEYS = ("test_surface", "max_volume", "weather", "context", "terrain")
ADD_STUDY_SURFACES = "Add study surfaces"
ADD_MAX_VOLUME = "Add a maximum volume"
# A study that samples the surroundings (its settings' surfaces_from) waits for the project's file of that role.
ADD_SOURCE_FILE = {"context": "Add context"}
ADD_WEATHER_FILE = "Add a weather file"
# A metric that reads only the sun positions asks for the location, which a typed one or the file gives.
SET_LOCATION = "Set the location in Inputs"
# A study on the envelope or the massing waits until Envelope (or Develop) has built it.
BUILD_ENVELOPE = "Build the envelope first, in Envelope"
BUILD_MASSING = "Build the massing in Develop"
BUILD_GEOMETRY = {"envelope": BUILD_ENVELOPE, "massing": BUILD_MASSING}
# A study that traces the base volume waits for a base height.
SET_BASE_HEIGHT = "Set a base height in Project settings"
# A study of distant features in view waits for one that is painted, and picked.
PAINT_FEATURE, PICK_FEATURE = "Paint a distant feature first", "Pick a distant feature"
# A view study waits until the user says where the view is taken from.
CHOOSE_VIEWPOINT = "Choose where the view is taken from"
# The share of the scene's longer plan side that is the radius of the compass ring and the ground disc (app: viewer/sky_dome.ts,
# HEMISPHERE_RADIUS_SHARE); the radius is at least the scene's height.
SCENE_RADIUS_SHARE = 0.75
TEST_SURFACES_ROLE = "test_surfaces"
NO_STUDY = "Add a study to run."


def _rays_criterion(store: ProjectStore, name: str) -> str | None:
    """The criterion whose settings a study reads the shared ones with: the first that is on, the first when none is, None without one.
    The rays per sky patch are shared (chain_config.SHARED_MODE_SETTINGS); a project that stored them in a criterion gives that of this
    one (criteria.with_lifted_settings)."""
    criteria = store.criteria(name)
    chosen = (active_criteria(criteria) or criteria or [None])[0]
    return chosen.id if chosen is not None else None


def study_settings(store: ProjectStore, name: str, study: StudyEntry) -> CheckSettings:
    """The check settings of a study: north, ray length, the typed location, the most test points and the rays per sky patch from the shared settings (4
    without one), the standing person's height and slope limit, the test point spacing of the carving, the study's metric and
    settings (the period, its time basis, the mode settings, the regions of the distant features it looks for), and the weather file when the metric reads one and the project has
    it. The lowest sun altitude is CheckSettings' default.

    Raises ConfigError, naming the fields, when they are not valid (a metric that needs the weather file and has none among them).
    """
    criterion_id = _rays_criterion(store, name)
    project_settings = project_config.read_settings(store, name, criterion_id)
    voxel_size = float(project_settings.get("voxel_size") or UserConfig.model_fields["voxel_size"].default)
    values = {key: project_settings[key] for key in SHARED_SETTING_KEYS if project_settings.get(key) is not None}
    # The rays per sky patch are the project's: a criterion's settings leave them out when its mode traces no sky patch (the
    # angle rule, sun hours), so they are read from the shared settings, then from the criterion (a project that stored them there).
    shared = project_config.stored_shared_settings(store.open(name), name)
    values.update({key: shared[key] for key in PERSON_SETTING_KEYS if shared.get(key) is not None})      # the same person in every study
    values["rays_per_patch"] = shared.get("rays_per_patch") or project_settings.get("rays_per_patch") or DEFAULT_RAYS_PER_PATCH
    values["sample_spacing"] = resolve_grid_step(project_settings.get("grid_step"), voxel_size)     # unless the study has its own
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


# The bounds of each file input_bounds read, by its path, size and time: the list of studies asks for the circle of every study that
# samples the ground at each read, and the files rarely change.
_FILE_BOUNDS: dict[tuple[str, int, int], np.ndarray | None] = {}


def _file_bounds(path: Path) -> np.ndarray | None:
    """The bounds of the mesh file at *path*, None when it cannot be read or has no vertices; read again only when it changed.

    Read with the engine's loader, so a GLB is turned from Y-up as the engine and the view turn it."""
    state = _file_state(path)
    if state is None:
        return None
    key = (str(path), state[0], state[1])
    if key not in _FILE_BOUNDS:
        try:
            mesh = load_mesh(str(path), fix_normals=False)
            _FILE_BOUNDS[key] = np.asarray(mesh.bounds, dtype=float) if len(getattr(mesh, "vertices", ())) else None
        except Exception:           # unreadable: the view does not draw it either
            _FILE_BOUNDS[key] = None
    return _FILE_BOUNDS[key]


def input_bounds(store: ProjectStore, name: str) -> list[list[float]] | None:
    """The bounds of the maximum volume and every file of the test surfaces role together, as the 3D view loads them for its compass
    ring (app: ProjectWorkspace.tsx, boundsOf([maxVolume, testSurfaces])); None without a maximum volume. A file that cannot be read
    is left out, as the view leaves out a file it cannot draw. Each file is read once while it does not change (_file_bounds)."""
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
    """The centre (x, y) and radius of the compass ring, which the ground disc of a study follows: the middle of the plan of
    input_bounds, and SCENE_RADIUS_SHARE times their longer plan side, at least their height (app: viewer/sky_dome.ts,
    sceneHemisphere). None without a maximum volume."""
    bounds = input_bounds(store, name)
    if bounds is None:
        return None
    (x0, y0, z0), (x1, y1, z1) = bounds
    radius = max(SCENE_RADIUS_SHARE * max(x1 - x0, y1 - y0), z1 - z0)
    return ((x0 + x1) / 2.0, (y0 + y1) / 2.0, float(radius))


def tracing_voxel_size(store: ProjectStore, name: str) -> float:
    """The surface tolerance of the envelope and the massing when the run folder's manifests do not tell it: the voxel size the
    envelope on disk was built with, the project's voxel size when that is not known."""
    built = envelope_voxel_size(store, name)
    if built is not None:
        return float(built)
    return float(project_config.read_settings(store, name).get("voxel_size") or UserConfig.model_fields["voxel_size"].default)


def refusal_of(store: ProjectStore, name: str, study: StudyEntry) -> str | None:
    """Why the study cannot run, as the label the app shows; None when it can. A study samples its files, the sources of its
    surfaces_from, the faces of its geometry (sample_geometry, not for none), or several: it needs one of them, the project's file
    of each source it names, and its geometry built when that is the envelope or the massing. A metric that needs the weather file
    waits for it, unless it reads only the sun positions and the site has a typed location."""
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


# The slope and area of the faces of each file steep_share read, by its path, size, time and how it is sampled (_file_slopes).
_FILE_SLOPES: dict[tuple[str, int, int, str], tuple[np.ndarray, np.ndarray] | None] = {}


def _file_slopes(path: Path, source: str) -> tuple[np.ndarray, np.ndarray] | None:
    """The slope from level (degrees) and the area of each face a study samples of the mesh file at *path*, None when it cannot be
    read: *source* "files" for a test surface file (every face), "bodies" for the context or the new building (bodies that face
    out, without the faces that face down), as solar_check.study_surfaces reads them."""
    state = _file_state(path)
    if state is None:
        return None
    key = (str(path), state[0], state[1], source)
    if key not in _FILE_SLOPES:
        for older in [each for each in _FILE_SLOPES if each[0] == key[0] and each[3] == source]:
            del _FILE_SLOPES[older]         # the file as it was before it was written again
        try:
            mesh = load_mesh(str(path), fix_normals=source == "bodies")
            normals, areas = np.asarray(mesh.face_normals, dtype=float), np.asarray(mesh.area_faces, dtype=float)
            kept = normals[:, 2] > DOWNWARD_NORMAL_Z if source == "bodies" else np.ones(len(areas), dtype=bool)
            _FILE_SLOPES[key] = slopes_of(normals[kept]), areas[kept]
        except Exception:       # unreadable: the run says so
            _FILE_SLOPES[key] = None
    return _FILE_SLOPES[key]


# The same of the terrain within the circle a study samples, by its path, size, time and the circle.
_TERRAIN_SLOPES: dict[tuple, tuple[np.ndarray, np.ndarray] | None] = {}


def _terrain_slopes(path: Path, circle: tuple[float, float, float]) -> tuple[np.ndarray, np.ndarray] | None:
    """The slope (degrees) of each triangle of the terrain at *path* and its area in plan within *circle* (centre x, centre y, radius),
    which is how solar_check.terrain_points counts it; None when it cannot be read."""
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
            kept = near & (normals[:, 2] > 1e-6)            # a wall has no area in plan
            within = shapely.intersection(shapely.polygons(corners[kept][:, :, :2]), shapely.Point(x, y).buffer(radius))
            _TERRAIN_SLOPES[key] = slopes_of(normals[kept]), shapely.area(within)
        except Exception:       # unreadable: the run says so
            _TERRAIN_SLOPES[key] = None
    return _TERRAIN_SLOPES[key]


def steep_share(store: ProjectStore, name: str, study: StudyEntry, settings: CheckSettings | None = None) -> float | None:
    """The share (0 to 1) of the area of a view study's surfaces that is steeper than its standing_max_slope_deg, read from the files
    before a run: its test surface file, the sources of surfaces_from and the faces of its geometry. None for another study, with
    settings that are not valid or without a surface."""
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
    """The steep share the page shows: the one the result counted while it is current, without the ground under buildings and the
    covered faces; before a run, the one read from the files (steep_share)."""
    if study.view_from is not None and state == "current":
        counted = (read_summary(study_folder(store.open(name), study.id)) or {}).get("steep_share")
        if counted is not None:
            return float(counted)
    return steep_share(store, name, study)


def study_request(store: ProjectStore, name: str, study: StudyEntry, device: str = "auto") -> CheckRequest:
    """The engine request that runs the study into simulate/<id>: its joined test surface file (None when it has no files), the
    joined maximum volume, the run folder (whose envelope or massing a study on it traces, current in Carve or not), the context and
    terrain when they exist, and the circle of ground (scene_circle) when the study samples the ground.

    Raises ConfigError when the study's settings are not valid (refusal_of says so first).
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
    """The state of a study and, when it is refused, why.

    ``refused`` when refusal_of says so, or when the engine refused it with the inputs it would be given now (refusal.json);
    ``not_run`` without a result; ``out_of_date`` when a file the result was computed from changed, appeared or went (the envelope or
    the massing built or removed), when its settings changed, or when the surface tolerance of a geometry did; else ``current``. A
    view study none of whose surfaces suits its viewpoint runs like any other: the page warns that nothing is counted. A file is compared by its content when the service recorded what the files held beside this summary (INPUTS_BY_CONTENT_FILE), else
    by its size and time, as the engine's summary records them.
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
    """Whether the result in *folder* is the one of *request* (study_state)."""
    summary = read_summary(folder)
    if summary is None:
        return "not_run"
    inputs_then = _inputs_of_summary(summary)
    # Before 2027-01-02 a study without the ground as a test surface marked its
    # covered points but did not record the rule. Its result is still right.
    rule_not_recorded = (inputs_then is not None and inputs_then["ground_cover"] is None
                         and summary.get("covered_point_count") is not None)

    def matches(then, now: dict) -> bool:
        return then == ({**now, "ground_cover": None} if rule_not_recorded else now)

    recorded = _read_json(folder / INPUTS_BY_CONTENT_FILE)
    if recorded is not None and recorded.get("summary_inputs") == inputs_then:
        return "current" if matches(recorded.get("inputs"), inputs_by_content(request)) else "out_of_date"
    return "current" if matches(inputs_then, inputs_now) else "out_of_date"


def inputs_by_content(request: CheckRequest) -> dict:
    """What a result of *request* would be computed from, as _inputs_of_request gives it but with each file by its content digest."""
    return _inputs_of_request(request, test_surfaces.cached_content_digest)


def record_inputs_by_content(request: CheckRequest, by_content: dict) -> None:
    """Keep, beside the summary the engine has just written for *request*, *by_content* (inputs_by_content, taken before the engine
    ran) with the inputs that summary records: study_state reads it only with that summary, never with another one."""
    folder = Path(request.out_dir)
    summary = read_summary(folder)
    if summary is None:
        return
    record = {"summary_inputs": _inputs_of_summary(summary), "inputs": by_content}
    (folder / INPUTS_BY_CONTENT_FILE).write_text(json.dumps(record), encoding="utf-8")


def _inputs_of_refusal(request: CheckRequest, inputs: dict) -> dict:
    """What a refusal of *request* depends on: *inputs* (_inputs_of_request) and the limit on the test points, which no result depends on."""
    return {**inputs, "max_study_points": CheckSettings(**request.settings).max_study_points}


def record_refusal(request: CheckRequest, message: str) -> None:
    """Keep the engine's refusal of a study with what it was given, so study_state shows it until one of those changes."""
    folder = Path(request.out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / REFUSAL_FILE).write_text(json.dumps({"message": message, "inputs": _inputs_of_refusal(request, _inputs_of_request(request))}), encoding="utf-8")


def forget_refusal(request: CheckRequest) -> None:
    """Remove the refusal of a study the engine has now run."""
    (Path(request.out_dir) / REFUSAL_FILE).unlink(missing_ok=True)


def result_geometries(store: ProjectStore, name: str, study_id: str) -> list[str]:
    """The geometries of the study's last result: the one geometry the study accounted for (max_volume, base_volume, envelope or
    massing; the study's ``geometry`` setting), none when it accounted for nothing and none without a result. The maximum volume
    that a study on another geometry traces for comparison is not one of them."""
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
    """The summary of the result in *folder*; None when one of its three files is missing or the summary cannot be read."""
    if not all((folder / file_name).is_file() for file_name in (POINTS_FILE, VALUES_FILE, SUMMARY_FILE)):
        return None
    return _read_json(folder / SUMMARY_FILE)


def _file_state(path: str | Path | None) -> list[int] | None:
    """The size and modification time of a file, None when there is no path or no file (a list, as JSON reads it back)."""
    if path is None:
        return None
    try:
        status = Path(path).stat()
    except OSError:
        return None
    return [status.st_size, status.st_mtime_ns]


def _recorded_state(fingerprint) -> list[int] | None:
    """The size and time a summary recorded for a file (check_files.file_fingerprint), None for none. The path is left out, so
    moving the project's folder keeps a result current."""
    if not isinstance(fingerprint, dict):
        return None
    return [fingerprint.get("size"), fingerprint.get("modified_ns")]


def _inputs_of_request(request: CheckRequest, file_state=_file_state) -> dict:
    """What a result of *request* would be computed from, in the form _inputs_of_summary gives (plain JSON values): the settings
    digest, the state of each input file, and of each geometry the run folder has built with its surface tolerance, found as the
    engine finds them (check_files.run_geometry_files). The state of a file is *file_state* of its path: its size and time (as the
    engine records them), or its content digest (inputs_by_content)."""
    settings = CheckSettings(**request.settings)
    paths = {"test_surface": request.test_surface_path, "max_volume": request.max_volume_path,
             "weather": settings.epw_path if settings.spec.needs_epw else None,
             "context": request.context_path, "terrain": request.terrain_path}
    geometries = (run_geometry_files(request.run_folder, request.voxel_size, only=settings.geometry)
                  if settings.geometry in BUILD_GEOMETRY else [])
    states = {geometry.name: file_state(geometry.path) for geometry in geometries}
    tolerances = {geometry.name: float(geometry.surface_tolerance) for geometry in geometries}
    if settings.geometry == "base_volume" and request.base_volume_path is not None:     # recorded as the engine records it
        states["base_volume"] = file_state(request.base_volume_path)
        tolerances["base_volume"] = float(EXACT_SURFACE_TOLERANCE)
    return {"settings_digest": settings_digest(settings),
            "files": {key: file_state(paths[key]) for key in RECORDED_FILE_KEYS},
            "geometries": states,
            "surface_tolerances": tolerances,
            "ground_disc": _rounded_disc(request.ground_disc),
            # The ground is the terrain where there is one, else a flat disc
            "ground_on": "terrain" if "ground" in settings.surfaces_from and request.terrain_path is not None else None,
            # Sampling the faces of the envelope or the massing, clipped by the maximum volume (FACE_CLIP_RULE)
            "face_clip": FACE_CLIP_RULE if settings.sample_geometry and settings.geometry in BUILD_GEOMETRY else None,
            "face_points": FACE_POINTS_RULE if settings.sample_geometry and settings.geometry != "none" else None,
            "ground_cover": ground_cover_rule(settings.geometry,
                                              neighbors=settings.view_from is None and request.context_path is not None)}


def _rounded_disc(disc) -> list[float] | None:
    """A ground disc (centre x, centre y, radius) rounded to a millimetre as the engine records it; None for none."""
    return None if disc is None else [round(float(value), 3) for value in disc]


def _inputs_of_summary(summary: dict) -> dict | None:
    """What the result of *summary* was computed from, as _inputs_of_request gives it; None when the summary does not record it."""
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
    """The patches and values of the result in *folder* for the 3D view, all numbers little-endian; None without a result.

    The patches are left out when *known_points_key* is the result's ``points_key``: the page already holds them (a study keeps its
    points between runs, solar_check._points_key), and they are most of the bytes (48 a point, against 4 a point per column).

    * ``uint32`` length n of the header in bytes;
    * the header as UTF-8 JSON (``frame``: world coordinates the corners are relative to, ``point_count``, ``columns``: the column
      names in the order of the value arrays, ``unit``, ``geometry``: the geometry the result accounts for ("none" for nothing),
      ``geometry_point_count``: how many of the points, the last ones, are on the faces of that geometry, ``sun_day_step``: a quick
      sun hours result sampled the sun on every that many days, 1 otherwise, ``points_key``: what the points were made from, None
      for a result that does not record it, ``quads``: whether the patches follow, ``covered``: whether the marks of the covered points
      follow the values, ``ground_on_terrain``: whether the study measured the ground and that is the project's terrain), padded with spaces to a multiple of 4;
    * ``float32`` the four corners of each point's patch, x y z each, relative to ``frame``, unless ``quads`` is false;
    * ``float32`` one value per point for each column;
    * with ``standing`` (view studies), ``float32`` one value per point for each column again, of a standing person; the values
      before them are those from the surface;
    * with ``covered``, ``uint8`` 1 for each point on ground under the study's building or a neighbor (solar_check.covered_points), else 0;
    * with ``left_out`` (view studies), ``uint8`` per point: 1 on ground inside a neighbor, 2 on a surface that faces none of the
      study's distant features, else 0 (solar_check.left_out_points), then ``uint8`` 1 for each point on a surface too steep for a
      standing person, else 0 (solar_check.steep_points).

    The header of a view study also has ``view_from`` ("surfaces" or "building"), ``below_horizon_open`` (nothing in the project
    blocks below the horizon), ``on_neighbors`` (surfaces that face up stand on a neighbor's roof, so their case without neighbors
    says nothing about the neighbors), ``unsupported_slope_count`` (sloped points with nothing under them, whose slope blocks nothing),
    ``method`` (the rules and tolerances of the calculation, solar_check._method) and ``features`` (the mean view of each distant feature, solar_check._feature_means; None for
    another metric).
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
    """The 145 Tregenza patches with the value each carried in the result in *folder* (its check_sky.json), drawn as Design's
    sky dome is; None for a sun hours study."""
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
    """The refusal of a simulation of *studies* that leaves none to run: that there is no study, each study that cannot run
    with its reason (*refusals*), or that every result is up to date."""
    if not studies:
        return NO_STUDY
    if refusals:
        return "Nothing to run. " + " ".join(f"{study.name}: {reason}." for study, reason in refusals)
    return f"{studies[0].name} is up to date." if len(studies) == 1 else "Every study is up to date."
