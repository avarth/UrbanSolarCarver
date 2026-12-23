"""cutoff_removing (_cutoffs.py), which gives the tests of varying scenes their score cutoff."""
import numpy as np

from _cutoffs import cutoff_removing
from _stage_scene import cube_config
from urbansolarcarver import preprocessing, thresholding


def test_cutoff_removing_gives_the_cutoff_the_engine_takes_without_carve_above(tmp_path):
    config = cube_config(tmp_path, threshold="carve_fraction", carve_fraction=0.6, carve_above=False, performance_readout=True)
    pre = preprocessing(config, tmp_path / "pre")
    engine = thresholding(pre, config, tmp_path / "thr")
    by_cutoff = thresholding(pre, cube_config(tmp_path, threshold=cutoff_removing(pre, 0.6), carve_above=False), tmp_path / "thr2")
    assert np.array_equal(np.load(by_cutoff.mask_path), np.load(engine.mask_path))
