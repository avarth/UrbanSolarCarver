// The preview of a weighted criterion's cutoff in the open project: while the curve of the last carving holds (use_curve_validity.ts) it gives
// the volume and the performance, also from the release until the new results arrive; otherwise the share of the volume alone.
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { PerformanceSummary, RunSummary } from "../api_client/client";
import { FakeWebSocket } from "../api_client/fake_websocket_for_test";
import { CURRENT, FACADES, OUT_OF_DATE, ROOFS, openChain, panel, select, service as chainService, type ChainService, type CriterionStages } from "./chain_service_for_test";
import { holdReply } from "../viewer_overlays/render_for_test";
import {
  buttonIn, closeProjectSettings, container, endWorkspaceTest, json, openPanelSection, openProjectSettings, pinnedBar, projectSettings, settle, startWorkspaceTest, typeAndLeave, waitForTheSave,
} from "./project_workspace_for_test";

vi.mock("../viewer/scene", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../viewer/scene")>()), ViewerScene: (await import("../viewer/fake_scene_for_test")).FakeViewerScene,
}));

beforeEach(startWorkspaceTest);
afterEach(endWorkspaceTest);

const THRESHOLD_OUT_OF_DATE: CriterionStages = { preprocessing: "current", thresholding: "out_of_date" };
const PERFORMANCE: PerformanceSummary = {
  metric: "sky_component", unit: "%", empty: 33.97, before: 18.42, now: 24.05,
  performance: 0.708, performance_before: 0.542, volume: 0.694, volume_of_received: 0.618, points: 40,
  curve: {
    chosen_cutoff: 1.5, includes_slope_limit: true,
    points: [
      { cutoff: 1.5, carve_amount: 0.936, performance: 0.708, volume: 0.45 },
      { cutoff: 5.5, carve_amount: 0.615, performance: 0.608, volume: 0.85 },
      { cutoff: 9.6, carve_amount: 0, performance: 0.55, volume: 1 },
    ],
  },
};

/** The score points of the daylight criterion, with the scores the cutoff is compared with: 0, 1, 5 and 9.6 m². */
function daylightPoints(): ArrayBuffer {
  const text = JSON.stringify({
    origin: [0, 0, 0], shape: [2, 2, 1], voxel_size: 1, mode: "daylight", scores_kind: "weighted_sum", weight_unit: "", score_unit: "m2", score_min: 0, score_max: 9.6,
    compared_score_max: 9.6, occupied_count: 4, point_count: 4, thinning_step: 1, has_mask: true, has_compared_scores: true,
  });
  const header = new TextEncoder().encode(text.padEnd(Math.ceil(text.length / 4) * 4));
  const scores = new Uint8Array(Float32Array.from([0, 1, 5, 9.6]).buffer);
  const parts = [new Uint8Array(Uint32Array.from([header.length]).buffer), header, new Uint8Array(Uint32Array.from([0, 1, 2, 3]).buffer), scores, Uint8Array.from([1, 1, 0, 0]), scores];
  const packed = new Uint8Array(parts.reduce((length, part) => length + part.length, 0));
  parts.reduce((offset, part) => (packed.set(part, offset), offset + part.length), 0);
  return packed.buffer;
}

/** What the run summary gives as the performance of the daylight criterion (ROOFS) now. */
let performanceNow = PERFORMANCE;
/** While set, the run summary answers once it resolves. */
let summaryAnswersWhen: Promise<void> | null = null;

function withPerformance(chain: ChainService) {
  performanceNow = PERFORMANCE;
  summaryAnswersWhen = null;
  chain.scorePointsOf = { [ROOFS.id]: daylightPoints() };
  chain.runCriterionStages = { [ROOFS.id]: ["thresholding"] };
  const answer = chain.answer;
  chain.answer = async (address, init) => {
    const reply = await answer(address, init);
    if (!address.endsWith("/run/summary")) return reply;
    await holdReply(summaryAnswersWhen);
    const summary = await reply.json() as RunSummary;
    return json<RunSummary>({ ...summary, criteria: (summary.criteria ?? []).map((entry) => (
      entry.id === ROOFS.id ? { ...entry, carving: { ...entry.carving!, performance: performanceNow } } : entry)) });
  };
}

