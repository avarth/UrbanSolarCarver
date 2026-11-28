import numpy as np
import pytest
from urbansolarcarver.view_regions import MAX_VIEW_CELLS, cell_size_deg, outline_crosses_itself, ray_side, view_cells

SEA = {"name": "Sea", "outline": [[190, -6], [260, -6], [260, 0], [190, 0]], "starts_at_m": 400.0}
RIDGE = {"name": "Ridge", "outline": [[80, 0], [130, 0], [130, 6], [80, 6]]}


def test_a_rectangle_gives_one_cell_per_step_of_bearing_and_half_step_of_altitude():
    cells = view_cells([SEA], north_deg=0.0, cell_deg=1.0)
    assert len(cells.cells) == 70 * 12
    assert cells.weights.sum() == pytest.approx(1.0)
    assert np.degrees(cells.cells[:, 2]).min() == pytest.approx(190.0)
    assert np.degrees(np.arcsin(cells.cells[:, 0])).min() == pytest.approx(-6.0)
    assert (cells.starts_at_m == 400.0).all() and np.isnan(cells.level_m).all()


def test_a_cell_weighs_its_solid_angle_and_centres_are_unit_vectors():
    cells = view_cells([RIDGE], 0.0, 1.0)
    solid = (cells.cells[:, 1] - cells.cells[:, 0]) * (cells.cells[:, 3] - cells.cells[:, 2])
    assert np.allclose(cells.weights, solid / solid.sum())
    assert np.allclose(np.linalg.norm(cells.centres, axis=1), 1.0)
    east = cells.centres[np.argmin(np.abs(np.degrees(cells.cells[:, 2:].mean(axis=1)) - 90.5))]
    assert east[0] > 0.99 and abs(east[1]) < 0.02          # bearing 90 is +X, north is +Y


def test_north_deg_turns_bearings_into_the_model_frame():
    plain, turned = view_cells([RIDGE], 0.0, 1.0), view_cells([RIDGE], 30.0, 1.0)
    assert np.allclose(turned.cells[:, 2:], plain.cells[:, 2:] + np.radians(30.0))


def test_an_outline_across_north_equals_the_same_outline_shifted():
    across = {"name": "N", "outline": [[350, 0], [10, 0], [10, 4], [350, 4]]}
    shifted = {"name": "N", "outline": [[20, 0], [40, 0], [40, 4], [20, 4]]}
    wide = {"name": "N", "outline": [[-10, 0], [370, 0], [370, 4], [-10, 4]]}     # same as 350 to 10
    a, b = view_cells([across], 0.0, 1.0), view_cells([shifted], 0.0, 1.0)
    assert len(a.cells) == len(b.cells) == 20 * 8
    assert len(view_cells([wide], 0.0, 1.0).cells) == len(a.cells)


def test_overlapping_regions_count_a_cell_once_for_the_first_region():
    twice = view_cells([RIDGE, dict(RIDGE, name="Again")], 0.0, 1.0)
    assert len(twice.cells) == len(view_cells([RIDGE], 0.0, 1.0).cells)
    assert (twice.region_of_cell == 0).all()


def test_a_triangle_keeps_the_cells_whose_centre_lies_inside():
    triangle = {"name": "Peak", "outline": [[100, 0], [110, 0], [105, 5]]}
    cells = view_cells([triangle], 0.0, 1.0)
    assert 0 < len(cells.cells) < 10 * 10
    assert len(cells.cells) == pytest.approx(50, abs=6)          # half of the 10 by 5 degree box, in 1 by 0.5 cells


def test_cell_size_follows_the_voxel_and_the_distance():
    assert cell_size_deg(1.0, 190.0, 16) == 1.0                  # 0.30 degree spacing times 4, capped at 1
    assert cell_size_deg(1.0, 600.0, 4) == pytest.approx(np.degrees(1 / 600) * 2)
    assert cell_size_deg(0.5, 3000.0, 4) == 0.1                  # floor
    assert ray_side(1) == 2 and ray_side(16) == 4


def test_too_many_cells_are_refused_with_the_count():
    # Corners step by under 180 degrees, so the outline winds across the whole range of bearing.
    everything = {"name": "All", "outline": [[0, -80], [120, -80], [240, -80], [359.9, -80],
                                              [359.9, 80], [240, 80], [120, 80], [0, 80]]}
    with pytest.raises(ValueError, match=str(MAX_VIEW_CELLS)):
        view_cells([everything], 0.0, 0.1)


def test_an_outline_that_holds_no_cell_centre_is_refused_by_name():
    sliver = {"name": "Sliver", "outline": [[0, 0], [0.2, 0], [0.2, 0.2], [0, 0.2]]}
    with pytest.raises(ValueError, match="Sliver"):
        view_cells([sliver], 0.0, 1.0)


def test_an_outline_that_crosses_itself_is_found_across_the_north_seam():
    assert outline_crosses_itself([[0, 0], [10, 5], [10, 0], [0, 5]])
    assert not outline_crosses_itself(SEA["outline"])
    assert not outline_crosses_itself([[350, 0], [10, 0], [10, 6], [350, 6]])      # a rectangle over north
    assert outline_crosses_itself([[350, 0], [10, 5], [10, 0], [350, 5]])
