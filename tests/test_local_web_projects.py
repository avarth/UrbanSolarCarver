"""Project folders, names and project.json of the local web service."""
import json
import os
import shutil
import threading
import warnings
from pathlib import Path

import numpy as np
import pytest
from scipy.spatial import cKDTree
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union
import send2trash
import trimesh
import yaml
from _epw import BUNDLED_EPW
from local_web_test_support import (
    ALL_MISSING, FakeEngine, FakeRecycleBin, box_bytes, make_link_to_folder, make_worker, pretend_to_be_on_windows_volume,
    wait_until_finished,
)

from urbansolarcarver.errors import ConfigError
from urbansolarcarver.geometry.io import load_mesh
from urbansolarcarver.run_context import RunContext, run_context
from urbansolarcarver.geometry.surface_sampling import discretize_surface_with_normals

from urbansolarcarver.local_web_service import (
    criteria, criterion_changes, input_file_changes, joined_files, new_projects, project_config, project_location, project_removal,
    projects, stored_files, study_changes, surface_sets, uploads,
)
from urbansolarcarver.local_web_service.joined_files import joined_bounds
from urbansolarcarver.local_web_service.api_models import PROJECT_FORMAT
from urbansolarcarver.local_web_service.example_catalog import EXAMPLE_PROJECTS_FOLDER, EXAMPLE_WEATHER_FILE_NAME, read_examples
from urbansolarcarver.local_web_service.project_removal import ProjectRemovalRefused
from urbansolarcarver.local_web_service.project_config import CriterionConfigError
from urbansolarcarver.local_web_service.projects import ProjectError, ProjectStore
from urbansolarcarver.local_web_service.uploads import mesh_extension_refusal, sanitize_file_name
from urbansolarcarver.local_web_service.request_handlers.projects import example_input_files
from urbansolarcarver.local_web_service.stage_records import stage_status



@pytest.mark.parametrize("bad", ["", "   ", "../x", "a/b", "a\\b", ".hidden", "x" * 65])
def test_invalid_project_names_are_rejected_without_writing(tmp_path, bad):
    store = ProjectStore(tmp_path / "projects")
    with pytest.raises(ProjectError) as err:
        new_projects.create_project(store, bad, "time-based")
    assert err.value.status_code == 422
    assert not any(p for p in tmp_path.rglob("*") if p.is_file())


WINDOWS_DEVICE_NAMES = ["CON", "PRN", "AUX", "NUL", *(f"COM{digit}" for digit in range(1, 10)), *(f"LPT{digit}" for digit in range(1, 10))]


@pytest.mark.parametrize("device_name", WINDOWS_DEVICE_NAMES)
def test_windows_device_names_are_not_project_names_in_any_letter_case(tmp_path, device_name):
    store = ProjectStore(tmp_path / "projects")
    for bad in (device_name, device_name.lower(), device_name.capitalize(), f" {device_name} "):
        with pytest.raises(ProjectError) as err:
            new_projects.create_project(store, bad, "time-based")
        assert err.value.status_code == 422 and "device name" in str(err.value)
    assert not any(p for p in tmp_path.rglob("*") if p.is_file())


@pytest.mark.parametrize("fine", ["Console", "COM10", "COM0", "LPT", "nul 2", "my-con", "Aux_1"])
def test_names_that_only_contain_a_device_name_are_project_names(tmp_path, fine):
    assert projects.validate_project_name(fine) == fine


def test_create_makes_the_folder_layout_and_project_json(tmp_path):
    store = ProjectStore(tmp_path)
    folder = new_projects.create_project(store, "Block 7", "time-based")
    for sub in ("inputs/max_volume", "inputs/test_surfaces", "inputs/joined", "run"):
        assert (folder / sub).is_dir()
    data = store.read_project_json("Block 7")
    assert data.name == "Block 7" and data.inputs_revision == 1 and data.stage_records == {}


def test_create_twice_is_a_conflict_and_open_unknown_is_not_found(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "a", "time-based")
    with pytest.raises(ProjectError) as err:
        new_projects.create_project(store, "a", "time-based")
    assert err.value.status_code == 409
    with pytest.raises(ProjectError) as err:
        store.open("b")
    assert err.value.status_code == 404


def test_list_returns_projects_sorted_by_name(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "b", "time-based"); new_projects.create_project(store, "a", "daylight")
    assert [p.name for p in store.list()] == ["a", "b"]


def test_list_skips_folders_that_are_not_readable_projects_and_keeps_the_good_ones(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "good", "daylight")
    new_projects.create_project(store, "broken json", "time-based")
    (tmp_path / "broken json" / "project.json").write_text("{not json", encoding="utf-8")
    new_projects.create_project(store, "broken config", "time-based")
    (tmp_path / "broken config" / "config.yaml").write_text("mode: [unclosed", encoding="utf-8")
    for odd_name in ("my.proj", ".backup"):
        (tmp_path / odd_name).mkdir()
        (tmp_path / odd_name / "project.json").write_text(store.read_project_json("good").model_dump_json(), encoding="utf-8")
    (tmp_path / "no project file").mkdir()
    # A YAML syntax error is a hand edit the next save repairs, so that project stays listed, without a mode.
    assert [(p.name, p.mode) for p in store.list()] == [("broken config", ""), ("good", "daylight")]


def _written_by_a_newer_version(store, name):
    """Make project *name* and store it as a later version would: a higher format number and a field this version does not have."""
    path = new_projects.create_project(store, name, "daylight") / "project.json"
    stored = {**json.loads(path.read_text(encoding="utf-8")), "format_version": PROJECT_FORMAT + 1, "field_of_a_later_version": 7}
    path.write_text(json.dumps(stored), encoding="utf-8")
    return path


def test_project_json_carries_the_format_number_and_a_file_without_one_is_format_1(tmp_path):
    store = ProjectStore(tmp_path)
    path = new_projects.create_project(store, "a", "daylight") / "project.json"
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored.pop("format_version") == PROJECT_FORMAT
    path.write_text(json.dumps(stored), encoding="utf-8")
    assert store.read_project_json("a").format_version == 1


def test_a_write_stores_the_format_of_this_version(tmp_path):
    store = ProjectStore(tmp_path)
    path = new_projects.create_project(store, "a", "daylight") / "project.json"
    data = store.read_project_json("a")
    data.format_version = 0         # as read from an older file
    store.write_project_json("a", data)
    assert json.loads(path.read_text(encoding="utf-8"))["format_version"] == PROJECT_FORMAT


def test_a_project_of_a_newer_version_is_refused_and_its_file_stays_as_it_is(tmp_path):
    store = ProjectStore(tmp_path)
    path = _written_by_a_newer_version(store, "later")
    before = path.read_bytes()
    for request in (lambda: store.read_project_json("later"), lambda: project_config.write_config_from_values(store, "later", {"voxel_size": 2.0}),
                    lambda: store.rename_project("later", "other"), lambda: store.delete_project("later")):
        with pytest.raises(ProjectError, match="newer version of Urban Solar Carver") as refused:
            request()
        assert refused.value.status_code == 422
    assert path.read_bytes() == before


def test_the_list_keeps_a_project_of_a_newer_version_so_it_does_not_seem_lost(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "a", "daylight")
    _written_by_a_newer_version(store, "later")
    assert [(row.name, row.mode) for row in store.list()] == [("a", "daylight"), ("later", "")]


def test_write_project_json_replaces_the_file_and_leaves_no_temporary_file(tmp_path):
    store = ProjectStore(tmp_path)
    folder = new_projects.create_project(store, "a", "time-based")
    data = store.read_project_json("a")
    data.inputs_revision = 5
    store.write_project_json("a", data)
    assert store.read_project_json("a").inputs_revision == 5
    assert sorted(path.name for path in folder.iterdir() if path.is_file()) == ["config.yaml", "project.json"]


def test_reading_project_json_waits_for_the_project_lock(tmp_path):
    """On Windows a write cannot replace project.json while a reader has it open, so readers take the lock the writers hold."""
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "daylight")
    read_finished = threading.Event()
    with store.project_lock("p"):
        reader = threading.Thread(target=lambda: (store.read_project_json("p"), read_finished.set()))
        reader.start()
        assert not read_finished.wait(0.2)
    reader.join(10)
    assert read_finished.is_set()


def test_two_test_surface_files_join_and_removal_rebuilds(tmp_path):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    a = trimesh.creation.box(extents=[4, 4, 4]); b = trimesh.creation.box(extents=[2, 2, 2])
    surface_sets.add_criterion_test_surface(store, "p", "1", "a.ply", a.export(file_type="ply"))
    surface_sets.add_criterion_test_surface(store, "p", "1", "b.ply", b.export(file_type="ply"))
    assert [(f.name, f.triangle_count) for f in input_file_changes.input_files(store, "p", "test_surfaces")] == [("a.ply", len(a.faces)), ("b.ply", len(b.faces))]
    joined = trimesh.load(tmp_path / "p/inputs/joined/test_surfaces_1.ply", force="mesh")
    assert len(joined.faces) == len(a.faces) + len(b.faces)
    surface_sets.remove_criterion_test_surface(store, "p", "1", "a.ply")
    joined = trimesh.load(tmp_path / "p/inputs/joined/test_surfaces_1.ply", force="mesh")
    assert len(joined.faces) == len(b.faces)


def test_two_closed_max_volume_files_stay_two_closed_bodies(tmp_path):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    input_file_changes.add_input(store, "p", "max_volume", "a.ply", box_bytes([0, 0, 5]))
    reply = input_file_changes.add_input(store, "p", "max_volume", "b.obj", box_bytes([30, 0, 5], file_type="obj"))
    joined = trimesh.load(tmp_path / "p/inputs/joined/max_volume.ply", force="mesh")
    bodies = joined.split(only_watertight=False)
    assert len(bodies) == 2 and all(b.is_watertight for b in bodies)
    assert reply.joined_bounds == [[-5.0, -5.0, 0.0], [35.0, 5.0, 10.0]]


@pytest.mark.parametrize("file_name, data", [("bad.ply", b"not a mesh"), ("model.3dm", b"x")])
def test_rejected_upload_keeps_earlier_files_and_joined_file(tmp_path, file_name, data):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    input_file_changes.add_input(store, "p", "max_volume", "a.ply", box_bytes([0, 0, 5]))
    before = (tmp_path / "p/inputs/joined/max_volume.ply").read_bytes()
    with pytest.raises(ProjectError) as err:
        input_file_changes.add_input(store, "p", "max_volume", file_name, data)
    assert err.value.status_code == 422
    assert [f.name for f in input_file_changes.input_files(store, "p", "max_volume")] == ["a.ply"]
    assert (tmp_path / "p/inputs/joined/max_volume.ply").read_bytes() == before
    assert sorted(path.name for path in (tmp_path / "p/inputs/max_volume").iterdir()) == ["a.ply"]


@pytest.mark.parametrize("file_name, expected", [
    ("facade.3dm", "facade.3dm is a Rhino file, which USC cannot read. Export it as OBJ, PLY, STL or DXF, in metres, with Z up, "
     "or as GLB, in metres, with the exporter's default axes (glTF is Y-up)."),
    ("Model.3DM", "Model.3DM is a Rhino file"),
    ("block.skp", "SketchUp"),
    ("plan.dwg", "DXF"),
    ("scene.gltf", "GLB"),
    ("roads.shp", "metres"),
])
def test_an_unreadable_format_is_named_with_what_to_export(tmp_path, file_name, expected):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    with pytest.raises(ProjectError) as err:
        input_file_changes.add_input(store, "p", "max_volume", file_name, b"x")
    assert err.value.status_code == 422 and expected in str(err.value)


def test_an_unreadable_test_surface_file_is_named_with_what_to_export(tmp_path):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    with pytest.raises(ProjectError) as err:
        surface_sets.add_criterion_test_surface(store, "p", "1", "roofs.ifc", b"x")
    assert err.value.status_code == 422 and "roofs.ifc is an IFC file" in str(err.value)


