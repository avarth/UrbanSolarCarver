"""View features: sets of 2 degree squares on a grid of bearing and altitude, and how the engine reads them.

The grid has 180 columns (column c covers bearings 2c to 2c + 2 degrees clockwise from true north) and 38 rows (row r covers
altitudes -30 + 2r to -28 + 2r degrees); a square is ``(column, row)``. The engine cuts a region from outlines, so a feature is
written for it as rectangles, one outline each (``region_of_feature``), and a typed region is read back as squares
(``squares_inside``).

The features belong to the project (``ProjectJson.view_features``, saved whole by ``save_view_features``); a Views criterion picks
some (``CriterionEntry.view_feature_ids``, ``pick_view_features``) and config.yaml gives it their regions as ``view_regions``
(``criteria.engine_settings``). A feature the person ticks as blocking sun and sky is also written once at the top of config.yaml,
in ``sky_obstacles`` (``sky_obstacles_of``), whatever criteria pick it, and a study takes the same list. Projects made on the
branch of the Views mode stored typed regions in their criteria; ``features_from_typed_regions`` turns them into features when the
project is read.
"""
from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

import numpy as np

from ..errors import ConfigError, ConfigFieldError
from ..mode_registry import canonical_mode_name
from ..view_regions import outline_mask
from . import picked_surfaces
from .api_models import COLOUR_PATTERN, CriterionEntry, ProjectJson, ViewFeatureJson, ViewFeaturesBody, ViewFeaturesReply
from .project_names import ProjectError

SQUARE_DEG = 2
COLUMNS = 180
ROWS = 38
BOTTOM_DEG = -30
# The engine reads each corner of an outline within 180 degrees of the one before; a corner every 90 keeps a wide edge safe.
_WIDEST_STEP = 90
# How near a cell's recomputed centre lies to a square's edge, in degrees, for squares_of_cells to read it as on the edge.
EDGE_TOLERANCE_DEG = 1e-9
VIEW_MODE = "view"
# The setting a refusal about a criterion's features names, so the app's link opens the criterion's features.
VIEW_FEATURES_SETTING = "view_features"
NO_REGION_SENTENCE = "A Views criterion needs at least one feature with painted squares."
# The setting a refusal about a criterion's targets names, and the refusal of a criterion that looks at targets and picks none.
VIEW_TARGETS_SETTING = "view_targets"
NO_TARGET_SENTENCE = "Pick at least one nearby landmark."
# The colours the app's typed region list showed for a region without its own, by position: a typed region read as a feature keeps
# the colour it was seen in. The app's palette for new features is now in app/src/view_features/new_feature.ts; this copy serves only
# the reading of old projects and must not follow later changes of that palette.
TYPED_REGION_COLOURS = ("#e07a5f", "#3d85c6", "#81b29a", "#f2cc8f", "#9b72aa", "#e9c46a", "#5aa9a3", "#b5838d")


def refused_features(entries: list[ViewFeatureJson]) -> list[str]:
    """One plain sentence for each problem that stops *entries* from being stored; empty when they can be."""
    problems: list[str] = []
    seen_ids: set[int] = set()
    seen_names: set[str] = set()
    owner_of_square: dict[tuple[int, int], str] = {}
    for entry in entries:
        if entry.id < 1:
            problems.append(f"The distant feature {entry.name} has a number below 1.")
        elif entry.id in seen_ids:
            problems.append(f"Two distant features have the same number, {entry.id}.")
        seen_ids.add(entry.id)
        key = entry.name.casefold()
        if key in seen_names:
            problems.append(f"Two distant features are called {entry.name}; give each its own name.")
        seen_names.add(key)
        if COLOUR_PATTERN.fullmatch(entry.colour) is None:
            problems.append(f"The colour of the distant feature {entry.name} is not written as # and six hexadecimal digits.")
        own: set[tuple[int, int]] = set()
        for square in entry.squares:
            column, row = square
            if not (0 <= column < COLUMNS and 0 <= row < ROWS):
                problems.append(f"The distant feature {entry.name} has a square outside the grid.")
                continue
            if square in own:
                problems.append(f"The distant feature {entry.name} lists the same square twice.")
            elif square in owner_of_square:
                problems.append(f"A square is in both {owner_of_square[square]} and {entry.name}; a square belongs to one feature.")
            own.add(square)
            owner_of_square.setdefault(square, entry.name)
    return problems


