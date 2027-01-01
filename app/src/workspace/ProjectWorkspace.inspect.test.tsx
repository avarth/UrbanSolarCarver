// Inspect: the Geometries panel over the 3D view lists the input files by role; a row selects its
// file, frames it and opens its summary. In flip mode a click on a surface of the selected test surface file turns it, and a second
// click turns it back; the turns are staged until Save, which sends one request for the file, or Discard. Leaving Inspect with turns
// not saved, or while a save is under way, asks to save or discard them (UnsavedTurnsDialog, as the app's switch uses it). Turns are
// sent with the version of the file they were staged on; a file changed in the project folder meanwhile drops them.
import { act } from "react";
import * as THREE from "three";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { InspectedFile } from "../api_client/client";
import { FakeWebSocket } from "../api_client/fake_websocket_for_test";
import { FakeViewerScene } from "../viewer/fake_scene_for_test";
import { click } from "../viewer_overlays/render_for_test";
import {
  CARVED, CARVING, FILE_CHANGED_SINCE_READ, FILE_CHANGED_SINCE_TURNED, NOTHING_RUN, FakeService, TRIANGLE_OBJ, buttonIn, container, endWorkspaceTest, openWorkspace,
  packedInspectGeometry, pressedMode, pressRunAnalysis, project, reasonOf, settle, startWorkspaceTest, surfaceSetsBox, switchMode,
} from "./project_workspace_for_test";

vi.mock("../viewer/scene", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../viewer/scene")>()), ViewerScene: (await import("../viewer/fake_scene_for_test")).FakeViewerScene,
}));

beforeEach(startWorkspaceTest);
afterEach(endWorkspaceTest);

const summary = (role: string, fileName: string, overrides: Partial<InspectedFile> = {}): InspectedFile => ({
  role, file_name: fileName, triangle_count: 1, area_m2: 1, bounds: [[0, 0, 0], [1, 1, 1]], body_count: 1, closed_body_count: 0, surface_count: null,
  flippable: false, original_kept: false, problem: null, version: `${fileName}@1`, ...overrides,
});

const FILES: InspectedFile[] = [
  summary("max_volume", "volume.obj", { triangle_count: 12, area_m2: 600, bounds: [[0, 0, 0], [10, 10, 6]], closed_body_count: 1 }),
  summary("test_surfaces", "facades.obj", { triangle_count: 3, area_m2: 4.5, bounds: [[0, 0, 0], [7, 1, 2]], body_count: 2, surface_count: 2, flippable: true }),
  summary("test_surfaces", "box.obj", { triangle_count: 12, area_m2: 6, closed_body_count: 1, surface_count: 1 }),
  summary("context", "broken.obj", { triangle_count: 0, area_m2: 0, body_count: 0, problem: "The context file 'broken.obj' cannot be read: no faces." }),
  summary("terrain", "ground.obj", { triangle_count: 2, area_m2: 10000, bounds: [[4500000, 0, 0], [4500100, 100, 0]] }),
];

/** facades.obj: triangles 0 and 1 are surface 0 (a square on the ground), triangle 2 is surface 1 (a wall). */
const facadesGeometry = () => packedInspectGeometry([0, 0, 0], [0, 0, 0, 1, 0, 0, 1, 1, 0,   0, 0, 0, 1, 1, 0, 0, 1, 0,   5, 0, 0, 7, 0, 0, 5, 0, 2],
  [0, 0, 1], [{ centre: [0.5, 0.5, 0], normal: [0, 0, 1], area: 1 }, { centre: [5.7, 0, 0.7], normal: [0, -1, 0], area: 2 }]);
const boxGeometry = () => packedInspectGeometry([0, 0, 0], [0, 0, 0, 1, 0, 0, 0, 1, 0], [0], [{ centre: [0.3, 0.3, 0], normal: [0, 0, -1], area: 0.5 }]);

/** Opens the project with *files* (FILES) as its input files, *beforeInspect* done in Design, then switches to Inspect. */
async function openInspect(beforeInspect: () => Promise<void> = async () => {}, files: InspectedFile[] = FILES, stages = NOTHING_RUN): Promise<FakeService> {
  const service = new FakeService(stages, null);
  service.inspection = files;
  service.inspectGeometries = { "facades.obj": facadesGeometry(), "box.obj": boxGeometry(), "roofs.obj": boxGeometry(), "picked_1.ply": boxGeometry(),
                                "ground_1.ply": boxGeometry() };
  const opened = project(stages);
  opened.inputs = { ...opened.inputs, test_surfaces: [{ name: "facades.obj", triangle_count: 3 }, { name: "box.obj", triangle_count: 12 }] };
  await openWorkspace(service, opened);
  await beforeInspect();
  await switchMode("inspect");
  await settle();
  return service;
}

