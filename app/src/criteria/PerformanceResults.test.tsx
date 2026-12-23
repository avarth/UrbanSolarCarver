import { afterEach, expect, test, vi } from "vitest";
import type { PerformanceSummary } from "../api_client/client";
import { click, renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { PerformanceResults } from "./PerformanceResults";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const TOWER: PerformanceSummary = {
  metric: "sky_component", unit: "%", empty: 33.97, before: 18.42, now: 24.05,
  performance: 0.708, performance_before: 0.542, volume: 0.694, volume_of_received: 0.618, points: 32329, asked: 0.7, outcome: "reached",
  curve: {
    chosen_cutoff: 20, includes_slope_limit: true,
    points: [
      { cutoff: 10, performance: 0.85, volume: 0.4 },
      { cutoff: 20, performance: 0.708, volume: 0.694 },
      { cutoff: 40, performance: 0.55, volume: 0.98 },
    ],
  },
};
const LATER_CRITERIA = "Later criteria can only raise this.";

function show(props: Partial<Parameters<typeof PerformanceResults>[0]> = {}) {
  rendered = renderForTest((
    <PerformanceResults performance={TOWER} first last previewShare={null} previewFiguresHold chartDisabled={false} onMove={vi.fn()} onRelease={vi.fn()} {...props} />
  ));
  return rendered.container;
}
const rowsOf = (container: HTMLElement) => [...container.querySelectorAll<HTMLElement>(".performance-row")];
/** The figure of a row and what is said of it, in order. */
const textsOf = (row: HTMLElement) => [...row.querySelectorAll(".performance-row-figure, .performance-row-asked, .performance-row-note")].map((part) => part.textContent);
const performanceTexts = (performance: Partial<PerformanceSummary>) => {
  const texts = textsOf(rowsOf(show({ performance: { ...TOWER, ...performance } }))[0]).slice(0, 2);
  rendered!.unmount();
  rendered = null;
  return texts;
};
function helpOf(container: HTMLElement) {
  click(container.querySelector('button[aria-label="About performance"]')!);
  return container.querySelector('[role="tooltip"]')!.textContent;
}

test("shows the two rows under the heading", () => {
  const container = show();
  expect(container.querySelector("h3")!.textContent).toBe("With current settings");
  expect(textsOf(rowsOf(container)[0])).toEqual(["70\u00a0%", "asked; 70.8\u00a0% reached", "of what an empty site gives the test surfaces; 54.2\u00a0% before carving"]);
  expect(container.textContent).toContain("Volume69.4\u00a0%of the maximum volume");
  expect(container.textContent).not.toContain("earlier criteria");
  expect(container.textContent).not.toContain(LATER_CRITERIA);
  expect(container.querySelector("svg")).not.toBeNull();
});

test("the row reads the share asked and reached", () => {
  expect(performanceTexts({ asked: 0.8, performance: 0.802 })).toEqual(["80\u00a0%", "asked; 80.2\u00a0% reached"]);
  // The share asked as the number field shows it, without a trailing zero; the share reached always with one decimal
  expect(performanceTexts({ asked: 0.825, performance: 0.83 })).toEqual(["82.5\u00a0%", "asked; 83.0\u00a0% reached"]);
});

test("a share already there says so", () => {
  expect(performanceTexts({ asked: 0.7, performance: 0.857, outcome: "already_there" })).toEqual(["70\u00a0%", "asked; 85.7\u00a0% already there"]);
});

test("a share no cut reaches says the most a cut gives", () => {
  expect(performanceTexts({ asked: 0.95, performance: 0.903, outcome: "not_reached" })).toEqual(["95\u00a0%", "asked; 90.3\u00a0% is the most a cut gives"]);
});

test("the most a cut gives reads below the share asked, with as many more decimals as that takes", () => {
  for (const [performance, text] of [[0.7997, "79.97"], [0.79996, "79.996"], [0.7994, "79.9"]] as const) {
    expect(performanceTexts({ asked: 0.8, performance, outcome: "not_reached" })).toEqual(["80\u00a0%", `asked; ${text}\u00a0% is the most a cut gives`]);
  }
});

test("a cutoff from the config shows the share reached alone", () => {
  for (const asked of [null, undefined]) {
    expect(performanceTexts({ asked, outcome: null })).toEqual(["70.8\u00a0%", "of what an empty site gives the test surfaces; 54.2\u00a0% before carving"]);
  }
});

test("the slope limit's part is under the volume when it took something", () => {
  const volumeTexts = (slopeLimitVolume: number | null | undefined) => {
    const texts = textsOf(rowsOf(show({ performance: { ...TOWER, slope_limit_volume: slopeLimitVolume } }))[1]);
    rendered!.unmount();
    rendered = null;
    return texts;
  };
  expect(volumeTexts(0.021)).toEqual(["69.4\u00a0%", "of the maximum volume", "The slope limit took 2.1\u00a0% of it."]);
  for (const nothing of [0, 0.0004, null, undefined]) expect(volumeTexts(nothing)).toEqual(["69.4\u00a0%", "of the maximum volume"]);
});

test("the slope limit's part in a later criterion names what it is a share of", () => {
  const volumeRow = rowsOf(show({ first: false, performance: { ...TOWER, slope_limit_volume: 0.086 } }))[1];
  expect(textsOf(volumeRow)).toEqual(["69.4\u00a0%", "of the maximum volume; 61.8\u00a0% of what the earlier criteria left", "The slope limit took 8.6\u00a0% of the maximum volume."]);
});

test("adds what the earlier criteria left for a criterion that is not the first", () => {
  expect(show({ first: false }).textContent).toContain("Volume69.4\u00a0%of the maximum volume; 61.8\u00a0% of what the earlier criteria left");
});

test("says under the performance that later criteria can only raise it for a criterion that is not the last", () => {
  const [performanceRow, volumeRow] = show({ last: false }).querySelectorAll(".performance-row");
  expect(performanceRow.textContent).toContain(LATER_CRITERIA);
  expect(volumeRow.textContent).not.toContain(LATER_CRITERIA);
});

test("the help of Performance says what it is, with the measure as Simulate names it once that is known", () => {
  const sentence = "What reaches the test surfaces, as a share of what they would receive with the site empty.";
  expect(helpOf(show({ metricName: "Overcast sky component" }))).toBe(`${sentence} Measure in Simulate: Overcast sky component.`);
  rendered!.unmount();
  expect(helpOf(show())).toBe(sentence);
});

test("a run without a curve shows the figures and no chart", () => {
  const container = show({ performance: { ...TOWER, curve: null } });
  expect(container.textContent).toContain("70.8\u00a0% reached");
  expect(container.querySelector("svg")).toBeNull();
});

test("the chart shows the share previewed, and is locked with the step", () => {
  expect(show({ previewShare: 0.6 }).querySelector(".performance-chart-carving")).not.toBeNull();
  rendered!.unmount();
  expect(show({ chartDisabled: true }).querySelector('[role="slider"]')).toBeNull();
});
