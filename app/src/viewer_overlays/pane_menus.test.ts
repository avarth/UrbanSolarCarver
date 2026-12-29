import { expect, test } from "vitest";
import type { LayerName } from "../viewer/scene";
import { backdropRows, layersMenuEntries, lockedNote, type MenuLayers } from "./pane_menus";
import type { SurfaceSetsDrawing } from "./viewer_pane_types";

const layersOf = (present: LayerName[], changes: Partial<MenuLayers> = {}): MenuLayers =>
  ({ present, isVisible: () => true, missing: [], missingNotes: undefined, isPainting: false, ...changes });

const BAND = { available: true, stillSeenOffered: false, stillSeen: false };
const BACKDROP = { band: BAND, bandOnRequest: false, bandNote: null, baseImageOpacity: 0.7, skyDomeOpacity: 0.4 };
const rowsOf = (layers: MenuLayers, changes: Partial<typeof BACKDROP> = {}) =>
  Object.fromEntries(backdropRows(layers, { ...BACKDROP, ...changes }).map((row) => [row.name, row]));

const setsWith = (shown: boolean[]): SurfaceSetsDrawing => ({
  rows: shown.map((isShown, index) => ({ file: `${index}.obj`, name: `set ${index}`, use: (["test_surface", "view_target", "unused"] as const)[index % 3], shown: isShown })),
  criterion: { id: "1", name: "Views", colour: "#4477aa" }, used: null, unused: null, plain: null, targetFiles: [], joinedFiles: { used: [], unused: [], plain: [] },
});
const SETS_ROW = { theme: "light" as const, isCut: false, targets: { stillSeenOffered: false, stillSeen: false } };
const setsEntry = (shown: boolean[], isVisible = true, changes: Partial<typeof SETS_ROW> = {}) =>
  layersMenuEntries(layersOf(["test_surfaces"], { isVisible: () => isVisible }), { ...SETS_ROW, surfaceSets: setsWith(shown), ...changes }, null)[0];

test("a present Backdrop layer is available, with its opacity", () => {
  const rows = rowsOf(layersOf(["base_image", "sky_dome", "view_features"]));
  expect([rows.base_image.unavailable, rows.base_image.opacity]).toEqual([null, 0.7]);
  expect([rows.sky_dome.unavailable, rows.sky_dome.opacity]).toEqual([null, 0.4]);
  expect(rows.view_features.opacity).toBeUndefined();
});

test("the sky dome's row gives the reason it has: none in this view, no result, or the one it is told", () => {
  const reason = (changes: Partial<MenuLayers>) => rowsOf(layersOf([], changes)).sky_dome.unavailable;
  expect(reason({})).toBe("No sky dome in this view.");
  expect(reason({ missing: ["sky_dome"] })).toBe("No result yet, because the last run stopped before this step");
  expect(reason({ missing: ["sky_dome"], missingNotes: { sky_dome: "Run the study." } })).toBe("Run the study.");
});

test("a band that is only on request can be ticked but is not ticked", () => {
  const row = rowsOf(layersOf([]), { bandOnRequest: true, band: { ...BAND, available: false } }).view_features;
  expect([row.unavailable, row.visible]).toEqual([null, false]);
});

test("while painting only the band, the sky dome and the sun path are locked", () => {
  const names: LayerName[] = ["view_features", "sky_dome", "sun_path", "context", "test_surfaces"];
  expect(names.filter((name) => lockedNote(name, true) !== undefined)).toEqual(["view_features", "sky_dome", "sun_path"]);
  expect(names.filter((name) => lockedNote(name, false) !== undefined)).toEqual([]);
});

test("the Surface sets row is half ticked while some sets are shown", () => {
  const stateOf = (shown: boolean[], isVisible = true) => {
    const { visible, partlyVisible } = setsEntry(shown, isVisible);
    return [visible, partlyVisible];
  };
  expect(stateOf([true, true])).toEqual([true, false]);
  expect(stateOf([true, false])).toEqual([true, true]);
  expect(stateOf([false, false])).toEqual([false, false]);
  expect(stateOf([true, true], false)).toEqual([false, false]);
});

test("a set's mark says how the criterion uses it", () => {
  const marks = setsEntry([true, true, true]).parts!.map(({ mark }) => mark);
  expect(marks.map((mark) => mark?.kind)).toEqual(["filled", "hatched", "faint"]);
  expect(marks.slice(0, 2).map((mark) => mark?.colour)).toEqual(["#4477aa", "#4477aa"]);
  expect(setsEntry([true], true, { theme: "light" }).note).toBeUndefined();
  expect(setsEntry([true], true, { isCut: true }).note).toBe("Gray parts are not included");
});

test("the Layers menu leaves out the Backdrop layers and lists a missing layer last, once", () => {
  const entries = layersMenuEntries(layersOf(["context", "sky_dome", "envelope"], { missing: ["kept_voxels", "envelope", "sky_dome"] }),
                                    { ...SETS_ROW, surfaceSets: setsWith([]) }, null);
  expect(entries.map(({ name, available }) => [name, available])).toEqual([["context", true], ["envelope", true], ["kept_voxels", false]]);
});
