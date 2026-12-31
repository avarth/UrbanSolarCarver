import math
from types import SimpleNamespace

import numpy as np
import pytest
from pydantic import ValidationError
from urbansolarcarver.errors import ViewRegionTooSmallError
from urbansolarcarver.settings.pydantic_schemas import ViewRegion
from urbansolarcarver.settings.view_regions import (
    MAX_VIEW_CELLS, MAX_VIEW_SUB_RAYS, cell_size_deg, cells_of_run, outline_crosses_itself, outlines_of, ray_side,
    outline_mask, view_cells,
)

SEA = {"name": "Sea", "outline": [[190, -6], [260, -6], [260, 0], [190, 0]], "starts_at_m": 400.0}
RIDGE = {"name": "Ridge", "outline": [[80, 0], [130, 0], [130, 6], [80, 6]]}


def test_outline_mask_marks_the_centres_inside_an_outline_across_north():
    outline = [[356.0, 0.0], [360.0, 0.0], [364.0, 0.0], [364.0, 2.0], [360.0, 2.0], [356.0, 2.0]]
    mask = outline_mask(outline, np.array([1.0, 357.0, 359.0, 100.0]), np.array([-1.0, 1.0, 3.0]))
    assert mask.shape == (4, 3)
    assert {tuple(i) for i in np.argwhere(mask)} == {(0, 1), (1, 1), (2, 1)}


def test_a_rectangle_gives_one_cell_per_step_of_bearing_and_half_step_of_altitude():
    cells = view_cells([SEA], north_deg=0.0, cell_deg=1.0)
    assert len(cells.cells) == 70 * 12
    assert cells.weights.sum() == pytest.approx(1.0)
    assert np.degrees(cells.cells[:, 2]).min() == pytest.approx(190.0)
    assert np.degrees(np.arcsin(cells.cells[:, 0])).min() == pytest.approx(-6.0)
    assert (cells.starts_at_m == 400.0).all() and np.isnan(cells.level_m).all()


def test_a_full_turn_written_from_0_to_360_is_the_whole_horizon():
    # What the app writes for From 0 and To 360: a corner every 90 degrees, the last at 360, the closing edge back to 0.
    whole = {"name": "All", "outline": [[0, 0], [90, 0], [180, 0], [270, 0], [360, 0], [360, 10], [270, 10], [180, 10], [90, 10], [0, 10]]}
    ViewRegion(**whole)
    cells = view_cells([whole], north_deg=17.0, cell_deg=1.0)
    assert len(cells.cells) == 360 * 20
    assert np.degrees(cells.cells[:, 2]).min() == pytest.approx(17.0)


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
    # The second region covers the first and 10 degrees more: the shared cells are the first's, counted once.
    wider = {"name": "Wider", "outline": [[80, 0], [140, 0], [140, 6], [80, 6]]}
    both = view_cells([RIDGE, wider], 0.0, 1.0)
    assert len(both.cells) == len(view_cells([wider], 0.0, 1.0).cells)
    assert (both.region_of_cell == 0).sum() == len(view_cells([RIDGE], 0.0, 1.0).cells)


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


def test_a_cell_size_given_directly_that_makes_too_many_cells_is_refused_with_the_count(monkeypatch):
    monkeypatch.setattr("urbansolarcarver.settings.view_regions.MAX_VIEW_CELLS", 100)
    with pytest.raises(ValueError, match="600 direction cells .* above the limit of 100"):
        view_cells([RIDGE], 0.0, 1.0)                        # 50 by 12 cells


def test_the_guard_of_view_cells_admits_every_run_at_four_rays_per_cell():
    assert MAX_VIEW_CELLS * 4 == MAX_VIEW_SUB_RAYS


def _run_cells(far_m, rays_per_patch, region, voxel_size=1.0):
    """The cells of a run with one test point at the origin whose farthest grid corner is *far_m* away."""
    settings = SimpleNamespace(voxel_size=voxel_size, rays_per_patch=rays_per_patch, view_regions=[region], north_deg=0.0)
    return cells_of_run(settings, np.zeros((1, 3)), (0.0, 0.0, 0.0), far_m / math.sqrt(3.0), frame_z=0.0,
                        default_level=0.0)


SKYLINE = {"name": "Skyline", "outline": [[90, 0], [270, 0], [270, 10], [90, 10]]}      # 180 by 10 degrees


@pytest.mark.parametrize("far_m, rays_per_patch, region, cells", [
    (306.0, 4, SKYLINE, 25974), (306.0, 16, SKYLINE, 6507), (600.0, 4, SEA, 22692)])
def test_regions_within_the_sub_ray_limit_keep_the_cell_size_the_voxel_rule_gives(far_m, rays_per_patch, region, cells):
    """Cases a limit of 20,000 cells refused at 4 rays per cell: they trace about 100,000 sub-rays per test point."""
    run = _run_cells(far_m, rays_per_patch, region)
    assert len(run.cells.weights) == cells
    assert run.cell_deg == run.cell_deg_wanted