def _runs_of_columns(columns: set[int]) -> list[tuple[int, int]]:
    """The runs of neighbouring columns as (first column, length); a run may pass column 179 to column 0."""
    if len(columns) == COLUMNS:
        return [(0, COLUMNS)]
    runs = []
    for column in sorted(columns):
        if (column - 1) % COLUMNS in columns:
            continue
        length = 1
        while (column + length) % COLUMNS in columns:
            length += 1
        runs.append((column, length))
    return runs


def rectangles_of_squares(squares: Sequence[tuple[int, int]]) -> list[tuple[float, float, float, float]]:
    """The squares as rectangles ``(from_deg, to_deg, bottom_deg, top_deg)``, ``0 <= from < 360`` and ``from < to <= from + 360``.

    Each run of neighbouring columns in a row is one rectangle; equal runs on rows one above the other are joined. Sorted by
    bottom, then from.
    """
    rows: dict[int, set[int]] = {}
    for column, row in squares:
        rows.setdefault(row, set()).add(column)
    open_runs: dict[tuple[int, int], list[int]] = {}      # (first column, length) -> [first row, last row]
    done: list[tuple[tuple[int, int], int, int]] = []
    for row in sorted(rows):
        runs = _runs_of_columns(rows[row])
        for key in [key for key, span in open_runs.items() if span[1] != row - 1 or key not in runs]:
            done.append((key, *open_runs.pop(key)))
        for key in runs:
            if key in open_runs:
                open_runs[key][1] = row
            else:
                open_runs[key] = [row, row]
    done.extend((key, *span) for key, span in open_runs.items())
    rectangles = [(float(SQUARE_DEG * column), float(SQUARE_DEG * (column + length)),
                   float(BOTTOM_DEG + SQUARE_DEG * first), float(BOTTOM_DEG + SQUARE_DEG * (last + 1)))
                  for (column, length), first, last in done]
    return sorted(rectangles, key=lambda rectangle: (rectangle[2], rectangle[0]))


def outline_of_rectangle(from_deg: float, to_deg: float, bottom_deg: float, top_deg: float) -> list[list[float]]:
    """The bottom edge forward, then the top edge back, with a corner at least every 90 degrees on both edges.

    A *to_deg* that is a different number from *from_deg* but the same bearing (0 and 360) is the whole horizon.
    """
    turn = round((to_deg - from_deg) % 360, 10)
    width = 360.0 if turn == 0 and to_deg != from_deg else turn
    steps = max(1, math.ceil(width / _WIDEST_STEP))
    bearings = [round(from_deg + width * index / steps, 10) for index in range(steps + 1)]
    return ([[bearing, float(bottom_deg)] for bearing in bearings]
            + [[bearing, float(top_deg)] for bearing in reversed(bearings)])


def outlines_of_feature(feature: ViewFeatureJson) -> list[list[list[float]]]:
    """One outline for each rectangle of the squares of *feature*; the engine cuts a view region and a sky obstacle from these."""
    return [outline_of_rectangle(*rectangle) for rectangle in rectangles_of_squares(feature.squares)]


def region_of_feature(feature: ViewFeatureJson) -> dict[str, Any] | None:
    """The engine's view region of *feature* (one outline per rectangle, no "starts at" and no level: a feature is taken as far
    away), or None for a feature without squares."""
    if not feature.squares:
        return None
    return {
        "name": feature.name,
        "outlines": outlines_of_feature(feature),
        "colour": feature.colour,
    }


def sky_obstacles_of(features: Sequence[ViewFeatureJson]) -> list[dict[str, Any]]:
    """The band obstacles the engine reads from *features*: one for each ticked feature that has squares, in the order of the
    features, with its name and one outline per rectangle. Empty when no feature is ticked."""
    return [{"name": feature.name,
             "outlines": outlines_of_feature(feature)}
            for feature in features if feature.blocks_sun_and_sky and feature.squares]


def regions_of_picks(features: list[ViewFeatureJson], ids: list[int]) -> tuple[list[dict[str, Any]], list[int]]:
    """The regions of the picked features that have squares, in the order of *ids*, and the ids they came from."""
    by_id = {feature.id: feature for feature in features}
    regions: list[dict[str, Any]] = []
    used: list[int] = []
    for feature_id in ids:
        feature = by_id.get(feature_id)
        region = region_of_feature(feature) if feature is not None else None
        if region is not None:
            regions.append(region)
            used.append(feature_id)
    return regions, used


