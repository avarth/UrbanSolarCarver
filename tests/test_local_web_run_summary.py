"""Run summary, sky dome and sun path of the local web service."""
import json
import math
import shutil
import struct
import warnings

import numpy as np
import pytest

from _epw import BUNDLED_EPW
from local_web_test_support import (
    change_settings, thresholding_diagnostic, write_diagnostic, write_fake_chain_run, write_fake_finished_run, write_fake_finished_run_with_envelope,
    write_fake_run,
)
from urbansolarcarver.local_web_service.api_models import ViewFeatureJson, ViewFeaturesBody
from urbansolarcarver.local_web_service.view_features import pick_view_features, save_view_features
from urbansolarcarver.load_config import build_config_from_mode_starting_values
from urbansolarcarver.local_web_service.project_names import ProjectError
from urbansolarcarver.local_web_service.run_summary import (
    build_skipped_surfaces, build_run_summary, build_sky_dome, build_view_squares, sun_marker_hours, sun_path_for_config,
)
from urbansolarcarver.local_web_service.score_points import build_score_points

VOXEL_SIZE = 2.0        # of the fake runs


def score_points_header(blob):
    return json.loads(blob[4:4 + struct.unpack("<I", blob[:4])[0]])


def write_chain_of_two_with_results(store, name):
    """Criterion "1" (100 voxels to decide about, 60 kept) and a new criterion "2" (those 60, 30 kept) after a fake run; the run folder."""
    store.add_criterion(name, "daylight")
    run = write_fake_run(store.open(name))
    write_diagnostic(run / "criteria" / "1" / "thresholding", thresholding_diagnostic(voxels_at_start=100, voxels_kept=60))
    write_fake_run(store.open(name), criterion_id="2", after_criterion_id="1")
    write_diagnostic(run / "criteria" / "2" / "thresholding", thresholding_diagnostic(voxels_at_start=60, voxels_kept=30))
    return run


def test_summary_reads_carving_and_massing_numbers(project_with_inputs):
    store, name = project_with_inputs
    write_fake_finished_run(store.open(name))
    summary = build_run_summary(store, name)
    assert summary.carving.retention_pct == 61.0
    assert (summary.carving.threshold_value, summary.carving.voxels_occupied, summary.carving.voxels_kept,
            summary.carving.voxels_removed) == (3.5, 100, 61, 39)
    assert (summary.carving.carve_above_extra_voxels_removed, summary.carving.slope_limit_extra_voxels_removed) == (4, 2)
    assert summary.massing.floor_area_m2_per_storey == [120.0, 80.0] and summary.massing.total_floor_area_m2 == 200.0
    assert summary.massing.storeys_built == 2 and "envelope_volume_m3" not in summary.massing.model_dump()


def test_summary_reads_a_diagnostic_written_before_voxels_at_start(project_with_inputs):
    """A run from an older version (a copied or long-kept project) has voxels_occupied only: the summary uses it, not a 500."""
    store, name = project_with_inputs
    run = write_fake_run(store.open(name))
    diagnostic = thresholding_diagnostic(voxels_at_start=100, voxels_kept=60)
    del diagnostic["voxels_at_start"]
    write_diagnostic(run / "criteria" / "1" / "thresholding", diagnostic)
    [criterion] = build_run_summary(store, name).criteria
    assert criterion.voxels_at_start == 100


def test_summary_parts_are_none_without_their_stage(project_with_inputs):
    store, name = project_with_inputs
    summary = build_run_summary(store, name)
    assert summary.carving is None and summary.envelope is None and summary.massing is None and summary.chain is None
    [criterion] = summary.criteria      # the criterion is listed so the app can say it has not run yet
    assert criterion.id == "1" and criterion.carving is None and criterion.voxels_at_start is None and criterion.volume_kept_m3 is None


def test_the_summary_lists_each_criterion_and_the_chain(project_with_inputs):
    store, name = project_with_inputs
    write_chain_of_two_with_results(store, name)
    summary = build_run_summary(store, name)
    first, second = summary.criteria
    entries = store.criteria(name)
    assert [(c.id, c.name, c.colour, c.mode) for c in (first, second)] == [(e.id, e.name, e.colour, "daylight") for e in entries]
    assert (first.voxels_at_start, first.carving.voxels_kept, first.volume_kept_m3) == (100, 60, 60 * VOXEL_SIZE ** 3)
    assert (second.voxels_at_start, second.carving.voxels_kept, second.volume_kept_m3) == (60, 30, 30 * VOXEL_SIZE ** 3)
    assert summary.carving == second.carving        # the carving screen's numbers are those of the last criterion
    assert summary.chain.volume_after_each_m3 == [480.0, 240.0]
    assert summary.chain.share_of_max_volume_kept == pytest.approx(240.0 / (100 * VOXEL_SIZE ** 3))
    assert summary.chain.max_volume_m3 == pytest.approx(100 * VOXEL_SIZE ** 3)


