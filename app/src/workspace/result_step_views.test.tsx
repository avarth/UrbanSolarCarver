import { act, useMemo, useReducer } from "react";
import { afterEach, expect, test, vi } from "vitest";
import type { ConfigErrorReply, PerformanceSummary, RunSummary } from "../api_client/client";
import { SERVICE_CRITERION_KEYS, SERVICE_SCHEMA, serviceModes } from "../api_client/service_data_for_test";
import { formReducer, initialFormState, type FormState } from "../settings_form/form_state";
import { settingView } from "../settings_form/presentation";
import { automaticValueOf, emptyMeaningOf } from "../settings_form/SettingField";
import { addStyleSheetForTest, byRole, click, press, renderForTest, type, typeAndLeave, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import type { ScorePoints } from "../viewer/score_points_decoder";
import { CarvingStep, browserAutoUpdateChoice, forgetBrowserAutoUpdateChoice, testPointHeightsOf, type CarvingStepProps } from "../criteria/CarvingStep";
import { EnvelopeAndMassingStep, StoreyTable, storeyRows, type EnvelopeAndMassingStepProps, type PlatesFile } from "../steps/EnvelopeAndMassingStep";
import { DevelopView, type DevelopViewProps } from "../develop/DevelopView";
import { exportDownloads } from "../steps/ExportStep";
import { RunProgress } from "../common/RunProgress";
import { RunReportPanel } from "../steps/RunReportPanel";
import { initialRunState, runReducer, type RunLoop, type RunRecord, type RunState } from "../common/run_state";
import { ScoreHistogram } from "../criteria/ScoreHistogram";
import { createThresholdUpdateQueue } from "./threshold_queue";
import { isLastInChain, testSurfacesCutOf, viewCellsOfCriterion, viewTargetsOfCriterion } from "./results_of_criterion";
import { SettingToFocusContext } from "../settings_form/setting_to_focus";
import { messages } from "../messages";
import { inProjectSession } from "../api_client/project_session_for_test";

const SCHEMA = SERVICE_SCHEMA;
const MODES = serviceModes("time-based", "daylight", "irradiance", "benefit", "radiative_cooling", "tilted_plane", "view");

function formFor(modeName: string, settings: Record<string, unknown> = {}): FormState {
  return initialFormState({ schema: SCHEMA, modes: MODES, settings: { mode: modeName, ...settings }, gridPlan: null });
}

const CARVING: NonNullable<RunSummary["carving"]> = {
  threshold_value: 1.5, voxels_occupied: 1000, voxels_kept: 610, voxels_removed: 390, retention_pct: 61,
  carve_above_extra_voxels_removed: 0, slope_limit_extra_voxels_removed: 312, performance_measure_missing: false,
};

const SCORE_POINTS: ScorePoints = {
  header: { origin: [0, 0, 0], shape: [2, 2, 2], voxel_size: 2, mode: "time-based", scores_kind: "violation_count", weight_unit: "m²·h", score_unit: "m²·h", score_min: 0, score_max: 9.6, compared_score_max: 9.6,
            occupied_count: 4, point_count: 4, thinning_step: 1, has_mask: true, has_compared_scores: true },
  indices: Uint32Array.from([0, 1, 2, 3]),
  scores: Float32Array.from([0, 1, 5, 9.6]),
  kept: Uint8Array.from([1, 1, 0, 0]),
  comparedScores: Float32Array.from([0, 1, 5, 9.6]),
};

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
  window.localStorage.clear();
});

function carvingProps(overrides: Partial<CarvingStepProps> = {}): CarvingStepProps {
  return {
    form: formFor("time-based", { threshold: { method: "cutoff", value: 1.5 } }), isWeightedMode: false, summary: CARVING, scorePoints: SCORE_POINTS,
    analysisOutOfDate: false, carvingDimmed: false, curveHolds: true, autoUpdate: true, thresholdDisabledReason: null,
    settingsDisabledReason: null, onChange: vi.fn(), onThresholdCommit: vi.fn(), onCarvingSettingCommit: vi.fn(), ...overrides,
  };
}

test("Sun hours: Shade allowed per voxel with its slider ends and no carving rule choice, the histogram open with a cutoff that can be dragged, no number tiles", () => {
  rendered = renderForTest(<CarvingStep {...carvingProps()} />);
  const text = rendered.container.textContent!;
  expect(rendered.container.querySelector(".threshold-control label")!.textContent).toBe("Shade allowed per voxel");
  expect(rendered.container.querySelector(".threshold-slider-ends")!.textContent).toBe("09.6\u00a0m²·h, the highest of any voxel");
  expect(ruleChoices(rendered.container)).toEqual([]);
  expect(text).toContain("More carving settings");
  // The switch is in Settings > Carving, and Update carving in the pinned bar and on the view's stamp: neither is in the section.
  expect(text).not.toContain("Update the carving as I change");
  expect(rendered.container.querySelector('[role="switch"]')).toBeNull();
  expect(text).not.toContain("Update carving");
  expect(text).toContain("Voxel scores");
  expect(rendered.container.querySelector("details")).toBeNull();          // the histogram is not folded
  const cutoff = byRole(rendered.container, "slider", "Cutoff");
  expect(cutoff.getAttribute("aria-disabled")).toBe("false");
  expect(cutoff.tabIndex).toBe(0);
  expect(rendered.container.querySelector(".number-tile")).toBeNull();     // the card says what it removed, the top bar the last run's time
  expect(text).not.toContain("Kept here");
  expect(text).not.toContain("Last");
});

test("a rule stored as a bare number or as a name alone, as a config written by hand may hold it, shows as the rule written out", () => {
  // Sun hours with threshold: 1.5, a score cutoff: the field and the line on the histogram stand at 1.5, not at 0
  rendered = renderForTest(<CarvingStep {...carvingProps({ form: formFor("time-based", { threshold: 1.5 }) })} />);
  expect(rendered.container.querySelector<HTMLInputElement>(".threshold-control input[inputmode]")!.value).toBe("1.5");
  expect(rendered.container.querySelector(".score-histogram-preview-note")).toBeNull();          // the form's cutoff is the carving's
  rendered.unmount();
  // A view criterion with threshold: view_kept is on Share of the view
  rendered = renderForTest(<CarvingStep {...carvingProps({ form: formFor("view", { threshold: "view_kept", view_kept: 0.6 }), isWeightedMode: true, summary: null, scorePoints: null })} />);
  expect(ruleChoices(rendered.container).map((choice) => choice.checked)).toEqual([false, true]);
  expect(rendered.container.querySelector<HTMLInputElement>(".threshold-control input[inputmode]")!.value).toBe("60");
  rendered.unmount();
  // Daylight with threshold: performance_kept carves by its performance to keep
  rendered = renderForTest(<CarvingStep {...carvingProps({ form: formFor("daylight", { threshold: "performance_kept", performance_kept: 0.8 }), isWeightedMode: true, summary: null, scorePoints: null })} />);
  expect(rendered.container.querySelector<HTMLInputElement>(".threshold-control input[inputmode]")!.value).toBe("80");
  expect(rendered.container.textContent).not.toContain(messages.ruleNotUsable);
});

test("with auto-update on the threshold runs when the user leaves the field; off, it only changes the form and the section has no Update carving", () => {
  const onThresholdCommit = vi.fn(), onChange = vi.fn();
  rendered = renderForTest(<CarvingStep {...carvingProps({ onThresholdCommit, onChange })} />);
  const field = rendered.container.querySelector<HTMLInputElement>(".threshold-control input[inputmode]")!;
  type(field, "2.5");
  expect(onThresholdCommit).not.toHaveBeenCalled();
  act(() => field.dispatchEvent(new FocusEvent("focusout", { bubbles: true })));
  expect(onThresholdCommit).toHaveBeenCalledExactlyOnceWith({ threshold: { method: "cutoff", value: 2.5 } });
  expect(onChange).not.toHaveBeenCalled();
  rendered.unmount();

  rendered = renderForTest(<CarvingStep {...carvingProps({ autoUpdate: false, onChange, onThresholdCommit })} />);
  typeAndLeave(rendered.container.querySelector<HTMLInputElement>(".threshold-control input[inputmode]")!, "3");
  expect(onChange).toHaveBeenCalledWith({ threshold: { method: "cutoff", value: 3 } });
  expect(onThresholdCommit).toHaveBeenCalledOnce();       // only the first render's
  expect([...rendered.container.querySelectorAll("button")].some((button) => button.textContent === "Update carving")).toBe(false);
});

test("a threshold typed back to the stored value while another value waits behind a run replaces that value", async () => {
  // The control and the queue as result_steps joins them: the queue applies a value to the form, then runs it until told to end.
  const appliedValues: number[] = [];
  const endRuns: (() => void)[] = [];
  function CarvingWithQueue() {
    const [form, dispatch] = useReducer(formReducer, carvingProps().form);
    const queue = useMemo(() => createThresholdUpdateQueue<Record<string, unknown>>((values) => {
      appliedValues.push((values.threshold as { value: number }).value);
      dispatch({ type: "values_changed", values });
      return new Promise<boolean>((resolve) => { endRuns.push(() => resolve(true)); });
    }, vi.fn()), []);
    return <CarvingStep {...carvingProps({ form, onThresholdCommit: (values) => queue.submit(values) })} />;
  }
  rendered = renderForTest(<CarvingWithQueue />);
  const field = () => rendered!.container.querySelector<HTMLInputElement>(".threshold-control input[inputmode]")!;
  typeAndLeave(field(), "1");          // run A, for 1: the form holds 1
  typeAndLeave(field(), "2");          // waits behind A
  typeAndLeave(field(), "1");          // back to the stored value: 1 waits instead of 2
  expect(field().value).toBe("1");
  await act(async () => { endRuns.shift()!(); await new Promise((resolve) => setTimeout(resolve, 0)); });
  expect(appliedValues).toEqual([1, 1]);
  expect(field().value).toBe("1");
});

test("leaving the threshold field at the stored number submits nothing after the form got that number another way", () => {
  const onThresholdCommit = vi.fn();
  rendered = renderForTest(<CarvingStep {...carvingProps({ onThresholdCommit })} />);
  const field = () => rendered!.container.querySelector<HTMLInputElement>(".threshold-control input[inputmode]")!;
  typeAndLeave(field(), "2");
  expect(onThresholdCommit.mock.calls).toEqual([[{ threshold: { method: "cutoff", value: 2 } }]]);
  // The form now holds 3, set without this control's run (an edit with auto-update off, another carving setting's run).
  rendered.rerender(<CarvingStep {...carvingProps({ onThresholdCommit, form: formFor("time-based", { threshold: { method: "cutoff", value: 3 } }) })} />);
  typeAndLeave(field(), "3");
  expect(onThresholdCommit.mock.calls).toEqual([[{ threshold: { method: "cutoff", value: 2 } }]]);
  expect(field().value).toBe("3");
});

test("the angle rule says it has no cutoff and shows no histogram", () => {
  rendered = renderForTest(<CarvingStep {...carvingProps({ form: formFor("tilted_plane") })} />);
  expect(rendered.container.textContent).toContain("The angle rule has no cutoff. Everything above the planes is removed. Change the angle above.");
  expect(rendered.container.querySelector(".score-histogram")).toBeNull();
});

test("an analysis out of date dims the carving, disables its controls and says so", () => {
  rendered = renderForTest(<CarvingStep {...carvingProps({ analysisOutOfDate: true })} />);
  expect(rendered.container.textContent).toContain("The settings changed since the analysis. Run it again to update the carving.");
  expect(rendered.container.querySelector(".carving-content-dimmed")).not.toBeNull();
  expect(rendered.container.querySelector<HTMLInputElement>(".threshold-control input[inputmode]")!.disabled).toBe(true);
  expect([...rendered.container.querySelectorAll("button")].some((button) => button.textContent === "Run analysis")).toBe(false);
});

const REMOVED_RULE = { field: "threshold", message: "any words", code: "threshold_method_removed", settings: ["threshold"], values: { method: "headtail" } };
const REPLACES_RULE = "This criterion has a carving rule that no longer exists or does not fit its mode. Set a performance here to replace it.";

/** A Daylight criterion whose stored rule the engine refused with *error*. */
function withRefusedRule(method: string, error: ConfigErrorReply["field_errors"][number]): FormState {
  return formReducer(formFor("daylight", { threshold: { method } }), { type: "save_rejected", reply: { field_errors: [error], grid_plan: null } });
}

test("a refused carving rule of a weighted criterion shows on its performance to keep, and a share typed there replaces it", () => {
  const onThresholdCommit = vi.fn();
  rendered = renderForTest(<CarvingStep {...carvingProps({ form: withRefusedRule("headtail", REMOVED_RULE), isWeightedMode: true, onThresholdCommit })} />);
  const control = rendered.container.querySelector<HTMLElement>('[data-setting="performance_kept"]')!;
  const input = control.querySelector<HTMLInputElement>("input[inputmode]")!;
  expect(control.querySelector(".setting-error")!.textContent).toBe("The carving rule stored for this criterion no longer exists. Set a performance to keep to replace it.");
  expect(input.getAttribute("aria-invalid")).toBe("true");
  expect(input.value).toBe("");
  expect(rendered.container.textContent).toContain(REPLACES_RULE);
  typeAndLeave(input, "60");
  expect(onThresholdCommit).toHaveBeenCalledExactlyOnceWith({ threshold: null, performance_kept: 0.6 });
});

test("with the analysis out of date the performance to keep stays open while the stored rule is refused; a share typed is saved and runs nothing", () => {
  const onThresholdCommit = vi.fn(), onChange = vi.fn();
  const form = withRefusedRule("view_kept", { field: null, message: "threshold method 'view_kept' is only for the view mode, not for mode 'daylight'", settings: ["threshold"] });
  rendered = renderForTest(<CarvingStep {...carvingProps({ form, isWeightedMode: true, analysisOutOfDate: true, onThresholdCommit, onChange })} />);
  const input = rendered.container.querySelector<HTMLInputElement>('[data-setting="performance_kept"] input[inputmode]')!;
  expect(input.disabled).toBe(false);
  expect(rendered.container.textContent).toContain(REPLACES_RULE);
  typeAndLeave(input, "60");
  // The queue of carving updates drops a value while the analysis is out of date, so the share goes to the form, which saves it
  expect(onChange).toHaveBeenCalledExactlyOnceWith({ threshold: null, performance_kept: 0.6 });
  expect(onThresholdCommit).not.toHaveBeenCalled();
});

test("with the analysis out of date a number typed in Shade allowed per voxel, or in Required view, is saved and runs nothing", () => {
  const refusedIn = (form: FormState, field: string) =>
    formReducer(form, { type: "save_rejected", reply: { field_errors: [{ field, message: "Input should be greater than or equal to 0" }], grid_plan: null } });
  // Sun hours: the cutoff the last save refused stays open to be fixed
  const onThresholdCommit = vi.fn(), onChange = vi.fn();
  rendered = renderForTest(<CarvingStep {...carvingProps({ form: refusedIn(carvingProps().form, "threshold"), analysisOutOfDate: true, onThresholdCommit, onChange })} />);
  const cutoff = rendered.container.querySelector<HTMLInputElement>('[data-setting="threshold"] input[inputmode]')!;
  expect(cutoff.disabled).toBe(false);
  typeAndLeave(cutoff, "3");
  // The queue of carving updates drops a value while the analysis is out of date, so the number goes to the form, which saves it
  expect(onChange).toHaveBeenCalledExactlyOnceWith({ threshold: { method: "cutoff", value: 3 } });
  expect(onThresholdCommit).not.toHaveBeenCalled();
  rendered.unmount();
  // A view criterion on Share of the view
  const onViewCommit = vi.fn(), onViewChange = vi.fn();
  const viewForm = refusedIn(formFor("view", { threshold: { method: "view_kept" }, view_kept: 0.8 }), "view_kept");
  rendered = renderForTest(<CarvingStep {...carvingProps({ form: viewForm, isWeightedMode: true, analysisOutOfDate: true, onThresholdCommit: onViewCommit, onChange: onViewChange })} />);
  const share = rendered.container.querySelector<HTMLInputElement>('[data-setting="view_kept"] input[inputmode]')!;
  expect(share.disabled).toBe(false);
  typeAndLeave(share, "60");
  expect(onViewChange).toHaveBeenCalledExactlyOnceWith({ threshold: { method: "view_kept" }, view_kept: 0.6, view_from_height_m: null });
  expect(onViewCommit).not.toHaveBeenCalled();
});

