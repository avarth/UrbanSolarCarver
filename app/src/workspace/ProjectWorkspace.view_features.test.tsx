// The distant features in the workspace: Inputs' Distant features section, which the toolbar's button, Edit in Inputs and a run's link
// open; the features read once from the service and saved whole when they change, the criteria that keep a feature in view named in
// its panel.
import { act } from "react";
import type * as THREE from "three";
import { Box3 } from "three";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { RunSummary } from "../api_client/client";
import { FakeWebSocket } from "../api_client/fake_websocket_for_test";
import type { PipelineStage, StageState } from "../stages";
import * as skyline from "../viewer/skyline";
import { FakeViewerScene } from "../viewer/fake_scene_for_test";
import { click } from "../viewer_overlays/render_for_test";
import {
  CARVED, CARVING, FakeService, NOTHING_RUN, container, dimmedCarvingLayers, endWorkspaceTest, openPanelSection, openStep, openWorkspace, pressRunAnalysis, pressedMode, project, settle, stepIsOpen, surfaceSetsBox, startWorkspaceTest, switchMode, type, unmountWorkspace,
} from "./project_workspace_for_test";

vi.mock("../viewer/scene", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../viewer/scene")>()), ViewerScene: (await import("../viewer/fake_scene_for_test")).FakeViewerScene,
}));

vi.mock("../viewer/skyline", async (importOriginal) => {
  const original = await importOriginal<typeof import("../viewer/skyline")>();
  return { ...original, defaultEyeHeightM: vi.fn(original.defaultEyeHeightM) };
});

beforeEach(() => { window.localStorage.clear(); startWorkspaceTest(); });
afterEach(endWorkspaceTest);

const SEA = { id: 1, name: "Sea", colour: "#3d85c6", squares: [[0, 15]] as [number, number][], blocks_sun_and_sky: false };
const featuresPane = () => container().querySelector<HTMLElement>(".view-features-section");
const drawingBar = () => container().querySelector<HTMLElement>(".drawing-bar");
const barButton = (label: string) => [...drawingBar()!.querySelectorAll<HTMLButtonElement>("button")].find((button) => button.textContent === label)!;
/** Chooses *item* in the menu of the feature *name*. */
const chooseForFeature = (name: string, item: string) => {
  click(featuresPane()!.querySelector<HTMLButtonElement>(`button[aria-label="Actions for ${name}"]`)!);
  click([...featuresPane()!.querySelectorAll<HTMLButtonElement>("[role=menuitem]")].find((each) => each.textContent === item)!);
};
const renameFeature = (name: string, next: string) => {
  chooseForFeature(name, "Rename");
  type(container().querySelector<HTMLInputElement>('.project-dialog input[aria-label="Name"]')!, next);
  click([...container().querySelectorAll<HTMLButtonElement>(".project-dialog button")].find((button) => button.textContent === "Rename")!);
};

test("the Distant features section opens from its header and closes again; the features are read once", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA];
  await openWorkspace(service, project(NOTHING_RUN));
  expect(featuresPane()).toBeNull();
  expect(stepIsOpen("Distant features")).toBe(false);
  openStep("Distant features");
  await settle();
  expect(stepIsOpen("Distant features")).toBe(true);
  expect(stepIsOpen("Distant features")).toBe(true);
  expect([...featuresPane()!.querySelectorAll(".feature-row-name")].map((row) => row.textContent)).toEqual(["Sea"]);
  expect(service.count("GET /view-features")).toBe(1);
  openStep("Distant features");
  expect(featuresPane()).toBeNull();
  expect(pressedMode()).toBe("inputs");
  openStep("Distant features");
  await settle();
  expect(featuresPane()).not.toBeNull();
  expect(service.count("GET /view-features")).toBe(1);
});

test("the Distant features section holds the list, the tools and the folds, with no floating pane, and the main view paints while it is open", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA];
  await openWorkspace(service, project(NOTHING_RUN));
  const scene = FakeViewerScene.latest!;
  expect(scene.layers.get("view_features") ?? null).toBeNull();
  openStep("Distant features");
  await settle();
  expect(featuresPane()!.closest(".inputs-panel")).not.toBeNull();
  expect(container().querySelector(".view-features-pane")).toBeNull();
  expect(container().querySelector(".view-features-pane-close")).toBeNull();
  expect(drawingBar()!.closest(".inputs-panel")).toBeNull();                                  // over the view
  expect(scene.layers.get("view_features")!.getObjectByName("band_grid")).toBeDefined();     // the band with its spotlight
  expect(scene.framedBands).toHaveLength(1);
  openStep("Site");
  await settle();
  expect(featuresPane()).toBeNull();
  expect(scene.layers.get("view_features") ?? null).toBeNull();
});

test("the pane is closed when a project opens", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA];
  await openWorkspace(service, project(NOTHING_RUN));
  openStep("Distant features");
  await settle();
  expect(featuresPane()).not.toBeNull();
  unmountWorkspace();
  await openWorkspace(service, project(NOTHING_RUN));
  expect(featuresPane()).toBeNull();
  expect(stepIsOpen("Distant features")).toBe(false);
});

test("a feature added in the pane is saved to the project, and the first one is the active one when the pane opens", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA];
  await openWorkspace(service, project(NOTHING_RUN));
  openStep("Distant features");
  await settle();
  expect(featuresPane()!.querySelector(".feature-row[aria-current=true] .feature-row-name")!.textContent).toBe("Sea");
  renameFeature("Sea", "Ocean");
  await settle();
  expect(service.savedViewFeatures.map((body) => body.features.map((feature) => feature.name))).toEqual([["Ocean"]]);
  await act(async () => { [...featuresPane()!.querySelectorAll("button")].find((button) => button.textContent === "Add feature")!.click(); });
  await settle();
  expect(service.viewFeatures.map((feature) => feature.name)).toEqual(["Ocean", "Feature 1"]);
});

// The tick list of a Views criterion's panel (criteria/ViewFeaturePicks.tsx) and what the pane's saves do to it.
const HILLS = { id: 2, name: "Hills", colour: "#81b29a", squares: [[10, 20]] as [number, number][], blocks_sun_and_sky: false };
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

test("a Views criterion's Edit in Inputs switches to Inputs and opens Distant features", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA];
  await openPicks(service, [1]);
  expect(featuresPane()).toBeNull();
  click([...picksList().querySelectorAll("button")].find((button) => button.textContent === "Edit in Inputs")!);
  await settle();
  expect(pressedMode()).toBe("inputs");
  expect(stepIsOpen("Distant features")).toBe(true);
  expect(featuresPane()).not.toBeNull();
  // The button goes away with Envelope's panel: the focus follows to the active feature's row, not to the page's start
  expect(document.activeElement).toBe(featuresPane()!.querySelector(".feature-row[aria-current=true]"));
});

