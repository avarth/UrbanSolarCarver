"""Data models of the local web service.

The models describe three kinds of JSON: the files that the service stores in a
project folder, the requests and replies that it exchanges with the browser app,
and the list of packaged examples. Pydantic checks the data against them.

The command `npm run api-types` generates the TypeScript types of the app from
the models of the requests and replies, docstrings included. Run it after each
change of these models.

Contents
--------
- Stored files: `ProjectJson` is the content of project.json. The models above
  it describe its parts and the requests and replies that go with them.
- Stages and input files: their state, the inspection of the meshes, the site
  and its location.
- Projects and settings.
- Results of a run: `RunSummary` and its parts, the sky dome, the view that is
  kept, and the path of the sun.
- Facts about the engine: compute device and carving modes.
- Packaged examples: `ExampleProject` describes an entry of examples.json.
- Requests, metrics, studies, the whole project (`ProjectDetail`) and the
  typical building.
- Replies for requests that the service refuses.

Conventions
-----------
- Points are [x, y, z] in metres in the coordinates of the input files, with z
  up. Points in plan are [x, y].
- An outline or a hole is a list of corners. The first one is not repeated at
  the end.
- Bounds are [[x_min, y_min, z_min], [x_max, y_max, z_max]] in metres.
- Times of the clock that are stored are in UTC, in the form of ISO 8601. Dates
  of the year that are text are "MM-DD".
- The analysis period is the range of days of the year and hours of the day for
  which a mode or a metric is calculated.
- The time basis says how an hour of the day is meant: as standard time,
  daylight saving time or solar time.
- A digest is a short code that is calculated from data, such as the content of
  a file. Equal data give the same digest.
- Colours are "#RRGGBB".
- Shares lie between 0 and 1.

Background
----------
A carving run has four stages. Preprocessing calculates the score of each voxel.
Thresholding decides which voxels are carved. Exporting makes a mesh of the
envelope. Massing places floors in it.

The Background of carving.py explains maximum volume, context, voxel, mode, test
surface, test point, view region, view target and sample. That of
thresholding.py explains score, cutoff, criterion, chain, kept volume and empty
site. That of solar_check.py explains study, metric, envelope, massing and base
volume. A bypassed criterion is switched off for the runs.

Three modes are called here by their name in the app. Sun hours is the mode
`time-based`, Solar heating is `benefit` and Views is `view`.

An input role is the purpose of an input file: max_volume, test_surfaces,
context, terrain or weather. A surface set is a stored file of test surfaces.
Criteria and studies select their test surfaces from the sets of the project.
The sets that a Views criterion looks at are its view targets.

The service joins all mesh files of a role into one mesh for the engine. The
joined file of test surfaces holds the sets of one criterion or one study. View
targets are not joined.
"""
from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

COLOUR_PATTERN = re.compile(r"#[0-9A-Fa-f]{6}")


class StageRecord(BaseModel):
    """Settings and inputs that a completed stage was run with.

    The service compares the record with the project as it is now. If they
    differ, the result of the stage is out of date.

    Attributes
    ----------
    config : dict
        Settings of one criterion, together with those that all criteria share.
        For exporting and massing, this is the last criterion that is not
        bypassed.
    inputs_revision : int
        `ProjectJson.inputs_revision` at the start of the run.
    inputs_fingerprint : str or None
        Digest of the content of the joined maximum volume, context and terrain
        and of the weather file. None in records of older versions. Such records
        are compared by `inputs_revision`.
    inputs_fingerprint_without_weather : str or None
        The same without the weather file, for modes that do not read one. None
        in records of older versions.
    manifest_run_id : str
        `run_id` in the manifest that the stage wrote.
    test_surfaces_fingerprint : str or None
        Digest of the joined test surfaces of the criterion. None for exporting
        and massing.
    weights_key : str or None
        Key of the weights that the run used (see
        `TypicalBuildingEntry.calculated_key`). Only for the preprocessing of a
        criterion with `energy_weighted`.
    view_feature_ids : list of int or None
        Distant features that became the view regions of the run, in their
        order. With these ids, the app shows the regions under the present names
        of the features. Only for the preprocessing of a criterion that looks at
        features.
    view_targets_fingerprint : str or None
        Digest of the files of the view targets. Only for the preprocessing of a
        criterion that looks at targets.
    """
    config: dict
    inputs_revision: int
    inputs_fingerprint: str | None = None
    inputs_fingerprint_without_weather: str | None = None
    manifest_run_id: str
    test_surfaces_fingerprint: str | None = None
    weights_key: str | None = None
    view_feature_ids: list[int] | None = None
    view_targets_fingerprint: str | None = None


ViewLookAt = Literal["features", "targets"]


class CarvingChainStep(BaseModel):
    """Use of an exported envelope as the new maximum volume.

    Versions before 2026-10-26 had the command "carve further" for this. Chains
    of criteria have replaced it. Only old projects contain such records. The
    app shows their modes.

    Attributes
    ----------
    step : int
        Number of the step, from 1.
    mode : str
        Mode that the envelope was carved with.
    settings : dict
        Settings that the envelope was carved with.
    carved_on : str
        Time at which the envelope became the maximum volume.
    earlier_max_volume_files : list of str
        Files of the maximum volume before this step. They are kept in
        inputs/earlier_max_volumes/<step>/.
    max_volume_file : str
        Name of the envelope among the files of the maximum volume.
    """
    step: int
    mode: str
    settings: dict
    carved_on: str
    earlier_max_volume_files: list[str]
    max_volume_file: str


class CriterionEntry(BaseModel):
    """Demand for sun, sky or view at the test surfaces.

    It consists of a mode, test surfaces and settings. For example, the facades
    across the street must keep 80 % of the daylight that they have on an empty
    site. The service writes the criteria to config.yaml for the engine.

    Attributes
    ----------
    id : str
        Digits, because the id is also the name of a folder with results. An id
        is never used again.
    name : str
    named_by_user : bool
        False if the name is made from the mode and the surface sets.
    colour : str
    bypassed : bool
    test_surface_files : list of str
        File names of its surface sets.
    settings : dict
        Its own settings, without those that all criteria share and without the
        paths. In older projects it can still hold some shared ones (see
        `LIFTED_TO_SHARED` in criteria.py). If config.yaml lacks one of these,
        the value in the first criterion that is not bypassed is used.
    energy_weighted : bool
        If True, each hour counts with its weight from the typical building. If
        False, the outdoor temperature decides which hours count (setting
        `balance_temperature`). Only Solar heating uses it.
    view_feature_ids : list of int
        Distant features to keep in view, in their order. Only Views uses them.
    view_look_at : {'features', 'targets'}
        What a Views criterion looks at. The choices for the other kind stay
        stored for a later switch.
    view_target_files : list of str
        File names of the surface sets that are its view targets, in their
        order.
    """
    id: str = Field(pattern=r"^[0-9]+$")
    name: str
    named_by_user: bool = False
    colour: str
    bypassed: bool = False
    test_surface_files: list[str] = Field(default_factory=list)
    settings: dict = Field(default_factory=dict)
    energy_weighted: bool = False
    view_feature_ids: list[int] = Field(default_factory=list)
    view_look_at: ViewLookAt = "features"
    view_target_files: list[str] = Field(default_factory=list)


class TypicalBuildingEntry(BaseModel):
    """Room whose simulation gives the weight of each hour of sun.

    The weight says how much of the sun is useful for heating this room. All
    criteria with `energy_weighted` share the room of the project.
    simulated_weights.py explains the weights.

    Attributes
    ----------
    values : dict
        Values of the form in the app.
    library_id, library_name : str or None
        Entry of the library that the values came from. The name is the one at
        that time. None if they came from no entry.
    calculated_key : str or None
        Digest of what the last calculation of the weights used: the values, the
        weather file and a typed location. The weights are out of date if the
        present ones give another digest. None before the first calculation.
    """
    values: dict
    library_id: str | None = None
    library_name: str | None = None
    calculated_key: str | None = None


class StudyEntry(BaseModel):
    """Simulation that measures sun, sky or view at the test points.

    The test points lie on the surfaces that the user chooses. A study can
    compare the empty site with a building on it. The results are in the folder
    simulate/<id>.

    Attributes
    ----------
    id : str
        Digits. An id is never used again.
    name : str
    named_by_user : bool
        False if the name is made from the settings of the study.
    colour : str
    metric : str
        Quantity that the study measures, such as the sun hours or the sky view
        factor. Key of `CHECK_METRICS` in check_settings.py.
    view_from : {'surfaces', 'building'} or None
        Surfaces from which a view study looks. "surfaces" are the test surfaces
        and, if chosen, the context and the ground. "building" are the faces of
        the new building. None for a study of sun or sky. The value is fixed
        when the study is created.
    settings : dict
        Settings among `STUDY_SETTING_KEYS` in studies.py.
    target, target_max : float or None
        Lower and upper end of the colour scale, in the unit of the metric. They
        are not view targets. None for an end that the app chooses. The app also
        shows the share of the test points that reach `target`.
    test_surface_files : list of str
        File names of its surface sets.
    """
    id: str = Field(pattern=r"^[0-9]+$")
    name: str
    named_by_user: bool = False
    colour: str
    metric: str
    view_from: Literal["surfaces", "building"] | None = None
    settings: dict = Field(default_factory=dict)
    target: float | None = Field(None, allow_inf_nan=False)
    target_max: float | None = Field(None, allow_inf_nan=False)
    test_surface_files: list[str] = Field(default_factory=list)

    @field_validator("settings")
    @classmethod
    def _without_a_person_of_its_own(cls, settings: dict) -> dict:
        """Remove the height and slope limit of a standing person.

        They belong to the project since 2026-12-19. A value in an older study
        would replace that of the project.
        """
        return {key: value for key, value in settings.items() if key not in ("person_height_m", "standing_max_slope_deg")}

    @field_validator("settings")
    @classmethod
    def _terrain_is_the_ground(cls, settings: dict) -> dict:
        """Replace the surface source "terrain" of older studies by "ground".

        Since 2026-12-20 the ground of a study is the terrain, if there is one.
        """
        sources = settings.get("surfaces_from")
        if not isinstance(sources, list) or "terrain" not in sources:
            return settings
        return {**settings, "surfaces_from": sorted({"ground" if source == "terrain" else source for source in sources})}