test("the auto-update choice an earlier version kept in this browser is read per project until it is forgotten", () => {
  expect(browserAutoUpdateChoice("p")).toBeNull();
  window.localStorage.setItem("usc.autoUpdate.p", "off");
  window.localStorage.setItem("usc.autoUpdate.q", "on");
  expect(browserAutoUpdateChoice("p")).toBe(false);
  expect(browserAutoUpdateChoice("q")).toBe(true);
  expect(browserAutoUpdateChoice("other")).toBeNull();
  forgetBrowserAutoUpdateChoice("p");
  expect(window.localStorage.getItem("usc.autoUpdate.p")).toBeNull();
  expect(browserAutoUpdateChoice("p")).toBeNull();
  expect(browserAutoUpdateChoice("q")).toBe(true);
});

test("the histogram gives the voxels the slope limit removed below the cutoff a colour and a key entry of their own", () => {
  // Scores 0 and 1 are below the cutoff of 1.5; the voxel scoring 1 was removed all the same, which only the slope limit does.
  const withSlope = { comparedScores: Float32Array.from([0, 1, 5, 9.6]), kept: Uint8Array.from([1, 0, 0, 0]) };
  const histogram = (slopeLimitVoxelsRemoved: number, cutoffIsPreview = false) => renderForTest(
    <ScoreHistogram {...withSlope} cutoff={1.5} carvingCutoff={1.5} cutoffIsPreview={cutoffIsPreview} axisTitle="Shade each voxel casts, m²·h"
                    unit="m²·h" cutoffValueText={(cutoff) => String(cutoff)} slopeLimitVoxelsRemoved={slopeLimitVoxelsRemoved} />);
  rendered = histogram(1);
  expect(rendered.container.querySelectorAll(".histogram-slope")).toHaveLength(1);
  expect(rendered.container.querySelectorAll(".histogram-carved")).toHaveLength(2);
  expect(rendered.container.querySelector(".score-histogram-key")!.textContent).toBe("KeptRemoved by the cutoffRemoved by the slope limit");
  press(rendered.container.querySelector("svg")!, "ArrowRight");
  expect(rendered.container.querySelector(".score-histogram-readout")!.textContent)
    .toBe("0 to 0.24 m²·h1 kept, 0 removed by the cutoff, 0 by the slope limit");
  rendered.unmount();
  // A carving whose slope limit removed nothing, and a cutoff not run yet, keep the two colours.
  for (const plain of [histogram(0), histogram(1, true)]) {
    expect(plain.container.querySelector(".histogram-slope")).toBeNull();
    expect(plain.container.querySelector(".score-histogram-key")!.textContent).toBe("KeptRemoved");
    plain.unmount();
  }
  rendered = histogram(0);
});

test("the histogram: title, Log and Linear, the cutoff label, the key, the axis title, the slope-limit note and the readout", () => {
  rendered = renderForTest(<ScoreHistogram comparedScores={SCORE_POINTS.comparedScores!} kept={SCORE_POINTS.kept!} cutoff={1.5} carvingCutoff={1.5}
                                           cutoffIsPreview={false} axisTitle="Shade each voxel casts, m²·h" unit="m²·h"
                                           cutoffValueText={(cutoff) => String(cutoff)} slopeLimitVoxelsRemoved={312} />);
  const text = rendered.container.textContent!;
  expect(rendered.container.querySelector("h3")!.textContent).toBe("Voxel scores");
  expect([...rendered.container.querySelectorAll(".segmented-switch button")].map((button) => [button.textContent, button.getAttribute("aria-pressed")]))
    .toEqual([["Log", "true"], ["Linear", "false"]]);
  expect(rendered.container.querySelector(".histogram-cutoff-label")!.textContent).toBe("1.5");
  expect(text).toContain("Shade each voxel casts, m²·h");
  expect(text).toContain("KeptRemoved");
  expect(text).toContain("The slope limit also removed 312 voxels below the cutoff.");
  const chart = rendered.container.querySelector("svg")!;
  press(chart, "ArrowRight");
  expect(rendered.container.querySelector(".score-histogram-readout")!.textContent).toBe("0 to 0.24 m²·h1 kept, 0 removed");
  click(rendered.container.querySelectorAll(".segmented-switch button")[1]);
  expect(rendered.container.querySelectorAll(".segmented-switch button")[1].getAttribute("aria-pressed")).toBe("true");
});

const PLATES: PlatesFile = {
  plates: [
    { floor: 0, z_bottom: 0, z_top: 5, area_m2: 400 }, { floor: 0, z_bottom: 0, z_top: 5, area_m2: 100 },
    { floor: 1, z_bottom: 5, z_top: 8, area_m2: 380 },
  ],
  floor_area_m2_per_floor: [500, 380],
  total_floor_area_m2: 880,
};

test("the storeys of plates.json, one row each from the ground up, heights from the bottom of storey 1", () => {
  expect(storeyRows(PLATES)).toEqual([{ floorIndex: 0, bottom: 0, top: 5, area: 500 }, { floorIndex: 1, bottom: 5, top: 8, area: 380 }]);
  const belowZero = { ...PLATES, plates: PLATES.plates.map((plate) => ({ ...plate, z_bottom: plate.z_bottom - 0.5, z_top: plate.z_top - 0.5 })) };
  expect(storeyRows(belowZero).map((row) => [row.bottom, row.top])).toEqual([[0, 5], [5, 8]]);
});

const ENVELOPE = { mesh_file: "export.ply", envelope_volume_m3: 4150 };

function envelopeAndMassingProps(overrides: Partial<EnvelopeAndMassingStepProps> = {}): EnvelopeAndMassingStepProps {
  return {
    form: formFor("time-based"), onChange: vi.fn(), disabledReason: null, envelope: ENVELOPE, maxVolumeM3: null, envelopeOutOfDate: false,
    envelopeButton: <button type="button">Build envelope</button>, buildFeedback: null, hasRunReport: true, onOpenRunReport: vi.fn(), onGoToOutputs: vi.fn(), ...overrides,
  };
}

function developProps(overrides: Partial<DevelopViewProps> = {}): DevelopViewProps {
  return {
    form: formFor("time-based"), onChange: vi.fn(), disabledReason: null, buildButton: <button type="button">Build massing</button>,
    platesFile: PLATES, outOfDate: false, sites: null, terrain: false, onPickStep: vi.fn(), pickBlocker: null, onGoToOutputs: vi.fn(),
    ...overrides,
  };
}

test("the storey table: one row per storey from the ground up, heights from the bottom of storey 1, a total", () => {
  rendered = renderForTest(<StoreyTable platesFile={PLATES} />);
  const table = rendered.container.querySelector("table")!;
  expect(table.querySelector("caption")!.textContent).toBe("Floor area per storey");
  expect([...table.querySelectorAll("tr")].map((row) => [...row.children].map((cell) => cell.textContent))).toEqual([
    ["Storey", "Bottom, m", "Top, m", "Area, m²"], ["1, ground", "0.0", "5.0", "500"], ["2", "5.0", "8.0", "380"], ["Total", "", "", "880"],
  ]);
});

test("Envelope: its settings, Build envelope and its volume, no massing; the run report link at the bottom", () => {
  rendered = renderForTest(<EnvelopeAndMassingStep {...envelopeAndMassingProps()} />);
  const envelope = rendered.container.querySelector(".build-part")!;
  expect(envelope.querySelector('[data-setting="apply_smoothing"]')).not.toBeNull();
  expect(rendered.container.querySelector('[data-setting="ground_floor_height"]')).toBeNull();
  expect(rendered.container.querySelector('[data-setting="min_plate_dimension"]')).toBeNull();
  expect([...rendered.container.querySelectorAll("button")].map((button) => button.textContent)).not.toContain("Build massing");
  expect([...envelope.querySelectorAll("button")].map((button) => button.textContent)).toContain("Build envelope");
  expect([...envelope.querySelectorAll(".number-tile")].map((tile) => tile.textContent)).toEqual(["Envelope volume i4 150 m³"]);     // " i": the tile's "i"
  expect(rendered.container.querySelector("table")).toBeNull();
  expect(rendered.container.querySelector(".envelope-results-out-of-date")).toBeNull();
  // What the envelope volume counts is said in the tile's "i".
  click(envelope.querySelector<HTMLButtonElement>('[aria-label="About envelope volume"]')!);
  expect(document.querySelector('[role="tooltip"]')!.textContent).toBe(
    "Measured from the remaining voxels, without the small pieces that were removed. Smoothing does not change it.");
  const lastChild = rendered.container.querySelector(".envelope-step")!.lastElementChild!;
  expect(lastChild.textContent).toBe("Open the run report");
});

test("the maximum volume the carving started from stands beside the envelope volume, to compare the two", () => {
  rendered = renderForTest(<EnvelopeAndMassingStep {...envelopeAndMassingProps({ maxVolumeM3: 6338.2 })} />);
  const tiles = [...rendered.container.querySelectorAll(".build-part .number-tile")].map((tile) => tile.textContent);
  expect(tiles).toEqual(["Envelope volume i4 150 m³", "Maximum volume i6 338 m³"]);
});

/** The elements that hold text of their own (HTML or SVG) inside *root*. */
function textBearingElementsIn(root: Element): Element[] {
  return [root, ...root.querySelectorAll("*")].filter((element) =>
    [...element.childNodes].some((node) => node.nodeType === Node.TEXT_NODE && node.textContent!.trim() !== ""));
}

/** The opacities below 1 from *element* up to *root*: what fades the element's text. */
function fadingOpacitiesOf(element: Element, root: Element): string[] {
  const opacities: string[] = [];
  for (let current: Element | null = element; current !== null; current = current === root ? null : current.parentElement) {
    const opacity = getComputedStyle(current).opacity;
    if (opacity !== "" && Number(opacity) < 1) opacities.push(`${current.tagName.toLowerCase()}.${current.getAttribute("class")}: ${opacity}`);
  }
  return opacities;
}

test("dimmed and greyed results keep their text at full opacity in the muted colour, and fade only the bars and swatches", () => {
  const removeStyleSheet = addStyleSheetForTest("src/theme/panels.css");
  try {
    rendered = renderForTest(<CarvingStep {...carvingProps({ carvingDimmed: true })} />);
    const carvingResults = rendered.container.querySelector(".carving-content-dimmed")!;
    press(carvingResults.querySelector("svg")!, "ArrowRight");
    expect(carvingResults.querySelector(".score-histogram-readout")).not.toBeNull();
    const carvingTexts = textBearingElementsIn(carvingResults);
    expect(carvingTexts.map((element) => element.textContent)).toEqual(expect.arrayContaining(["Voxel scores", "Kept", "1.5"]));
    expect(carvingTexts.flatMap((element) => fadingOpacitiesOf(element, carvingResults))).toEqual([]);
    expect(getComputedStyle(carvingResults).color).toBe("var(--colour-muted)");
    expect(Number(getComputedStyle(carvingResults.querySelector(".histogram-bar")!).opacity)).toBeLessThan(1);
    expect(Number(getComputedStyle(carvingResults.querySelector(".histogram-swatch")!).opacity)).toBeLessThan(1);
    rendered.unmount();

    const development = { plot_area: null, max_volume_footprint_m2: 500, floor_area_target: null, footprint_cap: null, capacity_m2: 1200,
                          capacity_footprint_m2: 500, capacity_storeys: 3, footprint_m2: 500, storeys: 2, height_m: 8, module_m: 10, binding: null,
                          per_storey: [{ storey: 0, bottom_m: 0, top_m: 5, floor_m2: 500, extra_m2: 0, cut_m2: 0, received_m2: 0 }] };
    rendered = renderForTest(<DevelopView {...developProps({ outOfDate: true, platesFile: { ...PLATES, development } })} />);
    const floorArea = [...rendered.container.querySelectorAll<HTMLButtonElement>(".step-header")].find((header) => header.textContent!.startsWith("Floor area"))!;
    act(() => floorArea.click());
    const massingResults = rendered.container.querySelector(".envelope-results-out-of-date")!;
    const massingTexts = textBearingElementsIn(massingResults);
    expect(massingTexts.map((element) => element.textContent)).toEqual(expect.arrayContaining(["Massing", "880", "Storeys", "500"]));
    expect(massingTexts.flatMap((element) => fadingOpacitiesOf(element, massingResults))).toEqual([]);
    for (const greyed of massingResults.querySelectorAll(".develop-results-table, .develop-storey-chart")) {
      expect(getComputedStyle(greyed).color).toBe("var(--colour-muted)");
    }
    expect(Number(getComputedStyle(massingResults.querySelector(".develop-key-swatch")!).opacity)).toBeLessThan(1);
    expect(Number(getComputedStyle(massingResults.querySelector(".develop-bar")!).opacity)).toBeLessThan(1);
  } finally {
    removeStyleSheet();
  }
});

const named = (download: { label: string; fileType: string }) => `${download.label} (${download.fileType})`;

test("the Outputs downloads in the format chosen, out-of-date files labelled", () => {
  const downloads = exportDownloads({ project: "my project", meshFormat: "glb", envelopeFile: "export.glb", envelope: "out_of_date",
                                      massingFile: "plates.glb", massing: "current" });
  expect(downloads.map((download) => [named(download), download.fileName, download.outOfDate, download.note])).toEqual([
    ["Envelope (GLB)", "my project envelope.glb", true, undefined],
    ["Massing (GLB)", "my project massing.glb", false, undefined],
    ["Massing data (JSON)", "my project massing.json", false, undefined],
    ["Settings (YAML)", "config.yaml", false, undefined],
    ["Whole project (ZIP)", "my project.zip", false, undefined],
  ]);
  expect(downloads[0].address).toBe("/api/projects/my%20project/run/files/exporting/export.glb");
  expect(downloads[1].address).toBe("/api/projects/my%20project/run/files/massing/plates.glb");
  expect(downloads[3].address).toBe("/api/projects/my%20project/config.yaml");
});

test("Outputs offers each file once its stage exists: the envelope without the massing, the massing without the envelope", () => {
  const labelsWith = (envelope: "current" | "missing", massing: "current" | "missing") =>
    exportDownloads({ project: "p", meshFormat: "ply", envelopeFile: "export.ply", envelope, massingFile: "plates.ply", massing }).map((download) => named(download));
  expect(labelsWith("current", "missing")).toEqual(["Envelope (PLY)", "Settings (YAML)", "Whole project (ZIP)"]);
  expect(labelsWith("missing", "current")).toEqual(["Massing (PLY)", "Massing data (JSON)", "Settings (YAML)", "Whole project (ZIP)"]);
});

