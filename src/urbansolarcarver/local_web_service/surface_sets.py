"""The surface sets of a project, and which criteria and studies use them.

A surface set is a stored test surface file: uploaded, picked on the
surroundings and the maximum volume, or drawn on the ground. A criterion or a
study uses it as a test surface. A Views criterion can look at it as a target.
"""
from __future__ import annotations

import contextlib
import os
from pathlib import Path

from . import ground_surfaces, picked_surfaces, project_config, test_surfaces, view_features
from .api_models import (
    CriterionEntry, GroundOutline, InputFileInfo, ProjectJson, StudyEntry, SurfacePick, SurfaceSetJson,
)
from .criteria import find_criterion
from .joined_files import join_test_surfaces, join_test_surfaces_again, record_stored_file
from .projects import ProjectError, ProjectStore, keep_removed_file
from .studies import find_study, find_study_with_surfaces
from .uploads import mesh_extension_refusal, sanitize_file_name

# Beside a removed surface set's file, its name and picks (SurfaceSetJson), so that an undo brings the set back as it was.
SET_RECORD_SUFFIX = ".set.json"


def _name_list(names: list[str]) -> str:
    """'A', 'A and B', 'A, B and C'."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def add_criterion_test_surface(store: ProjectStore, name: str, criterion_id: str, file_name: str, data: bytes) -> CriterionEntry:
    """Add an uploaded test surface file to the criterion *criterion_id* (test_surfaces.accept_upload says which stored file it is).

    A file with the content of a stored one is that one; a file with the name of a stored one and other content replaces
    it in every criterion and study that uses it. The joined file of each criterion that gets another file, and of each study
    that lists a replaced file, is built again. A criterion
    the user did not name takes its default name from its first file. inputs_revision does not change: what goes out of date
    is told by the fingerprint of each joined file. ProjectError: 404 for an unknown criterion, 422 for a file that is not a
    readable mesh. Nothing on disk or in project.json changes unless the whole upload succeeds.
    """
    return _add_uploaded_test_surface(
        store, name, file_name, data, lambda project_json: find_criterion(project_json, criterion_id), lambda entry: entry.id,
        lambda project_folder, project_json, entry: _write_after_test_surface_change(store, name, project_folder, project_json, entry))


def add_study_test_surface(store: ProjectStore, name: str, study_id: str, file_name: str, data: bytes) -> StudyEntry:
    """Add an uploaded test surface file to the study *study_id*: the upload of add_criterion_test_surface, so a stored file of
    that name with other content is replaced for every criterion and study that lists it.

    The joined file of the study is built again, and so are those of the criteria and studies that list a replaced file; the
    criteria the study does not list are left alone. ProjectError: 404 for an unknown study, 422 for a file that is not a
    readable mesh.
    """
    return _add_uploaded_test_surface(
        store, name, file_name, data, lambda project_json: find_study_with_surfaces(project_json, study_id), lambda entry: test_surfaces.study_key(entry.id),
        lambda _project_folder, project_json, _entry: store.write_project_json(name, project_json))


def _add_uploaded_test_surface(store: ProjectStore, name: str, file_name: str, data: bytes, find_user, key_of, write):
    """The upload of add_criterion_test_surface, add_study_test_surface and add_surface_set. *find_user*(project_json) is the
    criterion or study the file goes to (None for a set only added to the project, add_surface_set, which gets the stored name
    back), *key_of*(it) its key for build_joined_files, and *write*(project_folder, project_json, it) writes project.json once the
    files are in place."""
    clean_name = sanitize_file_name(file_name)
    if (refusal := mesh_extension_refusal(clean_name)) is not None:
        raise ProjectError(refusal, status_code=422)
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        entry = find_user(project_json)
        recorded_names = project_json.input_files.setdefault(test_surfaces.ROLE, {})
        stored_name, upload_path, uploaded_mesh = test_surfaces.accept_upload(project_folder, recorded_names, clean_name, data)
        try:
            if isinstance(entry, CriterionEntry):
                _refuse_target_as_test_surface(project_json, entry, stored_name)
            if uploaded_mesh is None and (entry is None or stored_name in entry.test_surface_files):
                return entry if entry is not None else stored_name      # it already lists (or the project has) a file with this content
            file_names = {}
            if uploaded_mesh is not None:
                file_names = {criterion.id: criterion.test_surface_files
                              for criterion in test_surfaces.criteria_using(project_json.criteria, stored_name)}
                file_names.update({test_surfaces.study_key(study.id): study.test_surface_files
                                   for study in project_json.studies if stored_name in study.test_surface_files})
            if entry is not None:
                file_names[key_of(entry)] = sorted({*entry.test_surface_files, stored_name})
            joined_files = test_surfaces.build_joined_files(
                project_folder, file_names, {stored_name: uploaded_mesh} if uploaded_mesh is not None else None)
            try:
                if upload_path is not None:
                    os.replace(upload_path, test_surfaces.stored_path(project_folder, stored_name))
                test_surfaces.install_joined_files(project_folder, joined_files)
            finally:
                test_surfaces.remove_temporary_files(joined_files)
        finally:
            if upload_path is not None:
                upload_path.unlink(missing_ok=True)
        if uploaded_mesh is not None:
            with contextlib.suppress(OSError):          # the kept original is of the file replaced; one held open stays
                test_surfaces.original_path(project_folder, stored_name).unlink(missing_ok=True)
            recorded_names[stored_name] = len(uploaded_mesh.faces)
            record_stored_file(project_json, test_surfaces.ROLE, stored_name, test_surfaces.stored_path(project_folder, stored_name))
        if entry is None:
            write(project_folder, project_json, entry)
            return stored_name
        if stored_name not in entry.test_surface_files:
            entry.test_surface_files.append(stored_name)
        write(project_folder, project_json, entry)
        return entry


def use_test_surface(store: ProjectStore, name: str, criterion_id: str, file_name: str) -> CriterionEntry:
    """Add a stored test surface file (one that another criterion uses) to the criterion *criterion_id* and build its joined file.

    ProjectError 404 for an unknown criterion or a file that is not stored, 422 for a file the criterion looks at as a target
    (_refuse_target_as_test_surface). A file the criterion has already changes nothing.
    """
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        entry = find_criterion(project_json, criterion_id)
        if file_name not in project_json.input_files.get(test_surfaces.ROLE, {}):
            raise ProjectError(f"There is no {test_surfaces.ROLE} file named '{file_name}'.", status_code=404)
        if file_name in entry.test_surface_files:
            return entry
        _refuse_target_as_test_surface(project_json, entry, file_name)
        joined_files = test_surfaces.build_joined_files(project_folder, {entry.id: sorted({*entry.test_surface_files, file_name})})
        try:
            test_surfaces.install_joined_files(project_folder, joined_files)
        finally:
            test_surfaces.remove_temporary_files(joined_files)
        entry.test_surface_files.append(file_name)
        _write_after_test_surface_change(store, name, project_folder, project_json, entry)
        return entry


def remove_criterion_test_surface(store: ProjectStore, name: str, criterion_id: str, file_name: str) -> CriterionEntry:
    """Take a test surface file out of the criterion *criterion_id* and build its joined file again (none when no file is left).

    The stored file stays in the project as a surface set, used or not (delete_surface_set removes it). ProjectError 404 for an
    unknown criterion or a file the criterion does not use. Nothing is removed unless the joined file could be built.
    """
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        entry = find_criterion(project_json, criterion_id)
        if file_name not in entry.test_surface_files:
            raise ProjectError(f"There is no {test_surfaces.ROLE} file named '{file_name}' in the criterion '{entry.name}'.", status_code=404)
        remaining_names = [other for other in entry.test_surface_files if other != file_name]
        joined_files = test_surfaces.build_joined_files(project_folder, {entry.id: remaining_names})
        try:
            test_surfaces.install_joined_files(project_folder, joined_files)
        finally:
            test_surfaces.remove_temporary_files(joined_files)
        entry.test_surface_files = remaining_names
        _write_after_test_surface_change(store, name, project_folder, project_json, entry)
        return entry


def use_study_test_surface(store: ProjectStore, name: str, study_id: str, file_name: str) -> StudyEntry:
    """Add a stored test surface file to the study *study_id* and build its joined file again.

    ProjectError 404 for an unknown study or a file that is not stored. A file the study has already changes nothing. Only the
    study changes: not inputs_revision and not the joined file of a criterion.
    """
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        entry = find_study_with_surfaces(project_json, study_id)
        if file_name not in project_json.input_files.get(test_surfaces.ROLE, {}):
            raise ProjectError(f"There is no {test_surfaces.ROLE} file named '{file_name}'.", status_code=404)
        if file_name in entry.test_surface_files:
            return entry
        join_test_surfaces(project_folder, {test_surfaces.study_key(entry.id): sorted({*entry.test_surface_files, file_name})})
        entry.test_surface_files.append(file_name)
        store.write_project_json(name, project_json)
        return entry


def remove_study_test_surface(store: ProjectStore, name: str, study_id: str, file_name: str) -> StudyEntry:
    """Take a test surface file out of the study *study_id* and build its joined file again (none when no file is left).

    The stored file stays in the project even when no criterion or other study lists it: a study picks among the project's test
    surface files and owns none (decided 2026-11-07). ProjectError 404 for an unknown study or a file the study does not list.
    Nothing is removed unless the joined file could be built.
    """
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        entry = find_study(project_json, study_id)
        if file_name not in entry.test_surface_files:
            raise ProjectError(f"There is no {test_surfaces.ROLE} file named '{file_name}' in the study '{entry.name}'.", status_code=404)
        remaining_names = [other for other in entry.test_surface_files if other != file_name]
        join_test_surfaces(project_folder, {test_surfaces.study_key(entry.id): sorted(remaining_names)})
        entry.test_surface_files = remaining_names
        store.write_project_json(name, project_json)
        return entry


def _refuse_target_as_test_surface(project_json: ProjectJson, entry: CriterionEntry, file_name: str) -> None:
    """ProjectError(422) when the Views criterion *entry* picks the surface set *file_name* as a target (also while it looks at
    distant features: the picks are kept): its test points would look at themselves."""
    if view_features.is_views_criterion(entry) and file_name in entry.view_target_files:
        shown = picked_surfaces.shown_name(file_name, project_json.surface_sets.get(file_name))
        raise ProjectError(f"{shown} is a view target of {entry.name}: a surface set cannot be both a test surface and a view target of the "
                           "same criterion.", status_code=422)


def set_view_targets(store: ProjectStore, name: str, criterion_id: str, look_at: str, file_names: list[str]) -> CriterionEntry:
    """What the Views criterion *criterion_id* looks at ("features" or "targets") and the surface sets it looks at as targets, in
    order; config.yaml is written again, with only the kind looked at (criteria.picked_view_settings). The target picks are kept
    while it looks at distant features, as the feature picks are while it looks at targets.

    ProjectError 404 for an unknown criterion; 422 for a criterion of another mode, a file that is not a stored surface set, a file
    given twice, or one that is a test surface of the criterion (its test points would look at themselves). Nothing changes then.
    An empty list is stored: a run refuses a criterion that looks at no view target ("Pick at least one view target.").
    """
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        entry = find_criterion(project_json, criterion_id)
        if not view_features.is_views_criterion(entry):
            raise ProjectError(f"{entry.name} is not a Views criterion: only a Views criterion looks at view targets.", status_code=422)
        stored = project_json.input_files.get(test_surfaces.ROLE, {})
        unknown = [file_name for file_name in file_names if file_name not in stored]
        if unknown:
            raise ProjectError(f"There is no surface set {_name_list([repr(file_name) for file_name in unknown])}.",
                               status_code=422)
        if len(set(file_names)) != len(file_names):
            raise ProjectError("A surface set is picked twice as a view target.", status_code=422)
        test_surface_targets = [picked_surfaces.shown_name(file_name, project_json.surface_sets.get(file_name))
                                for file_name in file_names if file_name in entry.test_surface_files]
        if test_surface_targets:
            raise ProjectError(f"{_name_list(test_surface_targets)} {'is a test surface' if len(test_surface_targets) == 1 else 'are test surfaces'} "
                               f"of {entry.name}: a surface set cannot be both a test surface and a view target of the same criterion.",
                               status_code=422)
        if (entry.view_look_at, entry.view_target_files) != (look_at, list(file_names)):
            entry.view_look_at = look_at
            entry.view_target_files = list(file_names)
            project_config.rewrite_chain(store, name, project_folder, project_json)
        return entry


def _write_after_test_surface_change(store: ProjectStore, name: str, project_folder: Path, project_json: ProjectJson, entry: CriterionEntry) -> None:
    """Write project.json after the test surfaces of *entry* changed, and config.yaml too when its default name followed them."""
    if test_surfaces.follow_default_name(entry):
        project_config.rewrite_chain(store, name, project_folder, project_json)
    else:
        store.write_project_json(name, project_json)


def add_surface_set(store: ProjectStore, name: str, file_name: str, data: bytes) -> InputFileInfo:
    """Add an uploaded test surface file to the project as a surface set (the Test surfaces box of the Site step), used by no
    criterion or study until it is switched on there. test_surfaces.accept_upload says which stored file it is: one with the name
    of a stored set and other content replaces it, and the criteria and studies that use it are joined again. ProjectError 422 for
    a file that is not a readable mesh."""
    stored = _add_uploaded_test_surface(store, name, file_name, data, lambda _project_json: None, None,
                                        lambda _project_folder, project_json, _entry: store.write_project_json(name, project_json))
    return file_info(store.read_project_json(name), test_surfaces.ROLE, stored)


def pick_surface_set(store: ProjectStore, name: str, picks: list[SurfacePick], set_name: str | None, replace: str | None) -> InputFileInfo:
    """Make a surface set from *picks* on the surroundings and the maximum volume: a new stored test surface file (picked_<n>.ply, named *set_name* or
    "Picked n"), or the picked set *replace*, whose picks they become; the criteria and studies that use it are joined again.

    ProjectError 404 without what the picks lie on or for an unknown set, 422 when no pick finds a face, for a set that was not
    picked, or a name another set has.
    """
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        masses = picked_surfaces.load_picked_masses(project_folder, picks)
        if all(mass is None for mass in masses.values()):
            raise ProjectError("The project has no context to pick surfaces on." if "context" in masses
                               else "The project has no maximum volume to pick surfaces on.", status_code=404)
        mesh, lost = picked_surfaces.picked_mesh(masses, picks)
        if mesh is None:
            raise ProjectError("None of the picks is on the context or the maximum volume.", status_code=422)
        recorded = project_json.input_files.setdefault(test_surfaces.ROLE, {})
        if replace is not None:
            surface_set = project_json.surface_sets.get(replace)
            if replace not in recorded:
                raise ProjectError(f"There is no surface set '{replace}'.", status_code=404)
            if surface_set is None or surface_set.picks is None:
                raise ProjectError("Only picked sets can be edited by picking.", status_code=422)
            file_name = replace
            if set_name is not None:
                surface_set.name = picked_surfaces.checked_set_name(set_name, project_json, replace)
        else:
            file_name = picked_surfaces.next_picked_file_name(recorded)
            surface_set = SurfaceSetJson(name=picked_surfaces.checked_set_name(
                set_name if set_name is not None else picked_surfaces.next_picked_name(project_json), project_json, None))
        surface_set.picks, surface_set.picks_lost = list(picks), lost
        path = test_surfaces.stored_path(project_folder, file_name)
        picked_surfaces.write_set_file(path, mesh)
        recorded[file_name] = len(mesh.faces)
        record_stored_file(project_json, test_surfaces.ROLE, file_name, path)
        project_json.surface_sets[file_name] = surface_set
        if replace is not None:
            join_test_surfaces_again(project_folder, project_json, [file_name])
        _write_after_set_change(store, name, project_folder, project_json, file_name)
        return file_info(project_json, test_surfaces.ROLE, file_name)


def draw_surface_set(store: ProjectStore, name: str, outline: GroundOutline, set_name: str | None, replace: str | None) -> InputFileInfo:
    """Make a surface set from *outline* drawn on the ground: a new stored test surface file
    (ground_<n>.ply, named *set_name* or "Ground n"), or the drawn set *replace*, whose outline it becomes; the criteria and
    studies that use it are joined again.

    ProjectError 404 for an unknown set, 422 for an outline the site editor would refuse, a set that was not drawn, or a name
    another set has.
    """
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        recorded = project_json.input_files.setdefault(test_surfaces.ROLE, {})
        if replace is not None:
            surface_set = project_json.surface_sets.get(replace)
            if replace not in recorded:
                raise ProjectError(f"There is no surface set '{replace}'.", status_code=404)
            if surface_set is None or surface_set.outline is None:
                raise ProjectError("Only sets drawn on the ground have an outline.", status_code=422)
            file_name = replace
            if set_name is not None:
                surface_set.name = picked_surfaces.checked_set_name(set_name, project_json, replace)
        else:
            file_name = ground_surfaces.next_ground_file_name(recorded)
            surface_set = SurfaceSetJson(name=picked_surfaces.checked_set_name(
                set_name if set_name is not None else ground_surfaces.next_ground_name(project_json), project_json, None))
        mesh = ground_surfaces.ground_mesh(outline)
        surface_set.outline = outline
        path = test_surfaces.stored_path(project_folder, file_name)
        picked_surfaces.write_set_file(path, mesh)
        recorded[file_name] = len(mesh.faces)
        record_stored_file(project_json, test_surfaces.ROLE, file_name, path)
        project_json.surface_sets[file_name] = surface_set
        if replace is not None:
            join_test_surfaces_again(project_folder, project_json, [file_name])
        _write_after_set_change(store, name, project_folder, project_json, file_name)
        return file_info(project_json, test_surfaces.ROLE, file_name)


def surface_set_outline(store: ProjectStore, name: str, file_name: str) -> GroundOutline:
    """The outline of a set drawn on the ground, for Edit outline; 404 for an unknown file, 422 for a set that was not drawn."""
    project_json = store.read_project_json(name)
    if file_name not in project_json.input_files.get(test_surfaces.ROLE, {}):
        raise ProjectError(f"There is no surface set '{file_name}'.", status_code=404)
    surface_set = project_json.surface_sets.get(file_name)
    if surface_set is None or surface_set.outline is None:
        raise ProjectError("This surface set was not drawn on the ground.", status_code=422)
    return surface_set.outline


def surface_set_picks(store: ProjectStore, name: str, file_name: str) -> list[SurfacePick]:
    """The picks of a picked set, for Edit picks; 404 for an unknown file, 422 for a set that was not picked."""
    project_json = store.read_project_json(name)
    if file_name not in project_json.input_files.get(test_surfaces.ROLE, {}):
        raise ProjectError(f"There is no surface set '{file_name}'.", status_code=404)
    surface_set = project_json.surface_sets.get(file_name)
    if surface_set is None or surface_set.picks is None:
        raise ProjectError("This surface set was not picked.", status_code=422)
    return surface_set.picks


def rename_surface_set(store: ProjectStore, name: str, file_name: str, set_name: str) -> InputFileInfo:
    """Show the stored test surface file *file_name* by *set_name*; the file keeps its stored name. 404 for an unknown file, 422
    for an empty name or one another set has."""
    with store.project_lock(name):
        project_json = store.read_project_json(name)
        if file_name not in project_json.input_files.get(test_surfaces.ROLE, {}):
            raise ProjectError(f"There is no surface set '{file_name}'.", status_code=404)
        surface_set = project_json.surface_sets.setdefault(file_name, SurfaceSetJson())
        surface_set.name = picked_surfaces.checked_set_name(set_name, project_json, file_name)
        _write_after_set_change(store, name, store.open(name), project_json, file_name)
        return file_info(project_json, test_surfaces.ROLE, file_name)


def delete_surface_set(store: ProjectStore, name: str, file_name: str, drop_target_picks: bool = False) -> Path | None:
    """Remove a surface set from the project, with its name and picks: its stored file moves to inputs/removed/test_surfaces/
    (keep_removed_file), with its name and picks beside it in <file>.set.json (SET_RECORD_SUFFIX) for restore_removed_input; the path it
    was kept at, or None.

    ProjectError 404 for an unknown set, 422 while a criterion or study uses it as a test surface (the reason names them): it is
    switched off there first (decided 2026-11-09). A set that criteria pick as a target asks first: 422 naming them unless
    *drop_target_picks*, with which the set leaves their targets and config.yaml is written again."""
    with store.project_lock(name):
        project_folder = store.open(name)
        project_json = store.read_project_json(name)
        if file_name not in project_json.input_files.get(test_surfaces.ROLE, {}):
            raise ProjectError(f"There is no surface set '{file_name}'.", status_code=404)
        shown = picked_surfaces.shown_name(file_name, project_json.surface_sets.get(file_name))
        users = _surface_set_users(project_json, file_name)
        if users:
            raise ProjectError(f"{shown} is used by {_name_list(users)}. Switch it off there first.", status_code=422)
        targeting = _criteria_targeting(project_json, file_name)
        if targeting and not drop_target_picks:
            raise ProjectError(f"{shown} is a view target of {_name_list([criterion.name for criterion in targeting])}: removing it "
                               "takes it out of their view targets.", status_code=422)
        project_json.input_files[test_surfaces.ROLE].pop(file_name, None)
        project_json.stored_files.get(test_surfaces.ROLE, {}).pop(file_name, None)
        set_entry = project_json.surface_sets.pop(file_name, None)
        for criterion in targeting:
            criterion.view_target_files = [target for target in criterion.view_target_files if target != file_name]
        if targeting:
            project_config.rewrite_chain(store, name, project_folder, project_json)
        else:
            store.write_project_json(name, project_json)
        kept = _keep_removed_test_surface(project_folder, file_name)
        if kept is not None and set_entry is not None:
            with contextlib.suppress(OSError):
                kept.with_name(kept.name + SET_RECORD_SUFFIX).write_text(set_entry.model_dump_json(), encoding="utf-8")
        return kept


def _surface_set_users(project_json: ProjectJson, file_name: str) -> list[str]:
    """The names of the criteria, then the studies, that use a surface set."""
    return [*(criterion.name for criterion in project_json.criteria if file_name in criterion.test_surface_files),
            *(study.name for study in project_json.studies if file_name in study.test_surface_files)]


def _criteria_targeting(project_json: ProjectJson, file_name: str) -> list[CriterionEntry]:
    """The criteria that pick a surface set as a target (whatever they look at now: the picks are kept)."""
    return [criterion for criterion in project_json.criteria if file_name in criterion.view_target_files]


def _write_after_set_change(store: ProjectStore, name: str, project_folder: Path, project_json: ProjectJson, file_name: str) -> None:
    """Write project.json after a surface set changed, and config.yaml too when a criterion picks it as a target, which config.yaml
    names by the set's name."""
    if _criteria_targeting(project_json, file_name):
        project_config.rewrite_chain(store, name, project_folder, project_json)
    else:
        store.write_project_json(name, project_json)


