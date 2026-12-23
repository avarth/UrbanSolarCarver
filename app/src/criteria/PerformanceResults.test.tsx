import { afterEach, expect, test } from "vitest";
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
  performance: 0.708, performance_before: 0.542, volume: 0.694, volume_of_received: 0.618, points: 32329,
  curve: {
    chosen_cutoff: 20, includes_slope_limit: true,
    points: [
      { cutoff: 10, carve_amount: 0.8, performance: 0.85, volume: 0.4 },
      { cutoff: 20, carve_amount: 0.5, performance: 0.708, volume: 0.694 },
      { cutoff: 40, carve_amount: 0, performance: 0.55, volume: 0.98 },
    ],
  },
};
const LATER_CRITERIA = "Later criteria can only raise this.";

function show(props: Partial<Parameters<typeof PerformanceResults>[0]> = {}) {
  rendered = renderForTest(<PerformanceResults performance={TOWER} first last previewCarveAmount={null} {...props} />);
  return rendered.container;
}
function helpOf(container: HTMLElement) {
  click(container.querySelector('button[aria-label="About performance"]')!);
  return container.querySelector('[role="tooltip"]')!.textContent;
}

test("shows the two rows under the heading", () => {
  const container = show();
  expect(container.querySelector("h3")!.textContent).toBe("With current settings");
  expect(container.textContent).toContain("Performance70.8\u00a0%of what an empty site gives the test surfaces; 54.2\u00a0% before carving");
  expect(container.textContent).toContain("Volume69.4\u00a0%of the maximum volume");
  expect(container.textContent).not.toContain("earlier criteria");
  expect(container.textContent).not.toContain(LATER_CRITERIA);
  expect(container.querySelector("svg")).not.toBeNull();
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
  expect(container.textContent).toContain("Performance70.8\u00a0%");
  expect(container.querySelector("svg")).toBeNull();
});

test("the chart marks the carve amount previewed", () => {
  expect(show({ previewCarveAmount: 0.25 }).querySelector(".performance-chart-preview")).not.toBeNull();
});
