"""Stage chain checks: every manifest has a random run ID, every downstream
manifest records the run ID of the upstream manifest it was built from, and
every consumer refuses an upstream that was re-run since (daylight mode on a
10 m cube, CPU, no EPW needed). Manifest paths are relative to the manifest's
folder, so a run folder can be moved."""
import json
import shutil
import warnings
from pathlib import Path

import pytest


def _config(tmp_path, **overrides):
    from _stage_scene import daylight_cube_config
    return daylight_cube_config(tmp_path, **overrides)


def _run_pre_and_thr(tmp_path, conf, run_name="run"):
    from urbansolarcarver import preprocessing, thresholding
    run = tmp_path / run_name
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        pre = preprocessing(conf, run / "preprocessing")
        thr = thresholding(pre, conf, run / "thresholding")
    return pre, thr


@pytest.fixture
def chain_with_rerun_preprocessing(tmp_path):
    """Thresholding output whose preprocessing folder was then overwritten by
    a run with a different ray length: same grid shape, different scores."""
    from urbansolarcarver import preprocessing
    first = _config(tmp_path)
    run = tmp_path / "run"
    pre, thr = _run_pre_and_thr(tmp_path, first)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        second = _config(tmp_path, ray_length=30.0)
        rerun = preprocessing(second, run / "preprocessing")
    assert rerun.volume_shape == pre.volume_shape and rerun.run_id != pre.run_id
    return second, thr


def test_thresholding_manifest_records_the_preprocessing_run_id(tmp_path):
    from urbansolarcarver.settings.pydantic_schemas import ThresholdingManifest
    pre, thr = _run_pre_and_thr(tmp_path, _config(tmp_path))
    manifest = ThresholdingManifest.model_validate_json(thr.manifest_path.read_text())
    assert manifest.upstream_run_id == pre.run_id
    assert manifest.run_id == thr.run_id and thr.upstream_run_id == pre.run_id


def test_exporting_refuses_a_mask_from_an_older_preprocessing_run(tmp_path, chain_with_rerun_preprocessing):
    from urbansolarcarver import exporting
    from urbansolarcarver.errors import StageChainError
    conf, thr = chain_with_rerun_preprocessing
    with pytest.raises(StageChainError, match="preprocessing"):
        exporting(thr, conf, tmp_path / "run" / "exporting")


def test_massing_refuses_a_mask_from_an_older_preprocessing_run(tmp_path, chain_with_rerun_preprocessing):
    from urbansolarcarver import massing
    from urbansolarcarver.errors import StageChainError
    conf, thr = chain_with_rerun_preprocessing
    with pytest.raises(StageChainError, match="preprocessing"):
        massing(thr, conf, tmp_path / "run" / "massing")


def test_rerunning_preprocessing_with_identical_settings_still_refuses_the_old_mask(tmp_path):
    # Identical config twice: the settings are equal, the run IDs differ.
    from urbansolarcarver import exporting, preprocessing
    from urbansolarcarver.errors import StageChainError
    conf = _config(tmp_path)
    pre, thr = _run_pre_and_thr(tmp_path, conf)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        again = preprocessing(conf, tmp_path / "run" / "preprocessing")
    assert again.run_id != pre.run_id
    with pytest.raises(StageChainError, match="preprocessing"):
        exporting(thr, conf, tmp_path / "run" / "exporting")


def test_massing_manifest_records_the_thresholding_run_id(tmp_path):
    from urbansolarcarver import massing
    from urbansolarcarver.settings.pydantic_schemas import MassingManifest
    conf = _config(tmp_path)
    _pre, thr = _run_pre_and_thr(tmp_path, conf)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        result = massing(thr, conf, tmp_path / "run" / "massing")
    manifest = MassingManifest.model_validate_json((result.out_dir / "manifest.json").read_text())
    assert manifest.upstream_run_id == thr.run_id