class StoredFileRecord(BaseModel):
    """Size, time and digest of an input file when the service last read it.

    The service compares it with the file to find changes made in the project
    folder.

    Attributes
    ----------
    size : int
        Bytes.
    modified_ns : int
        Time of the last change, in nanoseconds since 1970.
    digest : str
        SHA-256 of the content, in hexadecimal digits.
    """
    size: int
    modified_ns: int
    digest: str


class ChangedFileNotice(BaseModel):
    """Notice of an input file that was changed in the project folder.

    The app shows it until the user dismisses it.

    Attributes
    ----------
    role, file_name : str
    noticed : str
        Time at which the service found the change.
    """
    role: str
    file_name: str
    noticed: str


MaxVolumeSource = Literal["mesh", "sites"]


class SiteOriginal(BaseModel):
    """Outline of an imported site before any change.

    The user can return to it.

    Attributes
    ----------
    file : str
        File in inputs/sites/ that the outline came from.
    points, holes : list
    """
    file: str = Field(min_length=1, max_length=255)
    points: list[list[float]] = Field(min_length=3, max_length=2000)
    holes: list[list[list[float]]] = Field(default_factory=list, max_length=50)


# Outline of a hole. It must lie inside the outline that it belongs to.
HoleRing = Annotated[list[list[float]], Field(min_length=3, max_length=2000)]


class SiteJson(BaseModel):
    """Piece of land with a height limit for the building volume on it.

    Attributes
    ----------
    name : str
    points : list of list of float
        Corners of the outline. Their z is the elevation of the ground.
    height : float
        Maximum height of this site in metres above its lowest corner, those of
        the holes included. Used if the sites have separate maximum heights (see
        `HeightsJson`).
    base_height : float or None
        Base height of this site in metres above its lowest corner. Used if the
        sites have separate base heights. None and 0 mean that there is none.
    original : SiteOriginal or None
        None for a site that was drawn in the app.
    holes : list of HoleRing
        Areas inside the outline that do not belong to the site.
    """
    name: str = Field(min_length=1, max_length=80)
    points: list[list[float]] = Field(min_length=3, max_length=2000)
    height: float = Field(gt=0, allow_inf_nan=False)
    base_height: float | None = Field(None, ge=0, allow_inf_nan=False)
    original: SiteOriginal | None = None
    holes: list[HoleRing] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _points_are_xyz(self):
        if any(len(point) != 3 for point in [*self.points, *(point for hole in self.holes for point in hole)]):
            raise ValueError("every point is [x, y, z]")
        return self


class ContextBlockJson(BaseModel):
    """Existing building drawn in the app as a block with a flat top.

    Attributes
    ----------
    name : str
    points : list of list of float
        Corners of the outline. Their z is the elevation of the ground.
    height : float
        Height of the top in metres above the lowest corner, those of the holes
        included.
    holes : list of HoleRing
        Courtyards.
    """
    name: str = Field(min_length=1, max_length=80)
    points: list[list[float]] = Field(min_length=3, max_length=2000)
    height: float = Field(gt=0, allow_inf_nan=False)
    holes: list[HoleRing] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _points_are_xyz(self):
        if any(len(point) != 3 for point in [*self.points, *(point for hole in self.holes for point in hole)]):
            raise ValueError("every point is [x, y, z]")
        return self


class ContextBlocksRequest(BaseModel):
    """All drawn blocks of the context, to replace the stored ones."""
    blocks: list[ContextBlockJson] = Field(max_length=500)


class ContextBlocksReply(BaseModel):
    """Drawn blocks of the context.

    `has_mesh` says whether the file with their mesh exists.
    """
    blocks: list[ContextBlockJson]
    has_mesh: bool


class HeightSetting(BaseModel):
    """Maximum height or base height of the sites.

    Attributes
    ----------
    for_all_sites : bool
        False if each site has a height of its own (see `SiteJson`).
    value : float or None
        Height for all sites, in metres.
    """
    for_all_sites: bool
    value: float | None = Field(None, ge=0, allow_inf_nan=False)


class HeightsJson(BaseModel):
    """Maximum height and base height of the sites.

    The part of the maximum volume below the base height is never carved.

    Attributes
    ----------
    max : HeightSetting
    base : HeightSetting
        If it is for all sites, a `value` of None or 0 means that there is no
        base height. A maximum volume from mesh files uses only `base.value`,
        also if `for_all_sites` is False. This height is measured from the
        lowest point of the mesh.
    """
    max: HeightSetting = Field(default_factory=lambda: HeightSetting(for_all_sites=False))
    base: HeightSetting = Field(default_factory=lambda: HeightSetting(for_all_sites=True))

    @model_validator(mode="after")
    def _max_for_all_has_a_value(self):
        if self.max.for_all_sites and self.max.value is None:
            raise ValueError("a max height for all sites needs a value")
        if self.max.value is not None and self.max.value <= 0:
            raise ValueError("a max height must be more than 0 m")
        return self


# Heights of a new project in metres: 50 for all sites, and no base height. A
# project.json without heights has the defaults of `HeightsJson` instead.
NEW_PROJECT_HEIGHTS = {"max": {"for_all_sites": True, "value": 50.0}, "base": {"for_all_sites": True, "value": 0.0}}


class ViewFeatureJson(BaseModel):
    """Distant feature, such as the sea or a mountain, painted on the horizon.

    It is a set of squares of 2 degrees by 2 degrees on a grid of bearing and
    altitude. It is so far away that its direction is the same from every test
    point. In a run of a Views criterion it becomes a view region.

    Attributes
    ----------
    id : int
    name : str
    colour : str
    squares : list of (int, int)
        Column and row of each square, counted from 0. The 180 columns go
        clockwise from true north. The 38 rows go up from an altitude of -30
        degrees.
    blocks_sun_and_sky : bool
        Whether the feature also blocks sun and sky at every test point.
    """
    id: int
    name: str = Field(min_length=1)
    colour: str
    squares: list[tuple[int, int]] = Field(default_factory=list)
    blocks_sun_and_sky: bool = False


class ViewFeaturesBody(BaseModel):
    """All distant features of a project, to replace the stored ones.

    Attributes
    ----------
    features : list of ViewFeatureJson
    eye_height_m : float or None
        Height from which the features are painted, in metres above the base of
        the maximum volume. If None, the app chooses a height, normally the
        middle of the test surfaces.
    """
    features: list[ViewFeatureJson]
    eye_height_m: float | None = Field(None, ge=0, allow_inf_nan=False)


class ViewFeaturesReply(BaseModel):
    """All distant features of a project.

    Attributes
    ----------
    features : list of ViewFeatureJson
    eye_height_m : float or None
        As in `ViewFeaturesBody`.
    next_id : int
        Id for the next new feature. Ids of deleted features are not used again.
    """
    features: list[ViewFeatureJson]
    eye_height_m: float | None
    next_id: int


class ViewFeaturePicksRequest(BaseModel):
    """Ids of the distant features that a Views criterion looks at, in order."""
    ids: list[int]


class ViewTargetPicksRequest(BaseModel):
    """What a Views criterion looks at.

    Attributes
    ----------
    look_at : {'features', 'targets'}
    files : list of str
        File names of the surface sets that are its targets, in order. They are
        stored also if `look_at` is "features".
    """
    look_at: ViewLookAt
    files: list[str]


class GroundOutline(BaseModel):
    """Outline of a horizontal test surface that faces up.

    Attributes
    ----------
    points : list of list of float
        Corners, all at the same elevation.
    holes : list of HoleRing
    """
    points: list[list[float]] = Field(min_length=3, max_length=2000)
    holes: list[HoleRing] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _points_are_xyz(self):
        if any(len(point) != 3 for point in [*self.points, *(point for hole in self.holes for point in hole)]):
            raise ValueError("every point is [x, y, z]")
        return self


class SurfacePick(BaseModel):
    """Flat part of the context or the maximum volume, chosen with a click.

    Attributes
    ----------
    point : list of float
        Point that was clicked. A point on the volume of a site moves with it
        when the site is changed.
    ray : list of float
        Direction from the viewer to the point. The side of the surface that the
        user saw becomes its front.
    on : {'context', 'max_volume'}
        Mesh that was clicked.
    """
    point: list[float] = Field(min_length=3, max_length=3)
    ray: list[float] = Field(min_length=3, max_length=3)
    on: Literal["context", "max_volume"] = "context"


class SurfaceSetJson(BaseModel):
    """Name and origin of a surface set.

    A set comes from an uploaded file, from picks or from one outline drawn on
    the ground.

    Attributes
    ----------
    name : str or None
        Name in the app. None for the file name without its extension.
    picks : list of SurfacePick or None
        None if the set does not come from picks.
    picks_lost : int
        Number of picks that found no face at the last attempt to build the set.
        If none found one, the set keeps its earlier file.
    outline : GroundOutline or None
        None if the set was not drawn.
    """
    name: str | None = None
    picks: list[SurfacePick] | None = None
    picks_lost: int = 0
    outline: GroundOutline | None = None


# Origin of the time zone in the location form of the app. If the user changes
# the longitude, the origin decides whether the time zone changes with it:
# "typed": entered by the user, or that of a city that the user chose. It stays.
# "estimated": calculated from the longitude.
# "nearest_city": from the city nearest to a point on the world map.
# "weather_file": copied from the weather file. It changes only if it was the
# whole-hour zone that the old longitude suggests.
# "weather_file_unchecked": copied from the weather file. The longitude was
# changed since and suggests another time zone.
TimeZoneOrigin = Literal["typed", "estimated", "weather_file", "weather_file_unchecked", "nearest_city"]


class BaseImageAlignment(BaseModel):
    """Position of the base image on the ground plane.

    Attributes
    ----------
    centre_x, centre_y : float
        Centre of the image in metres.
    metres_per_pixel : float
    turn_deg : float
        Rotation about the centre in degrees, clockwise from the y axis, seen
        from above.
    """
    centre_x: float = Field(allow_inf_nan=False)
    centre_y: float = Field(allow_inf_nan=False)
    metres_per_pixel: float = Field(gt=0, allow_inf_nan=False)
    turn_deg: float = Field(allow_inf_nan=False)


