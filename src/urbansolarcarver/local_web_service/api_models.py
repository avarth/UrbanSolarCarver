"""Request and response models of the local web service.

Pydantic models for the files the service stores and the JSON it exchanges
with the browser app. This module holds no behaviour.
"""
from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

COLOUR_PATTERN = re.compile(r"#[0-9A-Fa-f]{6}")     # how a colour is written in project.json: "#RRGGBB"


class StageRecord(BaseModel):
    """What one completed pipeline stage of a project was run with."""
    config: dict                # the config.yaml content the stage ran with
    inputs_revision: int        # ProjectJson.inputs_revision at the time of the run
    # stage_records.inputs_fingerprint at the time of the run: what the inputs held; None in a record written before it existed,
    # which the inputs revision dates instead
    inputs_fingerprint: str | None = None
    # The same without the weather file, which a criterion whose mode reads none is compared by (its change does not reach it);
    # None in a record written before it existed, which is compared by inputs_fingerprint
    inputs_fingerprint_without_weather: str | None = None
    manifest_run_id: str        # run_id of the manifest the stage wrote
    test_surfaces_fingerprint: str | None = None     # of the criterion's joined test surface file at the time of the run
    weights_key: str | None = None      # preprocessing of an energy-weighted criterion: the typical building's key at the start of the run
    # preprocessing of a Views criterion: the ids of the features written into the run as its view_regions, in order (None before
    # there were features, and for the other stages and modes); the run summary names the regions by these features' names now
    view_feature_ids: list[int] | None = None
    # preprocessing of a Views criterion looking at targets: one digest of the content of its target files, in order
    # (stage_records.view_targets_fingerprint); None for the other stages and criteria. A target file changed or rebuilt dates it.
    view_targets_fingerprint: str | None = None


ViewLookAt = Literal["features", "targets"]     # what a Views criterion keeps in sight: distant features, or targets (surface sets)


class CarvingChainStep(BaseModel):
    """One "carve further" of a version before 2026-10-26: the exported envelope of a run became the project's maximum
    volume. No version writes it now (chained criteria replaced carve further); a project that has one keeps it, and the app
    names the modes under the maximum volume file.

    The files it replaced are kept in inputs/earlier_max_volumes/<step>/, so the chain can be traced back to the
    maximum volume the user uploaded.
    """
    step: int                           # 1 for the first carve further, then 2, ...
    mode: str                           # the mode the envelope was carved with
    settings: dict                      # the settings the envelope was carved with, without the paths and device the service owns
    carved_on: str                      # ISO 8601, UTC: when the envelope became the maximum volume
    earlier_max_volume_files: list[str] # the maximum volume files it replaced, now in inputs/earlier_max_volumes/<step>/
    max_volume_file: str                # the envelope's file name among the maximum volume files


class CriterionEntry(BaseModel):
    """One criterion of a project's chain, as project.json keeps it. config.yaml is generated from these."""
    # Assigned by the service from ProjectJson.next_criterion_id, never reused; names the run folder, so digits only.
    id: str = Field(pattern=r"^[0-9]+$")
    name: str
    named_by_user: bool = False         # False: the name follows the mode and the first test surface file (see criteria.py)
    colour: str                         # "#RRGGBB", the criterion's colour in the 3D view
    bypassed: bool = False              # left out of config.yaml, and so of every run, but kept in the list
    test_surface_files: list[str] = Field(default_factory=list)     # file names in inputs/test_surfaces/
    settings: dict = Field(default_factory=dict)    # the criterion's own settings as stored, without the paths the service owns
    # Solar heating only (other modes ignore it): the hours count by the typical building's weights, not by the cold hours rule.
    # config.yaml then names the weights file and leaves out the balance temperature, which settings keep (criteria.engine_settings).
    energy_weighted: bool = False
    # Views only (other modes keep the picks and ignore them): the ids of the project's view features the criterion keeps in view, in
    # order; config.yaml gives it their regions as view_regions (criteria.engine_settings), which its settings never hold.
    view_feature_ids: list[int] = Field(default_factory=list)
    # Views only: what the criterion looks at, and the surface sets it looks at as targets (file names in inputs/test_surfaces/, in
    # order). Only the kind looked at is written into config.yaml (view_regions or view_targets); the other kind's picks are kept,
    # so switching back restores them.
    view_look_at: ViewLookAt = "features"
    view_target_files: list[str] = Field(default_factory=list)


class TypicalBuildingEntry(BaseModel):
    """The typical building of a project, which the energy-weighted criteria share (typical_building.py): a copy of its values and
    the library entry they came from."""
    values: dict                        # the form's values (typical_building.VALUE_KEYS and the keys of the room)
    library_id: str | None = None       # the library entry it came from (typical_building.library_entry); None for none
    library_name: str | None = None     # that entry's name when it was chosen, kept when the entry is renamed or deleted
    calculated_key: str | None = None   # the key of the weights in inputs/typical_building/weights.json; None before a calculation


class StudyEntry(BaseModel):
    """One study of the Simulate workspace, as project.json keeps it: a metric on test surfaces over a period, apart from the criteria."""
    # Assigned by the service from ProjectJson.next_study_id, never reused; names the results folder simulate/<id>, so digits only.
    id: str = Field(pattern=r"^[0-9]+$")
    name: str
    named_by_user: bool = False         # False: the name follows the metric and the period (see studies.py)
    colour: str                         # "#RRGGBB", from the criteria palette
    metric: str                         # a key of check_settings.CHECK_METRICS
    # A view study: of the views from test surfaces and surroundings, or from the faces of the new building. Chosen when it is added;
    # None for a sun and sky study. It decides the metrics the study can take (CheckSettings.view_from).
    view_from: Literal["surfaces", "building"] | None = None
    settings: dict = Field(default_factory=dict)    # the period and the mode settings the metric reads (studies.STUDY_SETTING_KEYS)
    target: float | None = Field(None, allow_inf_nan=False)     # in the metric's unit; the low end of the colour scale by value
    target_max: float | None = Field(None, allow_inf_nan=False)     # in the metric's unit; the high end of the colour scale by value
    test_surface_files: list[str] = Field(default_factory=list)     # file names in inputs/test_surfaces/

    @field_validator("settings")
    @classmethod
    def _without_a_person_of_its_own(cls, settings: dict) -> dict:
        """The standing person is the project's since 2026-12-19: a copy a study stored before would hide it."""
        return {key: value for key, value in settings.items() if key not in ("person_height_m", "standing_max_slope_deg")}

    @field_validator("settings")
    @classmethod
    def _terrain_is_the_ground(cls, settings: dict) -> dict:
        """A study had a terrain source of its own until 2026-12-20; the ground follows the terrain since."""
        sources = settings.get("surfaces_from")
        if not isinstance(sources, list) or "terrain" not in sources:
            return settings
        return {**settings, "surfaces_from": sorted({"ground" if source == "terrain" else source for source in sources})}


class StoredFileRecord(BaseModel):
    """A stored input file as it was when the service last read it (stored_files.py tells a file changed in the folder by it)."""
    size: int                   # bytes
    modified_ns: int            # modification time, nanoseconds since the epoch
    digest: str                 # sha256 of the content, hex


class ChangedFileNotice(BaseModel):
    """A stored input file whose change in the project folder the service found and built into the joined files; shown until dismissed."""
    role: str
    file_name: str
    noticed: str                # ISO 8601, UTC: when the service found the change


MaxVolumeSource = Literal["mesh", "sites"]


class SiteOriginal(BaseModel):
    """The outline an imported site had when it was imported, kept so the user can go back to it: the file
    it came from (kept in inputs/sites/) and its points as placed then."""
    file: str = Field(min_length=1, max_length=255)
    points: list[list[float]] = Field(min_length=3, max_length=2000)
    holes: list[list[list[float]]] = Field(default_factory=list, max_length=50)


# A hole of a site: a closed ring strictly inside the outline, [[x, y, z], ...], not repeated at the end
HoleRing = Annotated[list[list[float]], Field(min_length=3, max_length=2000)]


