// @vitest-environment node
import { expect, test } from "vitest";
import type { PerformanceSummary } from "../api_client/client";
import { figuresAtPerformance, performanceAtVolume, pointsByVolume, shareShortOfText, volumeAtPerformance } from "./performance_curve";

/** A carving at 60 % of the performance and 85 % of the volume, between two of the analysis's candidates. */
const CARVING: PerformanceSummary = {
  metric: "sky_component", unit: "%", empty: 33.97, before: 18.42, now: 24.05,
  performance: 0.6, performance_before: 0.4, volume: 0.85, volume_of_received: 0.85, points: 40, asked: 0.6, outcome: "reached",
  curve: {
    chosen_cutoff: 15, includes_slope_limit: true,
    points: [
      { cutoff: 10, performance: 0.75, volume: 0.6 },
      { cutoff: 20, performance: 0.55, volume: 0.9 },
      { cutoff: 40, performance: 0.5, volume: 1 },
    ],
  },
};
const POINTS = pointsByVolume(CARVING);

test("the carving's own point is among the points, in the order of the volume", () => {
  expect(POINTS).toEqual([
    { performance: 0.75, volume: 0.6 }, { performance: 0.6, volume: 0.85 }, { performance: 0.55, volume: 0.9 }, { performance: 0.5, volume: 1 },
  ]);
  // A carving at a candidate's cutoff is that candidate, not a second point
  expect(pointsByVolume({ ...CARVING, performance: 0.5, volume: 1 })).toHaveLength(3);
  // Without a curve there is the carving alone
  expect(pointsByVolume({ ...CARVING, curve: null })).toEqual([{ performance: 0.6, volume: 0.85 }]);
});

test("the volume at a performance asked lies on the line between two points", () => {
  expect(volumeAtPerformance(POINTS, 0.675)).toBeCloseTo(0.725);
  expect(volumeAtPerformance(POINTS, 0.71)).toBeCloseTo(0.6 + 0.25 * (0.04 / 0.15));       // nearer to the point it is nearer to
  for (const point of POINTS) expect(volumeAtPerformance(POINTS, point.performance)).toBe(point.volume);
});

test("a performance at or below the least carving's gives the least carving's volume", () => {
  expect(volumeAtPerformance(POINTS, 0.5)).toBe(1);
  expect(volumeAtPerformance(POINTS, 0.2)).toBe(1);
  expect(figuresAtPerformance(POINTS, 0.2)).toEqual({ performance: 0.5, volume: 1 });
});

test("a performance above the most a cut gives gives that cut's volume", () => {
  expect(volumeAtPerformance(POINTS, 0.9)).toBe(0.6);
  expect(figuresAtPerformance(POINTS, 0.9)).toEqual({ performance: 0.75, volume: 0.6 });
});

test("of cuts that give the same performance, the one that leaves the most volume is read, as the engine takes it", () => {
  const flat = [{ performance: 0.8, volume: 0.2 }, { performance: 0.8, volume: 0.4 }, { performance: 0.5, volume: 1 }];
  expect(volumeAtPerformance(flat, 0.8)).toBe(0.4);
  expect(volumeAtPerformance(flat, 0.95)).toBe(0.4);
});

test("the performance at a volume lies on the line between two points, and is an end point's beyond the ends", () => {
  expect(performanceAtVolume(POINTS, 0.725)).toBeCloseTo(0.675);
  expect(performanceAtVolume(POINTS, 0.9)).toBe(0.55);
  expect(performanceAtVolume(POINTS, 0.1)).toBe(0.75);
  expect(performanceAtVolume(POINTS, 1.2)).toBe(0.5);
});

test("a share the curve stays short of is written with as many decimals as it takes to read below the share asked", () => {
  expect(shareShortOfText(0.9997, 1)).toBe("99.97\u00a0%");
  expect(shareShortOfText(0.85, 0.9)).toBe("85.0\u00a0%");
});
