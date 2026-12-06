// The base image in the open project (design/base-image.md): the Base image panel of the view toolbar against the fake service, the
// plane in the view's base_image slot, the starting placement saved once, and Reset. jsdom cannot decode an image, so loadImageBitmap answers a bitmap of 1201 x 833.
import * as THREE from "three";
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { BaseImageInfo } from "../api_client/client";
import { startingAlignment } from "../base_image/alignment";
import { FakeViewerScene } from "../viewer/fake_scene_for_test";
import {
  buttonIn, closeProjectSettings, container, endWorkspaceTest, FakeService, NOTHING_RUN, openProjectSettings, openWorkspace, project,
  projectSettings, reportedServiceProblems, settle, startWorkspaceTest, typeAndLeave, waitForTheSave,
} from "./project_workspace_for_test";

vi.mock("../viewer/scene", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../viewer/scene")>()), ViewerScene: (await import("../viewer/fake_scene_for_test")).FakeViewerScene,
}));
// While *error* is set, decoding fails with it, as createImageBitmap does for a file the browser cannot read.
const decoding = vi.hoisted(() => ({ error: null as Error | null }));
vi.mock("../viewer/loaders", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../viewer/loaders")>()),
  loadImageBitmap: async () => {
    if (decoding.error !== null) throw decoding.error;
    return { width: 1201, height: 833, close() {} } as unknown as ImageBitmap;
  },
}));

beforeEach(() => {
  startWorkspaceTest();
  decoding.error = null;
});
afterEach(endWorkspaceTest);

const STORED: BaseImageInfo = {
  file_name: "plan.png", width_px: 1201, height_px: 833, opacity: 0.7, version: "1",
  alignment: { centre_x: 40, centre_y: 25, metres_per_pixel: 0.1, turn_deg: 0 },
};

const baseImageButton = () => container().querySelector<HTMLButtonElement>(".viewer-toolbar button[aria-label='Base image']");

/** Opens the workspace and the Base image panel from the view toolbar's button. */
async function openWithPanel(...args: Parameters<typeof openWorkspace>) {
  await openWorkspace(...args);
  await act(async () => { baseImageButton()!.click(); });
  await settle();
}

const baseImageBox = () => container().querySelector<HTMLElement>(".base-image-box")!;
const field = (label: string) => baseImageBox().querySelector<HTMLInputElement>(`input[aria-label="${label}"]`);
const button = (text: string) => [...baseImageBox().querySelectorAll("button")].find((candidate) => candidate.textContent === text)!;

/** Chooses plan.png in the box's file picker. */
async function addPlan() {
  const picker = baseImageBox().querySelector<HTMLInputElement>("input[type='file']")!;
  Object.defineProperty(picker, "files", { value: [new File(["png"], "plan.png", { type: "image/png" })], configurable: true });
  act(() => { picker.dispatchEvent(new Event("change", { bubbles: true })); });
  await settle();
}

// The starting placement in project(): centred on the maximum volume's bounds (0..1 m), 3 times their longest side wide, top to north 0
const STARTING = startingAlignment({ width: 1201, height: 833 }, [[0, 0], [1, 1]], 0);

test("adding a PNG shows its box with the numbers, saves its starting placement once and puts the plane in the view's base_image slot", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  await openWithPanel(service, project(NOTHING_RUN));
  expect(field("Centre X")).toBeNull();
  await addPlan();
  expect(service.requests).toContain("POST /base-image");
  expect(baseImageBox().textContent).toContain("plan.png");
  expect(service.savedBaseImageAlignments).toEqual([STARTING]);
  expect(field("Centre X")!.value).toBe("0.50");
  expect(field("Centre Y")!.value).toBe("0.50");
  expect(field("Width")!.value).toBe("3.00");
  expect(field("Rotate")!.value).toBe("0");
  expect(FakeViewerScene.latest!.layers.get("base_image")).toBeInstanceOf(THREE.Mesh);
  expect(button("Undo").disabled).toBe(true);           // the starting placement is not a step of Undo
});

test("changing north afterwards leaves the image where it is: only its Rotate reads differently", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  await openWithPanel(service, project(NOTHING_RUN));
  await addPlan();
  const plane = FakeViewerScene.latest!.layers.get("base_image")!;
  const [position, rotation] = [plane.position.clone(), plane.rotation.z];
  openProjectSettings();
  typeAndLeave(projectSettings()!.querySelector<HTMLInputElement>('[data-setting="north_deg"] input[type="number"]')!, "30");
  await settle();
  closeProjectSettings();
  expect(FakeViewerScene.latest!.layers.get("base_image")).toBe(plane);
  expect(plane.position.toArray()).toEqual(position.toArray());
  expect(plane.rotation.z).toBe(rotation);
  expect(field("Rotate")!.value).toBe("-30");
  expect(service.savedBaseImageAlignments).toEqual([STARTING]);
});

