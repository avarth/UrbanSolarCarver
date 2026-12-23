"""The score cutoffs of the tests of varying scenes (_cutoffs.py)."""
import numpy as np
import pytest

from _cutoffs import cutoff_above_which, cutoff_removing
from _stage_scene import cube_config
from urbansolarcarver import preprocessing, thresholding


def test_cutoff_removing_gives_the_cutoff_above_which_the_voxels_hold_the_share(tmp_path):
    config = cube_config(tmp_path, carve_above=False, max_slope_deg=90.0)
    pre = preprocessing(config, tmp_path / "pre")
    carving = cube_config(tmp_path, threshold=cutoff_removing(pre, 0.6), carve_above=False, max_slope_deg=90.0)
    result = thresholding(pre, carving, tmp_path / "thr")
    occupied = np.load(pre.out_dir / "voxel_grid.npy").astype(bool)
    compared = np.load(result.out_dir / "scores_compared_with_cutoff.npy").astype(np.float64)
    kept = np.load(result.mask_path)
    removed_share = compared[occupied & ~kept].sum() / compared[occupied].sum()
    # What goes is what scores above the cutoff, and the next score down would take the share past 0.6.
    assert np.array_equal(kept, occupied & (compared <= carving.threshold.value))
    next_group = compared[kept & (compared >= compared[kept].max() * (1 - 1e-6))].sum() / compared[occupied].sum()
    assert removed_share <= 0.6 < removed_share + next_group


def test_without_a_score_nothing_is_removed():
    assert cutoff_above_which(np.zeros(5), 0.6) == 0.0


def test_a_highest_score_that_holds_more_than_the_share_stays():
    scores = np.array([1.0, 4.0, 4.0])          # the two highest hold 8 of 9
    assert cutoff_above_which(scores, 0.5) > scores.max()
    assert cutoff_above_which(scores, 0.9) == pytest.approx(2.5)
