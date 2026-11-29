import { expect, test } from "vitest";
import type { Point3 } from "./local_origin";
import { GRID, squareAt, squareRanges } from "./view_squares";
import { directionOfBandPoint, directionVector, exitOf, groundAltitudeDeg, landingOf, squarePieces, squareUnderRay, viewBandOf, type ViewBand } from "./view_band";

const band: ViewBand = { eye: [0, 0, 50], radius: 100, groundZ: 0 };
const level: ViewBand = { eye: [0, 0, 0], radius: 100, groundZ: 0 };
const expectPoint = (actual: Point3 | null, expected: Point3, digits = 3) => {
  expect(actual).not.toBeNull();
  actual!.forEach((value, index) => expect(value).toBeCloseTo(expected[index], digits));
};
const towards = (from: Point3, to: Point3): Point3 => [to[0] - from[0], to[1] - from[1], to[2] - from[2]];

test("a sight line lands on the ground inside the wall below the altitude of the wall's foot; none when the eye is not above the ground", () => {
  expect(groundAltitudeDeg(band)).toBeCloseTo(-26.565, 3);
  expect(groundAltitudeDeg(level)).toBeNull();
});

test("a direction is drawn where its sight line from the eye lands: on the wall, or on the ground when it comes down before the wall", () => {
  const wall = (point: Point3) => ({ point, on: "wall" });
  const close = (found: { point: Point3; on: string }, expected: { point: Point3; on: string }) => {
    expect(found.on).toBe(expected.on);
    expectPoint(found.point, expected.point);
  };
  close(landingOf(band, 0, 0, 0), wall([0, 100, 50]));                     // the horizon is at the eye's height
  close(landingOf(band, 90, 45, 0), wall([100, 0, 150]));
  close(landingOf(band, 0, -10, 0), wall([0, 100, 32.367]));
  close(landingOf(band, 0, -30, 0), { point: [0, 86.603, 0], on: "ground" });
  close(landingOf(band, 0, 0, 90), wall([100, 0, 50]));                    // North at 90 turns the model's azimuth by 90
  close(landingOf(level, 0, -10, 0), wall([0, 100, -17.633]));             // no ground part: the wall carries every row
});

test("the direction of a point of the band is what landingOf was given, and null outside the grid's altitudes", () => {
  for (const [bearing, altitude, north] of [[0, 0, 0], [123, 10, 0], [359.9, 5, 0], [10, -20, 90], [200, -29, 0], [359.9, -28, 0], [45, -27.5, 90]] as const) {
    const { point } = landingOf(band, bearing, altitude, north);
    const found = directionOfBandPoint(band, point, north)!;
    expect(found.bearingDeg).toBeCloseTo(bearing, 6);
    expect(found.altitudeDeg).toBeCloseTo(altitude, 6);
  }
  expect(landingOf(band, 200, -29, 0).on).toBe("ground");
  expect(directionOfBandPoint(band, [0, 100, 50 + 100 * Math.tan((47 * Math.PI) / 180)], 0)).toBeNull();      // above 46 degrees
  expect(directionOfBandPoint(band, [0, 60, 0], 0)).toBeNull();                                               // on the ground, steeper than -30 degrees
});

test("a ray acts where it leaves the cylinder: the far wall or the ground; null when it misses, leaves through the top or below the grid", () => {
  expectPoint(exitOf(band, [0, -300, 50], [0, 1, 0]), [0, 100, 50]);
  const fromAbove: Point3 = [0, -300, 200];
  const ground = exitOf(band, fromAbove, towards(fromAbove, [0, 90, 0]));
  expectPoint(ground, [0, 90, 0]);
  expect(directionOfBandPoint(band, ground!, 0)!.altitudeDeg).toBeCloseTo(-29.05, 2);
  expect(exitOf(band, fromAbove, towards(fromAbove, [0, 60, 0]))).toBeNull();          // steeper than -30 degrees from the eye
  expect(exitOf(band, [150, -300, 50], [0, 1, 0])).toBeNull();                          // passes beside the cylinder
  expect(exitOf(band, [0, 0, 50], [0, 0.1, 1])).toBeNull();                             // from inside, up and out through the top
  expect(exitOf(band, [0, -300, 50], [0, -1, 0])).toBeNull();                           // the cylinder is behind it
  const fromBelow: Point3 = [0, -50, -100];                                              // under the ground, looking up through it
  expectPoint(exitOf(band, fromBelow, towards(fromBelow, [0, 50, 40])), [0, 100, 110]);
  const fromOverTop: Point3 = [0, -300, 400];                                            // above the top, looking down through it at the far wall
  expectPoint(exitOf(band, fromOverTop, towards(fromOverTop, [0, 100, 100])), [0, 100, 100]);
  expectPoint(exitOf(band, [95, 0, 300], [0, 0, -1]), [95, 0, 0]);                      // along the axis, down through the top to the ground
  expect(exitOf(band, [150, 0, 300], [0, 0, -1])).toBeNull();                            // along the axis outside the wall
  expect(exitOf(band, [95, 0, 10], [0, 0, 1])).toBeNull();                               // along the axis, up and out through the top
  expect(exitOf(band, [0, 0, 50], [0, 0, 0])).toBeNull();                                // no direction
});