def test_the_summary_gives_the_volume_each_criterion_removed(project_with_inputs):
    store, name = project_with_inputs
    run = write_chain_of_two_with_results(store, name)
    first, second = build_run_summary(store, name).criteria
    assert first.volume_removed_m3 == (100 - 60) * VOXEL_SIZE ** 3 == 320.0
    assert second.volume_removed_m3 == (60 - 30) * VOXEL_SIZE ** 3 == 240.0
    # unknown without the size of a voxel (no preprocessing manifest) and without thresholding output
    shutil.rmtree(run / "criteria" / "1" / "preprocessing")
    shutil.rmtree(run / "criteria" / "2" / "thresholding")
    first, second = build_run_summary(store, name).criteria
    assert first.volume_removed_m3 is None and first.volume_kept_m3 is None
    assert second.volume_removed_m3 is None and second.voxels_at_start is None


PERFORMANCE_BLOCK = {
    "metric": "daylight", "unit": "%", "empty": 38.2, "before": 11.9, "now": 27.05, "performance": 0.708, "performance_before": 0.311,
    "asked": 0.7, "outcome": "reached", "volume": 0.47, "volume_of_received": 0.61, "slope_limit_volume": 0.021, "points": 144,
    "curve": {"chosen_cutoff": 3.5, "includes_slope_limit": True, "points": [
        {"cutoff": 0.0, "performance": 0.96, "volume": 0.12},
        {"cutoff": 3.5, "performance": 0.708, "volume": 0.47},
        {"cutoff": 9.0, "performance": 0.311, "volume": 0.77}]}}


def summary_with_performance(project, block):
    """The carving summary of criterion "1" after a fake run whose thresholding diagnostic has *block* as its performance block."""
    store, name = project
    run = write_fake_run(store.open(name))
    write_diagnostic(run / "criteria" / "1" / "thresholding", thresholding_diagnostic(performance=block))
    return build_run_summary(store, name).carving


def test_the_run_summary_carries_the_performance_block(project_with_inputs):
    performance = summary_with_performance(project_with_inputs, {**PERFORMANCE_BLOCK, "readings": 2}).performance
    assert performance.performance == 0.708 and len(performance.curve.points) == 3
    assert performance.model_dump() == PERFORMANCE_BLOCK        # every field of the engine's block but the readings, unchanged


def test_the_run_summary_carries_the_share_asked_and_the_slope_limits_part(project_with_inputs):
    carving = summary_with_performance(project_with_inputs, {**PERFORMANCE_BLOCK, "asked": 0.8})
    assert (carving.performance.asked, carving.performance.outcome) == (0.8, "reached")
    assert carving.performance.slope_limit_volume == pytest.approx(0.021)


def test_a_performance_block_from_before_the_share_asked_is_read(project_with_inputs):
    added = ("asked", "outcome", "slope_limit_volume")
    block = {name: value for name, value in PERFORMANCE_BLOCK.items() if name not in added}
    curve = PERFORMANCE_BLOCK["curve"]
    block["curve"] = {**curve, "points": [{**point, "carve_amount": 0.5} for point in curve["points"]]}     # as such a run wrote it
    performance = summary_with_performance(project_with_inputs, block).performance
    assert performance.performance == 0.708 and performance.curve.model_dump() == curve
    assert [getattr(performance, name) for name in added] == [None, None, None]


def test_a_diagnostic_without_the_performance_block_gives_none(project_with_inputs):
    carving = summary_with_performance(project_with_inputs, None)
    assert carving.performance is None and carving.voxels_kept == 61


@pytest.mark.parametrize("block", [
    {"performance": 0.708},                                                     # partial
    {**PERFORMANCE_BLOCK, "curve": {"points": [{"cutoff": 3.5}]}},              # a point without its figures
    "not a block",
])
def test_a_performance_block_that_does_not_validate_gives_none(project_with_inputs, block):
    carving = summary_with_performance(project_with_inputs, block)
    assert carving.performance is None and carving.voxels_kept == 61


@pytest.mark.parametrize("settings, performance_measure_path, missing", [
    ({"mode": "daylight"}, None, True),
    ({"mode": "daylight"}, "performance_measure.npz", False),
    ({"mode": "tilted_plane"}, None, False),                                    # a mode that keeps no measure
    ({"mode": "daylight", "threshold": 0.5, "performance_readout": False}, None, False),
])
def test_the_summary_says_when_the_analysis_lacks_its_performance_measure(project_with_inputs, settings, performance_measure_path, missing):
    """The carving has no performance block in any of these; only an analysis run again would give one in the first."""
    store, name = project_with_inputs
    change_settings(store, name, **settings)
    run = write_fake_run(store.open(name), performance_measure_path=performance_measure_path)
    write_diagnostic(run / "criteria" / "1" / "thresholding", thresholding_diagnostic())
    carving = build_run_summary(store, name).carving
    assert carving.performance is None and carving.performance_measure_missing is missing


def test_settings_that_do_not_validate_do_not_ask_for_the_performance_measure(project_with_inputs):
    """A hand-edited config.yaml: the summary still opens, and the stage status says the results are out of date."""
    store, name = project_with_inputs
    run = write_fake_run(store.open(name))
    write_diagnostic(run / "criteria" / "1" / "thresholding", thresholding_diagnostic())
    (store.open(name) / "config.yaml").write_text("mode: [not valid", encoding="utf-8")
    assert build_run_summary(store, name).carving.performance_measure_missing is False


def view_figures(kept, kept_start, with_view, without_left):
    return {"view_kept": kept, "view_kept_start": kept_start, "points_with_view": with_view, "points_without_view_left": without_left}


