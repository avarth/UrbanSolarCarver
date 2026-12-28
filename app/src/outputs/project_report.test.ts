import { expect, test } from "vitest";
import type { RunSummary } from "../api_client/client";
import { formatNumber } from "../format_numbers";
import { messages } from "../messages";
import type { StudyCard } from "../simulate/study_card";
import { studyPaletteColour } from "../viewer/study_palettes";
import { projectReport, type ProjectReportInput, type ReportCriterion, type ReportStudy } from "./project_report";

const NOTHING = { preprocessing: "missing", thresholding: "missing", exporting: "missing", massing: "missing" } as const;
const BUILT = { preprocessing: "current", thresholding: "current", exporting: "current", massing: "missing" } as const;
const PICTURE = "data:image/jpeg;base64,AA";
const resultOf = (id: string, kept: number, removed: number, performance: { asked: number | null; performance: number; outcome?: string | null } | null = null) => ({
  id, volume_kept_m3: kept, volume_removed_m3: removed,
  carving: { threshold_value: 542, retention_pct: (100 * kept) / (kept + removed), view: null, performance },
}) as unknown as NonNullable<ReportCriterion["result"]>;
const ROOFS: ReportCriterion = {
  id: "1", name: "Solar energy on roofs", colour: "#8080e0", on: true, mode: "Solar energy", modeKey: "irradiance", protects: ["roofs", "windows"],
  settingsLine: "1 Jan to 31 Dec", changedSettings: [["Albedo", "0.3"]], ruleLine: "Performance to keep 70 %", result: resultOf("1", 4199, 2139, { asked: 0.7, performance: 0.712 }), outOfDate: false,
  scores: { unit: "kWh", cutoff: 542, bins: [{ lower: 0, upper: 542, parts: [4199, 0] }, { lower: 542, upper: 1084, parts: [0, 2139] }] },
  sky: { directions: [[0, 0, 1], [0, 1, 0.2]], weights: [1, 0.5] } as unknown as ReportCriterion["sky"],
  picture: { image: PICTURE, range: [0, 542] }, scoreUnit: "kWh",
};
const FACADES: ReportCriterion = { ...ROOFS, id: "2", name: "Sun hours on facades", colour: "#d05030", mode: "Sun hours", modeKey: "time-based", result: resultOf("2", 3000, 1199) };
const SUMMARY = {
  carving: null, envelope: { mesh_file: "export.ply", envelope_volume_m3: 4199 }, massing: null, criteria: [],
  chain: { volume_after_each_m3: [4199], share_of_max_volume_kept: 0.662, max_volume_m3: 6338 },
} as RunSummary;
const base: ProjectReportInput = {
  projectName: "p", written: new Date(2026, 11, 17, 15, 30), version: "0.12.3", runInProgress: false, stages: NOTHING, summary: null,
  location: { latitude: 40.6, longitude: 22.9, weatherFile: "weather.epw", weatherPlace: "Thessaloniki" }, north: 0,
  site: { maxVolumeFiles: ["max_volume.ply"], drawnSites: null, contextFiles: ["neighbors.ply"], terrainFiles: [], distantFeatures: [], drawnFeatures: [], testSurfaceFiles: ["roofs", "windows"] },
  surroundingsBlock: null, massingFloors: null, voxelSize: 1, keySettings: [["Voxel size", "1\u00a0m"]], criteria: [], develop: null, studies: [],
  pictures: { testSurfaceSets: [], site: null, envelope: null, carvedByCriterion: null, massing: null },
};
const CARD: StudyCard = {
  unit: "kWh/m²", sunDayStep: 1, loss: null, building: null,
  rows: [{ case: "envelope", mean: 700, shareAtTarget: null, lost: 0.2 }],
};
const spread = (large: number) => ({ unaffected: 1 - large, some: 0, large, nothingBefore: 0 });
const figures = (mean: number, keptShare: number) => ({ mean, shareAtTarget: null, keptShare, loss: spread(0.125) });
const STUDY: ReportStudy = { name: "Solar energy on the neighbors", metric: "solar_energy", measures: "Solar energy", state: "current", stand: "envelope", period: "1 Jan to 31 Dec", target: null,
                             card: CARD, picture: PICTURE, range: [0, 1400], measuredOn: ["Ground"], area: 11772, areaUnderBuilding: 297, areaUnsuitable: 0, surfacesByOrientation: [], view: null,
                             cases: [{ stand: "none", statistics: figures(1067, 1) }, { stand: "max_volume", statistics: figures(1021, 0.9562) }, { stand: "envelope", statistics: figures(1027, 0.9621) }],
                             buildingByOrientation: [{ orientation: "up", share: 0.2, statistics: figures(1292, 0.81), emptyMean: 1596 }, { orientation: "N", share: 0.8, statistics: figures(144, 0.87), emptyMean: 165 }] };

const documentOf = (input: ProjectReportInput) => new DOMParser().parseFromString(projectReport(input), "text/html");
const withoutNumber = (caption: Element) => caption.textContent!.replace(/^(Figure|Table) \d+\. /, "");
const captioned = (input: ProjectReportInput, caption: string) =>
  [...documentOf(input).querySelectorAll("table")].find((each) => each.caption !== null && withoutNumber(each.caption).startsWith(caption))!;
