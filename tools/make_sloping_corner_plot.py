"""Write the files of the example "Angle rule on a sloping corner plot".

The example shows the rule of the Greek New Building Regulation (law 4067/2012,
article 15) for the "ideato stereo", the ideal envelope of a plot. Only the
part that depends on the streets is shown. It is an illustration and not a check
for a building permit. The dimensions follow the drawing that explains the rule
for a sloping corner plot.

    .venv/Scripts/python.exe tools/make_sloping_corner_plot.py

Notes
-----
Lengths are in metres, with x to the east and y to the north.

The plot is 30 by 20 m. Street A is 12 m wide and runs along the west side.
Street B is 8 m wide and runs along the north side. The ground is level south of
the plot, rises by 5 m along the depth of the plot, and is level again north of
it. The maximum volume stands on this ground. Its flat top is 32 m above the
lowest point of the plot.

No part of a building may be above a plane that begins on the ground at the
building line across the street. The plane rises by 1.5 m per metre towards the
plot, which is an angle of 56.31 degrees:

    height above the ground at the line = 1.5 * distance from the line

At the edge of the plot, the plane is therefore 1.5 street widths high.

The test surfaces are the street facades of the buildings across the streets.
The Angle rule draws its plane from the lower edge of a test surface. Here this
edge is on the ground at the building line, which rises along street A. The
height of the facades has no influence on the result.
"""

from pathlib import Path

import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parents[1]
# Folder of the example and of its copy in the package.
SOURCE = ROOT / "examples/test_inputs/sloping_corner_plot"
PACKAGED = ROOT / "src/urbansolarcarver/example_projects/sloping_corner_plot"

# Size along street B, from west to east.
PLOT_WIDTH_M = 30.0
# Size along street A, from south to north.
PLOT_DEPTH_M = 20.0
STREET_A_WIDTH_M = 12.0
STREET_B_WIDTH_M = 8.0
# Height of the ground at street B above the ground south of the plot.
RISE_M = 5.0
# Top of the maximum volume above the lowest point of the plot.
TOP_M = 32.0
# Size of the terrain.
TERRAIN_X = (-46.0, 64.0)
TERRAIN_Y = (-40.0, 60.0)
# Each building is drawn this much smaller on its four sides. Buildings that
# share a wall then stay separate closed bodies. The test surfaces and the
# maximum volume lie just outside the buildings.
CONTEXT_INSET_M = 0.02

# Building lines across street A and street B.
WEST_LINE_X = -STREET_A_WIDTH_M
NORTH_LINE_Y = PLOT_DEPTH_M + STREET_B_WIDTH_M

# Buildings around the plot: smallest and largest x, smallest and largest y, and
# height above the lowest ground under the building.
ACROSS_STREET_A = [(-27.0, WEST_LINE_X, -16.0, 6.0, 21.0), (-27.0, WEST_LINE_X, 6.0, 20.0, 24.0)]
ACROSS_STREET_B = [(0.0, 17.0, NORTH_LINE_Y, 42.0, 18.0), (17.0, 36.0, NORTH_LINE_Y, 43.0, 21.0)]
OTHER_BUILDINGS = [
    (PLOT_WIDTH_M, 46.0, 6.0, 20.0, 24.0),         # shares the east side of the plot
    (0.0, 14.0, -18.0, 0.0, 21.0),                 # shares the south side of the plot
    (14.0, 30.0, -14.0, -2.0, 12.0),
    (-27.0, WEST_LINE_X, -34.0, -16.0, 18.0),
    (0.0, 13.0, -34.0, -18.0, 18.0),
    (-28.0, WEST_LINE_X, NORTH_LINE_Y, 43.0, 27.0),  # across both streets
    (36.0, 52.0, NORTH_LINE_Y, 41.0, 21.0),
    (46.0, 58.0, 8.0, 20.0, 18.0),
]


def ground(y):
    """Return the height of the ground at `y`. It is the same for every x."""
    return RISE_M * np.clip(np.asarray(y, dtype=float) / PLOT_DEPTH_M, 0.0, 1.0)


def maximum_volume() -> trimesh.Trimesh:
    """Return the plot with the sloping ground as base and a flat top."""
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
    """Return a building as a box.

    Its base is at the lowest ground under the building, so that there is no gap
    between the base and the slope. `height` is measured from there.
    """
    base = float(min(ground(y0), ground(y1)))
    box = trimesh.creation.box(extents=[x1 - x0 - 2 * CONTEXT_INSET_M, y1 - y0 - 2 * CONTEXT_INSET_M, height])
    box.apply_translation([(x0 + x1) / 2, (y0 + y1) / 2, base + height / 2])
    return box


def building_top(y0, y1, height) -> float:
    """Return the height of the roof of a building."""
    return float(min(ground(y0), ground(y1))) + height


def wall(start, end, top, faces_toward) -> trimesh.Trimesh:
    """Return a vertical wall that stands on the ground.

    Parameters
    ----------
    start, end : (x, y)
        Ends of the wall in plan.
    top : float
        Height of its upper edge in the coordinates of the scene.
    faces_toward : (3,) vector
        Direction to which the front of the wall points.

    Notes
    -----
    The wall is divided where the slope of the ground changes. The lower edge of
    each part is then straight and lies on the ground.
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
    """Return the ground as three strips: level, sloping and level."""
    (x0, x1), (y0, y1) = TERRAIN_X, TERRAIN_Y
    ys = [y0, 0.0, PLOT_DEPTH_M, y1]
    vertices = np.array([[x, y, ground(y)] for y in ys for x in (x0, x1)])
    faces = [face for row in range(3) for face in ([2 * row, 2 * row + 1, 2 * row + 3], [2 * row, 2 * row + 3, 2 * row + 2])]
    return trimesh.Trimesh(vertices, faces, process=False)


def main() -> None:
    """Write the files of the example."""
    files = {
        "max_volume.ply": maximum_volume(),
        "facades_across_street_A.ply": trimesh.util.concatenate(
            [wall([x1, y0], [x1, y1], building_top(y0, y1, height), [1, 0, 0]) for _, x1, y0, y1, height in ACROSS_STREET_A]),
        "facades_across_street_B.ply": trimesh.util.concatenate(
            [wall([x0, y0], [x1, y0], building_top(y0, y1, height), [0, -1, 0]) for x0, x1, y0, y1, height in ACROSS_STREET_B]),
        "neighbors.ply": trimesh.util.concatenate([building(*box) for box in ACROSS_STREET_A + ACROSS_STREET_B + OTHER_BUILDINGS]),
        "terrain.ply": terrain(),
    }
    for folder in (SOURCE, PACKAGED):
        folder.mkdir(parents=True, exist_ok=True)
        # Every other PLY file is deleted. Earlier versions of this script wrote
        # files with other names.
        for old_file in folder.glob("*.ply"):
            if old_file.name not in files:
                old_file.unlink()
    for file_name, mesh in files.items():
        data = mesh.export(file_type="ply")
        (SOURCE / file_name).write_bytes(data)
        (PACKAGED / file_name).write_bytes(data)
        print(f"wrote {file_name}: {len(mesh.faces)} faces")


if __name__ == "__main__":
    main()
