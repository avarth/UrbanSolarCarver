"""The requests the browser app's service sends to the engine (engine_requests.py)."""
from pathlib import Path

import numpy as np
import pytest
import yaml

from pydantic import ValidationError
from urbansolarcarver.engine_requests import CheckRequest, RunRequest, handle_engine_request
from urbansolarcarver.errors import ConfigError
from urbansolarcarver.load_config import build_config_from_mode_starting_values
from urbansolarcarver.session import CarverSession


# Daylight on the cube of conftest.py at 2 m voxels, in m²: keeps 42 of its 216 voxels.
CUTOFF_AT_2_M = 3.587


class _CountingSession:
    """Stands in for a CarverSession: counts the release_memory calls."""

    def __init__(self):
        self.release_calls = 0

    def release_memory(self):
        self.release_calls += 1


def _write_daylight_yaml(tmp_path, vol_path, srf_path):
    cfg_path = tmp_path / "cfg.yaml"
    cfg_path.write_text(yaml.safe_dump({
        "max_volume_path": str(vol_path), "test_surface_path": str(srf_path),
        "out_dir": str(tmp_path / "out"), "mode": "daylight",
        "voxel_size": 2.0, "grid_step": 2.0, "ray_length": 50.0, "device": "cpu",
        "threshold": CUTOFF_AT_2_M, "performance_readout": False,
    }))
    return cfg_path


# ---- build_config_from_mode_starting_values ----------------------------------

def test_starting_values_fill_what_the_values_leave_out(tmp_path):
    config = build_config_from_mode_starting_values({
        "mode": "tilted-plane", "max_volume_path": "v.ply", "test_surface_path": "s.ply",
        "out_dir": str(tmp_path)})
    assert config.mode == "tilted_plane"
    assert config.tilted_plane_angle_deg == 45.0


def test_given_values_win_over_starting_values(tmp_path):
    config = build_config_from_mode_starting_values({
        "mode": "tilted_plane", "max_volume_path": "v.ply", "test_surface_path": "s.ply",
        "out_dir": str(tmp_path), "tilted_plane_angle_deg": 30.0})
    assert config.tilted_plane_angle_deg == 30.0


def test_an_analysis_period_value_wins_over_the_starting_period(tmp_path):
    config = build_config_from_mode_starting_values({
        "mode": "time-based", "epw_path": "w.epw", "out_dir": str(tmp_path),
        "max_volume_path": "v.ply", "test_surface_path": "s.ply",
        "analysis_period": {"st_month": 6, "st_day": 1, "st_hour": 9,
                            "end_month": 6, "end_day": 30, "end_hour": 15}})
    assert (config.start_month, config.start_day, config.start_hour) == (6, 1, 9)
    assert (config.end_month, config.end_day, config.end_hour) == (6, 30, 15)


def test_relative_paths_resolve_against_the_base_folder(tmp_path):
    config = build_config_from_mode_starting_values(
        {"mode": "daylight", "max_volume_path": "inputs/v.ply",
         "test_surface_path": "inputs/s.ply", "out_dir": "run"},
        base_folder=tmp_path)
    assert Path(config.max_volume_path) == tmp_path / "inputs" / "v.ply"
    assert Path(config.out_dir) == tmp_path / "run"


def test_a_missing_mode_is_a_config_error_on_mode():
    with pytest.raises(ConfigError) as caught:
        build_config_from_mode_starting_values({"max_volume_path": "v.ply"})
    assert [e.field for e in caught.value.errors] == ["mode"]


def test_an_unknown_mode_is_a_config_error_from_the_schema(tmp_path):
    with pytest.raises(ConfigError) as caught:
        build_config_from_mode_starting_values({
            "mode": "moonlight", "max_volume_path": "v.ply", "test_surface_path": "s.ply",
            "out_dir": str(tmp_path)})
    assert [e.field for e in caught.value.errors] == ["mode"]


# ---- requests ------------------------------------------------------------------

def test_a_request_refuses_a_key_it_does_not_have():
    with pytest.raises(ValidationError, match="start_form"):
        RunRequest(config="c.yaml", produce=["exporting"], run_folder="r", start_form="thresholding")


def test_memory_is_released_when_a_run_fails(tmp_path):
    session = _CountingSession()
    with pytest.raises(FileNotFoundError):
        handle_engine_request(RunRequest(config=str(tmp_path / "missing.yaml"), produce=["preprocessing"],
                                         run_folder=str(tmp_path / "run")), session)
    assert session.release_calls == 1


