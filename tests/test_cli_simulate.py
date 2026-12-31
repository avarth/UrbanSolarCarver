"""``usc simulate``: which studies it runs, what it prints and when it exits with 1, on the real engine with the ray tracing replaced."""
import json

import numpy as np
import pytest
from typer.testing import CliRunner

from local_web_test_support import add_project_with_inputs
from test_local_web_simulate import add_study, plane_bytes
from urbansolarcarver.envelope import solar_check
from urbansolarcarver.carver_cli import app
from urbansolarcarver.check_files import (COVERED_POINTS, FACES_AWAY, INSIDE_NEIGHBOR, LEFT_OUT_POINTS, POINTS_FILE, STANDING_PREFIX, STEEP_POINTS,
                                          SUMMARY_FILE, VALUES_FILE)
from urbansolarcarver.local_web_service import project_config, study_changes, surface_sets
from urbansolarcarver.local_web_service.api_models import StudyEntry
from urbansolarcarver.local_web_service.study_figures import FACES, study_figures


@pytest.fixture
def traced(monkeypatch):
    """The meshes traced: a point sees 2 with nothing on the site and 1 with a building."""
    meshes = []

    def evaluate_test_points(points, normals, directions, mesh, *, progress=None, **_keywords):
        meshes.append(mesh)
        if progress is not None:
            progress(1)
        return np.full(len(points), 2.0 if mesh is None else 1.0)
    monkeypatch.setattr(solar_check, "evaluate_test_points", evaluate_test_points)
    return meshes


@pytest.fixture
def project(tmp_path, traced):
    store, name = add_project_with_inputs(tmp_path)
    surface_sets.add_criterion_test_surface(store, name, "1", "plane.ply", plane_bytes(size=40.0))      # wider than the building: points stay in the open
    return store, store.open(name)


def simulate(folder, *arguments):
    return CliRunner().invoke(app, ["simulate", str(folder), "--device", "cpu", *arguments], env={"COLUMNS": "200"})


def test_it_runs_every_study_and_prints_the_figures_then_only_prints_them(project, traced):
    store, folder = project
    first, second = add_study(store, "p"), add_study(store, "p", metric="sky_exposure")
    result = simulate(folder)
    assert result.exit_code == 0, result.output
    assert result.output.count("Running ") == 2 and result.output.count("50.0% less than the empty site") == 2
    assert all((folder / "simulate" / study / SUMMARY_FILE).is_file() for study in (first, second))
    launches = len(traced)
    again = simulate(folder)
    assert again.exit_code == 0 and len(traced) == launches      # up to date: nothing is traced again
    assert "Running " not in again.output and again.output.count("Maximum volume:") == 2


def test_it_runs_only_the_studies_named_by_name_or_number(project):
    store, folder = project
    first, second, third = (add_study(store, "p") for _ in range(3))
    study_changes.update_study(store, "p", second, name="Sky of the plaza")
    result = simulate(folder, "--study", "Sky of the plaza", "-s", third, "--quiet")
    assert result.exit_code == 0, result.output
    assert "Running" not in result.output and "Sky of the plaza" in result.output
    assert not (folder / "simulate" / first / SUMMARY_FILE).exists()
    assert (folder / "simulate" / second / SUMMARY_FILE).is_file() and (folder / "simulate" / third / SUMMARY_FILE).is_file()
    unknown = simulate(folder, "--study", "nope")
    assert unknown.exit_code == 2 and "nope" in unknown.output


def test_a_study_that_cannot_run_is_named_with_its_reason_and_the_exit_code_is_1(project):
    store, folder = project
    ready, without_files = add_study(store, "p"), add_study(store, "p", files=())
    result = simulate(folder)
    assert result.exit_code == 1
    assert "Not run: Add study surfaces" in result.output and "50.0% less than the empty site" in result.output
    assert simulate(folder, "-s", ready).exit_code == 0
    assert simulate(folder, "-s", without_files).exit_code == 1


