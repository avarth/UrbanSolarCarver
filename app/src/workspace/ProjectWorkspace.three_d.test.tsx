// The 3D view of a project with several criteria, against a fake service of a chain: the carved-by-criterion layer (asked for only
// when every criterion that is on has run), the state after the selected criterion, and the surface sets as the criterion in question uses them.
import { act } from "react";
import * as THREE from "three";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { FakeWebSocket } from "../api_client/fake_websocket_for_test";
import { FAINT_SET_OPACITY } from "../viewer/layers";
import { FakeViewerScene } from "../viewer/fake_scene_for_test";
import { movePointer } from "../viewer_overlays/render_for_test";
import { packCarvedByCriterion, packScorePoints } from "../viewer/packed_results_for_test";
import {
  CURRENT, FACADES, ROOFS, WINDOWS, card, criterion, deleteCriterion, openChain, select, service, type ChainService, type CriterionStages,
} from "./chain_service_for_test";
import {
  CARVED, TRIANGLE_OBJ, container, endWorkspaceTest, openPanelSection, openStep, pressRunAnalysis, settle, startWorkspaceTest, surfaceSetsBox, switchMode, thresholdField,
  togglePanelSection, typeAndLeave,
} from "./project_workspace_for_test";

vi.mock("../viewer/scene", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../viewer/scene")>()), ViewerScene: (await import("../viewer/fake_scene_for_test")).FakeViewerScene,
}));

beforeEach(startWorkspaceTest);
afterEach(endWorkspaceTest);

const TWO_TRIANGLES_OBJ = "v 0 0 0\nv 1 0 0\nv 0 1 0\nv 1 1 0\nf 1 2 3\nf 2 4 3\n";
const NOT_RUN: CriterionStages = { preprocessing: "missing", thresholding: "missing" };

/** A (2, 2, 1) grid: criterion 1 carved voxel 1, criterion 2 carved voxel 2; the score points of each criterion are those after it. */
function holdResults(chain: ChainService, ids = ["1", "2"]) {
  chain.carvedByCriterion = packCarvedByCriterion([2, 2, 1], ids, [0, 1, 2, 0]);
  chain.scorePointsOf = { "1": packScorePoints([0, 1, 2, 3], [1, 0, 1, 1]), "2": packScorePoints([0, 1, 2, 3], [1, 0, 0, 1]), "3": packScorePoints([0, 1, 2, 3], [1, 0, 0, 0]) };
}

const carvedByRequests = () => service.requests.filter((request) => request === "GET /run/carved-by-criterion").length;
const layer = (name: Parameters<FakeViewerScene["layers"]["get"]>[0]) => FakeViewerScene.latest!.layers.get(name) ?? null;
const countOf = (name: Parameters<FakeViewerScene["layers"]["get"]>[0]) => (layer(name) as THREE.InstancedMesh).count;
const layersMenuEntries = () => {
  act(() => container().querySelector<HTMLButtonElement>(".viewer-layers-menu > button")!.click());
  const entries = [...container().querySelectorAll<HTMLElement>(".viewer-layers-panel li")];
  act(() => container().querySelector<HTMLButtonElement>(".viewer-layers-menu > button")!.click());
  return entries.map((entry) => ({ label: entry.querySelector("label")!.textContent, disabled: entry.querySelector("input")!.disabled, note: entry.querySelector(".viewer-layer-note") !== null }));
};
const carvedByEntry = () => layersMenuEntries().find((entry) => entry.label === "Removed voxels, by criterion");
const carvedByNote = () => {
  act(() => container().querySelector<HTMLButtonElement>(".viewer-layers-menu > button")!.click());
  const note = [...container().querySelectorAll<HTMLElement>(".viewer-layers-panel li")].find((entry) => entry.textContent!.includes("by criterion"))?.querySelector(".viewer-layer-note")?.textContent;
  act(() => container().querySelector<HTMLButtonElement>(".viewer-layers-menu > button")!.click());
  return note;
};
/** The layer starts hidden and is built only once shown: this turns it on in the Layers menu. */
const turnOnCarvedByCriterion = () => {
  act(() => container().querySelector<HTMLButtonElement>(".viewer-layers-menu > button")!.click());
  const entry = [...container().querySelectorAll<HTMLElement>(".viewer-layers-panel li")].find((item) => item.textContent!.includes("by criterion"))!;
  act(() => entry.querySelector<HTMLInputElement>("input")!.click());
  act(() => container().querySelector<HTMLButtonElement>(".viewer-layers-menu > button")!.click());
};

