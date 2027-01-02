"""Distant features, and the form in which the engine reads them.

A distant feature is something far away, such as the sea or a mountain. In the
app, the user paints it on the wall of a cylinder around the model. A Views
criterion or a view study can look at it. The user can also let it block sun and
sky.

Conventions
-----------
A direction has a bearing, clockwise from true north, and an altitude above the
horizon, both in degrees. The wall of the cylinder is divided into a grid of 180
columns and 38 rows. Each square of the grid is a range of directions, 2 by 2
degrees. The square in column c and row r, both counted from 0, covers:

    bearings   2c to 2c + 2
    altitudes  2r - 30 to 2r - 28

Only these directions are stored. They are the same for every test point,
because the feature is far away. The radius of the cylinder matters only for the
drawing.

Background
----------
View region
    A range of directions to keep in view, in the setting `view_regions`. Each
    feature with squares that a criterion or a study looks at becomes one.
Sky obstacle
    An object that blocks sun and sky in the same directions at every test
    point, in the setting `sky_obstacles`. It blocks no view. Each feature with
    squares and `blocks_sun_and_sky` becomes one, even if no criterion looks at
    it.

The engine reads outlines and not squares. The squares of a feature are
therefore joined into rectangles, and each rectangle becomes one outline.
"""
from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

import numpy as np

from ..errors import ConfigError, ConfigFieldError
from ..settings.view_regions import outline_mask
from . import picked_surfaces
from .api_models import COLOUR_PATTERN, CriterionEntry, ProjectJson, ViewFeatureJson, ViewFeaturesReply

SQUARE_DEG = 2
COLUMNS = 180
ROWS = 38
BOTTOM_DEG = -30
# Largest difference in bearing between one corner of an outline and the next,
# in degrees. The engine takes the shorter way between them. Above 180 degrees,
# this is the wrong way.
_WIDEST_STEP = 90
# Distance in degrees up to which the centre of a view cell counts as on the
# edge of a square (see `squares_of_cells`).
EDGE_TOLERANCE_DEG = 1e-9
VIEW_MODE = "view"
# Name of the setting in an error about the distant features of a criterion.
# With it, the app can open the right part of the settings.
VIEW_FEATURES_SETTING = "view_features"
NO_REGION_SENTENCE = "A Views criterion needs at least one feature with painted squares."
# The same for the view targets of a criterion.
VIEW_TARGETS_SETTING = "view_targets"
NO_TARGET_SENTENCE = "Pick at least one view target."
# Colours for view regions that were stored without a colour in older projects.
# The position of the region in its criterion decides which one it gets. The app
# showed the regions in these colours. They must stay the same if the colours
# for new features change (new_feature.ts).
TYPED_REGION_COLOURS = ("#e07a5f", "#3d85c6", "#81b29a", "#f2cc8f", "#9b72aa", "#e9c46a", "#5aa9a3", "#b5838d")


