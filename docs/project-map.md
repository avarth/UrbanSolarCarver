# Project Map

How the code is laid out, which parts may use which, and how to draw the current picture. The rules on this page are
checked by the tests, and the pictures are drawn from the code, so neither depends on this page being kept up to date.
What each file does is written at the top of the file itself.

## Repository root

```
UrbanSolarCarver/
├── src/urbansolarcarver/   Core Python package (the engine, the API, the CLI and the browser UI's service)
├── app/                    Source of the browser UI front-end (React, three.js)
├── configs/                YAML config templates (one per mode, a reference and an archetype example)
├── examples/               Example data, weather file, and a Python script that runs the stages
├── tests/                  Pytest suite (see Testing)
├── docs/                   MkDocs documentation source
│   └── publications/       The ReSBE 2026 paper (PDF, CC BY-NC-ND 4.0)
├── tools/                  Developer scripts (the maps below, repository state, reference check, lockfile, app test data, release app zip)
├── benchmarks/             Timing scripts
├── pyproject.toml          Package metadata, dependencies and the Python import rules
├── install/                setup_env.py (environment setup, GPU detection), requirements-lock.txt (the versions the tests
│                           last passed on), requirements-lock-hashed.txt (the same pins with every file's SHA-256) and
│                           requirements-linux-cu126/cu130-hashed.txt (the CUDA libraries torch needs on Linux)
├── setup-urbansolarcarver.bat    Windows setup from a release zip: uv, Python and packages in the folder (.sh for Linux)
├── start-urbansolarcarver.bat    Windows launcher of the browser app (.sh for Linux and macOS)
├── mkdocs.yml              Documentation site configuration
├── CHANGELOG.md            Release history
├── CITATION.cff            Citation metadata
├── CONTRIBUTING.md         Contribution guidelines
├── LICENSE                 AGPL-3.0
└── README.md               Project landing page
```

## The Python package in ten layers

The engine is in folders, and the introduction of each folder's `__init__.py` says what its files are for. Each folder and
loose file of `src/urbansolarcarver/` sits in one layer. A module may import from the layers below it, never from a
layer above. The layers, top first:

| Layer | What it holds |
|---|---|
| 1. Front end | `carver_cli` (the `usc` command) |
| 2. Browser UI service | `local_web_service/`: projects, criteria, studies and runs. `server.py` starts the service, and `request_handlers/` holds the functions that answer the app's requests, one file for each subject. The code that stores a project is in files of its own (see below) |
| 3. Requests | `engine_requests`: one entry point that runs a stage chain or a Simulate study for the service |
| 4. API | `api`: the public Python API (`run_pipeline`, `run_chain` and the stage functions) |
| 5. Stages | `api_core/` (preprocessing, thresholding, exporting, massing with its `massing_plan`, chains; `thresholding.py` runs its stage, `_threshold_shared.py` holds what every mode uses, `_threshold_performance.py` the weighted modes and `_threshold_view.py` the view mode) |
| 6. Envelope | `envelope/`: scoring and carving the maximum volume, the column rules, the performance and the view that are kept, `access_evaluation`, and `solar_check` (Simulate) |
| 7. Parts of the engine | `geometry/` (meshes, outlines, test points, floor plates, sites), `rays/` (voxels, rays and kernels, context, sky obstacles), `sun_and_sky/` (the sun, the sky patches, the cold period) and `typical_room/` (the typical building: its room, the simulated year, the sun through its windows and the weights file). None of the four uses another |
| 8. Engine basics | `session` (the values kept between runs) and `check_files` (the files of a Simulate study) |
| 9. Settings | `settings/`: config models and loading, the mode registry, the weather file reader |
| 10. Basics | `errors`, `run_context`, `compute_device`, `package_version`, `hash_constants` |

The exact list of modules in each layer is the `[tool.importlinter]` section of `pyproject.toml`. A second rule there
keeps the settings modules free of torch, Warp and the web server, so the CLI and the service can read configs without
starting the GPU stack. Four order the files of `envelope/`, `geometry/`, `settings/` and `typical_room/`, and one keeps the stages from using Simulate or the sites. Two more order the service: the files that store a project (table below) may not use the request handlers or
a file further down the table, and the handlers of one subject may not use those of another.

The service stores a project in these files. Each file may use the ones above it in this table, never one below. Files in the
same row do not use each other, except in the first row.

| File in `local_web_service/` | What it holds |
|---|---|
| `criteria.py`, `studies.py`, `site_input.py`, `context_blocks.py`, `view_features.py`, `test_surfaces.py` | the rules of each subject, which need no stored project |
| `projects.py` | the project folder, its lock, `project.json`, and the list, rename and delete of projects |
| `joined_files.py` | the joined mesh files that the engine reads |
| `project_config.py` | the settings and `config.yaml` |
| `project_location.py`, `surface_sets.py` | the location of the sun; the test surfaces |
| `criterion_changes.py`, `study_changes.py`, `site_changes.py`, `context_block_changes.py`, `view_feature_changes.py`, `input_file_changes.py`, `stored_files.py` | the changes to one subject; `stored_files.py` finds input files changed outside the app |
| `new_projects.py` | a new project, a project from an example, and the reset to it |