class SiteJson(BaseModel):
    """A site (sites.py): a closed outline whose vertices carry the ground's elevation, in the input files' coordinates, and its
    height above its lowest vertex."""
    name: str = Field(min_length=1, max_length=80)
    points: list[list[float]] = Field(min_length=3, max_length=2000)    # [[x, y, z], ...], not repeated at the end
    height: float = Field(gt=0, allow_inf_nan=False)     # the site's own max height, used while the max height is Per site
    base_height: float | None = Field(None, ge=0, allow_inf_nan=False)    # its own base height (Per site); None or 0: no lower limit
    original: SiteOriginal | None = None    # an imported site's outline as imported; None for a drawn site
    holes: list[HoleRing] = Field(default_factory=list, max_length=50)    # closed outlines strictly inside, left out of the volume

    @model_validator(mode="after")
    def _points_are_xyz(self):
        if any(len(point) != 3 for point in [*self.points, *(point for hole in self.holes for point in hole)]):
            raise ValueError("every point is [x, y, z]")
        return self


class ContextBlockJson(BaseModel):
    """A drawn context block: a closed outline whose vertices carry the ground's elevation, in the input
    files' coordinates, extruded to a flat top at its lowest vertex plus *height*; its holes are left out (a courtyard building)."""
    name: str = Field(min_length=1, max_length=80)
    points: list[list[float]] = Field(min_length=3, max_length=2000)    # [[x, y, z], ...], not repeated at the end
    height: float = Field(gt=0, allow_inf_nan=False)
    holes: list[HoleRing] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _points_are_xyz(self):
        if any(len(point) != 3 for point in [*self.points, *(point for hole in self.holes for point in hole)]):
            raise ValueError("every point is [x, y, z]")
        return self


class ContextBlocksRequest(BaseModel):
    """The whole list of a project's drawn context blocks, as it is to be stored."""
    blocks: list[ContextBlockJson] = Field(max_length=500)


class ContextBlocksReply(BaseModel):
    """The drawn context blocks, and whether their mesh can be read (GET context-blocks/mesh)."""
    blocks: list[ContextBlockJson]
    has_mesh: bool


class HeightSetting(BaseModel):
    """One of the two heights of the sites: the same for all sites (*value*, in m) or each site's own. A base
    height of 0 is no lower limit, as none is."""
    for_all_sites: bool
    value: float | None = Field(None, ge=0, allow_inf_nan=False)


class HeightsJson(BaseModel):
    """The max height and the base height of the sites. The max height is each site's own by default (as before there was a choice);
    the base height is one for all sites, with no value: no lower limit. A project with a mesh maximum volume reads only the base
    height's value, as one level above the mesh's lowest point."""
    max: HeightSetting = Field(default_factory=lambda: HeightSetting(for_all_sites=False))
    base: HeightSetting = Field(default_factory=lambda: HeightSetting(for_all_sites=True))

    @model_validator(mode="after")
    def _max_for_all_has_a_value(self):
        if self.max.for_all_sites and self.max.value is None:
            raise ValueError("a max height for all sites needs a value")
        if self.max.value is not None and self.max.value <= 0:
            raise ValueError("a max height must be more than 0 m")
        return self


# The heights a new project starts with (decided 2026-11-08): global, a base of 0 m (no lower limit) and a max of 50 m. A project.json
# without heights (made before there were any) reads as HeightsJson(): each site's own max height, no base.
NEW_PROJECT_HEIGHTS = {"max": {"for_all_sites": True, "value": 50.0}, "base": {"for_all_sites": True, "value": 0.0}}


class ViewFeatureJson(BaseModel):
    """A view feature of the project: a name, a colour and a set of 2 degree squares of bearing and altitude (column 0 to 179 from
    true north, row 0 to 37 from -30 degrees). A feature is taken as far away: it has no "starts at" and no level. Like every model of
    this API it ignores keys it does not have, so a project.json written when features held ``starts_at_m`` and ``level_m`` opens, the
    two values reach no region, and the next save of the features writes them no more."""
    id: int
    name: str = Field(min_length=1)
    colour: str
    squares: list[tuple[int, int]] = Field(default_factory=list)
    blocks_sun_and_sky: bool = False     # ticked: the squares block sun and sky for every test point (config.yaml's sky_obstacles)


class ViewFeaturesBody(BaseModel):
    """The whole list of a project's view features as it is to be stored, and the eye height of the window that paints them."""
    features: list[ViewFeatureJson]
    eye_height_m: float | None = Field(None, ge=0, allow_inf_nan=False)   # above the base of the maximum volume; None: half its height


class ViewFeaturesReply(BaseModel):
    """The project's view features, the eye height, and the id the next new feature takes (one above the highest ever stored)."""
    features: list[ViewFeatureJson]
    eye_height_m: float | None
    next_id: int


class ViewFeaturePicksRequest(BaseModel):
    """The view features a Views criterion keeps in view: their ids, in order."""
    ids: list[int]


class ViewTargetPicksRequest(BaseModel):
    """What a Views criterion looks at, and the surface sets it looks at as targets: their file names, in order (kept when it looks
    at distant features)."""
    look_at: ViewLookAt
    files: list[str]


class GroundOutline(BaseModel):
    """A test surface drawn on flat ground: a closed outline at one elevation, in the input
    files' coordinates, and its holes; the surface faces up."""
    points: list[list[float]] = Field(min_length=3, max_length=2000)    # [[x, y, z], ...], not repeated at the end
    holes: list[HoleRing] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _points_are_xyz(self):
        if any(len(point) != 3 for point in [*self.points, *(point for hole in self.holes for point in hole)]):
            raise ValueError("every point is [x, y, z]")
        return self


class SurfacePick(BaseModel):
    """A pick of a flat piece of the surroundings or of the maximum volume: the point clicked, in
    the input files' coordinates, the direction of the click's ray (the piece faces against it), and which of the two was clicked."""
    point: list[float] = Field(min_length=3, max_length=3)
    ray: list[float] = Field(min_length=3, max_length=3)
    on: Literal["context", "max_volume"] = "context"


class SurfaceSetJson(BaseModel):
    """A stored test surface file as a surface set: the name it is shown by (None: the file name without its extension) and, for a
    set picked on the surroundings, its picks and how many found no face when it was last built; for a set drawn on the ground, its
    outline (ground_surfaces.py). A set is picked, drawn or uploaded, not a mix."""
    name: str | None = None
    picks: list[SurfacePick] | None = None
    picks_lost: int = 0
    outline: GroundOutline | None = None


# Where the site's time zone came from, which decides whether it follows a new longitude in Inputs: "typed" by the user (or
# checked by them: it never follows), "estimated" from the longitude and not checked yet, "weather_file", copied from the
# weather file (the switch turned off, or the file removed) and not changed since, or "weather_file_unchecked", the file's
# zone kept at a new longitude whose estimate is another (Madrid's UTC+1 at Athens' longitude): not checked for that longitude.
# "nearest_city": the zone of the listed city nearest to a point taken on the world map, not checked yet.
TimeZoneOrigin = Literal["typed", "estimated", "weather_file", "weather_file_unchecked", "nearest_city"]


class BaseImageAlignment(BaseModel):
    """Where the base image lies: its centre on the ground plane, the size of a pixel and the turn about its centre."""
    centre_x: float = Field(allow_inf_nan=False)    # metres
    centre_y: float = Field(allow_inf_nan=False)    # metres
    metres_per_pixel: float = Field(gt=0, allow_inf_nan=False)
    turn_deg: float = Field(allow_inf_nan=False)    # clockwise from the model's +Y axis, seen from above


class BaseImageJson(BaseModel):
    """The project's base image (base_image.py): the file is inputs/base_image/<file_name>; it is not an input and dates no result."""
    file_name: str
    width_px: int
    height_px: int
    alignment: BaseImageAlignment | None = None     # None: the starting placement, which the app works out
    opacity: float = Field(0.7, ge=0, le=1)


