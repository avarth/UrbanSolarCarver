"""The service's view features: squares, rectangles, outlines and the engine's regions; the project's features, the criteria's
picks and the config.yaml written from them."""
import json
import math
import re
from pathlib import Path

import numpy as np
import pytest
import yaml

from urbansolarcarver.settings.chain_config import load_chain
from urbansolarcarver.local_web_service import view_features
from urbansolarcarver.local_web_service.api_models import ViewFeatureJson
from urbansolarcarver.local_web_service.view_features import (
    outline_of_rectangle, rectangles_of_squares, refused_features, region_of_feature, regions_of_picks, squares_inside, squares_of_cells)
from urbansolarcarver.settings.pydantic_schemas import ViewRegion
from urbansolarcarver.settings.view_regions import view_cells


def covered(rectangles):            # the squares a list of rectangles covers, each counted
    out = []
    for start, end, bottom, top in rectangles:
        for column in range(round(start / 2), round(end / 2)):
            for row in range(round((bottom + 30) / 2), round((top + 30) / 2)):
                out.append((column % 180, row))
    return out


def feature(id=1, name="Sea", colour="#3366aa", squares=((5, 15),)):
    return ViewFeatureJson(id=id, name=name, colour=colour, squares=list(squares))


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
])
def test_refused_features_gives_one_plain_sentence_for_a_problem(entries, name_in_sentence):
    problems = refused_features(entries)
    assert len(problems) == 1
    assert name_in_sentence in problems[0]
    assert problems[0].endswith(".") and "—" not in problems[0]


def test_region_of_feature_without_squares_is_none():
    assert region_of_feature(feature(squares=[])) is None


def test_a_feature_is_its_number_name_colour_squares_and_tick_and_its_region_has_no_ground():
    assert set(ViewFeatureJson.model_fields) == {"id", "name", "colour", "squares", "blocks_sun_and_sky"}
    region = region_of_feature(feature(squares=[(5, 15)]))
    assert region == {"name": "Sea", "colour": "#3366aa", "outlines": [outline_of_rectangle(10, 12, 0, 2)]}
    # a key the model does not have is left out, as pydantic leaves out every unknown key of this API's models
    old = ViewFeatureJson.model_validate({"id": 1, "name": "Sea", "colour": "#3366aa", "squares": [[5, 13]], "starts_at_m": 400.0, "level_m": 0.0})
    assert old.model_dump() == {"id": 1, "name": "Sea", "colour": "#3366aa", "squares": [(5, 13)], "blocks_sun_and_sky": False}
    assert set(region_of_feature(old)) == {"name", "colour", "outlines"}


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


# ---- The project's features, the criteria's picks and config.yaml (the service) ----

def feature_body(id, name, squares, colour="#3366aa", **ground):
    return {"id": id, "name": name, "colour": colour, "squares": [list(square) for square in squares], "blocks_sun_and_sky": False, **ground}


SEA = feature_body(1, "Sea", [(100, 12), (101, 12), (100, 13)])
HILLS = feature_body(2, "Hills", [(20, 16), (21, 16)], colour="#81b29a")


def put_features(client, features, eye_height_m=None):
    return client.put("/api/projects/p/view-features", json={"features": features, "eye_height_m": eye_height_m})


def add_view_criterion(client):
    reply = client.post("/api/projects/p/criteria", json={"mode": "view"})
    assert reply.status_code == 200, reply.text
    return reply.json()["id"]


def criterion_in_config(projects_folder, criterion_id):
    stored = yaml.safe_load((projects_folder / "p" / "config.yaml").read_text(encoding="utf-8"))
    return next(entry for entry in stored["criteria"] if entry["id"] == criterion_id)


