"""End-to-end carving checks on procedural urban typologies.

Each test runs the full three-stage pipeline on a small scene (2 m voxels,
CPU) and checks the result against an independent reference (oracle.py)
or against an invariant the carving must satisfy whatever the geometry.
The randomized version of the same checks lives in montecarlo.py.
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

import cases
import oracle
from _cutoffs import cutoff_removing
from typologies import TYPOLOGIES, SceneSpec, build

pytestmark = pytest.mark.slow  # end-to-end scenes: tens of seconds in all

BINARY_MODES = ("tilted_plane", "time-based")


@pytest.fixture
def epw(example_epw_path):
    """The weather file as the string the scenes put in their configs (skips without one)."""
    return str(example_epw_path)


def _must_carve(run, epw):
    """Reference set of occupied voxels the mode must remove (zero tolerance)."""
    if run.cfg["mode"] == "tilted_plane":
        return oracle.column_above(oracle.tilted_hits(run))
    minutes = 60 // run.cfg.get("sun_steps_per_hour", 12)
    return oracle.time_based_hits(run, epw, minutes=minutes)


# ----------------------------------------------------------------- reference agreement
@pytest.mark.parametrize("typology", TYPOLOGIES)
@pytest.mark.parametrize("mode", BINARY_MODES)
def test_binary_modes_match_reference(tmp_path, epw, typology, mode):
    """Every voxel on a violating ray (or above a plane) is carved, and
    nothing else is: the protected facades' own voxels included."""
    run = cases.run(build(SceneSpec(typology, seed=7)), tmp_path, epw, mode)
    must = _must_carve(run, epw)
    assert oracle.soundness_violations(run, must) == 0
    unexplained, carved = oracle.unexplained_carving(run, must)
    assert carved > 0
    assert unexplained == 0


# Before a commit each of the two modes runs on two typologies and each typology under one mode; the other half of the table
# (marked sweep) runs before a merge. The reference marcher takes 4 to 9 s a case.
@pytest.mark.parametrize("mode, typology", [
    ("benefit", "courtyard"), ("benefit", "irregular"), ("daylight", "freeform"), ("daylight", "passage"),
    pytest.param("benefit", "freeform", marks=pytest.mark.sweep), pytest.param("benefit", "passage", marks=pytest.mark.sweep),
    pytest.param("daylight", "courtyard", marks=pytest.mark.sweep), pytest.param("daylight", "irregular", marks=pytest.mark.sweep),
])
def test_weighted_scores_match_reference(tmp_path, epw, mode, typology):
    """Raw scores on occupied voxels agree with the independent marcher.

    The marcher misses corner clips, so it may only under-count: USC must
    not score a voxel below it (beyond float32 accumulation error and the odd
    ray passing within rounding of a voxel edge), and the excess (clips)
    stays small. See oracle.score_agreement.
    """
    run = cases.run(build(SceneSpec(typology, seed=7)), tmp_path, epw, mode)
    agree = oracle.score_agreement(run)
    assert agree["ref_mass"] > 0
    assert agree["shortfall_voxels"] <= 2
    assert agree.get("excess_fine", agree["excess"]) < 0.10


@pytest.mark.parametrize("mode", ["tilted_plane", "time-based", "benefit", "daylight"])
def test_protected_floors_not_carved_by_own_rays(tmp_path, epw, mode):
    """A podium whose own lower facades are the only protected surfaces:
    every ray leaves the mass, so nothing may be carved or scored."""
    spec = SceneSpec("podium", neighbours=False, own_h=6.0)
    run = cases.run(build(spec), tmp_path, epw, mode)
    assert float(run.scores[run.occ].max()) == 0.0
    if mode in BINARY_MODES:
        assert run.mask[run.occ].all()


# ----------------------------------------------------------------- thresholding
def test_threshold_ignores_empty_cells(tmp_path, epw):
    """The mask over the building must not depend on scores stored in air: neither the cutoff a rule works out from the
    scores, nor the comparison with it."""
    from urbansolarcarver.api_core.thresholding import thresholding
    from urbansolarcarver.load_config import user_config

    run = cases.run(build(SceneSpec("courtyard")), tmp_path / "a", epw, "benefit", threshold="performance_kept",
                    performance_kept=0.9, performance_readout=True)
    assert run.diag("thr")["performance"]["outcome"] == "reached"
    rng = np.random.default_rng(0)
    noisy = run.scores.copy()
    noisy[~run.occ] = rng.uniform(0, 10 * float(run.scores.max()), (~run.occ).sum())
    np.save(run.pre / "scores.npy", noisy)
    thr = thresholding(run.pre, user_config(**run.cfg), tmp_path / "b")
    assert np.array_equal(np.load(thr.mask_path).reshape(run.shape), run.mask)