def test_no_refusal_asks_for_a_z_up_glb():
    # glTF is Y-up and USC turns every GLB from Y-up: a GLB exported with Z up would load lying on its side
    for template in uploads.UNREADABLE_FORMATS.values():
        message = template.replace("{file}", "f")
        assert "GLB or DXF, in metres, with Z up" not in message and "GLB, in metres, with Z up" not in message


def test_an_unknown_extension_keeps_the_list_of_mesh_formats():
    assert mesh_extension_refusal("notes.txt") == "A mesh file must be one of .ply, .obj, .stl, .glb, .dxf."
    assert mesh_extension_refusal("site.GLB") is None


@pytest.mark.parametrize("raw, clean", [("../../evil.ply", "evil.ply"), ("C:\\x\\my model.obj", "my model.obj"), ("büro.stl", "büro.stl"),
                                        ("Οικόπεδο Α1.ply", "Οικόπεδο Α1.ply"), ("Κτι\u0301ρια.ply", "Κτίρια.ply"), ("roof (2).ply", "roof (2).ply"),
                                        ("  plot 1.ply  ", "plot 1.ply"), ("plot\u00a01.ply", "plot 1.ply"), ("plot\t1.ply", "plot1.ply"),
                                        ("a:b*?\"<>|\n🏠.ply", "ab.ply")])
def test_file_names_are_sanitized(raw, clean):
    assert sanitize_file_name(raw) == clean


@pytest.mark.parametrize("raw", ["", "   ", "..", ".hidden.ply", " .hidden.ply", "🏠 ?", "folder/"])
def test_file_names_without_a_usable_name_are_rejected(raw):
    with pytest.raises(ProjectError) as err:
        sanitize_file_name(raw)
    assert err.value.status_code == 422


@pytest.mark.parametrize("raw", [f"{device_name}{extension}" for device_name in ("CON", "nul", "Com1", "LPT9", "aux")
                                 for extension in ("", ".ply", ".tar.ply", ".")] + ["nul .ply", " nul.ply", "C:\\x\\prn.epw"])
def test_file_names_that_are_windows_device_names_are_rejected(raw):
    with pytest.raises(ProjectError) as err:
        sanitize_file_name(raw)
    assert err.value.status_code == 422 and "device name" in str(err.value)


@pytest.mark.parametrize("fine", ["console.ply", "n u l.ply", "nul 2.ply", "com10.ply", "my_nul.ply", "nul_1.obj", "a.nul.ply"])
def test_file_names_that_only_contain_a_device_name_are_kept(fine):
    assert sanitize_file_name(fine) == fine


def test_an_upload_named_like_a_windows_device_is_refused_without_writing(tmp_path):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    for role, file_name in (("max_volume", "nul.ply"), ("weather", "CON.epw")):
        with pytest.raises(ProjectError) as err:
            input_file_changes.add_input(store, "p", role, file_name, b"x")
        assert err.value.status_code == 422
    assert store.read_project_json("p").input_files == {}


def test_upload_and_removal_raise_the_inputs_revision(tmp_path):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    input_file_changes.add_input(store, "p", "max_volume", "a.ply", box_bytes([0, 0, 5]))
    assert store.read_project_json("p").inputs_revision == 2
    input_file_changes.remove_input(store, "p", "max_volume", "a.ply")
    assert store.read_project_json("p").inputs_revision == 3


def test_removing_the_last_file_removes_the_joined_file_and_an_absent_file_is_not_found(tmp_path):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    input_file_changes.add_input(store, "p", "max_volume", "a.ply", box_bytes([0, 0, 5]))
    reply = input_file_changes.remove_input(store, "p", "max_volume", "a.ply")
    assert reply.files == [] and reply.joined_bounds is None
    assert not (tmp_path / "p/inputs/joined/max_volume.ply").exists()
    with pytest.raises(ProjectError) as err:
        input_file_changes.remove_input(store, "p", "max_volume", "a.ply")
    assert err.value.status_code == 404


def test_uploading_the_same_name_again_replaces_the_file(tmp_path):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    input_file_changes.add_input(store, "p", "max_volume", "a.ply", box_bytes([0, 0, 5]))
    reply = input_file_changes.add_input(store, "p", "max_volume", "a.ply", box_bytes([50, 0, 5]))
    assert [f.name for f in reply.files] == ["a.ply"]
    assert reply.joined_bounds == [[45.0, -5.0, 0.0], [55.0, 5.0, 10.0]]
    assert input_file_changes.input_file_path(store, "p", "max_volume", "a.ply") == (tmp_path / "p/inputs/max_volume/a.ply").resolve()


def test_unknown_role_is_rejected(tmp_path):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    with pytest.raises(ProjectError) as err:
        input_file_changes.add_input(store, "p", "sky", "a.ply", box_bytes([0, 0, 5]))     # a mesh that reads, so only the role is refused
    assert err.value.status_code == 422 and "'sky' is not an input role" in str(err.value)


def test_weather_location_comes_from_the_epw_header(tmp_path):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    assert project_location.weather_location(store, "p") is None
    reply = input_file_changes.add_input(store, "p", "weather", "golden.epw", BUNDLED_EPW.read_bytes())   # examples/weather/USA_CO_Golden-NREL.724666_TMY3.epw
    assert reply.weather_location == "Denver Centennial Golden Nr, USA"
    assert (tmp_path / "p/inputs/weather.epw").is_file()
    assert project_location.weather_location(store, "p") == "Denver Centennial Golden Nr, USA"
    with pytest.raises(ProjectError) as err:
        input_file_changes.add_input(store, "p", "weather", "golden.txt", b"x")
    assert err.value.status_code == 422


def test_weather_latitude_comes_from_the_epw_location_line(tmp_path):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    assert project_location.weather_latitude(store, "p") is None
    reply = input_file_changes.add_input(store, "p", "weather", "golden.epw", BUNDLED_EPW.read_bytes())   # LOCATION,...,39.74,-105.18,...
    assert reply.weather_latitude == 39.74
    assert project_location.weather_latitude(store, "p") == 39.74


@pytest.mark.parametrize("location_line, expected_latitude", [
    (b"LOCATION,Brisbane,QLD,AUS,IWEC,945780,-27.38,153.10,10.0,5.0", -27.38),
    (b"LOCATION,Brisbane,QLD,AUS,IWEC,945780, -27.38 ,153.10,10.0,5.0", -27.38),
    (b"LOCATION,Brisbane,QLD,AUS,IWEC,945780,not a number,153.10,10.0,5.0", None),
    (b"LOCATION,Brisbane,QLD,AUS,IWEC,945780,-127.0,153.10,10.0,5.0", None),     # outside -90 to 90
    (b"LOCATION,Brisbane,QLD,AUS,IWEC,945780", None),                            # no latitude field
    (b"DESIGN CONDITIONS,1", None),
])
def test_weather_latitude_is_none_without_a_usable_latitude_field(tmp_path, location_line, expected_latitude):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    input_file_changes.add_input(store, "p", "weather", "golden.epw", BUNDLED_EPW.read_bytes())
    (tmp_path / "p/inputs/weather.epw").write_bytes(location_line + b"\n" + b"".join(_golden_epw_lines()[1:]))
    assert project_location.weather_latitude(store, "p") == expected_latitude


def _golden_epw_lines():
    return BUNDLED_EPW.read_bytes().splitlines(keepends=True)


@pytest.mark.parametrize("broken_name, broken_content", [
    ("truncated", lambda lines: b"".join(lines[:100])),                  # the header and 92 hourly rows
    ("without_header", lambda lines: b"".join(lines[8:])),               # hourly rows only
    ("header_only", lambda lines: b"".join(lines[:8])),
    ("not_a_weather_file", lambda lines: b"this is not weather data\n" * 20),
    ("empty", lambda lines: b""),
])
def test_a_weather_file_that_cannot_be_read_as_an_epw_is_refused_and_the_earlier_one_is_kept(tmp_path, broken_name, broken_content):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    input_file_changes.add_input(store, "p", "weather", "golden.epw", BUNDLED_EPW.read_bytes())
    stored_weather = tmp_path / "p/inputs/weather.epw"
    stored_bytes = stored_weather.read_bytes()
    revision_before = store.read_project_json("p").inputs_revision
    with pytest.raises(ProjectError) as err:
        input_file_changes.add_input(store, "p", "weather", f"{broken_name}.epw", broken_content(_golden_epw_lines()))
    assert err.value.status_code == 422
    assert f"{broken_name}.epw" in str(err.value) and "upload" not in str(err.value)    # the person's file name, not a temporary one
    assert stored_weather.read_bytes() == stored_bytes
    assert store.read_project_json("p").inputs_revision == revision_before
    assert project_location.weather_location(store, "p") == "Denver Centennial Golden Nr, USA"
    assert sorted(path.name for path in (tmp_path / "p/inputs").glob("*.*")) == ["weather.epw"]    # no temporary file is left


def test_a_truncated_weather_file_as_the_first_upload_leaves_the_project_without_weather(tmp_path):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    with pytest.raises(ProjectError) as err:
        input_file_changes.add_input(store, "p", "weather", "cut.epw", b"".join(_golden_epw_lines()[:100]))
    assert err.value.status_code == 422 and "cut.epw" in str(err.value)
    assert not (tmp_path / "p/inputs/weather.epw").exists()
    assert store.read_project_json("p").input_files.get("weather", {}) == {}


def test_names_differing_only_in_letter_case_are_one_file(tmp_path):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    input_file_changes.add_input(store, "p", "max_volume", "A.ply", box_bytes([0, 0, 5]))
    reply = input_file_changes.add_input(store, "p", "max_volume", "a.ply", box_bytes([30, 0, 5]))
    assert [f.name for f in reply.files] == ["A.ply"]
    assert reply.joined_bounds == [[25.0, -5.0, 0.0], [35.0, 5.0, 10.0]]
    joined = trimesh.load(tmp_path / "p/inputs/joined/max_volume.ply", force="mesh")
    assert len(joined.faces) == 12 and joined.is_watertight
    assert [path.name for path in (tmp_path / "p/inputs/max_volume").iterdir()] == ["A.ply"]
    assert input_file_changes.remove_input(store, "p", "max_volume", "A.ply").files == []


def _state_of(store, tmp_path):
    return (
        store.read_project_json("p").model_dump_json(),
        {path.name: path.read_bytes() for path in (tmp_path / "p/inputs").rglob("*") if path.is_file()},
    )


def test_failed_join_after_an_upload_leaves_files_and_project_json_as_they_were(tmp_path, monkeypatch):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    input_file_changes.add_input(store, "p", "max_volume", "a.ply", box_bytes([0, 0, 5]))
    before = _state_of(store, tmp_path)
    def failing_save_mesh(mesh, path):
        raise OSError("disk full")
    monkeypatch.setattr(joined_files, "save_mesh", failing_save_mesh)
    for file_name in ("b.ply", "a.ply"):    # a new file, then a replacement of an existing one
        with pytest.raises(ProjectError) as err:
            input_file_changes.add_input(store, "p", "max_volume", file_name, box_bytes([30, 0, 5]))
        assert err.value.status_code == 500 and "disk full" in str(err.value)
        assert _state_of(store, tmp_path) == before


