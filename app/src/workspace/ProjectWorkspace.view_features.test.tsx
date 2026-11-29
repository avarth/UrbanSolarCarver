// The window of the view features in the workspace: opened and closed by the toolbar's button, its features read once from the service
// and saved whole when they change, the criteria that keep a feature in view named in its panel.
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { click } from "../viewer_overlays/render_for_test";
import { FakeService, NOTHING_RUN, container, endWorkspaceTest, openWorkspace, project, settle, startWorkspaceTest, typeAndLeave } from "./project_workspace_for_test";

vi.mock("../viewer/scene", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../viewer/scene")>()), ViewerScene: (await import("../viewer/fake_scene_for_test")).FakeViewerScene,
}));

beforeEach(() => { window.localStorage.clear(); startWorkspaceTest(); });
afterEach(endWorkspaceTest);

const SEA = { id: 1, name: "Sea", colour: "#3d85c6", squares: [[0, 15]] as [number, number][], starts_at_m: null, level_m: null };
const toolbarButton = () => container().querySelector<HTMLButtonElement>('.viewer-toolbar button[aria-label="View features"]')!;
const featuresWindow = () => container().querySelector<HTMLElement>('.floating-window[role="dialog"]');

test("the toolbar's View features button opens the window and Close shuts it; the features are read once", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA];
  await openWorkspace(service, project(NOTHING_RUN));
  expect(featuresWindow()).toBeNull();
  expect(toolbarButton().getAttribute("aria-pressed")).toBe("false");
  click(toolbarButton());
  await settle();
  expect(toolbarButton().getAttribute("aria-pressed")).toBe("true");
  expect(featuresWindow()!.querySelector("h2")!.textContent).toBe("View features");
  expect([...featuresWindow()!.querySelectorAll(".feature-row-name")].map((row) => row.textContent)).toEqual(["Sea"]);
  expect(service.count("GET /view-features")).toBe(1);
  click(featuresWindow()!.querySelector("button[aria-label=Close]")!);
  expect(featuresWindow()).toBeNull();
  click(toolbarButton());
  await settle();
  expect(featuresWindow()).not.toBeNull();
  expect(service.count("GET /view-features")).toBe(1);
});

test("a feature added in the window is saved to the project, and the first one is the active one when the window opens", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA];
  await openWorkspace(service, project(NOTHING_RUN));
  click(toolbarButton());
  await settle();
  expect(featuresWindow()!.querySelector(".feature-row[aria-current=true] .feature-row-name")!.textContent).toBe("Sea");
  typeAndLeave(featuresWindow()!.querySelector<HTMLInputElement>('input[aria-label="Name of Sea"]')!, "Ocean");
  await settle();
  expect(service.savedViewFeatures.map((body) => body.features.map((feature) => feature.name))).toEqual([["Ocean"]]);
  await act(async () => { [...featuresWindow()!.querySelectorAll("button")].find((button) => button.textContent === "Add feature")!.click(); });
  await settle();
  expect(service.viewFeatures.map((feature) => feature.name)).toEqual(["Ocean", "Feature 1"]);
});
