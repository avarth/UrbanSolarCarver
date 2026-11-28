"""protect_hidden_views, a setting of a view criterion: with it on, the context (existing buildings) hides no sight line
of that criterion, while the terrain and the ground rule still do. On the plot scene (tests/_plot_scene.py), with a wall
1 m south of the facade, wider and higher than it, as the context."""
import json
from pathlib import Path

import numpy as np
import pytest
import yaml

from _plot_scene import SCENE_SETTINGS, plot_scene
from test_view_ground import _terrain_sheet
from test_view_mode import SOUTH, _scores, _wall_before_the_facade
from test_view_threshold import _view
from urbansolarcarver.errors import UrbanSolarCarverWarning
from urbansolarcarver.load_config import build_config

BELOW_THE_HORIZON = {"name": "Sea", "outline": [[150, -20], [210, -20], [210, 0], [150, 0]]}


def _summary(folder) -> dict:
    """The preprocessing diagnostics of the run in *folder* (``folder/run/preprocessing``)."""
    return json.loads((Path(folder) / "run" / "preprocessing" / "diagnostics" / "diagnostic.json").read_text())


def _rays_dropped(folder, protect_hidden_views):
    """Preprocess the region below the horizon with a terrain sheet 2 m below the foot of the plot and the wall as the
    context; return the sub-rays the run dropped."""
    from urbansolarcarver import preprocessing
    folder = Path(folder)
    scene = plot_scene(folder)
    config = scene.config(folder / "run", "view", view_regions=[BELOW_THE_HORIZON], terrain_path=_terrain_sheet(folder, -2.0),
                          context_path=_wall_before_the_facade(folder), protect_hidden_views=protect_hidden_views)
    preprocessing(config, folder / "run" / "preprocessing")
    return _summary(folder)["context"]["rays_dropped"]


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:preprocessing.*have every ray blocked")
def test_by_default_a_view_the_context_hides_scores_nothing(tmp_path):
    assert _scores(tmp_path, view_regions=[SOUTH], context_path=_wall_before_the_facade(tmp_path)).max() == 0.0


@pytest.mark.slow
def test_with_the_option_the_hidden_view_scores_as_without_context_blocking(tmp_path):
    wall = _wall_before_the_facade(tmp_path)
    protected = _scores(tmp_path / "a", view_regions=[SOUTH], context_path=wall, protect_hidden_views=True)
    unblocked = _scores(tmp_path / "b", view_regions=[SOUTH], context_path=wall, context_blocks_rays=False)
    assert protected.max() > 0.0 and np.array_equal(protected, unblocked)


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:preprocessing.*have every ray blocked")
def test_the_terrain_still_hides_with_the_option(tmp_path):
    """A region below the horizon, a terrain sheet and the wall as context: with the option on the run still drops
    sub-rays (those that land on the terrain), and fewer than with the option off."""
    on, off = _rays_dropped(tmp_path / "a", protect_hidden_views=True), _rays_dropped(tmp_path / "b", protect_hidden_views=False)
    assert 0 < on < off


def _summary_and_report(folder, **values):
    """Run the plot scene in mode view with the SOUTH region and the wall as the context to exporting; return the
    preprocessing summary and the run report."""
    from urbansolarcarver import run_pipeline
    folder = Path(folder)
    scene = plot_scene(folder)
    config = scene.config(folder / "run", "view", view_regions=[SOUTH], context_path=_wall_before_the_facade(folder),
                          threshold="carve_fraction", carve_fraction=0.5, **values)
    run_pipeline(config, folder / "run")
    return _summary(folder), (folder / "run" / "run_report.md").read_text(encoding="utf-8")


