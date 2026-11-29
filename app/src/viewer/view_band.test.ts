import { expect, test } from "vitest";
import type { Point3 } from "./local_origin";
import { squareAt } from "./view_squares";
import { bandHeightOf, directionOfBandPoint, directionVector, farCrossing, pointOnBand, squareUnderRay, viewBandOf, type ViewBand } from "./view_band";

const band: ViewBand = { centre: [0, 0, 0], radius: 100 };
const radians = (degrees: number) => (degrees * Math.PI) / 180;
const expectPoint = (actual: Point3 | null, expected: Point3) => {
  expect(actual).not.toBeNull();
  actual!.forEach((value, index) => expect(value).toBeCloseTo(expected[index], 9));
};

test("a point on the band: bearing is true round the model, altitude is height", () => {
  expectPoint(pointOnBand(band, 0, -30, 0), [0, 100, 0]);
  expectPoint(pointOnBand(band, 90, 0, 0), [100, 0, 100 * radians(30)]);
  expectPoint(pointOnBand(band, 0, -30, 90), [100, 0, 0]);       // North at 90 turns the model's azimuth by 90
});

test("the wall rises linearly with the altitude and its top is at 76 degrees of the radius", () => {
  expect(bandHeightOf(-30)).toBe(0);
  expect(100 * bandHeightOf(46)).toBeCloseTo(100 * radians(76));
  expect(pointOnBand(band, 10, 46, 0)[2]).toBeCloseTo(100 * radians(76));
  expect(bandHeightOf(-28) - bandHeightOf(-30)).toBeCloseTo(radians(2));          // a square is as tall as it is wide
});

test("the direction of a point on the wall is what pointOnBand was given, and null above or below the wall", () => {
  for (const [bearing, altitude, north] of [[0, -30, 0], [123, 10, 0], [359, 45, 17], [10, 0, 350]] as const) {
    const found = directionOfBandPoint(band, pointOnBand(band, bearing, altitude, north), north)!;
    expect(found.bearingDeg).toBeCloseTo(bearing, 6);
    expect(found.altitudeDeg).toBeCloseTo(altitude, 6);
  }
  expect(directionOfBandPoint(band, [0, 100, 100 * radians(76) + 1], 0)).toBeNull();
  expect(directionOfBandPoint(band, [0, 100, -1], 0)).toBeNull();
});

test("a unit vector toward a bearing and an altitude", () => {
  expectPoint(directionVector(0, 0, 0), [0, 1, 0]);
  expectPoint(directionVector(90, 0, 0), [1, 0, 0]);
  expectPoint(directionVector(0, 90, 0), [0, 0, 1]);
  expectPoint(directionVector(0, 0, 90), [1, 0, 0]);
});

test("a ray leaves the cylinder on the far side, whether it starts outside or inside; one that misses or leaves off the wall gives null", () => {
  expectPoint(farCrossing(band, [0, -300, 50], [0, 1, 0]), [0, 100, 50]);
  expectPoint(farCrossing(band, [0, 0, 50], [1, 0, 0]), [100, 0, 50]);
  expect(farCrossing(band, [150, -300, 50], [0, 1, 0])).toBeNull();               // passes beside the cylinder
  expect(farCrossing(band, [0, -300, 50], [0, -1, 0])).toBeNull();                // leaves behind its origin
  expect(farCrossing(band, [0, -300, 50], [0, 1, 1])).toBeNull();                 // climbs out above the top
  expect(farCrossing(band, [0, 0, 5], [0, 0, 1])).toBeNull();                     // up the axis
});

test("the square under a ray is the square of the far crossing, whatever stands in front of the wall", () => {
  // From the middle, looking at bearing 201 and altitude -3 (not the true sight line: the chart's height is linear in altitude)
  const target = pointOnBand(band, 201, -3, 0);
  expect(squareUnderRay(band, 0, { origin: [0, 0, 0], direction: target })).toEqual([100, 13]);
  expect(squareUnderRay(band, 0, { origin: [0, 0, 0], direction: [0, 0, -1] })).toBeNull();
});

test("the band of a scene stands on the hemisphere's base with its radius made larger by the eye's distance from the hemisphere's centre", () => {
  const sphere = { centre: [10, 20, 3] as Point3, radius: 50 };
  expect(viewBandOf(sphere, [10, 20])).toEqual({ centre: [10, 20, 3], radius: 50 });
  expect(viewBandOf(sphere, [22, 36])).toEqual({ centre: [22, 36, 3], radius: 70 });
});

test("a bearing a hair under a full turn stays under 360, and the exact top and bottom edges of the wall are on it", () => {
  const nearNorth = directionOfBandPoint(band, pointOnBand(band, 359.9, 0, 0), 0)!;
  expect(nearNorth.bearingDeg).toBeCloseTo(359.9, 6);
  const top = directionOfBandPoint(band, [0, 100, 100 * radians(76)], 0)!;
  expect(top.altitudeDeg).toBeCloseTo(46, 9);
  expect(squareAt(top.bearingDeg, 46)).toBeNull();               // 46 degrees is above the grid
  const bottom = directionOfBandPoint(band, [0, 100, 0], 0)!;
  expect(bottom.altitudeDeg).toBeCloseTo(-30, 9);
  expect(squareAt(bottom.bearingDeg, bottom.altitudeDeg)![1]).toBe(0);
});

test("a ray that leaves below the foot of the wall gives null", () => {
  expect(farCrossing(band, [0, -300, 5], [0, 1, -0.1])).toBeNull();
});

test("with North at 90 the square toward model +X is bearing 0, column 0", () => {
  expect(squareUnderRay(band, 90, { origin: [0, 0, 0], direction: [1, 0, radians(31)] })).toEqual([0, 15]);
  expect(squareUnderRay(band, 90, { origin: [0, 0, 0], direction: [0, 1, radians(31)] })).toEqual([135, 15]);       // model +Y is bearing 270
});
