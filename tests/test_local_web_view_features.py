"""The pure functions of the service's view features: squares, rectangles, outlines and the engine's regions."""
import math

import numpy as np
import pytest

from urbansolarcarver.local_web_service.api_models import ViewFeatureJson
from urbansolarcarver.local_web_service.view_features import (
    outline_of_rectangle, rectangles_of_squares, refused_features, region_of_feature, regions_of_picks, squares_inside)
from urbansolarcarver.pydantic_schemas import ViewRegion
from urbansolarcarver.view_regions import view_cells


def covered(rectangles):            # the squares a list of rectangles covers, each counted
    out = []
    for start, end, bottom, top in rectangles:
        for column in range(round(start / 2), round(end / 2)):
            for row in range(round((bottom + 30) / 2), round((top + 30) / 2)):
                out.append((column % 180, row))
    return out


def feature(id=1, name="Sea", colour="#3366aa", squares=((5, 15),), **ground):
    return ViewFeatureJson(id=id, name=name, colour=colour, squares=list(squares), **ground)


@pytest.mark.parametrize("squares", [
    [(5, 15)],                                                     # one square
    [(178, 15), (179, 15), (0, 15), (1, 15)],                      # across north
    [(c, 15) for c in range(180)],                                 # the whole horizon
    [(10, 15), (11, 15), (10, 16)],                                # an L
    [(c, r) for c in range(10, 13) for r in range(15, 18) if (c, r) != (11, 16)],   # a hole
    [(10, 15), (40, 20)],                                          # two parts
])
def test_rectangles_cover_exactly_the_squares(squares):
    assert sorted(covered(rectangles_of_squares(squares))) == sorted(squares)


def test_runs_are_joined():
    assert rectangles_of_squares([(178, 15), (179, 15), (0, 15), (1, 15)]) == [(356.0, 364.0, 0.0, 2.0)]
    assert rectangles_of_squares([(c, 15) for c in range(180)]) == [(0.0, 360.0, 0.0, 2.0)]
    assert rectangles_of_squares([(10, 15), (11, 15), (10, 16), (11, 16)]) == [(20.0, 24.0, 0.0, 4.0)]


def test_a_run_across_north_is_joined_with_an_equal_run_above():
    squares = [(179, 15), (0, 15), (179, 16), (0, 16)]
    assert rectangles_of_squares(squares) == [(358.0, 362.0, 0.0, 4.0)]
    assert rectangles_of_squares([(c, r) for c in (178, 179, 0, 1) for r in (15, 16)]) == [(356.0, 364.0, 0.0, 4.0)]


def test_two_full_rows_are_one_rectangle():
    assert rectangles_of_squares([(c, r) for c in range(180) for r in (15, 16)]) == [(0.0, 360.0, 0.0, 4.0)]


def test_rectangles_are_sorted_by_bottom_then_from():
    rectangles = rectangles_of_squares([(40, 20), (10, 20), (50, 3)])
    assert rectangles == [(100.0, 102.0, -24.0, -22.0), (20.0, 22.0, 10.0, 12.0), (80.0, 82.0, 10.0, 12.0)]
    for start, end, _, _ in rectangles:
        assert 0 <= start < 360 and start < end <= start + 360


