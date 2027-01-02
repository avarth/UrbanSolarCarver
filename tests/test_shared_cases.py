"""Rules written in Python and again in TypeScript, on the same cases as the app's tests.

The cases are JSON files in ``tests/data`` with the result both sides have to give. The app reads them in
``app/src/sites/shared_site_cases.test.ts``, ``app/src/simulate/shared_figure_cases.test.ts``,
``app/src/viewer/shared_flat_piece_cases.test.ts``, ``app/src/workspace/shared_project_name_cases.test.ts`` and
``app/src/shared_period_cases.test.ts``.
"""
import json
from pathlib import Path
from typing import get_args

import numpy as np
import pytest
import trimesh

from urbansolarcarver.api_core._reporting import _period_text, _time_basis_text
from urbansolarcarver.check_files import COVERED_POINTS, LEFT_OUT_POINTS, POINTS_FILE, STANDING_PREFIX, STEEP_POINTS, SUMMARY_FILE, VALUES_FILE
from urbansolarcarver.local_web_service.api_models import HeightsJson, SiteJson, StudyEntry, SurfacePick
from urbansolarcarver.local_web_service.picked_surfaces import JOINED_MASS, flat_piece, load_picked_masses
from urbansolarcarver.local_web_service.project_names import ProjectError, new_project_name
from urbansolarcarver.local_web_service.site_input import site_reasons
from urbansolarcarver.local_web_service.study_figures import study_figures
from urbansolarcarver.geometry.sites import check_site, site_from_dict
from urbansolarcarver.settings.pydantic_schemas import UserConfig


def cases_of(file_name):
    cases = json.loads((Path(__file__).parent / "data" / file_name).read_text(encoding="utf-8"))["cases"]
    return [pytest.param(case, id=case["name"]) for case in cases]


@pytest.mark.parametrize("case", cases_of("project_name_cases.json"))
def test_a_project_name_is_stored_or_refused_as_in_the_app(case):
    if case["stored"] is None:
        with pytest.raises(ProjectError) as err:
            new_project_name(case["typed"])
        assert err.value.status_code == 422
    else:
        assert new_project_name(case["typed"]) == case["stored"]


@pytest.mark.parametrize("case", cases_of("site_check_cases.json"))
def test_a_site_is_refused_for_as_many_reasons_as_in_the_app(case):
    if "heights" in case:
        entry = SiteJson(**{key: case[key] for key in ("name", "points", "height", "base_height", "holes") if key in case})
        reasons = site_reasons(entry, HeightsJson(**case["heights"]))
    else:
        reasons = check_site(site_from_dict(case))
    assert len(reasons) == case["reasons"], reasons


@pytest.mark.parametrize("case", cases_of("study_figure_cases.json"))
def test_a_result_has_the_figures_the_app_shows(case, tmp_path):
    arrays = {name: np.array(values, dtype=np.float32) for name, values in case["values"].items()}
    arrays |= {STANDING_PREFIX + name: np.array(values, dtype=np.float32) for name, values in case.get("standing", {}).items()}
    marks = {"covered": (COVERED_POINTS, bool), "left_out": (LEFT_OUT_POINTS, np.uint8), "steep": (STEEP_POINTS, bool)}
    arrays |= {stored: np.array(case[key], dtype=kind) for key, (stored, kind) in marks.items() if key in case}
    count = len(next(iter(case["values"].values())))
    np.savez(tmp_path / POINTS_FILE, points=np.zeros((count, 3)))
    np.savez(tmp_path / VALUES_FILE, **arrays)
    (tmp_path / SUMMARY_FILE).write_text(json.dumps({
        "unit": "%", "point_count": count, "columns": {name: {} for name in case["values"]}, "geometry": case["geometry"],
        "geometry_point_count": case.get("on_geometry", 0), "view_from": case.get("view_from")}), encoding="utf-8")
    study = StudyEntry(id="1", name="s", colour="#123456", metric="sky_view", target=case.get("target"), view_from=case.get("view_from"),
                       settings=case.get("settings", {}))
    figures = {row.case: {"mean": row.mean, "lost": row.lost, "at_target": row.at_target} for row in study_figures(tmp_path, study).rows}
    assert list(figures) == list(case["figures"])
    for name, expected in case["figures"].items():
        assert figures[name] == pytest.approx(expected), name


@pytest.mark.parametrize("case", cases_of("flat_piece_cases.json"))
def test_a_click_picks_the_flat_piece_the_view_draws(case, tmp_path):
    corners = np.array(case["triangles"], dtype=float).reshape(-1, 3)
    stored = tmp_path / JOINED_MASS["context"]
    stored.parent.mkdir(parents=True)
    trimesh.Trimesh(corners, np.arange(len(corners)).reshape(-1, 3), process=False).export(stored)
    mesh = load_picked_masses(tmp_path, [SurfacePick(point=[0, 0, 0], ray=[0, 0, -1], on="context")])["context"]
    assert [flat_piece(mesh, face).tolist() for face in range(len(mesh.faces))] == case["pieces"]


@pytest.mark.parametrize("case", cases_of("analysis_period_cases.json"))
def test_the_run_report_writes_the_analysis_period_as_the_app_does(case):
    (start_month, start_day, start_hour), (end_month, end_day, end_hour) = case["start"], case["end"]
    settings = dict(start_month=start_month, start_day=start_day, start_hour=start_hour,
                    end_month=end_month, end_day=end_day, end_hour=end_hour)
    assert _period_text(settings) == case["text"]


def test_the_run_report_names_the_time_bases_as_the_app_does():
    names = json.loads((Path(__file__).parent / "data" / "analysis_period_cases.json").read_text(encoding="utf-8"))["time_bases"]
    assert {basis: _time_basis_text(basis) for basis in get_args(UserConfig.model_fields["time_basis"].annotation)} == names
