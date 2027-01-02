# Running the tests

The Python suite (about 3,340 tests in `tests/`) and the front-end suite (about 2,220 vitest tests in `app/`) run locally:
there is no CI, because the engine runs on the GPU and hosted runners have none. Tests marked `gpu` are skipped
automatically without CUDA.

Install the test dependencies once with `pip install -e .[dev]` (it includes pytest-xdist, which runs tests in
parallel with `-n`). Run the commands below from the repository root with the repository's environment active. In a
git worktree that has no environment of its own, put the worktree's sources first: `PYTHONPATH=src python -m pytest ...`
(in PowerShell, `$env:PYTHONPATH = "src"` once).

## Four tiers

Times are wall times on an 8-core / 16-thread AMD Zen 2 with an RTX 3060, measured 2026-12-25, each tier twice.

| Tier | When | Command | Tests | Time |
|---|---|---|---|---|
| 0 | While editing | `python -m pytest tests/test_floor_plates.py -m "not slow"` | | seconds |
| 1 | After every change | `python -m pytest -m "not slow" -n 8` | 3,029 | 100 s (99 and 105) |
| 2 | Before each commit | `python -m pytest -m "not sweep" -n 8` | 3,315 | 3 min (178 and 177 s) |
| 3 | Before merging | `python -m pytest -n 8` | 3,337 | 3 min 50 s (228 s) |

The whole suite without `-n` takes about 15 min (926 s on 2026-12-24).

When `app/` changed, also run the front-end checks of the same tier (see below): `npm test` takes about 60 s (vitest 37 s for
2,217 tests in 182 files, the dependency rules 4 s, ESLint 21 s) and `npm run build` about 20 s.

Every tier also checks the import rules of the [Project Map](project-map.md): `tests/test_architecture.py` for the
Python package (with `npm test`'s `deps` script for the app). `npm test` also runs ESLint (`npm run lint`,
`app/eslint.config.js`): the React hooks rules check effect dependencies and what components do during render, and a
line that sets a rule aside says why.

### Tier 0: the files you are editing

Run the test file of the module you are changing, or one test with `-k`:

```bash
python -m pytest tests/test_floor_plates.py -m "not slow"
python -m pytest tests/test_floor_plates.py -k end_wings
```

`--lf` runs only the tests that failed last time, which is quick after a fix. In `app/`:

```bash
npx vitest run src/criteria/ModeStep.test.tsx
```

### Tier 1: after every change

```bash
python -m pytest -m "not slow" -n 8
```

Leaves out the tests marked `slow`: end-to-end scenes, full-year simulations and sweeps. When
`app/` changed, in a second terminal at the same time:

```bash
cd app
npm test && npm run typecheck
```

### Tier 2: before each commit

```bash
python -m pytest -m "not sweep" -n 8
```

Everything except the tests marked `sweep`: the Monte Carlo seeds, the floor-plate sweep of angles and shapes, half of the
table of weighted scores against the reference (each mode still runs on two typologies before a commit), the example chains at
five shares each, and the year's simulation of each typical building example. When `app/` changed, rebuild the front end first:
the pytest run includes the test that compares `ui_static/build_info.json` with the sources. That hash covers every file under
`app/src`, the test files included, so a change to a test file alone also needs the rebuild.

```bash
cd app
npm test && npm run build
```

`npm run build` runs the type check before it writes `src/urbansolarcarver/ui_static/`.

### Tier 3: before merging

```bash
python -m pytest -n 8
```

The whole suite, sweeps included. From time to time, and before a release, run it without `-n`: a
serial run catches a test that only passes after another one has run. Also run, when they apply:

- after a change to the engine's numerics, the randomised Monte Carlo sweep: `python tests/montecarlo.py` (see its
  docstring for the options);
- before a release, the suite in a fresh install (see CONTRIBUTING.md, "Checking a fresh install").

## Markers

| Marker | Meaning | Left out by |
|---|---|---|
| `slow` | Takes seconds: end-to-end scenes, simulations | `-m "not slow"` |
| `sweep` | Exhaustive parameter sweeps and Monte Carlo seeds; always also `slow` | `-m "not sweep"` |
| `gpu` | Needs a CUDA GPU; skipped automatically without one | (automatic) |

Mark a new test `slow` when it takes more than about a second, and `sweep` when it repeats a check over many
parameter values that other tests already cover at a few chosen ones. `pyproject.toml` runs pytest with
`--strict-markers` (a misspelt marker is an error). Add `--durations=15` to a run to list its 15 slowest tests.
After the run, `tests/conftest.py` lists each test outside `slow` that took over 1 s; mark it `slow` or make it
faster. Under `-n 8` a test takes 1.6 to 1.9 times as long as on its own (measured 2026-12-24 over the whole suite), so a test
listed only in a parallel run may be fine on its own. One case of a parametrized test may stay in the fast tier on purpose, so the
check still runs after every change (the 101 m courtyard block of `tests/test_floor_plates.py`, 1.3 s).

