"""The plots of preprocessing and thresholding (api_core/_diagnostics.py), read from the matplotlib figures."""
import json
import sys
import warnings
from types import SimpleNamespace

import numpy as np
import pytest
import torch

from _stage_scene import daylight_cube_config
from urbansolarcarver.api_core import _diagnostics as diagnostics

PLOTS_ON = SimpleNamespace(diagnostic_plots=True)


@pytest.fixture
def figures(monkeypatch):
    """The figures that are drawn during the test, in order."""
    drawn = []
    new_figure = diagnostics._new_figure

    def keep(**kwargs):
        drawn.append(new_figure(**kwargs))
        return drawn[-1]

    monkeypatch.setattr(diagnostics, "_new_figure", keep)
    return drawn


def _write_plots(folder, mode="daylight", patch_weights=None, north_deg=0.0):
    """Write the plots for eight scores and return the content of diagnostic.json."""
    diagnostics.write_preprocessing_diagnostics(
        {}, folder, SimpleNamespace(mode=mode, north_deg=north_deg, simulated_weights_path=None), PLOTS_ON,
        diagnostics.PreprocessingPlotInputs(np.arange(8.0), patch_weights, "m²", "m²"))
    return json.loads((folder / "diagnostic.json").read_text(encoding="utf-8"))


def test_every_sky_patch_is_drawn_where_the_scoring_has_it(tmp_path, figures):
    from urbansolarcarver.sun_and_sky.sky_patches import fetch_tregenza_patch_directions
    _write_plots(tmp_path, patch_weights=np.ones(145))
    east, north, up = fetch_tregenza_patch_directions(torch.device("cpu")).numpy()[:144].T
    bars = figures[0].axes[0].patches[:144]
    drawn = np.array([bar.get_x() + bar.get_width() / 2 for bar in bars])
    difference = np.angle(np.exp(1j * (drawn - np.arctan2(east, north))))
    assert np.degrees(np.abs(difference)).max() < 0.01
    altitude = 90.0 * (1.0 - np.array([bar.get_y() + bar.get_height() / 2 for bar in bars]))
    np.testing.assert_allclose(altitude, np.degrees(np.arcsin(up)), atol=2.0)    # a row is 12 degrees high


@pytest.mark.parametrize("north_deg, angles", [(0.0, [0, 90, 180, 270]), (200.0, [200, 290, 20, 110])])
def test_the_compass_letters_follow_the_north_of_the_model(tmp_path, figures, north_deg, angles):
    _write_plots(tmp_path, patch_weights=np.ones(145), north_deg=north_deg)
    axes = figures[0].axes[0]
    letters = {label.get_text(): float(np.degrees(tick)) for label, tick in zip(axes.get_xticklabels(), axes.get_xticks())}
    assert letters == pytest.approx(dict(zip("NESW", angles)))


def test_the_plots_of_the_weights_do_not_name_a_radiance(tmp_path, figures):
    """The weights of radiative cooling are heat lost to the sky, and those of daylight are shares."""
    _write_plots(tmp_path, mode="radiative_cooling", patch_weights=np.ones(145))
    assert [figure.axes[0].get_title() for figure in figures[:2]] == ["Weight of each sky patch", "Weight of each sky patch per steradian"]


def test_no_path_is_recorded_for_a_plot_that_was_not_drawn(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "matplotlib", None)
    written = _write_plots(tmp_path, patch_weights=np.ones(145))
    diagnostics.write_thresholding_diagnostics({}, tmp_path / "thr", diagnostics.ThresholdingPlotInputs(
        np.arange(8.0), 2.0, "cutoff", "m²"), True)
    thresholded = json.loads((tmp_path / "thr" / "diagnostic.json").read_text(encoding="utf-8"))
    assert "sky_patch_images" not in written and "score_histogram" not in written and "threshold_histogram" not in thresholded


@pytest.mark.parametrize("simulated", [0.0, 1.0])
def test_simulated_weights_are_not_compared_with_a_set_of_zeros(tmp_path, monkeypatch, simulated):
    """A warm period has no hour in which the balance temperature asks for sun. Preprocessing must not fail for a plot."""
    from urbansolarcarver.envelope import scoring
    from urbansolarcarver.settings import site_location
    from urbansolarcarver.sun_and_sky import sun
    monkeypatch.setattr(scoring, "get_weights", lambda *args, **kwargs: torch.full((145,), 1.0 - simulated))
    monkeypatch.setattr(sun, "sample_period", lambda settings: (None, [1]))
    monkeypatch.setattr(site_location, "site_of", lambda settings: None)
    settings = SimpleNamespace(mode="benefit", simulated_weights_path="weights.json", epw_path=None, balance_temperature=18.0,
                               balance_offset=2.0, north_deg=0.0, include_harm=False)
    diagnostics.write_preprocessing_diagnostics(
        {}, tmp_path, settings, PLOTS_ON, diagnostics.PreprocessingPlotInputs(np.arange(8.0), np.full(145, simulated), "kWh/m²", "kWh"))
    written = json.loads((tmp_path / "diagnostic.json").read_text(encoding="utf-8"))
    assert "sky_patch_comparison_image" not in written and len(written["sky_patch_images"]) == 2


def test_the_score_figures_of_preprocessing_cover_the_maximum_volume_only(tmp_path, figures):
    """Rays also cross cells outside the volume. Their scores decide nothing."""
    from urbansolarcarver import preprocessing
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        pre = preprocessing(daylight_cube_config(tmp_path, diagnostic_plots=True), tmp_path / "run" / "preprocessing")
    summary = json.loads((pre.out_dir / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8"))
    scores, occupied = np.load(pre.out_dir / "scores.npy"), np.load(pre.out_dir / "voxel_grid.npy").astype(bool)
    assert (scores[~occupied.reshape(scores.shape)] > 0).any()
    inside = scores[occupied.reshape(scores.shape)]
    assert summary["score_stats"]["count"] == summary["voxels_filled"] == inside.size
    assert summary["score_stats"]["nonzero_count"] == (inside > 0).sum()
    assert sum(bar.get_height() for bar in figures[-1].axes[0].patches) == (inside > 0).sum()


def test_the_histogram_of_a_whole_view_criterion_is_one_of_heights(tmp_path, figures):
    diagnostics.write_thresholding_diagnostics({}, tmp_path, diagnostics.ThresholdingPlotInputs(
        np.array([-1.0, 0.0, 3.0, 6.0]), 3.0, "view_from_height", "m"), True)
    axes = figures[0].axes[0]
    assert axes.get_title() == "Height of the highest view through each voxel"
    assert axes.get_xlabel() == "Height above the lowest test point [m]"
    assert [text.get_text() for text in axes.texts] == ["1 voxels at 0 (25%)"]