const textOf = (input: ProjectReportInput) => documentOf(input).body.textContent!;
const rowsOf = (table: Element) => [...table.querySelectorAll("tr")].map((row) => [...row.children].map((cell) => cell.textContent));
const headings = (input: ProjectReportInput, level: string) => [...documentOf(input).querySelectorAll(level)].map((each) => each.textContent);

test("a project with nothing built: its input data and that nothing is built yet, no massing or studies", () => {
  const text = textOf(base);
  expect(headings(base, "h1")).toEqual(["p"]);
  expect(headings(base, "h2")).toEqual(["Contents", "Input data", "Carved envelope"]);
  for (const words of ["17 December 2026, 15:30, Urban Solar Carver 0.12.3", "The envelope has not been built.", "Voxel size1\u00a0m", "TerrainNone", "Thessaloniki", "max_volume.ply"]) expect(text).toContain(words);
  expect(textOf({ ...base, version: "" })).toMatch(/17 December 2026, 15:30\n/);
});

test("every criterion has its row in one table and the same part of its own: settings, sky, scores, picture", () => {
  const input = { ...base, stages: BUILT, summary: SUMMARY, criteria: [ROOFS, FACADES] };
  const page = documentOf(input);
  expect(rowsOf(captioned(input, messages.report.criteriaTable)).slice(1).map((row) => row.slice(0, 3))).toEqual([
    ["Solar energy on roofs", "Solar energy", "roofs and windows"], ["Sun hours on facades", "Sun hours", "roofs and windows"]]);
  expect(rowsOf(captioned(input, messages.report.stepsTable))).toEqual([
    ["Criterion", "Volume before", "Removed", "Kept", "Share kept", "Performance required", "Performance reached"],
    ["1. Solar energy on roofs", formatNumber(6338, "m³"), formatNumber(2139, "m³"), formatNumber(4199, "m³"), "66\u00a0%", "70\u00a0%", "71.2\u00a0%"],
    ["2. Sun hours on facades", formatNumber(4199, "m³"), formatNumber(1199, "m³"), formatNumber(3000, "m³"), "71\u00a0%", "–", "–"]]);
  const withoutBlock = { ...input, criteria: [FACADES] };
  expect(rowsOf(captioned(withoutBlock, messages.report.stepsTable))[0].slice(5)).toEqual([]);
  expect(headings(input, "h3").slice(-2)).toEqual(["Solar energy on roofs", "Sun hours on facades"]);
  const captions = [...page.querySelectorAll("figcaption")].map(withoutNumber);
  expect(captions).toContain("Remaining volume, colored by the solar energy each voxel blocks.");
  expect(captions).toContain("Remaining volume, colored by the shade each voxel casts.");
  expect(captions.every((each) => each.endsWith("."))).toBe(true);
  expect([...page.querySelectorAll("figcaption")].map((each) => each.textContent!.split(".")[0])).toEqual(captions.map((_, index) => `Figure ${index + 1}`));
  expect(captions).toContain("Volume by the solar energy each voxel blocks. Voxels above the cutoff are removed.");
  expect(page.body.textContent).toContain("Albedo0.3");
  // Nothing of the engine's log
  expect(page.body.textContent).not.toMatch(/Technical details|last criterion|device|\brays?\b|Grid|C:\\/i);
});

test("a criterion switched off is named apart; one that has not run says so", () => {
  const text = textOf({ ...base, criteria: [{ ...ROOFS, result: null, scores: null, sky: null, picture: null }, { ...FACADES, on: false }] });
  expect(text).toContain("Switched offSun hours on facades");
  expect(text).toContain("No result yet.");
});

test("a part out of date is kept and marked, with the envelope's share of its own volume, not the carving's since", () => {
  const summary = { ...SUMMARY, chain: { ...SUMMARY.chain!, share_of_max_volume_kept: 0.32 } } as RunSummary;
  const text = textOf({ ...base, stages: { ...BUILT, exporting: "out_of_date" }, summary, criteria: [ROOFS] });
  expect(text).toContain("Out of date: settings have changed since this result was calculated.");
  expect(text).toContain("Carved envelope, 66\u00a0% of the maximum volume");
});

test("a study's cases in one table with a decimal, its building by orientation; one with no result; a quick one says so", () => {
  const studies = [STUDY, { ...STUDY, name: "Daylight", state: "not_run" as const, card: null, picture: null }, { ...STUDY, name: "Quick", card: { ...CARD, sunDayStep: 7 } }];
  const input = { ...base, stages: BUILT, summary: SUMMARY, studies };
  expect(rowsOf(captioned(input, "Solar energy on the study surfaces"))).toEqual([
    ["Scenario", "Mean, kWh/m²", "Reduction compared with the empty site", "Loses over 20\u00a0%"],
    ["Empty site", "1\u202f067", "–", "–"], ["Maximum volume", "1\u202f021", "4.4\u00a0%", "12.5\u00a0%"], ["Envelope", "1\u202f027", "3.8\u00a0%", "12.5\u00a0%"]]);
  expect(rowsOf(captioned(input, messages.report.orientationTable("Solar energy"))).slice(1).map(([name, , mean]) => [name, mean])).toEqual([["Facing up", "1\u202f292"], ["North", "144"]]);
  const text = textOf(input);
  expect(text).toContain(`Ground (${formatNumber(11772, "m²")})`);
  expect(text).toContain(`ExcludedGround under buildings (${formatNumber(297, "m²")})`);
  expect(text).toContain("No result yet.");
  expect(text).toContain(messages.resultQuick(7));
});