def test_failed_join_after_a_removal_leaves_files_and_project_json_as_they_were(tmp_path, monkeypatch):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    input_file_changes.add_input(store, "p", "max_volume", "a.ply", box_bytes([0, 0, 5]))
    input_file_changes.add_input(store, "p", "max_volume", "b.ply", box_bytes([30, 0, 5]))
    before = _state_of(store, tmp_path)
    monkeypatch.setattr(joined_files, "save_mesh", lambda mesh, path: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(ProjectError):
        input_file_changes.remove_input(store, "p", "max_volume", "a.ply")
    assert _state_of(store, tmp_path) == before


def test_a_recorded_file_missing_on_disk_is_a_project_error_and_can_still_be_removed(tmp_path):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    input_file_changes.add_input(store, "p", "max_volume", "a.ply", box_bytes([0, 0, 5]))
    input_file_changes.add_input(store, "p", "max_volume", "b.ply", box_bytes([30, 0, 5]))
    (tmp_path / "p/inputs/max_volume/a.ply").unlink()
    with pytest.raises(ProjectError):
        input_file_changes.add_input(store, "p", "max_volume", "c.ply", box_bytes([60, 0, 5]))
    reply = input_file_changes.remove_input(store, "p", "max_volume", "a.ply")
    assert [f.name for f in reply.files] == ["b.ply"]


def test_rejection_message_names_the_uploaded_file_not_the_temporary_one(tmp_path):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    with pytest.raises(ProjectError) as err:
        surface_sets.add_criterion_test_surface(store, "p", "1", "facade_b.obj", b"v 0 0 0\n")
    assert "facade_b.obj" in str(err.value)
    assert "upload" not in str(err.value) and str(tmp_path) not in str(err.value)


def test_uploads_from_two_threads_to_one_role_are_both_recorded(tmp_path):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    barrier = threading.Barrier(2)
    failures = []
    def upload(file_name, center):
        try:
            barrier.wait()
            surface_sets.add_criterion_test_surface(store, "p", "1", file_name, box_bytes(center))
        except Exception as error:     # reported to the test thread below
            failures.append(error)
    threads = [threading.Thread(target=upload, args=(f"{letter}.ply", [index * 30, 0, 5])) for index, letter in enumerate("ab")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert failures == []
    assert [f.name for f in input_file_changes.input_files(store, "p", "test_surfaces")] == ["a.ply", "b.ply"]
    assert store.read_project_json("p").inputs_revision == 1
    joined = trimesh.load(tmp_path / "p/inputs/joined/test_surfaces_1.ply", force="mesh")
    assert len(joined.faces) == 24
    assert [path.name for path in (tmp_path / "p/inputs/joined").iterdir()] == ["test_surfaces_1.ply"]


def _block_centres_x(joined_path):
    joined = trimesh.load(joined_path, force="mesh")
    centres = joined.triangles_center
    return [round(float(centres[start:start + 12, 0].mean())) for start in range(0, len(centres), 12)]


def test_joined_file_follows_sorted_file_names_whatever_the_upload_order(tmp_path):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    joined_path = tmp_path / "p/inputs/joined/test_surfaces_1.ply"
    surface_sets.add_criterion_test_surface(store, "p", "1", "b.ply", box_bytes([100, 0, 5]))
    surface_sets.add_criterion_test_surface(store, "p", "1", "a.ply", box_bytes([0, 0, 5]))
    surface_sets.add_criterion_test_surface(store, "p", "1", "c.ply", box_bytes([200, 0, 5]))
    assert _block_centres_x(joined_path) == [0, 100, 200]
    surface_sets.remove_criterion_test_surface(store, "p", "1", "a.ply")
    assert _block_centres_x(joined_path) == [100, 200]
    surface_sets.add_criterion_test_surface(store, "p", "1", "a.ply", box_bytes([0, 0, 5]))
    assert _block_centres_x(joined_path) == [0, 100, 200]


def _sampled_panels(test_surface_paths):
    """The sample points of every panel the engine samples, over the given test surface files as the engine reads them.

    A panel is a connected component of the mesh load_mesh returns, sampled by the engine's surface sampling with the
    grid_step of 1 m; a component the sampling skips (degenerate, non-planar) gives no points and is left out.
    """
    points_by_panel = []
    with run_context(RunContext()):     # the skipped components of the example data are recorded, not warned about
        for test_surface_path in test_surface_paths:
            mesh = load_mesh(str(test_surface_path))
            for component in mesh.split(only_watertight=False, repair=False):
                points = discretize_surface_with_normals(component, 1.0)[0]
                if len(points):
                    points_by_panel.append(points)
    return points_by_panel


def _sorted_rows(points_by_panel):
    points = np.vstack(points_by_panel)
    return points[np.lexsort(points.T[::-1])]


@pytest.fixture(scope="module")
def example_project_to_read(tmp_path_factory, example_project_templates):
    """A function giving, for an example name, the example and the sampled panels of the joined test surface file of a
    project made from it.

    Each example is made into a project and sampled once per module (an example can take seconds); only tests
    that read the project without changing it use this.
    """
    store = ProjectStore(tmp_path_factory.mktemp("examples_to_read"))
    made = {}

    def example_and_joined_panels(example_name):
        if example_name not in made:
            example = example_project_templates.copy_example_project(store, example_name, example_name)
            joined_panels = _sampled_panels([store.open(example_name) / "inputs" / "joined" / "test_surfaces_1.ply"])
            made[example_name] = (example, joined_panels)
        return made[example_name]

    return example_and_joined_panels


@pytest.mark.parametrize("example_name", ["sloping_corner_plot", pytest.param("apartment_infill", marks=pytest.mark.slow),
                                          pytest.param("brownfield_regeneration", marks=pytest.mark.slow)])
def test_the_joined_test_surfaces_of_an_example_sample_as_its_uploaded_files(example_project_to_read, example_name):
    """The engine finds in the joined test surface file the panels and sample points of the uploaded files.

    The example files keep panels that share corners apart only through their per-vertex normals: load_mesh merges
    coincident vertices whose normals are equal, so a joined file without normals fuses neighbouring panels.
    """
    example, joined_panels = example_project_to_read(example_name)
    uploaded_panels = _sampled_panels(EXAMPLE_PROJECTS_FOLDER / example.name / name for name in example.test_surfaces)
    assert len(joined_panels) == len(uploaded_panels)
    joined_rows, uploaded_rows = _sorted_rows(joined_panels), _sorted_rows(uploaded_panels)
    np.testing.assert_allclose(joined_rows, uploaded_rows, atol=1e-4)


@pytest.mark.slow
def test_joining_closes_the_seams_of_roofs_with_split_vertices(tmp_path):
    """Four roofs of this model have split vertices along inner seams; the joined file closes them, which moves a few edge points."""
    model = Path(__file__).resolve().parent.parent / "examples" / "test_inputs" / "new_building"
    files = [model / name for name in ("neighbor_roofs.ply", "neighbor_windows.ply")]
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "p", "irradiance")
    for file in files:
        surface_sets.add_criterion_test_surface(store, "p", "1", file.name, file.read_bytes())
    joined_panels = _sampled_panels([tmp_path / "p" / "inputs" / "joined" / "test_surfaces_1.ply"])
    uploaded_panels = _sampled_panels(files)
    assert len(joined_panels) == len(uploaded_panels)
    joined_rows, uploaded_rows = _sorted_rows(joined_panels), _sorted_rows(uploaded_panels)
    assert len(uploaded_rows) - len(joined_rows) == 8
    assert cKDTree(uploaded_rows).query(joined_rows)[0].max() < 1.0     # the grid step


@pytest.mark.slow
def test_a_perimeter_block_carved_through_the_service_equals_the_cli_run_on_its_files(tmp_path):
    """The service's run of a project keeps the voxels the CLI keeps from the same files (142,956 of them at the default sample
    spacing, half the voxel size)."""
    from typer.testing import CliRunner
    from urbansolarcarver.carver_cli import app
    from urbansolarcarver.local_web_service.run_worker import RunWorker

    store = ProjectStore(tmp_path / "projects")
    model = Path(__file__).resolve().parent.parent / "examples" / "test_inputs" / "basic_perimeter_block"
    weather = EXAMPLE_PROJECTS_FOLDER / "weather" / EXAMPLE_WEATHER_FILE_NAME
    new_projects.create_project(store, "block", "time-based")
    input_file_changes.add_input(store, "block", "max_volume", "maxVolume.ply", (model / "maxVolume.ply").read_bytes())
    surface_sets.add_criterion_test_surface(store, "block", "1", "testSrfs.ply", (model / "testSrfs.ply").read_bytes())
    input_file_changes.add_input(store, "block", "weather", weather.name, weather.read_bytes())
    worker = RunWorker(store, "auto")
    events = wait_until_finished(worker, worker.start("block", ["thresholding"]).run_id, deadline_seconds=600)
    assert events[-1]["type"] == "run_finished", events[-1]

    cli_config = {**project_config.read_stored_config(store, "block"),
                  "max_volume_path": str(model / "maxVolume.ply"),
                  "test_surface_path": str(model / "testSrfs.ply"),
                  "epw_path": str(weather),
                  "out_dir": str(tmp_path / "cli_run")}
    cli_config_path = tmp_path / "cli_config.yaml"
    cli_config_path.write_text(yaml.safe_dump(cli_config), encoding="utf-8")
    result = CliRunner().invoke(app, ["run", "-c", str(cli_config_path), "--produce", "thresholding"], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output

    service_mask = np.load(store.open("block") / "run" / "criteria" / "1" / "thresholding" / "mask.npy")
    cli_mask = np.load(tmp_path / "cli_run" / "thresholding" / "mask.npy")
    # The kept voxels of the block with a new project's settings. After a deliberate change of those settings or of the carving,
    # rerun `usc run` (as above) and take the new count from mask.npy.
    assert int((cli_mask > 0).sum()) == 142_956
    assert np.array_equal(service_mask, cli_mask)


def test_config_yaml_round_trips_through_load_config(tmp_path):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "daylight")
    reply = project_config.write_config_from_values(store, "p", {"mode": "daylight", "voxel_size": 2.0, "performance_kept": 0.3})
    loaded = project_config.load_project_config(store, "p")
    assert loaded.voxel_size == 2.0 and loaded.performance_kept == 0.3
    assert Path(loaded.max_volume_path) == (tmp_path / "p/inputs/joined/max_volume.ply").resolve()
    assert "max_volume_path" not in reply.settings and reply.settings["mode"] == "daylight"
    assert project_config.read_settings(store, "p") == reply.settings


def test_a_stored_grid_step_is_dropped_so_the_engine_samples_at_half_the_voxel_size(tmp_path):
    """The browser no longer sets the sample spacing: one stored by an earlier version (or sent by an older page) is left
    out when the settings are read and when they are written, so the engine's half the voxel size applies."""
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "daylight")
    config_path = tmp_path / "p" / "config.yaml"
    stored = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    config_path.write_text(yaml.safe_dump({**stored, "voxel_size": 2.0, "grid_step": 1.0}), encoding="utf-8")
    assert "grid_step" not in project_config.read_settings(store, "p") and "grid_step" not in project_config.read_stored_config(store, "p")
    assert project_config.load_project_config(store, "p").grid_step is None
    reply = project_config.write_config_from_values(store, "p", {"mode": "daylight", "voxel_size": 2.0, "grid_step": 0.5})
    assert "grid_step" not in reply.settings
    assert "grid_step" not in yaml.safe_load(config_path.read_text(encoding="utf-8"))


def test_config_from_settings_builds_the_config_of_a_settings_dict(tmp_path):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "daylight")
    stored = project_config.read_stored_config(store, "p")
    config = project_config.config_from_settings(store, "p", {**stored, "voxel_size": 2.0})
    assert config.voxel_size == 2.0 and Path(config.out_dir) == (tmp_path / "p/run").resolve()
    assert project_config.load_project_config(store, "p") == project_config.config_from_settings(store, "p", stored)
    with pytest.raises(ConfigError):
        project_config.config_from_settings(store, "p", {**stored, "voxel_size": -1})


def test_browser_paths_and_device_are_ignored(tmp_path):
    store = ProjectStore(tmp_path, device="cpu"); new_projects.create_project(store, "p", "daylight")
    project_config.write_config_from_values(store, "p", {"mode": "daylight", "out_dir": "C:/elsewhere", "max_volume_path": "/etc/x", "device": "cuda"})
    loaded = project_config.load_project_config(store, "p")
    assert Path(loaded.out_dir) == (tmp_path / "p/run").resolve() and loaded.device == "cpu"


def test_config_yaml_holds_the_service_paths_relative_to_the_project_folder(tmp_path):
    store = ProjectStore(tmp_path, device="cpu")
    new_projects.create_project(store, "sunny", "time-based"); new_projects.create_project(store, "bright", "daylight")
    sunny = yaml.safe_load((tmp_path / "sunny/config.yaml").read_text(encoding="utf-8"))
    assert {key: sunny[key] for key in criteria.SERVICE_PATHS} == criteria.SERVICE_PATHS
    assert sunny["device"] == "cpu"
    bright = yaml.safe_load((tmp_path / "bright/config.yaml").read_text(encoding="utf-8"))
    assert {key: bright.get(key) for key in criteria.SERVICE_PATHS} == {**criteria.SERVICE_PATHS, "epw_path": None}