def test_the_features_are_stored_with_the_next_number_and_a_refused_list_changes_nothing(client_with_inputs):
    client = client_with_inputs
    assert client.get("/api/projects/p/view-features").json() == {"features": [], "eye_height_m": None, "next_id": 1}
    saved = put_features(client, [SEA, HILLS], eye_height_m=12.0)
    assert saved.status_code == 200, saved.text
    listed = client.get("/api/projects/p/view-features").json()
    assert listed == saved.json()
    assert [entry["name"] for entry in listed["features"]] == ["Sea", "Hills"]
    assert listed["features"][0] == SEA
    assert (listed["eye_height_m"], listed["next_id"]) == (12.0, 3)
    refused = put_features(client, [SEA, feature_body(3, "Bay", [(100, 12)])])
    assert refused.status_code == 422
    assert "Sea" in refused.json()["detail"] and "Bay" in refused.json()["detail"]
    assert client.get("/api/projects/p/view-features").json() == listed


def test_begins_at_and_level_sent_with_a_feature_are_dropped_as_unknown_keys(client_with_inputs, projects_folder):
    client = client_with_inputs
    saved = put_features(client, [{**SEA, "starts_at_m": 400.0, "level_m": 0.0}])
    assert saved.status_code == 200, saved.text
    assert saved.json()["features"] == [SEA]
    stored = json.loads((projects_folder / "p" / "project.json").read_text(encoding="utf-8"))
    assert stored["view_features"] == [SEA]


def test_a_project_whose_stored_features_hold_begins_at_and_level_opens_and_gives_the_engine_neither(client_with_inputs, projects_folder):
    """A project.json written before the two fields left keeps them in its features: it opens, the regions written for a run have
    neither, and after the next save of the features the file has neither."""
    client = client_with_inputs
    criterion_id = add_view_criterion(client)
    put_features(client, [SEA, HILLS])
    path = projects_folder / "p" / "project.json"
    stored = json.loads(path.read_text(encoding="utf-8"))
    for entry in stored["view_features"]:
        entry.update(starts_at_m=400.0, level_m=0.0)
    path.write_text(json.dumps(stored), encoding="utf-8")
    listed = client.get("/api/projects/p/view-features")
    assert listed.status_code == 200, listed.text
    assert listed.json()["features"] == [SEA, HILLS]
    assert client.get("/api/projects/p").status_code == 200
    picked = client.put(f"/api/projects/p/criteria/{criterion_id}/view-features", json={"ids": [1, 2]})
    assert picked.status_code == 200, picked.text
    regions = criterion_in_config(projects_folder, criterion_id)["view_regions"]
    assert [region["name"] for region in regions] == ["Sea", "Hills"]
    assert all("starts_at_m" not in region and "level_m" not in region for region in regions)
    assert put_features(client, [SEA, {**HILLS, "name": "Ridge"}]).status_code == 200
    saved = json.loads(path.read_text(encoding="utf-8"))["view_features"]
    assert all("starts_at_m" not in entry and "level_m" not in entry for entry in saved)


def test_a_deleted_features_number_is_not_given_again(client_with_inputs):
    client = client_with_inputs
    put_features(client, [SEA, HILLS])
    assert put_features(client, [SEA]).json()["next_id"] == 3


def test_a_views_criterion_writes_the_regions_of_its_picks_in_their_order(client_with_inputs, projects_folder):
    client = client_with_inputs
    criterion_id = add_view_criterion(client)
    empty = feature_body(3, "Empty", [])
    assert put_features(client, [SEA, HILLS, empty]).status_code == 200
    picked = client.put(f"/api/projects/p/criteria/{criterion_id}/view-features", json={"ids": [2, 1, 3]})
    assert picked.status_code == 200, picked.text
    assert picked.json()["view_feature_ids"] == [2, 1, 3]
    regions = criterion_in_config(projects_folder, criterion_id)["view_regions"]
    assert [region["name"] for region in regions] == ["Hills", "Sea"]      # the feature without squares is left out
    assert all("outlines" in region and "outline" not in region for region in regions)
    assert set(regions[1]) == {"name", "outlines", "colour"} and regions[1]["colour"] == "#3366aa"
    load_chain(str(projects_folder / "p" / "config.yaml"))     # the engine reads the result
    # a view_regions the browser sends is not stored: the regions stay those of the picks
    typed = [{"name": "Typed", "outline": [[135.0, 0.0], [225.0, 0.0], [225.0, 10.0], [135.0, 10.0]]}]
    patched = client.patch(f"/api/projects/p/criteria/{criterion_id}", json={"values": {"mode": "view", "view_regions": typed}})
    assert patched.status_code == 200, patched.text
    assert "view_regions" not in patched.json()["settings"]
    stored = json.loads((projects_folder / "p" / "project.json").read_text(encoding="utf-8"))
    assert "view_regions" not in next(entry for entry in stored["criteria"] if entry["id"] == criterion_id)["settings"]
    assert [region["name"] for region in criterion_in_config(projects_folder, criterion_id)["view_regions"]] == ["Hills", "Sea"]


