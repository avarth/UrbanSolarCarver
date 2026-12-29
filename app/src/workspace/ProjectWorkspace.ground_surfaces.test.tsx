// Test surfaces drawn on the ground: Draw in the Site section's Test surfaces box draws an outline
// with the site editor, saved at once as a surface set; Edit outline in its row edits it, each change saved, with Undo in the session.
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { InputFileInfo } from "../api_client/client";
import { FakeWebSocket } from "../api_client/fake_websocket_for_test";
import { FakeViewerScene } from "../viewer/fake_scene_for_test";
import { byRole } from "../viewer_overlays/render_for_test";
import {
  buttonIn, CARVED, container, endWorkspaceTest, FakeService, NOTHING_RUN, openStep, openWorkspace, pressRunAnalysis, project, settle,
  startWorkspaceTest, surfaceSetsBox,
} from "./project_workspace_for_test";

vi.mock("../viewer/scene", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../viewer/scene")>()), ViewerScene: (await import("../viewer/fake_scene_for_test")).FakeViewerScene,
}));

beforeEach(startWorkspaceTest);
afterEach(endWorkspaceTest);

const GROUND_SET: InputFileInfo = { name: "ground_1.ply", triangle_count: 2, shown_name: "Square", drawn: true };
const SQUARE = { points: [[0, 0, 0], [20, 0, 0], [20, 10, 0], [0, 10, 0]], holes: [] };

const box = () => surfaceSetsBox()!;
const editor = () => container().querySelector<HTMLElement>(".site-editor");
const drawnPoints = () => editor()?.querySelectorAll(".site-editor-drawn circle").length ?? 0;
const titleButtons = () => [...box().querySelectorAll(".input-box-title-row button:not(.setting-info)")].map((button) => button.textContent);
/** Clicks the fake top view at the plan point (x, y) in metres (10 pixels a metre about pixel (400, 300)). */
const clickAt = async (x: number, y: number) => {
  act(() => { FakeViewerScene.latest!.clickView(400 + x * 10, 300 - y * 10); });
  await settle();
};
const key = async (name: string, options: KeyboardEventInit = {}) => {
  act(() => { window.dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true, ...options })); });
  await settle();
};
async function press(button: HTMLButtonElement) {
  await act(async () => button.click());
  await settle();
}
/** The action buttons in a set's row. */
function menuItems(setName: string) {
  return [...box().querySelectorAll<HTMLButtonElement>(`[role="group"][aria-label="Actions for ${setName}"] button`)];
}
async function chooseFromSetMenu(setName: string, item: string) {
  await press(menuItems(setName).find((candidate) => candidate.getAttribute("aria-label")!.startsWith(item))!);
}
async function openWith(service: FakeService, sets: InputFileInfo[] = []) {
  service.storedTestSurfaces = [...service.storedTestSurfaces, ...sets];
  const opened = project(NOTHING_RUN);
  await openWorkspace(service, { ...opened, inputs: { ...opened.inputs, test_surfaces: service.storedTestSurfaces } });
}
/** Drags a vertex handle of the editor to the plan point (x, y), without waiting for the service. */
function dragHandleNow(label: string, x: number, y: number) {
  const handle = container().querySelector(`[aria-label="${label}"]`)!;
  vi.spyOn(editor()!, "getBoundingClientRect").mockReturnValue(
    { left: 0, top: 0, right: 800, bottom: 600, width: 800, height: 600, x: 0, y: 0, toJSON: () => ({}) });
  const at = { clientX: 400 + x * 10, clientY: 300 - y * 10 };
  act(() => { handle.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, button: 0, clientX: 600, clientY: 300 })); });
  act(() => { handle.dispatchEvent(new PointerEvent("pointermove", { bubbles: true, ...at })); });
  act(() => { handle.dispatchEvent(new PointerEvent("pointerup", { bubbles: true, button: 0, ...at })); });
}
async function dragHandle(label: string, x: number, y: number) {
  dragHandleNow(label, x, y);
  await settle();
}

