import { expect, test } from "vitest";
import { developReport, type Development, type DevelopReport } from "./develop_figures";

const DEVELOPMENT: Development = {
  plot_area: 3000, max_volume_footprint_m2: 2800, floor_area_target: 7500, footprint_cap: 1800, capacity_m2: 10900,
  capacity_footprint_m2: 2800, capacity_storeys: 9, footprint_m2: 1500, storeys: 6, height_m: 20, module_m: 10, binding: "far", envelope_cut: null,
  room_floor_area_m2: 1100, within_rules: { floor_area_m2: 8500, footprint_m2: 1800, storeys: 7, height_m: 23 },
};
const OPTIONS = { reached: 7400, heightLimit: null, terrain: false };
const plain = (text: string) => text.replace(/\s/g, " ");
const rowsOf = (report: DevelopReport) =>
  report.rows.map((row) => [row.kind, row.label, plain(row.floorArea), plain(row.footprint), row.storeys, row.height]);

test("one table: what the rules permit, the envelope alone and within the rules, the buildable form and its extra", () => {
  expect(rowsOf(developReport(DEVELOPMENT, { ...OPTIONS, heightLimit: 30 }))).toEqual([
    ["rules", "Permitted", "7 500", "1 800", "–", "30"],
    ["envelope", "Envelope alone", "10 900", "2 800", "9", "–"],
    ["within", "Envelope + rules", "8 500", "1 800", "7", "23"],
    ["form", "Buildable form", "7 400", "1 500", "6", "20"],
    ["room", "Extra", "1 100", "", "", ""],
  ]);
  const report = developReport(DEVELOPMENT, OPTIONS);
  expect(report.rows.map((row) => row.floorShare)).toEqual(["FAR 2.5", "FAR 3.63", "FAR 2.83", "FAR 2.47", "FAR 0.37"]);
  expect(report.rows[3].footprintShare).toBe("50 %");
});

test("without rules the envelope is one row, with no extra and no share of the plot", () => {
  const nothing = developReport({ ...DEVELOPMENT, floor_area_target: null, footprint_cap: null, plot_area: null, binding: null, room_floor_area_m2: 0 },
                                { ...OPTIONS, terrain: true });
  expect(rowsOf(nothing).map((row) => row[1])).toEqual(["Envelope", "Buildable form"]);
  expect(nothing.rows[1].footprintShare).toBeUndefined();
  expect(nothing.rows[1].floorShare).toBeUndefined();
  expect(nothing.notes).toEqual(["On sloped ground the figures are approximate: floors count from the lowest point of the maximum volume."]);
  expect(developReport(DEVELOPMENT, OPTIONS).notes).toEqual([]);
});

test("the FAR meter: the form, its extra, the cut and what not even the maximum volume holds against FAR; short beyond one module", () => {
  const met = developReport(DEVELOPMENT, OPTIONS);                                       // 100 m² short: a module
  expect(met.meter).toEqual({ permitted: 7500, buildable: 7400, received: 0, extra: 1100, cut: 0, beyond: 0, short: 0, shortShare: null });
  expect(met.limit).toBe("FAR");
  const short = developReport({ ...DEVELOPMENT, binding: "coverage", room_floor_area_m2: 0, envelope_cut: { floor_area_m2: 1600, still_short_m2: 500 } },
                              { ...OPTIONS, reached: 5400 });
  expect(short.meter).toEqual({ permitted: 7500, buildable: 5400, received: 0, extra: 0, cut: 1600, beyond: 500, short: 2100, shortShare: "28" });
  expect(short.limit).toBe("coverage");
  const coverageOnly = developReport({ ...DEVELOPMENT, floor_area_target: null, binding: "coverage" }, OPTIONS);
  expect([coverageOnly.meter, coverageOnly.limit]).toEqual([null, "coverage"]);
});

test("the floors cut, what not even the maximum volume holds and the floors received are rows of their own", () => {
  const report = developReport({ ...DEVELOPMENT, capacity_m2: 6000, binding: "envelope", room_floor_area_m2: 400,
                                 envelope_cut: { floor_area_m2: 1000, still_short_m2: 500 },
                                 transfer: { short_m2: 1500, received_m2: 600, still_short_m2: 900 } }, { ...OPTIONS, reached: 6000 });
  expect(rowsOf(report).slice(4)).toEqual([
    ["room", "Extra", "400", "", "", ""],
    ["received", "Received", "600", "", "", ""],
    ["outside", "Cut", "1 000", "", "", ""],
    ["beyond", "Beyond max volume", "500", "", "", ""],
  ]);
  const withinAModule = developReport({ ...DEVELOPMENT, envelope_cut: { floor_area_m2: 1000, still_short_m2: 50 } }, OPTIONS);
  expect(withinAModule.rows.map((row) => row.kind)).not.toContain("beyond");
});