async function openRoofs(entries = [ROOFS]) {
  await openChain(entries, Object.fromEntries(entries.map((entry) => [entry.id, CURRENT])), withPerformance);
  if (entries.length > 1) await select(ROOFS.name);
  openCarvingRule();
}
function openCarvingRule() {
  panel();
  openPanelSection("Carving rule");
}
async function updateByHand() {
  openProjectSettings();
  await act(async () => projectSettings()!.querySelector<HTMLInputElement>('[data-setting="carving_updates_itself"] input[role="switch"]')!.click());
  await settle();
  closeProjectSettings();
  openCarvingRule();
}
const handle = () => container().querySelector<HTMLElement>(".histogram-cutoff-handle")!;
const pressKey = (type: "keydown" | "keyup", key: string) => act(async () => { handle().dispatchEvent(new KeyboardEvent(type, { key, bubbles: true })); });
/** Moves the cutoff line a tenth of the range, to 2.46 m², and lets it go. */
async function moveAndRelease() {
  await pressKey("keydown", "PageUp");
  await pressKey("keyup", "PageUp");
}
const note = () => container().querySelector(".score-histogram-preview-note")?.textContent ?? null;
const markShown = () => container().querySelector(".performance-chart-preview") !== null;
const stepDimmed = () => container().querySelector(".carving-content-dimmed") !== null;
const FROM_CURVE = "volume about 55\u00a0%, performance about 68\u00a0%.";
const FROM_SCORES = "keeps about 50\u00a0% of the volume, before the slope limit.";

function expectPreviewFromCurve() {
  expect(note()).toContain(FROM_CURVE);
  expect(markShown()).toBe(true);
}
function expectPreviewFromScores() {
  expect(note()).toContain("of the volume, before the slope limit.");
  expect(note()).not.toContain("performance");
  expect(markShown()).toBe(false);
}
const steepestSlope = () => {
  const field = () => panel().querySelector<HTMLInputElement>('[data-setting="max_slope_deg"] input[inputmode]');
  if (field() === null) act(() => [...panel().querySelectorAll<HTMLButtonElement>("button[aria-expanded=false]")].find((button) => button.textContent!.includes("More"))?.click());
  return field()!;
};

test("with automatic updates the preview keeps the volume and performance from the release until the new results arrive", async () => {
  await openRoofs();
  await pressKey("keydown", "PageUp");
  expectPreviewFromCurve();
  chainService.criterionStages[ROOFS.id] = THRESHOLD_OUT_OF_DATE;
  await pressKey("keyup", "PageUp");
  await settle();
  expect(chainService.runsStarted).toEqual([["thresholding"]]);
  expect(stepDimmed()).toBe(true);
  expectPreviewFromCurve();
  FakeWebSocket.opened[0].send({ type: "stage_progress", stage: "thresholding", criterion: ROOFS.id, done: 0, total: 1 });
  await settle();
  expectPreviewFromCurve();

  let answerSummary = () => {};
  summaryAnswersWhen = new Promise((resolve) => { answerSummary = resolve; });
  performanceNow = { ...PERFORMANCE, performance: 0.68, curve: { ...PERFORMANCE.curve!, chosen_cutoff: 2.46 } };
  chainService.criterionStages[ROOFS.id] = CURRENT;
  FakeWebSocket.opened[0].send({ type: "run_finished", stages: ["thresholding"], files: [] });
  await settle();
  expectPreviewFromCurve();                                         // the run is done, its results are not here yet
  await act(async () => answerSummary());
  await settle();
  expect(container().querySelector(".performance-results")!.textContent).toContain("68.0\u00a0%");
  // The new carving's curve is read in its turn
  await pressKey("keydown", "PageUp");
  expect(note()).toContain("performance about");
});

test("with automatic updates off the preview keeps the two figures after the cutoff is stored, until Update carving", async () => {
  await openRoofs();
  await updateByHand();
  chainService.criterionStages[ROOFS.id] = THRESHOLD_OUT_OF_DATE;     // what the stage status says once the change is saved
  await moveAndRelease();
  await waitForTheSave();
  await settle();
  expect(chainService.runsStarted).toEqual([]);
  expect(stepDimmed()).toBe(true);
  expectPreviewFromCurve();
});

test("another carving setting saved, its stage status not replied yet: the preview is not read from the curve of the setting before", async () => {
  await openRoofs();
  await updateByHand();
  // The save is stored and the stage status goes on saying what it said before it
  typeAndLeave(steepestSlope(), "40");
  await waitForTheSave();
  await settle();
  expect(chainService.patches.at(-1)!.body.values).toMatchObject({ max_slope_deg: 40 });
  expect(stepDimmed()).toBe(false);
  await pressKey("keydown", "PageUp");
  expect(note()).toContain(FROM_SCORES);
  expectPreviewFromScores();
});