test("Draw in the Test surfaces box draws a rectangle on the ground, saved at once as Ground 1, then edited", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  await openWith(service);
  expect(titleButtons()).toEqual(["Draw", "Pick", "Import"]);
  await press(buttonIn(box(), "Draw"));
  expect(editor()!.textContent).toContain("Drawing Ground 1");
  await press([...editor()!.querySelectorAll<HTMLButtonElement>(".site-editor-shapes button")].find((button) => button.textContent === "Rectangle")!);
  await clickAt(0, 0);
  await clickAt(20, 10);
  expect(service.drawnSetRequests).toEqual([{ outline: { points: SQUARE.points, holes: [] } }]);
  expect(editor()!.textContent).toContain("Editing Ground 1");
  expect([...box().querySelectorAll(".input-file-name")].map((name) => name.textContent)).toContain("Ground 1");
});

test("Edit outline opens a drawn set; a vertex moved is saved over it; Undo sends the outline before", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.groundOutlines["ground_1.ply"] = SQUARE;
  await openWith(service, [GROUND_SET]);
  await chooseFromSetMenu("Square", "Edit outline");
  expect(editor()!.textContent).toContain("Editing Square");
  await dragHandle("Vertex 2", 30, 0);
  expect(service.drawnSetRequests.at(-1)).toEqual({ outline: { points: [[0, 0, 0], [30, 0, 0], [20, 10, 0], [0, 10, 0]], holes: [] }, replace: "ground_1.ply" });
  await key("z", { ctrlKey: true });
  expect(service.drawnSetRequests.at(-1)).toEqual({ outline: SQUARE, replace: "ground_1.ply" });
  await key("Escape");
  expect(editor()).toBeNull();
});

test("after a fill in the Distant features section, Ctrl+Z in the ground editor of Site goes to the ground editor and not to the features", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.groundOutlines["ground_1.ply"] = SQUARE;
  service.viewFeatures = [{ id: 1, name: "Sea", colour: "#3d85c6", squares: [[0, 15]], blocks_sun_and_sky: false }];
  await openWith(service, [GROUND_SET]);
  openStep("Distant features");
  await settle();
  await press([...container().querySelectorAll<HTMLButtonElement>(".drawing-bar button")].find((candidate) => candidate.textContent === "Numbers")!);
  await press([...container().querySelectorAll<HTMLButtonElement>(".drawing-bar button")].find((candidate) => candidate.textContent === "Fill")!);
  const featureSaves = service.savedViewFeatures.length;
  expect(featureSaves).toBeGreaterThan(0);                       // a step the features could undo
  openStep("Site");
  await settle();
  await chooseFromSetMenu("Square", "Edit outline");
  await dragHandle("Vertex 2", 30, 0);
  act(() => { document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "z", ctrlKey: true, bubbles: true })); });
  await settle();
  expect(service.drawnSetRequests.at(-1)).toEqual({ outline: SQUARE, replace: "ground_1.ply" });
  expect(service.savedViewFeatures).toHaveLength(featureSaves);
});

test("Draw hole in the editor saves the outline with its hole", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.groundOutlines["ground_1.ply"] = SQUARE;
  await openWith(service, [GROUND_SET]);
  await chooseFromSetMenu("Square", "Edit outline");
  await press(buttonIn(editor()!, "Draw hole"));
  for (const [x, y] of [[5, 2], [10, 2], [10, 6]]) await clickAt(x, y);
  await clickAt(5, 2);
  expect(service.drawnSetRequests.at(-1)).toEqual({ outline: { ...SQUARE, holes: [[[5, 2, 0], [10, 2, 0], [10, 6, 0]]] }, replace: "ground_1.ply" });
});

test("a refused change shows the service's reason in the editor", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.groundOutlines["ground_1.ply"] = SQUARE;
  await openWith(service, [GROUND_SET]);
  await chooseFromSetMenu("Square", "Edit outline");
  service.drawRefusal = "Not saved: the outline crosses itself.";
  await dragHandle("Vertex 2", 30, 0);
  expect(editor()!.textContent).toContain("Not saved: the outline crosses itself.");
});

test("a picked set's row has Edit picks, a drawn set's Edit outline, an imported set's neither", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  await openWith(service, [GROUND_SET]);
  expect(menuItems("Square").map((item) => item.getAttribute("aria-label"))).toEqual(["Rename Square", "Edit outline of Square"]);
  expect(menuItems("surfaces.obj").map((item) => item.getAttribute("aria-label"))).toEqual(["Rename surfaces.obj"]);
});

