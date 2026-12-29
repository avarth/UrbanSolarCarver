// @vitest-environment node
import { expect, test } from "vitest";
import { developReport, developReportOfSettings, emptySitesNote, floorAreaUnit, type Development, type DevelopReport } from "./develop_figures";

const DEVELOPMENT: Development = {
  plot_area: 3000, max_volume_footprint_m2: 2800, floor_area_target: 7500, footprint_cap: 1800, capacity_m2: 10900,
  capacity_footprint_m2: 2800, capacity_storeys: 9, footprint_m2: 1500, storeys: 6, height_m: 20, module_m: 10, binding: "far", counted_short_m2: 0, envelope_cut: null,
  room_floor_area_m2: 1100, within_rules: { floor_area_m2: 8500, footprint_m2: 1800, storeys: 7, height_m: 23 },
};
const OPTIONS = { reached: 7400, heightLimit: null, terrain: false };
const plain = (text: string) => text.replace(/\s/g, " ");
const rowsOf = (report: DevelopReport) =>
  report.rows.map((row) => [row.kind, row.label, plain(row.floorArea), plain(row.footprint), row.storeys, row.height]);

test("one table: what the rules permit, the envelope alone and within the rules and the buildable form; the extra in the meter", () => {
  expect(rowsOf(developReport(DEVELOPMENT, { ...OPTIONS, heightLimit: 30 }))).toEqual([
    ["rules", "Permitted by planning limits", "7 500", "1 800", "–", "30"],
    ["envelope", "Maximum in the envelope", "10 900", "2 800", "9", "–"],
    ["within", "Within planning limits", "8 500", "1 800", "7", "23"],
    ["form", "Massing", "7 400", "1 500", "6", "20"],
  ]);
  // Without a FAR there is no meter, so the extra within coverage is a row of the table
  expect(rowsOf(developReport({ ...DEVELOPMENT, floor_area_target: null }, OPTIONS)).at(-1)).toEqual(["room", "Unused in the envelope", "1 100", "", "", ""]);
  const report = developReport(DEVELOPMENT, OPTIONS);
  expect(report.rows[3].footprintShare).toBe("50 %");
  expect(plain(report.rows[2].floorTitle!)).toBe("8 500 m², FAR 2.83, 113 % of FAR");            // every unit in the tooltip
});

test("floor areas in the unit chosen: a share of what FAR permits, FAR, or m²; m² when the unit has nothing to read against", () => {
  const inUnit = (unit: "share" | "far" | "m2") => developReport(DEVELOPMENT, { ...OPTIONS, unit });
  expect(inUnit("share").rows.map((row) => row.floorArea)).toEqual(["100 %", "145 %", "113 %", "99 %"]);
  expect(inUnit("far").rows.map((row) => row.floorArea)).toEqual(["2.5", "3.63", "2.83", "2.47"]);
  expect(floorAreaUnit("share", 7500, 3000).text(30)).toBe("<1 %");
  expect([inUnit("share").unit, inUnit("share").units]).toEqual(["share", ["share", "far", "m2"]]);
  const noFar = developReport({ ...DEVELOPMENT, floor_area_target: null }, { ...OPTIONS, unit: "share" });
  expect([noFar.unit, noFar.units]).toEqual(["m2", ["far", "m2"]]);
  const short = developReport({ ...DEVELOPMENT, counted_short_m2: 2100 }, { ...OPTIONS, reached: 5400, unit: "share" }).meter!.figures;
  expect(short).toEqual({ label: "Massing", built: "72 %", of: "of permitted", status: "Limited by FAR" });
  const inM2 = developReport(DEVELOPMENT, { ...OPTIONS, reached: 5400 }).meter!.figures;
  expect([inM2.built, inM2.of].map(plain)).toEqual(["5 400", "of 7 500 m² permitted"]);
  expect(developReport({ ...DEVELOPMENT, binding: "coverage", counted_short_m2: 2100 }, { ...OPTIONS, reached: 5400, unit: "far" }).meter!.figures)
    .toEqual({ label: "Massing", built: "FAR 1.8", of: "of 2.5 permitted", status: "Limited by coverage" });
  // Short by more than a module but less than half a hundredth of the plot: "<0.01", not "0"
  expect(floorAreaUnit("far", 7500, 3000).text(12)).toBe("<0.01");
});