test("a feature deleted in the pane leaves the tick list, and the workspace reads the criteria and the stage status again", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA, HILLS];
  await openPicks(service, [1, 2]);
  click(picksList().querySelector<HTMLButtonElement>(".view-feature-picks-draw")!);
  await settle();
  const projectReads = service.count("GET ");
  const statusRequests = service.count("GET /stage-status");
  click([...featuresPane()!.querySelectorAll<HTMLButtonElement>("button")].find((button) => button.getAttribute("aria-label")?.startsWith("Sea,"))!);
  chooseForFeature("Sea", "Delete");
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
  expect(picksList().querySelector(".view-feature-picks-needs")!.textContent).toBe("Select at least one feature that is drawn on the band.");
  await act(async () => click(tick("Sea")));
  await settle();
  expect(picksList().querySelector(".view-feature-picks-needs")).toBeNull();
});

// A run's refusal, failure or warning about the features links to the pane.
const linkButton = (text: string) => [...container().querySelectorAll<HTMLButtonElement>("button")].find((button) => button.textContent === text)!;
const activeRow = () => featuresPane()!.querySelector(".feature-row[aria-current=true] .feature-row-name")!.textContent;

test("a run refused for want of a feature with painted squares links to the criterion's ticks in Envelope, not to the features", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA, HILLS];
  await openPicks(service, [1]);
  await pressRunAnalysis();
  const sentence = "A Views criterion needs at least one feature with painted squares.";
  FakeWebSocket.opened[0].send({ type: "run_failed", error_type: "ConfigError", message: sentence, field_errors: [{ field: "view_features", message: sentence }] });
  await settle();
  expect(container().textContent).toContain(sentence);
  expect(featuresPane()).toBeNull();
  await act(async () => linkButton("Go to features to keep in view").click());
  await settle();
  expect(pressedMode()).toBe("design");
  expect(picksList()).not.toBeNull();
  expect(stepIsOpen("Distant features")).toBe(false);
  expect(featuresPane()).toBeNull();
});

test("a run stopped for a feature too small to hold a direction cell says so and opens the pane on that feature", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA, HILLS];
  await openPicks(service, [1, 2]);
  await pressRunAnalysis();
  FakeWebSocket.opened[0].send({ type: "run_failed", error_type: "ViewRegionTooSmallError", message: "too small", field_errors: [], values: { region: "Hills" } });
  await settle();
  expect(container().textContent).toContain("The feature Hills is too small for this run. Paint more squares for it.");
  await act(async () => linkButton("Go to features to keep in view").click());
  await settle();
  expect(pressedMode()).toBe("inputs");
  expect(stepIsOpen("Distant features")).toBe(true);
  expect(activeRow()).toBe("Hills");
  expect(document.activeElement!.querySelector(".feature-row-name")!.textContent).toBe("Hills");
});

test("a warning about the ground of one feature opens the pane with that feature active", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA, HILLS];
  await openPicks(service, [1, 2]);
  await pressRunAnalysis();
  const run = FakeWebSocket.opened[0];
  run.send({ type: "issue", stage: "preprocessing", code: "view_below_horizon_without_ground",
            message: "preprocessing: view region 'Hills' goes below the horizon, but the run has no terrain and the region has no \"starts at\" distance.",
            values: { region: "Hills", terrain_blocks_nothing: false } });
  run.send({ type: "run_finished", stages: ["preprocessing"], files: [] });
  await settle();
  await act(async () => linkButton("1 warning").click());           // the pinned bar folds the warnings behind one line
  await act(async () => linkButton("Go to features to keep in view").click());
  await settle();
  expect(activeRow()).toBe("Hills");
});

// Saves and refreshes of the picks.
test("two ticks before the first reply end with both features picked, on the screen and in the service", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA, HILLS];
  let answerFirst = () => {};
  service.pickRepliesHeld.push(new Promise<void>((resolve) => { answerFirst = resolve; }));
  await openPicks(service, []);
  await act(async () => click(tick("Sea")));
  await act(async () => click(tick("Hills")));
  expect([tick("Sea").checked, tick("Hills").checked]).toEqual([true, true]);      // shown at once, on top of the first tick
  expect(service.viewFeaturePicks).toEqual([[1]]);                                  // the second save waits for the first reply
  await act(async () => answerFirst());
  await settle();
  expect(service.viewFeaturePicks).toEqual([[1], [1, 2]]);
  expect(service.criterionViewFeatureIds).toEqual([1, 2]);
  expect([tick("Sea").checked, tick("Hills").checked]).toEqual([true, true]);
});

test("a pick the service refuses is said under the list and the tick goes back", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA, HILLS];
  service.viewFeaturePickRefusal = "There is no distant feature numbered 2.";
  await openPicks(service, [1]);
  await act(async () => click(tick("Hills")));
  await settle();
  expect(tick("Hills").checked).toBe(false);
  expect(picksList().querySelector('[role="alert"]')!.textContent).toBe("There is no distant feature numbered 2.");
  service.viewFeaturePickRefusal = null;
  await act(async () => click(tick("Hills")));
  await settle();
  expect(picksList().querySelector('[role="alert"]')).toBeNull();
  expect(tick("Hills").checked).toBe(true);
});

const addFeatureInPane = async () => {
  await act(async () => { [...featuresPane()!.querySelectorAll("button")].find((button) => button.textContent === "Add feature")!.click(); });
  await settle();
};
const openPaneFromPanel = async () => {
  click(picksList().querySelector<HTMLButtonElement>(".view-feature-picks-draw")!);
  await settle();
};

test("the picks the service holds after the features were saved are the ones the panel ticks", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA, HILLS];
  await openPicks(service, [1]);
  await openPaneFromPanel();
  service.picksAfterFeatureSave = [1, 2];                  // what the service holds may differ from what the page knows
  await addFeatureInPane();
  expect([tick("Sea").checked, tick("Hills").checked]).toEqual([true, true]);
});

test("a read of the project that was asked for before a pick was saved does not undo the pick", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA, HILLS];
  let answerRead = () => {};
  service.projectReadsHeld.push(new Promise<void>((resolve) => { answerRead = resolve; }));
  await openPicks(service, [1, 2]);
  await openPaneFromPanel();
  await addFeatureInPane();                              // the read, which has picks 1 and 2, is held
  await act(async () => click(tick("Hills")));
  await settle();
  expect(tick("Hills").checked).toBe(false);
  await act(async () => answerRead());
  await settle();
  expect([tick("Sea").checked, tick("Hills").checked]).toEqual([true, false]);
});

test("a read of the project after a features save takes the picks only: a surface set switched on meanwhile stays on", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA];
  let answerRead = () => {};
  service.projectReadsHeld.push(new Promise<void>((resolve) => { answerRead = resolve; }));
  const opened = viewProject([1]);
  await openWorkspace(service, { ...opened, inputs: { ...opened.inputs, test_surfaces: [...opened.inputs.test_surfaces!, { name: "roofs.ply", triangle_count: 4 }] } });
  openStep("Criteria");
  openPanelSection("Test surfaces");
  openPanelSection("Settings");
  await openPaneFromPanel();
  await addFeatureInPane();                              // the read, made before the set was switched on, is held
  const roofs = () => container().querySelector<HTMLInputElement>('[aria-label="Use roofs.ply"]')!;
  await act(async () => click(roofs()));
  await settle();
  expect(roofs().checked).toBe(true);
  await act(async () => answerRead());
  await settle();
  expect(roofs().checked).toBe(true);
});

