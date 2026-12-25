import { expect, test } from "vitest";
import { barsChart, chainCharts, columnsChart, curvesChart, optionsChart, orientationChart, skyChart, tickStep, type ChainStep, type ChainVolume } from "./report_charts";

const drawn = (svg: string) => new DOMParser().parseFromString(svg, "image/svg+xml");
const textsOf = (svg: string) => [...drawn(svg).querySelectorAll("text")].map((each) => each.textContent);
const heightOfDrawing = (svg: string) => Number(drawn(svg).documentElement.getAttribute("viewBox")!.split(" ")[3]);
/** The drawing of a chain short enough for one drawing. */
function chainChart(name: string, start: ChainVolume, steps: ChainStep[], end: ChainVolume | null, headings: { inputs: string; outputs: string }): string {
  const drawings = chainCharts({ first: name, continued: `${name}, continued` }, start, steps, end, headings);
  expect(drawings).toHaveLength(1);
  return drawings[0];
}

test("each chart is a well-formed drawing with finite numbers, and its names are escaped", () => {
  const charts = [
    barsChart("a & b", [{ label: "<Roofs>", parts: [{ value: 2, colour: "#111111" }, { value: 0, colour: "#222222" }], figure: "2" }]),
    barsChart("empty", [{ label: "none", parts: [{ value: 0, colour: "#111111" }], figure: "0" }]),
    columnsChart({ name: "c", bins: [{ lower: 0, upper: 1, parts: [3, 1] }, { lower: 1, upper: 2, parts: [0, 0] }], colours: ["#111111", "#222222"], axis: "h", countAxis: "m³",
                   mark: { at: 1, label: "Cutoff" } }),
    curvesChart({ name: "v", places: [0, 50, 100], series: [{ name: "View", colour: "#111111", shares: [1, 0.5, 0] }], axis: "%", mark: { at: 50, label: "Chosen" } }),
    optionsChart("o", [{ name: "Vertical", figure: "900", footprintM2: 180, heightM: 15, storeys: 5, current: true }], "Built"),
    orientationChart("f", { up: { colour: "#fcfdbf", figure: "1" }, around: [{ colour: "#000004", figure: "2" }, ...Array(7).fill(null)], compass: ["N", "NE", "E", "SE", "S", "SW", "W", "NW"] }),
    skyChart("s", { directions: [[0, 0, 1], [0, 1, 0.2]], weights: [1, 0] }, 0, ["N", "E", "S", "W"]),
    chainChart("a & b", START, [{ ...SUN, name: "<Park> & sun" }], END, HEADINGS),
  ];
  for (const chart of charts) {
    expect(drawn(chart).querySelector("parsererror")).toBeNull();
    expect(chart).not.toMatch(/NaN|Infinity|undefined/);
  }
  expect(textsOf(charts[0])).toContain("<Roofs>");
  expect(textsOf(charts.at(-1)!)).toContain("<Park> & sun");
});

test("bars share one scale; long names go above their bar", () => {
  const rows = [{ label: "Maximum volume", parts: [{ value: 100, colour: "#111111" }], figure: "100" }, { label: "After", parts: [{ value: 50, colour: "#111111" }], figure: "50" }];
  const widths = [...drawn(barsChart("v", rows, { labelsAbove: true })).querySelectorAll("rect")].map((bar) => Number(bar.getAttribute("width")));
  expect(widths[0] / widths[1]).toBeCloseTo(2, 1);
  const [label] = [...drawn(barsChart("v", rows, { labelsAbove: true })).querySelectorAll("text")];
  expect(Number(label.getAttribute("x"))).toBe(0);
});