def test_a_moved_run_folder_still_exports(tmp_path):
    from urbansolarcarver import exporting
    conf = _config(tmp_path)
    _run_pre_and_thr(tmp_path, conf)
    shutil.move(str(tmp_path / "run"), str(tmp_path / "moved"))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        result = exporting(tmp_path / "moved" / "thresholding", conf, tmp_path / "moved" / "exporting")
    assert result.export_path.is_file()
    manifest = json.loads((tmp_path / "moved" / "thresholding" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["mask_path"] == "mask.npy"
    assert manifest["upstream_manifest"] == "../preprocessing/manifest.json"


def test_absolute_paths_still_load(tmp_path):
    from urbansolarcarver import exporting
    conf = _config(tmp_path)
    pre, thr = _run_pre_and_thr(tmp_path, conf)
    for stage_result in (pre, thr):
        manifest_path = stage_result.manifest_path
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        for key, value in data.items():
            if (key.endswith("_path") or key == "upstream_manifest") and isinstance(value, str):
                data[key] = str((manifest_path.parent / value).resolve())
        manifest_path.write_text(json.dumps(data), encoding="utf-8")
    assert Path(json.loads(thr.manifest_path.read_text(encoding="utf-8"))["mask_path"]).is_absolute()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        result = exporting(thr, conf, tmp_path / "run" / "exporting")
    assert result.export_path.is_file()


def test_a_manifest_without_run_id_asks_for_a_rerun(tmp_path):
    from urbansolarcarver import thresholding
    from urbansolarcarver.errors import StageChainError
    conf = _config(tmp_path)
    pre, _thr = _run_pre_and_thr(tmp_path, conf)
    data = json.loads(pre.manifest_path.read_text(encoding="utf-8"))
    del data["run_id"]
    pre.manifest_path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(StageChainError, match="re-run preprocessing"):
        thresholding(pre, conf, tmp_path / "run" / "thresholding")


# A missing or damaged output of an upstream stage is a StageChainError that
# names the stage to re-run, not a FileNotFoundError, ValueError or KeyError.

def test_thresholding_with_missing_scores_asks_for_a_preprocessing_rerun(tmp_path):
    from urbansolarcarver import thresholding
    from urbansolarcarver.errors import StageChainError
    conf = _config(tmp_path)
    pre, _thr = _run_pre_and_thr(tmp_path, conf)
    (pre.out_dir / "scores.npy").unlink()
    with pytest.raises(StageChainError, match="Re-run preprocessing"):
        thresholding(pre, conf, tmp_path / "run" / "thresholding")


def test_thresholding_with_scores_of_another_shape_asks_for_a_preprocessing_rerun(tmp_path):
    import numpy as np
    from urbansolarcarver import thresholding
    from urbansolarcarver.errors import StageChainError
    conf = _config(tmp_path)
    pre, _thr = _run_pre_and_thr(tmp_path, conf)
    np.save(pre.out_dir / "scores.npy", np.zeros((2, 2, 2), dtype=np.float32))
    with pytest.raises(StageChainError, match="Re-run preprocessing"):
        thresholding(pre, conf, tmp_path / "run" / "thresholding")


def test_exporting_with_a_missing_voxel_grid_asks_for_a_preprocessing_rerun(tmp_path):
    from urbansolarcarver import exporting
    from urbansolarcarver.errors import StageChainError
    conf = _config(tmp_path)
    pre, thr = _run_pre_and_thr(tmp_path, conf)
    (pre.out_dir / "voxel_grid.npy").unlink()
    with pytest.raises(StageChainError, match="Re-run preprocessing"):
        exporting(thr, conf, tmp_path / "run" / "exporting")


def test_exporting_with_a_voxel_grid_of_another_shape_asks_for_a_preprocessing_rerun(tmp_path):
    import numpy as np
    from urbansolarcarver import exporting
    from urbansolarcarver.errors import StageChainError
    conf = _config(tmp_path)
    pre, thr = _run_pre_and_thr(tmp_path, conf)
    np.save(pre.out_dir / "voxel_grid.npy", np.zeros((2, 2, 2), dtype=bool))
    with pytest.raises(StageChainError, match="Re-run preprocessing"):
        exporting(thr, conf, tmp_path / "run" / "exporting")


def test_exporting_with_a_missing_mask_asks_for_a_thresholding_rerun(tmp_path):
    from urbansolarcarver import exporting
    from urbansolarcarver.errors import StageChainError
    conf = _config(tmp_path)
    _pre, thr = _run_pre_and_thr(tmp_path, conf)
    (thr.out_dir / "mask.npy").unlink()
    with pytest.raises(StageChainError, match="Re-run thresholding"):
        exporting(thr, conf, tmp_path / "run" / "exporting")


def test_exporting_with_a_mask_of_another_shape_asks_for_a_thresholding_rerun(tmp_path):
    import numpy as np
    from urbansolarcarver import exporting
    from urbansolarcarver.errors import StageChainError
    conf = _config(tmp_path)
    _pre, thr = _run_pre_and_thr(tmp_path, conf)
    np.save(thr.out_dir / "mask.npy", np.zeros((2, 2, 2), dtype=bool))
    with pytest.raises(StageChainError, match="Re-run thresholding"):
        exporting(thr, conf, tmp_path / "run" / "exporting")


@pytest.mark.parametrize("damage", ["missing", "not_json", "no_polygons"])
def test_massing_with_a_missing_or_damaged_footprint_asks_for_a_preprocessing_rerun(tmp_path, damage):
    from urbansolarcarver import massing
    from urbansolarcarver.errors import StageChainError
    conf = _config(tmp_path)
    pre, thr = _run_pre_and_thr(tmp_path, conf)
    footprint = pre.out_dir / "footprint.json"
    if damage == "missing":
        footprint.unlink()
    elif damage == "not_json":
        footprint.write_text("{not json", encoding="utf-8")
    else:
        footprint.write_text(json.dumps({"shapes": []}), encoding="utf-8")
    with pytest.raises(StageChainError, match="Re-run preprocessing"):
        massing(thr, conf, tmp_path / "run" / "massing")


def test_massing_with_a_footprint_ring_too_short_to_close_asks_for_a_preprocessing_rerun(tmp_path):
    from urbansolarcarver import massing
    from urbansolarcarver.errors import StageChainError
    conf = _config(tmp_path)
    pre, thr = _run_pre_and_thr(tmp_path, conf)
    (pre.out_dir / "footprint.json").write_text(
        json.dumps({"polygons": [{"exterior": [[0.0, 0.0], [1.0, 1.0]], "holes": []}]}),
        encoding="utf-8")
    with pytest.raises(StageChainError, match="Re-run preprocessing"):
        massing(thr, conf, tmp_path / "run" / "massing")


def test_massing_with_a_footprint_shapely_rejects_asks_for_a_preprocessing_rerun(tmp_path, monkeypatch):
    """Every malformed polygon built by hand raised ValueError or TypeError in
    this shapely version; a GEOSException is simulated, since shapely documents
    it for geometries GEOS refuses."""
    from shapely.errors import GEOSException
    from urbansolarcarver import massing
    from urbansolarcarver.geometry import floor_plates
    from urbansolarcarver.errors import StageChainError
    conf = _config(tmp_path)
    _pre, thr = _run_pre_and_thr(tmp_path, conf)

    def refuse(data):
        raise GEOSException("IllegalArgumentException: invalid ring")

    monkeypatch.setattr(floor_plates, "footprint_from_dict", refuse)
    with pytest.raises(StageChainError, match="Re-run preprocessing"):
        massing(thr, conf, tmp_path / "run" / "massing")


@pytest.mark.parametrize("stage", ["thresholding", "exporting", "massing"])
def test_a_refused_run_leaves_the_earlier_results_of_the_stage(tmp_path, stage):
    import urbansolarcarver
    from urbansolarcarver.errors import StageChainError
    conf = _config(tmp_path)
    run = tmp_path / "run"
    _pre, _thr = _run_pre_and_thr(tmp_path, conf)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        urbansolarcarver.exporting(run / "thresholding", conf, run / "exporting")
        urbansolarcarver.massing(run / "thresholding", conf, run / "massing")
    before = sorted(path.relative_to(run) for path in (run / stage).rglob("*"))
    upstream = {"thresholding": "preprocessing"}.get(stage, "thresholding")
    (run / upstream / "manifest.json").unlink()
    with pytest.raises(StageChainError):
        getattr(urbansolarcarver, stage)(run / upstream, conf, run / stage)
    assert sorted(path.relative_to(run) for path in (run / stage).rglob("*")) == before


def test_thresholding_refuses_scores_of_another_voxel_size(tmp_path):
    from urbansolarcarver import thresholding
    from urbansolarcarver.errors import StageChainError
    pre, _thr = _run_pre_and_thr(tmp_path, _config(tmp_path))
    with pytest.raises(StageChainError, match="voxel size"):
        thresholding(pre, _config(tmp_path, voxel_size=2.0), tmp_path / "run/thresholding")
    assert (tmp_path / "run/thresholding/manifest.json").is_file()


@pytest.mark.parametrize("damage", ["flat", "not_an_array"])
@pytest.mark.parametrize("name, stage", [("preprocessing/scores.npy", "preprocessing"), ("preprocessing/voxel_grid.npy", "preprocessing"),
                                         ("thresholding/mask.npy", "thresholding")])
def test_a_damaged_array_names_its_file_and_the_stage_to_run_again(tmp_path, name, stage, damage):
    import numpy as np
    from urbansolarcarver import exporting, thresholding
    from urbansolarcarver.errors import StageChainError
    conf = _config(tmp_path)
    _run_pre_and_thr(tmp_path, conf)
    path = tmp_path / "run" / name
    if damage == "flat":
        np.save(path, np.zeros(7))
    else:
        path.write_bytes(b"no array")
    with pytest.raises(StageChainError, match=rf"{path.name}[\s\S]*Re-run {stage}"):
        if path.name == "scores.npy":
            thresholding(tmp_path / "run/preprocessing", conf, tmp_path / "again")
        else:
            exporting(tmp_path / "run/thresholding", conf, tmp_path / "run/exporting")


@pytest.mark.parametrize("damage", ["scores", "kept volume"])
def test_thresholding_reads_its_inputs_before_it_deletes_the_earlier_results(tmp_path, damage):
    from urbansolarcarver import thresholding
    conf = _config(tmp_path)
    pre, thr = _run_pre_and_thr(tmp_path, conf)
    if damage == "scores":
        (tmp_path / "run/preprocessing/scores.npy").write_bytes(b"no array")
    else:
        conf = conf.model_copy(update={"kept_volume_path": str(tmp_path / "missing.ply")})
    with pytest.raises(ValueError):
        thresholding(pre, conf, tmp_path / "run/thresholding")
    assert thr.mask_path.is_file() and thr.manifest_path.is_file()


@pytest.mark.parametrize("stage", ["preprocessing", "thresholding"])
def test_a_stage_that_runs_again_deletes_the_report_of_the_old_numbers(tmp_path, stage):
    import urbansolarcarver
    conf = _config(tmp_path)
    pre, _thr = _run_pre_and_thr(tmp_path, conf)
    report = tmp_path / "run/run_report.md"
    report.write_text("old", encoding="utf-8")
    if stage == "preprocessing":
        urbansolarcarver.preprocessing(conf, tmp_path / "run/preprocessing")
    else:
        urbansolarcarver.thresholding(pre, conf, tmp_path / "run/thresholding")
    assert not report.exists()


def test_a_pipeline_that_is_refused_leaves_the_report(tmp_path):
    from urbansolarcarver import run_pipeline
    from urbansolarcarver.errors import StageChainError
    _run_pre_and_thr(tmp_path, _config(tmp_path))
    report = tmp_path / "run/run_report.md"
    report.write_text("old", encoding="utf-8")
    with pytest.raises(StageChainError):
        run_pipeline(_config(tmp_path, voxel_size=2.0), tmp_path / "run", start_from="thresholding")
    assert report.is_file()


@pytest.mark.parametrize("stage", ["exporting", "massing"])
@pytest.mark.parametrize("change, message", [({"voxel_size": 2.0}, "voxel size of 1 m"), ({"mode": "tilted_plane", "tilted_plane_angle_deg": 45.0, "threshold": 0.0}, "'daylight' run")])
def test_a_pipeline_started_late_refuses_results_of_another_mode_or_voxel_size(tmp_path, stage, change, message):
    from urbansolarcarver import run_pipeline
    from urbansolarcarver.errors import StageChainError
    run = tmp_path / "run"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        run_pipeline(_config(tmp_path), run, produce=(stage,))
        earlier = (run / stage / "manifest.json").read_bytes()
        with pytest.raises(StageChainError, match=message):
            run_pipeline(_config(tmp_path, **change), run, produce=(stage,), start_from=stage)
    assert (run / stage / "manifest.json").read_bytes() == earlier       # refused before anything is deleted
