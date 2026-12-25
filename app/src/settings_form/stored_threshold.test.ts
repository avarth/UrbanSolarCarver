// @vitest-environment node
import { expect, test } from "vitest";
import { storedThresholdOf } from "./stored_threshold";

test("a stored carving rule reads the same whatever its spelling: the mapping, a bare number, the rule's name alone", () => {
  expect(storedThresholdOf({ method: "cutoff", value: 5 })).toEqual({ method: "cutoff", value: 5 });
  expect(storedThresholdOf(5)).toEqual({ method: "cutoff", value: 5 });
  expect(storedThresholdOf(0)).toEqual({ method: "cutoff", value: 0 });
  expect(storedThresholdOf({ method: "view_kept" })).toEqual({ method: "view_kept", value: null });
  expect(storedThresholdOf("view_kept")).toEqual({ method: "view_kept", value: null });
  expect(storedThresholdOf({ method: "performance_kept", value: 0.8 })).toEqual({ method: "performance_kept", value: 0.8 });
  // A name as the engine reads it: whatever its case, without the spaces around it
  expect(storedThresholdOf(" View_From_Height ")).toEqual({ method: "view_from_height", value: null });
});

test("no rule stored, or a value that names none, reads as no rule; a rule the engine refuses keeps its name", () => {
  expect(storedThresholdOf(null)).toBeNull();
  expect(storedThresholdOf(undefined)).toBeNull();
  expect(storedThresholdOf({ value: 3 })).toBeNull();
  expect(storedThresholdOf(true)).toBeNull();
  expect(storedThresholdOf("headtail")).toEqual({ method: "headtail", value: null });
  expect(storedThresholdOf({ method: "carve_fraction", value: 0.5 })).toEqual({ method: "carve_fraction", value: 0.5 });
});