test("an orientation chart has the flat surfaces in the centre and north on top, light text on dark cells, and no figure where nothing faces", () => {
  const chart = drawn(orientationChart("f", { up: { colour: "#fcfdbf", figure: "up" }, around: [{ colour: "#000004", figure: "north" }, ...Array(7).fill(null)],
                                              compass: ["N", "NE", "E", "SE", "S", "SW", "W", "NW"] }));
  expect(chart.querySelectorAll("polygon")).toHaveLength(9);
  const textOf = (words: string) => [...chart.querySelectorAll("text")].find((each) => each.textContent === words)!;
  expect(textOf("up").getAttribute("x")).toBe("155");
  expect(Number(textOf("north").getAttribute("y"))).toBeLessThan(Number(textOf("up").getAttribute("y")));
  expect(textOf("north").getAttribute("style")).toContain("#ffffff");
  expect(textOf("up").getAttribute("style")).not.toContain("#ffffff");
  expect(chart.querySelectorAll("text")).toHaveLength(10);
});

test("round steps on the axes", () => {
  expect(tickStep(1500, 4)).toBe(500);
});

const START = { title: "Maximum volume", lines: ["2 592 512 m³"] }, END = { title: "Carved envelope", lines: ["725 984 m³", "28 % of the maximum volume"] };
const HEADINGS = { inputs: "Set for the criterion", outputs: "After the criterion" };
const SUN: ChainStep = {
  name: "Winter sun on the park", mode: "Sun hours", colour: "#8080e0",
  inputs: [{ text: "Cutoff 0 m²·h" }, { text: "Park", muted: true }, { text: "21 Dec, 9 to 15 h", muted: true }],
  outputs: [{ text: "1 811 560 m³", strong: true }, { text: "70 % of the maximum volume", muted: true }],
};
const DAYLIGHT: ChainStep = {
  name: "Daylight of the facades around the block", mode: "Daylight", colour: "#d05030",
  inputs: [{ text: "Performance to keep 70 %" }, { text: "facades_around_the_block", muted: true }],
  outputs: [{ text: "725 984 m³", strong: true }, { text: "28 % of the maximum volume", muted: true }, { text: "Performance 78.9 %" }],
};
const placeOf = (chart: Document, words: string) => {
  const found = [...chart.querySelectorAll("text")].find((each) => each.textContent === words);
  if (found === undefined) throw new Error(`no text "${words}" in the chart`);
  return { x: Number(found.getAttribute("x")), y: Number(found.getAttribute("y")) };
};

test("a chain chart goes down from the maximum volume through each criterion to the envelope", () => {
  const chart = drawn(chainChart("chain", START, [SUN, DAYLIGHT], END, HEADINGS));
  const down = ["Maximum volume", "Winter sun on the park", "Daylight of the facades", "Carved envelope"].map((words) => placeOf(chart, words).y);
  expect(down).toEqual([...down].sort((one, other) => one - other));
  expect(new Set(down).size).toBe(4);
  // One arrow into each criterion and into the envelope, and one from what is set and one to what it gives, for each criterion
  expect(chart.querySelectorAll("polygon")).toHaveLength(3 + 4);
});

test("each criterion of a chain chart has what is set for it before it and what its carving gives after it, on its own row", () => {
  const chart = drawn(chainChart("chain", START, [SUN, DAYLIGHT], END, HEADINGS));
  const set = placeOf(chart, "Performance to keep 70 %"), criterion = placeOf(chart, "Daylight"), gives = placeOf(chart, "Performance 78.9 %");
  expect(set.x).toBeLessThan(criterion.x);
  expect(criterion.x).toBeLessThan(gives.x);
  expect(Math.abs(set.y - gives.y)).toBeLessThan(40);
  expect(placeOf(chart, "Cutoff 0 m²·h").y).toBeLessThan(set.y - 40);
  // The two columns are named over the first criterion
  expect(placeOf(chart, "Set for the criterion").x).toBe(placeOf(chart, "Cutoff 0 m²·h").x - 10);
  expect(placeOf(chart, "After the criterion").y).toBeLessThan(placeOf(chart, "1 811 560 m³").y);
  expect(textsOf(chainChart("chain", START, [SUN], END, HEADINGS)).filter((words) => words === "Set for the criterion")).toHaveLength(1);
});

