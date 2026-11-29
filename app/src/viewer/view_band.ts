// The band the view features are drawn on: a screen around and under the site (design/preserve-views.md, "After the user's try
// (2026-11-29): the band as a screen of sight lines"). A direction (bearing clockwise from true north, the model's azimuth being the
// bearing plus North; altitude) is drawn where a sight line from the eye in that direction lands: on the wall of a cylinder round the eye,
// at the eye's height plus the radius times tan(altitude), or on the ground inside the wall when it comes down before the wall. The horizon
// is at the eye's height. Pure functions: the layer and the pointer read them.
import { GRID, squareAt, squareRanges, type Square } from "./view_squares";
import type { Point3 } from "./local_origin";
import type { Hemisphere } from "./sky_dome";

export interface ViewBand {
  /** Where the sight lines start; the wall's axis stands under it. */
  eye: Point3;
  radius: number;
  /** The height of the ground, the foot of the wall. */
  groundZ: number;
}

const DEGREES = 180 / Math.PI;
const FULL_TURN = 360;
const GRID_TOP_DEG = GRID.bottomDeg + GRID.rows * GRID.squareDeg;
// A direction a hair under the lowest altitude of the grid is on it (the round trip of a landing at -30 degrees), and a ground altitude a
// hair from a row's edge is on the edge
const ALTITUDE_TOLERANCE_DEG = 1e-9;

/** The band of a scene: round *eye*, on the hemisphere's base, its radius the hemisphere's plus the plan distance from its centre to the eye. */
export function viewBandOf(hemisphere: Hemisphere, eye: Point3): ViewBand {
  const [x, y, z] = hemisphere.centre;
  return { eye, radius: hemisphere.radius + Math.hypot(eye[0] - x, eye[1] - y), groundZ: z };
}

/** The altitude (degrees) below which a sight line lands on the ground inside the wall; null when the eye is not above the ground. */
export function groundAltitudeDeg(band: ViewBand): number | null {
  const above = band.eye[2] - band.groundZ;
  return above > 0 ? -Math.atan(above / band.radius) * DEGREES : null;
}

/** The height of the wall at an altitude (degrees). */
function wallZ(band: ViewBand, altitudeDeg: number): number {
  return band.eye[2] + band.radius * Math.tan(altitudeDeg / DEGREES);
}

/** The point at *distance* from the axis toward a bearing, at height *z*. */
function pointAt(band: ViewBand, bearingDeg: number, northDeg: number, distance: number, z: number): Point3 {
  const azimuth = (bearingDeg + northDeg) / DEGREES;
  return [band.eye[0] + distance * Math.sin(azimuth), band.eye[1] + distance * Math.cos(azimuth), z];
}

/** Where a sight line from the eye toward a bearing and an altitude (degrees) lands: on the wall, or on the ground inside it. */
export function landingOf(band: ViewBand, bearingDeg: number, altitudeDeg: number, northDeg: number): { point: Point3; on: "wall" | "ground" } {
  const ground = groundAltitudeDeg(band);
  if (ground !== null && altitudeDeg < ground) {
    const distance = (band.eye[2] - band.groundZ) / Math.tan(-altitudeDeg / DEGREES);
    return { point: pointAt(band, bearingDeg, northDeg, distance, band.groundZ), on: "ground" };
  }
  return { point: pointAt(band, bearingDeg, northDeg, band.radius, wallZ(band, altitudeDeg)), on: "wall" };
}

/** The direction from the eye to *point*, bearing 0 up to 360; null at the eye or outside the grid's altitudes (-30 up to, not including, 46). */
export function directionOfBandPoint(band: ViewBand, point: Point3, northDeg: number): { bearingDeg: number; altitudeDeg: number } | null {
  const [dx, dy, dz] = [point[0] - band.eye[0], point[1] - band.eye[1], point[2] - band.eye[2]];
  const across = Math.hypot(dx, dy);
  if (across === 0 && dz === 0) return null;
  const altitudeDeg = Math.atan2(dz, across) * DEGREES;
  if (altitudeDeg < GRID.bottomDeg - ALTITUDE_TOLERANCE_DEG || altitudeDeg >= GRID_TOP_DEG) return null;
  const azimuthDeg = Math.atan2(dx, dy) * DEGREES;
  return { bearingDeg: (((azimuthDeg - northDeg) % FULL_TURN) + FULL_TURN) % FULL_TURN, altitudeDeg };
}

