// @vitest-environment node
import { expect, test } from "vitest";
import type { CriterionCarvingSummary, CriterionEntry } from "../api_client/client";
import type { StageState } from "../stages";
import {
  activeCriteria, cardLineOf, cardResultLine, cardStatusText, carvingUpdatedText, chainSummaryLine, criterionStatus, orderAfterDropping, orderAfterMoving,
  runActionOf, selectionAfterRemoving, criteriaProtectingNothing, stagesByCriterionOf, stagesDuringRun,
} from "./criteria_state";
import { groupedDigits } from "../format_numbers";

function entry(id: string, overrides: Partial<CriterionEntry> = {}): CriterionEntry {
  return { id, name: `Criterion ${id}`, named_by_user: false, colour: "#336699", bypassed: false, energy_weighted: false, view_look_at: "features", test_surface_files: ["roofs.obj"], settings: {}, ...overrides };
}

type Stages = Record<"preprocessing" | "thresholding", StageState>;
const CURRENT: Stages = { preprocessing: "current", thresholding: "current" };
const THRESHOLD_OUT_OF_DATE: Stages = { preprocessing: "current", thresholding: "out_of_date" };
const ALL_OUT_OF_DATE: Stages = { preprocessing: "out_of_date", thresholding: "out_of_date" };
const NOTHING: Stages = { preprocessing: "missing", thresholding: "missing" };

test("active criteria leave out the bypassed ones, in order", () => {
  const criteria = [entry("1"), entry("2", { bypassed: true }), entry("3")];
  expect(activeCriteria(criteria).map((criterion) => criterion.id)).toEqual(["1", "3"]);
});

test("a criterion whose stages are current is current", () => {
  const criteria = [entry("1"), entry("2")];
  expect(criterionStatus(criteria[1], criteria, { "1": CURRENT, "2": CURRENT }, null)).toEqual({ kind: "current" });
});

test("a bypassed criterion is bypassed, whatever else holds", () => {
  const criteria = [entry("1", { bypassed: true, test_surface_files: [] })];
  expect(criterionStatus(criteria[0], criteria, {}, "1")).toEqual({ kind: "bypassed" });
});

test("the criterion the run is working on is running", () => {
  const criteria = [entry("1"), entry("2")];
  const stages = { "1": CURRENT, "2": THRESHOLD_OUT_OF_DATE };
  expect(criterionStatus(criteria[1], criteria, stages, "2")).toEqual({ kind: "running" });
  expect(criterionStatus(criteria[0], criteria, stages, "2")).toEqual({ kind: "current" });
});

test("a criterion with no test surfaces asks for them", () => {
  const criteria = [entry("1", { test_surface_files: [] })];
  expect(criterionStatus(criteria[0], criteria, { "1": NOTHING }, null)).toEqual({ kind: "no_test_surfaces" });
});

test("a criterion without results is not run yet", () => {
  const criteria = [entry("1")];
  expect(criterionStatus(criteria[0], criteria, { "1": NOTHING }, null)).toEqual({ kind: "not_run" });
  expect(criterionStatus(criteria[0], criteria, { "1": { preprocessing: "current", thresholding: "missing" } }, null)).toEqual({ kind: "not_run" });
  expect(criterionStatus(criteria[0], criteria, {}, null)).toEqual({ kind: "not_run" });
});

test("a criterion whose own analysis is out of date is out of date", () => {
  const criteria = [entry("1"), entry("2")];
  const stages = { "1": ALL_OUT_OF_DATE, "2": ALL_OUT_OF_DATE };
  expect(criterionStatus(criteria[0], criteria, stages, null)).toEqual({ kind: "out_of_date" });
  expect(criterionStatus(criteria[1], criteria, stages, null)).toEqual({ kind: "out_of_date" });
});

test("a criterion with only its thresholding out of date and nothing earlier out of date is out of date", () => {
  const criteria = [entry("1"), entry("2")];
  expect(criterionStatus(criteria[1], criteria, { "1": CURRENT, "2": THRESHOLD_OUT_OF_DATE }, null)).toEqual({ kind: "out_of_date" });
  expect(criterionStatus(criteria[0], criteria, { "1": THRESHOLD_OUT_OF_DATE, "2": THRESHOLD_OUT_OF_DATE }, null)).toEqual({ kind: "out_of_date" });
});