def test_simulated_weights_path_from_the_browser_is_never_stored(tmp_path):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "benefit")
    for path in ("C:/Windows/win.ini", "../other/x.json"):
        reply = project_config.write_config_from_values(store, "p", {"mode": "benefit", "simulated_weights_path": path})
        assert "simulated_weights_path" not in reply.settings
    assert yaml.safe_load((tmp_path / "p/config.yaml").read_text(encoding="utf-8")).get("simulated_weights_path") is None
    assert project_config.load_project_config(store, "p").simulated_weights_path is None


@pytest.mark.parametrize("mode", ["daylight", "time-based"])
def test_saving_and_loading_a_config_raises_no_warnings(tmp_path, mode):
    store = ProjectStore(tmp_path)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        new_projects.create_project(store, "p", mode)
        project_config.write_config_from_values(store, "p", {"mode": mode, "voxel_size": 2.0})
        project_config.load_project_config(store, "p")


def test_unknown_mode_at_create_leaves_no_project_folder(tmp_path):
    store = ProjectStore(tmp_path)
    with pytest.raises(ConfigError):
        new_projects.create_project(store, "p", "no-such-mode")
    assert not (tmp_path / "p").exists()


def test_joined_bounds_do_not_need_the_engine_loader(tmp_path, monkeypatch):
    """The bounds are read without load_mesh's fix_normals, which takes most of its time and does not move a vertex."""
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "daylight")
    input_file_changes.add_input(store, "p", "max_volume", "a.ply", box_bytes([0, 0, 5]))
    expected_bounds = joined_files.load_mesh(str(tmp_path / "p" / "inputs" / "joined" / "max_volume.ply")).bounds.tolist()

    def refuse(path):
        raise AssertionError("joined_bounds called load_mesh")
    monkeypatch.setattr(joined_files, "load_mesh", refuse)
    assert joined_bounds(store, "p") == expected_bounds == [[-5.0, -5.0, 0.0], [5.0, 5.0, 10.0]]


def test_grid_plan_and_budget_use_the_joined_max_volume(tmp_path):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "daylight")
    assert project_config.write_config_from_values(store, "p", {"mode": "daylight"}).grid_plan is None
    input_file_changes.add_input(store, "p", "max_volume", "a.ply", box_bytes([0, 0, 5]))
    reply = project_config.write_config_from_values(store, "p", {"mode": "daylight", "voxel_size": 1.0})
    assert reply.grid_plan.resolution == 12            # 10 m side + 1% margin each side, each rounded up to a voxel
    with pytest.raises(ConfigError) as err:
        project_config.write_config_from_values(store, "p", {"mode": "daylight", "voxel_size": 0.0125, "grid_step": 0.0125})
    assert err.value.errors[0].field == "voxel_size"
    assert err.value.grid_plan.total_voxels > err.value.grid_plan.budget_voxels == 500_000_000
    assert project_config.load_project_config(store, "p").voxel_size == 1.0   # the rejected value was not stored


# ---- Rename, delete, reset and the example a project came from ----

@pytest.fixture
def recycle_bin(monkeypatch):
    bin_stub = FakeRecycleBin()
    monkeypatch.setattr(send2trash, "send2trash", bin_stub)
    return bin_stub


def example_by_name(name):
    return next(example for example in read_examples() if example.name == name)


# The examples the tests below make projects from. Their titles, files and modes are read from examples.json, so an example can
# be replaced without editing these tests.
URBAN_BLOCK = example_by_name("new_urban_block")
INFILL = example_by_name("apartment_infill")


def create_example_project(store, project_name, example_name="apartment_infill"):
    example = example_by_name(example_name)
    new_projects.create_example_project(store, project_name, example, example_input_files(example))
    return example


def link_kind_of_this_platform():
    return "junction" if os.name == "nt" else "symlink"


def test_rename_moves_the_folder_and_changes_the_name_in_project_json(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "Old", "time-based")
    input_file_changes.add_input(store, "Old", "max_volume", "volume.ply", box_bytes([0, 0, 5]))
    new_folder = store.rename_project("Old", "New name")
    assert new_folder == (tmp_path / "New name").resolve() and not (tmp_path / "Old").exists()
    assert store.read_project_json("New name").name == "New name"
    assert [file.name for file in input_file_changes.input_files(store, "New name", "max_volume")] == ["volume.ply"]
    assert joined_bounds(store, "New name") is not None
    assert [row.name for row in store.list()] == ["New name"]
    assert not list(new_folder.glob("*.tmp"))


def test_rename_refuses_a_bad_new_name_with_422_and_changes_nothing(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "a", "time-based")
    for bad in ("", "..", "x/y", "con"):
        with pytest.raises(ProjectError) as err:
            store.rename_project("a", bad)
        assert err.value.status_code == 422
    assert [row.name for row in store.list()] == ["a"]


@pytest.mark.parametrize("new_name", ["b", "B", "b ", "a"])
def test_rename_to_an_existing_name_or_the_same_name_in_another_letter_case_is_409_and_moves_nothing(tmp_path, new_name):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "a", "time-based")
    new_projects.create_project(store, "b", "time-based")
    with pytest.raises(ProjectError) as err:
        store.rename_project("a", new_name)
    assert err.value.status_code == 409 and "already exists" in str(err.value) and "letter case" in str(err.value)
    assert sorted(folder.name for folder in tmp_path.iterdir()) == ["a", "b"]
    assert [store.read_project_json(name).name for name in ("a", "b")] == ["a", "b"]


def test_rename_that_changes_only_the_letter_case_is_409_with_its_own_message_and_moves_nothing(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "Perimeter block", "time-based")
    with pytest.raises(ProjectError) as err:
        store.rename_project("Perimeter block", "perimeter block")
    assert err.value.status_code == 409
    assert "already exists" not in str(err.value) and "differ only in letter case" in str(err.value)
    assert [folder.name for folder in tmp_path.iterdir()] == ["Perimeter block"]
    assert store.read_project_json("Perimeter block").name == "Perimeter block"


def test_rename_of_an_unknown_project_is_404(tmp_path):
    with pytest.raises(ProjectError) as err:
        ProjectStore(tmp_path).rename_project("nothing", "other")
    assert err.value.status_code == 404


def test_rename_that_cannot_move_the_folder_is_422_and_changes_nothing(tmp_path, monkeypatch):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "a", "time-based")

    def refuse_to_move(source, target):
        raise PermissionError("the folder is open in another program")

    monkeypatch.setattr(projects.os, "replace", refuse_to_move)
    with pytest.raises(ProjectError) as err:
        store.rename_project("a", "b")
    assert err.value.status_code == 422 and "open in another program" in str(err.value)
    assert store.read_project_json("a").name == "a"


def test_a_save_that_fails_between_the_two_files_puts_the_old_settings_back(tmp_path, monkeypatch):
    """config.yaml is written before project.json, and both hold the settings."""
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "a", "time-based")
    stored_before = {path.name: path.read_bytes() for path in (tmp_path / "a").iterdir() if path.is_file()}
    config_at_the_failure = []
    real_replace = os.replace

    def fail_for_project_json(source, target):
        if Path(target).name == "project.json":
            config_at_the_failure.append((tmp_path / "a" / "config.yaml").read_bytes())
            raise OSError("disk full")
        real_replace(source, target)

    monkeypatch.setattr(os, "replace", fail_for_project_json)
    with pytest.raises(OSError, match="disk full"):
        project_config.write_shared_settings(store, "a", {"voxel_size": 3.5})
    assert len(config_at_the_failure) == 1 and config_at_the_failure[0] != stored_before["config.yaml"]
    assert {path.name: path.read_bytes() for path in (tmp_path / "a").iterdir() if path.is_file()} == stored_before


def test_rename_whose_project_json_cannot_be_written_puts_the_folder_back(tmp_path, monkeypatch):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "a", "time-based")

    def fail_to_write(name, data):
        raise OSError("disk full")

    monkeypatch.setattr(store, "write_project_json", fail_to_write)
    with pytest.raises(OSError):
        store.rename_project("a", "b")
    assert [folder.name for folder in tmp_path.iterdir()] == ["a"]


def test_rename_waits_for_the_lock_of_the_new_name_too(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "a", "time-based")
    finished = threading.Event()
    with store.project_lock("B"):       # a request that is working on the name the project is to get
        renaming = threading.Thread(target=lambda: (store.rename_project("a", "b"), finished.set()))
        renaming.start()
        assert not finished.wait(0.3)
    renaming.join(10)
    assert finished.is_set() and (tmp_path / "b").is_dir()


def test_check_returns_the_resolved_folder_of_a_project(tmp_path):
    new_projects.create_project(ProjectStore(tmp_path), "Block", "time-based")
    assert project_removal.check_project_folder_can_be_removed(tmp_path, "Block") == (tmp_path / "Block").resolve()


@pytest.mark.parametrize("bad_name", ["", "..", "a/b", "con", "../outside"])
def test_check_applies_the_project_name_rule(tmp_path, bad_name):
    with pytest.raises(ProjectError) as err:
        project_removal.check_project_folder_can_be_removed(tmp_path, bad_name)
    assert err.value.status_code == 422


def test_check_of_a_project_that_is_not_there_is_404(tmp_path):
    with pytest.raises(ProjectError) as err:
        project_removal.check_project_folder_can_be_removed(tmp_path, "nothing")
    assert err.value.status_code == 404


def test_check_refuses_a_folder_without_project_json(tmp_path):
    (tmp_path / "plain").mkdir()
    with pytest.raises(ProjectRemovalRefused) as err:
        project_removal.check_project_folder_can_be_removed(tmp_path, "plain")
    assert err.value.status_code == 422 and "project.json" in str(err.value)


@pytest.mark.parametrize("content", ["not json", "{}"])
def test_check_refuses_a_project_json_that_does_not_read_as_a_project(tmp_path, content):
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "project.json").write_text(content, encoding="utf-8")
    with pytest.raises(ProjectRemovalRefused):
        project_removal.check_project_folder_can_be_removed(tmp_path, "p")


@pytest.mark.parametrize("kind", ["junction", "symlink"])
def test_check_refuses_a_link_inside_the_project_and_the_folder_it_leads_to_is_untouched(tmp_path, kind):
    store = ProjectStore(tmp_path / "projects")
    project_folder = new_projects.create_project(store, "p", "time-based")
    outside = tmp_path / "outside"
    (outside / "deep").mkdir(parents=True)
    (outside / "deep" / "precious.txt").write_text("keep", encoding="utf-8")
    make_link_to_folder(project_folder / "inputs" / "linked", outside, kind)
    with pytest.raises(ProjectRemovalRefused) as err:
        project_removal.check_project_folder_can_be_removed(store.projects_folder, "p")
    assert err.value.status_code == 422 and "linked" in str(err.value)
    assert (outside / "deep" / "precious.txt").read_text(encoding="utf-8") == "keep" and project_folder.is_dir()


@pytest.mark.parametrize("kind", ["junction", "symlink"])
def test_check_refuses_a_link_many_levels_down(tmp_path, kind):
    store = ProjectStore(tmp_path / "projects")
    project_folder = new_projects.create_project(store, "p", "time-based")
    (tmp_path / "outside").mkdir()
    (project_folder / "run" / "a" / "b").mkdir(parents=True)
    make_link_to_folder(project_folder / "run" / "a" / "b" / "deep link", tmp_path / "outside", kind)
    with pytest.raises(ProjectRemovalRefused):
        project_removal.check_project_folder_can_be_removed(store.projects_folder, "p")


def test_check_refuses_a_file_that_is_a_symbolic_link(tmp_path):
    store = ProjectStore(tmp_path / "projects")
    project_folder = new_projects.create_project(store, "p", "time-based")
    (tmp_path / "outside.txt").write_text("keep", encoding="utf-8")
    try:
        os.symlink(tmp_path / "outside.txt", project_folder / "run" / "result.txt")
    except OSError as error:
        pytest.skip(f"a symbolic link cannot be made here: {error}")
    with pytest.raises(ProjectRemovalRefused):
        project_removal.check_project_folder_can_be_removed(store.projects_folder, "p")