test("with the eye on the ground there is no ground part: a ray that would leave through the ground gives null, one to the wall a square", () => {
  const fromAbove: Point3 = [0, -300, 100];
  expect(exitOf(level, fromAbove, towards(fromAbove, [0, 10, 0]))).toBeNull();
  expect(squareUnderRay(level, { origin: fromAbove, direction: towards(fromAbove, [0, 10, 0]) }, 0)).toBeNull();
  expectPoint(exitOf(level, fromAbove, towards(fromAbove, [0, 100, 20])), [0, 100, 20]);
});

test("the square under a ray is the square of the place where it leaves the cylinder", () => {
  expect(squareUnderRay(band, { origin: [0, -300, 50], direction: [0, 1, 0] }, 0)).toEqual([0, 15]);
  const fromAbove: Point3 = [0, -300, 200];
  expect(squareUnderRay(band, { origin: fromAbove, direction: towards(fromAbove, [0, 90, 0]) }, 0)).toEqual([0, 0]);
  expect(squareUnderRay(band, { origin: [0, 0, 50], direction: [1, 0, 0] }, 90)).toEqual([0, 15]);       // toward model +X with North at 90: bearing 0
  expect(squareUnderRay(band, { origin: [150, -300, 50], direction: [0, 1, 0] }, 0)).toBeNull();
});

test("a square is one quad on the wall, one on the ground, or two sharing an edge on the wall's foot when the ground's altitude is inside its row", () => {
  const onWall = squarePieces(band, [10, 20], 0);
  expect(onWall).toHaveLength(1);
  for (const corner of onWall[0]) expect(Math.hypot(corner[0], corner[1])).toBeCloseTo(100, 6);
  const across = squarePieces(band, [10, 1], 0);                       // -28 to -26 holds -26.565
  expect(across).toHaveLength(2);
  const [wallPiece, groundPiece] = across;
  for (const corner of wallPiece) expect(Math.hypot(corner[0], corner[1])).toBeCloseTo(100, 6);
  for (const corner of groundPiece) expect(corner[2]).toBe(0);
  const atFoot = (piece: Point3[]) => piece.filter((corner) => Math.abs(corner[2]) < 1e-9 && Math.abs(Math.hypot(corner[0], corner[1]) - 100) < 1e-9);
  expect(atFoot(wallPiece)).toHaveLength(2);
  expect(new Set(atFoot(groundPiece))).toEqual(new Set(atFoot(wallPiece)));          // the same two corners
  const onGround = squarePieces(band, [10, 0], 0);                     // -30 to -28
  expect(onGround).toHaveLength(1);
  for (const corner of onGround[0]) expect(corner[2]).toBe(0);
  expect(squarePieces(level, [10, 0], 0)).toHaveLength(1);             // no ground part: on the wall, below the ground
});

test("a ground altitude on a row's edge leaves both rows whole: the row above on the wall, the row below on the ground", () => {
  const onEdge: ViewBand = { eye: [0, 0, 100 * Math.tan((26 * Math.PI) / 180)], radius: 100, groundZ: 0 };          // the wall's foot at -26 degrees
  expect(groundAltitudeDeg(onEdge)).toBeCloseTo(-26, 9);
  const above = squarePieces(onEdge, [10, 2], 0), below = squarePieces(onEdge, [10, 1], 0);      // -26 to -24 and -28 to -26
  expect([above.length, below.length]).toEqual([1, 1]);
  for (const corner of above[0]) expect(Math.hypot(corner[0], corner[1])).toBeCloseTo(100, 6);
  for (const corner of below[0]) expect(corner[2]).toBeCloseTo(0, 6);
});

test("the middle of every square lands at a place whose direction gives the square back, with a high eye and a low one", () => {
  const low: ViewBand = { eye: [0, 0, 1.5], radius: 100, groundZ: 0 };                 // the foot of the wall at -0.9 degrees: every row below on the ground
  for (const eyeBand of [band, low]) {
    for (let row = 0; row < GRID.rows; row++) {
      for (const column of [0, 77, 179]) {
        const { bearing, altitude } = squareRanges([column, row]);
        const { point } = landingOf(eyeBand, (bearing[0] + bearing[1]) / 2, (altitude[0] + altitude[1]) / 2, 17);
        const found = directionOfBandPoint(eyeBand, point, 17)!;
        expect(squareAt(found.bearingDeg, found.altitudeDeg)).toEqual([column, row]);
      }
    }
  }
  expect(landingOf(low, 0, -1, 0).on).toBe("ground");
  expect(squarePieces(low, [0, 14], 0)).toHaveLength(2);                                // -2 to 0 holds -0.86
});

test("a unit vector toward a bearing and an altitude", () => {
  expectPoint(directionVector(0, 0, 0), [0, 1, 0], 9);
  expectPoint(directionVector(90, 0, 0), [1, 0, 0], 9);
  expectPoint(directionVector(0, 90, 0), [0, 0, 1], 9);
  expectPoint(directionVector(0, 0, 90), [1, 0, 0], 9);
});

test("the band of a scene is round the eye, on the hemisphere's base, its radius the hemisphere's plus the eye's distance from its centre in plan", () => {
  const sphere = { centre: [10, 20, 3] as Point3, radius: 50 };
  expect(viewBandOf(sphere, [10, 20, 15])).toEqual({ eye: [10, 20, 15], radius: 50, groundZ: 3 });
  expect(viewBandOf(sphere, [22, 36, 40])).toEqual({ eye: [22, 36, 40], radius: 70, groundZ: 3 });
});