test("Outputs offers the massing file that was built, under its own format, when the format chosen since was not built yet", () => {
  // PLY was chosen after the massing was built as OBJ: the OBJ on disk is what can be downloaded until the next massing build.
  const [massing] = exportDownloads({ project: "p", meshFormat: "ply", envelopeFile: null, envelope: "missing", massingFile: "plates.obj", massing: "out_of_date" });
  expect([named(massing), massing.address, massing.fileName, massing.outOfDate, massing.note])
    .toEqual(["Massing (OBJ)", "/api/projects/p/run/files/massing/plates.obj", "p massing.obj", true, "Saved as OBJ. The next massing build saves PLY."]);
  // Until the run summary names the file, the massing data is offered without the mesh.
  expect(exportDownloads({ project: "p", meshFormat: "ply", envelopeFile: null, envelope: "missing", massingFile: null, massing: "current" }).map((download) => named(download)))
    .toEqual(["Massing data (JSON)", "Settings (YAML)", "Whole project (ZIP)"]);
});

test("Outputs offers the envelope file that was built, under its own format, when the format chosen since was not built yet", () => {
  // OBJ was chosen while Carving was locked: stored, not built; the PLY on disk is what can be downloaded.
  const [envelope] = exportDownloads({ project: "p", meshFormat: "obj", envelopeFile: "export.ply", envelope: "out_of_date", massingFile: null, massing: "missing" });
  expect([named(envelope), envelope.address, envelope.fileName, envelope.outOfDate, envelope.note])
    .toEqual(["Envelope (PLY)", "/api/projects/p/run/files/exporting/export.ply", "p envelope.ply", true, "Saved as PLY. The next envelope build saves OBJ."]);
  expect(exportDownloads({ project: "p", meshFormat: "ply", envelopeFile: "export.ply", envelope: "current", massingFile: null, massing: "missing" })[0].note).toBeUndefined();
  // Until the run summary names the file, no envelope file is offered.
  expect(exportDownloads({ project: "p", meshFormat: "ply", envelopeFile: null, envelope: "current", massingFile: null, massing: "missing" }).map((download) => named(download)))
    .toEqual(["Settings (YAML)", "Whole project (ZIP)"]);
});

function runs(record: RunRecord | null, notice: RunLoop["notice"] = null) {
  return { current: record, notice, cancel: vi.fn() };
}

test("under the button that started it: the stages with their states, the batches, the elapsed time and Cancel", () => {
  let state = initialRunState(["preprocessing", "thresholding"]);
  state = runReducer(state, { type: "stage_progress", stage: "preprocessing", criterion: null, done: 3, total: 10 });
  const loop = runs({ serial: 1, project: "p", origin: "carving_run_analysis", runId: "r", state, refusal: null });
  rendered = renderForTest(<RunProgress runs={loop} project="p" origin="carving_run_analysis" mode="time-based" onGoToSetting={vi.fn()} />);
  expect([...rendered.container.querySelectorAll(".run-stage")].map((row) => row.textContent)).toEqual(["Analysis3 of 10 batches", "Carvingwaiting"]);
  expect(rendered.container.textContent).toMatch(/Elapsed \d+\.\d s/);
  click([...rendered.container.querySelectorAll("button")].find((button) => button.textContent === "Cancel")!);
  expect(loop.cancel).toHaveBeenCalledOnce();
  rendered.unmount();
  rendered = renderForTest(<RunProgress runs={loop} project="p" origin="build" mode="time-based" onGoToSetting={vi.fn()} />);
  expect(rendered.container.textContent).toBe("");
});

test("the carving stage shows its progress as a whole percentage, not as batches", () => {
  let state = initialRunState(["preprocessing", "thresholding"]);
  state = runReducer(state, { type: "stage_progress", stage: "thresholding", criterion: null, done: 181, total: 1000 });
  const loop = runs({ serial: 1, project: "p", origin: "carving_run_analysis", runId: "r", state, refusal: null });
  rendered = renderForTest(<RunProgress runs={loop} project="p" origin="carving_run_analysis" mode="view" onGoToSetting={vi.fn()} />);
  expect(rendered.container.querySelectorAll(".run-stage")[1].textContent).toBe("Carving18 %");
  const bar = rendered.container.querySelector<HTMLProgressElement>(".run-stage-running progress")!;
  expect([bar.value, bar.max]).toEqual([181, 1000]);
});

test("the carving's percentage is never one too low: 290 of 1,000 is 29 %", () => {
  // 290 / 1000 * 100 is 28.999999999999996 in a computer's numbers, and rounded down that reads 28
  const shownAt = (done: number) => {
    const state = runReducer(initialRunState(["thresholding"]), { type: "stage_progress", stage: "thresholding", criterion: null, done, total: 1000 });
    const loop = runs({ serial: 1, project: "p", origin: "carving_run_analysis", runId: "r", state, refusal: null });
    rendered?.unmount();
    rendered = renderForTest(<RunProgress runs={loop} project="p" origin="carving_run_analysis" mode="daylight" onGoToSetting={vi.fn()} />);
    return rendered.container.querySelector(".run-stage")!.textContent;
  };
  expect([290, 570, 580].map(shownAt)).toEqual(["Carving29\u00a0%", "Carving57\u00a0%", "Carving58\u00a0%"]);
  // Still rounded down: 99.9 % done does not read as done
  expect([289, 999].map(shownAt)).toEqual(["Carving28\u00a0%", "Carving99\u00a0%"]);
  // Every count of thousandths reads as its whole percent
  expect(Array.from({ length: 1001 }, (_, done) => messages.carvingPercentDone(done, 1000))).toEqual(Array.from({ length: 1001 }, (_, done) => `${Math.trunc(done / 10)}\u00a0%`));
});

test("a stage that counts its parts draws a bar: the massing through the steps of height or spread it compares", () => {
  let state = initialRunState(["massing"]);
  state = runReducer(state, { type: "stage_progress", stage: "massing", criterion: null, done: 2, total: 6 });
  const loop = runs({ serial: 1, project: "p", origin: "build", runId: "r", state, refusal: null });
  rendered = renderForTest(<RunProgress runs={loop} project="p" origin="build" mode="time-based" onGoToSetting={vi.fn()} />);
  const bar = rendered.container.querySelector<HTMLProgressElement>(".run-stage progress")!;
  expect([bar.value, bar.max]).toEqual([2, 6]);
  expect(rendered.container.querySelector(".run-stage")!.textContent).not.toContain("batches");
});

test("a failed run: the message, a link to the setting it names, and the Details fold with the type and the engine's message", () => {
  const state = runReducer(initialRunState(["preprocessing"]), {
    type: "run_failed", error_type: "ConfigError", message: "invalid", field_errors: [{ field: "voxel_size", message: "too small" }],
  });
  const onGoToSetting = vi.fn();
  rendered = renderForTest(<RunProgress runs={runs({ serial: 1, project: "p", origin: "build", runId: "r", state, refusal: null })} project="p"
                                        origin="build" mode="time-based" onGoToSetting={onGoToSetting} />);
  expect(rendered.container.textContent).toContain("The run failed.");
  click([...rendered.container.querySelectorAll("button")].find((button) => button.textContent === "Go to voxel size")!);
  expect(onGoToSetting).toHaveBeenCalledWith("voxel_size", null);         // the run named no criterion
  expect(rendered.container.querySelector("summary")!.textContent).toBe("Details");
  expect(rendered.container.querySelector("details")!.textContent).toContain("Error type: ConfigError");
});

test("a failed run of another criterion names it for its own settings, not for a shared one", () => {
  const failed = runReducer(initialRunState(["preprocessing"]), {
    type: "run_failed", error_type: "ConfigError", message: "invalid", field_errors: [{ field: "voxel_size", message: "too small" }],
  });
  const ofCriterion2 = (field: string) => ({ ...failed, failure: { ...failed.failure!, criterion: "2", field_errors: [{ field, message: "too small" }] } });
  const onGoToSetting = vi.fn();
  const view = (field: string) => (
    <RunProgress runs={runs({ serial: 1, project: "p", origin: "carving_run_analysis", runId: "r", state: ofCriterion2(field), refusal: null })}
                 project="p" origin="carving_run_analysis" mode="time-based" onGoToSetting={onGoToSetting} shownCriterionId="1"
                 criterionNames={{ 1: "Facades", 2: "Windows" }} criterionKeys={SERVICE_CRITERION_KEYS} />
  );
  const linkText = () => [...rendered!.container.querySelectorAll("button")].map((button) => button.textContent).find((text) => text!.startsWith("Go to"));
  rendered = renderForTest(view("voxel_size"));                   // a shared setting: the project's, not criterion 2's
  expect(rendered.container.textContent).toContain("The run failed.");
  expect(rendered.container.textContent).not.toContain("Windows");
  expect(linkText()).toBe("Go to voxel size");
  click([...rendered.container.querySelectorAll("button")].find((button) => button.textContent === "Go to voxel size")!);
  expect(onGoToSetting).toHaveBeenCalledWith("voxel_size", null);
  rendered.rerender(view("max_slope_deg"));
  expect(rendered.container.textContent).toContain("The run failed because of an error in the settings of Windows.");
  expect(linkText()).toBe("Go to steepest slope of the envelope of Windows");
});

test("an error or a warning on the threshold links to the performance to keep of a weighted criterion, by the mode of its criterion", () => {
  const onGoToSetting = vi.fn();
  const everything = "Thresholding produced an all-False mask (everything carved). Threshold value 0.12 may be too low.";
  const refused = runReducer(initialRunState(["preprocessing"]), {
    type: "run_failed", error_type: "ConfigError", message: "invalid", field_errors: [REMOVED_RULE],
  });
  const warned = runReducer(initialRunState(["thresholding"]), { type: "issue", stage: "thresholding", criterion: "2", code: "everything_carved", message: everything,
                                                                        values: { rule: "cutoff", others_remain: false } });
  const view = (state: RunState, mode: string, modeOfOther: string) => (
    <RunProgress runs={runs({ serial: 1, project: "p", origin: "carving_run_analysis", runId: "r", state, refusal: null })} project="p" origin="carving_run_analysis"
                 mode={mode} onGoToSetting={onGoToSetting} shownCriterionId="1" criterionNames={{ 1: "Facades", 2: "Windows" }}
                 criterionModes={{ 1: mode, 2: modeOfOther }} criterionKeys={SERVICE_CRITERION_KEYS} />
  );
  const link = () => [...rendered!.container.querySelectorAll("button")].find((button) => button.textContent!.startsWith("Go to"))!;
  const failureOf = (criterion: string) => ({ ...refused, failure: { ...refused.failure!, criterion } });
  rendered = renderForTest(view(failureOf("1"), "daylight", "time-based"));
  expect(link().textContent).toBe("Go to performance to keep");
  click(link());
  expect(onGoToSetting).toHaveBeenLastCalledWith("performance_kept", "1");
  for (const state of [failureOf("2"), { ...warned, final: "finished" as const }]) {
    rendered.rerender(view(state, "time-based", "daylight"));
    expect(link().textContent).toBe("Go to performance to keep of Windows");
    click(link());
    expect(onGoToSetting).toHaveBeenLastCalledWith("performance_kept", "2");
    rendered.rerender(view(state, "daylight", "time-based"));
    expect(link().textContent).toBe("Go to shade allowed per voxel of Windows");
    click(link());
    expect(onGoToSetting).toHaveBeenLastCalledWith("threshold", "2");
  }
});

function failedRunOf(overrides: Record<string, unknown>, mode = "view") {
  const failed = runReducer(initialRunState(["preprocessing"]), { type: "run_failed", error_type: "ConfigError", message: "invalid", field_errors: [] });
  const state = { ...failed, failure: { ...failed.failure!, ...overrides } };
  return { loop: runs({ serial: 1, project: "p", origin: "carving_run_analysis", runId: "r", state, refusal: null }), mode };
}
const linkNamed = (text: string) => [...rendered!.container.querySelectorAll("button")].find((button) => button.textContent === text)!;

test("a run refused for want of a feature with painted squares says so, with a link that opens the window of the criterion's features", () => {
  const sentence = "A Views criterion needs at least one feature with painted squares.";
  const { loop } = failedRunOf({ criterion: "2", message: sentence, field_errors: [{ field: "view_features", message: sentence }] });
  const onGoToSetting = vi.fn();
  rendered = renderForTest(<RunProgress runs={loop} project="p" origin="carving_run_analysis" mode="view" onGoToSetting={onGoToSetting} shownCriterionId="2"
                                        criterionNames={{ 2: "Sea view" }} criterionKeys={SERVICE_CRITERION_KEYS} />);
  expect(rendered.container.textContent).toContain(sentence);
  click(linkNamed("Go to features to keep in view"));
  expect(onGoToSetting).toHaveBeenCalledWith("view_features", "2");
});

test("a run stopped because a feature holds no direction cell says which feature is too small, and the link opens the window on it", () => {
  const { loop } = failedRunOf({ criterion: "2", error_type: "ViewRegionTooSmallError", message: "too small", values: { region: "Sea" } });
  const onGoToSetting = vi.fn();
  rendered = renderForTest(<RunProgress runs={loop} project="p" origin="carving_run_analysis" mode="view" onGoToSetting={onGoToSetting} shownCriterionId="2"
                                        criterionKeys={SERVICE_CRITERION_KEYS} />);
  expect(rendered.container.textContent).toContain("The feature Sea is too small for this run. Paint more squares for it.");
  click(linkNamed("Go to features to keep in view"));
  expect(onGoToSetting).toHaveBeenCalledWith("view_features", "2", "Sea");
});

test("a warning about a feature below the horizon without a terrain is said in the app's words, also in the engine's fold, and links to that feature", () => {
  const state = runReducer(initialRunState(["preprocessing"]), {
    type: "issue", stage: "preprocessing", criterion: null, code: "view_below_horizon_without_ground",
    message: "preprocessing: view region 'Sea' goes below the horizon, but the run has no terrain and the region has no \"starts at\" distance.",
    values: { region: "Sea", terrain_blocks_nothing: false },
  });
  const onGoToSetting = vi.fn();
  rendered = renderForTest(<RunProgress runs={runs({ serial: 1, project: "p", origin: "carving_run_analysis", runId: "r", state: { ...state, final: "finished" }, refusal: null })}
                                        project="p" origin="carving_run_analysis" mode="view" onGoToSetting={onGoToSetting} />);
  expect(rendered.container.textContent).toContain("Part of Sea is below the horizon and the project has no terrain");
  expect(rendered.container.textContent).not.toContain("starts at");          // the engine's wording names a distance the app does not offer
  click(linkNamed("Go to features to keep in view"));
  expect(onGoToSetting).toHaveBeenCalledWith("view_features", null, "Sea");
});

test("Cancelled, a stage chain error, the warnings of a run and Results are up to date", () => {
  const cancelled = runReducer(runReducer(initialRunState(["preprocessing"]), { type: "issue", stage: "preprocessing", criterion: null, code: "w", message: "1 panel skipped" }),
    { type: "run_cancelled" });
  rendered = renderForTest(<RunProgress runs={runs({ serial: 1, project: "p", origin: "build", runId: "r", state: cancelled, refusal: null })} project="p"
                                        origin="build" mode="time-based" onGoToSetting={vi.fn()} />);
  expect(rendered.container.textContent).toBe("Cancelled.Warnings1 panel skipped");
  rendered.unmount();
  const chain = runReducer(initialRunState(["exporting"]), { type: "run_failed", error_type: "StageChainError", message: "x", field_errors: [] });
  rendered = renderForTest(<RunProgress runs={runs({ serial: 2, project: "p", origin: "build", runId: "r", state: chain, refusal: null })} project="p"
                                        origin="build" mode="time-based" onGoToSetting={vi.fn()} />);
  expect(rendered.container.textContent).toBe("Results are out of date. Run the analysis again.");
  rendered.unmount();
  rendered = renderForTest(<RunProgress runs={runs(null, { project: "p", origin: "build", message: "Results are up to date" })} project="p"
                                        origin="build" mode="time-based" onGoToSetting={vi.fn()} />);
  expect(rendered.container.textContent).toBe("Results are up to date");
});

