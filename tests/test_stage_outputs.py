"""Stage outputs after repeated and failed runs: a stage removes the outputs of
its previous run before it starts, writes its manifest last, and the run
report keeps the sections of every stage built on the same thresholding run."""
import importlib
import json
import math
import warnings

import numpy as np
import pytest

from _epw import BUNDLED_EPW
from _stage_scene import CUBE_CUTOFF, daylight_cube_config


def _run_to_thresholding(tmp_path, **settings):
    """(config, thresholding result) for the daylight cube with *settings*, run into tmp_path/run."""
    from urbansolarcarver import preprocessing, thresholding
    conf = daylight_cube_config(tmp_path, **settings)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        pre = preprocessing(conf, tmp_path / "run" / "preprocessing")
        thr = thresholding(pre, conf, tmp_path / "run" / "thresholding")
    return conf, thr


@pytest.fixture
def thresholded_run(tmp_path):
    """(config, thresholding result) for the daylight cube in tmp_path/run, carved at ``CUBE_CUTOFF``."""
    return _run_to_thresholding(tmp_path)


def _quietly(stage, *args):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return stage(*args)


class TestExporting:
    def test_writes_a_manifest_with_the_thresholding_run_id(self, tmp_path, thresholded_run):
        from urbansolarcarver import exporting
        from urbansolarcarver.pydantic_schemas import ExportingManifest
        conf, thr = thresholded_run
        result = _quietly(exporting, thr, conf, tmp_path / "run" / "exporting")
        manifest = ExportingManifest.model_validate_json(
            (result.out_dir / "manifest.json").read_text(encoding="utf-8"))
        assert manifest.upstream_run_id == thr.run_id
        assert manifest.mesh_path == result.export_path.name

    def test_another_mesh_format_removes_the_previous_export(self, tmp_path, thresholded_run):
        from urbansolarcarver import exporting
        conf, thr = thresholded_run
        out = tmp_path / "run" / "exporting"
        _quietly(exporting, thr, conf, out)
        _quietly(exporting, thr, conf.model_copy(update={"final_mesh_format": "obj"}), out)
        assert sorted(p.name for p in out.glob("export.*")) == ["export.obj"]

    def test_a_failed_run_leaves_no_manifest_or_export(self, tmp_path, thresholded_run, monkeypatch):
        exporting_module = importlib.import_module("urbansolarcarver.api_core.exporting")
        conf, thr = thresholded_run
        out = tmp_path / "run" / "exporting"
        _quietly(exporting_module.exporting, thr, conf, out)

        def failing_save_mesh(*args, **kwargs):
            raise OSError("simulated write failure")

        monkeypatch.setattr(exporting_module, "save_mesh", failing_save_mesh)
        with pytest.raises(OSError, match="simulated write failure"):
            _quietly(exporting_module.exporting, thr, conf, out)
        assert not (out / "manifest.json").exists()
        assert not list(out.glob("export.*"))


def test_preprocessing_again_removes_plots_it_no_longer_writes(tmp_path):
    from urbansolarcarver import preprocessing
    out = tmp_path / "run" / "preprocessing"
    _quietly(preprocessing, daylight_cube_config(tmp_path, diagnostic_plots=True), out)
    assert (out / "diagnostics" / "score_histogram.png").is_file()
    _quietly(preprocessing, daylight_cube_config(tmp_path), out)
    assert not (out / "diagnostics" / "score_histogram.png").exists()


JANUARY_DAY = dict(start_month=1, start_day=1, start_hour=8, end_month=1, end_day=1, end_hour=16)