@pytest.mark.parametrize("rule", [dict(threshold="performance_kept", performance_kept=0.9, performance_readout=True),
                                  dict(score_share=0.6)], ids=["performance_kept", "cutoff"])
def test_mask_is_false_on_empty_cells(tmp_path, epw, rule):
    run = cases.run(build(SceneSpec("rows")), tmp_path, epw, "benefit", **rule)
    assert (run.occ & ~run.mask).any()
    assert not run.mask[~run.occ].any()


def test_a_lower_cutoff_removes_what_a_higher_one_does_and_more(tmp_path, epw):
    """Carving more never keeps a voxel that carving less removed."""
    from urbansolarcarver.api_core.thresholding import thresholding
    from urbansolarcarver.load_config import user_config

    run = cases.run(build(SceneSpec("towers")), tmp_path / "a", epw, "benefit")
    masks = []
    for share in (0.3, 0.5, 0.7, 0.9):
        cfg = dict(run.cfg, threshold=cutoff_removing(run.pre, share))
        thr = thresholding(run.pre, user_config(**cfg), tmp_path / f"t{share}")
        masks.append(np.load(thr.mask_path))
    for loose, tight in zip(masks, masks[1:]):
        assert not (tight & ~loose).any()
        assert tight.sum() < loose.sum()


@pytest.mark.parametrize("typology", ["courtyard", "freeform", "rows"])
def test_a_carving_with_slope_limit_leaves_no_spires(tmp_path, epw, typology):
    """With a 45 degree slope limit (one voxel of rise per voxel), no kept
    column stands 4 or more voxels above the median of its 5 x 5
    neighbourhood. (At 2 m voxels the default 75 degrees allows about 3.7
    voxels per column, too much for this criterion.)"""
    from numpy.lib.stride_tricks import sliding_window_view
    run = cases.run(build(SceneSpec(typology, seed=7)), tmp_path, epw, "benefit",
                    score_share=0.2, carve_above=True, max_slope_deg=45.0)
    z = np.arange(run.shape[2])
    kept = run.mask.any(axis=2)
    h = np.where(kept, (run.mask * (z + 1)).max(axis=2), np.nan)
    with np.errstate(all="ignore"):
        med = np.nanmedian(sliding_window_view(np.pad(h, 2, constant_values=np.nan), (5, 5)),
                           axis=(-2, -1))
    assert run.diag("thr")["max_slope_deg"] == 45.0
    assert not ((h - med) >= 4)[kept].any()


def test_the_score_share_reported_includes_carve_above(tmp_path, epw):
    """The share of the obstruction score reported as carved is that of every removed voxel, those carve_above
    removes among them; with the slope limit off it takes none of it."""
    run = cases.run(build(SceneSpec("courtyard")), tmp_path, epw, "benefit",
                    score_share=0.3, carve_above=True, max_slope_deg=90.0, score_smoothing=0.0)
    d = run.diag("thr")
    assert d["obstruction_fraction_carved_by_slope_limit"] == 0.0
    assert d["carve_above_extra_voxels_removed"] > 0
    removed_share = run.scores[run.occ & ~run.mask].sum(dtype=np.float64) / run.scores[run.occ].sum(dtype=np.float64)
    assert d["obstruction_fraction_carved"] == pytest.approx(removed_share, abs=1e-4)
    above_the_cutoff = run.occ & (run.scores > run.cfg["threshold"])
    assert removed_share > run.scores[above_the_cutoff].sum(dtype=np.float64) / run.scores[run.occ].sum(dtype=np.float64)


def test_tilted_angle_monotone(tmp_path, epw):
    """A steeper plane forbids less: kept(30°) ⊆ kept(45°) ⊆ kept(60°)."""
    scene = build(SceneSpec("courtyard"))
    kept = [cases.run(scene, tmp_path / str(a), epw, "tilted_plane",
                      tilted_plane_angle_deg=a).mask for a in (30.0, 45.0, 60.0)]
    for low, high in zip(kept, kept[1:]):
        assert not (low & ~high).any()


# ----------------------------------------------------------------- carve_above
@pytest.mark.parametrize("min_run", [1, 3])
@pytest.mark.parametrize("mode", ["time-based", "benefit"])
def test_carve_above_leaves_no_floating_mass(tmp_path, epw, mode, min_run):
    run = cases.run(build(SceneSpec("courtyard")), tmp_path, epw, mode,
                    carve_above=True, carve_above_min_consecutive=min_run)
    kept = oracle.kept_grid(run)
    assert oracle.floating_voxels(kept, run.occ, min_run) == 0
    assert not (kept & ~run.mask).any()   # only removes: never undoes the constraint