test("folded, the warnings of a run are one line with a toggle; how the run ended stays as it is", () => {
  let state = initialRunState(["preprocessing"]);
  for (const message of ["1 panel skipped", "2 faces flipped"]) state = runReducer(state, { type: "issue", stage: "preprocessing", criterion: null, code: "w", message });
  const view = (ended: RunRecord["state"]) => (
    <RunProgress runs={runs({ serial: 1, project: "p", origin: "build", runId: "r", state: ended, refusal: null })} project="p" origin="build"
                 mode="time-based" onGoToSetting={vi.fn()} foldWarnings />
  );
  rendered = renderForTest(view(runReducer(state, { type: "run_cancelled" })));
  const toggle = rendered.container.querySelector<HTMLButtonElement>(".run-issues-toggle")!;
  expect(rendered.container.textContent).toBe("Cancelled.2 warnings");
  expect(toggle.getAttribute("aria-expanded")).toBe("false");
  expect(rendered.container.querySelector(".run-issues ul")).toBeNull();
  click(toggle);
  expect(toggle.getAttribute("aria-expanded")).toBe("true");
  const list = rendered.container.querySelector(".run-issues ul")!;
  expect(toggle.getAttribute("aria-controls")).toBe(list.id);
  expect(list.textContent).toBe("1 panel skipped2 faces flipped");
  click(toggle);
  expect(rendered.container.querySelector(".run-issues ul")).toBeNull();
  // A failure is said in full, the warnings folded under it.
  rendered.rerender(view(runReducer(state, { type: "run_failed", error_type: "ConfigError", message: "invalid", field_errors: [] })));
  expect(rendered.container.textContent).toContain("The run failed.");
  expect(rendered.container.querySelector(".run-issues-toggle")!.textContent).toBe("2 warnings");
  expect(rendered.container.querySelector(".run-issues ul")).toBeNull();
});

test("a simulation's warnings name their study, as its progress does", () => {
  let state = initialRunState(["simulate"]);
  state = runReducer(state, { type: "issue", stage: "simulate", criterion: null, study: "1", code: "w", message: "3 panels skipped" });
  state = runReducer(state, { type: "issue", stage: "simulate", criterion: null, study: "2", code: "w", message: "1 panel skipped" });
  state = runReducer(state, { type: "issue", stage: "simulate", criterion: null, study: "9", code: "w", message: "no name" });
  rendered = renderForTest(<RunProgress runs={runs({ serial: 1, project: "p", origin: "simulate", runId: "r", state: runReducer(state, { type: "run_finished", stages: ["simulate"], files: [] }), refusal: null })}
                                        project="p" origin="simulate" mode="" onGoToSetting={vi.fn()} studyNames={{ 1: "Sun hours, 21 Dec", 2: "Daylight" }} />);
  expect(rendered.container.querySelector(".run-issues ul")!.textContent).toBe("Sun hours, 21 Dec: 3 panels skippedDaylight: 1 panel skippedno name");
});

test("a warning is said in plain words with a link to its setting; the engine's wording is folded under the list", () => {
  const onGoToSetting = vi.fn();
  let state = initialRunState(["preprocessing"]);
  state = runReducer(state, { type: "issue", stage: "thresholding", criterion: "2", code: "everything_carved",
                              message: "Thresholding produced an all-False mask (everything carved). Threshold value 0.1 may be too low.",
                              values: { rule: "cutoff", others_remain: false } });
  const view = (shown: string) => (
    <RunProgress runs={runs({ serial: 1, project: "p", origin: "build", runId: "r", state: runReducer(state, { type: "run_finished", stages: [], files: [] }), refusal: null })}
                 project="p" origin="build" mode="time-based" onGoToSetting={onGoToSetting} shownCriterionId={shown}
                 criterionNames={{ 1: "Facades", 2: "Windows" }} criterionKeys={SERVICE_CRITERION_KEYS} />
  );
  rendered = renderForTest(view("2"));
  const item = rendered.container.querySelector(".run-issues li")!;
  expect(item.textContent).toBe("The whole volume was removed. The cutoff is probably too low. Go to shade allowed per voxel");
  click(item.querySelector("button")!);
  expect(onGoToSetting).toHaveBeenCalledWith("threshold", "2");
  expect(rendered.container.querySelector(".run-issues details")!.textContent).toContain("all-False mask");
  // Shown from another criterion, the warning names its own.
  rendered.rerender(view("1"));
  expect(rendered.container.querySelector(".run-issues li")!.textContent)
    .toBe("Windows: The whole volume was removed. The cutoff is probably too low. Go to shade allowed per voxel of Windows");
});

test("a warning about a shared setting names no criterion when it is about the settings, and its criterion when it is about a stage", () => {
  const view = (stage: string | null) => {
    const state = runReducer(initialRunState(["preprocessing"]), { type: "issue", stage, criterion: "2", code: "ray_batch_size_clamped", message: "clamped", values: { lowered_to: "4,000,000" } });
    return (
      <RunProgress runs={runs({ serial: 1, project: "p", origin: "build", runId: "r", state: runReducer(state, { type: "run_finished", stages: [], files: [] }), refusal: null })}
                   project="p" origin="build" mode="time-based" onGoToSetting={vi.fn()} shownCriterionId="1"
                   criterionNames={{ 1: "Facades", 2: "Windows" }} criterionKeys={SERVICE_CRITERION_KEYS} />
    );
  };
  rendered = renderForTest(view(null));
  expect(rendered.container.querySelector(".run-issues li")!.textContent).not.toContain("Windows");
  rendered.rerender(view("preprocessing"));
  expect(rendered.container.querySelector(".run-issues li")!.textContent).toMatch(/^Windows: /);
});

function unfoldCarvingSettings(container: HTMLElement) {
  click([...container.querySelectorAll("button")].find((button) => button.textContent === "More carving settings")!);
}

test("with auto-update on, a carving number field runs once the user leaves it, with the whole number; a switch runs at once", () => {
  const onChange = vi.fn(), onCarvingSettingCommit = vi.fn();
  rendered = renderForTest(<CarvingStep {...carvingProps({ onChange, onCarvingSettingCommit })} />);
  unfoldCarvingSettings(rendered.container);
  const field = rendered.container.querySelector<HTMLInputElement>('[data-setting="carve_above_min_consecutive"] input')!;
  type(field, "4");
  type(field, "45");
  expect(onChange.mock.calls).toEqual([[{ carve_above_min_consecutive: 4 }], [{ carve_above_min_consecutive: 45 }]]);
  expect(onCarvingSettingCommit).not.toHaveBeenCalled();
  act(() => field.dispatchEvent(new FocusEvent("focusout", { bubbles: true })));
  expect(onCarvingSettingCommit).toHaveBeenCalledOnce();
  act(() => field.dispatchEvent(new FocusEvent("focusout", { bubbles: true })));
  expect(onCarvingSettingCommit).toHaveBeenCalledOnce();            // nothing changed since: no second run
  type(field, "3");
  press(field, "Enter");
  expect(onCarvingSettingCommit).toHaveBeenCalledTimes(2);
  click(rendered.container.querySelector<HTMLInputElement>('[data-setting="carve_above"] input')!);
  expect(onChange).toHaveBeenLastCalledWith({ carve_above: false });
  expect(onCarvingSettingCommit).toHaveBeenCalledTimes(3);
});

test("with auto-update on, a carving slider changes the form while dragged and runs once it is let go, or after a key moved it", () => {
  const onChange = vi.fn(), onCarvingSettingCommit = vi.fn();
  rendered = renderForTest(<CarvingStep {...carvingProps({ onChange, onCarvingSettingCommit })} />);
  unfoldCarvingSettings(rendered.container);
  const slider = rendered.container.querySelector<HTMLInputElement>('[data-setting="max_slope_deg"] input[type="range"]')!;
  type(slider, "60");
  type(slider, "55");
  expect(onChange.mock.calls).toEqual([[{ max_slope_deg: 60 }], [{ max_slope_deg: 55 }]]);
  expect(onCarvingSettingCommit).not.toHaveBeenCalled();
  act(() => slider.dispatchEvent(new Event("pointerup", { bubbles: true })));
  expect(onCarvingSettingCommit).toHaveBeenCalledOnce();
  type(slider, "56");
  act(() => slider.dispatchEvent(new KeyboardEvent("keyup", { key: "ArrowRight", bubbles: true })));
  expect(onCarvingSettingCommit).toHaveBeenCalledTimes(2);
  act(() => slider.dispatchEvent(new KeyboardEvent("keyup", { key: "Tab", bubbles: true })));
  expect(onCarvingSettingCommit).toHaveBeenCalledTimes(2);       // no slider key, nothing moved
});

test("with auto-update off, carving settings only change the form", () => {
  const onChange = vi.fn(), onCarvingSettingCommit = vi.fn();
  rendered = renderForTest(<CarvingStep {...carvingProps({ autoUpdate: false, onChange, onCarvingSettingCommit })} />);
  unfoldCarvingSettings(rendered.container);
  const field = rendered.container.querySelector<HTMLInputElement>('[data-setting="carve_above_min_consecutive"] input')!;
  type(field, "2");
  act(() => field.dispatchEvent(new FocusEvent("focusout", { bubbles: true })));
  expect(onChange).toHaveBeenCalledWith({ carve_above_min_consecutive: 2 });
  expect(onCarvingSettingCommit).not.toHaveBeenCalled();
});

test("disabled carving controls say why, outside the dimmed carving: the run in progress over the controls", () => {
  // The carving is dimmed while its run is under way, which is when these reasons show: dimmed, their text would fall below AA.
  rendered = renderForTest(<CarvingStep {...carvingProps({ autoUpdate: false, carvingDimmed: true, thresholdDisabledReason: "A run is in progress",
                                                           settingsDisabledReason: "A run is in progress" })} />);
  expect(rendered.container.querySelector(".carving-content-dimmed")).not.toBeNull();
  expect([...rendered.container.querySelectorAll(".carving-step > .step-reason")].map((reason) => reason.textContent)).toEqual(["A run is in progress"]);
  expect(rendered.container.querySelectorAll(".carving-content-dimmed .step-reason, .carving-content-dimmed .run-button-reason")).toHaveLength(0);
  rendered.unmount();
  rendered = renderForTest(<CarvingStep {...carvingProps({ autoUpdate: false })} />);
  expect(rendered.container.querySelector(".carving-step > .step-reason")).toBeNull();
  rendered.unmount();

  // The angle rule's message, in place of the threshold control, is not dimmed either.
  rendered = renderForTest(<CarvingStep {...carvingProps({ form: formFor("tilted_plane"), carvingDimmed: true })} />);
  expect(rendered.container.querySelector(".carving-content-dimmed")).not.toBeNull();
  const angleRuleMessage = [...rendered.container.querySelectorAll(".step-reason")].find((reason) => reason.textContent!.startsWith("The angle rule has no cutoff"))!;
  expect(angleRuleMessage.closest(".carving-content-dimmed")).toBeNull();
  expect(angleRuleMessage.parentElement).toBe(rendered.container.querySelector(".carving-step > .carving-content"));    // where the threshold control would be
  rendered.unmount();

  // Nor are the messages of carving settings a failed run found invalid, each still under its field.
  const formWithErrors = formReducer(carvingProps().form, { type: "save_rejected", reply: { grid_plan: null, field_errors: [
    { field: "threshold", message: "Input should be greater than or equal to 0" },
    { field: "carve_above_min_consecutive", message: "Input should be greater than or equal to 1" }] } });
  rendered = renderForTest(<CarvingStep {...carvingProps({ form: formWithErrors, carvingDimmed: true })} />);
  expect(rendered.container.querySelector(".carving-content-dimmed")).not.toBeNull();
  const fieldErrors = [...rendered.container.querySelectorAll(".setting-error")];
  expect(fieldErrors.map((error) => error.closest(".setting-field")!.getAttribute("data-setting"))).toEqual(["threshold", "carve_above_min_consecutive"]);
  expect(rendered.container.querySelectorAll(".carving-content-dimmed .setting-error, .carving-content-dimmed .step-reason")).toHaveLength(0);
});

/** The score points of SCORE_POINTS as a Daylight analysis gives them: m² of hidden sky. */
const DAYLIGHT_POINTS: ScorePoints = { ...SCORE_POINTS, header: { ...SCORE_POINTS.header, mode: "daylight", scores_kind: "weighted_sum", score_unit: "m²" } };

function weightedCarvingProps(settings: Record<string, unknown>, overrides: Partial<CarvingStepProps> = {}): CarvingStepProps {
  return carvingProps({ form: formFor("daylight", settings), isWeightedMode: true, scorePoints: DAYLIGHT_POINTS, ...overrides });
}

const ruleChoices = (container: HTMLElement) => [...container.querySelectorAll<HTMLInputElement>(".carving-rule-options input")];
const cutoffHandle = (container: HTMLElement) => container.querySelector<HTMLElement>(".histogram-cutoff-handle")!;
const pressHandleKey = (container: HTMLElement, key: string) => act(() => {
  cutoffHandle(container).dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true }));
});
const releaseHandleKey = (container: HTMLElement, key: string) => act(() => {
  cutoffHandle(container).dispatchEvent(new KeyboardEvent("keyup", { key, bubbles: true }));
});

test("a warning that names a setting the form does not show gives its config name", () => {
  const state = { ...initialRunState(["thresholding"]), issues: [{ code: "settings_unused_by_mode", message: "mode 'daylight' does not use: performance_readout (ignored)", values: { settings: ["performance_readout"] }, stage: "thresholding" }] } as unknown as RunRecord["state"];
  rendered = renderForTest(<RunProgress runs={runs({ serial: 1, project: "p", origin: "carving_update", runId: "r", state, refusal: null })} project="p"
                                        origin="carving_update" mode="daylight" onGoToSetting={vi.fn()} />);
  expect(rendered.container.textContent).toContain(messages.issues.settingsUnused(["performance_readout"]));
});

test("a weighted criterion sets its performance to keep in %, with no carving rule choice and no carve amount", () => {
  rendered = renderForTest(<CarvingStep {...weightedCarvingProps({})} />);
  const container = rendered.container;
  expect(container.querySelector(".carving-rule-choice")).toBeNull();
  expect(container.textContent).not.toMatch(/carve amount|Manual|Automatic/i);
  const control = container.querySelector<HTMLElement>(".threshold-control")!;
  expect(control.dataset.setting).toBe("performance_kept");
  expect(control.querySelector("label")!.textContent).toBe("Performance to keep");
  expect(control.querySelector("input[type=range]")).toBeNull();                 // the chart is the slider
  expect(control.querySelector(".setting-unit")!.textContent).toBe("%");
  unfoldCarvingSettings(container);
  for (const setting of ["threshold", "performance_kept"]) expect(container.querySelector(`.carving-settings [data-setting="${setting}"]`)).toBeNull();
});

