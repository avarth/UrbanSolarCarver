// @vitest-environment node
import { expect, test } from "vitest";
import { messages } from "../messages";
import type { FeatureMeans, StudyValues, StudyValuesHeader } from "../viewer/study_values_decoder";
import { seenFrom, type Viewpoint } from "../viewer/viewpoint";
import { viewStudyCardOf } from "./view_study_card";
import { unsuitableText, viewMethodOf, viewSurfaceNotesOf, viewpointLineOf, viewWarningsOf } from "./view_study_words";

// One patch each: level and facing up; upright and facing south, or north (its corners wound the other way).
const UP = [0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0];
const SOUTH = [0, 0, 0, 1, 0, 0, 1, 0, 1, 0, 0, 1];
const NORTH = [0, 0, 0, 0, 0, 1, 1, 0, 1, 1, 0, 0];
const METHOD = { downward_within_deg: 25.8, direction_count: 720, feature_cell_height_deg: null, lines_per_cell: null, person_height_m: 1.5, standing_max_slope_deg: 20, sample_spacing_m: 1, origin_offset_m: 0.01, surface_tolerance_m: null, ray_length_m: 3000,
                 roof_reach_m: 0.2, ground_max_slope_deg: 45.6, feature_cell_deg: null };

const arrays = (columns: Record<string, number[]>) => Object.fromEntries(Object.entries(columns).map(([name, values]) => [name, Float32Array.from(values)]));
/** Values seen from *viewpoint*; a standing person has those of *standing* (the same when absent). */
function seen(viewpoint: Viewpoint, patches: number[][], columns: Record<string, number[]>, header: Partial<StudyValuesHeader> = {}, marks: Partial<StudyValues> = {},
              included = false, standing = columns) {
  return seenFrom({
    header: { frame: [0, 0, 0], point_count: patches.length, columns: Object.keys(columns), unit: "%", geometry: "envelope", geometry_point_count: 0,
              view_from: "surfaces", below_horizon_open: false, features: null, ...header },
    quads: Float32Array.from(patches.flat()), values: arrays(columns), standing: arrays(standing), steep: Uint8Array.from(patches.map((patch) => (patch === UP ? 0 : 1))),
    ...marks,
  }, viewpoint, included);
}

test("each case of a facade study has its mean, and what it loses against the case it is compared with", () => {
  const card = viewStudyCardOf(seen("surface", [SOUTH, SOUTH], { without_context: [50, 50], open: [32, 30], max_volume: [17, 17], envelope: [26, 26] }), "envelope", 30, 0);
  expect([card.from, card.viewpoint]).toEqual(["surfaces", "surface"]);
  const { rows } = card;
  expect(rows.map((row) => row.case)).toEqual(["without_context", "none", "max_volume", "envelope"]);
  expect(rows.map((row) => row.mean)).toEqual([50, 31, 17, 26]);
  expect(rows.map((row) => row.lost === null ? null : Number(row.lost.toFixed(2)))).toEqual([null, 0.38, 0.45, 0.16]);
  expect(rows.map((row) => row.shareAtTarget)).toEqual([1, 1, 0, 0]);
  expect(rows.map((row) => row.loss?.large ?? null)).toEqual([null, 1, 1, 0]);      // the envelope takes 19 % and 13 %
});

test("a standing person counts the level surfaces with the values of their eyes, a facade the steep ones with its own", () => {
  const of = (viewpoint: Viewpoint, included = false) =>
    viewStudyCardOf(seen(viewpoint, [UP, SOUTH, SOUTH], { open: [50, 40, 30] }, { geometry: "none" }, {}, included, { open: [90, 80, 70] }), "none", null, 0);
  expect(of("standing").rows[0].mean).toBe(90);
  expect(of("standing").unsuitableShare).toBeCloseTo(2 / 3);
  expect(of("surface").rows[0].mean).toBe(35);
  expect(of("surface").unsuitableShare).toBeCloseTo(1 / 3);
  expect(of("standing", true).rows[0].mean).toBe(80);
  expect(of("standing", true)).toMatchObject({ included: true, unsuitableShare: expect.closeTo(2 / 3) });
});

test("surfaces that all suit the other viewpoint leave no figure, and the card says so", () => {
  const card = viewStudyCardOf(seen("standing", [SOUTH], { open: [40] }, { geometry: "none", method: METHOD }), "none", null, 0);
  expect(card.rows).toEqual([]);
  expect(viewWarningsOf(card)).toEqual(["There is no result, because every surface is steeper than 20° and a person cannot stand on it. Choose Facade or window, or include these surfaces."]);
});

