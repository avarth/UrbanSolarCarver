"""Statements of the run report, from stage folders written by hand."""
import json

import pytest

from urbansolarcarver.api_core._reporting import generate_run_report

VIEW = {"view_kept": 0.8, "view_kept_start": 0.3, "points_with_view": 169, "points_without_view_left": 4, "regions": [], "by_height": []}
PERFORMANCE = {"metric": "sky_component", "unit": "%", "empty": 30.0, "before": 10.0, "now": 23.97, "performance_before": 0.33,
               "performance": 0.799, "volume": 0.5, "volume_of_received": 0.5, "asked": 0.8, "outcome": "reached"}


def _report(tmp_path, config=None, preprocessing=None, thresholding=None, massing=None):
    """The report of a run with these contents of config_snapshot.json and of each diagnostic.json."""
    for stage, name, content in (("pre", "config_snapshot", config), ("pre", "diagnostic", preprocessing),
                                 ("thr", "diagnostic", thresholding), ("massing", "diagnostic", massing)):
        folder = tmp_path / stage / "diagnostics"
        folder.mkdir(parents=True, exist_ok=True)
        if content is not None:
            (folder / f"{name}.json").write_text(json.dumps(content), encoding="utf-8")
    return generate_run_report(tmp_path, tmp_path / "pre", tmp_path / "thr",
                               massing_dir=None if massing is None else tmp_path / "massing").read_text(encoding="utf-8")


def _view_report(tmp_path, method="view_kept", value=0.1, **view):
    return _report(tmp_path, thresholding={"threshold_method": method, "threshold_value": value, "view": {**VIEW, **view}})


def test_a_view_short_of_the_share_required_does_not_read_as_reached(tmp_path):
    curve = {"against": "view_kept", "points": [], "chosen": 0.9}
    assert "- **View required:** 90%, reached 89.96%" in _view_report(tmp_path, view_kept=0.8996, curve=curve)
    assert "- **View required:** 90%, reached 90.0%" in _view_report(tmp_path, view_kept=0.9, curve=curve)
    curve = {**curve, "chosen": 0.55}       # 100 * 0.55 is a little above 55
    assert "- **View required:** 55%, reached 54.96%" in _view_report(tmp_path, view_kept=0.5496, curve=curve)


def test_points_that_lose_a_little_of_their_view_do_not_keep_all_of_it(tmp_path):
    counted = {"from_m": 6.0, "points": 91, "view_kept": 0.9996}
    assert "they keep 99.96% of it" in _view_report(tmp_path, "view_from_height", 6.0, counted=counted)


def test_a_performance_just_below_the_one_required_says_why_it_counts(tmp_path):
    report = _report(tmp_path, thresholding={"threshold_method": "performance_kept", "performance": PERFORMANCE})
    assert ("- **Performance required:** 80% of the empty site; 79.9% is reached, and up to 0.1 percentage points less counts "
            "as reached\n") in report
    report = _report(tmp_path, thresholding={"threshold_method": "performance_kept", "performance": {**PERFORMANCE, "performance": 0.8}})
    assert "- **Performance required:** 80% of the empty site\n" in report


@pytest.mark.parametrize("value, text", [(12345.6, "12,346 kWh"), (999.94, "999.9 kWh"), (0.012345, "0.01235 kWh")])
def test_a_cutoff_is_written_without_an_exponent(tmp_path, value, text):
    from urbansolarcarver.api_core._reporting import _threshold_text
    assert _threshold_text({"threshold_method": "cutoff", "threshold_value": value}, "kWh") == text


@pytest.mark.parametrize("mode, shown", [("time-based", True), ("daylight", False)])
def test_the_lowest_sun_is_given_only_for_sun_hours(tmp_path, mode, shown):
    assert ("Ignore sun below" in _report(tmp_path, config={"mode": mode, "min_altitude": 5.0})) is shown


@pytest.mark.parametrize("unit, view, shown", [("kWh/m²", None, True), ("m²", VIEW, False)])
def test_a_view_has_no_unit_of_sky_patches(tmp_path, unit, view, shown):
    thresholding = {"threshold_method": "cutoff", "threshold_value": 1.0, "weight_unit": unit} | ({"view": view} if view else {})
    assert ("Sky patch weight unit" in _report(tmp_path, thresholding=thresholding)) is shown


def test_the_volume_removed_first_is_a_share_of_the_volume_as_given(tmp_path):
    report = _report(tmp_path, preprocessing={"context": {"volume_removed_m3": 50.0, "share_of_max_volume_removed": 0.05}})
    assert "- **Volume removed:** 50.0 m³ (5.0% of the maximum volume before this removal)" in report


def test_context_that_blocks_no_rays_is_said_of_the_scores_only(tmp_path):
    report = _report(tmp_path, preprocessing={"context": {"context_used": True, "context_blocks_rays": False}})
    assert "- **Account for context blocking:** off (the scores do not count what the context and the terrain block)" in report


REGIONS = {"regions": ["South"], "cells": 4, "cell_deg": 1.0}
TARGETS = {"targets": ["Church"], "samples": 4, "spacing": 1.0}


@pytest.mark.parametrize("looks_at, blocks, still", [
    (REGIONS, dict(context_blocks_rays=True, terrain_used=True, ground_rule_used=True),
     "; the terrain and the nearby ground in front of a region still do"),
    (REGIONS, dict(context_blocks_rays=False, terrain_used=True, ground_rule_used=True), "; the nearby ground in front of a region still does"),
    (REGIONS, dict(context_blocks_rays=True, terrain_used=False, ground_rule_used=False), ""),
    (TARGETS, dict(context_blocks_rays=True, terrain_used=True), "; the terrain and the targets themselves still do"),
    (TARGETS, dict(context_blocks_rays=True, terrain_used=False), "; the targets themselves still do"),
])
def test_hidden_views_name_only_what_still_blocks(tmp_path, looks_at, blocks, still):
    report = _report(tmp_path, preprocessing={"view": {**looks_at, "protect_hidden_views": True, **blocks}})
    assert f"- **Protect hidden views:** on. Existing buildings do not block sight lines{still}\n" in report


def test_a_footprint_from_the_voxels_does_not_say_the_outline_was_unreadable(tmp_path):
    assert "- **Footprint:** from the voxels (the mesh outline could not be used)" in _report(tmp_path, massing={"footprint_source": "voxels"})