test("a criterion that waits for an earlier one updates from the first earlier one that is not current", () => {
  const criteria = [entry("1"), entry("2", { name: "Daylight" }), entry("3")];
  const stages = { "1": CURRENT, "2": THRESHOLD_OUT_OF_DATE, "3": THRESHOLD_OUT_OF_DATE };
  expect(criterionStatus(criteria[2], criteria, stages, null)).toEqual({ kind: "updates_from", from: "Daylight" });
  const bothEarlier = { ...stages, "1": THRESHOLD_OUT_OF_DATE };
  expect(criterionStatus(criteria[2], criteria, bothEarlier, null)).toEqual({ kind: "updates_from", from: "Criterion 1" });
});

test("updates from names only a criterion a run brings up to date first: not while an earlier one protects nothing", () => {
  const criteria = [entry("1", { name: "Facades", test_surface_files: [] }), entry("2", { name: "Daylight" }), entry("3")];
  const stages = { "1": NOTHING, "2": CURRENT, "3": THRESHOLD_OUT_OF_DATE };
  expect(criterionStatus(criteria[2], criteria, stages, null)).toEqual({ kind: "out_of_date" });
  // Never run but with test surfaces, it does run first.
  const withSurfaces = [{ ...criteria[0], test_surface_files: ["facades.obj"] }, criteria[1], criteria[2]];
  expect(criterionStatus(withSurfaces[2], withSurfaces, stages, null)).toEqual({ kind: "updates_from", from: "Facades" });
});

test("updates from is not named while any criterion that is on protects nothing, earlier or later; the helper lists those criteria", () => {
  const criteria = [entry("1", { name: "Facades" }), entry("2"), entry("3", { test_surface_files: [] }), entry("4", { test_surface_files: [], bypassed: true })];
  const stages = { "1": THRESHOLD_OUT_OF_DATE, "2": THRESHOLD_OUT_OF_DATE, "3": NOTHING };
  expect(criteriaProtectingNothing(criteria).map((criterion) => criterion.id)).toEqual(["3"]);
  expect(criterionStatus(criteria[1], criteria, stages, null)).toEqual({ kind: "out_of_date" });
  const allProtect = criteria.slice(0, 2);
  expect(criterionStatus(allProtect[1], allProtect, stages, null)).toEqual({ kind: "updates_from", from: "Facades" });
});

test("during a run a criterion's stages are current once the run has done them and out of date while it still has to", () => {
  const stages = { "1": CURRENT, "2": CURRENT, "3": NOTHING };
  const progress = { 1: { thresholding: "done" as const }, 2: { thresholding: "running" as const }, 3: { preprocessing: "waiting" as const, thresholding: "waiting" as const } };
  expect(stagesDuringRun(stages, progress)).toEqual({ "1": CURRENT, "2": THRESHOLD_OUT_OF_DATE, "3": NOTHING });
  expect(stagesDuringRun({ "1": THRESHOLD_OUT_OF_DATE }, { 1: { thresholding: "done" } })).toEqual({ "1": CURRENT });
  expect(stagesDuringRun({}, { 4: { preprocessing: "done", thresholding: "running" } })).toEqual({ "4": { preprocessing: "current", thresholding: "missing" } });
});

test("a bypassed criterion is skipped when looking back for the earlier one", () => {
  const criteria = [entry("1"), entry("2", { bypassed: true }), entry("3")];
  const stages = { "1": CURRENT, "3": THRESHOLD_OUT_OF_DATE };      // a bypassed criterion is absent from the stages
  expect(criterionStatus(criteria[2], criteria, stages, null)).toEqual({ kind: "out_of_date" });
});

test("the words of each status; a current criterion has none because its result line is shown", () => {
  expect(cardStatusText({ kind: "current" })).toBeNull();
  expect(cardStatusText({ kind: "out_of_date" })).toBe("Out of date");
  expect(cardStatusText({ kind: "updates_from", from: "Daylight" })).toBe("Updates after Daylight");
  expect(cardStatusText({ kind: "running" })).toBe("Running");
  expect(cardStatusText({ kind: "bypassed" })).toBe("Off");
  expect(cardStatusText({ kind: "no_test_surfaces" })).toBe("Choose test surfaces");
  expect(cardStatusText({ kind: "not_run" })).toBe("Not run yet");
});

const CARVING = {
  threshold_value: 1.5, voxels_occupied: 1000, voxels_kept: 610, voxels_removed: 390, retention_pct: 61,
  carve_above_extra_voxels_removed: 0, slope_limit_extra_voxels_removed: 0, performance_measure_missing: false,
};

/** A weighted criterion's carving with its performance block; the block's volume differs from the share the card gives. */
const WITH_PERFORMANCE = {
  ...CARVING,
  performance: { metric: "sky_component", unit: "%", empty: 30, before: 12, now: 21.3, performance: 0.71, performance_before: 0.4, volume: 0.5, volume_of_received: 0.61,
                 points: 100, curve: null },
};