test("a feature whose squares change puts out of date the criterion that picks it", async () => {
  const service = new FakeService(CARVED, CARVING);
  service.viewFeatures = [SEA];
  const opened = project(CARVED, { mode: "view" });
  await openWorkspace(service, { ...opened, criteria: [{ ...opened.criteria![0], view_feature_ids: [1] }] });
  openStep("Criteria");
  openStep("Distant features");
  await settle();
  expect(dimmedCarvingLayers()).toEqual([]);
  click(barButton("Numbers"));
  await act(async () => { barButton("Fill").click(); });
  await settle();
  expect(service.stages.preprocessing).toBe("out_of_date");
  expect(dimmedCarvingLayers().length).toBeGreaterThan(0);
});

// Links to the pane when it is already open, and to a feature that does not exist.
async function warnAbout(featureName: string) {
  await pressRunAnalysis();
  const run = FakeWebSocket.opened[0];
  run.send({ type: "issue", stage: "preprocessing", code: "view_below_horizon_without_ground",
            message: `preprocessing: view region '${featureName}' goes below the horizon, but the run has no terrain and the region has no "starts at" distance.`,
            values: { region: featureName, terrain_blocks_nothing: false } });
  run.send({ type: "run_finished", stages: ["preprocessing"], files: [] });
  await settle();
  await act(async () => linkButton("1 warning").click());
  await act(async () => linkButton("Go to features to keep in view").click());
  await settle();
}

test("a link pressed while the pane is open makes the named feature the active one", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA, HILLS];
  await openPicks(service, [1, 2]);
  await openPaneFromPanel();
  expect(activeRow()).toBe("Sea");
  await warnAbout("Hills");
  expect(featuresPane()).not.toBeNull();
  expect(activeRow()).toBe("Hills");
});

test("a link that names no feature of the project opens the pane and leaves the active feature as it was", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA, HILLS];
  await openPicks(service, [1, 2]);
  expect(featuresPane()).toBeNull();
  await warnAbout("Ghost");
  expect(featuresPane()).not.toBeNull();
  expect(activeRow()).toBe("Sea");                         // the first, as when the pane opens
});

// The band of the picked features in the main 3D view.
const bandLayer = () => FakeViewerScene.latest!.layers.get("view_features") ?? null;
const bandMeshes = () => bandLayer()!.children.filter((child) => (child as THREE.Mesh).isMesh);
const bandOpacities = () => bandMeshes().map((child) => ((child as THREE.Mesh).material as THREE.Material).opacity);

test("the main view draws the features the shown Views criterion picks on a band, the active feature of the open section stronger, and none for other modes", async () => {
  const service = new FakeService(CARVED, CARVING);
  service.viewFeatures = [SEA, HILLS];
  const opened = project(CARVED, { mode: "view" });
  await openWorkspace(service, { ...opened, criteria: [{ ...opened.criteria![0], view_feature_ids: [1, 2] }] });
  expect(FakeViewerScene.latest!.layersWithObjects()).toContain("view_features");
  expect(bandMeshes()).toHaveLength(2);
  const [plainSea, plainHills] = bandOpacities();
  expect(plainSea).toBe(plainHills);
  openStep("Distant features");
  await settle();
  const [activeSea, otherHills] = bandOpacities();
  expect(activeSea).toBeGreaterThan(otherHills);
  openStep("Distant features");                                   // closes the section
  await settle();
  expect(bandOpacities()[0]).toBe(bandOpacities()[1]);
});

// The ticked features ("Blocks sun and sky") on the band of the other modes and of Simulate.
const TICKED_SEA = { ...SEA, blocks_sun_and_sky: true };
const UNTICKED_HILLS = { ...HILLS, blocks_sun_and_sky: false };

test("a Sun hours criterion's band draws the ticked features and, fainter, the others, and none when none is ticked", async () => {
  const service = new FakeService(CARVED, CARVING);
  service.viewFeatures = [TICKED_SEA, UNTICKED_HILLS];
  await openWorkspace(service, project(CARVED));
  expect(bandMeshes().map((mesh) => mesh.name)).toEqual(["view_feature_1", "view_feature_2"]);
  const [ticked, unticked] = bandOpacities();
  expect(unticked).toBeLessThan(ticked);
  unmountWorkspace();
  const untickedService = new FakeService(CARVED, CARVING);
  untickedService.viewFeatures = [SEA, UNTICKED_HILLS];
  await openWorkspace(untickedService, project(CARVED));
  expect(FakeViewerScene.latest!.layersWithObjects()).not.toContain("view_features");
});

test("a criterion without a band of its own offers the painted features in Backdrop; the band and its eye height wait for the first tick", async () => {
  const service = new FakeService(CARVED, CARVING);
  service.viewFeatures = [SEA, UNTICKED_HILLS];                                   // none blocks sun and sky: a Sun hours criterion has no band of its own
  vi.mocked(skyline.defaultEyeHeightM).mockClear();
  await openWorkspace(service, project(CARVED));
  expect(FakeViewerScene.latest!.layersWithObjects()).not.toContain("view_features");
  openBackdrop();
  const shown = () => [...container().querySelectorAll(".viewer-backdrop-panel li")]
    .find((item) => item.textContent?.startsWith("Distant features"))!.querySelector<HTMLInputElement>("input[type='checkbox']")!;
  expect([shown().disabled, shown().checked]).toEqual([false, false]);
  expect(skyline.defaultEyeHeightM).not.toHaveBeenCalled();
  click(shown());
  await settle();
  expect(skyline.defaultEyeHeightM).toHaveBeenCalled();
  expect(bandMeshes().map((mesh) => mesh.name)).toEqual(["view_feature_1", "view_feature_2"]);
  const [sea, hills] = bandOpacities();
  expect(hills).toBe(sea);                                                       // no criterion picks them: none is fainter
  expect(FakeViewerScene.latest!.visibleLayers.has("view_features")).toBe(true);
  expect(shown().checked).toBe(true);
  click(shown());
  expect(FakeViewerScene.latest!.visibleLayers.has("view_features")).toBe(false);
  expect(FakeViewerScene.latest!.layersWithObjects()).toContain("view_features");          // built once, kept while hidden
});

test("with no ticked feature, a Sun hours criterion does not look for the band's default eye height", async () => {
  const service = new FakeService(CARVED, CARVING);
  service.viewFeatures = [SEA, UNTICKED_HILLS];
  vi.mocked(skyline.defaultEyeHeightM).mockClear();
  await openWorkspace(service, project(CARVED));
  expect(skyline.defaultEyeHeightM).not.toHaveBeenCalled();
});