def refused_features(entries: list[ViewFeatureJson]) -> list[str]:
    """Return one sentence for each reason why distant features cannot be saved.

    The reasons are:

    - An id is below 1, or two features have the same id.
    - Two features have the same name, apart from upper and lower case.
    - A colour is not written as # and six hexadecimal digits.
    - A square is outside the grid, or a feature has the same square twice.
    - A square belongs to two features.
    """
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
    """Return the groups of neighbouring columns.

    Column 179 and column 0 are neighbours too, because they meet at north.

    Returns
    -------
    list of (int, int)
        First column and number of columns of each group.
    """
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
    """Return rectangles that together cover the same area as some squares.

    Neighbouring squares in a row are joined. Groups with the same columns in
    rows directly above each other are then joined too.

    Parameters
    ----------
    squares : sequence of (int, int)
        Column and row of each square.

    Returns
    -------
    list of (float, float, float, float)
        First bearing, last bearing, lowest altitude and highest altitude, in
        degrees. If a rectangle crosses north, its last bearing is above 360.
        The lowest rectangle comes first, and at equal height the one with the
        smallest first bearing.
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
    """Return the corners of a rectangle as bearing and altitude in degrees.

    They go clockwise along the lower edge and back along the upper edge, with a
    corner at least every 90 degrees (see `_WIDEST_STEP`). If the two bearings
    differ by 360, the rectangle covers the whole horizon.
    """
    turn = round((to_deg - from_deg) % 360, 10)
    width = 360.0 if turn == 0 and to_deg != from_deg else turn
    steps = max(1, math.ceil(width / _WIDEST_STEP))
    bearings = [round(from_deg + width * index / steps, 10) for index in range(steps + 1)]
    return ([[bearing, float(bottom_deg)] for bearing in bearings]
            + [[bearing, float(top_deg)] for bearing in reversed(bearings)])


def outlines_of_feature(feature: ViewFeatureJson) -> list[list[list[float]]]:
    """Return the outlines of a feature, one per rectangle of its squares."""
    return [outline_of_rectangle(*rectangle) for rectangle in rectangles_of_squares(feature.squares)]


def region_of_feature(feature: ViewFeatureJson) -> dict[str, Any] | None:
    """Return the view region of a feature, or None if it has no squares.

    `starts_at_m` and `level_m` (see `ViewCells` in view_regions.py) are left
    out, because the feature is far away from all test points.
    """
    if not feature.squares:
        return None
    return {
        "name": feature.name,
        "outlines": outlines_of_feature(feature),
        "colour": feature.colour,
    }


def sky_obstacles_of(features: Sequence[ViewFeatureJson]) -> list[dict[str, Any]]:
    """Return the sky obstacles for the features that block sun and sky.

    Features without squares are left out.
    """
    return [{"name": feature.name,
             "outlines": outlines_of_feature(feature)}
            for feature in features if feature.blocks_sun_and_sky and feature.squares]


def regions_of_picks(features: list[ViewFeatureJson], ids: list[int]) -> tuple[list[dict[str, Any]], list[int]]:
    """Return the view regions of the chosen features.

    Parameters
    ----------
    features : list of ViewFeatureJson
        All distant features of the project.
    ids : list of int
        Ids of the chosen ones.

    Returns
    -------
    regions : list of dict
        In the order of `ids`. Features without squares are left out, and so are
        ids of deleted features, which a study can still have.
    used : list of int
        Id of the feature of each region.
    """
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
    """Return the squares of the grid with their centre inside an outline."""
    column_centres = (np.arange(COLUMNS) + 0.5) * SQUARE_DEG
    row_centres = BOTTOM_DEG + (np.arange(ROWS) + 0.5) * SQUARE_DEG
    mask = outline_mask(outline, column_centres, row_centres)
    return [(int(column), int(row)) for column, row in zip(*np.nonzero(mask))]


def is_views_criterion(entry: CriterionEntry) -> bool:
    """Return whether the mode of a criterion is Views."""
    return entry.settings.get("mode") == VIEW_MODE


def lacks_view_regions(settings: Mapping[str, Any]) -> bool:
    """Return whether a Views criterion has nothing to look at.

    This is so if its settings in config.yaml have neither view regions nor view
    targets. The result is False for other modes.
    """
    return (settings.get("mode") == VIEW_MODE
            and not settings.get("view_regions") and not settings.get("view_targets"))


def refuse_views_without_regions(settings: Mapping[str, Any], looks_at: str = "features") -> None:
    """Refuse a Views criterion that has nothing to look at.

    The engine would refuse it too, but its error names no setting that the app
    shows.

    Parameters
    ----------
    settings : mapping
        Settings of the criterion in config.yaml.
    looks_at : {'features', 'targets'}
        Decides which setting the error names.

    Raises
    ------
    ConfigError
    """
    if not lacks_view_regions(settings):
        return
    if looks_at == "targets":
        raise ConfigError(NO_TARGET_SENTENCE, [ConfigFieldError(VIEW_TARGETS_SETTING, NO_TARGET_SENTENCE)])
    raise ConfigError(NO_REGION_SENTENCE, [ConfigFieldError(VIEW_FEATURES_SETTING, NO_REGION_SENTENCE)])


def refuse_target_among_test_surfaces(project_json: ProjectJson, entry: CriterionEntry) -> None:
    """Refuse a surface set that is both test surface and view target.

    The test points would lie on the target itself. The app does not allow this
    choice in a Views criterion. A criterion can still get it in another mode
    and then change to Views.

    Raises
    ------
    ConfigError
        Names the setting `view_targets`.
    """
    if not is_views_criterion(entry) or entry.view_look_at != "targets":
        return
    both = [file_name for file_name in entry.view_target_files if file_name in entry.test_surface_files]
    if both:
        shown = picked_surfaces.shown_name(both[0], project_json.surface_sets.get(both[0]))
        sentence = f"{shown} is both a test surface and a view target of {entry.name}. Switch one off."
        raise ConfigError(sentence, [ConfigFieldError(VIEW_TARGETS_SETTING, sentence)])


def written_view_feature_ids(project_json: ProjectJson, criterion_id: str) -> list[int] | None:
    """Return the ids of the features that are view regions in config.yaml.

    Parameters
    ----------
    project_json : ProjectJson
    criterion_id : str

    Returns
    -------
    list of int or None
        One id for each view region of the criterion. None if there is no such
        criterion, or if it does not look at distant features. A bypassed
        criterion also gives its ids, although config.yaml does not have it.
    """
    entry = next((criterion for criterion in project_json.criteria if criterion.id == criterion_id), None)
    if entry is None or not is_views_criterion(entry) or entry.view_look_at == "targets":
        return None
    return regions_of_picks(project_json.view_features, entry.view_feature_ids)[1]


def region_names_now(run_names: list[str], feature_ids: list[int] | None, features: list[ViewFeatureJson]) -> list[str]:
    """Return the present names of the view regions of a run.

    The user can rename a feature after the run.

    Parameters
    ----------
    run_names : list of str
        Names of the regions in the run.
    feature_ids : list of int or None
        Id of the feature of each region. None if the run has not stored them.
    features : list of ViewFeatureJson
        Present features of the project.

    Returns
    -------
    list of str
        A region keeps its name from the run if its feature is deleted or not
        known.
    """
    if feature_ids is None:
        return list(run_names)
    names_now = {feature.id: feature.name for feature in features}
    return [names_now.get(feature_ids[position], name) if position < len(feature_ids) else name
            for position, name in enumerate(run_names)]


def _square_and_neighbour(position: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return the columns, or the rows, in which some positions lie.

    Parameters
    ----------
    position : (n,) array
        Distance in squares from north, or from the lower edge of the grid.

    Returns
    -------
    square : (n,) int array
        Column or row of each position.
    neighbour : (n,) int array
        For a position on an edge, the column or row on the other side of it.
        Otherwise the same as `square`.
    on_edge : (n,) bool array
        Whether the position is closer than `EDGE_TOLERANCE_DEG` to an edge.
    """
    square = np.floor(position).astype(np.int64)
    edge = np.rint(position)
    on_edge = np.abs(position - edge) * SQUARE_DEG < EDGE_TOLERANCE_DEG
    neighbour = np.where(on_edge, np.where(square == edge, square - 1, square + 1), square)
    return square, neighbour, on_edge