def write_view_diagnostics(run, with_cells=True):
    """The view blocks the engine writes for criterion 1: thresholding's (two regions, two height bands) and preprocessing's."""
    thresholding = thresholding_diagnostic()
    thresholding["view"] = {
        **view_figures(0.6, 0.9, 40, 5),
        "regions": [{"name": "Park", **view_figures(0.7, 0.95, 30, 1)}, {"name": "Sea", **view_figures(None, None, 0, 0)}],
        "by_height": [{"from_m": 0.0, "to_m": 6.0, **view_figures(0.5, 0.8, 20, 4)},
                      {"from_m": 6.0, "to_m": 12.0, **view_figures(0.7, 0.95, 20, 1)}],
        "counted": None, "curve": None}
    write_diagnostic(run / "criteria" / "1" / "thresholding", thresholding)
    if with_cells:
        write_diagnostic(run / "criteria" / "1" / "preprocessing", {
            "view": {"regions": ["Park", "Sea"], "cells": 1200, "cell_deg": 2.0, "cell_deg_wanted": 1.0,
                     "levels": [None, 12.5], "protect_hidden_views": True, "points_top_m": 24.0, "points_lowest_z": 43.2}})


def test_the_regions_of_a_view_result_are_named_by_the_current_names_of_the_features_the_run_wrote(project_with_inputs):
    """The run wrote the features 1 and 2 as Park and Sea; after a rename of 1 the summary says its new name, and after 2 is
    deleted it keeps the run's own name."""
    store, name = project_with_inputs
    park = ViewFeatureJson(id=1, name="Park", colour="#81b29a", squares=[(20, 16)])
    sea = ViewFeatureJson(id=2, name="Sea", colour="#3366aa", squares=[(100, 12)])
    save_view_features(store, name, ViewFeaturesBody(features=[park, sea]))
    store.update_criterion(name, "1", values={"mode": "view"})
    pick_view_features(store, name, "1", [1, 2])
    write_fake_chain_run(store, name, ["1"])
    write_view_diagnostics(store.open(name) / "run")
    save_view_features(store, name, ViewFeaturesBody(features=[park.model_copy(update={"name": "Garden"})]))
    [criterion] = build_run_summary(store, name).criteria
    assert [region.name for region in criterion.carving.view.regions] == ["Garden", "Sea"]
    assert criterion.view_cells.regions == ["Garden", "Sea"]


def test_the_summary_of_a_view_criterion_carries_the_view_kept(project_with_inputs):
    store, name = project_with_inputs
    write_view_diagnostics(write_fake_run(store.open(name)))
    [criterion] = build_run_summary(store, name).criteria
    view = criterion.carving.view
    assert (view.view_kept, view.view_kept_start, view.points_with_view, view.points_without_view_left) == (0.6, 0.9, 40, 5)
    assert [(r.name, r.view_kept, r.points_with_view) for r in view.regions] == [("Park", 0.7, 30), ("Sea", None, 0)]
    assert [(b.from_m, b.to_m, b.view_kept, b.points_without_view_left) for b in view.by_height] == [(0.0, 6.0, 0.5, 4), (6.0, 12.0, 0.7, 1)]
    assert view.counted is None and view.curve is None
    cells = criterion.view_cells
    assert (cells.regions, cells.cells, cells.cell_deg, cells.cell_deg_wanted) == (["Park", "Sea"], 1200, 2.0, 1.0)
    assert cells.protect_hidden_views is True and cells.points_top_m == 24.0
    assert "levels" not in cells.model_dump()           # the engine still writes the levels; the app shows none
    assert cells.points_lowest_z == 43.2


def curve_block(against, chosen):
    return {"against": against, "chosen": chosen, "before_slope_limit": False,
            "points": [{"value": 0.0, "view_kept": 0.4, "volume_kept": 0.9}, {"value": 6.0, "view_kept": 0.8, "volume_kept": 0.7}]}


def test_the_summary_carries_the_curve_of_each_rule_and_the_counted_points_of_the_height_rule(project_with_inputs):
    store, name = project_with_inputs
    run = write_fake_run(store.open(name))
    write_view_diagnostics(run)
    path = run / "criteria" / "1" / "thresholding" / "diagnostics" / "diagnostic.json"
    diagnostic = json.loads(path.read_text(encoding="utf-8"))
    diagnostic["view"]["curve"] = curve_block("height_m", 6.0)
    diagnostic["view"]["counted"] = {"from_m": 6.0, "points": 91, "view_kept": 1.0}
    path.write_text(json.dumps(diagnostic), encoding="utf-8")
    view = build_run_summary(store, name).criteria[0].carving.view
    assert view.curve.against == "height_m" and view.curve.chosen == 6.0 and view.curve.before_slope_limit is False
    assert [(p.value, p.view_kept, p.volume_kept) for p in view.curve.points] == [(0.0, 0.4, 0.9), (6.0, 0.8, 0.7)]
    assert (view.counted.from_m, view.counted.points, view.counted.view_kept) == (6.0, 91, 1.0)
    diagnostic["view"]["curve"] = curve_block("view_kept", 0.75)
    diagnostic["view"]["counted"] = None
    path.write_text(json.dumps(diagnostic), encoding="utf-8")
    view = build_run_summary(store, name).criteria[0].carving.view
    assert view.curve.against == "view_kept" and view.curve.chosen == 0.75 and view.counted is None