class BaseImageJson(BaseModel):
    """Map or plan that the app draws under the model.

    No result depends on it.

    Attributes
    ----------
    file_name : str
        Name of the file in inputs/base_image/.
    width_px, height_px : int
    alignment : BaseImageAlignment or None
        If None, the app calculates a position.
    opacity : float
    """
    file_name: str
    width_px: int
    height_px: int
    alignment: BaseImageAlignment | None = None
    opacity: float = Field(0.7, ge=0, le=1)


class BaseImageInfo(BaseImageJson):
    """Base image together with the version of its file.

    `version` changes with the stored file. The browser then loads the new
    image.
    """
    version: str


class BaseImageReply(BaseModel):
    """Base image of a project.

    Attributes
    ----------
    image : BaseImageInfo or None
        None if the project has none.
    kept_as : str or None
        After the image was removed or replaced, name of the old file in
        inputs/removed/base_image/.
    """
    image: BaseImageInfo | None
    kept_as: str | None = None


class BaseImageAlignmentRequest(BaseModel):
    """New position of the base image. If None, the app calculates one."""
    alignment: BaseImageAlignment | None


class BaseImageOpacityRequest(BaseModel):
    """New opacity of the base image."""
    opacity: float = Field(ge=0, le=1, allow_inf_nan=False)


class RestoreBaseImageRequest(BaseModel):
    """Removed or replaced base image to use again.

    Attributes
    ----------
    kept_as : str
        As in `BaseImageReply`.
    file_name : str
        Name that the image gets again.
    alignment : BaseImageAlignment or None
    opacity : float
    """
    kept_as: str
    file_name: str
    alignment: BaseImageAlignment | None
    opacity: float = Field(ge=0, le=1)


ViewCoordinate = Annotated[float, Field(allow_inf_nan=False)]


class ReportViewJson(BaseModel):
    """Camera for the 3D pictures of the project report.

    Attributes
    ----------
    position, target : tuple of float
        Place of the camera and the point that it looks at.
    """
    position: tuple[ViewCoordinate, ViewCoordinate, ViewCoordinate]
    target: tuple[ViewCoordinate, ViewCoordinate, ViewCoordinate]

    @model_validator(mode="after")
    def _looks_somewhere(self) -> "ReportViewJson":
        if self.position == self.target:
            raise ValueError("The view needs two different points: where it is seen from and what it looks at.")
        return self


class ReportViewRequest(BaseModel):
    """New camera for the report. None for the standard view."""
    view: ReportViewJson | None


# Number of the format of project.json. A version refuses a project with a
# higher number than its own, because it would misread some fields and drop
# unknown ones when it saves. A change such as a new field therefore needs a
# higher number. Raise it by 1 at the first such change after each release. A
# file without a number has format 1.
PROJECT_FORMAT = 1


class ProjectJson(BaseModel):
    """Content of project.json.

    `parse_project_json` reads it and first checks the format.

    Attributes
    ----------
    format_version : int
        See `PROJECT_FORMAT`.
    name : str
    created : str
    inputs_revision : int
        Number that rises when the maximum volume, the context, the terrain or
        the weather file changes.
    input_files : dict
        Number of triangles by role and file name. 0 for the weather file.
    stored_files : dict
        `StoredFileRecord` by role and file name.
    changed_files : list of ChangedFileNotice
    stage_records : dict
        `StageRecord` of exporting and massing. Both run with the settings of
        the last criterion that is not bypassed.
    example : str or None
        Example that the project was made from. None for other projects and in
        files of older versions.
    carving_chain : list of CarvingChainStep
        Steps of the former command "carve further", oldest first. The chain of
        criteria is in `criteria`.
    criteria : list of CriterionEntry
        In the order of carving.
    next_criterion_id : int
    criterion_records : dict
        `StageRecord` of preprocessing and thresholding, by criterion id and
        stage.
    studies : list of StudyEntry
    next_study_id : int
    typical_building : TypicalBuildingEntry or None
        None until one is chosen.
    mode_to_choose : bool
        True in a project that was created without a mode, until the user
        chooses one. Until then the first criterion has `NEW_PROJECT_MODE`.
    carving_updates_itself : bool
        Whether the app carves again after each change of a carving rule, such
        as the threshold. Other changes wait until the user starts a run.
    inspect_prompt_answered : bool
        Whether the user has answered the question to check the directions of
        the test surfaces. It is asked once per project.
    surface_sets : dict
        `SurfaceSetJson` by file name. A file that is missing here was uploaded.
    max_volume_source : {'mesh', 'sites'}
        Whether the maximum volume comes from mesh files or from the sites. The
        data of the other source is kept.
    sites : list of SiteJson
    context_blocks : list of ContextBlockJson
        Joined into the context together with its files.
    heights : HeightsJson
    view_features : list of ViewFeatureJson
    next_view_feature_id : int
    view_eye_height_m : float or None
        `eye_height_m` of `ViewFeaturesBody`. No result depends on it.
    time_zone_origin : str
        Where the time zone of the location came from (see `TimeZoneOrigin`). It
        is "typed" also if the project has no typed location.
    base_image : BaseImageJson or None
    report_view : ReportViewJson or None
        None for the standard view.
    """
    format_version: int = PROJECT_FORMAT
    name: str
    created: str
    inputs_revision: int = 1
    input_files: dict[str, dict[str, int]] = Field(default_factory=dict)
    stored_files: dict[str, dict[str, StoredFileRecord]] = Field(default_factory=dict)
    changed_files: list[ChangedFileNotice] = Field(default_factory=list)
    stage_records: dict[str, StageRecord] = Field(default_factory=dict)
    example: str | None = None
    carving_chain: list["CarvingChainStep"] = Field(default_factory=list)
    criteria: list[CriterionEntry] = Field(default_factory=list)
    next_criterion_id: int = 1
    criterion_records: dict[str, dict[str, StageRecord]] = Field(default_factory=dict)
    studies: list[StudyEntry] = Field(default_factory=list)
    next_study_id: int = 1
    typical_building: TypicalBuildingEntry | None = None
    mode_to_choose: bool = False
    carving_updates_itself: bool = True
    inspect_prompt_answered: bool = False
    surface_sets: dict[str, SurfaceSetJson] = Field(default_factory=dict)
    max_volume_source: MaxVolumeSource = "mesh"
    sites: list[SiteJson] = Field(default_factory=list)
    context_blocks: list[ContextBlockJson] = Field(default_factory=list)
    heights: HeightsJson = Field(default_factory=HeightsJson)
    view_features: list[ViewFeatureJson] = Field(default_factory=list)
    next_view_feature_id: int = 1
    view_eye_height_m: float | None = None
    time_zone_origin: TimeZoneOrigin = "typed"
    base_image: BaseImageJson | None = None
    report_view: ReportViewJson | None = None

    @model_validator(mode="before")
    @classmethod
    def _time_zone_origin_from_the_older_mark(cls, data):
        """Read the older field `time_zone_estimated`, if the file has it.

        True means "estimated". False means "typed".
        """
        if isinstance(data, dict) and "time_zone_origin" not in data and "time_zone_estimated" in data:
            older_mark = data["time_zone_estimated"]
            data = {key: value for key, value in data.items() if key != "time_zone_estimated"}
            data["time_zone_origin"] = "estimated" if older_mark is True else "typed"
        return data


StageState = Literal["current", "out_of_date", "missing"]


class InputFileChange(BaseModel):
    """Input file that was changed in the project folder or is missing from it.

    Attributes
    ----------
    role, file_name : str
    state : {'changed', 'missing'}
    noticed : str or None
        Time at which the service found the change. None for a missing file.
    """
    role: str
    file_name: str
    state: Literal["changed", "missing"]
    noticed: str | None = None


class InspectedFile(BaseModel):
    """Properties of an input mesh that the workspace Inspect shows.

    A body is a group of triangles that are connected by shared edges. In a file
    of test surfaces, each body is a test surface.

    Attributes
    ----------
    role, file_name : str
    triangle_count : int
    area_m2 : float
    bounds : list of list of float
    body_count : int
    closed_body_count : int
        Bodies without an open edge.
    surface_count : int or None
        Number of test surfaces. None for other roles.
    flippable : bool
        Whether the user can turn its surfaces to face the other way. False for
        other roles. Also False for a mesh that is closed as a whole, because
        the engine always turns its faces outward.
    original_kept : bool
        Whether a copy from before the surfaces were turned is kept.
    made_in_app : {'picked', 'drawn'} or None
        Origin of a set that was made in the app. Its surfaces cannot be turned,
        because the file is always built from the picks or the outline.
    not_flat_count, no_area_count, overlapping_count : int or None
        Test surfaces that a run leaves out because they are not flat, have no
        area or have triangles that overlap. None for other roles.
    problem : str or None
        Reason why the file cannot be read. The numbers are then 0 or None.
    version : str
        SHA-256 of the file. A request to change the file names this version and
        is refused if the file has changed. Empty if the file cannot be opened.
    """
    role: str
    file_name: str
    triangle_count: int
    area_m2: float
    bounds: list[list[float]]
    body_count: int
    closed_body_count: int
    surface_count: int | None = None
    flippable: bool = False
    original_kept: bool = False
    made_in_app: Literal["picked", "drawn"] | None = None
    not_flat_count: int | None = None
    no_area_count: int | None = None
    overlapping_count: int | None = None
    problem: str | None = None
    version: str = ""


class FacingIntoMassReply(BaseModel):
    """Test surfaces with their front inside an existing building.

    An example is a facade that was drawn the wrong way round. Its test points
    are always in shadow. A surface is listed if, for more than half of its
    area, the front is inside a building and the back is not. Areas that face up
    are not checked.

    Attributes
    ----------
    file_name : str
    version : str
        `InspectedFile.version` of the file that was checked.
    surface_count : int
        All surfaces of the file.
    surfaces : list of int
        Positions in the file of those with this fault, from 0, in ascending
        order.
    area_m2 : float
        Total area of those with this fault.
    masses : list of str
        The meshes that were checked. Empty if the project has no context.
    """
    file_name: str
    version: str
    surface_count: int
    surfaces: list[int]
    area_m2: float
    masses: list[Literal["context"]]


