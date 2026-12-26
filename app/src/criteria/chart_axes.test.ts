// @vitest-environment node
import { expect, test } from "vitest";
import { PERFORMANCE_AXIS, placeOnAxis, volumeAxisOf } from "./chart_axes";

const point = (volume: number, performance: number) => ({ volume, performance });

test("the performance axis is the whole range, named at its ends and its middle, and holds a value just past an end by rounding", () => {
  expect(PERFORMANCE_AXIS).toEqual({ low: 0, high: 1, ticks: [0, 0.5, 1] });
  expect([-0.0000001, 0.789, 1.0000001].map((share) => placeOnAxis(PERFORMANCE_AXIS, share))).toEqual([0, 0.789, 1]);
});

test("the tower's Daylight curve: volume 0 to 30 %, named at its ends and its middle", () => {
  const points = [point(0.02, 1), point(0.15, 0.94), point(0.28, 0.789)];
  expect(volumeAxisOf(points)).toEqual({ low: 0, high: 0.3, ticks: [0, 0.15, 0.3] });
});

test("a curve of little volume keeps a span of 20 points", () => {
  const points = [point(0.01, 1), point(0.04, 0.97)];
  expect(volumeAxisOf(points)).toEqual({ low: 0, high: 0.2, ticks: [0, 0.1, 0.2] });
});

test("a curve over the whole range has a volume axis from 0 to 100 %", () => {
  const points = [point(0, 1), point(0.5, 0.6), point(1, 0.05)];
  expect(volumeAxisOf(points)).toEqual({ low: 0, high: 1, ticks: [0, 0.5, 1] });
});

test("a value on a multiple of 10 points is the end of its axis", () => {
  const points = [point(0.1, 1), point(0.3, 0.6)];
  expect(volumeAxisOf(points).high).toBe(0.3);
});

test("points that share a volume still give an axis with a span", () => {
  expect(volumeAxisOf([point(0.3, 0.9), point(0.3, 0.8)])).toEqual({ low: 0, high: 0.3, ticks: [0, 0.15, 0.3] });
});

test("a value just past the range by rounding is held in it", () => {
  expect(volumeAxisOf([point(0.5, 1), point(1.0000001, 0.5)]).high).toBe(1);
});