test("Reset saves the starting placement, and Undo saves the alignment before it again", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.baseImage = STORED;
  await openWithPanel(service, project(NOTHING_RUN));
  expect(field("Centre X")!.value).toBe("40.00");
  expect(service.savedBaseImageAlignments).toEqual([]);   // a stored alignment is kept as it is
  await act(async () => { button("Reset").click(); });
  await settle();
  expect(service.savedBaseImageAlignments).toEqual([STARTING]);
  expect(field("Centre X")!.value).toBe("0.50");
  await act(async () => { button("Undo").click(); });
  await settle();
  expect(service.savedBaseImageAlignments).toEqual([STARTING, STORED.alignment]);
  expect(field("Centre X")!.value).toBe("40.00");
});

test("Remove then Undo adds the image back with the alignment and opacity it had", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.baseImage = { ...STORED, opacity: 0.45 };
  await openWithPanel(service, project(NOTHING_RUN));
  await act(async () => { button("Remove").click(); });
  await settle();
  expect(baseImageBox().textContent).toContain("Removed plan.png.");
  expect(field("Centre X")).toBeNull();
  expect(FakeViewerScene.latest!.layers.get("base_image") ?? null).toBeNull();
  await act(async () => { button("Undo").click(); });
  await settle();
  expect(service.baseImageRestores).toEqual([{ kept_as: "plan.png", file_name: "plan.png", alignment: STORED.alignment, opacity: 0.45 }]);
  expect(field("Centre X")!.value).toBe("40.00");
  expect(FakeViewerScene.latest!.layers.get("base_image")).toBeInstanceOf(THREE.Mesh);
});

test("an image the browser cannot decode shows its name without the numbers or the plane, and is not taken for a stopped engine", async () => {
  decoding.error = new DOMException("The source image could not be decoded.", "InvalidStateError");
  const service = new FakeService(NOTHING_RUN, null);
  service.baseImage = STORED;
  await openWithPanel(service, project(NOTHING_RUN));
  expect(baseImageBox().textContent).toContain("plan.png");
  expect(baseImageBox().textContent).toContain("The browser could not read this image. Save it again as PNG or JPEG and replace it.");
  expect(field("Centre X")).toBeNull();
  expect(FakeViewerScene.latest!.layers.get("base_image") ?? null).toBeNull();
  expect(reportedServiceProblems).toEqual([]);
});

const aligner = () => container().querySelector<HTMLElement>(".base-image-aligner");
/** Clicks the fake top view at the plan point (x, y) in metres (10 pixels a metre about pixel (400, 300); the local origin is 0, 0). */
const clickAt = async (x: number, y: number) => {
  act(() => { FakeViewerScene.latest!.clickView(400 + x * 10, 300 - y * 10); });
  await settle();
};
const escape = async () => {
  act(() => { window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true })); });
  await settle();
};

test("Move in the view saves the moved alignment as one step of Undo and closes the tool", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.baseImage = STORED;
  await openWithPanel(service, project(NOTHING_RUN));
  await act(async () => { button("Move").click(); });
  await settle();
  expect(aligner()).not.toBeNull();
  await act(async () => { button("Move").click(); });       // the open tool's button closes it
  await settle();
  expect(aligner()).toBeNull();
  await act(async () => { button("Move").click(); });
  await settle();
  expect(button("Move").getAttribute("aria-pressed")).toBe("true");
  expect(FakeViewerScene.latest!.viewsFromTheTopAtCurrentZoom).toBe(2);   // once for each start
  await clickAt(40, 25);                      // the image's centre
  await clickAt(10, 10);
  await act(async () => { buttonIn(aligner()!, "Apply").click(); });
  await settle();
  expect(service.savedBaseImageAlignments).toEqual([{ centre_x: 10, centre_y: 10, metres_per_pixel: 0.1, turn_deg: 0 }]);
  expect(aligner()).toBeNull();
  expect(button("Undo").disabled).toBe(false);
});

test("an Apply the service refuses keeps the tool open with the reason, and the image where it was", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.baseImage = STORED;
  await openWithPanel(service, project(NOTHING_RUN));
  await act(async () => { button("Move").click(); });
  await settle();
  await clickAt(40, 25);
  await clickAt(10, 10);
  service.baseImage = null;                   // removed meanwhile: the service answers 404 "No base image."
  await act(async () => { buttonIn(aligner()!, "Apply").click(); });
  await settle();
  expect(aligner()!.querySelector("[role='alert']")!.textContent).toContain("No base image.");
  expect(field("Centre X")!.value).toBe("40.00");
});

