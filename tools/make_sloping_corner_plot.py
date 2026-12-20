"""Write the files of the example "Ideal envelope on a sloping corner plot": the ideal envelope ("ideato stereo") of the Greek
building code (New Building Regulation, law 4067/2012, article 15) on a corner plot among neighbors, applied with the Angle rule
from the buildings across its two streets. The dimensions follow the explanatory drawing of the rule for a sloping corner plot.
The example shows the part of the rule that depends on the streets; it is an illustration, not a check of a building permit.

The plot is 30 by 20 m (x to the east, y to the north). Street A, 12 m wide, runs along its west side and rises 5 m toward the
north; street B, 8 m wide, runs along its north side, level at +5 m. The ground is level at 0 m south of the plot, rises 5 m over
the plot's 20 m, and is level at +5 m north of it. The maximum volume stands on that ground and has a flat top 32 m above the
lowest point of the plot.

The rule: no part of the building may rise above a plane that starts on the ground at the building line across the street and
climbs 1.5 m for each meter toward the plot (56.31 degrees), so the plane is 1.5 street widths high where it reaches the plot.
The angle rule casts its plane from the test surface, upward from the lowest point of the surface. So the test surfaces are the
street facades of the buildings across each street, from the ground up: their lower edge is the building line the plane starts
from. The height of a facade changes nothing in the result.

The files: the maximum volume, the two sets of facades, the buildings around the plot as context (those across the streets and
the neighbors that share the plot's east and south sides), and the terrain.

It writes the files to examples/test_inputs/sloping_corner_plot and their copies in the package. Run with the project's Python:
    .venv/Scripts/python.exe tools/make_sloping_corner_plot.py
"""

from pathlib import Path

import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "examples/test_inputs/sloping_corner_plot"                       # the example's files
PACKAGED = ROOT / "src/urbansolarcarver/example_projects/sloping_corner_plot"     # their copy in the package

PLOT_WIDTH_M = 30.0         # along street B (east-west)
PLOT_DEPTH_M = 20.0         # along street A (north-south)
STREET_A_WIDTH_M = 12.0     # west of the plot
STREET_B_WIDTH_M = 8.0      # north of the plot
RISE_M = 5.0                # the ground at street B above the ground at the south side
TOP_M = 32.0                # the flat top of the maximum volume above the lowest point of the plot
TERRAIN_X = (-46.0, 64.0)   # the piece of ground the example shows
TERRAIN_Y = (-40.0, 60.0)
# Each context building is drawn this much smaller on its four sides. Buildings that share a wall then stay separate closed
# bodies, and the facades (test surfaces) and the maximum volume lie just outside the context, not on its faces.
CONTEXT_INSET_M = 0.02

WEST_LINE_X = -STREET_A_WIDTH_M                    # the building line across street A
NORTH_LINE_Y = PLOT_DEPTH_M + STREET_B_WIDTH_M     # the building line across street B

# The buildings around the plot: (x from, x to, y from, y to, height above the lowest ground under the building).
ACROSS_STREET_A = [(-27.0, WEST_LINE_X, -16.0, 6.0, 21.0), (-27.0, WEST_LINE_X, 6.0, 20.0, 24.0)]
ACROSS_STREET_B = [(0.0, 17.0, NORTH_LINE_Y, 42.0, 18.0), (17.0, 36.0, NORTH_LINE_Y, 43.0, 21.0)]
OTHER_BUILDINGS = [
    (PLOT_WIDTH_M, 46.0, 6.0, 20.0, 24.0),         # the neighbor on the plot's east side, on street B
    (0.0, 14.0, -18.0, 0.0, 21.0),                 # the neighbor on the plot's south side, on street A
    (14.0, 30.0, -14.0, -2.0, 12.0),                # a lower building behind it
    (-27.0, WEST_LINE_X, -34.0, -16.0, 18.0),      # further along street A
    (0.0, 13.0, -34.0, -18.0, 18.0),
    (-28.0, WEST_LINE_X, NORTH_LINE_Y, 43.0, 27.0),   # the corner across both streets
    (36.0, 52.0, NORTH_LINE_Y, 41.0, 21.0),        # further along street B
    (46.0, 58.0, 8.0, 20.0, 18.0),
]


def ground(y):
    """The height of the ground at *y*: it changes only from south to north."""
    return RISE_M * np.clip(np.asarray(y, dtype=float) / PLOT_DEPTH_M, 0.0, 1.0)