/** Text with its no-break spaces (between digit groups, before a unit) read as spaces. */
const plain = (element: Element | null | undefined) => element?.textContent?.replace(/\s/g, " ") ?? null;
const filesPanel = () => container().querySelector<HTMLElement>(".files-panel")!;
const fileRow = (fileName: string) => filesPanel().querySelector<HTMLElement>(`.inspect-file[data-file-name="${fileName}"]`)!;
const roleTitles = () => [...filesPanel().querySelectorAll(".inspect-role-title")].map((title) => title.textContent);
const fileNames = () => [...filesPanel().querySelectorAll(".inspect-file-name")].map((name) => name.textContent);
const fileLine = (fileName: string) => plain(fileRow(fileName).querySelector(".inspect-file-line"));
const turnedLine = (fileName: string) => plain(fileRow(fileName).querySelector(".inspect-file-turned"));
const summaryLines = () => [...filesPanel().querySelectorAll(".inspect-summary p")].map(plain);
const button = (label: string) => buttonIn(filesPanel(), label);
const dialog = () => container().querySelector<HTMLElement>('[role="dialog"]');
const stepsPanel = () => container().querySelector<HTMLElement>(".steps-panel")!;

async function clickAndSettle(target: HTMLButtonElement) {
  await act(async () => target.click());
  await settle();
}

async function selectFile(fileName: string) {
  await clickAndSettle(fileRow(fileName).querySelector<HTMLButtonElement>(".inspect-file-select")!);
}

/** The mesh of *fileName* in the surface orientation layer. */
const meshOf = (fileName: string) => FakeViewerScene.latest!.layers.get("inspect_surfaces")!.getObjectByName(fileName)!.children[0] as THREE.Mesh;
/** The corner order the layer draws the file's triangles in: a turned triangle has its last two corners swapped. */
const drawnIndex = (fileName: string) => Array.from(meshOf(fileName).geometry.index!.array);

/** A click on the view that lands on triangle *triangle* of *fileName*. */
function clickTriangle(fileName: string, triangle: number) {
  const hit = { object: meshOf(fileName), faceIndex: triangle, distance: 1, point: new THREE.Vector3() } as THREE.Intersection;
  act(() => FakeViewerScene.latest!.clickLayer("inspect_surfaces", hit));
}

test("opening Inspect lists the files by role with triangles and area; a row selects its file, frames its bounds and shows its summary", async () => {
  const service = await openInspect();
  expect(service.count("GET /inspect")).toBe(1);
  expect(service.count("GET /inspect/test_surfaces/facades.obj/geometry")).toBe(1);
  expect(service.count("GET /inspect/test_surfaces/box.obj/geometry")).toBe(1);
  expect(roleTitles()).toEqual(["Maximum volume", "Test surfaces", "Context", "Terrain"]);
  expect(fileNames()).toEqual(["volume.obj", "facades.obj", "box.obj", "broken.obj", "ground.obj"]);
  expect(fileLine("volume.obj")).toBe("12 triangles, 600 m²");
  expect(fileLine("facades.obj")).toBe("3 triangles, 4.5 m²");
  // Where the view is drawn around is in the info beside the panel's title, not a line of the panel
  expect(filesPanel().textContent).not.toContain("drawn around");
  click(filesPanel().querySelector<HTMLButtonElement>(".files-panel-header .setting-info")!);
  expect(plain(filesPanel().querySelector(".setting-tooltip-help"))).toBe("The view is centered on x 0, y 0, z 0 in the files' coordinates.");
  // A file that cannot be read is listed with its problem, and nothing to select.
  expect(plain(fileRow("broken.obj").querySelector(".inspect-file-problem"))).toBe("The context file 'broken.obj' cannot be read: no faces.");
  expect(fileRow("broken.obj").querySelector("button")).toBeNull();
  // The view draws the orientation of the test surface files in place of the test surfaces.
  const scene = FakeViewerScene.latest!;
  expect(scene.layers.get("inspect_surfaces")!.children.map((file) => file.name)).toEqual(["facades.obj", "box.obj"]);
  expect(scene.visibleLayers.has("test_surfaces")).toBe(false);

  await selectFile("facades.obj");
  expect(fileRow("facades.obj").getAttribute("aria-current")).toBe("true");
  expect(summaryLines()).toEqual(["Bounds: x 0 to 7, y 0 to 1, z 0 to 2 m", "Surfaces: 2"]);
  expect(scene.framedBoxes.at(-1)).toEqual({ min: [0, 0, 0], max: [7, 1, 2] });

  await selectFile("ground.obj");
  expect(fileRow("facades.obj").getAttribute("aria-current")).toBeNull();
  expect(summaryLines()).toEqual(["Bounds: x 4 500 000 to 4 500 100, y 0 to 100, z 0 to 0 m", "Georeferenced, about 4 500 km from the origin."]);
  expect(scene.framedBoxes.at(-1)).toEqual({ min: [4500000, 0, 0], max: [4500100, 100, 0] });
});

