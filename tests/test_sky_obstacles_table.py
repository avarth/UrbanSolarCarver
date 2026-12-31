"""The table of sky obstacles: 0.5 degree cells of bearing and altitude, and the lookup of a direction in it."""

import math

import numpy as np
import pytest
import torch

from urbansolarcarver.rays.warp_kernels import dda_backend_available

DEVICES = [torch.device("cpu")] + ([torch.device("cuda")] if torch.cuda.is_available() else [])
DEVICES = [d for d in DEVICES if dda_backend_available(d)]
pytestmark = pytest.mark.skipif(not DEVICES, reason="Warp unavailable")


def _direction(azimuth_deg: float, altitude_deg: float) -> list[float]:
    """The unit vector of a model-frame azimuth and an altitude, as view_regions._cut writes it."""
    az, alt = math.radians(azimuth_deg), math.radians(altitude_deg)
    return [math.cos(alt) * math.sin(az), math.cos(alt) * math.cos(az), math.sin(alt)]


def _rectangle(from_deg, to_deg, bottom_deg, top_deg):
    return {"name": "box", "outlines": [[[from_deg, bottom_deg], [to_deg, bottom_deg], [to_deg, top_deg],
                                         [from_deg, top_deg]]]}


def _behind(obstacles, north_deg, directions, device):
    from urbansolarcarver.rays.sky_obstacles import behind_obstacles, obstacle_table
    table = obstacle_table(obstacles, north_deg, device)
    return behind_obstacles(table, torch.tensor(directions, dtype=torch.float32, device=device)).cpu().numpy()


@pytest.mark.parametrize("device", DEVICES)
def test_a_rectangle_blocks_the_directions_inside_it(device):
    directions = [_direction(180, 5), _direction(165, 5), _direction(180, 12), _direction(180, -3)]
    answer = _behind([_rectangle(170, 190, 0, 10)], 0.0, directions, device)
    assert answer.tolist() == [True, False, False, False]


@pytest.mark.parametrize("device", DEVICES)
def test_north_turns_the_model_directions_into_bearings(device):
    directions = [_direction(210, 5), _direction(180, 5)]
    answer = _behind([_rectangle(170, 190, 0, 10)], 30.0, directions, device)
    assert answer.tolist() == [True, False]


@pytest.mark.parametrize("device", DEVICES)
def test_an_outline_across_north_blocks_both_sides(device):
    outline = {"name": "across", "outlines": [[[350, 0], [10, 0], [10, 8], [350, 8]]]}
    directions = [_direction(355, 4), _direction(5, 4), _direction(20, 4)]
    answer = _behind([outline], 0.0, directions, device)
    assert answer.tolist() == [True, True, False]


@pytest.mark.parametrize("device", DEVICES)
def test_the_kernel_agrees_with_the_table_on_random_directions(device):
    from urbansolarcarver.rays.sky_obstacles import CELL_DEG, ROWS, obstacle_cells
    obstacles = [_rectangle(100, 220, 5, 40), _rectangle(340, 380, -10, 12)]
    north = 37.0
    rng = np.random.default_rng(7)
    vectors = rng.normal(size=(20000, 3))
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    vectors = vectors.astype(np.float32)

    bearing = np.mod(np.degrees(np.arctan2(vectors[:, 0].astype(np.float64), vectors[:, 1].astype(np.float64))) - north, 360.0)
    altitude = np.degrees(np.arcsin(np.clip(vectors[:, 2].astype(np.float64), -1, 1)))
    cells = obstacle_cells(obstacles)
    column = np.clip(np.floor(bearing / CELL_DEG).astype(int), 0, 719)
    row = np.clip(np.floor((altitude + 90) / CELL_DEG).astype(int), 0, ROWS - 1)
    expected = cells[column * ROWS + row].astype(bool)

    def edge_distance(value, offset):
        scaled = (value + offset) / CELL_DEG
        return np.abs(scaled - np.round(scaled)) * CELL_DEG
    clear = (edge_distance(bearing, 0) > 1e-3) & (edge_distance(altitude, 90) > 1e-3)
    assert clear.sum() > 19000

    answer = _behind(obstacles, north, vectors.tolist(), device)
    assert expected.any() and not expected.all()
    np.testing.assert_array_equal(answer[clear], expected[clear])


def test_the_app_squares_are_held_exactly():
    from urbansolarcarver.local_web_service.api_models import ViewFeatureJson
    from urbansolarcarver.local_web_service.view_features import region_of_feature
    from urbansolarcarver.rays.sky_obstacles import ROWS, obstacle_cells
    squares = [(column, row) for column in range(85, 90) for row in range(15, 18)]
    region = region_of_feature(ViewFeatureJson(id=1, name="ridge", colour="#336699", squares=squares))
    cells = obstacle_cells([region]).reshape(720, ROWS)
    columns, rows = np.nonzero(cells)
    assert cells.sum() == 20 * 12
    assert (columns.min(), columns.max()) == (340, 359)    # bearings 170 to 180
    assert (rows.min(), rows.max()) == (180, 191)           # altitudes 0 to 6


@pytest.mark.parametrize("device", DEVICES)
def test_no_obstacle_gives_no_table(device):
    from urbansolarcarver.rays.sky_obstacles import obstacle_table
    assert obstacle_table(None, 0.0, device) is None
    assert obstacle_table([], 0.0, device) is None


@pytest.mark.parametrize("device", DEVICES)
def test_no_directions_give_an_empty_answer(device):
    from urbansolarcarver.rays.sky_obstacles import behind_obstacles, obstacle_table
    table = obstacle_table([_rectangle(170, 190, 0, 10)], 0.0, device)
    answer = behind_obstacles(table, torch.zeros((0, 3), dtype=torch.float32, device=device))
    assert answer.dtype == torch.bool and answer.shape == (0,)


@pytest.mark.parametrize("device", DEVICES)
def test_straight_up_and_the_bearing_just_under_360_are_held(device):
    reaching_zenith = {"name": "up", "outlines": [[[0, 80], [120, 80], [240, 80], [240, 90], [120, 90], [0, 90]]]}
    assert _behind([reaching_zenith], 0.0, [[0.0, 0.0, 1.0]], device).tolist() == [True]
    assert _behind([_rectangle(170, 190, 0, 10)], 0.0, [[0.0, 0.0, 1.0]], device).tolist() == [False]
    # Bearing -1e-6 degrees is just under 360: column 719, in an obstacle of 358 to 360 degrees.
    just_under = _direction(-1e-6, 5)
    assert _behind([_rectangle(358, 360, 0, 10)], 0.0, [just_under], device).tolist() == [True]