def maximum_volume() -> trimesh.Trimesh:
    """The plot's volume: its base is the sloping ground, its top is flat."""
    w, d = PLOT_WIDTH_M, PLOT_DEPTH_M
    vertices = np.array([[0, 0, 0], [w, 0, 0], [w, d, RISE_M], [0, d, RISE_M],
                         [0, 0, TOP_M], [w, 0, TOP_M], [w, d, TOP_M], [0, d, TOP_M]], dtype=float)
    faces = [[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
             [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]]
    volume = trimesh.Trimesh(vertices, faces, process=False)
    volume.fix_normals()
    assert volume.is_watertight
    return volume


def building(x0, x1, y0, y1, height) -> trimesh.Trimesh:
    """A box from the lowest ground under it to *height* above that, so no part of it hangs over the slope; its sides are
    drawn CONTEXT_INSET_M inside the building's outline."""
    base = float(min(ground(y0), ground(y1)))
    box = trimesh.creation.box(extents=[x1 - x0 - 2 * CONTEXT_INSET_M, y1 - y0 - 2 * CONTEXT_INSET_M, height])
    box.apply_translation([(x0 + x1) / 2, (y0 + y1) / 2, base + height / 2])
    return box


def building_top(y0, y1, height) -> float:
    return float(min(ground(y0), ground(y1))) + height


def wall(start, end, top, faces_toward) -> trimesh.Trimesh:
    """The vertical wall over the ground line from *start* to *end* (x, y) up to the level *top*, its front toward *faces_toward*.

    The line is cut where the slope of the ground changes, so each piece is flat and stands exactly on the ground.
    """
    start, end = np.array(start, dtype=float), np.array(end, dtype=float)
    cuts = [0.0, 1.0]
    for y_break in (0.0, PLOT_DEPTH_M):
        if end[1] != start[1]:
            t = (y_break - start[1]) / (end[1] - start[1])
            if 0.0 < t < 1.0:
                cuts.append(t)
    pieces = []
    for t0, t1 in zip(sorted(cuts)[:-1], sorted(cuts)[1:]):
        a, b = start + t0 * (end - start), start + t1 * (end - start)
        corners = np.array([[*a, ground(a[1])], [*b, ground(b[1])], [*b, top], [*a, top]])
        piece = trimesh.Trimesh(corners, [[0, 1, 2], [0, 2, 3]], process=False)
        if np.dot(piece.face_normals[0], faces_toward) < 0:
            piece.invert()
        pieces.append(piece)
    return trimesh.util.concatenate(pieces)


def terrain() -> trimesh.Trimesh:
    """The ground as three strips from south to north: level, rising, level."""
    (x0, x1), (y0, y1) = TERRAIN_X, TERRAIN_Y
    ys = [y0, 0.0, PLOT_DEPTH_M, y1]
    vertices = np.array([[x, y, ground(y)] for y in ys for x in (x0, x1)])
    faces = [face for row in range(3) for face in ([2 * row, 2 * row + 1, 2 * row + 3], [2 * row, 2 * row + 3, 2 * row + 2])]
    return trimesh.Trimesh(vertices, faces, process=False)


def main() -> None:
    files = {
        "max_volume.ply": maximum_volume(),
        # The street facades of the buildings across street A (they face east) and across street B (they face south).
        "facades_across_street_A.ply": trimesh.util.concatenate(
            [wall([x1, y0], [x1, y1], building_top(y0, y1, height), [1, 0, 0]) for _, x1, y0, y1, height in ACROSS_STREET_A]),
        "facades_across_street_B.ply": trimesh.util.concatenate(
            [wall([x0, y0], [x1, y0], building_top(y0, y1, height), [0, -1, 0]) for x0, x1, y0, y1, height in ACROSS_STREET_B]),
        "neighbors.ply": trimesh.util.concatenate([building(*box) for box in ACROSS_STREET_A + ACROSS_STREET_B + OTHER_BUILDINGS]),
        "terrain.ply": terrain(),
    }
    for folder in (SOURCE, PACKAGED):
        folder.mkdir(parents=True, exist_ok=True)
        for old_file in folder.glob("*.ply"):
            if old_file.name not in files:
                old_file.unlink()       # a file of an earlier version of this script
    for file_name, mesh in files.items():
        data = mesh.export(file_type="ply")
        (SOURCE / file_name).write_bytes(data)
        (PACKAGED / file_name).write_bytes(data)
        print(f"wrote {file_name}: {len(mesh.faces)} faces")


if __name__ == "__main__":
    main()