@pytest.mark.parametrize("kind", ["junction", "symlink"])
def test_check_refuses_a_project_folder_that_is_itself_a_link_out_of_the_projects_folder(tmp_path, kind):
    projects_folder = tmp_path / "projects"
    projects_folder.mkdir()
    new_projects.create_project(ProjectStore(tmp_path / "elsewhere"), "p", "time-based")
    make_link_to_folder(projects_folder / "p", tmp_path / "elsewhere" / "p", kind)
    with pytest.raises(ProjectRemovalRefused):
        project_removal.check_project_folder_can_be_removed(projects_folder, "p")
    assert (tmp_path / "elsewhere" / "p" / "project.json").is_file()


@pytest.mark.parametrize("kind", ["junction", "symlink"])
def test_check_refuses_a_project_folder_that_is_a_link_to_another_project(tmp_path, kind):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "real", "time-based")
    make_link_to_folder(tmp_path / "alias", tmp_path / "real", kind)
    with pytest.raises(ProjectRemovalRefused):
        project_removal.check_project_folder_can_be_removed(tmp_path, "alias")


def test_a_project_is_moved_to_the_recycle_bin_with_its_folder_only(tmp_path, recycle_bin):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "a", "time-based")
    new_projects.create_project(store, "b", "time-based")
    store.delete_project("a")
    assert recycle_bin.folders == [(tmp_path / "a").resolve()]
    assert [row.name for row in store.list()] == ["b"]


def test_a_project_with_a_link_inside_is_not_moved_to_the_recycle_bin(tmp_path, recycle_bin):
    store = ProjectStore(tmp_path / "projects")
    project_folder = new_projects.create_project(store, "p", "time-based")
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "precious.txt").write_text("keep", encoding="utf-8")
    make_link_to_folder(project_folder / "inputs" / "linked", tmp_path / "outside", link_kind_of_this_platform())
    with pytest.raises(ProjectRemovalRefused):
        store.delete_project("p")
    assert recycle_bin.folders == [] and (tmp_path / "outside" / "precious.txt").is_file() and project_folder.is_dir()


@pytest.mark.parametrize("error", [PermissionError("the folder is in use"), send2trash.TrashPermissionError("no permission"), OSError("no bin")])
def test_a_recycle_bin_that_fails_leaves_the_project_and_says_why(tmp_path, monkeypatch, error):
    monkeypatch.setattr(send2trash, "send2trash", FakeRecycleBin(error=error))
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "a", "time-based")
    with pytest.raises(ProjectRemovalRefused) as err:
        store.delete_project("a")
    assert err.value.status_code == 422 and "recycle bin" in str(err.value) and str(error) in str(err.value)
    assert [row.name for row in store.list()] == ["a"]


def test_reset_gives_a_fresh_copy_of_the_example_under_the_same_name(tmp_path, recycle_bin, example_project_templates):
    store = ProjectStore(tmp_path)
    example = example_project_templates.copy_example_project(store, "My copy", "apartment_infill")
    project_config.write_config_from_values(store, "My copy", {"mode": "daylight" if example.mode != "daylight" else "time-based"}, "1")
    surface_sets.remove_criterion_test_surface(store, "My copy", "1", example.test_surfaces[0])
    (tmp_path / "My copy" / "run" / "old_result.txt").write_text("old", encoding="utf-8")
    new_projects.reset_project_to_example(store, "My copy", example, example_input_files(example))
    assert recycle_bin.folders == [(tmp_path / "My copy").resolve()]
    assert [row.name for row in store.list()] == ["My copy"]
    assert project_config.read_settings(store, "My copy")["mode"] == example.mode
    assert store.criteria("My copy")[0].test_surface_files == sorted(example.test_surfaces)
    assert [file.name for file in input_file_changes.input_files(store, "My copy", "weather")] == ["weather.epw"]
    assert list((tmp_path / "My copy" / "run").iterdir()) == [] and store.read_project_json("My copy").example == "apartment_infill"


def test_reset_refuses_a_project_that_did_not_come_from_the_example(tmp_path, recycle_bin, example_project_templates):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "plain", "time-based")
    example = example_by_name("apartment_infill")
    with pytest.raises(ProjectError) as err:
        new_projects.reset_project_to_example(store, "plain", example, example_input_files(example))
    assert err.value.status_code == 422 and recycle_bin.folders == []
    example_project_templates.copy_example_project(store, "other", "new_urban_block")
    with pytest.raises(ProjectError):       # recorded as from another example
        new_projects.reset_project_to_example(store, "other", example, example_input_files(example))
    assert recycle_bin.folders == []


def test_reset_counts_a_project_without_the_example_field_as_from_the_example_when_its_name_is_the_title(tmp_path, recycle_bin, example_project_templates):
    store = ProjectStore(tmp_path)
    example = example_by_name("apartment_infill")
    example_project_templates.copy_example_project(store, example.title, "apartment_infill")
    project_json = store.read_project_json(example.title)
    project_json.example = None     # a project made before the field existed
    store.write_project_json(example.title, project_json)
    new_projects.reset_project_to_example(store, example.title, example, example_input_files(example))
    assert store.read_project_json(example.title).example == "apartment_infill" and len(recycle_bin.folders) == 1


def test_reset_checks_the_guardrails_before_it_moves_anything(tmp_path, recycle_bin, example_project_templates):
    store = ProjectStore(tmp_path / "projects")
    example = example_project_templates.copy_example_project(store, "p", "apartment_infill")
    (tmp_path / "outside").mkdir()
    make_link_to_folder(tmp_path / "projects" / "p" / "run" / "linked", tmp_path / "outside", link_kind_of_this_platform())
    with pytest.raises(ProjectRemovalRefused):
        new_projects.reset_project_to_example(store, "p", example, example_input_files(example))
    assert recycle_bin.folders == [] and [file.name for file in input_file_changes.input_files(store, "p", "context")] == example.context


