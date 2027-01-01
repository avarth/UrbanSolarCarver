"""examples/run_from_python.py, the example to copy when scripting without the app, runs and does what it says."""

import runpy
from pathlib import Path

import numpy as np
import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "examples" / "run_from_python.py"


def _kept(thresholding_result):
    return np.load(thresholding_result.mask_path).astype(bool)


@pytest.mark.slow
def test_the_example_script_carves_rethresholds_and_chains(tmp_path):
    carve = runpy.run_path(str(SCRIPT))["carve"]
    daylight, stricter, both = carve(tmp_path, voxel_size=3.0, device="cpu")

    assert daylight.exporting.export_path.is_file()
    # The same scores with more daylight to keep leave less of the building.
    assert stricter.upstream_run_id == daylight.preprocessing.run_id
    assert 0 < _kept(stricter).sum() < _kept(daylight.thresholding).sum()
    # The second criterion only takes away from what the first one left.
    assert 0 < _kept(both.thresholding).sum() < _kept(stricter).sum()
    assert not (_kept(both.thresholding) & ~_kept(stricter)).any()
    assert both.massing.total_floor_area > 0 and both.massing.plates_path.is_file()
