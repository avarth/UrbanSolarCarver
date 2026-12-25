// @vitest-environment node
import { expect, test } from "vitest";
import { performanceAxisOf, volumeAxisOf } from "./chart_axes";

const point = (volume: number, performance: number) => ({ volume, performance });

test("the tower's Daylight curve: volume 0 to 30 %, performance 70 to 100 %, each named at its ends and its middle", () => {
  const points = [point(0.02, 1), point(0.15, 0.94), point(0.28, 0.789)];
  expect(volumeAxisOf(points)).toEqual({ low: 0, high: 0.3, ticks: [0, 0.15, 0.3] });
  expect(performanceAxisOf(points)).toEqual({ low: 0.7, high: 1, ticks: [0.7, 0.85, 1] });
});

test("a curve near 100 % of performance, or of little volume, keeps a span of 20 points", () => {
  const points = [point(0.01, 1), point(0.04, 0.97)];
  expect(volumeAxisOf(points)).toEqual({ low: 0, high: 0.2, ticks: [0, 0.1, 0.2] });
  expect(performanceAxisOf(points)).toEqual({ low: 0.8, high: 1, ticks: [0.8, 0.9, 1] });
});

test("a curve over the whole range has both axes from 0 to 100 %", () => {
  const points = [point(0, 1), point(0.5, 0.6), point(1, 0.05)];
  expect(volumeAxisOf(points)).toEqual({ low: 0, high: 1, ticks: [0, 0.5, 1] });
  expect(performanceAxisOf(points)).toEqual({ low: 0, high: 1, ticks: [0, 0.5, 1] });
});

test("a value on a multiple of 10 points is the end of its axis", () => {
  const points = [point(0.1, 1), point(0.3, 0.6)];
  expect(volumeAxisOf(points).high).toBe(0.3);
  expect(performanceAxisOf(points).low).toBe(0.6);
});

test("points that share a volume, or a performance, still give an axis with a span", () => {
  expect(volumeAxisOf([point(0.3, 0.9), point(0.3, 0.8)])).toEqual({ low: 0, high: 0.3, ticks: [0, 0.15, 0.3] });
  expect(performanceAxisOf([point(0.1, 1), point(0.5, 1)])).toEqual({ low: 0.8, high: 1, ticks: [0.8, 0.9, 1] });
});

test("a value just past the range by rounding is held in it", () => {
  expect(volumeAxisOf([point(0.5, 1), point(1.0000001, 0.5)]).high).toBe(1);
  expect(performanceAxisOf([point(0.5, -0.0000001), point(1, 0.5)]).low).toBe(0);
});
