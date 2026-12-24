import { expect, test } from "vitest";
import type { CriterionCarvingSummary, RunSummary } from "../api_client/client";
import { volumeFiguresOfCriterion } from "./results_of_criterion";

type Carving = NonNullable<RunSummary["carving"]>;

function carvingOf(voxelsOccupied: number, voxelsKept: number, slopeLimitVoxels = 0): Carving {
  return {
    threshold_value: 0, voxels_occupied: voxelsOccupied, voxels_kept: voxelsKept, voxels_removed: voxelsOccupied - voxelsKept,
    retention_pct: (100 * voxelsKept) / voxelsOccupied, carve_above_extra_voxels_removed: 0, slope_limit_extra_voxels_removed: slopeLimitVoxels,
    performance_measure_missing: false,
  };
}

function entryOf(id: string, voxelsAtStart: number | null, voxelsKept: number, slopeLimitVoxels = 0): CriterionCarvingSummary {
  return {
    id, name: `Criterion ${id}`, colour: "#7F77DD", mode: "time-based", carving: carvingOf(voxelsAtStart ?? 100, voxelsKept, slopeLimitVoxels),
    voxels_at_start: voxelsAtStart, volume_kept_m3: null,
  };
}

function summaryOf(criteria: CriterionCarvingSummary[]): RunSummary {
  return { carving: criteria[criteria.length - 1]?.carving ?? carvingOf(100, 50), envelope: null, massing: null, criteria, chain: null };
}

test("a later criterion's volume is read against the maximum volume, the first criterion's voxels at start", () => {
  const figures = volumeFiguresOfCriterion(summaryOf([entryOf("1", 200, 100), entryOf("2", 100, 60, 10)]), "2")!;
  expect(figures.volume).toBe(0.3);
  expect(figures.volumeOfReceived).toBe(0.6);
  expect(figures.parts).toEqual({ kept: 0.3, removedByRule: 0.15, removedBySlopeLimit: 0.05, removedByEarlierCriteria: 0.5 });
});

test("the first criterion's volume is of the maximum volume alone", () => {
  const figures = volumeFiguresOfCriterion(summaryOf([entryOf("1", 200, 100), entryOf("2", 100, 60)]), "1")!;
  expect(figures.volume).toBe(0.5);
  expect(figures.parts.removedByEarlierCriteria).toBe(0);
});

test("without a criterion chosen, the last one listed", () => {
  expect(volumeFiguresOfCriterion(summaryOf([entryOf("1", 200, 100), entryOf("2", 100, 60)]))!.volume).toBe(0.3);
});

test("no figures from a summary that lists no criteria, or for a criterion it does not list", () => {
  expect(volumeFiguresOfCriterion(null, "1")).toBeNull();
  expect(volumeFiguresOfCriterion(summaryOf([]), "1")).toBeNull();
  expect(volumeFiguresOfCriterion(summaryOf([entryOf("1", 200, 100)]), "7")).toBeNull();
});

test("no figures while a criterion, or the first one, has no voxels at start or no carving", () => {
  expect(volumeFiguresOfCriterion(summaryOf([entryOf("1", null, 100), entryOf("2", 100, 60)]), "2")).toBeNull();
  expect(volumeFiguresOfCriterion(summaryOf([entryOf("1", 200, 100), entryOf("2", null, 60)]), "2")).toBeNull();
  const notCarved = { ...entryOf("2", 100, 60), carving: null };
  expect(volumeFiguresOfCriterion(summaryOf([entryOf("1", 200, 100), notCarved]), "2")).toBeNull();
});