def test_picks_are_refused_for_another_mode_and_for_a_number_without_a_feature(client_with_inputs):
    client = client_with_inputs
    criterion_id = add_view_criterion(client)
    put_features(client, [SEA])
    assert client.put("/api/projects/p/criteria/1/view-features", json={"ids": [1]}).status_code == 422     # daylight
    assert client.put(f"/api/projects/p/criteria/{criterion_id}/view-features", json={"ids": [7]}).status_code == 422
    assert client.put(f"/api/projects/p/criteria/{criterion_id}/view-features", json={"ids": [1, 1]}).status_code == 422
    assert client.put("/api/projects/p/criteria/9/view-features", json={"ids": [1]}).status_code == 404


def test_deleting_a_picked_feature_removes_the_pick_and_a_criterion_left_without_regions_is_refused(client_with_inputs):
    client = client_with_inputs
    criterion_id = add_view_criterion(client)
    put_features(client, [SEA, HILLS])
    client.put(f"/api/projects/p/criteria/{criterion_id}/view-features", json={"ids": [1, 2]})
    assert put_features(client, [HILLS]).status_code == 200
    criteria = client.get("/api/projects/p").json()["criteria"]
    assert next(entry for entry in criteria if entry["id"] == criterion_id)["view_feature_ids"] == [2]
    assert put_features(client, []).status_code == 200
    refused = client.post("/api/projects/p/runs", json={"produce": ["exporting"]})
    assert refused.status_code == 422
    body = refused.json()
    assert body["criterion"] == criterion_id
    assert [error["field"] for error in body["field_errors"]] == ["view_features"]
    assert "A Views criterion needs at least one feature with painted squares" in body["field_errors"][0]["message"]


def test_a_first_criterion_of_views_without_regions_still_gives_the_grid_plan_and_the_sun_path(client_with_inputs):
    """Only a run refuses a Views criterion without a region: the settings shared with it (the grid, north) are still read."""
    client = client_with_inputs
    assert client.patch("/api/projects/p/criteria/1", json={"values": {"mode": "view"}}).status_code == 200
    assert client.get("/api/projects/p").json()["grid_plan"] is not None
    assert client.get("/api/projects/p/sun-path").status_code == 200
    assert client.post("/api/projects/p/runs", json={"produce": ["exporting"]}).status_code == 422


def test_a_duplicate_of_a_views_criterion_keeps_its_picks_and_writes_the_same_regions(client_with_inputs, projects_folder):
    client = client_with_inputs
    criterion_id = add_view_criterion(client)
    put_features(client, [SEA, HILLS])
    client.put(f"/api/projects/p/criteria/{criterion_id}/view-features", json={"ids": [2, 1]})
    copied = client.post(f"/api/projects/p/criteria/{criterion_id}/duplicate")
    assert copied.status_code == 200, copied.text
    assert copied.json()["view_feature_ids"] == [2, 1]
    assert (criterion_in_config(projects_folder, copied.json()["id"])["view_regions"]
            == criterion_in_config(projects_folder, criterion_id)["view_regions"])


def test_a_deleted_features_number_is_refused_for_a_new_feature(client_with_inputs):
    client = client_with_inputs
    put_features(client, [SEA, HILLS])
    put_features(client, [SEA])
    before = client.get("/api/projects/p/view-features").json()
    refused = put_features(client, [SEA, feature_body(2, "Ridge", [(40, 20)])])
    assert refused.status_code == 422 and "2" in refused.json()["detail"]
    assert client.get("/api/projects/p/view-features").json() == before
    stored = put_features(client, [SEA, feature_body(3, "Ridge", [(40, 20)])])
    assert stored.status_code == 200 and stored.json()["next_id"] == 4