test("without rules the envelope is one row, with no extra and no share of the plot", () => {
  const nothing = developReport({ ...DEVELOPMENT, floor_area_target: null, footprint_cap: null, plot_area: null, binding: null, room_floor_area_m2: 0 },
                                { ...OPTIONS, terrain: true });
  expect(rowsOf(nothing).map((row) => row[1])).toEqual(["Maximum in the envelope", "Massing"]);
  expect(nothing.rows[1].footprintShare).toBeUndefined();
  expect(nothing.units).toEqual(["m2"]);
  expect(nothing.notes).toEqual(["On sloped ground the figures are approximate, because storeys are measured from the lowest point of the maximum volume."]);
  expect(developReport(DEVELOPMENT, OPTIONS).notes.map(plainSpaces)).toEqual(["Site area 3 000 m²."]);
});

test("the note under the table names the site area the footprint shares are read against, and says when it is the footprint", () => {
  const footprintOnly = developReport({ ...DEVELOPMENT, plot_area: 2800 }, OPTIONS);
  expect(footprintOnly.notes.map(plainSpaces)).toEqual(["Site area 2 800 m², the footprint of the maximum volume (no site area is set)."]);
});

/** *text* with its no-break and narrow spaces as plain ones. */
function plainSpaces(text: string): string {
  return text.replace(/[\u00a0\u202f]/g, " ");
}

test("the FAR meter: the form, its extra, the cut and what not even the maximum volume holds against FAR; short when the engine counts it so", () => {
  const met = developReport(DEVELOPMENT, OPTIONS);                                       // 100 m² missing, which the engine does not count
  expect(met.meter).toMatchObject({ permitted: 7500, buildable: 7400, received: 0, extra: 1100, cut: 0, beyond: 0, short: 0 });
  expect(met.meter!.figures.status).toBe("FAR reached");
  // A massing built before the engine counted the shortfall: neither reached nor short
  const older = developReport({ ...DEVELOPMENT, counted_short_m2: undefined }, { ...OPTIONS, reached: 5400 }).meter!;
  expect([older.short, older.figures.status]).toEqual([0, null]);
  expect(met.limit).toBe("FAR");
  const short = developReport({ ...DEVELOPMENT, binding: "coverage", counted_short_m2: 2100, room_floor_area_m2: 0, envelope_cut: { floor_area_m2: 1600, still_short_m2: 500 } },
                              { ...OPTIONS, reached: 5400 });
  expect(short.meter).toMatchObject({ permitted: 7500, buildable: 5400, received: 0, extra: 0, cut: 1600, beyond: 500, short: 2100 });
  expect(short.limit).toBe("coverage");
  const coverageOnly = developReport({ ...DEVELOPMENT, floor_area_target: null, binding: "coverage" }, OPTIONS);
  expect([coverageOnly.meter, coverageOnly.limit]).toEqual([null, "coverage"]);
  // A height limit alone (no FAR, no coverage cap that trims) names itself
  const heightOnly = developReport({ ...DEVELOPMENT, floor_area_target: null, footprint_cap: null, binding: "height_limit" },
                                   { ...OPTIONS, heightLimit: 11 });
  expect([heightOnly.meter, heightOnly.limit]).toEqual([null, "height limit"]);
});

test("with a FAR the extra, the floors received, the cut and what not even the maximum volume holds are the meter's, not rows", () => {
  const report = developReport({ ...DEVELOPMENT, capacity_m2: 6000, binding: "envelope", counted_short_m2: 900, room_floor_area_m2: 400,
                                 envelope_cut: { floor_area_m2: 1000, still_short_m2: 500 },
                                 transfer: { short_m2: 1500, received_m2: 600, still_short_m2: 900 } }, { ...OPTIONS, reached: 6000 });
  expect(report.rows.map((row) => row.kind)).toEqual(["rules", "envelope", "within", "form"]);
  expect([report.meter!.received, report.meter!.extra, report.meter!.beyond]).toEqual([600, 400, 500]);
});

