"""The four sky-patch modes score the plot scene (tests/_plot_scene.py) as they did before the view mode came in.

tests/data/capture_sky_mode_scores.py wrote the scores with the code of 2026-11-27, before the weighted carver learned
to trace view cells. Radiative cooling needs a test surface that faces up, so it scores the street in front of the
neighbour's facade instead of the facade (``STREET``).
"""
from pathlib import Path

import numpy as np
import pytest
import trimesh

from _plot_scene import FACADE_NORTHING, PLOT_HALF_WIDTH, grid_before_2026_12_28, plot_scene

DATA = Path(__file__).parent / "data"
MODES = ("daylight", "radiative_cooling", "irradiance", "benefit")
# The street between the plot and the facade, 1 m in from both, facing up: corners counter-clockwise seen from above.
STREET = [[-PLOT_HALF_WIDTH, PLOT_HALF_WIDTH + 1, 0], [PLOT_HALF_WIDTH, PLOT_HALF_WIDTH + 1, 0],
          [PLOT_HALF_WIDTH, FACADE_NORTHING - 1, 0], [-PLOT_HALF_WIDTH, FACADE_NORTHING - 1, 0]]


def scores_of(mode, folder, epw_path):
    """``scores.npy`` of a preprocessing run of *mode* on the plot scene written into *folder*, at 4 rays per patch."""
    from urbansolarcarver import preprocessing
    folder = Path(folder)
    scene = plot_scene(folder)
    values = {"rays_per_patch": 4}
    if mode == "radiative_cooling":
        street = folder / "street.ply"
        trimesh.Trimesh(vertices=STREET, faces=[[0, 1, 2], [0, 2, 3]], process=False).export(str(street))
        values["test_surface_path"] = street
    config = scene.config(folder / "run", mode, epw_path if mode in ("irradiance", "benefit") else None, **values)
    result = preprocessing(config, folder / "run" / "preprocessing")
    return np.load(result.volume_path)


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:Mode 'radiative_cooling' is experimental")
@pytest.mark.parametrize("mode", MODES)
def test_sky_mode_scores_are_those_before_the_view_mode(mode, tmp_path, example_epw_path):
    before = np.load(DATA / "sky_mode_scores_plot_scene.npz")[mode]
    with grid_before_2026_12_28():
        scores = scores_of(mode, tmp_path, example_epw_path)
    assert np.array_equal(scores, before)
