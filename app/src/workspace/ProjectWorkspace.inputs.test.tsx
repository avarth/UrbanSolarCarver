// The Inputs workspace (design/workspace-modes.md, "Inputs"): its sections, the Site files that were in Carve before, the links that lead
// there from Envelope, and the steps reported for a rename.
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { FakeViewerScene } from "../viewer/fake_scene_for_test";
import {
  buttonIn, container, endWorkspaceTest, FakeService, inputsWeatherBox, locationSection, modeFixes, NOTHING_RUN, openLocation, openWorkspace, pressedMode,
  openStep, pressRunAnalysis, project, settingsButton, settle, showCriterionEditor, startWorkspaceTest, stepIsOpen, stepRow, surfaceSetsBox, switchMode, typeAndLeave,
  unmountWorkspace, waitForTheSave,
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

test("Inputs shows its four sections with Site open, and Envelope's steps are Criteria and Result", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), project(NOTHING_RUN));
  expect(inputsPanel().getAttribute("aria-label")).toBe("Inputs");
  expect(inputsPanel().hidden).toBe(false);
  expect(rowTitles(inputsPanel())).toEqual(["Location", "Base image", "Site", "Distant features"]);
  expect(stepIsOpen("Site")).toBe(true);
  expect(inputsPanel().querySelector(".inputs-step")).not.toBeNull();
  switchMode("design");
  await settle();
  expect(inputsPanel().hidden).toBe(true);
  expect(carvePanel().hidden).toBe(false);
  expect(rowTitles(carvePanel())).toEqual(["Criteria", "Result"]);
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
  openStep("Site");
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

// --- Location, with the weather file (moved from the Settings window)

const TYPED_LOCATION = { site_location: { latitude: 40.52, longitude: 22.97, time_zone: 2, source: "typed" as const, time_zone_origin: "typed" as const },
                         weather_distance_km: null, weather_time_zone: null };
/** A project with a typed location and no weather file: its location's fields can be typed in. */
function typedLocationProject() {
  const detail = project(NOTHING_RUN);
  return { ...detail, inputs: { ...detail.inputs, weather: [] }, weather_location: null, weather_latitude: null, ...TYPED_LOCATION };
}
const locationField = (name: string) => locationSection().querySelector<HTMLElement>(`[data-setting="${name}"]`);

test("Location in Inputs holds the weather box and the coordinates, and a typed latitude is saved as in Settings", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  await openWorkspace(service, typedLocationProject());
  openLocation();
  const shown = [...locationSection().querySelectorAll<HTMLElement>(".step-content [data-setting]")].map((element) => element.dataset.setting);
  expect(shown[0]).toBe("weather_file");                                              // the weather box first
  expect(inputsWeatherBox()).not.toBeNull();
  const row = locationSection().querySelector(".setting-row")!;
  expect([...row.children].map((child) => (child as HTMLElement).dataset.setting)).toEqual(["latitude", "longitude", "time_zone"]);
  expect(locationField("north_deg")).not.toBeNull();
  expect(locationField("voxel_size")).toBeNull();                                     // the shared numbers stay in Settings
  typeAndLeave(locationField("latitude")!.querySelector<HTMLInputElement>("input")!, "41");
  await waitForTheSave();
  await settle();
  expect(service.savedValues.at(-1)).toMatchObject({ latitude: 41 });
});

test("a run in progress makes the location fields, the weather box and the boxes of Site wait, with the reason (Review Focus 1)", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), typedLocationProject());
  await pressRunAnalysis();
  openLocation();
  expect(locationSection().textContent).toContain("A run is in progress");
  for (const name of ["latitude", "longitude", "time_zone"]) expect(locationField(name)!.querySelector<HTMLInputElement>("input")!.disabled, name).toBe(true);
  expect(inputsWeatherBox()!.querySelector<HTMLButtonElement>(".input-box-title-row .input-add")!.disabled).toBe(true);
  openStep("Site");
  for (const add of inputsPanel().querySelectorAll<HTMLButtonElement>(".inputs-step .input-add")) expect(add.disabled).toBe(true);
});

