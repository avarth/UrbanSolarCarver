"""Exporting stage: runs preprocessing and thresholding on a 10 m cube (daylight
mode, no EPW needed), then checks the exported mesh and its diagnostics."""
import json

import numpy as np
import pytest
import trimesh

# Far from the origin with non-round decimals, like a model in UTM
# coordinates.  float32 spacing is 0.03 m at x and 0.5 m at y here.
_UTM_OFFSET = np.array([500_000.37, 4_200_000.81, 50.0])


def _run_to_thresholding(tmp_path, offset, grid_step=1.0):
    from _stage_scene import cube_config
    from urbansolarcarver import preprocessing, thresholding
    cfg = cube_config(tmp_path, offset, grid_step=grid_step)
    pre = preprocessing(cfg, tmp_path / "run" / "preprocessing")
    thr = thresholding(pre, cfg, tmp_path / "run" / "thresholding")
    return cfg, thr


@pytest.mark.parametrize("offset", [np.zeros(3), _UTM_OFFSET], ids=["origin", "utm"])
def test_full_mask_exports_the_voxelized_volume_in_place(tmp_path, offset):
    """With every voxel kept, the mesh is the voxelized max volume: the 10 m cube
    itself at 1 m voxels, also far from the origin."""
    from urbansolarcarver import exporting
    cfg, thr = _run_to_thresholding(tmp_path, offset)
    np.save(thr.mask_path, np.ones_like(np.load(thr.mask_path), dtype=bool))

    result = exporting(thr, cfg, tmp_path / "run" / "exporting")
    mesh = trimesh.load(result.export_path, force="mesh")
    expected = np.array([offset - 5.0, offset + 5.0])
    assert np.abs(mesh.bounds - expected).max() < 1e-6
    # Corners lie on the 1 m voxel lattice, which starts at the cube's corner.
    # float32 rounding would move them off it by up to 0.25 m.
    rel = mesh.vertices - (offset - 5.0)
    assert np.abs(rel - np.round(rel)).max() < 1e-6