test("the plane shows the two-point match before Apply, and Esc puts it back where it was without a save", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.baseImage = STORED;
  await openWithPanel(service, project(NOTHING_RUN));
  const plane = FakeViewerScene.latest!.layers.get("base_image")!;
  await act(async () => { button("Match two points").click(); });
  await settle();
  await clickAt(40, 25);
  await clickAt(10, 10);
  await clickAt(50, 25);                      // 100 pixels east of the first on the image
  await clickAt(20, 10);                      // 10 m east of the first in the model: the same scale and turn
  expect(plane.position.toArray()).toEqual([10, 10, 0]);
  await escape();
  expect(aligner()).toBeNull();
  expect(plane.position.toArray()).toEqual([40, 25, 0]);
  expect(service.savedBaseImageAlignments).toEqual([]);
});

test("a finished two-point match is kept when another tool starts: saved as one step of Undo, and the next tool works from it", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.baseImage = STORED;
  await openWithPanel(service, project(NOTHING_RUN));
  const plane = FakeViewerScene.latest!.layers.get("base_image")!;
  await act(async () => { button("Move").click(); });
  await settle();
  await clickAt(40, 25);                      // one click of two: nothing to keep
  await act(async () => { button("Match two points").click(); });
  await settle();
  expect(service.savedBaseImageAlignments).toEqual([]);
  await clickAt(40, 25);
  await clickAt(10, 10);
  await clickAt(50, 25);                      // 100 pixels east of the first on the image
  await clickAt(20, 10);                      // 10 m east of the first in the model: the same scale and turn
  await act(async () => { button("Rotate").click(); });
  await settle();
  expect(service.savedBaseImageAlignments).toHaveLength(1);
  expect(service.savedBaseImageAlignments[0]!.centre_x).toBeCloseTo(10, 9);
  expect(service.savedBaseImageAlignments[0]!.centre_y).toBeCloseTo(10, 9);
  expect(button("Rotate").getAttribute("aria-pressed")).toBe("true");
  expect(plane.position.x).toBeCloseTo(10, 9);
  expect(field("Centre X")!.value).toBe("10.00");
  expect(button("Undo").disabled).toBe(false);
  await escape();                             // Cancel of the new tool keeps what the match saved
  expect(aligner()).toBeNull();
  expect(plane.position.x).toBeCloseTo(10, 9);
  await act(async () => { button("Undo").click(); });
  await settle();
  expect(field("Centre X")!.value).toBe("40.00");
});

test("a finished Move shows on the plane before Apply, and the open tool's button keeps it", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.baseImage = STORED;
  await openWithPanel(service, project(NOTHING_RUN));
  const plane = FakeViewerScene.latest!.layers.get("base_image")!;
  await act(async () => { button("Move").click(); });
  await settle();
  await clickAt(40, 25);
  await clickAt(10, 10);
  expect(plane.position.toArray()).toEqual([10, 10, 0]);
  expect(service.savedBaseImageAlignments).toEqual([]);
  await act(async () => { button("Move").click(); });
  await settle();
  expect(aligner()).toBeNull();
  expect(service.savedBaseImageAlignments).toEqual([{ centre_x: 10, centre_y: 10, metres_per_pixel: 0.1, turn_deg: 0 }]);
  expect(plane.position.toArray()).toEqual([10, 10, 0]);
});

test("a kept result the service refuses puts the image back and says why in the next tool's bar", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.baseImage = STORED;
  await openWithPanel(service, project(NOTHING_RUN));
  await act(async () => { button("Move").click(); });
  await settle();
  await clickAt(40, 25);
  await clickAt(10, 10);
  service.baseImage = null;                   // removed meanwhile: the service answers 404 "No base image."
  await act(async () => { button("Scale").click(); });
  await settle();
  expect(button("Scale").getAttribute("aria-pressed")).toBe("true");
  expect(aligner()!.querySelector("[role='alert']")!.textContent).toContain("No base image.");
  expect(field("Centre X")!.value).toBe("40.00");
  expect(button("Undo").disabled).toBe(true);
});

test("starting the site tool ends the base image tool", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.baseImage = STORED;
  service.siteSource = "sites";
  const detail = project(NOTHING_RUN);
  await openWithPanel(service, { ...detail, inputs: { ...detail.inputs, max_volume: [] }, joined_bounds: null });
  await act(async () => { button("Scale").click(); });
  await settle();
  expect(aligner()).not.toBeNull();
  const sitesBox = [...container().querySelectorAll<HTMLElement>(".input-box")]
    .find((box) => box.querySelector(".input-box-title-row h3")?.textContent === "Sites")!;
  await act(async () => { buttonIn(sitesBox, "Draw").click(); });
  await settle();
  expect(aligner()).toBeNull();
  expect(container().querySelector(".site-editor")).not.toBeNull();
});

