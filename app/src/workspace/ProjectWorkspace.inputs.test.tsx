// The Inputs workspace (design/workspace-modes.md, "Inputs"): its sections, the Site files moved from Carve, the links that lead
// there from Carve, and the steps reported for a rename.
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { FakeViewerScene } from "../viewer/fake_scene_for_test";
import {
  buttonIn, container, endWorkspaceTest, FakeService, NOTHING_RUN, openWorkspace, pressedMode, project, settle, showCriterionEditor, startWorkspaceTest, stepIsOpen,
  surfaceSetsBox, switchMode, unmountWorkspace,
} from "./project_workspace_for_test";
import type { WorkspaceSteps } from "./ProjectWorkspace";

vi.mock("../viewer/scene", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../viewer/scene")>()), ViewerScene: (await import("../viewer/fake_scene_for_test")).FakeViewerScene,
}));

beforeEach(startWorkspaceTest);
afterEach(endWorkspaceTest);

const inputsPanel = () => container().querySelector<HTMLElement>(".inputs-panel")!;
const carvePanel = () => container().querySelector<HTMLElement>(".workspace-panel.steps-panel")!;
const rowTitles = (panel: HTMLElement) => [...panel.querySelectorAll(".step-title")].map((title) => title.textContent);
const editor = () => container().querySelector(".site-editor");

/** A project with no maximum volume and no test surfaces yet. */
function emptyProject() {
  const detail = project(NOTHING_RUN);
  return { ...detail, inputs: { ...detail.inputs, max_volume: [], test_surfaces: [] }, joined_bounds: null };
}

test("Inputs shows its four sections with Site open, and Carve's steps are Criteria and Envelope", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), project(NOTHING_RUN));
  expect(inputsPanel().getAttribute("aria-label")).toBe("Inputs");
  expect(inputsPanel().hidden).toBe(false);
  expect(rowTitles(inputsPanel())).toEqual(["Location", "Site", "Base image", "Distant features"]);
  expect(stepIsOpen("Site")).toBe(true);
  expect(inputsPanel().querySelector(".inputs-step")).not.toBeNull();
  switchMode("design");
  await settle();
  expect(inputsPanel().hidden).toBe(true);
  expect(carvePanel().hidden).toBe(false);
  expect(rowTitles(carvePanel())).toEqual(["Criteria", "Envelope"]);
  expect(stepIsOpen("Criteria")).toBe(true);
});

test("a criterion's Open Inputs, with no test surfaces in the project, switches to Inputs with Site open", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), emptyProject(), {}, { mode: "design" });
  showCriterionEditor();
  await settle();
  act(() => buttonIn(container().querySelector(".criterion-panel")!, "Open Inputs").click());
  await settle();
  expect(pressedMode()).toBe("inputs");
  expect(stepIsOpen("Site")).toBe(true);
});

test("the empty view's Import switches to Inputs and focuses the first box's Import", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), emptyProject(), {}, { mode: "design" });
  act(() => buttonIn(container().querySelector(".viewer-empty-state")!, "Import").click());
  await settle();
  expect(pressedMode()).toBe("inputs");
  expect(document.activeElement).toBe(inputsPanel().querySelector(".inputs-step .input-add"));
});

test("drawing a site ends when another section opens or the mode changes", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.siteSource = "sites";
  await openWorkspace(service, emptyProject());
  const sitesBox = () => [...inputsPanel().querySelectorAll<HTMLElement>(".input-box")].find((box) => box.querySelector(".input-box-title-row h3")?.textContent === "Sites")!;
  act(() => buttonIn(sitesBox(), "Draw").click());
  await settle();
  expect(editor()!.textContent).toContain("Drawing Site 1");
  act(() => inputsPanel().querySelectorAll<HTMLButtonElement>(".step-header")[0].click());     // Location
  await settle();
  expect(editor()).toBeNull();
  act(() => inputsPanel().querySelectorAll<HTMLButtonElement>(".step-header")[1].click());     // Site again
  act(() => buttonIn(sitesBox(), "Draw").click());
  await settle();
  expect(editor()).not.toBeNull();
  switchMode("design");
  await settle();
  expect(editor()).toBeNull();
});

test("the steps reported keep Inputs' open section, and a workspace made again with them opens it", async () => {
  const reported = vi.fn<(steps: WorkspaceSteps) => void>();
  await openWorkspace(new FakeService(NOTHING_RUN, null), project(NOTHING_RUN), { onStepsChange: reported });
  act(() => inputsPanel().querySelectorAll<HTMLButtonElement>(".step-header")[0].click());     // Location
  await settle();
  const steps = reported.mock.lastCall![0];
  expect(steps.inputsOpen).toBe("location");
  unmountWorkspace();
  await openWorkspace(new FakeService(NOTHING_RUN, null), project(NOTHING_RUN), { startSteps: steps });
  expect(stepIsOpen("Location")).toBe(true);
  expect(stepIsOpen("Site")).toBe(false);
});

test("pointing a set's row in Inputs draws it in the view", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), project(NOTHING_RUN));
  await settle();
  act(() => surfaceSetsBox()!.querySelector<HTMLButtonElement>(".input-file-row button")!.focus());
  await settle();
  expect(FakeViewerScene.latest!.layers.get("set_highlight")).toBeDefined();
});
