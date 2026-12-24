import { act } from "react";
import { afterEach, expect, test, vi } from "vitest";
import type { PerformanceSummary } from "../api_client/client";
import { byRole, press, renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { PerformanceChart } from "./PerformanceChart";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

/** A carving that was asked 80 % and keeps 80.2 % with 61.3 % of the volume. */
const CARVING: PerformanceSummary = {
  metric: "sky_component", unit: "%", empty: 33.97, before: 18.42, now: 27.24,
  performance: 0.802, performance_before: 0.542, volume: 0.613, volume_of_received: 0.613, points: 40, asked: 0.8, outcome: "reached",
  curve: {
    chosen_cutoff: 15, includes_slope_limit: true,
    points: [
      { cutoff: 10, performance: 0.9, volume: 0.2 },
      { cutoff: 20, performance: 0.7, volume: 0.8 },
      { cutoff: 40, performance: 0.6, volume: 1 },
    ],
  },
};

type ChartProps = Parameters<typeof PerformanceChart>[0];
function chart(props: Partial<ChartProps> = {}) {
  return <PerformanceChart performance={CARVING} previewShare={null} previewFiguresHold disabled={false} onMove={vi.fn()} onRelease={vi.fn()} {...props} />;
}
function show(props: Partial<ChartProps> = {}) {
  rendered = renderForTest(chart(props));
  return rendered.container;
}
const textsOf = (container: HTMLElement, selector: string) => [...container.querySelectorAll(selector)].map((element) => element.textContent);
const setting = (container: HTMLElement) => byRole(container, "slider", "Selected");
const release = (element: Element, key: string) => act(() => { element.dispatchEvent(new KeyboardEvent("keyup", { key, bubbles: true })); });
/** The shares (0 to 1) an axis is named with, lowest first: "70 %", "85 %", "100 %" gives 0.7, 0.85, 1. */
const ticksOf = (container: HTMLElement, axis: "performance" | "volume") =>
  textsOf(container, `svg .performance-chart-tick-${axis}`).map((label) => Number(label!.replace("\u00a0%", "")) / 100);
/** Where the volume and the performance (0 to 1) fall in the chart, from the axis line, the grid and the ends the axes are named with. */
function placeInChart(container: HTMLElement, volume: number, performance: number) {
  const axis = container.querySelector(".histogram-axis")!, top = container.querySelectorAll(".histogram-grid-line")[2];
  const [left, right, bottom] = ["x1", "x2", "y1"].map((name) => Number(axis.getAttribute(name)));
  const [volumeLow, , volumeHigh] = ticksOf(container, "volume"), [performanceLow, , performanceHigh] = ticksOf(container, "performance");
  return {
    x: left + ((volume - volumeLow) / (volumeHigh - volumeLow)) * (right - left),
    y: bottom - ((performance - performanceLow) / (performanceHigh - performanceLow)) * (bottom - Number(top.getAttribute("y1"))),
  };
}
const centreOf = (container: HTMLElement, selector: string) => {
  const circle = container.querySelector(selector)!;
  return { x: Number(circle.getAttribute("cx")), y: Number(circle.getAttribute("cy")) };
};
function expectAt(place: { x: number; y: number }, wanted: { x: number; y: number }) {
  expect(place.x).toBeCloseTo(wanted.x, 3);
  expect(place.y).toBeCloseTo(wanted.y, 3);
}

test("one line of performance against volume, with the Selected handle as a slider on it", () => {
  const container = show();
  expect(container.querySelectorAll("path")).toHaveLength(1);
  expect(container.querySelector("path")!.getAttribute("d")!.match(/[ML]/g)).toHaveLength(4);        // three candidates and the carving's own point
  // The curve spans 60 to 90 % of performance and 20 to 100 % of volume
  expect(textsOf(container, "svg .performance-chart-tick-performance")).toEqual(["60\u00a0%", "80\u00a0%", "100\u00a0%"]);
  expect(textsOf(container, "svg .performance-chart-tick-volume")).toEqual(["0\u00a0%", "50\u00a0%", "100\u00a0%"]);
  expect(textsOf(container, ".performance-chart-axis-title")).toEqual(["Performance", "Volume"]);
  const slider = setting(container);
  expect(slider.getAttribute("aria-valuetext")).toBe("Performance 80.2\u00a0%, volume 61.3\u00a0%");
  expect(["aria-valuemin", "aria-valuenow", "aria-valuemax"].map((name) => Number(slider.getAttribute(name)))).toEqual([60, 80.2, 90]);
  expect(slider.tabIndex).toBe(0);
  expect(slider.getAttribute("aria-orientation")).toBe("vertical");         // its value is the performance, the vertical axis
  expect(container.querySelector("svg")!.getAttribute("aria-label")).toBe("Performance against volume. Selected: performance 80.2\u00a0%, volume 61.3\u00a0%.");
  expectAt(centreOf(container, ".performance-chart-handle-point"), placeInChart(container, 0.613, 0.802));
  expect(textsOf(container, ".performance-chart-setting-label")).toEqual(["Selected"]);
  expect(container.querySelector(".performance-chart-carving")).toBeNull();
});

/** The Daylight of the example "Tower beside a park": the least carving keeps 78.9 % with 28 % of the volume, so the curve is in one corner of the whole range. */
const TOWER: PerformanceSummary = {
  ...CARVING, performance: 0.789, volume: 0.28, asked: 0.7, outcome: "already_there",
  curve: {
    chosen_cutoff: 40, includes_slope_limit: true,
    points: [{ cutoff: 5, performance: 1, volume: 0.02 }, { cutoff: 20, performance: 0.94, volume: 0.14 }, { cutoff: 40, performance: 0.789, volume: 0.28 }],
  },
};

test("the axes fit the curve, and are named at their ends and their middle", () => {
  const container = show({ performance: TOWER });
  expect(textsOf(container, "svg .performance-chart-tick-volume")).toEqual(["0\u00a0%", "15\u00a0%", "30\u00a0%"]);
  expect(textsOf(container, "svg .performance-chart-tick-performance")).toEqual(["70\u00a0%", "85\u00a0%", "100\u00a0%"]);
  // The setting is at 28 of 30 % along the volume axis, and 8.9 of 30 points up the performance axis
  const axis = container.querySelector(".histogram-axis")!, grid = [...container.querySelectorAll(".histogram-grid-line")];
  const [left, right, bottom] = ["x1", "x2", "y1"].map((name) => Number(axis.getAttribute(name)));
  const top = Number(grid[2].getAttribute("y1"));
  expectAt(centreOf(container, ".performance-chart-handle-point"), { x: left + (0.28 / 0.3) * (right - left), y: bottom - (0.089 / 0.3) * (bottom - top) });
  // The first and the last volume are named inside the axis, so the first does not run under the lowest performance beside it
  expect([...container.querySelectorAll("svg .performance-chart-tick-volume")].map((label) => label.getAttribute("text-anchor"))).toEqual(["start", "middle", "end"]);
  // A grid line for each value named on the performance axis
  expect(grid.map((line) => Number(line.getAttribute("y1")))).toEqual([bottom, (bottom + top) / 2, top]);
});

test("a drag reads the pointer against the fitted volume axis", () => {
  const onMove = vi.fn();
  const container = show({ performance: TOWER, onMove });
  const pointer = pointerOn(container);
  pointer("pointerdown", placeInChart(container, 0.28, 0).x);
  pointer("pointermove", placeInChart(container, 0.14, 0).x);
  expect(onMove.mock.lastCall![0]).toBeCloseTo(0.94);
  pointer("pointermove", placeInChart(container, 0.08, 0).x);          // halfway between 2 and 14 % of the volume
  expect(onMove.mock.lastCall![0]).toBeCloseTo(0.97);
});

test("a curve that is flat, at 100 % throughout or at one volume, is drawn inside the plot", () => {
  const flat = [{ cutoff: 5, performance: 1, volume: 0.1 }, { cutoff: 20, performance: 1, volume: 0.3 }];
  const oneVolume = [{ cutoff: 5, performance: 0.9, volume: 0.3 }, { cutoff: 20, performance: 0.8, volume: 0.3 }];
  for (const points of [flat, oneVolume]) {
    const own = points[points.length - 1];
    const container = show({ performance: { ...TOWER, performance: own.performance, volume: own.volume, curve: { ...TOWER.curve!, points } } });
    const axis = container.querySelector(".histogram-axis")!, top = Number(container.querySelectorAll(".histogram-grid-line")[2].getAttribute("y1"));
    const [left, right, bottom] = ["x1", "x2", "y1"].map((name) => Number(axis.getAttribute(name)));
    const handle = centreOf(container, ".performance-chart-handle-point");
    expect(handle.x).toBeGreaterThanOrEqual(left);
    expect(handle.x).toBeLessThanOrEqual(right);
    expect(handle.y).toBeGreaterThanOrEqual(top);
    expect(handle.y).toBeLessThanOrEqual(bottom);
    expect(container.querySelector("path")!.getAttribute("d")).not.toContain("NaN");
    rendered!.unmount();
  }
  rendered = null;
});

test("a share previewed moves the Selected handle to its place on the line and leaves a dotted mark at the carving's own point", () => {
  const container = show({ previewShare: 0.65 });
  expect(setting(container).getAttribute("aria-valuetext")).toBe("Performance 65.0\u00a0%, volume about 90.0\u00a0%");
  expectAt(centreOf(container, ".performance-chart-handle-point"), placeInChart(container, 0.9, 0.65));
  expectAt(centreOf(container, ".performance-chart-carving"), placeInChart(container, 0.613, 0.802));
  expect(container.querySelector("svg")!.getAttribute("aria-label")).toBe("Performance against volume. Selected: performance 65.0\u00a0%, volume about 90.0\u00a0%.");
});

test("a share previewed on a curve that does not hold keeps its place, and is spoken as set, without a volume", () => {
  const container = show({ previewShare: 0.65, previewFiguresHold: false });
  expectAt(centreOf(container, ".performance-chart-handle-point"), placeInChart(container, 0.9, 0.65));
  expect(setting(container).getAttribute("aria-valuetext")).toBe("Performance 65.0\u00a0%");
  expect(container.querySelector("svg")!.getAttribute("aria-label")).toBe("Performance against volume. Selected: performance 65.0\u00a0%.");
  // Beyond the line it is the share set, not the figure of the line's end; the carving's own figures are spoken in full
  rendered!.rerender(chart({ previewShare: 0.95, previewFiguresHold: false }));
  expect(setting(container).getAttribute("aria-valuetext")).toBe("Performance 95.0\u00a0%");
  rendered!.rerender(chart({ previewFiguresHold: false }));
  expect(setting(container).getAttribute("aria-valuetext")).toBe("Performance 80.2\u00a0%, volume 61.3\u00a0%");
});

test("a share outside what the curve spans rests on the end of the line nearest to it", () => {
  expect(setting(show({ previewShare: 0.3 })).getAttribute("aria-valuetext")).toBe("Performance 60.0\u00a0%, volume about 100.0\u00a0%");
  rendered!.unmount();
  expect(setting(show({ previewShare: 0.99 })).getAttribute("aria-valuetext")).toBe("Performance 90.0\u00a0%, volume about 20.0\u00a0%");
});

test("the arrow keys move the Selected handle along the line and letting go of the key hands the share on", () => {
  const onMove = vi.fn(), onRelease = vi.fn();
  const container = show({ previewShare: 0.65, onMove, onRelease });
  const shareAfter = (key: string) => {
    expect(press(setting(container), key)).toBe(true);          // the page does not scroll
    return onMove.mock.lastCall![0];
  };
  // Up and left are the same way along the line, to more performance; down and right to more volume
  for (const key of ["ArrowUp", "ArrowLeft"]) expect(shareAfter(key)).toBeCloseTo(0.655);
  for (const key of ["ArrowDown", "ArrowRight"]) expect(shareAfter(key)).toBeCloseTo(0.645);
  expect(shareAfter("Home")).toBe(0.9);
  expect(shareAfter("End")).toBe(0.6);
  expect(onRelease).not.toHaveBeenCalled();
  release(setting(container), "End");
  expect(onRelease).toHaveBeenCalledExactlyOnceWith(0.6);
  release(setting(container), "Tab");
  expect(press(setting(container), "a")).toBe(false);
  expect(onRelease).toHaveBeenCalledOnce();
});

test("a key at the end of the line moves nothing and hands nothing on", () => {
  const onMove = vi.fn(), onRelease = vi.fn();
  const container = show({ previewShare: 0.3, onMove, onRelease });
  press(setting(container), "ArrowDown");
  release(setting(container), "ArrowDown");
  expect(onMove).not.toHaveBeenCalled();
  expect(onRelease).not.toHaveBeenCalled();
});

/** Sends pointer events to the handle of a chart drawn at the size of its view box. */
function pointerOn(container: HTMLElement) {
  const handle = container.querySelector<HTMLElement>(".performance-chart-handle")!;
  const [, , width, height] = container.querySelector("svg")!.getAttribute("viewBox")!.split(" ").map(Number);
  vi.spyOn(handle.parentElement!, "getBoundingClientRect").mockReturnValue(DOMRect.fromRect({ x: 0, y: 0, width, height }));
  return (type: string, clientX: number) => act(() => { handle.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientX })); });
}

