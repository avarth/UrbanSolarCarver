// The base image in the open project (design/base-image.md): the Base image box of the Site step against the fake service, the
// plane in the view's base_image slot, and Reset. jsdom cannot decode an image, so loadImageBitmap answers a bitmap of 1201 x 833.
import * as THREE from "three";
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { BaseImageInfo } from "../api_client/client";
import { FakeViewerScene } from "../viewer/fake_scene_for_test";
import {
  container, endWorkspaceTest, FakeService, NOTHING_RUN, openWorkspace, project, reportedServiceProblems, settle, startWorkspaceTest,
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

test("adding a PNG shows its box with the numbers and puts the plane in the view's base_image slot", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  await openWorkspace(service, project(NOTHING_RUN));
  expect(field("Centre X")).toBeNull();
  const picker = baseImageBox().querySelector<HTMLInputElement>("input[type='file']")!;
  Object.defineProperty(picker, "files", { value: [new File(["png"], "plan.png", { type: "image/png" })], configurable: true });
  act(() => { picker.dispatchEvent(new Event("change", { bubbles: true })); });
  await settle();
  expect(service.requests).toContain("POST /base-image");
  expect(baseImageBox().textContent).toContain("plan.png");
  // The starting placement: centred on the maximum volume's bounds (0..1 m), 3 times their longest side wide
  expect(field("Centre X")!.value).toBe("0.5");
  expect(field("Centre Y")!.value).toBe("0.5");
  expect(field("Width")!.value).toBe("3");
  expect(field("Turn")!.value).toBe("0");
  expect(FakeViewerScene.latest!.layers.get("base_image")).toBeInstanceOf(THREE.Mesh);
});

test("Reset saves alignment null, and Undo saves the alignment before it again", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.baseImage = STORED;
  await openWorkspace(service, project(NOTHING_RUN));
  expect(field("Centre X")!.value).toBe("40");
  await act(async () => { button("Reset").click(); });
  await settle();
  expect(service.savedBaseImageAlignments).toEqual([null]);
  expect(field("Centre X")!.value).toBe("0.5");
  await act(async () => { button("Undo").click(); });
  await settle();
  expect(service.savedBaseImageAlignments).toEqual([null, STORED.alignment]);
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