test("a long name in a chain chart takes two lines; what does not fit is cut, and the box's title has it whole", () => {
  const long = "Daylight of the facades around the block and of the school on the far side of the avenue";
  const chart = drawn(chainChart("chain", START, [{ ...DAYLIGHT, name: long, mode: "Its mode" }], END, HEADINGS));
  const lines = [...chart.querySelectorAll("text")].map((each) => each.textContent!).filter((words) => long.startsWith(words.replace(/…$/, "").slice(0, 12)) || words.endsWith("…"));
  expect(lines).toHaveLength(2);
  expect(lines[1].endsWith("…")).toBe(true);
  expect(lines.every((words) => words.length <= 28)).toBe(true);
  expect([...chart.querySelectorAll("title")].map((each) => each.textContent)).toContain(`${long}, Its mode`);
  // A name that fits in two lines is whole
  expect(textsOf(chainChart("chain", START, [DAYLIGHT], END, HEADINGS))).toEqual(expect.arrayContaining(["Daylight of the facades", "around the block"]));
});

test("a chain chart without an envelope ends at the last criterion", () => {
  const chart = drawn(chainChart("chain", START, [SUN, DAYLIGHT], null, HEADINGS));
  expect(textsOf(chainChart("chain", START, [SUN, DAYLIGHT], null, HEADINGS))).not.toContain("Carved envelope");
  expect(chart.querySelectorAll("polygon")).toHaveLength(2 + 4);
  const height = Number(chart.documentElement.getAttribute("viewBox")!.split(" ")[3]);
  const withEnvelope = Number(drawn(chainChart("chain", START, [SUN, DAYLIGHT], END, HEADINGS)).documentElement.getAttribute("viewBox")!.split(" ")[3]);
  expect(height).toBeLessThan(withEnvelope);
});

test("a long line beside a criterion takes a second line in place of being cut, and a row that needs more than three lines is taller", () => {
  const angle: ChainStep = {
    name: "Slant planes", mode: "Angle rule", colour: "#c04080",
    inputs: [{ text: "Removes everything above the planes" }, { text: "far_sides_of_the_streets", muted: true }, { text: "56.31 °", muted: true }],
    outputs: [{ text: "573 760 m³", strong: true }],
  };
  const chart = chainChart("chain", START, [angle], null, HEADINGS);
  expect(textsOf(chart)).toEqual(expect.arrayContaining(["Removes everything above", "the planes"]));
  expect(textsOf(chart).some((words) => words.endsWith("…"))).toBe(false);
  const heightOf = (steps: ChainStep[]) => Number(drawn(chainChart("chain", START, steps, null, HEADINGS)).documentElement.getAttribute("viewBox")!.split(" ")[3]);
  expect(heightOf([angle])).toBeGreaterThan(heightOf([SUN]));
  // The three boxes of a row are of one height, and the next row starts under them
  const boxes = [...drawn(chainChart("chain", START, [angle, SUN], null, HEADINGS)).querySelectorAll("rect[stroke]")];
  const heights = boxes.slice(1, 4).map((box) => Number(box.getAttribute("height")));
  expect(new Set(heights).size).toBe(1);
  expect(Number(boxes[4].getAttribute("y"))).toBeGreaterThan(Number(boxes[1].getAttribute("y")) + heights[0]);
});

test("a text cut for its box is cut between letters, never inside an emoji, so the drawing can still be made a picture", () => {
  // The Word file draws each chart as a picture from its text (encodeURIComponent), which refuses half an emoji
  const chart = chainChart("chain", START, [{ ...SUN, name: "🌞".repeat(40) }], END, HEADINGS);
  expect(() => encodeURIComponent(chart)).not.toThrow();
  // Each of its two lines holds 13 whole emoji: one counts as two letters, about the room it takes
  expect(textsOf(chart)).toEqual(expect.arrayContaining(["🌞".repeat(13), `${"🌞".repeat(13)}…`]));
});