class TurnSurfacesRequest(BaseModel):
    """Test surfaces to turn so that they face the other way.

    Attributes
    ----------
    surfaces : list of int
        Their positions in the file, from 0, in the order of their first
        triangles.
    version : str
        `InspectedFile.version` of the file that the user saw.
    """
    surfaces: list[int] = Field(min_length=1)
    version: str = Field(min_length=1)


class RestoreOriginalRequest(BaseModel):
    """Request to undo the turning of test surfaces.

    `version` is the `InspectedFile.version` of the file to replace.
    """
    version: str = Field(min_length=1)


class InspectReply(BaseModel):
    """Input meshes of a project.

    They are sorted by role (maximum volume, test surfaces, context, terrain)
    and then by file name.
    """
    files: list[InspectedFile]


class StageStatusReply(BaseModel):
    """State of the results of a project.

    Attributes
    ----------
    stages : dict
        State of each stage. Preprocessing and thresholding get the worst state
        of all criteria that are not bypassed. If all are bypassed, these two
        stages are "missing". From worst to best, the states are "missing",
        "out_of_date" and "current".
    criteria : dict
        State of preprocessing and thresholding for each criterion that is not
        bypassed, by criterion id and stage.
    input_changes : list of InputFileChange
        The changed files come first.
    """
    stages: dict[str, StageState]
    criteria: dict[str, dict[str, StageState]] = Field(default_factory=dict)
    input_changes: list[InputFileChange] = Field(default_factory=list)


class StartRunReply(BaseModel):
    """Reply to a request for a carving run or a simulation.

    Attributes
    ----------
    status : {'started', 'up_to_date'}
    run_id : str or None
        None if nothing has to run.
    stages : list of str
        Stages that will run. For a simulation only "simulate".
    criterion_stages : dict
        Stages that will run for each criterion that is not bypassed. The list
        of a criterion can be empty. The dictionary is empty for a simulation or
        if nothing has to run.
    """
    status: Literal["started", "up_to_date"]
    run_id: str | None
    stages: list[str]
    criterion_stages: dict[str, list[str]] = Field(default_factory=dict)


class InputFileInfo(BaseModel):
    """Input file in the lists of the app.

    Attributes
    ----------
    name : str
    triangle_count : int
        0 for the weather file.
    shown_name : str or None
        Name of a surface set. None for other roles.
    picked : bool or None
        True for a surface set from picks, otherwise None.
    picks_lost : int or None
        As in `SurfaceSetJson`. None in place of 0.
    drawn : bool or None
        True for a surface set drawn on the ground, otherwise None.
    used_by : list of str or None
        Names of the criteria and then the studies whose test surfaces include
        the set. Criteria that only look at it as a view target are not named.
        None for other roles.
    """
    name: str
    triangle_count: int
    shown_name: str | None = None
    picked: bool | None = None
    picks_lost: int | None = None
    drawn: bool | None = None
    used_by: list[str] | None = None


class NearestCityReply(BaseModel):
    """City near the location of the project, from the list of the package.

    The app shows its name beside the coordinates.
    """
    name: str
    country: str
    distance_km: float


class SiteLocationReply(BaseModel):
    """Location for which the positions of the sun are calculated.

    Attributes
    ----------
    latitude, longitude : float
        Degrees, positive to the north and to the east.
    time_zone : float
        Difference between standard time and UTC in hours, positive to the east.
    source : {'typed', 'weather_file'}
        A typed location takes precedence over that of the weather file.
    time_zone_origin : str
        See `TimeZoneOrigin`. "weather_file" if `source` is the weather file.
    nearest_city : NearestCityReply or None
        None if no city of the list lies within 25 km.
    """
    latitude: float
    longitude: float
    time_zone: float
    source: Literal["typed", "weather_file"]
    time_zone_origin: TimeZoneOrigin
    nearest_city: NearestCityReply | None = None


class InputFilesReply(BaseModel):
    """Files of one role after a file was added or removed.

    Attributes
    ----------
    role : str
    files : list of InputFileInfo
        Sorted by name.
    joined_bounds : list of list of float or None
        Bounds of the joined maximum volume, also if `role` is another one. None
        without a maximum volume.
    weather_location : str or None
        City and country in the weather file.
    weather_latitude : float or None
        Degrees, positive to the north.
    site_location : SiteLocationReply or None
        None without a typed location and without a weather file.
    weather_distance_km : float or None
        Distance between the typed location and that of the weather file. None
        unless there are both.
    weather_time_zone : float or None
        Time zone in the weather file, in hours from UTC.
    kept_as : str or None
        Name of a removed file in inputs/removed/<role>/.
        `RestoreRemovedInputRequest` needs it to undo the removal.
    """
    role: str
    files: list[InputFileInfo]
    joined_bounds: list[list[float]] | None
    weather_location: str | None
    weather_latitude: float | None
    site_location: SiteLocationReply | None
    weather_distance_km: float | None
    weather_time_zone: float | None
    kept_as: str | None = None


class SitesRequest(BaseModel):
    """All sites of a project, to replace the stored ones."""
    sites: list[SiteJson] = Field(max_length=200)


class ImportedOutline(BaseModel):
    """Closed outline from an imported file that can be a site.

    Attributes
    ----------
    name : str
        Empty if the file gives none.
    points : list of list of float
        Corners. All outlines of the file are moved up or down together, to the
        lowest level of the stored sites. Without sites, to that of the context
        and the terrain.
    area : float
        Area in plan without the holes, in square metres.
    rise : float
        Height of the highest corner above the lowest, in metres.
    holes : list
        Outlines of the file that lie inside this one. An outline inside a hole
        is a separate site.
    """
    name: str
    points: list[list[float]]
    area: float
    rise: float
    holes: list[list[list[float]]] = Field(default_factory=list)


class OutlinesReply(BaseModel):
    """Outlines in an imported file that can be sites.

    Attributes
    ----------
    file : str
        Name of the file in inputs/sites/.
    unit : str
        Unit in which the file was read.
    outlines : list of ImportedOutline
    left_out : list of str
        One text for the user per item that was left out.
    distance_from_inputs : float or None
        Distance in plan to the other inputs in metres. None if it is 1 km or
        less, or if there are no other inputs.
    """
    file: str
    unit: str
    outlines: list[ImportedOutline]
    left_out: list[str]
    distance_from_inputs: float | None


class TerrainHeightsRequest(BaseModel):
    """Points in plan at which to read the elevation of the terrain."""
    points: list[list[float]] = Field(min_length=1, max_length=20000)

    @model_validator(mode="after")
    def _points_are_xy(self):
        if any(len(point) != 2 for point in self.points):
            raise ValueError("every point is [x, y]")
        return self


class TerrainHeightsReply(BaseModel):
    """Elevation of the terrain at each point of the request, in metres.

    None for a point outside the terrain in plan.
    """
    heights: list[float | None]


class PickedSurfacesRequest(BaseModel):
    """Picks to make a surface set from.

    Attributes
    ----------
    picks : list of SurfacePick
    name : str or None
        Name of a new set. None for "Picked" with a number.
    replace : str or None
        File name of a picked set that gets these picks. None for a new set.
    """
    picks: list[SurfacePick] = Field(min_length=1, max_length=500)
    name: str | None = Field(None, max_length=200)
    replace: str | None = None


class DrawnSurfaceRequest(BaseModel):
    """Outline on the ground to make a surface set from.

    Attributes
    ----------
    outline : GroundOutline
    name : str or None
        Name of a new set. None for "Ground" with a number.
    replace : str or None
        File name of a drawn set that gets this outline. None for a new set.
    """
    outline: GroundOutline
    name: str | None = Field(None, max_length=200)
    replace: str | None = None


class RestoreRemovedInputRequest(BaseModel):
    """Removed input file to add again.

    Attributes
    ----------
    kept_as : str
        As in `InputFilesReply`.
    file_name : str
        Name that the file gets again.
    """
    kept_as: str = Field(min_length=1, max_length=255)
    file_name: str = Field(min_length=1, max_length=255)


class RemovedInputsReply(BaseModel):
    """Number of removed files that are kept in inputs/removed/."""
    count: int


class SurfaceSetNameRequest(BaseModel):
    """New name of a surface set."""
    name: str = Field(max_length=200)


class SurfacePicksReply(BaseModel):
    """Picks that a surface set is built from."""
    picks: list[SurfacePick]


class CarvingUpdatesRequest(BaseModel):
    """New value of `ProjectJson.carving_updates_itself`."""
    on: bool


class MaxVolumeSourceRequest(BaseModel):
    """New value of `ProjectJson.max_volume_source`."""
    source: MaxVolumeSource


class SiteOverlap(BaseModel):
    """Two sites that overlap in plan.

    Attributes
    ----------
    first, second : int
        Their positions in the list of sites, from 0.
    inside : bool
        Whether the first site lies completely inside the second. It could then
        be a hole of the second.
    """
    first: int
    second: int
    inside: bool


class SitesReply(BaseModel):
    """Sites of a project and the maximum volume.

    Attributes
    ----------
    source : {'mesh', 'sites'}
        As `ProjectJson.max_volume_source`.
    sites : list of SiteJson
    joined_bounds : list of list of float or None
        Bounds of the joined maximum volume. None without one.
    grid_plan : GridPlanReply or None
        Voxel grid for the stored settings. None without a maximum volume or
        with settings that are not valid.
    heights : HeightsJson
    overlaps : list of SiteOverlap
    """
    source: MaxVolumeSource
    sites: list[SiteJson]
    joined_bounds: list[list[float]] | None
    grid_plan: "GridPlanReply | None"
    heights: HeightsJson
    overlaps: list[SiteOverlap] = Field(default_factory=list)