def test_a_view_diagnostic_from_before_the_curve_still_loads(project_with_inputs):
    store, name = project_with_inputs
    run = write_fake_run(store.open(name))
    write_view_diagnostics(run, with_cells=False)
    path = run / "criteria" / "1" / "thresholding" / "diagnostics" / "diagnostic.json"
    diagnostic = json.loads(path.read_text(encoding="utf-8"))
    for key in ("curve", "counted"):
        diagnostic["view"].pop(key, None)
    path.write_text(json.dumps(diagnostic), encoding="utf-8")
    criterion = build_run_summary(store, name).criteria[0]
    assert criterion.carving.view.curve is None and criterion.carving.view.counted is None
    assert criterion.view_cells is None


def test_a_criterion_of_another_mode_has_no_view_figures(project_with_inputs):
    store, name = project_with_inputs
    write_chain_of_two_with_results(store, name)
    for criterion in build_run_summary(store, name).criteria:
        assert criterion.carving.view is None and criterion.view_cells is None


def test_a_view_block_without_the_preprocessing_diagnostic_still_gives_the_view_kept(project_with_inputs):
    store, name = project_with_inputs
    write_view_diagnostics(write_fake_run(store.open(name)), with_cells=False)
    [criterion] = build_run_summary(store, name).criteria
    assert criterion.carving.view is not None and criterion.view_cells is None


def test_cells_made_no_larger_have_no_wanted_size(project_with_inputs):
    store, name = project_with_inputs
    run = write_fake_run(store.open(name))
    write_diagnostic(run / "criteria" / "1" / "preprocessing", {
        "view": {"regions": ["Park"], "cells": 10, "cell_deg": 1.0, "levels": [3.0], "protect_hidden_views": False}})
    [criterion] = build_run_summary(store, name).criteria
    assert criterion.view_cells.cell_deg_wanted is None


def test_cells_of_an_older_run_have_no_lowest_test_point(project_with_inputs):
    """A preprocessing diagnostic written before the elevation of the lowest test point was reported still loads."""
    store, name = project_with_inputs
    run = write_fake_run(store.open(name))
    write_diagnostic(run / "criteria" / "1" / "preprocessing", {
        "view": {"regions": ["Park"], "cells": 10, "cell_deg": 1.0, "levels": [3.0], "protect_hidden_views": False, "points_top_m": 9.0}})
    [criterion] = build_run_summary(store, name).criteria
    assert criterion.view_cells.points_top_m == 9.0 and criterion.view_cells.points_lowest_z is None


def test_a_partial_or_unreadable_view_block_gives_none_not_an_error(project_with_inputs):
    store, name = project_with_inputs
    run = write_fake_run(store.open(name))
    thresholding = thresholding_diagnostic()
    thresholding["view"] = {"view_kept": 0.5}       # no regions, no bands
    write_diagnostic(run / "criteria" / "1" / "thresholding", thresholding)
    (run / "criteria" / "1" / "preprocessing" / "diagnostics").mkdir(parents=True)
    (run / "criteria" / "1" / "preprocessing" / "diagnostics" / "diagnostic.json").write_text("{not json", encoding="utf-8")
    [criterion] = build_run_summary(store, name).criteria
    assert criterion.carving.threshold_value == 3.5 and criterion.carving.view is None and criterion.view_cells is None


def test_a_bypassed_criterion_is_left_out_of_the_summary(project_with_inputs):
    store, name = project_with_inputs
    write_chain_of_two_with_results(store, name)
    store.update_criterion(name, "2", bypassed=True)
    summary = build_run_summary(store, name)
    assert [criterion.id for criterion in summary.criteria] == ["1"]
    assert summary.carving.voxels_kept == 60 and summary.chain.volume_after_each_m3 == [480.0]


def test_with_every_criterion_bypassed_the_summary_has_no_criteria(project_with_inputs):
    store, name = project_with_inputs
    write_chain_of_two_with_results(store, name)
    store.update_criterion(name, "1", bypassed=True)
    store.update_criterion(name, "2", bypassed=True)
    summary = build_run_summary(store, name)
    assert summary.criteria == [] and summary.carving is None and summary.chain is None


def test_the_share_of_the_max_volume_is_none_when_it_has_no_filled_voxel(project_with_inputs):
    store, name = project_with_inputs
    run = write_fake_run(store.open(name))
    write_diagnostic(run / "criteria" / "1" / "thresholding", {
        **thresholding_diagnostic(voxels_at_start=100, voxels_kept=0), "voxels_at_start": 0, "voxels_occupied": 0,
        "voxels_removed": 0, "retention_pct": 0.0})
    chain = build_run_summary(store, name).chain
    assert chain.volume_after_each_m3 == [0.0] and chain.share_of_max_volume_kept is None


def test_a_criterion_without_results_is_listed_and_the_chain_waits_for_it(project_with_inputs):
    store, name = project_with_inputs
    run = write_chain_of_two_with_results(store, name)
    shutil.rmtree(run / "criteria" / "2")
    summary = build_run_summary(store, name)
    first, second = summary.criteria
    assert first.carving.voxels_kept == 60
    assert second.carving is None and second.voxels_at_start is None and second.volume_kept_m3 is None
    assert summary.carving is None and summary.chain is None        # the last criterion has no results


