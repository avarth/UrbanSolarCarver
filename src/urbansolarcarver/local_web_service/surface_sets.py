"""Add, change and remove the surface sets of a project.

A surface set is a file with one or more test surfaces. It is uploaded, picked
on the context or the maximum volume, or drawn on the ground. Several criteria
and studies can use the same set. A Views criterion can also have sets as view
targets, which are the surfaces that must stay visible.

Each criterion and study has a joined file with all its test surfaces. The
functions here build it again when a set changes.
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

# Ending of the file that keeps the name, the picks and the outline of a removed
# surface set. `restore_removed_input` reads it.
SET_RECORD_SUFFIX = ".set.json"


def _name_list(names: list[str]) -> str:
    """Return names as text: "A", "A and B" or "A, B and C"."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def add_criterion_test_surface(store: ProjectStore, name: str, criterion_id: str, file_name: str, data: bytes) -> CriterionEntry:
    """Add an uploaded file to the test surfaces of a criterion.

    `accept_upload` decides whether the file is new, replaces a surface set or
    is stored already. A replaced set changes for all criteria and studies that
    use it. Their joined files are built again. If the user has not named the
    criterion, its automatic name follows its test surfaces.

    Raises
    ------
    ProjectError
        With status 404 if there is no such criterion. With 422 if the file
        cannot be read as a mesh, its name is not allowed, or the set is a view
        target of this criterion. Also with 422 if the file must be joined with
        another set that cannot be read. Nothing is changed in these cases.
    """
    return _add_uploaded_test_surface(
        store, name, file_name, data, lambda project_json: find_criterion(project_json, criterion_id), lambda entry: entry.id,
        lambda project_folder, project_json, entry: _write_after_test_surface_change(store, name, project_folder, project_json, entry))


def add_study_test_surface(store: ProjectStore, name: str, study_id: str, file_name: str, data: bytes) -> StudyEntry:
    """Add an uploaded file to the test surfaces of a study.

    See `add_criterion_test_surface` for what happens to the file.

    Raises
    ------
    ProjectError
        With status 404 if there is no such study. With 422 if the study
        measures the faces of the new building and therefore takes no test
        surfaces. Also with 422 if the file cannot be read as a mesh, its name
        is not allowed, or it must be joined with another set that cannot be
        read. Nothing is changed in these cases.
    """
    return _add_uploaded_test_surface(
        store, name, file_name, data, lambda project_json: find_study_with_surfaces(project_json, study_id), lambda entry: test_surfaces.study_key(entry.id),
        lambda _project_folder, project_json, _entry: store.write_project_json(name, project_json))


def _add_uploaded_test_surface(store: ProjectStore, name: str, file_name: str, data: bytes, find_user, key_of, write):
    """Store an uploaded test surface file and add it to a criterion or a study.

    Parameters
    ----------
    store : ProjectStore
    name, file_name : str
    data : bytes
    find_user : callable
        Gets the `ProjectJson` and returns the criterion or the study. It
        returns None if the file is only added to the project.
    key_of : callable or None
        Returns the key of the criterion or study for `build_joined_files`.
    write : callable
        Writes project.json. It gets the project folder, the `ProjectJson` and
        the criterion or study.

    Returns
    -------
    CriterionEntry, StudyEntry or str
        The criterion or the study. The name of the stored file if there is
        none.
    """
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
                return entry if entry is not None else stored_name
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
            # The copy from before surfaces were turned belongs to the file that
            # was replaced. It stays if a program has it open.
            with contextlib.suppress(OSError):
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
    """Add a surface set of the project to the test surfaces of a criterion.

    Nothing happens if the criterion uses it already.

    Raises
    ------
    ProjectError
        With status 404 if there is no such criterion or set. With 422 if the
        set is a view target of this criterion. Also with 422 if this set or
        another one of the criterion cannot be read. Nothing is changed in these
        cases.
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
    """Take a surface set out of the test surfaces of a criterion.

    The set stays in the project, also if nothing else uses it.

    Raises
    ------
    ProjectError
        With status 404 if there is no such criterion, or if it does not use the
        set. With 422 if the other sets cannot be read. Nothing is changed in
        these cases.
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
    """Add a surface set of the project to the test surfaces of a study.

    Nothing happens if the study uses it already.

    Raises
    ------
    ProjectError
        With status 404 if there is no such study or set. With 422 if the study
        measures the faces of the new building and therefore takes no test
        surfaces. Also with 422 if this set or another one of the study cannot
        be read. Nothing is changed in these cases.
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
    """Take a surface set out of the test surfaces of a study.

    The set stays in the project, also if nothing else uses it.

    Raises
    ------
    ProjectError
        With status 404 if there is no such study, or if it does not use the
        set. With 422 if the other sets cannot be read. Nothing is changed in
        these cases.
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
    """Raise an error if a surface set is a view target of the criterion.

    Its test points would otherwise look at their own surface. The error is also
    raised while the criterion looks at distant features, because its targets
    stay stored.
    """
    if view_features.is_views_criterion(entry) and file_name in entry.view_target_files:
        shown = picked_surfaces.shown_name(file_name, project_json.surface_sets.get(file_name))
        raise ProjectError(f"{shown} is a view target of {entry.name}: a surface set cannot be both a test surface and a view target of the "
                           "same criterion.", status_code=422)