class BaseImageInfo(BaseImageJson):
    """The base image as the app reads it; version changes when the stored file does (the app's cache key)."""
    version: str


class BaseImageReply(BaseModel):
    image: BaseImageInfo | None     # None: the project has no base image
    kept_as: str | None = None      # after a removal or a replacement: the name the old file was kept under (inputs/removed/base_image/)


class BaseImageAlignmentRequest(BaseModel):
    alignment: BaseImageAlignment | None    # None: back to the starting placement


class BaseImageOpacityRequest(BaseModel):
    opacity: float = Field(ge=0, le=1, allow_inf_nan=False)


class RestoreBaseImageRequest(BaseModel):
    kept_as: str
    file_name: str
    alignment: BaseImageAlignment | None
    opacity: float = Field(ge=0, le=1)


ViewCoordinate = Annotated[float, Field(allow_inf_nan=False)]


class ReportViewJson(BaseModel):
    """The camera of the project report's 3D pictures, chosen in Outputs: where it stands and what it looks at, in the model's coordinates (m)."""
    position: tuple[ViewCoordinate, ViewCoordinate, ViewCoordinate]
    target: tuple[ViewCoordinate, ViewCoordinate, ViewCoordinate]

    @model_validator(mode="after")
    def _looks_somewhere(self) -> "ReportViewJson":
        if self.position == self.target:
            raise ValueError("The view needs two different points: where it is seen from and what it looks at.")
        return self


class ReportViewRequest(BaseModel):
    view: ReportViewJson | None     # None: back to the standard view


# The number of the project.json format this version writes. Raise it by 1 in the first change after a release that an older version
# would lose or misread: a new field, a field with another meaning. A version refuses a project with a higher number than its own
# (project_file.py), because it ignores the keys it does not know and its next save would drop them. A file without the number is format 1.
PROJECT_FORMAT = 1


class ProjectJson(BaseModel):
    """The content of a project's project.json. Read it with project_file.parse_project_json, which checks the format first."""
    format_version: int = PROJECT_FORMAT
    name: str
    created: str                # ISO 8601, UTC
    inputs_revision: int = 1    # raised by every upload and removal of an input file, and a change in the folder (stored_files.py)
    input_files: dict[str, dict[str, int]] = Field(default_factory=dict)  # role -> file name -> triangle count
    stored_files: dict[str, dict[str, StoredFileRecord]] = Field(default_factory=dict)  # role -> file name -> record
    changed_files: list[ChangedFileNotice] = Field(default_factory=list)  # the changes found in the folder, not dismissed yet
    # "exporting" / "massing" -> record, run with the settings of the last criterion that is on (the criteria's own: criterion_records)
    stage_records: dict[str, StageRecord] = Field(default_factory=dict)
    example: str | None = None  # the example the project was made from (examples.json name); None for other projects and older ones
    carving_chain: list["CarvingChainStep"] = Field(default_factory=list)  # each "carve further", oldest first
    criteria: list[CriterionEntry] = Field(default_factory=list)   # the chain, in carving order
    next_criterion_id: int = 1  # the id the next criterion gets
    # criterion id -> "preprocessing" / "thresholding" -> record; the stage records of the criteria
    criterion_records: dict[str, dict[str, StageRecord]] = Field(default_factory=dict)
    studies: list[StudyEntry] = Field(default_factory=list)     # the studies of the Simulate workspace, in the order shown
    next_study_id: int = 1      # the id the next study gets
    typical_building: TypicalBuildingEntry | None = None    # None: none chosen yet (typical_building.building_of)
    mode_to_choose: bool = False    # a new project: its one criterion stands in NEW_PROJECT_MODE until the user chooses a mode
    # The app reruns the carving as its settings change (Settings > Carving, decided 2026-11-09); off: the user starts it (Update carving)
    carving_updates_itself: bool = True
    # The prompt to check face directions in Inspect, shown after the first test surface file is imported, was answered (Open
    # Inspect or Not now): it is not shown again in this project (decided 2026-11-15)
    inspect_prompt_answered: bool = False
    # The names and picks of the stored test surface files (picked_surfaces.py); a file not listed is an upload shown by its file name
    surface_sets: dict[str, SurfaceSetJson] = Field(default_factory=dict)
    # What the maximum volume is made from: the mesh files of the max_volume role, or the sites (site_input.py); one or the other
    max_volume_source: MaxVolumeSource = "mesh"
    sites: list[SiteJson] = Field(default_factory=list)     # kept while the source is "mesh", so switching back restores them
    # Drawn context blocks (context_blocks.py), joined into the context with the context files, which they never change
    context_blocks: list[ContextBlockJson] = Field(default_factory=list)
    heights: HeightsJson = Field(default_factory=HeightsJson)
    # The view features (view_features.py) the Views criteria pick, the id the next one takes (never given again), and the eye height
    # of the window that paints them (None: half the maximum volume's height; it changes no analysis)
    view_features: list[ViewFeatureJson] = Field(default_factory=list)
    next_view_feature_id: int = 1
    view_eye_height_m: float | None = None
    # Where the typed time zone came from (a shared-settings save that carries time_zone_origin sets it; it is not an engine
    # setting); "typed" while no location is typed
    time_zone_origin: TimeZoneOrigin = "typed"
    base_image: BaseImageJson | None = None    # the user's map or plan under the model in the 3D view (base_image.py)
    report_view: ReportViewJson | None = None  # None: the pictures of the project report have the app's first view

    @model_validator(mode="before")
    @classmethod
    def _time_zone_origin_from_the_older_mark(cls, data):
        """A project.json written before time_zone_origin has time_zone_estimated instead: true is an estimate not checked yet."""
        if isinstance(data, dict) and "time_zone_origin" not in data and "time_zone_estimated" in data:
            older_mark = data["time_zone_estimated"]
            data = {key: value for key, value in data.items() if key != "time_zone_estimated"}
            data["time_zone_origin"] = "estimated" if older_mark is True else "typed"
        return data


StageState = Literal["current", "out_of_date", "missing"]


class InputFileChange(BaseModel):
    """A stored input file changed in the project folder (a notice not dismissed yet) or missing from it."""
    role: str
    file_name: str
    state: Literal["changed", "missing"]
    noticed: str | None = None      # a changed one: when the service found the change (a later change of the file is another notice)


class InspectedFile(BaseModel):
    """What the Inspect workspace shows of one input mesh file (inspection.py)."""
    role: str
    file_name: str
    triangle_count: int
    area_m2: float
    bounds: list[list[float]]           # [[xmin, ymin, zmin], [xmax, ymax, zmax]]
    body_count: int                     # the groups of triangles joined by shared edges
    closed_body_count: int              # the bodies with no open edge
    surface_count: int | None = None    # the same groups for a test surface file; None for other roles
    flippable: bool = False             # a test surface file that is open somewhere; False when closed as a whole and for other roles
    original_kept: bool = False         # a test surface file whose original from before a flip is kept
    # A set made in the app, picked on the context or drawn on the ground: built again from its picks or outline, so a flip of its
    # file would not last and it is not flippable. None for a file that was imported, and for other roles.
    made_in_app: Literal["picked", "drawn"] | None = None
    # A test surface file's surfaces a run leaves out before sampling (surface_sampling.skip_reason): not flat, and without area;
    # None for other roles. "Too small for the grid" depends on a criterion's grid step and is known only after a run.
    not_flat_count: int | None = None
    no_area_count: int | None = None
    problem: str | None = None          # why the file cannot be read (the counts are then zero); None for a file that is read
    # The sha256 of the stored file's bytes as Inspect read it: a turn or a restore names it, and is refused when the file stored
    # now is another. Empty when the file's bytes could not be read.
    version: str = ""


class FacingIntoMassReply(BaseModel):
    """The surfaces of a test surface file that face into the context (facing_into_mass.py), worked out only when the user asks
    for it."""
    file_name: str
    version: str                        # the InspectedFile.version of the file checked
    surface_count: int
    surfaces: list[int]                 # the surface numbers flagged, ascending
    area_m2: float                      # their area
    masses: list[Literal["context"]]    # the masses tested: the context, or none in a project without one


