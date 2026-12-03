// The base image in the open project (design/base-image.md): the Base image box of the Site step against the fake service, the
// plane in the view's base_image slot, the starting placement saved once, and Reset. jsdom cannot decode an image, so loadImageBitmap answers a bitmap of 1201 x 833.
import * as THREE from "three";
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { BaseImageInfo } from "../api_client/client";
import { startingAlignment } from "../base_image/alignment";
import { FakeViewerScene } from "../viewer/fake_scene_for_test";
import {
  closeProjectSettings, container, endWorkspaceTest, FakeService, NOTHING_RUN, openProjectSettings, openWorkspace, project, projectSettings,
  reportedServiceProblems, settle, startWorkspaceTest, typeAndLeave,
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
  await openWorkspace(service, project(NOTHING_RUN));
  expect(field("Centre X")).toBeNull();
  await addPlan();
  expect(service.requests).toContain("POST /base-image");
  expect(baseImageBox().textContent).toContain("plan.png");
  expect(service.savedBaseImageAlignments).toEqual([STARTING]);
  expect(field("Centre X")!.value).toBe("0.5");
  expect(field("Centre Y")!.value).toBe("0.5");
  expect(field("Width")!.value).toBe("3");
  expect(field("Turn")!.value).toBe("0");
  expect(FakeViewerScene.latest!.layers.get("base_image")).toBeInstanceOf(THREE.Mesh);
  expect(button("Undo").disabled).toBe(true);           // the starting placement is not a step of Undo
});

test("changing north afterwards leaves the image where it is: only its Turn reads differently", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  await openWorkspace(service, project(NOTHING_RUN));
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
  expect(field("Turn")!.value).toBe("-30");
  expect(service.savedBaseImageAlignments).toEqual([STARTING]);
});

test("Reset saves the starting placement, and Undo saves the alignment before it again", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.baseImage = STORED;
  await openWorkspace(service, project(NOTHING_RUN));
  expect(field("Centre X")!.value).toBe("40");
  expect(service.savedBaseImageAlignments).toEqual([]);   // a stored alignment is kept as it is
  await act(async () => { button("Reset").click(); });
  await settle();
  expect(service.savedBaseImageAlignments).toEqual([STARTING]);
  expect(field("Centre X")!.value).toBe("0.5");
  await act(async () => { button("Undo").click(); });
  await settle();
  expect(service.savedBaseImageAlignments).toEqual([STARTING, STORED.alignment]);
  expect(field("Centre X")!.value).toBe("40");
});

test("Remove then Undo adds the image back with the alignment and opacity it had", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.baseImage = { ...STORED, opacity: 0.45 };
  await openWorkspace(service, project(NOTHING_RUN));
  await act(async () => { button("Remove").click(); });
  await settle();
  expect(baseImageBox().textContent).toContain("Removed plan.png.");
  expect(field("Centre X")).toBeNull();
  expect(FakeViewerScene.latest!.layers.get("base_image") ?? null).toBeNull();
  await act(async () => { button("Undo").click(); });
  await settle();
  expect(service.baseImageRestores).toEqual([{ kept_as: "plan.png", file_name: "plan.png", alignment: STORED.alignment, opacity: 0.45 }]);
  expect(field("Centre X")!.value).toBe("40");
  expect(FakeViewerScene.latest!.layers.get("base_image")).toBeInstanceOf(THREE.Mesh);
});

test("an image the browser cannot decode shows its name without the numbers or the plane, and is not taken for a stopped engine", async () => {
  decoding.error = new DOMException("The source image could not be decoded.", "InvalidStateError");
  const service = new FakeService(NOTHING_RUN, null);
  service.baseImage = STORED;
  await openWorkspace(service, project(NOTHING_RUN));
  expect(baseImageBox().textContent).toContain("plan.png");
  expect(field("Centre X")).toBeNull();
  expect(FakeViewerScene.latest!.layers.get("base_image") ?? null).toBeNull();
  expect(reportedServiceProblems).toEqual([]);
});