test("in Develop and Inspect a Views criterion still has its band, shown, and a Sun hours criterion has the ticked feature, switched off", async () => {
  for (const workspace of ["develop", "inspect"] as const) {
    const service = new FakeService(CARVED, CARVING);
    service.viewFeatures = [TICKED_SEA, UNTICKED_HILLS];
    const opened = project(CARVED, { mode: "view" });
    await openWorkspace(service, { ...opened, criteria: [{ ...opened.criteria![0], view_feature_ids: [2] }] });
    await switchMode(workspace);
    await settle();
    expect(bandMeshes().map((mesh) => mesh.name), workspace).toEqual(["view_feature_2", "view_feature_1"]);
    expect(FakeViewerScene.latest!.visibleLayers.has("view_features"), workspace).toBe(true);
    unmountWorkspace();
    const sunService = new FakeService(CARVED, CARVING);
    sunService.viewFeatures = [TICKED_SEA, UNTICKED_HILLS];
    await openWorkspace(sunService, project(CARVED));
    await switchMode(workspace);
    await settle();
    expect(bandMeshes().map((mesh) => mesh.name), workspace).toEqual(["view_feature_1", "view_feature_2"]);
    expect(FakeViewerScene.latest!.visibleLayers.has("view_features"), workspace).toBe(false);
    unmountWorkspace();
    const untickedService = new FakeService(CARVED, CARVING);
    untickedService.viewFeatures = [UNTICKED_HILLS];
    await openWorkspace(untickedService, project(CARVED));
    await switchMode(workspace);
    await settle();
    expect(FakeViewerScene.latest!.layersWithObjects(), workspace).not.toContain("view_features");
    unmountWorkspace();
  }
});

test("an angle rule (tilted_plane) criterion has no obstacle band", async () => {
  const service = new FakeService(CARVED, CARVING);
  service.viewFeatures = [TICKED_SEA];
  await openWorkspace(service, project(CARVED, { mode: "tilted_plane" }));
  expect(FakeViewerScene.latest!.layersWithObjects()).not.toContain("view_features");
});

test("a Views criterion's band keeps its picked and unpicked features whether or not they are ticked", async () => {
  const service = new FakeService(CARVED, CARVING);
  service.viewFeatures = [SEA, UNTICKED_HILLS];
  const opened = project(CARVED, { mode: "view" });
  await openWorkspace(service, { ...opened, criteria: [{ ...opened.criteria![0], view_feature_ids: [1] }] });
  expect(bandMeshes().map((mesh) => mesh.name)).toEqual(["view_feature_1", "view_feature_2"]);
});

test("in Simulate the ticked feature is drawn, and the other fainter, whatever the shown criterion's mode", async () => {
  const service = new FakeService(CARVED, CARVING);
  service.viewFeatures = [TICKED_SEA, UNTICKED_HILLS];
  await openWorkspace(service, project(CARVED, { mode: "tilted_plane" }));
  expect(FakeViewerScene.latest!.layersWithObjects()).not.toContain("view_features");
  await switchMode("simulate");
  await settle();
  expect(bandMeshes().map((mesh) => mesh.name)).toEqual(["view_feature_1", "view_feature_2"]);
  const [ticked, unticked] = bandOpacities();
  expect(unticked).toBeLessThan(ticked);
});

test("in Simulate a study made from a Views criterion shows the ticked features on the band, not the picked ones", async () => {
  const service = new FakeService(CARVED, CARVING);
  service.viewFeatures = [TICKED_SEA, UNTICKED_HILLS];
  const opened = project(CARVED, { mode: "view" });
  await openWorkspace(service, { ...opened, criteria: [{ ...opened.criteria![0], view_feature_ids: [2] }] });
  expect(bandMeshes().map((mesh) => mesh.name)).toEqual(["view_feature_2", "view_feature_1"]);      // Design: the picks, then the other, fainter
  await switchMode("simulate");
  await settle();
  expect(bandMeshes().map((mesh) => mesh.name)).toEqual(["view_feature_1", "view_feature_2"]);      // Simulate: the ticked one, then the other, fainter
});

test("a save of the distant features reads the studies again", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA];
  await openWorkspace(service, project(NOTHING_RUN));
  openStep("Distant features");
  await settle();
  const reads = service.count("GET /studies");
  renameFeature("Sea", "Ocean");
  await settle();
  expect(service.savedViewFeatures).toHaveLength(1);
  expect(service.count("GET /studies")).toBe(reads + 1);
});

// Sea's square, altitudes 0 to 2, has its foot on the horizon, at the eye's height
const horizonZOfBand = () => {
  const positions = (bandMeshes()[0] as THREE.Mesh).geometry.getAttribute("position");
  return Math.min(...Array.from({ length: positions.count }, (_, index) => positions.getZ(index)));
};
const eyeOfPane = () => FakeViewerScene.latest!.skylines.at(-1)!.eye;
const eyeField = () => featuresPane()!.querySelector<HTMLInputElement>('.view-features-eye input')!;
// A maximum volume 20 m high on z = 0, and a test surface from 4 to 8 m: the default eye height is 6 m
async function openViewProjectWithPane(service: FakeService, context: string | null = null) {
  service.viewFeatures = [SEA];
  service.inputFileContents["/inputs/max_volume/volume.obj"] = "v 0 0 0\nv 10 0 0\nv 0 10 0\nv 0 0 20\nf 1 2 3\nf 1 2 4\nf 1 3 4\nf 2 3 4\n";
  service.inputFileContents["/inputs/test_surfaces/surfaces.obj"] = "v 0 0 4\nv 5 0 4\nv 0 0 8\nf 1 2 3\n";
  const opened = project(CARVED, { mode: "view" });
  const inputs = context === null ? opened.inputs : { ...opened.inputs, context: [{ name: "city.obj", triangle_count: 12 }] };
  if (context !== null) service.inputFileContents["/inputs/context/city.obj"] = context;
  await openWorkspace(service, { ...opened, inputs, criteria: [{ ...opened.criteria![0], view_feature_ids: [1] }] });
  openStep("Distant features");
  await settle();
}

test("the main view's band and the pane's painting stand on the same eye, at the default while no height is saved", async () => {
  await openViewProjectWithPane(new FakeService(CARVED, CARVING));
  expect(eyeField().value).toBe("6");
  expect(eyeOfPane()[2]).toBeCloseTo(6, 6);
  expect(horizonZOfBand()).toBeCloseTo(6, 4);
});

test("while the middle of the site is inside a building of the context, the default eye rises 3 m at a time until it is out", async () => {
  // A closed building round the eye (5, 5), 10.5 m high, its faces turned outward: 6 m and 9 m are inside it, 12 m is above its roof
  const building = ["v -5 -5 0", "v 15 -5 0", "v 15 15 0", "v -5 15 0", "v -5 -5 10.5", "v 15 -5 10.5", "v 15 15 10.5", "v -5 15 10.5",
    "f 1 3 2", "f 1 4 3", "f 5 6 7", "f 5 7 8", "f 1 2 6", "f 1 6 5", "f 2 3 7", "f 2 7 6", "f 3 4 8", "f 3 8 7", "f 4 1 5", "f 4 5 8", ""].join("\n");
  await openViewProjectWithPane(new FakeService(CARVED, CARVING), building);
  expect(eyeField().value).toBe("12");
  expect(eyeOfPane()[2]).toBeCloseTo(12, 6);
  expect(horizonZOfBand()).toBeCloseTo(12, 4);
});