class TurnSurfacesRequest(BaseModel):
    """The surfaces of a test surface file to turn the other way and save (their numbers in the geometry of the file), and the
    version of the file they were turned on (InspectedFile.version)."""
    surfaces: list[int] = Field(min_length=1)
    version: str = Field(min_length=1)


class RestoreOriginalRequest(BaseModel):
    """The version of the stored test surface file (InspectedFile.version) that the kept original is to replace."""
    version: str = Field(min_length=1)


class InspectReply(BaseModel):
    """The mesh files of a project in the order max volume, test surfaces, context, terrain, then by file name."""
    files: list[InspectedFile]


class StageStatusReply(BaseModel):
    """Whether each pipeline stage of a project has output that matches the settings and inputs now."""
    stages: dict[str, StageState]   # stage name -> state, in pipeline order; preprocessing and thresholding sum up the criteria
    # criterion id -> "preprocessing" / "thresholding" -> state, for every criterion that is on, in chain order
    criteria: dict[str, dict[str, StageState]] = Field(default_factory=dict)
    input_changes: list[InputFileChange] = Field(default_factory=list)  # the changed ones first, then the missing ones, by role and name


class StartRunReply(BaseModel):
    """The answer to a request to run: a run started, or every stage asked for is already current."""
    status: Literal["started", "up_to_date"]
    run_id: str | None              # None when up to date
    stages: list[str]               # the stages the run executes, in pipeline order; empty when up to date
    # every criterion that is on -> the stages the run executes for it (empty for one the run leaves as it is); empty when up to date
    criterion_stages: dict[str, list[str]] = Field(default_factory=dict)


class InputFileInfo(BaseModel):
    """One uploaded input file as listed in the file lists of the inputs screen."""
    name: str
    triangle_count: int         # 0 for the weather file
    # A test surface file is a surface set: the name it is shown by, whether it was picked on the surroundings, and how many of its
    # picks found no face when it was last built (picked_surfaces.py). None for the other roles, and for what does not apply.
    shown_name: str | None = None
    picked: bool | None = None
    picks_lost: int | None = None
    drawn: bool | None = None               # drawn on the ground (ground_surfaces.py)
    used_by: list[str] | None = None        # the names of the criteria, then the studies, that use a surface set


class NearestCityReply(BaseModel):
    """The listed city nearest to the site (location_data.py), which the app names the site after."""
    name: str
    country: str
    distance_km: float


class SiteLocationReply(BaseModel):
    """The site's location that sets the sun, and where it comes from: typed in Inputs (config.yaml holds the three values) or the
    weather file's LOCATION line (config.yaml holds none and the project has a file)."""
    latitude: float                     # degrees, north positive
    longitude: float                    # degrees, east positive
    time_zone: float                    # hours from UTC, standard time
    source: Literal["typed", "weather_file"]
    time_zone_origin: TimeZoneOrigin    # where a typed time zone came from (ProjectJson.time_zone_origin); "weather_file" for the file's
    nearest_city: NearestCityReply | None = None    # None when no listed city is within location_data.NAMED_AFTER_CITY_WITHIN_KM


class InputFilesReply(BaseModel):
    """The files of one input role after an upload or a removal."""
    role: str
    files: list[InputFileInfo]  # sorted by name
    joined_bounds: list[list[float]] | None   # [[xmin, ymin, zmin], [xmax, ymax, zmax]] of the joined max volume, whatever the role
    weather_location: str | None              # "<city>, <country>" from the weather file, None without one
    weather_latitude: float | None            # degrees north, negative in the southern hemisphere; None without a usable weather file
    site_location: SiteLocationReply | None   # None without a typed location and without a weather file
    weather_distance_km: float | None         # from the typed location to the weather file's; None without either
    weather_time_zone: float | None           # the weather file's time zone, hours from UTC; None without a usable weather file
    kept_as: str | None = None                # after a removal: the file's name under inputs/removed/<role>/, for an undo


class SitesRequest(BaseModel):
    """The whole list of a project's sites, as it is to be stored."""
    sites: list[SiteJson] = Field(max_length=200)


class ImportedOutline(BaseModel):
    """A closed outline of an imported file, placed in the model: its name ("" for none), its
    points [[x, y, z], ...] in the input files' coordinates, its plan area (m²) and its rise (m, its highest vertex above its lowest)."""
    name: str
    points: list[list[float]]
    area: float                 # the outline's area minus its holes'
    rise: float
    holes: list[list[list[float]]] = Field(default_factory=list)    # outlines of the file nested inside it


class OutlinesReply(BaseModel):
    """What an outline file holds: the file as kept (inputs/sites/), the unit it was read in, its outlines that can be sites, what was
    left out (one text each: "2 open polylines", "Plot 7: the outline crosses itself"), and, when the outlines lie more than 1 km
    from the other inputs in plan, how far (m); None otherwise."""
    file: str
    unit: str
    outlines: list[ImportedOutline]
    left_out: list[str]
    distance_from_inputs: float | None


class TerrainHeightsRequest(BaseModel):
    """Plan points [[x, y], ...] whose terrain heights are asked for."""
    points: list[list[float]] = Field(min_length=1, max_length=20000)

    @model_validator(mode="after")
    def _points_are_xy(self):
        if any(len(point) != 2 for point in self.points):
            raise ValueError("every point is [x, y]")
        return self


class TerrainHeightsReply(BaseModel):
    """The height of the top of the terrain at each point asked for; None where no terrain lies under it."""
    heights: list[float | None]


class PickedSurfacesRequest(BaseModel):
    """Picks on the surroundings to make a surface set from: a new set (*replace* None), named *name* or "Picked n", or the picked set
    stored as *replace*, whose picks they become."""
    picks: list[SurfacePick] = Field(min_length=1, max_length=500)
    name: str | None = Field(None, max_length=200)
    replace: str | None = None


class DrawnSurfaceRequest(BaseModel):
    """An outline drawn on the ground to make a surface set from: a new set (*replace* None), named *name* or "Ground n", or the
    drawn set stored as *replace*, whose outline it becomes."""
    outline: GroundOutline
    name: str | None = Field(None, max_length=200)
    replace: str | None = None


class RestoreRemovedInputRequest(BaseModel):
    """A removed input to add back: its name under inputs/removed/<role>/ and the name it is listed by again."""
    kept_as: str = Field(min_length=1, max_length=255)
    file_name: str = Field(min_length=1, max_length=255)


class RemovedInputsReply(BaseModel):
    """How many removed inputs the project folder keeps under inputs/removed/."""
    count: int


class SurfaceSetNameRequest(BaseModel):
    name: str = Field(max_length=200)


class SurfacePicksReply(BaseModel):
    picks: list[SurfacePick]


class CarvingUpdatesRequest(BaseModel):
    """Whether the app reruns the carving as its settings change."""
    on: bool


class MaxVolumeSourceRequest(BaseModel):
    source: MaxVolumeSource


class SiteOverlap(BaseModel):
    """Two sites whose areas in plan share more than a line: their indices in the list of sites, and whether
    the first lies wholly inside the second (so it could be the second's hole)."""
    first: int
    second: int
    inside: bool


class SitesReply(BaseModel):
    """What the maximum volume is made from, the sites, what the joined max volume came out as, and the sites that overlap."""
    source: MaxVolumeSource
    sites: list[SiteJson]
    joined_bounds: list[list[float]] | None     # of the joined max volume; None without one
    grid_plan: "GridPlanReply | None"           # the grid of the stored settings on it; None without a max volume
    heights: HeightsJson
    overlaps: list[SiteOverlap] = Field(default_factory=list)


class ProjectSummary(BaseModel):
    """One row of the start screen's project list."""
    name: str
    created: str                # ISO 8601, UTC
    modified: str               # ISO 8601, UTC: newest modification time of project.json and config.yaml
    mode: str
    example: str | None = None  # the example the project came from (examples.json name), None for other projects
    picture: str | None = None  # the fingerprint of the project's picture (project_pictures.py), None before it has one