function summary(carving: CriterionCarvingSummary["carving"], volumeRemoved: number | null): CriterionCarvingSummary {
  return { id: "1", name: "Criterion 1", colour: "#336699", mode: "daylight", carving, voxels_at_start: 1000, volume_kept_m3: 5000, volume_removed_m3: volumeRemoved };
}

test("the card reads the performance first", () => {
  expect(cardResultLine(summary(WITH_PERFORMANCE, null), false)).toBe("Performance 71\u00a0%, keeps 61\u00a0% of the remaining volume");
  expect(cardResultLine(summary(WITH_PERFORMANCE, 18400))).toBe("Performance 71\u00a0%, keeps 61\u00a0% of the volume");
  expect(cardResultLine(summary(WITH_PERFORMANCE, null))).toBe("Performance 71\u00a0%, keeps 61\u00a0% of the volume");
});

test("the result line of a weighted mode without a performance block is the line the other modes get", () => {
  expect(cardResultLine(summary({ ...CARVING, performance: null }, null))).toBe("Keeps 61 % of the volume");
  expect(cardResultLine(summary({ ...CARVING, performance: null }, null), false)).toBe("Keeps 61 % of the remaining volume");
});

test("the result line of an unweighted mode gives the share it kept of the volume that reached it, with no m³", () => {
  expect(cardResultLine(summary(CARVING, 1250.4))).toBe("Keeps 61 % of the volume");
  expect(cardResultLine(summary(CARVING, null))).toBe("Keeps 61 % of the volume");
  expect(cardResultLine(summary({ ...CARVING, retention_pct: 60.5 }, null))).toBe("Keeps 61 % of the volume");     // a whole percent
});

test("the result line of a view criterion on Whole view gives the height above 0 and none at 0; the one with a share gives the share", () => {
  const view = { looks_at: "features" as const, view_kept: 0.752, view_kept_start: 0.02, points_with_view: 10, points_without_view_left: 2, regions: [], by_height: [] };
  expect(cardResultLine(summary({ ...CARVING, view: { ...view, counted: { from_m: 12, points: 40, view_kept: 1 } } }, null))).toBe("Whole view kept from 12 m up, keeps 61\u00a0% of the volume");
  expect(cardResultLine(summary({ ...CARVING, view: { ...view, counted: { from_m: 0, points: 90, view_kept: 0.9 } } }, null))).toBe("Whole view kept, keeps 61\u00a0% of the volume");
  expect(cardResultLine(summary({ ...CARVING, view: { ...view, counted: null } }, null))).toBe("View kept 75 %, keeps 61\u00a0% of the volume");
});

test("the result line of a view criterion gives the view kept, and without a view block the line the other modes get", () => {
  const view = { looks_at: "features" as const, view_kept: 0.752, view_kept_start: 0.02, points_with_view: 10, points_without_view_left: 2, regions: [], by_height: [] };
  expect(cardResultLine(summary({ ...CARVING, view }, null))).toBe("View kept 75 %, keeps 61\u00a0% of the volume");
  expect(cardResultLine(summary({ ...CARVING, view }, null), false)).toBe("View kept 75\u00a0%, keeps 61\u00a0% of the remaining volume");
  expect(cardResultLine(summary({ ...CARVING, view: null }, null))).toBe("Keeps 61 % of the volume");
  expect(cardResultLine(summary({ ...CARVING, view: { ...view, view_kept: null } }, null))).toBe("Keeps 61 % of the volume");
});

test("the combined result gives the share of the maximum volume kept with two or more criteria, and the volume above a base height", () => {
  const chain = { volume_after_each_m3: [4800, 2900], share_of_max_volume_kept: 0.612 };
  const based = { ...CARVING, kept_volume: { volume_m3: 54000, score_mass_share: 0.1, decided_volume_m3: 31000, decided_volume_kept_m3: 12400.4 } };
  expect(chainSummaryLine(chain, CARVING, 2)).toBe("Combined result: kept 61 % of the maximum volume");
  expect(chainSummaryLine(chain, based, 2)).toBe(`Combined result: kept 61 % of the maximum volume, ${groupedDigits(12400)} m³ of it above the base height`);
  expect(chainSummaryLine(chain, based, 1)).toBe(`Result: kept 61 % of the maximum volume, ${groupedDigits(12400)} m³ of it above the base height`);
  expect(chainSummaryLine(chain, CARVING, 1)).toBeNull();     // one criterion without a base height: its card says it
  expect(chainSummaryLine({ ...chain, share_of_max_volume_kept: null }, CARVING, 2)).toBeNull();
  expect(chainSummaryLine(null, CARVING, 2)).toBeNull();
});