@pytest.mark.parametrize("rays_per_patch", [4, 16])
def test_regions_above_the_sub_ray_limit_get_larger_cells(rays_per_patch):
    """Cases a limit of 20,000 cells refused at 4 and at 16 rays per cell. The cells grow only about as much as needed:
    measured 2026-11-28, 319,644 sub-rays at 4 rays and 293,888 at 16."""
    run = _run_cells(1200.0, rays_per_patch, SEA)
    sub_rays = len(run.cells.weights) * ray_side(rays_per_patch) ** 2
    assert 0.8 * MAX_VIEW_SUB_RAYS <= sub_rays <= MAX_VIEW_SUB_RAYS
    assert run.cell_deg > run.cell_deg_wanted


def test_coarsened_cells_may_be_wider_than_one_degree():
    everything = {"name": "All", "outline": [[0, -80], [120, -80], [240, -80], [359.9, -80],
                                              [359.9, 80], [240, 80], [120, 80], [0, 80]]}
    run = _run_cells(50.0, 16, everything)
    assert run.cell_deg_wanted == 1.0 and run.cell_deg > 1.0
    assert len(run.cells.weights) * 16 <= MAX_VIEW_SUB_RAYS


def test_an_outline_that_holds_no_cell_centre_is_refused_by_name():
    sliver = {"name": "Sliver", "outline": [[0, 0], [0.2, 0], [0.2, 0.2], [0, 0.2]]}
    with pytest.raises(ViewRegionTooSmallError, match="Sliver") as refusal:
        view_cells([sliver], 0.0, 1.0)
    assert refusal.value.values == {"region": "Sliver"}         # the app words the failure from it


def test_an_outline_that_crosses_itself_is_found_across_the_north_seam():
    assert outline_crosses_itself([[0, 0], [10, 5], [10, 0], [0, 5]])
    assert not outline_crosses_itself(SEA["outline"])
    assert not outline_crosses_itself([[350, 0], [10, 0], [10, 6], [350, 6]])      # a rectangle over north
    assert outline_crosses_itself([[350, 0], [10, 5], [10, 0], [350, 5]])


RECT = [[10, 0], [30, 0], [30, 10], [10, 10]]
LEFT, RIGHT = [[10, 0], [20, 0], [20, 10], [10, 10]], [[20, 0], [30, 0], [30, 10], [20, 10]]


@pytest.mark.parametrize("cell_deg", [1.0, 0.5, 8.0])      # at 8 a cell centre lies on the shared edge (bearing 20)
def test_two_outlines_sharing_an_edge_give_the_cells_of_their_union(cell_deg):
    one = view_cells([{"name": "a", "outline": RECT}], 0.0, cell_deg)
    two = view_cells([{"name": "a", "outlines": [LEFT, RIGHT]}], 0.0, cell_deg)
    assert np.array_equal(one.cells, two.cells) and np.allclose(one.weights, two.weights)


def test_separate_outlines_of_one_region_are_one_region():
    cells = view_cells([{"name": "a", "outlines": [LEFT, [[100, 0], [110, 0], [110, 10], [100, 10]]]}], 0.0, 1.0)
    assert set(cells.region_of_cell) == {0} and len(cells.weights) == 400      # 10 columns by 20 rows, twice


def test_a_region_holds_no_cell_only_when_all_its_outlines_hold_none():
    tiny = [[50.1, 0.1], [50.2, 0.1], [50.2, 0.2]]
    view_cells([{"name": "a", "outlines": [LEFT, tiny]}], 0.0, 1.0)          # no error
    with pytest.raises(ValueError, match="holds no cell"):
        view_cells([{"name": "a", "outlines": [tiny]}], 0.0, 1.0)


def test_a_region_wholly_inside_an_earlier_region_is_refused_by_name():
    # Its cells all belong to the earlier region, so it would report no view at all and say nothing.
    outer = {"name": "Sea", "outline": [[0, 0], [20, 0], [20, 10], [0, 10]]}
    inner = {"name": "Island", "outline": [[5, 2], [10, 2], [10, 6], [5, 6]]}
    with pytest.raises(ValueError, match="view region 'Island' lies inside 'Sea'"):
        view_cells([outer, inner], 0.0, 1.0)
    cells = view_cells([inner, outer], 0.0, 1.0)            # the other order: each has cells
    assert set(cells.region_of_cell) == {0, 1}


def test_view_region_takes_outline_or_outlines_not_both_and_not_neither():
    ViewRegion(name="a", outline=RECT)
    ViewRegion(name="a", outlines=[LEFT, RIGHT])
    for bad in ({"outline": RECT, "outlines": [LEFT]}, {}, {"outlines": []}, {"outlines": [[[0, 0], [1, 1]]]}):
        with pytest.raises(ValidationError):
            ViewRegion(name="a", **bad)


def test_outlines_of_gives_a_list_of_outlines_for_a_mapping_and_an_object():
    assert outlines_of({"name": "a", "outline": RECT}) == [RECT]
    assert outlines_of({"name": "a", "outlines": [LEFT, RIGHT]}) == [LEFT, RIGHT]
    assert [[list(c) for c in o] for o in outlines_of(ViewRegion(name="a", outline=RECT))] == [RECT]
    assert [[list(c) for c in o] for o in outlines_of(ViewRegion(name="a", outlines=[LEFT, RIGHT]))] == [LEFT, RIGHT]