An exact count in a test (panels, sample points, kept voxels of a packaged example) carries a comment on how to take
the new value after a deliberate change of the example files or of the code that produces it.

`tests/test_docs_references.py` runs `tools/check_references.py` on the docs: every route, backticked file and backticked
name a page gives must exist in the service or the code. Run the script itself to see the whole list.

`tests/test_architecture.py` runs Ruff with the rules in `pyproject.toml`: unused imports and variables, undefined names, syntax
errors, mutable defaults and comparisons whose result is thrown away. It finds mistakes and leaves style alone, and it does not
format. `ruff check . --fix` clears what it can fix itself.

## The environment of a front-end test file

`app/vite.config.ts` gives a test file a jsdom document, which costs vitest about two seconds a file, and runs the files on its
`threads` pool. A test file that needs no document says so in its first line:

```ts
// @vitest-environment node
```

76 of the 187 test files have it: pure functions, decoders, geometry. Give a new test file of that kind the line. A file that has it
fails at once with "document is not defined" when a later test needs the DOM: remove the line then. A test that needs only the
service's schema, modes and criterion keys takes them from `app/src/api_client/service_data_for_test.ts`;
`app/src/workspace/project_workspace_for_test.tsx` exports the same three but loads the whole workspace, which listens on `document`
as it is imported.

## Rules written in both languages

Five sets of rules exist in Python and again in TypeScript, because the app needs the answer at once, without asking the service: the
checks of a site's outline and heights, the figures of a study's result card, the flat piece of a surface picked in the view, the
name of a project, and the analysis period in words, which the run report writes too. One file of cases with the expected results holds
both to the same answer.

| Cases | Python | App |
|---|---|---|
| `tests/data/site_check_cases.json` | `check_site` (`sites.py`) and `site_reasons` (`local_web_service/site_input.py`) | `siteProblems` (`app/src/sites/site_geometry.ts`) |
| `tests/data/study_figure_cases.json` | `study_figures` (`local_web_service/study_figures.py`) | `app/src/simulate/study_card.ts` and `view_study_card.ts` |
| `tests/data/flat_piece_cases.json` | `flat_piece` (`local_web_service/picked_surfaces.py`) | `flatPieceFaces` (`app/src/viewer/context_pieces.ts`) |
| `tests/data/project_name_cases.json` | `new_project_name` (`local_web_service/project_names.py`) | `projectNameProblem` and `storedProjectName` (`app/src/workspace/ProjectDialogs.tsx`) |
| `tests/data/analysis_period_cases.json` | `_period_text` and `_time_basis_text` (`api_core/_reporting.py`) | `periodSummary` and `timeBasisChoices` (`app/src/messages.ts`) |

`tests/test_shared_cases.py` reads the five files; in the app, `shared_site_cases.test.ts`, `shared_figure_cases.test.ts`, `shared_flat_piece_cases.test.ts`,
`shared_project_name_cases.test.ts` and `shared_period_cases.test.ts` read one each.
After a deliberate change of a rule, change the case first: the tests of both sides fail until both follow. For a site a case gives the
number of reasons to refuse it, not their wording, which each side tests on its own.

## Keeping out of the user's folders

`tests/conftest.py` does this for every test, without a fixture to ask for:

- `no_real_home_folder` gives each test a home folder of its own (`HOME` and `USERPROFILE`), so no test reads or writes
  the user's `~/.urbansolarcarver` (the typical building library, the preferences) or
  `~/UrbanSolarCarver/projects`. A test that looks into the home folder asks for it by a `home_folder` fixture.
- `pytest_configure` pins Warp's kernel cache (`WARP_CACHE_PATH`) to its usual folder first: with the home folder
  moved, Warp would otherwise make a new cache in the working folder (an `NVIDIA` folder in the checkout) and compile
  every kernel again.
- `no_real_recycle_bin` removes what the local web service would send to the recycle bin.

`tests/test_isolation.py` checks the first two.

## Shared scenes and fakes

Before writing a scene or a fake of your own, use these.

