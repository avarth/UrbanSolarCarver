import { expect, test } from "vitest";
import type { StudyValues } from "../viewer/study_values_decoder";
import { studyCardOf } from "./study_card";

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

test("the card of a study on the envelope: the surroundings' kept share, the maximum volume's, and the envelope's own points", () => {
  const card = studyCardOf(VALUES, "envelope", 10, 0);
  expect(card.unit).toBe("kWh/m²");
  expect(card.surroundings!.keptShare).toBeCloseTo(30 / 40);
  expect(card.surroundings!.shareAtTarget).toBeCloseTo(0.5);
  expect(card.maxVolumeKeptShare).toBeCloseTo(10 / 40);
  expect(card.building!.stand).toBe("envelope");
  expect(card.building!.statistics.mean).toBeCloseTo(15);
  expect(card.building!.byFacing.roof!.keptShare).toBeCloseTo(30 / 40);
});

test("the ground under the building is left out of the figures of the study surfaces, of the maximum volume's too", () => {
  const card = studyCardOf({ ...VALUES, covered: Uint8Array.from([1, 0, 0, 0, 0, 0]) }, "envelope", 10, 0);
  expect(card.surroundings!.keptShare).toBeCloseTo(25 / 30);
  expect(card.maxVolumeKeptShare).toBeCloseTo(8 / 30);
  expect(card.groundLeftOut).toBe(true);
  expect(card.building!.statistics.mean).toBeCloseTo(15);
  expect(studyCardOf(VALUES, "envelope", 10, 0).groundLeftOut).toBe(false);
});

test("a study on the maximum volume has no maximum volume share of its own", () => {
  const values: StudyValues = { ...VALUES, header: { ...VALUES.header, columns: ["open", "max_volume"], geometry: "max_volume" } };
  expect(studyCardOf(values, "max_volume", null, 0).maxVolumeKeptShare).toBeNull();
});
