import { expect, test } from "vitest";
import { developReport, type Development } from "./develop_figures";

const DEVELOPMENT: Development = {
  plot_area: 3000, max_volume_footprint_m2: 2800, floor_area_target: 7500, footprint_cap: 1800, capacity_m2: 10900,
  capacity_footprint_m2: 2800, capacity_storeys: 9, footprint_m2: 1500, storeys: 6, height_m: 20, module_m: 10, binding: "far", envelope_cut: null,
};
const OPTIONS = { reached: 7400, typedPlotArea: false, terrain: false };
const plain = (text: string | null | undefined) => text?.replace(/\s/g, " ") ?? null;

test("three tiles: what FAR permits, what the envelope holds, what this form reaches", () => {
  const report = developReport(DEVELOPMENT, OPTIONS);
  expect(report.tiles.map((tile) => [tile.label, plain(tile.value), tile.unit])).toEqual([
    ["FAR permits", "7 500", "m²"], ["Envelope holds", "10 900", "m²"], ["This form", "7 400", "m²"],
  ]);
});

test("the verdict says how much of FAR this form reaches, what the envelope holds beyond it, and the limit", () => {
  expect(developReport(DEVELOPMENT, OPTIONS).verdict).toEqual({ text: expect.stringContaining("Limited by FAR."), short: false });
  expect(plain(developReport(DEVELOPMENT, OPTIONS).verdict?.text)).toBe(
    "This form reaches 7 400 of the 7 500 m² FAR permits. The envelope holds 3 400 m² more than FAR permits. Limited by FAR.");
  const short = developReport({ ...DEVELOPMENT, capacity_m2: 6000, binding: "envelope" }, { ...OPTIONS, reached: 6000 });
  expect(plain(short.verdict?.text)).toBe("This form reaches 6 000 of the 7 500 m² FAR permits: 1 500 m² short. Limited by the envelope.");
  expect(short.verdict?.short).toBe(true);
});

test("coverage can leave the form short of FAR while the envelope holds more: the verdict measures this form", () => {
  const report = developReport({ ...DEVELOPMENT, binding: "coverage" }, { ...OPTIONS, reached: 5400 });
  expect(plain(report.verdict?.text)).toBe(
    "This form reaches 5 400 of the 7 500 m² FAR permits: 2 100 m² short. The envelope holds 3 400 m² more than FAR permits. Limited by coverage.");
  expect(report.verdict?.short).toBe(true);
});

const keyOf = (report: ReturnType<typeof developReport>) => report.key.map((line) => [line.kind, plain(line.text)]);

test("the key of the view: this form, the room it could still take within coverage, the floors the envelope cuts", () => {
  expect(keyOf(developReport(DEVELOPMENT, OPTIONS))).toEqual([["form", "This form: 7 400 m² on 1 500 m² (50 % of the plot), 6 storeys, 20 m high."]]);
  const report = developReport({ ...DEVELOPMENT, capacity_m2: 6000, binding: "envelope", room_floor_area_m2: 400,
                                 envelope_cut: { floor_area_m2: 1900, still_short_m2: 0 } }, { ...OPTIONS, reached: 5600 });
  expect(keyOf(report)).toEqual([
    ["form", "This form: 5 600 m² on 1 500 m² (50 % of the plot), 6 storeys, 20 m high."],
    ["room", "Room left: 400 m² more fits in the envelope within coverage, if FAR allowed it."],
    ["outside", "Cut by the envelope: 1 900 m², the floors this form needs beyond the envelope to reach FAR."],
  ]);
  const noCap = developReport({ ...DEVELOPMENT, footprint_cap: null, room_floor_area_m2: 400 }, OPTIONS);
  expect(plain(noCap.key[1].text)).toBe("Room left: 400 m² more fits in the envelope, if FAR allowed it.");
});

test("when even the maximum volume cannot hold what FAR permits, the key says how much does not fit", () => {
  const report = developReport({ ...DEVELOPMENT, capacity_m2: 6000, binding: "envelope", envelope_cut: { floor_area_m2: 1000, still_short_m2: 500 } },
                               { ...OPTIONS, reached: 6000 });
  expect(plain(report.key.at(-1)!.text)).toBe(
    "Cut by the envelope: 1 000 m², the floors this form needs beyond the envelope to reach FAR. The last 500 m² does not fit even in the maximum volume.");
});

test("the notes give the coverage cap and the envelope's full fill", () => {
  expect(developReport(DEVELOPMENT, OPTIONS).notes.map(plain)).toEqual([
    "Coverage permits up to 1 800 m² of footprint.",
    "The envelope filled: 2 800 m² footprint, 9 storeys, at a 10 m module.",
  ]);
});

test("without FAR there is no FAR tile and no verdict but the limit; a typed plot area and a terrain add their notes", () => {
  const coverageOnly = developReport({ ...DEVELOPMENT, floor_area_target: null, binding: "coverage" }, { ...OPTIONS, typedPlotArea: true, terrain: true });
  expect(coverageOnly.tiles.map((tile) => tile.label)).toEqual(["Envelope holds", "This form"]);
  expect(coverageOnly.verdict).toEqual({ text: "Limited by coverage.", short: false });
  expect(coverageOnly.notes.map(plain)).toContain("The maximum volume covers 2 800 m².");
  expect(coverageOnly.notes).toContain("On sloped ground the figures are approximate: floors count from the lowest point of the maximum volume.");
  const nothing = developReport({ ...DEVELOPMENT, floor_area_target: null, footprint_cap: null, plot_area: null, binding: null }, OPTIONS);
  expect(nothing.verdict).toBeNull();
  expect(plain(nothing.key[0].text)).toBe("This form: 7 400 m² on 1 500 m², 6 storeys, 20 m high.");
});
