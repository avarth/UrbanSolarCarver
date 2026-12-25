// @vitest-environment node
import { expect, test } from "vitest";
import { BufferGeometry } from "three";
import type { InputFileInfo, ViewTargetsResult } from "../api_client/client";
import { viewTargetsOf } from "./use_view_targets";

const church = new BufferGeometry(), tower = new BufferGeometry();
const SETS: InputFileInfo[] = [{ name: "church.ply", shown_name: "Church", triangle_count: 2 }, { name: "tower.obj", triangle_count: 2 }];
const BASE = { lookAt: "targets" as const, criterionId: "1", colour: "#4477aa", files: ["tower.obj", "church.ply"], shownFiles: ["church.ply", "tower.obj"], sets: SETS,
               byFile: { "church.ply": church, "tower.obj": tower }, result: null, origin: [0, 0, 0] as [number, number, number] };

test("a criterion that looks at features has no targets to draw", () => {
  expect(viewTargetsOf({ ...BASE, lookAt: "features" })).toBeNull();
});

test("a criterion that looks at targets draws the sets it picks in its colour, in the order of its picks, named by their shown names", () => {
  const targets = viewTargetsOf(BASE)!;
  expect(targets.criterionId).toBe("1");
  expect(targets.parts).toEqual([{ name: "tower.obj", file: "tower.obj", colour: "#4477aa", geometry: tower },
                                  { name: "Church", file: "church.ply", colour: "#4477aa", geometry: church }]);
  expect(targets.shades).toBeUndefined();
});

test("a pick whose mesh is not loaded is left out, and without any mesh there are no targets", () => {
  expect(viewTargetsOf({ ...BASE, byFile: { "church.ply": church } })!.parts.map((part) => part.name)).toEqual(["Church"]);
  expect(viewTargetsOf({ ...BASE, byFile: {} })).toBeNull();
  expect(viewTargetsOf({ ...BASE, files: [] })).toBeNull();
});

const RESULT: ViewTargetsResult = {
  targets: [{ file: "church.ply", name: "Church", quads: [[[100, 200, 5], [101, 200, 5], [101, 200, 6], [100, 200, 6]]], still_seen: [0.4] },
            { file: "tower.obj", name: "tower.obj", quads: [[[110, 200, 5], [111, 200, 5], [111, 200, 6], [110, 200, 6]]], still_seen: [null] }],
};

test("with the run's result the patches come in the layer's frame, the origin taken off, with their shares", () => {
  const { shades } = viewTargetsOf({ ...BASE, result: RESULT, origin: [100, 200, 5] })!;
  expect(shades).toEqual([
    { name: "Church", file: "church.ply", quads: [[[0, 0, 0], [1, 0, 0], [1, 0, 1], [0, 0, 1]]], shares: [0.4] },
    { name: "tower.obj", file: "tower.obj", quads: [[[10, 0, 0], [11, 0, 0], [11, 0, 1], [10, 0, 1]]], shares: [null] },
  ]);
});

test("a patch with no file cannot be matched to a set: it stays whatever is ticked, with no file kept", () => {
  const unnamed = { file: null, name: "Church", quads: [[[0, 0, 0], [1, 0, 0], [1, 0, 1], [0, 0, 1]]], still_seen: [0.5] };
  const result = { targets: [unnamed] } as unknown as ViewTargetsResult;
  expect(viewTargetsOf({ ...BASE, shownFiles: [], result })!.shades!.map((shade) => shade.file)).toEqual([null]);
  expect(viewTargetsOf({ ...BASE, result })!.shades!.map((shade) => shade.file)).toEqual([null]);
});

test("only the shown target files are drawn, and the patches of a hidden one are left out; patches of a file gone from the project stay", () => {
  const gone = { file: "barn.obj", name: "barn.obj", quads: [[[0, 0, 0], [1, 0, 0], [1, 0, 1], [0, 0, 1]]], still_seen: [0.9] };
  const result = { targets: [...RESULT.targets, gone] };
  const targets = viewTargetsOf({ ...BASE, shownFiles: ["church.ply"], result })!;
  expect(targets.parts.map((part) => part.file)).toEqual(["church.ply"]);
  expect(targets.shades!.map((shade) => shade.file)).toEqual(["church.ply", "barn.obj"]);
  // Every pick hidden: no outline, and the patches of the file gone stay (the switch to them is still offered)
  const hidden = viewTargetsOf({ ...BASE, shownFiles: [], result })!;
  expect(hidden.parts).toEqual([]);
  expect(hidden.shades!.map((shade) => shade.file)).toEqual(["barn.obj"]);
  expect(viewTargetsOf({ ...BASE, shownFiles: [] })!.parts).toEqual([]);
});
