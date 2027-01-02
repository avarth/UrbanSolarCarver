"""Requests about whole projects, the projects folder and the start screen.

The choices that the app stores in a project are here too. They do not change a
result, so they can be stored during a run. Only `mode_chosen` is refused then.
"""
from __future__ import annotations

import os
import tempfile
import zipfile
from pathlib import Path
from typing import Callable, Union

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import FileResponse, Response
from starlette.background import BackgroundTask

from ...settings.mode_registry import MODES
from .. import folder_picker, input_file_changes, new_projects, project_config, project_location, project_pictures, stored_files
from ..api_models import (
    CarvingUpdatesRequest, ConfigErrorReply, CreateProjectRequest, ErrorDetailReply, ExampleInfo, ExampleProject, MoveProjectsReply,
    NEW_PROJECT_MODE, ProjectDetail, ProjectSummary, ProjectsFolderChoiceReply, ProjectsFolderReply, RenameProjectRequest,
    ReportViewRequest, RunActiveReply, StageStatusReply,
)
from ..example_catalog import EXAMPLE_PROJECTS_FOLDER, EXAMPLE_WEATHER_FILE_NAME, read_examples
from ..folder_picker import FolderPickerUnavailable
from ..joined_files import joined_bounds
from ..project_names import new_project_name, with_joined_accents
from ..projects import CONFIG_FILE_NAME, MESH_ROLES, ProjectError, ProjectStore, WEATHER_ROLE, example_of_project
from ..stage_records import stage_status_reply
from .shared import CRITERION_RESPONSES, ERROR_RESPONSES, NO_CACHE, ProjectsFolderInUse

_NAME_IN_USE = {"model": ErrorDetailReply, "description": "A project of that name exists."}
_RUN_ACTIVE_OR_OTHER_CONFLICT = {
    "model": Union[RunActiveReply, ErrorDetailReply],
    "description": "A run is active (run_active), or the request conflicts with something else (only the message).",
}


def example_input_files(example: ExampleProject) -> list[tuple[str, str, bytes]]:
    """Return the input role, file name and content of each file of an example.

    All files are read before the project is made.
    """
    example_folder = EXAMPLE_PROJECTS_FOLDER / example.name
    # Several criteria can use the same file.
    test_surface_files = list(dict.fromkeys([*example.test_surfaces, *(file_name for criterion in example.more_criteria
                                                                       for file_name in criterion.test_surfaces)]))
    files = [(role, file_name, (example_folder / file_name).read_bytes())
             for role, file_names in (("max_volume", example.max_volume), ("test_surfaces", test_surface_files),
                                      ("context", example.context), ("terrain", example.terrain))
             for file_name in file_names]
    if example.weather:
        files.append((WEATHER_ROLE, EXAMPLE_WEATHER_FILE_NAME, (EXAMPLE_PROJECTS_FOLDER / "weather" / EXAMPLE_WEATHER_FILE_NAME).read_bytes()))
    return files


def _example_info(example: ExampleProject, project: str | None) -> ExampleInfo:
    """Return the entry of an example on the start screen.

    `project` is the name of the project that was made from it.
    """
    modes = list(dict.fromkeys([example.mode, *(criterion.mode for criterion in example.more_criteria if not criterion.bypassed)]))
    # A mode that reads only the location uses the typed one of the example.
    reads_weather = any(MODES[mode].needs_epw and not MODES[mode].sun_position_only for mode in modes)
    return ExampleInfo(name=example.name, title=example.title, description=example.description, modes=modes,
                       needs_weather_file=reads_weather and not example.weather, picture=project_pictures.example_picture_fingerprint(example.name),
                       project=project)