test("in flip mode two clicks on a surface turn it and turn it back; Flip all turns every surface; Discard drops the turns", async () => {
  await openInspect();
  await selectFile("facades.obj");
  const scene = FakeViewerScene.latest!;
  const drawn = scene.layers.get("inspect_surfaces");
  clickTriangle("facades.obj", 2);
  expect(turnedLine("facades.obj")).toBeNull();          // outside flip mode a click turns nothing
  await clickAndSettle(button("Flip mode"));
  expect(button("Flip mode").getAttribute("aria-pressed")).toBe("true");
  expect(scene.layers.get("inspect_surfaces")).toBe(drawn);       // the layer is drawn again for turns, not for every change of the panel

  clickTriangle("facades.obj", 2);
  expect(turnedLine("facades.obj")).toBe("1 surface flipped, not saved");
  expect(drawnIndex("facades.obj")).toEqual([0, 1, 2, 3, 4, 5, 6, 8, 7]);
  clickTriangle("facades.obj", 2);
  expect(turnedLine("facades.obj")).toBeNull();
  expect(drawnIndex("facades.obj")).toEqual([0, 1, 2, 3, 4, 5, 6, 7, 8]);

  await clickAndSettle(button("Flip all"));
  expect(turnedLine("facades.obj")).toBe("2 surfaces flipped, not saved");
  expect(drawnIndex("facades.obj")).toEqual([0, 2, 1, 3, 5, 4, 6, 8, 7]);
  await clickAndSettle(button("Discard"));
  expect(turnedLine("facades.obj")).toBeNull();
  expect(drawnIndex("facades.obj")).toEqual([0, 1, 2, 3, 4, 5, 6, 7, 8]);
});

test("Save sends the turned surfaces once, then asks for the stage status, the stored files and the geometry again; Restore original puts the original back", async () => {
  const service = await openInspect();
  await selectFile("facades.obj");
  await clickAndSettle(button("Flip mode"));
  clickTriangle("facades.obj", 2);
  const counts = () => ({
    stages: service.count("GET /stage-status"), stored: service.count("GET /inputs/test_surfaces"), inspection: service.count("GET /inspect"),
    geometry: service.count("GET /inspect/test_surfaces/facades.obj/geometry"),
  });
  const before = counts();
  await clickAndSettle(button("Save"));
  expect(service.turnRequests).toEqual([{ fileName: "facades.obj", body: { surfaces: [1], version: "facades.obj@1" } }]);
  expect(counts()).toEqual({ stages: before.stages + 1, stored: before.stored + 1, inspection: before.inspection + 1, geometry: before.geometry + 1 });
  expect(turnedLine("facades.obj")).toBeNull();
  expect(button("Save")).toBeUndefined();
  expect(button("Restore original")).toBeDefined();

  const saved = counts();
  await clickAndSettle(button("Restore original"));
  expect(service.restoreRequests).toEqual([{ fileName: "facades.obj", body: { version: "facades.obj@1*" } }]);      // the version read after the save
  expect(counts()).toEqual({ stages: saved.stages + 1, stored: saved.stored + 1, inspection: saved.inspection + 1, geometry: saved.geometry + 1 });
  expect(button("Restore original")).toBeUndefined();
  expect(service.turnRequests).toHaveLength(1);
});

test("a save that puts an analysis out of date says so, with the way to Envelope; a new visit to Inspect does not", async () => {
  const notice = () => filesPanel().querySelector(".input-changes-notice");
  const service = await openInspect(async () => {}, FILES, CARVED);
  expect(notice()).toBeNull();
  service.stages = { ...CARVED, preprocessing: "out_of_date" };
  await selectFile("facades.obj");
  await clickAndSettle(button("Flip mode"));
  clickTriangle("facades.obj", 2);
  await clickAndSettle(button("Save"));
  expect(plain(notice())).toContain("The surfaces changed, so 1 criterion is out of date. Run the analysis again in Envelope.");
  await switchMode("design");
  await switchMode("inspect");
  await settle();
  expect(notice()).toBeNull();
});

test("a save in a project not run yet says nothing about the analysis", async () => {
  await openInspect();
  await selectFile("facades.obj");
  await clickAndSettle(button("Flip mode"));
  clickTriangle("facades.obj", 2);
  await clickAndSettle(button("Save"));
  expect(filesPanel().querySelector(".input-changes-notice")).toBeNull();
});

/** Holds the replies to turns until the returned function is called. */
function holdTurnReplies(service: FakeService): () => Promise<void> {
  let release = () => {};
  service.turnsAnswerWhen = new Promise((resolve) => { release = resolve; });
  return async () => {
    release();
    await settle();
  };
}

test("leaving Inspect while a save is under way asks, says the save is under way, and leaves once it is written; the save is sent once", async () => {
  const service = await openInspect();
  const release = holdTurnReplies(service);
  await selectFile("facades.obj");
  await clickAndSettle(button("Flip mode"));
  clickTriangle("facades.obj", 2);
  await clickAndSettle(button("Save"));
  expect(service.turnRequests).toHaveLength(1);
  expect(turnedLine("facades.obj")).toBeNull();
  expect(drawnIndex("facades.obj")).toEqual([0, 1, 2, 3, 4, 5, 6, 8, 7]);     // drawn turned while it is written
  expect(button("Restore original")).toBeUndefined();

  await switchMode("design");
  expect(dialog()!.querySelector("h2")!.textContent).toBe("Save the flipped surfaces before leaving the check?");
  expect(dialog()!.textContent).toContain("A save is under way.");
  expect(stepsPanel().hidden).toBe(true);
  await release();
  expect(dialog()).toBeNull();
  expect(stepsPanel().hidden).toBe(false);
  expect(service.turnRequests).toEqual([{ fileName: "facades.obj", body: { surfaces: [1], version: "facades.obj@1" } }]);
});