test("a long list of test surfaces beside a criterion takes the lines it needs: only a criterion's name is cut", () => {
  // A printed report and the Word file do not show a box's title, so what is cut there is lost
  const names = ["surface_a", "surface_b", "surface_c", "surface_d", "surface_e", "surface_f", "surface_g"];
  const listed = `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
  const withSurfaces: ChainStep = { ...SUN, inputs: [{ text: "Cutoff 0 m²·h" }, { text: listed, muted: true }, { text: "21 Dec, 9 to 15 h", muted: true }] };
  const chart = chainChart("chain", START, [withSurfaces], null, HEADINGS);
  expect(textsOf(chart).some((words) => words!.endsWith("…"))).toBe(false);
  const lines = [...drawn(chart).querySelectorAll("text.muted")].map((each) => each.textContent!).filter((words) => words.includes("surface_"));
  expect(lines.join(" ")).toBe(listed);
  expect(lines.length).toBeGreaterThan(2);
  // The row is as high as its lines need
  const heightOf = (steps: ChainStep[]) => heightOfDrawing(chainChart("chain", START, steps, null, HEADINGS));
  expect(heightOf([withSurfaces])).toBeGreaterThan(heightOf([SUN]));
});

const NAMES = { first: "chain", continued: "chain, continued" };
const criteriaNamed = (count: number): ChainStep[] => Array.from({ length: count }, (_, index) => ({ ...SUN, name: `Criterion ${index + 1}` }));
const criteriaIn = (svg: string) => textsOf(svg).filter((words) => /^Criterion \d+$/.test(words!));

test("a chain too long for one page goes on in a further drawing, with an arrow out of one and into the next", () => {
  const drawings = chainCharts(NAMES, START, criteriaNamed(12), END, HEADINGS);
  expect(drawings.map((each) => drawn(each).documentElement.getAttribute("aria-label"))).toEqual(["chain", "chain, continued"]);
  // A drawing is 720 wide: 800 high is what a page of the Word file holds beside the heading and the caption
  expect(drawings.map(heightOfDrawing).every((height) => height <= 800)).toBe(true);
  // Every criterion once, in order: seven after the maximum volume, five before the envelope
  expect(drawings.map((each) => criteriaIn(each).length)).toEqual([7, 5]);
  expect(drawings.flatMap(criteriaIn)).toEqual(criteriaNamed(12).map(({ name }) => name));
  expect(textsOf(drawings[0])).toContain("Maximum volume");
  expect(textsOf(drawings[0])).not.toContain("Carved envelope");
  expect(textsOf(drawings[1])).toContain("Carved envelope");
  // The two columns are named in each drawing
  for (const each of drawings) expect(textsOf(each).filter((words) => words === "Set for the criterion")).toHaveLength(1);
  // Arrows of the first drawing: into each criterion, from what is set and to what it gives for each, and one that leads on at the foot.
  // Of the second: one that leads in at the top, between its criteria, into the envelope, and the two beside each criterion
  expect(drawn(drawings[0]).querySelectorAll("polygon")).toHaveLength(7 + 2 * 7 + 1);
  expect(drawn(drawings[1]).querySelectorAll("polygon")).toHaveLength(1 + 4 + 1 + 2 * 5);
  // The arrow that leads on ends at the foot of the first drawing, and the first box of the second leaves room for the one that leads in
  const lowestArrowTip = Math.max(...[...drawn(drawings[0]).querySelectorAll("polygon")].map((arrow) => Number(arrow.getAttribute("points")!.split(" ")[0].split(",")[1])));
  expect(heightOfDrawing(drawings[0]) - lowestArrowTip).toBeLessThan(10);
  expect(Number(drawn(drawings[1]).querySelector("rect[stroke]")!.getAttribute("y"))).toBeGreaterThan(25);
});

test("the volume at the end of a chain is not left alone in a drawing: the last criterion comes with it", () => {
  // Seven criteria fill a drawing after the maximum volume, and the envelope would stand alone in the next
  const drawings = chainCharts(NAMES, START, criteriaNamed(7), END, HEADINGS);
  expect(drawings.map(criteriaIn)).toEqual([criteriaNamed(6).map(({ name }) => name), ["Criterion 7"]]);
  expect(textsOf(drawings[1])).toContain("Carved envelope");
  // Without an envelope the seven are one drawing
  expect(chainCharts(NAMES, START, criteriaNamed(7), null, HEADINGS)).toHaveLength(1);
});