class GridPlanReply(BaseModel):
    """The voxel grid a max volume and a voxel size would give, and the engine's limit for it."""
    resolution: int             # voxels per side
    voxel_size: float           # meters
    total_voxels: int
    extent: float               # side of the grid in meters
    budget_voxels: int          # the most voxels preprocessing can score
    # The scoring (preprocessing) of the project's last run, on this machine: its time summed over the criteria that are on, and the
    # voxels of its grid; None without one. The app scales the time by the voxel count for a rough estimate at another size.
    last_scoring_seconds: float | None = None
    last_scoring_voxels: int | None = None


ProjectsFolderSource = Literal["command_line", "preference", "default"]


class ProjectsFolderReply(BaseModel):
    """The folder the projects live in, where that choice came from, and whether the browser may change it now."""
    path: str
    source: ProjectsFolderSource
    can_change: bool            # false while a run is active
    folders_not_listed: list[str]   # folders that hold a project but have a name that a project may not have


class ProjectsFolderChoiceReply(BaseModel):
    """The answer to Change folder: the folder changed, the user cancelled, or the folder picker cannot open here."""
    status: Literal["changed", "cancelled", "unavailable"]
    path: str                   # the projects folder after the request
    problem: str | None         # why the picker is unavailable; None otherwise


class ProjectNotMoved(BaseModel):
    """A project that stayed in the earlier projects folder, or whose original did, and why."""
    name: str
    reason: str


class MoveProjectsReply(BaseModel):
    """The projects moved from the projects folder used before, and what went wrong for others."""
    moved: list[str]
    problems: list[ProjectNotMoved]


class ConfigReply(BaseModel):
    """The settings of a project after a save, without the paths and device the service owns."""
    settings: dict
    grid_plan: GridPlanReply | None     # None before a max volume is uploaded


class CriterionSettingsReply(BaseModel):
    """The settings of one criterion with the shared ones, without the paths and device the service owns."""
    criterion_id: str
    settings: dict


class FieldErrorReply(BaseModel):
    """One invalid setting, read from an errors.ConfigFieldError."""
    model_config = ConfigDict(from_attributes=True)

    field: str | None           # None for a check that involves several settings
    message: str
    # What the app says the problem by, in place of reading the message (errors.ConfigFieldError)
    code: str = ""
    settings: list[str] = []
    values: dict[str, int | str] = {}


class ConfigErrorReply(BaseModel):
    """The body of a rejected settings save."""
    field_errors: list[FieldErrorReply]
    grid_plan: GridPlanReply | None     # the rejected plan when the error is the voxel budget
    criterion: str | None = None        # the id of the criterion whose settings are invalid (a run start, a criterion change); None for shared ones


class KeptVolumeSummary(BaseModel):
    """What a base height kept (thresholding's kept_volume): never carved, and what the carving decided above it."""
    volume_m3: float                    # the kept voxels
    score_mass_share: float             # their share of the obstruction score of the maximum volume
    decided_volume_m3: float            # the voxels above the base (the studied band)
    decided_volume_kept_m3: float       # of those, the ones kept: what is built above the base


class ViewKeptFigures(BaseModel):
    """The view kept of some test points of a view criterion: now and at the start, and the points with a view and without one left."""
    view_kept: float | None             # the open weight now over that on an empty site, 0 to 1; None when no point sees a region
    view_kept_start: float | None       # the same before the carving step
    points_with_view: int               # the points that see a region on an empty site
    points_without_view_left: int       # of those, the ones that see none now


class ViewRegionKept(ViewKeptFigures):
    name: str


class ViewHeightBandKept(ViewKeptFigures):
    from_m: float                       # heights above the lowest test point
    to_m: float


class ViewCurvePoint(BaseModel):
    value: float                        # a height in metres, or a share of the view kept, by ViewCurve.against
    view_kept: float
    volume_kept: float                  # share of the voxels the criterion started with


class ViewCurve(BaseModel):
    """The view and the volume kept at each candidate cutoff of a view threshold rule, and the cutoff chosen."""
    against: Literal["height_m", "view_kept"]
    points: list[ViewCurvePoint]
    chosen: float                       # the height or the share asked for
    before_slope_limit: bool            # true when a slope limit applied after the cut, so the final mask keeps less


class ViewCountedPoints(BaseModel):
    """Under view_from_height: the test points at or above the height, counted, and the view they keep."""
    from_m: float
    points: int
    view_kept: float | None


class ViewKeptSummary(ViewKeptFigures):
    """What thresholding reports for a view criterion: the view kept overall, per region and per height band. For a criterion
    looking at targets each region is a target, and the view kept is the share of the target surface still seen."""
    looks_at: ViewLookAt = "features"
    regions: list[ViewRegionKept]
    by_height: list[ViewHeightBandKept]
    counted: ViewCountedPoints | None = None    # under view_from_height: the test points counted from the height; None otherwise
    curve: ViewCurve | None = None      # under the two threshold rules: the view and volume kept at each cutoff; None otherwise


class ViewCellsSummary(BaseModel):
    """What preprocessing reports for a view criterion: how its regions were cut into cells."""
    regions: list[str]                  # the region names
    cells: int
    cell_deg: float                     # the cell size used, in degrees
    cell_deg_wanted: float | None = None    # the size asked for, only when the cells were made larger to stay within the cell limit
    protect_hidden_views: bool
    viewpoint: Literal["surface", "standing"] | None = None     # where the sight lines start; None from an older run
    person_height_m: float | None = None    # standing: the eyes above the test surface
    points_top_m: float | None = None   # the height of the highest test point above the lowest one
    points_lowest_z: float | None = None    # the z of the lowest test point in the model's coordinates; None from an older run


class ViewTargetsSummary(BaseModel):
    """What preprocessing reports for a view criterion looking at targets: the targets and how they were sampled."""
    targets: list[str]                  # the target names, in the order of the run
    samples: int
    spacing: float                      # metres between samples
    spacing_wanted: float | None = None     # the spacing asked for (one voxel), only when the samples were spread to stay within the limit
    protect_hidden_views: bool
    viewpoint: Literal["surface", "standing"] | None = None     # where the sight lines start; None from an older run
    person_height_m: float | None = None    # standing: the eyes above the test surface
    points_top_m: float | None = None   # the height of the highest test point above the lowest one
    points_lowest_z: float | None = None    # the z of the lowest test point in the model's coordinates


class PerformanceCurvePoint(BaseModel):
    cutoff: float
    performance: float                  # as PerformanceSummary.performance and volume, at the cutoff
    volume: float


class PerformanceCurve(BaseModel):
    """The performance and the volume at each candidate cutoff, ascending, and the cutoff taken, which can lie between two of them."""
    points: list[PerformanceCurvePoint]
    chosen_cutoff: float
    includes_slope_limit: bool          # false when the curve is of the masks before the slope limit


class PerformanceSummary(BaseModel):
    """What thresholding reports for a weighted criterion: what reaches the test surfaces and the volume left. The shares are 0 to 1."""
    metric: str                         # the check metric of the mode (check_settings.DEFAULT_CHECK_METRIC)
    unit: str                           # of empty, before and now, which are means over the test points
    empty: float                        # on an empty site
    before: float                       # with the volume the criterion received
    now: float                          # with what its carving left
    performance: float                  # now over empty
    performance_before: float           # before over empty
    asked: float | None = None          # the share asked for; None when the cutoff was given, or not reported (an older run)
    outcome: Literal["reached", "already_there", "not_reached"] | None = None   # of the share asked; None without one
    volume: float                       # the kept voxels over those of the maximum volume
    volume_of_received: float           # the kept voxels over those the criterion received
    slope_limit_volume: float | None = None     # the voxels the slope limit took over those of the maximum volume; None: not reported
    points: int                         # the test points
    curve: PerformanceCurve | None