def _square_key(column: np.ndarray, row: np.ndarray) -> np.ndarray:
    """Return one number for each square, which no other square has.

    Rows outside the grid are allowed. Altitudes from -90 to 90 degrees are the
    rows -30 to 60.
    """
    return column * 1000 + row + 500


def squares_of_cells(az_low_deg, az_high_deg, altitude_low_deg, altitude_high_deg, region_of_cell, open_empty, open_now,
                     north_deg: float) -> list[dict[str, Any]]:
    """Return the view kept of each square of the distant features in a run.

    The engine divides each view region into view cells. The open weight of a
    cell is the total weight of the sight lines that reach it. An empty site is
    the site without the maximum volume, but with its surroundings. The view
    kept of a square compares the weights with those on an empty site:

        view kept = sum of `open_now` / sum of `open_empty`

    Both sums are over the cells with their centre in the square.

    Parameters
    ----------
    az_low_deg, az_high_deg : (n,) arrays
        First and last azimuth of each cell in the model, in degrees.
    altitude_low_deg, altitude_high_deg : (n,) arrays
    region_of_cell : (n,) int array
        Number of the view region of each cell.
    open_empty, open_now : (n,) arrays
        Open weight of each cell on the empty site and after carving.
    north_deg : float
        Direction of north in degrees, clockwise from the +Y axis of the model.
        The azimuths are measured from this axis too. An azimuth minus
        `north_deg` is a bearing.

    Returns
    -------
    list of dict
        One for each region, up to the last one with cells. `squares` has the
        column and row of each square with cells. `still_seen` has the view kept
        of each. It is limited to the range from 0 to 1, because rounding can
        put it slightly above 1. It is None if no sight line reaches the square
        on the empty site.

    Notes
    -----
    Rounding can put a centre that lies on the edge between two squares on
    either side. Such a cell goes to the square in which other cells of its
    region lie. Only cells with their centre off all edges count for this. If
    both squares have such cells, or none has, the calculated side counts. Cells
    above or below the grid are left out.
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
    """Return all distant features of a project, with the id for a new one."""
    return ViewFeaturesReply(features=project_json.view_features, eye_height_m=project_json.view_eye_height_m,
                             next_id=project_json.next_view_feature_id)


def features_from_typed_regions(project_json: ProjectJson) -> bool:
    """Turn the view regions of an older project into distant features.

    Projects from the development of the Views mode have view regions in the
    settings of their criteria. Each region of a Views criterion becomes a
    feature that the criterion looks at, and the setting is removed.
    `starts_at_m` and `level_m` are lost.

    Parameters
    ----------
    project_json : ProjectJson
        Is changed in place.

    Returns
    -------
    bool
        Whether a Views criterion had the setting, even without a region in it.
    """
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
    """Return the feature for a view region of an older project.

    It has the squares with their centre inside the region. A small region, or
    one outside the grid, can have none.

    If a feature already has exactly these squares, it is used and keeps its own
    name and colour. Otherwise a new one is added. Its name gets a number if
    another feature has the same. Squares of other features are left out,
    because a square belongs to one feature only.

    Parameters
    ----------
    project_json : ProjectJson
    region : mapping
    position : int
        Position of the region in its criterion. It decides the colour if the
        region has none.
    """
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