def build_router(folder_in_use: ProjectsFolderInUse, choose_folder_function: Callable[[Path], Path | None],
                 open_folder_function: Callable[[Path], None]) -> APIRouter:
    """Return the routes of this file."""
    router = APIRouter()

    def project_detail(store: ProjectStore, name: str) -> ProjectDetail:
        """Return the content of a project for the app.

        Its settings are the shared ones and those of its first criterion.
        """
        with store.project_lock(name):
            summary = store.summary(name)
            status = stage_status_reply(store, name)
            project_json = store.read_project_json(name)
            return ProjectDetail(
                name=summary.name, created=summary.created, modified=summary.modified, example=summary.example, picture=summary.picture,
                settings=project_config.read_settings(store, name),
                inputs={role: input_file_changes.input_files(store, name, role) for role in (*MESH_ROLES, WEATHER_ROLE)},
                joined_bounds=joined_bounds(store, name), weather_location=project_location.weather_location(store, name),
                weather_latitude=project_location.weather_latitude(store, name), **project_location.site_location_fields(store, name, project_json),
                stage_status=status, grid_plan=project_config.stored_grid_plan(store, name),
                carving_chain=project_json.carving_chain, criteria=project_json.criteria,
                criterion_status=status.criteria, mode_to_choose=project_json.mode_to_choose,
                carving_updates_itself=project_json.carving_updates_itself,
                inspect_prompt_answered=project_json.inspect_prompt_answered, report_view=project_json.report_view)

    @router.get("/projects-folder")
    def projects_folder() -> ProjectsFolderReply:
        store = folder_in_use.store
        return ProjectsFolderReply(path=str(store.projects_folder), source=folder_in_use.source, can_change=folder_in_use.can_change(),
                                   folders_not_listed=store.folders_not_listed())

    @router.post("/projects-folder/choose", responses={409: _RUN_ACTIVE_OR_OTHER_CONFLICT, 422: ERROR_RESPONSES[422]})
    def choose_projects_folder() -> ProjectsFolderChoiceReply:
        """Show the folder picker on this computer and use the chosen folder.

        The reply comes when the user has closed the picker.
        """
        folder_in_use.refuse_unless_changeable()
        if not folder_in_use.picker_lock.acquire(blocking=False):
            raise ProjectError("The folder picker is already open on this computer.", status_code=409)
        try:
            try:
                chosen_folder = choose_folder_function(folder_picker.user_folder())
            except FolderPickerUnavailable as error:
                return ProjectsFolderChoiceReply(status="unavailable", path=str(folder_in_use.store.projects_folder), problem=str(error))
            if chosen_folder is None:
                return ProjectsFolderChoiceReply(status="cancelled", path=str(folder_in_use.store.projects_folder), problem=None)
            folder_in_use.switch_to(chosen_folder.resolve())
            return ProjectsFolderChoiceReply(status="changed", path=str(folder_in_use.store.projects_folder), problem=None)
        finally:
            folder_in_use.picker_lock.release()

    @router.post("/projects-folder/move-projects", responses={409: _RUN_ACTIVE_OR_OTHER_CONFLICT})
    def move_projects() -> MoveProjectsReply:
        """Move the projects of the folder that was used before to the new one.

        A project stays if the new folder has one of the same name.
        """
        return folder_in_use.move_projects_here()

    @router.get("/projects")
    def list_projects() -> list[ProjectSummary]:
        return folder_in_use.store.list()

    @router.post("/projects", responses={409: _NAME_IN_USE, 422: {"model": ConfigErrorReply}})
    def create_project(request: CreateProjectRequest) -> ProjectDetail:
        store = folder_in_use.store
        project_folder = new_projects.create_project(store, request.name, request.mode or NEW_PROJECT_MODE, mode_to_choose=request.mode is None)
        return project_detail(store, project_folder.name)

    @router.get("/examples")
    def examples() -> list[ExampleInfo]:
        examples_in_order = read_examples()
        project_of_example = folder_in_use.store.projects_of_examples({example.name: example.title for example in examples_in_order})
        return [_example_info(example, project_of_example[example.name]) for example in examples_in_order]

    @router.get("/examples/{example}/picture", responses={404: {"model": ErrorDetailReply, "description": "There is no such example, or it has no picture."}})
    def example_picture(example: str) -> FileResponse:
        """Return the picture of a packaged example."""
        if example not in {candidate.name for candidate in read_examples()} or not project_pictures.example_picture_path(example).is_file():
            raise ProjectError(f"There is no picture of an example '{example}'.", status_code=404)
        return FileResponse(project_pictures.example_picture_path(example), headers=NO_CACHE)

    @router.post("/projects/{name}/examples/{example}", responses={
        404: {"model": ErrorDetailReply, "description": "There is no such example."}, 409: _NAME_IN_USE, 422: ERROR_RESPONSES[422]})
    def create_example_project(name: str, example: str) -> ProjectDetail:
        """Create a project from a packaged example."""
        store = folder_in_use.store
        chosen = next((candidate for candidate in read_examples() if candidate.name == example), None)
        if chosen is None:
            raise ProjectError(f"There is no example '{example}'.", status_code=404)
        example_files = example_input_files(chosen)
        project_folder = new_projects.create_example_project(store, name, chosen, example_files)
        return project_detail(store, project_folder.name)

    @router.post("/projects/{name}/rename", responses={
        404: {"model": ErrorDetailReply, "description": "There is no such project."}, 409: _RUN_ACTIVE_OR_OTHER_CONFLICT, 422: ERROR_RESPONSES[422]})
    def rename_project(name: str, request: RenameProjectRequest) -> ProjectDetail:
        """Rename a project and its folder.

        The new name is refused if a project already has it, in upper or lower
        case. A change of only upper and lower case is refused too.
        """
        store = folder_in_use.store
        with store.project_locks(name, request.new_name):
            folder_in_use.refuse_while_running(name)
            new_folder = store.rename_project(name, request.new_name)
        return project_detail(store, new_folder.name)

    @router.delete("/projects/{name}", status_code=204, response_class=Response,
                   responses={404: {"model": ErrorDetailReply, "description": "There is no such project."}, **ERROR_RESPONSES})
    def delete_project(name: str, confirm_name: str) -> Response:
        """Move the folder of a project to the recycle bin.

        `confirm_name` must be the name of the project.
        """
        store = folder_in_use.store
        with store.project_lock(name):
            folder_in_use.refuse_while_running(name)
            project_name = store.read_project_json(name).name
            if with_joined_accents(confirm_name) != with_joined_accents(project_name):
                raise ProjectError(f"To delete the project, type its name '{project_name}' to confirm.", status_code=422)
            store.delete_project(name)
        return Response(status_code=204)

    @router.post("/projects/{name}/reset-to-example",
                 responses={404: {"model": ErrorDetailReply, "description": "There is no such project."}, **ERROR_RESPONSES})
    def reset_project_to_example(name: str) -> ProjectDetail:
        """Replace a project by a new copy of the example that it was made from.

        The old folder goes to the recycle bin.
        """
        store = folder_in_use.store
        with store.project_lock(name):
            folder_in_use.refuse_while_running(name)
            project_json = store.read_project_json(name)
            example = example_of_project(project_json)
            if example is None:
                raise ProjectError(f"'{project_json.name}' was not made from an example, so there is nothing to reset it to.", status_code=422)
            new_projects.reset_project_to_example(store, name, example, example_input_files(example))
            return project_detail(store, new_project_name(project_json.name))

    @router.post("/projects/{name}/open-folder", status_code=204, response_class=Response,
                 responses={404: {"model": ErrorDetailReply, "description": "There is no such project."}, 422: ERROR_RESPONSES[422]})
    def open_project_folder(name: str) -> Response:
        """Open the folder of a project in the file manager of this computer.

        This is also possible during a run.
        """
        project_folder = folder_in_use.store.open(name)
        try:
            open_folder_function(project_folder)
        except OSError as error:
            raise ProjectError(f"The folder {project_folder} could not be opened: {error}", status_code=422) from error
        return Response(status_code=204)

    @router.get("/projects/{name}", responses={404: CRITERION_RESPONSES[404]})
    def open_project(name: str) -> ProjectDetail:
        """Return a project.

        Its settings are the shared ones and those of its first criterion.
        """
        store = folder_in_use.store
        store.open(name)  # Status 404 if there is no such project
        folder_in_use.refresh_changed_inputs(name)
        return project_detail(store, name)

    @router.get("/projects/{name}/stage-status")
    def project_stage_status(name: str) -> StageStatusReply:
        """Return the state of each stage.

        The reply also names input files that were changed in the project folder
        or are missing there. Changed files are read again first, but not during
        a run of the project.
        """
        folder_in_use.store.open(name)  # Status 404 if there is no such project
        folder_in_use.refresh_changed_inputs(name)
        return stage_status_reply(folder_in_use.store, name)

    @router.delete("/projects/{name}/input-changes", status_code=204, response_class=Response,
                   responses={404: {"model": ErrorDetailReply, "description": "There is no such project."}})
    def dismiss_input_changes(name: str) -> Response:
        """Remove the messages about input files changed in the project folder.

        The message about a missing file stays until the file is back or its
        input is removed.
        """
        stored_files.dismiss_changes(folder_in_use.store, name)
        return Response(status_code=204)

    @router.put("/projects/{name}/carving-updates", status_code=204, response_class=Response, responses=ERROR_RESPONSES)
    def set_carving_updates(name: str, request: CarvingUpdatesRequest) -> Response:
        """Store whether the app carves again when a carving rule changes.

        The choice can also be stored during a run.
        """
        store = folder_in_use.store
        with store.project_lock(name):
            project_json = store.read_project_json(name)
            project_json.carving_updates_itself = request.on
            store.write_project_json(name, project_json)
        return Response(status_code=204)

    @router.put("/projects/{name}/report-view", status_code=204, response_class=Response, responses=ERROR_RESPONSES)
    def set_report_view(name: str, request: ReportViewRequest) -> Response:
        """Store the view for the 3D pictures of the report.

        null stands for the standard view. The view can also be stored during a
        run.
        """
        store = folder_in_use.store
        with store.project_lock(name):
            project_json = store.read_project_json(name)
            project_json.report_view = request.view
            store.write_project_json(name, project_json)
        return Response(status_code=204)

    @router.post("/projects/{name}/inspect-prompt-answered", status_code=204, response_class=Response, responses=ERROR_RESPONSES)
    def inspect_prompt_answered(name: str) -> Response:
        """Record that the user answered the question about surface directions.

        The app asks it once per project. The answer can also be stored during a
        run.
        """
        store = folder_in_use.store
        with store.project_lock(name):
            project_json = store.read_project_json(name)
            project_json.inspect_prompt_answered = True
            store.write_project_json(name, project_json)
        return Response(status_code=204)

    @router.post("/projects/{name}/mode-chosen", status_code=204, response_class=Response, responses=ERROR_RESPONSES)
    def mode_chosen(name: str) -> Response:
        """Record that the user has chosen the mode of a new project.

        The mode itself is saved with the settings of the criterion.
        """
        with folder_in_use.writable_project(name) as store:
            store.mode_chosen(name)
        return Response(status_code=204)

    @router.get("/projects/{name}/picture", responses=ERROR_RESPONSES)
    def project_picture(name: str) -> FileResponse:
        """Return the picture of a project on the start screen.

        Status 404 if it has none yet.
        """
        store = folder_in_use.store
        with store.project_lock(name):
            path = project_pictures.picture_path(store, name)
        return FileResponse(path, headers=NO_CACHE)

    @router.put("/projects/{name}/picture/{fingerprint}", status_code=204, response_class=Response, responses=ERROR_RESPONSES)
    def save_project_picture(name: str, fingerprint: str, file: UploadFile = File(...)) -> Response:
        """Store the picture that the app has drawn of a project, as a JPEG.

        `fingerprint` is a code made from what the picture shows, with 8 to 64
        digits from 0-9 and a-f. The picture has at most 2 MB and 2048 pixels a
        side. It changes neither a result nor the date of the last change.
        """
        store = folder_in_use.store
        data = file.file.read(project_pictures.MAX_FILE_BYTES + 1)
        with store.project_lock(name):
            project_pictures.save_picture(store, name, fingerprint, data)
        return Response(status_code=204)

    @router.get("/projects/{name}/config.yaml", response_class=FileResponse, responses={200: {"content": {"application/yaml": {}}}})
    def download_config(name: str) -> FileResponse:
        """Return the config.yaml of a project.

        Status 404 if the file is missing.
        """
        config_path = folder_in_use.store.open(name) / CONFIG_FILE_NAME
        if not config_path.is_file():
            raise ProjectError(f"Project '{name}' has no {CONFIG_FILE_NAME}.", status_code=404)
        return FileResponse(config_path, media_type="application/yaml", filename=CONFIG_FILE_NAME, headers=NO_CACHE)

    @router.get("/projects/{name}/download", response_class=FileResponse, responses={200: {"content": {"application/zip": {}}}})
    def download_project(name: str) -> FileResponse:
        project_folder = folder_in_use.store.open(name)
        descriptor, archive_name = tempfile.mkstemp(prefix="usc-download-", suffix=".zip")
        os.close(descriptor)
        try:
            with zipfile.ZipFile(archive_name, "w", zipfile.ZIP_DEFLATED) as archive:
                for file_path in sorted(project_folder.rglob("*")):
                    if file_path.is_file():
                        archive.write(file_path, Path(project_folder.name) / file_path.relative_to(project_folder))
        except BaseException:
            Path(archive_name).unlink(missing_ok=True)
            raise
        return FileResponse(archive_name, media_type="application/zip", filename=f"{project_folder.name}.zip",
                            background=BackgroundTask(Path(archive_name).unlink, missing_ok=True))

    return router
