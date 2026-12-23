import { afterEach, expect, test } from "vitest";
import type { PerformanceCurve } from "../api_client/client";
import { renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { PerformanceChart } from "./PerformanceChart";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const CURVE: PerformanceCurve = {
  chosen_cutoff: 20, includes_slope_limit: true,
  points: [
    { cutoff: 10, carve_amount: 1, performance: 0.9, volume: 0.2 },
    { cutoff: 20, carve_amount: 0.5, performance: 0.708, volume: 0.694 },
    { cutoff: 40, carve_amount: 0, performance: 0.55, volume: 0.98 },
  ],
};

function show(curve: PerformanceCurve, previewCutoff: number | null = null) {
  rendered = renderForTest(<PerformanceChart curve={curve} previewCutoff={previewCutoff} />);
  return rendered.container;
}
const textsOf = (container: HTMLElement, selector: string) => [...container.querySelectorAll(selector)].map((element) => element.textContent);
const xOf = (container: HTMLElement, selector: string) => Number(container.querySelector(selector)!.getAttribute("x1"));
/** Where a carve amount (0 to 1) falls on the axis, from the axis line's two ends. */
function placeOnAxis(container: HTMLElement, carveAmount: number) {
  const axis = container.querySelector(".histogram-axis")!;
  const left = Number(axis.getAttribute("x1")), right = Number(axis.getAttribute("x2"));
  return left + carveAmount * (right - left);
}

test("draws two lines against the carve amount and marks the setting", () => {
  const container = show(CURVE);
  expect(container.querySelectorAll("path.performance-chart-line")).toHaveLength(2);
  expect(textsOf(container, ".performance-chart-line-label")).toEqual(["Performance", "Volume"]);
  expect(textsOf(container, ".performance-chart-setting-label")).toEqual(["Your setting"]);
  expect(xOf(container, ".performance-chart-setting")).toBeCloseTo(placeOnAxis(container, 0.5));
  expect(textsOf(container, ".performance-chart-axis-title")).toEqual(["Carve amount"]);
  expect(container.querySelector("svg")!.getAttribute("aria-label")).toBe("Performance and volume against the carve amount. Your setting: 50\u00a0%.");
  expect(container.querySelector(".performance-chart-preview")).toBeNull();
});

test("both axes run from 0 to 100 %, however far the curve reaches", () => {
  const container = show({ ...CURVE, points: CURVE.points.slice(1) });
  expect(textsOf(container, "svg .histogram-tick")).toEqual(["0\u00a0%", "50\u00a0%", "100\u00a0%", "0\u00a0%", "50\u00a0%", "100\u00a0%"]);
  expect(xOf(container, ".performance-chart-setting")).toBeCloseTo(placeOnAxis(container, 0.5));
});

test("a second mark follows the cutoff previewed", () => {
  const container = show(CURVE, 30);         // halfway between the points at 50 % and 0 %
  expect(xOf(container, ".performance-chart-preview")).toBeCloseTo(placeOnAxis(container, 0.25));
  expect(xOf(container, ".performance-chart-setting")).toBeCloseTo(placeOnAxis(container, 0.5));
});

test("the table for screen readers holds every point, by carve amount, also two at the same amount", () => {
  const sameAmount = { cutoff: 50, carve_amount: 0, performance: 0.542, volume: 1 };
  const container = show({ ...CURVE, points: [...CURVE.points, sameAmount] });
  expect(textsOf(container, "thead th")).toEqual(["Carve amount", "Performance", "Volume"]);
  const rows = [...container.querySelectorAll("tbody tr")].map((row) => [...row.children].map((cell) => cell.textContent));
  expect(rows).toEqual([
    ["0.0\u00a0%", "54.2\u00a0%", "100.0\u00a0%"], ["0.0\u00a0%", "55.0\u00a0%", "98.0\u00a0%"],
    ["50.0\u00a0%", "70.8\u00a0%", "69.4\u00a0%"], ["100.0\u00a0%", "90.0\u00a0%", "20.0\u00a0%"],
  ]);
});

test("a curve from before the slope limit says so", () => {
  const note = "Calculated before the slope limit, which removes slightly more volume.";
  expect(show(CURVE).textContent).not.toContain(note);
  rendered!.unmount();
  expect(show({ ...CURVE, includes_slope_limit: false }).textContent).toContain(note);
});

test("draws no chart for a curve of one point, and one of two points as two straight lines", () => {
  expect(show({ ...CURVE, points: [CURVE.points[1]] }).innerHTML).toBe("");
  rendered!.unmount();
  const paths = [...show({ ...CURVE, points: CURVE.points.slice(0, 2) }).querySelectorAll("path.performance-chart-line")];
  expect(paths.map((path) => path.getAttribute("d")!.match(/[ML]/g)!.join(""))).toEqual(["ML", "ML"]);
});