def test_after_deleting_the_last_criterion_results_fall_back_without_error(project_with_inputs):
    store, name = project_with_inputs
    write_chain_of_two_with_results(store, name)
    store.delete_criterion(name, "2")
    summary = build_run_summary(store, name)
    assert [criterion.id for criterion in summary.criteria] == ["1"]
    assert summary.carving.voxels_kept == 60 and summary.chain.volume_after_each_m3 == [480.0]
    assert score_points_header(build_score_points(store, name))["has_mask"] is True     # the new last criterion's
    # a criterion added since has no results: the summary says what it can, the score layer is not available
    store.add_criterion(name, "daylight")
    summary = build_run_summary(store, name)
    assert [criterion.id for criterion in summary.criteria] == ["1", "3"]
    assert summary.criteria[0].carving is not None and summary.criteria[1].carving is None
    assert summary.carving is None and summary.chain is None
    for build in (build_score_points, build_sky_dome):
        with pytest.raises(ProjectError) as error:
            build(store, name)
        assert error.value.status_code == 404


def test_summary_envelope_volume_is_the_voxels_the_envelope_was_meshed_from(project_with_inputs):
    """R2 5: the envelope part shows its own volume, so it needs only exporting: 50 voxels left after the cleanup, 2 m each side."""
    store, name = project_with_inputs
    run = write_fake_finished_run_with_envelope(store.open(name))
    assert build_run_summary(store, name).envelope.envelope_volume_m3 == 400.0
    (run / "criteria" / "1" / "preprocessing" / "manifest.json").unlink()      # the voxel size the envelope was built with is not known
    assert build_run_summary(store, name).envelope.envelope_volume_m3 is None


def test_summary_envelope_volume_needs_the_exporting_diagnostic(project_with_inputs):
    store, name = project_with_inputs
    run = write_fake_finished_run_with_envelope(store.open(name))
    (run / "exporting" / "diagnostics" / "diagnostic.json").unlink()
    assert build_run_summary(store, name).envelope.envelope_volume_m3 is None


def test_summary_envelope_names_the_mesh_file_its_manifest_names(project_with_inputs):
    """The file on disk decides which envelope is offered and drawn, not the format chosen since (a change while Carving is locked
    is stored without rebuilding it)."""
    store, name = project_with_inputs
    run = write_fake_finished_run_with_envelope(store.open(name))
    assert build_run_summary(store, name).envelope.mesh_file == "export.ply"
    manifest_path = run / "exporting" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_path.write_text(json.dumps({**manifest, "mesh_path": str(run / "exporting" / "export.glb")}), encoding="utf-8")
    assert build_run_summary(store, name).envelope.mesh_file == "export.glb"        # an absolute path: the file's name in the folder
    manifest_path.unlink()
    assert build_run_summary(store, name).envelope is None    # no manifest, no envelope


def test_summary_envelope_without_massing_and_massing_without_envelope(project_with_inputs):
    store, name = project_with_inputs
    write_fake_finished_run(store.open(name))
    assert build_run_summary(store, name).envelope is None and build_run_summary(store, name).massing is not None
    store.create("with_envelope", "daylight")
    run = write_fake_finished_run_with_envelope(store.open("with_envelope"))
    shutil.rmtree(run / "massing")
    summary = build_run_summary(store, "with_envelope")
    assert summary.envelope is not None and summary.massing is None


def test_summary_massing_needs_its_files_and_its_manifest(project_with_inputs):
    store, name = project_with_inputs
    run = write_fake_finished_run(store.open(name))
    (run / "massing" / "plates.json").unlink()
    summary = build_run_summary(store, name)
    assert summary.massing is None and summary.carving is not None
    store.create("without_manifest", "daylight")
    run = write_fake_finished_run(store.open("without_manifest"))
    (run / "massing" / "manifest.json").unlink()
    assert build_run_summary(store, "without_manifest").massing is None


def test_summary_massing_names_the_mesh_file_in_the_chosen_format_its_manifest_names(project_with_inputs):
    store, name = project_with_inputs
    write_fake_finished_run(store.open(name))
    assert build_run_summary(store, name).massing.export_mesh_file == "plates.stl"


def test_sky_dome_has_145_patches_or_is_none_for_a_run_without_them(project_with_inputs):
    store, name = project_with_inputs
    write_fake_run(store.open(name))                                    # no patch_weights.npy
    assert build_sky_dome(store, name) is None
    store.create("weighted", "daylight")
    write_fake_run(store.open("weighted"), with_patch_weights=True)
    dome = build_sky_dome(store, "weighted")
    assert len(dome.directions) == len(dome.weights) == len(dome.solid_angles) == 145
    assert all(len(direction) == 3 for direction in dome.directions)
    assert dome.weights[0] == 0.0 and dome.weights[-1] == 1.0
    assert sum(dome.solid_angles) == pytest.approx(2 * 3.14159265, rel=1e-6)


def test_a_view_run_has_no_sky_dome_though_it_writes_patch_weights(project_with_inputs):
    """A view run writes one weight per view cell, not per Tregenza patch: no dome is drawn from them."""
    store, name = project_with_inputs
    run = write_fake_run(store.open(name), with_patch_weights=True)
    manifest_path = run / "criteria" / "1" / "preprocessing" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_path.write_text(json.dumps({**manifest, "mode": "view"}), encoding="utf-8")
    assert build_sky_dome(store, name) is None