test("a study's block without points (a NaN mean) is left out, as the card leaves it out", () => {
  const empty: StudyCard = { ...CARD, rows: [] };
  const text = textOf({ ...base, stages: BUILT, summary: SUMMARY, studies: [{ ...STUDY, card: empty, cases: [] }] });
  expect(text).not.toContain("NaN");
  expect(text).toContain("No result yet.");
});

test("a massing part only when the massing is built, with the panels' storey count in the summary", () => {
  const develop = { unit: "m2", units: ["m2"], meter: null, limit: null, notes: [], sites: null, steps: null, storeys: null,
                    rows: [{ kind: "form", label: "Massing", floorArea: "924", footprint: "184", storeys: "5", height: "17" }] } as never;
  const summary = { ...SUMMARY, massing: { export_mesh_file: "m.ply", floor_area_m2_per_storey: [185, 0, 185], total_floor_area_m2: 370 } } as RunSummary;
  expect(headings({ ...base, stages: BUILT, summary: SUMMARY, develop }, "h2")).not.toContain("Massing");
  const built = { ...base, stages: { ...BUILT, massing: "current" as const }, summary, massingFloors: 3, develop };
  expect(headings(built, "h2")).toContain("Massing");
  expect(textOf(built)).toContain("Floor area in 3 storeys");
});

test("the drawn sites in a table; a context that blocks nothing says so; a run in progress is said under the title", () => {
  const site = { ...base.site, maxVolumeFiles: [], drawnSites: [{ name: "Plot A", height: 21, area: 420 }] };
  const input = { ...base, site, surroundingsBlock: false, runInProgress: true };
  expect(rowsOf(captioned(input, messages.report.sitesTable))).toEqual([["Site", "Area", "Max height"], ["Plot A", formatNumber(420, "m²"), "21\u00a0m"]]);
  expect(textOf(input)).toContain("neighbors.ply (excluded from the shading calculation)");
  expect(textOf(input)).toContain("A run is in progress.");
  expect(textOf({ ...base, surroundingsBlock: true })).not.toContain("excluded from the shading");
});

test("one file: the style and pictures are inside it, and names cannot add markup", () => {
  const html = projectReport({ ...base, projectName: "<script>x</script>", pictures: { ...base.pictures, site: PICTURE } });
  expect(html).not.toMatch(/<script|<link|https?:\/\/(?!www\.w3\.org)/);
  expect(html).toContain(`<img src="${PICTURE}"`);
  expect(html).toContain("<style>");
});

test("the project report gives the performance required and reached", () => {
  const performanceCells = (asked: number | null, performance: number, outcome: string | null = null) => {
    const criteria = [{ ...ROOFS, result: resultOf("1", 4199, 2139, { asked, performance, outcome }) }];
    return rowsOf(captioned({ ...base, stages: BUILT, summary: SUMMARY, criteria }, messages.report.stepsTable)).map((row) => row.slice(5));
  };
  const columns = ["Performance required", "Performance reached"];
  expect(performanceCells(0.825, 0.83, "reached")).toEqual([columns, ["82.5\u00a0%", "83.0\u00a0%"]]);
  // A share no cut reaches is not rounded up to the share asked
  expect(performanceCells(0.8, 0.7997, "not_reached")).toEqual([columns, ["80\u00a0%", "79.97\u00a0%"]]);
  // Carved at a cutoff from the config: no share was asked
  expect(performanceCells(null, 0.712)).toEqual([columns, ["–", "71.2\u00a0%"]]);
});