/** A unit vector (z up) toward a bearing and an altitude. */
export function directionVector(bearingDeg: number, altitudeDeg: number, northDeg: number): Point3 {
  const azimuth = (bearingDeg + northDeg) / DEGREES, altitude = altitudeDeg / DEGREES;
  return [Math.cos(altitude) * Math.sin(azimuth), Math.cos(altitude) * Math.cos(azimuth), Math.sin(altitude)];
}

/**
 * Where a ray leaves the solid cylinder of the band (its side from the ground up to the top of the wall, at 46 degrees, or the ground
 * inside it), whether it starts outside or inside; null when it has no direction, misses the cylinder, leaves behind its origin, leaves
 * through the top, leaves through the ground of a band without a ground part (the eye not above it: no square is drawn there), or the
 * place it leaves is seen from the eye outside the grid's altitudes.
 */
export function exitOf(band: ViewBand, origin: Point3, direction: Point3): Point3 | null {
  const [dx, dy, dz] = direction;
  if (dx === 0 && dy === 0 && dz === 0) return null;
  const top = wallZ(band, GRID_TOP_DEG);
  // The stretch of the ray inside the side's infinite tube
  let enter = -Infinity, leave = Infinity;
  const a = dx * dx + dy * dy;
  const ox = origin[0] - band.eye[0], oy = origin[1] - band.eye[1];
  const outside = ox * ox + oy * oy - band.radius * band.radius;
  if (a === 0) {
    if (outside > 0) return null;
  } else {
    const b = ox * dx + oy * dy;
    const discriminant = b * b - a * outside;
    if (discriminant < 0) return null;
    enter = (-b - Math.sqrt(discriminant)) / a;
    leave = (-b + Math.sqrt(discriminant)) / a;
  }
  // and inside the slab between the ground and the top
  let throughGround = false, throughTop = false;
  if (dz === 0) {
    if (origin[2] < band.groundZ || origin[2] > top) return null;
  } else {
    const [atGround, atTop] = [(band.groundZ - origin[2]) / dz, (top - origin[2]) / dz];
    enter = Math.max(enter, Math.min(atGround, atTop));
    const slabLeave = Math.max(atGround, atTop);
    if (slabLeave < leave) {
      leave = slabLeave;
      throughGround = dz < 0;
      throughTop = dz > 0;
    }
  }
  if (enter > leave || leave <= 0 || throughTop || (throughGround && groundAltitudeDeg(band) === null)) return null;
  const point: Point3 = [origin[0] + leave * dx, origin[1] + leave * dy, throughGround ? band.groundZ : origin[2] + leave * dz];
  return directionOfBandPoint(band, point, 0) === null ? null : point;
}

/** The square a ray reaches where it leaves the cylinder (the far wall or the ground); null when it reaches none. */
export function squareUnderRay(band: ViewBand, ray: { origin: Point3; direction: Point3 }, northDeg: number): Square | null {
  const exit = exitOf(band, ray.origin, ray.direction);
  const direction = exit && directionOfBandPoint(band, exit, northDeg);
  return direction ? squareAt(direction.bearingDeg, direction.altitudeDeg) : null;
}

/**
 * The outline of *square* where its sight lines land, as quads of corners (low bearing, low altitude), (high, low), (high, high),
 * (low, high): one on the wall or on the ground, or two (the wall's piece, then the ground's) when the ground's altitude falls inside its
 * row, sharing the edge on the wall's foot.
 */
export function squarePieces(band: ViewBand, square: Square, northDeg: number): Point3[][] {
  const { bearing, altitude } = squareRanges(square);
  const land = (bearingDeg: number, altitudeDeg: number) => landingOf(band, bearingDeg, altitudeDeg, northDeg).point;
  const [lowLeft, lowRight, highRight, highLeft] = [land(bearing[0], altitude[0]), land(bearing[1], altitude[0]), land(bearing[1], altitude[1]), land(bearing[0], altitude[1])];
  const ground = groundAltitudeDeg(band);
  // A ground altitude on a row's edge, to rounding, leaves the row whole: no sliver of a piece
  if (ground === null || ground <= altitude[0] + ALTITUDE_TOLERANCE_DEG || ground >= altitude[1] - ALTITUDE_TOLERANCE_DEG) return [[lowLeft, lowRight, highRight, highLeft]];
  const [footLeft, footRight] = [pointAt(band, bearing[0], northDeg, band.radius, band.groundZ), pointAt(band, bearing[1], northDeg, band.radius, band.groundZ)];
  return [[footLeft, footRight, highRight, highLeft], [lowLeft, lowRight, footRight, footLeft]];
}
