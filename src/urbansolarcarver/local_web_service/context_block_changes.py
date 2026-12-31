"""Save the drawn context blocks of a project and join them into its context.

context_blocks.py says what a block is.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import trimesh

from ..geometry.io import save_mesh
from . import project_config, surface_sets
from .api_models import ContextBlockJson, ContextBlocksReply
from .context_blocks import BLOCKS_MESH_PATH, CONTEXT_ROLE, block_meshes, blocks_reply, refused_blocks
from .joined_files import load_stored_meshes, replace_joined_file, role_meshes, same_joined_content, write_joined_temporary_file
from .projects import ProjectError, ProjectStore

# The context files' meshes of each project folder as last read, with the stored records (name, digest) they were read at: a block
# edit joins them again without reading every file (a city model can be a million faces). A changed file changes its digest.
_file_meshes_read: dict[str, tuple[tuple, list]] = {}


def save_context_blocks(store: ProjectStore, name: str, entries: list[ContextBlockJson]) -> ContextBlocksReply:
    """Store the whole list of blocks and build the joined context again from the context files and the blocks (the files are
    never written). ProjectError 422 names every problem (refused_blocks), and then nothing changes. A joined context that came out
    different raises inputs_revision (the criteria and studies go out of date) and rebuilds the picked surface sets."""
    with store.project_lock(name):
        refused = refused_blocks(entries)
        if refused:
            raise ProjectError(" ".join(refused), status_code=422)
        project_json = store.read_project_json(name)
        if [entry.model_dump() for entry in entries] == [entry.model_dump() for entry in project_json.context_blocks]:
            return blocks_reply(store, name)
        project_folder = store.open(name)
        names_only = [_shape(entry) for entry in entries] == [_shape(entry) for entry in project_json.context_blocks]
        project_json.context_blocks = list(entries)
        if names_only:      # a rename changes no volume: nothing to build
            store.write_project_json(name, project_json)
            return blocks_reply(store, name)
        joined_temporary_path = write_joined_temporary_file(
            project_folder, CONTEXT_ROLE, role_meshes(project_json, CONTEXT_ROLE, _context_file_meshes(store, project_folder, project_json)))
        blocks_temporary_path = _write_blocks_temporary_file(project_folder, entries)
        try:
            changed = not same_joined_content(joined_temporary_path, project_folder / "inputs" / "joined" / f"{CONTEXT_ROLE}.ply")
            if changed:
                project_json.inputs_revision += 1
            store.write_project_json(name, project_json)
            try:
                replace_joined_file(project_folder, CONTEXT_ROLE, joined_temporary_path)
                _replace_blocks_file(project_folder, blocks_temporary_path)
            except OSError as error:
                # project.json already lists the new blocks; a program holding a file (antivirus) or a full disk stops the replace
                raise ProjectError(f"The drawn blocks could not be saved: {error}. Close any program that has the project's files open "
                                   "and save again.", status_code=500) from error
            if changed:
                surface_sets.rebuild_picked_sets(project_folder, project_json)
                store.write_project_json(name, project_json)
            project_config.update_optional_paths(store, project_folder, name)
        finally:
            for path in (joined_temporary_path, blocks_temporary_path):
                if path is not None:
                    path.unlink(missing_ok=True)
    return blocks_reply(store, name)


def _write_blocks_temporary_file(project_folder: Path, entries: list[ContextBlockJson]) -> Path | None:
    """The blocks' volumes joined into a new temporary PLY beside the joined files; None without blocks."""
    if not entries:
        return None
    descriptor, temporary_name = tempfile.mkstemp(dir=project_folder / "inputs" / "joined", prefix="context_blocks-", suffix=".tmp.ply")
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    try:
        save_mesh(trimesh.util.concatenate(block_meshes(entries)), str(temporary_path))
    except Exception as error:
        temporary_path.unlink(missing_ok=True)
        raise ProjectError(f"The drawn blocks could not be built: {error}", status_code=500) from error
    return temporary_path


def _replace_blocks_file(project_folder: Path, temporary_path: Path | None) -> None:
    target = project_folder / BLOCKS_MESH_PATH
    if temporary_path is None:
        target.unlink(missing_ok=True)
    else:
        os.replace(temporary_path, target)


def _shape(entry: ContextBlockJson) -> dict:
    """What makes a block's volume: everything but its name."""
    return entry.model_dump(exclude={"name"})


def _context_file_meshes(store: ProjectStore, project_folder: Path, project_json) -> list:
    """The meshes of the project's context files, in name order: read again only when a stored record changed (or has none)."""
    names = sorted(project_json.input_files.get(CONTEXT_ROLE, {}))
    records = project_json.stored_files.get(CONTEXT_ROLE, {})
    key = tuple((file_name, records[file_name].digest) for file_name in names) if all(file_name in records for file_name in names) else None
    cached = _file_meshes_read.get(str(project_folder))
    if key is not None and cached is not None and cached[0] == key:
        return cached[1]
    meshes = list(load_stored_meshes(project_folder, CONTEXT_ROLE, names).values())
    if key is not None:
        _file_meshes_read[str(project_folder)] = (key, meshes)
    return meshes
