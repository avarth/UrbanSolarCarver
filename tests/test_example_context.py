"""The context of a bundled example: closed bodies, as context should be, with no test surface inside them (a test point inside a
context mass has every ray blocked) and none of the maximum volume. "Infill between apartment buildings", "Angle rule on a sloping corner plot" and
"Gap plot in a row of townhouses" have their neighbours as context."""

import json
from pathlib import Path

import pytest
import trimesh

EXAMPLES = Path(__file__).resolve().parents[1] / "src/urbansolarcarver/example_projects"
ENTRIES = json.loads((EXAMPLES / "examples.json").read_text(encoding="utf-8"))
WITH_CONTEXT = [entry for entry in ENTRIES if entry.get("context")]


def _mesh(folder: str, names: list[str]) -> trimesh.Trimesh:
    return trimesh.util.concatenate([trimesh.load(EXAMPLES / folder / name, force="mesh") for name in names])


def test_the_examples_with_neighbours_have_them_as_context():
    assert [entry["name"] for entry in WITH_CONTEXT] == ["new_urban_block", "apartment_infill", "brownfield_regeneration", "sloping_corner_plot", "townhouse_gap_plot", "tower_by_a_park",
                                                               "densification_scenario", "hillside_above_a_bay"]


@pytest.mark.parametrize("entry", WITH_CONTEXT, ids=lambda entry: entry["name"])
def test_an_example_context_is_closed_and_holds_no_test_surface_and_no_maximum_volume(entry):
    context = _mesh(entry["name"], entry["context"])
    assert context.is_watertight
    surfaces = _mesh(entry["name"], sorted({*entry["test_surfaces"], *(name for criterion in entry.get("more_criteria", [])
                                                                       for name in criterion["test_surfaces"])}))
    in_front = surfaces.triangles_center + surfaces.face_normals * 0.02
    assert not context.contains(in_front).any()
    if "max_volume" in entry:
        corners = _mesh(entry["name"], entry["max_volume"]).vertices
    else:       # drawn sites: their corners, just above the ground and at the top
        corners = [[x, y, z] for site in entry["drawn_sites"] for x, y in site["points"] for z in (site.get("elevation_m", 0.0) + 0.02, site.get("elevation_m", 0.0) + entry["max_height_m"])]
    assert not context.contains(corners).any()
