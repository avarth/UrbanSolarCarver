"""Write the neighbours of the test model new_building as closed bodies.

    .venv/Scripts/python.exe tools/make_new_building_context.py

The model has only the roofs and windows of its neighbours, as test surfaces.
Test surfaces do not block rays. This script makes the buildings that do. Each
is the outline of a roof in plan, drawn up from the ground to the lowest eave.

Notes
-----
The part of a pitched roof above the eave is left out. The bodies therefore
block slightly less sky than real buildings. The windows lie 5 to 14 cm in
front of the bodies.
"""

from pathlib import Path

import numpy as np
import trimesh
from shapely.geometry import Polygon
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "examples/test_inputs/new_building"
# Pieces of a roof are enlarged by this much on all sides, joined and made
# smaller again. Gaps of up to twice this width disappear.
WELD_M = 0.01


def neighbour_masses(roofs: trimesh.Trimesh) -> list[trimesh.Trimesh]:
    """Return a closed body for each building that has a roof in `roofs`."""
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
    """Write neighbors_context.ply in the folder of the model."""
    roofs = trimesh.load(SOURCE / "neighbor_roofs.ply", force="mesh")
    masses = neighbour_masses(roofs)
    context = trimesh.util.concatenate(masses)
    context.export(SOURCE / "neighbors_context.ply")
    heights = ", ".join(f"{mass.bounds[1][2]:.1f}" for mass in masses)
    print(f"{len(masses)} neighbours, eaves at {heights} m, {len(context.faces)} triangles, "
          f"{np.round(context.bounds, 2).tolist()}")


if __name__ == "__main__":
    main()
