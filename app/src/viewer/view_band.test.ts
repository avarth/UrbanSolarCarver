// @vitest-environment node
import { expect, test } from "vitest";
import type { Point3 } from "./local_origin";
import { GRID, squareAt, squareRanges } from "./view_squares";
import { directionOfBandPoint, directionVector, exitOf, landingOf, squareQuad, squareUnderRay, viewBandOf, viewBandOnRing, type ViewBand } from "./view_band";

const band: ViewBand = { eye: [0, 0, 50], radius: 100, groundZ: 0, bottomDeg: -30 };
const expectPoint = (actual: Point3 | null, expected: Point3, digits = 3) => {
  expect(actual).not.toBeNull();
  actual!.forEach((value, index) => expect(value).toBeCloseTo(expected[index], digits));
};
const towards = (from: Point3, to: Point3): Point3 => [to[0] - from[0], to[1] - from[1], to[2] - from[2]];

test("a direction is drawn where its sight line from the eye meets the wall, below the ground level too", () => {
  expectPoint(landingOf(band, 0, 0, 0), [0, 100, 50]);                     // the horizon is at the eye's height
  expectPoint(landingOf(band, 0, -30, 0), [0, 100, -7.735]);               // the wall's bottom, under the ground
  expectPoint(landingOf(band, 90, 45, 0), [100, 0, 150]);
  expectPoint(landingOf(band, 0, 0, 90), [100, 0, 50]);                    // North at 90 turns the model's azimuth by 90
});

test("the direction of a point of the wall is what landingOf was given, and null outside the grid's altitudes", () => {
  for (const [bearing, altitude, north] of [[0, 0, 0], [123, 10, 0], [359.9, 5, 0], [10, -20, 90], [200, -29, 0], [45, -30, 90]] as const) {
    const found = directionOfBandPoint(band, landingOf(band, bearing, altitude, north), north)!;
    expect(found.bearingDeg).toBeCloseTo(bearing, 6);
    expect(found.altitudeDeg).toBeCloseTo(altitude, 6);
  }
  expect(directionOfBandPoint(band, [0, 100, 50 + 100 * Math.tan((47 * Math.PI) / 180)], 0)).toBeNull();      // above 46 degrees
  expect(directionOfBandPoint(band, [0, 100, 50 - 100 * Math.tan((31 * Math.PI) / 180)], 0)).toBeNull();      // below -30 degrees
});

test("the middle of every square lands at a place whose direction gives the square back, with a high eye and a low one", () => {
  for (const eyeBand of [band, { ...band, eye: [0, 0, 1.5] as Point3 }]) {
    for (let row = 0; row < GRID.rows; row++) {
      for (const column of [0, 77, 179]) {
        const { bearing, altitude } = squareRanges([column, row]);
        const found = directionOfBandPoint(eyeBand, landingOf(eyeBand, (bearing[0] + bearing[1]) / 2, (altitude[0] + altitude[1]) / 2, 17), 17)!;
        expect(squareAt(found.bearingDeg, found.altitudeDeg)).toEqual([column, row]);
      }
    }
  }
});

test("a ray acts where it leaves the cylinder through the far wall; a ray at the ground inside goes on to the wall behind it", () => {
  expectPoint(exitOf(band, [0, -300, 50], [0, 1, 0]), [0, 100, 50]);
  const fromAbove: Point3 = [0, -300, 200];
  const belowGround = exitOf(band, fromAbove, towards(fromAbove, [0, 90, 0]));
  expectPoint(belowGround, [0, 100, -5.128]);
  expect(directionOfBandPoint(band, belowGround!, 0)!.altitudeDeg).toBeCloseTo(-28.87, 2);
  expect(squareUnderRay(band, { origin: fromAbove, direction: towards(fromAbove, [0, 90, 0]) }, 0)).toEqual([0, 0]);
  expect(exitOf(band, fromAbove, towards(fromAbove, [0, 60, 0]))).toBeNull();          // leaves below the wall's bottom
  expect(exitOf(band, [0, 0, 50], [0, 0.1, 1])).toBeNull();                             // above the top
  expect(exitOf(band, [150, -300, 50], [0, 1, 0])).toBeNull();                          // beside the cylinder
  expect(exitOf(band, [0, -300, 50], [0, -1, 0])).toBeNull();                           // the cylinder is behind it
  expect(exitOf(band, [10, 0, 300], [0, 0, -1])).toBeNull();                            // along the axis: never meets the wall
  expect(exitOf(band, [0, 0, 50], [0, 0, 0])).toBeNull();                               // no direction
  const fromBelow: Point3 = [0, -50, -100];                                              // under the ground, looking up
  expectPoint(exitOf(band, fromBelow, towards(fromBelow, [0, 50, 40])), [0, 100, 110]);
});