test("with the test surfaces to one side of the maximum volume, the main view's band stands on the compass ring: the scene hemisphere's centre and radius", async () => {
  const service = new FakeService(CARVED, CARVING);
  service.viewFeatures = [SEA];
  service.inputFileContents["/inputs/max_volume/volume.obj"] = "v 0 0 0\nv 10 0 0\nv 0 10 0\nv 0 0 20\nf 1 2 3\nf 1 2 4\nf 1 3 4\nf 2 3 4\n";
  service.inputFileContents["/inputs/test_surfaces/surfaces.obj"] = "v 20 0 4\nv 30 0 4\nv 20 0 8\nf 1 2 3\n";      // 10 to 20 m east of the volume
  const opened = project(CARVED, { mode: "view" });
  await openWorkspace(service, { ...opened, criteria: [{ ...opened.criteria![0], view_feature_ids: [1] }] });
  const ring = FakeViewerScene.latest!.sceneHemisphere!;
  const maxVolumeLayer = FakeViewerScene.latest!.layers.get("max_volume")!;
  maxVolumeLayer.updateMatrixWorld(true);
  const positions = (bandMeshes()[0] as THREE.Mesh).geometry.getAttribute("position");
  for (let index = 0; index < positions.count; index++) {
    expect(Math.hypot(positions.getX(index) - ring.centre[0], positions.getY(index) - ring.centre[1])).toBeCloseTo(ring.radius, 4);
  }
  // the ring's centre is the middle of the site, 15 m east of the volume's corner, not the volume's middle 5 m east of it
  const box = new Box3().setFromObject(maxVolumeLayer);
  expect(ring.centre[0] - box.min.x).toBeCloseTo(15, 4);
  expect(ring.radius).toBeCloseTo(22.5, 4);
});

test("a saved eye height wins over the default, in the pane and in the main view", async () => {
  const service = new FakeService(CARVED, CARVING);
  service.viewEyeHeightM = 3;
  await openViewProjectWithPane(service);
  expect(eyeField().value).toBe("3");
  expect(eyeOfPane()[2]).toBeCloseTo(3, 6);
  expect(horizonZOfBand()).toBeCloseTo(3, 4);
});

test("a Views criterion that ticks Sea draws Mountain too, fainter; one that ticks nothing still draws the project's features, and none without squares", async () => {
  const mountain = { ...HILLS, name: "Mountain" };
  const service = new FakeService(CARVED, CARVING);
  service.viewFeatures = [SEA, mountain];
  const opened = project(CARVED, { mode: "view" });
  await openWorkspace(service, { ...opened, criteria: [{ ...opened.criteria![0], view_feature_ids: [1] }] });
  expect(bandMeshes().map((mesh) => mesh.name)).toEqual(["view_feature_1", "view_feature_2"]);
  const [sea, faint] = bandOpacities();
  expect(faint).toBeCloseTo(sea / 3, 6);
  unmountWorkspace();

  const unpicked = new FakeService(CARVED, CARVING);
  unpicked.viewFeatures = [SEA];
  await openWorkspace(unpicked, { ...opened, criteria: [{ ...opened.criteria![0], view_feature_ids: [] }] });
  expect(bandMeshes().map((mesh) => mesh.name)).toEqual(["view_feature_1"]);
  unmountWorkspace();

  const empty = new FakeService(CARVED, CARVING);
  empty.viewFeatures = [{ ...SEA, squares: [] }];
  await openWorkspace(empty, { ...opened, criteria: [{ ...opened.criteria![0], view_feature_ids: [] }] });
  expect(FakeViewerScene.latest!.layersWithObjects()).not.toContain("view_features");
});

// What is still seen: the band offers the squares of the shown criterion's run, each with its share still seen.
const RUN_SQUARES = { features: [{ feature_id: 1, name: "Sea", squares: [[0, 15], [1, 15]] as [number, number][], still_seen: [0.5, null] }] };
const shadingButton = (label: string) => [...container().querySelectorAll<HTMLButtonElement>(".viewer-band-shading button")].find((button) => button.textContent === label);
const openBackdrop = () => click(container().querySelector<HTMLButtonElement>(".viewer-backdrop-button")!);
const openLayersMenu = () => click(container().querySelector<HTMLButtonElement>(".viewer-layers-menu > button")!);
async function openCarvedViewProject(picks: number[]) {
  const service = new FakeService(CARVED, CARVING);
  service.viewFeatures = [SEA, HILLS];
  service.viewSquares = RUN_SQUARES;
  const opened = project(CARVED, { mode: "view" });
  await openWorkspace(service, { ...opened, criteria: [{ ...opened.criteria![0], view_feature_ids: picks }] });
  return service;
}

test("a carved Views criterion's band starts on its features and offers Still seen, which draws the run's squares with their shares", async () => {
  await openCarvedViewProject([2]);
  expect(bandMeshes().map((mesh) => mesh.name)).toEqual(["view_feature_2", "view_feature_1"]);           // the picks now: Hills; then Sea, fainter
  openBackdrop();
  expect(shadingButton("Features")!.getAttribute("aria-pressed")).toBe("true");
  click(shadingButton("View remaining")!);
  await settle();
  expect(bandMeshes().map((mesh) => mesh.name)).toEqual(["view_feature_1", "view_unseen_squares"]);      // the run's: Sea, one square unseen
  expect(container().querySelector(".viewer-legend")!.textContent).toContain("View remaining");
});

test("with nothing picked, the band draws the project's features faint and offers Still seen, which draws the run's squares only", async () => {
  await openCarvedViewProject([]);
  expect(bandMeshes().map((mesh) => mesh.name)).toEqual(["view_feature_1", "view_feature_2"]);
  openBackdrop();
  expect(shadingButton("View remaining")).toBeDefined();
  click(shadingButton("View remaining")!);
  await settle();
  expect(FakeViewerScene.latest!.layersWithObjects()).toContain("view_features");
  expect(bandMeshes().map((mesh) => mesh.name)).toEqual(["view_feature_1", "view_unseen_squares"]);
});

// A carved Views criterion whose run summary names its regions as the service does: by the current names of the features they were
// written from (run_summary.region_names_now). The table By feature is shown for two regions or more.
const regionKept = (name: string) => ({ name, view_kept: 0.6, view_kept_start: 0.02, points_with_view: 80, points_without_view_left: 20 });
const viewKept = (name: string) => ({
  looks_at: "features" as const, view_kept: 0.6, view_kept_start: 0.02, points_with_view: 80, points_without_view_left: 20, by_height: [],
  regions: [regionKept(name), regionKept("Hills")],
});
const summaryNaming = (name: string) => ({
  carving: CARVING, envelope: null, massing: null,
  criteria: [{ id: "1", name: "view", colour: "#4477aa", mode: "view", carving: { ...CARVING, view: viewKept(name) }, voxels_at_start: 1000, volume_kept_m3: 610,
               view_cells: { regions: [name, "Hills"], cells: 300, cell_deg: 1, protect_hidden_views: false } }],
});
// GET run/view-squares is listed with the criterion it asks for
const viewSquaresRequests = (service: FakeService) => service.requests.filter((made) => made.startsWith("GET /run/view-squares")).length;
const regionsTable = () => container().querySelector<HTMLElement>(".view-kept-regions");

