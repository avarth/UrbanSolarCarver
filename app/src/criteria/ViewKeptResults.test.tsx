import { afterEach, expect, test } from "vitest";
import type { ViewCellsSummary, ViewCurve, ViewKeptSummary } from "../api_client/client";
import { click, renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { ViewKeptResults } from "./ViewKeptResults";
import type { VolumeFigures } from "./volume_figures";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const BAND = { points_with_view: 100, points_without_view_left: 10 };
const VIEW: ViewKeptSummary = {
  looks_at: "features", view_kept: 0.752, view_kept_start: 0.021, points_with_view: 8798, points_without_view_left: 2275,
  regions: [{ name: "Sea", view_kept: 0.75, view_kept_start: 0.02, points_with_view: 8000, points_without_view_left: 2000 }],
  by_height: [
    { ...BAND, from_m: 0, to_m: 6, view_kept: 0.04, view_kept_start: 0.01 },
    { ...BAND, from_m: 6, to_m: 12, view_kept: 0.2, view_kept_start: 0.05 },
    { ...BAND, from_m: 12, to_m: 18, view_kept: 0.79, view_kept_start: 0.5 },
    { ...BAND, from_m: 18, to_m: 24, view_kept: 0.9, view_kept_start: 0.6 },
  ],
};
const CELLS: ViewCellsSummary = { regions: ["Sea"], cells: 1504, cell_deg: 0.75, cell_deg_wanted: null, protect_hidden_views: false };

type MoreProps = Partial<Pick<Parameters<typeof ViewKeptResults>[0], "volume" | "first" | "metricName">>;

function show(view: ViewKeptSummary, cells: ViewCellsSummary | null = CELLS, colours: Record<string, string> = {}, more: MoreProps = {}) {
  rendered = renderForTest(<ViewKeptResults view={view} cells={cells} colourOfRegion={(name) => colours[name]} volume={null} first {...more} />);
  return rendered.container;
}
const text = (element: Element | null) => element?.textContent?.trim();
const nbsp = " ", thin = " ";

// The row of the view kept in the result block: its figure, and the notes under it in order
const viewRow = (container: Element) => container.querySelector(".result-row")!;
const figureOf = (container: Element) => text(viewRow(container).querySelector(".result-row-figure"));
const notesOf = (container: Element) => [...viewRow(container).querySelectorAll(".result-row-note")].map((note) => text(note));
const BEFORE_AND_POINTS = [`2.1${nbsp}% before carving`, `2${thin}275 of 8${thin}798 test points have no view`];

test("the row shows the view kept as its figure, then the share before carving and the points without a view", () => {
  const container = show(VIEW);
  expect(text(container.querySelector("h3"))).toBe("With current settings");
  expect(text(viewRow(container).querySelector(".result-row-name"))).toBe("View kept");
  expect(figureOf(container)).toBe(`75.2${nbsp}%`);
  expect(notesOf(container)).toEqual(BEFORE_AND_POINTS);
});

test("the volume row is under the view, and the chart and the tables under both", () => {
  const volume: VolumeFigures = { volume: 0.366, volumeOfReceived: 0.523, parts: { kept: 0.366, removedByRule: 0.333, removedBySlopeLimit: 0, removedByEarlierCriteria: 0.301 } };
  const container = show({ ...VIEW, curve: SHARE_CURVE }, CELLS, {}, { volume, first: false });
  const rows = [...container.querySelectorAll(".result-row")];
  expect(rows.map((row) => text(row.querySelector(".result-row-name")))).toEqual(["View kept", "Volume"]);
  expect(text(rows[1].querySelector(".result-row-figure"))).toBe(`36.6${nbsp}%`);
  expect(text(rows[1].querySelector(".result-row-note"))).toBe(`of the maximum volume; 52.3${nbsp}% of what the earlier criteria left`);
  const follows = (first: Element, second: Element) => Boolean(first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING);
  expect(follows(container.querySelector(".result-block")!, container.querySelector(".view-curve")!)).toBe(true);
  expect(follows(container.querySelector(".view-curve")!, container.querySelector(".view-kept-heights")!)).toBe(true);
});

test("without volume figures there is no volume row", () => {
  expect(show(VIEW).querySelectorAll(".result-row")).toHaveLength(1);
});

test("the help of View kept says what it is, with the measure as Simulate names it for a criterion that looks at distant features", () => {
  const helpOf = (container: Element) => {
    click(container.querySelector('button[aria-label="About view kept"]')!);
    const help = text(container.querySelector('[role="tooltip"]'));
    rendered!.unmount();
    rendered = null;
    return help;
  };
  const sentence = "The view from the test surfaces that remains, as a share of their view with the site empty.";
  expect(helpOf(show(VIEW))).toBe(sentence);
  expect(helpOf(show(VIEW, CELLS, {}, { metricName: "Distant features in view" }))).toBe(`${sentence} Measure in Simulate: Distant features in view.`);
  expect(helpOf(show(TARGETS, null, {}, { metricName: null })))
    .toBe("The surface of the view targets that the test surfaces still see, as a share of what they see with the site empty.");
});

test("draws one bar per height band, highest first", () => {
  const container = show(VIEW);
  const rows = [...container.querySelectorAll(".view-kept-band")];
  expect(rows.map((row) => text(row.querySelector(".view-kept-band-label")))).toEqual(
    [`18 to 24${nbsp}m`, `12 to 18${nbsp}m`, `6 to 12${nbsp}m`, `0 to 6${nbsp}m`]);
  expect(rows.map((row) => row.querySelector<HTMLElement>(".view-kept-fill")!.style.width)).toEqual(["90%", "79%", "20%", "4%"]);
  expect(rows.map((row) => row.querySelector<HTMLElement>(".view-kept-mark")!.style.left)).toEqual(["60%", "50%", "5%", "1%"]);
  expect(rows.map((row) => text(row.querySelector(".view-kept-band-figure")))).toEqual([`90${nbsp}%`, `79${nbsp}%`, `20${nbsp}%`, `4${nbsp}%`]);
  // The bar's name carries both shares
  expect(rows[0].querySelector(".view-kept-bar")!.getAttribute("aria-label")).toBe(`18 to 24${nbsp}m: kept 90${nbsp}%, before carving 60${nbsp}%`);
});

test("the heading of the height bands says the heights are above the lowest test point", () => {
  expect(show(VIEW).querySelector(".view-kept-caption-title")!.textContent).toBe("By height above the lowest test point");
});

test("without height bands the heading is not shown", () => {
  const container = show({ ...VIEW, by_height: [] });
  expect(container.querySelector(".view-kept-heights")).toBeNull();
  expect(container.textContent).not.toContain("By height above the lowest test point");
});

test("a band nobody sees from shows a dash and no bar", () => {
  const container = show({ ...VIEW, by_height: [{ ...VIEW.by_height[0], view_kept: null, view_kept_start: null }, VIEW.by_height[3]] });
  const rows = [...container.querySelectorAll(".view-kept-band")];
  expect(rows).toHaveLength(2);
  const empty = rows[1];
  expect(text(empty.querySelector(".view-kept-band-figure"))).toBe("–");
  expect(empty.querySelector(".view-kept-fill")).toBeNull();
  expect(empty.querySelector(".view-kept-mark")).toBeNull();
});

test("one region shows no region table; two show both with their colours", () => {
  expect(show(VIEW).querySelector(".view-kept-regions")).toBeNull();
  rendered!.unmount();
  const two: ViewKeptSummary = {
    ...VIEW, regions: [...VIEW.regions, { name: "Park", view_kept: null, view_kept_start: null, points_with_view: 0, points_without_view_left: 0 }],
  };
  const container = show(two, CELLS, { Sea: "#3366cc" });
  const rows = [...container.querySelectorAll(".view-kept-regions tbody tr")];
  expect(rows.map((row) => [...row.querySelectorAll("th, td")].map((cell) => text(cell)))).toEqual([
    ["Sea", `75${nbsp}%`, `2${nbsp}%`],
    ["Park", "–", "–"],
  ]);
  expect(rows[0].querySelector<HTMLElement>(".view-kept-swatch")!.style.background).toBe("rgb(51, 102, 204)");
  // A region without a colour in the settings has a neutral swatch
  expect(rows[1].querySelector<HTMLElement>(".view-kept-swatch")!.style.background).toBe("");
  expect([...container.querySelectorAll(".view-kept-regions thead th")].map((cell) => text(cell))).toEqual(["Feature", "Kept", "Before"]);
});

const detailRows = (details: Element) => [...details.querySelectorAll("tr")].map((row) => [...row.children].map((cell) => text(cell)));

test("the details give the cells, and both sizes when the cells were made larger", () => {
  let details = show(VIEW).querySelector(".view-kept-details")!;
  expect(detailRows(details)).toEqual([["Cells", `1${thin}504`], ["Cell size", `0.75${nbsp}°`]]);
  rendered!.unmount();
  const larger: ViewCellsSummary = { ...CELLS, regions: ["Sea", "Park"], cell_deg_wanted: 0.5, protect_hidden_views: true };
  details = show(VIEW, larger).querySelector(".view-kept-details")!;
  expect(detailRows(details)).toEqual([
    ["Cells", `1${thin}504`], ["Cell size", `0.75${nbsp}°`], ["Cell size for one voxel", `0.5${nbsp}°`],
  ]);
  expect(text(details)).toContain("Views hidden by existing buildings are included");
});

test("without the cells of the run only the shares are shown", () => {
  const container = show(VIEW, null);
  expect(container.querySelector(".view-kept-details")).toBeNull();
  expect(container.querySelectorAll(".view-kept-band")).toHaveLength(4);
});

const HEIGHT_CURVE: ViewCurve = {
  against: "height_m", chosen: 12, before_slope_limit: false,
  points: [{ value: 0, view_kept: 0.2, volume_kept: 0.3 }, { value: 12, view_kept: 0.8, volume_kept: 0.9 }],
};
const SHARE_CURVE: ViewCurve = {
  against: "view_kept", chosen: 0.75, before_slope_limit: false,
  points: [{ value: 0, view_kept: 0, volume_kept: 1 }, { value: 1, view_kept: 1, volume_kept: 0.2 }],
};
/** The first note under the view kept: what the rule required or counted. */
const ruleNote = (container: Element) => notesOf(container)[0];

test("under Whole view from a height the first note counts the points from the height out of all with a view, and the view they keep", () => {
  const container = show({ ...VIEW, points_with_view: 10416, curve: HEIGHT_CURVE, counted: { from_m: 12, points: 3874, view_kept: 1 } });
  expect(ruleNote(container)).toBe(`View kept of the 3${thin}874 test points from 12${nbsp}m up (of 10${thin}416): 100${nbsp}%`);
  expect(container.querySelector(".view-curve")).not.toBeNull();
});

test("under Whole view at 0 m the first note says the figure is of every test point with a view", () => {
  const container = show({ ...VIEW, view_kept: 1, points_with_view: 10416, curve: HEIGHT_CURVE, counted: { from_m: 0, points: 10416, view_kept: 1 } });
  expect(figureOf(container)).toBe(`100.0${nbsp}%`);
  expect(ruleNote(container)).toBe(`of all 10${thin}416 test points`);
});

test("when no counted point has a view, or none is counted, the first note says no test point from the height sees a feature", () => {
  const none = `No feature is visible from the test points at 12${nbsp}m or higher`;
  expect(ruleNote(show({ ...VIEW, counted: { from_m: 12, points: 40, view_kept: null } }))).toBe(none);
  rendered!.unmount();
  expect(ruleNote(show({ ...VIEW, counted: { from_m: 12, points: 0, view_kept: 0.5 } }))).toBe(none);
});

test("under the share rule the figure is the share reached to a decimal, and the first note the share required", () => {
  const container = show({ ...VIEW, view_kept: 0.752, curve: SHARE_CURVE });
  expect(figureOf(container)).toBe(`75.2${nbsp}%`);
  expect(notesOf(container)).toEqual([`Required 75${nbsp}%`, ...BEFORE_AND_POINTS]);
});

test("without counted points and without the share rule no note names a rule", () => {
  expect(notesOf(show(VIEW))).toEqual(BEFORE_AND_POINTS);
  rendered!.unmount();
  expect(notesOf(show({ ...VIEW, curve: HEIGHT_CURVE }))).toEqual(BEFORE_AND_POINTS);
});

test("a share rule that reached nothing shows a dash, and the note claims nothing reached", () => {
  const container = show({ ...VIEW, view_kept: null, curve: SHARE_CURVE });
  expect(figureOf(container)).toBe("–");
  expect(notesOf(container)).toEqual([`Required 75${nbsp}%`, ...BEFORE_AND_POINTS]);
});

test("a summary without a curve draws no chart", () => {
  expect(show(VIEW).querySelector(".view-curve")).toBeNull();
});

test("a view kept nobody has a view of shows a dash, and no share before carving", () => {
  const container = show({ ...VIEW, view_kept: null, view_kept_start: null });
  expect(figureOf(container)).toBe("–");
  expect(notesOf(container)).toEqual([BEFORE_AND_POINTS[1]]);
});

// A run that looks at targets (design/view-targets.md, "Results and report"): a target is a region, the surface of the targets is the view
const TARGETS: ViewKeptSummary = {
  ...VIEW, looks_at: "targets",
  regions: [{ name: "Church", view_kept: 0.75, view_kept_start: 0.02, points_with_view: 8000, points_without_view_left: 2000 },
            { name: "Tower", view_kept: null, view_kept_start: null, points_with_view: 0, points_without_view_left: 0 }],
};

test("the table of a target run is titled Target, with a Target column, and has a row for each target", () => {
  const container = show(TARGETS, null, { Church: "#c0392b" });
  expect(text(container.querySelector(".view-kept-regions caption"))).toBe("View target");
  expect([...container.querySelectorAll(".view-kept-regions thead th")].map((cell) => text(cell))).toEqual(["View target", "Kept", "Before"]);
  const rows = [...container.querySelectorAll(".view-kept-regions tbody tr")];
  expect(rows.map((row) => [...row.querySelectorAll("th, td")].map((cell) => text(cell)))).toEqual([["Church", `75${nbsp}%`, `2${nbsp}%`], ["Tower", "–", "–"]]);
});

test("a single target shows no table", () => {
  expect(show({ ...TARGETS, regions: [TARGETS.regions[0]] }, null).querySelector(".view-kept-regions")).toBeNull();
});

test("a target run says of the view targets' surface where a run of features says of the view", () => {
  const counted = show({ ...TARGETS, points_with_view: 10416, curve: HEIGHT_CURVE, counted: { from_m: 12, points: 3874, view_kept: 1 } });
  expect(ruleNote(counted)).toBe(`Surface of the view targets visible from the 3${thin}874 test points from 12${nbsp}m up (of 10${thin}416): 100${nbsp}%`);
  rendered!.unmount();
  expect(ruleNote(show({ ...TARGETS, points_with_view: 10416, counted: { from_m: 0, points: 10416, view_kept: 1 } }))).toBe(`of all 10${thin}416 test points`);
  rendered!.unmount();
  expect(ruleNote(show({ ...TARGETS, counted: { from_m: 12, points: 0, view_kept: null } }))).toBe(`No view target is visible from the test points at 12${nbsp}m or higher`);
});

test("the chart of a target run under the share rule names the share of the view targets' surface", () => {
  const container = show({ ...TARGETS, curve: SHARE_CURVE });
  expect(text(container.querySelector(".view-curve-axis-title"))).toBe("Required share of the view targets' surface, %");
  expect(container.querySelector("svg")!.getAttribute("aria-label")).toBe("View kept and volume kept against the required share of the view targets' surface");
  expect([...container.querySelectorAll(".view-curve thead th")].map((cell) => text(cell))[0]).toBe("Required share of the view targets' surface");
  rendered!.unmount();
  expect(text(show({ ...VIEW, curve: SHARE_CURVE }).querySelector(".view-curve-axis-title"))).toBe("Required share of the view, %");
});