test("a shortfall the envelope cut nothing of is short beyond the maximum volume, not cut", () => {
  // FAR above what the uncarved maximum volume holds: the engine writes a cut of 0 and the whole shortfall as still short
  const report = developReport({ ...DEVELOPMENT, floor_area_target: 3000, binding: "envelope", counted_short_m2: 840, room_floor_area_m2: 0,
                                 envelope_cut: { floor_area_m2: 0, still_short_m2: 840 } }, { ...OPTIONS, reached: 2160 });
  expect(report.meter).toMatchObject({ cut: 0, beyond: 840, short: 840 });
  const site = { name: "A", plot_area: 600, floor_area_target: 3000, footprint_cap: null, floor_area_m2: 2160, binding: "envelope" as const,
                 envelope_cut: { floor_area_m2: 0, still_short_m2: 840 }, room_floor_area_m2: 0 };
  expect(developReport({ ...DEVELOPMENT, sites: [site] }, OPTIONS).sites!.rows[0].cut).toBe("");
});

test("with a FAR on some sites only, the All sites row gives the permitted floor area with its unit, not a bare number under FAR", () => {
  const site = (name: string, target: number | null) => ({ name, plot_area: 1000, floor_area_target: target, footprint_cap: null,
                                                           floor_area_m2: 1000, binding: null, envelope_cut: null, room_floor_area_m2: 0 });
  const report = developReport({ ...DEVELOPMENT, sites: [site("A", 2500), site("B", null)] }, { ...OPTIONS, unit: "far" }).sites!;
  expect(report.rows.map((row) => row.permits)).toEqual(["2.5", "no limit"]);
  expect(plain(report.total.permits)).toBe("2 500 m²");
});

test("each site with the block's totals, and what the short sites miss against the extra of the others", () => {
  const site = (name: string, target: number, reached: number, extra: number) => ({
    name, plot_area: 1000, floor_area_target: target, footprint_cap: null, floor_area_m2: reached, binding: "far" as const,
    counted_short_m2: target - reached > 100 ? target - reached : 0, envelope_cut: target - reached > 100 ? { floor_area_m2: target - reached, still_short_m2: 0 } : null, room_floor_area_m2: extra });
  const sites = [site("A", 3000, 2000, 0), site("B", 2000, 2000, 700), site("C", 1000, 950, 300)];
  const report = developReport({ ...DEVELOPMENT, sites }, OPTIONS).sites!;
  expect(report.rows.map((row) => [row.name, plain(row.reached), plain(row.extra), plain(row.cut), row.short])).toEqual([
    ["A", "2 000", "", "1 000", true], ["B", "2 000", "700", "", false], ["C", "950", "300", "", false]]);
  expect([report.total.name, plain(report.total.permits), plain(report.total.extra)]).toEqual(["All sites", "6 000", "1 000"]);
  expect(report.balance).toEqual({ short: 1000, extra: 1000, transferable: 1000, received: null, permitted: 6000 });
  expect(report.transfer).toBe(false);
  const moved = developReport({ ...DEVELOPMENT, sites: sites.map((one) => ({ ...one, room_floor_area_m2: one.name === "B" ? 100 : one.room_floor_area_m2 })),
                                transfer: { short_m2: 1000, received_m2: 600, still_short_m2: 400 } }, OPTIONS).sites!;
  expect(moved.balance).toEqual({ short: 1000, extra: 1000, transferable: 1000, received: 600, permitted: 6000 });   // the extra before the transfer took from it
  // The meter counts what is still short after the transfer: the form, the floors received and the cut add up to FAR
  const afterTransfer = developReport({ ...DEVELOPMENT, counted_short_m2: 400, sites, transfer: { short_m2: 1000, received_m2: 600, still_short_m2: 400 } }, OPTIONS).meter!;
  expect([afterTransfer.received, afterTransfer.short, afterTransfer.cut]).toEqual([600, 400, 400]);
  expect(developReport({ ...DEVELOPMENT, sites: [site("B", 2000, 2000, 700)] }, OPTIONS).sites!.balance).toBeNull();
});