# ---- handle_engine_request on real runs (CPU, tiny scene) ---------------------

def test_a_run_reply_carries_the_produced_paths(tmp_path, tmp_mesh_files):
    cfg_path = _write_daylight_yaml(tmp_path, *tmp_mesh_files)
    with CarverSession(device="cpu") as session:
        reply = handle_engine_request(RunRequest(config=str(cfg_path), produce=["exporting", "massing"],
                                                 run_folder=str(tmp_path / "run")), session)
    assert set(reply.stage_folders) == {"preprocessing", "thresholding", "exporting", "massing"}
    assert Path(reply.export_path).is_file()
    assert reply.plates_path.endswith("plates.json")
    assert Path(reply.mesh_path).name == "plates.obj"
    assert Path(reply.export_mesh_path).name == "plates.ply"        # final_mesh_format's default


def test_the_voxel_grid_cache_and_the_issues_of_a_second_run(tmp_path, tmp_mesh_files):
    """Two runs on one session: the second reuses the voxel grid, and its reply has the issues of its own stages."""
    cfg_path = _write_daylight_yaml(tmp_path, *tmp_mesh_files)

    def run(folder, **changes):
        return handle_engine_request(RunRequest(config=str(cfg_path), produce=["thresholding"],
                                                run_folder=str(tmp_path / folder), **changes), session)

    with CarverSession(device="cpu") as session:
        assert run("a").issues == []
        cached = [k for k in session.tensors if k.startswith("voxelize_mesh:")]
        assert len(cached) == 1
        grid = session.tensors[cached[0]]
        second = run("b", overrides=["threshold=1e9"])
        assert session.tensors[cached[0]] is grid  # reused, not rebuilt
    np.testing.assert_array_equal(np.load(tmp_path / "a" / "preprocessing" / "scores.npy"),
                                  np.load(tmp_path / "b" / "preprocessing" / "scores.npy"))
    assert [(issue.stage, issue.code) for issue in second.issues] == [("thresholding", "nothing_carved")]


def test_handle_reports_progress_through_a_given_run_context(tmp_path, tmp_mesh_files):
    from urbansolarcarver.run_context import RunContext
    cfg_path = _write_daylight_yaml(tmp_path, *tmp_mesh_files)
    seen = []
    context = RunContext(on_progress=lambda stage, done, total: seen.append((stage, done, total)))
    request = RunRequest(config=str(cfg_path), produce=["thresholding"], run_folder=str(tmp_path / "run"))
    with CarverSession(device="cpu") as session:
        reply = handle_engine_request(request, session, context=context)
    assert reply.status == "ok"
    assert ("preprocessing", 0, 1) in seen and ("thresholding", 1, 1) in seen


# ---- chained carvings ----------------------------------------------------------

