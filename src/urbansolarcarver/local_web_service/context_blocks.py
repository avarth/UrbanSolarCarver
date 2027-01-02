"""Buildings of the context that the user has drawn in the app.

The context is the existing buildings and large trees around the site. Its mesh
is joined from the uploaded files and the drawn blocks. A block is a building
with a flat top, drawn as an outline on the ground with a height. It can have
courtyards. Its volume is made like that of a site (see sites.py). project.json
stores the outline and the height and not the mesh, so that the user can change
a block later.
"""
from __future__ import annotations

from pathlib import Path

from ..geometry.sites import Site, check_site, site_polygon, site_volume
from .api_models import ContextBlockJson, ContextBlocksReply
from .project_names import ProjectError
from .site_input import OVERLAP_AREA, SITE_GROUND_SPACING

CONTEXT_ROLE = "context"
# Mesh of the blocks without the uploaded files, for the 3D view.
BLOCKS_MESH_PATH = "inputs/joined/context_blocks.ply"


def block_site(entry: ContextBlockJson) -> Site:
    """Return a block in the form that sites.py uses for a site."""
    return Site(entry.name, tuple(tuple(point) for point in entry.points), entry.height,
                tuple(tuple(tuple(point) for point in hole) for hole in entry.holes))


def refused_blocks(entries: list[ContextBlockJson]) -> list[str]:
    """Return sentences that say why blocks cannot be saved.

    There is a sentence for each of these cases:

    - No volume can be made of a block. The sentence gives all reasons of
      `check_site`. The block is not checked for overlaps.
    - Two blocks have the same name, apart from upper and lower case.
    - Two blocks overlap in plan by more than `OVERLAP_AREA`. They may touch.

    Notes
    -----
    To find the voxels inside the context, the engine counts how often a line
    crosses its surface. A point is inside after an odd number of crossings.
    Where two bodies overlap, the number is even, and the common part would
    count as outside. An overlap of a block with an uploaded file is not
    checked.
    """
    sentences = []
    polygons = []
    for index, entry in enumerate(entries):
        reasons = check_site(block_site(entry))
        if reasons:
            sentences.append(f"{entry.name}: {'; '.join(reasons)}.")
        else:
            polygons.append((index, site_polygon(block_site(entry))))
    seen: dict[str, str] = {}
    for entry in entries:
        key = entry.name.casefold()
        if key in seen:
            sentences.append(f"Two blocks are named {entry.name}.")
        seen.setdefault(key, entry.name)
    for position, (first, polygon) in enumerate(polygons):
        for second, other in polygons[position + 1:]:
            if polygon.intersects(other) and polygon.intersection(other).area > OVERLAP_AREA:
                sentences.append(f"{entries[second].name} overlaps {entries[first].name}.")
    return sentences


def block_meshes(entries: list[ContextBlockJson]) -> list:
    """Return the closed mesh of each block, in the order of the blocks."""
    return [site_volume(block_site(entry), SITE_GROUND_SPACING) for entry in entries]


def blocks_mesh_path(store, name: str) -> Path:
    """Return the file with the mesh of the blocks.

    Raises
    ------
    ProjectError
        With status 404 if the file does not exist. This is so if the project
        has no blocks.
    """
    path = store.open(name) / BLOCKS_MESH_PATH
    if not path.is_file():
        raise ProjectError("The project has no drawn blocks.", status_code=404)
    return path


def blocks_reply(store, name: str) -> ContextBlocksReply:
    """Return the blocks of a project and whether their mesh file exists."""
    return ContextBlocksReply(blocks=store.read_project_json(name).context_blocks,
                              has_mesh=(store.open(name) / BLOCKS_MESH_PATH).is_file())
