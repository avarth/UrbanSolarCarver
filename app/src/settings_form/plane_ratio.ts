// The plane of the angle rule given as a height-to-width ratio: a building may rise *ratio* meters for each meter of distance from
// the test surface (1.5 for a street 12 m wide gives 18 m at its far side). The engine takes only an angle, so the app converts:
// angle = arctan(ratio). Both are kept to two decimals, which is finer than a voxel over any street.

const round2 = (value: number) => Math.round(value * 100) / 100;

/** The plane angle in degrees above the horizontal for a height-to-width *ratio* (0 or more). */
export function angleOfRatio(ratio: number): number {
  return round2((Math.atan(ratio) * 180) / Math.PI);
}

/** The height-to-width ratio of a plane at *angle* degrees above the horizontal; null at 90 degrees or more, where there is none. */
export function ratioOfAngle(angle: number): number | null {
  if (angle >= 90) return null;
  return round2(Math.tan((angle * Math.PI) / 180));
}
