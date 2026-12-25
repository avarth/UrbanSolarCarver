// @vitest-environment node
import { expect, test } from "vitest";
import { patchArea, valuesByOrientation } from "./orientations";

/** A unit square whose normal has the azimuth *degrees* clockwise from +y, or faces up or down. */
function patch(facing: number | "up" | "down"): number[] {
  if (facing === "up") return [0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0];
  if (facing === "down") return [0, 0, 0, 0, 1, 0, 1, 1, 0, 1, 0, 0];
  const turn = (facing * Math.PI) / 180, along = [-Math.cos(turn), Math.sin(turn)];       // along × up is the normal
  return [0, 0, 0, along[0], along[1], 0, along[0], along[1], 1, 0, 0, 1];
}
const QUADS = Float32Array.from(["up", 0, 45, 90, 180, 315, "down"].flatMap((facing) => patch(facing as number | "up" | "down")));
const upTo = (count: number) => Uint32Array.from({ length: count }, (_, point) => point);

test("each point goes to the way its patch faces, turned by north; flat ones apart, up and down", () => {
  const shown = Float32Array.from([1, 2, 3, 4, 5, 6, 7]), open = shown.map((value) => value * 2);
  const rows = valuesByOrientation(QUADS, shown, open, upTo(7), 0);
  expect(rows.map(({ orientation, statistics }) => [orientation, statistics.mean])).toEqual([["up", 1], ["N", 2], ["NE", 3], ["E", 4], ["S", 5], ["NW", 6], ["down", 7]]);
  expect(rows[0]).toMatchObject({ share: 1 / 7, emptyMean: 2, statistics: { keptShare: 0.5 } });
  expect(valuesByOrientation(QUADS, shown, open, Uint32Array.from([1, 2]), 45).map(({ orientation }) => orientation)).toEqual(["N", "NW"]);
});

test("the area of the patches", () => {
  expect(patchArea(QUADS, upTo(7))).toBeCloseTo(7);
  expect(patchArea(QUADS, Uint32Array.from([2]))).toBeCloseTo(1);
});