test("dragging tells the share under the pointer and letting go hands it on once", () => {
  const onMove = vi.fn(), onRelease = vi.fn();
  const container = show({ onMove, onRelease });
  const pointer = pointerOn(container);
  const at = (volume: number) => placeInChart(container, volume, 0).x;
  pointer("pointermove", at(0.9));                 // nothing is held yet
  expect(onMove).not.toHaveBeenCalled();
  pointer("pointerdown", at(0.613));
  pointer("pointermove", at(0.9));                 // halfway between 80 % and 100 % of the volume
  expect(onMove.mock.lastCall![0]).toBeCloseTo(0.65);
  pointer("pointermove", at(0.05));                // past the end of the line
  expect(onMove.mock.lastCall![0]).toBe(0.9);
  expect(onRelease).not.toHaveBeenCalled();
  pointer("pointerup", at(0.05));
  expect(onRelease).toHaveBeenCalledExactlyOnceWith(0.9);
  pointer("pointerup", at(0.05));
  pointer("pointermove", at(0.5));
  expect(onRelease).toHaveBeenCalledOnce();
  expect(onMove).toHaveBeenCalledTimes(2);
  // Pressed and let go without a move: nothing was set
  pointer("pointerdown", at(0.613));
  pointer("pointerup", at(0.613));
  expect(onRelease).toHaveBeenCalledOnce();
});