test("a rename in the pane reaches the results at once: the table and the tick list name the feature anew; a fill fetches nothing more", async () => {
  const service = new FakeService(CARVED, CARVING);
  service.viewFeatures = [SEA, HILLS];
  service.viewSquares = RUN_SQUARES;
  service.summary = summaryNaming("Sea");
  const opened = project(CARVED, { mode: "view" });
  await openWorkspace(service, { ...opened, criteria: [{ ...opened.criteria![0], view_feature_ids: [1, 2] }] });
  openStep("Criteria");
  openPanelSection("Settings");
  openPanelSection("Carving rule");
  expect(regionsTable()!.textContent).toContain("Sea");
  expect(tick("Sea").closest("label")!.textContent).not.toContain("level");
  openStep("Distant features");
  await settle();
  const summaries = service.count("GET /run/summary"), squares = viewSquaresRequests(service);
  service.summary = summaryNaming("Ocean");
  service.viewSquares = { features: [{ ...RUN_SQUARES.features[0], name: "Ocean" }] };
  renameFeature("Sea", "Ocean");
  await settle();
  expect(service.count("GET /run/summary")).toBe(summaries + 1);
  expect(viewSquaresRequests(service)).toBe(squares + 1);
  expect(regionsTable()!.textContent).toContain("Ocean");
  expect(regionsTable()!.querySelector(".view-kept-swatch-none")).toBeNull();          // the feature's colour, found by its name
  expect(tick("Ocean").closest("label")!.textContent).toContain("Ocean");
  // A change of squares names nothing anew: no fetch of the results
  click(barButton("Numbers"));
  await act(async () => { barButton("Fill").click(); });
  await settle();
  expect(service.savedViewFeatures).toHaveLength(2);
  expect(service.count("GET /run/summary")).toBe(summaries + 1);
  expect(viewSquaresRequests(service)).toBe(squares + 1);
});

test("while a run is in progress the pane's controls that save are off and say why", async () => {
  const analysisOutOfDate: Record<PipelineStage, StageState> = { ...CARVED, preprocessing: "out_of_date" };
  const service = new FakeService(analysisOutOfDate, CARVING);
  service.viewFeatures = [SEA];
  const opened = project(analysisOutOfDate, { mode: "view" });
  await openWorkspace(service, { ...opened, criteria: [{ ...opened.criteria![0], view_feature_ids: [1] }] });
  openStep("Distant features");
  await settle();
  const button = (label: string) => sectionButton(label);
  click(button("Numbers"));
  expect(button("Paint").disabled).toBe(false);
  await pressRunAnalysis();
  expect(service.runsStarted).toHaveLength(1);
  for (const label of ["Paint", "Add feature", "Fill"]) {
    expect(button(label).disabled, label).toBe(true);
    expect(button(label).title, label).toBe("A run is in progress");
  }
  expect(featuresPane()!.querySelector<HTMLInputElement>('input[aria-label="Color of Sea"]')!.disabled).toBe(true);
});

// What a Views criterion looks at, and the surface sets it picks as targets (criteria/ViewTargetPicks.tsx).
const targetSets = [
  { name: "surfaces.obj", triangle_count: 1, used_by: ["view"] }, { name: "church.obj", triangle_count: 1, used_by: [] }, { name: "tower.obj", triangle_count: 1, used_by: [] },
];
const targetProject = (lookAt: "features" | "targets", files?: string[]) => {
  const opened = project(NOTHING_RUN, { mode: "view" });
  return { ...opened, inputs: { ...opened.inputs, test_surfaces: targetSets },
           criteria: [{ ...opened.criteria![0], view_look_at: lookAt, ...(files === undefined ? {} : { view_target_files: files }) }] };
};
const lookAtButton = (text: string) => [...container().querySelectorAll<HTMLButtonElement>(".view-look-at button")].find((button) => button.textContent === text)!;
const targetPicks = () => container().querySelector<HTMLElement>(".view-target-picks");
const targetTick = (name: string) => targetPicks()!.querySelector<HTMLInputElement>(`input[aria-label="Keep ${name} in view"]`)!;
async function openTargets(lookAt: "features" | "targets", files?: string[]) {
  const service = new FakeService(NOTHING_RUN, null);
  await openWorkspace(service, targetProject(lookAt, files));
  openStep("Criteria");
  openPanelSection("Settings");
  return service;
}

test("Targets saves what the criterion looks at and shows the sets to tick; Distant features goes back and keeps the picks", async () => {
  const service = await openTargets("features");
  expect(lookAtButton("Distant features").getAttribute("aria-pressed")).toBe("true");
  expect(targetPicks()).toBeNull();
  await act(async () => click(lookAtButton("View targets")));
  await settle();
  expect(service.viewTargetSaves).toEqual([{ look_at: "targets", files: [] }]);
  expect(lookAtButton("View targets").getAttribute("aria-pressed")).toBe("true");
  expect(picksList()).toBeNull();
  expect(targetPicks()!.querySelector(".view-target-picks-needs")!.textContent).toBe("Select at least one view target.");
  await act(async () => click(targetTick("tower.obj")));
  await settle();
  await act(async () => click(targetTick("church.obj")));
  await settle();
  expect(service.viewTargetSaves.slice(1)).toEqual([{ look_at: "targets", files: ["tower.obj"] }, { look_at: "targets", files: ["church.obj", "tower.obj"] }]);
  expect([targetTick("church.obj").checked, targetTick("tower.obj").checked]).toEqual([true, true]);
  expect(targetPicks()!.querySelector(".view-target-picks-needs")).toBeNull();
  await act(async () => click(lookAtButton("Distant features")));
  await settle();
  expect(service.viewTargetSaves.at(-1)).toEqual({ look_at: "features", files: ["church.obj", "tower.obj"] });
  expect(targetPicks()).toBeNull();
  expect(picksList()).not.toBeNull();
});

test("a criterion that looks at targets opens on the sets it picks", async () => {
  await openTargets("targets", ["tower.obj"]);
  expect(picksList()).toBeNull();
  expect([targetTick("church.obj").checked, targetTick("tower.obj").checked]).toEqual([false, true]);
  expect(targetTick("surfaces.obj").disabled).toBe(true);
});

test("a set picked as a target is off in the test surfaces, also while the criterion looks at distant features", async () => {
  await openTargets("features", ["church.obj"]);
  openPanelSection("Test surfaces");
  const useSwitch = (name: string) => container().querySelector<HTMLInputElement>(`[data-section="test_surfaces"] [aria-label="Use ${name}"]`)!;
  expect([useSwitch("church.obj").disabled, useSwitch("tower.obj").disabled]).toEqual([true, false]);
  expect(container().querySelector('[data-section="test_surfaces"]')!.textContent).toContain("Used as a view target of this criterion");
});

const siteSetsBox = () => surfaceSetsBox()!;
const confirmDialog = () => container().querySelector<HTMLElement>('[role="dialog"]');

