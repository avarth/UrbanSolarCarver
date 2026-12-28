// @vitest-environment node
import { expect, test } from "vitest";
import type { StudyValues } from "../viewer/study_values_decoder";
import { studyCardOf, type StudyCard } from "./study_card";

// Four surroundings points, then two on the envelope (both roofs: corners in a horizontal square, facing up).
const roof = [0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0];
const wall = [0, 0, 0, 0, 0, 1, 1, 0, 1, 1, 0, 0];
const VALUES: StudyValues = {
  header: { frame: [0, 0, 0], point_count: 6, columns: ["open", "envelope", "max_volume"], unit: "kWh/m²", geometry: "envelope",
            geometry_point_count: 2 },
  quads: Float32Array.from([...wall, ...wall, ...wall, ...wall, ...roof, ...roof]),
  values: {
    open: Float32Array.from([10, 10, 10, 10, 20, 20]),
    envelope: Float32Array.from([5, 10, 10, 5, 20, 10]),
    max_volume: Float32Array.from([2, 2, 4, 2, 20, 20]),
  },
};

const rowOf = (card: StudyCard, stand: string) => card.rows.find((row) => row.case === stand);

test("the card of a study on the envelope: the empty site, the maximum volume and the envelope on the same points, and the envelope's own faces", () => {
  const card = studyCardOf(VALUES, "envelope", 10, 0);
  expect(card.unit).toBe("kWh/m²");
  expect(card.rows.map((row) => row.case)).toEqual(["none", "max_volume", "envelope"]);
  expect(rowOf(card, "none")).toMatchObject({ mean: 10, shareAtTarget: 1, lost: null });       // the reference of the others
  expect(rowOf(card, "max_volume")!.lost).toBeCloseTo(30 / 40);
  expect(rowOf(card, "envelope")!.lost).toBeCloseTo(10 / 40);
  expect(rowOf(card, "envelope")!.mean).toBeCloseTo(7.5);
  expect(rowOf(card, "envelope")!.shareAtTarget).toBeCloseTo(0.5);
  expect(card.building!.stand).toBe("envelope");
  expect(card.building!.figures.mean).toBeCloseTo(15);
  expect(card.building!.byFacing.roof!.mean).toBeCloseTo(15);
  expect(card.building!.byFacing.N).toBeNull();
  // Two of the four points lose half, on the surfaces that are not the envelope's own
  expect(card.loss).toEqual({ unaffected: 0.5, some: 0, large: 0.5, nothingBefore: 0 });
});

test("the ground under buildings is left out of every case", () => {
  const card = studyCardOf({ ...VALUES, covered: Uint8Array.from([1, 0, 0, 0, 0, 0]) }, "envelope", 10, 0);
  expect(rowOf(card, "envelope")!.lost).toBeCloseTo(5 / 30);
  expect(rowOf(card, "max_volume")!.lost).toBeCloseTo(22 / 30);
  expect(card.loss!.large).toBeCloseTo(1 / 3);
  expect(card.building!.figures.mean).toBeCloseTo(15);
});

test("a study on the maximum volume has it once, and one of the empty site has that alone", () => {
  const values: StudyValues = { ...VALUES, header: { ...VALUES.header, columns: ["open", "max_volume"], geometry: "max_volume" } };
  expect(studyCardOf(values, "max_volume", null, 0).rows.map((row) => row.case)).toEqual(["none", "max_volume"]);
  const empty: StudyValues = { ...VALUES, header: { ...VALUES.header, columns: ["open"], geometry: "none", geometry_point_count: 0 }, values: { open: VALUES.values.open } };
  expect(studyCardOf(empty, "none", null, 0).rows.map((row) => row.case)).toEqual(["none"]);
  expect(studyCardOf(empty, "none", null, 0).loss).toBeNull();
});

test("where the empty site gives nothing there is nothing to compare with", () => {
  const dark = new Float32Array(6);
  const card = studyCardOf({ ...VALUES, values: { open: dark, envelope: dark, max_volume: dark } }, "envelope", null, 0);
  expect(card.rows.map((row) => row.lost)).toEqual([null, null, null]);
});