class CarvingSummary(BaseModel):
    """The numbers thresholding reports for the run summary of the carving screen."""
    threshold_value: float
    voxels_occupied: int                # the filled voxels the criterion received: what the previous criterion kept, the maximum volume's for the first
    # The filled voxels of the maximum volume, which every criterion of a chain shares; None: not reported (a carving of an earlier version)
    voxels_max_volume: int | None = None
    voxels_kept: int
    voxels_removed: int
    retention_pct: float
    carve_above_extra_voxels_removed: int
    slope_limit_extra_voxels_removed: int
    kept_volume: KeptVolumeSummary | None = None     # with a base height only
    view: ViewKeptSummary | None = None              # the view mode only
    performance: PerformanceSummary | None = None    # the other weighted modes only; None when thresholding reported none
    performance_measure_missing: bool = Field(False, description=(
        "Whether the criterion's analysis lacks the performance measure it would keep with the current settings, so that "
        "running the analysis again gives the performance. False when there is no performance for another reason."))


class EnvelopeSummary(BaseModel):
    """What exporting left for the envelope part of the envelope and massing screen and for Export."""
    mesh_file: str                      # the mesh in the run's exporting folder, in the format it was built in
    envelope_volume_m3: float | None    # the voxels the mesh was built from, after its cleanup; None when their size is not known


class MassingSummary(BaseModel):
    """The numbers massing reports for the run summary of the envelope and massing screen, and its mesh file for Export."""
    export_mesh_file: str               # the plates in the run's massing folder, in the format they were built in
    floor_area_m2_per_storey: list[float]
    total_floor_area_m2: float
    storeys_built: int


class CriterionCarvingSummary(BaseModel):
    """What one criterion that is on reports for the run summary: its carving, and the volume it started with and kept.

    A criterion whose thresholding has no output is listed too, with its numbers None, so the app can say it has not run yet.
    """
    id: str
    name: str
    colour: str                         # "#RRGGBB"
    mode: str
    carving: CarvingSummary | None      # None without thresholding output
    voxels_at_start: int | None         # the voxels it could carve: the previous criterion's kept voxels, the max volume's filled ones for the first
    volume_kept_m3: float | None        # its kept voxels times the voxel size cubed; None without a thresholding and a preprocessing manifest
    volume_removed_m3: float | None = None      # the voxels it started with minus those it kept, times the voxel size cubed; None when either is unknown
    view_cells: ViewCellsSummary | None = None  # the view mode looking at distant features: how its regions were cut into cells
    view_targets: ViewTargetsSummary | None = None  # the view mode looking at targets: the targets and their samples


class ChainSummary(BaseModel):
    """What the chain of criteria that are on kept, from the volumes of the criteria."""
    volume_after_each_m3: list[float]       # the volume each criterion kept, in chain order
    # the last criterion's kept volume over the filled volume of the maximum volume; None when that has no filled voxel
    share_of_max_volume_kept: float | None
    # The filled volume of the maximum volume, as the carvings report it (for carvings of an earlier version, the first listed criterion's
    # voxels at start); None when unknown
    max_volume_m3: float | None = None


class RunSummary(BaseModel):
    """What the finished stages of a run report; a part is None when its stage has no output.

    ``carving`` describes the last criterion that is on; ``criteria`` has every criterion that is on, in chain order.
    """
    carving: CarvingSummary | None
    envelope: EnvelopeSummary | None
    massing: MassingSummary | None
    criteria: list[CriterionCarvingSummary] = Field(default_factory=list)
    chain: ChainSummary | None = None   # None until every criterion that is on has thresholding output


class SkyDome(BaseModel):
    """The 145 Tregenza sky patches with the weight the run gave each."""
    directions: list[list[float]]   # unit vectors toward the patch centres, z up
    solid_angles: list[float]       # steradians
    weights: list[float]


class ViewSquaresOfFeature(BaseModel):
    """One region of a Views criterion's run: the feature it was written from, the squares that hold its cells and the share of each
    that the test points still see after carving."""
    feature_id: int | None              # the view feature the run wrote the region from; None when its record names none
    name: str                           # the feature's name now; the region's name in the run when the feature is gone
    squares: list[tuple[int, int]]      # (column, row) of the grid of view features
    still_seen: list[float | None]      # per square, open now over open on an empty site (0 to 1); None when no test point sees it then


class ViewSquaresResult(BaseModel):
    """What a Views criterion's carving still sees of each painted square, in the order of the run's regions."""
    features: list[ViewSquaresOfFeature]


class ViewTargetPatches(BaseModel):
    """One target of a Views criterion's run: the surface set it was written from, its samples' patches and the share of each that
    the test points still see after carving."""
    file: str | None                    # the surface set (file name) the run wrote the target from; None when its record names none
    name: str                           # the set's name now; the target's name in the run when the set is gone
    quads: list[list[list[float]]]      # per sample, the four corners [x, y, z] of its patch, in the model's coordinates
    still_seen: list[float | None]      # per sample, open now over open on an empty site (0 to 1); None when no test point sees it then


class ViewTargetsResult(BaseModel):
    """What a Views criterion's carving still sees of each target, in the order of the run's targets."""
    targets: list[ViewTargetPatches]


class SkippedSurface(BaseModel):
    """A test surface the sampling left out."""
    reason: Literal["degenerate", "non-planar", "no samples"]
    vertices: list[list[float]]     # three per triangle, in world coordinates


class SkippedSurfaces(BaseModel):
    """The test surfaces of a criterion's run that protect nothing, and how many there were in all."""
    surface_count: int
    surfaces: list[SkippedSurface]


class SunMarker(BaseModel):
    """The sun at one whole hour of the analysis period."""
    hour: int
    vector: list[float]             # unit vector toward the sun, in model coordinates


class SunPathDay(BaseModel):
    """The sun path of one day of the analysis period."""
    date: str                       # "12-21": month and day
    day_path: list[list[float]]     # sunrise to sunset every 10 minutes, both ends on the horizon (z = 0)
    period_path: list[list[float]]  # the daily analysis hours every 5 minutes, above the minimum altitude
    markers: list[SunMarker]


class SunPath(BaseModel):
    """The first and the last day of the analysis period; empty when the settings give no sun path."""
    days: list[SunPathDay]


class SunChartDay(BaseModel):
    """The sun's arc over one day of Simulate's sun path, above the horizon."""
    date: str                           # "06-21": month and day
    runs: list[list[list[float]]]       # unbroken stretches of unit vectors toward the sun, every 5 minutes


class SunHourLine(BaseModel):
    """Where the sun stands at one whole hour of local standard time through the year (its analemma), above the horizon."""
    hour: int
    runs: list[list[list[float]]]       # unbroken stretches, one point a week


class SunChart(BaseModel):
    """Simulate's sun path: the arcs of the equinox and the solstices, the hour lines, and the arc of the chosen day."""
    key_days: list[SunChartDay]
    hour_lines: list[SunHourLine]
    day: SunChartDay


class SunPosition(BaseModel):
    """The sun at one time, above the horizon."""
    date: str                           # "MM-DD"
    minute: int                         # of the day, local standard time
    vector: list[float]                 # unit vector toward the sun, model coordinates
    altitude: float                     # degrees above the horizon
    azimuth: float                      # degrees clockwise from true north


class SunPositions(BaseModel):
    """The sun above the horizon at the times of a range; a long range is sampled on every *day_step*-th day."""
    positions: list[SunPosition]
    days_sampled: int
    day_step: int
    step_minutes: int


class ColdPeriodDates(BaseModel):
    """Start and end of the cold period (inclusive); start after end wraps across the new year."""
    start_month: int
    start_day: int
    end_month: int
    end_day: int


class ColdPeriodReply(BaseModel):
    """The cold period of the project's weather file for a base temperature (cold_period.py)."""
    status: Literal["found", "none", "no_weather_file"]     # "none": no day of the year is cold enough
    period: ColdPeriodDates | None = None