def test_the_sky_dome_defaults_to_the_last_active_criterion_and_can_name_another(project_with_inputs):
    store, name = project_with_inputs
    store.add_criterion(name, "daylight")
    write_fake_run(store.open(name), with_patch_weights=True)           # criterion "1" has patch weights, "2" has none
    write_fake_run(store.open(name), criterion_id="2")
    assert len(build_sky_dome(store, name, "1").directions) == 145
    assert build_sky_dome(store, name) is None
    store.update_criterion(name, "2", bypassed=True)
    assert len(build_sky_dome(store, name).directions) == 145


def test_sky_dome_without_a_run_is_not_available(project_with_inputs):
    store, name = project_with_inputs
    with pytest.raises(ProjectError) as error:
        build_sky_dome(store, name)
    assert error.value.status_code == 404


def test_sun_marker_hours_every_two_hours_or_three_for_long_days():
    assert sun_marker_hours(10, 14) == [10, 12, 14]
    assert sun_marker_hours(8, 16) == [8, 10, 12, 14, 16]       # 8 hours is not longer than 8
    assert sun_marker_hours(8, 18) == [8, 11, 14, 17]


def test_sun_marker_hours_of_a_period_over_midnight_follow_the_hours_of_the_period():
    assert sun_marker_hours(20, 4) == [20, 22, 0, 2, 4]         # 8 hours after the start: every 2 hours
    assert sun_marker_hours(18, 4) == [18, 21, 0, 3]            # 10 hours: every 3 hours
    assert sun_marker_hours(10, 10) == [10]


def golden_config(**changes):
    values = {"mode": "time-based", "max_volume_path": "v.ply", "test_surface_path": "s.ply", "out_dir": "run",
              "epw_path": str(BUNDLED_EPW), "start_month": 12, "start_day": 21, "start_hour": 10,
              "end_month": 12, "end_day": 21, "end_hour": 14}
    return build_config_from_mode_starting_values({**values, **changes})


def test_sun_path_needs_time_based_mode_weather_and_period():
    golden = golden_config()
    path = sun_path_for_config(golden)
    assert len(path.days) == 1 and path.days[0].date == "12-21"
    day = path.days[0]
    assert [m.hour for m in day.markers] == [10, 12, 14] and all(m.vector[2] > 0 for m in day.markers)
    assert len(day.day_path) > len(day.period_path) >= 48 and all(v[2] > 0 for v in day.day_path[1:-1])
    assert day.day_path[0][2] == day.day_path[-1][2] == 0.0                     # both ends on the horizon
    season = golden.model_copy(update={"start_month": 11, "start_day": 1, "end_month": 2, "end_day": 28})
    assert [d.date for d in sun_path_for_config(season).days] == ["11-01", "02-28"]
    assert sun_path_for_config(golden.model_copy(update={"mode": "daylight"})).days == []


def test_sun_path_is_empty_without_a_weather_file_or_period(tmp_path):
    golden = golden_config()
    assert sun_path_for_config(golden.model_copy(update={"epw_path": None})).days == []
    assert sun_path_for_config(golden.model_copy(update={"epw_path": str(tmp_path / "missing.epw")})).days == []
    assert sun_path_for_config(golden.model_copy(update={"start_hour": None})).days == []


def test_sun_path_curves_are_unit_vectors_from_the_east_to_the_west():
    day = sun_path_for_config(golden_config()).days[0]
    for vector in day.day_path + day.period_path + [marker.vector for marker in day.markers]:
        assert sum(component ** 2 for component in vector) == pytest.approx(1.0, abs=1e-5)
    assert day.day_path[0][0] > 0 > day.day_path[-1][0]                 # sunrise in the east (+x), sunset in the west
    assert day.day_path[0][1] < 0 and day.day_path[-1][1] < 0           # the winter sun stays on the south side
    assert day.period_path[0] != day.period_path[-1]


@pytest.mark.parametrize("north_deg", [90.0, 30.0])
def test_the_stored_north_rotates_the_sun_path(north_deg):
    unrotated = sun_path_for_config(golden_config()).days[0].markers[1].vector     # 12 h, sun due south
    rotated = sun_path_for_config(golden_config(north_deg=north_deg)).days[0].markers[1].vector
    assert unrotated[1] < -0.5 and abs(unrotated[0]) < 0.1
    # north_deg turns the sun clockwise in plan, as the engine does (test_local_web_sun_study.py): north 90 turns the noon sun
    # (-0.004, -0.892) into (-0.892, 0.004); the opposite sign would give (0.892, -0.004). 30 degrees also tells a rotation
    # from a swap of x and y. The vectors are float32, hence 1e-6.
    angle = math.radians(north_deg)
    x, y, z = unrotated
    assert rotated == pytest.approx([x * math.cos(angle) + y * math.sin(angle), -x * math.sin(angle) + y * math.cos(angle), z], abs=1e-6)


def test_markers_below_the_minimum_altitude_are_left_out():
    day = sun_path_for_config(golden_config(start_hour=2, end_hour=12, min_altitude=10.0)).days[0]
    marker_hours = [marker.hour for marker in day.markers]          # a long day: 2, 5, 8, 11 h
    assert 2 not in marker_hours and 11 in marker_hours
    assert all(marker.vector[2] > 0 for marker in day.markers)


