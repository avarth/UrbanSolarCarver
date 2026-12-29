import { useReducer } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { ApiError, type FieldErrorReply } from "../api_client/client";
import { SERVICE_CRITERION_KEYS as CRITERION_KEYS, SERVICE_SCHEMA, serviceModes } from "../api_client/service_data_for_test";
import { formReducer, initialFormState, type FormState } from "./form_state";
import { gridLineOf, roughDuration, SettingField } from "./SettingField";
import { settingView } from "./presentation";
import { click, renderForTest, type, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import type { SaveOutcome } from "./form_state";
import {
  placeOfSetting, placeTitleOf, runAnalysisAfterSaving, runAnalysisBlocker, runAnalysisBlockOf, SaveFailureNotice, saveFailureTextOf, SettingsStep, SettingsToFix, settingsToFixByPlace, settingsToFixCount,
  type RunAnalysisConditions,
} from "./SettingsStep";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const SCHEMA = SERVICE_SCHEMA;
const MODES = serviceModes("time-based");
const PLAN_WITHIN_BUDGET = { resolution: 62, voxel_size: 1, total_voxels: 238328, extent: 62, budget_voxels: 500000000 };
const PLAN_OVER_BUDGET = { resolution: 884, voxel_size: 0.06, total_voxels: 690807104, extent: 53, budget_voxels: 500000000 };

function form(gridPlan = PLAN_WITHIN_BUDGET): FormState {
  return initialFormState({ schema: SCHEMA, modes: MODES, settings: { mode: "time-based" }, gridPlan });
}

function rejected(fieldErrors: FieldErrorReply[], gridPlan: typeof PLAN_OVER_BUDGET | null = null): FormState {
  return formReducer(form(), { type: "save_rejected", reply: { field_errors: fieldErrors, grid_plan: gridPlan } });
}

/** The conditions of the Run analysis pinned in Criteria; the messages for no field of *form* are the project settings'. */
function conditions(overrides: Partial<Omit<RunAnalysisConditions, "form">> & { form?: FormState } = {}): RunAnalysisConditions {
  const shown = overrides.form ?? form();
  return { runActive: false, maxVolumeFiles: 1, testSurfaceFiles: 2, modeNeedsWeatherFile: true, hasWeatherFile: true, form: shown,
           stepErrorsByPlace: { project_settings: shown.stepErrors }, warmUpState: "ready", criterionKeys: CRITERION_KEYS, shownIn: "criteria", ...overrides };
}

test("with sites as the way in, Run analysis asks for a site, not a maximum volume file", () => {
  expect(runAnalysisBlocker(conditions({ maxVolumeFiles: 0, testSurfaceFiles: 0, maxVolumeFromSites: true })))
    .toBe("Draw a site and choose test surfaces to run the analysis");
  expect(runAnalysisBlocker(conditions({ maxVolumeFiles: 0, testSurfaceFiles: 0 }))).toBe("Add a maximum volume and choose test surfaces to run the analysis");
});

test("Run analysis says what blocks it, in order: a run, the inputs, the weather file, a setting, the warm-up", () => {
  expect(runAnalysisBlocker(conditions())).toBeNull();
  expect(runAnalysisBlocker(conditions({ warmUpState: "cpu" }))).toBeNull();
  expect(runAnalysisBlocker(conditions({ warmUpState: "failed" }))).toBeNull();
  expect(runAnalysisBlocker(conditions({ runActive: true, testSurfaceFiles: 0 }))).toBe("A run is in progress");
  expect(runAnalysisBlocker(conditions({ testSurfaceFiles: 0, hasWeatherFile: false }))).toBe("Choose test surfaces to run the analysis");
  expect(runAnalysisBlocker(conditions({ maxVolumeFiles: 0 }))).toBe("Add a maximum volume to run the analysis");
  expect(runAnalysisBlocker(conditions({ hasWeatherFile: false, warmUpState: "running" }))).toBe("Add a weather file in Inputs to run this mode");
  expect(runAnalysisBlocker(conditions({ hasWeatherFile: false, modeNeedsWeatherFile: false }))).toBeNull();
  expect(runAnalysisBlocker(conditions({ form: rejected([{ field: "voxel_size", message: "too many voxels" }], PLAN_OVER_BUDGET) })))
    .toBe("Fix the voxel size in Project settings to run the analysis");
  expect(runAnalysisBlocker(conditions({ form: rejected([{ field: "end_day", message: "no such day" }]) })))
    .toBe("Fix the analysis period to run the analysis");
  expect(runAnalysisBlocker(conditions({ form: rejected([{ field: null, message: "ray_batch_size must be larger than voxel_size", settings: ["ray_batch_size", "voxel_size"] }]) })))
    .toBe("Fix the rays per batch in Project settings to run the analysis");
  expect(runAnalysisBlocker(conditions({ form: rejected([{ field: null, message: "the settings do not fit together" }]) })))
    .toBe("Fix the settings in Project settings to run the analysis");
  expect(runAnalysisBlocker(conditions({ warmUpState: "running" }))).toBe("Waiting for the GPU to be ready");
  expect(runAnalysisBlocker(conditions({ warmUpState: null }))).toBe("Waiting for the GPU to be ready");
});

test("a grid over the budget: the voxel count, the budget and the size to use, in bold, under an outlined Voxel size", () => {
  rendered = renderForTest(<SettingsStep form={rejected([{ field: "voxel_size", message: "The voxel grid would have 884^3 voxels" }], PLAN_OVER_BUDGET)}
                                         onChange={() => {}} disabledReason={null} />);
  const error = rendered.container.querySelector(".setting-error")!;
  expect(error.textContent).toBe("This grid would have 884 voxels per side, 690\u202f807\u202f104 in total. The analysis can handle up to 500\u202f000\u202f000. Use 0.07\u00a0m or more.");
  expect(error.querySelector("strong")!.textContent).toBe("Use 0.07\u00a0m or more.");
  expect(error.querySelector("svg")).not.toBeNull();
  const voxelSize = [...rendered.container.querySelectorAll(".setting-field")].find((field) => field.textContent!.startsWith("Voxel size"))!;
  expect(voxelSize.querySelector("input")!.getAttribute("aria-invalid")).toBe("true");
  // No grid line: only the sample spacing line stays.
  expect([...rendered.container.querySelectorAll(".setting-note")].map((note) => note.textContent)).toEqual(["Test surfaces sampled every 0.5 m"]);
});

test("a message that names no setting is shown for the step; during a run the fields are disabled with the reason", () => {
  rendered = renderForTest(<SettingsStep form={rejected([{ field: null, message: "the settings do not fit together" }])} onChange={() => {}}
                                         disabledReason="A run is in progress" />);
  expect(rendered.container.querySelector(".step-error")!.textContent).toBe("The settings do not fit together");
  expect(rendered.container.textContent).toContain("A run is in progress");
  const fields = [...rendered.container.querySelectorAll<HTMLInputElement>("input")];
  expect(fields.length).toBeGreaterThan(0);
  expect(fields.every((field) => field.disabled)).toBe(true);
});

test("a project whose stored grid is over the budget opens with Voxel size to fix and Run analysis blocked", () => {
  const opened = form(PLAN_OVER_BUDGET);
  expect(settingsToFixCount(opened)).toBe(1);
  expect(runAnalysisBlocker(conditions({ form: opened }))).toBe("Fix the voxel size in Project settings to run the analysis");
  rendered = renderForTest(<SettingsStep form={opened} onChange={() => {}} disabledReason={null} />);
  expect(rendered.container.querySelector(".setting-error strong")!.textContent).toBe("Use 0.07\u00a0m or more.");
});

test("a save that failed without field errors is said in the panel with Save again; a stopped engine or lost token is left to the overlay", () => {
  expect(saveFailureTextOf(null)).toBeNull();
  expect(saveFailureTextOf(new TypeError("Failed to fetch"))).toBeNull();
  expect(saveFailureTextOf(new ApiError(401, { detail: "The access token is missing or wrong." }))).toBeNull();
  expect(saveFailureTextOf(new ApiError(409, { detail: "A run of project 'p' is active.", run_active: true })))
    .toEqual({ reason: "A run of this project is in progress, perhaps in another tab.", advice: "Save again once it has ended." });
  expect(saveFailureTextOf(new ApiError(409, { detail: "The file changed." })))
    .toEqual({ reason: "The file changed.", advice: "Save again, or start a run, which saves the settings first." });
  expect(saveFailureTextOf(new ApiError(500, "Internal Server Error")))
    .toEqual({ reason: null, advice: "Save again, or start a run, which saves the settings first." });
  expect(saveFailureTextOf(new ApiError(422, { detail: [{ loc: ["body", "values"], msg: "Field required" }] }))!.reason).toBeNull();

  const onSaveAgain = vi.fn();
  rendered = renderForTest(<SaveFailureNotice text={saveFailureTextOf(new ApiError(409, { detail: "x", run_active: true }))!} onSaveAgain={onSaveAgain} />);
  const notice = rendered.container.querySelector("[role=alert]")!;
  expect(notice.textContent).toBe("The last change to the settings was not saved." +
    "A run of this project is in progress, perhaps in another tab. Save again once it has ended.Save again");
  click(notice.querySelector("button")!);
  expect(onSaveAgain).toHaveBeenCalledOnce();
});

test("Run analysis starts the run only after the waiting change was saved, or when nothing waited", async () => {
  for (const [outcome, starts] of [["saved", true], ["none", true], ["refused", false], ["failed", false], ["overtaken", false]] as [SaveOutcome, boolean][]) {
    const startRun = vi.fn();
    expect(await runAnalysisAfterSaving(async () => outcome, startRun)).toBe(starts);
    expect(startRun).toHaveBeenCalledTimes(starts ? 1 : 0);
  }
});

test("an error of the whole config outlines the settings it names, opens their fold, and leaves the grid line under Voxel size", () => {
  const fieldOf = (label: string) => [...rendered!.container.querySelectorAll(".setting-field")].find((field) => field.textContent!.startsWith(label))!;
  const crossFieldError = { field: null, message: "ray_batch_size (1) must be larger than voxel_size (1 m)", settings: ["ray_batch_size", "voxel_size"] };
  // A refusal of the stored voxel size (another setting changed): the grid line is the one of that voxel size.
  rendered = renderForTest(<SettingsStep form={rejected([crossFieldError])} onChange={() => {}} disabledReason={null} />);
  expect(rendered.container.querySelector(".step-error")).toBeNull();
  expect(fieldOf("Voxel size").querySelector("input")!.getAttribute("aria-invalid")).toBe("true");
  expect(fieldOf("Voxel size").querySelector(".setting-error")!.textContent).toContain("must be larger than voxel size");
  expect(fieldOf("Voxel size").querySelector(".setting-note")!.textContent).toBe("62 voxels per side, 238 328 in total");
  expect(fieldOf("Rays per batch").querySelector("input")!.getAttribute("aria-invalid")).toBe("true");
  // A refused voxel size: the line says it is the grid of the voxel size last saved.
  const refusedVoxelSize = formReducer(formReducer(form(), { type: "values_changed", values: { voxel_size: 0.5 } }),
    { type: "save_rejected", reply: { field_errors: [crossFieldError], grid_plan: null } });
  rendered.rerender(<SettingsStep form={refusedVoxelSize} onChange={() => {}} disabledReason={null} />);
  expect(fieldOf("Voxel size").querySelector(".setting-note")!.textContent)
    .toBe("Grid at the saved voxel size of 1 m: 62 voxels per side, 238 328 in total");
});

test("the settings to fix are counted by the step whose field holds them; messages for no field count where their form's settings are", () => {
  const criterion = rejected([{ field: "max_slope_deg", message: "Input should be greater than 0" },
                              { field: "start_day", message: "a" }, { field: "end_day", message: "b" },
                              { field: null, message: "the settings do not fit together" }]);
  const shared = rejected([{ field: "voxel_size", message: "too many voxels" }, { field: "min_plate_dimension", message: "Input should be greater than 0" }]);
  // The period and the slope limit (one each) and the message for no field are the criterion's; the voxel size is the project settings'.
  expect(settingsToFixByPlace(shared, criterion, CRITERION_KEYS)).toEqual({ criteria: 3, project_settings: 1, develop: 1 });
  expect(settingsToFixByPlace(criterion, form(), CRITERION_KEYS)).toEqual({ criteria: 2, project_settings: 1 });
  expect(settingsToFixCount(criterion)).toBe(3);
  // A field error and a message for no field are one setting to fix each.
  expect(settingsToFixCount(rejected([{ field: "voxel_size", message: "a" }, { field: null, message: "b" }]))).toBe(2);
});

test("a step that cannot be used yet still shows its settings to fix, so they can be fixed", () => {
  const state = rejected([{ field: "max_slope_deg", message: "Input should be greater than 0" }]);
  const onChange = vi.fn();
  rendered = renderForTest(<SettingsToFix step="carving" form={state} onChange={onChange} disabledReason={null} />);
  const field = rendered.container.querySelector<HTMLElement>('[data-setting="max_slope_deg"]')!;
  expect(field.querySelector(".setting-error")!.textContent).toBe("Input should be greater than 0");
  expect(rendered.container.querySelectorAll(".setting-field")).toHaveLength(1);
  rendered.rerender(<SettingsToFix step="envelope_and_massing" form={state} onChange={onChange} disabledReason={null} />);
  expect(rendered.container.querySelector(".setting-field")).toBeNull();
});

const REMOVED_RULE = { field: "threshold", message: "any words", code: "threshold_method_removed", settings: ["threshold"], values: { method: "headtail" } };
const REMOVED_RULE_TEXT = "The carving rule stored for this criterion no longer exists. Set a performance to keep to replace it.";

/** A Daylight criterion whose stored rule the engine refused. */
function withRemovedRule(): FormState {
  const opened = initialFormState({ schema: SCHEMA, modes: serviceModes("daylight"), settings: { mode: "daylight", threshold: { method: "headtail" } }, gridPlan: null });
  return formReducer(opened, { type: "save_rejected", reply: { field_errors: [REMOVED_RULE], grid_plan: null } });
}

test("a refused carving rule of a weighted criterion never carved is fixed in its performance to keep, which is empty and replaces the rule", () => {
  const onChange = vi.fn();
  rendered = renderForTest(<SettingsToFix step="carving" form={withRemovedRule()} onChange={onChange} disabledReason={null} />);
  const fields = rendered.container.querySelectorAll<HTMLElement>(".setting-field");
  expect([...fields].map((field) => field.dataset.setting)).toEqual(["performance_kept"]);
  expect(fields[0].querySelector(".setting-error")!.textContent).toBe(REMOVED_RULE_TEXT);
  const input = fields[0].querySelector<HTMLInputElement>("input[inputmode]")!;
  expect(input.disabled).toBe(false);
  expect(input.value).toBe("");                    // the mode's 70 % is not what the criterion carves by
  type(input, "60");
  expect(onChange).toHaveBeenLastCalledWith({ threshold: null, performance_kept: 0.6 });
  expect(runAnalysisBlocker(conditions({ form: withRemovedRule() }))).toBe("Fix the performance to keep to run the analysis");
});

test("under the settings to fix, a performance to keep that the engine refused is shown as it was typed", () => {
  const opened = initialFormState({ schema: SCHEMA, modes: serviceModes("daylight"), settings: { mode: "daylight", performance_kept: 1.5 }, gridPlan: null });
  const refusedShare = formReducer(opened, { type: "save_rejected", reply: { field_errors: [{ field: "performance_kept", message: "Input should be less than or equal to 1" }], grid_plan: null } });
  rendered = renderForTest(<SettingsToFix step="carving" form={refusedShare} onChange={vi.fn()} disabledReason={null} />);
  expect(rendered.container.querySelector<HTMLInputElement>('[data-setting="performance_kept"] input[inputmode]')!.value).toBe("150");
});

test("a setting to fix in another place is named with that place under the run button, which can lead there", () => {
  const slopeRefused = rejected([{ field: "max_slope_deg", message: "Input should be greater than 0" }]);
  expect(runAnalysisBlockOf(conditions({ form: slopeRefused }))).toEqual({ reason: "Fix the steepest slope of the envelope to run the analysis", settingsElsewhere: null });
  const voxelSizeRefused = rejected([{ field: "voxel_size", message: "too many voxels" }], PLAN_OVER_BUDGET);
  expect(runAnalysisBlockOf(conditions({ form: voxelSizeRefused })))
    .toEqual({ reason: "Fix the voxel size in Project settings to run the analysis", settingsElsewhere: "project_settings" });
  const marginRefused = rejected([{ field: "min_plate_dimension", message: "Input should be greater than 0" }]);
  expect(runAnalysisBlockOf(conditions({ form: marginRefused })))
    .toEqual({ reason: "Fix the grid module in Develop to run the analysis", settingsElsewhere: "develop" });
  expect(runAnalysisBlockOf(conditions({ runActive: true }))).toEqual({ reason: "A run is in progress", settingsElsewhere: null });
  // The weather file is in Inputs, with the location: its reasons lead there
  expect(runAnalysisBlockOf(conditions({ hasWeatherFile: false })))
    .toEqual({ reason: "Add a weather file in Inputs to run this mode", settingsElsewhere: "inputs" });
  expect(runAnalysisBlockOf(conditions({ hasWeatherFile: false, modeNeedsWeatherFile: false, otherCriterionNeedingWeatherFile: "Sun on roofs" })))
    .toEqual({ reason: "Add a weather file in Inputs to run Sun on roofs", settingsElsewhere: "inputs" });
});

test("a mode that reads only the sun's position asks for the location, the other weather modes for the weather file", () => {
  const sunHours = { modeSunPositionOnly: true, hasWeatherFile: false, hasLocation: false };
  expect(runAnalysisBlockOf(conditions(sunHours)))
    .toEqual({ reason: "Set the location in Inputs to run this mode", settingsElsewhere: "inputs" });
  expect(runAnalysisBlocker(conditions({ ...sunHours, shownCriterionName: "Sun hours on roofs" }))).toBe("Set the location in Inputs to run Sun hours on roofs");
  // A typed location is enough without a weather file; a weather file brings its location
  expect(runAnalysisBlocker(conditions({ ...sunHours, hasLocation: true, warmUpState: "running" }))).toBe("Waiting for the GPU to be ready");
  expect(runAnalysisBlocker(conditions({ ...sunHours, hasWeatherFile: true, hasLocation: true, warmUpState: "ready" }))).toBeNull();
  // Solar energy keeps asking for the file, whatever the location
  expect(runAnalysisBlocker(conditions({ hasWeatherFile: false, hasLocation: true, shownCriterionName: "Solar energy on roofs" })))
    .toBe("Add a weather file in Inputs to run Solar energy on roofs");
  // Another criterion that is on
  const otherSunHours = { modeNeedsWeatherFile: false, otherCriterionNeedingWeatherFile: "Sun hours", otherCriterionSunPositionOnly: true };
  expect(runAnalysisBlocker(conditions({ ...otherSunHours, hasWeatherFile: false, hasLocation: false }))).toBe("Set the location in Inputs to run Sun hours");
  expect(runAnalysisBlocker(conditions({ ...otherSunHours, hasWeatherFile: false, hasLocation: true, warmUpState: "ready" }))).toBeNull();
});

test("with several criteria the reasons Criteria gives about the shown criterion name it", () => {
  const named = { shownIn: "criteria" as const, shownCriterionName: "Daylight on roofs" };
  expect(runAnalysisBlocker(conditions({ ...named, testSurfaceFiles: 0 }))).toBe("Choose test surfaces for Daylight on roofs to run the analysis");
  expect(runAnalysisBlocker(conditions({ ...named, hasWeatherFile: false }))).toBe("Add a weather file in Inputs to run Daylight on roofs");
  const slopeRefused = rejected([{ field: "max_slope_deg", message: "Input should be greater than 0" }]);
  expect(runAnalysisBlocker(conditions({ ...named, form: slopeRefused }))).toBe("Fix the steepest slope of the envelope of Daylight on roofs to run the analysis");
  const criterionMessage = { stepErrorsByPlace: { project_settings: [], criteria: ["the settings do not fit together"] } };
  expect(runAnalysisBlocker(conditions({ ...named, ...criterionMessage }))).toBe("Fix the settings of Daylight on roofs to run the analysis");
  // A shared setting is named with its place, as with one criterion: it belongs to no criterion.
  const voxelSizeRefused = rejected([{ field: "voxel_size", message: "too many voxels" }], PLAN_OVER_BUDGET);
  expect(runAnalysisBlocker(conditions({ ...named, form: voxelSizeRefused }))).toBe("Fix the voxel size in Project settings to run the analysis");
});

test("a message for no field is told as above in its own step, and with the place's name in the other", () => {
  const criterionMessage = { stepErrorsByPlace: { project_settings: [], criteria: ["the settings do not fit together"] } };
  expect(runAnalysisBlocker(conditions(criterionMessage))).toBe("Fix the settings above to run the analysis");
  const sharedMessage = { stepErrorsByPlace: { project_settings: ["the grid does not fit"], criteria: [] } };
  expect(runAnalysisBlockOf(conditions(sharedMessage)))
    .toEqual({ reason: "Fix the settings in Project settings to run the analysis", settingsElsewhere: "project_settings" });
});

test("a setting whose inputs are missing is left out, or greyed out with the reason in the project settings", () => {
  const shared = (name: string) => !CRITERION_KEYS.has(name);
  rendered = renderForTest(<SettingsStep form={form()} onChange={() => {}} disabledReason={null} settingShown={shared} />);
  expect(rendered.container.querySelector('[data-setting="context_blocks_rays"]')).toBeNull();
  rendered.rerender(<SettingsStep form={form()} onChange={() => {}} disabledReason={null} settingShown={shared} withoutInputs="disabled" />);
  const contextSwitch = rendered.container.querySelector<HTMLElement>('[data-setting="context_blocks_rays"]')!;
  expect(contextSwitch.querySelector<HTMLInputElement>("input")!.disabled).toBe(true);
  expect(contextSwitch.querySelector(".setting-note")!.textContent).toBe("Add context or terrain in Inputs to use this.");
  rendered.rerender(<SettingsStep form={form()} onChange={() => {}} disabledReason={null} settingShown={shared} withoutInputs="disabled" inputRoles={["context"]} />);
  expect(rendered.container.querySelector<HTMLInputElement>('[data-setting="context_blocks_rays"] input')!.disabled).toBe(false);
  expect(rendered.container.querySelector('[data-setting="context_blocks_rays"] .setting-note')).toBeNull();
});

test("the project settings draw the shared settings and a criterion's panel its own, by the criterion keys", () => {
  rendered = renderForTest(<SettingsStep form={form()} onChange={() => {}} disabledReason={null} settingShown={(name) => !CRITERION_KEYS.has(name)} />);
  expect(rendered.container.querySelector('[data-setting="voxel_size"]')).not.toBeNull();
  expect(rendered.container.querySelector('[data-setting="start_month"]')).toBeNull();
  rendered.rerender(<SettingsStep form={form()} onChange={() => {}} disabledReason={null} settingShown={(name) => CRITERION_KEYS.has(name)} />);
  expect(rendered.container.querySelector('[data-setting="voxel_size"]')).toBeNull();
  expect(rendered.container.querySelector('[data-setting="start_month"]')).not.toBeNull();
});

/** The Settings step over the form the app holds, every change going to it as the app's onChange does. */
function SettingsStepWithItsForm({ start }: { start: FormState }) {
  const [state, dispatch] = useReducer(formReducer, start);
  return <SettingsStep form={state} onChange={(values) => dispatch({ type: "values_changed", values })} disabledReason={null} />;
}

const fieldNamed = (setting: string) => rendered!.container.querySelector<HTMLElement>(`[data-setting="${setting}"]`)!;
const notesUnder = (setting: string) => [...fieldNamed(setting).querySelectorAll(".setting-note")].map((note) => note.textContent);

test("under Voxel size a quiet line gives the sample spacing the engine uses, half the voxel size; there is no field for it", () => {
  rendered = renderForTest(<SettingsStepWithItsForm start={form()} />);
  expect(notesUnder("voxel_size")).toEqual(["62 voxels per side, 238\u202f328 in total", "Test surfaces sampled every 0.5\u00a0m"]);
  type(fieldNamed("voxel_size").querySelector<HTMLInputElement>("input[inputmode]")!, "0.25");
  expect(notesUnder("voxel_size")[1]).toBe("Test surfaces sampled every 0.125\u00a0m");
  expect(rendered.container.querySelector('[data-setting="grid_step"]')).toBeNull();
  expect(fieldNamed("voxel_size").querySelector("[role='status']")).toBeNull();      // nothing is lowered any more, so nothing to announce
});

test("the mesh formats offered are those of the schema; one without a name of its own is shown in capitals", () => {
  const start = form(), { final_mesh_format } = start.schemaProperties;
  const schemaProperties = { ...start.schemaProperties, final_mesh_format: { ...final_mesh_format, enum: ["ply", "obj", "fbx"] } };
  rendered = renderForTest(<SettingField view={settingView("final_mesh_format", start.mode)} form={{ ...start, schemaProperties }} onChange={() => {}} />);
  expect([...rendered.container.querySelectorAll("input")].map((input) => input.value)).toEqual(["ply", "obj", "fbx"]);
  expect(rendered.container.textContent).toContain("FBX");
});

test("the sample spacing is the share of the voxel size that the schema gives", () => {
  const start = form(), { grid_step } = start.schemaProperties;
  rendered = renderForTest(<SettingsStepWithItsForm start={{ ...start, schemaProperties: { ...start.schemaProperties, grid_step: { ...grid_step, automatic_voxels: 0.25 } } }} />);
  expect(notesUnder("voxel_size")[1]).toBe("Test surfaces sampled every 0.25\u00a0m");
});

test("the line keeps its place under an over-budget voxel size, and before the grid is planned", () => {
  rendered = renderForTest(<SettingsStep form={form(PLAN_OVER_BUDGET)} onChange={() => {}} disabledReason={null} />);
  expect(notesUnder("voxel_size")).toEqual(["Test surfaces sampled every 0.5\u00a0m"]);
  rendered.rerender(<SettingsStep form={initialFormState({ schema: SCHEMA, modes: MODES, settings: { mode: "time-based" }, gridPlan: null })}
                                  onChange={() => {}} disabledReason={null} />);
  expect(notesUnder("voxel_size")).toEqual(["Test surfaces sampled every 0.5\u00a0m"]);
});

test("a project with context shows Account for context blocking, on by default, and changing it reaches onChange", () => {
  const withSwitch = initialFormState({ schema: SCHEMA, modes: MODES, settings: { mode: "time-based" }, gridPlan: PLAN_WITHIN_BUDGET });
  const onChange = vi.fn();
  rendered = renderForTest(<SettingsStep form={withSwitch} onChange={onChange} disabledReason={null} inputRoles={["context"]} />);
  const field = [...rendered.container.querySelectorAll<HTMLElement>(".setting-field")]
    .find((candidate) => candidate.textContent!.startsWith("Account for context blocking"))!;
  const box = field.querySelector<HTMLInputElement>("input[type=checkbox]")!;
  expect(box.checked).toBe(true);
  click(box);
  expect(onChange).toHaveBeenLastCalledWith({ context_blocks_rays: false });
  rendered.unmount();
  rendered = renderForTest(<SettingsStep form={withSwitch} onChange={() => {}} disabledReason={null} />);
  expect(rendered.container.textContent).not.toContain("Account for context blocking");
});

test("an edge strip left from Night cooling is said in the other weighted modes, which read it", () => {
  const withStrip = (mode: string, edge_taper: number) => initialFormState({ schema: SCHEMA, modes: [...MODES, ...["daylight", "radiative_cooling"].map((name) => ({ ...MODES[0], name, score_kind: "weighted_sum" as const }))],
                                                                             settings: { mode, edge_taper }, gridPlan: null });
  rendered = renderForTest(<SettingsStep form={withStrip("daylight", 2)} onChange={() => {}} disabledReason={null} />);
  expect(rendered.container.textContent).toContain("Lower weight near edges (2 m, set in Night cooling) applies here too.");
  rendered.rerender(<SettingsStep form={withStrip("daylight", 0)} onChange={() => {}} disabledReason={null} />);
  expect(rendered.container.textContent).not.toContain("The edge strip");
  rendered.rerender(<SettingsStep form={withStrip("radiative_cooling", 2)} onChange={() => {}} disabledReason={null} />);
  expect(rendered.container.textContent).not.toContain("The edge strip");    // its own field shows it
});

test("after a run the grid line gives the time its scoring took, and a rough time when the grid has another size", () => {
  expect(gridLineOf(form())).toBe("62 voxels per side, 238 328 in total");          // no run yet: the grid alone
  const lastRun = { last_scoring_seconds: 4.8, last_scoring_voxels: 238328 };
  expect(gridLineOf(form({ ...PLAN_WITHIN_BUDGET, ...lastRun })))
    .toBe("62 voxels per side, 238 328 in total. The last analysis took 4.8 s");
  const halfTheVoxelSize = { resolution: 124, voxel_size: 1, total_voxels: 124 ** 3, extent: 62, budget_voxels: 500000000 };
  expect(gridLineOf(form({ ...halfTheVoxelSize, ...lastRun })))
    .toBe("124 voxels per side, 1 906 624 in total. The last analysis took 4.8 s. At this size it would take about 38 s");
  expect([roughDuration(0.2), roughDuration(38.4), roughDuration(250), roughDuration(5400)]).toEqual(["1 s", "38 s", "4 min", "1.5 h"]);
});

test("the location and north are set in Inputs, and an error of theirs counts there; the voxel size stays in Settings", () => {
  for (const name of ["latitude", "longitude", "time_zone", "north_deg"]) expect(placeOfSetting(name, CRITERION_KEYS), name).toBe("inputs");
  expect(placeOfSetting("voxel_size", CRITERION_KEYS)).toBe("project_settings");
  expect(placeTitleOf("inputs")).toBe("Inputs");
  expect(settingsToFixByPlace(rejected([{ field: "latitude", message: "Input should be less than or equal to 90" }]), form(), CRITERION_KEYS))
    .toEqual({ inputs: 1 });
  expect(runAnalysisBlockOf(conditions({ form: rejected([{ field: "latitude", message: "Input should be less than or equal to 90" }]) })))
    .toEqual({ reason: "Fix the latitude in Inputs to run the analysis", settingsElsewhere: "inputs" });
});

test("the mesh format is fixed in Outputs, and a format error counts there", () => {
  expect(placeOfSetting("final_mesh_format", CRITERION_KEYS)).toBe("outputs");
  expect(placeTitleOf("outputs")).toBe("Outputs");
  expect(settingsToFixByPlace(rejected([{ field: "final_mesh_format", message: "Input should be 'ply' or 'obj'" }]), form(), CRITERION_KEYS))
    .toEqual({ outputs: 1 });
});