test("a case that sees nothing at all has no share lost against it", () => {
  expect(viewStudyCardOf(seen("surface", [SOUTH], { open: [0], max_volume: [0] }), "max_volume", null, 0).rows[1].lost).toBeNull();
});

test("the points left out are in no figure, and the share that faces away counts the rest alone", () => {
  // Under the building, inside a neighbor, facing away, and two that count; the two level ones do not suit a facade but are left out already.
  const points = [[UP, UP, SOUTH, NORTH, NORTH], { open: [0, 0, 0, 60, 40], max_volume: [0, 0, 0, 30, 20] }, {},
                  { covered: Uint8Array.from([1, 0, 0, 0, 0]), leftOut: Uint8Array.from([0, 1, 2, 0, 0]) }] as const;
  const card = viewStudyCardOf(seen("surface", [...points[0]], points[1] as never, points[2], points[3]), "max_volume", null, 0);
  expect(card.rows[0].mean).toBe(50);
  expect(card.facesAwayShare).toBeCloseTo(1 / 3);
  expect(card.unsuitableShare).toBe(0);
});

test("a person looks all around, so no surface faces away from the features for them", () => {
  const card = viewStudyCardOf(seen("standing", [UP, UP], { open: [0, 0] }, { geometry: "none" }, { leftOut: Uint8Array.from([2, 2]) }, false, { open: [40, 20] }), "none", null, 0);
  expect([card.facesAwayShare, card.rows[0].mean]).toEqual([0, 30]);
});

test("a study whose every point faces away has no table", () => {
  const card = viewStudyCardOf(seen("surface", [SOUTH, SOUTH], { open: [0, 0], max_volume: [0, 0] }, {}, { leftOut: Uint8Array.from([2, 2]) }), "max_volume", 10, 0);
  expect(card.rows).toEqual([]);
  expect(card.facesAwayShare).toBe(1);
});

test("a study of the building has its faces by the way they face, and its roofs among them when they are included", () => {
  const building = [[UP, SOUTH, SOUTH, NORTH], { envelope: [90, 40, 20, 10] }, { view_from: "building", geometry_point_count: 4, below_horizon_open: true }] as const;
  const of = (viewpoint: Viewpoint, included = false) => viewStudyCardOf(seen(viewpoint, [...building[0]], building[1] as never, building[2], {}, included), "envelope", 30, 0);
  const facades = of("surface");
  expect(facades.rows).toEqual([{ case: "envelope", mean: expect.closeTo(70 / 3), lost: null, loss: null, shareAtTarget: expect.closeTo(1 / 3) }]);
  expect(facades.byFacing).toEqual([{ facing: "N", mean: 10, shareAtTarget: 0 }, { facing: "S", mean: 30, shareAtTarget: 0.5 }]);
  expect(facades.belowHorizonOpen).toBe(true);
  expect(of("surface", true).byFacing.map(({ facing }) => facing)).toEqual(["roof", "N", "S"]);
  expect(of("standing").byFacing).toEqual([]);          // the roofs alone, which the table has already
});

test("the figures by feature are those of the viewpoint, for two or more features", () => {
  const feature = (name: string, mean: number): FeatureMeans => ({ name, surface: { suitable: { max_volume: mean }, all: { max_volume: mean + 1 } }, standing: { suitable: null, all: { max_volume: mean + 2 } } });
  const of = (viewpoint: Viewpoint, features: FeatureMeans[], included = false) =>
    viewStudyCardOf(seen(viewpoint, [SOUTH], { max_volume: [30] }, { view_from: "building", geometry_point_count: 1, features }, {}, included), "max_volume", null, 0).features.map(({ means }) => means?.max_volume);
  const both = [feature("Sea", 40), feature("Hill", 20)];
  expect(of("surface", both)).toEqual([40, 20]);
  expect(of("surface", both, true)).toEqual([41, 21]);
  expect(of("standing", both)).toEqual([undefined, undefined]);
  expect(of("standing", both, true)).toEqual([42, 22]);
  expect(of("surface", [both[0]])).toEqual([]);
});

test("surfaces facing up that stand on a neighbor have no case without neighbors, which would take away what they stand on", () => {
  const columns = { without_context: [100, 50], open: [66, 40], max_volume: [60, 30] };
  const of = (viewpoint: Viewpoint, onNeighbors = true) => viewStudyCardOf(seen(viewpoint, [UP, SOUTH], columns, { on_neighbors: onNeighbors }), "max_volume", null, 0);
  expect(of("standing").rows.map((row) => row.case)).toEqual(["none", "max_volume"]);
  expect(of("surface").rows.map((row) => row.case)).toEqual(["without_context", "none", "max_volume"]);
  expect(viewSurfaceNotesOf(of("standing"))).toContain(messages.viewOnNeighbors);
  expect(viewSurfaceNotesOf(of("surface"))).not.toContain(messages.viewOnNeighbors);
  expect(viewSurfaceNotesOf(of("standing", false))).not.toContain(messages.viewOnNeighbors);
});