test("a Views criterion has what it kept of the view by region, by height and along its rule, in place of the scores", () => {
  const view = { looks_at: "features", view_kept: 0.6, view_kept_start: 0.9, counted: null,
                 regions: [{ name: "Sea", view_kept: 0.5, view_kept_start: 0.8 }, { name: "Hills", view_kept: 0.7, view_kept_start: null }],
                 by_height: [{ from_m: 0, to_m: 6, view_kept: 0.4, view_kept_start: 0.9 }, { from_m: 6, to_m: 12, view_kept: null, view_kept_start: null }],
                 curve: { against: "view_kept", chosen: 0.6, points: [{ value: 0, view_kept: 0.2, volume_kept: 1 }, { value: 1, view_kept: 0.9, volume_kept: 0.1 }] } };
  const views = { ...ROOFS, name: "Views", mode: "Views", modeKey: "view", scores: null, sky: null,
                  result: { ...ROOFS.result!, carving: { ...ROOFS.result!.carving!, performance: null, view } } } as unknown as ReportCriterion;
  const page = documentOf({ ...base, stages: BUILT, summary: SUMMARY, criteria: [views] });
  expect(rowsOf(captioned({ ...base, stages: BUILT, summary: SUMMARY, criteria: [views] }, messages.report.viewTable)).slice(1)).toEqual([["Sea", "80\u00a0%", "50\u00a0%"], ["Hills", "–", "70\u00a0%"], ["All", "90\u00a0%", "60\u00a0%"]]);
  // Beside a criterion of the sun: the view kept has a column of its own, and is not called performance
  expect(rowsOf(captioned({ ...base, stages: BUILT, summary: SUMMARY, criteria: [ROOFS, views] }, messages.report.stepsTable)).map((row) => row.slice(5))).toEqual([
    ["Performance required", "Performance reached", "View kept"], ["70\u00a0%", "71.2\u00a0%", "–"], ["–", "–", "60.0\u00a0%"]]);
  const alone = captioned({ ...base, stages: BUILT, summary: SUMMARY, criteria: [views] }, messages.report.stepsTable);
  expect(rowsOf(alone)[0].slice(5)).toEqual(["View kept"]);
  const captions = [...page.querySelectorAll("figcaption")].map(withoutNumber);
  expect(captions).toContain(messages.report.viewByHeight);
  expect(captions).toContain(messages.report.viewCurve("60\u00a0%"));
  expect(captions.some((each) => each.startsWith("Volume by"))).toBe(false);
  expect(page.body.innerHTML).not.toMatch(/NaN|undefined/);
});

test("the distant features are named by colour under the first picture; two or more surface sets have a picture each", () => {
  const sets = ["roofs", "windows"].map((name, index) => ({ name, areaM2: 100 * (index + 1), image: PICTURE }));
  const input = { ...base, site: { ...base.site, distantFeatures: ["Sea"], drawnFeatures: [{ name: "Sea", colour: "#3366aa" }] }, pictures: { ...base.pictures, site: PICTURE, testSurfaceSets: sets } };
  const figures = [...documentOf(input).querySelectorAll("figure")];
  expect(figures[0].querySelector(".legend")!.textContent).toContain("Sea");
  expect(withoutNumber(figures[0].querySelector("figcaption")!)).toBe(messages.report.inputPictureFeatures);
  expect([...figures[1].querySelectorAll(".grid > div")].map((each) => each.textContent)).toEqual([`roofs ${formatNumber(100, "m²")}`, `windows ${formatNumber(200, "m²")}`]);
  expect(documentOf({ ...input, pictures: { ...input.pictures, testSurfaceSets: sets.slice(1) } }).querySelector(".grid")).toBeNull();
});

const METHOD = { downward_within_deg: 25.8, direction_count: 720, feature_cell_height_deg: null, lines_per_cell: null, person_height_m: 1.5, standing_max_slope_deg: 20, sample_spacing_m: 1, origin_offset_m: 0.01, surface_tolerance_m: null, ray_length_m: 3000, roof_reach_m: 0.2,
                 ground_max_slope_deg: 45.6, feature_cell_deg: null };
const viewFigures = (mean: number) => ({ mean, shareAtTarget: null });
const VIEWS: ReportStudy = { ...STUDY, name: "Views of the square", metric: "view_band", measures: "Open view, 30° band", period: null, card: null, cases: [], areaUnderBuilding: 0, buildingByOrientation: [], range: [0, 100],
  surfacesByOrientation: [{ orientation: "up", share: 0.5, statistics: figures(40, 0.5), emptyMean: 80 }, { orientation: "S", share: 0.5, statistics: figures(10, 0.25), emptyMean: 40 }],
  view: { from: "surfaces", viewpoint: "surface", unit: "%", byFacing: [], features: [], unsuitableShare: 0, included: false, unsupportedShare: 0, method: METHOD, facesAwayShare: 0, belowHorizonOpen: true, onNeighbors: false, rows: [
    { case: "without_context", ...viewFigures(90), lost: null, loss: null }, { case: "none", ...viewFigures(81), lost: 0.1, loss: spread(0.2) }, { case: "envelope", ...viewFigures(40.5), lost: 0.5, loss: spread(0.75) }] } };
const FROM_ENVELOPE: ReportStudy = { ...VIEWS, name: "Views from the envelope", measuredOn: [], area: 0, surfacesByOrientation: [],
  buildingByOrientation: VIEWS.surfacesByOrientation.map((row) => ({ ...row, emptyMean: null, statistics: { ...row.statistics, keptShare: null } })),
  view: { ...VIEWS.view!, from: "building", viewpoint: "standing", rows: [{ case: "envelope", ...viewFigures(40), lost: null, loss: null }],
          features: [{ name: "Sea", means: { envelope: 12 } }, { name: "Hill", means: null }] } };
const viewReport = (study: ReportStudy) => ({ ...base, stages: BUILT, summary: SUMMARY, studies: [study] });