| Where | What |
|---|---|
| `tests/conftest.py` | `tiny_cube_mesh` (a 10 m cube, z -5 to 5), `tiny_surface_mesh` (a 6 m quad 1 m under it, facing up), `tmp_mesh_files`, `example_epw_path`, `project_with_inputs`, `example_project_templates` |
| `tests/_stage_scene.py` | `cube_volume`, `surface_under_cube`, `cube_config` and `daylight_cube_config`: the same cube and surface as a validated daylight config on the CPU, the smallest scene that runs every stage; for stage plumbing, not for which voxels a mode carves (the surface looks straight up through the cube from any side) |
| `tests/_plot_scene.py` | `plot_scene`: a 12 x 12 x 18 m plot, a 10 m street and a 12 m neighbor whose south facade is the test surface and whose mass is the context, optionally turned by `north_deg`; `PlotScene.config(folder, mode, epw_path)` (1 m voxels, CPU) and `PlotScene.voxels` with `assert_carves_the_north_side`: which side a mode or stage carves, in about a second |
| `tests/_chain_scene.py` | a box with two facades, on which two chained criteria decide about different voxels |
| `tests/cases.py`, `tests/oracle.py`, `tests/montecarlo.py` | the typology scenes run end to end, an independent reference implementation, and the randomised sweep |
| `tests/local_web_test_support.py` | projects for the local web service (`add_project_with_inputs`, `box_bytes`), `FakeEngine` (writes run_chain's folders without computing), `FakeRecycleBin` |
| `tests/_cutoffs.py` | `cutoff_removing(preprocessing, score_share)`: a numeric threshold for a test that only needs a mask of a weighted mode, not the rule that finds the cutoff |
| `tests/_geometry.py` | `box_between(lo, hi)`: a box mesh from two corners |
| `tests/_epw.py` | `BUNDLED_EPW` and `resolve_epw` (a test that needs a weather file asks for `example_epw_path`, which skips without one) |
| `app/src/workspace/project_workspace_for_test.tsx` | `FakeService`, the service an open project talks to; `json<Reply>(body)` checks a reply against the service's type when given it |
| `app/src/workspace/chain_service_for_test.tsx`, `simulate_service_for_test.tsx` | the same for several criteria, and for Simulate |
| `app/src/viewer/fake_scene_for_test.ts` | `FakeViewerScene`, typed against `ViewerScene`'s public methods; it records what the pane asked it to draw |
| `app/src/api_client/project_session_for_test.tsx` | `inProjectSession(element)`: a hook or panel of an open project rendered without the workspace |
| `app/src/api_client/fake_websocket_for_test.ts` | a run's events |
| `app/src/viewer_overlays/render_for_test.tsx` | rendering with React's `act`; `click`, `press`, `type`, `typeAndLeave`, `byRole`, `accessibleName`; `settle()`, which waits until no reply is outstanding and nothing changed for two rounds (it throws, naming the unanswered requests, after 50 rounds; a reply a fake holds on purpose goes through `holdReply`); `addStyleSheetForTest` for computed styles |
| `app/src/api_client/service_data_for_test.ts` | the service's settings schema, modes and criterion keys as the app gets them (`SERVICE_SCHEMA`, `SERVICE_MODES`, `SERVICE_CRITERION_KEYS`, `serviceSchemaWith`, `serviceModes`), from a JSON snapshot written by `python tools/write_app_test_service_data.py`; `tests/test_local_web_api_types.py` fails when the snapshot or `generated_types.ts` no longer matches the service |

## Running in parallel

`-n 8` starts 8 worker processes and hands out tests to them; each worker pays 12 to 15 s of imports and collection
once (torch alone is 2.6 s). Eight workers give about four times the speed of one, not eight: the tests slow each other, whatever
they do. One torch thread per worker, 12 workers and 16 workers were measured on 2026-12-24 and none is faster. The first run after
the computer restarts reads torch and the CUDA libraries from a cold disk and takes about two and a half times as long (253 s for
tier 1): time a tier on its second run. `pyproject.toml` adds `--dist worksteal`: a worker that runs out of tests takes some from another's queue. With
the default scheduling, tests given out in a block (the eight Monte Carlo cases, 15 to 38 s each) kept one worker
busy for 210 s while the others had stopped at about 110 to 160 s; the whole suite took 235 s, with worksteal 188 s.
A test that runs over about 40 s still ends up alone at the end of the run: split it with `parametrize` so two workers
share it. Tests must not depend on one another or on a shared file: each uses its own `tmp_path`. The engine computes each
sky matrix in a temporary folder of its own, so workers computing sky matrices at the same time do not share
Ladybug's weather folder. When another checkout is testing on
the same machine at the same time, `-n 4` leaves it room.

No test may use a program installed on the computer that a user's computer would not have. `conftest.py`
(`no_radiance_of_this_computer`) hides an installed Radiance from every test: Ladybug's own SkyMatrix finds no gendaymtx,
and folders named radiance or ladybug leave PATH. The sky matrix runs pyradiance's gendaymtx (`tests/test_bundled_radiance.py`).
Before 0.12.2 every test here found the Radiance of Ladybug Tools, so Solar energy failed on every clean computer.
