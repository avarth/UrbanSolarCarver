// A study's values by the way the surfaces face, for the report's orientation octagons: flat surfaces facing up, the eight compass
// directions, and surfaces facing down. The result card groups facades by four directions only (study_values.facingGroups).
import { patchFacing, ROOF_NORMAL_Z, statisticsOf, valuesAt, type StudyStatistics } from "../viewer/study_values";

export type Orientation = "up" | "N" | "NE" | "E" | "SE" | "S" | "SW" | "W" | "NW" | "down";
export const COMPASS_ORIENTATIONS: readonly Orientation[] = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"];
export const ORIENTATIONS: readonly Orientation[] = ["up", ...COMPASS_ORIENTATIONS, "down"];

export interface OrientationRow {
  orientation: Orientation;
  /** The share of the points that face this way (0 to 1); every point stands for about the same area. */
  share: number;
  /** The values with the study's building standing, and their share of the empty site's. */
  statistics: StudyStatistics;
  /** The mean on the empty site; null when the study has no such values. */
  emptyMean: number | null;
}

/** The points *from* to *to* by orientation, the ones that have any. *northDegrees*: the project's north, clockwise from +y. */
export function valuesByOrientation(quads: Float32Array, shown: Float32Array, open: Float32Array | undefined, from: number, to: number, northDegrees: number): OrientationRow[] {
  const members = Object.fromEntries(ORIENTATIONS.map((orientation) => [orientation, [] as number[]])) as Record<Orientation, number[]>;
  for (let point = from; point < to; point++) {
    const facing = patchFacing(quads, point);
    if (facing === null) continue;
    const sector = Math.floor((facing.azimuth - northDegrees + 720 + 22.5) / 45) % 8;
    members[facing.up > ROOF_NORMAL_Z ? "up" : facing.up < -ROOF_NORMAL_Z ? "down" : COMPASS_ORIENTATIONS[sector]].push(point);
  }
  const count = ORIENTATIONS.reduce((sum, orientation) => sum + members[orientation].length, 0);
  return ORIENTATIONS.filter((orientation) => members[orientation].length > 0).map((orientation) => {
    const indices = Uint32Array.from(members[orientation]);
    const empty = open === undefined ? undefined : valuesAt(open, indices);
    return { orientation, share: indices.length / count, statistics: statisticsOf(valuesAt(shown, indices), null, empty),
             emptyMean: empty === undefined ? null : statisticsOf(empty, null).mean };
  });
}

/** The area in m² of the patches *from* to *to*. */
export function patchArea(quads: Float32Array, from: number, to: number): number {
  let area = 0;
  for (let point = from; point < to; point++) {
    const at = point * 12;
    // Half the cross product of the diagonals: the area of a flat quadrilateral
    const ax = quads[at + 6] - quads[at], ay = quads[at + 7] - quads[at + 1], az = quads[at + 8] - quads[at + 2];
    const bx = quads[at + 9] - quads[at + 3], by = quads[at + 10] - quads[at + 4], bz = quads[at + 11] - quads[at + 5];
    area += Math.hypot(ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx) / 2;
  }
  return area;
}
