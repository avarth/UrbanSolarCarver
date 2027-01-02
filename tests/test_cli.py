"""Tests for carver_cli.py: the mode registry behind `schema --mode`, the
schema command itself, and the archetype command."""
import pytest

from urbansolarcarver.settings.mode_registry import MODES
from urbansolarcarver.settings.pydantic_schemas import UserConfig

_PERIOD = {"start_month", "start_day", "start_hour", "end_month", "end_day", "end_hour"}


class TestModeRegistry:
    def test_mode_params_are_config_fields(self):
        fields = set(UserConfig.model_fields)
        for name, spec in MODES.items():
            orphans = set(spec.extra_params) - fields
            assert not orphans, f"{name} lists unknown config fields: {orphans}"

    @pytest.mark.parametrize("mode", ["time-based", "irradiance", "benefit"])
    def test_weather_modes_take_epw_and_period(self, mode):
        assert {"epw_path"} | _PERIOD <= set(MODES[mode].extra_params)

    @pytest.mark.parametrize("mode", ["daylight", "radiative_cooling", "tilted_plane"])
    def test_other_modes_take_no_epw(self, mode):
        assert not ({"epw_path"} | _PERIOD) & set(MODES[mode].extra_params)


def _schema_names(args):
    from typer.testing import CliRunner
    from urbansolarcarver.carver_cli import app
    result = CliRunner().invoke(app, ["schema", *args], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    return {line.split()[0] for line in result.output.splitlines()
            if line and not line.startswith((" ", "-", "Name"))}


@pytest.mark.parametrize("mode", sorted(MODES))
def test_schema_for_mode_shows_own_fields_and_hides_others(mode):
    names = _schema_names(["--mode", mode])
    own = set(MODES[mode].extra_params)
    others = set().union(*(s.extra_params for s in MODES.values())) - own
    assert own <= names
    assert not (others & names)
    assert {"voxel_size", "carve_above", "out_dir"} <= names


def test_preprocessing_dry_run_prints_the_grid_estimate_and_writes_nothing(tmp_path):
    config = _write_cube_config(tmp_path)
    result = _invoke(["preprocessing", "-c", str(config), "--dry-run"])
    assert result.exit_code == 0, result.output
    # The 10 m cube at 1 m voxels, one voxel of margin on each side: the (12, 12, 12) grid preprocessing builds.
    assert "Dry-run estimate (daylight)" in result.output
    assert "Grid: 12 x 12 x 12" in result.output and "Voxels: 1,728" in result.output
    assert "Preprocessing complete" not in result.output
    assert not (tmp_path / "run").exists()


@pytest.mark.parametrize("suffix", [".obj", ".glb", ".dxf"])
def test_preprocessing_dry_run_reads_the_maximum_volume_as_a_run_does(tmp_path, suffix):
    """The dry run reads the maximum volume with io.load_mesh, as preprocessing does: a DXF's faces (trimesh reads DXF as
    curves only) in metres from its units, a GLB turned to Z-up. The 10 m cube gives the (12, 12, 12) grid in every format."""
    import ezdxf
    from _stage_scene import cube_volume
    from ezdxf import units
    cube = cube_volume()
    path = tmp_path / f"max_volume{suffix}"
    if suffix == ".dxf":
        document = ezdxf.new("R2010")
        document.header["$INSUNITS"] = units.CM                 # read in its raw units, the cube would be 1000 wide
        for triangle in cube.triangles:
            document.modelspace().add_3dface([tuple(100.0 * triangle[k]) for k in (0, 1, 2, 2)])    # a triangle repeats its last corner
        document.saveas(path)
    else:
        cube.export(str(path))
    config = _write_cube_config(tmp_path, max_volume_path=str(path))
    result = _invoke(["preprocessing", "-c", str(config), "--dry-run"])
    assert result.exit_code == 0, result.output
    assert "Grid: 12 x 12 x 12" in result.output and "Voxels: 1,728" in result.output


def test_preprocessing_dry_run_of_a_maximum_volume_without_triangles_says_so(tmp_path):
    path = tmp_path / "empty.ply"
    path.write_bytes(b"")
    config = _write_cube_config(tmp_path, max_volume_path=str(path))
    result = _invoke(["preprocessing", "-c", str(config), "--dry-run"])
    assert result.exit_code == 1 and "no triangle geometry found" in result.output


class TestArchetypeCommand:
    """`usc archetype` builds, validates, and reports a shoebox archetype."""

    def _invoke(self, args):
        from typer.testing import CliRunner
        from urbansolarcarver.carver_cli import app
        return CliRunner().invoke(app, args)

    def test_writes_valid_shoebox(self, tmp_path):
        import yaml
        from urbansolarcarver.typical_room.room_properties import expand_shoebox
        out = tmp_path / "arch.yaml"
        res = self._invoke(["archetype", "-o", str(out),
                            "-s", "width=12", "-s", "wwr_south=0.4"])
        assert res.exit_code == 0, res.output
        assert "floor_area:  120.0" in res.output
        data = yaml.safe_load(out.read_text(encoding="utf-8"))
        expanded = expand_shoebox(data)
        assert expanded["floor_area"] == pytest.approx(120.0)
        # south facade 12*3=36 m2 at wwr 0.4
        assert expanded["area_window"] == pytest.approx(
            36 * 0.4 + 30 * 0.15 * 2)

    def test_rejects_unknown_key(self, tmp_path):
        res = self._invoke(["archetype", "-o", str(tmp_path / "a.yaml"),
                            "-s", "banana=1"])
        assert res.exit_code == 1
        assert "Unknown archetype key" in res.output

    def test_rejects_bad_wwr_side(self, tmp_path):
        res = self._invoke(["archetype", "-o", str(tmp_path / "a.yaml"),
                            "-s", "wwr_southeast=0.2"])
        assert res.exit_code == 1
        assert "Unknown facade" in res.output

    def test_refuses_overwrite_without_force(self, tmp_path):
        out = tmp_path / "a.yaml"
        assert self._invoke(["archetype", "-o", str(out)]).exit_code == 0
        res = self._invoke(["archetype", "-o", str(out)])
        assert res.exit_code == 1
        assert "--force" in res.output
        assert self._invoke(["archetype", "-o", str(out),
                             "--force"]).exit_code == 0

    def test_from_existing_variant(self, tmp_path):
        import yaml
        base = tmp_path / "base.yaml"
        assert self._invoke(["archetype", "-o", str(base),
                             "-s", "width=15"]).exit_code == 0
        variant = tmp_path / "variant.yaml"
        res = self._invoke(["archetype", "-o", str(variant),
                            "--from", str(base),
                            "-s", "mass_class=heavy"])
        assert res.exit_code == 0, res.output
        data = yaml.safe_load(variant.read_text(encoding="utf-8"))
        assert data["width"] == 15.0
        assert data["mass_class"] == "heavy"

    def test_writes_operation_and_window_opening_keys(self, tmp_path):
        import yaml
        out = tmp_path / "free.yaml"
        res = self._invoke(["archetype", "-o", str(out), "-s", "operation=free_running",
                            "-s", "vent_above=24", "-s", "vent_ach=6"])
        assert res.exit_code == 0, res.output
        data = yaml.safe_load(out.read_text(encoding="utf-8"))
        assert data["operation"] == "free_running"
        assert data["vent_above"] == 24.0 and data["vent_ach"] == 6.0
        # The file is one simulate-weights takes: a hand-written archetype with the same keys.
        assert data["width"] == 10.0

    def test_from_a_file_keeps_operation_and_window_opening_keys(self, tmp_path):
        import yaml
        base = tmp_path / "base.yaml"
        assert self._invoke(["archetype", "-o", str(base), "-s", "operation=free_running",
                             "-s", "vent_ach=2"]).exit_code == 0
        variant = tmp_path / "variant.yaml"
        res = self._invoke(["archetype", "-o", str(variant), "--from", str(base), "-s", "vent_above=27"])
        assert res.exit_code == 0, res.output
        data = yaml.safe_load(variant.read_text(encoding="utf-8"))
        assert data["operation"] == "free_running"
        assert data["vent_above"] == 27.0 and data["vent_ach"] == 2.0

    def test_from_a_hand_written_file_with_the_keys(self, tmp_path):
        import yaml
        base = tmp_path / "hand.yaml"
        base.write_text("width: 8\nlength: 9\nwwr: {south: 0.3}\noperation: free_running\nvent_ach: 3\n",
                        encoding="utf-8")
        out = tmp_path / "out.yaml"
        res = self._invoke(["archetype", "-o", str(out), "--from", str(base)])
        assert res.exit_code == 0, res.output
        data = yaml.safe_load(out.read_text(encoding="utf-8"))
        assert data["operation"] == "free_running" and data["vent_ach"] == 3.0
        assert "vent_above" not in data

    @pytest.mark.parametrize("args, message", [
        (["-s", "operation=hovering"], "operation must be one of"),
        (["-s", "vent_ach=4"], "apply to a free-running zone only"),
        (["-s", "operation=conditioned", "-s", "vent_above=25"], "apply to a free-running zone only"),
        (["-s", "operation=free_running", "-s", "vent_ach=-1"], "vent_ach must not be negative"),
    ])
    def test_refuses_a_bad_operation_or_window_opening_as_simulate_weights_does(self, tmp_path, args, message):
        out = tmp_path / "a.yaml"
        res = self._invoke(["archetype", "-o", str(out), *args])
        assert res.exit_code == 1
        assert "INVALID archetype" in res.output and message in res.output
        assert not out.exists()

    @pytest.mark.parametrize("override", ["width=abc", "wwr_south=abc", "vent_ach=abc", "shading_hot=abc", "hot_months=x", "hot_months=6.5", "width=nan"])
    def test_an_override_that_is_no_number_is_refused_with_a_message(self, tmp_path, override):
        out = tmp_path / "a.yaml"
        res = self._invoke(["archetype", "-o", str(out), "-s", override])
        assert res.exit_code == 1 and isinstance(res.exception, SystemExit)
        assert override.partition("=")[0] in res.output and override.partition("=")[2] in res.output
        assert not out.exists()

    @pytest.mark.parametrize("args, message", [
        (["-s", "wwr_south=-0.3"], "wwr[south] must be in [0, 1)"),
        (["-s", "internal_gains_w_m2=-5"], "the internal gains must not be negative"),
    ])
    def test_refuses_a_value_outside_its_range(self, tmp_path, args, message):
        out = tmp_path / "a.yaml"
        res = self._invoke(["archetype", "-o", str(out), *args])
        assert res.exit_code == 1 and "INVALID archetype" in res.output and message in res.output
        assert not out.exists()

    def test_refuses_a_file_with_a_number_of_gains_that_simulate_weights_refuses(self, tmp_path):
        base = tmp_path / "base.yaml"
        base.write_text("internal_gains_w_m2: [1, 2, 3]\n", encoding="utf-8")
        res = self._invoke(["archetype", "-o", str(tmp_path / "a.yaml"), "--from", str(base)])
        assert res.exit_code == 1 and "INVALID archetype" in res.output and "24-value" in res.output

    @pytest.mark.parametrize("wwr", ["{south: abc}", "0.3", "[0.3]"])
    def test_refuses_a_file_with_unusable_window_shares(self, tmp_path, wwr):
        base = tmp_path / "base.yaml"
        base.write_text(f"wwr: {wwr}\n", encoding="utf-8")
        res = self._invoke(["archetype", "-o", str(tmp_path / "a.yaml"), "--from", str(base)])
        assert res.exit_code == 1 and isinstance(res.exception, SystemExit)
        assert "INVALID archetype" in res.output

    def test_invalid_archetype_fails(self, tmp_path):
        res = self._invoke(["archetype", "-o", str(tmp_path / "a.yaml"),
                            "-s", "wwr_south=0", "-s", "wwr_east=0",
                            "-s", "wwr_west=0"])
        assert res.exit_code == 1
        assert "INVALID archetype" in res.output


# ---------------------------------------------------------------------------
# The run contract: produce / start-from, issues printed, clean errors
# ---------------------------------------------------------------------------
def _write_cube_config(tmp_path, **overrides):
    import yaml
    from _stage_scene import daylight_cube_config
    conf = daylight_cube_config(tmp_path, **overrides)
    path = tmp_path / "config.yaml"
    # Every field but the one that a numeric cutoff would report as unused.
    values = conf.model_dump(mode="json", exclude_none=True, exclude={"performance_kept"})
    path.write_text(yaml.safe_dump(values), encoding="utf-8")
    return path


def _invoke(args):
    from typer.testing import CliRunner
    from urbansolarcarver.carver_cli import app
    return CliRunner().invoke(app, args, env={"COLUMNS": "200"})


def test_massing_from_a_thresholding_manifest_writes_the_plates(tmp_path):
    """`usc massing --from` reads the thresholding manifest it is given: here one outside the run folder, where the
    command would find none by itself."""
    import json
    config = _write_cube_config(tmp_path)
    assert _invoke(["preprocessing", "-c", str(config)]).exit_code == 0
    elsewhere = tmp_path / "elsewhere" / "thresholding"
    assert _invoke(["thresholding", "-c", str(config), "--out", str(elsewhere)]).exit_code == 0
    assert _invoke(["massing", "-c", str(config)]).exit_code == 1          # no manifest in run/thresholding

    result = _invoke(["massing", "-c", str(config), "--from", str(elsewhere / "manifest.json")])
    assert result.exit_code == 0, result.output
    plates = json.loads((tmp_path / "run" / "massing" / "plates.json").read_text(encoding="utf-8"))
    manifest = json.loads((tmp_path / "run" / "massing" / "manifest.json").read_text(encoding="utf-8"))
    upstream = json.loads((elsewhere / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["upstream_run_id"] == upstream["run_id"]
    from urbansolarcarver import __version__
    assert manifest["usc_version"] == upstream["usc_version"] == __version__       # each result says which version made it
    assert plates["plates"] and f"Floor plates: {len(plates['plates'])}" in result.output
    assert plates["total_floor_area_m2"] == pytest.approx(sum(p["area_m2"] for p in plates["plates"]))


def test_run_produce_massing_skips_exporting(tmp_path):
    config = _write_cube_config(tmp_path)
    result = _invoke(["run", "-c", str(config), "--produce", "massing"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "run" / "massing" / "plates.json").is_file()
    assert not (tmp_path / "run" / "exporting").exists()
    assert "plates.json" in result.output


def test_run_defaults_to_exporting(tmp_path):
    config = _write_cube_config(tmp_path)
    result = _invoke(["run", "-c", str(config)])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "run" / "exporting").is_dir()
    assert not (tmp_path / "run" / "massing").exists()


def test_run_start_from_reuses_the_earlier_stages(tmp_path):
    config = _write_cube_config(tmp_path)
    assert _invoke(["run", "-c", str(config), "--produce", "thresholding"]).exit_code == 0
    scores_modified = (tmp_path / "run" / "preprocessing" / "scores.npy").stat().st_mtime_ns
    result = _invoke(["run", "-c", str(config), "--produce", "exporting",
                      "--start-from", "thresholding"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "run" / "preprocessing" / "scores.npy").stat().st_mtime_ns == scores_modified
    assert (tmp_path / "run" / "exporting").is_dir()


def test_run_unknown_stage_is_a_usage_error(tmp_path):
    config = _write_cube_config(tmp_path)
    result = _invoke(["run", "-c", str(config), "--produce", "rendering"])
    assert result.exit_code == 2 and "rendering" in result.output


def test_run_start_from_outside_the_path_is_a_usage_error(tmp_path):
    config = _write_cube_config(tmp_path)
    result = _invoke(["run", "-c", str(config), "--produce", "preprocessing",
                      "--start-from", "massing"])
    assert result.exit_code == 2, result.output
    assert "--start-from" in result.output and "massing" in result.output
    assert "Traceback" not in result.output
    assert not (tmp_path / "run").exists()          # refused before anything ran


def test_invalid_config_prints_a_clean_error(tmp_path):
    config = _write_cube_config(tmp_path, voxel_size=2.0)
    text = config.read_text(encoding="utf-8").replace("voxel_size: 2.0", "voxel_size: 0")
    config.write_text(text, encoding="utf-8")
    result = _invoke(["run", "-c", str(config)])
    assert result.exit_code == 1
    assert "Error:" in result.output and "voxel_size" in result.output
    assert "Traceback" not in result.output
    assert isinstance(result.exception, SystemExit)


def test_error_without_manifest_to_start_from_is_clean(tmp_path):
    config = _write_cube_config(tmp_path)
    result = _invoke(["run", "-c", str(config), "--produce", "exporting",
                      "--start-from", "thresholding"])
    assert result.exit_code == 1
    assert "Error:" in result.output and "Traceback" not in result.output


def test_an_issue_is_printed_with_its_stage_and_the_criterion_of_a_chain(capsys):
    from urbansolarcarver.carver_cli import _echo_issues
    from urbansolarcarver.run_context import Issue
    _echo_issues([Issue("thresholding", "nothing_carved", "All kept.", criterion="2"), Issue("exporting", "no_mesh", "Empty."),
                  Issue(None, "unused", "Ignored.")])
    assert [line.strip() for line in capsys.readouterr().out.strip().splitlines()[1:]] == [
        "criterion 2 (thresholding): nothing_carved: All kept.", "exporting: no_mesh: Empty.", "unused: Ignored."]


def test_thresholding_prints_the_issues_of_the_stage(tmp_path):
    config = _write_cube_config(tmp_path)
    assert _invoke(["preprocessing", "-c", str(config)]).exit_code == 0
    result = _invoke(["thresholding", "-c", str(config), "-o", "threshold=1e9"])
    assert result.exit_code == 0, result.output
    assert "nothing_carved" in result.output


@pytest.mark.parametrize("required, already_reached", [(0.2, True), (0.6, False)])
def test_run_and_thresholding_print_the_performance_and_the_share_required(tmp_path, required, already_reached):
    """The south facade of the scene keeps 30 % of its sky with the whole box standing."""
    import yaml
    from _chain_scene import chain_scene
    settings = chain_scene(tmp_path).config(tmp_path / "run", performance_readout=True, threshold=None)
    config = tmp_path / "config.yaml"
    config.write_text(yaml.safe_dump(settings.model_dump(mode="json", exclude_none=True)), encoding="utf-8")
    for args in (["run", "--produce", "thresholding"], ["thresholding"]):
        result = _invoke([args[0], "-c", str(config), "-o", f"performance_kept={required}", *args[1:]])
        assert result.exit_code == 0, result.output
        line = next(line for line in result.output.splitlines() if "Performance:" in line)
        assert f"% of the empty site ({100 * required:.0f}% required)" in line
        assert ("already reached, so nothing had to be carved" in line) is already_reached


def test_a_run_that_measures_no_performance_prints_none(tmp_path):
    result = _invoke(["run", "-c", str(_write_cube_config(tmp_path)), "--produce", "thresholding"])
    assert result.exit_code == 0, result.output
    assert "Performance" not in result.output and "Output:" in result.output


@pytest.mark.slow
def test_run_on_a_chain_file_prints_the_performance_of_every_criterion(tmp_path):
    from _chain_scene import chain_scene
    chain_scene(tmp_path).chain_config(tmp_path / "chain", [
        {"mode": "daylight", "test_surface_path": side, "performance_kept": 0.6, "name": f"{side} daylight"}
        for side in ("south", "east")], performance_readout=True)
    result = _invoke(["run", "-c", str(tmp_path / "chain" / "chain.yaml"), "--produce", "thresholding"])
    assert result.exit_code == 0, result.output
    assert "Performance, criterion 1 (south daylight): " in result.output
    assert "Performance, criterion 2 (east daylight): " in result.output


def test_config_issues_are_printed_and_a_clean_run_prints_none(tmp_path):
    import yaml
    config = _write_cube_config(tmp_path)
    result = _invoke(["preprocessing", "-c", str(config)])
    assert result.exit_code == 0, result.output
    assert "settings_unused_by_mode" in result.output  # the YAML sets weather fields daylight ignores
    minimal = yaml.safe_load(config.read_text(encoding="utf-8"))
    kept = {k: minimal[k] for k in ("max_volume_path", "test_surface_path", "out_dir", "mode",
                                    "voxel_size", "grid_step", "ray_length", "device")}
    config.write_text(yaml.safe_dump(kept), encoding="utf-8")
    result = _invoke(["preprocessing", "-c", str(config)])
    assert result.exit_code == 0, result.output
    assert "Issues" not in result.output


# ---------------------------------------------------------------------------
# Chained carvings: a config with criteria:, and thresholding --after
# ---------------------------------------------------------------------------
def _chain_yaml(tmp_path):
    """A chain of two daylight criteria (south facade, then east facade) on the chain scene."""
    from _chain_scene import chain_scene, daylight_on_east, daylight_on_south
    scene = chain_scene(tmp_path)
    south = {**daylight_on_south(), "name": "South daylight"}
    east = {**daylight_on_east(), "name": "East daylight"}
    chain = scene.chain_config(tmp_path / "chain", [south, east])
    return chain, tmp_path / "chain" / "chain.yaml"


@pytest.mark.slow
def test_run_on_a_chain_file_runs_every_criterion(tmp_path):
    _, config = _chain_yaml(tmp_path)
    result = _invoke(["run", "-c", str(config)])
    assert result.exit_code == 0, result.output
    for criterion in ("1", "2"):
        assert (tmp_path / "chain" / "run" / "criteria" / criterion / "thresholding" / "manifest.json").is_file()
    assert (tmp_path / "chain" / "run" / "criteria" / "chain.json").is_file()
    assert (tmp_path / "chain" / "run" / "exporting").is_dir()
    assert "Traceback" not in result.output


def test_run_on_a_chain_file_refuses_a_criterion_setting_as_an_override(tmp_path):
    _, config = _chain_yaml(tmp_path)
    result = _invoke(["run", "-c", str(config), "-o", "performance_kept=0.5"])
    assert result.exit_code == 1, result.output
    assert "Error:" in result.output and "performance_kept" in result.output
    assert not (tmp_path / "chain" / "run").exists()


def test_run_start_from_outside_the_path_is_refused_for_a_chain_too(tmp_path):
    _, config = _chain_yaml(tmp_path)
    result = _invoke(["run", "-c", str(config), "--produce", "preprocessing", "--start-from", "massing"])
    assert result.exit_code == 2, result.output
    assert not (tmp_path / "chain" / "run").exists()


def test_validate_lists_the_criteria(tmp_path):
    _, config = _chain_yaml(tmp_path)
    result = _invoke(["validate", "-c", str(config)])
    assert result.exit_code == 0, result.output
    assert "South daylight" in result.output and "East daylight" in result.output
    assert "Traceback" not in result.output


def test_validate_on_a_chain_file_applies_a_shared_override_to_every_criterion(tmp_path, monkeypatch):
    from urbansolarcarver import carver_cli
    _, config = _chain_yaml(tmp_path)
    loaded = []
    real_load_chain = carver_cli.load_chain

    def spy(path, overrides=None):
        chain = real_load_chain(path, overrides)
        loaded.append(chain)
        return chain

    monkeypatch.setattr(carver_cli, "load_chain", spy)
    result = _invoke(["validate", "-c", str(config), "-o", "voxel_size=1.5"])
    assert result.exit_code == 0, result.output
    chain = loaded[0]
    assert len(chain.criteria) == 2
    assert chain.shared.voxel_size == 1.5
    assert [criterion.config.voxel_size for criterion in chain.criteria] == [1.5, 1.5]
    assert "voxel_size: 1.5" in result.output


def test_validate_reports_the_invalid_criterion_of_a_chain(tmp_path):
    import yaml
    _, config = _chain_yaml(tmp_path)
    data = yaml.safe_load(config.read_text(encoding="utf-8"))
    data["criteria"][1]["performance_kept"] = 7.0
    config.write_text(yaml.safe_dump(data), encoding="utf-8")
    result = _invoke(["validate", "-c", str(config)])
    assert result.exit_code == 1, result.output
    assert "INVALID" in result.output and "East daylight" in result.output


def test_validate_warns_about_a_missing_test_surface_of_a_criterion(tmp_path):
    import yaml
    _, config = _chain_yaml(tmp_path)
    data = yaml.safe_load(config.read_text(encoding="utf-8"))
    data["criteria"][1]["test_surface_path"] = str(tmp_path / "gone.ply")
    config.write_text(yaml.safe_dump(data), encoding="utf-8")
    result = _invoke(["validate", "-c", str(config)])
    assert result.exit_code == 0, result.output
    assert "criterion 2" in result.output and "gone.ply" in result.output


@pytest.mark.slow
def test_thresholding_after_flag_writes_the_after_link(tmp_path):
    import json
    import yaml
    from urbansolarcarver.api import run_chain
    chain, _ = _chain_yaml(tmp_path)
    run = tmp_path / "chain" / "run"
    run_chain(chain, run, produce=["thresholding"])
    second = tmp_path / "second.yaml"
    second.write_text(yaml.safe_dump(chain.criteria[1].config.model_dump(mode="json", exclude_unset=True)),
                      encoding="utf-8")
    first_folder = run / "criteria" / "1" / "thresholding"
    out = tmp_path / "again"
    result = _invoke(["thresholding", "-c", str(second), "-f", str(run / "criteria" / "2" / "preprocessing" / "manifest.json"),
                      "--after", str(first_folder), "--out", str(out)])
    assert result.exit_code == 0, result.output
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    first = json.loads((first_folder / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["after_run_id"] == first["run_id"]


class TestUiCommand:
    """`usc ui` checks the install, then starts the local service on 127.0.0.1 with a fresh token."""

    @pytest.fixture
    def built_front_end(self, tmp_path, monkeypatch):
        """A static folder with an index.html, standing in for the built front-end."""
        from urbansolarcarver import carver_cli
        static_folder = tmp_path / "ui_static"
        static_folder.mkdir()
        (static_folder / "index.html").write_text("<html></html>", encoding="utf-8")
        monkeypatch.setattr(carver_cli, "_ui_static_folder", lambda: static_folder)
        return static_folder

    @pytest.fixture
    def service_never_starts(self, monkeypatch):
        """Fails the test if the command gets as far as starting the service."""
        import uvicorn
        monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: pytest.fail("the service must not start"))
        monkeypatch.setattr(uvicorn.Server, "run", lambda *args, **kwargs: pytest.fail("the service must not start"))

    @staticmethod
    def _without_module(monkeypatch, missing_module):
        """Makes importlib.util.find_spec report one module as not installed."""
        import importlib.util
        real_find_spec = importlib.util.find_spec
        monkeypatch.setattr(importlib.util, "find_spec",
                            lambda name, *args, **kwargs: None if name == missing_module else real_find_spec(name, *args, **kwargs))

    @pytest.mark.parametrize("missing_module", ["fastapi", "uvicorn", "multipart", "websockets", "send2trash"])
    def test_without_the_extra_names_the_install_command(self, monkeypatch, built_front_end, service_never_starts, missing_module):
        import sys
        self._without_module(monkeypatch, missing_module)
        result = _invoke(["ui", "--no-browser"])
        assert result.exit_code == 1
        assert "[ui]" in result.output
        assert "-m pip install" in result.output
        assert sys.executable in result.output
        assert missing_module in result.output

    @pytest.mark.parametrize("python_path, shown", [
        ("C:\\Program Files\\Python 3\\python.exe", '"C:\\Program Files\\Python 3\\python.exe" -m pip install'),
        ("C:\\Python3\\python.exe", ': C:\\Python3\\python.exe -m pip install'),
    ], ids=["with spaces quoted", "without spaces bare"])
    def test_the_install_command_quotes_a_python_path_only_when_it_has_spaces(
            self, monkeypatch, built_front_end, service_never_starts, python_path, shown):
        monkeypatch.setattr("sys.executable", python_path)
        self._without_module(monkeypatch, "websockets")
        result = _invoke(["ui", "--no-browser"])
        assert result.exit_code == 1
        assert shown in result.output

    def test_without_the_front_end_names_the_build_command(self, monkeypatch, tmp_path):
        from urbansolarcarver import carver_cli
        missing_folder = tmp_path / "no_front_end"
        monkeypatch.setattr(carver_cli, "_ui_static_folder", lambda: missing_folder)
        result = _invoke(["ui", "--no-browser", "--projects-folder", str(tmp_path / "projects")])
        assert result.exit_code == 1
        assert "npm run build" in result.output
        assert "no_front_end" in result.output

    @staticmethod
    def _server_that_starts_listening(monkeypatch, events):
        """Replaces the uvicorn server run by one that records its address, then listens until the browser was asked to open."""
        import time
        import uvicorn

        def run(server, sockets=None):
            events.append(("server_run", server.config.host, server.config.port))
            server.started = True
            deadline = time.monotonic() + 10
            while not any(event[0] == "browser_open" for event in events) and time.monotonic() < deadline:
                time.sleep(0.01)

        monkeypatch.setattr(uvicorn.Server, "run", run)

    def test_starts_uvicorn_on_localhost_with_a_token(self, monkeypatch, tmp_path, built_front_end):
        import re
        import webbrowser
        from urbansolarcarver.local_web_service.gpu_warm_up import GpuWarmUp

        events = []
        monkeypatch.setattr(GpuWarmUp, "start", lambda self: events.append("warm_up_start"))
        self._server_that_starts_listening(monkeypatch, events)
        monkeypatch.setattr(webbrowser, "open", lambda url: events.append(("browser_open", url)))

        projects_folder = tmp_path / "projects"
        result = _invoke(["ui", "--projects-folder", str(projects_folder)])

        assert result.exit_code == 0, result.output
        assert events[:2] == ["warm_up_start", ("server_run", "127.0.0.1", 8770)] and len(events) == 3
        opened_url = events[2][1]
        assert re.fullmatch(r"http://127\.0\.0\.1:8770/\?token=[0-9a-f]{64}", opened_url)
        assert opened_url in result.output
        assert projects_folder.is_dir()

    def test_the_browser_opens_only_once_the_server_listens(self, monkeypatch, tmp_path, built_front_end):
        import threading
        import time
        import uvicorn
        import webbrowser
        from urbansolarcarver.local_web_service.gpu_warm_up import GpuWarmUp

        opened_urls = []
        urls_opened_before_listening = []
        looked_twice = threading.Event()

        class ServerThatCountsTheLooks(uvicorn.Server):
            """Counts how often another thread finds it not yet listening, so the fake run below waits for the browser
            thread to have looked and seen it not listening (twice) instead of sleeping for longer than its polling."""
            looks_while_not_listening = 0

            @property
            def started(self):
                if not self._started and threading.current_thread() is not threading.main_thread():
                    self.looks_while_not_listening += 1
                    if self.looks_while_not_listening >= 2:
                        looked_twice.set()
                return self._started

            @started.setter
            def started(self, value):
                self._started = value

        def run(server, sockets=None):
            assert looked_twice.wait(10), "the thread that opens the browser never looked whether the server listens"
            urls_opened_before_listening.extend(opened_urls)
            server.started = True
            deadline = time.monotonic() + 10
            while not opened_urls and time.monotonic() < deadline:
                time.sleep(0.01)

        monkeypatch.setattr(GpuWarmUp, "start", lambda self: None)
        monkeypatch.setattr(uvicorn, "Server", ServerThatCountsTheLooks)
        monkeypatch.setattr(ServerThatCountsTheLooks, "run", run)
        monkeypatch.setattr(webbrowser, "open", opened_urls.append)

        result = _invoke(["ui", "--projects-folder", str(tmp_path / "projects")])

        assert result.exit_code == 0, result.output
        assert urls_opened_before_listening == [] and len(opened_urls) == 1

    @pytest.mark.slow
    def test_stopping_does_not_wait_for_a_browser_that_is_still_opening(self, monkeypatch, tmp_path, built_front_end):
        import threading
        import uvicorn
        import webbrowser
        from urbansolarcarver.local_web_service.gpu_warm_up import GpuWarmUp

        browser_asked = threading.Event()
        browser_may_return = threading.Event()
        browser_returned = threading.Event()

        def open_that_blocks(url):      # webbrowser.open can block, for example while a browser starts
            browser_asked.set()
            # Set only once the command has returned. A command that waits for the browser thread longer than this lets the
            # wait run out, and browser_returned is then set before the command returns; the bound only stops the test hanging.
            browser_may_return.wait(20)
            browser_returned.set()

        def run(server, sockets=None):  # listens, then stops as Ctrl+C stops it, while the browser is still opening
            server.started = True
            assert browser_asked.wait(10)

        monkeypatch.setattr(GpuWarmUp, "start", lambda self: None)
        monkeypatch.setattr(uvicorn.Server, "run", run)
        monkeypatch.setattr(webbrowser, "open", open_that_blocks)

        result = _invoke(["ui", "--projects-folder", str(tmp_path / "projects")])
        returned_while_the_browser_was_opening = not browser_returned.is_set()
        browser_may_return.set()

        assert result.exit_code == 0, result.output
        assert returned_while_the_browser_was_opening, "the command waited for the browser to open"

    def test_no_browser_prints_the_url_and_opens_nothing(self, monkeypatch, tmp_path, built_front_end):
        import webbrowser
        from urbansolarcarver.local_web_service.gpu_warm_up import GpuWarmUp

        events = []
        monkeypatch.setattr(GpuWarmUp, "start", lambda self: None)
        self._server_that_starts_listening(monkeypatch, events)
        events.append(("browser_open", "not expected"))      # lets the fake server return at once
        monkeypatch.setattr(webbrowser, "open", lambda url: pytest.fail("the browser must not open"))

        result = _invoke(["ui", "--no-browser", "--port", "8123", "--projects-folder", str(tmp_path / "projects")])

        assert result.exit_code == 0, result.output
        assert events[1] == ("server_run", "127.0.0.1", 8123)
        assert "http://127.0.0.1:8123/?token=" in result.output

    def test_a_taken_port_is_named_and_the_browser_never_opens(self, monkeypatch, tmp_path, built_front_end):
        import socket
        import webbrowser
        from urbansolarcarver.local_web_service.gpu_warm_up import GpuWarmUp

        monkeypatch.setattr(GpuWarmUp, "start", lambda self: None)
        monkeypatch.setattr(webbrowser, "open", lambda url: pytest.fail("the browser must not open"))
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as other_program:
            other_program.bind(("127.0.0.1", 0))
            other_program.listen()
            taken_port = other_program.getsockname()[1]

            result = _invoke(["ui", "--port", str(taken_port), "--projects-folder", str(tmp_path / "projects")])

        assert result.exit_code == 1, result.output
        assert f"port {taken_port}" in result.output and "--port" in result.output
        assert f"http://127.0.0.1:{taken_port}/?token=" in result.output      # the launch URL is still printed

    @pytest.fixture
    def home_folder(self, tmp_path, monkeypatch):
        """A home folder of its own: the default projects folder and the preference file live under it."""
        home = tmp_path / "home"
        home.mkdir()
        monkeypatch.setenv("USERPROFILE", str(home))
        monkeypatch.setenv("HOME", str(home))
        return home

    @pytest.fixture
    def created_services(self, monkeypatch, built_front_end):
        """Runs `usc ui` without a real server and records the projects folder and its source that create_app received."""
        import uvicorn
        from urbansolarcarver.local_web_service import server
        from urbansolarcarver.local_web_service.gpu_warm_up import GpuWarmUp

        created = []
        real_create_app = server.create_app

        def recording_create_app(projects_folder, *args, **kwargs):
            created.append((projects_folder, kwargs.get("projects_folder_source")))
            return real_create_app(projects_folder, *args, **kwargs)

        def listening_run(server_object, sockets=None):
            server_object.started = True

        monkeypatch.setattr(server, "create_app", recording_create_app)
        monkeypatch.setattr(GpuWarmUp, "start", lambda self: None)
        monkeypatch.setattr(uvicorn.Server, "run", listening_run)
        return created

    def test_without_the_option_the_default_folder_is_used(self, tmp_path, home_folder, created_services):
        result = _invoke(["ui", "--no-browser"])
        default_folder = (home_folder / "UrbanSolarCarver" / "projects").resolve()
        assert result.exit_code == 0, result.output
        assert created_services == [(default_folder, "default")]
        assert default_folder.is_dir()

    def test_without_the_option_the_stored_preference_is_used(self, tmp_path, home_folder, created_services):
        from urbansolarcarver.local_web_service.user_preferences import write_projects_folder_preference
        preferred = tmp_path / "preferred projects"
        write_projects_folder_preference(preferred)
        result = _invoke(["ui", "--no-browser"])
        assert result.exit_code == 0, result.output
        assert created_services == [(preferred.resolve(), "preference")]
        assert f"Projects folder: {preferred.resolve()}" in result.output

    def test_the_option_wins_over_the_stored_preference_and_leaves_it_alone(self, tmp_path, home_folder, created_services):
        from urbansolarcarver.local_web_service.user_preferences import read_projects_folder_preference, write_projects_folder_preference
        preferred = tmp_path / "preferred projects"
        write_projects_folder_preference(preferred)
        given = tmp_path / "given projects"
        result = _invoke(["ui", "--no-browser", "--projects-folder", str(given)])
        assert result.exit_code == 0, result.output
        assert created_services == [(given.resolve(), "command_line")]
        assert read_projects_folder_preference() == preferred

    def test_a_stored_folder_that_cannot_be_made_falls_back_to_the_default_and_says_so(self, tmp_path, home_folder, created_services):
        from urbansolarcarver.local_web_service.user_preferences import write_projects_folder_preference
        write_projects_folder_preference(tmp_path / "gone")
        (tmp_path / "gone").rmdir()
        (tmp_path / "gone").write_text("a file where the folder was", encoding="utf-8")    # mkdir now fails
        result = _invoke(["ui", "--no-browser"])
        default_folder = (home_folder / "UrbanSolarCarver" / "projects").resolve()
        assert result.exit_code == 0, result.output
        assert created_services == [(default_folder, "default")]
        assert str(tmp_path / "gone") in result.output and "not available" in result.output

    def test_an_unknown_device_is_refused(self, tmp_path, built_front_end):
        result = _invoke(["ui", "--no-browser", "--device", "tpu", "--projects-folder", str(tmp_path / "projects")])
        assert result.exit_code == 1
        assert "tpu" in result.output

    def test_the_token_is_kept_out_of_uvicorn_log_lines(self):
        import logging
        from urbansolarcarver.carver_cli import _TokenRedactingFilter

        token = "ab" * 32
        record = logging.LogRecord(
            "uvicorn.error", logging.INFO, __file__, 0, '%s - "WebSocket %s" [accepted]',
            ("127.0.0.1:50000", f"/api/v1/events?token={token}&x=1"), None)
        assert _TokenRedactingFilter().filter(record) is True
        assert token not in record.getMessage()
        assert "token=" in record.getMessage() and "x=1" in record.getMessage()



@pytest.mark.parametrize("key", ["context_path", "terrain_path"])
def test_validate_warns_about_a_missing_context_or_terrain_file(tmp_path, key):
    config = _write_cube_config(tmp_path, **{key: str(tmp_path / "absent.ply")})
    result = _invoke(["validate", "-c", str(config)])
    assert result.exit_code == 0, result.output
    assert f"WARNING: {key} not found" in result.output


@pytest.mark.parametrize("in_a_chain", [False, True])
def test_validate_warns_about_the_missing_file_of_a_view_target(tmp_path, in_a_chain):
    import trimesh
    import yaml
    trimesh.creation.box().export(tmp_path / "park.ply")
    targets = [{"name": "Park", "path": "park.ply"}, {"name": "Church", "path": "gone.ply"}]
    view = {"mode": "view", "test_surface_path": "park.ply", "view_targets": targets}
    shared = {"max_volume_path": "park.ply", "voxel_size": 1.0, "out_dir": "run"}
    config = tmp_path / "config.yaml"
    config.write_text(yaml.safe_dump({**shared, "criteria": [view]} if in_a_chain else {**shared, **view}), encoding="utf-8")
    result = _invoke(["validate", "-c", str(config)])
    assert result.exit_code == 0, result.output
    warnings = [line.strip() for line in result.output.splitlines() if "WARNING" in line]
    assert warnings == [f"WARNING: {'criterion 1: ' if in_a_chain else ''}view_targets: file of 'Church' not found: {tmp_path / 'gone.ply'}"]


def test_an_issue_from_reading_the_settings_of_a_criterion_names_it_without_a_stage(tmp_path, capsys):
    from urbansolarcarver.carver_cli import _echo_issues
    from urbansolarcarver.run_context import Issue
    _echo_issues([Issue(None, "performance_kept_unused", "unused", criterion="2"), Issue("thresholding", "x", "y", criterion="2")])
    printed = capsys.readouterr().out
    assert "criterion 2: performance_kept_unused: unused" in printed and "criterion 2 (thresholding): x: y" in printed


def _usc(*args):
    """Run `usc` as a program of its own, since Warp greets only once in a process."""
    import os
    import subprocess
    import sys
    return subprocess.run([sys.executable, "-m", "urbansolarcarver.carver_cli", *args], capture_output=True, text=True,
                          encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"}, timeout=300)


@pytest.mark.slow
def test_quiet_before_the_command_silences_warp_and_the_command(tmp_path):
    config = _write_cube_config(tmp_path)
    loud = _usc("run", "-c", str(config), "--produce", "preprocessing")
    quiet = _usc("--quiet", "run", "-c", str(config), "--produce", "preprocessing")
    assert loud.returncode == quiet.returncode == 0, loud.stderr + quiet.stderr
    assert "Warp" in loud.stdout + loud.stderr and "Running pipeline" in loud.stdout
    assert "Warp" not in quiet.stdout + quiet.stderr and "Running pipeline" not in quiet.stdout
    assert "Pipeline complete" in quiet.stdout


def test_ui_with_a_projects_folder_that_cannot_be_made_says_so(tmp_path, monkeypatch):
    from urbansolarcarver import carver_cli
    (tmp_path / "index.html").write_text("", encoding="utf-8")
    monkeypatch.setattr(carver_cli, "_ui_static_folder", lambda: tmp_path)
    (tmp_path / "a file").write_text("", encoding="utf-8")
    result = _invoke(["ui", "--no-browser", "--projects-folder", str(tmp_path / "a file" / "projects")])
    assert result.exit_code == 1 and isinstance(result.exception, SystemExit)
    assert "projects folder" in result.output and "cannot be made" in result.output