class ProjectSummary(BaseModel):
    """Project in the list of the start screen.

    Attributes
    ----------
    name : str
    created : str
    modified : str
        Time of the last change of project.json or config.yaml.
    mode : str
        Mode of the first criterion that is not bypassed. If all are bypassed,
        the mode of the first one. Empty if it cannot be read, for example in a
        project of a newer version.
    example : str or None
        Example that the project was made from.
    picture : str or None
        Identifier of the picture of the project. None without one.
    """
    name: str
    created: str
    modified: str
    mode: str
    example: str | None = None
    picture: str | None = None


class GridPlanReply(BaseModel):
    """Size of the cubic voxel grid around a maximum volume.

    Attributes
    ----------
    resolution : int
        Voxels along each side.
    voxel_size : float
        Metres.
    total_voxels : int
    extent : float
        Length of a side in metres.
    budget_voxels : int
        Largest number of voxels that preprocessing accepts.
    last_scoring_seconds, last_scoring_voxels : float, int, or None
        Duration of the last preprocessing in seconds and number of voxels in
        its grid. The duration is the sum over the criteria that are not
        bypassed. The app uses both to estimate the duration for another grid.
        None unless all these criteria have results.
    """
    resolution: int
    voxel_size: float
    total_voxels: int
    extent: float
    budget_voxels: int
    last_scoring_seconds: float | None = None
    last_scoring_voxels: int | None = None


ProjectsFolderSource = Literal["command_line", "preference", "default"]


class ProjectsFolderReply(BaseModel):
    """Folder that contains the projects.

    Attributes
    ----------
    path : str
    source : {'command_line', 'preference', 'default'}
        Where the choice of the folder came from.
    can_change : bool
        False during a run.
    folders_not_listed : list of str
        Folders with a project but with a name that is not allowed.
    """
    path: str
    source: ProjectsFolderSource
    can_change: bool
    folders_not_listed: list[str]


class ProjectsFolderChoiceReply(BaseModel):
    """Result of the dialog in which the user chooses the projects folder.

    Attributes
    ----------
    status : {'changed', 'cancelled', 'unavailable'}
    path : str
        Folder that is used after the request.
    problem : str or None
        Reason why the dialog is unavailable.
    """
    status: Literal["changed", "cancelled", "unavailable"]
    path: str
    problem: str | None


class ProjectNotMoved(BaseModel):
    """Project that could not be moved completely to the new projects folder.

    Either the project stayed in the old folder, or it was copied and its
    original could not be removed.
    """
    name: str
    reason: str


class MoveProjectsReply(BaseModel):
    """Result of moving the projects to the new projects folder.

    Attributes
    ----------
    moved : list of str
    problems : list of ProjectNotMoved
        A project that left its original behind is in both lists.
    """
    moved: list[str]
    problems: list[ProjectNotMoved]


class ConfigReply(BaseModel):
    """Settings after they were saved.

    Attributes
    ----------
    settings : dict
        Without the paths and the device. The service sets these itself.
    grid_plan : GridPlanReply or None
        None without a maximum volume.
    """
    settings: dict
    grid_plan: GridPlanReply | None


class CriterionSettingsReply(BaseModel):
    """Settings of one criterion together with the shared ones.

    Attributes
    ----------
    criterion_id : str
    settings : dict
        As in `ConfigReply`.
    """
    criterion_id: str
    settings: dict


class FieldErrorReply(BaseModel):
    """Fault in the settings.

    `ConfigFieldError` explains the attributes.
    """
    model_config = ConfigDict(from_attributes=True)

    field: str | None
    message: str
    code: str = ""
    settings: list[str] = []
    values: dict[str, int | str] = {}


class ConfigErrorReply(BaseModel):
    """Reply if settings are not valid.

    Attributes
    ----------
    field_errors : list of FieldErrorReply
    grid_plan : GridPlanReply or None
        The grid, if it has too many voxels.
    criterion : str or None
        Id of the criterion whose settings have the fault.
    """
    field_errors: list[FieldErrorReply]
    grid_plan: GridPlanReply | None
    criterion: str | None = None


class KeptVolumeSummary(BaseModel):
    """Figures of the kept volume and of the volume above it.

    In the app, the kept volume is the part of the maximum volume below the base
    height. Studies call this part the base volume.

    Attributes
    ----------
    volume_m3 : float
        Kept volume.
    score_mass_share : float
        Sum of the scores of the voxels in the kept volume, as a share of the
        sum over all voxels that the criterion received.
    decided_volume_m3 : float
        Volume above the base height that the criterion received.
    decided_volume_kept_m3 : float
        Part of `decided_volume_m3` that is left after carving.
    """
    volume_m3: float
    score_mass_share: float
    decided_volume_m3: float
    decided_volume_kept_m3: float


class ViewKeptFigures(BaseModel):
    """View that the test points keep.

    Attributes
    ----------
    view_kept : float or None
        The view after carving as a share of the view on an empty site. The
        Background of view_measure.py gives the formula. None if no test point
        has a view on an empty site.
    view_kept_start : float or None
        The same before this criterion carves.
    points_with_view : int
        Test points that have a view on an empty site.
    points_without_view_left : int
        Those of them that have none after carving.
    """
    view_kept: float | None
    view_kept_start: float | None
    points_with_view: int
    points_without_view_left: int


class ViewRegionKept(ViewKeptFigures):
    """View kept of one view region or view target."""
    name: str


class ViewHeightBandKept(ViewKeptFigures):
    """View kept of the test points between two heights.

    `from_m` and `to_m` are heights in metres above the lowest test point.
    """
    from_m: float
    to_m: float


class ViewCurvePoint(BaseModel):
    """View and volume that are left at one cutoff.

    Attributes
    ----------
    value : float
        Height in metres or view kept, as `ViewCurve.against` says.
    view_kept : float
    volume_kept : float
        Share of the voxels that the criterion received.
    """
    value: float
    view_kept: float
    volume_kept: float


class ViewCurve(BaseModel):
    """View and volume that are left at a series of cutoffs.

    Attributes
    ----------
    against : {'height_m', 'view_kept'}
        Quantity on the horizontal axis. "height_m" is the height of the rule
        `view_from_height`. "view_kept" belongs to the rule `view_kept`.
    points : list of ViewCurvePoint
    chosen : float
        Value that the user asked for, on the same axis.
    before_slope_limit : bool
        Whether a slope limit was applied afterwards. It can leave less volume
        and more view than the curve shows.
    """
    against: Literal["height_m", "view_kept"]
    points: list[ViewCurvePoint]
    chosen: float
    before_slope_limit: bool


class ViewCountedPoints(BaseModel):
    """Test points that the rule `view_from_height` counts.

    The rule carves the voxels that block a sight line of a test point at or
    above a height that the user gives.

    Attributes
    ----------
    from_m : float
        This height in metres above the lowest test point.
    points : int
        Number of test points at or above `from_m` that have a view on an empty
        site.
    view_kept : float or None
        View that these points keep. None if there are no such points.
    """
    from_m: float
    points: int
    view_kept: float | None


class ViewKeptSummary(ViewKeptFigures):
    """Result of thresholding for a Views criterion.

    Attributes
    ----------
    looks_at : {'features', 'targets'}
    regions : list of ViewRegionKept
        One item for each view region or target.
    by_height : list of ViewHeightBandKept
    counted : ViewCountedPoints or None
        Only for the rule `view_from_height`.
    curve : ViewCurve or None
        None if the user gave a cutoff, if no test point has a view on an empty
        site, or if there is nothing to carve.
    """
    looks_at: ViewLookAt = "features"
    regions: list[ViewRegionKept]
    by_height: list[ViewHeightBandKept]
    counted: ViewCountedPoints | None = None
    curve: ViewCurve | None = None


class ViewCellsSummary(BaseModel):
    """Result of preprocessing for a Views criterion with distant features.

    The view regions are divided into cells of equal angles.

    Attributes
    ----------
    regions : list of str
        Names of the features.
    cells : int
    cell_deg : float
        Width of a cell in degrees. Its height is half of that.
    cell_deg_wanted : float or None
        Width before the cells were enlarged to limit their number. None if they
        were not.
    protect_hidden_views : bool
        Whether views that the context already blocks count too.
    viewpoint : {'surface', 'standing'} or None
        Whether the sight lines start at the test points or at the eyes of a
        person who stands there. None for a run of an older version.
    person_height_m : float or None
        Height of the eyes above the test points. Only for a standing person.
    points_top_m : float or None
        Height of the highest test point above the lowest, in metres. Test
        points with weight 0 cannot be the highest, such as those on surfaces
        too steep for a standing person.
    points_lowest_z : float or None
        Z of the lowest test point. None for a run of an older version.
    """
    regions: list[str]
    cells: int
    cell_deg: float
    cell_deg_wanted: float | None = None
    protect_hidden_views: bool
    viewpoint: Literal["surface", "standing"] | None = None
    person_height_m: float | None = None
    points_top_m: float | None = None
    points_lowest_z: float | None = None


class ViewTargetsSummary(BaseModel):
    """Result of preprocessing for a Views criterion that looks at targets.

    Attributes
    ----------
    targets : list of str
        Names of the targets.
    samples : int
        Number of points on the targets to which the sight lines go.
    spacing : float
        Distance between the samples in metres.
    spacing_wanted : float or None
        Distance before it was enlarged to limit the number of samples. None if
        it was not.
    protect_hidden_views, viewpoint, person_height_m
        As in `ViewCellsSummary`.
    points_top_m, points_lowest_z
        As in `ViewCellsSummary`.
    """
    targets: list[str]
    samples: int
    spacing: float
    spacing_wanted: float | None = None
    protect_hidden_views: bool
    viewpoint: Literal["surface", "standing"] | None = None
    person_height_m: float | None = None
    points_top_m: float | None = None
    points_lowest_z: float | None = None


class PerformanceCurvePoint(BaseModel):
    """Performance and volume at one cutoff.

    Attributes
    ----------
    cutoff : float
    performance, volume : float
        As in `PerformanceSummary`.
    """
    cutoff: float
    performance: float
    volume: float


class PerformanceCurve(BaseModel):
    """Performance and volume at a series of cutoffs.

    Attributes
    ----------
    points : list of PerformanceCurvePoint
        In ascending order of the cutoff.
    chosen_cutoff : float
        Cutoff that was used. It can lie between two points. If the user gave
        it, it can also lie outside the curve.
    includes_slope_limit : bool
        False if the curve leaves out the effect of the slope limit.
    """
    points: list[PerformanceCurvePoint]
    chosen_cutoff: float
    includes_slope_limit: bool