test("Change north saves north_deg from the image and the image keeps its place", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.baseImage = { ...STORED, alignment: { ...STORED.alignment!, turn_deg: -12 } };
  await openWithPanel(service, project(NOTHING_RUN));
  const plane = FakeViewerScene.latest!.layers.get("base_image")!;
  const rotation = plane.rotation.z;
  expect(field("Rotate")!.value).toBe("-12");
  await act(async () => { button("Use the image's north").click(); });
  await act(async () => { button("Change north").click(); });
  await settle();
  await waitForTheSave();
  expect(service.sharedSettings.north_deg).toBe(348);
  expect(field("Rotate")!.value).toBe("0");
  expect(baseImageBox().textContent).not.toContain("Use the image's north");
  expect(FakeViewerScene.latest!.layers.get("base_image")).toBe(plane);
  expect(plane.rotation.z).toBe(rotation);
  expect(service.savedBaseImageAlignments).toEqual([]);
});

test("Change north keeps north below 360: a stored turn of -0.001 gives north 0", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.baseImage = { ...STORED, alignment: { ...STORED.alignment!, turn_deg: -0.001 } };
  await openWithPanel(service, project(NOTHING_RUN, { north_deg: 5 }));
  await act(async () => { button("Use the image's north").click(); });
  await act(async () => { button("Change north").click(); });
  await settle();
  await waitForTheSave();
  expect(service.sharedSettings.north_deg).toBe(0);
});

test("the Site step has no Base image box; the toolbar's Base image button opens and closes the panel", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  await openWorkspace(service, project(NOTHING_RUN));
  expect([...container().querySelectorAll(".input-box-title")].map((title) => title.textContent)).not.toContain("Base image");
  expect(container().querySelector(".workspace-panel")!.textContent).not.toContain("Base image");
  expect(baseImageButton()!.getAttribute("aria-pressed")).toBe("false");
  expect(container().querySelector(".base-image-box")).toBeNull();
  await act(async () => { baseImageButton()!.click(); });
  expect(baseImageButton()!.getAttribute("aria-pressed")).toBe("true");
  expect(baseImageBox()).not.toBeNull();
  expect(container().querySelector(".viewer-tool-panels .base-image-box")).not.toBeNull();
  expect(aligner()).toBeNull();                                  // opening the panel starts no tool
  await act(async () => { baseImageBox().querySelector<HTMLButtonElement>("button[aria-label='Close the base image panel']")!.click(); });
  expect(container().querySelector(".base-image-box")).toBeNull();
  expect(baseImageButton()!.getAttribute("aria-pressed")).toBe("false");
});

test("the panel and its tools work in another step, and closing the panel ends the tool", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.baseImage = STORED;
  await openWithPanel(service, project(NOTHING_RUN), { startSteps: { open: "criteria", view: "criteria" } });
  await act(async () => { button("Scale").click(); });
  await settle();
  expect(aligner()).not.toBeNull();
  await act(async () => { baseImageBox().querySelector<HTMLButtonElement>("button[aria-label='Close the base image panel']")!.click(); });
  await settle();
  expect(aligner()).toBeNull();
});

const viewFeaturesButton = () => container().querySelector<HTMLButtonElement>(".viewer-toolbar button[aria-label='Distant features']")!;
const paneButton = (label: string) => [...container().querySelectorAll<HTMLButtonElement>(".view-features-pane button")].find((candidate) => candidate.textContent === label)!;
const contextBox = () => [...container().querySelectorAll<HTMLElement>(".workspace-panel .input-box")]
  .find((box) => box.querySelector(".input-box-title-row h3")?.textContent === "Context")!;

test("Paint in the Distant features pane ends the base image tool and the block tool; starting the block tool sets the pane back to Look around", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.baseImage = STORED;
  service.viewFeatures = [{ id: 1, name: "Sea", colour: "#3d85c6", squares: [[0, 15]], blocks_sun_and_sky: false }];
  await openWithPanel(service, project(NOTHING_RUN));
  await act(async () => { button("Scale").click(); });
  await settle();
  expect(aligner()).not.toBeNull();
  await act(async () => { viewFeaturesButton().click(); });
  await settle();
  await act(async () => { paneButton("Paint").click(); });
  await settle();
  expect(aligner()).toBeNull();
  expect(FakeViewerScene.latest!.toolHoldsLeftButton).toBe(true);
  await act(async () => { buttonIn(contextBox(), "Draw").click(); });
  await settle();
  expect(container().querySelector(".site-editor")!.textContent).toContain("Drawing Block 1");
  expect(paneButton("Look around").getAttribute("aria-pressed")).toBe("true");
  await act(async () => { paneButton("Paint").click(); });
  await settle();
  expect(container().querySelector(".site-editor")).toBeNull();
  expect(paneButton("Paint").getAttribute("aria-pressed")).toBe("true");
});
