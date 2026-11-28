"""The ground rule of the view mode: a sub-ray that comes down to a region's level closer than the region's "starts at"
distance lands on land and is dropped, as if the context blocked it."""
import json
import math

import pytest
import torch

from _plot_scene import plot_scene


def _status(height, altitude_deg, reach, level=0.0):
    """Status of the sub-rays of one cell 1 degree wide and 0.2 degree high around *altitude_deg*, facing south,
    from a point *height* m up, with the ground rule alone (no mesh)."""
    from urbansolarcarver.ray_tracing import SkySubRays, mesh_blocks_sky_sub_rays
    low, high = math.radians(altitude_deg - 0.1), math.radians(altitude_deg + 0.1)
    cells = torch.tensor([[math.sin(low), math.sin(high), math.radians(179.5), math.radians(180.5)]])
    blocking = mesh_blocks_sky_sub_rays(
        None, torch.tensor([[0.0, 0.0, height]]), torch.tensor([0]), torch.tensor([0], dtype=torch.int32),
        torch.tensor([[0.0, -1.0, 0.0]]), SkySubRays(2, cells), torch.tensor([1.0]), 1000.0,
        ground=(torch.tensor([reach]), torch.tensor([level])))
    status = blocking.status
    assert status.shape == (4,)
    # Every sub-ray the point faces counts, and the blocked ones count in the blocked sums.
    assert int(blocking.rays_of_point[0]) == int((status != 2).sum())
    assert int(blocking.blocked_of_point[0]) == int((status == 1).sum())
    return status


def test_a_ray_that_lands_before_the_start_is_blocked():
    assert (_status(height=10.0, altitude_deg=-45.0, reach=20.0) == 1).all()      # lands 10 m out


def test_a_ray_that_lands_beyond_the_start_is_free():
    assert (_status(height=10.0, altitude_deg=-45.0, reach=5.0) == 0).all()


def test_a_point_at_or_below_the_level_sees_nothing_below_the_horizon():
    assert (_status(height=0.0, altitude_deg=-2.0, reach=400.0) == 1).all()


def test_rays_above_the_horizon_and_cells_without_a_start_are_untouched():
    assert (_status(height=10.0, altitude_deg=3.0, reach=400.0) == 0).all()
    assert (_status(height=10.0, altitude_deg=-45.0, reach=0.0) == 0).all()


def test_the_level_of_the_region_moves_the_landing():
    assert (_status(height=10.0, altitude_deg=-45.0, reach=20.0, level=-30.0) == 0).all()   # lands 40 m out


def _preprocess(folder, **values):
    """Preprocess the view mode on the plot scene (tests/_plot_scene.py) written into *folder*."""
    from urbansolarcarver import preprocessing
    scene = plot_scene(folder)
    return preprocessing(scene.config(folder / "run", "view", **values), folder / "run" / "preprocessing")


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:.*view region 'Sea' goes below the horizon")
def test_below_the_horizon_without_ground_warns_by_region_name(tmp_path):
    result = _preprocess(tmp_path, view_regions=[{"name": "Sea", "outline": [[150, -20], [210, -20], [210, 0], [150, 0]]}])
    assert any(issue.code == "view_below_horizon_without_ground" and "Sea" in issue.message for issue in result.issues)


SEA_WITH_A_START = {"name": "Sea", "outline": [[150, -20], [210, -20], [210, 0], [150, 0]], "starts_at_m": 50.0}


def _context_summary(folder):
    """The ``context`` block of the diagnostics of the run of ``_preprocess`` in *folder*."""
    summary = json.loads((folder / "run" / "preprocessing" / "diagnostics" / "diagnostic.json").read_text())
    return summary.get("context")


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:preprocessing.*have every ray blocked")   # the lowest points stand at the level
def test_without_context_the_land_drops_are_reported(tmp_path):
    """No context and no terrain: the ground rule alone drops the rays that land within 50 m of the facade."""
    _preprocess(tmp_path, context_path=None, view_regions=[SEA_WITH_A_START])
    context = _context_summary(tmp_path)
    assert context["rays_dropped"] > 0 and context["rays_dropped"] < context["rays_total"]
    assert not context["context_used"] and not context["terrain_used"] and context["ground_rule_used"]


def test_the_report_names_the_ground_and_no_context_when_only_the_ground_dropped_rays():
    from urbansolarcarver.api_core._reporting import _context_lines
    lines = _context_lines({"context_used": False, "terrain_used": False, "ground_rule_used": True,
                            "rays_total": 100, "rays_dropped": 40, "weight_dropped_share": 0.4})
    assert "- **Used:** the ground before a view region starts" in lines
    assert not any("context blocking" in line or "not closed" in line for line in lines)


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:preprocessing.*have every ray blocked")
def test_points_whose_every_ray_lands_on_land_are_reported_with_the_ground(tmp_path):
    """The region's level is 5 m up, so the test points below it see every ray of the sea land at once."""
    result = _preprocess(tmp_path, context_path=None, view_regions=[{**SEA_WITH_A_START, "level_m": 5.0}])
    blocked = [issue.message for issue in result.issues if issue.code == "test_points_blocked"]
    assert len(blocked) == 1 and "the ground before a region starts" in blocked[0]


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:preprocessing.*have every ray blocked")   # the lowest points stand at the level
def test_a_region_below_the_horizon_with_a_start_does_not_warn(tmp_path):
    result = _preprocess(tmp_path, view_regions=[{"name": "Sea", "outline": [[150, -20], [210, -20], [210, 0], [150, 0]],
                                                   "starts_at_m": 50.0}])
    assert not any(issue.code == "view_below_horizon_without_ground" for issue in result.issues)