def test_computing_a_sun_path_raises_no_warning():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        sun_path_for_config(golden_config(start_hour=2, end_hour=12, min_altitude=10.0))


@pytest.fixture
def arctic_epw(tmp_path):
    """The Golden weather file moved to 66 N, 25 E (time zone +2): on 18 June the sun sets just after midnight."""
    lines = BUNDLED_EPW.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
    location_fields = lines[0].split(",")
    location_fields[6:9] = ["66.0", "25.0", "2.0"]
    lines[0] = ",".join(location_fields)
    arctic_path = tmp_path / "arctic.epw"
    arctic_path.write_text("".join(lines), encoding="utf-8")
    return arctic_path


def azimuth_degrees(vector):
    return math.degrees(math.atan2(vector[0], vector[1]))      # clockwise from +y, which is north here


def test_a_sunset_after_midnight_still_gives_a_path_from_sunrise_to_sunset(arctic_epw):
    config = golden_config(epw_path=str(arctic_epw), start_month=6, start_day=18, end_month=6, end_day=18)
    day = sun_path_for_config(config).days[0]
    assert day.day_path[0][2] == day.day_path[-1][2] == 0.0 and all(v[2] > 0 for v in day.day_path[1:-1])
    azimuths = [azimuth_degrees(vector) % 360 for vector in day.day_path]
    steps = [(later - earlier) % 360 for earlier, later in zip(azimuths, azimuths[1:])]
    assert all(0 <= step < 10 for step in steps)                               # always clockwise, never back to an earlier sun
    assert sum(steps) < 360                                                      # the path is one turn at most, not a closed loop
    assert azimuths[0] < 10 and azimuths[-1] > 350                             # starts and ends near north, having gone round by the south
    assert [m.hour for m in day.markers] == [10, 12, 14]


def test_analysis_hours_over_midnight_are_the_engines(arctic_epw):
    config = golden_config(epw_path=str(arctic_epw), start_month=6, start_day=18, end_month=6, end_day=18,
                           start_hour=20, end_hour=4, min_altitude=0.0)
    day = sun_path_for_config(config).days[0]
    assert [marker.hour for marker in day.markers] == [20, 22, 0, 2, 4]
    assert len(day.period_path) > 48 and all(vector[2] > 0 for vector in day.period_path)
    first_azimuth, last_azimuth = azimuth_degrees(day.period_path[0]), azimuth_degrees(day.period_path[-1])
    assert abs(first_azimuth - last_azimuth) > 30       # the early morning hours come first, then the evening ones

def test_the_skipped_surfaces_of_a_run_are_served_and_none_means_null(project_with_inputs):
    store, name = project_with_inputs
    run = write_fake_finished_run(store.open(name))
    assert build_skipped_surfaces(store, name) is None
    folder = run / "criteria" / "1" / "preprocessing"
    (folder / "skipped_surfaces.json").write_text(json.dumps(
        {"surface_count": 43, "surfaces": [{"reason": "non-planar", "vertices": [[0, 0, 0], [1, 0, 0], [0, 1, 0]]}]}), encoding="utf-8")
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    (folder / "manifest.json").write_text(json.dumps({**manifest, "skipped_surfaces_path": "skipped_surfaces.json"}), encoding="utf-8")
    skipped = build_skipped_surfaces(store, name, "1")
    assert skipped.surface_count == 43 and skipped.surfaces[0].reason == "non-planar" and len(skipped.surfaces[0].vertices) == 3


def write_view_cells_open(project_folder, rows, criterion_id="1"):
    """The thresholding of *criterion_id* as the engine writes it for a Views criterion: its manifest names view_cells_open.npz with
    the cells *rows* (az_low, az_high, altitude_low, altitude_high, region, open_empty, open_now), north 0."""
    folder = project_folder / "run" / "criteria" / criterion_id / "thresholding"
    columns = list(zip(*rows)) or [()] * 7
    np.savez_compressed(folder / "view_cells_open.npz", az_low_deg=np.array(columns[0], float), az_high_deg=np.array(columns[1], float),
                        altitude_low_deg=np.array(columns[2], float), altitude_high_deg=np.array(columns[3], float),
                        region_of_cell=np.array(columns[4], np.int32), open_empty=np.array(columns[5], float),
                        open_now=np.array(columns[6], float), north_deg=np.float64(0.0))
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    manifest.update(mask_path="mask.npy", scores_compared_with_cutoff_path="scores_compared_with_cutoff.npy",
                    resolved_threshold={"method": "cutoff", "value": 1.0}, score_smoothing_m=0.0, max_slope_deg=None,
                    view_cells_open_path="view_cells_open.npz")
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_the_view_squares_of_a_run_name_its_features_as_they_are_now(project_with_inputs):
    """The run wrote the features 1 and 2 as Park and Sea; after a rename of 1 and the delete of 2 each region keeps its number,
    Park takes its new name and Sea its name in the run. A square no test point sees on an empty site has no share."""
    store, name = project_with_inputs
    park = ViewFeatureJson(id=1, name="Park", colour="#81b29a", squares=[(20, 16)])
    sea = ViewFeatureJson(id=2, name="Sea", colour="#3366aa", squares=[(100, 12)])
    save_view_features(store, name, ViewFeaturesBody(features=[park, sea]))
    store.update_criterion(name, "1", values={"mode": "view"})
    pick_view_features(store, name, "1", [1, 2])
    write_fake_chain_run(store, name, ["1"])
    write_view_diagnostics(store.open(name) / "run")
    write_view_cells_open(store.open(name), [(40, 41, 2, 3, 0, 2.0, 1.0), (41, 42, 3, 4, 0, 2.0, 0.6), (200, 201, -6, -5, 1, 0.0, 0.0)])
    save_view_features(store, name, ViewFeaturesBody(features=[park.model_copy(update={"name": "Garden"})]))
    result = build_view_squares(store, name, "1")
    assert [(feature.feature_id, feature.name, feature.squares) for feature in result.features] == [
        (1, "Garden", [(20, 16)]), (2, "Sea", [(100, 12)])]
    assert result.features[0].still_seen == [pytest.approx(0.4)]
    assert result.features[1].still_seen == [None]