@pytest.mark.slow
def test_the_summary_and_the_report_say_the_option_is_on(tmp_path):
    summary, report = _summary_and_report(tmp_path, protect_hidden_views=True)
    assert summary["view"]["protect_hidden_views"] is True
    assert "do not hide" in report
    # No terrain and no region with a start: the context removed its columns but dropped no ray, and the report says none.
    assert summary["context"]["context_used"] and summary["context"]["rays_dropped"] == 0
    assert all(line.startswith("- **Rays dropped:** 0 ") for line in report.splitlines() if "Rays dropped" in line)


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:preprocessing.*have every ray blocked")
@pytest.mark.filterwarnings("ignore:Thresholding produced an all-True mask")
@pytest.mark.filterwarnings("ignore:The view asked for is already kept")
def test_the_report_says_nothing_of_it_when_the_option_is_off(tmp_path):
    summary, report = _summary_and_report(tmp_path)
    assert summary["view"]["protect_hidden_views"] is False and "do not hide" not in report


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:preprocessing.*have every ray blocked")
@pytest.mark.filterwarnings("ignore:Thresholding produced an all-True mask")
@pytest.mark.filterwarnings("ignore:The view asked for is already kept")
@pytest.mark.filterwarnings("ignore:thresholding. no test point sees")
def test_the_view_measure_counts_the_hidden_view(tmp_path):
    """With the wall as context: by default no test point has a view on an empty site (view kept is None, the issue
    view_no_open_rays); with the option on the view kept is a number and view_kept: 1.0 is reached."""
    _, hidden, issues = _view(tmp_path / "a", context_path=_wall_before_the_facade(tmp_path), view_kept=1.0)
    assert hidden["view_kept"] is None and any(issue.code == "view_no_open_rays" for issue in issues)
    _, protected, issues = _view(tmp_path / "b", context_path=_wall_before_the_facade(tmp_path), view_kept=1.0,
                                 protect_hidden_views=True)
    assert protected["view_kept"] == pytest.approx(1.0, abs=1e-6) and protected["points_with_view"] > 0
    assert not any(issue.code == "view_no_open_rays" for issue in issues)


def test_the_option_in_another_mode_only_warns(tmp_path):
    scene = plot_scene(tmp_path)
    base = dict(max_volume_path=str(scene.volume), test_surface_path=str(scene.facade), out_dir=str(tmp_path / "run"))
    with pytest.warns(UrbanSolarCarverWarning, match="does not use: protect_hidden_views"):
        config = build_config({**base, "mode": "daylight", "protect_hidden_views": True})
    assert config.mode == "daylight"


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:preprocessing.*have every ray blocked")
@pytest.mark.filterwarnings("ignore:Thresholding produced an all-True mask")
@pytest.mark.filterwarnings("ignore:The view asked for is already kept")
def test_a_daylight_criterion_in_the_same_chain_keeps_the_context_blocking(tmp_path):
    """A chain of daylight then view with protect_hidden_views on, the wall as context: the daylight criterion's
    preprocessing reports rays dropped by the context as it does alone."""
    from urbansolarcarver import preprocessing, run_chain
    from urbansolarcarver.chain_config import load_chain
    wall = _wall_before_the_facade(tmp_path)
    alone_folder = tmp_path / "alone"
    scene = plot_scene(alone_folder)
    preprocessing(scene.config(alone_folder / "run", "daylight", context_path=wall), alone_folder / "run" / "preprocessing")
    alone = _summary(alone_folder)["context"]["rays_dropped"]

    folder = tmp_path / "chain"
    scene = plot_scene(folder)
    data = dict(max_volume_path=str(scene.volume), context_path=str(wall), out_dir=str(folder / "run"), **SCENE_SETTINGS,
                criteria=[
                    {"mode": "daylight", "test_surface_path": str(scene.facade), "carve_fraction": 0.4},
                    {"mode": "view", "test_surface_path": str(scene.facade), "view_regions": [SOUTH],
                     "protect_hidden_views": True, "threshold": "carve_fraction", "carve_fraction": 0.4},
                ])
    path = folder / "chain.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    result = run_chain(load_chain(str(path)), folder / "run", produce=("thresholding",))
    daylight, view = (json.loads((Path(criterion.preprocessing.out_dir) / "diagnostics" / "diagnostic.json").read_text())
                      for criterion in result.criteria)
    assert alone > 0 and daylight["context"]["rays_dropped"] == alone
    assert view["view"]["protect_hidden_views"] is True and view["context"]["rays_dropped"] == 0
