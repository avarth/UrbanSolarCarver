// @vitest-environment node
import { expect, test } from "vitest";
import type { PerformanceSummary } from "../api_client/client";
import { volumeFiguresOf, volumeFiguresOfPerformance } from "./volume_figures";

// The voxels of the maximum volume of the example "Tower beside a park".
const MAXIMUM = 324064;
const rounded = (share: number) => Number(share.toFixed(4));

test("the tower's Daylight: 28.0 % of the maximum volume, 76.6 % of what it received", () => {
  // The third criterion received 118 494 voxels and kept 90 748; its slope limit took every voxel it removed.
  const figures = volumeFiguresOf({ voxels_kept: 90748, slope_limit_extra_voxels_removed: 27746 }, 118494, MAXIMUM)!;
  expect(rounded(figures.volume)).toBe(0.28);
  expect(rounded(figures.volumeOfReceived)).toBe(0.7658);
  const { kept, removedByRule, removedBySlopeLimit, removedByEarlierCriteria } = figures.parts;
  expect([kept, removedByRule, removedBySlopeLimit, removedByEarlierCriteria].map(rounded)).toEqual([0.28, 0, 0.0856, 0.6344]);
  expect(kept + removedByRule + removedBySlopeLimit + removedByEarlierCriteria).toBeCloseTo(1, 12);
});

test("a first criterion has no part of earlier criteria", () => {
  const figures = volumeFiguresOf({ voxels_kept: 226445, slope_limit_extra_voxels_removed: 0 }, MAXIMUM, MAXIMUM)!;
  expect(rounded(figures.volume)).toBe(0.6988);
  expect(figures.volumeOfReceived).toBe(figures.volume);
  const { kept, removedByRule, removedBySlopeLimit, removedByEarlierCriteria } = figures.parts;
  expect([kept, removedByRule, removedBySlopeLimit, removedByEarlierCriteria].map(rounded)).toEqual([0.6988, 0.3012, 0, 0]);
});

test("the rule's part is what the criterion removed other than by its slope limit", () => {
  const figures = volumeFiguresOf({ voxels_kept: 60, slope_limit_extra_voxels_removed: 10 }, 100, 200)!;
  expect(figures.parts).toEqual({ kept: 0.3, removedByRule: 0.15, removedBySlopeLimit: 0.05, removedByEarlierCriteria: 0.5 });
});

test("no figures without the counts", () => {
  const carving = { voxels_kept: 60, slope_limit_extra_voxels_removed: 0 };
  expect(volumeFiguresOf(carving, null, 200)).toBeNull();
  expect(volumeFiguresOf(carving, 100, null)).toBeNull();
  expect(volumeFiguresOf(carving, 100, 0)).toBeNull();
  expect(volumeFiguresOf(carving, 0, 200)).toBeNull();
});

test("counts that do not fit each other give no figures, never a part below 0", () => {
  // More voxels received than the maximum volume holds: the maximum is another carving's (the criteria were reordered since)
  expect(volumeFiguresOf({ voxels_kept: 700, slope_limit_extra_voxels_removed: 0 }, 1000, 700)).toBeNull();
  // More voxels kept, or taken by the slope limit, than were received
  expect(volumeFiguresOf({ voxels_kept: 120, slope_limit_extra_voxels_removed: 0 }, 100, 200)).toBeNull();
  expect(volumeFiguresOf({ voxels_kept: 60, slope_limit_extra_voxels_removed: 50 }, 100, 200)).toBeNull();
});

/** The performance block of a carving with the shares the engine reports for these voxel counts. */
function performanceOf(kept: number, received: number, maximum: number, slopeLimit: number | null | undefined): PerformanceSummary {
  return {
    metric: "sky_component", unit: "%", empty: 30, before: 20, now: 25, performance: 0.789, performance_before: 0.734, points: 100, curve: null,
    volume: kept / maximum, volume_of_received: kept / received, slope_limit_volume: slopeLimit == null ? slopeLimit : slopeLimit / maximum,
  };
}

test("the engine's own shares of a weighted criterion give the same figures as its voxel counts", () => {
  const fromCounts = volumeFiguresOf({ voxels_kept: 90748, slope_limit_extra_voxels_removed: 27746 }, 118494, MAXIMUM)!;
  const fromEngine = volumeFiguresOfPerformance(performanceOf(90748, 118494, MAXIMUM, 27746))!;
  expect(fromEngine.volume).toBeCloseTo(fromCounts.volume, 12);
  expect(fromEngine.volumeOfReceived).toBeCloseTo(fromCounts.volumeOfReceived, 12);
  for (const part of ["kept", "removedByRule", "removedBySlopeLimit", "removedByEarlierCriteria"] as const) {
    expect(fromEngine.parts[part]).toBeCloseTo(fromCounts.parts[part], 12);
  }
});

test("a performance block without the slope limit's part counts it as none", () => {
  for (const notReported of [null, undefined]) {
    const figures = volumeFiguresOfPerformance(performanceOf(60, 100, 200, notReported))!;
    expect(figures.parts.removedBySlopeLimit).toBe(0);
    expect(figures.parts.removedByRule).toBeCloseTo(0.2, 12);
  }
});

test("a performance block of a carving that kept nothing gives no figures, since its shares cannot say what was received", () => {
  expect(volumeFiguresOfPerformance({ ...performanceOf(0, 100, 200, 0), volume_of_received: 0 })).toBeNull();
});