test("the five steps compared: the step built is the nearest to the allocation, the least short the first of the smallest", () => {
  const step = (allocation: number, short: number | null) =>
    ({ allocation, floor_area_m2: 7000, footprint_m2: 1500, storeys: 6, height_m: 20, short_m2: short,
       counted_short_m2: short !== null && short <= 100 ? 0 : short, cut_m2: short ?? 0 });
  const steps = developReport({ ...DEVELOPMENT, by_allocation: [step(0, 900), step(0.25, 400), step(0.5, 400), step(0.75, 600), step(1, 50)] },
                              { ...OPTIONS, allocation: 0.3 }).steps!;
  expect(steps.map((row) => [row.name, row.short, row.current, row.least])).toEqual([
    ["Most vertical", "900", false, false], ["Vertical", "400", true, false], ["Intermediate", "400", false, false], ["Spread", "600", false, false],
    ["Most spread", "50", false, true]]);         // not counted: it reaches FAR, and the table still says what is missing
  expect(steps[4].shortM2).toBe(0);
  expect(steps.map((row) => row.allocation)).toEqual([0, 0.25, 0.5, 0.75, 1]);      // what a click on a step sets
  const nearBuilt = developReport({ ...DEVELOPMENT, by_allocation: [step(0, 300), step(0.25, 700), step(0.5, 340), step(0.75, 600), step(1, 800)] },
                                  { ...OPTIONS, allocation: 0.5 }).steps!;
  expect(nearBuilt.map((row) => row.least)).toEqual([false, false, true, false, false]);     // the step built misses 40 m² more: within a module
  const same = developReport({ ...DEVELOPMENT, by_allocation: [step(0, 400), step(0.5, 450), step(1, 420)] }, OPTIONS).steps!;
  expect(same.some((row) => row.least)).toBe(false);                     // within a module of each other: no step is better
  const noFar = developReport({ ...DEVELOPMENT, by_allocation: [step(0, null), step(1, null)] }, OPTIONS).steps!;
  expect(noFar.map((row) => [row.short, row.least])).toEqual([["–", false], ["–", false]]);
  expect(developReport(DEVELOPMENT, OPTIONS).steps).toBeNull();
});

test("the meter's figure counts the floors received, as its verdict does, and its label says so", () => {
  const figures = (received: number, unit: "share" | "far" | "m2") => developReport(
    { ...DEVELOPMENT, transfer: { short_m2: received, received_m2: received, still_short_m2: 0 } }, { ...OPTIONS, reached: 5500, unit }).meter!.figures;
  const share = figures(2000, "share");
  expect([share.label, share.built, share.of, share.status].map((text) => plain(text!))).toEqual(["Massing with floors received", "100 %", "of permitted", "FAR reached"]);
  expect(figures(2000, "far").built).toBe("FAR 2.5");
  expect(plain(figures(2000, "m2").built)).toBe("7 500");
  expect([figures(0, "share").label, plain(figures(0, "share").built)]).toEqual(["Massing", "73 %"]);      // the transfer on, nothing to move
});

test("each storey's floor area, with the columns of the extra, the cut and the received only when one has some", () => {
  const storeys = developReport({ ...DEVELOPMENT, per_storey: [
    { storey: 0, bottom_m: 0, top_m: 4.5, floor_m2: 1500, extra_m2: 0, cut_m2: 0, received_m2: 0 },
    { storey: 5, bottom_m: 19.5, top_m: 23, floor_m2: 0, extra_m2: 0, cut_m2: 800, received_m2: 0 }] }, OPTIONS).storeys!;
  expect([storeys.extra, storeys.cut, storeys.received]).toEqual([false, true, false]);
  expect(storeys.rows.map((row) => [row.label, row.bottom, plain(row.floor), row.cutM2])).toEqual([["1, ground", "0", "1 500", 0], ["6", "19.5", "", 800]]);
  expect(developReport(DEVELOPMENT, OPTIONS).storeys).toBeNull();
});

