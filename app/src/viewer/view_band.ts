// The band the view features are drawn on: the wall of a cylinder that stands on the ground around the model. Going around it is
// bearing (clockwise from true north, the model's azimuth being the bearing plus North), going up it is altitude, as height: the bottom
// edge is the lowest altitude of the grid and a square is as tall as it is wide. A chart rolled round the model, not the true sight
// lines (design/preserve-views.md, "The band is a chart rolled around the model"). Pure functions: the layer and the pointer read them.
import { GRID, squareAt, type Square } from "./view_squares";
import type { Point3 } from "./local_origin";
import type { Hemisphere } from "./sky_dome";

export interface ViewBand {
  /** On the ground under the eye: the base of the wall. */
  centre: Point3;
  radius: number;
}

const DEGREES = 180 / Math.PI;
const FULL_TURN = 360;
// A point a hair above the top or below the bottom is on the wall (the round trip of pointOnBand at the top altitude).
const ALTITUDE_TOLERANCE_DEG = 1e-9;
const GRID_TOP_DEG = GRID.bottomDeg + GRID.rows * GRID.squareDeg;

/** The band of a scene: its axis through the eye in plan, its base at the hemisphere's, its radius the hemisphere's plus the distance to the eye. */
export function viewBandOf(hemisphere: Hemisphere, eyeXY: [number, number]): ViewBand {
  const [x, y, z] = hemisphere.centre;
  return { centre: [eyeXY[0], eyeXY[1], z], radius: hemisphere.radius + Math.hypot(eyeXY[0] - x, eyeXY[1] - y) };
}

/** The height above the base, as a share of the radius, at an altitude: linear in the angle, so every square is as tall as it is wide. */
export function bandHeightOf(altitudeDeg: number): number {
  return (altitudeDeg - GRID.bottomDeg) / DEGREES;
}

/** The point of the wall at a bearing and an altitude (degrees). */
export function pointOnBand(band: ViewBand, bearingDeg: number, altitudeDeg: number, northDeg: number): Point3 {
  const azimuth = (bearingDeg + northDeg) / DEGREES;
  return [band.centre[0] + band.radius * Math.sin(azimuth), band.centre[1] + band.radius * Math.cos(azimuth), band.centre[2] + band.radius * bandHeightOf(altitudeDeg)];
}

/** The bearing (0 up to 360) and the altitude of a point on the wall; null above or below the wall. */
export function directionOfBandPoint(band: ViewBand, point: Point3, northDeg: number): { bearingDeg: number; altitudeDeg: number } | null {
  const altitudeDeg = ((point[2] - band.centre[2]) / band.radius) * DEGREES + GRID.bottomDeg;
  if (altitudeDeg < GRID.bottomDeg - ALTITUDE_TOLERANCE_DEG || altitudeDeg > GRID_TOP_DEG + ALTITUDE_TOLERANCE_DEG) return null;
  const azimuthDeg = Math.atan2(point[0] - band.centre[0], point[1] - band.centre[1]) * DEGREES;
  return { bearingDeg: (((azimuthDeg - northDeg) % FULL_TURN) + FULL_TURN) % FULL_TURN, altitudeDeg };
}

/** A unit vector (z up) toward a bearing and an altitude. */
export function directionVector(bearingDeg: number, altitudeDeg: number, northDeg: number): Point3 {
  const azimuth = (bearingDeg + northDeg) / DEGREES, altitude = altitudeDeg / DEGREES;
  return [Math.cos(altitude) * Math.sin(azimuth), Math.cos(altitude) * Math.cos(azimuth), Math.sin(altitude)];
}

/**
 * Where a ray leaves the cylinder (the crossing away from the origin, whether the origin is outside it or inside); null when it
 * misses the cylinder, goes up or down the axis, leaves behind its origin, or leaves above or below the wall.
 */
export function farCrossing(band: ViewBand, origin: Point3, direction: Point3): Point3 | null {
  const [dx, dy] = direction;
  const a = dx * dx + dy * dy;
  if (a === 0) return null;
  const ox = origin[0] - band.centre[0], oy = origin[1] - band.centre[1];
  const b = ox * dx + oy * dy;
  const discriminant = b * b - a * (ox * ox + oy * oy - band.radius * band.radius);
  if (discriminant < 0) return null;
  const t = (-b + Math.sqrt(discriminant)) / a;
  if (t <= 0) return null;
  const point: Point3 = [origin[0] + t * dx, origin[1] + t * dy, origin[2] + t * direction[2]];
  return directionOfBandPoint(band, point, 0) === null ? null : point;
}

/** The square of the wall a ray reaches on the far side of the band; null when it reaches none. */
export function squareUnderRay(band: ViewBand, northDeg: number, ray: { origin: Point3; direction: Point3 }): Square | null {
  const crossing = farCrossing(band, ray.origin, ray.direction);
  const direction = crossing && directionOfBandPoint(band, crossing, northDeg);
  return direction ? squareAt(direction.bearingDeg, direction.altitudeDeg) : null;
}
