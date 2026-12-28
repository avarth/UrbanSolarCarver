# Adding a setting or a mode

Where to write what, and which places no test reminds you of. The lists were made by adding one of each and running the
tests (December 2026). Keep the change small and run the tests of [tier 1](testing.md) after each step.

## A setting

Commit `b7700601` adds one (`max_study_points`) and is a good example to read beside this list.

| Step | Where | When you forget it |
|---|---|---|
| 1. The field, with its default, limits and a description in plain words | `UserConfig` in `pydantic_schemas.py` | |
| 2. The stage that reads it | one of the settings classes in `stage_settings.py` (`PreprocessingSettings`, `ThresholdingSettings`, `ExportingSettings`, `MassingSettings`), or `RunOptions` when it changes how a run computes and not its result | `test_stage_settings.py` fails |
| 3. When a change of it makes results out of date | `effective_values` of that class: leave the setting out where it has no effect | **No test.** Results are recomputed for nothing |
| 4. If only some modes read it | `extra_params` of those modes in `mode_registry.py`, and the same list in `app/src/settings_form/engine_modes.ts` | `engine_modes.test.ts` fails |
| 5. If all criteria of a project share it | A setting that only some modes read, or that thresholding reads, belongs to each criterion; every other one is shared. An exception goes in `chain_config.py` (`SHARED_MODE_SETTINGS`, `CRITERION_KEYS`) | **No test.** |
| 6. Its label, unit, help and place in the app | `app/src/settings_form/setting_presentation.json`, with a slider if it is a decimal number with limits; or `NOT_IN_THE_FORM` in `test_local_web_packaging.py` if the app does not show it | `test_local_web_packaging.py` fails |
| 7. If a check ties it to another setting | a validator of `UserConfig` that raises `SettingsCheckError` with the settings it is about, so the app marks their fields. With a `code`, the app says it in its own words: `WORDING_BY_CODE` in `app/src/settings_form/engine_errors.ts` | `engine_errors.test.ts` fails for a code without a sentence |
| 8. The schema the app tests read | run `tools/write_app_test_service_data.py` | `test_local_web_api_types.py` fails |
| 9. The reference configuration | `configs/REFERENCE_all_options.yaml` | **No test.** |
| 10. The documentation and `CHANGELOG.md` | the page of the feature | **No test.** |

Then write the test that matters most: the setting changes the result it is meant to change, and nothing else.

## A mode

First decide its kind (`score_kind`). A **weighted** mode gives each patch of the sky a weight, and a voxel's score is what it
blocks. It reuses the ray tracing, the performance to keep and most of the reports. A **violation count** mode counts blocked
rays and needs a carving function of its own.

### In the engine

| Step | Where | When you forget it |
|---|---|---|
| 1. Its description | a `ModeSpec` in `MODES` (`mode_registry.py`) and its name in the app in `MODE_LABELS` | `test_modes.py` and `test_local_web_criteria.py` fail |
| 2. Weighted: the weight of each sky patch | a branch in `scoring.get_weights` | **No test.** A run stops with "unsupported mode" |
| 3. Weighted: what "performance" means | `performance_patch_values` in `performance_measure.py` | **No test.** A run stops with "does not weigh the sky patches" |
| 4. Violation count: the carving function | a branch in `_compute_raw_scores_and_ray_drop` (`api_core/preprocessing.py`), and `has_performance_measure` in `stage_settings.py` stays false | **No test.** A run stops with "no carver wired" |
| 5. The study Simulate offers for it | `DEFAULT_CHECK_METRIC` in `check_settings.py`, and a new metric in `CHECK_METRICS` if none fits | **No test.** A run stops with a `KeyError`. If two modes share a metric, `test_local_web_studies.py` fails, because a study is no longer named after one mode |
| 6. Its rows in the run report | the list of settings in `api_core/_reporting.py` | **No test.** The report leaves its settings out |
| 7. The texts that list the modes | the descriptions of `mode` and `max_slope_deg` in `pydantic_schemas.py` | `test_schemas.py` fails for `max_slope_deg` only |

Then search the package for the name of the mode most like yours (`"daylight"` for a weighted one): some modules treat a
single mode differently, and yours may need the same.

### In the app

| Step | Where |
|---|---|
| 1. Its tile: name, line, tooltip | `app/src/mode_tiles.json`, and its symbol in `criteria/ModeTileSymbols.tsx` |
| 2. The settings it reads | `settings_form/engine_modes.ts`, and the `modes` and `essential` lists in `settings_form/setting_presentation.json` |
| 3. What its scores and weights are called | `SCORE_OF_MODE` and `SKY_PATCH_WEIGHT_OF_MODE` in `messages.ts` |

A setting shown for the other weighted modes, such as Performance to keep, does not appear for the new one until step 2
lists it.

### Around it

- `configs/config_<mode>.yaml`, and its name in `test_example_configs_agree_with_the_starting_values` (`tests/test_modes.py`).
- [Carving Modes](modes.md), with the reference its physics comes from, and `CHANGELOG.md`.
- Tests that list the modes by hand on purpose, so that you look at each: `test_modes.py`, `test_score_units.py`,
  `test_sky_sub_rays.py`, `test_schemas.py` and `tests/_cutoffs.py` (`SKY_PATCH_MODES`).
- **A run from start to end.** Steps 2 to 4 above are found only by carving. `PlotScene` in `tests/_plot_scene.py` does it in
  about a second and says which side was carved.