async function bypass(name: string) {
  await act(async () => card(name).querySelector<HTMLInputElement>('[role="switch"]')!.click());
  await settle();
}

test("the layer is missing until every active criterion has run: no request, the Layers menu lists it without a result", async () => {
  await openChain([FACADES, WINDOWS], { 1: CURRENT, 2: NOT_RUN }, holdResults);
  expect(carvedByRequests()).toBe(0);                                   // the route would answer 404
  expect(layer("carved_by_criterion")).toBeNull();
  expect(carvedByEntry()).toEqual({ label: "Removed voxels, by criterion", disabled: true, note: true });
  expect(carvedByNote()).toBe("Available when all active criteria have a result.");

  service.runCriterionStages = { 1: ["thresholding"], 2: ["preprocessing", "thresholding"] };
  await pressRunAnalysis();
  const run = FakeWebSocket.opened[0];
  run.send({ type: "stage_progress", stage: "preprocessing", criterion: "2", done: 0, total: 1 });
  run.send({ type: "stage_progress", stage: "thresholding", criterion: "1", done: 0, total: 1 });
  run.send({ type: "stage_progress", stage: "thresholding", criterion: "2", done: 0, total: 1 });
  await settle();
  expect(carvedByRequests()).toBe(0);                                   // criterion 2's stage status still says it has not run
  service.criterionStages = { 1: CURRENT, 2: CURRENT };
  service.stages = { ...CARVED };
  run.send({ type: "run_finished", stages: ["preprocessing", "thresholding"], files: [] });
  await settle();
  expect(carvedByRequests()).toBe(1);
  expect(carvedByEntry()).toEqual({ label: "Removed voxels, by criterion", disabled: false, note: false });
  turnOnCarvedByCriterion();
  expect(countOf("carved_by_criterion")).toBe(2);
});

test("with every criterion run the layer is offered, built only once it is turned on, in the criteria's colours", async () => {
  await openChain([FACADES, WINDOWS], undefined, holdResults);
  expect(carvedByRequests()).toBe(1);
  expect(carvedByEntry()).toEqual({ label: "Removed voxels, by criterion", disabled: false, note: false });
  expect(layer("carved_by_criterion")).toBeNull();                       // hidden: nothing is built yet
  expect(FakeViewerScene.latest!.visibleLayers.has("kept_voxels")).toBe(true);
  turnOnCarvedByCriterion();
  expect(countOf("carved_by_criterion")).toBe(2);
  expect(FakeViewerScene.latest!.visibleLayers.has("carved_by_criterion")).toBe(true);
  const mesh = layer("carved_by_criterion") as THREE.InstancedMesh;
  const colourOf = (voxel: number) => {
    const colour = new THREE.Color();
    mesh.getColorAt(voxel, colour);
    return colour.getHexString();
  };
  // the first carved voxel was removed by criterion 1 (blue), the second by criterion 2 (red)
  expect([colourOf(0), colourOf(1)]).toEqual([FACADES.colour, WINDOWS.colour].map((hex) => new THREE.Color(hex).getHexString()));
});

test("a project of one criterion never asks for the layer, and does not list it", async () => {
  await openChain([FACADES], undefined, holdResults);
  expect(carvedByRequests()).toBe(0);
  expect(carvedByEntry()).toBeUndefined();
});

test("two criteria where one is bypassed ask nothing either; turning it back on asks", async () => {
  await openChain([FACADES, WINDOWS, ROOFS], undefined, (chain) => holdResults(chain, ["1", "2", "3"]));
  expect(carvedByRequests()).toBe(1);
  await bypass("Daylight on roofs");
  expect(carvedByRequests()).toBe(2);                                    // the criteria that are on changed
  await bypass("Spring sun on windows");
  expect(carvedByRequests()).toBe(2);                                    // one criterion on: nothing to tell apart
  expect(carvedByEntry()).toBeUndefined();
  await bypass("Spring sun on windows");
  expect(carvedByRequests()).toBe(3);
  expect(carvedByEntry()).toEqual({ label: "Removed voxels, by criterion", disabled: false, note: false });
});

