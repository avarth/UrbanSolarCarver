"""Write the context of the example "New building among neighbors": its neighbours as closed masses.

The example ships the neighbours only as test surfaces (their roofs and their windows), so before this file they blocked
nothing. Each neighbour here is the outline of its roofs seen from above, extruded from the ground to its lowest eave: a closed
body, as context should be, under its roof test surfaces and behind its windows (which lie 5 to 14 cm outside the roof
outlines). The pitched part of a roof above the eave is left out, so the masses block a little less sky than the buildings would.

It writes the file to examples/test_inputs/new_building and its copy in the package. Run with the project's Python:
    .venv/Scripts/python.exe tools/make_new_building_context.py
"""

from pathlib import Path

import numpy as np
import trimesh
from shapely.geometry import Polygon
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "examples/test_inputs/new_building"                       # the example's files
PACKAGED = ROOT / "src/urbansolarcarver/example_projects/new_building"     # their copy in the package
WELD_M = 0.01           # roof pieces closer than this in plan are one building


def neighbour_masses(roofs: trimesh.Trimesh) -> list[trimesh.Trimesh]:
    triangles = [(Polygon(triangle[:, :2]), triangle[:, 2].min()) for triangle in roofs.triangles]
    triangles = [(polygon, z) for polygon, z in triangles if polygon.area > 1e-6]
    outlines = unary_union([polygon.buffer(WELD_M) for polygon, _ in triangles]).buffer(-WELD_M)
    masses = []
    for outline in getattr(outlines, "geoms", [outlines]):
        eave = min(z for polygon, z in triangles if outline.intersects(polygon.representative_point()))
        outline = outline.simplify(0.005)
        mass = trimesh.creation.extrude_polygon(outline, height=eave)
        assert mass.is_watertight, "a neighbour's mass is not closed"
        masses.append(mass)
    return masses


def main() -> None:
    roofs = trimesh.load(SOURCE / "neighbor_roofs.ply", force="mesh")
    masses = neighbour_masses(roofs)
    context = trimesh.util.concatenate(masses)
    for folder in (SOURCE, PACKAGED):
        context.export(folder / "neighbors_context.ply")
    heights = ", ".join(f"{mass.bounds[1][2]:.1f}" for mass in masses)
    print(f"{len(masses)} neighbours, eaves at {heights} m, {len(context.faces)} triangles, "
          f"{np.round(context.bounds, 2).tolist()}")


if __name__ == "__main__":
    main()