test("while a run is in progress Draw and Edit outline are disabled with the reason", async () => {
  const analysisOutOfDate = { ...CARVED, preprocessing: "out_of_date" as const };
  const service = new FakeService(analysisOutOfDate, null);
  service.storedTestSurfaces = [...service.storedTestSurfaces, GROUND_SET];
  const opened = project(analysisOutOfDate);
  await openWorkspace(service, { ...opened, inputs: { ...opened.inputs, test_surfaces: service.storedTestSurfaces } });
  openStep("Criteria");
  await pressRunAnalysis();
  openStep("Site");
  expect(buttonIn(box(), "Draw").disabled).toBe(true);
  const editOutline = menuItems("Square").find((item) => item.getAttribute("aria-label") === "Edit outline of Square")!;
  expect(editOutline.getAttribute("aria-disabled") === "true" || editOutline.disabled).toBe(true);
});


test("a vertex moved stays where it was put while it is saved, and two quick moves are both kept", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.groundOutlines["ground_1.ply"] = SQUARE;
  await openWith(service, [GROUND_SET]);
  await chooseFromSetMenu("Square", "Edit outline");
  dragHandleNow("Vertex 2", 30, 0);
  expect(container().querySelector('[aria-label="Vertex 2"]')!.getAttribute("cx")).toBe("700");
  dragHandleNow("Vertex 3", 30, 15);
  await settle();
  expect(service.drawnSetRequests.at(-1)!.outline.points).toEqual([[0, 0, 0], [30, 0, 0], [30, 15, 0], [0, 10, 0]]);
  await key("z", { ctrlKey: true });
  expect(service.drawnSetRequests.at(-1)!.outline.points).toEqual([[0, 0, 0], [30, 0, 0], [20, 10, 0], [0, 10, 0]]);
});

test("a refused move puts the vertex back", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.groundOutlines["ground_1.ply"] = SQUARE;
  await openWith(service, [GROUND_SET]);
  await chooseFromSetMenu("Square", "Edit outline");
  service.drawRefusal = "Not saved: the outline crosses itself.";
  await dragHandle("Vertex 2", 30, 0);
  expect(container().querySelector('[aria-label="Vertex 2"]')!.getAttribute("cx")).toBe("600");
});

test("a hole in a raised surface is drawn on the surface's level", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.groundOutlines["ground_1.ply"] = { points: SQUARE.points.map(([x, y]) => [x, y, 10]), holes: [] };
  await openWith(service, [GROUND_SET]);
  await chooseFromSetMenu("Square", "Edit outline");
  await press(buttonIn(editor()!, "Draw hole"));
  const levels = vi.spyOn(FakeViewerScene.latest!, "pointOnLevel");
  await clickAt(5, 2);
  expect(levels.mock.calls.at(-1)![2]).toBe(10);
});

test("a refused hole keeps the hole drawing open with the reason", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.groundOutlines["ground_1.ply"] = SQUARE;
  await openWith(service, [GROUND_SET]);
  await chooseFromSetMenu("Square", "Edit outline");
  await press(buttonIn(editor()!, "Draw hole"));
  service.drawRefusal = "Not saved: hole 1 is not strictly inside the outline.";
  for (const [x, y] of [[5, 2], [10, 2], [10, 6]]) await clickAt(x, y);
  await clickAt(5, 2);
  expect(editor()!.textContent).toContain("Drawing a hole in Square");
  expect(editor()!.textContent).toContain("hole 1 is not strictly inside the outline");
  expect(drawnPoints()).toBe(3);                         // the clicked points stay: nothing to click again
  service.drawRefusal = null;
  await clickAt(5, 2);                                   // the first point closes the hole again
  expect(editor()!.textContent).toContain("Editing Square");
  expect(drawnPoints()).toBe(0);
});

test("a drawn ground surface the service refuses keeps its clicked points, and an accepted one clears them", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  await openWith(service);
  await press(buttonIn(box(), "Draw"));
  service.drawRefusal = "Not saved: the outline crosses itself.";
  for (const [x, y] of [[0, 0], [20, 0], [20, 10]]) await clickAt(x, y);
  await clickAt(0, 0);
  expect(editor()!.textContent).toContain("the outline crosses itself");
  expect(drawnPoints()).toBe(3);
  service.drawRefusal = null;
  await clickAt(0, 0);
  expect(editor()!.textContent).toContain("Editing Ground 1");
  expect(drawnPoints()).toBe(0);
});