test("views from test surfaces have a table of the cases from their viewpoint, and the orientations compared with the empty site", () => {
  const input = viewReport(VIEWS);
  expect(rowsOf(captioned(input, "Open view, 30° band, by scenario (facade or window)"))).toEqual([["Scenario", "Mean, %", "Reduction", "Loses over 20\u00a0%"], ["Without neighbors", "90", "–", "–"],
                                                                         ["Empty site", "81", "10.0\u00a0%", "20.0\u00a0%"], ["Envelope", "40.5", "50.0\u00a0%", "75.0\u00a0%"]]);
  const text = textOf(input);
  expect(text).toContain(messages.report.viewReductionNote.both);
  expect(text).toContain("Reduction compared with the empty site");
  expect(text).toContain(`Below the horizon${messages.report.belowHorizonOpen}`);
  expect(documentOf(input).body.innerHTML).not.toMatch(/NaN|undefined/);
});

test("the colour scales of a view study are those of views, and a solar study's are magma", () => {
  const views = documentOf(viewReport(VIEWS)).body.innerHTML, solar = documentOf(viewReport(STUDY)).body.innerHTML;
  expect(views).toContain(studyPaletteColour("sky", 1));
  expect(views).not.toContain(studyPaletteColour("magma", 1));
  expect(solar).toContain(studyPaletteColour("magma", 1));
});