test("a weighted criterion has its score histogram under Details, closed at first", () => {
  rendered = renderForTest(<CarvingStep {...performanceProps()} />);
  const fold = rendered.container.querySelector<HTMLDetailsElement>("details")!;
  expect(fold.querySelector("summary")!.textContent).toBe("Details");
  expect(fold.open).toBe(false);
  const histogram = rendered.container.querySelector(".score-histogram")!;
  expect(fold.contains(histogram)).toBe(true);
  expect(histogram.textContent).toContain("The slope limit also removed 312 voxels below the cutoff.");
  const results = rendered.container.querySelector(".performance-results")!;
  expect(results.compareDocumentPosition(fold) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  rendered.unmount();
  // Without scores there is nothing to fold
  rendered = renderForTest(<CarvingStep {...performanceProps({ scorePoints: null })} />);
  expect(rendered.container.querySelector("details")).toBeNull();
});

test("the histogram of a weighted criterion shows the last carving's cutoff, which cannot be moved", () => {
  const onThresholdCommit = vi.fn(), onChange = vi.fn();
  rendered = renderForTest(<CarvingStep {...weightedCarvingProps({}, { onThresholdCommit, onChange })} />);
  const container = rendered.container;
  expect(container.querySelector(".score-histogram-axis-title")!.textContent).toBe("Overcast sky each voxel hides, m²");
  expect(cutoffHandle(container)).toBeNull();
  type(controlNumber(container), "90");
  expect(container.querySelector(".histogram-cutoff-label")!.textContent).toBe("1.5");
  expect(container.querySelector(".score-histogram-preview")).toBeNull();
  expect(onThresholdCommit).not.toHaveBeenCalled();
  expect(onChange).not.toHaveBeenCalled();
});

test("the Shade allowed per voxel slider ends at the highest score the cutoff is compared with", () => {
  // After Remove everything above a carved voxel a higher cutoff carves nothing more; the raw score of a voxel may be higher.
  const comparedLower: ScorePoints = { ...SCORE_POINTS, header: { ...SCORE_POINTS.header, compared_score_max: 7.5 },
                                       comparedScores: Float32Array.from([0, 1, 5, 7.5]) };
  rendered = renderForTest(<CarvingStep {...carvingProps({ scorePoints: comparedLower })} />);
  expect(rendered.container.querySelector(".threshold-slider-ends")!.textContent).toBe("07.5 m²·h, the highest of any voxel");
  rendered.unmount();
  // Without compared scores (no carving on this analysis yet) it ends at the highest raw score.
  const withoutCompared: ScorePoints = { ...SCORE_POINTS, header: { ...SCORE_POINTS.header, compared_score_max: null } };
  rendered = renderForTest(<CarvingStep {...carvingProps({ scorePoints: withoutCompared })} />);
  expect(rendered.container.querySelector(".threshold-slider-ends")!.textContent).toBe("09.6 m²·h, the highest of any voxel");
});

test("in Sun hours, moving the cutoff line previews what it keeps, shows it in the control, and sets the cutoff when let go", () => {
  // The points score 0, 1, 5 and 9.6; the cut is at 1.5. Page Up moves it a tenth of the range, to 2.46: two of the four points stay.
  const onThresholdCommit = vi.fn();
  rendered = renderForTest(<CarvingStep {...carvingProps({ onThresholdCommit })} />);
  const container = rendered.container;
  expect(cutoffHandle(container).getAttribute("role")).toBe("slider");
  expect(cutoffHandle(container).getAttribute("aria-valuetext")).toBe("1.5 m²·h, keeps about 50 % of the volume");
  expect(container.querySelector(".score-histogram-preview-note")).toBeNull();
  pressHandleKey(container, "PageUp");
  expect(container.querySelector(".histogram-cutoff-label")!.textContent).toBe("2.46");
  expect(container.querySelector(".score-histogram-preview-note")!.textContent)
    .toBe("Preview: a cutoff at 2.46 m²·h keeps about 50 % of the volume, before the slope limit.");
  expect(controlNumber(container).value).toBe("2.46");
  expect(onThresholdCommit).not.toHaveBeenCalled();
  releaseHandleKey(container, "PageUp");
  expect(onThresholdCommit).toHaveBeenCalledExactlyOnceWith({ threshold: { method: "cutoff", value: 2.46 } });
  // Until the carving it started comes back, the line stays where it was let go.
  expect(container.querySelector(".histogram-cutoff-label")!.textContent).toBe("2.46");
  expect(container.querySelector(".score-histogram-axis-title")!.textContent).toBe("Shade each voxel casts, m²·h");
});

test("in Sun hours an arrow key moves the cutoff line by a hundredth of the range, and letting go sets the cutoff rounded", () => {
  const onThresholdCommit = vi.fn();
  rendered = renderForTest(<CarvingStep {...carvingProps({ onThresholdCommit })} />);         // cut at 1.5 m²·h
  pressHandleKey(rendered.container, "ArrowRight");
  releaseHandleKey(rendered.container, "ArrowRight");
  expect(onThresholdCommit).toHaveBeenCalledExactlyOnceWith({ threshold: { method: "cutoff", value: 1.6 } });
});

test("the line follows the pointer while it is dragged and is set when the pointer lets go", () => {
  const onThresholdCommit = vi.fn();
  rendered = renderForTest(<CarvingStep {...carvingProps({ onThresholdCommit })} />);         // Sun hours, cut at 1.5 m²·h
  const handle = cutoffHandle(rendered.container);
  // The chart is 300 px wide, as its view box: the plot runs from 50 to 292 px, scores 0 to 9.6.
  vi.spyOn(handle.parentElement!, "getBoundingClientRect").mockReturnValue(DOMRect.fromRect({ x: 0, y: 0, width: 300, height: 170 }));
  const pointer = (type: string, clientX: number) => act(() => {
    handle.dispatchEvent(new MouseEvent(type, { bubbles: true, clientX }) as PointerEvent);
  });
  pointer("pointerdown", 70);
  pointer("pointermove", 171);         // halfway: 4.8
  expect(rendered.container.querySelector(".histogram-cutoff-label")!.textContent).toBe("4.8");
  expect(onThresholdCommit).not.toHaveBeenCalled();
  pointer("pointerup", 171);
  expect(onThresholdCommit).toHaveBeenCalledExactlyOnceWith({ threshold: { method: "cutoff", value: 4.8 } });
});

test("the cutoff line moved back to the form's cutoff while another cutoff waits behind a run replaces that cutoff", async () => {
  // The step and the queue as result_steps joins them: the queue applies a cutoff to the form, then runs it until told to end.
  const appliedCutoffs: number[] = [];
  const endRuns: (() => void)[] = [];
  function CarvingWithQueue() {
    const [form, dispatch] = useReducer(formReducer, carvingProps().form);
    const queue = useMemo(() => createThresholdUpdateQueue<Record<string, unknown>>((values) => {
      appliedCutoffs.push((values.threshold as { value: number }).value);
      dispatch({ type: "values_changed", values });
      return new Promise<boolean>((resolve) => { endRuns.push(() => resolve(true)); });
    }, vi.fn()), []);
    return <CarvingStep {...carvingProps({ form, onThresholdCommit: (values) => queue.submit(values) })} />;
  }
  rendered = renderForTest(<CarvingWithQueue />);
  const container = rendered.container;
  const moveLine = (key: string) => { pressHandleKey(container, key); releaseHandleKey(container, key); };
  // The cut is at 1.5 m²·h, and Page Up or Page Down moves the line by 0.96
  moveLine("PageUp");            // run A, for 2.46: the form holds 2.46
  moveLine("PageUp");            // 3.42 waits behind A
  moveLine("PageDown");          // back to the form's cutoff: 2.46 waits in place of 3.42
  expect(container.querySelector(".histogram-cutoff-label")!.textContent).toBe("2.46");
  await act(async () => { endRuns.shift()!(); await new Promise((resolve) => setTimeout(resolve, 0)); });
  expect(appliedCutoffs).toEqual([2.46, 2.46]);
  expect(container.querySelector(".histogram-cutoff-label")!.textContent).toBe("2.46");
  expect(controlNumber(container).value).toBe("2.46");
});

test("with auto-update off, a cutoff let go changes the form and stays on the histogram as a preview until a carving update runs it", () => {
  const onChange = vi.fn(), onThresholdCommit = vi.fn();
  const props = carvingProps({ autoUpdate: false, onChange, onThresholdCommit });
  rendered = renderForTest(<CarvingStep {...props} />);
  pressHandleKey(rendered.container, "PageUp");
  releaseHandleKey(rendered.container, "PageUp");
  const values = { threshold: { method: "cutoff", value: 2.46 } };
  expect(onChange).toHaveBeenCalledExactlyOnceWith(values);
  expect(onThresholdCommit).not.toHaveBeenCalled();
  // The form holds the new cutoff, not stored yet: the line is there, a preview.
  rendered.rerender(<CarvingStep {...props} form={formReducer(props.form, { type: "values_changed", values })} />);
  expect(rendered.container.querySelector(".score-histogram-preview")).not.toBeNull();
  expect(rendered.container.querySelector(".score-histogram-preview-note")!.textContent).toContain("Preview: a cutoff at 2.46");
});

test("the line follows the Shade allowed per voxel slider before it is let go, as a preview", () => {
  const onThresholdCommit = vi.fn();
  rendered = renderForTest(<CarvingStep {...carvingProps({ onThresholdCommit })} />);
  type(rendered.container.querySelector<HTMLInputElement>(".threshold-control input[type=range]")!, "6");
  expect(onThresholdCommit).not.toHaveBeenCalled();
  expect(rendered.container.querySelector(".histogram-cutoff-label")!.textContent).toBe("6");
  expect(rendered.container.querySelector(".score-histogram-preview-note")!.textContent)
    .toBe("Preview: a cutoff at 6\u00a0m²·h keeps about 75\u00a0% of the volume, before the slope limit.");
});

/** What the carving of SCORE_POINTS at a cutoff of 1.5 reports as a Daylight criterion that was asked 70 %. */
const PERFORMANCE: PerformanceSummary = {
  metric: "sky_component", unit: "%", empty: 33.97, before: 18.42, now: 24.05,
  performance: 0.708, performance_before: 0.542, asked: 0.7, outcome: "reached", volume: 0.694, volume_of_received: 0.8675, points: 40,       // it received 80 % of the maximum volume
  curve: {
    chosen_cutoff: 1.5, includes_slope_limit: true,
    points: [
      { cutoff: 1, performance: 0.9, volume: 0.45 },
      { cutoff: 5.5, performance: 0.608, volume: 0.85 },
      { cutoff: 9.6, performance: 0.55, volume: 1 },
    ],
  },
};
/** The volume the same carving leaves, as its voxel counts give it: 694 voxels kept of the 800 it received, of a maximum volume of 1,000. */
const VOLUME_OF_PERFORMANCE = { volume: 0.694, volumeOfReceived: 0.8675, parts: { kept: 0.694, removedByRule: 0.106, removedBySlopeLimit: 0, removedByEarlierCriteria: 0.2 } };
const OLDER_ANALYSIS_NOTE = "Run the analysis again to see what this setting gives.";
const performanceCarving = (performance: PerformanceSummary | null, measureMissing = false) =>
  ({ ...CARVING, performance, performance_measure_missing: measureMissing });
const performanceNote = (container: HTMLElement) => container.querySelector(".performance-preview-note")?.textContent ?? null;
const selectedHandle = (container: HTMLElement) => byRole(container, "slider", "Selected");
const settingText = (container: HTMLElement) => selectedHandle(container).getAttribute("aria-valuetext");
const releaseKey = (element: Element, key: string) => act(() => { element.dispatchEvent(new KeyboardEvent("keyup", { key, bubbles: true })); });
const performanceProps = (overrides: Partial<CarvingStepProps> = {}, settings: Record<string, unknown> = {}) =>
  weightedCarvingProps(settings, { summary: performanceCarving(PERFORMANCE), ...overrides });
const formWithShare = (form: FormState, share: number) => formReducer(form, { type: "values_changed", values: { threshold: null, performance_kept: share } });
/** The form once *share* is stored. */
const storedShare = (share: number) => formFor("daylight", { performance_kept: share });

test("a weighted criterion shows its performance and volume under the number field; Sun hours, the angle rule and Views do not", () => {
  const summary = performanceCarving(PERFORMANCE);
  rendered = renderForTest(<CarvingStep {...weightedCarvingProps({}, { summary })} />);
  const results = rendered.container.querySelector(".performance-results")!;
  expect(rendered.container.querySelector(".threshold-control")!.compareDocumentPosition(results) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(rendered.container.textContent).not.toContain(OLDER_ANALYSIS_NOTE);
  rendered.unmount();
  // Even beside the block of another mode's carving (the mode was changed since)
  for (const props of [carvingProps({ summary }), carvingProps({ form: formFor("tilted_plane"), summary }), viewCarvingProps({}, { summary })]) {
    const other = renderForTest(<CarvingStep {...props} />);
    expect(other.container.querySelector(".performance-results")).toBeNull();
    other.unmount();
  }
  rendered = null;
});

test("a weighted criterion is told to run the analysis again only when it has no figures and its analysis lacks the measure", () => {
  for (const { figures, measureMissing, isTold } of [
    { figures: null, measureMissing: true, isTold: true },
    { figures: null, measureMissing: false, isTold: false },            // no figures for another reason
    { figures: PERFORMANCE, measureMissing: true, isTold: false },      // the figures of a run stay when its analysis lacks the measure the settings ask for now
  ]) {
    const { container, unmount } = renderForTest(<CarvingStep {...weightedCarvingProps({}, { summary: performanceCarving(figures, measureMissing) })} />);
    expect(container.textContent!.includes(OLDER_ANALYSIS_NOTE)).toBe(isTold);
    expect(container.querySelector(".performance-results") !== null).toBe(figures !== null);
    unmount();
  }
});

test("typing a performance and leaving the field runs the carving with performance_kept", () => {
  const onThresholdCommit = vi.fn(), onChange = vi.fn();
  rendered = renderForTest(<CarvingStep {...performanceProps({ onThresholdCommit, onChange })} />);
  const container = rendered.container;
  expect(controlNumber(container).value).toBe("70");
  type(controlNumber(container), "82");
  expect(onThresholdCommit).not.toHaveBeenCalled();
  expect(settingText(container)).toBe("Performance 82.0\u00a0%, volume about 55.2\u00a0%");       // the handle goes along
  typeAndLeave(controlNumber(container), "82");
  expect(onThresholdCommit).toHaveBeenCalledExactlyOnceWith({ threshold: null, performance_kept: 0.82 });
  expect(onChange).not.toHaveBeenCalled();
  // A share is set to a tenth of a percent, and never to 0
  typeAndLeave(controlNumber(container), "82.46");
  expect(onThresholdCommit).toHaveBeenLastCalledWith({ threshold: null, performance_kept: 0.825 });
  expect(controlNumber(container).value).toBe("82.5");
  typeAndLeave(controlNumber(container), "0.04");
  expect(onThresholdCommit).toHaveBeenLastCalledWith({ threshold: null, performance_kept: 0.001 });
});

test("with auto-update off a performance typed or moved goes to the form once the user is done with it, and runs nothing", () => {
  const onThresholdCommit = vi.fn(), onChange = vi.fn();
  const props = performanceProps({ autoUpdate: false, onThresholdCommit, onChange });
  rendered = renderForTest(<CarvingStep {...props} />);
  type(controlNumber(rendered.container), "82");
  expect(onChange).not.toHaveBeenCalled();
  typeAndLeave(controlNumber(rendered.container), "82");
  expect(onChange).toHaveBeenCalledExactlyOnceWith({ threshold: null, performance_kept: 0.82 });
  rendered.rerender(<CarvingStep {...props} form={formWithShare(props.form, 0.82)} />);
  expect(performanceNote(rendered.container)).toBe("Preview: performance 82\u00a0%, volume about 55\u00a0%.");
  press(selectedHandle(rendered.container), "Home");
  releaseKey(selectedHandle(rendered.container), "Home");
  expect(onChange).toHaveBeenLastCalledWith({ threshold: null, performance_kept: 0.9 });
  expect(onThresholdCommit).not.toHaveBeenCalled();
});

test("0 and a number above 100 are refused in the field", () => {
  const onThresholdCommit = vi.fn(), onChange = vi.fn();
  // Also in the empty field of a criterion that carves at a cutoff, which stays empty
  for (const [settings, shown] of [[{}, "70"], [{ threshold: { method: "cutoff", value: 1.5 } }, ""]] as const) {
    rendered = renderForTest(<CarvingStep {...performanceProps({ onThresholdCommit, onChange }, settings)} />);
    for (const refused of ["0", "150"]) {
      const field = controlNumber(rendered.container);
      typeKeys(field, refused);
      expect(rendered.container.querySelector(".threshold-control .setting-error")!.textContent).toBe("Use a number above 0, up to 100.");
      act(() => field.dispatchEvent(new FocusEvent("focusout", { bubbles: true })));
      expect(field.value).toBe(shown);
      expect(performanceNote(rendered.container)).toBeNull();
    }
    rendered.unmount();
  }
  rendered = null;
  expect(onThresholdCommit).not.toHaveBeenCalled();
  expect(onChange).not.toHaveBeenCalled();
});

test("while the Selected handle is dragged the note gives the preview", () => {
  const onThresholdCommit = vi.fn();
  rendered = renderForTest(<CarvingStep {...performanceProps({ onThresholdCommit })} />);
  const container = rendered.container, handle = selectedHandle(container);
  expect(settingText(container)).toBe("Performance 70.8\u00a0%, volume 69.4\u00a0%");         // the carving's own point
  expect(performanceNote(container)).toBeNull();
  // The chart is 260 px wide, as its view box
  vi.spyOn(handle.parentElement!, "getBoundingClientRect").mockReturnValue(DOMRect.fromRect({ x: 0, y: 0, width: 260, height: 130 }));
  const axis = container.querySelector(".performance-chart .histogram-axis")!;
  const left = Number(axis.getAttribute("x1")), right = Number(axis.getAttribute("x2"));
  const pointer = (type: string, volume: number) => act(() => {
    handle.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientX: left + volume * (right - left) }));
  });
  pointer("pointerdown", 0.694);
  pointer("pointermove", 0.5517);
  expect(performanceNote(container)).toBe("Preview: performance 82\u00a0%, volume about 55\u00a0%.");
  expect(controlNumber(container).value).toBe("82");
  expect(container.querySelector(".performance-chart-carving")).not.toBeNull();
  expect(onThresholdCommit).not.toHaveBeenCalled();
  pointer("pointerup", 0.5517);
  expect(onThresholdCommit).toHaveBeenCalledExactlyOnceWith({ threshold: null, performance_kept: 0.82 });
});