test("leaving Inspect while a restore is under way says a restore is under way, not a save", async () => {
  const service = await openInspect();
  await selectFile("facades.obj");
  await clickAndSettle(button("Flip mode"));
  clickTriangle("facades.obj", 2);
  await clickAndSettle(button("Save"));
  let release = () => {};
  service.restoresAnswerWhen = new Promise((resolve) => { release = resolve; });
  await clickAndSettle(button("Restore original"));
  expect(service.restoreRequests).toHaveLength(1);
  await switchMode("design");
  expect(dialog()!.textContent).toContain("A restore is under way.");
  expect(dialog()!.textContent).not.toContain("A save is under way.");
  release();
  await settle();
  expect(dialog()).toBeNull();
});

test("a save under way that is refused after the mode switch was pressed keeps the dialog open with the reason", async () => {
  const service = await openInspect();
  const release = holdTurnReplies(service);
  await selectFile("facades.obj");
  await clickAndSettle(button("Flip mode"));
  clickTriangle("facades.obj", 2);
  await clickAndSettle(button("Save"));
  await switchMode("design");
  expect(dialog()!.textContent).toContain("A save is under way.");
  // The file is replaced in the project folder while the save waits: the service refuses it.
  service.inspection = service.inspection.map((file) => (file.file_name === "facades.obj" ? { ...file, version: "facades.obj@by hand" } : file));
  await release();
  expect(dialog()).not.toBeNull();
  expect(dialog()!.textContent).toContain(FILE_CHANGED_SINCE_TURNED);
  expect(dialog()!.textContent).not.toContain("A save is under way.");
  expect(stepsPanel().hidden).toBe(true);
  expect(service.turnRequests).toHaveLength(1);
  await clickAndSettle(buttonIn(dialog()!, "Stay"));
  expect(turnedLine("facades.obj")).toBeNull();          // its turns were made on the old file: dropped
});

test("a surface turned while a save is under way stays staged after it; leaving then sends only that one", async () => {
  const service = await openInspect();
  const release = holdTurnReplies(service);
  await selectFile("facades.obj");
  await clickAndSettle(button("Flip mode"));
  clickTriangle("facades.obj", 2);
  await clickAndSettle(button("Save"));
  clickTriangle("facades.obj", 0);
  expect(turnedLine("facades.obj")).toBe("1 surface flipped, not saved");
  expect(drawnIndex("facades.obj")).toEqual([0, 2, 1, 3, 5, 4, 6, 8, 7]);     // the one being written and the one staged

  await release();
  expect(turnedLine("facades.obj")).toBe("1 surface flipped, not saved");
  expect(drawnIndex("facades.obj")).toEqual([0, 2, 1, 3, 5, 4, 6, 7, 8]);     // the same geometry here, with surface 0 staged
  await switchMode("design");
  await clickAndSettle(buttonIn(dialog()!, "Save"));
  expect(service.turnRequests).toEqual([{ fileName: "facades.obj", body: { surfaces: [1], version: "facades.obj@1" } },
                                        { fileName: "facades.obj", body: { surfaces: [0], version: "facades.obj@1*" } }]);
  expect(stepsPanel().hidden).toBe(false);
});

test("the dialog's Save waits for a save of the file under way, then sends the turns staged since, once", async () => {
  const service = await openInspect();
  const release = holdTurnReplies(service);
  await selectFile("facades.obj");
  await clickAndSettle(button("Flip mode"));
  clickTriangle("facades.obj", 2);
  await clickAndSettle(button("Save"));
  clickTriangle("facades.obj", 0);
  await switchMode("design");
  await clickAndSettle(buttonIn(dialog()!, "Save"));
  expect(service.turnRequests).toHaveLength(1);           // the first save's reply is held: the dialog's waits for it
  await release();
  expect(service.turnRequests).toEqual([{ fileName: "facades.obj", body: { surfaces: [1], version: "facades.obj@1" } },
                                        { fileName: "facades.obj", body: { surfaces: [0], version: "facades.obj@1*" } }]);
  expect(dialog()).toBeNull();
  expect(stepsPanel().hidden).toBe(false);
});