def test_a_chain_run_request_passes_trace_criteria_and_threshold_from_criterion(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from _chain_scene import chain_scene, daylight_on_east, daylight_on_south
    from urbansolarcarver import api
    chain_scene(tmp_path).chain_config(tmp_path / "chain", [daylight_on_south(), daylight_on_east()])
    config = str(tmp_path / "chain" / "chain.yaml")
    seen = []

    def fake_run_chain(chain, out_dir, produce, start_from, context, trace=None, threshold_from=None):
        seen.append((trace, threshold_from))
        stage = SimpleNamespace(run_id="r")
        return SimpleNamespace(criteria=(SimpleNamespace(preprocessing=stage, thresholding=stage),),
                               exporting=None, massing=None)

    monkeypatch.setattr(api, "run_chain", fake_run_chain)
    for extra, expected in (({"trace_criteria": ["2"]}, (["2"], None)), ({}, (None, None)),
                            ({"trace_criteria": ["2"], "threshold_from_criterion": "1"}, (["2"], "1"))):
        handle_engine_request(RunRequest(config=config, produce=["thresholding"], run_folder=str(tmp_path / "run"), **extra),
                              _CountingSession())
        assert seen[-1] == expected


@pytest.mark.slow
def test_a_run_request_tracing_no_criterion_of_the_chain_is_refused(tmp_path):
    from _chain_scene import chain_scene, daylight_on_east, daylight_on_south
    chain_scene(tmp_path).chain_config(tmp_path / "chain", [daylight_on_south(), daylight_on_east()])
    for trace in (["7"], []):
        with pytest.raises(ValueError, match="trace"):
            handle_engine_request(RunRequest(config=str(tmp_path / "chain" / "chain.yaml"), produce=["thresholding"],
                                             trace_criteria=trace, run_folder=str(tmp_path / "chain" / "run")), _CountingSession())


@pytest.mark.slow
def test_a_run_request_on_a_chain_file_replies_from_the_last_criterion_and_takes_shared_overrides(tmp_path):
    from _chain_scene import chain_scene, daylight_on_east, daylight_on_south
    chain_scene(tmp_path).chain_config(tmp_path / "chain", [daylight_on_south(), daylight_on_east()])
    run = tmp_path / "chain" / "run"
    config = str(tmp_path / "chain" / "chain.yaml")
    with CarverSession(device="cpu") as session:
        first = handle_engine_request(RunRequest(config=config, produce=["exporting", "massing"], run_folder=str(run)), session)
        again = handle_engine_request(RunRequest(config=config, produce=["exporting"], start_from="thresholding", run_folder=str(run),
                                                 overrides=["final_mesh_format=obj"]), session)
        with pytest.raises(ConfigError):
            handle_engine_request(RunRequest(config=config, produce=["thresholding"], run_folder=str(run),
                                             overrides=["performance_kept=0.9"]), session)
    assert first.stage_folders == {
        "preprocessing": str(run / "criteria" / "2" / "preprocessing"),
        "thresholding": str(run / "criteria" / "2" / "thresholding"),
        "exporting": str(run / "exporting"), "massing": str(run / "massing")}
    assert first.manifest == str(run / "massing" / "manifest.json")
    assert (run / "criteria" / "1" / "thresholding" / "manifest.json").is_file()
    assert Path(first.export_path).suffix == ".ply" and first.plates_path.endswith("plates.json")
    assert set(again.stage_folders) == {"thresholding", "exporting"}
    assert again.export_path.endswith(".obj")


# ---- check ----------------------------------------------------------------------

def _check_request(tmp_path, **changes) -> CheckRequest:
    import trimesh
    from urbansolarcarver.io import save_mesh
    cube = trimesh.creation.box(extents=[10, 10, 10])
    cube.apply_translation([5, 5, 5])
    save_mesh(cube, str(tmp_path / "max_volume.ply"))
    wall = trimesh.Trimesh(vertices=[[11, 0, 0], [11, 6, 0], [11, 6, 6], [11, 0, 6]], faces=[[0, 1, 2], [0, 2, 3]])
    save_mesh(wall, str(tmp_path / "test_surface.ply"))
    return CheckRequest(**{"test_surface_path": str(tmp_path / "test_surface.ply"),
                           "max_volume_path": str(tmp_path / "max_volume.ply"), "out_dir": str(tmp_path / "study"),
                           "settings": {"metric": "sky_view", "sample_spacing": 2.0, "rays_per_patch": 1}, "device": "cpu", **changes})


def test_a_check_request_writes_the_study_and_reports_its_progress(tmp_path):
    from urbansolarcarver.run_context import RunContext
    seen = []
    context = RunContext(on_progress=lambda stage, done, total: seen.append((stage, done, total)))
    session = _CountingSession()
    reply = handle_engine_request(_check_request(tmp_path), session, context=context)
    assert reply.status == "ok" and reply.issues == []
    assert Path(reply.summary_path) == tmp_path / "study" / "check_summary.json" and Path(reply.summary_path).is_file()
    assert seen and all(stage == "check" for stage, _done, _total in seen) and seen[-1][1] == seen[-1][2]
    assert session.release_calls == 1


def test_a_cancelled_check_request_raises_run_cancelled_and_writes_no_summary(tmp_path):
    from urbansolarcarver.errors import RunCancelled
    from urbansolarcarver.run_context import RunContext
    context = RunContext()
    context.cancel()
    with pytest.raises(RunCancelled):
        handle_engine_request(_check_request(tmp_path), _CountingSession(), context=context)
    assert not (tmp_path / "study" / "check_summary.json").exists()


def test_a_check_request_with_invalid_settings_is_a_config_error(tmp_path):
    with pytest.raises(ConfigError) as caught:
        handle_engine_request(_check_request(tmp_path, settings={"metric": "sun_hours"}), _CountingSession())
    assert caught.value.errors
