import { afterEach, expect, test } from "vitest";
import type { ViewCurve } from "../api_client/client";
import { renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { ViewCurveChart } from "./ViewCurveChart";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const HEIGHT_CURVE: ViewCurve = {
  against: "height_m", chosen: 12, before_slope_limit: false,
  points: [
    { value: 0, view_kept: 0.2, volume_kept: 0.3 },
    { value: 6, view_kept: 0.5, volume_kept: 0.6 },
    { value: 12, view_kept: 0.8, volume_kept: 0.9 },
    { value: 24, view_kept: 1, volume_kept: 1 },
  ],
};
const SHARE_CURVE: ViewCurve = {
  against: "view_kept", chosen: 0.75, before_slope_limit: false,
  points: [
    { value: 0, view_kept: 0, volume_kept: 1 },
    { value: 0.5, view_kept: 0.5, volume_kept: 0.8 },
    { value: 1, view_kept: 1, volume_kept: 0.2 },
  ],
};

function show(curve: ViewCurve) {
  rendered = renderForTest(<ViewCurveChart curve={curve} />);
  return rendered.container;
}
const text = (element: Element | null) => element?.textContent?.trim();

test("a curve against the height draws two lines, each named at its end, and a mark at the chosen height", () => {
  const container = show(HEIGHT_CURVE);
  expect(container.querySelectorAll(".view-curve-line")).toHaveLength(2);
  expect([...container.querySelectorAll(".view-curve-line-label")].map((label) => text(label))).toEqual(["View", "Volume"]);
  expect(container.querySelectorAll(".view-curve-chosen")).toHaveLength(1);
  // The two lines differ in more than colour
  expect(container.querySelector(".view-curve-line-view")).not.toBeNull();
  expect(container.querySelector(".view-curve-line-volume")).not.toBeNull();
  expect(text(container.querySelector(".view-curve-axis-title"))).toBe("Lowest height of the included test points, m");
});

test("a curve against the view kept draws one line, for the volume, and a mark at the share asked", () => {
  const container = show(SHARE_CURVE);
  expect(container.querySelectorAll(".view-curve-line")).toHaveLength(1);
  expect([...container.querySelectorAll(".view-curve-line-label")].map((label) => text(label))).toEqual(["Volume"]);
  expect(container.querySelectorAll(".view-curve-chosen")).toHaveLength(1);
  expect(text(container.querySelector(".view-curve-axis-title"))).toContain("Required share of the view");
});

test("the share selected is written as it was typed, not rounded to a whole percent", () => {
  // The note over the chart says "Required 82.5 %" (ViewKeptResults): the mark of the same share reads the same
  expect(text(show({ ...SHARE_CURVE, chosen: 0.825 }).querySelector(".view-curve-chosen-label"))).toBe("Selected: 82.5\u00a0%");
  rendered!.unmount();
  expect(text(show(SHARE_CURVE).querySelector(".view-curve-chosen-label"))).toBe("Selected: 75\u00a0%");
});

test("the caption about the slope limit shows only when the curve is from before it", () => {
  expect(text(show(HEIGHT_CURVE))).not.toContain("Before the slope limit");
  rendered!.unmount();
  expect(text(show({ ...HEIGHT_CURVE, before_slope_limit: true }))).toContain("Calculated before the slope limit, which removes slightly more volume.");
});

test("the table for screen readers holds every point", () => {
  const container = show(HEIGHT_CURVE);
  const rows = [...container.querySelectorAll(".view-curve-table tbody tr")].map((row) => [...row.children].map((cell) => text(cell)));
  expect(rows).toHaveLength(4);
  expect(rows[1]).toEqual(["6", `50 %`, `60 %`]);
  expect([...container.querySelectorAll(".view-curve-table thead th")].map((cell) => text(cell))).toEqual(["Height, m", "View kept", "Volume kept"]);
  rendered!.unmount();
  const shareRows = [...show(SHARE_CURVE).querySelectorAll(".view-curve-table tbody tr")].map((row) => [...row.children].map((cell) => text(cell)));
  expect(shareRows).toEqual([[`0 %`, `0 %`, `100 %`], [`50 %`, `50 %`, `80 %`], [`100 %`, `100 %`, `20 %`]]);
});

test("a curve of a single point draws no chart", () => {
  const container = show({ ...HEIGHT_CURVE, points: [HEIGHT_CURVE.points[0]] });
  expect(container.querySelector("svg")).toBeNull();
  expect(container.textContent).toBe("");
});