def test_a_study_the_engine_refuses_and_a_run_that_fails_exit_with_1(project, monkeypatch):
    store, folder = project
    add_study(store, "p")
    settings = project_config.read_settings(store, "p")
    project_config.write_config_from_values(store, "p", {**settings, "max_study_points": 1})
    refused = simulate(folder)
    assert refused.exit_code == 1 and "Not run: " in refused.output and "test points" in refused.output
    project_config.write_config_from_values(store, "p", settings)

    def fails(*_arguments, **_keywords):
        raise RuntimeError("the device was lost")
    monkeypatch.setattr(solar_check, "evaluate_test_points", fails)
    failed = simulate(folder)
    assert failed.exit_code == 1 and "the device was lost" in failed.output and "Traceback" not in failed.output


def test_a_folder_that_is_no_project_and_a_project_without_studies_say_so(project, tmp_path):
    _store, folder = project
    empty = tmp_path / "empty"
    empty.mkdir()
    no_project, no_study = simulate(empty), simulate(folder)
    assert no_project.exit_code == 1 and "There is no project named 'empty'" in no_project.output
    assert no_study.exit_code == 1 and "has no studies" in no_study.output


def write_result(folder, summary, **arrays):
    count = len(next(iter(arrays.values())))
    np.savez(folder / POINTS_FILE, points=np.zeros((count, 3)))
    np.savez(folder / VALUES_FILE, **arrays)
    (folder / SUMMARY_FILE).write_text(json.dumps({"unit": "%", "point_count": count, "columns": {name: {} for name in summary.pop("columns")}, **summary}),
                                       encoding="utf-8")


def entry(**values):
    return StudyEntry(id="1", name="s", colour="#123456", metric="sky_view", **values)


def rows_of(folder, study):
    return [(row.case, row.mean, row.lost, row.at_target) for row in study_figures(folder, study).rows]


def test_the_buildings_faces_and_the_ground_under_it_are_apart_from_the_test_surfaces(tmp_path):
    """Points 0 and 1 are on the surfaces, 2 is ground under the building, 3 is on the building."""
    write_result(tmp_path, {"columns": ["open", "max_volume", "massing"], "geometry": "massing", "geometry_point_count": 1},
                 open=np.array([10., 30, 99, 99]), max_volume=np.array([5., 5, 99, 99]), massing=np.array([10., 20, 99, 7]),
                 **{COVERED_POINTS: np.array([False, False, True, False])})
    assert rows_of(tmp_path, entry(target=20.0)) == [
        ("open", 20.0, None, 0.5), ("max_volume", 5.0, 0.75, 0.0), ("massing", 15.0, 0.25, 0.5), (FACES, 7.0, None, 0.0)]


def test_a_view_study_counts_the_surfaces_that_suit_its_viewpoint(tmp_path):
    """Points 0 and 1 are steep (1 faces away from the feature), 2 and 3 level (3 is inside a neighbor)."""
    write_result(tmp_path, {"columns": ["open", "max_volume"], "geometry": "max_volume", "view_from": "surfaces"},
                 open=np.array([40., 0, 8, 99]), max_volume=np.array([10., 0, 4, 99]),
                 **{STANDING_PREFIX + "open": np.array([60., 20, 50, 99]), STANDING_PREFIX + "max_volume": np.array([30., 10, 40, 99]),
                    LEFT_OUT_POINTS: np.array([0, FACES_AWAY, 0, INSIDE_NEIGHBOR]), STEEP_POINTS: np.array([1, 1, 0, 0])})

    def means(**settings):
        return [mean for _case, mean, _lost, _target in rows_of(tmp_path, entry(view_from="surfaces", settings=settings))]
    assert means(viewpoint="surface") == [40.0, 10.0]
    assert means(viewpoint="surface", include_unsuitable=True) == [24.0, 7.0]
    assert means(viewpoint="standing") == [50.0, 40.0]
    assert means(viewpoint="standing", include_unsuitable=True) == pytest.approx([130 / 3, 80 / 3])


def test_a_view_study_of_the_building_has_one_row_and_one_without_a_surface_to_count_has_none(tmp_path):
    write_result(tmp_path, {"columns": ["massing"], "geometry": "massing", "view_from": "building", "geometry_point_count": 2},
                 massing=np.array([10., 30]), **{LEFT_OUT_POINTS: np.array([0, 0]), STEEP_POINTS: np.array([1, 1])})
    study = entry(view_from="building", settings={"viewpoint": "surface"})
    assert rows_of(tmp_path, study) == [(FACES, 20.0, None, None)]
    assert rows_of(tmp_path, entry(view_from="building", settings={"viewpoint": "standing"})) == []
