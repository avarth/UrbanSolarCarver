// The axes of the chart of performance against volume (PerformanceChart). The performance is always drawn from 0 to 100 %, so a small loss
// looks small and two criteria can be compared. The volume starts at 0 and ends at a multiple of 10 points fitted to the curve: a later
// criterion may have 28 % of the volume at most. Each is named at its two ends and its middle.
import type { CurveFigures } from "./performance_curve";

/** An axis of shares, each from 0 to 1. */
export interface ShareAxis {
  low: number;
  high: number;
  /** The values the axis is named at: its low end, its middle and its high end. */
  ticks: readonly [number, number, number];
}

// An axis ends at a whole number of tenths; counting in tenths keeps the ends exact (3 / 10, not 0.1 + 0.2).
const TENTHS = 10;
const LEAST_SPAN_IN_TENTHS = 2;
// A value that is a tenth but for the rounding of its division stays that tenth
const ROUNDING = 1e-9;

const between = (low: number, value: number, high: number) => Math.min(high, Math.max(low, value));

function axisOfTenths(lowTenths: number, highTenths: number): ShareAxis {
  return { low: lowTenths / TENTHS, high: highTenths / TENTHS, ticks: [lowTenths / TENTHS, (lowTenths + highTenths) / (2 * TENTHS), highTenths / TENTHS] };
}

/** The volume axis: from 0 to the multiple of 10 points at or above the curve's largest volume, 20 % at least and 100 % at most. */
export function volumeAxisOf(points: readonly CurveFigures[]): ShareAxis {
  const largest = Math.max(...points.map((point) => point.volume));
  return axisOfTenths(0, between(LEAST_SPAN_IN_TENTHS, Math.ceil(largest * TENTHS - ROUNDING), TENTHS));
}

/** The performance axis: the whole range, whatever the curve. */
export const PERFORMANCE_AXIS: ShareAxis = axisOfTenths(0, TENTHS);

/** Where a share lies along an axis, from 0 at its low end to 1 at its high end; a share beyond an end is at that end. */
export function placeOnAxis(axis: ShareAxis, share: number): number {
  return between(0, (share - axis.low) / (axis.high - axis.low), 1);
}