test("turns staged on a file that has changed when the inspection is read again are dropped, and the panel says so", async () => {
  const roofs = summary("test_surfaces", "roofs.obj", { triangle_count: 1, area_m2: 0.5, surface_count: 1, flippable: true });
  const service = await openInspect(undefined, [...FILES, roofs]);
  await selectFile("facades.obj");
  await clickAndSettle(button("Flip mode"));
  clickTriangle("facades.obj", 2);
  await selectFile("roofs.obj");
  await clickAndSettle(button("Flip mode"));
  clickTriangle("roofs.obj", 0);
  // facades.obj is replaced by hand with as many triangles and surfaces and the same bounds: only its version tells it apart, and
  // its surface numbers may mean other surfaces.
  service.inspection = service.inspection.map((file) => (file.file_name === "facades.obj" ? { ...file, version: "facades.obj@by hand" } : file));

  await clickAndSettle(buttonIn(fileRow("roofs.obj"), "Save"));
  expect(service.turnRequests).toEqual([{ fileName: "roofs.obj", body: { surfaces: [0], version: "roofs.obj@1" } }]);
  expect(turnedLine("facades.obj")).toBeNull();
  expect(plain(filesPanel().querySelector(".files-panel-problem"))).toBe("The file changed, so its unsaved flips were discarded.");
  await switchMode("design");
  expect(dialog()).toBeNull();
  expect(service.turnRequests).toHaveLength(1);
});

test("a file closed as a whole cannot be flipped: Flip mode and Flip all are disabled with the reason", async () => {
  await openInspect();
  await selectFile("box.obj");
  const flipMode = button("Flip mode");
  expect(flipMode.disabled).toBe(true);
  expect(reasonOf(flipMode)).toBe("This file is a closed mesh, so its surfaces cannot be flipped.");
  expect(button("Flip all").disabled).toBe(true);
  expect(summaryLines()).toContain("Surfaces: 1");
});

test("a set picked on the context or drawn on the ground cannot be flipped: its reason says how its faces are set", async () => {
  await openInspect(undefined, [...FILES, summary("test_surfaces", "picked_1.ply", { surface_count: 1, made_in_app: "picked" }),
                                summary("test_surfaces", "ground_1.ply", { surface_count: 1, made_in_app: "drawn" })]);
  await selectFile("picked_1.ply");
  expect(button("Flip mode").disabled).toBe(true);
  expect(button("Flip all").disabled).toBe(true);
  expect(reasonOf(button("Flip mode"))).toBe("Picked faces point toward the side you clicked. To reverse a face, pick it again from the other side.");
  await selectFile("ground_1.ply");
  expect(reasonOf(button("Flip mode"))).toBe("Surfaces drawn on the ground always face up.");
});

test("during a run of the project the surfaces can be turned but Save is disabled with the reason, until the run ends", async () => {
  await openInspect(async () => {
    await pressRunAnalysis();
  });
  expect(FakeWebSocket.opened).toHaveLength(1);
  await selectFile("facades.obj");
  await clickAndSettle(button("Flip mode"));
  clickTriangle("facades.obj", 2);
  expect(turnedLine("facades.obj")).toBe("1 surface flipped, not saved");
  expect(button("Save").disabled).toBe(true);
  expect(reasonOf(button("Save"))).toBe("A run is in progress");

  FakeWebSocket.opened[0].send({ type: "run_finished", stages: ["preprocessing", "thresholding"], files: [] });
  await settle();
  expect(button("Save").disabled).toBe(false);
});

test("Back to inputs is a button of its own under the Geometries panel, not a link in it, and stays when the panel is folded", async () => {
  await openInspect();
  const back = () => container().querySelector<HTMLButtonElement>(".inspect-view > .inspect-back")!;
  expect(back().textContent).toBe("Back to inputs");
  expect(back().classList.contains("secondary-button")).toBe(true);
  expect(back().previousElementSibling!.classList.contains("files-panel")).toBe(true);        // under the panel
  expect(container().querySelector(".files-panel .link-button")?.textContent).not.toBe("Back to inputs");
  await clickAndSettle(container().querySelector<HTMLButtonElement>(".files-panel-toggle")!);
  expect(container().querySelector(".files-panel-collapsed")).not.toBeNull();
  expect(back()).not.toBeNull();
});

test("Back to inputs leaves the check, asking first with turns not saved", async () => {
  await openInspect();
  await selectFile("facades.obj");
  await clickAndSettle(button("Flip mode"));
  clickTriangle("facades.obj", 2);
  await clickAndSettle(buttonIn(container().querySelector<HTMLElement>(".inspect-view")!, "Back to inputs"));
  expect(dialog()!.querySelector("h2")!.textContent).toBe("Save the flipped surfaces before leaving the check?");
  expect(pressedMode()).toBe("inspect");
  await clickAndSettle(buttonIn(dialog()!, "Discard"));
  expect(pressedMode()).toBe("inputs");
  expect(container().querySelector(".files-panel")).toBeNull();
  expect(container().querySelector<HTMLElement>(".inputs-panel")!.hidden).toBe(false);
  expect(document.activeElement?.textContent).toBe("Check geometry");      // the focus returns where the check was opened
});

