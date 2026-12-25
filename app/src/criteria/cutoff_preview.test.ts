// @vitest-environment node
import { expect, test } from "vitest";
import { cutoffStep, keptShareAt, rankScorePoints, roundedToStep } from "./cutoff_preview";

// Five points with the compared scores 1 to 5, in another order; a sixth has no compared score.
const COMPARED = Float32Array.from([3, 1, 5, NaN, 2, 4]);

test("the points are ranked by compared score, highest first, without those that have none", () => {
  expect([...rankScorePoints(COMPARED)]).toEqual([5, 4, 3, 2, 1]);
});

test("a cutoff keeps the points at or below it", () => {
  const ranked = rankScorePoints(COMPARED);
  expect(keptShareAt(ranked, 3)).toBe(3 / 5);
  expect(keptShareAt(ranked, 5)).toBe(1);
  expect(keptShareAt(ranked, 0)).toBe(0);
  expect(keptShareAt(rankScorePoints(new Float32Array(0)), 3)).toBe(1);
});

test("a cutoff is rounded to a hundredth of the highest score or less, a power of ten", () => {
  expect(cutoffStep(12350)).toBe(100);
  expect(cutoffStep(29.25)).toBe(0.1);
  expect(cutoffStep(0)).toBe(1);
  expect(roundedToStep(8348, 100)).toBe(8300);
  expect(roundedToStep(0.30000000000000004, 0.1)).toBe(0.3);
});