test("the Inputs button counts a location setting to fix and Settings does not", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.configErrorsOf = (values) => ("latitude" in values ? [{ field: "latitude", message: "Not a latitude this version reads" }] : null);
  await openWorkspace(service, typedLocationProject());
  openLocation();
  typeAndLeave(locationField("latitude")!.querySelector<HTMLInputElement>("input")!, "41");      // refused by the service
  await waitForTheSave();
  await settle();
  expect(modeFixes().inputs).toBe(1);
  expect(settingsButton().querySelector(".step-mark-error")).toBeNull();
});

// --- Base image and Distant features: what the project has, and the door to the panel that edits it

const summaryOf = (title: string) => stepRow(title).querySelector(".step-summary")?.textContent ?? null;

test("Base image in Inputs names the image in its summary and holds the panel", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), project(NOTHING_RUN));
  expect(summaryOf("Base image")).toBe("No base image");
  openStep("Base image");
  await settle();
  expect(buttonIn(stepRow("Base image"), "Add")).toBeDefined();                  // the panel's own empty state
  expect(stepRow("Base image").querySelector(".input-box-hint")).toBeNull();      // what it is: in the (i) only
  expect(stepRow("Base image").querySelector(".base-image-box")).not.toBeNull();
  unmountWorkspace();
  const withImage = new FakeService(NOTHING_RUN, null);
  withImage.baseImage = { file_name: "plan.png", width_px: 1201, height_px: 833, alignment: null, opacity: 0.7, version: "1" };
  await openWorkspace(withImage, project(NOTHING_RUN));
  await settle();
  expect(summaryOf("Base image")).toBe("plan.png");
  expect(stepRow("Base image").querySelector(".step-mark-done")).not.toBeNull();
  openStep("Base image");
  expect(stepRow("Base image").querySelector(".step-content")!.textContent).toContain("plan.png");
});

test("Distant features in Inputs counts them in its summary and holds their list, with the drawing bar over the view", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.viewFeatures = [{ id: 1, name: "Sea", colour: "#3d85c6", squares: [[0, 15]], blocks_sun_and_sky: false },
                          { id: 2, name: "Hills", colour: "#6aa84f", squares: [], blocks_sun_and_sky: true }];
  await openWorkspace(service, project(NOTHING_RUN));
  await settle();
  expect(summaryOf("Distant features")).toBe("2 features");
  expect(stepRow("Distant features").querySelector(".step-mark-done")).not.toBeNull();
  openStep("Distant features");
  await settle();
  expect([...stepRow("Distant features").querySelectorAll(".feature-row-name")].map((item) => item.textContent)).toEqual(["Sea", "Hills"]);
  expect(buttonIn(container().querySelector<HTMLElement>(".drawing-bar")!, "Paint")).toBeDefined();
});

test("Distant features without any says so, and Add feature is there to start", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), project(NOTHING_RUN));
  await settle();
  expect(summaryOf("Distant features")).toBe("No distant features yet");
  openStep("Distant features");
  expect(stepRow("Distant features").querySelector(".step-content")!.textContent).toContain("No distant features yet");
  expect(buttonIn(stepRow("Distant features"), "Add feature")).toBeDefined();
});

// --- The check of the geometry, from Inputs

test("Check geometry in Inputs opens the check with the whole window, the Inputs panel hidden", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), project(NOTHING_RUN));
  const check = buttonIn(inputsPanel().querySelector<HTMLElement>(".step-pinned-action")!, "Check geometry");
  expect(check.className).toBe("secondary-button");
  act(() => check.click());
  await settle();
  expect(pressedMode()).toBe("inspect");
  expect(inputsPanel().hidden).toBe(true);
  expect(container().querySelector(".files-panel")).not.toBeNull();
});

test("Check geometry moves the keyboard focus to Back to inputs, and Back to inputs moves it back to Check geometry", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), project(NOTHING_RUN));
  act(() => buttonIn(inputsPanel().querySelector<HTMLElement>(".step-pinned-action")!, "Check geometry").click());
  await settle();
  expect(document.activeElement?.textContent).toBe("Back to inputs");
  act(() => (document.activeElement as HTMLButtonElement).click());
  await settle();
  expect(pressedMode()).toBe("inputs");
  expect(document.activeElement).toBe(buttonIn(inputsPanel().querySelector<HTMLElement>(".step-pinned-action")!, "Check geometry"));
});