test("leaving Inspect with turns not saved asks first: Stay keeps Inspect, Discard leaves without a request, Save saves then leaves", async () => {
  const service = await openInspect();
  await selectFile("facades.obj");
  await clickAndSettle(button("Flip mode"));
  clickTriangle("facades.obj", 2);

  await switchMode("design");
  expect(dialog()!.querySelector("h2")!.textContent).toBe("Save the flipped surfaces before leaving the check?");
  expect(stepsPanel().hidden).toBe(true);
  await clickAndSettle(buttonIn(dialog()!, "Stay"));
  expect(dialog()).toBeNull();
  expect(stepsPanel().hidden).toBe(true);
  expect(turnedLine("facades.obj")).toBe("1 surface flipped, not saved");

  await switchMode("design");
  await clickAndSettle(buttonIn(dialog()!, "Discard"));
  expect(dialog()).toBeNull();
  expect(stepsPanel().hidden).toBe(false);
  expect(container().querySelector(".files-panel")).toBeNull();
  expect(service.turnRequests).toEqual([]);

  await switchMode("inspect");
  await settle();
  expect(turnedLine("facades.obj")).toBeNull();          // the discarded turns are gone
  await selectFile("facades.obj");
  await clickAndSettle(button("Flip mode"));
  clickTriangle("facades.obj", 0);
  await switchMode("design");
  await clickAndSettle(buttonIn(dialog()!, "Save"));
  expect(service.turnRequests).toEqual([{ fileName: "facades.obj", body: { surfaces: [0], version: "facades.obj@1" } }]);
  expect(dialog()).toBeNull();
  expect(stepsPanel().hidden).toBe(false);

  await switchMode("inspect");             // nothing left to save: no question
  await settle();
  await switchMode("design");
  expect(dialog()).toBeNull();
  expect(stepsPanel().hidden).toBe(false);
});

test("a save refused because the file changed in the project folder drops the file's turns, says why and reads the inspection again", async () => {
  const service = await openInspect();
  await selectFile("facades.obj");
  await clickAndSettle(button("Flip mode"));
  clickTriangle("facades.obj", 2);
  service.inspection = service.inspection.map((file) => (file.file_name === "facades.obj" ? { ...file, version: "facades.obj@by hand" } : file));
  const reads = service.count("GET /inspect");
  await clickAndSettle(button("Save"));
  expect(service.turnRequests).toEqual([{ fileName: "facades.obj", body: { surfaces: [1], version: "facades.obj@1" } }]);
  expect(turnedLine("facades.obj")).toBeNull();
  expect(drawnIndex("facades.obj")).toEqual([0, 1, 2, 3, 4, 5, 6, 7, 8]);
  expect(plain(filesPanel().querySelector(".files-panel-problem"))).toBe(FILE_CHANGED_SINCE_TURNED);
  expect(service.count("GET /inspect")).toBe(reads + 1);
  // The file as read again is the one turned from now on.
  clickTriangle("facades.obj", 0);
  await clickAndSettle(button("Save"));
  expect(service.turnRequests.at(-1)).toEqual({ fileName: "facades.obj", body: { surfaces: [0], version: "facades.obj@by hand" } });
  expect(turnedLine("facades.obj")).toBeNull();
});

test("a restore refused because the file changed in the project folder says why and reads the inspection again", async () => {
  const files = FILES.map((file) => (file.file_name === "facades.obj" ? { ...file, original_kept: true } : file));
  const service = await openInspect(undefined, files);
  await selectFile("facades.obj");
  service.inspection = service.inspection.map((file) => (file.file_name === "facades.obj" ? { ...file, version: "facades.obj@by hand" } : file));
  const reads = service.count("GET /inspect");
  await clickAndSettle(button("Restore original"));
  expect(service.restoreRequests).toEqual([{ fileName: "facades.obj", body: { version: "facades.obj@1" } }]);
  expect(plain(filesPanel().querySelector(".files-panel-problem"))).toBe(FILE_CHANGED_SINCE_READ);
  expect(service.count("GET /inspect")).toBe(reads + 1);
});

test("a file changed in the project folder, found by the stage status when the window comes back, reads the inspection again", async () => {
  const service = await openInspect();
  await selectFile("facades.obj");
  await clickAndSettle(button("Flip mode"));
  clickTriangle("facades.obj", 2);
  service.inspection = service.inspection.map((file) => (file.file_name === "facades.obj" ? { ...file, version: "facades.obj@by hand" } : file));
  service.inputChanges = [{ role: "test_surfaces", file_name: "facades.obj", state: "changed", noticed: "2026-10-27T15:20:00+00:00" }];
  const reads = service.count("GET /inspect");
  act(() => { window.dispatchEvent(new Event("focus")); });
  await settle();
  expect(service.count("GET /inspect")).toBe(reads + 1);
  expect(turnedLine("facades.obj")).toBeNull();
  expect(plain(filesPanel().querySelector(".files-panel-problem"))).toBe("The file changed, so its unsaved flips were discarded.");
});