def cells(*rows, north_deg=0.0):
    """The arguments of squares_of_cells from rows (az_low, az_high, altitude_low, altitude_high, region, open_empty, open_now)."""
    columns = list(zip(*rows))
    return [np.array(column, dtype=float) for column in columns[:4]] + [
        np.array(columns[4], dtype=np.int32), np.array(columns[5], dtype=float), np.array(columns[6], dtype=float), north_deg]


def test_the_cells_of_one_square_add_up_to_its_share_still_seen():
    """Square (5, 15) covers bearings 10 to 12 and altitudes 0 to 2: open 1 of 2 and 0 of 2 is 1 of 4."""
    assert squares_of_cells(*cells((10, 11, 0, 1, 0, 2.0, 1.0), (11, 12, 1, 2, 0, 2.0, 0.0))) == [
        {"squares": [[5, 15]], "still_seen": [0.25]}]


def test_a_cell_across_the_edge_of_a_square_counts_for_the_square_of_its_centre():
    [region] = squares_of_cells(*cells((11.5, 12.7, 1.5, 2.3, 0, 1.0, 1.0)))      # centre: bearing 12.1, altitude 1.9
    assert region["squares"] == [[6, 15]]


def test_north_turns_a_model_azimuth_into_a_bearing():
    """With north at 90 degrees a model azimuth of 100 is the bearing 10: 45 columns to the left of column 50."""
    assert squares_of_cells(*cells((100, 101, 0, 1, 0, 1.0, 1.0)))[0]["squares"] == [[50, 15]]
    assert squares_of_cells(*cells((100, 101, 0, 1, 0, 1.0, 1.0), north_deg=90.0))[0]["squares"] == [[5, 15]]
    assert squares_of_cells(*cells((-1, 0, 0, 1, 0, 1.0, 1.0)))[0]["squares"] == [[179, 15]]    # the bearing wraps past north


def test_a_square_without_weight_on_an_empty_site_has_no_share():
    assert squares_of_cells(*cells((10, 11, 0, 1, 0, 0.0, 0.0)))[0]["still_seen"] == [None]


def test_each_region_has_its_own_squares_and_cells_off_the_band_have_none():
    regions = squares_of_cells(*cells((10, 11, 0, 1, 1, 2.0, 2.0), (200, 201, -5, -4, 0, 4.0, 1.0), (40, 41, 50, 51, 0, 1.0, 1.0),
                                      (12, 13, 0, 1, 1, 2.0, 2.2)))
    assert regions == [{"squares": [[100, 12]], "still_seen": [0.25]},
                       {"squares": [[5, 15], [6, 15]], "still_seen": [1.0, 1.0]}]     # clipped to 1: open now a hair above the empty site


def squares_of_engine_cells(squares, north_deg, cell_count):
    """The squares squares_of_cells gives the one region the engine cuts from a feature of *squares* at 360 / *cell_count* degrees,
    the cells' edges passed as the run stores them (degrees, altitudes from their sines)."""
    cut = view_cells([region_of_feature(feature(squares=squares))], north_deg, 360.0 / cell_count)
    sin_low, sin_high, az_low, az_high = (cut.cells[:, i] for i in range(4))
    ones = np.ones(len(az_low))
    [region] = squares_of_cells(np.degrees(az_low), np.degrees(az_high), np.degrees(np.arcsin(sin_low)), np.degrees(np.arcsin(sin_high)),
                                cut.region_of_cell, ones, ones, north_deg)
    return sorted(tuple(square) for square in region["squares"])


