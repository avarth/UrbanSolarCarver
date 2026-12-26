// The performance of a weighted criterion against the volume it leaves: one line through the cuts of the curve the run summary carries and
// the carving's own point, with a handle on it, named "Selected". The handle is dragged sideways or moved with its keys; it follows the line,
// and the step hands the share on when it is let go. A press that does not move the pointer by a few pixels moves nothing. While the handle
// shows another share than the last carving's, a dotted mark stays at the carving.
// The performance axis is always 0 to 100 %, the volume axis ends near the largest volume (chart_axes); each is named at its ends and its middle.
// The same points are in a table for screen readers. Drawn as SVG, at the size of ViewCurveChart.
import { useRef, type KeyboardEvent, type PointerEvent } from "react";
import type { PerformanceSummary } from "../api_client/client";
import { formatNumber, formatPercent } from "../format_numbers";
import { messages } from "../messages";
import { PERFORMANCE_AXIS, placeOnAxis, volumeAxisOf } from "./chart_axes";
import { figuresAtPerformance, performanceAtVolume, percentOf, performanceRange, pointsByVolume, shareShortOfText } from "./performance_curve";
import { BASELINE, CHART_HEIGHT, CHART_WIDTH, PLOT_LEFT, PLOT_TOP } from "./ViewCurveChart";
import "../theme/panels.css";

const words = messages.performanceChart;

const PLOT_RIGHT = 12;
// Where the three names of the volume axis are held: the first and the last inside the axis, so the first does not run under the lowest
// performance, which is named beside it
const VOLUME_TICK_ANCHORS = ["start", "middle", "end"] as const;
const PLOT_WIDTH = CHART_WIDTH - PLOT_LEFT - PLOT_RIGHT;
const PLOT_HEIGHT = BASELINE - PLOT_TOP;
const HANDLE_RADIUS = 5;
// The room the name of the handle takes above it
const NAME_HEIGHT = 14;
// A press whose pointer travels less than this many pixels is no move of the handle. The handle stands at the share the carving reached,
// which is rarely the share required: without this, a press that slips by a pixel would replace the one by the other and start a run.
const DRAG_START_PIXELS = 3;
// A key moves the setting by half a point of performance. Up and left are the same way along the line, as are down and right.
const KEY_STEPS: Record<string, number> = { ArrowUp: 0.005, ArrowLeft: 0.005, ArrowDown: -0.005, ArrowRight: -0.005 };
const isHandleKey = (key: string) => key === "Home" || key === "End" || KEY_STEPS[key] !== undefined;

const shareText = (share: number) => formatNumber(share * 100, messages.units.percent, 1);

interface PerformanceChartProps {
  performance: PerformanceSummary;
  /** The share (0 to 1) of a setting not carved yet, shown on the line; null: the setting is the last carving's, at its own point. */
  previewShare: number | null;
  /** The curve holds for a preview, so its figures may be given; else only the share set is spoken, and the handle keeps its place on the line. */
  previewFiguresHold: boolean;
  /** The setting cannot be moved now (a run is under way, the analysis is out of date). */
  disabled: boolean;
  /** The handle is being moved: the performance (0 to 1) where it is on the line. */
  onMove: (share: number) => void;
  /** The handle was let go at this performance. */
  onRelease: (share: number) => void;
}