test("a test surface file's summary says how many surfaces a run leaves out as not flat, without area or overlapping, and says nothing when none", async () => {
  await openInspect(undefined, [...FILES, summary("test_surfaces", "roofs.obj", { surface_count: 43, not_flat_count: 3, no_area_count: 1, overlapping_count: 2, flippable: true })]);
  await selectFile("roofs.obj");
  expect(summaryLines()).toContain("3 of 43 surfaces are not flat and will be skipped.");
  expect(summaryLines()).toContain("1 of 43 surfaces has no area and will be skipped.");
  expect(summaryLines()).toContain("2 of 43 surfaces have overlapping triangles and will be skipped.");
  await selectFile("facades.obj");
  expect(summaryLines()).toEqual(["Bounds: x 0 to 7, y 0 to 1, z 0 to 2 m", "Surfaces: 2"]);
});


test("while Inspect reads the files the first time, the Geometries panel says so; the line goes once the files are listed", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.inspection = FILES;
  service.inspectGeometries = { "facades.obj": facadesGeometry(), "box.obj": boxGeometry() };
  let release = () => {};
  service.inspectionAnswersWhen = new Promise((resolve) => { release = resolve; });
  await openWorkspace(service, project(NOTHING_RUN));
  await switchMode("inspect");
  await settle();
  expect(filesPanel().querySelector(".files-panel-reading")?.textContent).toBe("Reading the files…");
  release();
  await settle();
  expect(filesPanel().querySelector(".files-panel-reading")).toBeNull();
  expect(fileRow("facades.obj")).not.toBeNull();
});

/** What the service finds for *fileName*: *surfaces* face into the context (*masses*: none in a project without a context). */
const facing = (fileName: string, surfaces: number[], masses: "context"[] = ["context"], surfaceCount = 2) => ({
  file_name: fileName, version: `${fileName}@1`, surface_count: surfaceCount, surfaces, area_m2: surfaces.length, masses,
});
const facingLine = () => plain(filesPanel().querySelector(".inspect-facing"));
const hasButton = (label: string) => [...filesPanel().querySelectorAll("button")].some((candidate) => candidate.textContent === label);

test("a test surface file's summary checks for surfaces facing into a mass only when asked, then says what it found and draws them", async () => {
  let answer = () => {};
  const service = await openInspect();
  service.facingReplies = { "facades.obj": facing("facades.obj", [1], undefined, 5) };
  service.facingAnswersWhen = new Promise((resolve) => { answer = resolve; });
  await selectFile("facades.obj");
  expect(service.facingRequests).toEqual([]);                     // nothing runs until the button is pressed
  await clickAndSettle(button("Find surfaces facing into the context"));
  expect(service.facingRequests).toEqual(["facades.obj"]);
  expect(facingLine()).toBe("Checking…");
  await act(async () => answer());
  await settle();
  expect(facingLine()).toBe("1 of 5 surfaces faces into the context. It is always shaded, so it has no effect.");
  expect(hasButton("Find surfaces facing into the context")).toBe(false);
  const leftOut = FakeViewerScene.latest!.layers.get("inspect_surfaces")!.getObjectByName("left-out") as THREE.Mesh;
  expect(Array.from(leftOut.geometry.index!.array)).toEqual([6, 7, 8]);   // triangle 2 is surface 1
});

test("the sentence says when no surface faces into a mass, and when there is nothing to face into", async () => {
  const service = await openInspect();
  service.facingReplies = { "facades.obj": facing("facades.obj", []), "box.obj": facing("box.obj", [], [], 1) };
  await selectFile("facades.obj");
  await clickAndSettle(button("Find surfaces facing into the context"));
  expect(facingLine()).toBe("No surface faces into the context.");
  expect(hasButton("Flip these")).toBe(false);
  await selectFile("box.obj");
  await clickAndSettle(button("Find surfaces facing into the context"));
  expect(facingLine()).toBe("There is no context to face into.");
});

test("Flip these adds the flagged surfaces to the staged turns and keeps those already staged", async () => {
  const service = await openInspect();
  service.facingReplies = { "facades.obj": facing("facades.obj", [0, 1]) };
  await selectFile("facades.obj");
  await clickAndSettle(button("Flip mode"));
  clickTriangle("facades.obj", 2);                                 // surface 1 staged by hand
  await clickAndSettle(button("Find surfaces facing into the context"));
  await clickAndSettle(button("Flip these"));
  expect(turnedLine("facades.obj")).toBe("2 surfaces flipped, not saved");
  expect(drawnIndex("facades.obj")).toEqual([0, 2, 1, 3, 5, 4, 6, 8, 7]);
});

test("surfaces staged to turn are no longer drawn as facing into the context, and once all are staged the row says so", async () => {
  const service = await openInspect();
  service.facingReplies = { "facades.obj": facing("facades.obj", [0, 1]) };
  await selectFile("facades.obj");
  await clickAndSettle(button("Find surfaces facing into the context"));
  const leftOut = () => FakeViewerScene.latest!.layers.get("inspect_surfaces")!.getObjectByName("left-out") as THREE.Mesh | undefined;
  expect(Array.from(leftOut()!.geometry.index!.array)).toEqual([0, 1, 2, 3, 4, 5, 6, 7, 8]);
  await clickAndSettle(button("Flip mode"));
  clickTriangle("facades.obj", 2);                                 // surface 1 staged by hand
  expect(Array.from(leftOut()!.geometry.index!.array)).toEqual([0, 1, 2, 3, 4, 5]);
  await clickAndSettle(button("Flip these"));
  expect(leftOut()).toBeUndefined();
  expect(facingLine()).toBe("Flipped 2 surfaces that faced into the context. Not saved yet.");
  expect(hasButton("Flip these")).toBe(false);
});

