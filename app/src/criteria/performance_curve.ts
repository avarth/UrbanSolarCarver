// Reading the curve a weighted criterion's carving reports (PerformanceCurve: what reaches the test surfaces and the volume left at
// each candidate cutoff) at any cutoff, for the preview's figures and the setting's mark on its chart.
import type { PerformanceCurve } from "../api_client/client";

/** The figures at one cutoff, each a share from 0 to 1. */
export interface FiguresAtCutoff {
  performance: number;
  volume: number;
  carveAmount: number;
}

const figuresOf = (point: PerformanceCurve["points"][number]): FiguresAtCutoff =>
  ({ performance: point.performance, volume: point.volume, carveAmount: point.carve_amount });

/**
 * The figures of the curve at *cutoff*: a point's own at its cutoff, between two points in proportion to the distance from each, the
 * end point's beyond either end. Null for a curve of fewer than two points.
 */
export function figuresAtCutoff(curve: PerformanceCurve, cutoff: number): FiguresAtCutoff | null {
  const { points } = curve;         // ascending by cutoff
  if (points.length < 2) return null;
  const upperIndex = points.findIndex((point) => point.cutoff >= cutoff);
  if (upperIndex === -1) return figuresOf(points[points.length - 1]);
  const upper = points[upperIndex];
  if (upperIndex === 0 || upper.cutoff === cutoff) return figuresOf(upper);
  const lower = points[upperIndex - 1];
  const fraction = (cutoff - lower.cutoff) / (upper.cutoff - lower.cutoff);
  const between = (low: number, high: number) => low + (high - low) * fraction;
  return {
    performance: between(lower.performance, upper.performance),
    volume: between(lower.volume, upper.volume),
    carveAmount: between(lower.carve_amount, upper.carve_amount),
  };
}