/** Draws nothing for a curve of fewer than two points. */
export function PerformanceChart({ performance, previewShare, previewFiguresHold, disabled, onMove, onRelease }: PerformanceChartProps) {
  const dragging = useRef(false);
  // Where the pointer was pressed on the handle, and whether it has travelled far enough since for the press to be a move.
  const pressedAtX = useRef(0);
  const pointerTravelled = useRef(false);
  // The share last told while the setting is moved, handed on when it is let go; null when it has not moved.
  const movedShare = useRef<number | null>(null);
  const { curve } = performance;
  if (curve === null || curve.points.length < 2) return null;

  const points = pointsByVolume(performance);
  const { least, most } = performanceRange(points);
  const leastVolume = points[0].volume, mostVolume = points[points.length - 1].volume;
  const volumeAxis = volumeAxisOf(points);
  const xOfVolume = (volume: number) => PLOT_LEFT + placeOnAxis(volumeAxis, volume) * PLOT_WIDTH;
  const yOfPerformance = (share: number) => BASELINE - placeOnAxis(PERFORMANCE_AXIS, share) * PLOT_HEIGHT;
  const setting = previewShare === null ? { performance: performance.performance, volume: performance.volume } : figuresAtPerformance(points, previewShare);
  const settingX = xOfVolume(setting.volume), settingY = yOfPerformance(setting.performance);
  // A share previewed that no cut reaches is spoken as the most a cut gives, written to read below the share, not rounded up to it
  const spokenPerformance = previewShare === null ? shareText(setting.performance)
    : !previewFiguresHold ? shareText(previewShare)
    : setting.performance < previewShare ? shareShortOfText(setting.performance, previewShare) : shareText(setting.performance);
  const spokenVolume = previewShare === null ? shareText(setting.volume) : previewFiguresHold ? words.aboutVolume(shareText(setting.volume)) : null;
  // The line falls to the right, so the name has room above the handle in the left half of the plot and under it in the right half. A handle
  // near 100 % has no room above it, so there the name is always under it.
  const isInLeftHalf = placeOnAxis(volumeAxis, setting.volume) <= 0.5;
  const isNameAbove = isInLeftHalf && settingY - NAME_HEIGHT >= PLOT_TOP;

  const move = (share: number) => {
    movedShare.current = share;
    onMove(share);
  };
  const letGo = () => {
    const share = movedShare.current;
    dragging.current = false;
    movedShare.current = null;
    if (share !== null) onRelease(share);
  };
  const startDrag = (event: PointerEvent<HTMLDivElement>) => {
    if (disabled) return;
    event.preventDefault();
    // A number still being typed in the field is done with, and the keys move the handle after the drag
    event.currentTarget.focus();
    event.currentTarget.setPointerCapture?.(event.pointerId);
    dragging.current = true;
    pressedAtX.current = event.clientX;
    pointerTravelled.current = false;
  };
  // The pointer is read against the chart's box, the handle's parent.
  const drag = (event: PointerEvent<HTMLDivElement>) => {
    if (!dragging.current) return;
    pointerTravelled.current ||= Math.abs(event.clientX - pressedAtX.current) >= DRAG_START_PIXELS;
    if (!pointerTravelled.current) return;
    const bounds = event.currentTarget.parentElement!.getBoundingClientRect();
    if (bounds.width === 0) return;
    const alongAxis = (((event.clientX - bounds.left) / bounds.width) * CHART_WIDTH - PLOT_LEFT) / PLOT_WIDTH;
    const volume = volumeAxis.low + alongAxis * (volumeAxis.high - volumeAxis.low);
    move(performanceAtVolume(points, Math.min(mostVolume, Math.max(leastVolume, volume))));
  };
  const moveWithKeys = (event: KeyboardEvent<HTMLDivElement>) => {
    if (disabled || !isHandleKey(event.key)) return;
    event.preventDefault();
    const to = event.key === "Home" ? most : event.key === "End" ? least : Math.min(most, Math.max(least, setting.performance + KEY_STEPS[event.key]));
    if (to !== setting.performance) move(to);
  };

  return (
    <figure className="performance-chart">
      <div className="performance-chart-plot">
        <svg viewBox={`0 0 ${CHART_WIDTH} ${CHART_HEIGHT}`} role="img" aria-label={words.chartLabel(spokenPerformance, spokenVolume)}>
          {PERFORMANCE_AXIS.ticks.map((share) => (
            <g key={share}>
              <line className="histogram-grid-line" x1={PLOT_LEFT} x2={PLOT_LEFT + PLOT_WIDTH} y1={yOfPerformance(share)} y2={yOfPerformance(share)} />
              <text className="histogram-tick performance-chart-tick-performance" x={PLOT_LEFT - 4} y={yOfPerformance(share)} textAnchor="end" dominantBaseline="middle">
                {formatPercent(share * 100)}
              </text>
            </g>
          ))}
          <line className="histogram-axis" x1={PLOT_LEFT} x2={PLOT_LEFT + PLOT_WIDTH} y1={BASELINE} y2={BASELINE} />
          <text className="performance-chart-axis-title" x={0} y={0} dominantBaseline="hanging">{words.performance}</text>
          {volumeAxis.ticks.map((volume, index) => (
            <text key={volume} className="histogram-tick performance-chart-tick-volume" x={xOfVolume(volume)} y={BASELINE + 4} textAnchor={VOLUME_TICK_ANCHORS[index]}
                  dominantBaseline="hanging">
              {formatPercent(volume * 100)}
            </text>
          ))}
          <path className="performance-chart-line"
                d={points.map((point, index) => `${index === 0 ? "M" : "L"}${xOfVolume(point.volume).toFixed(1)} ${yOfPerformance(point.performance).toFixed(1)}`).join(" ")} />
          {previewShare !== null && (
            <circle className="performance-chart-carving" cx={xOfVolume(performance.volume)} cy={yOfPerformance(performance.performance)} r={HANDLE_RADIUS} />
          )}
          <circle className="performance-chart-handle-point" cx={settingX} cy={settingY} r={HANDLE_RADIUS} />
          <text className="performance-chart-setting-label" textAnchor={isInLeftHalf ? "start" : "end"} x={isInLeftHalf ? settingX + 8 : settingX - 8}
                y={isNameAbove ? settingY - 6 : Math.min(BASELINE - 4, settingY + 16)}>{words.setting}</text>
        </svg>
        {/* Locked it is no slider, but stays in the page, so a drag under way when a run starts is still let go */}
        <div className="performance-chart-handle" tabIndex={disabled ? -1 : 0}
             style={{ left: `${(settingX / CHART_WIDTH) * 100}%`, top: `${(settingY / CHART_HEIGHT) * 100}%` }}
             {...(disabled ? {} : {
               role: "slider", "aria-orientation": "vertical", "aria-label": words.setting, "aria-valuemin": percentOf(least), "aria-valuemax": percentOf(most),
               "aria-valuenow": percentOf(setting.performance), "aria-valuetext": words.handleValue(spokenPerformance, spokenVolume),
             })}
             onPointerDown={startDrag} onPointerMove={drag} onPointerUp={letGo} onPointerCancel={letGo}
             onKeyDown={moveWithKeys} onKeyUp={(event) => { if (isHandleKey(event.key)) letGo(); }} onBlur={letGo} />
      </div>
      <figcaption className="performance-chart-caption">
        <span className="performance-chart-axis-title">{words.volume}</span>
        {!curve.includes_slope_limit && <span className="performance-chart-note">{messages.viewCurve.beforeSlopeLimit}</span>}
      </figcaption>
      <div className="visually-hidden">
        <table>
          <thead>
            <tr>
              <th scope="col">{words.volume}</th>
              <th scope="col">{words.performance}</th>
            </tr>
          </thead>
          <tbody>
            {points.map((point, index) => (
              <tr key={index}>
                <th scope="row">{shareText(point.volume)}</th>
                <td>{shareText(point.performance)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </figure>
  );
}