Except for `projects.py`, which has the class `ProjectStore`, these files hold functions that take the store first:
`criterion_changes.add_criterion(store, name, mode)`.

`tests/test_architecture.py` runs these rules with every test run (`lint-imports` from the repository gives the same
report). A new folder or loose file, or a new file in one of those four folders, must be added to a layer, or the test fails. An exception would be listed with
`ignore_imports` and a comment saying why; there is none today.

## The app

The app (`app/src/`) is organised in folders, in layers like the Python package. A file may import from its own folder
and from the layers below, not from a layer above and not from another folder of its own layer. Top first:

| Layer | Folders | What they hold |
|---|---|---|
| 1. Page | `App.tsx`, `main.tsx` | the top bar with the device status, then the start screen or the open project |
| 2. Workspace | `workspace/` | the start screen, the open project with its top bar and step list, the project dialogs, the result steps that put the screens together. `ProjectWorkspace.tsx` holds what the modes share; the panels (`InputsPanel.tsx`, `EnvelopePanel.tsx`), where links lead (`use_navigation.ts`), the drawing tools (`use_inputs_tools.tsx`) and what the 3D view shows in each mode (`view_of_mode.ts`) have files of their own |
| 3. Screens | `steps/`, `criteria/`, `simulate/`, `inspect/`, `view_features/` | the Design steps other than Criteria; the Criteria step (list, panel, mode, settings, carving rule, typical building); Simulate; Inspect; the Distant features section of Inputs (the list, the panel, the tools and the 3D view of the band) |
| 4. Shared parts | `common/` | what several screens use: the dialog frame, the floating window, menus, the input box, the run's state and progress, the test-surfaces box |
| 5. Settings | `settings_form/` | the settings fields and their state, the analysis settings (SettingsStep), the cold period |
| 6. Over the 3D view | `viewer_overlays/` | the 3D pane (`ViewerPane.tsx`), whose layers are built in one file for each group (`use_input_layers.ts`, `use_result_layers.ts`, `use_view_layers.ts`, `use_sky_layers.ts`, `use_study_layer.ts`, `use_inspect_layer.ts`); which layers show (`use_layer_choice.ts`); the menus, the legend, the compass |
| 7. Theme | `theme/` | colours and sizes (`tokens.css`), the panels' stylesheet (`panels.css`), light and dark |
| 8. 3D scene | `viewer/` | the three.js scene, its loaders and decoders; the band of distant features and its squares (`view_band.ts`, `view_squares.ts`) and the grey picture drawn on it (`skyline.ts`) |
| 9. Service client | `api_client/` | the typed client of the service, and the open project's session (token, project, failure handler) |
| 10. React helpers | `hooks/` | small hooks that import nothing of the app: a value kept while its key holds, the latest value for callbacks, state adjusted when a value changes |
| 11. Basics | `messages.ts`, `format_numbers.ts`, `modes.ts`, `stages.ts` | every text of the interface, numbers as it writes them, the modes' names, the steps' and stages' names |

`app/.dependency-cruiser.cjs` holds these layers (`LAYERS`) and the other rules, checked by `npm test` (the `deps`
script):

- no import cycles between files;
- no source file that nothing imports (helpers named `*_for_test` are for tests);
- source does not import test files, and the built app uses only the packages under `dependencies`;
- `api_client/` imports only itself and `messages.ts`;
- `viewer/` imports no React component.

Tests may import across the layers. A new folder must be added to `LAYERS`, or nothing checks it.

## Drawing the maps

```bash
python tools/draw_maps.py
```

writes into `build/maps/` (not kept in git):

- `python_layers.svg`: the seven layers with their modules and the number of imports between them;
- `app_folders.svg`: the app's folders with the number of imports between them; two folders that import each other
  would be joined in red.

`--modules` also draws every Python module (`python_modules.svg`, pydeps). It needs Graphviz
(`winget install Graphviz.Graphviz`), the dev extra and `npm install` in `app/`.

## What each file does

- **Python:** the docstring at the top of each module (a test checks that every module has one). The
  [API reference](api/index.md) renders those of the public modules.
- **App:** the comment at the top of each file.
- **The service's HTTP routes:** `app/src/api_client/generated_types.ts`, generated from the service by
  `npm run api-types` (which also writes the OpenAPI document `app/openapi.json`, not kept in git).
- **Tests:** the docstring of each test file; [Testing](testing.md) explains the tiers and the shared scenes.

## Configuration templates (`configs/`)

One YAML template per mode (`config_<mode>.yaml`), `REFERENCE_all_options.yaml` with every parameter described, and
`archetype_example.yaml`, a building archetype for `usc simulate-weights`. Start from the template of your mode and fill
in the paths.
