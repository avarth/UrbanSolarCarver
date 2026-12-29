"""Every change of a project replaces its files while it holds the project's lock."""
import os
import shutil

import pytest

from local_web_test_support import add_project_with_inputs, box_bytes
from urbansolarcarver.local_web_service import (
    context_block_changes, criterion_changes, input_file_changes, project_config, site_changes, study_changes, surface_sets,
    view_feature_changes,
)
from urbansolarcarver.local_web_service.api_models import ContextBlockJson, HeightsJson, SiteJson, ViewFeatureJson, ViewFeaturesBody
from urbansolarcarver.local_web_service.projects import ProjectStore

SQUARE = [[0, 0, 0], [20, 0, 0], [20, 20, 0], [0, 20, 0]]
SITE = SiteJson(name="Site 1", points=SQUARE, height=20)
BLOCK = ContextBlockJson(name="Block 1", points=SQUARE, height=9)
FEATURE = ViewFeatureJson(id=1, name="Sea", colour="#336699", squares=[[90, 15]])
OTHER_SURFACE = box_bytes([0, 0, 0], extents=(3, 3, 0.1))

# Each entry makes one change of project "p", which has the criteria "1" and "2" and a study "1".
CHANGES = {
    "shared settings": lambda store: project_config.write_shared_settings(store, "p", {"voxel_size": 2.0}),
    "criterion settings": lambda store: project_config.write_config_from_values(
        store, "p", {**project_config.read_settings(store, "p", "1"), "voxel_size": 2.0}, "1"),
    "add a criterion": lambda store: criterion_changes.add_criterion(store, "p", "daylight"),
    "rename a criterion": lambda store: criterion_changes.update_criterion(store, "p", "1", name="Other"),
    "duplicate a criterion": lambda store: criterion_changes.duplicate_criterion(store, "p", "1"),
    "delete a criterion": lambda store: criterion_changes.delete_criterion(store, "p", "2"),
    "add a study": lambda store: study_changes.add_study(store, "p", metric="sun_hours"),
    "rename a study": lambda store: study_changes.update_study(store, "p", "1", name="Other"),
    "delete a study": lambda store: study_changes.delete_study(store, "p", "1"),
    "add a test surface": lambda store: surface_sets.add_criterion_test_surface(store, "p", "1", "other.ply", OTHER_SURFACE),
    "take a test surface out": lambda store: surface_sets.remove_criterion_test_surface(store, "p", "1", "surface.ply"),
    "add a surface set": lambda store: surface_sets.add_surface_set(store, "p", "other.ply", OTHER_SURFACE),
    "add an input file": lambda store: input_file_changes.add_input(store, "p", "context", "context.ply", box_bytes([30, 0, 5])),
    "remove an input file": lambda store: input_file_changes.remove_input(store, "p", "max_volume", "volume.ply"),
    "sites": lambda store: site_changes.save_sites(store, "p", [SITE]),
    "heights": lambda store: site_changes.set_heights(store, "p", HeightsJson(base={"for_all_sites": True, "value": 3.0})),
    "source of the maximum volume": lambda store: site_changes.set_max_volume_source(store, "p", "sites"),
    "context blocks": lambda store: context_block_changes.save_context_blocks(store, "p", [BLOCK]),
    "distant features": lambda store: view_feature_changes.save_view_features(
        store, "p", ViewFeaturesBody(features=[FEATURE], eye_height_m=1.5)),
}


@pytest.fixture(scope="module")
def project_to_copy(tmp_path_factory):
    """The store of one project, which every test of this file copies."""
    store, _name = add_project_with_inputs(tmp_path_factory.mktemp("lock"))
    criterion_changes.add_criterion(store, "p", "daylight")
    study_changes.add_study(store, "p", metric="sun_hours")
    return store


@pytest.mark.parametrize("change", CHANGES)
def test_a_change_replaces_the_files_of_the_project_under_its_lock(project_to_copy, tmp_path, monkeypatch, change):
    shutil.copytree(project_to_copy.projects_folder, tmp_path / "projects")
    store = ProjectStore(tmp_path / "projects")
    replaced = []
    replace = os.replace

    def noted_replace(source, target, **keywords):
        replaced.append((os.path.basename(target), store.project_lock("p")._is_owned()))
        return replace(source, target, **keywords)
    monkeypatch.setattr(os, "replace", noted_replace)
    CHANGES[change](store)
    assert "project.json" in [name for name, _held in replaced]
    assert [name for name, held in replaced if not held] == []
