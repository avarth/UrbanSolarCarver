// @vitest-environment node
import { expect, test } from "vitest";
import { decodeStudyValues } from "./study_values_decoder";
import { studyValuesOf, VIEW_METHOD, viewStudyValuesOf } from "./study_values_for_test";
import { seenFrom, seenWith, UNSUITABLE, viewpointOf } from "./viewpoint";

// A level point, a steep one, one inside a neighbor and a steep one that faces away
const VALUES = decodeStudyValues(viewStudyValuesOf({ open: [10, 20, 0, 0] }, { view_from: "surfaces" }, { leftOut: [0, 0, 1, 2], steep: [0, 1, 0, 1], standing: { open: [90, 80, 0, 70] } }));

test("the values from both viewpoints and the steep marks are read from one result", () => {
  expect(Array.from(VALUES.values.open)).toEqual([10, 20, 0, 0]);
  expect(Array.from(VALUES.standing!.open)).toEqual([90, 80, 0, 70]);
  expect(Array.from(VALUES.leftOut!)).toEqual([0, 0, 1, 2]);
  expect(Array.from(VALUES.steep!)).toEqual([0, 1, 0, 1]);
});

test("each viewpoint has its values, and marks the points that do not suit it unless they are included", () => {
  const marks = (viewpoint: "standing" | "surface", included: boolean) => Array.from(seenFrom(VALUES, VIEW_METHOD, viewpoint, included).leftOut!);
  expect(Array.from(seenFrom(VALUES, VIEW_METHOD, "standing", false).values.open)).toEqual([90, 80, 0, 70]);
  expect(Array.from(seenFrom(VALUES, VIEW_METHOD, "surface", false).values.open)).toEqual([10, 20, 0, 0]);
  expect(marks("standing", false)).toEqual([0, UNSUITABLE, 1, UNSUITABLE]);
  expect(marks("standing", true)).toEqual([0, 0, 1, 0]);
  expect(marks("surface", false)).toEqual([UNSUITABLE, 0, 1, 2]);
  expect(marks("surface", true)).toEqual([0, 0, 1, 2]);
});

test("a study shows nothing until a viewpoint is chosen, nor for a result without both", () => {
  expect(viewpointOf({})).toBeNull();
  expect(viewpointOf({ viewpoint: "sideways" })).toBeNull();
  expect(seenWith(VALUES, {})).toBeNull();
  expect(seenWith(VALUES, { viewpoint: "standing", include_unsuitable: true })).toMatchObject({ viewpoint: "standing", included: true });
  expect(seenWith(decodeStudyValues(studyValuesOf({ open: [4] })), { viewpoint: "standing" })).toBeNull();
});
