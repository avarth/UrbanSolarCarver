import { expect, test } from "vitest";
import { messages } from "../messages";
import type { StudyValues, StudyValuesHeader } from "../viewer/study_values_decoder";
import { viewStudyCardOf } from "./view_study_card";
import { viewNotesOf } from "./view_study_words";

// One patch each: level and facing up; upright and facing south, or north (its corners wound the other way).
const UP = [0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0];
const SOUTH = [0, 0, 0, 1, 0, 0, 1, 0, 1, 0, 0, 1];
const NORTH = [0, 0, 0, 0, 0, 1, 1, 0, 1, 1, 0, 0];

function valuesOf(patches: number[][], columns: Record<string, number[]>, header: Partial<StudyValuesHeader> = {}, marks: Partial<StudyValues> = {}): StudyValues {
  return {
    header: { frame: [0, 0, 0], point_count: patches.length, columns: Object.keys(columns), unit: "%", geometry: "envelope", geometry_point_count: 0,
              view_from: "surfaces", below_horizon_open: false, features: null, ...header },
    quads: Float32Array.from(patches.flat()),
    values: Object.fromEntries(Object.entries(columns).map(([name, values]) => [name, Float32Array.from(values)])),
    ...marks,
  };
}

test("each case of a facade study has its mean, and what it loses against the case it is compared with", () => {
  const card = viewStudyCardOf(valuesOf([SOUTH, SOUTH], { without_context: [50, 50], open: [32, 30], max_volume: [17, 17], envelope: [26, 26] }), "envelope", 30, 0);
  expect(card.from).toBe("surfaces");
  expect(card.parts).toHaveLength(1);
  expect(card.parts[0].surface).toBe("facade");
  const rows = card.parts[0].rows;
  expect(rows.map((row) => row.case)).toEqual(["without_context", "none", "max_volume", "envelope"]);
  expect(rows.map((row) => row.mean)).toEqual([50, 31, 17, 26]);
  expect(rows.map((row) => row.lost === null ? null : Number(row.lost.toFixed(2)))).toEqual([null, 0.38, 0.45, 0.16]);
  expect(rows.map((row) => row.shareAtTarget)).toEqual([1, 1, 0, 0]);
  expect(rows[1].lowestTenth).toBeCloseTo(30.2);
});

test("surfaces that face up and facades have a table each, and the empty site loses nothing to neighbors that are not there", () => {
  const card = viewStudyCardOf(valuesOf([UP, SOUTH, SOUTH], { open: [100, 50, 40], max_volume: [60, 20, 40] }, { geometry: "max_volume" }), "max_volume", null, 0);
  expect(card.parts.map((part) => [part.surface, part.rows.map((row) => row.mean)])).toEqual([["up", [100, 60]], ["facade", [45, 30]]]);
  expect(card.parts[0].rows.map((row) => row.lost)).toEqual([null, expect.closeTo(0.4)]);
  expect(card.parts[0].rows[0].shareAtTarget).toBeNull();
});

test("a case that sees nothing at all has no share lost against it", () => {
  const card = viewStudyCardOf(valuesOf([SOUTH], { open: [0], max_volume: [0] }), "max_volume", null, 0);
  expect(card.parts[0].rows[1].lost).toBeNull();
});

test("the points left out are in no figure, and the share that faces away counts the rest alone", () => {
  // Under the building, inside a neighbor, facing away, and two that count.
  const card = viewStudyCardOf(valuesOf([UP, UP, SOUTH, NORTH, NORTH], { open: [0, 0, 0, 60, 40], max_volume: [0, 0, 0, 30, 20] }, {},
    { covered: Uint8Array.from([1, 0, 0, 0, 0]), leftOut: Uint8Array.from([0, 1, 2, 0, 0]) }), "max_volume", null, 0);
  expect(card.parts.map((part) => part.surface)).toEqual(["facade"]);
  expect(card.parts[0].rows[0].mean).toBe(50);
  expect(card.facesAwayShare).toBeCloseTo(1 / 3);
  expect(card.groundLeftOut).toBe(true);
});

test("a study whose every point faces away has no table", () => {
  const card = viewStudyCardOf(valuesOf([SOUTH, SOUTH], { open: [0, 0], max_volume: [0, 0] }, {}, { leftOut: Uint8Array.from([2, 2]) }), "max_volume", 10, 0);
  expect(card.parts).toEqual([]);
  expect(card.facesAwayShare).toBe(1);
});

test("a study of the building has its roofs and its facades, and the facades by compass point", () => {
  const card = viewStudyCardOf(valuesOf([UP, SOUTH, SOUTH, NORTH], { envelope: [90, 40, 20, 10] }, { view_from: "building", geometry_point_count: 4, below_horizon_open: true }),
    "envelope", 30, 0);
  expect(card.parts).toEqual([
    { surface: "up", rows: [{ case: "envelope", mean: 90, lowestTenth: 90, lost: null, shareAtTarget: 1 }] },
    { surface: "facade", rows: [{ case: "envelope", mean: expect.closeTo(70 / 3), lowestTenth: 12, lost: null, shareAtTarget: expect.closeTo(1 / 3) }] },
  ]);
  expect(card.byFacing).toEqual([{ facing: "N", mean: 10, lowestTenth: 10, shareAtTarget: 0 }, { facing: "S", mean: 30, lowestTenth: 22, shareAtTarget: 0.5 }]);
  expect(card.belowHorizonOpen).toBe(true);
});

test("the figures by feature are given for two or more features", () => {
  const sea = { name: "Sea", up: null, facade: { max_volume: 40 } }, hill = { name: "Hill", up: null, facade: { max_volume: 20 } };
  const of = (features: (typeof sea)[]) => viewStudyCardOf(valuesOf([SOUTH], { max_volume: [30] }, { view_from: "building", geometry_point_count: 1, features }), "max_volume", null, 0).features;
  expect(of([sea, hill])).toEqual([sea, hill]);
  expect(of([sea])).toEqual([]);
});

test("surfaces facing up that stand on a neighbor have no case without neighbors, and the facades keep theirs", () => {
  const columns = { without_context: [100, 50], open: [66, 40], max_volume: [60, 30] };
  const card = viewStudyCardOf(valuesOf([UP, SOUTH], columns, { on_neighbors: true }), "max_volume", null, 0);
  expect(card.parts.map(({ rows }) => rows.map((row) => [row.case, row.lost === null ? null : Number(row.lost.toFixed(2))]))).toEqual([
    [["none", null], ["max_volume", 0.09]], [["without_context", null], ["none", 0.2], ["max_volume", 0.25]]]);
  expect(viewNotesOf(card)).toContain(messages.viewOnNeighbors);
  expect(viewNotesOf(viewStudyCardOf(valuesOf([UP, SOUTH], columns, {}), "max_volume", null, 0))).not.toContain(messages.viewOnNeighbors);
});