class PerformanceSummary(BaseModel):
    """Sun or sky that reaches the test surfaces before and after carving.

    Attributes
    ----------
    metric : str
        Key of `CHECK_METRICS`.
    unit : str
        Unit of `empty`, `before` and `now`.
    empty, before, now : float
        Mean over the test points in three cases: on an empty site, before this
        criterion carves, and after it.
    performance, performance_before : float
        `now` and `before` as shares of `empty`.
    asked : float or None
        Performance that the user asked for. None if the user gave a cutoff or
        if the run is of an older version.
    outcome : {'reached', 'already_there', 'not_reached'} or None
        Whether the performance was reached, with a tolerance of 0.1 percentage
        points. "already_there" means that the cutoff did not have to carve.
        None if `asked` is None.
    volume, volume_of_received : float
        Voxels that are kept, as a share of the maximum volume and of those that
        this criterion received.
    slope_limit_volume : float or None
        Voxels that the slope limit carved, as a share of the maximum volume.
        None for a run of an older version.
    points : int
        Number of test points.
    curve : PerformanceCurve or None
    """
    metric: str
    unit: str
    empty: float
    before: float
    now: float
    performance: float
    performance_before: float
    asked: float | None = None
    outcome: Literal["reached", "already_there", "not_reached"] | None = None
    volume: float
    volume_of_received: float
    slope_limit_volume: float | None = None
    points: int
    curve: PerformanceCurve | None


class CarvingSummary(BaseModel):
    """Result of thresholding for one criterion.

    Attributes
    ----------
    threshold_value : float
        Cutoff that was used. For the rule `view_from_height`, its height in
        metres above the lowest test point.
    voxels_occupied : int
        Voxels that the criterion received.
    voxels_max_volume : int or None
        Voxels of the maximum volume. None for a run of an older version.
    voxels_kept, voxels_removed : int
    retention_pct : float
        `voxels_kept` as a percentage of `voxels_occupied`.
    carve_above_extra_voxels_removed, slope_limit_extra_voxels_removed : int
        Voxels that `carve_above` removed after the cutoff, and voxels that the
        slope limit removed after both.
    kept_volume : KeptVolumeSummary or None
        Only with a base height.
    view : ViewKeptSummary or None
        Only for Views.
    performance : PerformanceSummary or None
        Only for the other modes that measure a performance.
    performance_measure_missing : bool
        Whether preprocessing must run again before the performance can be
        given.
    """
    threshold_value: float
    voxels_occupied: int
    voxels_max_volume: int | None = None
    voxels_kept: int
    voxels_removed: int
    retention_pct: float
    carve_above_extra_voxels_removed: int
    slope_limit_extra_voxels_removed: int
    kept_volume: KeptVolumeSummary | None = None
    view: ViewKeptSummary | None = None
    performance: PerformanceSummary | None = None
    performance_measure_missing: bool = Field(False, description=(
        "Whether the criterion's analysis lacks the performance measure it would keep with the current settings, so that "
        "running the analysis again gives the performance. False when there is no performance for another reason."))


class EnvelopeSummary(BaseModel):
    """Result of exporting.

    Attributes
    ----------
    mesh_file : str
    envelope_volume_m3 : float or None
        Volume of the voxels that the mesh was made from. None if their size is
        not known.
    """
    mesh_file: str
    envelope_volume_m3: float | None


class MassingSummary(BaseModel):
    """Result of massing.

    `export_mesh_file` is the file name of the mesh with the floors.
    """
    export_mesh_file: str
    floor_area_m2_per_storey: list[float]
    total_floor_area_m2: float
    storeys_built: int


class CriterionCarvingSummary(BaseModel):
    """Results of one criterion.

    Attributes
    ----------
    id, name, colour, mode : str
    carving : CarvingSummary or None
        None if thresholding has no result. `voxels_at_start` and the volumes
        are then None too.
    voxels_at_start : int or None
        Voxels that the criterion received.
    volume_kept_m3, volume_removed_m3 : float or None
        Also None if preprocessing has no result, for example because it was
        cancelled when it ran again.
    view_cells : ViewCellsSummary or None
        Only for a Views criterion that looks at distant features.
    view_targets : ViewTargetsSummary or None
        Only for one that looks at targets.
    """
    id: str
    name: str
    colour: str
    mode: str
    carving: CarvingSummary | None
    voxels_at_start: int | None
    volume_kept_m3: float | None
    volume_removed_m3: float | None = None
    view_cells: ViewCellsSummary | None = None
    view_targets: ViewTargetsSummary | None = None


class ChainSummary(BaseModel):
    """Volumes that the criteria leave one after the other.

    Attributes
    ----------
    volume_after_each_m3 : list of float
        Volume that each criterion kept, in the order of carving.
    share_of_max_volume_kept : float or None
        Volume after the last criterion as a share of the maximum volume. None
        if the maximum volume has no voxels.
    max_volume_m3 : float or None
        Volume of the voxels of the maximum volume. For a run of an older
        version, the volume that the first criterion received. It is too small
        if another criterion came before it in that run.
    """
    volume_after_each_m3: list[float]
    share_of_max_volume_kept: float | None
    max_volume_m3: float | None = None


class RunSummary(BaseModel):
    """Results of all stages.

    A field is None if its stage has no result.

    Attributes
    ----------
    carving : CarvingSummary or None
        That of the last criterion that is not bypassed.
    envelope : EnvelopeSummary or None
    massing : MassingSummary or None
    criteria : list of CriterionCarvingSummary
        All criteria that are not bypassed, in the order of carving.
    chain : ChainSummary or None
        None if `volume_kept_m3` of one of these criteria is None, or if all
        criteria are bypassed.
    """
    carving: CarvingSummary | None
    envelope: EnvelopeSummary | None
    massing: MassingSummary | None
    criteria: list[CriterionCarvingSummary] = Field(default_factory=list)
    chain: ChainSummary | None = None


class SkyDome(BaseModel):
    """Values of the 145 sky patches of Tregenza.

    Attributes
    ----------
    directions : list of list of float
        Unit vectors to the centres of the patches.
    solid_angles : list of float
        Steradians.
    weights : list of float
        Weight of each patch in a run, or its value in a study.
    """
    directions: list[list[float]]
    solid_angles: list[float]
    weights: list[float]


class ViewSquaresOfFeature(BaseModel):
    """View kept of each square of a distant feature.

    Attributes
    ----------
    feature_id : int or None
        None if the record of the run does not name the feature.
    name : str
        Present name of the feature. If the feature was deleted or `feature_id`
        is None, its name in the run.
    squares : list of (int, int)
        As in `ViewFeatureJson`.
    still_seen : list of (float or None)
        View kept of each square. An item is None if no test point sees its
        square on an empty site.
    """
    feature_id: int | None
    name: str
    squares: list[tuple[int, int]]
    still_seen: list[float | None]


class ViewSquaresResult(BaseModel):
    """View kept of each distant feature that a Views criterion looks at."""
    features: list[ViewSquaresOfFeature]


class ViewTargetPatches(BaseModel):
    """View kept of each sample on a view target.

    Attributes
    ----------
    file : str or None
        File name of the surface set. None if the record of the run does not
        name it.
    name : str
        Present name of the set. If the set was deleted or `file` is None, its
        name in the run.
    quads : list
        Four corners of a square around each sample, for the drawing.
    still_seen : list of (float or None)
        View kept of each sample. An item is None if no test point sees its
        sample on an empty site.
    """
    file: str | None
    name: str
    quads: list[list[list[float]]]
    still_seen: list[float | None]


class ViewTargetsResult(BaseModel):
    """View kept of each target that a Views criterion looks at."""
    targets: list[ViewTargetPatches]


class SkippedSurface(BaseModel):
    """Test surface that a run left out.

    Attributes
    ----------
    reason : str
        "degenerate": it has no area. "non-planar": it is not flat.
        "overlapping": its triangles lie on each other. "no samples": it got no
        test point.
    vertices : list of list of float
        Three per triangle.
    """
    reason: Literal["degenerate", "non-planar", "overlapping", "no samples"]
    vertices: list[list[float]]


class SkippedSurfaces(BaseModel):
    """Test surfaces that a run left out for one criterion.

    `surface_count` is the number of all its test surfaces.
    """
    surface_count: int
    surfaces: list[SkippedSurface]


class SunMarker(BaseModel):
    """Direction of the sun at a full hour.

    `hour` is read in the time basis of the settings. `vector` is a unit vector
    to the sun in the axes of the model.
    """
    hour: int
    vector: list[float]


class SunPathDay(BaseModel):
    """Path of the sun on one day of the analysis period.

    The paths are lists of unit vectors to the sun.

    Attributes
    ----------
    date : str
    day_path : list of list of float
        From sunrise to sunset in steps of 10 minutes. The first and the last
        point lie on the horizon. If the sun does not set, the whole day. Empty
        if it does not rise.
    period_path : list of list of float
        The hours of the analysis period in steps of 5 minutes, without those in
        which the sun is below the minimum altitude.
    markers : list of SunMarker
        Every 2 hours of the period, or every 3 hours if it is longer than 8
        hours per day. Also without those below the minimum altitude.
    """
    date: str
    day_path: list[list[float]]
    period_path: list[list[float]]
    markers: list[SunMarker]


class SunPath(BaseModel):
    """Path of the sun on the first and the last day of the analysis period.

    One entry if they are the same day. Empty if the mode is not sun hours, or
    if the period or the location is missing.
    """
    days: list[SunPathDay]


class SunChartDay(BaseModel):
    """Path of the sun on one day of the year.

    `runs` are the parts of the path above the horizon, as unit vectors to the
    sun in steps of 5 minutes.
    """
    date: str
    runs: list[list[list[float]]]


class SunHourLine(BaseModel):
    """Positions of the sun at the same hour throughout the year (analemma).

    `runs` are the parts of the line above the horizon, as unit vectors to the
    sun in steps of 7 days. The hour is read in the time basis of the request.
    """
    hour: int
    runs: list[list[list[float]]]