class WarmUpState(BaseModel):
    """How far the background preparation of the compute device has come."""
    state: Literal["not_started", "running", "ready", "cpu", "failed"]     # "cpu": the CPU is used
    device_name: str | None = None      # the CUDA device as torch names it; None until known and on the CPU
    problem: str | None = None          # why the preparation failed
    # Whether torch sees a CUDA device. In state "cpu", False means there is none and True means the CPU was chosen
    # at launch (``usc ui --device cpu``) on a machine that has one. True when "ready"; None until known and when "failed".
    cuda_available: bool | None = None


class HealthReply(BaseModel):
    """The version of the running service and the state of the device preparation."""
    version: str
    warm_up: WarmUpState


class ModeInfo(BaseModel):
    """One carving mode as the new-project and settings screens describe it."""
    name: str
    description: str
    needs_epw: bool
    needs_period: bool
    sun_position_only: bool     # it reads only the location from the weather file, so a typed location serves in its place
    experimental: bool
    score_kind: Literal["weighted_sum", "violation_count"]
    weight_unit: str            # of the sky-patch weights
    score_unit: str             # of a voxel's score and of a score cutoff: "kWh", "m²", "m²·h"
    starting_values: dict       # the settings a new project of this mode starts with
    ignored_settings: list[str]     # the settings of other modes only: a stored one has no effect in this mode


class ExampleCriterion(BaseModel):
    """A criterion of an example after its first, in carving order."""
    name: str
    mode: str
    test_surfaces: list[str]    # file names in the example's folder; one may also be a test surface of an earlier criterion
    settings: dict = {}         # optional: its settings that differ from the starting values of its mode
    bypassed: bool = False      # optional: whether it starts switched off, for the person to switch on


class ExampleStudy(BaseModel):
    """A Simulate study of an example, not run yet: like one of its criteria (its metric, period and test surfaces, unless it names
    others), or of a metric of its own with that metric's starting settings and no test surfaces."""
    criterion: int | None = None    # the criterion it is like, counted from 1 in carving order
    metric: str | None = None       # or its metric, a key of check_settings.CHECK_METRICS
    settings: dict = {}         # optional: its settings that differ from that copy, such as what stands on the site
    name: str | None = None     # optional: its name, else it is named after its metric and period
    # optional: files of the example's criteria it is on, in place of those of the criterion; [] for none, when its settings sample
    # the faces of what stands on the site (sample_geometry) or the ground (surfaces_from)
    test_surfaces: list[str] | None = None

    @model_validator(mode="after")
    def _like_a_criterion_or_of_a_metric(self):
        if (self.criterion is None) == (self.metric is None):
            raise ValueError("a study of an example is like a criterion or of a metric: give one of the two")
        return self


class ExampleFeatureBand(BaseModel):
    """A rectangle of whole 2 degree squares of the horizon."""
    bearing_deg: tuple[int, int]    # from, to, clockwise from true north; even numbers, from below to
    altitude_deg: tuple[int, int]   # bottom, top; even numbers from -30 to 46


class ExampleDistantFeature(ExampleFeatureBand):
    """A distant feature of an example (view_features.py): a band of the horizon that Views criteria keep in view, and what is painted
    beside it, such as the upper part of a ridge."""
    name: str
    colour: str                 # "#" and six hexadecimal digits
    more_bands: list[ExampleFeatureBand] = []   # optional: further rectangles of the same feature
    criteria: list[int]         # the Views criteria that keep it in view, counted from 1 in carving order


class ExampleDrawnSurface(BaseModel):
    """A test surface of an example that is drawn on flat ground (ground_surfaces.py), not read from a file: the person can move
    and reshape it in the app with Edit outline."""
    name: str                   # the name the set is shown by
    points: list[tuple[float, float]]   # its outline in plan, in the input files' coordinates, not repeated at the end
    elevation_m: float = 0.0
    criteria: list[int]         # the criteria it is a test surface of, counted from 1 in carving order


class ExamplePickedSurface(BaseModel):
    """A test surface of an example picked on its context or its maximum volume (picked_surfaces.py): the person can change the picks
    in the app with Edit picks, and a wall picked on a site follows the site."""
    name: str                   # the name the set is shown by
    picks: list[SurfacePick]
    criteria: list[int]         # the criteria it is a test surface of, counted from 1 in carving order


class ExampleDrawnSite(BaseModel):
    """A site of an example (sites.py), drawn on flat ground: the person can move and reshape it in the app, and change its height."""
    name: str
    points: list[tuple[float, float]]   # its outline in plan, in the input files' coordinates, not repeated at the end
    elevation_m: float = 0.0


class ExampleProject(BaseModel):
    """One entry of example_projects/examples.json: an example project and the packaged files it is made of."""
    name: str                   # the folder under example_projects/
    title: str
    description: str            # one plain sentence for the start screen
    mode: str
    max_volume: list[str] = []  # file names in the example's folder; none when the maximum volume is made from drawn_sites
    drawn_sites: list[ExampleDrawnSite] = []    # the sites the maximum volume is made from, up to max_height_m
    max_height_m: float | None = None           # with drawn_sites: the max height of all of them, else a new project's
    test_surfaces: list[str]
    weather: bool               # whether the project gets the packaged weather file
    context: list[str] = []     # optional: existing surroundings
    terrain: list[str] = []     # optional
    base_height_m: float | None = None      # optional: nothing below this height above the maximum volume's lowest point is carved,
                                            # such as an existing building that gets storeys on top
    settings: dict = {}         # optional: settings of the project and its first criterion that differ from the starting values
    criterion_name: str | None = None               # optional: the name of the first criterion, else it is named after its mode
    more_criteria: list[ExampleCriterion] = []      # optional: the criteria that carve after the first
    studies: list[ExampleStudy] = []                # optional: the studies Simulate starts with
    distant_features: list[ExampleDistantFeature] = []   # optional: what its Views criteria keep in view
    drawn_test_surfaces: list[ExampleDrawnSurface] = []  # optional: test surfaces drawn on the ground
    picked_test_surfaces: list[ExamplePickedSurface] = []    # optional: test surfaces picked on the context or the maximum volume
    report_view: ReportViewJson | None = None       # optional: the view of the project report's pictures


class ExampleInfo(BaseModel):
    """One example as the start screen lists it."""
    name: str
    title: str
    description: str
    modes: list[str]            # of its criteria that are on, in carving order, each once
    needs_weather_file: bool    # a criterion reads weather data and the example comes without a file: the user adds one
    picture: str | None = None  # the fingerprint of its picture, None without one
    project: str | None = None  # the existing project made from this example (the most recently modified), None when there is none


# The mode of a new project, and the mode a project's settings return to when it carves further.
NEW_PROJECT_MODE = "time-based"


class CreateProjectRequest(BaseModel):
    """The body of a request to create a project."""
    name: str
    mode: str | None = None     # None: starts in NEW_PROJECT_MODE, with the mode to choose (ProjectJson.mode_to_choose)


class RenameProjectRequest(BaseModel):
    """The body of a request to rename a project."""
    new_name: str


class ConfigValuesRequest(BaseModel):
    """The body of a settings save: the settings as the browser holds them."""
    values: dict


class CreateCriterionRequest(BaseModel):
    """The body of a request to add a criterion: its mode, and optionally its name (default: from the mode and its test surface files)."""
    mode: str
    name: str | None = None


class UpdateCriterionRequest(BaseModel):
    """The body of a criterion change: what is not sent (or null) stays as it is."""
    name: str | None = None
    colour: str | None = None           # "#RRGGBB"
    bypassed: bool | None = None
    values: dict | None = None          # the criterion's settings as the browser holds them
    energy_weighted: bool | None = None     # Solar heating: count the hours by the typical building (CriterionEntry.energy_weighted)


class CriterionOrderRequest(BaseModel):
    """The body of a reorder: the id of every criterion once, in the new carving order."""
    ids: list[str]