test("a picked set gets the sentence but no button to stage turns", async () => {
  const service = await openInspect(undefined, [...FILES, summary("test_surfaces", "picked_1.ply", { surface_count: 1, made_in_app: "picked" })]);
  service.facingReplies = { "picked_1.ply": facing("picked_1.ply", [0], ["context"], 1) };
  await selectFile("picked_1.ply");
  await clickAndSettle(button("Find surfaces facing into the context"));
  expect(facingLine()).toBe("1 of 1 surfaces faces into the context. It is always shaded, so it has no effect.");
  expect(hasButton("Flip these")).toBe(false);
});

test("the result goes when the inspection is read again after a save, and the button is offered again", async () => {
  const service = await openInspect();
  service.facingReplies = { "facades.obj": facing("facades.obj", [1]) };
  await selectFile("facades.obj");
  await clickAndSettle(button("Find surfaces facing into the context"));
  await clickAndSettle(button("Flip these"));
  await clickAndSettle(button("Save"));
  expect(service.turnRequests).toHaveLength(1);
  expect(facingLine()).toBeNull();
  expect(hasButton("Find surfaces facing into the context")).toBe(true);
});

test("leaving Inspect for Outputs with turns not saved asks first, as for any workspace; Discard opens Outputs", async () => {
  await openInspect();
  await selectFile("facades.obj");
  await clickAndSettle(button("Flip mode"));
  clickTriangle("facades.obj", 2);
  await switchMode("outputs");
  expect(dialog()!.querySelector("h2")!.textContent).toBe("Save the flipped surfaces before leaving the check?");
  expect(container().querySelector(".outputs-panel")).toBeNull();
  await clickAndSettle(buttonIn(dialog()!, "Discard"));
  expect(dialog()).toBeNull();
  expect(container().querySelector(".outputs-panel")).not.toBeNull();
});

// The prompt to check face directions in Inspect (InspectPrompt): under the Site section's test surfaces box once a test surface file is
// imported in a project that has not answered it. Check geometry opens Inspect with the file selected; Not now closes it. Either answer
// is sent to the service (POST inspect-prompt-answered), so the prompt is shown once per project.
const prompt = () => container().querySelector<HTMLElement>(".inspect-prompt");

async function importTestSurfaces(fileName: string) {
  const picker = surfaceSetsBox()!.querySelector<HTMLInputElement>('input[type="file"]')!;
  Object.defineProperty(picker, "files", { value: [new File([TRIANGLE_OBJ], fileName)], configurable: true });
  act(() => picker.dispatchEvent(new Event("change", { bubbles: true })));
  await settle();
}

async function openUnanswered(service: FakeService) {
  await openWorkspace(service, { ...project(CARVED), inspect_prompt_answered: false });
}

test("the first test surface file imported brings the prompt; Not now closes it and is kept in the project", async () => {
  const service = new FakeService(CARVED, CARVING);
  await openUnanswered(service);
  expect(prompt()).toBeNull();                                   // nothing imported yet
  await importTestSurfaces("windows.obj");
  expect(prompt()!.textContent).toContain("Check the orientation of the surfaces in windows.obj before you run the analysis.");
  click(buttonIn(prompt()!, "Not now"));
  await settle();
  expect(prompt()).toBeNull();
  expect(service.requests).toContain("POST /inspect-prompt-answered");
  await importTestSurfaces("roofs.obj");
  expect(prompt()).toBeNull();                                   // once per project
});

test("Check geometry opens the check with the imported file selected", async () => {
  const service = new FakeService(CARVED, CARVING);
  service.inspection = ["surfaces.obj", "windows.obj"].map((fileName) => summary("test_surfaces", fileName, { surface_count: 1, flippable: true }));
  const triangle = () => packedInspectGeometry([0, 0, 0], [0, 0, 0, 1, 0, 0, 0, 1, 0], [0], [{ centre: [0.3, 0.3, 0], normal: [0, 0, 1], area: 0.5 }]);
  service.inspectGeometries = { "surfaces.obj": triangle(), "windows.obj": triangle() };
  await openUnanswered(service);
  await importTestSurfaces("windows.obj");
  click(buttonIn(prompt()!, "Check geometry"));
  await settle();
  expect(service.requests).toContain("POST /inspect-prompt-answered");
  expect(fileRow("windows.obj").getAttribute("aria-current")).toBe("true");
  expect(fileRow("surfaces.obj").getAttribute("aria-current")).toBeNull();
});

test("a project that answered the prompt does not show it", async () => {
  const answered = new FakeService(CARVED, CARVING);
  await openWorkspace(answered, project(CARVED));                // the fixture's project has answered it
  await importTestSurfaces("windows.obj");
  expect(prompt()).toBeNull();
});
