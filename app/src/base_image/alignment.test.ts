// @vitest-environment node
import { expect, test } from "vitest";
import {
  movedTo, normalisedTurn, northFromImage, pixelToModel, modelToPixel, scaledAbout, shownTurn, startingAlignment,
  turnedToBearing, turnedToLine, twoPointMatch, widthMetres, withShownTurn,
  type Alignment, type PixelPoint,
} from "./alignment";

const size = { width: 200, height: 100 };
const aligned = { centre_x: 1000, centre_y: 2000, metres_per_pixel: 0.5, turn_deg: 30 };

test("pixelToModel and modelToPixel are inverse", () => {
  const point = pixelToModel(aligned, size, [17, 83]);
  expect(modelToPixel(aligned, size, point)).toEqual([expect.closeTo(17, 9), expect.closeTo(83, 9)]);
});
test("the image centre lies on the centre and its top edge toward +Y when turn is 0", () => {
  const plain = { ...aligned, turn_deg: 0 };
  expect(pixelToModel(plain, size, [100, 50])).toEqual([1000, 2000]);
  expect(pixelToModel(plain, size, [100, 0])).toEqual([1000, 2025]);
});
test("twoPointMatch puts both marks exactly on their model points", () => {
  const marks: [PixelPoint, PixelPoint] = [[20, 10], [180, 90]];
  const truth = pixelToModel(aligned, size, marks[0]), truth2 = pixelToModel(aligned, size, marks[1]);
  const fitted = twoPointMatch(size, marks, [truth, truth2]) as Alignment;
  expect(fitted.metres_per_pixel).toBeCloseTo(0.5, 9);
  expect(fitted.turn_deg).toBeCloseTo(30, 9);
  expect(fitted.centre_x).toBeCloseTo(1000, 9);
  expect(fitted.centre_y).toBeCloseTo(2000, 9);
});
test("twoPointMatch refuses coincident points", () => {
  expect(twoPointMatch(size, [[5, 5], [6, 5]], [[0, 0], [10, 0]])).toHaveProperty("refused");
  expect(twoPointMatch(size, [[5, 5], [50, 5]], [[0, 0], [0.001, 0]])).toHaveProperty("refused");
});
test("scaledAbout gives the typed length and keeps the first point", () => {
  const first = pixelToModel(aligned, size, [10, 10]);
  const scaled = scaledAbout(aligned, size, [[10, 10], [110, 10]], 25) as Alignment;
  expect(scaled.metres_per_pixel).toBeCloseTo(0.25, 9);
  expect(pixelToModel(scaled, size, [10, 10])).toEqual([expect.closeTo(first[0], 9), expect.closeTo(first[1], 9)]);
  expect(scaledAbout(aligned, size, [[10, 10], [11, 10]], 25)).toHaveProperty("refused");
  expect(scaledAbout(aligned, size, [[10, 10], [110, 10]], 0)).toHaveProperty("refused");
});
test("turnedToBearing reads the bearing from true north", () => {
  const north = 20;
  const turned = turnedToBearing({ ...aligned, turn_deg: 0 }, size, [[0, 50], [200, 50]], 90, north) as Alignment;
  expect(shownTurn(turned, north)).toBeCloseTo(0, 9);   // a line drawn left to right, said to point east: the top is north
});
test("turnedToLine matches the model line and keeps the first point", () => {
  const pixels: [PixelPoint, PixelPoint] = [[0, 50], [200, 50]];   // line along +X in the model: turn_deg 0
  const first = pixelToModel(aligned, size, pixels[0]);
  const turned = turnedToLine(aligned, size, pixels, [[0, 0], [10, 0]]) as Alignment;
  expect(turned.turn_deg).toBeCloseTo(0, 9);
  expect(turned.metres_per_pixel).toBeCloseTo(0.5, 9);
  expect(pixelToModel(turned, size, pixels[0])).toEqual([expect.closeTo(first[0], 9), expect.closeTo(first[1], 9)]);
  expect(turnedToLine(aligned, size, [[5, 5], [5, 5]], [[0, 0], [10, 0]])).toHaveProperty("refused");
  expect(turnedToLine(aligned, size, pixels, [[0, 0], [0, 0.001]])).toHaveProperty("refused");
});
test("movedTo puts the pixel on the point and changes nothing else", () => {
  const moved = movedTo(aligned, size, [30, 70], [-5, 12]);
  expect(moved.metres_per_pixel).toBe(aligned.metres_per_pixel);
  expect(moved.turn_deg).toBe(aligned.turn_deg);
  expect(pixelToModel(moved, size, [30, 70])).toEqual([expect.closeTo(-5, 9), expect.closeTo(12, 9)]);
});
test("shownTurn is the stored turn less north, in (-180, 180]", () => {
  expect(shownTurn({ ...aligned, turn_deg: 10 }, 350)).toBeCloseTo(20, 9);
  expect(normalisedTurn(540)).toBe(180);
  expect(normalisedTurn(-190)).toBe(170);
  expect(withShownTurn(aligned, 0, 15).turn_deg).toBeCloseTo(15, 9);
});
test("startingAlignment centres on the bounds, 3 times the longest side wide, top to north", () => {
  const start = startingAlignment(size, [[0, 0], [40, 10]], 25);
  expect([start.centre_x, start.centre_y]).toEqual([20, 5]);
  expect(widthMetres(start, size)).toBeCloseTo(120, 9);
  expect(shownTurn(start, 25)).toBeCloseTo(0, 9);
});
test("startingAlignment without bounds", () => {
  const start = startingAlignment(size, null, 0);
  expect([start.centre_x, start.centre_y]).toEqual([0, 0]);
  expect(widthMetres(start, size)).toBeCloseTo(300, 9);
});
test("northFromImage gives the north setting that shows turn 0", () => {
  const north = northFromImage({ ...aligned, turn_deg: -12 });
  expect(north).toBeCloseTo(348, 9);
  expect(shownTurn({ ...aligned, turn_deg: -12 }, north)).toBeCloseTo(0, 9);
});