test("removing a set the criterion picks as a target asks first, then removes it with the picks dropped and reads the criteria again", async () => {
  const service = await openTargets("targets", ["church.obj", "tower.obj"]);
  openStep("Site");
  await act(async () => siteSetsBox().querySelector<HTMLButtonElement>('[aria-label="Remove church.obj"]')!.click());
  expect(service.requests.some((request) => request.startsWith("DELETE /inputs/"))).toBe(false);
  expect(confirmDialog()!.querySelector("p")!.textContent).toBe("church.obj is a view target of view. Removing it also removes it from view.");
  await act(async () => [...confirmDialog()!.querySelectorAll("button")].find((button) => button.textContent === "Cancel")!.click());
  expect(confirmDialog()).toBeNull();
  const projectReads = service.count("GET ");
  await act(async () => siteSetsBox().querySelector<HTMLButtonElement>('[aria-label="Remove church.obj"]')!.click());
  await act(async () => [...confirmDialog()!.querySelectorAll("button")].find((button) => button.textContent === "Remove")!.click());
  await settle();
  expect(service.requests).toContain("DELETE /inputs/test_surfaces/church.obj?drop_target_picks=true");
  expect(service.requests.filter((request) => request.startsWith("DELETE /inputs/"))).toHaveLength(1);
  expect(confirmDialog()).toBeNull();
  expect(service.count("GET ")).toBeGreaterThan(projectReads);
  expect(service.criterionViewTargetFiles).toEqual(["tower.obj"]);
});

test("a set that is a test surface of the criterion is still refused with its users named, not asked about", async () => {
  await openTargets("features", ["tower.obj"]);
  openStep("Site");
  const remove = container().querySelector<HTMLButtonElement>('[aria-label="Remove surfaces.obj"]')!;
  expect(remove.disabled).toBe(true);
  expect(remove.title).toContain("Used by view. Turn it off there before you remove it.");
});

// The targets of the shown criterion in the main 3D view (use_view_targets.ts): sets under the Layers menu's Surface sets entry, drawn
// after the Site section only.
const targetsLayer = () => (FakeViewerScene.latest!.layers.get("view_targets") ?? null) as THREE.Group | null;
const carvedTargetProject = (lookAt: "features" | "targets", settings: Record<string, unknown> = {}) => {
  const opened = project(CARVED, { mode: "view", ...settings });
  return { ...opened, inputs: { ...opened.inputs, test_surfaces: targetSets },
           criteria: [{ ...opened.criteria![0], view_look_at: lookAt, view_target_files: ["church.obj"] }] };
};
const CHURCH_RUN = { targets: [{ file: "church.obj", name: "church.obj", quads: [[[0, 0, 0], [1, 0, 0], [1, 0, 1], [0, 0, 1]], [[1, 0, 0], [2, 0, 0], [2, 0, 1], [1, 0, 1]]],
                                  still_seen: [0.5, null] }] };
/** The Surface sets entry of the open Layers menu, a set's row under it and the entry's switch Targets | Still seen. */
const surfaceSetsEntry = () => [...container().querySelectorAll<HTMLElement>(".viewer-layers-panel > li")]
  .find((item) => item.querySelector(".viewer-layer-row label")!.textContent === "Surface sets")!;
const setRow = (file: string) => [...surfaceSetsEntry().querySelectorAll<HTMLElement>(".viewer-layer-parts li")]
  .find((row) => row.querySelector(".viewer-layer-name")!.textContent === file)!;
const targetsShading = (label: string) => [...surfaceSetsEntry().querySelectorAll<HTMLButtonElement>(".viewer-band-shading button")].find((button) => button.textContent === label);

test("painted features without a maximum volume: Backdrop's row names the maximum volume and offers no band", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA];
  const detail = project(NOTHING_RUN, { mode: "daylight" });
  await openWorkspace(service, { ...detail, inputs: { ...detail.inputs, max_volume: [] }, joined_bounds: null });
  act(() => container().querySelector<HTMLButtonElement>(".viewer-backdrop-button")!.click());
  const row = [...container().querySelectorAll<HTMLElement>(".viewer-backdrop-panel li")].find((item) => item.textContent!.includes("Distant features"))!;
  expect(row.querySelector<HTMLInputElement>("input[type='checkbox']")!.disabled).toBe(true);
  expect(row.textContent).toContain("drawn around the maximum volume");
});

test("a criterion that looks at targets draws them as outlines in the main view, and the painted distant features shown from the start", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA];
  await openWorkspace(service, targetProject("targets", ["church.obj"]));
  openStep("Criteria");
  await settle();
  expect(targetsLayer()!.children.map((child) => child.type)).toContain("LineSegments");
  // The user: a Views criterion's distant features show by themselves. Looking at targets, it picks none: all are drawn at full strength.
  expect(FakeViewerScene.latest!.layersWithObjects()).toContain("view_features");
  expect(FakeViewerScene.latest!.visibleLayers.has("view_features")).toBe(true);
  openLayersMenu();
  expect(setRow("church.obj").querySelector(".viewer-set-mark-hatched")).not.toBeNull();
  expect(setRow("church.obj").querySelector("label")!.title).toBe("church.obj: view target of view");
});

test("a criterion that looks at distant features draws no targets, whatever picks it keeps", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  await openWorkspace(service, targetProject("features", ["church.obj"]));
  openStep("Criteria");
  await settle();
  expect(targetsLayer()).toBeNull();
  openLayersMenu();
  expect(setRow("church.obj").querySelector("label")!.title).toBe("church.obj: not used by view");        // drawn as a set it does not use
});

test("a carved criterion that looks at targets offers Targets | Still seen, which draws the patches of its run and the legend", async () => {
  const service = new FakeService(CARVED, CARVING);
  service.viewTargets = CHURCH_RUN;
  await openWorkspace(service, carvedTargetProject("targets"));
  openStep("Criteria");
  await settle();
  expect(service.requests.some((made) => made.startsWith("GET /run/view-targets"))).toBe(true);
  expect(targetsLayer()!.children.map((child) => child.type)).toContain("LineSegments");
  openLayersMenu();
  expect(targetsShading("Targets")!.getAttribute("aria-pressed")).toBe("true");
  click(targetsShading("View remaining")!);
  await settle();
  expect(targetsLayer()!.children.map((child) => child.name)).toEqual(["view_target_church.obj", "view_unseen_patches"]);
  expect(container().querySelector(".viewer-legend")!.textContent).toContain("View remaining");
});

test("in the Site step a criterion looking at targets draws no outlines, no switch and no cut", async () => {
  const service = new FakeService(CARVED, CARVING);
  service.viewTargets = CHURCH_RUN;
  // Its test points counted from 5 m above the lowest: the Criteria step cuts its test surfaces there
  service.summary = { ...service.summary, criteria: [{ id: "1", carving: CARVING, view_targets: { points_top_m: 30, points_lowest_z: 0 } }] as unknown as RunSummary["criteria"] };
  await openWorkspace(service, carvedTargetProject("targets", { view_from_height_m: 5 }));
  openStep("Criteria");
  await settle();
  expect(targetsLayer()!.children.map((child) => child.type)).toContain("LineSegments");
  openLayersMenu();
  expect(targetsShading("View remaining")).toBeDefined();
  expect(surfaceSetsEntry().querySelector('[aria-label="About Surface sets"]')!.getAttribute("title")).toBe("Gray parts are not included");
  openLayersMenu();
  openStep("Site");
  await settle();
  expect(targetsLayer()).toBeNull();
  openLayersMenu();
  expect(targetsShading("View remaining")).toBeUndefined();
  expect(surfaceSetsEntry().querySelector('[aria-label="About Surface sets"]')).toBeNull();
  expect(setRow("church.obj").querySelector("label")!.title).toBe("church.obj");
});

