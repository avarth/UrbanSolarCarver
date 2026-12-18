import { expect, test } from "vitest";
import { barsChart, columnsChart, curvesChart, optionsChart, skyChart, spreadOf, tickStep } from "./report_charts";

const drawn = (svg: string) => new DOMParser().parseFromString(svg, "image/svg+xml");
const textsOf = (svg: string) => [...drawn(svg).querySelectorAll("text")].map((each) => each.textContent);

test("each chart is a well-formed drawing with finite numbers, and its names are escaped", () => {
  const charts = [
    barsChart("a & b", [{ label: "<Roofs>", parts: [{ value: 2, colour: "#111111" }, { value: 0, colour: "#222222" }], figure: "2" }]),
    barsChart("empty", [{ label: "none", parts: [{ value: 0, colour: "#111111" }], figure: "0" }]),
    columnsChart({ name: "c", bins: [{ lower: 0, upper: 1, parts: [3, 1] }, { lower: 1, upper: 2, parts: [0, 0] }], colours: ["#111111", "#222222"], axis: "h", countAxis: "m³",
                   mark: { at: 1, label: "Cutoff" } }),
    curvesChart({ name: "v", places: [0, 50, 100], series: [{ name: "View", colour: "#111111", shares: [1, 0.5, 0] }], axis: "%", mark: { at: 50, label: "Chosen" } }),
    optionsChart("o", [{ name: "Vertical", figure: "900", footprintM2: 180, heightM: 15, storeys: 5, current: true }], "Built"),
    skyChart("s", { directions: [[0, 0, 1], [0, 1, 0.2]], weights: [1, 0] }, 0, ["N", "E", "S", "W"]),
  ];
  for (const chart of charts) {
    expect(drawn(chart).querySelector("parsererror")).toBeNull();
    expect(chart).not.toMatch(/NaN|Infinity/);
  }
  expect(textsOf(charts[0])).toContain("<Roofs>");
});

test("bars share one scale; long names go above their bar", () => {
  const rows = [{ label: "Maximum volume", parts: [{ value: 100, colour: "#111111" }], figure: "100" }, { label: "After", parts: [{ value: 50, colour: "#111111" }], figure: "50" }];
  const widths = [...drawn(barsChart("v", rows, { labelsAbove: true })).querySelectorAll("rect")].map((bar) => Number(bar.getAttribute("width")));
  expect(widths[0] / widths[1]).toBeCloseTo(2, 1);
  const [label] = [...drawn(barsChart("v", rows, { labelsAbove: true })).querySelectorAll("text")];
  expect(Number(label.getAttribute("x"))).toBe(0);
});

test("the spread of values as shares of them, those beyond the top in the last step; round steps on the axes", () => {
  expect(spreadOf(Float32Array.from([0, 1, 3, 9]), 0, 4, 4)).toEqual([0.25, 0.25, 0, 0.5]);
  expect(tickStep(1500, 4)).toBe(500);
});