class SunChart(BaseModel):
    """Diagram of the path of the sun for the workspace Simulate.

    Attributes
    ----------
    key_days : list of SunChartDay
        The March equinox and the two solstices.
    hour_lines : list of SunHourLine
    day : SunChartDay
        The day that the user chose.
    """
    key_days: list[SunChartDay]
    hour_lines: list[SunHourLine]
    day: SunChartDay


class SunPosition(BaseModel):
    """Position of the sun above the horizon at one time.

    Attributes
    ----------
    date : str
    minute : int
        Minute of the day in the time basis of the request.
    vector : list of float
        Unit vector to the sun in the axes of the model.
    altitude : float
        Degrees above the horizon.
    azimuth : float
        Degrees clockwise from true north.
    """
    date: str
    minute: int
    vector: list[float]
    altitude: float
    azimuth: float


class SunPositions(BaseModel):
    """Positions of the sun during a range of days and hours.

    Attributes
    ----------
    positions : list of SunPosition
    days_sampled : int
        Number of days that were used. A sum over `positions` divided by it is a
        mean per day.
    day_step : int
        1 if every day was used, 2 for every second day, and so on. It limits
        the number of positions.
    step_minutes : int
    """
    positions: list[SunPosition]
    days_sampled: int
    day_step: int
    step_minutes: int


class ColdPeriodDates(BaseModel):
    """First and last day of the cold period, both included.

    If the period runs over the new year, the first day is later in the calendar
    than the last day.
    """
    start_month: int
    start_day: int
    end_month: int
    end_day: int


class ColdPeriodReply(BaseModel):
    """Longest part of the year that is cold according to the weather file.

    `status` is "none" if no day counts as cold. cold_period.py explains when a
    day does.
    """
    status: Literal["found", "none", "no_weather_file"]
    period: ColdPeriodDates | None = None


class WarmUpState(BaseModel):
    """Progress of compiling the code that traces the rays.

    It is compiled for the compute device. This is the CPU or a graphics card of
    NVIDIA (CUDA device).

    Attributes
    ----------
    state : {'not_started', 'running', 'ready', 'cpu', 'failed'}
        "ready": the code is compiled for a CUDA device. "cpu": it is compiled
        for the CPU.
    device_name : str or None
        Name of the CUDA device. Only in the state "ready".
    problem : str or None
        Reason of a failure.
    cuda_available : bool or None
        Whether the computer has a usable CUDA device. True in the state "cpu"
        means that the user chose the CPU at the start. None if it is not known.
    """
    state: Literal["not_started", "running", "ready", "cpu", "failed"]
    device_name: str | None = None
    problem: str | None = None
    cuda_available: bool | None = None


class HealthReply(BaseModel):
    """Version of the service and state of the compute device."""
    version: str
    warm_up: WarmUpState


class ModeInfo(BaseModel):
    """Carving mode: what a carving protects, such as sun hours or a view.

    Attributes
    ----------
    name, description : str
    needs_epw, needs_period, sun_position_only, experimental : bool
        As in `ModeSpec`.
    score_kind, weight_unit, score_unit : str
        As in `ModeSpec`.
    starting_values : dict
        Settings of a new criterion with this mode.
    ignored_settings : list of str
        Settings that only other modes read.
    """
    name: str
    description: str
    needs_epw: bool
    needs_period: bool
    sun_position_only: bool
    experimental: bool
    score_kind: Literal["weighted_sum", "violation_count"]
    weight_unit: str
    score_unit: str
    starting_values: dict
    ignored_settings: list[str]


class ExampleCriterion(BaseModel):
    """Criterion of an example, other than the first.

    Attributes
    ----------
    name, mode : str
    test_surfaces : list of str
        File names in the folder of the example.
    settings : dict
        Settings that differ from the starting values of the mode.
    bypassed : bool
    """
    name: str
    mode: str
    test_surfaces: list[str]
    settings: dict = {}
    bypassed: bool = False


class ExampleStudy(BaseModel):
    """Study of an example.

    It is made either from a criterion or from a metric. A new project from the
    example has no results for it yet.

    Attributes
    ----------
    criterion : int or None
        Number of the criterion, from 1. The study gets the metric that fits its
        mode, its test surfaces and those of its settings that the metric reads.
    metric : str or None
        Key of a sun or sky metric in `CHECK_METRICS`.
    settings : dict
        Settings that differ from those of the criterion or from the defaults of
        the metric.
    name : str or None
        None for a name from the metric and the period.
    test_surfaces : list of str or None
        File names of its test surfaces, in place of those of `criterion`. They
        must belong to a criterion of the example. If None, the study keeps
        those of `criterion`. One made from a metric then has no test surfaces.
    """
    criterion: int | None = None
    metric: str | None = None
    settings: dict = {}
    name: str | None = None
    test_surfaces: list[str] | None = None

    @model_validator(mode="after")
    def _like_a_criterion_or_of_a_metric(self):
        if (self.criterion is None) == (self.metric is None):
            raise ValueError("a study of an example is like a criterion or of a metric: give one of the two")
        return self


class ExampleFeatureBand(BaseModel):
    """Rectangle on the grid of the distant features.

    Attributes
    ----------
    bearing_deg : (int, int)
        From and to, clockwise from true north. Even numbers from 0 to 360, the
        first one smaller. An area across north needs two rectangles.
    altitude_deg : (int, int)
        Bottom and top. Even numbers from -30 to 46.
    """
    bearing_deg: tuple[int, int]
    altitude_deg: tuple[int, int]


class ExampleDistantFeature(ExampleFeatureBand):
    """Distant feature of an example.

    Attributes
    ----------
    name, colour : str
    more_bands : list of ExampleFeatureBand
        Further rectangles of the feature.
    criteria : list of int
        Numbers of the Views criteria that look at it, from 1.
    """
    name: str
    colour: str
    more_bands: list[ExampleFeatureBand] = []
    criteria: list[int]


class ExampleDrawnSurface(BaseModel):
    """Test surface of an example that is drawn on the ground.

    Attributes
    ----------
    name : str
    points : list of (float, float)
        Corners in plan.
    elevation_m : float
    criteria : list of int
        Numbers of the criteria that use it, from 1.
    """
    name: str
    points: list[tuple[float, float]]
    elevation_m: float = 0.0
    criteria: list[int]


class ExamplePickedSurface(BaseModel):
    """Test surfaces of an example that are picked on other meshes.

    Attributes
    ----------
    name : str
    picks : list of SurfacePick
    criteria : list of int
        Numbers of the criteria that use them, from 1.
    """
    name: str
    picks: list[SurfacePick]
    criteria: list[int]


class ExampleDrawnSite(BaseModel):
    """Site of an example.

    Attributes
    ----------
    name : str
    points : list of (float, float)
        Corners in plan.
    elevation_m : float
        Elevation of the ground.
    """
    name: str
    points: list[tuple[float, float]]
    elevation_m: float = 0.0


class ExampleProject(BaseModel):
    """Template for a new project, delivered with the package.

    Attributes
    ----------
    name : str
        Also the name of its folder in example_projects/.
    title, description : str
        Texts of the start screen.
    mode : str
        Mode of the first criterion.
    max_volume : list of str
        File names in the folder of the example, as in all lists of files here.
    drawn_sites : list of ExampleDrawnSite
        If there are any, the maximum volume is made from them.
    max_height_m : float or None
        Maximum height of all sites. None for that of a new project.
    test_surfaces : list of str
        Files of the first criterion.
    weather : bool
        Whether the project gets the weather file of the package.
    context, terrain : list of str
    base_height_m : float or None
    settings : dict
        Settings of the project and of the first criterion that differ from the
        starting values.
    criterion_name : str or None
        Name of the first criterion. None for the name of its mode.
    more_criteria : list of ExampleCriterion
    studies : list of ExampleStudy
    distant_features : list of ExampleDistantFeature
    drawn_test_surfaces : list of ExampleDrawnSurface
    picked_test_surfaces : list of ExamplePickedSurface
    report_view : ReportViewJson or None
    """
    name: str
    title: str
    description: str
    mode: str
    max_volume: list[str] = []
    drawn_sites: list[ExampleDrawnSite] = []
    max_height_m: float | None = None
    test_surfaces: list[str]
    weather: bool
    context: list[str] = []
    terrain: list[str] = []
    base_height_m: float | None = None
    settings: dict = {}
    criterion_name: str | None = None
    more_criteria: list[ExampleCriterion] = []
    studies: list[ExampleStudy] = []
    distant_features: list[ExampleDistantFeature] = []
    drawn_test_surfaces: list[ExampleDrawnSurface] = []
    picked_test_surfaces: list[ExamplePickedSurface] = []
    report_view: ReportViewJson | None = None


class ExampleInfo(BaseModel):
    """Example in the list of the start screen.

    Attributes
    ----------
    name, title, description : str
    modes : list of str
        Modes of its criteria that are not bypassed, each once.
    needs_weather_file : bool
        Whether the user must add a weather file before a run.
    picture : str or None
        As in `ProjectSummary`.
    project : str or None
        Existing project that was made from this example. The one that was
        changed last if there are several.
    """
    name: str
    title: str
    description: str
    modes: list[str]
    needs_weather_file: bool
    picture: str | None = None
    project: str | None = None


# Mode of a new project until the user chooses one.
NEW_PROJECT_MODE = "time-based"


class CreateProjectRequest(BaseModel):
    """New project.

    If `mode` is None, the user chooses the mode later (see
    `ProjectJson.mode_to_choose`).
    """
    name: str
    mode: str | None = None


class RenameProjectRequest(BaseModel):
    """New name of a project."""
    new_name: str


class ConfigValuesRequest(BaseModel):
    """Settings to save, by name."""
    values: dict


class CreateCriterionRequest(BaseModel):
    """New criterion.

    If `name` is None, it is named after its mode.
    """
    mode: str
    name: str | None = None