test("a disabled chart has no slider to move", () => {
  const onMove = vi.fn(), onRelease = vi.fn();
  const container = show({ disabled: true, onMove, onRelease });
  expect(container.querySelector('[role="slider"]')).toBeNull();
  expect(container.querySelector(".performance-chart-handle-point")).not.toBeNull();         // where the setting stands is still shown
  const handle = container.querySelector<HTMLElement>(".performance-chart-handle")!;
  expect(handle.tabIndex).toBe(-1);
  const pointer = pointerOn(container);
  pointer("pointerdown", 100);
  pointer("pointermove", 120);
  pointer("pointerup", 120);
  press(handle, "ArrowUp");
  release(handle, "ArrowUp");
  expect(onMove).not.toHaveBeenCalled();
  expect(onRelease).not.toHaveBeenCalled();
});

test("a chart disabled while the Selected handle is dragged still hands the share on when it is let go", () => {
  const onRelease = vi.fn();
  const container = show({ onRelease });
  const pointer = pointerOn(container);
  pointer("pointerdown", 100);
  pointer("pointermove", placeInChart(container, 0.9, 0).x);
  rendered!.rerender(chart({ onRelease, disabled: true }));
  pointer("pointerup", 100);
  expect(onRelease).toHaveBeenCalledOnce();
  expect(onRelease.mock.lastCall![0]).toBeCloseTo(0.65);
});

