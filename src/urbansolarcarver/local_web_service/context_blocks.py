"""Drawn context blocks: outlines on the ground extruded to a height, stored in project.json and joined
into the context with the context files, which they never change. The outline is stored and not a mesh made from it, so a block can be
edited. A block's volume is a site's (sites.site_volume). context_block_changes.py saves the blocks."""
from __future__ import annotations

from pathlib import Path

from ..geometry.sites import Site, check_site, site_polygon, site_volume
from .api_models import ContextBlockJson, ContextBlocksReply
from .project_names import ProjectError
from .site_input import OVERLAP_AREA, SITE_GROUND_SPACING

CONTEXT_ROLE = "context"
BLOCKS_MESH_PATH = "inputs/joined/context_blocks.ply"     # the blocks alone, for the 3D view


def block_site(entry: ContextBlockJson) -> Site:
    """The engine's site of a block: its outline, height and holes."""
    return Site(entry.name, tuple(tuple(point) for point in entry.points), entry.height,
                tuple(tuple(tuple(point) for point in hole) for hole in entry.holes))


def refused_blocks(entries: list[ContextBlockJson]) -> list[str]:
    """One sentence for each problem of the list: a block that cannot make a volume, a name used twice (letter case ignored), and
    each pair of blocks whose plan areas overlap (the engine voxelizes the context in one parity pass, so an overlap would count as
    outside). Touching along an edge or at a vertex is not an overlap. Empty when the list can be stored."""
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
    """The closed volume (a trimesh) of each block, in order."""
    return [site_volume(block_site(entry), SITE_GROUND_SPACING) for entry in entries]


def blocks_mesh_path(store, name: str) -> Path:
    """The blocks' mesh the view draws; ProjectError 404 without blocks."""
    path = store.open(name) / BLOCKS_MESH_PATH
    if not path.is_file():
        raise ProjectError("The project has no drawn blocks.", status_code=404)
    return path


def blocks_reply(store, name: str) -> ContextBlocksReply:
    return ContextBlocksReply(blocks=store.read_project_json(name).context_blocks,
                              has_mesh=(store.open(name) / BLOCKS_MESH_PATH).is_file())