@pytest.mark.parametrize("cell_deg, count", [(1.0, 32), (0.25, 512), (3.0, 3)])
def test_the_engine_cuts_a_feature_as_it_cuts_its_area(cell_deg, count):
    # an L across north written as rectangles: 4 squares, each 2 by 4 cells at 1 degree; at 3 degrees only the
    # centres (358.5, -0.75), (1.5, -0.75) and (1.5, 0.75) fall in a square
    squares = [(179, 14), (0, 14), (1, 14), (0, 15)]
    cells = view_cells([region_of_feature(feature(squares=squares))], 0.0, cell_deg)
    assert len(cells.weights) == count
    for sin_low, sin_high, az_low, az_high in cells.cells:
        bearing = math.degrees((az_low + az_high) / 2) % 360
        altitude = math.degrees((math.asin(sin_low) + math.asin(sin_high)) / 2)
        assert (int(bearing // 2), math.floor((altitude + 30) / 2)) in squares


def test_a_feature_with_one_rectangle_is_cut_as_that_rectangle():
    single = feature(squares=[(5, 15), (6, 15)])
    as_area = {"name": "Sea", "outline": outline_of_rectangle(10, 14, 0, 2)}
    one = view_cells([region_of_feature(single)], 0.0, 1.0)
    other = view_cells([as_area], 0.0, 1.0)
    assert np.array_equal(one.cells, other.cells)


def test_refused_features_accepts_a_good_list():
    assert refused_features([feature(1, "Sea", squares=[(1, 1)]), feature(2, "Hill", "#aabbcc", squares=[(2, 1)])]) == []
    assert refused_features([]) == []


@pytest.mark.parametrize("entries, name_in_sentence", [
    ([feature(1, "Sea"), feature(1, "Hill", squares=[(6, 15)])], "1"),
    ([feature(0, "Sea")], "Sea"),
    ([feature(-3, "Sea")], "Sea"),
    ([feature(1, "Sea"), feature(2, "sea", squares=[(6, 15)])], "sea"),
    ([feature(1, "Sea", colour="blue")], "Sea"),
    ([feature(1, "Sea", colour="#12345")], "Sea"),
    ([feature(1, "Sea", squares=[(180, 15)])], "Sea"),
    ([feature(1, "Sea", squares=[(5, 38)])], "Sea"),
    ([feature(1, "Sea", squares=[(-1, 3)])], "Sea"),
    ([feature(1, "Sea", squares=[(5, 15), (5, 15)])], "Sea"),
    ([feature(1, "Sea"), feature(2, "Hill")], "Hill"),
    ([feature(1, "Sea", starts_at_m=0)], "Sea"),
    ([feature(1, "Sea", starts_at_m=-5)], "Sea"),
])
def test_refused_features_gives_one_plain_sentence_for_a_problem(entries, name_in_sentence):
    problems = refused_features(entries)
    assert len(problems) == 1
    assert name_in_sentence in problems[0]
    assert problems[0].endswith(".") and "—" not in problems[0]


def test_region_of_feature_without_squares_is_none():
    assert region_of_feature(feature(squares=[])) is None


def test_region_of_feature_leaves_out_unset_ground_fields():
    region = region_of_feature(feature(squares=[(5, 15)]))
    assert region == {"name": "Sea", "colour": "#3366aa", "outlines": [outline_of_rectangle(10, 12, 0, 2)]}
    ground = region_of_feature(feature(squares=[(5, 15)], starts_at_m=40.0, level_m=0.0))
    assert ground["starts_at_m"] == 40.0 and ground["level_m"] == 0.0


def test_region_of_feature_holds_one_outline_per_rectangle_and_passes_the_schema():
    region = region_of_feature(feature(squares=[(10, 15), (40, 20)]))
    assert len(region["outlines"]) == 2
    ViewRegion(**region)


def test_regions_of_picks_keeps_the_order_of_the_ids():
    features = [feature(1, "Sea"), feature(2, "Hill", squares=[(6, 15)]), feature(3, "Empty", squares=[])]
    regions, used = regions_of_picks(features, [2, 1])
    assert [region["name"] for region in regions] == ["Hill", "Sea"]
    assert used == [2, 1]


def test_regions_of_picks_leaves_out_empty_features_and_unknown_ids():
    features = [feature(1, "Sea"), feature(3, "Empty", squares=[])]
    regions, used = regions_of_picks(features, [3, 9, 1])
    assert [region["name"] for region in regions] == ["Sea"]
    assert used == [1]


def test_squares_inside_reads_a_rectangle_across_north():
    assert sorted(squares_inside(outline_of_rectangle(356, 364, 0, 2))) == [(0, 15), (1, 15), (178, 15), (179, 15)]


def test_squares_inside_the_whole_horizon_is_every_column_of_the_row():
    assert sorted(squares_inside(outline_of_rectangle(0, 360, 0, 2))) == [(c, 15) for c in range(180)]


def test_squares_inside_an_outline_wider_than_180_degrees():
    assert sorted(squares_inside(outline_of_rectangle(10, 250, 0, 2))) == [(c, 15) for c in range(5, 125)]


def test_squares_inside_a_rectangle_above_the_grid_is_empty():
    assert squares_inside(outline_of_rectangle(10, 40, 47, 60)) == []


def test_squares_inside_inverts_the_rectangles_of_squares():
    squares = [(c, r) for c in range(10, 13) for r in range(15, 18) if (c, r) != (11, 16)] + [(178, 3), (179, 3), (0, 3)]
    outlines = [outline_of_rectangle(*rectangle) for rectangle in rectangles_of_squares(squares)]
    read = sorted({square for outline in outlines for square in squares_inside(outline)})
    assert read == sorted(squares)


@pytest.mark.parametrize("rectangle", [(0, 360, 0, 2), (356, 364, 0, 2), (90, 100, -30, 46), (200, 560, -4, 20), (10, 10.5, 0, 2)])
def test_every_outline_of_a_rectangle_passes_the_region_schema(rectangle):
    ViewRegion(name="a", outline=outline_of_rectangle(*rectangle))


def test_the_outline_of_the_whole_horizon_has_a_corner_every_90_degrees():
    outline = outline_of_rectangle(0, 360, 0, 2)
    assert outline == [[0.0, 0.0], [90.0, 0.0], [180.0, 0.0], [270.0, 0.0], [360.0, 0.0],
                       [360.0, 2.0], [270.0, 2.0], [180.0, 2.0], [90.0, 2.0], [0.0, 2.0]]
