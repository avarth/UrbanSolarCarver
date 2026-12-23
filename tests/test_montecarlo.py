"""A few fixed Monte Carlo cases in the regular suite.

The full randomized sweep is ``tests/montecarlo.py`` (see its docstring).
These seeds cover every mode except radiative_cooling, carve_above with
min_consecutive > 1, octant tilt tables, rotated scenes, a non-zero
time-based tolerance, both rules of the weighted modes (a performance to
keep and a score cutoff), and georeferenced offsets ("UTM" below:
Universal Transverse Mercator-sized coordinates around x=500 km, y=4500 km);
each case also runs the translation check.
"""
from types import SimpleNamespace

import numpy as np
import pytest

import montecarlo

pytestmark = [pytest.mark.slow, pytest.mark.sweep]  # end-to-end scenes, tens of seconds each, most of it in the reference marcher

SEEDS = [
    1006,  # tilted_plane, octant table, carve_above, rotated, UTM
    1036,  # time-based, carve_above
    1001,  # time-based, threshold 2 m²·h
    1017,  # benefit, performance_kept, carve_above, UTM
    1048,  # irradiance, performance_kept, UTM
    1009,  # irradiance, cutoff, carve_above
    1042,  # daylight, performance_kept, carve_above, rotated
    1035,  # daylight, performance_kept, irregular, rotated: exercises edge-row sampling
]


@pytest.fixture
def epw(example_epw_path):
    """The weather file as the string the scenes put in their configs (skips without one)."""
    return str(example_epw_path)


@pytest.mark.parametrize("seed", SEEDS)
def test_montecarlo_case(tmp_path, epw, seed):
    rec = montecarlo.run_case(seed, epw, "cpu", tmp_path, translate_prob=1.0)
    assert not rec["failed"], (rec["failed"], rec.get("error"), rec.get("traceback"), rec["metrics"])


@pytest.mark.parametrize("codes, failed", [(("performance_no_open_rays",), []), ((), ["performance_block_missing"])])
def test_a_run_without_a_performance_block_fails_unless_it_said_why(tmp_path, monkeypatch, codes, failed):
    mask = np.ones((2, 2, 2), dtype=bool)
    np.save(tmp_path / "mask.npy", mask)
    again = SimpleNamespace(mask_path=tmp_path / "mask.npy", issues=[SimpleNamespace(code=code) for code in codes])
    monkeypatch.setattr(montecarlo, "_threshold_again", lambda run, root, **cfg_over: again)
    run = SimpleNamespace(cfg={"threshold": "performance_kept", "performance_kept": 0.7}, diag=lambda stage: {}, mask=mask, shape=mask.shape)
    found = []
    montecarlo._check_performance_kept(run, tmp_path, {}, found)
    assert found == failed


# Chains of two criteria on one scene: the first is checked as a single run, the second against the reference and
# against the first.
CHAIN_CASES = [
    (1042, ("daylight", "benefit")),
    (1036, ("time-based", "daylight")),
]


@pytest.mark.parametrize("seed, modes", CHAIN_CASES)
def test_montecarlo_chain_case(tmp_path, epw, seed, modes):
    rec = montecarlo.run_chain_case(seed, epw, "cpu", tmp_path, modes)
    assert not rec["failed"], (rec["failed"], rec.get("error"), rec.get("traceback"), rec["metrics"])