test("the warning of unsuitable surfaces gives the share, the limit and whether they are counted", () => {
  expect(unsuitableText("standing", 0.35, 25, false)).toBe("35\u00a0% of the area is excluded, because it is steeper than 25° and a person cannot stand on it.");
  expect(unsuitableText("surface", 0.35, 20, true)).toBe("The results include surfaces within 20° of horizontal (35\u00a0% of the area), which are too flat for a facade or window.");
  expect(unsuitableText("standing", 1, 20, false, true)).toBe("There is no result, because every surface is steeper than 20° and a person cannot stand on it. Choose Facade or window, or include these surfaces.");
  expect(unsuitableText("surface", 1, 20, false)).toBe("There is no result, because every surface is within 20° of horizontal and too flat for a facade or window. Choose Standing person, or include these surfaces.");
  expect(unsuitableText("surface", 1, 20, true)).toContain("The results include surfaces within 20° of horizontal");
  expect(unsuitableText("standing", 0, 20, false)).toBeNull();
  expect(unsuitableText("standing", 0.004, 20, false)).toContain("0.4\u00a0%");
  expect(unsuitableText("standing", 0.998, 20, false)).toContain("99\u00a0%");
});

test("a slope with nothing under it is a warning for a standing person alone", () => {
  const of = (viewpoint: Viewpoint) => viewWarningsOf(viewStudyCardOf(seen(viewpoint, [UP, UP], { open: [40, 40] }, { geometry: "none", unsupported_slope_count: { suitable: 1, all: 1 } }, {}, true), "none", null, 0));
  expect(of("standing")).toEqual([messages.viewUnsupportedSlope("50\u00a0%")]);
  expect(of("surface").join()).not.toContain("slopes with no terrain");
  // Of the surfaces counted: one of one while the facade is left out, and the steep slope too once it is included
  const mixed = (included: boolean) => viewStudyCardOf(seen("standing", [UP, SOUTH, SOUTH], { open: [40, 40, 40] }, { geometry: "none", unsupported_slope_count: { suitable: 1, all: 2 } }, {}, included), "none", null, 0);
  expect([mixed(false).unsupportedShare, mixed(true).unsupportedShare]).toEqual([1, 2 / 3]);
});

test("how it was calculated gives the rules of the viewpoint with the values used", () => {
  const of = (viewpoint: Viewpoint, header: Partial<StudyValuesHeader> = {}, method: object = {}) =>
    viewStudyCardOf(seen(viewpoint, [UP, SOUTH], { open: [40, 40] }, { geometry: "none", method: { ...METHOD, ...method }, ...header }), "none", null, 0);
  const standing = viewMethodOf(of("standing", {}, { person_height_m: 1.7, standing_max_slope_deg: 15 })).flat().join(" ").replaceAll("\u00a0", " ");
  expect(standing).toContain("1.7 m above each test point, all directions");
  expect(standing).toContain("View slope limit 15°");
  expect(standing).toContain("100 %");
  const facade = viewMethodOf(of("surface", { below_horizon_open: true }, { surface_tolerance_m: 1.73 })).flat().join(" ").replaceAll("\u00a0", " ");
  for (const said of ["0.01 m in front of each test point", "50 %", "0.2 m", "45.6°", "1.73 m inside the new building are treated as points on its surface.", "720 per test point", "within 25.8° of vertical", "Below the horizon Treated as open", "3\u202f000 m"]) expect(facade).toContain(said);
  expect(facade).not.toContain("cells");
  const features = viewMethodOf(of("surface", {}, { feature_cell_deg: 0.5, feature_cell_height_deg: 0.25, lines_per_cell: 4 })).flat().join(" ");
  expect(features).toContain("Distant feature cells 0.5° by 0.25°, with 4 lines of sight");
  expect(features).not.toContain("50\u00a0%");
  expect(viewpointLineOf(of("standing", {}, { person_height_m: 1.7 }))).toBe("Standing person, eye height 1.7\u00a0m");
  expect(viewMethodOf(viewStudyCardOf(seen("surface", [SOUTH], { open: [40] }), "none", null, 0))).toEqual([]);
});