test("a criterion without numbers has no result line", () => {
  expect(cardResultLine(summary(null, null))).toBeNull();
});

test("the selection stays unless the selected card is removed, then moves to the next card, else the previous one", () => {
  const criteria = [entry("1"), entry("2"), entry("3")];
  expect(selectionAfterRemoving(criteria, "2", "2")).toBe("3");
  expect(selectionAfterRemoving(criteria, "1", "1")).toBe("2");
  expect(selectionAfterRemoving(criteria, "3", "3")).toBe("2");
  expect(selectionAfterRemoving(criteria, "1", "3")).toBe("3");
  expect(selectionAfterRemoving([entry("1")], "1", "1")).toBe("1");
});

test("the stages of each criterion as the service gives them, a stage it does not name read as missing", () => {
  expect(stagesByCriterionOf({ 1: { preprocessing: "current", thresholding: "out_of_date", exporting: "current" }, 2: { preprocessing: "current" } }))
    .toEqual({ 1: THRESHOLD_OUT_OF_DATE, 2: { preprocessing: "current", thresholding: "missing" } });
  expect(stagesByCriterionOf(undefined)).toEqual({});
});

test("reordering with the keyboard moves a card one place, and not past either end", () => {
  expect(orderAfterMoving(["1", "2", "3"], "2", -1)).toEqual(["2", "1", "3"]);
  expect(orderAfterMoving(["1", "2", "3"], "2", 1)).toEqual(["1", "3", "2"]);
  expect(orderAfterMoving(["1", "2", "3"], "1", -1)).toBeNull();
  expect(orderAfterMoving(["1", "2", "3"], "3", 1)).toBeNull();
});

test("a card dropped on another takes its place, the cards between moving one place", () => {
  expect(orderAfterDropping(["1", "2", "3"], "1", "3")).toEqual(["2", "3", "1"]);
  expect(orderAfterDropping(["1", "2", "3"], "3", "1")).toEqual(["3", "1", "2"]);
  expect(orderAfterDropping(["1", "2", "3"], "2", "2")).toBeNull();
  expect(orderAfterDropping(["1", "2", "3"], "4", "2")).toBeNull();
});

test("from the second criterion on, the result line says the share is of the volume that the one before left", () => {
  expect(cardResultLine(summary(CARVING, null), false)).toBe("Keeps 61\u00a0% of the remaining volume");
  expect(cardLineOf({ kind: "current" }, summary(CARVING, null), false)).toBe("Keeps 61\u00a0% of the remaining volume");
});

test("a card's line is its result while current, else its status", () => {
  expect(cardLineOf({ kind: "current" }, summary(CARVING, 1250.4))).toBe(cardResultLine(summary(CARVING, 1250.4)));
  expect(cardLineOf({ kind: "current" }, undefined)).toBe("");
  expect(cardLineOf({ kind: "bypassed" }, summary(CARVING, 1250.4))).toBe("Off");
  expect(cardLineOf({ kind: "updates_from", from: "Daylight on windows" }, undefined)).toBe("Updates after Daylight on windows");
});

test("the line of a carving update names the criteria it carved, none with one criterion, and is absent when it carved none", () => {
  expect(carvingUpdatedText(["2", "3"], { 1: "A", 2: "B", 3: "C" })).toBe("Carving updated: B, C.");
  expect(carvingUpdatedText(["1"], undefined)).toBe("Carving updated.");
  expect(carvingUpdatedText(["9"], { 1: "A" })).toBe("Carving updated.");
  expect(carvingUpdatedText([], { 1: "A" })).toBeNull();
});

test("the run a project needs: the analysis when it is not current, else the carving, else none", () => {
  expect(runActionOf({ preprocessing: "missing", thresholding: "missing" })).toBe("analysis");
  expect(runActionOf({ preprocessing: "out_of_date", thresholding: "current" })).toBe("analysis");
  expect(runActionOf({ preprocessing: "current", thresholding: "out_of_date" })).toBe("carving");
  expect(runActionOf({ preprocessing: "current", thresholding: "missing" })).toBe("carving");
  expect(runActionOf({ preprocessing: "current", thresholding: "current" })).toBeNull();
});

test("with a base height the card gives only the shares, not the volume above the base", () => {
  const kept = { volume_m3: 54000, score_mass_share: 0.35, decided_volume_m3: 31000, decided_volume_kept_m3: 12400 };
  expect(cardResultLine(summary({ ...WITH_PERFORMANCE, kept_volume: kept }, null))).toBe("Performance 71\u00a0%, keeps 61\u00a0% of the volume");
});
