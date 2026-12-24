import { afterEach, expect, test, vi } from "vitest";
import type { PerformanceSummary } from "../api_client/client";
import { click, renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { PerformanceResults } from "./PerformanceResults";
import type { VolumeFigures } from "./volume_figures";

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
// The volume of the same carving, from the voxel counts of the run summary
const TOWER_VOLUME: VolumeFigures = { volume: 0.694, volumeOfReceived: 0.618, parts: { kept: 0.694, removedByRule: 0.306, removedBySlopeLimit: 0, removedByEarlierCriteria: 0 } };
const SENTENCE = "What reaches the test surfaces, as a share of what they would receive with the site empty.";

function show(props: Partial<Parameters<typeof PerformanceResults>[0]> = {}) {
  rendered = renderForTest((
    <PerformanceResults performance={TOWER} volume={TOWER_VOLUME} first last previewShare={null} previewFiguresHold chartDisabled={false} onMove={vi.fn()} onRelease={vi.fn()} {...props} />
  ));
  return rendered.container;
}
const rowsOf = (container: HTMLElement) => [...container.querySelectorAll<HTMLElement>(".result-row")];
/** The figure of a row and the notes under it, in order. */
const textsOf = (row: HTMLElement) => [...row.querySelectorAll(".result-row-figure, .result-row-note")].map((part) => part.textContent);
const performanceTexts = (performance: Partial<PerformanceSummary>) => {
  const texts = textsOf(rowsOf(show({ performance: { ...TOWER, ...performance } }))[0]).slice(0, 2);
  rendered!.unmount();
  rendered = null;
  return texts;
};
function helpOf(container: HTMLElement) {
  click(container.querySelector('button[aria-label="About performance"]')!);
  const help = container.querySelector('[role="tooltip"]')!.textContent;
  rendered!.unmount();
  rendered = null;
  return help;
}

test("shows the performance and the volume under the heading, then the chart", () => {
  const container = show();
  expect(container.querySelector("h3")!.textContent).toBe("With current settings");
  const [performanceRow, volumeRow] = rowsOf(container);
  expect(performanceRow.querySelector(".result-row-name")!.textContent).toBe("Performance");
  expect(textsOf(performanceRow)).toEqual(["70.8\u00a0%", "Required 70\u00a0%", "54.2\u00a0% before carving"]);
  expect(volumeRow.querySelector(".result-row-name")!.textContent).toBe("Volume");
  expect(textsOf(volumeRow)).toEqual(["69.4\u00a0%", "of the maximum volume"]);
  expect(container.querySelector(".performance-chart svg")).not.toBeNull();
});

test("the large figure is the share reached, and the note under it the share required", () => {
  expect(performanceTexts({ asked: 0.8, performance: 0.802 })).toEqual(["80.2\u00a0%", "Required 80\u00a0%"]);
  // The share required as the number field shows it, without a trailing zero; the share reached always with one decimal
  expect(performanceTexts({ asked: 0.825, performance: 0.83 })).toEqual(["83.0\u00a0%", "Required 82.5\u00a0%"]);
});

test("a share already there says so", () => {
  expect(performanceTexts({ asked: 0.7, performance: 0.857, outcome: "already_there" })).toEqual(["85.7\u00a0%", "Required 70\u00a0%, already there"]);
});

test("a share no cut reaches says that the figure is the most a cut gives", () => {
  expect(performanceTexts({ asked: 0.95, performance: 0.903, outcome: "not_reached" }))
    .toEqual(["90.3\u00a0%", "Required 95\u00a0%, not reached: this is the most a cut gives"]);
});

test("the most a cut gives reads below the share required, with as many more decimals as that takes", () => {
  for (const [performance, text] of [[0.7997, "79.97"], [0.79996, "79.996"], [0.7994, "79.9"]] as const) {
    expect(performanceTexts({ asked: 0.8, performance, outcome: "not_reached" })[0]).toBe(`${text}\u00a0%`);
  }
});

test("a cutoff from the config shows the share reached and names no share required", () => {
  for (const asked of [null, undefined]) {
    expect(performanceTexts({ asked, outcome: null })).toEqual(["70.8\u00a0%", "54.2\u00a0% before carving"]);
  }
});

test("the volume row is drawn from the run summary's voxel counts, for a later criterion with what the earlier ones left", () => {
  const laterVolume: VolumeFigures = { volume: 0.28, volumeOfReceived: 0.766, parts: { kept: 0.28, removedByRule: 0, removedBySlopeLimit: 0.086, removedByEarlierCriteria: 0.634 } };
  const volumeRow = rowsOf(show({ first: false, volume: laterVolume }))[1];
  expect(textsOf(volumeRow)).toEqual(["28.0\u00a0%", "of the maximum volume; 76.6\u00a0% of what the earlier criteria left"]);
  expect(volumeRow.querySelector(".volume-bar")!.getAttribute("aria-label")).toBe("Of the maximum volume: kept 28.0\u00a0%, slope limit 8.6\u00a0%, earlier criteria 63.4\u00a0%.");
});

test("without volume figures there is no volume row", () => {
  const rows = rowsOf(show({ volume: null }));
  expect(rows.map((row) => row.querySelector(".result-row-name")!.textContent)).toEqual(["Performance"]);
});

test("the help of Performance says what it is, with the measure as Simulate names it once that is known", () => {
  expect(helpOf(show({ metricName: "Overcast sky component" }))).toBe(`${SENTENCE} Measure in Simulate: Overcast sky component.`);
  expect(helpOf(show())).toBe(SENTENCE);
});

test("the help says that later criteria can only raise the performance, for a criterion that is not the last", () => {
  expect(helpOf(show({ last: false }))).toBe(`${SENTENCE} Later criteria can only raise it.`);
  expect(helpOf(show({ last: false, metricName: "Overcast sky component" }))).toBe(`${SENTENCE} Later criteria can only raise it. Measure in Simulate: Overcast sky component.`);
  // Not said in the panel itself
  expect(show({ last: false }).textContent).not.toContain("Later criteria");
});

test("a run without a curve shows the figures and no chart", () => {
  const container = show({ performance: { ...TOWER, curve: null } });
  expect(rowsOf(container)[0].querySelector(".result-row-figure")!.textContent).toBe("70.8\u00a0%");
  expect(container.querySelector(".performance-chart")).toBeNull();
});

test("the chart shows the share previewed, and is locked with the step", () => {
  expect(show({ previewShare: 0.6 }).querySelector(".performance-chart-carving")).not.toBeNull();
  rendered!.unmount();
  expect(show({ chartDisabled: true }).querySelector('[role="slider"]')).toBeNull();
});