def test_carve_above_keeps_bridge_over_existing_passage(tmp_path, epw):
    """Air under a bridge is not carved mass and must not trigger carve-above.

    Only the plot's own facades are protected and every ray leaves the mass,
    so nothing is carved; carve_above must then remove nothing either,
    although the mask is False in the passage below the bridge.
    """
    run = cases.run(build(SceneSpec("passage", neighbours=False, own_h=3.0)),
                    tmp_path, epw, "tilted_plane", carve_above=True)
    assert run.mask[run.occ].all()
    assert np.array_equal(oracle.kept_grid(run), run.occ)
    assert run.diag("thr")["carve_above_extra_voxels_removed"] == 0


# ----------------------------------------------------------------- invariances
@pytest.mark.parametrize("mode", ["time-based", "benefit"])
def test_georeferenced_coordinates(tmp_path, epw, mode):
    """Moving the scene to UTM-scale coordinates must not change the carve."""
    base = SceneSpec("irregular", seed=11)
    local = cases.run(build(base), tmp_path / "local", epw, mode)
    far = cases.run(build(replace(base, offset=(500123.4, 4500456.7, 35.0))),
                    tmp_path / "utm", epw, mode)
    assert local.shape == far.shape
    assert np.array_equal(local.occ, far.occ)
    differ = int((local.mask ^ far.mask).sum())
    assert differ <= 0.002 * local.occ.sum()
    if mode == "time-based":
        assert oracle.soundness_violations(far, _must_carve(far, epw)) == 0


@pytest.mark.gpu
@pytest.mark.parametrize("mode", ["tilted_plane", "time-based", "benefit"])
def test_cpu_cuda_parity(tmp_path, epw, mode):
    scene = build(SceneSpec("freeform"))
    cpu = cases.run(scene, tmp_path / "cpu", epw, mode, device="cpu")
    gpu = cases.run(scene, tmp_path / "gpu", epw, mode, device="cuda")
    if mode in BINARY_MODES:
        assert np.array_equal(cpu.mask, gpu.mask)
    else:
        # The kernels compute the jittered sky sub-ray directions in float32 with each device's sin and cos, which can
        # differ in the last bit, so a sub-ray grazing a voxel edge may cross the neighbour (4 of 9261 voxels, 6e-4).
        np.testing.assert_allclose(gpu.scores, cpu.scores, rtol=1e-3, atol=1e-3)


@pytest.mark.parametrize("mode", ["daylight", "time-based"])
def test_threaded_cpu_accumulation_matches_sequential(tmp_path, epw, mode, monkeypatch):
    """Warp's CPU atomic_add is not atomic across threads: threaded batches
    must not share an accumulation buffer (lost updates, run-to-run noise)."""
    import urbansolarcarver.carving as C

    scene = build(SceneSpec("courtyard"))
    over = dict(ray_batch_size=4000)
    threaded = cases.run(scene, tmp_path / "t", epw, mode, **over)
    run_batches = C._run_batches
    monkeypatch.setattr(C, "_run_batches",
                        lambda b, launch, out, device, parallel, **kw: run_batches(b, launch, out, device, False, **kw))
    sequential = cases.run(scene, tmp_path / "s", epw, mode, **over)
    if mode == "time-based":
        assert np.array_equal(threaded.scores, sequential.scores)
    else:
        # float32 sums in another order: with 4 sky sub-rays per patch a voxel adds 4 times as many smaller weights, and
        # its rounding reaches about 1e-5; a lost update would drop a whole sub-ray's weight from many voxels.
        np.testing.assert_allclose(threaded.scores, sequential.scores, rtol=5e-5, atol=1e-6)


# ----------------------------------------------------------------- diagnostics
@pytest.mark.parametrize("mode", ["tilted_plane", "benefit"])
def test_diagnostics_agree_across_stages(tmp_path, epw, mode):
    run = cases.run(build(SceneSpec("lshape")), tmp_path, epw, mode)
    pre, thr, exp = run.diag("pre"), run.diag("thr"), run.diag("exp")
    occupied = int(run.occ.sum())
    assert pre["voxels_filled"] == thr["voxels_occupied"] == exp["voxels_original"] == occupied
    assert thr["voxels_kept"] == int(run.mask.sum())
    assert thr["voxels_kept"] + thr["voxels_removed"] == occupied
    # Export meshes the thresholded voxels minus the small-fragment cleanup.
    assert exp["voxels_retained"] + exp["voxels_removed_by_cleanup"] == thr["voxels_kept"]
    assert exp["voxels_retained"] + exp["voxels_removed"] == occupied
    if exp["mesh_volume_m3"] is not None:
        assert exp["mesh_volume_m3"] == pytest.approx(exp["voxels_retained"] * run.vs ** 3, rel=1e-3)