def set_view_targets(store: ProjectStore, name: str, criterion_id: str, look_at: str, file_names: list[str]) -> CriterionEntry:
    """Set what a Views criterion looks at.

    Parameters
    ----------
    store : ProjectStore
    name, criterion_id : str
    look_at : {'features', 'targets'}
        Distant features or surface sets. Only this kind is written to
        config.yaml. The choice of the other kind stays in project.json.
    file_names : list of str
        Surface sets for the view targets, in order. They replace the stored
        ones for both values of `look_at`. The list can be empty. A run then
        refuses the criterion if it looks at targets.

    Returns
    -------
    CriterionEntry

    Raises
    ------
    ProjectError
        With status 404 if there is no such criterion. With 422 if its mode is
        not Views, or if a set is unknown, named twice or a test surface of the
        criterion. Nothing is changed in these cases.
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
    """Write project.json after the test surfaces of a criterion have changed.

    config.yaml holds the name of the criterion. It is written too if the
    automatic name changes.
    """
    if test_surfaces.follow_default_name(entry):
        project_config.rewrite_chain(store, name, project_folder, project_json)
    else:
        store.write_project_json(name, project_json)


def add_surface_set(store: ProjectStore, name: str, file_name: str, data: bytes) -> InputFileInfo:
    """Add an uploaded file to the project as a surface set.

    No criterion or study uses a new set yet. `accept_upload` decides whether
    the file is new, replaces a set or is stored already. A replaced set changes
    for all criteria and studies that use it.

    Raises
    ------
    ProjectError
        If the file cannot be read as a mesh or its name is not allowed (status
        422).
    """
    stored = _add_uploaded_test_surface(store, name, file_name, data, lambda _project_json: None, None,
                                        lambda _project_folder, project_json, _entry: store.write_project_json(name, project_json))
    return file_info(store.read_project_json(name), test_surfaces.ROLE, stored)


def pick_surface_set(store: ProjectStore, name: str, picks: list[SurfacePick], set_name: str | None, replace: str | None) -> InputFileInfo:
    """Make or change a surface set from picks on the context or maximum volume.

    Parameters
    ----------
    store : ProjectStore
    name : str
    picks : list of SurfacePick
    set_name : str or None
        None gives a new set the name "Picked 1", "Picked 2" and so on. A set
        that is changed then keeps its name.
    replace : str or None
        File name of the picked set that gets these picks. None makes a new set.

    Returns
    -------
    InputFileInfo

    Raises
    ------
    ProjectError
        With status 404 if there is no such set, or if the project has none of
        the meshes that the picks are on. With 422 if no pick finds a face, if
        the set to be changed was not picked, or if the name is not allowed or
        belongs to another set.

        Also with 422 if a criterion or a study uses the changed set together
        with one that cannot be read. The file of the changed set is then
        replaced already. project.json keeps the earlier picks.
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
    """Make or change a surface set from an outline drawn on the ground.

    Parameters
    ----------
    store : ProjectStore
    name : str
    outline : GroundOutline
    set_name : str or None
        None gives a new set the name "Ground 1", "Ground 2" and so on. A set
        that is changed then keeps its name.
    replace : str or None
        File name of the drawn set that gets this outline. None makes a new set.

    Returns
    -------
    InputFileInfo

    Raises
    ------
    ProjectError
        With status 404 if there is no such set. With 422 if the outline is not
        allowed (see `ground_mesh`), if the set to be changed was not drawn, or
        if the name is not allowed or belongs to another set.

        Also with 422 if a criterion or a study uses the changed set together
        with one that cannot be read. The file of the changed set is then
        replaced already. project.json keeps the earlier outline.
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
    """Return the outline of a surface set that was drawn on the ground.

    Raises
    ------
    ProjectError
        With status 404 if there is no such set, with 422 if it was not drawn.
    """
    project_json = store.read_project_json(name)
    if file_name not in project_json.input_files.get(test_surfaces.ROLE, {}):
        raise ProjectError(f"There is no surface set '{file_name}'.", status_code=404)
    surface_set = project_json.surface_sets.get(file_name)
    if surface_set is None or surface_set.outline is None:
        raise ProjectError("This surface set was not drawn on the ground.", status_code=422)
    return surface_set.outline


def surface_set_picks(store: ProjectStore, name: str, file_name: str) -> list[SurfacePick]:
    """Return the picks of a surface set that was picked.

    Raises
    ------
    ProjectError
        With status 404 if there is no such set, with 422 if it was not picked.
    """
    project_json = store.read_project_json(name)
    if file_name not in project_json.input_files.get(test_surfaces.ROLE, {}):
        raise ProjectError(f"There is no surface set '{file_name}'.", status_code=404)
    surface_set = project_json.surface_sets.get(file_name)
    if surface_set is None or surface_set.picks is None:
        raise ProjectError("This surface set was not picked.", status_code=422)
    return surface_set.picks


def rename_surface_set(store: ProjectStore, name: str, file_name: str, set_name: str) -> InputFileInfo:
    """Give a surface set another name in the app. Its file keeps its name.

    Raises
    ------
    ProjectError
        With status 404 if there is no such set. With 422 if the name is not
        allowed or belongs to another set.
    """
    with store.project_lock(name):
        project_json = store.read_project_json(name)
        if file_name not in project_json.input_files.get(test_surfaces.ROLE, {}):
            raise ProjectError(f"There is no surface set '{file_name}'.", status_code=404)
        surface_set = project_json.surface_sets.setdefault(file_name, SurfaceSetJson())
        surface_set.name = picked_surfaces.checked_set_name(set_name, project_json, file_name)
        _write_after_set_change(store, name, store.open(name), project_json, file_name)
        return file_info(project_json, test_surfaces.ROLE, file_name)


def delete_surface_set(store: ProjectStore, name: str, file_name: str, drop_target_picks: bool = False) -> Path | None:
    """Take a surface set out of the project.

    Its file moves to inputs/removed/test_surfaces/. The name, the picks and the
    outline are kept beside it for `restore_removed_input`.

    Parameters
    ----------
    store : ProjectStore
    name, file_name : str
    drop_target_picks : bool
        Whether the set may be a view target of a criterion. It is then taken
        out of the targets.

    Returns
    -------
    Path or None
        New path of the file. None if the file was missing, or if it could not
        be moved because a program has it open.

    Raises
    ------
    ProjectError
        With status 404 if there is no such set. With 422 if a criterion or a
        study uses it as a test surface, or if it is a view target and
        `drop_target_picks` is False.
    """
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
    """Return the names of the criteria and studies that use a surface set.

    Criteria that only have it as a view target are not included.
    """
    return [*(criterion.name for criterion in project_json.criteria if file_name in criterion.test_surface_files),
            *(study.name for study in project_json.studies if file_name in study.test_surface_files)]


def _criteria_targeting(project_json: ProjectJson, file_name: str) -> list[CriterionEntry]:
    """Return the criteria that have a surface set as a view target.

    They are included even while they look at distant features.
    """
    return [criterion for criterion in project_json.criteria if file_name in criterion.view_target_files]


def _write_after_set_change(store: ProjectStore, name: str, project_folder: Path, project_json: ProjectJson, file_name: str) -> None:
    """Write project.json after a surface set has changed.

    If the set is a view target, config.yaml is written too, because it holds
    the names of view targets.
    """
    if _criteria_targeting(project_json, file_name):
        project_config.rewrite_chain(store, name, project_folder, project_json)
    else:
        store.write_project_json(name, project_json)


def _keep_removed_test_surface(project_folder: Path, file_name: str) -> Path | None:
    """Move the file of a surface set to inputs/removed/test_surfaces/.

    The copy from before its surfaces were turned is deleted.

    Returns
    -------
    Path or None
        New path of the file. None if it was missing or could not be moved.
    """
    kept = None
    # The file stays in its folder if a program has it open. project.json does
    # not list it any more.
    with contextlib.suppress(OSError):
        kept = keep_removed_file(project_folder, test_surfaces.ROLE, test_surfaces.stored_path(project_folder, file_name), file_name)
    with contextlib.suppress(OSError):
        test_surfaces.original_path(project_folder, file_name).unlink(missing_ok=True)
    return kept


def rebuild_picked_sets(project_folder: Path, project_json: ProjectJson) -> list[str]:
    """Build all picked surface sets again from their picks.

    This is needed after a change of the context or the maximum volume. A set
    keeps its file if none of its picks finds a face. `picks_lost` counts the
    picks without a face. The caller must write project.json.

    Returns
    -------
    list of str
        Files that can change a result, as from `join_test_surfaces_again`.

    Raises
    ------
    ProjectError
        If a criterion or study also uses a set that cannot be read (status
        422). The files of the picked sets are replaced already then.
    """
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
    """Return the entry of an input file for the lists of the app."""
    count = project_json.input_files.get(role, {}).get(file_name, 0)
    if role != test_surfaces.ROLE:
        return InputFileInfo(name=file_name, triangle_count=count)
    surface_set = project_json.surface_sets.get(file_name)
    picked = surface_set is not None and surface_set.picks is not None
    drawn = surface_set is not None and surface_set.outline is not None
    return InputFileInfo(name=file_name, triangle_count=count, shown_name=picked_surfaces.shown_name(file_name, surface_set),
                         picked=True if picked else None, picks_lost=surface_set.picks_lost if picked and surface_set.picks_lost else None,
                         drawn=True if drawn else None, used_by=_surface_set_users(project_json, file_name))