test("a share handed on stays in the field and on the chart until the form holds it and its results arrive", () => {
  // Also for a carving that was asked no share (a cutoff from the config, or an earlier version), which cannot tell that the form's is new
  for (const asked of [0.7, null]) {
    const summary = performanceCarving({ ...PERFORMANCE, asked });
    const props = performanceProps({ summary });
    const shown = renderForTest(<CarvingStep {...props} />);
    const expectHeld = () => {
      expect(controlNumber(shown.container).value).toBe("90");
      expect(settingText(shown.container)).toBe("Performance 90.0\u00a0%, volume about 45.0\u00a0%");
      expect(performanceNote(shown.container)).toBe("Preview: performance 90\u00a0%, volume about 45\u00a0%.");
    };
    press(selectedHandle(shown.container), "Home");
    releaseKey(selectedHandle(shown.container), "Home");
    expectHeld();                                                                              // waiting behind another run
    shown.rerender(<CarvingStep {...props} form={formWithShare(props.form, 0.9)} />);
    expectHeld();                                                                              // in the form, not stored yet
    shown.rerender(<CarvingStep {...props} form={storedShare(0.9)} />);
    expectHeld();                                                                              // stored, the stage status not read yet
    shown.rerender(<CarvingStep {...props} form={storedShare(0.9)} carvingDimmed />);
    expectHeld();                                                                              // running
    const reached = performanceCarving({ ...PERFORMANCE, asked: 0.9, performance: 0.901, volume: 0.448 });
    shown.rerender(<CarvingStep {...props} form={storedShare(0.9)} summary={reached} />);
    expect(settingText(shown.container)).toBe("Performance 90.1\u00a0%, volume 44.8\u00a0%");
    expect(performanceNote(shown.container)).toBeNull();
    shown.unmount();
  }
});

test("the results of a first share leave the field and the handle on a second one handed on during its run", () => {
  const onThresholdCommit = vi.fn();
  const props = performanceProps({ onThresholdCommit });
  rendered = renderForTest(<CarvingStep {...props} />);
  press(selectedHandle(rendered.container), "Home");
  releaseKey(selectedHandle(rendered.container), "Home");
  rendered.rerender(<CarvingStep {...props} form={storedShare(0.9)} carvingDimmed />);           // the run of 90 %
  typeAndLeave(controlNumber(rendered.container), "82");                                         // waits behind it
  expect(onThresholdCommit).toHaveBeenLastCalledWith({ threshold: null, performance_kept: 0.82 });
  const first = performanceCarving({ ...PERFORMANCE, asked: 0.9, performance: 0.9, volume: 0.45 });
  const expectSecond = () => {
    expect(controlNumber(rendered!.container).value).toBe("82");
    expect(settingText(rendered!.container)).toMatch(/^Performance 82\.0\u00a0%, volume about /);
    expect(performanceNote(rendered!.container)).toMatch(/^Preview: performance 82\u00a0%/);
  };
  rendered.rerender(<CarvingStep {...props} form={storedShare(0.9)} summary={first} />);         // its results, the form still at 90 %
  expectSecond();
  rendered.rerender(<CarvingStep {...props} form={storedShare(0.82)} summary={first} carvingDimmed />);
  expectSecond();
});

test("a share typed after another was moved on the chart replaces it, also back to the stored one while the other is on its way", () => {
  const onThresholdCommit = vi.fn();
  rendered = renderForTest(<CarvingStep {...performanceProps({ onThresholdCommit })} />);
  press(selectedHandle(rendered.container), "Home");
  releaseKey(selectedHandle(rendered.container), "Home");
  typeAndLeave(controlNumber(rendered.container), "70");
  expect(onThresholdCommit.mock.calls).toEqual([[{ threshold: null, performance_kept: 0.9 }], [{ threshold: null, performance_kept: 0.7 }]]);
  expect(settingText(rendered.container)).toBe("Performance 70.8\u00a0%, volume 69.4\u00a0%");
});

test("a share below what the least carving gives previews the least carving", () => {
  rendered = renderForTest(<CarvingStep {...performanceProps()} />);
  type(controlNumber(rendered.container), "30");
  expect(performanceNote(rendered.container)).toBe("Preview: performance 55\u00a0%, volume about 100\u00a0%.");
  expect(settingText(rendered.container)).toBe("Performance 55.0\u00a0%, volume about 100.0\u00a0%");
  type(controlNumber(rendered.container), "95");                                             // and one above the most a cut gives, that cut
  expect(performanceNote(rendered.container)).toBe("Preview: performance 90\u00a0%, volume about 45\u00a0%.");
});

test("the Selected handle moved to an end of the line asks for no more than that end gives", () => {
  const onThresholdCommit = vi.fn();
  const curve = PERFORMANCE.curve!;
  const [most, middle, least] = curve.points;
  // 90.0 and 54.8 % rounded; and 0, which the engine refuses as a share to keep
  for (const [ends, atHome, atEnd] of [[[0.8996, 0.5478], 0.899, 0.547], [[0.9, 0], 0.9, 0.001]] as const) {
    const points = [{ ...most, performance: ends[0] }, middle, { ...least, performance: ends[1] }];
    rendered = renderForTest(<CarvingStep {...performanceProps({ onThresholdCommit, summary: performanceCarving({ ...PERFORMANCE, curve: { ...curve, points } }) })} />);
    for (const [key, share] of [["Home", atHome], ["End", atEnd]] as const) {
      press(selectedHandle(rendered.container), key);
      releaseKey(selectedHandle(rendered.container), key);
      expect(onThresholdCommit).toHaveBeenLastCalledWith({ threshold: null, performance_kept: share });
    }
    rendered.unmount();
  }
  rendered = null;
});

test("a criterion that carves at a cutoff from its config has an empty field, and a share typed replaces the cutoff", () => {
  const onThresholdCommit = vi.fn();
  const summary = performanceCarving({ ...PERFORMANCE, asked: null, outcome: null });
  const line = "This criterion carves at a score cutoff set in its config file. Set a performance here to replace it.";
  rendered = renderForTest(<CarvingStep {...performanceProps({ onThresholdCommit, summary }, { threshold: { method: "cutoff", value: 1.5 } })} />);
  const container = rendered.container;
  expect(controlNumber(container).value).toBe("");
  expect(container.querySelector(".step-reason")!.textContent).toBe(line);
  expect(container.querySelector(".result-row-figure")!.textContent).toBe("70.8\u00a0%");
  expect(container.querySelector(".performance-results")!.textContent).not.toContain("Required");
  expect(settingText(container)).toBe("Performance 70.8\u00a0%, volume 69.4\u00a0%");
  expect(performanceNote(container)).toBeNull();
  // Entered and left empty: the cutoff stays
  typeAndLeave(controlNumber(container), "");
  expect(onThresholdCommit).not.toHaveBeenCalled();
  typeAndLeave(controlNumber(container), "82");
  expect(onThresholdCommit).toHaveBeenCalledExactlyOnceWith({ threshold: null, performance_kept: 0.82 });
  rendered.rerender(<CarvingStep {...performanceProps({ onThresholdCommit, summary })} form={storedShare(0.82)} />);
  expect(container.textContent).not.toContain(line);
  expect(controlNumber(container).value).toBe("82");
});

test("before a carving there is the number field and no chart", () => {
  rendered = renderForTest(<CarvingStep {...weightedCarvingProps({}, { summary: null, scorePoints: null })} />);
  expect(controlNumber(rendered.container).value).toBe("70");
  expect(rendered.container.querySelector(".performance-results")).toBeNull();
  rendered.unmount();
  // Nor where nothing reaches the test surfaces on an empty site, whose carving reports no curve
  for (const [performance, figure] of [[null, undefined], [{ ...PERFORMANCE, curve: null }, "70.8\u00a0%"]] as const) {
    const shown = renderForTest(<CarvingStep {...performanceProps({ summary: performanceCarving(performance) })} />);
    expect(controlNumber(shown.container).disabled).toBe(false);
    expect(shown.container.querySelector(".performance-results .result-row-figure")?.textContent).toBe(figure);
    expect(shown.container.querySelector(".performance-chart")).toBeNull();
    type(controlNumber(shown.container), "82");
    expect(performanceNote(shown.container)).toBeNull();
    shown.unmount();
  }
  rendered = null;
});

// When the curve holds is tested in ProjectWorkspace.performance_preview.
test("without a curve that holds, the Selected handle still moves and is handed on, but no preview figures are given", () => {
  const beforeSlopeLimit = performanceCarving({ ...PERFORMANCE, curve: { ...PERFORMANCE.curve!, includes_slope_limit: false } });
  for (const overrides of [{ curveHolds: false }, { summary: beforeSlopeLimit }]) {
    const onThresholdCommit = vi.fn();
    const shown = renderForTest(<CarvingStep {...performanceProps({ onThresholdCommit, ...overrides })} />);
    press(selectedHandle(shown.container), "Home");
    expect(controlNumber(shown.container).value).toBe("90");
    expect(performanceNote(shown.container)).toBeNull();
    expect(settingText(shown.container)).toBe("Performance 90.0\u00a0%");
    expect(shown.container.querySelector(".performance-chart svg")!.getAttribute("aria-label")).toBe("Performance against volume. Selected: performance 90.0\u00a0%.");
    releaseKey(selectedHandle(shown.container), "Home");
    expect(onThresholdCommit).toHaveBeenCalledExactlyOnceWith({ threshold: null, performance_kept: 0.9 });
    shown.unmount();
  }
});

test("a performance not handed on yet is not taken to another criterion, nor to another mode of the same one", () => {
  rendered = renderForTest(<CarvingStep {...performanceProps({ criterionId: "1" })} />);
  type(controlNumber(rendered.container), "82");
  rendered.rerender(<CarvingStep {...performanceProps({ criterionId: "2" })} />);
  expect(controlNumber(rendered.container).value).toBe("70");
  type(controlNumber(rendered.container), "82");
  rendered.rerender(<CarvingStep {...performanceProps({ criterionId: "2", form: formFor("irradiance") })} />);
  expect(controlNumber(rendered.container).value).toBe("70");
});

test("the performance and its chart are dimmed with the carving when the analysis is out of date, their text at full opacity", () => {
  const removeStyleSheet = addStyleSheetForTest("src/theme/panels.css");
  try {
    rendered = renderForTest(<CarvingStep {...weightedCarvingProps({}, { summary: performanceCarving(PERFORMANCE), analysisOutOfDate: true })} />);
    const dimmed = rendered.container.querySelector(".carving-content-dimmed")!;
    const results = dimmed.querySelector(".performance-results")!;
    expect(textBearingElementsIn(results).flatMap((element) => fadingOpacitiesOf(element, dimmed))).toEqual([]);
    expect(Number(getComputedStyle(results.querySelector(".performance-chart-line")!).opacity)).toBeLessThan(1);
  } finally {
    removeStyleSheet();
  }
});

test("a criterion's place in the chain comes from the run summary, and says what the earlier criteria left and the later can raise", () => {
  const entry = (id: string) => ({ id, name: id, colour: "#000000", mode: "daylight", carving: null, voxels_at_start: null, volume_kept_m3: null });
  const summary: RunSummary = { carving: null, envelope: null, massing: null, criteria: [entry("1"), entry("2"), entry("3")] };
  expect(isLastInChain(summary, "1")).toBe(false);
  expect(isLastInChain(summary, "2")).toBe(false);
  expect(isLastInChain(summary, "3")).toBe(true);
  expect(isLastInChain(summary)).toBe(true);              // the carving shown is then the last criterion's
  expect(isLastInChain({ ...summary, criteria: [] }, "1")).toBe(true);
  expect(isLastInChain(null, "1")).toBe(true);
  rendered = renderForTest(<CarvingStep {...weightedCarvingProps({}, { summary: performanceCarving(PERFORMANCE), volume: VOLUME_OF_PERFORMANCE, lastInChain: false })} />);
  // What the earlier criteria left is read from the carving's own figures, not from its place in the list
  expect(rendered.container.textContent).toContain("86.8\u00a0% of what the earlier criteria left");
  click(rendered.container.querySelector('button[aria-label="About performance"]')!);
  expect(rendered.container.querySelector('[role="tooltip"]')!.textContent).toContain("Later criteria can only raise it.");
});

test("the cutoff line cannot be moved while the threshold cannot be changed", () => {
  const onThresholdCommit = vi.fn();
  rendered = renderForTest(<CarvingStep {...performanceProps({ thresholdDisabledReason: "A run is in progress" })} />);
  expect(controlNumber(rendered.container).disabled).toBe(true);
  expect(rendered.container.querySelector('.performance-chart [role="slider"]')).toBeNull();
  rendered.unmount();
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({}, { thresholdDisabledReason: "A run is in progress" })} />);
  expect(ruleChoices(rendered.container).every((choice) => choice.disabled)).toBe(true);
  rendered.unmount();
  rendered = renderForTest(<CarvingStep {...carvingProps({ onThresholdCommit, thresholdDisabledReason: "A run is in progress" })} />);
  expect(cutoffHandle(rendered.container).getAttribute("aria-disabled")).toBe("true");
  pressHandleKey(rendered.container, "PageUp");
  releaseHandleKey(rendered.container, "PageUp");
  expect(onThresholdCommit).not.toHaveBeenCalled();
  expect(rendered.container.querySelector(".histogram-cutoff-label")!.textContent).toBe("1.5");
});

test("a run report that cannot be read says so instead of an empty panel", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "There is no result file" }), { status: 404 })));
  rendered = renderForTest(inProjectSession(<RunReportPanel onClose={vi.fn()} />));
  await act(async () => {});
  expect(rendered.container.querySelector(".run-report-problem")!.textContent)
    .toBe("Could not read the run report. Build the envelope or the massing again to write a new one.");
  expect(rendered.container.querySelector("pre")).toBeNull();
  vi.unstubAllGlobals();
});