test("views from the building have one octagon of their means, with no empty site and no self-shading", () => {
  const input = viewReport(FROM_ENVELOPE), text = textOf(input);
  expect(rowsOf(captioned(input, "Open view, 30° band, from the envelope (standing person)"))).toEqual([["Scenario", "Mean, %"], ["Envelope", "40"]]);
  expect(documentOf(input).body.innerHTML.match(/aria-label="Mean open view/g)).toHaveLength(1);
  expect(text.slice(text.lastIndexOf("1. Views from the envelope"))).not.toMatch(/self-shading|empty site/i);
  expect(rowsOf(captioned(input, "Open view, 30° band, by distant feature"))).toEqual([["Feature", "Envelope, %"], ["Sea", "12"], ["Hill", "–"]]);
  expect(documentOf(input).body.innerHTML).not.toMatch(/NaN|undefined/);
});

test("a view study whose every surface faces away says so in place of the tables", () => {
  const text = textOf(viewReport({ ...VIEWS, surfacesByOrientation: [], view: { ...VIEWS.view!, rows: [], facesAwayShare: 1 } }));
  expect(text).toContain("100\u00a0% of the surface faces away from the features.");
  expect(text).not.toContain("No result yet.");
});

test("a view study names its viewpoint and what is left out of it, and warns of what is counted all the same", () => {
  const unsuitable = { ...FROM_ENVELOPE, areaUnsuitable: 40, view: { ...FROM_ENVELOPE.view!, unsuitableShare: 0.35 } };
  const noticesOf = (study: ReportStudy) => [...documentOf(viewReport(study)).querySelectorAll(".notice")].map((notice) => notice.textContent).join();
  const text = textOf(viewReport(unsuitable)).replaceAll("\u00a0", " ");
  expect(text).toContain("ExcludedSurfaces steeper than 20°, unsuitable for a standing person (40 m², 35 %)");
  expect(text).toContain("Standing person, eye height 1.5 m");
  expect(noticesOf(unsuitable)).toBe("");
  expect(noticesOf({ ...unsuitable, areaUnsuitable: 0, view: { ...unsuitable.view, included: true } })).toContain("The results include surfaces steeper than 20°");
  expect(textOf(viewReport({ ...VIEWS, surfacesByOrientation: [], view: { ...VIEWS.view!, rows: [], unsuitableShare: 1 } }))).not.toContain("No result yet.");
});

test("the rules and tolerances of the view studies are in one table, each value once with the numbers of its studies", () => {
  const input = { ...base, stages: BUILT, summary: SUMMARY, studies: [STUDY, VIEWS, FROM_ENVELOPE] };
  const rows = rowsOf(captioned(input, messages.report.calculationTable)).map((row) => row.map((cell) => cell!.replaceAll("\u00a0", " ")));
  expect(rows[0]).toEqual(["Setting", "Value", "Studies"]);
  expect(rows).toContainEqual(["Directions tested", "720 per test point", "2, 3"]);
  expect(rows.filter(([name]) => name === "Origin of the view").map(([, value, studies]) => [value, studies])).toEqual([
    ["0.01 m in front of each test point, directions in front of the surface only", "2"], ["1.5 m above each test point, all directions", "3"]]);
  expect(headings(input, "h2").slice(-2)).toEqual([messages.viewMethodTitle, messages.report.termsHeading]);
  expect(headings({ ...input, studies: [STUDY] }, "h2")).not.toContain(messages.viewMethodTitle);
});

test("the contents list every section and part, each linked to its heading", () => {
  const page = documentOf({ ...base, stages: BUILT, summary: SUMMARY, criteria: [ROOFS], studies: [STUDY] });
  const links = [...page.querySelectorAll<HTMLAnchorElement>(".contents a")];
  expect(links.map((link) => link.textContent)).toEqual(["Input data", "Criteria", "Carved envelope", "Volume removed by each criterion", "Results by criterion",
                                                         "Solar energy on roofs", "Simulation studies", "1. Solar energy on the neighbors", "Terms"]);
  for (const link of links) expect(page.querySelector(link.getAttribute("href")!)!.textContent).toBe(link.textContent);
});

test("the terms at the end are those the report uses, and no others", () => {
  const termsOf = (input: ProjectReportInput) => {
    const html = projectReport(input);
    return new DOMParser().parseFromString(html.slice(html.indexOf(">Terms</h2>")), "text/html").body.textContent!;
  };
  const solar = termsOf({ ...base, stages: BUILT, summary: SUMMARY, criteria: [ROOFS], studies: [STUDY] });
  for (const words of ["Cutoff", "Cube of 1\u00a0m", "Performance", "What reaches the test surfaces, as a percentage of what they would receive with the site empty.",
                       messages.report.metricDefinitions.solar_energy, "Self-shading", "Loses over 20\u00a0%"]) expect(solar).toContain(words);
  for (const words of ["FAR", "View kept", "Without neighbors", "Balance temperature"]) expect(solar).not.toContain(words);
  // A report without studies has the terms of its criteria alone
  const terms = [...documentOf({ ...base, stages: BUILT, summary: SUMMARY, criteria: [ROOFS] }).querySelectorAll("table")].at(-1)!;
  expect(rowsOf(terms).map(([term]) => term)).toEqual(["Term", "Voxel", "Cutoff", "Performance"]);
  const heating = termsOf({ ...base, stages: BUILT, summary: SUMMARY, criteria: [{ ...ROOFS, changedSettings: [["Balance temperature", "12 °C"]] }] });
  expect(heating).toContain("Balance temperature");
  expect(termsOf({ ...base, stages: BUILT, summary: SUMMARY, criteria: [FACADES] })).not.toContain("Performance");
  const views = termsOf(viewReport(VIEWS));
  for (const words of [messages.report.metricDefinitions.view_band, "Without neighbors", "Empty site"]) expect(views).toContain(words);
  expect(views).not.toContain("Self-shading");
  expect(headings(viewReport(VIEWS), "h2").at(-1)).toBe("Terms");
  expect(headings(base, "h2")).not.toContain("Terms");
});

test("printed, each page has the project's name and its number, and a name cannot end the style", () => {
  const html = projectReport({ ...base, projectName: 'A "b"</style>' });
  expect(html).toContain("counter(page)");
  expect(html).toContain('content: "A \\22 b\\22 \\3c \\2f style\\3e "');
});

test("the studies' lead speaks of views only when a study has them", () => {
  expect(textOf(viewReport(STUDY))).toContain(messages.report.studiesLead);
  expect(textOf(viewReport(VIEWS))).toContain(messages.report.studiesLeadWithViews);
});

test("alternatives that are nearly the same massing are said in one sentence, without a figure or a table", () => {
  const step = (name: string, footprintM2: number, storeyCount = 5) => ({ name, floorM2: 365, footprintM2, heightM: 17, storeyCount, current: name === "Vertical", buildable: "365", short: "7", storeys: String(storeyCount), footprint: String(footprintM2) });
  const reportWith = (steps: object[]) => {
    const develop = { unit: "m2", units: ["m2"], meter: null, limit: null, notes: [], sites: null, storeys: null, rows: [], steps } as never;
    return { ...base, stages: { ...BUILT, massing: "current" as const }, summary: SUMMARY, develop };
  };
  const alike = reportWith([step("Vertical", 73), step("Spread", 74)]), different = reportWith([step("Vertical", 73), step("Spread", 120, 3)]);
  expect(textOf(alike)).toContain(messages.report.optionsAlike);
  expect(captioned(alike, messages.report.optionsTable)).toBeUndefined();
  expect(textOf(different)).not.toContain(messages.report.optionsAlike);
  expect(rowsOf(captioned(different, messages.report.optionsTable))).toHaveLength(3);
});

test("the location is named after the listed city it is near, when the service names one", () => {
  expect(textOf(base)).toContain("40.6° N, 22.9° E");
  expect(textOf(base)).not.toContain("Thessaloniki, Greece ·");
  const nearCity = { ...base, location: { ...base.location, nearCity: { name: "Thessaloniki", country: "Greece" } } };
  expect(textOf(nearCity)).toContain("Thessaloniki, Greece · 40.6° N, 22.9° E");
});

const chainTexts = (input: ProjectReportInput) => {
  const caption = [...documentOf(input).querySelectorAll("figcaption")].find((each) => withoutNumber(each) === messages.report.chain.caption);
  return caption === undefined ? null : [...caption.parentElement!.querySelectorAll("svg text")].map((each) => each.textContent);
};

test("the chain of criteria is drawn as a process: what is set for each criterion, and the volume and performance after it", () => {
  const texts = chainTexts({ ...base, stages: BUILT, summary: SUMMARY, criteria: [ROOFS, FACADES] })!;
  expect(texts.slice(0, 4)).toEqual(["Maximum volume", formatNumber(6338, "m³"), "Set for the criterion", "After the criterion"]);
  // Before a criterion: its carving rule, its test surfaces and its period; then its name and mode
  expect(texts.slice(4, 9)).toEqual([ROOFS.ruleLine, "roofs and windows", "1 Jan to 31 Dec", "Solar energy on roofs", "Solar energy"]);
  // After it: the volume it kept, as a share of the maximum volume too, and the performance reached
  expect(texts.slice(9, 12)).toEqual([formatNumber(4199, "m³"), "66\u00a0% of the maximum volume", "Performance 71.2\u00a0%"]);
  // A criterion without a performance has its volume alone
  expect(texts.slice(12, 19)).toEqual([FACADES.ruleLine, "roofs and windows", "1 Jan to 31 Dec", "Sun hours on facades", "Sun hours", formatNumber(3000, "m³"), "47\u00a0% of the maximum volume"]);
});

test("the chain drawing ends in the envelope when that is built from this carving, and stands before the table of the volumes", () => {
  const input = { ...base, stages: BUILT, summary: SUMMARY, criteria: [ROOFS] };
  expect(chainTexts(input)!.slice(-3)).toEqual(["Carved envelope", formatNumber(4199, "m³"), "66\u00a0% of the maximum volume"]);
  const outOfDate = { ...input, stages: { ...BUILT, exporting: "out_of_date" } } as ProjectReportInput;
  expect(chainTexts(outOfDate)).not.toContain("Carved envelope");
  expect(chainTexts({ ...input, stages: { ...BUILT, exporting: "missing" } } as ProjectReportInput)).not.toContain("Carved envelope");
  const page = documentOf(input), captions = [...page.querySelectorAll("figcaption, caption")].map(withoutNumber);
  expect(captions.indexOf(messages.report.chain.caption)).toBeLessThan(captions.indexOf(messages.report.stepsTable));
  expect(captions.indexOf(messages.report.chain.caption)).toBeGreaterThan(-1);
});

test("the chain drawing gives a view criterion's view kept, a criterion without test surfaces or period has its rule alone, and no criterion run means no drawing", () => {
  const view = { looks_at: "features", view_kept: 0.6, view_kept_start: 0.9, counted: null, regions: [], by_height: [], curve: null };
  const views = { ...ROOFS, name: "Views", mode: "Views", modeKey: "view", scores: null, sky: null, protects: [], settingsLine: null, ruleLine: "Required view 60\u00a0%",
                  result: { ...ROOFS.result!, carving: { ...ROOFS.result!.carving!, performance: null, view } } } as unknown as ReportCriterion;
  const texts = chainTexts({ ...base, stages: BUILT, summary: SUMMARY, criteria: [views] })!;
  expect(texts.slice(4, 10)).toEqual(["Required view 60\u00a0%", "Views", "Views", formatNumber(4199, "m³"), "66\u00a0% of the maximum volume", "View kept 60.0\u00a0%"]);
  expect(chainTexts({ ...base, stages: BUILT, summary: SUMMARY, criteria: [{ ...ROOFS, result: null }] })).toBeNull();
  expect(chainTexts({ ...base, stages: BUILT, summary: SUMMARY, criteria: [{ ...ROOFS, on: false }] })).toBeNull();
});

/** *result* as a carving reports it: the voxels it received and those of the maximum volume. */
const carvedFrom = (result: NonNullable<ReportCriterion["result"]>, received: number, maximum: number) =>
  ({ ...result, carving: { ...result.carving!, voxels_occupied: received, voxels_max_volume: maximum } }) as NonNullable<ReportCriterion["result"]>;

test("the chain drawing keeps the maximum volume the carvings report when the first criterion is switched off or the criteria are reordered", () => {
  // A maximum volume of 1,000 m³ at 1 m voxels: the first criterion carved it to 600, the second those 600 to 300
  const first = { ...ROOFS, result: carvedFrom(resultOf("1", 600, 400), 1000, 1000) }, second = { ...FACADES, result: carvedFrom(resultOf("2", 300, 300), 600, 1000) };
  const notCarvedAgain = { ...base, stages: { ...BUILT, thresholding: "out_of_date", exporting: "out_of_date" }, summary: SUMMARY } as ProjectReportInput;
  const switchedOff = chainTexts({ ...notCarvedAgain, criteria: [{ ...first, on: false }, second] })!;
  expect(switchedOff.slice(0, 2)).toEqual(["Maximum volume", formatNumber(1000, "m³")]);
  expect(switchedOff).toContain("30\u00a0% of the maximum volume");
  const reordered = chainTexts({ ...notCarvedAgain, criteria: [second, first] })!;
  expect(reordered.slice(0, 2)).toEqual(["Maximum volume", formatNumber(1000, "m³")]);
  expect(reordered).toContain("30\u00a0% of the maximum volume");
  expect(reordered).toContain("60\u00a0% of the maximum volume");
});

test("a criterion that received nothing gives no chain drawing: no share of a volume of 0", () => {
  // The criterion before it removed everything and is switched off since
  const receivedNothing = { ...FACADES, result: carvedFrom(resultOf("2", 0, 0), 0, 1000) };
  const texts = chainTexts({ ...base, stages: BUILT, summary: SUMMARY, criteria: [receivedNothing] });
  expect((texts ?? []).join(" ")).not.toContain("NaN");
});

test("the chain of a carving out of date has the out-of-date notice over it, also when no envelope is built", () => {
  // The drawing puts today's setting before the criterion and the last carving's result after it: 90 % to keep beside 71.2 % reached
  const changed = { ...ROOFS, ruleLine: "Performance to keep 90\u00a0%", outOfDate: true };
  const beforeChainOf = (input: ProjectReportInput) => {
    const caption = [...documentOf(input).querySelectorAll("figcaption")].find((each) => withoutNumber(each) === messages.report.chain.caption)!;
    return caption.parentElement!.previousElementSibling!;
  };
  const noEnvelope = { ...base, stages: { ...BUILT, thresholding: "out_of_date", exporting: "missing" }, summary: SUMMARY, criteria: [changed] } as ProjectReportInput;
  expect(chainTexts(noEnvelope)).toEqual(expect.arrayContaining(["Performance to keep 90\u00a0%", "Performance 71.2\u00a0%"]));
  expect(beforeChainOf(noEnvelope).className).toBe("notice");
  expect(beforeChainOf(noEnvelope).textContent).toBe(messages.report.outOfDate);
  // A carving in date has its heading alone over the drawing
  expect(beforeChainOf({ ...base, stages: BUILT, summary: SUMMARY, criteria: [ROOFS] }).localName).toBe("h3");
});

test("the view kept of a Views criterion has one decimal, so a share short of the share required does not read as it", () => {
  // Required 75 %, reached 74.6 %
  const view = { looks_at: "features", view_kept: 0.746, view_kept_start: 0.9, counted: null, regions: [], by_height: [], curve: null };
  const views = { ...ROOFS, name: "Views", mode: "Views", modeKey: "view", scores: null, sky: null, protects: [], settingsLine: null, ruleLine: "Required view 75\u00a0%",
                  result: { ...ROOFS.result!, carving: { ...ROOFS.result!.carving!, performance: null, view } } } as unknown as ReportCriterion;
  const input = { ...base, stages: BUILT, summary: SUMMARY, criteria: [views] };
  expect(chainTexts(input)).toContain("View kept 74.6\u00a0%");
  expect(chainTexts(input)).not.toContain("View kept 75\u00a0%");
  expect(rowsOf(captioned(input, messages.report.stepsTable)).map((row) => row.slice(5))).toEqual([["View kept"], ["74.6\u00a0%"]]);
});

test("the share selected on a Views criterion's curve is written as it was typed, not rounded to a whole percent", () => {
  const view = { looks_at: "features", view_kept: 0.83, view_kept_start: 0.9, counted: null, regions: [], by_height: [],
                 curve: { against: "view_kept", chosen: 0.825, points: [{ value: 0, view_kept: 0.2, volume_kept: 1 }, { value: 1, view_kept: 0.9, volume_kept: 0.1 }] } };
  const views = { ...ROOFS, name: "Views", mode: "Views", modeKey: "view", scores: null, sky: null,
                  result: { ...ROOFS.result!, carving: { ...ROOFS.result!.carving!, performance: null, view } } } as unknown as ReportCriterion;
  const page = documentOf({ ...base, stages: BUILT, summary: SUMMARY, criteria: [views] });
  expect([...page.querySelectorAll("figcaption")].map(withoutNumber)).toContain(messages.report.viewCurve("82.5\u00a0%"));
  expect([...page.querySelectorAll("svg text")].map((each) => each.textContent)).toContain("Selected: 82.5\u00a0%");
});

test("a chain of many criteria is drawn in several drawings, none higher than a page holds, each with its own caption", () => {
  // Twelve criteria, each carving 100 m³ of what the one before it kept
  const criteria = Array.from({ length: 12 }, (_, index) => (
    { ...FACADES, id: String(index + 1), name: `Criterion ${index + 1}`, result: resultOf(String(index + 1), 6238 - 100 * index, 100) }));
  const page = documentOf({ ...base, stages: BUILT, summary: SUMMARY, criteria });
  const captionsOfChain = [messages.report.chain.caption, messages.report.chain.captionContinued];
  const figures = [...page.querySelectorAll("figure")].filter((each) => captionsOfChain.includes(withoutNumber(each.querySelector("figcaption")!)));
  // A drawing is 720 wide and fills the width of the text. Beside its heading and its caption a page of the Word file (A4, margins of 2 cm)
  // holds one about 830 high, a printed page about 910
  const heights = figures.map((each) => Number(each.querySelector("svg")!.getAttribute("viewBox")!.split(" ")[3]));
  expect(Math.max(...heights)).toBeLessThanOrEqual(800);
  expect(figures.length).toBeGreaterThan(1);
  expect(figures.map((each) => withoutNumber(each.querySelector("figcaption")!))).toEqual([captionsOfChain[0], ...figures.slice(1).map(() => captionsOfChain[1])]);
  // Every criterion is drawn once, in the chain's order, and the envelope ends the last drawing
  const texts = figures.flatMap((each) => [...each.querySelectorAll("svg text")].map((text) => text.textContent!));
  expect(texts.filter((words) => /^Criterion \d+$/.test(words))).toEqual(criteria.map(({ name }) => name));
  expect(texts.filter((words) => words === "Carved envelope")).toHaveLength(1);
  expect([...figures.at(-1)!.querySelectorAll("svg text")].map((text) => text.textContent)).toContain("Carved envelope");
});