test("a site the rules over all sites leave empty is named, with the setting to change and the nearest step that fills it", () => {
  const steps = [{ allocation: 0, floor_area_m2: 7400, footprint_m2: 1500, storeys: 6, height_m: 20, short_m2: 100, cut_m2: 0, empty_sites: ["Site 4"] }, { allocation: 0.25, floor_area_m2: 7400, footprint_m2: 1500, storeys: 6, height_m: 20, short_m2: 100, cut_m2: 0, empty_sites: ["Site 4"] }, { allocation: 0.5, floor_area_m2: 7400, footprint_m2: 1500, storeys: 6, height_m: 20, short_m2: 100, cut_m2: 0, empty_sites: [] }, { allocation: 0.75, floor_area_m2: 7400, footprint_m2: 1500, storeys: 6, height_m: 20, short_m2: 100, cut_m2: 0, empty_sites: [] }, { allocation: 1, floor_area_m2: 7400, footprint_m2: 1500, storeys: 6, height_m: 20, short_m2: 100, cut_m2: 0, empty_sites: [] }];
  const pooled: Development = { ...DEVELOPMENT, binding: "coverage", empty_sites: ["Site 4"], by_allocation: steps };
  expect(emptySitesNote(pooled, 0)).toBe("Site 4 has no floor area, because the other sites already use all the site coverage "
    + "that the rules permit. Set Apply the rules to: Each site on its own, or set Vertical vs spread development to Intermediate.");
  // No step fills every site: only rules per site is offered; two sites named together
  const stuck = { ...pooled, binding: "far" as const, empty_sites: ["Site 3", "Site 4"], by_allocation: steps.map((step) => ({ ...step, empty_sites: ["Site 4"] })) };
  expect(emptySitesNote(stuck, 0)).toBe("Site 3 and Site 4 have no floor area, because the other sites "
    + "already use all the floor area that FAR permits. Set Apply the rules to: Each site on its own.");
  expect(emptySitesNote({ ...pooled, empty_sites: [] }, 0)).toBeNull();
  expect(emptySitesNote(DEVELOPMENT, 0)).toBeNull();                    // rules per site or one site: no list at all
});

test("the figures from the settings as Develop shows them: the shared height limit unless each site has its own rules; none without plates", () => {
  const settings: Record<string, unknown> = { height_limit: 21, allocation: 0.5, rules_per_site: false };
  const plates = { plates: [], floor_area_m2_per_floor: [], total_floor_area_m2: 7400, development: DEVELOPMENT };
  const shown = (name: string) => settings[name] ?? null;
  expect(developReportOfSettings(shown, plates, false, false, "m2")).toEqual(
    developReport(DEVELOPMENT, { ...OPTIONS, heightLimit: 21, allocation: 0.5, unit: "m2" }));
  settings.rules_per_site = true;                                       // the shared rules, on each site on its own
  expect(developReportOfSettings(shown, plates, true, false, "m2")).toEqual(
    developReport(DEVELOPMENT, { ...OPTIONS, heightLimit: 21, allocation: 0.5, unit: "m2" }));
  settings.site_rules = { "Site 1": { height_limit: 12 } };
  expect(developReportOfSettings(shown, plates, true, false, "m2")).toEqual(
    developReport(DEVELOPMENT, { ...OPTIONS, heightLimit: null, allocation: 0.5, unit: "m2" }));
  expect(developReportOfSettings(shown, null, false, false, "m2")).toBeNull();
  expect(developReportOfSettings(shown, { ...plates, development: undefined }, false, false, "m2")).toBeNull();
});