def squares_inside(outline: Sequence[Sequence[float]]) -> list[tuple[int, int]]:
    """The grid squares whose centre lies inside *outline*, each corner taken within 180 degrees of the one before."""
    column_centres = (np.arange(COLUMNS) + 0.5) * SQUARE_DEG
    row_centres = BOTTOM_DEG + (np.arange(ROWS) + 0.5) * SQUARE_DEG
    mask = outline_mask(outline, column_centres, row_centres)
    return [(int(column), int(row)) for column, row in zip(*np.nonzero(mask))]


def is_views_criterion(entry: CriterionEntry) -> bool:
    return canonical_mode_name(entry.settings.get("mode")) == VIEW_MODE


def lacks_view_regions(settings: Mapping[str, Any]) -> bool:
    """Whether *settings* (a criterion's, as config.yaml gives them to the engine) are of a Views criterion that has nothing to look
    at: no region and no target. config.yaml gives a criterion only the kind it looks at (criteria.picked_view_settings), so one
    looking at targets that has them lacks nothing."""
    return (canonical_mode_name(settings.get("mode")) == VIEW_MODE
            and not settings.get("view_regions") and not settings.get("view_targets"))


def refuse_views_without_regions(settings: Mapping[str, Any], looks_at: str = "features") -> None:
    """ConfigError when *settings* are of a Views criterion with nothing to look at (lacks_view_regions): for one that *looks_at*
    distant features it names the setting view_features, for one that looks at nearby landmarks view_targets ("Pick at least one nearby landmark.").
    Said by the service before the engine's own validation, whose message names no setting the app shows."""
    if not lacks_view_regions(settings):
        return
    if looks_at == "targets":
        raise ConfigError(NO_TARGET_SENTENCE, [ConfigFieldError(VIEW_TARGETS_SETTING, NO_TARGET_SENTENCE)])
    raise ConfigError(NO_REGION_SENTENCE, [ConfigFieldError(VIEW_FEATURES_SETTING, NO_REGION_SENTENCE)])


def refuse_target_among_test_surfaces(project_json: ProjectJson, entry: CriterionEntry) -> None:
    """ConfigError naming the setting view_targets when the Views criterion *entry* looks at targets and one of them is also among
    its test surfaces: its test points would look at themselves. Saves refuse that pairing, but a criterion of another mode keeps its
    target picks and may take one as a test surface, so the run start checks again."""
    if not is_views_criterion(entry) or entry.view_look_at != "targets":
        return
    both = [file_name for file_name in entry.view_target_files if file_name in entry.test_surface_files]
    if both:
        shown = picked_surfaces.shown_name(both[0], project_json.surface_sets.get(both[0]))
        sentence = f"{shown} is both a test surface and a nearby landmark of {entry.name}. Switch one off."
        raise ConfigError(sentence, [ConfigFieldError(VIEW_TARGETS_SETTING, sentence)])


def written_view_feature_ids(project_json: ProjectJson, criterion_id: str) -> list[int] | None:
    """The ids of the features whose regions config.yaml gives the criterion *criterion_id*, in order (regions_of_picks); None for a
    criterion of another mode, one that looks at targets (its run writes no region), or none."""
    entry = next((criterion for criterion in project_json.criteria if criterion.id == criterion_id), None)
    if entry is None or not is_views_criterion(entry) or entry.view_look_at == "targets":
        return None
    return regions_of_picks(project_json.view_features, entry.view_feature_ids)[1]


def region_names_now(run_names: list[str], feature_ids: list[int] | None, features: list[ViewFeatureJson]) -> list[str]:
    """The names of a run's regions as the app shows them: each region by the current name of the feature at its position in
    *feature_ids* (the features the run wrote), its name in the run when that feature is gone or the run recorded none."""
    if feature_ids is None:
        return list(run_names)
    names_now = {feature.id: feature.name for feature in features}
    return [names_now.get(feature_ids[position], name) if position < len(feature_ids) else name
            for position, name in enumerate(run_names)]