test("a curve of fewer than two points draws nothing", () => {
  const curve = CARVING.curve!;
  for (const drawn of [null, { ...curve, points: [] }, { ...curve, points: curve.points.slice(0, 1) }]) {
    expect(show({ performance: { ...CARVING, curve: drawn } }).innerHTML).toBe("");
    rendered!.unmount();
  }
  rendered = null;
});

test("the table for screen readers has the columns Volume and Performance", () => {
  const container = show();
  expect(textsOf(container, "thead th")).toEqual(["Volume", "Performance"]);
  expect([...container.querySelectorAll("tbody tr")].map((row) => [...row.children].map((cell) => cell.textContent))).toEqual([
    ["20.0\u00a0%", "90.0\u00a0%"], ["61.3\u00a0%", "80.2\u00a0%"], ["80.0\u00a0%", "70.0\u00a0%"], ["100.0\u00a0%", "60.0\u00a0%"],
  ]);
});

test("a curve from before the slope limit says so", () => {
  const note = "Calculated before the slope limit, which removes slightly more volume.";
  expect(show().textContent).not.toContain(note);
  rendered!.unmount();
  expect(show({ performance: { ...CARVING, curve: { ...CARVING.curve!, includes_slope_limit: false } } }).textContent).toContain(note);
});

test("a press on the handle that moves the pointer by less than three pixels moves nothing and hands nothing on", () => {
  // The handle stands at the share reached (80.2 %), not the share required (80 %): a press alone must not replace one by the other
  const onMove = vi.fn(), onRelease = vi.fn();
  const container = show({ onMove, onRelease });
  const pointer = pointerOn(container);
  const pressed = placeInChart(container, 0.613, 0).x;
  pointer("pointerdown", pressed);
  pointer("pointermove", pressed + 1);
  pointer("pointermove", pressed - 2);
  pointer("pointerup", pressed - 2);
  expect(onMove).not.toHaveBeenCalled();
  expect(onRelease).not.toHaveBeenCalled();
  // Once the pointer has travelled further the handle follows it, also back to where it was pressed
  pointer("pointerdown", pressed);
  pointer("pointermove", pressed + 10);
  pointer("pointermove", pressed + 1);
  expect(onMove).toHaveBeenCalledTimes(2);
  pointer("pointerup", pressed + 1);
  expect(onRelease).toHaveBeenCalledOnce();
});

test("a share previewed that no cut reaches is spoken as the most a cut gives, not rounded up to the share", () => {
  const most = { ...CARVING, curve: { ...CARVING.curve!, points: [{ cutoff: 10, performance: 0.9997, volume: 0.2 }, ...CARVING.curve!.points.slice(1)] } };
  expect(setting(show({ performance: most, previewShare: 1 })).getAttribute("aria-valuetext")).toBe("Performance 99.97\u00a0%, volume about 20.0\u00a0%");
});
