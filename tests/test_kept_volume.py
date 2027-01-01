"""A kept volume (``kept_volume_path``): the occupied voxels whose centres lie inside it are never carved, and the
threshold is taken over the other voxels only. Daylight mode on the chain test box, CPU."""
import json

import numpy as np
import pytest
import trimesh

from _chain_scene import (
    SOUTH_CUTOFF, SOUTH_CUTOFF_CARVING_MORE, chain_scene, copy_preprocessing_with_occupancy, daylight_on_east, daylight_on_south,
)
from urbansolarcarver import preprocessing, thresholding
from urbansolarcarver.settings.chain_config import CRITERION_KEYS
from urbansolarcarver.settings.stage_settings import stages_to_rerun

BASE = 8.0      # the kept box ends 8 m above the ground; the max volume is a 30 x 12 x 20 m box from z = 0


def _kept_box(tmp_path, top=BASE, name="kept.ply"):
    box = trimesh.creation.box(extents=(60.0, 40.0, top + 10.0))
    box.apply_translation([0.0, 0.0, top - (top + 10.0) / 2])    # from 10 m below the ground up to *top*
    path = tmp_path / name
    box.export(path)
    return path


def _centre_z(pre_dir, shape):
    manifest = json.loads((pre_dir / "manifest.json").read_text())
    k = np.arange(shape[2])
    return manifest["origin"][2] + (k + 0.5) * manifest["voxel_size"]


def _kept_cells(pre, top=BASE):
    occ = np.load(pre.out_dir / json.loads((pre.out_dir / "manifest.json").read_text())["voxel_grid_path"]).astype(bool)
    z = _centre_z(pre.out_dir, occ.shape)
    return occ & (z < top - 1e-6)[None, None, :], occ      # a centre on the top face is outside


@pytest.fixture
def scene(tmp_path):
    return chain_scene(tmp_path)


def test_the_kept_voxels_stay_whatever_the_cutoff(scene, tmp_path):
    conf = scene.config(tmp_path / "a", kept_volume_path=_kept_box(tmp_path), threshold=0.0)
    pre = preprocessing(conf, tmp_path / "a/pre")
    with pytest.warns(UserWarning, match="every voxel this criterion decides"):     # judged on the voxels above the base
        thr = thresholding(pre, conf, tmp_path / "a/thr")
    mask = np.load(thr.mask_path)
    kept, occ = _kept_cells(pre)
    assert kept.any() and (mask & ~kept).sum() < (occ & ~kept).sum()
    assert not (kept & ~mask).any()


def test_a_carving_over_the_base_is_the_base_and_what_the_cutoff_keeps_of_the_voxels_above_it(scene, tmp_path):
    # Without carve_above, the slope limit and smoothing, the result is the base plus what thresholding keeps of the other voxels alone.
    plain = dict(carve_above=False, max_slope_deg=90.0, score_smoothing=0.0)
    conf = scene.config(tmp_path / "a", kept_volume_path=_kept_box(tmp_path), **plain)
    pre = preprocessing(conf, tmp_path / "a/pre")
    mask = np.load(thresholding(pre, conf, tmp_path / "a/thr").mask_path)
    kept, occ = _kept_cells(pre)
    reference_pre = copy_preprocessing_with_occupancy(pre, occ & ~kept, tmp_path / "ref/pre")
    reference = np.load(thresholding(reference_pre, scene.config(tmp_path / "ref", **plain), tmp_path / "ref/thr").mask_path)
    assert np.array_equal(mask, reference | kept) and (occ & ~mask).any()


def test_the_cutoff_of_a_performance_is_taken_over_the_voxels_above_the_base(scene, tmp_path):
    # The candidate cutoffs come from the scores of the voxels it decides about: those of a run on these voxels alone, and not
    # those of a run without the base.
    plain = dict(threshold="performance_kept", performance_kept=0.7, carve_above=False, max_slope_deg=90.0, score_smoothing=0.0,
                 performance_readout=True)

    def candidates(preprocessing_folder, name, **values):
        result = thresholding(preprocessing_folder, scene.config(tmp_path / name, **plain, **values), tmp_path / name / "thr")
        summary = json.loads((result.out_dir / "diagnostics/diagnostic.json").read_text(encoding="utf-8"))
        return [point["cutoff"] for point in summary["performance"]["curve"]["points"]]
    pre = preprocessing(scene.config(tmp_path / "a", **plain), tmp_path / "a/pre")
    with_base = candidates(pre, "with_base", kept_volume_path=_kept_box(tmp_path))
    kept, occ = _kept_cells(pre)
    alone = candidates(copy_preprocessing_with_occupancy(pre, occ & ~kept, tmp_path / "ref/pre"), "alone")
    assert with_base == alone != candidates(pre, "without_base")


@pytest.mark.parametrize("values", [dict(carve_above=True), dict(carve_above=True, max_slope_deg=30.0)])
def test_carve_above_and_the_slope_limit_keep_the_base(scene, tmp_path, values):
    conf = scene.config(tmp_path / "a", kept_volume_path=_kept_box(tmp_path), **values)
    pre = preprocessing(conf, tmp_path / "a/pre")
    thr = thresholding(pre, conf, tmp_path / "a/thr")
    mask = np.load(thr.mask_path)
    kept, occ = _kept_cells(pre)
    assert not (kept & ~mask).any() and not (mask & ~occ).any()
    assert (occ & ~mask).any()