test("an earlier criterion changed: the preview is not read from the curve, also after this criterion's own cutoff was changed", async () => {
  await openRoofs([FACADES, ROOFS]);
  await updateByHand();
  chainService.criterionStages[ROOFS.id] = THRESHOLD_OUT_OF_DATE;
  await moveAndRelease();
  await waitForTheSave();
  await settle();
  expectPreviewFromCurve();
  chainService.criterionStages = { [FACADES.id]: THRESHOLD_OUT_OF_DATE, [ROOFS.id]: THRESHOLD_OUT_OF_DATE };
  await act(async () => { window.dispatchEvent(new Event("focus")); });
  await settle();
  await pressKey("keydown", "PageUp");
  expectPreviewFromScores();
});

test("an earlier criterion carved again in a run cancelled before this one's: the curve no longer holds though the earlier one is current", async () => {
  await openRoofs([FACADES, ROOFS]);
  chainService.criterionStages = { [FACADES.id]: CURRENT, [ROOFS.id]: THRESHOLD_OUT_OF_DATE };
  chainService.runCriterionStages = { [FACADES.id]: ["thresholding"], [ROOFS.id]: ["thresholding"] };
  await moveAndRelease();
  await settle();
  FakeWebSocket.opened[0].send({ type: "stage_progress", stage: "thresholding", criterion: FACADES.id, done: 0, total: 1 });
  FakeWebSocket.opened[0].send({ type: "run_cancelled" });
  await settle();
  await pressKey("keydown", "PageUp");
  expectPreviewFromScores();
});

test("another criterion selected and back: the curve still holds, but not once a run carved an earlier criterion again meanwhile", async () => {
  await openRoofs([FACADES, ROOFS]);
  await updateByHand();
  chainService.criterionStages[ROOFS.id] = THRESHOLD_OUT_OF_DATE;
  await moveAndRelease();
  await waitForTheSave();
  await settle();
  await select(FACADES.name);
  await select(ROOFS.name);
  openCarvingRule();
  await pressKey("keydown", "PageUp");
  expect(note()).toContain("performance about");

  await select(FACADES.name);
  chainService.runCriterionStages = { [FACADES.id]: ["thresholding"], [ROOFS.id]: ["thresholding"] };
  await act(async () => buttonIn(pinnedBar(), "Update carving").click());
  await settle();
  FakeWebSocket.opened[0].send({ type: "run_cancelled" });
  await settle();
  await select(ROOFS.name);
  openCarvingRule();
  await pressKey("keydown", "PageUp");
  expectPreviewFromScores();
});

test("a carving out of date for a reason the page has not seen: the curve does not hold, nor after the cutoff is changed", async () => {
  await openRoofs();
  await updateByHand();
  chainService.criterionStages[ROOFS.id] = THRESHOLD_OUT_OF_DATE;     // run again outside the app, say
  await act(async () => { window.dispatchEvent(new Event("focus")); });
  await settle();
  await moveAndRelease();
  await waitForTheSave();
  await settle();
  expectPreviewFromScores();
});

test("a carving out of date when the project opens: the page cannot tell why, so the curve does not hold", async () => {
  await openChain([ROOFS], { [ROOFS.id]: THRESHOLD_OUT_OF_DATE }, withPerformance);
  openCarvingRule();
  await pressKey("keydown", "PageUp");
  expectPreviewFromScores();
});

test("the base height changed after the carving: the curve does not hold, also with a cutoff stored before", async () => {
  await openRoofs();
  await updateByHand();
  chainService.criterionStages[ROOFS.id] = THRESHOLD_OUT_OF_DATE;
  await moveAndRelease();
  await waitForTheSave();
  await settle();
  expectPreviewFromCurve();
  openProjectSettings();
  const baseHeight = projectSettings()!.querySelector<HTMLInputElement>('[data-setting="base_height"] input[inputmode]')!;
  typeAndLeave(baseHeight, "6");
  await settle();
  closeProjectSettings();
  openCarvingRule();
  await pressKey("keydown", "PageUp");
  expectPreviewFromScores();
});

test("an analysis out of date: the curve does not hold", async () => {
  await openChain([ROOFS], { [ROOFS.id]: CURRENT }, withPerformance);
  openCarvingRule();
  await updateByHand();
  chainService.criterionStages[ROOFS.id] = THRESHOLD_OUT_OF_DATE;
  await moveAndRelease();
  await waitForTheSave();
  await settle();
  expectPreviewFromCurve();
  chainService.criterionStages[ROOFS.id] = OUT_OF_DATE;
  await act(async () => { window.dispatchEvent(new Event("focus")); });
  await settle();
  expectPreviewFromScores();
});