/** Types *text* one character at a time, as a keyboard does: each keystroke is an input event with the text so far. */
function typeKeys(input: HTMLInputElement, text: string) {
  type(input, "");
  for (let length = 1; length <= text.length; length++) type(input, text.slice(0, length));
}

test("while the analysis is out of date, only a carving setting with an error stays editable, and its change runs nothing", () => {
  const onCarvingSettingCommit = vi.fn(), onChange = vi.fn();
  let form = formFor("daylight");
  form = formReducer(form, { type: "save_rejected", reply: { field_errors: [{ field: "max_slope_deg", message: "Input should be greater than 0" }], grid_plan: null } });
  rendered = renderForTest(<CarvingStep {...carvingProps({ form, isWeightedMode: true, analysisOutOfDate: true, onCarvingSettingCommit, onChange })} />);
  const slope = rendered.container.querySelector<HTMLInputElement>('[data-setting="max_slope_deg"] input[inputmode]')!;
  expect(slope.disabled).toBe(false);
  expect(rendered.container.querySelector<HTMLInputElement>('[data-setting="carve_above"] input')!.disabled).toBe(true);
  expect(rendered.container.querySelector<HTMLInputElement>(".threshold-control input[inputmode]")!.disabled).toBe(true);
  // A slider is locked with its number field, and stays editable with it when it holds the error.
  expect(rendered.container.querySelector<HTMLInputElement>('[data-setting="score_smoothing"] input[type="range"]')!.disabled).toBe(true);
  expect(rendered.container.querySelector<HTMLInputElement>('[data-setting="max_slope_deg"] input[type="range"]')!.disabled).toBe(false);
  typeKeys(slope, "45");
  act(() => slope.dispatchEvent(new FocusEvent("focusout", { bubbles: true })));
  expect(onChange).toHaveBeenLastCalledWith({ max_slope_deg: 45 });
  expect(onCarvingSettingCommit).not.toHaveBeenCalled();
});

test("Whole view | Share of the view share one row in equal columns, with the carving rule's info beside them, not on a line of its own", () => {
  // A setting field is a column (settings_form.css); the carving rule's is a row (panels.css).
  const removeStyleSheets = [addStyleSheetForTest("src/settings_form/settings_form.css"), addStyleSheetForTest("src/theme/panels.css")];
  try {
    rendered = renderForTest(<CarvingStep {...viewCarvingProps({})} />);
    const choice = rendered.container.querySelector('[data-setting="threshold"]')!;
    expect(getComputedStyle(choice).flexDirection).toBe("row");
    const rules = getComputedStyle(choice.querySelector(".carving-rule-options")!);
    expect([rules.display, rules.gridTemplateColumns]).toEqual(["grid", "repeat(2, minmax(0, 1fr))"]);
    // The "i" comes after the radios in the page, so the reading and tab order are the order on the screen
    const radios = choice.querySelector('[role="radiogroup"]')!, info = choice.querySelector('button[aria-label^="About "]')!;
    expect(radios.compareDocumentPosition(info) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  } finally {
    for (const remove of removeStyleSheets) remove();
  }
});

function viewCarvingProps(settings: Record<string, unknown>, overrides: Partial<CarvingStepProps> = {}): CarvingStepProps {
  return carvingProps({ form: formFor("view", settings), isWeightedMode: true, scorePoints: DAYLIGHT_POINTS, ...overrides });
}
const controlNumber = (container: HTMLElement) => container.querySelector<HTMLInputElement>(".threshold-control input[inputmode]")!;
// The height from which a view criterion counts its test points: first in the fold of the carving settings, under Whole view.
const heightField = (container: HTMLElement) => container.querySelector<HTMLElement>('.carving-settings [data-setting="view_from_height_m"]');
const heightNumber = (container: HTMLElement) => heightField(container)!.querySelector<HTMLInputElement>("input[inputmode]")!;
const heightSlider = (container: HTMLElement) => heightField(container)!.querySelector<HTMLInputElement>("input[type=range]");
const countingLine = (container: HTMLElement) => container.querySelector<HTMLElement>(".counting-from-line");

test("a new view criterion opens on Whole view, with Share of the view beside it, no control and no height line in the main view", () => {
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({})} />);
  const container = rendered.container;
  expect(ruleChoices(container).map((choice) => [choice.parentElement!.textContent, choice.checked]))
    .toEqual([["Whole view", true], ["Share of the view", false]]);
  expect(container.querySelector(".carving-content .threshold-control")).toBeNull();
  expect(countingLine(container)).toBeNull();                 // at 0 every test point counts: nothing to say
  expect(heightField(container)).toBeNull();                  // the fold is closed
  click(container.querySelector<HTMLButtonElement>('.carving-rule-choice button[aria-label^="About "]')!);
  expect(document.querySelector('[role="tooltip"]')!.textContent).toContain(
    "Whole view (the default): every counted test point keeps its whole view of the features. All test points of this criterion count unless a height is set under More carving settings.");
});

test("the fold holds Count test points from first, in m at 0, a number field before an analysis; the view kept is not there", () => {
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({})} />);
  const container = rendered.container;
  unfoldCarvingSettings(container);
  const field = heightField(container)!;
  expect(container.querySelector(".setting-group-folded")!.firstElementChild).toBe(field);
  expect(field.querySelector("label")!.textContent).toBe("Include test points from");
  expect(field.querySelector(".setting-unit")!.textContent).toBe("m");
  expect(heightNumber(container).value).toBe("0");
  expect(heightSlider(container)).toBeNull();
  expect(container.querySelector('.carving-settings [data-setting="view_kept"]')).toBeNull();
  // A highest test point at 0 m gives no slider either.
  rendered.unmount();
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({}, { viewCells: { ...VIEW_CELLS, points_top_m: 0 } })} />);
  unfoldCarvingSettings(rendered.container);
  expect(heightSlider(rendered.container)).toBeNull();
});

test("the height's tooltip names the elevation of the lowest test point once the analysis reported it, and its config key", () => {
  const help = "Includes only the test points at this height or higher. Lower ones are shown gray in the 3D view. 0 includes all test points of this criterion.";
  const tooltipAfterOpening = (container: HTMLElement) => {
    unfoldCarvingSettings(container);
    click(heightField(container)!.querySelector<HTMLButtonElement>('button[aria-label^="About "]')!);
    return document.querySelector('[role="tooltip"]')!.textContent!;
  };
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({}, { viewCells: { ...VIEW_CELLS, points_top_m: 30, points_lowest_z: 43.2 } })} />);
  const withElevation = tooltipAfterOpening(rendered.container);
  expect(withElevation).toContain(`${help} Heights are measured from the lowest test point of this criterion (elevation 43.2\u00a0m in the model).`);
  expect(withElevation).toContain("view_from_height_m");
  rendered.unmount();
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({})} />);
  const before = tooltipAfterOpening(rendered.container);
  expect(before).toContain(`${help} Heights are measured from the lowest test point of this criterion.`);
  expect(before).not.toContain("elevation");
});

test("the height's slider runs from 0 to the highest test point of the analysis in steps of 1 m", () => {
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({ view_from_height_m: 12 }, { viewCells: { ...VIEW_CELLS, points_top_m: 30 } })} />);
  unfoldCarvingSettings(rendered.container);
  const slider = heightSlider(rendered.container)!;
  expect([slider.min, slider.max, slider.step, slider.value]).toEqual(["0", "30", "1", "12"]);
  expect(heightNumber(rendered.container).value).toBe("12");
});

test("the height's slider reaches a top that is not a whole number of metres: its last stop is the top itself", () => {
  const onChange = vi.fn();
  const props = viewCarvingProps({ view_from_height_m: 12 }, { viewCells: { ...VIEW_CELLS, points_top_m: 37.4 }, autoUpdate: false, onChange });
  rendered = renderForTest(<CarvingStep {...props} />);
  unfoldCarvingSettings(rendered.container);
  const slider = heightSlider(rendered.container)!;
  expect([slider.max, slider.step]).toEqual(["38", "1"]);
  type(slider, "38");
  expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ view_from_height_m: 37.4 }));
  type(slider, "37");
  expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ view_from_height_m: 37 }));
  rendered.unmount();
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({ view_from_height_m: 37.4 }, { viewCells: { ...VIEW_CELLS, points_top_m: 37.4 } })} />);
  unfoldCarvingSettings(rendered.container);
  expect(heightSlider(rendered.container)!.value).toBe("38");   // at the top
});

test("a height above 0 is said under the rule, with the points counted when the results are in date with it", () => {
  const view = { ...VIEW_KEPT, points_with_view: 10416, counted: { from_m: 12, points: 3874, view_kept: 1 } };
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({ view_from_height_m: 12 }, { summary: { ...CARVING, view } })} />);
  const lineText = () => countingLine(rendered!.container)!.querySelector("span")!.textContent;
  expect(lineText()).toBe("Test points included from 12\u00a0m up: 3\u202f874 of 10\u202f416");
  rendered.unmount();
  // without results, with results of another height, or with results dimmed: the height alone
  for (const overrides of [{ summary: null }, { summary: { ...CARVING, view: { ...view, counted: { ...view.counted, from_m: 8 } } } },
                           { summary: { ...CARVING, view }, carvingDimmed: true }]) {
    rendered = renderForTest(<CarvingStep {...viewCarvingProps({ view_from_height_m: 12 }, overrides)} />);
    expect(lineText()).toBe("Test points included from 12\u00a0m up");
    rendered.unmount();
  }
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({ view_from_height_m: 0 }, { summary: { ...CARVING, view } })} />);
  expect(countingLine(rendered.container)).toBeNull();
  rendered.unmount();
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({ threshold: { method: "view_kept" }, view_from_height_m: 12 })} />);
  expect(countingLine(rendered.container)).toBeNull();
});

test("Change beside the height in use opens the fold and puts the focus in the height's field", () => {
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({ view_from_height_m: 12 })} />);
  const container = rendered.container;
  expect(heightField(container)).toBeNull();
  const change = countingLine(container)!.querySelector("button")!;
  expect(change.textContent).toBe("Change");
  expect(change.getAttribute("aria-label")).toBe("Change the lowest height of the included test points");
  click(change);
  expect(heightField(container)).not.toBeNull();
  expect(document.activeElement).toBe(heightNumber(container));
});

test("a warning's link to the height opens the fold that holds it, so the workspace can focus the field", () => {
  const view = (request: { name: string } | null) => (
    <SettingToFocusContext.Provider value={request}><CarvingStep {...viewCarvingProps({ view_from_height_m: 40 })} /></SettingToFocusContext.Provider>
  );
  rendered = renderForTest(view(null));
  expect(heightField(rendered.container)).toBeNull();
  rendered.rerender(view({ name: "view_from_height_m" }));
  expect(heightField(rendered.container)).not.toBeNull();
  // the workspace focuses the input the field's label targets (data-input-id)
  expect(document.getElementById(heightField(rendered.container)!.dataset.inputId!)).toBe(heightNumber(rendered.container));
});

test("the height the fold's control holds while it is moved reaches the step's caller, and null once it is handed on", () => {
  const onHeldHeightChange = vi.fn();
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({}, { viewCells: { ...VIEW_CELLS, points_top_m: 30 }, onHeldHeightChange })} />);
  unfoldCarvingSettings(rendered.container);
  type(heightSlider(rendered.container)!, "9");
  expect(onHeldHeightChange).toHaveBeenLastCalledWith(9);
  expect(countingLine(rendered.container)!.textContent).toContain("Test points included from 9\u00a0m up");    // the line follows at once
});

const VIEW_KEPT = {
  looks_at: "features" as const, view_kept: 0.75, view_kept_start: 0.02, points_with_view: 100, points_without_view_left: 10,
  regions: [{ name: "Sea", view_kept: 0.75, view_kept_start: 0.02, points_with_view: 100, points_without_view_left: 10 }],
  by_height: [{ from_m: 0, to_m: 6, view_kept: 0.5, view_kept_start: 0.1, points_with_view: 100, points_without_view_left: 10 }],
};
const VIEW_CELLS = { regions: ["Sea"], cells: 1504, cell_deg: 0.75, cell_deg_wanted: null, protect_hidden_views: false };

test("a view criterion with a view block shows what it kept under its rule, coloured by the features of the project", () => {
  const viewFeatures = [{ name: "Sea", colour: "#3366cc" }, { name: "Hills", colour: "#81b29a" }];
  const summary = { ...CARVING, view: { ...VIEW_KEPT, regions: [...VIEW_KEPT.regions, { ...VIEW_KEPT.regions[0], name: "Park" }] } };
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({}, { summary, viewCells: VIEW_CELLS, viewFeatures })} />);
  const container = rendered.container;
  const results = container.querySelector(".view-kept-results")!;
  expect(results).not.toBeNull();
  // after the rule, before the folded carving settings
  expect(container.querySelector(".carving-rule-choice")!.compareDocumentPosition(results) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(results.compareDocumentPosition(container.querySelector(".carving-settings")!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  const swatches = [...results.querySelectorAll<HTMLElement>(".view-kept-regions .view-kept-swatch")];
  expect(swatches.map((swatch) => swatch.style.background)).toEqual(["rgb(51, 102, 204)", ""]);       // Park is no feature of the project (deleted since the run): no colour
  expect(swatches[1].classList.contains("view-kept-swatch-none")).toBe(true);
  expect(results.querySelector(".view-kept-details")).not.toBeNull();
});

const VIEW_TARGETS = { targets: ["Tower"], samples: 812, spacing: 1, spacing_wanted: null, protect_hidden_views: false };

test("a criterion that looks at targets keeps the height's slider, the datum's elevation and the cut of its test surfaces", () => {
  // A run that looks at targets reports no view cells: the heights of its test points are in its targets summary.
  const targets = { ...VIEW_TARGETS, points_top_m: 30, points_lowest_z: 43.2 };
  const summary = { criteria: [{ id: "c1", view_cells: null, view_targets: targets }] } as unknown as RunSummary;
  const cells = viewCellsOfCriterion(summary, "c1");
  const viewTargets = viewTargetsOfCriterion(summary, "c1");
  expect(cells).toBeNull();
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({ view_from_height_m: 12 }, { viewCells: cells, viewTargets })} />);
  unfoldCarvingSettings(rendered.container);
  const slider = heightSlider(rendered.container)!;
  expect([slider.min, slider.max, slider.value]).toEqual(["0", "30", "12"]);
  click(heightField(rendered.container)!.querySelector<HTMLButtonElement>('button[aria-label^="About "]')!);
  expect(document.querySelector('[role="tooltip"]')!.textContent).toContain("(elevation 43.2 m in the model)");
  const origin = [500, -300, 40] as [number, number, number];
  const cut = testSurfacesCutOf(formFor("view", { view_from_height_m: 12 }), "c1", null, testPointHeightsOf(cells, viewTargets), origin);
  expect(cut!.z).toBeCloseTo(43.2 + 12 - 40);
});

test("the target table of a run that looks at targets takes no colour of a feature that has a target's name", () => {
  const viewFeatures = [{ name: "Tower", colour: "#3366cc" }];
  const region = (name: string) => ({ ...VIEW_KEPT.regions[0], name });
  const summary = { ...CARVING, view: { ...VIEW_KEPT, looks_at: "targets" as const, regions: [region("Tower"), region("Dome")] } };
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({}, { summary, viewFeatures })} />);
  const swatches = [...rendered.container.querySelectorAll<HTMLElement>(".view-kept-regions .view-kept-swatch")];
  expect(swatches).toHaveLength(2);
  expect(swatches.map((swatch) => swatch.style.background)).toEqual(["", ""]);
});