def test_reset_with_a_recycle_bin_that_fails_changes_nothing(tmp_path, monkeypatch, example_project_templates):
    monkeypatch.setattr(send2trash, "send2trash", FakeRecycleBin(error=OSError("no bin")))
    store = ProjectStore(tmp_path)
    example = example_project_templates.copy_example_project(store, "p", "apartment_infill")
    (tmp_path / "p" / "run" / "result.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(ProjectRemovalRefused):
        new_projects.reset_project_to_example(store, "p", example, example_input_files(example))
    assert (tmp_path / "p" / "run" / "result.txt").is_file()


def test_reset_that_cannot_recreate_the_project_says_the_old_content_is_in_the_recycle_bin(tmp_path, recycle_bin, example_project_templates):
    store = ProjectStore(tmp_path)
    example = example_project_templates.copy_example_project(store, "p", "apartment_infill")
    with pytest.raises(ProjectError) as err:
        new_projects.reset_project_to_example(store, "p", example, [("context", "neighbors.ply", b"not a mesh")])
    assert err.value.status_code == 500 and "old content" in str(err.value) and "recycle bin" in str(err.value)
    assert len(recycle_bin.folders) == 1 and not (tmp_path / "p").exists()      # no half-made project is left


def test_an_example_project_that_fails_midway_leaves_no_folder_and_a_name_that_is_free(tmp_path):
    store = ProjectStore(tmp_path)
    example = example_by_name("apartment_infill")
    with pytest.raises(ProjectError):
        new_projects.create_example_project(store, "p", example, [("context", "neighbors.ply", b"not a mesh")])
    assert list(tmp_path.iterdir()) == []


def test_an_example_with_several_criteria_gets_them_in_order_with_their_settings_and_test_surfaces(tmp_path):
    store = ProjectStore(tmp_path)
    example = create_example_project(store, "p", "townhouse_gap_plot")
    criteria = store.criteria("p")
    assert [criterion.name for criterion in criteria] == [example.criterion_name, *(criterion.name for criterion in example.more_criteria)]
    assert all(criterion.named_by_user for criterion in criteria)
    assert [criterion.settings["mode"] for criterion in criteria] == ["daylight", "benefit", "irradiance"]
    # each names the share it keeps: at the default 70 % two of the three would cut nothing
    assert [criterion.settings["performance_kept"] for criterion in criteria] == [0.9, 0.9, 0.995]
    assert [criterion.test_surface_files for criterion in criteria] == [
        ["facades_across_the_backyards.ply", "facades_across_the_street.ply"], ["facades_across_the_backyards.ply"], ["roofs.ply"]]
    # the file two criteria protect is stored once
    assert sorted(info.name for info in input_file_changes.input_files(store, "p", "test_surfaces")) == [
        "facades_across_the_backyards.ply", "facades_across_the_street.ply", "roofs.ply"]
    # it brings no weather file: the user adds one for the place
    assert input_file_changes.input_files(store, "p", "weather") == []
    # one study like each criterion, with the envelope standing on the plot
    studies = study_changes.studies(store, "p")
    assert [study.metric for study in studies] == ["sky_component", "useful_solar_energy", "solar_energy"]
    assert [study.test_surface_files for study in studies] == [criterion.test_surface_files for criterion in criteria]
    assert all(study.settings["geometry"] == "envelope" for study in studies)
    assert (studies[1].settings["start_month"], studies[1].settings["end_day"]) == (10, 30)      # the criterion's own period
    for criterion in criteria:
        assert (tmp_path / "p" / "inputs" / "joined" / f"test_surfaces_{criterion.id}.ply").is_file()


def test_an_example_with_a_base_height_keeps_what_stands_below_it(tmp_path):
    store = ProjectStore(tmp_path)
    example = INFILL.model_copy(update={"base_height_m": 9.0})
    new_projects.create_example_project(store, "p", example, example_input_files(example))
    assert store.read_project_json("p").heights.base.value == 9.0
    config = yaml.safe_load((tmp_path / "p" / "config.yaml").read_text(encoding="utf-8"))
    kept = trimesh.load(str(tmp_path / "p" / config["kept_volume_path"]), force="mesh")
    lowest = trimesh.load(str(tmp_path / "p" / "inputs" / "joined" / "max_volume.ply"), force="mesh").bounds[0][2]
    assert kept.bounds[1][2] == pytest.approx(lowest + 9.0, abs=1e-4)


def test_the_new_urban_block_has_a_site_for_each_plot_and_the_same_rules_on_each(tmp_path):
    store = ProjectStore(tmp_path)
    example = create_example_project(store, "p", "new_urban_block")
    project = store.read_project_json("p")
    names = [f"{row} {number}" for row in ("North", "South") for number in range(1, 7)]
    assert project.max_volume_source == "sites" and [site.name for site in project.sites] == names
    # the plots fill the block and share only party walls
    plots = [Polygon(site.points) for site in example.drawn_sites]
    assert unary_union(plots).equals(box(-66, -30, 66, 30)) and sum(plot.area for plot in plots) == pytest.approx(132 * 60)
    settings = project_config.read_settings(store, "p")
    assert (settings["floor_area_ratio"], settings["site_coverage"], settings.get("height_limit")) == (2.0, 0.6, None)
    assert settings["rules_per_site"] and not settings.get("site_rules") and not settings.get("transfer_shortfall")
    assert (settings["allocation"], settings["keep_side"]) == (0.0, "interior")
    criteria = store.criteria("p")
    around, roofs, courtyard = "facades_around_the_block.ply", "roofs_around_the_block.ply", "facades_to_the_courtyard.ply"
    assert [(c.settings["mode"], c.test_surface_files, c.settings["performance_kept"]) for c in criteria] == [
        ("benefit", [around], 0.75), ("daylight", [around], 0.8), ("irradiance", [roofs], 0.997),
        ("benefit", [courtyard], 0.75), ("daylight", [courtyard], 0.75)]
    # the block's own facades look into the block: they are what clears the courtyard
    walls = trimesh.load(str(EXAMPLE_PROJECTS_FOLDER / "new_urban_block" / courtyard), force="mesh")
    assert (np.einsum("ij,ij->i", walls.face_normals[:, :2], -walls.triangles_center[:, :2]) > 0).all()
    # what the new buildings get is studied on the massing's own faces, not on those facades
    studies = study_changes.studies(store, "p")
    assert [study.test_surface_files for study in studies] == [[around], [around], [roofs], [], []]
    assert [bool(study.settings.get("sample_geometry")) for study in studies] == [False, False, False, True, True]
    assert {study.settings["geometry"] for study in studies} == {"massing"}


def test_the_brownfield_example_picks_the_new_facades_on_its_sites_and_transfers_development(tmp_path):
    store = ProjectStore(tmp_path)
    example = create_example_project(store, "p", "brownfield_regeneration")
    project = store.read_project_json("p")
    assert project.max_volume_source == "sites" and [site.name for site in project.sites] == [f"Site {number}" for number in range(1, 5)]
    settings = project_config.read_settings(store, "p")
    assert settings["rules_per_site"] and settings["transfer_shortfall"] and not settings.get("site_rules")
    assert (settings["floor_area_ratio"], settings["site_coverage"]) == (3.0, 0.6)
    criteria = store.criteria("p")
    assert [c.settings["mode"] for c in criteria] == ["daylight", "irradiance", "benefit", "view", "benefit", "daylight"]
    # the last two protect every wall of the four sites, which no file holds
    [picked] = example.picked_test_surfaces
    [walls_file] = criteria[4].test_surface_files
    assert criteria[5].test_surface_files == [walls_file] and walls_file not in example.test_surfaces
    assert len(picked.picks) == sum(len(site.points) for site in example.drawn_sites) == 17
    walls = trimesh.load(str(tmp_path / "p" / "inputs" / "test_surfaces" / walls_file), force="mesh")
    outlines = [Polygon(site.points) for site in example.drawn_sites]
    assert walls.area == pytest.approx(sum(outline.length for outline in outlines) * example.max_height_m, rel=1e-4)
    outside = walls.triangles_center + walls.face_normals * 0.1
    assert not any(outline.contains(Point(x, y)) for x, y, _ in outside for outline in outlines)       # they face away from their site
    # a feature drawn in several bands is one feature
    squares = {feature.name: {tuple(square) for square in feature.squares} for feature in project.view_features}
    assert list(squares) == ["Sea", "Mountain", "Waterfront"]
    assert [len({row for _, row in squares[name]}) for name in squares] == [1, 3, 2] and criteria[3].settings["mode"] == "view"
    # one study of the massing for each criterion, one more of the sea alone, on other test surfaces than its criterion, and one of the ground
    studies = study_changes.studies(store, "p")
    assert {study.settings["geometry"] for study in studies} == {"massing"}
    ground, sea = studies.pop(), studies.pop(4)
    assert [study.name for study in studies[:4]] == [criterion.name for criterion in criteria[:4]] and studies[3].metric == "view_features"
    # those of the new buildings are on the massing's own faces, not on the walls of the maximum volume their criteria protect
    assert [study.metric for study in studies[4:]] == ["useful_solar_energy", "sky_component"]
    for study in studies[4:]:
        assert study.settings["sample_geometry"] and study.test_surface_files == []
        assert not (tmp_path / "p" / "inputs" / "joined" / f"study_surfaces_{study.id}.ply").exists()
    assert (ground.metric, ground.settings["surfaces_from"], ground.test_surface_files) == ("sun_hours", ["ground"], [])
    assert (ground.settings["start_month"], ground.settings["start_day"], ground.settings["end_month"], ground.settings["end_day"]) == (12, 21, 12, 21)
    assert (sea.metric, sea.settings["view_feature_ids"], sea.test_surface_files) == ("view_features", [1], ["facades_around.ply"])
    joined = trimesh.load(str(tmp_path / "p" / "inputs" / "joined" / f"study_surfaces_{sea.id}.ply"), force="mesh")
    around = trimesh.load(str(tmp_path / "p" / "inputs" / "test_surfaces" / "facades_around.ply"), force="mesh")
    assert joined.area == pytest.approx(around.area)


def test_the_densification_example_keeps_the_existing_buildings_and_studies_them(tmp_path):
    store = ProjectStore(tmp_path)
    create_example_project(store, "p", "densification_scenario")
    project = store.read_project_json("p")
    # the maximum volume is a site drawn on the row's ground, which the person can reshape, not a file
    assert (project.heights.base.value, project.heights.max.value) == (5.6, 30.0)
    assert project.max_volume_source == "sites" and [site.name for site in project.sites] == ["Row of houses"]
    assert input_file_changes.input_files(store, "p", "max_volume") == []
    joined = trimesh.load(str(tmp_path / "p" / "inputs" / "joined" / "max_volume.ply"), force="mesh")
    assert joined.is_watertight and joined.bounds[:, 2] == pytest.approx([0.0, 30.0], abs=1e-6)
    criteria = store.criteria("p")
    assert [criterion.settings.get("mode") for criterion in criteria] == ["benefit", "daylight", "irradiance"]
    assert [criterion.settings["performance_kept"] for criterion in criteria] == [0.9, 0.95, 0.99]
    assert [(study.name, study.settings["geometry"]) for study in project.studies] == [
        ("Solar heating with the existing storeys", "base_volume"), ("Solar heating with the added storeys", "envelope"),
        ("Daylight with the existing storeys", "base_volume"), ("Daylight with the added storeys", "envelope"), ("Roofs with the added storeys", "envelope")]
    config = yaml.safe_load((tmp_path / "p" / "config.yaml").read_text(encoding="utf-8"))
    assert (tmp_path / "p" / config["kept_volume_path"]).is_file()


def test_the_hillside_example_has_sites_on_a_slope_and_a_bay_below_the_horizon(tmp_path):
    store = ProjectStore(tmp_path)
    create_example_project(store, "p", "hillside_above_a_bay")
    project = store.read_project_json("p")
    view, sun = store.criteria("p")
    assert (view.settings["mode"], view.settings["view_kept"], sun.settings["mode"]) == ("view", 0.66, "time-based")
    assert [sun.settings[key] for key in ("start_month", "start_day", "start_hour", "end_month", "end_day", "end_hour")] == [6, 21, 11, 6, 21, 14]
    config = yaml.safe_load((tmp_path / "p" / "config.yaml").read_text(encoding="utf-8"))
    assert config["latitude"] < 0 and config["time_zone"] == 12.0 and config["north_deg"] == 14.0
    assert (config.get("floor_area_ratio"), config["site_coverage"], config["min_plate_dimension"]) == (None, 0.7, 8.0)
    # each site starts at the level of the street in front of it, on ground that rises behind
    joined = trimesh.load(str(tmp_path / "p" / "inputs" / "joined" / "max_volume.ply"), force="mesh")
    assert sorted(set(joined.vertices[:, 2].round(3))) == [2.5, 3.0, 4.0, 32.5, 33.0, 34.0]
    ground = trimesh.load(str(tmp_path / "p" / "inputs" / "joined" / "terrain.ply"), force="mesh")
    assert (ground.face_normals[:, 2] > 0).all()
    # the bay: 130 degrees wide through north, from the horizon to 6 degrees below it
    bay, = project.view_features
    assert len(bay.squares) == 65 * 3 and {row for _, row in bay.squares} == {12, 13, 14}
    assert {column for column, _ in bay.squares} == {*range(140, 180), *range(0, 25)}
    assert (view.view_feature_ids, sun.view_feature_ids) == ([1], [])
    assert input_file_changes.input_files(store, "p", "weather") == []
    assert [(study.name, study.settings["geometry"]) for study in study_changes.studies(store, "p")] == [
        ("View of the bay, before", "none"), ("View of the bay, after", "massing"), ("Sun on 21 June, before", "none"),
        ("Sun on 21 June, after", "massing"), ("Daylight of the houses, before", "none"), ("Daylight of the houses, after", "massing")]
    assert {tuple(study.test_surface_files) for study in study_changes.studies(store, "p")} == {("facades_of_the_houses_uphill.ply",)}
    # the report's pictures look from the bay, above, at the plots and the houses behind them
    (eye_x, eye_y, eye_z), (x, y, z) = project.report_view.position, project.report_view.target
    assert eye_y - y > 2 * abs(eye_x - x) and eye_z > z


def test_an_example_with_a_drawn_park_and_a_distant_feature_stores_both_for_the_criteria_that_use_them(tmp_path):
    store = ProjectStore(tmp_path)
    example = create_example_project(store, "p", "tower_by_a_park")
    sun, view, daylight, planes = store.criteria("p")
    assert [c.settings["mode"] for c in (sun, view, daylight, planes)] == ["time-based", "view", "daylight", "tilted_plane"]
    # daylight of the facades across the four streets, then planes of 1.5 : 1 from the far sides of those streets
    assert (daylight.test_surface_files, daylight.settings["performance_kept"]) == (["facades_around_the_block.ply"], 0.8)
    assert (planes.test_surface_files, planes.settings["tilted_plane_angle_deg"]) == (["far_sides_of_the_streets.ply"], 56.31)
    # the planes start switched off: listed in the project, left out of the chain a run carves
    assert [c.bypassed for c in (sun, view, daylight, planes)] == [False, False, False, True]
    config = yaml.safe_load((tmp_path / "p" / "config.yaml").read_text(encoding="utf-8"))
    assert [c["mode"] for c in config["criteria"]] == ["time-based", "view", "daylight"]
    assert (sun.settings["carve_above"], view.settings["view_kept"]) == (False, 0.7)
    assert (config["floor_area_ratio"], config["site_coverage"], config["allocation"]) == (7.0, 0.5, 0.0)
    assert (config["ground_floor_height"], config["floor_height"], config["min_plate_dimension"]) == (7.0, 3.5, 15.0)
    assert (sun.settings["start_hour"], sun.settings["end_hour"]) == (11, 14)
    # the park is a set drawn on the ground, so Edit outline can move it; the example brings no file for it
    drawn, = example.drawn_test_surfaces
    assert (sun.test_surface_files, view.test_surface_files) == (["ground_1.ply"], ["facades_with_a_view.ply"])
    park = store.read_project_json("p").surface_sets["ground_1.ply"]
    assert park.name == drawn.name == "Park"
    assert [tuple(point) for point in park.outline.points] == [(x, y, drawn.elevation_m) for x, y in drawn.points]
    assert surface_sets.surface_set_outline(store, "p", "ground_1.ply") == park.outline
    assert (tmp_path / "p" / "inputs" / "joined" / f"test_surfaces_{sun.id}.ply").is_file()
    feature, = store.read_project_json("p").view_features
    wanted, = example.distant_features
    assert (feature.id, feature.name) == (1, wanted.name)
    # whole 2 degree squares: 25 columns of bearing by 2 rows of altitude, from the horizon up
    assert len(feature.squares) == 25 * 2
    assert {column for column, _ in feature.squares} == set(range(98, 123)) and {row for _, row in feature.squares} == {15, 16}
    assert [c.view_feature_ids for c in (sun, view, daylight, planes)] == [[], [1], [], []]
    region, = yaml.safe_load((tmp_path / "p" / "config.yaml").read_text(encoding="utf-8"))["criteria"][1]["view_regions"]
    assert region["name"] == wanted.name
    assert sorted(corner[0] for corner in region["outlines"][0]) == [196.0, 196.0, 246.0, 246.0]
    assert input_file_changes.input_files(store, "p", "weather") == []       # none of the four modes reads a weather file
    assert [study.settings["geometry"] for study in study_changes.studies(store, "p")] == ["envelope"] * 4


def test_a_project_made_from_an_example_records_the_example(tmp_path):
    store = ProjectStore(tmp_path)
    create_example_project(store, "p")
    new_projects.create_project(store, "q", "time-based")
    assert store.read_project_json("p").example == "apartment_infill" and store.read_project_json("q").example is None


def test_project_of_example_finds_a_renamed_project_by_the_recorded_example(tmp_path, example_project_templates):
    store = ProjectStore(tmp_path)
    example_project_templates.copy_example_project(store, "first", "apartment_infill")
    store.rename_project("first", "Renamed")
    assert store.project_of_example("apartment_infill", INFILL.title) == "Renamed"
    assert store.project_of_example("new_urban_block", URBAN_BLOCK.title) is None


def test_a_project_without_the_example_field_named_like_the_example_keeps_the_example_when_renamed(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, URBAN_BLOCK.title, "time-based")     # made before the field existed: no example recorded
    assert store.read_project_json(URBAN_BLOCK.title).example is None
    store.rename_project(URBAN_BLOCK.title, "My block")
    assert store.read_project_json("My block").example == "new_urban_block"
    assert store.summary("My block").example == "new_urban_block"
    titles = {example.name: example.title for example in read_examples()}
    assert store.projects_of_examples(titles)["new_urban_block"] == "My block"


def test_renaming_a_project_without_the_example_field_that_is_from_no_example_records_none(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "plain", "time-based")
    store.rename_project("plain", f"{URBAN_BLOCK.title} 2")
    assert store.read_project_json(f"{URBAN_BLOCK.title} 2").example is None


def test_project_of_example_counts_a_project_without_the_field_only_when_its_name_is_exactly_the_title(tmp_path):
    numbered_copies = ProjectStore(tmp_path / "copies")
    title = URBAN_BLOCK.title
    for name in (f"{title} 2", title.lower()):
        new_projects.create_project(numbered_copies, name, "time-based")
    assert numbered_copies.project_of_example("new_urban_block", title) is None
    exact = ProjectStore(tmp_path / "exact")
    new_projects.create_project(exact, title, "time-based")
    assert exact.project_of_example("new_urban_block", title) == title


def test_project_of_example_prefers_the_most_recently_modified_project(tmp_path, example_project_templates):
    store = ProjectStore(tmp_path)
    example_project_templates.copy_example_project(store, "older", "apartment_infill")
    example_project_templates.copy_example_project(store, "newer", "apartment_infill")
    example_project_templates.copy_example_project(store, "newest", "new_urban_block")
    for name, seconds in (("older", 1_700_000_000), ("newer", 1_800_000_000), ("newest", 1_900_000_000)):
        for file_name in ("project.json", "config.yaml"):
            os.utime(tmp_path / name / file_name, (seconds, seconds))
    assert store.project_of_example("apartment_infill", INFILL.title) == "newer"


def test_project_of_example_with_no_projects_folder_is_none(tmp_path):
    assert ProjectStore(tmp_path / "missing").project_of_example("apartment_infill", INFILL.title) is None


# ---- Fix round: locks of two projects, the rename rollback, drives without a recycle bin, one pass over the examples ----

def test_project_locks_are_taken_in_one_order_whatever_the_order_of_the_names(tmp_path):
    store = ProjectStore(tmp_path)
    taken = []

    class RecordingLock:
        def __init__(self, key):
            self.key = key

        def __enter__(self):
            taken.append(self.key)

        def __exit__(self, *exc_info):
            return False

    store.project_lock = RecordingLock
    with store.project_locks("z", "A", "a"):
        pass
    with store.project_locks("a", "Z"):
        pass
    assert taken == ["a", "z", "a", "z"]        # each project once, in the same order for both calls


def test_rename_whose_rollback_fails_tells_where_the_folder_is_and_keeps_the_first_error(tmp_path, monkeypatch):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "a", "time-based")
    real_replace = os.replace
    moves = []

    def move_once_then_fail(source, target):
        moves.append((Path(source).name, Path(target).name))
        if len(moves) == 1:
            real_replace(source, target)
        else:
            raise PermissionError("the folder is open in another program")

    def fail_to_write(name, data):
        raise OSError("disk full")

    monkeypatch.setattr(projects.os, "replace", move_once_then_fail)
    monkeypatch.setattr(store, "write_project_json", fail_to_write)
    with pytest.raises(ProjectError) as err:
        store.rename_project("a", "b")
    assert err.value.status_code == 500 and "renamed to 'b'" in str(err.value)
    assert "disk full" in str(err.value) and "open in another program" in str(err.value) and "now" in str(err.value)
    assert isinstance(err.value.__cause__, OSError) and "disk full" in str(err.value.__cause__)
    assert [folder.name for folder in tmp_path.iterdir()] == ["b"]