def test_a_lower_cutoff_never_keeps_more(scene, tmp_path):
    path = _kept_box(tmp_path)
    masks = []
    for cutoff in (2 * SOUTH_CUTOFF, SOUTH_CUTOFF, SOUTH_CUTOFF_CARVING_MORE):
        conf = scene.config(tmp_path / f"c{cutoff}", kept_volume_path=path, threshold=cutoff)
        pre = preprocessing(conf, tmp_path / f"c{cutoff}/pre")
        masks.append(np.load(thresholding(pre, conf, tmp_path / f"c{cutoff}/thr").mask_path))
    assert not (masks[1] & ~masks[0]).any() and not (masks[2] & ~masks[1]).any()
    assert masks[0].sum() > masks[1].sum() > masks[2].sum()


def test_a_kept_volume_over_everything_leaves_nothing_to_decide(scene, tmp_path):
    conf = scene.config(tmp_path / "a", kept_volume_path=_kept_box(tmp_path, top=30.0))
    pre = preprocessing(conf, tmp_path / "a/pre")
    with pytest.warns(UserWarning, match="nothing left to decide"):
        thr = thresholding(pre, conf, tmp_path / "a/thr")
    _, occ = _kept_cells(pre)
    assert np.array_equal(np.load(thr.mask_path), occ)


def test_the_summary_reports_the_kept_and_the_decided_voxels(scene, tmp_path):
    conf = scene.config(tmp_path / "a", kept_volume_path=_kept_box(tmp_path))
    pre = preprocessing(conf, tmp_path / "a/pre")
    thr = thresholding(pre, conf, tmp_path / "a/thr")
    diag = json.loads((thr.out_dir / "diagnostics/diagnostic.json").read_text())
    kept, occ = _kept_cells(pre)
    mask = np.load(thr.mask_path)
    assert diag["kept_volume"]["voxels"] == int(kept.sum())
    assert diag["kept_volume"]["volume_m3"] == pytest.approx(kept.sum() * 1.0)
    assert 0.0 < diag["kept_volume"]["score_mass_share"] < 1.0
    assert diag["kept_volume"]["decided_voxels"] == int((occ & ~kept).sum())
    assert diag["kept_volume"]["decided_voxels_kept"] == int((mask & ~kept).sum())
    plain = scene.config(tmp_path / "b")
    pre_b = preprocessing(plain, tmp_path / "b/pre")
    assert json.loads((thresholding(pre_b, plain, tmp_path / "b/thr").out_dir
                       / "diagnostics/diagnostic.json").read_text())["kept_volume"] is None


def test_the_kept_volume_is_shared_and_reruns_thresholding_only(scene, tmp_path):
    assert "kept_volume_path" not in CRITERION_KEYS
    before = scene.config(tmp_path / "a")
    after = scene.config(tmp_path / "a", kept_volume_path=_kept_box(tmp_path))
    assert stages_to_rerun(before, after, ["exporting", "massing"]) == ["thresholding", "exporting", "massing"]


def test_overlapping_bodies_of_the_kept_volume_keep_their_overlap(scene, tmp_path):
    # Two boxes over the west and east halves that overlap in the middle: the middle stays kept.
    west = trimesh.creation.box(bounds=[[-30, -20, -10], [5, 20, BASE]])
    east = trimesh.creation.box(bounds=[[-5, -20, -10], [30, 20, BASE]])
    path = tmp_path / "two.ply"
    trimesh.util.concatenate([west, east]).export(path)
    conf = scene.config(tmp_path / "a", kept_volume_path=path, threshold=0.0)
    pre = preprocessing(conf, tmp_path / "a/pre")
    with pytest.warns(UserWarning, match="every voxel this criterion decides"):
        mask = np.load(thresholding(pre, conf, tmp_path / "a/thr").mask_path)
    kept, _ = _kept_cells(pre)
    assert not (kept & ~mask).any()


def test_a_kept_volume_with_an_open_side_is_used_and_reported(scene, tmp_path):
    box = trimesh.load(_kept_box(tmp_path))
    box.update_faces(box.face_normals[:, 0] < 0.5)          # without its east side
    box.export(tmp_path / "open.ply")
    conf = scene.config(tmp_path / "a", kept_volume_path=tmp_path / "open.ply")
    pre = preprocessing(conf, tmp_path / "a/pre")
    with pytest.warns(UserWarning, match="not closed"):
        thr = thresholding(pre, conf, tmp_path / "a/thr")
    assert [issue.code for issue in thr.issues] == ["kept_volume_not_closed"]
    kept, _ = _kept_cells(pre)
    assert np.load(thr.mask_path)[kept].all()


def test_a_chain_config_gives_its_kept_volume_to_every_criterion_and_its_run_keeps_it(scene, tmp_path):
    import yaml

    from urbansolarcarver.api import run_chain
    from urbansolarcarver.settings.chain_config import load_chain
    kept_path = _kept_box(tmp_path)
    chain = scene.chain_config(tmp_path / "chain", [daylight_on_south(), daylight_on_east()])
    path = tmp_path / "chain" / "chain.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["kept_volume_path"] = str(kept_path)
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    chain = load_chain(str(path))
    assert all(criterion.config.kept_volume_path == str(kept_path) for criterion in chain.criteria)
    result = run_chain(chain, produce=["thresholding"])
    last = result.criteria[-1]
    diag = json.loads((last.thresholding.out_dir / "diagnostics/diagnostic.json").read_text())
    assert diag["kept_volume"]["voxels"] > 0
    kept, _ = _kept_cells(last.preprocessing)
    assert not (kept & ~np.load(last.thresholding.mask_path)).any()
