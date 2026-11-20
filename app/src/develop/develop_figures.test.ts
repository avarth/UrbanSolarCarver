import { expect, test } from "vitest";
import { developFigures, type Development } from "./develop_figures";

const DEVELOPMENT: Development = {
  plot_area: 3000, max_volume_footprint_m2: 2800, floor_area_target: 7500, footprint_cap: 1800, capacity_m2: 10900,
  capacity_footprint_m2: 2800, capacity_storeys: 9, footprint_m2: 1500, storeys: 6, height_m: 20, module_m: 10, binding: "far",
};
const plain = (lines: string[]) => lines.map((line) => line.replace(/\s/g, " "));
const OPTIONS = { reached: 7400, typedPlotArea: false, terrain: false };

test("the figures say what the rules permit, what the envelope holds, what the form reaches, the case and the limit", () => {
  expect(plain(developFigures(DEVELOPMENT, OPTIONS))).toEqual([
    "Rules permit 7 500 m² of floor (2.5 × 3 000 m² plot), on up to 1 800 m² of footprint.",
    "The envelope holds 10 900 m² at a 10 m module, on 2 800 m², in 9 storeys.",
    "This form: 7 400 m² of floor on 1 500 m² (50 % of the plot), 6 storeys, 20 m high.",
    "The envelope holds 3 400 m² more than FAR permits.",
    "Limited by FAR.",
  ]);
});

test("an envelope that holds less than FAR permits says how much is short", () => {
  const short = { ...DEVELOPMENT, capacity_m2: 6000, binding: "envelope" as const };
  const lines = plain(developFigures(short, { ...OPTIONS, reached: 6000 }));
  expect(lines).toContain("The envelope holds 6 000 of the 7 500 m² FAR permits: 1 500 m² short.");
  expect(lines).toContain("Limited by the envelope.");
});

test("without FAR there is no rules line, no case line, and coverage alone names its cap", () => {
  const coverageOnly = { ...DEVELOPMENT, floor_area_target: null, binding: "coverage" as const };
  const lines = plain(developFigures(coverageOnly, OPTIONS));
  expect(lines[0]).toBe("Rules permit up to 1 800 m² of footprint.");
  expect(lines.some((line) => line.includes("FAR permits"))).toBe(false);
  expect(lines).toContain("Limited by coverage.");
});

test("nothing set: only the envelope and the form, no limit", () => {
  const nothing = { ...DEVELOPMENT, floor_area_target: null, footprint_cap: null, plot_area: null, binding: null };
  const lines = plain(developFigures(nothing, OPTIONS));
  expect(lines).toEqual([
    "The envelope holds 10 900 m² at a 10 m module, on 2 800 m², in 9 storeys.",
    "This form: 7 400 m² of floor on 1 500 m², 6 storeys, 20 m high.",
  ]);
});

test("a typed plot area shows the maximum volume's footprint, and a terrain the note on sloped ground", () => {
  const lines = plain(developFigures(DEVELOPMENT, { ...OPTIONS, typedPlotArea: true, terrain: true }));
  expect(lines).toContain("The maximum volume covers 2 800 m².");
  expect(lines).toContain("On sloped ground the figures are approximate: floors count from the lowest point of the maximum volume.");
  expect(plain(developFigures(DEVELOPMENT, OPTIONS)).some((line) => line.startsWith("The maximum volume covers"))).toBe(false);
});

test("the height limit names itself as the limit", () => {
  expect(plain(developFigures({ ...DEVELOPMENT, binding: "height_limit" }, OPTIONS))).toContain("Limited by the height limit.");
});
