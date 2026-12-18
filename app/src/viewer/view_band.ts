// The band the view features are drawn on: the wall of a cylinder round the eye, standing on the rim of the scene hemisphere (the compass
// ring, which the sun path and the sky dome stand on too), a screen of sight lines (design/preserve-views.md,
// "After the user's try (2026-11-29): the band as a screen of sight lines" and what the author asked after his second look). A direction
// (bearing clockwise from true north, the model's azimuth being the bearing plus North; altitude) is drawn where a sight line from the eye
// in that direction meets the wall: at the eye's height plus the radius times tan(altitude). The horizon is at the eye's height; the wall
// runs from -30 degrees up to 46, so its lower rows may be below the ground, and are drawn there. The painting of the features can start
// the wall at the horizon instead (its toggle "Include below the horizon" off). No floor: features are distant things.
// Pure functions: the layer and the pointer read them.
import { GRID, squareAt, squareRanges, type Square } from "./view_squares";
import type { Point3 } from "./local_origin";
import type { Hemisphere } from "./sky_dome";

export interface ViewBand {
  /** Where the sight lines start; the wall's axis stands under it. */
  eye: Point3;
  radius: number;
  /** The height of the ground: the camera frames the wall from there (or from the wall's bottom when that is higher). */
  groundZ: number;
  /** The lowest altitude of the wall, degrees: the grid's bottom (-30), or 0 when the wall starts at the horizon. */
  bottomDeg: number;
}

const DEGREES = 180 / Math.PI;
const FULL_TURN = 360;
const GRID_TOP_DEG = GRID.bottomDeg + GRID.rows * GRID.squareDeg;
// A direction a hair under the lowest altitude of the grid is on it (the round trip of a point of the wall at -30 degrees)
const ALTITUDE_TOLERANCE_DEG = 1e-9;

/**
 * The band of a scene: its axis at the hemisphere's centre, the eye *eyeZ* high on it (skyline.ts, eyeOf), its radius the hemisphere's
 * and the ground at its base, so the wall's foot is the compass ring. The wall reaches down to *bottomDeg* (the grid's bottom, or 0 to start
 * it at the horizon).
 */
export function viewBandOf(hemisphere: Hemisphere, eyeZ: number, bottomDeg: number = GRID.bottomDeg): ViewBand {
  const [x, y, z] = hemisphere.centre;
  return { eye: [x, y, eyeZ], radius: hemisphere.radius, groundZ: z, bottomDeg };
}

/**
 * The band with *squares* standing on the compass ring, for a picture of where the features are: the horizon is on the ring, or as much
 * higher as the lowest square reaches below it. The eye of the painted band stands higher, to match the skyline seen from there.
 */
export function viewBandOnRing(hemisphere: Hemisphere, squares: readonly Square[]): ViewBand {
  const lowestDeg = Math.min(0, ...squares.map(([, row]) => GRID.bottomDeg + row * GRID.squareDeg));
  return viewBandOf(hemisphere, hemisphere.centre[2] - hemisphere.radius * Math.tan(lowestDeg / DEGREES));
}

/** The point of the wall where a sight line from the eye toward a bearing and an altitude (degrees) meets it. */
export function landingOf(band: ViewBand, bearingDeg: number, altitudeDeg: number, northDeg: number): Point3 {
  const azimuth = (bearingDeg + northDeg) / DEGREES;
  return [band.eye[0] + band.radius * Math.sin(azimuth), band.eye[1] + band.radius * Math.cos(azimuth),
          band.eye[2] + band.radius * Math.tan(altitudeDeg / DEGREES)];
}

/** The direction from the eye to *point*, bearing 0 up to 360; null at the eye or outside the wall's altitudes (its bottom up to, not including, 46). */
export function directionOfBandPoint(band: ViewBand, point: Point3, northDeg: number): { bearingDeg: number; altitudeDeg: number } | null {
  const [dx, dy, dz] = [point[0] - band.eye[0], point[1] - band.eye[1], point[2] - band.eye[2]];
  const across = Math.hypot(dx, dy);
  if (across === 0 && dz === 0) return null;
  const altitudeDeg = Math.atan2(dz, across) * DEGREES;
  if (altitudeDeg < band.bottomDeg - ALTITUDE_TOLERANCE_DEG || altitudeDeg >= GRID_TOP_DEG) return null;
  const azimuthDeg = Math.atan2(dx, dy) * DEGREES;
  return { bearingDeg: (((azimuthDeg - northDeg) % FULL_TURN) + FULL_TURN) % FULL_TURN, altitudeDeg };
}

/** A unit vector (z up) toward a bearing and an altitude. */
export function directionVector(bearingDeg: number, altitudeDeg: number, northDeg: number): Point3 {
  const azimuth = (bearingDeg + northDeg) / DEGREES, altitude = altitudeDeg / DEGREES;
  return [Math.cos(altitude) * Math.sin(azimuth), Math.cos(altitude) * Math.cos(azimuth), Math.sin(altitude)];
}

/**
 * Where a ray leaves the cylinder through its wall, whether it starts outside or inside: the inside of the far wall. A ray pointed at the
 * ground inside the cylinder goes on to the wall behind it. Null when it has no direction, runs along the axis, misses the cylinder,
 * leaves behind its origin, or leaves above the wall's top or below its bottom (outside the wall's altitudes from the eye).
 */
export function exitOf(band: ViewBand, origin: Point3, direction: Point3): Point3 | null {
  const [dx, dy, dz] = direction;
  const a = dx * dx + dy * dy;
  if (a === 0) return null;
  const ox = origin[0] - band.eye[0], oy = origin[1] - band.eye[1];
  const b = ox * dx + oy * dy;
  const discriminant = b * b - a * (ox * ox + oy * oy - band.radius * band.radius);
  if (discriminant < 0) return null;
  const leave = (-b + Math.sqrt(discriminant)) / a;
  if (leave <= 0) return null;
  const point: Point3 = [origin[0] + leave * dx, origin[1] + leave * dy, origin[2] + leave * dz];
  return directionOfBandPoint(band, point, 0) === null ? null : point;
}

/** The square a ray reaches where it leaves the cylinder through the far wall; null when it reaches none. */
export function squareUnderRay(band: ViewBand, ray: { origin: Point3; direction: Point3 }, northDeg: number): Square | null {
  const exit = exitOf(band, ray.origin, ray.direction);
  const direction = exit && directionOfBandPoint(band, exit, northDeg);
  return direction ? squareAt(direction.bearingDeg, direction.altitudeDeg) : null;
}

/** The corners of *square* on the wall: (low bearing, low altitude), (high, low), (high, high), (low, high). */
export function squareQuad(band: ViewBand, square: Square, northDeg: number): Point3[] {
  const { bearing, altitude } = squareRanges(square);
  return [landingOf(band, bearing[0], altitude[0], northDeg), landingOf(band, bearing[1], altitude[0], northDeg),
          landingOf(band, bearing[1], altitude[1], northDeg), landingOf(band, bearing[0], altitude[1], northDeg)];
}