def test_diagnostics_and_report(tmp_path):
    """The diagnostics count the voxels the mesh is made of: a lone voxel added to the mask is removed by the cleanup,
    counted as such, and missing from the mesh volume and the report."""
    from scipy import ndimage
    from urbansolarcarver import exporting
    cfg, thr = _run_to_thresholding(tmp_path, np.zeros(3))
    occupancy = np.load(tmp_path / "run" / "preprocessing" / "voxel_grid.npy").astype(bool)
    mask = occupancy.copy()
    mask[:, :, : mask.shape[2] // 2] = False        # the upper half of the cube: a solid the cleanup takes nothing from
    # A voxel none of whose 26 neighbours is kept: the cubic path's cleanup drops it (fewer than 2 neighbours).
    lone = tuple(np.argwhere(~ndimage.binary_dilation(mask, structure=np.ones((3, 3, 3))) & occupancy)[0])
    mask[lone] = True
    np.save(thr.mask_path, mask)
    kept_by_mask = int((mask & occupancy).sum())

    result = exporting(thr, cfg, tmp_path / "run" / "exporting")

    assert result.export_path.name == "export.ply"
    diag = json.loads((tmp_path / "run" / "exporting" / "diagnostics" / "diagnostic.json")
                      .read_text(encoding="utf-8"))
    assert diag["voxels_original"] == int(occupancy.sum())
    assert diag["voxels_removed_by_cleanup"] == 1
    assert diag["voxels_retained"] == kept_by_mask - 1
    assert diag["voxels_removed"] == diag["voxels_original"] - diag["voxels_retained"]
    # 1 m voxels: the closed mesh holds one cubic metre per retained voxel.
    mesh = trimesh.load(result.export_path, force="mesh")
    assert mesh.is_watertight
    assert mesh.volume == pytest.approx(diag["voxels_retained"] * 1.0 ** 3)
    assert diag["mesh_volume_m3"] == pytest.approx(mesh.volume)
    # The run report goes into the run folder when out_dir is <run>/exporting.
    report = (tmp_path / "run" / "run_report.md").read_text(encoding="utf-8")
    assert f"- **Mesh volume:** {diag['voxels_retained']:,.1f} m³" in report


def test_the_report_gives_the_sample_spacing_used_for_an_unset_grid_step(tmp_path):
    from urbansolarcarver import exporting
    cfg, thr = _run_to_thresholding(tmp_path, np.zeros(3), grid_step=None)       # half the 1 m voxel size
    exporting(thr, cfg, tmp_path / "run" / "exporting")
    assert "| Test point spacing | 0.5 m |" in (tmp_path / "run" / "run_report.md").read_text(encoding="utf-8")


def _issues_of(tmp_path, cfg, thr, name="exporting"):
    """The result of exporting, and its issues by code."""
    import warnings
    from urbansolarcarver import exporting
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        result = exporting(thr, cfg, tmp_path / "run" / name)
    return result, {issue.code: issue for issue in result.issues}


def _mask_of_boxes(thr, *boxes):
    """Replace the mask of *thr* by these boxes of voxels, given as slices."""
    mask = np.zeros_like(np.load(thr.mask_path), dtype=bool)
    occupancy = np.load(thr.out_dir.parent / "preprocessing" / "voxel_grid.npy").astype(bool)
    corner = np.argwhere(occupancy).min(axis=0)
    for lo, hi in boxes:
        mask[tuple(slice(c + a, c + b) for c, a, b in zip(corner, lo, hi))] = True
    np.save(thr.mask_path, mask)
    return mask


@pytest.mark.parametrize("smooth", [False, True])
def test_a_cleanup_that_leaves_nothing_is_reported(tmp_path, smooth):
    cfg, thr = _run_to_thresholding(tmp_path, np.zeros(3))
    _mask_of_boxes(thr, ((0, 0, 0), (4, 4, 6)))         # 96 voxels
    cfg = cfg.model_copy(update={"min_voxels": 300, "apply_smoothing": smooth})
    result, issues = _issues_of(tmp_path, cfg, thr)
    assert result.faces == 0
    assert issues["cleanup_removed_everything"].values == {"voxels": 96, "min_voxels": 300, "parts_too_small": True}


def test_stray_voxels_are_not_blamed_on_min_voxels(tmp_path):
    """Two voxels side by side have one neighbour each, so the cubic way removes them whatever min_voxels is."""
    cfg, thr = _run_to_thresholding(tmp_path, np.zeros(3))
    _mask_of_boxes(thr, ((0, 0, 0), (2, 1, 1)))
    result, issues = _issues_of(tmp_path, cfg.model_copy(update={"min_voxels": 1}), thr)
    issue = issues["cleanup_removed_everything"]
    assert result.faces == 0 and issue.values["parts_too_small"] is False
    assert "Lower min_voxels" not in issue.message


def test_an_empty_mask_is_not_blamed_on_the_cleanup(tmp_path):
    cfg, thr = _run_to_thresholding(tmp_path, np.zeros(3))
    _mask_of_boxes(thr)
    result, issues = _issues_of(tmp_path, cfg, thr)
    assert result.faces == 0 and "cleanup_removed_everything" not in issues


def _kept_box_beside_a_building(tmp_path, size, building, **settings):
    """Thresholding of the cube with a kept box at its upper corner. The mask holds the box, a building and 8 loose voxels."""
    from urbansolarcarver import thresholding
    cfg, _thr = _run_to_thresholding(tmp_path, np.zeros(3))
    kept = trimesh.creation.box(extents=size)
    kept.apply_translation(np.array([-5.0, -5.0, 5.0 - size[2]]) + np.array(size) / 2)
    kept.export(tmp_path / "kept.ply")
    cfg = cfg.model_copy(update={"kept_volume_path": str(tmp_path / "kept.ply"), **settings})
    thr = thresholding(tmp_path / "run/preprocessing", cfg, tmp_path / "run/thresholding")
    _mask_of_boxes(thr, ((0, 0, 10 - size[2]), (size[0], size[1], 10)), building, ((0, 8, 0), (2, 10, 2)))
    return cfg, thr


@pytest.mark.parametrize("smooth", [False, True])
@pytest.mark.parametrize("size", [(1, 1, 1), (2, 2, 2), (3, 8, 1)])
def test_a_small_kept_volume_stays_in_the_mesh_beside_a_building(tmp_path, smooth, size):
    """A free-standing kept volume is not taken for a stray part, and the smoothed surface still encloses each of its voxels."""
    cfg, thr = _kept_box_beside_a_building(tmp_path, size, ((4, 0, 0), (10, 10, 6)), min_voxels=300, min_face_count=100,
                                           apply_smoothing=smooth)
    result, issues = _issues_of(tmp_path, cfg, thr)
    mesh = trimesh.load(result.export_path, force="mesh")
    centres = np.argwhere(np.ones(size)) + 0.5 + [-5.0, -5.0, 5.0 - size[2]]
    assert mesh.contains(centres).all()
    assert not mesh.contains([[-4.0, 4.0, -4.0]]).any()         # the loose voxels are gone
    diagnostic = json.loads((result.out_dir / "diagnostics/diagnostic.json").read_text(encoding="utf-8"))
    assert diagnostic["voxels_retained"] == np.prod(size) + 360


def test_a_kept_part_does_not_push_out_the_largest_part(tmp_path):
    """If no part of the mesh has enough faces, the largest one stays beside the kept volume."""
    cfg, thr = _kept_box_beside_a_building(tmp_path, (1, 1, 1), ((4, 0, 0), (10, 10, 6)), min_voxels=300, min_face_count=5000)
    result, issues = _issues_of(tmp_path, cfg, thr)
    assert result.mesh_volume_m3 == pytest.approx(361.0)
    assert "mesh_cleanup_kept_largest_part" not in issues       # nothing was removed


@pytest.mark.parametrize("below", [True, False])
def test_a_part_one_voxel_from_the_kept_volume_is_not_protected(below):
    import torch
    from types import SimpleNamespace
    from urbansolarcarver.geometry.meshing import finalize_mesh
    voxels, kept = np.zeros((20, 20, 20), dtype=bool), np.zeros((20, 20, 20), dtype=bool)
    voxels[2:10, 2:10, 2:10] = True
    kept[14:16, 14:16, 9:11] = True
    lo = 6 if below else 12
    voxels[14:16, 14:16, lo:lo + 2] = True
    settings = SimpleNamespace(apply_smoothing=False, min_voxels=1, min_face_count=100, smooth_iters=0)
    with pytest.warns(UserWarning, match="1 parts"):
        _cells, _initial, mesh = finalize_mesh(torch.from_numpy(voxels | kept), np.zeros(3), settings, 1.0, protected=kept)
    assert mesh.volume == pytest.approx(512 + 8)


def _finalized(voxels, kept, smooth=False, **settings):
    import torch
    from types import SimpleNamespace
    from urbansolarcarver.geometry.meshing import finalize_mesh
    given = SimpleNamespace(**{"apply_smoothing": smooth, "min_voxels": 300, "min_face_count": 100, "smooth_iters": 2, **settings})
    return finalize_mesh(torch.from_numpy(voxels), np.zeros(3), given, 1.0, protected=kept)[2]


def test_a_kept_voxel_inside_a_small_part_keeps_the_part():
    """A voxel whose six neighbours are occupied has no face of its own."""
    voxels, kept = np.zeros((24, 24, 24), dtype=bool), np.zeros((24, 24, 24), dtype=bool)
    voxels[1:13, 1:13, 1:13] = True
    voxels[17:20, 18, 18] = voxels[18, 17:20, 18] = voxels[18, 18, 17:20] = True
    kept[18, 18, 18] = True
    assert _finalized(voxels, kept).volume == pytest.approx(12 ** 3 + 7)


@pytest.mark.parametrize("size", [(2, 2, 1), (3, 8, 1), (10, 1, 1)])
def test_a_thin_kept_volume_alone_is_enclosed_by_the_smoothed_mesh(size):
    voxels = np.zeros((16, 16, 16), dtype=bool)
    voxels[tuple(slice(3, 3 + length) for length in size)] = True
    mesh = _finalized(voxels, voxels.copy(), smooth=True)
    assert mesh.is_watertight and mesh.contains(np.argwhere(voxels) + 0.5).all()


def test_a_filled_cavity_is_not_counted_as_a_removed_part(recwarn):
    voxels = np.zeros((24, 24, 24), dtype=bool)
    voxels[1:11, 1:11, 1:11] = True
    voxels[3, 3, 3] = voxels[7, 7, 7] = False
    voxels[15:17, 15:17, 15:17] = True
    _finalized(voxels, None, min_voxels=1)
    assert any("1 parts of the mesh" in str(warning.message) for warning in recwarn)


def test_a_report_half_written_is_not_called_an_old_one(tmp_path, monkeypatch):
    """As on a full disk: the old report is deleted, and writing the new one stops halfway."""
    from pathlib import Path
    cfg, thr = _run_to_thresholding(tmp_path, np.zeros(3))
    real = Path.write_text

    def full(self, text, *args, **kwargs):
        if self.name == "run_report.md":
            real(self, text[:10], *args, **kwargs)
            raise OSError(28, "No space left on device")
        return real(self, text, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", full)
    _result, issues = _issues_of(tmp_path, cfg, thr)
    assert issues["run_report_not_written"].values == {"old_report_stays": False}
    assert not (tmp_path / "run/run_report.md").exists()


def test_a_thresholding_of_an_older_version_with_a_kept_volume_is_reported(tmp_path):
    cfg, thr = _kept_box_beside_a_building(tmp_path, (1, 1, 1), ((4, 0, 0), (10, 10, 6)), min_voxels=300)
    manifest = json.loads(thr.manifest_path.read_text(encoding="utf-8"))
    del manifest["kept_volume_voxels_path"]
    thr.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    _result, issues = _issues_of(tmp_path, cfg, thr)
    assert "kept_volume_not_recorded" in issues


def test_mesh_parts_removed_for_their_few_faces_are_reported(tmp_path):
    cfg, thr = _run_to_thresholding(tmp_path, np.zeros(3))
    _mask_of_boxes(thr, ((0, 0, 0), (6, 6, 6)), ((8, 8, 0), (10, 10, 2)))       # 216 voxels, and 8 voxels with 48 faces
    result, issues = _issues_of(tmp_path, cfg.model_copy(update={"min_face_count": 100}), thr)
    assert issues["mesh_parts_removed"].values == {"parts": 1, "volume_m3": "8.0", "min_face_count": 100}
    assert result.faces == 2 * 6 * 36


def test_an_old_report_that_cannot_be_replaced_is_reported_and_the_run_finishes(tmp_path, monkeypatch):
    """As on Windows while another program has the file open."""
    from pathlib import Path
    cfg, thr = _run_to_thresholding(tmp_path, np.zeros(3))
    report = tmp_path / "run" / "run_report.md"
    report.write_text("old", encoding="utf-8")
    real_unlink, real_write_text = Path.unlink, Path.write_text

    def locked(real):
        def call(self, *args, **kwargs):
            if self.name == report.name:
                raise PermissionError(13, "in use", str(self))
            return real(self, *args, **kwargs)
        return call

    monkeypatch.setattr(Path, "unlink", locked(real_unlink))
    monkeypatch.setattr(Path, "write_text", locked(real_write_text))
    result, issues = _issues_of(tmp_path, cfg, thr)
    assert (result.out_dir / "manifest.json").is_file()
    assert issues["run_report_not_written"].values == {"old_report_stays": True}