class AddStudyRequest(BaseModel):
    """The body of a request to add a study: from a metric (its defaults), like a criterion (its metric, period, mode settings and files),
    or a view study of one kind."""
    metric: str | None = None
    from_criterion: str | None = None   # the id of a criterion
    view_from: Literal["surfaces", "building"] | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> "AddStudyRequest":
        if [self.metric, self.from_criterion, self.view_from].count(None) != 2:
            raise ValueError("Give one of a metric, a criterion to copy and a kind of view study.")
        return self


class UpdateStudyRequest(BaseModel):
    """The body of a study change: what is not sent stays as it is; target (or target_max) null means none."""
    name: str | None = None
    metric: str | None = None
    values: dict | None = None          # the metric's settings among studies.STUDY_SETTING_KEYS; they change those keys only
    target: float | None = Field(None, allow_inf_nan=False)
    target_max: float | None = Field(None, allow_inf_nan=False)


class ReorderStudiesRequest(BaseModel):
    """The body of a reorder of the studies: the id of every study once, in the new order."""
    ids: list[str]


class MetricInfo(BaseModel):
    """One metric the Simulate workspace can show, with what the page needs to offer it."""
    name: str
    label: str
    unit: str
    needs_epw: bool
    sun_position_only: bool             # it reads only the location from the weather file, so a typed location serves in its place
    available: bool                     # its inputs exist: the weather file when it needs one, or a typed location for sun_position_only; a painted distant feature for view_features
    default_settings: dict              # the period and the mode settings a new study of this metric starts with
    # The Envelope criterion that carves for this quantity, by the name its tile gives ("Solar heating" for Useful solar gains), when that
    # name differs from the metric's and one criterion has it as its metric; None otherwise
    criterion_label: str | None = None
    group: Literal["sun", "sky", "view"]    # "view": a metric of the view studies (StudyEntry.view_from), which take no other
    ladybug_name: str | None = None     # the view type of Ladybug's View Percent it follows


StudyState = Literal["current", "out_of_date", "not_run", "refused"]


class StudyWithState(BaseModel):
    """A study with the state of its last result (simulation.study_state)."""
    entry: StudyEntry
    # refused: it cannot run (reason says why); not_run: no result; out_of_date: a file or setting it was computed from changed
    state: StudyState
    reason: str | None = None
    # A view study: the share (0 to 1) of the area of its surfaces that is steeper than its standing_max_slope_deg, which suits a
    # facade or window and no standing person; None for another study or without a surface to read
    steep_share: float | None = None
    geometries: list[str] = Field(default_factory=list)    # the geometry of the last result: the one the study accounted for (max_volume, base_volume, envelope or massing), none for nothing


class StudiesReply(BaseModel):
    """The studies of a project with their state, and the metrics a study can show."""
    studies: list[StudyWithState]
    metrics: list[MetricInfo]


class StartRunRequest(BaseModel):
    """The body of a request to run: the stages whose results are wanted."""
    produce: list[str] = Field(default_factory=lambda: ["exporting"])     # the massing is built in Develop, on its own


class ProjectDetail(BaseModel):
    """Everything the browser needs when it opens a project."""
    name: str
    created: str                # ISO 8601, UTC
    modified: str               # ISO 8601, UTC
    example: str | None = None  # as in ProjectSummary: the app offers "Reset to the example" when it is set
    picture: str | None = None  # as in ProjectSummary
    settings: dict              # without the paths and device the service owns; the shared ones and those of one criterion (default: the first)
    inputs: dict[str, list[InputFileInfo]]      # role -> files, for every role
    joined_bounds: list[list[float]] | None     # as in InputFilesReply
    weather_location: str | None
    weather_latitude: float | None              # as in InputFilesReply
    site_location: SiteLocationReply | None     # as in InputFilesReply
    weather_distance_km: float | None           # as in InputFilesReply
    weather_time_zone: float | None             # as in InputFilesReply
    stage_status: StageStatusReply
    grid_plan: GridPlanReply | None             # of the stored settings, as a save would plan it; None without a max volume
    carving_chain: list[CarvingChainStep] = Field(default_factory=list)   # as in ProjectJson
    criteria: list[CriterionEntry] = Field(default_factory=list)          # the chain in carving order, bypassed criteria included
    criterion_status: dict[str, dict[str, StageState]] = Field(default_factory=dict)    # as stage_status.criteria
    mode_to_choose: bool = False    # as in ProjectJson
    carving_updates_itself: bool = True     # as in ProjectJson
    inspect_prompt_answered: bool = False   # as in ProjectJson
    report_view: ReportViewJson | None = None   # as in ProjectJson


class CancelRunReply(BaseModel):
    """Whether the run was stopped by this request; False when it had already ended."""
    cancelled: bool


class TypicalBuildingLibraryEntry(BaseModel):
    """A building of the typical building library: a built-in example (read-only) or one of the user's own."""
    id: str
    name: str
    group: str | None                   # an example's group, named by the source of its values; None for an own entry
    read_only: bool                     # true for the examples
    source: str | None                  # where an example's values come from; None for an own entry
    values: dict


class NewLibraryEntryRequest(BaseModel):
    """The body of Save as new: the name of the new own entry and its values."""
    name: str
    values: dict


class UpdateLibraryEntryRequest(BaseModel):
    """The body of a change of an own entry: a new name (rename), new values (Save to library), or both; an absent one stays."""
    name: str | None = None
    values: dict | None = None


class TypicalBuildingRequest(BaseModel):
    """The body of a save of the project's typical building: its values and, when given, the library entry they came from (null:
    from none). Left out, the entry the building came from stays."""
    values: dict
    library_id: str | None = None


class TypicalBuildingReply(BaseModel):
    """The typical building and the state of its weights; the numbers come from the weights file and are None without one."""
    values: dict | None                 # None while no building is chosen
    library_id: str | None              # the library entry the building came from
    library_name: str | None            # its name now, or the name kept when it is gone
    changed: bool                       # the values differ from the entry's; false when there is no entry
    # current: calculated for these values and weather file; out_of_date: for others; missing: never calculated; not_chosen: the
    # project has no building yet (choose one from the library)
    state: Literal["current", "out_of_date", "missing", "not_chosen"]
    heating_kwh_m2: float | None = None     # a conditioned room's heating demand in a year, kWh per m² of floor (older weights)
    cooling_kwh_m2: float | None = None     # its cooling demand
    underheating_kh: float | None = None    # the free-running room's degree-hours below the comfort band in a year, K·h
    overheating_kh: float | None = None     # its degree-hours above the band
    hours_below: int | None = None          # its hours below the band in a year
    hours_above: int | None = None          # its hours above the band
    counted_hours: int | None = None        # the hours with the sun up whose benefit weight is above 0.01


class TypicalBuildingWeightsReply(BaseModel):
    """The hourly weights of the typical building, 8,760 each from 1 January 0:00, to 3 decimals."""
    benefit: list[float]                # the share of an hour's sun that warms the room while below the comfort band, 0 to 1
    harm: list[float]                   # the share that warms it above the band, 0 to 1
    sun_up: list[int]                   # 1 for the hours with the sun above the horizon, 0 for the others


class TypicalBuildingProgressReply(BaseModel):
    """How far the calculation of the typical building's weights has come, from Calculate or from a run."""
    share_done: float | None            # 0 to 1, by the measured time of each step; None when no calculation is under way


class ErrorDetailReply(BaseModel):
    """The body of a request the service refuses with a message."""
    detail: str


class RunActiveReply(ErrorDetailReply):
    """The body of a request refused because a run is active (409).

    Other conflicts are 409 as well. They do not have `run_active`.
    """
    run_active: Literal[True] = True


class StoredFileChangedReply(ErrorDetailReply):
    """The body of a turn or a restore refused because the stored file is no longer the version Inspect read (409)."""
    stored_file_changed: Literal[True] = True


class MissingInputsReply(ErrorDetailReply):
    """The body of a run request that lacks input files."""
    missing_inputs: list[str]   # max_volume, "test_surfaces:<criterion id>" (a criterion that is on protects nothing), "criteria" (none is on), weather, typical_building (an energy-weighted criterion is on and none is chosen); context and terrain are optional