def _preprocessing_manifest(tmp_path, mode="daylight", **settings):
    """Run preprocessing of *mode* on the cube into tmp_path/pre and return its manifest."""
    from urbansolarcarver import preprocessing
    if mode in ("time-based", "irradiance", "benefit"):
        settings = {"epw_path": str(BUNDLED_EPW), **JANUARY_DAY, **settings}
    _quietly(lambda: preprocessing(daylight_cube_config(tmp_path, mode=mode, **settings), tmp_path / "pre"))
    return json.loads((tmp_path / "pre" / "manifest.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("mode", ["daylight", "irradiance", "benefit", "radiative_cooling"])
def test_a_weighted_mode_writes_the_performance_measure(mode, tmp_path):
    from urbansolarcarver.check_settings import DEFAULT_CHECK_METRIC
    from urbansolarcarver.performance_measure import PerformanceMeasure
    manifest = _preprocessing_manifest(tmp_path, mode, performance_readout=True)
    assert manifest["performance_measure_path"] == "performance_measure.npz"
    measure = PerformanceMeasure.load(tmp_path / "pre" / "performance_measure.npz")
    assert measure.metric == DEFAULT_CHECK_METRIC[mode]
    assert len(measure.open_empty) == manifest["sample_point_count"] and measure.open_empty.min() > 0.0


@pytest.mark.parametrize("mode, settings", [
    ("time-based", {}),
    ("tilted_plane", {"tilted_plane_angle_deg": 45.0}),
    ("view", {"view_regions": [{"name": "Sky", "outline": [[0, 20], [40, 20], [40, 40], [0, 40]]}]}),
])
def test_the_other_modes_write_no_performance_measure(mode, settings, tmp_path):
    manifest = _preprocessing_manifest(tmp_path, mode, performance_readout=True, **settings)
    assert manifest["performance_measure_path"] is None
    assert not (tmp_path / "pre" / "performance_measure.npz").exists()


def test_the_performance_readout_off_writes_no_measure(tmp_path):
    manifest = _preprocessing_manifest(tmp_path, performance_readout=False)
    assert manifest["performance_measure_path"] is None
    assert not (tmp_path / "pre" / "performance_measure.npz").exists()


def test_a_second_run_with_the_performance_readout_off_removes_the_measure(tmp_path):
    _preprocessing_manifest(tmp_path, performance_readout=True)
    assert (tmp_path / "pre" / "performance_measure.npz").is_file()
    assert _preprocessing_manifest(tmp_path, performance_readout=False)["performance_measure_path"] is None
    assert not (tmp_path / "pre" / "performance_measure.npz").exists()


@pytest.mark.parametrize("with_context, context_blocks_rays", [(True, True), (True, False), (False, True)])
def test_the_performance_measure_is_built_from_what_scoring_used(with_context, context_blocks_rays, tmp_path, monkeypatch):
    """The points, the grid, the band obstacles and the solid mass of the skin rule are those the scores were made with. So is
    the blocking mesh when scoring has one; when scoring ignores the context, the measure gets a mesh of its own."""
    from _geometry import box_between
    module = importlib.import_module("urbansolarcarver.api_core.preprocessing")
    scored, measured = {}, {}
    score, build = module._compute_raw_scores_and_ray_drop, module.build_performance_measure

    def recording_score(voxel_grid, origin, extent, resolution, points, normals, *args, **kwargs):
        scored.update(kwargs, voxel_grid=voxel_grid, origin=origin, extent=extent, resolution=resolution, points=points,
                      normals=normals)
        return score(voxel_grid, origin, extent, resolution, points, normals, *args, **kwargs)

    def recording_build(**kwargs):
        measured.update(kwargs)
        return build(**kwargs)

    monkeypatch.setattr(module, "_compute_raw_scores_and_ray_drop", recording_score)
    monkeypatch.setattr(module, "build_performance_measure", recording_build)
    surroundings = {}
    if with_context:
        # A block that takes one side of the cube, and a band over a part of the sky.
        box_between([3.0, -5.0, -6.0], [9.0, 5.0, 5.0]).export(tmp_path / "context.ply")
        surroundings = dict(context_path=str(tmp_path / "context.ply"),
                            sky_obstacles=[{"name": "Ridge", "outlines": [[[150, 0], [200, 0], [200, 40], [150, 40]]]}])
    meshes_built = []
    build_mesh = module.build_blocking_mesh
    monkeypatch.setattr(module, "build_blocking_mesh", lambda *args: meshes_built.append(build_mesh(*args)) or meshes_built[-1])
    _preprocessing_manifest(tmp_path, performance_readout=True, edge_taper=1.0, context_blocks_rays=context_blocks_rays,
                            **surroundings)
    for name in ("points", "normals", "origin", "extent", "resolution", "obstacles"):
        assert measured[name] is scored[name], name
    assert (measured["blocking_mesh"] is not None) == (measured["obstacles"] is not None) == with_context
    assert (scored["blocking_mesh"] is not None) == (with_context and context_blocks_rays)
    if with_context:
        assert len(meshes_built) == 1 and measured["blocking_mesh"] is meshes_built[0]      # one mesh, also when both use it
    assert measured["skin_mass"] is scored["skin_occupancy" if with_context else "voxel_grid"]


def test_failed_thresholding_diagnostics_leave_no_manifest(tmp_path, thresholded_run, monkeypatch):
    thresholding_module = importlib.import_module("urbansolarcarver.api_core.thresholding")
    conf, thr = thresholded_run

    def failing_statistics(*args, **kwargs):
        raise RuntimeError("simulated diagnostics failure")

    monkeypatch.setattr(thresholding_module, "score_statistics", failing_statistics)
    with pytest.raises(RuntimeError, match="simulated diagnostics failure"):
        _quietly(thresholding_module.thresholding, thr.upstream_manifest, conf, thr.out_dir)
    assert not thr.manifest_path.exists()


def test_failed_massing_leaves_no_manifest_or_plates(tmp_path, thresholded_run, monkeypatch):
    import trimesh
    from urbansolarcarver import massing
    conf, thr = thresholded_run
    out = tmp_path / "run" / "massing"
    first = _quietly(massing, thr, conf, out)
    assert first.n_plates > 0

    def failing_export(*args, **kwargs):
        raise OSError("simulated write failure")

    monkeypatch.setattr(trimesh.Scene, "export", failing_export)
    with pytest.raises(OSError, match="simulated write failure"):
        _quietly(massing, thr, conf, out)
    assert not (out / "manifest.json").exists()
    assert not (out / "plates.json").exists()
    assert not (out / "plates.obj").exists()


class TestRunReport:
    def test_exporting_again_keeps_the_massing_section(self, tmp_path, thresholded_run):
        from urbansolarcarver import exporting, massing
        conf, thr = thresholded_run
        run = tmp_path / "run"
        _quietly(exporting, thr, conf, run / "exporting")
        _quietly(massing, thr, conf, run / "massing")
        _quietly(exporting, thr, conf, run / "exporting")
        report = (run / "run_report.md").read_text(encoding="utf-8")
        assert "## Massing" in report and "## Export" in report

    def test_massing_from_an_earlier_thresholding_run_is_left_out(self, tmp_path, thresholded_run):
        from urbansolarcarver import exporting, massing, thresholding
        conf, thr = thresholded_run
        run = tmp_path / "run"
        _quietly(massing, thr, conf, run / "massing")
        from urbansolarcarver.pydantic_schemas import ThresholdSpec
        stricter = conf.model_copy(update={"threshold": ThresholdSpec(method="cutoff", value=CUBE_CUTOFF / 2)})
        rethresholded = _quietly(thresholding, thr.upstream_manifest, stricter, run / "thresholding")
        assert rethresholded.run_id != thr.run_id
        _quietly(exporting, rethresholded, stricter, run / "exporting")
        report = (run / "run_report.md").read_text(encoding="utf-8")
        assert "## Export" in report and "## Massing" not in report


def test_run_report_shows_the_settings_preprocessing_ran_with(tmp_path, thresholded_run):
    """Exporting with a config whose preprocessing settings differ from the
    run's: the report's configuration is the run's."""
    from urbansolarcarver import exporting
    conf, thr = thresholded_run
    _quietly(exporting, thr, conf.model_copy(update={"ray_length": 30.0}),
             tmp_path / "run" / "exporting")
    report = (tmp_path / "run" / "run_report.md").read_text(encoding="utf-8")
    assert "| Ray length | 50.0 m |" in report


def test_thresholding_manifest_records_the_resolved_settings(tmp_path):
    """The config keeps the "None = auto" settings unset; the thresholding
    manifest records what they resolved to for this run."""
    from urbansolarcarver.pydantic_schemas import ThresholdingManifest
    conf, thr = _run_to_thresholding(tmp_path, threshold=None, performance_readout=True)
    assert conf.threshold is None and conf.score_smoothing is None and conf.max_slope_deg is None
    manifest = ThresholdingManifest.model_validate_json(thr.manifest_path.read_text(encoding="utf-8"))
    assert manifest.resolved_threshold.method == "performance_kept"
    assert manifest.resolved_threshold.value == conf.performance_kept
    assert manifest.score_smoothing_m == pytest.approx(1.1 * conf.voxel_size)
    assert manifest.max_slope_deg == 75.0


def test_thresholding_saves_the_scores_it_compares_with_the_cutoff(tmp_path, thresholded_run):
    from urbansolarcarver.pydantic_schemas import ThresholdingManifest
    conf, thr = thresholded_run
    folder = thr.out_dir
    manifest = ThresholdingManifest.model_validate_json((folder / "manifest.json").read_text(encoding="utf-8"))
    compared = np.load(folder / manifest.scores_compared_with_cutoff_path)
    mask = np.load(folder / manifest.mask_path)
    occupied = np.load(tmp_path / "run" / "preprocessing" / "voxel_grid.npy").astype(bool)
    summary = json.loads((folder / "diagnostics" / "diagnostic.json").read_text(encoding="utf-8"))
    kept_before_slope_limit = occupied & (compared <= summary["threshold_value"])
    assert compared.dtype == np.float32 and compared.shape == mask.shape
    assert not (mask & ~kept_before_slope_limit).any()
    assert int(kept_before_slope_limit.sum()) - int(mask.sum()) == summary["slope_limit_extra_voxels_removed"]


def test_without_carve_above_time_based_compares_the_raw_scores(tmp_path, example_epw_path):
    from urbansolarcarver import preprocessing, thresholding
    from urbansolarcarver.pydantic_schemas import ThresholdingManifest
    conf = daylight_cube_config(
        tmp_path, mode="time-based", threshold=0, carve_above=False, epw_path=str(example_epw_path),
        start_month=12, start_day=21, start_hour=10, end_month=12, end_day=21, end_hour=14)
    pre = _quietly(preprocessing, conf, tmp_path / "run" / "preprocessing")
    thr = _quietly(thresholding, pre, conf, tmp_path / "run" / "thresholding")
    manifest = ThresholdingManifest.model_validate_json(thr.manifest_path.read_text(encoding="utf-8"))
    compared = np.load(thr.out_dir / manifest.scores_compared_with_cutoff_path)
    raw_scores = np.load(pre.out_dir / "scores.npy").reshape(compared.shape)
    occupied = np.load(pre.out_dir / "voxel_grid.npy").astype(bool)
    assert np.array_equal(compared[occupied], raw_scores[occupied].astype(np.float32))


def test_thresholding_result_carries_its_issues(tmp_path, thresholded_run):
    from urbansolarcarver import thresholding
    from urbansolarcarver.pydantic_schemas import ThresholdSpec
    conf, thr = thresholded_run
    keep_everything = conf.model_copy(update={"threshold": ThresholdSpec(method="cutoff", value=1e9)})
    result = _quietly(thresholding, thr.upstream_manifest, keep_everything, thr.out_dir)
    assert [i.code for i in result.issues] == ["nothing_carved"]


def test_preprocessing_reports_an_empty_footprint_projection(tmp_path, monkeypatch):
    from urbansolarcarver import floor_plates, preprocessing
    monkeypatch.setattr(floor_plates, "footprint_polygons", lambda mesh, offset_xy: [])
    result = _quietly(preprocessing, daylight_cube_config(tmp_path), tmp_path / "run" / "preprocessing")
    assert "footprint_unreadable" in [issue.code for issue in result.issues]


@pytest.mark.parametrize("rays_per_patch, rays_per_batch", [(1, 1000), (4, 250)])
def test_ray_batch_size_sets_how_many_batches_preprocessing_traces(tmp_path, rays_per_patch, rays_per_batch):
    """ray_batch_size counts traced rays: 1000 of them are 1000 patch rays, or 250 with 4 sub-rays each. The cube's test
    surface faces up, so every point traces all 145 Tregenza patches, and the batch progress counts up to
    ceil(points x 145 / rays per batch)."""
    from urbansolarcarver import preprocessing
    from urbansolarcarver.pydantic_schemas import PreprocessingManifest
    from urbansolarcarver.run_context import RunContext, run_context
    totals = set()
    config = daylight_cube_config(tmp_path, ray_batch_size=1000, rays_per_patch=rays_per_patch)
    with run_context(RunContext(on_progress=lambda stage, done, total: totals.add(total))):
        result = _quietly(preprocessing, config, tmp_path / "run" / "preprocessing")
    points = PreprocessingManifest.model_validate_json(result.manifest_path.read_text()).sample_point_count
    assert totals - {1} == {math.ceil(points * 145 / rays_per_batch)}      # 1: the stage's own start and end