// --- The descriptions of Inputs' boxes, in an (i) beside each name

/** The help of the (i) named "About <label>" (the label in sentence case) in the element: the tooltip shown once it is pressed. */
function helpOf(element: HTMLElement, label: string): string | null {
  const info = element.querySelector<HTMLButtonElement>(`[aria-label="About ${label}"]`);
  if (info === null) return null;
  act(() => info.click());
  const help = document.getElementById(info.getAttribute("aria-describedby")!)!.querySelector(".setting-tooltip-help")!.textContent;
  act(() => info.click());
  return help;
}

test("each box of Site keeps its description in an (i) beside its name, also once it has files", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), project(NOTHING_RUN));       // with a maximum volume and test surfaces
  const site = stepRow("Site");
  expect(helpOf(site, "context")).toBe("Existing buildings and trees around the site.");
  expect(helpOf(site, "test surfaces")).toBe("Windows, facades or roofs that should keep their sun, daylight or views. Import files, or pick faces on the context or on the maximum volume.");
  expect(helpOf(site, "terrain")).toBe("The ground surface. It blocks sun and sky. Building is possible only above it.");
  expect(helpOf(site, "maximum volume")).toBe("The largest volume a building may occupy, as one or more closed meshes.");
  openLocation();
  await settle();
  expect(helpOf(locationSection(), "weather file")).not.toBeNull();
});

test("the Sites box keeps its description in an (i) beside its name once sites are drawn", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.siteSource = "sites";
  service.sites = [{ name: "Site 1", points: [[0, 0, 0], [20, 0, 0], [20, 10, 0], [0, 10, 0]], height: 30 }];
  await openWorkspace(service, project(NOTHING_RUN));
  expect(helpOf(stepRow("Site"), "sites")).toBe("Site boundaries, each with its maximum building height.");
});

test("the Base image and Distant features sections say what they are in an (i)", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), project(NOTHING_RUN));
  openStep("Base image");
  expect(helpOf(stepRow("Base image"), "base image")).toBe("A map or plan of the site as a PNG or JPEG, shown flat under the model to trace from.");
  openStep("Distant features");
  expect(helpOf(stepRow("Distant features"), "distant features"))
    .toBe("Features too distant to model, such as the sea or a mountain. Draw them on the band around the site to use them in Views criteria and view studies.");
});

test("the run report opened in Envelope does not stay over the view in Inputs", async () => {
  const built = { preprocessing: "current", thresholding: "current", exporting: "current", massing: "current" } as const;
  const service = new FakeService(built, null);
  await openWorkspace(service, project(built));
  await switchMode("design");
  openStep("Result");
  await settle();
  act(() => buttonIn(carvePanel(), "Open the run report").click());
  await settle();
  expect(container().querySelector(".run-report-panel")).not.toBeNull();
  await switchMode("inputs");
  await settle();
  expect(container().querySelector(".run-report-panel")).toBeNull();
});

test("a change of the context reads the surface sets again, so a picked set says the faces it lost", async () => {
  const service = new FakeService(NOTHING_RUN, null);
  service.storedTestSurfaces = [{ name: "surfaces.obj", triangle_count: 1 }, { name: "picked_1.ply", triangle_count: 6, shown_name: "South", picked: true }];
  await openWorkspace(service, project(NOTHING_RUN));
  if (!stepIsOpen("Site")) openStep("Site");
  await settle();
  // The service rebuilds the picked set when the context changes: two of its faces are gone
  service.storedTestSurfaces = [{ name: "surfaces.obj", triangle_count: 1 }, { name: "picked_1.ply", triangle_count: 4, shown_name: "South", picked: true, picks_lost: 2 }];
  const contextBox = [...stepRow("Site").querySelectorAll<HTMLElement>(".input-box")].find((box) => box.querySelector(".input-box-title")!.textContent === "Context")!;
  const picker = contextBox.querySelector<HTMLInputElement>('input[type="file"]')!;
  Object.defineProperty(picker, "files", { value: [new File(["v 0 0 0"], "more.obj")], configurable: true });
  act(() => picker.dispatchEvent(new Event("change", { bubbles: true })));
  await settle();
  expect(surfaceSetsBox()!.textContent).toContain("2 picked faces are no longer there");
});
