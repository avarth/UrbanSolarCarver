import * as THREE from "three";
import { expect, test } from "vitest";
import type { CriterionEntry } from "../api_client/client";
import { UNUSED_SETS, testSurfaceGroupsOf } from "./test_surface_groups";

/** A mesh of *triangles* triangles. */
const meshOf = (triangles: number) => new THREE.BufferGeometry().setAttribute("position", new THREE.BufferAttribute(new Float32Array(9 * triangles), 3));
const BY_FILE = { "facades.obj": meshOf(1), "windows.obj": meshOf(2), "roofs.obj": meshOf(4) };
const NONE_HIDDEN: ReadonlySet<string> = new Set();

function entry(id: string, colour: string, files: string[], bypassed = false): CriterionEntry {
  return { id, name: `Criterion ${id}`, named_by_user: true, colour, bypassed, energy_weighted: false, view_look_at: "features", test_surface_files: files, settings: {} };
}

const FACADES = entry("1", "#4477aa", ["facades.obj"]), WINDOWS = entry("2", "#ee6677", ["windows.obj"]), ROOFS = entry("3", "#228833", ["roofs.obj"]);
const verticesOf = (group: { geometry: THREE.BufferGeometry | null }) => group.geometry?.getAttribute("position").count ?? null;

test("each criterion's files are one group in its colour, in chain order, whichever criterion is selected", () => {
  const groups = testSurfaceGroupsOf([FACADES, WINDOWS], "2", NONE_HIDDEN, BY_FILE, null);
  expect(groups.map(({ id, name, colour, off, shown }) => ({ id, name, colour, off, shown }))).toEqual([
    { id: "1", name: "Criterion 1", colour: "#4477aa", off: false, shown: true },
    { id: "2", name: "Criterion 2", colour: "#ee6677", off: false, shown: true },
    { id: UNUSED_SETS, name: "Test surfaces no criterion uses", colour: null, off: false, shown: true },        // roofs.obj
  ]);
  expect(groups.map(verticesOf)).toEqual([3, 6, 12]);
});

test("a file several criteria list is drawn once: for the selected criterion, else for the first that lists it", () => {
  const criteria = [FACADES, entry("2", "#ee6677", ["windows.obj", "facades.obj"]), entry("3", "#228833", ["facades.obj", "roofs.obj"])];
  const drawn = (selectedId: string, hidden: string[] = []) => testSurfaceGroupsOf(criteria, selectedId, new Set(hidden), BY_FILE, null).map(verticesOf);
  expect(drawn("1")).toEqual([3, 6, 12]);          // facades.obj with criterion 1
  expect(drawn("2")).toEqual([null, 9, 12]);       // with criterion 2: windows.obj and facades.obj; criterion 1 has nothing of its own
  expect(drawn("3")).toEqual([null, 6, 15]);
  expect(drawn("2", ["2"])).toEqual([3, null, 12]);        // the selected criterion is hidden: the first of the others that lists it
  expect(drawn("3", ["1", "3"])).toEqual([null, 9, null]);
  expect(drawn("1", ["1", "2", "3"])).toEqual([null, null, null]);       // every owner hidden: not drawn
});

test("a hidden criterion stays in the list, with nothing drawn; stored files no criterion lists are one last group, with its own toggle", () => {
  const byFile = { ...BY_FILE, "stray.obj": meshOf(8) };
  const groups = testSurfaceGroupsOf([FACADES, WINDOWS], "1", new Set(["2"]), byFile, null);
  expect(groups.map(({ id, shown }) => [id, shown])).toEqual([["1", true], ["2", false], [UNUSED_SETS, true]]);
  expect(groups.map(verticesOf)).toEqual([3, null, 36]);         // roofs.obj and stray.obj
  const unusedHidden = testSurfaceGroupsOf([FACADES, WINDOWS], "1", new Set([UNUSED_SETS]), byFile, null);
  expect(unusedHidden.map(({ id, shown }) => [id, shown])).toEqual([["1", true], ["2", true], [UNUSED_SETS, false]]);
  expect(unusedHidden[2].geometry).toBeNull();                    // a hidden group draws nothing, as a hidden criterion's
  // Every stored file listed: no such group
  expect(testSurfaceGroupsOf([FACADES, WINDOWS, ROOFS], "1", NONE_HIDDEN, BY_FILE, null).map(({ id }) => id)).toEqual(["1", "2", "3"]);
});

test("a criterion that is switched off is marked, and its files are drawn as any other's", () => {
  const groups = testSurfaceGroupsOf([FACADES, entry("2", "#ee6677", ["windows.obj"], true)], "1", NONE_HIDDEN, BY_FILE, null);
  expect(groups.map(({ off }) => off)).toEqual([false, true, false]);
  expect(groups.map(verticesOf)).toEqual([3, 6, 12]);
});

test("a file that is not loaded (unreadable, or not yet) is left out of its criterion's mesh", () => {
  const groups = testSurfaceGroupsOf([entry("1", "#4477aa", ["facades.obj", "missing.obj"]), entry("2", "#ee6677", ["missing.obj"])], "1", NONE_HIDDEN, BY_FILE, null);
  expect(groups.map(verticesOf)).toEqual([3, null, 18]);       // windows.obj and roofs.obj no criterion lists
});

test("a project that lists no criteria draws all its stored files in one group without a colour", () => {
  const all = meshOf(7);
  const groups = testSurfaceGroupsOf([], null, NONE_HIDDEN, BY_FILE, all);
  expect(groups).toEqual([{ id: "", name: "", colour: null, off: false, shown: true, geometry: all }]);
  expect(testSurfaceGroupsOf([], null, NONE_HIDDEN, {}, null)).toEqual([{ id: "", name: "", colour: null, off: false, shown: true, geometry: null }]);
});

test("one criterion draws its own files in its colour, the sets it does not use without a colour", () => {
  const groups = testSurfaceGroupsOf([ROOFS], "3", NONE_HIDDEN, BY_FILE, null);
  expect(groups.map(({ colour }) => colour)).toEqual(["#228833", null]);
  expect(groups.map(verticesOf)).toEqual([12, 9]);
});

test("a set a Views criterion looks at as a target is not one no criterion uses; kept picks of the other kind are", () => {
  const looking = { ...entry("2", "#ee6677", ["windows.obj"]), settings: { mode: "view" }, view_look_at: "targets" as const, view_target_files: ["roofs.obj"] };
  expect(testSurfaceGroupsOf([FACADES, looking], "1", NONE_HIDDEN, BY_FILE, null).map(({ id }) => id)).toEqual(["1", "2"]);
  // the same picks kept while it looks at view features, or in a criterion of another mode: roofs.obj is unused
  const features = { ...looking, view_look_at: "features" as const };
  const daylight = { ...looking, settings: { mode: "daylight" } };
  for (const criterion of [features, daylight]) {
    expect(testSurfaceGroupsOf([FACADES, criterion], "1", NONE_HIDDEN, BY_FILE, null).map(({ id }) => id)).toEqual(["1", "2", UNUSED_SETS]);
  }
});