test("reordering and deleting criteria ask again", async () => {
  await openChain([FACADES, WINDOWS, ROOFS], undefined, (chain) => holdResults(chain, ["1", "2", "3"]));
  expect(carvedByRequests()).toBe(1);
  const handle = card("Spring sun on windows").querySelector<HTMLElement>(".criterion-card-handle")!;
  handle.focus();
  await act(async () => handle.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowUp", bubbles: true, cancelable: true })));
  await settle();
  expect(carvedByRequests()).toBe(2);
  await deleteCriterion("Daylight on roofs");
  expect(carvedByRequests()).toBe(3);
  turnOnCarvedByCriterion();
  expect(countOf("carved_by_criterion")).toBe(2);
});

test("after a reorder the layer on screen stays until the new reply replaces it: no flash to missing", async () => {
  await openChain([FACADES, WINDOWS, ROOFS], undefined, (chain) => holdResults(chain, ["1", "2", "3"]));
  turnOnCarvedByCriterion();
  const before = layer("carved_by_criterion");
  expect(before).not.toBeNull();
  let reply!: () => void;
  service.carvedByCriterionAnswerWhen = new Promise<void>((resolve) => { reply = resolve; });
  service.carvedByCriterion = packCarvedByCriterion([2, 2, 1], ["2", "1", "3"], [0, 2, 1, 0]);
  const handle = card("Spring sun on windows").querySelector<HTMLElement>(".criterion-card-handle")!;
  handle.focus();
  await act(async () => handle.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowUp", bubbles: true, cancelable: true })));
  await settle();
  expect(carvedByRequests()).toBe(2);
  expect(layer("carved_by_criterion")).toBe(before);                      // the reply is not in
  expect(carvedByEntry()).toEqual({ label: "Removed voxels, by criterion", disabled: false, note: false });
  reply();
  await settle();
  expect(layer("carved_by_criterion")).not.toBe(before);
  expect(countOf("carved_by_criterion")).toBe(2);
});

test("the by-criterion layer is dimmed when any criterion that is on is out of date, not only the selected one", async () => {
  await openChain([FACADES, WINDOWS], { 1: CURRENT, 2: { preprocessing: "current", thresholding: "out_of_date" } }, holdResults);
  expect(FakeViewerScene.latest!.dimmed.has("carved_by_criterion")).toBe(true);
  expect(FakeViewerScene.latest!.dimmed.has("kept_voxels")).toBe(false);          // criterion 1, the selected one, is current
  turnOnCarvedByCriterion();
  expect(container().querySelector(".viewer-out-of-date")).not.toBeNull();       // the stamp says so while the layer is shown
});

test("the by-criterion layer of a project that is up to date is not dimmed", async () => {
  await openChain([FACADES, WINDOWS], undefined, holdResults);
  expect(FakeViewerScene.latest!.dimmed.has("carved_by_criterion")).toBe(false);
});

test("a run that thresholds the criteria again asks for the layer once it has finished", async () => {
  await openChain([FACADES, WINDOWS], undefined, holdResults);
  expect(carvedByRequests()).toBe(1);
  service.runCriterionStages = { 1: ["thresholding"], 2: ["thresholding"] };
  typeAndLeave(thresholdField(), "1");
  await settle();
  const run = FakeWebSocket.opened[0];
  run.send({ type: "stage_progress", stage: "thresholding", criterion: "1", done: 0, total: 1 });
  run.send({ type: "stage_progress", stage: "thresholding", criterion: "2", done: 0, total: 1 });
  await settle();
  expect(carvedByRequests()).toBe(1);
  run.send({ type: "run_finished", stages: ["thresholding"], files: [] });
  await settle();
  expect(carvedByRequests()).toBe(2);
});

test("selecting a card shows the state after that criterion in the kept voxels, and leaves the by-criterion layer as it is", async () => {
  await openChain([FACADES, WINDOWS], undefined, holdResults);
  turnOnCarvedByCriterion();
  // The carved voxels layer holds its cubes first, then the outline.
  const carvedOf = () => (layer("carved_voxels") as THREE.Group).children.find((child) => child instanceof THREE.InstancedMesh) as THREE.InstancedMesh;
  expect([countOf("kept_voxels"), carvedOf().count]).toEqual([3, 1]);   // after criterion 1: voxel 1 is carved
  await select("Spring sun on windows");
  expect(service.requests).toContain("GET /run/score-points?criterion=2");
  expect([countOf("kept_voxels"), carvedOf().count]).toEqual([2, 2]);   // after criterion 2: voxel 2 is carved too
  expect(carvedByRequests()).toBe(1);
  expect(countOf("carved_by_criterion")).toBe(2);
  await select("Winter sun on facades");
  expect([countOf("kept_voxels"), carvedOf().count]).toEqual([3, 1]);
});

// The surface sets in the 3D view (design/geometry-visibility.md): the meshes of the test surfaces layer are the criterion in question's
// test surfaces ("used"), the sets it does not use ("unused", faint) and, with no criterion in question, every set ("plain").
const partOf = (name: string) => (layer("test_surfaces") as THREE.Group | null)?.children.find((child) => child.name === name) as THREE.Mesh | undefined;
const verticesOf = (name: string) => partOf(name)?.geometry.getAttribute("position").count ?? null;
const drawnSets = () => ({ used: verticesOf("used"), unused: verticesOf("unused"), plain: verticesOf("plain") });
const colourOf = (name: string) => (partOf(name)!.material as THREE.MeshLambertMaterial).color.getHexString();
const opacityOf = (name: string) => (partOf(name)!.material as THREE.Material).opacity;
const hex = (colour: string) => new THREE.Color(colour).getHexString();
const targetsLayer = () => (FakeViewerScene.latest!.layers.get("view_targets") ?? null) as THREE.Group | null;

/** The Surface sets entry of the Layers menu and its rows, as the open menu shows them. */
function surfaceSetEntries() {
  act(() => container().querySelector<HTMLButtonElement>(".viewer-layers-menu > button")!.click());
  const items = [...container().querySelectorAll<HTMLElement>(".viewer-layers-panel > li")];
  const parent = items.find((item) => item.querySelector(".viewer-layer-row label")!.textContent === "Surface sets")!;
  const rows = [...parent.querySelectorAll<HTMLElement>(".viewer-layer-parts li")].map((row) => ({
    label: row.querySelector("label")!.textContent, checked: row.querySelector("input")!.checked,
    mark: row.querySelector(".viewer-set-mark")?.className.replace("viewer-set-mark viewer-set-mark-", "") ?? null, title: row.querySelector("label")!.title,
  }));
  const entries = { checked: parent.querySelector("input")!.checked, rows };
  act(() => container().querySelector<HTMLButtonElement>(".viewer-layers-menu > button")!.click());
  return entries;
}
const ticks = () => surfaceSetEntries().rows.map((row) => row.checked);
const marks = () => surfaceSetEntries().rows.map((row) => row.mark);

/** Clicks the check box of the Surface sets entry or of a set's row (by its label) in the Layers menu. */
function clickSurfaceSetEntry(label: string) {
  act(() => container().querySelector<HTMLButtonElement>(".viewer-layers-menu > button")!.click());
  const input = [...container().querySelectorAll<HTMLLabelElement>(".viewer-layers-panel label")].find((candidate) => candidate.textContent === label)!.querySelector("input")!;
  act(() => input.click());
  act(() => container().querySelector<HTMLButtonElement>(".viewer-layers-menu > button")!.click());
}

function twoFiles(chain: ChainService) {
  chain.inputFileContents["/inputs/test_surfaces/facades.obj"] = TRIANGLE_OBJ;
  chain.inputFileContents["/inputs/test_surfaces/windows.obj"] = TWO_TRIANGLES_OBJ;
}

test("in the Site step every set is plain; in the Criteria step the selected criterion's sets are filled and the others faint", async () => {
  await openChain([FACADES, WINDOWS], undefined, twoFiles);
  expect(drawnSets()).toEqual({ used: 3, unused: 6, plain: null });
  expect([colourOf("used"), opacityOf("used"), opacityOf("unused")]).toEqual([hex("#4477aa"), 1, FAINT_SET_OPACITY]);
  expect(surfaceSetEntries()).toEqual({ checked: true, rows: [
    { label: "facades.obj", checked: true, mark: "filled", title: "facades.obj: test surface of Winter sun on facades" },
    { label: "windows.obj", checked: true, mark: "faint", title: "windows.obj: not used by Winter sun on facades" },
  ] });
  openStep("Site");
  await settle();
  expect(drawnSets()).toEqual({ used: null, unused: null, plain: 9 });
  expect(surfaceSetEntries().rows).toEqual([
    { label: "facades.obj", checked: true, mark: null, title: "facades.obj" }, { label: "windows.obj", checked: true, mark: null, title: "windows.obj" },
  ]);
  expect(service.count("GET /inputs/test_surfaces/facades.obj")).toBe(1);   // each file is loaded once, whatever the step
  expect(service.count("GET /inputs/test_surfaces/windows.obj")).toBe(1);
});

test("selecting another criterion recolours the sets and keeps the ticks", async () => {
  await openChain([FACADES, WINDOWS], undefined, twoFiles);
  clickSurfaceSetEntry("windows.obj");
  expect(drawnSets()).toEqual({ used: 3, unused: null, plain: null });
  await select("Spring sun on windows");
  expect(drawnSets()).toEqual({ used: null, unused: 3, plain: null });        // facades.obj faint, windows.obj still unticked
  expect([ticks(), marks()]).toEqual([[true, false], ["faint", "filled"]]);
  clickSurfaceSetEntry("windows.obj");
  expect(drawnSets()).toEqual({ used: 6, unused: 3, plain: null });
  expect(colourOf("used")).toBe(hex("#ee6677"));
});

test("the sets are not drawn again while what they show stays the same", async () => {
  await openChain([FACADES, WINDOWS], undefined, twoFiles);
  const drawn = layer("test_surfaces");
  const setLayer = vi.spyOn(FakeViewerScene.latest!, "setLayer");
  togglePanelSection("Settings");                                            // the workspace renders again, the sets as they were
  togglePanelSection("Settings");
  expect(setLayer.mock.calls.filter(([name]) => name === "test_surfaces")).toHaveLength(0);
  expect(layer("test_surfaces")).toBe(drawn);
});

test("a set seen alone stays alone when another criterion is selected or another step opens", async () => {
  await openChain([FACADES, WINDOWS], undefined, twoFiles);
  clickSurfaceSetEntry("Surface sets");
  clickSurfaceSetEntry("windows.obj");                                       // the entry off, then a row: that set alone
  expect(ticks()).toEqual([false, true]);
  expect(drawnSets()).toEqual({ used: null, unused: 6, plain: null });
  await select("Spring sun on windows");
  expect(ticks()).toEqual([false, true]);
  expect(drawnSets()).toEqual({ used: 6, unused: null, plain: null });
  openStep("Site");
  await settle();
  expect(ticks()).toEqual([false, true]);
  expect(drawnSets()).toEqual({ used: null, unused: null, plain: 6 });
});

test("a removed hidden set leaves no tick behind: a new set under the same file name starts shown", async () => {
  await openChain([FACADES], undefined, twoFiles, ["windows.obj"]);
  clickSurfaceSetEntry("windows.obj");
  openStep("Site");
  await settle();
  expect(ticks()).toEqual([true, false]);
  await act(async () => surfaceSetsBox()!.querySelector<HTMLButtonElement>('[aria-label="Remove windows.obj"]')!.click());
  await settle();
  expect(surfaceSetEntries().rows.map((row) => row.label)).toEqual(["facades.obj"]);
  const drop = new Event("drop", { bubbles: true, cancelable: true });
  Object.defineProperty(drop, "dataTransfer", { value: { files: [new File([TWO_TRIANGLES_OBJ], "windows.obj")] } });
  await act(async () => surfaceSetsBox()!.dispatchEvent(drop));
  await settle();
  expect(surfaceSetEntries().rows.map((row) => [row.label, row.checked])).toEqual([["facades.obj", true], ["windows.obj", true]]);
  expect(drawnSets()).toEqual({ used: null, unused: null, plain: 9 });
});

test("a criterion that is switched off, when selected, shows its sets as any other", async () => {
  await openChain([FACADES, WINDOWS], undefined, twoFiles);
  await bypass("Spring sun on windows");
  expect(drawnSets()).toEqual({ used: 3, unused: 6, plain: null });         // not selected: it changes nothing
  await select("Spring sun on windows");
  expect(drawnSets()).toEqual({ used: 6, unused: 3, plain: null });
  expect(colourOf("used")).toBe(hex("#ee6677"));
  expect(marks()).toEqual(["faint", "filled"]);
});

test("Develop starts with the sets off, view targets included", async () => {
  const views = { ...criterion("1", "Views", { mode: "view" }, ["facades.obj"]), view_look_at: "targets" as const, view_target_files: ["windows.obj"] };
  await openChain([views], undefined, twoFiles, ["windows.obj"]);
  expect(FakeViewerScene.latest!.visibleLayers.has("test_surfaces")).toBe(true);
  expect(FakeViewerScene.latest!.visibleLayers.has("view_targets")).toBe(true);
  await switchMode("develop");
  await settle();
  expect(FakeViewerScene.latest!.visibleLayers.has("test_surfaces")).toBe(false);
  expect(FakeViewerScene.latest!.visibleLayers.has("view_targets")).toBe(false);
  expect(surfaceSetEntries()).toMatchObject({ checked: false, rows: [{ label: "facades.obj", checked: false }, { label: "windows.obj", checked: false }] });
  // Shown, they are drawn as the criterion uses them: its test surface filled, its view target hatched
  clickSurfaceSetEntry("Surface sets");
  expect(drawnSets()).toEqual({ used: 3, unused: null, plain: null });
  expect(FakeViewerScene.latest!.visibleLayers.has("view_targets")).toBe(true);
  expect(targetsLayer()!.children.map((child) => child.type)).toContain("LineSegments");
  expect(marks()).toEqual(["filled", "hatched"]);
});

// The set whose row is pointed at --------------------------------------------------------------------------------------------

/** The vertices of the set drawn in magenta in the view; null when none is. */
const highlightedVertices = () => {
  const fill = layer("set_highlight")?.getObjectByName("set_highlight_fill") as THREE.Mesh | undefined;
  return fill?.geometry.getAttribute("position").count ?? null;
};
const openLayersMenu = () => act(() => container().querySelector<HTMLButtonElement>(".viewer-layers-menu > button")!.click());
const layersMenuSetRow = (label: string) =>
  [...container().querySelectorAll<HTMLElement>(".viewer-layer-parts li")].find((row) => row.querySelector("label")!.textContent === label)!;

test("pointing at a set's row in the Site box, a criterion's Test surfaces or the Layers menu draws it in the view", async () => {
  await openChain([FACADES, WINDOWS], undefined, twoFiles);
  openPanelSection("Test surfaces");
  const criterionRow = [...container().querySelectorAll<HTMLElement>(".surface-set-row")].find((row) => row.textContent!.includes("windows.obj"))!;
  movePointer(null, criterionRow);
  expect(highlightedVertices()).toBe(6);
  movePointer(criterionRow, null);
  expect(highlightedVertices()).toBeNull();
  openLayersMenu();
  movePointer(null, layersMenuSetRow("facades.obj"));
  expect(highlightedVertices()).toBe(3);
  movePointer(layersMenuSetRow("facades.obj"), null);
  expect(highlightedVertices()).toBeNull();
  openLayersMenu();
  clickSurfaceSetEntry("windows.obj");                                       // unticked, it is still drawn while its row is pointed at
  openStep("Site");
  await settle();
  const siteRow = surfaceSetsBox()!.querySelectorAll<HTMLElement>(".input-file-row")[1];
  movePointer(null, siteRow);
  expect(highlightedVertices()).toBe(6);
  expect(FakeViewerScene.latest!.visibleLayers.has("set_highlight")).toBe(true);
  movePointer(siteRow, null);
  expect(highlightedVertices()).toBeNull();
});

test("closing the section whose row was pointed at clears the highlight", async () => {
  await openChain([FACADES, WINDOWS], undefined, twoFiles);
  openStep("Site");
  await settle();
  movePointer(null, surfaceSetsBox()!.querySelectorAll<HTMLElement>(".input-file-row")[0]);
  expect(highlightedVertices()).toBe(3);
  openStep("Location");
  await settle();
  expect(surfaceSetsBox() ?? null).toBeNull();
  expect(highlightedVertices()).toBeNull();
});
