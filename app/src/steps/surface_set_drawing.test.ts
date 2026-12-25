// @vitest-environment node
import * as THREE from "three";
import { expect, test } from "vitest";
import type { CriterionEntry, InputFileInfo } from "../api_client/client";
import { surfaceSetDrawingOf } from "./surface_set_drawing";

/** A mesh of *triangles* triangles. */
const meshOf = (triangles: number) => new THREE.BufferGeometry().setAttribute("position", new THREE.BufferAttribute(new Float32Array(9 * triangles), 3));
const BY_FILE = { "facades.obj": meshOf(1), "windows.obj": meshOf(2), "roofs.obj": meshOf(4) };
const SETS: InputFileInfo[] = [
  { name: "facades.obj", triangle_count: 1, shown_name: "Facades" },
  { name: "windows.obj", triangle_count: 2, shown_name: "Windows" },
  { name: "roofs.obj", triangle_count: 4, shown_name: "Roofs" },
];
const NONE_HIDDEN: ReadonlySet<string> = new Set();

function entry(id: string, colour: string, files: string[], bypassed = false): CriterionEntry {
  return { id, name: `Criterion ${id}`, named_by_user: true, colour, bypassed, energy_weighted: false, view_look_at: "features", test_surface_files: files, settings: {} };
}

const WINDOWS = entry("2", "#ee6677", ["windows.obj"]);
const verticesOf = (geometry: THREE.BufferGeometry | null) => geometry?.getAttribute("position").count ?? null;

test("with no criterion in question every set is plain, named by its shown name", () => {
  const drawing = surfaceSetDrawingOf(SETS, null, NONE_HIDDEN, BY_FILE);
  expect(drawing.rows.map((row) => [row.file, row.name, row.use])).toEqual([["facades.obj", "Facades", "plain"], ["windows.obj", "Windows", "plain"], ["roofs.obj", "Roofs", "plain"]]);
  expect(verticesOf(drawing.plain)).toBe(21);
  expect(drawing.used).toBeNull();
  expect(drawing.unused).toBeNull();
  expect(drawing.criterion).toBeNull();
});

test("the criterion's test surfaces are used, the other sets unused, whatever other criteria use", () => {
  const drawing = surfaceSetDrawingOf(SETS, WINDOWS, NONE_HIDDEN, BY_FILE);
  expect(drawing.rows.map((row) => row.use)).toEqual(["unused", "test_surface", "unused"]);
  expect(drawing.criterion).toEqual({ id: "2", name: "Criterion 2", colour: "#ee6677" });
  expect(verticesOf(drawing.used)).toBe(6);
  expect(verticesOf(drawing.unused)).toBe(15);
  expect(drawing.plain).toBeNull();
});

test("a Views criterion that looks at targets has them as view targets; kept picks of a criterion looking at features are unused", () => {
  const looking = { ...WINDOWS, settings: { mode: "view" }, view_look_at: "targets" as const, view_target_files: ["roofs.obj"] };
  const drawing = surfaceSetDrawingOf(SETS, looking, NONE_HIDDEN, BY_FILE);
  expect(drawing.targetFiles).toEqual(["roofs.obj"]);
  expect(drawing.rows.map((row) => row.use)).toEqual(["unused", "test_surface", "view_target"]);
  const features = { ...looking, view_look_at: "features" as const };
  const kept = surfaceSetDrawingOf(SETS, features, NONE_HIDDEN, BY_FILE);
  expect(kept.rows[2].use).toBe("unused");
  expect(kept.targetFiles).toEqual([]);
  const daylight = { ...looking, settings: { mode: "daylight" } };
  expect(surfaceSetDrawingOf(SETS, daylight, NONE_HIDDEN, BY_FILE).rows[2].use).toBe("unused");
});

