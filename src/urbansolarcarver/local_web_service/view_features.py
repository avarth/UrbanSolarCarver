"""View features: sets of 2 degree squares on a grid of bearing and altitude, and how the engine reads them.

The grid has 180 columns (column c covers bearings 2c to 2c + 2 degrees clockwise from true north) and 38 rows (row r covers
altitudes -30 + 2r to -28 + 2r degrees); a square is ``(column, row)``. The engine cuts a region from outlines, so a feature is
written for it as rectangles, one outline each (``region_of_feature``), and a typed region is read back as squares
(``squares_inside``).
"""
from __future__ import annotations

import math
from typing import Any, Sequence

import numpy as np

from .api_models import ViewFeatureJson
from .criteria import COLOUR_PATTERN

SQUARE_DEG = 2
COLUMNS = 180
ROWS = 38
BOTTOM_DEG = -30
# The engine reads each corner of an outline within 180 degrees of the one before; a corner every 90 keeps a wide edge safe.
_WIDEST_STEP = 90


def refused_features(entries: list[ViewFeatureJson]) -> list[str]:
    """One plain sentence for each problem that stops *entries* from being stored; empty when they can be."""
    problems: list[str] = []
    seen_ids: set[int] = set()
    seen_names: set[str] = set()
    owner_of_square: dict[tuple[int, int], str] = {}
    for entry in entries:
        if entry.id < 1:
            problems.append(f"The view feature {entry.name} has a number below 1.")
        elif entry.id in seen_ids:
            problems.append(f"Two view features have the same number, {entry.id}.")
        seen_ids.add(entry.id)
        key = entry.name.casefold()
        if key in seen_names:
            problems.append(f"Two view features are called {entry.name}; give each its own name.")
        seen_names.add(key)
        if COLOUR_PATTERN.fullmatch(entry.colour) is None:
            problems.append(f"The colour of the view feature {entry.name} is not written as # and six hexadecimal digits.")
        if entry.starts_at_m is not None and not entry.starts_at_m > 0:
            problems.append(f"The view feature {entry.name} must start at a distance above 0 m.")
        own: set[tuple[int, int]] = set()
        for square in entry.squares:
            column, row = square
            if not (0 <= column < COLUMNS and 0 <= row < ROWS):
                problems.append(f"The view feature {entry.name} has a square outside the grid.")
                continue
            if square in own:
                problems.append(f"The view feature {entry.name} lists the same square twice.")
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


def region_of_feature(feature: ViewFeatureJson) -> dict[str, Any] | None:
    """The engine's view region of *feature* (one outline per rectangle), or None for a feature without squares."""
    if not feature.squares:
        return None
    region: dict[str, Any] = {
        "name": feature.name,
        "outlines": [outline_of_rectangle(*rectangle) for rectangle in rectangles_of_squares(feature.squares)],
        "colour": feature.colour,
    }
    if feature.starts_at_m is not None:
        region["starts_at_m"] = feature.starts_at_m
    if feature.level_m is not None:
        region["level_m"] = feature.level_m
    return region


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


def _inside_even_odd(polygon: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Even-odd test of the grid of points (x[:, None], y[None, :]), half-open as the engine's is."""
    inside = np.zeros((len(x), len(y)), dtype=bool)
    for i in range(len(polygon)):
        x0, y0 = polygon[i - 1]
        x1, y1 = polygon[i]
        if y0 == y1:
            continue
        crosses = (y0 > y) != (y1 > y)
        x_at = x0 + (y - y0) * (x1 - x0) / (y1 - y0)
        inside ^= crosses[None, :] & (x[:, None] < x_at[None, :])
    return inside


def squares_inside(outline: Sequence[Sequence[float]]) -> list[tuple[int, int]]:
    """The grid squares whose centre lies inside *outline*, each corner taken within 180 degrees of the one before."""
    polygon = np.array(outline, dtype=np.float64).reshape(-1, 2)
    for i in range(1, len(polygon)):
        polygon[i, 0] -= 360.0 * round((polygon[i, 0] - polygon[i - 1, 0]) / 360.0)
    column_centres = (np.arange(COLUMNS) + 0.5) * SQUARE_DEG
    row_centres = BOTTOM_DEG + (np.arange(ROWS) + 0.5) * SQUARE_DEG
    low, high = polygon.min(axis=0), polygon.max(axis=0)
    mask = np.zeros((COLUMNS, ROWS), dtype=bool)
    for turn in range(math.floor((low[0] - 360.0) / 360.0), math.ceil(high[0] / 360.0) + 1):
        mask |= _inside_even_odd(polygon, column_centres + 360.0 * turn, row_centres)
    return [(int(column), int(row)) for column, row in zip(*np.nonzero(mask))]
