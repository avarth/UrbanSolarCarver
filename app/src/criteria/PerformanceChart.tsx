// The performance and the volume of a weighted criterion against the carve amount, at every cutoff of the curve the run summary carries:
// two lines, each named at its end and in a different stroke, so colour is not needed to tell them apart. A dotted vertical mark shows the
// setting of the last carving, a dashed one the carve amount previewed on the histogram, as the preview's note gives it. The same points are in a table for screen readers.
// Drawn as SVG, as ViewCurveChart, whose grid it shares.
import { formatNumber, formatPercent } from "../format_numbers";
import { messages } from "../messages";
import type { PerformanceCurve } from "../api_client/client";
import { figuresAtCutoff } from "./performance_curve";
import { BASELINE, CHART_HEIGHT, CHART_WIDTH, PLOT_LEFT, PLOT_TOP, ShareGrid, spreadApart, yOfShare } from "./ViewCurveChart";
import "../theme/panels.css";

const words = messages.performanceChart;

const ROOM_FOR_LINE_NAMES = 66;
const PLOT_WIDTH = CHART_WIDTH - PLOT_LEFT - ROOM_FOR_LINE_NAMES;
const X_TICKS = [{ amount: 0, anchor: "start" }, { amount: 0.5, anchor: "middle" }, { amount: 1, anchor: "end" }] as const;

type CurvePoint = PerformanceCurve["points"][number];

const xOfAmount = (carveAmount: number) => PLOT_LEFT + Math.min(1, Math.max(0, carveAmount)) * PLOT_WIDTH;
const shareText = (share: number) => formatNumber(share * 100, "%", 1);

/** *previewCarveAmount*: the carve amount (0 to 1) of the cutoff previewed on the histogram, or null. Draws nothing for a curve of fewer than two points. */
export function PerformanceChart({ curve, previewCarveAmount }: { curve: PerformanceCurve; previewCarveAmount: number | null }) {
  const setting = figuresAtCutoff(curve, curve.chosen_cutoff);
  if (setting === null) return null;
  // The curve ascends by cutoff, so its carve amount descends: turned round, the points run from left to right.
  const points = [...curve.points].reverse();
  const path = (shareOf: (point: CurvePoint) => number) =>
    points.map((point, index) => `${index === 0 ? "M" : "L"}${xOfAmount(point.carve_amount).toFixed(1)} ${yOfShare(shareOf(point)).toFixed(1)}`).join(" ");

  const end = points[points.length - 1];
  const performanceEnd = yOfShare(end.performance), volumeEnd = yOfShare(end.volume);
  const [performanceNameY, volumeNameY] = performanceEnd <= volumeEnd ? spreadApart(performanceEnd, volumeEnd) : spreadApart(volumeEnd, performanceEnd).reverse();
  const nameX = xOfAmount(end.carve_amount) + 4;
  const settingX = xOfAmount(setting.carveAmount);

  return (
    <figure className="performance-chart">
      <svg viewBox={`0 0 ${CHART_WIDTH} ${CHART_HEIGHT}`} role="img" aria-label={words.chartLabel(formatPercent(setting.carveAmount * 100))}>
        <ShareGrid plotWidth={PLOT_WIDTH} />
        {X_TICKS.map(({ amount, anchor }) => (
          <text key={amount} className="histogram-tick" x={xOfAmount(amount)} y={BASELINE + 4} textAnchor={anchor} dominantBaseline="hanging">{formatPercent(amount * 100)}</text>
        ))}
        <line className="performance-chart-setting" x1={settingX} x2={settingX} y1={PLOT_TOP - 2} y2={BASELINE} />
        <text className="performance-chart-setting-label" x={settingX} y={PLOT_TOP - 6} textAnchor={setting.carveAmount > 0.5 ? "end" : "start"}>{words.setting}</text>
        {previewCarveAmount !== null && (
          <line className="performance-chart-preview" x1={xOfAmount(previewCarveAmount)} x2={xOfAmount(previewCarveAmount)} y1={PLOT_TOP - 2} y2={BASELINE} />
        )}
        <path className="performance-chart-line performance-chart-line-performance" d={path((point) => point.performance)} />
        <text className="performance-chart-line-label performance-chart-line-label-performance" x={nameX} y={performanceNameY} dominantBaseline="middle">{words.performance}</text>
        <path className="performance-chart-line performance-chart-line-volume" d={path((point) => point.volume)} />
        <text className="performance-chart-line-label performance-chart-line-label-volume" x={nameX} y={volumeNameY} dominantBaseline="middle">{words.volume}</text>
      </svg>
      <figcaption className="performance-chart-caption">
        <span className="performance-chart-axis-title">{words.carveAmount}</span>
        {!curve.includes_slope_limit && <span className="performance-chart-note">{messages.viewCurve.beforeSlopeLimit}</span>}
      </figcaption>
      <div className="visually-hidden">
        <table>
          <thead>
            <tr>
              <th scope="col">{words.carveAmount}</th>
              <th scope="col">{words.performance}</th>
              <th scope="col">{words.volume}</th>
            </tr>
          </thead>
          <tbody>
            {points.map((point, index) => (
              <tr key={index}>
                <th scope="row">{shareText(point.carve_amount)}</th>
                <td>{shareText(point.performance)}</td>
                <td>{shareText(point.volume)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </figure>
  );
}