def test_a_run_without_the_cells_file_has_no_view_squares_and_no_run_is_404(project_with_inputs):
    store, name = project_with_inputs
    with pytest.raises(ProjectError) as error:
        build_view_squares(store, name)
    assert error.value.status_code == 404
    write_fake_run(store.open(name))                    # a run of another mode: its thresholding manifest names no cells file
    assert build_view_squares(store, name) is None


def test_a_cells_file_named_but_deleted_gives_no_view_squares(project_with_inputs):
    store, name = project_with_inputs
    write_fake_run(store.open(name))
    write_view_cells_open(store.open(name), [(40, 41, 2, 3, 0, 2.0, 1.0)])
    (store.open(name) / "run" / "criteria" / "1" / "thresholding" / "view_cells_open.npz").unlink()
    assert build_view_squares(store, name) is None


def test_a_cells_file_without_cells_lists_the_regions_of_the_run_with_no_squares(project_with_inputs):
    store, name = project_with_inputs
    write_fake_run(store.open(name))
    write_view_diagnostics(store.open(name) / "run")            # the run's regions: Park and Sea
    write_view_cells_open(store.open(name), [])
    result = build_view_squares(store, name)
    assert [(feature.feature_id, feature.name, feature.squares, feature.still_seen) for feature in result.features] == [
        (None, "Park", [], []), (None, "Sea", [], [])]


def test_sun_path_of_a_site_whose_clock_is_across_the_date_line_from_its_longitude():
    # Samoa: longitude 172 W on UTC+13. Ladybug's sunrise of such a site is an hour past 23 and its DateTime refuses it.
    samoa = golden_config(latitude=-13.8, longitude=-172.0, time_zone=13.0)
    day = sun_path_for_config(samoa).days[0]
    assert len(day.day_path) > 50 and all(vector[2] >= 0 for vector in day.day_path)
    assert [marker.hour for marker in day.markers] == [10, 12, 14]


def report_the_maximum_volume(run, criterion_id, voxels):
    """Add the filled voxels of the maximum volume to a criterion's thresholding diagnostic, as the engine reports them."""
    path = run / "criteria" / criterion_id / "thresholding" / "diagnostics" / "diagnostic.json"
    path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), "voxels_max_volume": voxels}), encoding="utf-8")


def write_chain_of_two_reporting_the_maximum_volume(store, name):
    """write_chain_of_two_with_results (100 voxels, 60 kept, then 30 kept), each carving reporting the maximum volume's 100 voxels."""
    run = write_chain_of_two_with_results(store, name)
    for criterion_id in ("1", "2"):
        report_the_maximum_volume(run, criterion_id, 100)
    return run


def test_a_carving_gives_the_maximum_volume_it_reports(project_with_inputs):
    store, name = project_with_inputs
    run = write_chain_of_two_with_results(store, name)
    report_the_maximum_volume(run, "2", 100)
    first, second = build_run_summary(store, name).criteria
    assert second.carving.voxels_max_volume == 100
    assert first.carving.voxels_max_volume is None          # a carving of a version that did not report it


def test_the_chain_keeps_its_maximum_volume_when_the_first_criterion_is_switched_off(project_with_inputs):
    """The second criterion is then the first one listed. It received 60 voxels; the maximum volume holds 100."""
    store, name = project_with_inputs
    write_chain_of_two_reporting_the_maximum_volume(store, name)
    store.update_criterion(name, "1", bypassed=True)
    chain = build_run_summary(store, name).chain
    assert chain.max_volume_m3 == pytest.approx(100 * VOXEL_SIZE ** 3)
    assert chain.share_of_max_volume_kept == pytest.approx(30 / 100)


def test_the_chain_keeps_its_maximum_volume_when_the_criteria_are_reordered(project_with_inputs):
    """The criterion that received 60 voxels is listed first; the last one listed kept 60 of the maximum volume's 100."""
    store, name = project_with_inputs
    write_chain_of_two_reporting_the_maximum_volume(store, name)
    store.reorder_criteria(name, ["2", "1"])
    chain = build_run_summary(store, name).chain
    assert chain.max_volume_m3 == pytest.approx(100 * VOXEL_SIZE ** 3)
    assert chain.share_of_max_volume_kept == pytest.approx(60 / 100)