def _keep_removed_test_surface(project_folder: Path, file_name: str) -> Path | None:
    """Move the stored file of a surface set project.json no longer lists to inputs/removed/test_surfaces/ (keep_removed_file).
    The original kept from a saved flip of the file is dropped: the file kept is the one the project used."""
    kept = None
    with contextlib.suppress(OSError):      # a program has the file open: it stays, project.json no longer lists it
        kept = keep_removed_file(project_folder, test_surfaces.ROLE, test_surfaces.stored_path(project_folder, file_name), file_name)
    with contextlib.suppress(OSError):
        test_surfaces.original_path(project_folder, file_name).unlink(missing_ok=True)
    return kept


def rebuild_picked_sets(project_folder: Path, project_json: ProjectJson) -> list[str]:
    """Build each picked set again from its picks on the surroundings and the maximum volume as they are now, and join again the criteria and studies
    that use one that changed; the files that changed. A set none of whose picks finds a face keeps its file and counts them
    all as lost."""
    picked = {file_name: surface_set for file_name, surface_set in project_json.surface_sets.items()
              if surface_set.picks and file_name in project_json.input_files.get(test_surfaces.ROLE, {})}
    if not picked:
        return []
    masses = picked_surfaces.load_picked_masses(project_folder, [pick for surface_set in picked.values() for pick in surface_set.picks])
    changed = []
    for file_name, surface_set in picked.items():
        mesh, lost = picked_surfaces.picked_mesh(masses, surface_set.picks)
        surface_set.picks_lost = lost
        if mesh is None:
            continue
        path = test_surfaces.stored_path(project_folder, file_name)
        picked_surfaces.write_set_file(path, mesh)
        project_json.input_files[test_surfaces.ROLE][file_name] = len(mesh.faces)
        record_stored_file(project_json, test_surfaces.ROLE, file_name, path)
        changed.append(file_name)
    return join_test_surfaces_again(project_folder, project_json, changed) if changed else []


def file_infos(project_json: ProjectJson, role: str) -> list[InputFileInfo]:
    triangle_counts = project_json.input_files.get(role, {})
    return [file_info(project_json, role, file_name) for file_name in sorted(triangle_counts)]


def file_info(project_json: ProjectJson, role: str, file_name: str) -> InputFileInfo:
    """A stored file with its triangle count; a test surface file with its name as a surface set and its picks' state."""
    count = project_json.input_files.get(role, {}).get(file_name, 0)
    if role != test_surfaces.ROLE:
        return InputFileInfo(name=file_name, triangle_count=count)
    surface_set = project_json.surface_sets.get(file_name)
    picked = surface_set is not None and surface_set.picks is not None
    drawn = surface_set is not None and surface_set.outline is not None
    return InputFileInfo(name=file_name, triangle_count=count, shown_name=picked_surfaces.shown_name(file_name, surface_set),
                         picked=True if picked else None, picks_lost=surface_set.picks_lost if picked and surface_set.picks_lost else None,
                         drawn=True if drawn else None, used_by=_surface_set_users(project_json, file_name))