test("no results block for another mode, or for a view criterion whose summary has no view block", () => {
  rendered = renderForTest(<CarvingStep {...weightedCarvingProps({}, { summary: { ...CARVING, view: VIEW_KEPT } })} />);
  expect(rendered.container.querySelector(".view-kept-results")).toBeNull();
  rendered.unmount();
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({}, { summary: { ...CARVING, view: null } })} />);
  expect(rendered.container.querySelector(".view-kept-results")).toBeNull();
});

test("a view criterion draws no histogram, whatever points the run holds", () => {
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({})} />);
  expect(rendered.container.querySelector(".score-histogram")).toBeNull();
  expect(rendered.container.querySelector(".histogram-cutoff-handle")).toBeNull();
});

test("Share of the view keeps its label, its 5 to 100 % slider and refuses a 0", () => {
  const onThresholdCommit = vi.fn();
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({ threshold: { method: "view_kept" } }, { onThresholdCommit })} />);
  const container = rendered.container;
  expect(ruleChoices(container).map((choice) => choice.checked)).toEqual([false, true]);
  expect(container.querySelector(".threshold-control label")!.textContent).toBe("Required view");
  expect(controlNumber(container).value).toBe("75");
  const slider = container.querySelector<HTMLInputElement>(".threshold-control input[type=range]")!;
  expect([slider.min, slider.max]).toEqual(["5", "100"]);
  typeAndLeave(controlNumber(container), "0");
  expect(onThresholdCommit).not.toHaveBeenCalled();
  expect(container.querySelector(".threshold-control .setting-error")).not.toBeNull();
});

test("moving the height to 12 m in the fold saves the rule, the height and nothing of the other rule", () => {
  const onThresholdCommit = vi.fn();
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({}, { onThresholdCommit })} />);
  unfoldCarvingSettings(rendered.container);
  typeAndLeave(heightNumber(rendered.container), "12");
  expect(onThresholdCommit).toHaveBeenCalledExactlyOnceWith({ threshold: { method: "view_from_height" }, view_from_height_m: 12, view_kept: null });
});

test("moving the share to 60 % saves the rule, the share and nothing of the other rule", () => {
  const onThresholdCommit = vi.fn();
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({ threshold: { method: "view_kept" } }, { onThresholdCommit })} />);
  typeAndLeave(controlNumber(rendered.container), "60");
  expect(onThresholdCommit).toHaveBeenCalledExactlyOnceWith({ threshold: { method: "view_kept" }, view_kept: 0.6, view_from_height_m: null });
});

test("choosing a rule saves exactly its settings, starting at the setting's default unless the form holds a value", () => {
  const onChange = vi.fn();
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({}, { autoUpdate: false, onChange })} />);
  click(ruleChoices(rendered.container)[1]);
  expect(onChange).toHaveBeenLastCalledWith({ threshold: { method: "view_kept" }, view_kept: 0.75, view_from_height_m: null });
  rendered.unmount();
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({ threshold: { method: "view_kept" }, view_kept: 0.5 }, { autoUpdate: false, onChange })} />);
  click(ruleChoices(rendered.container)[0]);
  expect(onChange).toHaveBeenLastCalledWith({ threshold: { method: "view_from_height" }, view_from_height_m: 0, view_kept: null });
  rendered.unmount();
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({ threshold: { method: "view_kept" }, view_kept: 0.5, view_from_height_m: 8 }, { autoUpdate: false, onChange })} />);
  click(ruleChoices(rendered.container)[0]);
  expect(onChange).toHaveBeenLastCalledWith({ threshold: { method: "view_from_height" }, view_from_height_m: 8, view_kept: null });
});

test("a view rule chosen again starts where the user left it, per criterion: Share and back to Whole view keeps the height", () => {
  const onChange = vi.fn();
  const props = (settings: Record<string, unknown>, criterionId = "a") => viewCarvingProps(settings, { autoUpdate: false, onChange, criterionId });
  rendered = renderForTest(<CarvingStep {...props({ view_from_height_m: 8 })} />);
  click(ruleChoices(rendered.container)[1]);
  expect(onChange).toHaveBeenLastCalledWith({ threshold: { method: "view_kept" }, view_kept: 0.75, view_from_height_m: null });
  // The form as that choice left it, with the share then moved to 60 %: back to Whole view starts at 8 m, not 0.
  rendered.rerender(<CarvingStep {...props({ threshold: { method: "view_kept" }, view_kept: 0.6, view_from_height_m: null })} />);
  click(ruleChoices(rendered.container)[0]);
  expect(onChange).toHaveBeenLastCalledWith({ threshold: { method: "view_from_height" }, view_from_height_m: 8, view_kept: null });
  // And Share again starts at 60 %, not the default 75 %.
  rendered.rerender(<CarvingStep {...props({ threshold: { method: "view_from_height" }, view_from_height_m: 8, view_kept: null })} />);
  click(ruleChoices(rendered.container)[1]);
  expect(onChange).toHaveBeenLastCalledWith({ threshold: { method: "view_kept" }, view_kept: 0.6, view_from_height_m: null });
  // Another criterion does not take this one's height: it starts at the default.
  rendered.rerender(<CarvingStep {...props({ threshold: { method: "view_kept" }, view_kept: 0.5 }, "b")} />);
  click(ruleChoices(rendered.container)[0]);
  expect(onChange).toHaveBeenLastCalledWith({ threshold: { method: "view_from_height" }, view_from_height_m: 0, view_kept: null });
});

test("a view criterion whose config names another rule shows neither rule chosen and says it can be replaced", () => {
  const line = "The carving rule of this criterion was set in its config file. Choose a rule here to replace it.";
  for (const settings of [{ threshold: { method: "cutoff", value: 1.5 } }, { threshold: { method: "performance_kept" } }]) {
    rendered = renderForTest(<CarvingStep {...viewCarvingProps(settings)} />);
    expect(ruleChoices(rendered.container).map((choice) => choice.checked)).toEqual([false, false]);
    expect(rendered.container.querySelector(".threshold-control")).toBeNull();
    expect(rendered.container.querySelector(".step-reason")!.textContent).toBe(line);
    rendered.unmount();
  }
  rendered = null;
});

test("Score smoothing is hidden in the fold under Whole view and shown under Share of the view, where the height is not; the slope limit stays", () => {
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({})} />);
  unfoldCarvingSettings(rendered.container);
  expect(rendered.container.querySelector('.carving-settings [data-setting="score_smoothing"]')).toBeNull();
  expect(rendered.container.querySelector('.carving-settings [data-setting="max_slope_deg"]')).not.toBeNull();
  rendered.unmount();
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({ threshold: { method: "view_kept" } })} />);
  unfoldCarvingSettings(rendered.container);
  expect(heightField(rendered.container)).toBeNull();
  expect(rendered.container.querySelector('.carving-settings [data-setting="score_smoothing"]')).not.toBeNull();
  expect(rendered.container.querySelector('.carving-settings [data-setting="max_slope_deg"]')).not.toBeNull();
});

test("the slope limit left empty is off for a view criterion under either rule, as the engine has it", () => {
  const slope = settingView("max_slope_deg", "view");
  for (const threshold of [undefined, { method: "view_from_height" }, { method: "view_kept" }]) {
    const form = formFor("view", threshold === undefined ? {} : { threshold });
    expect(emptyMeaningOf(slope, form)).toMatch(/^If empty in .+: off\.$/);
    expect(automaticValueOf(slope, form)!.text).toBe("off");
  }
});

test("the 3D view cuts the selected criterion's test surfaces only on Whole view with a height above 0 and a known lowest elevation", () => {
  const cells = { ...VIEW_CELLS, points_top_m: 30, points_lowest_z: 43.2 };
  const origin = [500, -300, 40] as [number, number, number];
  const cut = testSurfacesCutOf(formFor("view", { view_from_height_m: 12 }), "c1", null, cells, origin);
  expect(cut!.groupId).toBe("c1");
  expect(cut!.z).toBeCloseTo(43.2 + 12 - 40);                                            // in the meshes' local coordinates
  // it follows the height the control holds while it is moved, before the form has it
  expect(testSurfacesCutOf(formFor("view", { view_from_height_m: 12 }), "c1", 20, cells, origin)!.z).toBeCloseTo(43.2 + 20 - 40);
  expect(testSurfacesCutOf(formFor("view", {}), "c1", 5, cells, origin)!.z).toBeCloseTo(43.2 + 5 - 40);
  for (const [form, held, cellsOf] of [
    [formFor("view", {}), null, cells],                                                    // at 0 every test point counts
    [formFor("view", { view_from_height_m: 12 }), 0, cells],                               // moved back to 0
    [formFor("view", { threshold: { method: "view_kept" }, view_from_height_m: 12 }), null, cells],
    [formFor("daylight", {}), null, cells],
    [formFor("view", { view_from_height_m: 12 }), null, { ...cells, points_lowest_z: null }],   // an older analysis
    [formFor("view", { view_from_height_m: 12 }), null, null],                             // no analysis
  ] as const) {
    expect(testSurfacesCutOf(form, "c1", held, cellsOf, origin)).toBeNull();
  }
  expect(testSurfacesCutOf(formFor("view", { view_from_height_m: 12 }), undefined, null, cells, origin)).toBeNull();
});

// The result block every kind of criterion has (ResultBlock): Sun hours and the Angle rule have its Volume row alone.
const VOLUME_OF_CARVING = { volume: 0.61, volumeOfReceived: 0.61, parts: { kept: 0.61, removedByRule: 0.078, removedBySlopeLimit: 0.312, removedByEarlierCriteria: 0 } };
const comesBefore = (first: Element, second: Element) => Boolean(first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING);
const rowNames = (block: Element) => [...block.querySelectorAll(".result-row-name")].map((name) => name.textContent);

test("a Sun hours criterion shows its volume between its setting and the histogram", () => {
  rendered = renderForTest(<CarvingStep {...carvingProps({ volume: VOLUME_OF_CARVING })} />);
  const container = rendered.container;
  const block = container.querySelector(".result-block")!;
  expect(block.querySelector("h3")!.textContent).toBe("With current settings");
  expect(rowNames(block)).toEqual(["Volume"]);
  expect(block.querySelector(".result-row-figure")!.textContent).toBe("61.0\u00a0%");
  expect(block.querySelector(".volume-bar")!.getAttribute("aria-label")).toBe("Of the maximum volume: kept 61.0\u00a0%, removed 7.8\u00a0%, slope limit 31.2\u00a0%.");
  expect(comesBefore(container.querySelector(".threshold-control")!, block)).toBe(true);
  expect(comesBefore(block, container.querySelector(".score-histogram")!)).toBe(true);
});

test("the Angle rule shows its volume under its sentence", () => {
  rendered = renderForTest(<CarvingStep {...carvingProps({ form: formFor("tilted_plane"), volume: VOLUME_OF_CARVING })} />);
  const container = rendered.container;
  const block = container.querySelector(".result-block")!;
  expect(rowNames(block)).toEqual(["Volume"]);
  expect(comesBefore(container.querySelector(".step-reason")!, block)).toBe(true);
});

test("a view criterion shows its volume under the view kept, in one block", () => {
  rendered = renderForTest(<CarvingStep {...viewCarvingProps({}, { summary: { ...CARVING, view: VIEW_KEPT }, volume: VOLUME_OF_CARVING })} />);
  const blocks = rendered.container.querySelectorAll(".result-block");
  expect(blocks).toHaveLength(1);
  expect(rowNames(blocks[0])).toEqual(["View kept", "Volume"]);
});

test("without volume figures, or before a carving, Sun hours and the Angle rule show no block", () => {
  for (const props of [carvingProps(), carvingProps({ summary: null, volume: VOLUME_OF_CARVING }), carvingProps({ form: formFor("tilted_plane") })]) {
    const shown = renderForTest(<CarvingStep {...props} />);
    expect(shown.container.querySelector(".result-block")).toBeNull();
    shown.unmount();
  }
});

test("the block is dimmed with a carving that is out of date or being replaced, for every kind of criterion", () => {
  const dimmedBlock = (props: CarvingStepProps) => {
    const shown = renderForTest(<CarvingStep {...props} />);
    const dimmed = shown.container.querySelector(".carving-content-dimmed .result-block") !== null;
    shown.unmount();
    return dimmed;
  };
  const view = { summary: { ...CARVING, view: VIEW_KEPT }, volume: VOLUME_OF_CARVING };
  const weighted = { summary: performanceCarving(PERFORMANCE), volume: VOLUME_OF_CARVING };
  for (const state of [{ carvingDimmed: true }, { analysisOutOfDate: true }]) {
    expect(dimmedBlock(carvingProps({ volume: VOLUME_OF_CARVING, ...state }))).toBe(true);
    expect(dimmedBlock(carvingProps({ form: formFor("tilted_plane"), volume: VOLUME_OF_CARVING, ...state }))).toBe(true);
    expect(dimmedBlock(viewCarvingProps({}, { ...view, ...state }))).toBe(true);
    expect(dimmedBlock(weightedCarvingProps({}, { ...weighted, ...state }))).toBe(true);
  }
  expect(dimmedBlock(carvingProps({ volume: VOLUME_OF_CARVING }))).toBe(false);
});

test("a weighted criterion's Volume row is read from its carving's voxel counts, as every kind's is: without them it has its performance alone", () => {
  const rowsWith = (volume: CarvingStepProps["volume"]) => {
    const shown = renderForTest(<CarvingStep {...weightedCarvingProps({}, { summary: performanceCarving(PERFORMANCE), volume })} />);
    const rows = [...shown.container.querySelectorAll(".performance-results .result-row")].map((row) => [...row.querySelectorAll(".result-row-name, .result-row-figure")].map((part) => part.textContent));
    shown.unmount();
    return rows;
  };
  expect(rowsWith(VOLUME_OF_PERFORMANCE)).toEqual([["Performance", "70.8\u00a0%"], ["Volume", "69.4\u00a0%"]]);
  // A carving that does not report its counts (one made before the engine gave the maximum volume's) has no Volume row until it is carved again
  expect(rowsWith(null)).toEqual([["Performance", "70.8\u00a0%"]]);
});

test("a weighted criterion whose carving kept nothing has its Volume row from the carving's voxel counts", () => {
  // With nothing kept the counts still say what the criterion received, and so what the earlier criteria removed
  const nothingKept = performanceCarving({ ...PERFORMANCE, asked: 1, performance: 1, volume: 0, volume_of_received: 0, slope_limit_volume: 0 });
  const fromCounts = { volume: 0, volumeOfReceived: 0, parts: { kept: 0, removedByRule: 0.8, removedBySlopeLimit: 0, removedByEarlierCriteria: 0.2 } };
  rendered = renderForTest(<CarvingStep {...weightedCarvingProps({}, { summary: nothingKept, volume: fromCounts })} />);
  const rows = [...rendered.container.querySelectorAll(".performance-results .result-row")];
  expect(rows.map((row) => row.querySelector(".result-row-name")!.textContent)).toEqual(["Performance", "Volume"]);
  expect(rows[1].querySelector(".result-row-figure")!.textContent).toBe("0.0\u00a0%");
});

test("the preview of a share that no cut reaches gives the most a cut gives, not rounded up to the share", () => {
  // The most a cut gives is 99.97 %: at 100 % asked the carving will read "99.97 %", not reached
  const most = { ...PERFORMANCE, curve: { ...PERFORMANCE.curve!, points: [{ cutoff: 1, performance: 0.9997, volume: 0.45 }, ...PERFORMANCE.curve!.points.slice(1)] } };
  rendered = renderForTest(<CarvingStep {...performanceProps({ summary: performanceCarving(most) })} />);
  type(controlNumber(rendered.container), "100");
  expect(performanceNote(rendered.container)).toBe("Preview: performance 99.97\u00a0%, volume about 45\u00a0%.");
});
