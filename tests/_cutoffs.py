"""Score cutoffs for the tests that only need a mask of a sky-patch weighted mode: such a test carves at a number, not at a
rule that works the number out. A fixed scene has its cutoffs as constants beside it (_stage_scene.py, _chain_scene.py,
_plot_scene.py); a test whose scene varies takes one from the scores of its preprocessing, by :func:`cutoff_removing`."""
import json
from pathlib import Path

import numpy as np

# The weighted modes but the view mode, which has threshold rules of its own.
SKY_PATCH_MODES = ("daylight", "irradiance", "benefit", "radiative_cooling")


def cutoff_above_which(scores, score_share: float) -> float:
    """The cutoff above which the voxels of these *scores* hold *score_share* of their sum: the largest share that is not above
    it, since voxels of one score go together.

    The cutoff lies midway between two distinct scores (scores that differ by a millionth of the highest or less count as one),
    so rounding cannot move a voxel across it. It is 0 when no voxel has a score, and above every score when even the voxels of
    the highest one hold more than the share.
    """
    values, voxels = np.unique(np.asarray(scores).astype(np.float64), return_counts=True)
    if values[-1] <= 0.0:
        return 0.0                                              # no voxel has a score: nothing to remove
    share_above = 1.0 - np.cumsum(values * voxels) / np.sum(values * voxels)
    distinct_from_the_next = np.append(np.diff(values) > 1e-6 * values[-1], True)
    # The lowest score that can be the last one kept.
    highest_kept = int(np.argmax((share_above <= score_share + 1e-9) & distinct_from_the_next))
    if highest_kept == len(values) - 1:
        return float(values[-1]) + 1.0                          # even the voxels of the highest score hold more than the share
    return float(values[highest_kept] + values[highest_kept + 1]) / 2


def cutoff_removing(preprocessing, score_share: float) -> float:
    """:func:`cutoff_above_which` of the occupied voxels of *preprocessing* (its result, or its folder).

    The scores are the ones thresholding compares under the default ``score_smoothing``, without ``carve_above``, which
    removes voxels below the cutoff as well.
    """
    from urbansolarcarver.api_core._threshold_shared import apply_score_smoothing
    folder = Path(getattr(preprocessing, "out_dir", preprocessing))
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    occupied = np.load(folder / manifest["voxel_grid_path"]).astype(bool)
    scores = np.load(folder / manifest["scores_path"]).reshape(occupied.shape)
    compared = apply_score_smoothing(scores, manifest["scores_kind"], manifest["voxel_size"], None, occupied)[0][occupied]
    return cutoff_above_which(compared, score_share)
