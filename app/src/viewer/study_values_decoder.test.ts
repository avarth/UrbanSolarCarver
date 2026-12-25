// @vitest-environment node
import { expect, test } from "vitest";
import { decodeStudyValues, MissingPatchesError, patchCorners } from "./study_values_decoder";
import { packedStudyValues, studyValuesOf } from "./study_values_for_test";

const ONE_SQUARE = [0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0];

test("decodeStudyValues reads the header, quads and columns", () => {
  const buffer = packedStudyValues({ frame: [1000, 2000, 10], point_count: 2, columns: ["open", "max_volume", "envelope"], unit: "h" },
                                   [...ONE_SQUARE, ...ONE_SQUARE.map((value, index) => (index % 3 === 0 ? value + 1 : value))],
                                   [[4, 4], [0, 2.5], [1, 3]]);
  const decoded = decodeStudyValues(buffer);
  expect(decoded.header).toEqual({ frame: [1000, 2000, 10], point_count: 2, columns: ["open", "max_volume", "envelope"], unit: "h" });
  expect(decoded.quads).toHaveLength(2 * 12);
  expect(Object.keys(decoded.values)).toEqual(["open", "max_volume", "envelope"]);
  expect(Array.from(decoded.values.open)).toEqual([4, 4]);
  expect(Array.from(decoded.values.max_volume)).toEqual([0, 2.5]);
  expect(Array.from(decoded.values.envelope)).toEqual([1, 3]);
  // The four corners of each patch, moved from the frame into the local origin.
  const corners = patchCorners(decoded, [1000, 2000, 0]);
  expect(corners).toHaveLength(2 * 4 * 3);
  expect(Array.from(corners.slice(0, 6))).toEqual([0, 0, 10, 1, 0, 10]);
  expect(Array.from(corners.slice(12 + 3, 12 + 6))).toEqual([2, 0, 10]);       // the second point's second corner
});

test("a result without test points decodes to empty columns", () => {
  const decoded = decodeStudyValues(packedStudyValues({ frame: [0, 0, 0], point_count: 0, columns: ["open", "max_volume"], unit: "%" }, [], [[], []]));
  expect(decoded.quads).toHaveLength(0);
  expect(decoded.values.max_volume).toHaveLength(0);
});


test("a reply without patches takes the held patches of its points key, and refuses patches of other points", () => {
  const full = decodeStudyValues(studyValuesOf({ open: [4, 4], max_volume: [1, 2] }, "h", 0, undefined, 1, "k1"));
  expect(full.header.quads).toBe(true);
  const held = { pointsKey: "k1", quads: full.quads };
  const lean = studyValuesOf({ open: [4, 4], max_volume: [3, 1] }, "h", 0, undefined, 1, "k1", false);
  const decoded = decodeStudyValues(lean, held);
  expect(decoded.quads).toBe(full.quads);
  expect(Array.from(decoded.values.max_volume)).toEqual([3, 1]);
  expect(() => decodeStudyValues(lean)).toThrow(MissingPatchesError);
  expect(() => decodeStudyValues(lean, { pointsKey: "k0", quads: full.quads })).toThrow(MissingPatchesError);
  expect(() => decodeStudyValues(lean, { pointsKey: "k1", quads: new Float32Array(12) })).toThrow(MissingPatchesError);     // another count
});

test("the marks of a view study follow those of the covered points", () => {
  const header = { frame: [0, 0, 0], point_count: 2, columns: ["open"], unit: "%", covered: true, left_out: true, view_from: "surfaces" };
  const packed = new Uint8Array(packedStudyValues(header, [...ONE_SQUARE, ...ONE_SQUARE], [[4, 5]]));
  const withMarks = (marks: number[]) => Uint8Array.from([...packed, ...marks]).buffer;
  const decoded = decodeStudyValues(withMarks([1, 0, 0, 2]));
  expect(Array.from(decoded.covered!)).toEqual([1, 0]);
  expect(Array.from(decoded.leftOut!)).toEqual([0, 2]);
  expect(decoded.header.view_from).toBe("surfaces");
  expect("leftOut" in decodeStudyValues(studyValuesOf({ open: [4] }))).toBe(false);
});
