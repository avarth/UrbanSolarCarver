// @vitest-environment node
import { expect, test } from "vitest";
import type { CriterionCarvingSummary, RunSummary } from "../api_client/client";
import { volumeFiguresOfCriterion } from "./results_of_criterion";

type Carving = NonNullable<RunSummary["carving"]>;

/** A carving that received *voxelsReceived* of a maximum volume of *voxelsMaxVolume* voxels (null: a carving that does not report it). */
function carvingOf(voxelsReceived: number, voxelsKept: number, voxelsMaxVolume: number | null, slopeLimitVoxels = 0): Carving {
  return {
    threshold_value: 0, voxels_occupied: voxelsReceived, voxels_max_volume: voxelsMaxVolume, voxels_kept: voxelsKept, voxels_removed: voxelsReceived - voxelsKept,
    retention_pct: (100 * voxelsKept) / voxelsReceived, carve_above_extra_voxels_removed: 0, slope_limit_extra_voxels_removed: slopeLimitVoxels,
    performance_measure_missing: false,
  };
}

function entryOf(id: string, voxelsReceived: number, voxelsKept: number, voxelsMaxVolume: number | null, slopeLimitVoxels = 0): CriterionCarvingSummary {
  return {
    id, name: `Criterion ${id}`, colour: "#7F77DD", mode: "time-based", carving: carvingOf(voxelsReceived, voxelsKept, voxelsMaxVolume, slopeLimitVoxels),
    voxels_at_start: voxelsReceived, volume_kept_m3: null,
  };
}

function summaryOf(criteria: CriterionCarvingSummary[]): RunSummary {
  return { carving: criteria[criteria.length - 1]?.carving ?? carvingOf(100, 50, 100), envelope: null, massing: null, criteria, chain: null };
}

test("a later criterion's volume is read against the maximum volume its own carving reports", () => {
  const figures = volumeFiguresOfCriterion(summaryOf([entryOf("1", 200, 100, 200), entryOf("2", 100, 60, 200, 10)]), "2")!;
  expect(figures.volume).toBe(0.3);
  expect(figures.volumeOfReceived).toBe(0.6);
  expect(figures.parts).toEqual({ kept: 0.3, removedByRule: 0.15, removedBySlopeLimit: 0.05, removedByEarlierCriteria: 0.5 });
});

test("the first criterion's volume is of the maximum volume alone", () => {
  const figures = volumeFiguresOfCriterion(summaryOf([entryOf("1", 200, 100, 200), entryOf("2", 100, 60, 200)]), "1")!;
  expect(figures.volume).toBe(0.5);
  expect(figures.parts.removedByEarlierCriteria).toBe(0);
});

test("without a criterion chosen, the last one listed", () => {
  expect(volumeFiguresOfCriterion(summaryOf([entryOf("1", 200, 100, 200), entryOf("2", 100, 60, 200)]))!.volume).toBe(0.3);
});

test("no figures from a summary that lists no criteria, or for a criterion it does not list", () => {
  expect(volumeFiguresOfCriterion(null, "1")).toBeNull();
  expect(volumeFiguresOfCriterion(summaryOf([]), "1")).toBeNull();
  expect(volumeFiguresOfCriterion(summaryOf([entryOf("1", 200, 100, 200)]), "7")).toBeNull();
});

test("no figures for a criterion without a carving, or whose carving does not report the maximum volume", () => {
  const notCarved = { ...entryOf("2", 100, 60, 200), carving: null };
  expect(volumeFiguresOfCriterion(summaryOf([entryOf("1", 200, 100, 200), notCarved]), "2")).toBeNull();
  // A carving of a version that did not report it
  expect(volumeFiguresOfCriterion(summaryOf([entryOf("1", 200, 100, null)]), "1")).toBeNull();
});

test("the figures are those of the criterion's own carving, whatever the summary lists now", () => {
  // Carved as A (1000 to 700) then B (700 to 400). A is switched off since, so B is the only criterion listed
  const figures = volumeFiguresOfCriterion(summaryOf([entryOf("B", 700, 400, 1000)]), "B")!;
  expect(figures.volume).toBe(0.4);
  expect(figures.parts.removedByEarlierCriteria).toBeCloseTo(0.3);
  // B was moved before A, and nothing has been carved again
  const reordered = summaryOf([entryOf("B", 700, 400, 1000), entryOf("A", 1000, 700, 1000)]);
  expect(volumeFiguresOfCriterion(reordered, "A")!.volume).toBe(0.7);
  expect(volumeFiguresOfCriterion(reordered, "B")!.volume).toBe(0.4);
});

test("a criterion keeps the figures of its carving while one before it was carved again and it was not", () => {
  // A now keeps 800, and B still holds the carving that received 700 from A's carving before
  const carvedAgain = summaryOf([entryOf("A", 1000, 800, 1000), entryOf("B", 700, 400, 1000)]);
  expect(volumeFiguresOfCriterion(carvedAgain, "B")!.volume).toBe(0.4);
  expect(volumeFiguresOfCriterion(carvedAgain, "A")!.volume).toBe(0.8);
});
