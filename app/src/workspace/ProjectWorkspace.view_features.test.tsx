// The window of the view features in the workspace: opened and closed by the toolbar's button, its features read once from the service
// and saved whole when they change, the criteria that keep a feature in view named in its panel.
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { FakeWebSocket } from "../api_client/fake_websocket_for_test";
import { click } from "../viewer_overlays/render_for_test";
import {
  FakeService, NOTHING_RUN, container, endWorkspaceTest, openPanelSection, openStep, openWorkspace, pressRunAnalysis, project, settle, startWorkspaceTest, typeAndLeave,
} from "./project_workspace_for_test";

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

// The tick list of a Views criterion's panel (criteria/ViewFeaturePicks.tsx) and what the window's saves do to it.
const HILLS = { id: 2, name: "Hills", colour: "#81b29a", squares: [[10, 20]] as [number, number][], starts_at_m: null, level_m: null };
const viewProject = (picks: number[]) => {
  const opened = project(NOTHING_RUN, { mode: "view" });
  return { ...opened, criteria: [{ ...opened.criteria![0], view_feature_ids: picks }] };
};
const picksList = () => container().querySelector<HTMLElement>(".view-feature-picks")!;
const tick = (name: string) => picksList().querySelector<HTMLInputElement>(`input[aria-label="Keep ${name} in view"]`)!;
async function openPicks(service: FakeService, picks: number[]) {
  await openWorkspace(service, viewProject(picks));
  openStep("Criteria");
  openPanelSection("Settings");
}

test("a Views criterion's panel ticks the features it picks; ticking another saves the picks and asks for the stage status again", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA, HILLS];
  await openPicks(service, [1]);
  expect([tick("Sea").checked, tick("Hills").checked]).toEqual([true, false]);
  const statusRequests = service.count("GET /stage-status");
  await act(async () => click(tick("Hills")));
  await settle();
  expect(service.viewFeaturePicks).toEqual([[1, 2]]);
  expect([tick("Sea").checked, tick("Hills").checked]).toEqual([true, true]);
  expect(service.count("GET /stage-status")).toBeGreaterThan(statusRequests);
  await act(async () => click(tick("Sea")));
  await settle();
  expect(service.viewFeaturePicks).toEqual([[1, 2], [2]]);
});

test("the button Draw features opens the window of the features", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA];
  await openPicks(service, [1]);
  expect(featuresWindow()).toBeNull();
  click([...picksList().querySelectorAll("button")].find((button) => button.textContent === "Draw features")!);
  await settle();
  expect(featuresWindow()).not.toBeNull();
});

test("a feature deleted in the window leaves the tick list, and the workspace reads the criteria and the stage status again", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA, HILLS];
  await openPicks(service, [1, 2]);
  click(picksList().querySelector<HTMLButtonElement>(".view-feature-picks-draw")!);
  await settle();
  const projectReads = service.count("GET ");
  const statusRequests = service.count("GET /stage-status");
  click([...featuresWindow()!.querySelectorAll<HTMLButtonElement>("button")].find((button) => button.getAttribute("aria-label")?.startsWith("Sea,"))!);
  click([...featuresWindow()!.querySelectorAll<HTMLButtonElement>("button")].find((button) => button.textContent === "Delete feature")!);
  click([...container().querySelectorAll<HTMLButtonElement>(".project-dialog button")].find((button) => button.textContent === "Delete feature")!);
  await settle();
  expect(service.viewFeatures.map((feature) => feature.name)).toEqual(["Hills"]);
  expect(picksList().querySelector(`input[aria-label="Keep Sea in view"]`)).toBeNull();
  expect(service.count("GET ")).toBeGreaterThan(projectReads);
  expect(service.count("GET /stage-status")).toBeGreaterThan(statusRequests);
  // The picks the next tick saves are those the service holds now.
  expect(service.criterionViewFeatureIds).toEqual([2]);
});

test("a criterion that picks no feature with painted squares says so under its list", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA, { ...HILLS, squares: [] }];
  await openPicks(service, [2]);
  expect(picksList().querySelector(".view-feature-picks-needs")!.textContent).toBe("Pick at least one feature with painted squares.");
  await act(async () => click(tick("Sea")));
  await settle();
  expect(picksList().querySelector(".view-feature-picks-needs")).toBeNull();
});

// A run's refusal, failure or warning about the features links to the window.
const linkButton = (text: string) => [...container().querySelectorAll<HTMLButtonElement>("button")].find((button) => button.textContent === text)!;
const activeRow = () => featuresWindow()!.querySelector(".feature-row[aria-current=true] .feature-row-name")!.textContent;

test("a run refused for want of a feature with painted squares links to the window of the features", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA, HILLS];
  await openPicks(service, [1]);
  await pressRunAnalysis();
  const sentence = "A Views criterion needs at least one feature with painted squares.";
  FakeWebSocket.opened[0].send({ type: "run_failed", error_type: "ConfigError", message: sentence, field_errors: [{ field: "view_features", message: sentence }] });
  await settle();
  expect(container().textContent).toContain(sentence);
  expect(featuresWindow()).toBeNull();
  await act(async () => linkButton("Go to features to keep in view").click());
  await settle();
  expect(featuresWindow()).not.toBeNull();
});

test("a run stopped for a feature too small to hold a direction cell says so and opens the window on that feature", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA, HILLS];
  await openPicks(service, [1, 2]);
  await pressRunAnalysis();
  FakeWebSocket.opened[0].send({ type: "run_failed", error_type: "ValueError", message: "preprocessing: view region 'Hills' holds no cell at a cell size of 0.5 by 0.5 degrees", field_errors: [] });
  await settle();
  expect(container().textContent).toContain("The feature Hills is too small for this run: its squares hold no direction cell. Paint more squares for it.");
  await act(async () => linkButton("Go to features to keep in view").click());
  await settle();
  expect(activeRow()).toBe("Hills");
});

test("a warning about the ground of one feature opens the window with that feature active", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA, HILLS];
  await openPicks(service, [1, 2]);
  await pressRunAnalysis();
  const run = FakeWebSocket.opened[0];
  run.send({ type: "issue", stage: "preprocessing", code: "view_below_horizon_without_ground",
            message: "preprocessing: view region 'Hills' goes below the horizon, but the run has no terrain and the region has no \"starts at\" distance." });
  run.send({ type: "run_finished", stages: ["preprocessing"], files: [] });
  await settle();
  await act(async () => linkButton("1 warning").click());           // the pinned bar folds the warnings behind one line
  await act(async () => linkButton("Go to features to keep in view").click());
  await settle();
  expect(activeRow()).toBe("Hills");
});
