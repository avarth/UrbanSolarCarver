import { expect, test } from "vitest";
import { developReport, type Development, type DevelopReport } from "./develop_figures";

const DEVELOPMENT: Development = {
  plot_area: 3000, max_volume_footprint_m2: 2800, floor_area_target: 7500, footprint_cap: 1800, capacity_m2: 10900,
  capacity_footprint_m2: 2800, capacity_storeys: 9, footprint_m2: 1500, storeys: 6, height_m: 20, module_m: 10, binding: "far", envelope_cut: null,
};
const OPTIONS = { reached: 7400, heightLimit: null, terrain: false };
const plain = (text: string) => text.replace(/\s/g, " ");
const rowsOf = (report: DevelopReport) =>
  report.rows.map((row) => [row.kind, row.label, plain(row.floorArea), plain(row.footprint), row.storeys, row.height]);

test("one table: what the rules permit, what the envelope holds and this form, as floor area, footprint, storeys and height", () => {
  expect(rowsOf(developReport(DEVELOPMENT, { ...OPTIONS, heightLimit: 30 }))).toEqual([
    ["rules", "Permitted", "7 500", "1 800", "–", "30"],
    ["envelope", "Envelope", "10 900", "2 800", "9", "–"],
    ["form", "Buildable form", "7 400", "1 500", "6", "20"],
  ]);
  expect(developReport(DEVELOPMENT, OPTIONS).rows[2].footprintShare).toBe("50 % of plot");
});

test("the status line says how this form stands against FAR and the limit that binds; short beyond one module", () => {
  expect(developReport(DEVELOPMENT, OPTIONS).status).toEqual({ text: "FAR met, limited by FAR.", short: false });     // 100 m² is a module
  const short = developReport({ ...DEVELOPMENT, binding: "coverage" }, { ...OPTIONS, reached: 5400 });
  expect({ ...short.status, text: plain(short.status!.text) }).toEqual({ text: "2 100 m² short of FAR, limited by coverage.", short: true });
  expect(developReport({ ...DEVELOPMENT, floor_area_target: null, binding: "coverage" }, OPTIONS).status).toEqual({ text: "Limited by coverage.", short: false });
  expect(developReport({ ...DEVELOPMENT, floor_area_target: null, footprint_cap: null, binding: null }, OPTIONS).status).toBeNull();
});

test("the extra within the envelope, the floors cut by it and what not even the maximum volume holds are rows of their own", () => {
  const report = developReport({ ...DEVELOPMENT, capacity_m2: 6000, binding: "envelope", room_floor_area_m2: 400,
                                 envelope_cut: { floor_area_m2: 1000, still_short_m2: 500 } }, { ...OPTIONS, reached: 6000 });
  expect(rowsOf(report).slice(3)).toEqual([
    ["room", "Extra", "400", "", "", ""],
    ["outside", "Cut", "1 000", "", "", ""],
    ["beyond", "Beyond max volume", "500", "", "", ""],
  ]);
  const withinAModule = developReport({ ...DEVELOPMENT, envelope_cut: { floor_area_m2: 1000, still_short_m2: 50 } }, OPTIONS);
  expect(withinAModule.rows.map((row) => row.kind)).not.toContain("beyond");
});

test("without rules the table has no rules row and no share of the plot; a terrain adds its note", () => {
  const nothing = developReport({ ...DEVELOPMENT, floor_area_target: null, footprint_cap: null, plot_area: null, binding: null }, { ...OPTIONS, terrain: true });
  expect(rowsOf(nothing).map((row) => row[0])).toEqual(["envelope", "form"]);
  expect(rowsOf(nothing)[1][3]).toBe("1 500");
  expect(nothing.rows[1].footprintShare).toBeUndefined();
  expect(nothing.notes).toEqual(["On sloped ground the figures are approximate: floors count from the lowest point of the maximum volume."]);
  expect(developReport(DEVELOPMENT, OPTIONS).notes).toEqual([]);
});
