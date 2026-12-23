import { expect, test } from "vitest";
import type { PerformanceCurve } from "../api_client/client";
import { figuresAtCutoff } from "./performance_curve";

const CURVE: PerformanceCurve = {
  chosen_cutoff: 20, includes_slope_limit: true,
  points: [
    { cutoff: 10, carve_amount: 0.5, performance: 0.75, volume: 0.6 },
    { cutoff: 20, carve_amount: 0.3, performance: 0.55, volume: 0.9 },
    { cutoff: 40, carve_amount: 0, performance: 0.5, volume: 1 },
  ],
};

test("reads the figures between two points of the curve", () => {
  expect(figuresAtCutoff(CURVE, 15)).toEqual({ performance: 0.65, volume: 0.75, carveAmount: 0.4 });
  // Nearer to one of the two points, the figures are nearer to its own
  expect(figuresAtCutoff(CURVE, 25)!.volume).toBeCloseTo(0.925);
});

test("gives a point's own figures at its cutoff", () => {
  for (const point of CURVE.points) {
    expect(figuresAtCutoff(CURVE, point.cutoff)).toEqual({ performance: point.performance, volume: point.volume, carveAmount: point.carve_amount });
  }
});

test("takes the end point beyond the curve's ends", () => {
  expect(figuresAtCutoff(CURVE, 0)).toEqual({ performance: 0.75, volume: 0.6, carveAmount: 0.5 });
  expect(figuresAtCutoff(CURVE, 99)).toEqual({ performance: 0.5, volume: 1, carveAmount: 0 });
});

test("gives nothing for a curve of fewer than two points", () => {
  expect(figuresAtCutoff({ ...CURVE, points: CURVE.points.slice(0, 1) }, 10)).toBeNull();
  expect(figuresAtCutoff({ ...CURVE, points: [] }, 10)).toBeNull();
});