def _square_and_neighbour(position: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """For *position* in squares along one axis: the square of its floor, the square across the nearest edge when it lies within
    EDGE_TOLERANCE_DEG of an edge (else the same square), and whether it does."""
    square = np.floor(position).astype(np.int64)
    edge = np.rint(position)
    on_edge = np.abs(position - edge) * SQUARE_DEG < EDGE_TOLERANCE_DEG
    neighbour = np.where(on_edge, np.where(square == edge, square - 1, square + 1), square)
    return square, neighbour, on_edge


def _square_key(column: np.ndarray, row: np.ndarray) -> np.ndarray:
    """One number per square, rows below and above the band included (an altitude of -90 to 90 degrees is row -30 to 60)."""
    return column * 1000 + row + 500


def squares_of_cells(az_low_deg, az_high_deg, altitude_low_deg, altitude_high_deg, region_of_cell, open_empty, open_now,
                     north_deg: float) -> list[dict[str, Any]]:
    """Per region of a Views run (by its index in *region_of_cell*), the squares that hold its cells and the share of each still seen.

    A cell belongs to the square that holds the centre of its bearings (the model azimuths less *north_deg*, wrapped) and altitudes;
    a cell above or below the band belongs to none. A centre within EDGE_TOLERANCE_DEG of a square's edge lies on it as the engine
    saw it but may land a hair across once recomputed here, so its cell goes to whichever square on the two sides of that edge the
    region's other cells already fill (the square of the floor when both or neither do). A square's share is the open weight now over the open weight on an empty site of
    its cells, clipped to 0 to 1 (rounding can put it a hair above 1), and None when the empty site's is not above 0. Each region is
    ``{"squares": [[column, row], ...], "still_seen": [share or None, ...]}``, its squares in column, then row order.
    """
    bearing = ((np.asarray(az_low_deg, dtype=float) + np.asarray(az_high_deg, dtype=float)) / 2 - north_deg) % 360
    altitude = (np.asarray(altitude_low_deg, dtype=float) + np.asarray(altitude_high_deg, dtype=float)) / 2
    column, other_column, on_column_edge = _square_and_neighbour(bearing / SQUARE_DEG)
    column, other_column = column % COLUMNS, other_column % COLUMNS
    row, other_row, on_row_edge = _square_and_neighbour((altitude - BOTTOM_DEG) / SQUARE_DEG)
    region = np.asarray(region_of_cell, dtype=np.int64)
    empty, now = np.asarray(open_empty, dtype=float), np.asarray(open_now, dtype=float)
    on_edge = on_column_edge | on_row_edge
    regions: list[dict[str, Any]] = []
    for index in range(int(region.max()) + 1 if region.size else 0):
        edge_cells = np.nonzero(on_edge & (region == index))[0]
        filled = np.unique(_square_key(column, row)[~on_edge & (region == index)])
        for column_choice, row_choice in ((other_column, row), (column, other_row), (other_column, other_row)):
            move = edge_cells[~np.isin(_square_key(column[edge_cells], row[edge_cells]), filled)
                              & np.isin(_square_key(column_choice[edge_cells], row_choice[edge_cells]), filled)]
            column[move], row[move] = column_choice[move], row_choice[move]
    on_band = (row >= 0) & (row < ROWS)
    for index in range(int(region.max()) + 1 if region.size else 0):
        mine = on_band & (region == index)
        keys, cell_square = np.unique(column[mine] * ROWS + row[mine], return_inverse=True)
        empty_sum = np.bincount(cell_square, weights=empty[mine], minlength=len(keys))
        now_sum = np.bincount(cell_square, weights=now[mine], minlength=len(keys))
        regions.append({
            "squares": [[int(key // ROWS), int(key % ROWS)] for key in keys],
            "still_seen": [min(1.0, max(0.0, float(open_now_sum / open_empty_sum))) if open_empty_sum > 0 else None
                           for open_now_sum, open_empty_sum in zip(now_sum, empty_sum)],
        })
    return regions


def features_reply(project_json: ProjectJson) -> ViewFeaturesReply:
    return ViewFeaturesReply(features=project_json.view_features, eye_height_m=project_json.view_eye_height_m,
                             next_id=project_json.next_view_feature_id)


def save_view_features(store, name: str, body: ViewFeaturesBody) -> ViewFeaturesReply:
    """Store the whole list of the project's view features and the eye height, and write config.yaml again: a criterion that picks
    a changed feature then goes out of date by its settings (a rename or a colour change is not part of them). The picks of a
    feature that is gone are removed from every criterion. ProjectError 422 names every problem (refused_features), or a new feature
    numbered below next_view_feature_id (a deleted feature's number, which a run record may still name), and then nothing changes. The inputs revision is never raised: a tick of "Blocks sun and sky" puts the criteria and studies that use it out of date through their settings digest, not through the inputs."""
    with store.project_lock(name):
        refused = refused_features(body.features)
        if refused:
            raise ProjectError(" ".join(refused), status_code=422)
        project_json = store.read_project_json(name)
        stored_ids = {feature.id for feature in project_json.view_features}
        taken_before = sorted(feature.id for feature in body.features
                              if feature.id not in stored_ids and feature.id < project_json.next_view_feature_id)
        if taken_before:
            raise ProjectError(f"The distant feature number {', '.join(map(str, taken_before))} belonged to a deleted feature; give a new "
                               f"feature the number {project_json.next_view_feature_id} or above.", status_code=422)
        if ([feature.model_dump() for feature in body.features] == [feature.model_dump() for feature in project_json.view_features]
                and body.eye_height_m == project_json.view_eye_height_m):
            return features_reply(project_json)
        kept_ids = {feature.id for feature in body.features}
        for criterion in project_json.criteria:
            criterion.view_feature_ids = [feature_id for feature_id in criterion.view_feature_ids if feature_id in kept_ids]
        project_json.view_features = list(body.features)
        project_json.view_eye_height_m = body.eye_height_m
        project_json.next_view_feature_id = max([project_json.next_view_feature_id, *(feature.id + 1 for feature in body.features)])
        store._rewrite_chain(name, store.open(name), project_json)
        return features_reply(project_json)


def pick_view_features(store, name: str, criterion_id: str, ids: list[int]) -> CriterionEntry:
    """The features a Views criterion keeps in view, in order, and config.yaml written again. ProjectError 404 for an unknown
    criterion, 422 for a criterion of another mode, an id without a feature or an id given twice; nothing changes then."""
    from .criteria import find_criterion     # criteria writes the regions of the picks with this module's functions
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        entry = find_criterion(project_json, criterion_id)
        if not is_views_criterion(entry):
            raise ProjectError(f"{entry.name} is not a Views criterion: only a Views criterion keeps distant features in view.", status_code=422)
        known = {feature.id for feature in project_json.view_features}
        unknown = [str(feature_id) for feature_id in ids if feature_id not in known]
        if unknown:
            raise ProjectError(f"There is no distant feature numbered {', '.join(unknown)}.", status_code=422)
        if len(set(ids)) != len(ids):
            raise ProjectError("A distant feature is picked twice.", status_code=422)
        if entry.view_feature_ids != ids:
            entry.view_feature_ids = list(ids)
            store._rewrite_chain(name, project_folder, project_json)
        return entry


def features_from_typed_regions(project_json: ProjectJson) -> bool:
    """Turn the typed view_regions stored in the Views criteria of *project_json* into view features the criteria pick, in place.

    Each region becomes a feature: the squares whose centre lies inside its outlines, its name (made unique with a number when
    taken) and colour (the one the app showed when it had none); a "starts at" and a level it had are left behind. A region with the
    squares of a feature made before is that feature, so one region typed in two criteria is one feature both pick; squares that belong to another feature
    stay with it (a square belongs to one feature). The regions leave the criterion's settings, so a second call changes nothing.
    True when anything changed."""
    changed = False
    for criterion in project_json.criteria:
        if not is_views_criterion(criterion) or "view_regions" not in criterion.settings:
            continue
        regions = criterion.settings.pop("view_regions") or []
        for position, region in enumerate(regions):
            feature_id = _feature_of_typed_region(project_json, region, position).id
            if feature_id not in criterion.view_feature_ids:
                criterion.view_feature_ids.append(feature_id)
        changed = True
    return changed


def _feature_of_typed_region(project_json: ProjectJson, region: Mapping[str, Any], position: int) -> ViewFeatureJson:
    """The feature of one typed region (features_from_typed_regions): one made before that is the same, or a new one added."""
    outlines = region.get("outlines") or ([region["outline"]] if region.get("outline") else [])
    squares = sorted({square for outline in outlines for square in squares_inside(outline)})
    for feature in project_json.view_features:
        if sorted(feature.squares) == squares:
            return feature
    taken = {tuple(square) for feature in project_json.view_features for square in feature.squares}
    names = {feature.name.casefold() for feature in project_json.view_features}
    base_name = str(region.get("name") or "Region")
    feature_name, number = base_name, 1
    while feature_name.casefold() in names:
        number += 1
        feature_name = f"{base_name} {number}"
    colour = region.get("colour")
    if not isinstance(colour, str) or COLOUR_PATTERN.fullmatch(colour) is None:
        colour = TYPED_REGION_COLOURS[position % len(TYPED_REGION_COLOURS)]
    feature = ViewFeatureJson(id=project_json.next_view_feature_id, name=feature_name, colour=colour,
                              squares=[square for square in squares if square not in taken])
    project_json.view_features.append(feature)
    project_json.next_view_feature_id = feature.id + 1
    return feature