class UpdateCriterionRequest(BaseModel):
    """Changes of a criterion.

    A field that is None or missing changes nothing. `values` replaces all its
    settings. A setting that is missing there gets the starting value of the
    mode. If `mode` is missing there, the criterion keeps its mode.
    """
    name: str | None = None
    colour: str | None = None
    bypassed: bool | None = None
    values: dict | None = None
    energy_weighted: bool | None = None


class CriterionOrderRequest(BaseModel):
    """Ids of all criteria in the new order."""
    ids: list[str]


class AddStudyRequest(BaseModel):
    """New study.

    Exactly one field must be given.

    Attributes
    ----------
    metric : str or None
        Key of a sun or sky metric in `CHECK_METRICS`. The study gets the
        default settings of the metric.
    from_criterion : str or None
        Id of a criterion. The study gets the metric that fits its mode, its
        test surfaces and those of its settings that the metric reads.
    view_from : {'surfaces', 'building'} or None
        Kind of a view study, as in `StudyEntry`.
    """
    metric: str | None = None
    from_criterion: str | None = None
    view_from: Literal["surfaces", "building"] | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> "AddStudyRequest":
        if [self.metric, self.from_criterion, self.view_from].count(None) != 2:
            raise ValueError("Give one of a metric, a criterion to copy and a kind of view study.")
        return self


class UpdateStudyRequest(BaseModel):
    """Changes of a study.

    A change of the metric or of a setting that affects the result removes the
    stored `target` and `target_max`. Apart from that, a field that is missing
    changes nothing. None for `target` or `target_max` removes the stored value.
    None in another field changes nothing.

    Attributes
    ----------
    name, metric : str or None
    values : dict or None
        Settings among `STUDY_SETTING_KEYS`. Settings that are not given stay.
        A new metric keeps only those that the old one has too. None for
        `sample_spacing` removes it.
    target, target_max : float or None
        As in `StudyEntry`.
    """
    name: str | None = None
    metric: str | None = None
    values: dict | None = None
    target: float | None = Field(None, allow_inf_nan=False)
    target_max: float | None = Field(None, allow_inf_nan=False)


class ReorderStudiesRequest(BaseModel):
    """Ids of all studies in the new order."""
    ids: list[str]


class MetricInfo(BaseModel):
    """Metric that a study can measure.

    Attributes
    ----------
    name, label, unit : str
    needs_epw, sun_position_only : bool
        As in `CheckMetric`.
    available : bool
        Whether the project has the inputs that the metric needs.
    default_settings : dict
        Settings of a new study with this metric. A view study can get further
        ones that depend on `view_from` or on the distant features of the
        project.
    criterion_label : str or None
        Name in the app of the mode that carves for the same quantity. None
        unless exactly one mode does and its name differs from `label`.
    group : {'sun', 'sky', 'view'}
    ladybug_name : str or None
        As in `CheckMetric`.
    """
    name: str
    label: str
    unit: str
    needs_epw: bool
    sun_position_only: bool
    available: bool
    default_settings: dict
    criterion_label: str | None = None
    group: Literal["sun", "sky", "view"]
    ladybug_name: str | None = None


StudyState = Literal["current", "out_of_date", "not_run", "refused"]


class StudyWithState(BaseModel):
    """Study with the state of its result.

    Attributes
    ----------
    entry : StudyEntry
    state : {'current', 'out_of_date', 'not_run', 'refused'}
        "refused" means that the study cannot run.
    reason : str or None
        Reason for "refused".
    steep_share : float or None
        Share of the area of its test surfaces that is too steep for a person to
        stand on. Only for a view study.
    geometries : list of str
        Building that stood on the site in the last result: max_volume,
        base_volume, envelope or massing. Results of older versions can have
        several. Empty without a result or if it is only for the empty site.
    """
    entry: StudyEntry
    state: StudyState
    reason: str | None = None
    steep_share: float | None = None
    geometries: list[str] = Field(default_factory=list)


class StudiesReply(BaseModel):
    """Studies of a project and the metrics that a study can measure."""
    studies: list[StudyWithState]
    metrics: list[MetricInfo]


class StartRunRequest(BaseModel):
    """Request for a carving run.

    `produce` names the stages whose results are wanted. Massing is not included
    by default, because the user starts it in the workspace Develop.
    """
    produce: list[str] = Field(default_factory=lambda: ["exporting"])


class ProjectDetail(BaseModel):
    """Settings, inputs and state of a project that the app opens.

    Attributes
    ----------
    name, created, modified, example, picture
        As in `ProjectSummary`.
    settings : dict
        Shared settings and those of the first criterion, as in `ConfigReply`.
    inputs : dict
        List of `InputFileInfo` for every role.
    joined_bounds, weather_location, weather_latitude, site_location
        As in `InputFilesReply`.
    weather_distance_km, weather_time_zone
        As in `InputFilesReply`.
    stage_status : StageStatusReply
    grid_plan : GridPlanReply or None
        As in `SitesReply`.
    carving_chain, criteria
        As in `ProjectJson`.
    criterion_status : dict
        The same as `stage_status.criteria`.
    mode_to_choose, carving_updates_itself, inspect_prompt_answered, report_view
        As in `ProjectJson`.
    """
    name: str
    created: str
    modified: str
    example: str | None = None
    picture: str | None = None
    settings: dict
    inputs: dict[str, list[InputFileInfo]]
    joined_bounds: list[list[float]] | None
    weather_location: str | None
    weather_latitude: float | None
    site_location: SiteLocationReply | None
    weather_distance_km: float | None
    weather_time_zone: float | None
    stage_status: StageStatusReply
    grid_plan: GridPlanReply | None
    carving_chain: list[CarvingChainStep] = Field(default_factory=list)
    criteria: list[CriterionEntry] = Field(default_factory=list)
    criterion_status: dict[str, dict[str, StageState]] = Field(default_factory=dict)
    mode_to_choose: bool = False
    carving_updates_itself: bool = True
    inspect_prompt_answered: bool = False
    report_view: ReportViewJson | None = None


class CancelRunReply(BaseModel):
    """Reply to a request to stop a run.

    `cancelled` is False if the run had already ended.
    """
    cancelled: bool


class TypicalBuildingLibraryEntry(BaseModel):
    """Building in the library of typical buildings.

    Attributes
    ----------
    id, name : str
    group : str or None
        Heading for the buildings from the same source. None for a building of
        the user.
    read_only : bool
        True for the buildings of the package.
    source : str or None
        Publication that the values come from. None for a building of the user.
    values : dict
    """
    id: str
    name: str
    group: str | None
    read_only: bool
    source: str | None
    values: dict


class NewLibraryEntryRequest(BaseModel):
    """New building for the library."""
    name: str
    values: dict


class UpdateLibraryEntryRequest(BaseModel):
    """Changes of a building of the user in the library.

    A field that is None or missing changes nothing.
    """
    name: str | None = None
    values: dict | None = None


class TypicalBuildingRequest(BaseModel):
    """New typical building of a project.

    Attributes
    ----------
    values : dict
    library_id : str or None
        Entry of the library that the values came from. None for no entry. If it
        is missing, the stored entry stays.
    """
    values: dict
    library_id: str | None = None


class TypicalBuildingReply(BaseModel):
    """Typical building of a project and the results of its calculation.

    Attributes
    ----------
    values : dict or None
        None until a building is chosen, or if the stored values are not valid
        in this version.
    library_id, library_name : str or None
        Entry of the library that the values came from. The name is the present
        one, or the stored one if the entry was deleted.
    changed : bool
        Whether the values differ from those of the entry. False if there is no
        entry or if it was deleted.
    state : {'current', 'out_of_date', 'missing', 'not_chosen'}
        State of the weights. "missing" means that they were not calculated or
        that their file cannot be read.
    heating_kwh_m2, cooling_kwh_m2 : float or None
        Energy demand per year and floor area. Only for weights of an older
        version. They come from a room with heating and cooling.
    underheating_kh, overheating_kh : float or None
        Degree-hours per year below and above the comfort band, in K·h. The band
        lies between the two set points of the room. Only for weights from a
        room without heating and cooling.
    hours_below, hours_above : int or None
        Hours per year below and above the comfort band, for the same room.
    counted_hours : int or None
        Hours with the sun above the horizon and a benefit weight above 0.01.
    """
    values: dict | None
    library_id: str | None
    library_name: str | None
    changed: bool
    state: Literal["current", "out_of_date", "missing", "not_chosen"]
    heating_kwh_m2: float | None = None
    cooling_kwh_m2: float | None = None
    underheating_kh: float | None = None
    overheating_kh: float | None = None
    hours_below: int | None = None
    hours_above: int | None = None
    counted_hours: int | None = None


class TypicalBuildingWeightsReply(BaseModel):
    """Weights of the typical building for each hour of the year.

    Each list has 8,760 values, beginning at midnight on 1 January.

    Attributes
    ----------
    benefit, harm : list of float
        Shares of one more watt-hour of sun. `benefit` is the share that saves
        heating or removes underheating. `harm` is the share that adds cooling
        or overheating. Rounded to 3 decimals.
    sun_up : list of int
        1 if the sun is above the horizon, otherwise 0.
    """
    benefit: list[float]
    harm: list[float]
    sun_up: list[int]


class TypicalBuildingProgressReply(BaseModel):
    """Progress of the calculation of the weights.

    `share_done` is None if no calculation is running.
    """
    share_done: float | None


class ErrorDetailReply(BaseModel):
    """Message with which the service refuses a request."""
    detail: str


class RunActiveReply(ErrorDetailReply):
    """Reply if a request is refused because of an active run.

    Its status code is 409. Other conflicts have the same code. Only this reply
    has the field `run_active`.
    """
    run_active: Literal[True] = True


class StoredFileChangedReply(ErrorDetailReply):
    """Reply if a file is not the version that the user saw in Inspect.

    Its status code is 409. It answers requests to turn test surfaces or to
    restore the original file.
    """
    stored_file_changed: Literal[True] = True


class MissingInputsReply(ErrorDetailReply):
    """Reply if inputs for a run are missing.

    Attributes
    ----------
    missing_inputs : list of str
        Any of these: "max_volume", "weather", "criteria" (all are bypassed),
        "test_surfaces:<criterion id>" and "typical_building".
    """
    missing_inputs: list[str]