test("a set that is both test surface and view target is a test surface", () => {
  const both = { ...WINDOWS, settings: { mode: "view" }, view_look_at: "targets" as const, view_target_files: ["windows.obj", "roofs.obj"] };
  const drawing = surfaceSetDrawingOf(SETS, both, NONE_HIDDEN, BY_FILE);
  expect(drawing.rows.map((row) => row.use)).toEqual(["unused", "test_surface", "view_target"]);
  expect(drawing.targetFiles).toEqual(["roofs.obj"]);
  expect(verticesOf(drawing.used)).toBe(6);
});

test("a hidden set keeps its row, unticked, and leaves the meshes and the target files", () => {
  const looking = { ...WINDOWS, settings: { mode: "view" }, view_look_at: "targets" as const, view_target_files: ["roofs.obj"] };
  const drawing = surfaceSetDrawingOf(SETS, looking, new Set(["windows.obj", "roofs.obj"]), BY_FILE);
  expect(drawing.rows.map((row) => [row.file, row.use, row.shown])).toEqual([["facades.obj", "unused", true], ["windows.obj", "test_surface", false], ["roofs.obj", "view_target", false]]);
  expect(drawing.used).toBeNull();
  expect(verticesOf(drawing.unused)).toBe(3);
  expect(drawing.targetFiles).toEqual([]);
  expect(surfaceSetDrawingOf(SETS, null, new Set(["facades.obj"]), BY_FILE).plain?.getAttribute("position").count).toBe(18);
});

test("a set without a mesh is listed and drawn by nobody", () => {
  const sets: InputFileInfo[] = [...SETS, { name: "missing.obj", triangle_count: 3 }];
  const drawing = surfaceSetDrawingOf(sets, entry("1", "#4477aa", ["missing.obj"]), NONE_HIDDEN, BY_FILE);
  expect(drawing.rows.map((row) => [row.file, row.name, row.use])).toContainEqual(["missing.obj", "missing.obj", "test_surface"]);
  expect(drawing.used).toBeNull();
  expect(verticesOf(drawing.unused)).toBe(21);
});

test("a renamed hidden set shows its new name and stays hidden", () => {
  const sets: InputFileInfo[] = [{ name: "church.ply", triangle_count: 40, shown_name: "Church" }];
  const drawing = surfaceSetDrawingOf(sets, null, new Set(["church.ply"]), {});
  expect(drawing.rows).toEqual([{ file: "church.ply", name: "Church", use: "plain", shown: false }]);
});

test("a criterion that is switched off is drawn like any other", () => {
  const off = entry("2", "#ee6677", ["windows.obj"], true);
  const drawing = surfaceSetDrawingOf(SETS, off, NONE_HIDDEN, BY_FILE);
  expect(drawing.rows.map((row) => row.use)).toEqual(["unused", "test_surface", "unused"]);
  expect(verticesOf(drawing.used)).toBe(6);
});

test("each joined part lists its sets in join order with their triangle counts, leaving out sets without a mesh", () => {
  const indexed = new THREE.PlaneGeometry(1, 1);       // 2 triangles, indexed
  const sets: InputFileInfo[] = [{ name: "a.obj", triangle_count: 2 }, { name: "b.obj", triangle_count: 1 }, { name: "c.obj", triangle_count: 3 }];
  const byFile = { "a.obj": indexed, "b.obj": meshOf(1) };
  const drawing = surfaceSetDrawingOf(sets, entry("1", "#4477aa", ["a.obj", "c.obj"]), NONE_HIDDEN, byFile);
  expect(drawing.joinedFiles).toEqual({ used: [{ file: "a.obj", triangles: 2 }], unused: [{ file: "b.obj", triangles: 1 }], plain: [] });
  const plain = surfaceSetDrawingOf(sets, null, NONE_HIDDEN, byFile);
  expect(plain.joinedFiles).toEqual({ used: [], unused: [], plain: [{ file: "a.obj", triangles: 2 }, { file: "b.obj", triangles: 1 }] });
  expect(verticesOf(drawing.used)).toBe(6);
});
