// How the view kept and the volume kept change along the value of a view rule (the curve the run summary carries): against the
// height from which test points are counted, two lines (view, volume); against the share of the view asked, one line (volume,
// since the view kept is the axis). Each line is named at its end, in a different stroke, so colour is not needed to tell them
// apart; a dotted vertical mark shows the value chosen. The same points are in a table for screen readers. Drawn as SVG.
import { formatPercent, formattedNumber, withUnit } from "../format_numbers";
import { messages } from "../messages";
import { Subheading } from "../settings_form/Subheading";
import type { ViewCurve } from "../api_client/client";
import { askedShareText } from "./performance_curve";
import "../theme/panels.css";

const viewWords = messages.viewCurve;
const targetWords = { ...viewWords, ...messages.viewCurveOfTargets };

// The size of the chart and of its plot, which PerformanceChart shares (it has its own axes, fitted to its curve).
export const CHART_WIDTH = 260;
export const CHART_HEIGHT = 130;
export const PLOT_LEFT = 34;
const PLOT_RIGHT = 56;          // room for the name at the end of each line
export const PLOT_TOP = 16;            // room for the chosen value
const PLOT_BOTTOM = 18;         // room for the x tick labels
const LABEL_GAP = 11;           // the least distance between two names at the lines' ends
const Y_TICKS = [0, 0.5, 1];

const PLOT_WIDTH = CHART_WIDTH - PLOT_LEFT - PLOT_RIGHT;
const PLOT_HEIGHT = CHART_HEIGHT - PLOT_TOP - PLOT_BOTTOM;
export const BASELINE = PLOT_TOP + PLOT_HEIGHT;

/** The height in the chart of a share (0 to 1). */
const yOfShare = (share: number) => BASELINE - Math.min(1, Math.max(0, share)) * PLOT_HEIGHT;

/** The vertical axis of a chart of shares, from 0 to 100 %: its grid lines with their values, and the line at the foot. */
function ShareGrid() {
  return (
    <>
      {Y_TICKS.map((tick) => (
        <g key={tick}>
          <line className="histogram-grid-line" x1={PLOT_LEFT} x2={PLOT_LEFT + PLOT_WIDTH} y1={yOfShare(tick)} y2={yOfShare(tick)} />
          <text className="histogram-tick" x={PLOT_LEFT - 4} y={yOfShare(tick)} textAnchor="end" dominantBaseline="middle">{formatPercent(tick * 100)}</text>
        </g>
      ))}
      <line className="histogram-axis" x1={PLOT_LEFT} x2={PLOT_LEFT + PLOT_WIDTH} y1={BASELINE} y2={BASELINE} />
    </>
  );
}

/** The vertical places of two names so that they do not overlap, each as near its line's end as that allows. */
function spreadApart(upper: number, lower: number): [number, number] {
  const missing = LABEL_GAP - (lower - upper);
  return missing > 0 ? [upper - missing / 2, lower + missing / 2] : [upper, lower];
}

/** *ofTargets*: the criterion looks at targets, so the share under the share rule is of the target surface. */
export function ViewCurveChart({ curve, ofTargets = false }: { curve: ViewCurve; ofTargets?: boolean }) {
  const words = ofTargets ? targetWords : viewWords;
  const { points } = curve;
  if (points.length < 2) return null;
  const againstHeight = curve.against === "height_m";
  const first = points[0].value, last = points[points.length - 1].value;
  const span = last > first ? last - first : 1;
  const xOf = (value: number) => PLOT_LEFT + ((value - first) / span) * PLOT_WIDTH;
  const path = (share: (point: ViewCurve["points"][number]) => number) =>
    points.map((point, index) => `${index === 0 ? "M" : "L"}${xOf(point.value).toFixed(1)} ${yOfShare(share(point)).toFixed(1)}`).join(" ");
  const valueText = (value: number) => (againstHeight ? formattedNumber(value) : formatPercent(value * 100));

  const end = points[points.length - 1];
  const [viewY, volumeY] = againstHeight
    ? (end.view_kept <= end.volume_kept ? spreadApart(yOfShare(end.volume_kept), yOfShare(end.view_kept)).reverse() : spreadApart(yOfShare(end.view_kept), yOfShare(end.volume_kept)))
    : [0, yOfShare(end.volume_kept)];
  const chosenX = xOf(Math.min(last, Math.max(first, curve.chosen)));
  // The share selected is the share required, written as the note over the chart writes it ("82.5 %"), not rounded to a whole percent
  const chosenText = words.chosenAt(againstHeight ? withUnit(formattedNumber(curve.chosen), messages.viewKeptResults.metres) : askedShareText(curve.chosen));
  const chosenOnRight = chosenX > PLOT_LEFT + PLOT_WIDTH / 2;
  const against = againstHeight ? words.againstHeight : words.againstShare;

  return (
    <figure className="view-curve">
      <Subheading className="view-kept-caption-title">{words.title}</Subheading>
      <svg viewBox={`0 0 ${CHART_WIDTH} ${CHART_HEIGHT}`} role="img" aria-label={words.chartLabel(against)}>
        <ShareGrid />
        <text className="histogram-tick" x={PLOT_LEFT} y={BASELINE + 4} dominantBaseline="hanging">{valueText(first)}</text>
        <text className="histogram-tick" x={PLOT_LEFT + PLOT_WIDTH} y={BASELINE + 4} textAnchor="end" dominantBaseline="hanging">{valueText(last)}</text>
        <line className="view-curve-chosen" x1={chosenX} x2={chosenX} y1={PLOT_TOP - 2} y2={BASELINE} />
        <text className="view-curve-chosen-label" x={chosenX} y={PLOT_TOP - 6} textAnchor={chosenOnRight ? "end" : "start"}>{chosenText}</text>
        {againstHeight && (
          <>
            <path className="view-curve-line view-curve-line-view" d={path((point) => point.view_kept)} />
            <text className="view-curve-line-label view-curve-line-label-view" x={PLOT_LEFT + PLOT_WIDTH + 4} y={viewY} dominantBaseline="middle">{words.viewLine}</text>
          </>
        )}
        <path className="view-curve-line view-curve-line-volume" d={path((point) => point.volume_kept)} />
        <text className="view-curve-line-label view-curve-line-label-volume" x={PLOT_LEFT + PLOT_WIDTH + 4} y={volumeY} dominantBaseline="middle">{words.volumeLine}</text>
      </svg>
      <figcaption className="view-curve-caption">
        <span className="view-curve-axis-title">{againstHeight ? words.axisHeight : words.axisShare}</span>
        {curve.before_slope_limit && <span className="view-curve-note">{words.beforeSlopeLimit}</span>}
      </figcaption>
      <div className="visually-hidden">
        <table className="view-curve-table">
          <thead>
            <tr>
              <th scope="col">{againstHeight ? words.heightColumn : words.shareColumn}</th>
              <th scope="col">{words.viewColumn}</th>
              <th scope="col">{words.volumeColumn}</th>
            </tr>
          </thead>
          <tbody>
            {points.map((point, index) => (
              <tr key={index}>
                <th scope="row">{valueText(point.value)}</th>
                <td>{formatPercent(point.view_kept * 100)}</td>
                <td>{formatPercent(point.volume_kept * 100)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </figure>
  );
}