test("unticking a target set hides its outline and its patches", async () => {
  const service = new FakeService(CARVED, CARVING);
  service.viewTargets = CHURCH_RUN;
  await openWorkspace(service, carvedTargetProject("targets"));
  openStep("Criteria");
  await settle();
  openLayersMenu();
  click(setRow("church.obj").querySelector("input")!);
  await settle();
  expect(targetsLayer()).toBeNull();
  click(setRow("church.obj").querySelector("input")!);
  await settle();
  expect(targetsLayer()!.children.map((child) => child.type)).toContain("LineSegments");
  click(targetsShading("View remaining")!);
  await settle();
  expect(targetsLayer()!.children.map((child) => child.name)).toEqual(["view_target_church.obj", "view_unseen_patches"]);
  click(setRow("church.obj").querySelector("input")!);
  await settle();
  expect(targetsLayer()).toBeNull();
  expect(targetsShading("View remaining")!.getAttribute("aria-pressed")).toBe("true");        // the switch stays, for when the set is ticked again
});

// --- The section and the other modes

/** A ray from the band's eye at *bearing* and *altitude* (degrees): it meets the band on that square. */
function rayToBand(bearing: number, altitude: number) {
  const band = FakeViewerScene.latest!.framedBands.at(-1)!;
  const azimuth = (bearing * Math.PI) / 180;
  return { origin: band.eye, direction: [Math.sin(azimuth), Math.cos(azimuth), Math.tan((altitude * Math.PI) / 180)] as [number, number, number] };
}
/** A button of the section or of its drawing bar over the view. */
const sectionButton = (label: string) =>
  [...container().querySelectorAll<HTMLButtonElement>(".view-features-section button, .drawing-bar button")].find((candidate) => candidate.textContent === label)!;

/** Opens the section from the toolbar and turns Paint on. */
async function paintOn(service: FakeService) {
  service.viewFeatures = [SEA];
  await openWorkspace(service, project(NOTHING_RUN));
  openStep("Distant features");
  await settle();
  click(sectionButton("Paint"));
  await settle();
}

test("Distant features opened from Simulate goes to Inputs, and Simulate's view is drawn when back", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [SEA];
  await openWorkspace(service, project(NOTHING_RUN));
  switchMode("simulate");
  await settle();
  expect(container().querySelector(".simulate-view")).not.toBeNull();
  openStep("Distant features");
  await settle();
  expect(pressedMode()).toBe("inputs");
  expect(stepIsOpen("Distant features")).toBe(true);
  switchMode("simulate");
  await settle();
  expect(container().querySelector(".simulate-view")).not.toBeNull();
});

test("a stroke painted in the section is saved once on release", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  await paintOn(service);
  const scene = FakeViewerScene.latest!;
  act(() => scene.sendPointerRay(rayToBand(40, 10)));
  act(() => scene.pressPointer(true, rayToBand(40, 10)));
  act(() => scene.sendPointerRay(rayToBand(60, 10)));
  act(() => scene.pressPointer(false, rayToBand(60, 10)));
  await settle();
  expect(service.savedViewFeatures).toHaveLength(1);
});

test("switching to Envelope mid-stroke gives the stroke up, as closing the pane did, and turns the tool off", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  await paintOn(service);
  const scene = FakeViewerScene.latest!;
  act(() => scene.sendPointerRay(rayToBand(40, 10)));
  act(() => scene.pressPointer(true, rayToBand(40, 10)));
  act(() => scene.sendPointerRay(rayToBand(60, 10)));
  switchMode("design");
  await settle();
  act(() => scene.pressPointer(false, rayToBand(60, 10)));
  await settle();
  expect(service.savedViewFeatures).toHaveLength(0);
  expect(scene.toolHoldsLeftButton).toBe(false);
  switchMode("inputs");
  await settle();
  expect(stepIsOpen("Distant features")).toBe(true);
  expect(sectionButton("Paint").getAttribute("aria-pressed")).toBe("false");
});

test("a stroke after a run started is not saved", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  await paintOn(service);
  await pressRunAnalysis();
  expect(service.runsStarted).toHaveLength(1);
  const scene = FakeViewerScene.latest!;
  act(() => scene.sendPointerRay(rayToBand(40, 10)));
  act(() => scene.pressPointer(true, rayToBand(40, 10)));
  act(() => scene.sendPointerRay(rayToBand(60, 10)));
  act(() => scene.pressPointer(false, rayToBand(60, 10)));
  await settle();
  expect(service.savedViewFeatures).toHaveLength(0);
});

test("Ctrl+Z with the focus in a Site field does not undo painting", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  await paintOn(service);
  const scene = FakeViewerScene.latest!;
  act(() => scene.sendPointerRay(rayToBand(40, 10)));
  act(() => scene.pressPointer(true, rayToBand(40, 10)));
  act(() => scene.pressPointer(false, rayToBand(40, 10)));
  await settle();
  expect(service.savedViewFeatures).toHaveLength(1);
  openStep("Site");
  await settle();
  container().querySelector<HTMLElement>(".inputs-panel button")!.focus();
  act(() => { document.dispatchEvent(new KeyboardEvent("keydown", { key: "z", ctrlKey: true, bubbles: true })); });
  await settle();
  expect(service.savedViewFeatures).toHaveLength(1);
});

test("after a switch to Envelope with the pointer resting over the hidden section, Ctrl+Z does not undo painting", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  await paintOn(service);
  const scene = FakeViewerScene.latest!;
  act(() => scene.sendPointerRay(rayToBand(40, 10)));
  act(() => scene.pressPointer(true, rayToBand(40, 10)));
  act(() => scene.pressPointer(false, rayToBand(40, 10)));
  await settle();
  expect(service.savedViewFeatures).toHaveLength(1);
  act(() => { featuresPane()!.dispatchEvent(new MouseEvent("pointerover", { bubbles: true })); });
  switchMode("design");
  await settle();
  container().querySelector<HTMLElement>(".workspace-panel.steps-panel button")!.focus();
  act(() => { document.dispatchEvent(new KeyboardEvent("keydown", { key: "z", ctrlKey: true, bubbles: true })); });
  await settle();
  expect(service.savedViewFeatures).toHaveLength(1);
});

test("a run that starts mid-stroke gives the stroke up, and the tools and Add wait with the reason", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  await paintOn(service);
  const scene = FakeViewerScene.latest!;
  act(() => scene.sendPointerRay(rayToBand(40, 10)));
  act(() => scene.pressPointer(true, rayToBand(40, 10)));
  act(() => scene.sendPointerRay(rayToBand(60, 10)));
  await pressRunAnalysis();
  expect(service.runsStarted).toHaveLength(1);
  act(() => scene.pressPointer(false, rayToBand(60, 10)));
  await settle();
  expect(service.savedViewFeatures).toHaveLength(0);
  for (const label of ["Paint", "Add feature"]) {
    expect(sectionButton(label).disabled, label).toBe(true);
    expect(sectionButton(label).title, label).toBe("A run is in progress");
  }
});