@pytest.mark.parametrize("drive_type, allowed", [(0, False), (1, False), (2, False), (3, True), (4, False), (5, False), (6, False)])
def test_on_windows_only_a_fixed_volume_is_allowed_and_a_refusal_comes_before_anything_moves(tmp_path, monkeypatch, drive_type, allowed):
    new_projects.create_project(ProjectStore(tmp_path), "p", "time-based")
    asked = pretend_to_be_on_windows_volume(monkeypatch, "M:\\mounted\\", drive_type)
    if allowed:
        assert project_removal.check_project_folder_can_be_removed(tmp_path, "p") == (tmp_path / "p").resolve()
    else:
        with pytest.raises(ProjectRemovalRefused) as err:
            project_removal.check_project_folder_can_be_removed(tmp_path, "p")
        assert err.value.status_code == 422 and "no recycle bin" in str(err.value) and "file manager" in str(err.value)
    assert asked["paths"] == [str((tmp_path / "p").resolve())]
    assert asked["volume_roots"] == ["M:\\mounted\\"]       # the volume root, which may be a folder, not the drive letter


def test_on_windows_a_network_path_is_refused_without_asking_the_volume(monkeypatch):
    monkeypatch.setattr(project_removal.sys, "platform", "win32")
    monkeypatch.setattr(project_removal, "_windows_volume_root", lambda path: pytest.fail("a UNC path is refused first"))
    with pytest.raises(ProjectRemovalRefused, match="no recycle bin"):
        project_removal._check_folder_has_a_recycle_bin(Path("//server/share/projects/p"))


def test_on_windows_a_volume_that_cannot_be_asked_about_is_refused(monkeypatch):
    def cannot_ask(path):
        raise OSError("the volume is not ready")

    monkeypatch.setattr(project_removal.sys, "platform", "win32")
    monkeypatch.setattr(project_removal, "_windows_volume_root", cannot_ask)
    with pytest.raises(ProjectRemovalRefused, match="no recycle bin"):
        project_removal._check_folder_has_a_recycle_bin(Path("C:/projects/p"))


def test_the_drive_type_is_not_asked_off_windows(tmp_path, monkeypatch):
    new_projects.create_project(ProjectStore(tmp_path), "p", "time-based")
    monkeypatch.setattr(project_removal.sys, "platform", "linux")
    monkeypatch.setattr(project_removal, "_windows_volume_root", lambda path: pytest.fail("only Windows has volumes to ask about"))
    assert project_removal.check_project_folder_can_be_removed(tmp_path, "p") == (tmp_path / "p").resolve()


@pytest.mark.skipif(os.name != "nt", reason="the Windows functions of the drive check")
def test_the_real_volume_of_the_test_folder_is_asked_about_and_has_a_root_and_a_type(tmp_path):
    volume_root = project_removal._windows_volume_root(str(tmp_path))
    assert str(tmp_path.resolve()).lower().startswith(volume_root.lower()) and project_removal._windows_drive_type(volume_root) in range(7)


def test_delete_and_reset_leave_a_project_on_a_removable_volume_in_place(tmp_path, monkeypatch, recycle_bin, example_project_templates):
    store = ProjectStore(tmp_path)
    example = example_project_templates.copy_example_project(store, "p", "apartment_infill")
    pretend_to_be_on_windows_volume(monkeypatch, "E:\\", 2)
    with pytest.raises(ProjectRemovalRefused):
        store.delete_project("p")
    with pytest.raises(ProjectRemovalRefused):
        new_projects.reset_project_to_example(store, "p", example, example_input_files(example))
    assert recycle_bin.folders == [] and (tmp_path / "p" / "project.json").is_file()


def test_reset_of_a_folder_whose_project_json_names_another_project_leaves_the_other_alone(tmp_path, recycle_bin, example_project_templates):
    store = ProjectStore(tmp_path)
    example = example_project_templates.copy_example_project(store, "a", "apartment_infill")
    new_projects.create_project(store, "b", "time-based")
    project_json = store.read_project_json("a")
    project_json.name = "b"     # a hand edit
    store.write_project_json("a", project_json)
    new_projects.reset_project_to_example(store, "a", example, example_input_files(example))
    assert [folder.name for folder in recycle_bin.folders] == ["a"]
    assert [row.name for row in store.list()] == ["a", "b"] and store.read_project_json("b").example is None
    assert [file.name for file in input_file_changes.input_files(store, "a", "context")] == example.context


@pytest.mark.skipif(os.name != "nt", reason="folder names ignore letter case on Windows only")
def test_reset_works_when_the_name_in_the_address_differs_from_the_stored_name_in_letter_case_only(tmp_path, recycle_bin, example_project_templates):
    store = ProjectStore(tmp_path)
    example = example_project_templates.copy_example_project(store, "Mine", "apartment_infill")
    new_projects.reset_project_to_example(store, "mine", example, example_input_files(example))
    assert [row.name for row in store.list()] == ["Mine"] and len(recycle_bin.folders) == 1


def test_a_project_summary_names_its_example_with_the_backfill_rule(tmp_path, example_project_templates):
    store = ProjectStore(tmp_path)
    example_project_templates.copy_example_project(store, "made here", "new_urban_block")
    new_projects.create_project(store, "plain", "time-based")
    title = URBAN_BLOCK.title
    new_projects.create_project(store, title, "time-based")           # no example field, named like the example's title
    new_projects.create_project(store, f"{title} 2", "time-based")    # a numbered copy stays an ordinary project
    assert {row.name: row.example for row in store.list()} == {
        title: "new_urban_block", f"{title} 2": None, "made here": "new_urban_block", "plain": None}
    assert store.summary("made here").example == "new_urban_block"


def test_the_examples_are_matched_to_the_projects_made_from_them(tmp_path, example_project_templates):
    store = ProjectStore(tmp_path)
    example_project_templates.copy_example_project(store, "a", "apartment_infill")
    example_project_templates.copy_example_project(store, "b", "new_urban_block")
    titles = {example.name: example.title for example in read_examples()}
    made = {"apartment_infill": "a", "new_urban_block": "b"}
    assert store.projects_of_examples(titles) == {name: made.get(name) for name in titles}


# ---- The optional context and terrain inputs ----

def _stored_config(store, name):
    return yaml.safe_load((store.open(name) / projects.CONFIG_FILE_NAME).read_text(encoding="utf-8"))


def _sheet_bytes(z=0.0, half=50.0) -> bytes:
    sheet = trimesh.Trimesh([(-half, -half, z), (half, -half, z), (half, half, z), (-half, half, z)], [[0, 1, 2], [0, 2, 3]])
    return sheet.export(file_type="ply")


def test_context_upload_adds_context_path_to_config(project_with_inputs):
    store, name = project_with_inputs
    assert "context_path" not in _stored_config(store, name)
    reply = input_file_changes.add_input(store, name, "context", "ctx.ply", box_bytes([30, 0, 5]))
    assert [file.name for file in reply.files] == ["ctx.ply"]
    assert _stored_config(store, name)["context_path"] == "inputs/joined/context.ply"
    assert (store.open(name) / "inputs" / "joined" / "context.ply").is_file()
    assert "terrain_path" not in _stored_config(store, name)
    input_file_changes.add_input(store, name, "terrain", "ground.ply", _sheet_bytes())
    assert _stored_config(store, name)["terrain_path"] == "inputs/joined/terrain.ply"
    config = project_config.load_project_config(store, name)
    assert Path(config.context_path) == store.open(name) / "inputs" / "joined" / "context.ply"
    assert "context_path" not in project_config.read_settings(store, name)   # a path the service owns


def test_two_context_files_join_into_one_mesh(project_with_inputs):
    store, name = project_with_inputs
    input_file_changes.add_input(store, name, "context", "a.ply", box_bytes([30, 0, 5]))
    input_file_changes.add_input(store, name, "context", "b.ply", box_bytes([-30, 0, 5]))
    joined = load_mesh(str(store.open(name) / "inputs" / "joined" / "context.ply"))
    assert len(joined.faces) == 24 and joined.is_watertight