test("each site with the block's totals, and what the short sites miss against the extra of the others", () => {
  const site = (name: string, target: number, reached: number, extra: number) => ({
    name, plot_area: 1000, floor_area_target: target, footprint_cap: null, floor_area_m2: reached, binding: "far" as const,
    envelope_cut: target - reached > 100 ? { floor_area_m2: target - reached, still_short_m2: 0 } : null, room_floor_area_m2: extra });
  const sites = [site("A", 3000, 2000, 0), site("B", 2000, 2000, 700), site("C", 1000, 950, 300)];
  const report = developReport({ ...DEVELOPMENT, sites }, OPTIONS).sites!;
  expect(report.rows.map((row) => [row.name, plain(row.reached), plain(row.extra), plain(row.cut), row.short])).toEqual([
    ["A", "2 000", "", "1 000", true], ["B", "2 000", "700", "", false], ["C", "950", "300", "", false]]);
  expect([report.total.name, plain(report.total.permits), plain(report.total.extra)]).toEqual(["All sites", "6 000", "1 000"]);
  expect(report.balance).toEqual({ short: 1000, extra: 1000, transferable: 1000, received: null });
  expect(report.transfer).toBe(false);
  const moved = developReport({ ...DEVELOPMENT, sites: sites.map((one) => ({ ...one, room_floor_area_m2: one.name === "B" ? 100 : one.room_floor_area_m2 })),
                                transfer: { short_m2: 1000, received_m2: 600, still_short_m2: 400 } }, OPTIONS).sites!;
  expect(moved.balance).toEqual({ short: 1000, extra: 1000, transferable: 1000, received: 600 });   // the extra before the transfer took from it
  expect(developReport({ ...DEVELOPMENT, sites: [site("B", 2000, 2000, 700)] }, OPTIONS).sites!.balance).toBeNull();
});

test("the five steps compared: the step built is the nearest to the allocation, the least short the first of the smallest", () => {
  const step = (allocation: number, short: number | null) =>
    ({ allocation, floor_area_m2: 7000, footprint_m2: 1500, storeys: 6, height_m: 20, short_m2: short, cut_m2: short ?? 0 });
  const steps = developReport({ ...DEVELOPMENT, by_allocation: [step(0, 900), step(0.25, 400), step(0.5, 400), step(0.75, 600), step(1, 50)] },
                              { ...OPTIONS, allocation: 0.3 }).steps!;
  expect(steps.map((row) => [row.name, row.short, row.current, row.least])).toEqual([
    ["Tallest", "900", false, false], ["Tall", "400", true, false], ["Between", "400", false, false], ["Low", "600", false, false],
    ["Lowest", "0", false, true]]);
  const nearBuilt = developReport({ ...DEVELOPMENT, by_allocation: [step(0, 300), step(0.25, 700), step(0.5, 340), step(0.75, 600), step(1, 800)] },
                                  { ...OPTIONS, allocation: 0.5 }).steps!;
  expect(nearBuilt.map((row) => row.least)).toEqual([false, false, true, false, false]);     // the step built misses 40 m² more: within a module
  const same = developReport({ ...DEVELOPMENT, by_allocation: [step(0, 400), step(0.5, 450), step(1, 420)] }, OPTIONS).steps!;
  expect(same.some((row) => row.least)).toBe(false);                     // within a module of each other: no step is better
  const noFar = developReport({ ...DEVELOPMENT, by_allocation: [step(0, null), step(1, null)] }, OPTIONS).steps!;
  expect(noFar.map((row) => [row.short, row.least])).toEqual([["–", false], ["–", false]]);
  expect(developReport(DEVELOPMENT, OPTIONS).steps).toBeNull();
});

test("each storey's floor area, with the columns of the extra, the cut and the received only when one has some", () => {
  const storeys = developReport({ ...DEVELOPMENT, per_storey: [
    { storey: 0, bottom_m: 0, top_m: 4.5, floor_m2: 1500, extra_m2: 0, cut_m2: 0, received_m2: 0 },
    { storey: 5, bottom_m: 19.5, top_m: 23, floor_m2: 0, extra_m2: 0, cut_m2: 800, received_m2: 0 }] }, OPTIONS).storeys!;
  expect([storeys.extra, storeys.cut, storeys.received]).toEqual([false, true, false]);
  expect(storeys.rows.map((row) => [row.label, row.bottom, plain(row.floor), plain(row.cut)])).toEqual([["1, ground", "0", "1 500", ""], ["6", "19.5", "", "800"]]);
  expect(developReport(DEVELOPMENT, OPTIONS).storeys).toBeNull();
});