/** A promise and the function that resolves it. */
function held() {
  let release = () => {};
  const promise = new Promise<void>((resolve) => { release = resolve; });
  return { promise, release };
}
const TRIANGLE_SET: InputFileInfo = { name: "ground_2.ply", triangle_count: 1, shown_name: "Yard", drawn: true };
const TRIANGLE = { points: [[40, 0, 0], [50, 0, 0], [50, 10, 0]], holes: [] };

test("Edit outline on one set, then on another: the first set's late reply does not replace the second", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.groundOutlines["ground_1.ply"] = SQUARE;
  service.groundOutlines["ground_2.ply"] = TRIANGLE;
  const first = held();
  service.heldReplies["ground_1.ply"] = first.promise;
  await openWith(service, [GROUND_SET, TRIANGLE_SET]);
  await chooseFromSetMenu("Square", "Edit outline");
  await chooseFromSetMenu("Yard", "Edit outline");
  expect(editor()!.textContent).toContain("Editing Yard");
  await act(async () => { first.release(); });
  await settle();
  expect(editor()!.textContent).toContain("Editing Yard");
  expect(container().querySelectorAll(".site-editor-handle")).toHaveLength(3);
});

test("a Draw reply that comes after Escape lists the set but does not open the editor again", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  const reply = held();
  service.heldReplies.drawn = reply.promise;
  await openWith(service);
  await press(buttonIn(box(), "Draw"));
  await press([...editor()!.querySelectorAll<HTMLButtonElement>(".site-editor-shapes button")].find((button) => button.textContent === "Rectangle")!);
  await clickAt(0, 0);
  await clickAt(20, 10);
  await key("Escape");
  expect(editor()).toBeNull();
  await act(async () => { reply.release(); });
  await settle();
  expect(editor()).toBeNull();
  expect([...box().querySelectorAll(".input-file-name")].map((name) => name.textContent)).toContain("Ground 1");
});

test("removing the set being edited closes the editor", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.groundOutlines["ground_1.ply"] = SQUARE;
  await openWith(service, [GROUND_SET]);
  await chooseFromSetMenu("Square", "Edit outline");
  expect(editor()).not.toBeNull();
  await press(byRole<HTMLButtonElement>(box(), "button", "Remove Square"));
  expect([...box().querySelectorAll(".input-file-name")].map((name) => name.textContent)).not.toContain("Square");
  expect(editor()).toBeNull();
});

test("Draw in the Test surfaces box ends the drawing of a site", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.siteSource = "sites";
  await openWith(service);
  const sitesBox = [...container().querySelectorAll<HTMLElement>(".inputs-panel .input-box")]
    .find((candidate) => candidate.querySelector(".input-box-title-row h3")?.textContent === "Sites")!;
  await press(buttonIn(sitesBox, "Draw"));
  expect(editor()!.textContent).toContain("Drawing Site 1");
  await press(buttonIn(box(), "Draw"));
  expect(editor()!.textContent).toContain("Drawing Ground 1");
  await press(buttonIn(sitesBox, "Draw"));
  expect(editor()!.textContent).toContain("Drawing Site 1");
});

test("a run that starts ends the drawing on the ground, which stays ended after the run", async () => {
  const analysisOutOfDate = { ...CARVED, preprocessing: "out_of_date" as const };
  const service = new FakeService(analysisOutOfDate, null);
  await openWorkspace(service, project(analysisOutOfDate));
  openStep("Criteria");
  openStep("Site");
  await press(buttonIn(box(), "Draw"));
  expect(editor()!.textContent).toContain("Drawing Ground 1");
  await pressRunAnalysis();
  expect(service.runsStarted).toHaveLength(1);
  expect(editor()).toBeNull();
  FakeWebSocket.opened[0].send({ type: "run_finished", stages: ["preprocessing", "thresholding"], files: [] });
  await settle();
  expect(buttonIn(box(), "Draw").disabled).toBe(false);
  expect(editor()).toBeNull();
});