def test_settings_saved_after_a_context_upload_keep_the_context_path(project_with_inputs):
    store, name = project_with_inputs
    input_file_changes.add_input(store, name, "context", "ctx.ply", box_bytes([30, 0, 5]))
    project_config.write_config_from_values(store, name, {**project_config.read_settings(store, name), "voxel_size": 2.0, "context_path": "elsewhere.ply"})
    stored = _stored_config(store, name)
    assert stored["context_path"] == "inputs/joined/context.ply" and stored["voxel_size"] == 2.0
    assert "terrain_path" not in stored


def test_removing_the_context_drops_the_path(project_with_inputs):
    store, name = project_with_inputs
    input_file_changes.add_input(store, name, "context", "ctx.ply", box_bytes([30, 0, 5]))
    revision = store.read_project_json(name).inputs_revision
    input_file_changes.remove_input(store, name, "context", "ctx.ply")
    assert "context_path" not in _stored_config(store, name)
    assert not (store.open(name) / "inputs" / "joined" / "context.ply").exists()
    assert store.read_project_json(name).inputs_revision == revision + 1
    assert project_config.load_project_config(store, name).context_path is None


def test_a_removed_file_is_kept_under_removed_and_a_second_one_of_that_name_is_numbered(project_with_inputs):
    store, name = project_with_inputs
    removed = store.open(name) / "inputs" / "removed" / "context"
    input_file_changes.add_input(store, name, "context", "ctx.ply", box_bytes([30, 0, 5]))
    input_file_changes.remove_input(store, name, "context", "ctx.ply")
    assert not (store.open(name) / "inputs" / "context" / "ctx.ply").exists()
    assert (removed / "ctx.ply").read_bytes() == box_bytes([30, 0, 5])
    input_file_changes.add_input(store, name, "context", "ctx.ply", box_bytes([60, 0, 5]))
    input_file_changes.remove_input(store, name, "context", "ctx.ply")
    assert sorted(path.name for path in removed.iterdir()) == ["ctx (2).ply", "ctx.ply"]
    assert (removed / "ctx (2).ply").read_bytes() == box_bytes([60, 0, 5])
    assert input_file_changes.input_files(store, name, "context") == []


def test_existing_project_without_role_folders_accepts_context(project_with_inputs):
    store, name = project_with_inputs
    for role in ("context", "terrain"):
        shutil.rmtree(store.open(name) / "inputs" / role, ignore_errors=True)
    input_file_changes.add_input(store, name, "context", "ctx.ply", box_bytes([30, 0, 5]))
    input_file_changes.add_input(store, name, "terrain", "ground.ply", _sheet_bytes())
    assert [file.name for file in input_file_changes.input_files(store, name, "context")] == ["ctx.ply"]


def test_context_upload_is_joined_without_fixing_its_normals(project_with_inputs):
    """The joined context keeps the faces as uploaded (an inside-out box stays inside out): fixing normals is slow on large
    context and nothing reads them."""
    store, name = project_with_inputs
    box = trimesh.creation.box(extents=(4, 4, 4))
    box.apply_translation((30, 0, 2))
    box.invert()
    input_file_changes.add_input(store, name, "context", "inside_out.ply", box.export(file_type="ply"))
    joined = trimesh.load(store.open(name) / "inputs" / "joined" / "context.ply", force="mesh", process=False)
    assert joined.volume < 0


def test_context_upload_leaves_a_config_with_a_yaml_error_untouched(project_with_inputs):
    """A hand-edited config.yaml that does not parse is left as it is (the next settings save replaces it, as before);
    the upload itself still succeeds."""
    store, name = project_with_inputs
    config_path = store.open(name) / projects.CONFIG_FILE_NAME
    broken = "mode: daylight\nvoxel_size: [1.0\n"
    config_path.write_text(broken, encoding="utf-8")
    reply = input_file_changes.add_input(store, name, "context", "ctx.ply", box_bytes([30, 0, 5]))
    assert [file.name for file in reply.files] == ["ctx.ply"]
    assert config_path.read_text(encoding="utf-8") == broken
    input_file_changes.remove_input(store, name, "context", "ctx.ply")
    assert config_path.read_text(encoding="utf-8") == broken


def test_only_a_project_created_without_a_mode_asks_for_one_until_it_is_chosen(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "given", "daylight")
    assert store.read_project_json("given").mode_to_choose is False
    new_projects.create_project(store, "asks", "time-based", mode_to_choose=True)
    assert store.read_project_json("asks").mode_to_choose is True
    store.mode_chosen("asks")
    assert store.read_project_json("asks").mode_to_choose is False


def test_a_new_project_starts_with_a_ten_metre_module(tmp_path):
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    assert project_config.read_settings(store, "p")["min_plate_dimension"] == 10.0


def test_a_mesh_project_keeps_its_typed_plot_area(tmp_path):
    from local_web_test_support import change_settings
    store = ProjectStore(tmp_path); new_projects.create_project(store, "p", "time-based")
    change_settings(store, "p", plot_area=500.0, floor_area_ratio=2.0)
    assert project_config.read_settings(store, "p")["plot_area"] == 500.0


def test_a_run_without_produce_does_not_build_the_massing():
    from urbansolarcarver.local_web_service.api_models import StartRunRequest
    assert StartRunRequest().produce == ["exporting"]


# ---- Projects made on the branch of the Views mode: typed regions become view features ----

def _write_typed_regions(store, name, regions_by_criterion):
    """project.json as a version of the branch left it: Views criteria whose stored settings hold typed view_regions."""
    project_json = store.read_project_json(name)
    project_json.criteria = [projects.CriterionEntry(id=str(number), name=f"Views {number}", colour="#7F77DD",
                                                     settings={"mode": "view", "view_regions": regions})
                             for number, regions in enumerate(regions_by_criterion, start=1)]
    project_json.next_criterion_id = len(regions_by_criterion) + 1
    (store.open(name) / "project.json").write_text(project_json.model_dump_json(indent=1), encoding="utf-8")


TYPED_RECTANGLE = [[135.0, 0.0], [225.0, 0.0], [225.0, 10.0], [135.0, 10.0]]


def test_typed_regions_of_a_views_criterion_become_features_it_picks(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "p", "daylight")
    _write_typed_regions(store, "p", [[{"name": "Region 1", "outline": TYPED_RECTANGLE}]])
    stored_files.refresh_changed_inputs(store, "p")      # as when the project is opened
    project_json = store.read_project_json("p")
    [feature] = project_json.view_features
    assert (feature.id, feature.name, len(feature.squares)) == (1, "Region 1", 45 * 5)
    [criterion] = project_json.criteria
    assert criterion.view_feature_ids == [1] and "view_regions" not in criterion.settings
    assert project_json.next_view_feature_id == 2
    # written: the file holds the features, a second read changes nothing, and config.yaml gives the region from the squares
    assert store.read_project_json("p") == project_json
    stored = yaml.safe_load((store.open("p") / "config.yaml").read_text(encoding="utf-8"))
    assert [region["name"] for region in stored["criteria"][0]["view_regions"]] == ["Region 1"]


def test_typed_regions_keep_colour_but_not_their_ground_and_a_taken_name_gets_a_number(tmp_path):
    store = ProjectStore(tmp_path)
    new_projects.create_project(store, "p", "daylight")
    sea = {"name": "Sea", "outline": [[190.0, -6.0], [260.0, -6.0], [260.0, 0.0], [190.0, 0.0]], "starts_at_m": 400.0,
           "level_m": 12.5, "colour": "#3d85c6"}
    hills = {"name": "Sea", "outlines": [[[10.0, 4.0], [20.0, 4.0], [20.0, 8.0], [10.0, 8.0]]]}
    _write_typed_regions(store, "p", [[sea], [hills, sea]])
    stored_files.refresh_changed_inputs(store, "p")
    project_json = store.read_project_json("p")
    assert [(f.id, f.name, f.colour) for f in project_json.view_features] == [(1, "Sea", "#3d85c6"), (2, "Sea 2", "#e07a5f")]
    assert all(set(f.model_dump()) == {"id", "name", "colour", "squares", "blocks_sun_and_sky"} for f in project_json.view_features)
    # the same region in two criteria is one feature that both pick
    assert [criterion.view_feature_ids for criterion in project_json.criteria] == [[1], [2, 1]]


def _store_in_criterion(store, name, criterion_id, setting, value):
    """Leave *setting* in a criterion as an earlier version stored it: in project.json, which holds the criterion's settings, and in the
    config.yaml generated from it."""
    project_folder = store.open(name)
    project_json = store.read_project_json(name)
    next(entry for entry in project_json.criteria if entry.id == criterion_id).settings[setting] = value
    store.write_project_json(name, project_json)
    stored = yaml.safe_load((project_folder / "config.yaml").read_text(encoding="utf-8"))
    next(entry for entry in stored["criteria"] if str(entry["id"]) == criterion_id)[setting] = value
    (project_folder / "config.yaml").write_text(yaml.safe_dump(stored), encoding="utf-8")


def test_a_project_whose_criterion_carries_carve_fraction_opens_and_refuses_its_run_with_the_message(project_with_inputs):
    store, name = project_with_inputs
    criterion_changes.add_criterion(store, name, "daylight")
    surface_sets.add_criterion_test_surface(store, name, "2", "surface_2.ply", box_bytes([2, 0, 0], extents=(6, 6, 0.1)))
    _store_in_criterion(store, name, "2", "carve_fraction", 0.7)
    files_before = [(store.open(name) / file).read_bytes() for file in ("project.json", "config.yaml")]
    # it opens: it is listed, its settings and its status are read, and the key stays in them
    assert [summary.name for summary in store.list()] == [name]
    settings = project_config.read_settings(store, name, "2")
    assert settings["mode"] == "daylight" and settings["carve_fraction"] == 0.7
    assert "carve_fraction" not in project_config.read_settings(store, name, "1")
    assert stage_status(store, name) == ALL_MISSING
    # a save of the criterion with what was read, a save of the shared settings and a run are refused on that criterion
    engine = FakeEngine()
    for attempt in (lambda: criterion_changes.update_criterion(store, name, "2", values={**settings, "carve_above": False}),
                    lambda: project_config.write_config_from_values(store, name, settings, criterion_id="2"),
                    lambda: project_config.write_shared_settings(store, name, {"voxel_size": 2.0}),
                    lambda: make_worker(store, handle_request=engine).start(name, ["thresholding"])):
        with pytest.raises(ConfigError, match="carve_fraction was removed.*performance_kept") as refused:
            attempt()
        assert getattr(refused.value, "criterion", "2") == "2" and len(refused.value.errors) == 1
        assert "performance_kept" in refused.value.errors[0].message
    assert isinstance(refused.value, CriterionConfigError)
    assert engine.requests == []
    assert [(store.open(name) / file).read_bytes() for file in ("project.json", "config.yaml")] == files_before


def test_a_project_whose_criterion_stores_a_removed_rule_opens_and_is_repaired_by_a_performance_to_keep(project_with_inputs):
    store, name = project_with_inputs
    _store_in_criterion(store, name, "1", "threshold", {"method": "headtail"})
    settings = project_config.read_settings(store, name, "1")
    assert settings["threshold"] == {"method": "headtail"} and stage_status(store, name) == ALL_MISSING
    engine = FakeEngine()
    worker = make_worker(store, handle_request=engine)
    for attempt in (lambda: criterion_changes.update_criterion(store, name, "1", values=settings), lambda: worker.start(name, ["thresholding"])):
        with pytest.raises(CriterionConfigError, match="threshold method 'headtail' was removed. Use 'performance_kept'") as refused:
            attempt()
        assert refused.value.criterion == "1" and [error.field for error in refused.value.errors] == ["threshold"]
    assert engine.requests == []
    criterion_changes.update_criterion(store, name, "1", values={**settings, "threshold": None, "performance_kept": 0.6})
    repaired = project_config.read_settings(store, name, "1")
    assert repaired.get("threshold") is None and repaired["performance_kept"] == 0.6
    wait_until_finished(worker, worker.start(name, ["thresholding"]).run_id)
    assert len(engine.requests) == 1
