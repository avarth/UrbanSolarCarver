// Reading the curve of performance against volume that a weighted criterion's carving reports (PerformanceSummary), for the chart on which
// the handle is moved and for the preview's figures.
import type { PerformanceSummary } from "../api_client/client";
import { formatNumber, formattedNumber, withUnit } from "../format_numbers";
import { messages } from "../messages";
import { roundedToStep } from "./cutoff_preview";

// A performance to keep is set to a tenth of a percent.
export const PERCENT_STEP = 0.1;

/** A share (0 to 1) in percent to one decimal, as the number field of Performance to keep shows it. */
export function percentOf(share: number): number {
  return roundedToStep(share * 100, PERCENT_STEP);
}

/** A share asked, written as the number field shows it, without a trailing zero: "80 %", "82.5 %". */
export function askedShareText(share: number): string {
  return withUnit(formattedNumber(percentOf(share)), messages.units.percent);
}

/** A share that stays short of the share *asked*, with one decimal, or with as many more as it takes to read below it: "79.97 %" of "80 %". */
export function shareShortOfText(share: number, asked: number): string {
  const percent = share * 100, askedPercent = percentOf(asked);
  let decimals = 1;
  while (percent < askedPercent && Number(percent.toFixed(decimals)) >= askedPercent) decimals += 1;
  return formatNumber(percent, messages.units.percent, decimals);
}

/** The share a carving reached, with one decimal: "80.2 %". Where no cut reaches the share asked, as shareShortOfText writes it. */
export function reachedShareText({ performance, asked, outcome }: PerformanceSummary): string {
  return outcome === "not_reached" && asked != null ? shareShortOfText(performance, asked) : formatNumber(performance * 100, messages.units.percent, 1);
}

/**
 * The performance the curve gives for a share asked, as the preview's line writes it: like a share asked ("82 %"). Where the curve stays
 * short of the share and would still read as it, with the decimals it takes to read below it ("99.97 %" of "100 %"), as the result block
 * writes it once that share is carved.
 */
export function previewShareText(performance: number, asked: number): string {
  const text = askedShareText(performance);
  return performance < asked && text === askedShareText(asked) ? shareShortOfText(performance, asked) : text;
}

/** What one cut gives, each a share from 0 to 1. */
export interface CurveFigures {
  performance: number;
  volume: number;
}

/** The candidates and the carving's own point, ascending by volume (of two with the same volume, the one that performs better first). */
export function pointsByVolume(performance: PerformanceSummary): CurveFigures[] {
  const own = { performance: performance.performance, volume: performance.volume };
  const candidates = (performance.curve?.points ?? []).map((point) => ({ performance: point.performance, volume: point.volume }));
  const holdsOwn = candidates.some((point) => point.performance === own.performance && point.volume === own.volume);
  return [...candidates, ...(holdsOwn ? [] : [own])].sort((first, second) => first.volume - second.volume || second.performance - first.performance);
}

const between = (low: number, high: number, fraction: number) => low + (high - low) * fraction;

/** The most a cut gives and the least carving's performance. */
export function performanceRange(points: readonly CurveFigures[]): { least: number; most: number } {
  return { least: points[points.length - 1].performance, most: Math.max(...points.map((point) => point.performance)) };
}

/**
 * The volume the curve gives at a performance asked, as the engine reads it: the most volume that keeps the share. The first point's above
 * its performance (the most a cut gives), the last point's (the least carving) at or below its.
 */
export function volumeAtPerformance(points: readonly CurveFigures[], asked: number): number {
  const last = points[points.length - 1];
  if (asked <= last.performance) return last.volume;
  const reachable = Math.min(asked, performanceRange(points).most);
  const lower = points.map((point) => point.performance >= reachable).lastIndexOf(true);
  const keeps = points[lower], falls = points[lower + 1];
  return falls === undefined ? keeps.volume
    : between(keeps.volume, falls.volume, (keeps.performance - reachable) / (keeps.performance - falls.performance));
}

/** The performance the curve gives at a volume: on the line between two points, an end point's beyond either end. */
export function performanceAtVolume(points: readonly CurveFigures[], volume: number): number {
  const upper = points.findIndex((point) => point.volume >= volume);
  if (upper === -1) return points[points.length - 1].performance;
  if (upper === 0 || points[upper].volume === volume) return points[upper].performance;
  const low = points[upper - 1], high = points[upper];
  return between(low.performance, high.performance, (volume - low.volume) / (high.volume - low.volume));
}

/** What the curve gives for a performance asked: the share itself where a cut reaches it, else the end of the curve nearest to it. */
export function figuresAtPerformance(points: readonly CurveFigures[], asked: number): CurveFigures {
  const { least, most } = performanceRange(points);
  return { performance: Math.min(most, Math.max(least, asked)), volume: volumeAtPerformance(points, asked) };
}