test("the square under a ray is the square of the place where it leaves the cylinder", () => {
  expect(squareUnderRay(band, { origin: [0, -300, 50], direction: [0, 1, 0] }, 0)).toEqual([0, 15]);
  expect(squareUnderRay(band, { origin: [0, 0, 50], direction: [1, 0, 0] }, 90)).toEqual([0, 15]);       // toward model +X with North at 90: bearing 0
  expect(squareUnderRay(band, { origin: [150, -300, 50], direction: [0, 1, 0] }, 0)).toBeNull();
});

test("a square is one quad on the wall, above the horizon and in the lowest row alike", () => {
  for (const square of [[10, 20], [10, 0]] as const) {
    const corners = squareQuad(band, square, 0);
    expect(corners).toHaveLength(4);
    for (const corner of corners) expect(Math.hypot(corner[0], corner[1])).toBeCloseTo(100, 6);
  }
  const lowest = squareQuad(band, [0, 0], 0);
  expect(lowest[0][2]).toBeCloseTo(50 - 100 * Math.tan((30 * Math.PI) / 180), 6);
  expect(lowest[2][2]).toBeCloseTo(50 - 100 * Math.tan((28 * Math.PI) / 180), 6);
});

test("a unit vector toward a bearing and an altitude", () => {
  expectPoint(directionVector(0, 0, 0), [0, 1, 0], 9);
  expectPoint(directionVector(90, 0, 0), [1, 0, 0], 9);
  expectPoint(directionVector(0, 90, 0), [0, 0, 1], 9);
  expectPoint(directionVector(0, 0, 90), [1, 0, 0], 9);
});

test("the band of a scene stands on the hemisphere's rim: the eye above its centre, its radius the hemisphere's, the ground at its base", () => {
  const sphere = { centre: [10, 20, 0] as Point3, radius: 100 };
  const band = viewBandOf(sphere, 12);
  expect(band).toEqual({ eye: [10, 20, 12], radius: 100, groundZ: 0, bottomDeg: -30 });
  expectPoint(landingOf(band, 0, 0, 0), [10, 120, 12], 9);
});

test("a band that starts at the horizon gives no direction, no exit and no square below it, and the same as before above it", () => {
  const level = viewBandOf({ centre: [0, 0, 0], radius: 100 }, 50, 0);
  expect(level.bottomDeg).toBe(0);
  const below = landingOf(level, 30, -1, 0), above = landingOf(level, 30, 1, 0);
  expect(directionOfBandPoint(level, below, 0)).toBeNull();
  expect(directionOfBandPoint(level, above, 0)!.altitudeDeg).toBeCloseTo(1, 9);
  expect(exitOf(level, level.eye, towards(level.eye, below))).toBeNull();
  expect(squareUnderRay(level, { origin: level.eye, direction: towards(level.eye, below) }, 0)).toBeNull();
  expect(squareUnderRay(level, { origin: level.eye, direction: towards(level.eye, above) }, 0)).toEqual(squareAt(30, 1));
  expect(squareUnderRay(band, { origin: band.eye, direction: towards(band.eye, landingOf(band, 30, -1, 0)) }, 0)).toEqual(squareAt(30, -1));
});

test("the band on the ring has the horizon on the ring, or the lowest square when one is below the horizon", () => {
  const hemisphere = { centre: [0, 0, 12] as Point3, radius: 100 };
  expect(viewBandOnRing(hemisphere, [[10, 15], [10, 17]]).eye[2]).toBeCloseTo(12, 9);         // rows 15 and 17 start at 0 and 4 degrees
  expect(landingOf(viewBandOnRing(hemisphere, [[10, 15], [10, 13]]), 20, -4, 0)[2]).toBeCloseTo(12, 9);
});