@pytest.mark.slow
@pytest.mark.parametrize("north_deg", [0.0, 17.3, 123.456])
@pytest.mark.parametrize("squares", [
    [(column, row) for column in range(20, 40) for row in range(15, 18)],      # bearings 40 to 80, altitudes 0 to 6: bottom on the horizon
    [(column, row) for column in range(100, 105) for row in range(18, 21)],    # bearings 200 to 210, altitudes 6 to 12
], ids=["bottom on the horizon", "edges at bearings 200 and 210"])
def test_the_cells_of_a_feature_fall_in_its_own_squares_whatever_the_cell_size(squares, north_deg):
    """An odd count of cells centres a row of cells on the horizon, and some counts centre a column on a square's edge: the cells
    the engine gives a feature at such an edge count for the feature's square, not for the one beyond it."""
    for cell_count in [*range(363, 1441, 6), 1326, 1410, 2418]:
        assert squares_of_engine_cells(squares, north_deg, cell_count) == sorted(squares), cell_count


APP_VIEW_SQUARES_PATH = Path(__file__).resolve().parent.parent / "app" / "src" / "viewer" / "view_squares.ts"


def test_the_grid_of_squares_is_the_same_in_the_service_and_the_app():
    """The squares' grid is written in Python and in TypeScript: a difference would put a painted square in another direction, silently."""
    source = APP_VIEW_SQUARES_PATH.read_text(encoding="utf-8")
    found = re.search(r"export const GRID = \{ squareDeg: (-?\d+), columns: (-?\d+), rows: (-?\d+), bottomDeg: (-?\d+) \}", source)
    assert found is not None, "GRID in view_squares.ts is no longer written as one line this test reads; update the test"
    app_grid = tuple(int(value) for value in found.groups())
    assert app_grid == (view_features.SQUARE_DEG, view_features.COLUMNS, view_features.ROWS, view_features.BOTTOM_DEG)
    # The columns go once round the full circle of bearings.
    assert view_features.SQUARE_DEG * view_features.COLUMNS == 360


# ---- Ticked features: the project's sky obstacles ----

def top_of_config(projects_folder):
    return yaml.safe_load((projects_folder / "p" / "config.yaml").read_text(encoding="utf-8"))


def test_config_holds_the_ticked_features_as_sky_obstacles(client_with_inputs, projects_folder):
    client = client_with_inputs
    criterion_id = add_view_criterion(client)
    ticked = {**HILLS, "blocks_sun_and_sky": True}
    assert put_features(client, [SEA, ticked]).status_code == 200
    assert client.put(f"/api/projects/p/criteria/{criterion_id}/view-features", json={"ids": [1]}).status_code == 200
    stored = top_of_config(projects_folder)
    assert stored["sky_obstacles"] == [{"name": "Hills", "outlines": [outline_of_rectangle(40.0, 44.0, 2.0, 4.0)]}]
    assert all("sky_obstacles" not in entry for entry in stored["criteria"])
    load_chain(str(projects_folder / "p" / "config.yaml"))     # the engine reads the result


def test_unticking_the_last_feature_removes_sky_obstacles(client_with_inputs, projects_folder):
    client = client_with_inputs
    put_features(client, [{**SEA, "blocks_sun_and_sky": True}])
    assert "sky_obstacles" in top_of_config(projects_folder)
    assert put_features(client, [SEA]).status_code == 200
    assert "sky_obstacles" not in top_of_config(projects_folder)


def test_a_ticked_feature_without_squares_writes_nothing(client_with_inputs, projects_folder):
    client = client_with_inputs
    assert put_features(client, [feature_body(1, "Empty", [], blocks_sun_and_sky=True)]).status_code == 200
    assert "sky_obstacles" not in top_of_config(projects_folder)


def test_the_browser_cannot_send_sky_obstacles(client_with_inputs, projects_folder):
    client = client_with_inputs
    put_features(client, [{**HILLS, "blocks_sun_and_sky": True}])
    sent = [{"name": "Typed", "outlines": [[[0.0, 0.0], [90.0, 0.0], [90.0, 10.0], [0.0, 10.0]]]}]
    saved = client.put("/api/projects/p/shared-settings", json={"values": {"voxel_size": 2.0, "sky_obstacles": sent}})
    assert saved.status_code == 200, saved.text
    assert [obstacle["name"] for obstacle in top_of_config(projects_folder)["sky_obstacles"]] == ["Hills"]
    unticked = put_features(client, [HILLS])
    assert unticked.status_code == 200
    assert "sky_obstacles" not in top_of_config(projects_folder)
