"""A typed location equal to the weather file's own changes no result: the scores of Sun hours, Solar energy and
Solar heating, and the values of Simulate's sun hours, are the same with and without it."""
import warnings
from pathlib import Path

import numpy as np
import pytest

from _epw import BUNDLED_EPW
from urbansolarcarver import preprocessing
from urbansolarcarver.settings.load_config import build_config

# The bundled weather file's own location (USA_CO_Golden-NREL.724666_TMY3.epw).
OWN_LOCATION = dict(latitude=39.74, longitude=-105.18, time_zone=-7.0)

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "test_inputs" / "basic_perimeter_block"
PERIOD = dict(start_month=12, start_day=21, start_hour=9, end_month=12, end_day=21, end_hour=15)


def example_config(mode, folder, **location):
    """The Perimeter block example as a coarse config of *mode*, in *folder*, with the given typed location."""
    folder.mkdir(parents=True, exist_ok=True)
    values = dict(max_volume_path=str(EXAMPLE / "maxVolume.ply"), test_surface_path=str(EXAMPLE / "testSrfs.ply"),
                  out_dir=str(folder / "run"), mode=mode, voxel_size=10.0, grid_step=10.0, ray_length=400.0,
                  margin_frac=0.2, device="cpu", min_voxels=1, min_face_count=1,
                  epw_path=str(BUNDLED_EPW), **PERIOD)
    values.update(location)
    return build_config(values)


def preprocess_scores(config, folder):
    """Preprocess *config* and return the per-voxel scores the run wrote."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        result = preprocessing(config, folder / "run" / "preprocessing")
    return np.load(result.out_dir / "scores.npy")


@pytest.mark.slow
@pytest.mark.parametrize("mode", ["time-based", "irradiance", "benefit"])
def test_typing_the_weather_files_own_location_changes_no_score(mode, tmp_path):
    plain_folder, typed_folder = tmp_path / "plain", tmp_path / "typed"
    plain = preprocess_scores(example_config(mode, plain_folder), plain_folder)
    typed = preprocess_scores(example_config(mode, typed_folder, **OWN_LOCATION), typed_folder)
    assert plain.size > 0 and np.any(plain != 0)
    assert np.array_equal(plain, typed)


@pytest.mark.slow
def test_typing_the_weather_files_own_location_changes_no_sun_hours_in_simulate(tmp_path):
    from urbansolarcarver.settings.check_settings import CheckSettings
    from urbansolarcarver.envelope.solar_check import simulate_study

    def study(folder, **location):
        folder.mkdir(parents=True, exist_ok=True)
        settings = CheckSettings(metric="sun_hours", sample_spacing=10.0, epw_path=str(BUNDLED_EPW), **PERIOD, **location)
        return simulate_study(EXAMPLE / "testSrfs.ply", EXAMPLE / "maxVolume.ply", settings,
                              out_dir=folder / "study", device="cpu")

    plain = study(tmp_path / "plain")
    typed = study(tmp_path / "typed", **OWN_LOCATION)
    assert set(plain.values) == set(typed.values)
    for name, values in plain.values.items():
        assert values.size > 0
        assert np.array_equal(values, typed.values[name])
    assert np.max(plain.values["open"]) > 0


@pytest.mark.slow
@pytest.mark.parametrize("mode", ["time-based", "irradiance", "benefit"])
def test_a_moved_location_does_change_the_scores(mode, tmp_path):
    """The equality above is not vacuous: the typed location reaches the scores."""
    plain_folder, moved_folder = tmp_path / "plain", tmp_path / "moved"
    plain = preprocess_scores(example_config(mode, plain_folder), plain_folder)
    moved = preprocess_scores(example_config(mode, moved_folder, latitude=60.0, longitude=10.0, time_zone=1.0),
                              moved_folder)
    assert not np.array_equal(plain, moved)
