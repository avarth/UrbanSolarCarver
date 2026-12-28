// The Envelope | Simulate mode of the open workspace: Simulate hides the steps and gives the view the whole window; Design brings
// them back as they were. The switch itself, and what the page does with the mode around opening and renaming, are in App.test.tsx.
// Then the studies panel over the view in Simulate: the studies of the project, Add study, a study's popover and Run (the simulation
// is a run of the run loop, one job at a time with the runs of Design).
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { CriterionEntry, PerformanceSummary } from "../api_client/client";
import { FakeWebSocket } from "../api_client/fake_websocket_for_test";
import * as THREE from "three";
import { studyValuesOf, viewStudyValuesOf } from "../viewer/study_values_for_test";
import { TARGET_SAVE_DELAY_MILLISECONDS } from "../simulate/use_study_view";
import { FakeViewerScene } from "../viewer/fake_scene_for_test";
import { studyPaletteColour } from "../viewer/study_palettes";
import { press } from "../viewer_overlays/render_for_test";
import {
  CARVING, ENVELOPE, NOTHING_RUN, NO_LOCATION, FakeService, buttonIn, container, endWorkspaceTest, openStep, openWorkspace, pinnedBar, pressRunAnalysis, project, reasonOf,
  settle, startWorkspaceTest, stepRow, switchMode, reportedServiceProblems, openProjectSettings, closeProjectSettings, projectSettings, locationSection, openLocation, openPanelSection, typeAndLeave, waitForTheSave,
} from "./project_workspace_for_test";
import { CURRENT, FACADES, openChainWith } from "./chain_service_for_test";
import {
  SimulateService, addStudyButton, addStudyMenuItems, chooseAddStudy, openSameAsCriterion, openViews, openSimulate, openStudySettings, runButton, selectedStudyName, simulateService, study,
  studyLine, studyNames, studyPopover, studyRow, studyRows, studiesPanel,
} from "./simulate_service_for_test";

vi.mock("../viewer/scene", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../viewer/scene")>()), ViewerScene: (await import("../viewer/fake_scene_for_test")).FakeViewerScene,
}));

beforeEach(startWorkspaceTest);
afterEach(endWorkspaceTest);

// Envelope's steps (Inputs' sections are in a panel of their own)
const panel = () => container().querySelector<HTMLElement>(".steps-panel")!;
const stepsScroller = () => container().querySelector<HTMLElement>(".steps-panel .step-list")!;
const openStepTitle = () => container().querySelector('.steps-panel .step-header[aria-expanded="true"] .step-title')?.textContent;

/** jsdom does not lay out, so scrollTop does nothing there: a settable one stands in, which a browser clears when the element is hidden. */
function makeScrollable(element: HTMLElement) {
  let top = 0;
  Object.defineProperty(element, "scrollTop", { get: () => top, set: (value: number) => { top = value; }, configurable: true });
}
const scrollTo = (element: HTMLElement, top: number) => act(() => {
  element.scrollTop = top;
  element.dispatchEvent(new Event("scroll"));
});

test("Simulate hides the steps and Design shows them again with the same step open and scrolled", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), project(NOTHING_RUN));
  makeScrollable(stepsScroller());
  openStep("Criteria");
  scrollTo(stepsScroller(), 120);
  expect(panel().hidden).toBe(false);

  await switchMode("simulate");
  expect(panel().hidden).toBe(true);
  expect(container().querySelector(".workspace-panel")).not.toBeNull();       // hidden, not unmounted: the open step and its form stay
  stepsScroller().scrollTop = 0;       // what a browser does to an element that is not displayed

  await switchMode("design");
  expect(panel().hidden).toBe(false);
  expect(openStepTitle()).toBe("Criteria");
  expect(stepRow("Criteria").querySelector(".step-content")).not.toBeNull();
  expect(stepsScroller().scrollTop).toBe(120);
});

test("a scroll event that comes while the steps are hidden does not replace the scroll they had", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), project(NOTHING_RUN), {}, { mode: "design" });
  makeScrollable(stepsScroller());
  scrollTo(stepsScroller(), 80);
  await switchMode("simulate");
  scrollTo(stepsScroller(), 0);       // the browser reporting the reset
  await switchMode("design");
  expect(stepsScroller().scrollTop).toBe(80);
});

test("Simulate puts its own content over the 3D view, and Design takes it away", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), project(NOTHING_RUN));
  expect(container().querySelector(".simulate-view")).toBeNull();
  await switchMode("simulate");
  expect(container().querySelector(".workspace-view .simulate-view")).not.toBeNull();
  await switchMode("design");
  expect(container().querySelector(".simulate-view")).toBeNull();
});

test("in Simulate the empty view does not offer to add files, which the Site step in the hidden steps would take", async () => {
  const opened = project(NOTHING_RUN);
  await openWorkspace(new FakeService(NOTHING_RUN, null), { ...opened, inputs: { max_volume: [], test_surfaces: [], weather: [] }, ...NO_LOCATION });
  expect(container().querySelector(".viewer-empty-state")).not.toBeNull();
  await switchMode("simulate");
  expect(container().querySelector(".viewer-empty-state")).toBeNull();
  await switchMode("design");
  expect(container().querySelector(".viewer-empty-state")).not.toBeNull();
});

test("a new project's Simulate shows an empty panel with Add study and no Run", async () => {
  await openSimulate();
  expect(simulateService.requests).toContain("GET /studies");
  expect(studiesPanel()).not.toBeNull();
  expect(studyRows()).toEqual([]);
  expect(addStudyButton()).toBeDefined();
  expect(runButton()).toBeUndefined();
});

test("Add study offers sun and sky, and the two kinds of view study and the criteria each in a fold, one open at a time; Sun waits for its inputs", async () => {
  await openSimulate(undefined, (service) => { service.hasWeatherFile = false; });
  act(() => addStudyButton().click());
  expect(addStudyButton().getAttribute("aria-expanded")).toBe("true");
  const entries = [
    { label: "Sun", disabled: true },
    { label: "Sky", disabled: false },
    { label: "Views", disabled: false },
    { label: "Same as a criterion", disabled: false },
  ];
  expect(addStudyMenuItems()).toEqual(entries);
  openSameAsCriterion();
  expect(addStudyMenuItems()).toEqual([...entries, { label: "Winter sun on facades", disabled: false }]);
  openViews();
  expect(addStudyMenuItems()).toEqual([...entries.slice(0, 3), { label: "From test surfaces", disabled: false }, { label: "From the new building", disabled: false }, entries[3]]);
  openViews();
  expect(addStudyMenuItems()).toEqual(entries);
  const sun = container().querySelector<HTMLButtonElement>('.add-study-menu [role="menuitem"]')!;
  expect(document.getElementById(sun.getAttribute("aria-describedby")!)!.textContent).toBe("Set the location in Inputs");      // Sun hours reads only the sun's position
  await act(async () => sun.click());       // a disabled item adds nothing
  expect(simulateService.requests).not.toContain("POST /studies");
});

test("in Envelope the help of a criterion's performance names its measure as Simulate does, before Simulate was opened", async () => {
  const daylight: CriterionEntry = { ...FACADES, settings: { mode: "daylight" } };
  const service = new SimulateService([daylight], { [daylight.id]: CURRENT });
  await openChainWith(service, [daylight], { [daylight.id]: CURRENT }, () => {}, [], (opened) => {
    const performance: PerformanceSummary = {
      metric: "sky_component", unit: "%", empty: 33.97, before: 18.42, now: 24.05, performance: 0.708, performance_before: 0.542,
      volume: 0.694, volume_of_received: 0.694, points: 40, curve: null,
    };
    service.summaryCriteria = service.summaryCriteria.map((entry) => ({ ...entry, carving: { ...entry.carving!, performance } }));
    return opened;
  });
  openPanelSection("Carving rule");
  act(() => container().querySelector<HTMLButtonElement>('button[aria-label="About performance"]')!.click());
  expect(container().querySelector('[role="tooltip"]')!.textContent).toContain("Measure in Simulate: Overcast sky component.");
});

test("a metric that Envelope names otherwise gives the criterion's name under it in the study's settings", async () => {
  await openSimulate();
  await chooseAddStudy("Sky");
  expect(studyPopover()).not.toBeNull();       // a new study opens its settings
  act(() => studyPopover()!.querySelector<HTMLButtonElement>(".setting-info")!.click());
  expect(studyPopover()!.querySelector('[role="tooltip"]')!.textContent).toBe("Called Daylight in Envelope");
});

test("with a typed location and no weather file Sun starts from Sun hours, and the study offers the others only with the file", async () => {
  await openSimulate(undefined, (service) => { service.hasWeatherFile = false; service.hasTypedLocation = true; });
  act(() => addStudyButton().click());
  expect(addStudyMenuItems().filter((item) => item.disabled)).toEqual([]);
  act(() => addStudyButton().click());
  await chooseAddStudy("Sun");
  const options = [...studyPopover()!.querySelector("select")!.options].map((option) => [option.textContent!.replaceAll("\u00a0", " "), option.disabled]);
  expect(options).toEqual([["Sun hours (h)", false], ["Solar energy, needs a weather file (Inputs)", true], ["Useful solar gains, needs a weather file (Inputs)", true]]);
});

test("with a typed location and no weather file the Sun panel reads the sun", async () => {
  await openSunPanel((service) => { service.hasWeatherFile = false; service.hasTypedLocation = true; });
  expect(sunPanel().textContent).not.toContain("Set the location or add a weather file");
  expect(simulateService.requests).toContain("GET /sun-positions?from=12-21&to=12-21&start=0&end=1440&step=5&time_basis=standard");
});

test("Same as a criterion, Winter sun on facades, adds a study with the criterion's files and selects it", async () => {
  await openSimulate();
  await chooseAddStudy("Winter sun on facades", "Same as a criterion");
  expect(simulateService.requests).toContain("POST /studies");
  expect(studyNames()).toEqual(["Sun hours, 21 Dec"]);
  expect(selectedStudyName()).toBe("Sun hours, 21 Dec");
  expect(studyLine("Sun hours, 21 Dec")).toBe("Not run yet");
  // Its settings open beside it, with the criterion's files.
  expect(studyPopover()).not.toBeNull();
  expect(fileSwitches()).toEqual([{ label: "facades.obj", checked: true, disabled: false }]);
});

test("Run posts /simulate, shows progress, and refreshes the studies when it finishes", async () => {
  await openSimulate(undefined, (service) => { service.studies = [study("1", "sun_hours", ["facades.obj"])]; });
  const studiesReads = simulateService.count("GET /studies");
  await act(async () => runButton().click());
  await settle();
  expect(simulateService.requests).toContain("POST /simulate");
  expect(FakeWebSocket.opened).toHaveLength(1);
  const simulation = FakeWebSocket.opened[0];
  simulation.send({ type: "stage_progress", stage: "simulate", criterion: null, study: "1", done: 2, total: 5 });
  expect(studiesPanel().querySelector(".run-progress")!.textContent).toContain("Sun hours, 21 Dec2 of 5 batches");
  simulateService.studies = [study("1", "sun_hours", ["facades.obj"], "current")];
  simulateService.valuesOf = { 1: studyValuesOf({ open: [4, 4, 4], max_volume: [1, 2, 3] }) };
  simulation.send({ type: "run_finished", stages: ["simulate"], files: [] });
  await settle();
  expect(simulateService.count("GET /studies")).toBe(studiesReads + 1);
  expect(studyLine("Sun hours, 21 Dec")).toBe("On facades.obj");
  expect(studyLayerSummary()).toBe("3 points");      // the result is on the view without pressing the study
  expect(simulateService.runsStarted).toEqual([]);       // no pipeline run
});

test("after a run the values are read with the points key held, so only the values come; patches of other points are read in full", async () => {
  await openSimulate(undefined, (service) => {
    service.studies = [study("1", "sun_hours", ["facades.obj"], "out_of_date")];        // a current study would not run again
    service.valuesOf = { 1: studyValuesOf({ open: [4, 4, 4], max_volume: [1, 2, 3] }, "h", 0, undefined, 1, "k1") };
  });
  await settle();
  expect(simulateService.valuesKeysSent).toEqual([null]);                     // nothing held yet
  expect(studyLayerSummary()).toBe("3 points");
  const runAgain = async () => {
    await act(async () => runButton().click());
    await settle();
    FakeWebSocket.opened[FakeWebSocket.opened.length - 1].send({ type: "run_finished", stages: ["simulate"], files: [] });
    await settle();
  };
  // Same points: the reply has the values only, and the view keeps the patches it holds
  simulateService.leanValuesOf = { 1: studyValuesOf({ open: [4, 4, 4], max_volume: [3, 2, 1] }, "h", 0, undefined, 1, "k1", false) };
  await runAgain();
  expect(simulateService.valuesKeysSent).toEqual([null, "k1"]);
  expect(studyLayerSummary()).toBe("3 points");
  // New points: a lean reply for other points is not used; the values are read again in full
  simulateService.leanValuesOf = { 1: studyValuesOf({ open: [5, 5], max_volume: [1, 1] }, "h", 0, undefined, 1, "k2", false) };
  simulateService.valuesOf = { 1: studyValuesOf({ open: [5, 5], max_volume: [1, 1] }, "h", 0, undefined, 1, "k2") };
  await runAgain();
  expect(simulateService.valuesKeysSent).toEqual([null, "k1", "k1", null]);
  expect(studyLayerSummary()).toBe("2 points");
});

test("Run is unavailable during a Design run, and Design's Run analysis during a simulation", async () => {
  await openSimulate(undefined, (service) => {
    service.studies = [study("1", "sun_hours", ["facades.obj"])];
    service.criterionStages = { 1: { preprocessing: "out_of_date", thresholding: "out_of_date" } };
  }, { preprocessing: "out_of_date", thresholding: "out_of_date" });
  await switchMode("design");
  await pressRunAnalysis();
  expect(FakeWebSocket.opened).toHaveLength(1);
  await switchMode("simulate");
  await settle();
  expect(runButton().disabled).toBe(true);
  expect(reasonOf(runButton())).toBe("A carving run is in progress");

  FakeWebSocket.opened[0].send({ type: "run_finished", stages: ["preprocessing", "thresholding"], files: [] });
  await settle();
  expect(runButton().disabled).toBe(false);
  await act(async () => runButton().click());
  await settle();
  expect(FakeWebSocket.opened).toHaveLength(2);
  await switchMode("design");
  const runAnalysis = buttonIn(pinnedBar(), "Run analysis");
  expect(runAnalysis.disabled).toBe(true);
  expect(reasonOf(runAnalysis)).toBe("A simulation is in progress");
});

test("changing the period in the popover saves the study and renames it", async () => {
  await openSimulate(undefined, (service) => { service.studies = [study("1", "sun_hours", ["facades.obj"], "current")]; });
  await openStudySettings("Sun hours, 21 Dec");
  const popover = studyPopover()!;
  expect(popover.getAttribute("role")).toBe("dialog");
  expect(popover.querySelector<HTMLInputElement>(".study-name")!.value).toBe("Sun hours, 21 Dec");
  await act(async () => buttonIn(popover, "21 June").click());
  await settle();
  expect(simulateService.studyPatches).toEqual([{ id: "1", body: { values: { start_month: 6, end_month: 6 } } }]);
  expect(studyNames()).toEqual(["Sun hours, 21 Jun"]);
  expect(studyPopover()!.querySelector<HTMLInputElement>(".study-name")!.value).toBe("Sun hours, 21 Jun");
  expect(studyLine("Sun hours, 21 Jun")).toBe("Out of date");
});

test("a study's settings take the focus, use a stored file, and Escape gives the focus back to its settings button", async () => {
  await openSimulate(undefined, (service) => { service.studies = [study("1", "sky_view", [], "refused", "Add study surfaces")]; });
  await openStudySettings("Sky view factor");
  const settingsButton = studyRow("Sky view factor").querySelector<HTMLButtonElement>(".study-row-settings")!;
  expect(settingsButton.getAttribute("aria-expanded")).toBe("true");
  expect(settingsButton.getAttribute("aria-controls")).toBe(studyPopover()!.id);
  expect(document.activeElement).toBe(studyPopover()!.querySelector('input[type="text"]'));
  expect(selectedStudyName()).toBe("Sky view factor");
  await act(async () => surfaceSwitch("facades.obj").click());
  await settle();
  expect(simulateService.requests).toContain("PUT /studies/1/test-surfaces/facades.obj");
  expect(fileSwitches()[0].checked).toBe(true);
  expect(studyLine("Sky view factor")).toBe("Not run yet");

  press(studyPopover()!, "Escape");
  expect(studyPopover()).toBeNull();
  expect(document.activeElement).toBe(settingsButton);
  expect(settingsButton.getAttribute("aria-expanded")).toBe("false");
});

/** Switch rows as label, checked and disabled. */
const switchesIn = (selector: string) => [...studyPopover()!.querySelectorAll<HTMLLabelElement>(`${selector} label`)]
  .map((label) => ({ label: label.textContent, checked: label.querySelector("input")!.checked, disabled: label.querySelector("input")!.disabled }));
const switchIn = (selector: string, label: string) => [...studyPopover()!.querySelectorAll<HTMLLabelElement>(`${selector} label`)]
  .find((each) => each.textContent === label)!.querySelector("input")!;
/** The one list of switches of what a study measures, in its three parts: the test surface files, the project's surfaces, the geometry built on the site. */
const SOURCES = ["Context", "Terrain", "Ground"];
const surfaceSwitches = () => switchesIn(".study-switches");
const surfacesFromBoxes = () => surfaceSwitches().filter(({ label }) => SOURCES.includes(label!));
const fileSwitches = () => surfaceSwitches().filter(({ label }) => label!.endsWith(".obj"));
const geometrySwitch = () => surfaceSwitches().at(-1)!;
const surfaceSwitch = (label: string) => switchIn(".study-switches", label);
/** The Account for select and its options as shown. */
const accountForSelect = () => studyPopover()!.querySelector<HTMLSelectElement>("select.study-account-for")!;
const chooseAccountFor = async (value: string) => {
  await act(async () => {
    accountForSelect().value = value;
    accountForSelect().dispatchEvent(new Event("change", { bubbles: true }));
  });
  await settle();
};

test("the study surfaces offer the surroundings, greyed without their files, and the ground without a terrain", async () => {
  await openSimulate(undefined, (service) => { service.studies = [study("1", "sky_view", ["facades.obj"], "current")]; });
  await openStudySettings("Sky view factor");
  expect(studyPopover()!.querySelector(".study-files-title")!.textContent).toBe("Study surfaces");
  expect(studyPopover()!.querySelector('[role="group"]')!.getAttribute("aria-labelledby"))
    .toBe(studyPopover()!.querySelector(".study-files-title")!.id);
  expect(surfacesFromBoxes()).toEqual([
    { label: "Context", checked: false, disabled: true }, { label: "Ground", checked: false, disabled: false },
  ]);
  await act(async () => surfaceSwitch("Ground").click());
  await settle();
  expect(simulateService.studyPatches).toEqual([{ id: "1", body: { values: { surfaces_from: ["ground"] } } }]);
  expect(surfacesFromBoxes()[1]).toEqual({ label: "Ground", checked: true, disabled: false });
  expect(studyLine("Sky view factor")).toBe("Out of date");
});

test("a study accounts for one geometry, waits for one Envelope has not built, and simulates its faces with a switch", async () => {
  await openSimulate(undefined, (service) => {
    service.summary = BUILT_ENVELOPE;
    service.studies = [study("1", "sky_view", ["facades.obj"], "current")];
  }, { exporting: "current" });
  await openStudySettings("Sky view factor");
  expect([...accountForSelect().options].map((option) => [option.textContent, option.disabled]))
    .toEqual([["Empty site", false], ["Maximum volume", false], ["Envelope", false], ["Massing (build the massing in Develop)", true]]);
  expect(accountForSelect().value).toBe("max_volume");                               // until another is chosen
  expect(geometrySwitch()).toEqual({ label: "Maximum volume", checked: false, disabled: false });
  await chooseAccountFor("envelope");
  expect(simulateService.studyPatches).toEqual([{ id: "1", body: { values: { geometry: "envelope" } } }]);
  expect(geometrySwitch().label).toBe("Envelope");
  await act(async () => surfaceSwitch("Envelope").click());
  await settle();
  expect(simulateService.studyPatches.at(-1)).toEqual({ id: "1", body: { values: { sample_geometry: true } } });
  await chooseAccountFor("none");
  expect(geometrySwitch()).toEqual({ label: "Nothing is built on the site", checked: false, disabled: true });
});

test("the base volume is a geometry to account for only while the project has a base height", async () => {
  await openSimulate(undefined, (service) => {
    service.heights = { max: { for_all_sites: false, value: null }, base: { for_all_sites: true, value: 8 } };
    service.studies = [study("1", "sky_view", ["facades.obj"], "current")];
  });
  await openStudySettings("Sky view factor");
  expect([...accountForSelect().options].map((option) => option.textContent)).toContain("Base volume");
  await chooseAccountFor("base_volume");
  expect(simulateService.studyPatches.at(-1)).toEqual({ id: "1", body: { values: { geometry: "base_volume" } } });
});

test("without a base height the base volume is not offered", async () => {
  await openSimulate(undefined, (service) => { service.studies = [study("1", "sky_view", ["facades.obj"], "current")]; });
  await openStudySettings("Sky view factor");
  expect([...accountForSelect().options].map((option) => option.textContent)).not.toContain("Base volume");
});

/** Types *text* into a field and presses Enter, as a height is typed. */
const typeIn = async (field: HTMLInputElement, text: string) => {
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(field, text);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
  act(() => { field.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); });
  await settle();
};

test("a study on the base volume of a project without a base height shows its choice waiting, with the reason", async () => {
  await openSimulate(undefined, (service) => {
    service.studies = [study("1", "sky_view", ["facades.obj"], "refused", "Set a base height in Project settings", { geometry: "base_volume" })];
  });
  await openStudySettings("Sky view factor");
  const select = accountForSelect();
  expect(select.value).toBe("base_volume");
  expect(select.options[select.selectedIndex].textContent).toBe("Base volume (set a base height in Project settings)");
});

test("a change of the heights in Settings reads the studies again, so a study on the base volume says it waits", async () => {
  await openSimulate(undefined, (service) => {
    service.heights = { max: { for_all_sites: false, value: null }, base: { for_all_sites: true, value: 8 } };
    service.studies = [study("1", "sky_view", ["facades.obj"], "current", null, { geometry: "base_volume" })];
  });
  const readsBefore = simulateService.count("GET /studies");
  simulateService.studies = [study("1", "sky_view", ["facades.obj"], "refused", "Set a base height in Project settings", { geometry: "base_volume" })];
  openProjectSettings();
  await settle();
  await typeIn(projectSettings()!.querySelector<HTMLInputElement>('[data-setting="base_height"] input')!, "0");
  closeProjectSettings();
  await settle();
  expect(simulateService.count("GET /studies")).toBeGreaterThan(readsBefore);
  expect(studyRow("Sky view factor").textContent).toContain("Set a base height in Project settings");
});

test("a study's metric list names Inputs for what a metric lacks, without a weather file", async () => {
  await openSimulate(undefined, (service) => { service.hasWeatherFile = false; service.studies = [study("1", "solar_energy", ["facades.obj"], "current")]; });
  await openStudySettings("Solar energy, 21 Dec");
  const options = [...studyPopover()!.querySelectorAll<HTMLOptionElement>("select:not(.study-account-for) option")].filter((option) => option.disabled);
  expect(options.map((option) => option.textContent)).toEqual([
    "Sun hours, needs the location (Inputs)", "Solar energy, needs a weather file (Inputs)", "Useful solar gains, needs a weather file (Inputs)",
  ]);
});

test("a location typed in Inputs reads the studies again, so Sun hours no longer waits for it in Simulate", async () => {
  await openSimulate(undefined, (service) => { service.hasWeatherFile = false; });
  const readsBefore = simulateService.count("GET /studies");
  simulateService.hasTypedLocation = true;          // the studies route's answer once the location is saved
  openLocation();
  await settle();
  await typeIn(locationSection().querySelector<HTMLInputElement>('[data-setting="latitude"] input')!, "40.52");
  await typeIn(locationSection().querySelector<HTMLInputElement>('[data-setting="longitude"] input')!, "22.97");
  await waitForTheSave();
  await settle();
  expect(simulateService.count("GET /studies")).toBeGreaterThan(readsBefore);
  await switchMode("simulate");
  act(() => addStudyButton().click());
  expect(addStudyMenuItems().find((item) => item.label === "Sun")!.disabled).toBe(false);
  expect(container().querySelector(".add-study-menu")!.textContent).not.toContain("Set the location");
});

test("a study's spacing follows the carving until typed, and Follow the carving takes it back", async () => {
  await openSimulate(undefined, (service) => { service.studies = [study("1", "sky_view", ["facades.obj"], "current")]; });
  await openStudySettings("Sky view factor");
  const spacing = () => studyPopover()!.querySelector<HTMLInputElement>(".study-spacing input")!;
  expect(spacing().value).toBe("");
  expect(spacing().placeholder).toBe("0.5");               // half the voxel size of 1 m
  expect(studyPopover()!.querySelector(".study-spacing-note")!.textContent).toBe("Same as in Envelope");
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(spacing(), "2");
    spacing().dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { spacing().dispatchEvent(new FocusEvent("focusout", { bubbles: true })); });
  await settle();
  expect(simulateService.studyPatches.at(-1)).toEqual({ id: "1", body: { values: { sample_spacing: 2 } } });
  await act(async () => studyPopover()!.querySelector<HTMLButtonElement>(".study-spacing-reset")!.click());
  await settle();
  expect(simulateService.studyPatches.at(-1)).toEqual({ id: "1", body: { values: { sample_spacing: null } } });
});

test("a sun hours study has a Quick count switch, and a quick result says on how many days the sun was counted", async () => {
  await openSimulate(undefined, (service) => {
    service.studies = [study("1", "sun_hours", ["facades.obj"], "current"), study("2", "sky_view", ["facades.obj"], "current")];
    service.valuesOf = { 1: studyValuesOf({ open: [4, 4], max_volume: [1, 2] }, "h", 0, undefined, 22) };
  });
  await selectStudy("Sun hours, 21 Dec");
  expect(container().querySelector(".result-card-note")!.textContent).toBe("Quick calculation from every 22nd day");
  await openStudySettings("Sun hours, 21 Dec");
  const quick = studyPopover()!.querySelector<HTMLInputElement>(".study-quick input")!;
  expect(quick.checked).toBe(false);
  await act(async () => quick.click());
  await settle();
  expect(simulateService.studyPatches.at(-1)).toEqual({ id: "1", body: { values: { quick: true } } });
  press(studyPopover()!, "Escape");
  await openStudySettings("Sky view factor");
  expect(studyPopover()!.querySelector(".study-quick")).toBeNull();          // sun hours only
});

test("Duplicate study adds a copy, selects it and opens its settings", async () => {
  await openSimulate(undefined, (service) => { service.studies = [study("1", "sky_view", ["facades.obj"], "current")]; });
  await openStudySettings("Sky view factor");
  await act(async () => studyPopover()!.querySelector<HTMLButtonElement>(".study-duplicate")!.click());
  await settle();
  expect(simulateService.requests).toContain("POST /studies/1/duplicate");
  expect(studyPopover()!.querySelector<HTMLInputElement>(".study-name")!.value).toBe("Sky view factor copy");
});

test("with surroundings and a terrain, the study can sample the context and the ground, which says it follows the terrain", async () => {
  await openSimulate(undefined, (service) => {
    service.surroundingsFiles = [{ name: "city.obj", triangle_count: 12 }];
    service.terrainFiles = [{ name: "hill.obj", triangle_count: 8 }];
    service.studies = [study("1", "sky_view", ["facades.obj"], "current", null, { surfaces_from: ["ground"] })];
  });
  expect(studyLine("Sky view factor")).toBe("On facades.obj and the ground");
  await openStudySettings("Sky view factor");
  expect(surfacesFromBoxes()).toEqual([
    { label: "Context", checked: false, disabled: false }, { label: "Ground", checked: true, disabled: false },
  ]);
  expect(surfaceSwitch("Ground").closest("label")!.title).toBe("The terrain around the site, within the circle of the compass");
  await act(async () => surfaceSwitch("Context").click());
  await settle();
  expect(simulateService.studyPatches).toEqual([{ id: "1", body: { values: { surfaces_from: ["context", "ground"] } } }]);
  await act(async () => surfaceSwitch("Ground").click());
  await settle();
  expect(simulateService.studyPatches.at(-1)).toEqual({ id: "1", body: { values: { surfaces_from: ["context"] } } });
  // The sources are not fields of More settings, which holds the spacing alone for this metric.
  expect([...studyPopover()!.querySelectorAll(".study-more-settings .study-field")].map((field) => field.className)).toEqual(["study-field study-spacing"]);
});

test("the study's files are switches over the project's test surface files: on uses a file, off takes it out", async () => {
  await openSimulate(undefined, (service) => { service.studies = [study("1", "sky_view", [], "refused", "Add study surfaces")]; });
  await openStudySettings("Sky view factor");
  expect(fileSwitches()).toEqual([{ label: "facades.obj", checked: false, disabled: false }]);
  expect(studyPopover()!.querySelector('input[type="file"]')).toBeNull();              // no upload in a study
  await act(async () => surfaceSwitch("facades.obj").click());
  await settle();
  expect(simulateService.requests).toContain("PUT /studies/1/test-surfaces/facades.obj");
  expect(fileSwitches()).toEqual([{ label: "facades.obj", checked: true, disabled: false }]);
  await act(async () => surfaceSwitch("facades.obj").click());
  await settle();
  expect(simulateService.requests).toContain("DELETE /studies/1/test-surfaces/facades.obj");
  expect(fileSwitches()[0].checked).toBe(false);
});

// Results on the view: the selected study's values with its geometry standing, the target legend and the result card.

const scene = () => FakeViewerScene.latest!;
const studyLayerSummary = () => scene().layers.get("study_values")?.userData.summary ?? null;
const targetMark = () => container().querySelector<HTMLElement>('.target-legend [role="slider"][data-end="low"]')!;
/** *hex* as the browser writes it in a style. */
const cssColour = (hex: string) => { const probe = document.createElement("span"); probe.style.color = hex; return probe.style.color; };
const targetBar = () => container().querySelector<HTMLElement>(".target-legend-bar")!;
/** Colours by the value in the study's unit (the default), where the target is moved; or by the share of the value on an empty site. */
const colourByValue = () => act(() => container().querySelector<HTMLButtonElement>(".target-legend-colour-by button:first-child")!.click());
const colourByShare = () => act(() => container().querySelector<HTMLButtonElement>(".target-legend-colour-by button:last-child")!.click());
/** The rows of the result card's tables, the figures of each in one line. */
const cardLines = () => [...container().querySelectorAll(".result-card tbody tr")].map((row) => [...row.children].map((cell) => cell.textContent!.replace(/\s/g, " ")).join(" | "));
const stamp = () => container().querySelector(".viewer-out-of-date");
/** A sun hours study's settings: the default period, then what a test adds (its geometry, its faces). */
const SUN_HOURS_SETTINGS = { start_month: 12, start_day: 21, start_hour: 10, end_month: 12, end_day: 21, end_hour: 14, time_basis: "standard" };
const BUILT_ENVELOPE = { carving: CARVING, envelope: { ...ENVELOPE, mesh_file: "export.obj" }, massing: null };

async function selectStudy(name: string) {
  act(() => studyRow(name).querySelector<HTMLButtonElement>(".study-row-select")!.click());
  await settle();
}

const waitForTargetSave = async () => {
  await act(async () => { await vi.advanceTimersByTimeAsync(TARGET_SAVE_DELAY_MILLISECONDS + 50); });
  await settle();
};

function pointerOnTargetBar(type: "pointerdown" | "pointermove" | "pointerup", clientX: number) {
  act(() => { targetBar().dispatchEvent(new PointerEvent(type, { bubbles: true, clientX, pointerId: 1, button: 0 })); });
}

test("the sky dome is the selected study's: another study draws its own, one without a dome draws none", async () => {
  const dome = (count: number) => ({ directions: Array.from({ length: count }, () => [0, 0, 1]), solid_angles: Array(count).fill(0.1),
                                    weights: Array.from({ length: count }, (_, index) => index + 1) });
  await openSimulate(undefined, (service) => {
    service.studies = [study("1", "sky_view", ["facades.obj"], "current"), study("2", "sky_component", ["facades.obj"], "current"),
                       study("3", "sun_hours", ["facades.obj"], "current")];
    service.valuesOf = { 1: studyValuesOf({ open: [90, 90], max_volume: [40, 60] }, "%"), 2: studyValuesOf({ open: [90, 90], max_volume: [40, 60] }, "%"),
                         3: studyValuesOf({ open: [4, 4], max_volume: [1, 2] }) };
    service.skyDomeOf = { 1: dome(3), 2: dome(5) };
  });
  const skyDomeSummary = () => scene().layers.get("sky_dome")?.userData.summary ?? null;
  expect(skyDomeSummary()).toBe("3 patches");
  await selectStudy("Overcast sky component");
  expect(simulateService.requests).toContain("GET /studies/2/sky-patches");
  expect(skyDomeSummary()).toBe("5 patches");
  await selectStudy("Sun hours, 21 Dec");
  expect(skyDomeSummary()).toBeNull();               // sun hours have no patches; Design's dome is not drawn instead
});

test("selecting another study draws its values; only one study is drawn", async () => {
  await openSimulate(undefined, (service) => {
    service.studies = [study("1", "sun_hours", ["facades.obj"], "current"), study("2", "sky_view", ["facades.obj"], "current")];
    service.valuesOf = { 1: studyValuesOf({ open: [4, 4, 4], max_volume: [1, 2, 3] }), 2: studyValuesOf({ open: [90, 90], max_volume: [40, 60] }, "%") };
  });
  expect(studyLayerSummary()).toBe("3 points");    // the first study with a result is on the view at once
  await selectStudy("Sky view factor");
  await selectStudy("Sun hours, 21 Dec");
  expect(simulateService.requests).toContain("GET /studies/1/values");
  expect(studyLayerSummary()).toBe("3 points");
  expect(scene().visibleLayers.has("study_values")).toBe(true);
  expect(cardLines()).toEqual(["Empty site | 4 | ", "Maximum volume | 2 | 50.0 %"]);
  await selectStudy("Sky view factor");
  expect(simulateService.requests).toContain("GET /studies/2/values");
  expect(studyLayerSummary()).toBe("2 points");      // the one layer now holds the second study's values
  expect(container().querySelector(".target-legend-title")!.textContent).toBe("Sky view factor (%)");    // by value at first
  colourByShare();
  expect(container().querySelector(".target-legend-title")!.textContent).toBe("Sky view factor, share of the value on an empty site");
  colourByValue();
  expect(stamp()).toBeNull();
  // A study that has not run has nothing to draw.
  await chooseAddStudy("Sky");
  expect(simulateService.requests).not.toContain("GET /studies/3/values");
  expect(studyLayerSummary()).toBeNull();
  expect(container().querySelector(".result-card")).toBeNull();
  expect(container().querySelector(".target-legend")).toBeNull();
});

test("an out of date study's values stay drawn, dimmed, with the stamp, which offers no run (studies are not run from it)", async () => {
  await openSimulate(undefined, (service) => {
    service.studies = [study("1", "sun_hours", ["facades.obj"], "out_of_date"), study("2", "sky_view", ["facades.obj"], "current")];
    service.valuesOf = { 1: studyValuesOf({ open: [4, 4], max_volume: [1, 2] }), 2: studyValuesOf({ open: [90], max_volume: [40] }, "%") };
  });
  await selectStudy("Sun hours, 21 Dec");
  expect(studyLayerSummary()).toBe("2 points");
  expect(scene().dimmed.has("study_values")).toBe(true);
  expect(stamp()!.textContent).toContain("Out of date");
  expect(stamp()!.querySelector("button")).toBeNull();
  await selectStudy("Sky view factor");
  expect(scene().dimmed.has("study_values")).toBe(false);
  expect(stamp()).toBeNull();
});

test("a study on the envelope draws it see-through with its values, the criteria's test surfaces off; Design takes it away again", async () => {
  await openSimulate(undefined, (service) => {
    service.summary = BUILT_ENVELOPE;
    service.studies = [study("1", "sun_hours", ["facades.obj"], "current", null, { ...SUN_HOURS_SETTINGS, geometry: "envelope" })];
    service.valuesOf = { 1: studyValuesOf({ open: [4, 4], envelope: [3, 4], max_volume: [2, 2] }) };
  }, { exporting: "out_of_date" });
  await selectStudy("Sun hours, 21 Dec");
  expect(container().querySelector(".geometry-switch")).toBeNull();        // the study names its geometry: no switch
  expect([...scene().visibleLayers].sort()).toEqual(["envelope", "study_values"]);
  expect(scene().dimmed.size).toBe(0);         // the envelope out of date in Design is not dimmed here
  expect(scene().envelopeSeeThrough).toBe(true);
  expect(cardLines()).toEqual(["Empty site | 4 | ", "Maximum volume | 2 | 50.0 %", "Envelope | 3.5 | 12.5 %"]);
  expect(stamp()).toBeNull();

  // Back in Design the steps' layers and the envelope's own look come back, without the study.
  await switchMode("design");
  expect(scene().envelopeSeeThrough).toBe(false);
  expect(studyLayerSummary()).toBeNull();
  // Simulate again: the same study, its values read again (they are let go in Design).
  const reads = simulateService.count("GET /studies/1/values");
  await switchMode("simulate");
  await settle();
  expect(simulateService.count("GET /studies/1/values")).toBe(reads + 1);
  expect(studyLayerSummary()).toBe("2 points");
});

test("a study on nothing draws its no-build values with the maximum volume as a ghost", async () => {
  await openSimulate(undefined, (service) => {
    service.studies = [study("1", "sun_hours", ["facades.obj"], "current", null, { ...SUN_HOURS_SETTINGS, geometry: "none" })];
    service.valuesOf = { 1: studyValuesOf({ open: [4, 2] }) };
  });
  await selectStudy("Sun hours, 21 Dec");
  expect(studyLayerSummary()).toBe("2 points");
  expect([...scene().visibleLayers].sort()).toEqual(["max_volume", "study_values"]);
  const maxVolume = scene().layers.get("max_volume")!.children[0] as THREE.Mesh;
  expect((maxVolume.material as THREE.Material).opacity).toBeLessThan(1);
  expect(cardLines()).toEqual(["Empty site | 3"]);
});

test("a result of another geometry than the study accounts for now is not drawn until it runs again", async () => {
  await openSimulate(undefined, (service) => {
    service.studies = [study("1", "sun_hours", ["facades.obj"], "out_of_date", null, { ...SUN_HOURS_SETTINGS, geometry: "none" })];
    // Run on the maximum volume, its faces sampled: the open column is there, but it is not this study's result now.
    service.valuesOf = { 1: studyValuesOf({ open: [4, 4, 6], max_volume: [2, 4, 3] }, "h", 1, "max_volume") };
  });
  await selectStudy("Sun hours, 21 Dec");
  expect(studyLayerSummary()).toBeNull();
  expect(container().querySelector(".result-card")).toBeNull();
  expect(stamp()!.textContent).toContain("Out of date");
});

test("the button on the result card greys the points that do not lose over 20 %, whatever the legend colours by, and back", async () => {
  await openSimulate(undefined, (service) => {
    service.studies = [study("1", "sky_view", ["facades.obj"], "current")];
    service.valuesOf = { 1: studyValuesOf({ open: [90, 90], max_volume: [40, 90] }, "%") };
  });
  await selectStudy("Sky view factor");
  const where = () => container().querySelector<HTMLButtonElement>(".loss-spread-where")!;
  const title = () => container().querySelector(".target-legend-title")!.textContent;
  const colourOf = (point: number) => {
    const colours = (scene().layers.get("study_values") as THREE.Mesh).geometry.getAttribute("color");
    return new THREE.Color(colours.getX(point * 4), colours.getY(point * 4), colours.getZ(point * 4)).getHexString();
  };
  const [losing, unaffected] = [colourOf(0), colourOf(1)];
  act(() => where().click());
  expect(where().getAttribute("aria-pressed")).toBe("true");
  expect([colourOf(0), colourOf(1)]).toEqual([losing, "8c8c8c"]);
  expect(title()).toBe("Sky view factor (%)");         // the colours still mean what the legend says
  act(() => where().click());
  expect([colourOf(0), colourOf(1)]).toEqual([losing, unaffected]);
});

test("a study that samples its geometry's faces has a block for them on the result card, by facing", async () => {
  await openSimulate(undefined, (service) => {
    service.studies = [study("1", "sun_hours", ["facades.obj"], "current", null, { ...SUN_HOURS_SETTINGS, sample_geometry: true })];
    // Two points on the study's files, then two on the maximum volume's faces (the test patches face up: roofs).
    service.valuesOf = { 1: studyValuesOf({ open: [4, 4, 6, 6], max_volume: [2, 4, 3, 6] }, "h", 2) };
  });
  await selectStudy("Sun hours, 21 Dec");
  expect(studyLayerSummary()).toBe("4 points");
  expect([...container().querySelectorAll(".result-card h3")].map((heading) => heading.textContent)).toEqual(["Study surfaces", "Maximum volume compared with the empty site", "The maximum volume"]);
  expect(cardLines()).toEqual(["Empty site | 4 | ", "Maximum volume | 3 | 25.0 %", "All faces | 4.5"]);
});

test("dragging the target mark or pressing arrow keys moves the target and saves it with the study", async () => {
  await openSimulate(undefined, (service) => {
    service.studies = [study("1", "sun_hours", ["facades.obj"], "current")];
    service.valuesOf = { 1: studyValuesOf({ open: [8, 8, 8, 8], max_volume: [0, 2, 6, 8] }) };
  });
  await selectStudy("Sun hours, 21 Dec");
  colourByValue();
  const layer = scene().layers.get("study_values")!;
  const colours = (layer as THREE.Mesh).geometry.getAttribute("color") as THREE.BufferAttribute;
  const coloursVersion = colours.version, redraws = scene().redraws;
  // jsdom lays nothing out: the bar is 200 px wide, 0 to 8 h, 25 px an hour. The press at 3 h is nearer the low end (0) than the
  // high end (7.94, the 99th percentile), so it moves the low end.
  targetBar().getBoundingClientRect = () => ({ left: 0, width: 200, top: 0, height: 12, right: 200, bottom: 12, x: 0, y: 0, toJSON: () => ({}) });
  pointerOnTargetBar("pointerdown", 75);
  pointerOnTargetBar("pointermove", 120);
  pointerOnTargetBar("pointermove", 125);
  expect(simulateService.studyPatches).toEqual([]);         // nothing saved while dragging
  pointerOnTargetBar("pointerup", 125);
  await settle();
  // Shown at once: the mark, the card, and the same layer recoloured in place (points below the target muted).
  expect(targetMark().getAttribute("aria-valuenow")).toBe("5");
  expect(cardLines()).toEqual(["Empty site | 8 |  | 100 %", "Maximum volume | 4 | 50.0 % | 50 %"]);
  expect(scene().layers.get("study_values")).toBe(layer);
  expect(colours.version).toBeGreaterThan(coloursVersion);
  expect(scene().redraws).toBeGreaterThan(redraws);
  await waitForTargetSave();
  expect(simulateService.studyPatches).toEqual([{ id: "1", body: { target: 5 } }]);
  expect(studyLine("Sun hours, 21 Dec")).toBe("On facades.obj");             // the target leaves the result current

  // Several key presses, as a held arrow key gives: the mark moves at each, and the target is saved once, at the value it ended on.
  act(() => targetMark().focus());
  for (let keyPress = 0; keyPress < 3; keyPress++) {
    press(targetMark(), "ArrowRight");
    await act(async () => { await vi.advanceTimersByTimeAsync(50); });
  }
  expect(targetMark().getAttribute("aria-valuenow")).toBe("5.24");
  expect(simulateService.studyPatches).toHaveLength(1);
  await waitForTargetSave();
  expect(simulateService.studyPatches).toEqual([{ id: "1", body: { target: 5 } }, { id: "1", body: { target: 5.24 } }]);
  expect(scene().layers.get("study_values")).toBe(layer);

  press(targetMark(), "Delete");
  await waitForTargetSave();
  expect(simulateService.studyPatches.at(-1)).toEqual({ id: "1", body: { target: null } });
  expect(simulateService.studyPatches).toHaveLength(3);
  expect(targetMark().getAttribute("aria-valuetext")).toBe("0 h");          // no target: the low end is back at 0
  expect(cardLines()).toEqual(["Empty site | 8 | ", "Maximum volume | 4 | 50.0 %"]);      // no column for a target
});

test("a saved high end at or below the target counts as none: the colours run from the target to the 99th percentile", async () => {
  await openSimulate(undefined, (service) => {
    service.studies = [{ ...study("1", "sun_hours", ["facades.obj"], "current"), entry: { ...study("1", "sun_hours", ["facades.obj"]).entry, target: 0, target_max: 0 } }];
    service.valuesOf = { 1: studyValuesOf({ open: [8, 8, 8, 8], max_volume: [0, 2, 6, 8] }) };
  });
  await selectStudy("Sun hours, 21 Dec");
  colourByValue();
  const highMark = container().querySelector<HTMLElement>('.target-legend [role="slider"][data-end="high"]')!;
  expect(highMark.getAttribute("aria-valuenow")).toBe("7.94");        // 6 + 0.97 x (8 - 6), interpolated as numpy does
  expect(highMark.style.left).toBe("99.25%");
});

test("by default the colours end at the 99th percentile, so a few high values do not leave the rest in the middle of the palette", async () => {
  // 199 points from 0 to 198 h and one of 1000 h (a roof turned to the sun, say): the colours end at 197.01 h, the bar runs to 1000 h.
  const values = [...Array.from({ length: 199 }, (_, point) => point), 1000];
  await openSimulate(undefined, (service) => {
    service.studies = [study("1", "sun_hours", ["facades.obj"], "current")];
    service.valuesOf = { 1: studyValuesOf({ open: values.map(() => 1000), max_volume: values }) };
  });
  await selectStudy("Sun hours, 21 Dec");
  const highMark = container().querySelector<HTMLElement>('.target-legend [role="slider"][data-end="high"]')!;
  expect(highMark.getAttribute("aria-valuenow")).toBe("197.01");
  expect(container().querySelector(".target-legend-ends")!.textContent).toContain("1 000");
});

test("by share the two ends are percentages kept for the study while the app is open, not saved; the value button names the unit", async () => {
  await openSimulate(undefined, (service) => {
    service.studies = [study("1", "sun_hours", ["facades.obj"], "current")];
    service.valuesOf = { 1: studyValuesOf({ open: [4, 4], max_volume: [1, 4] }) };
  });
  const legend = () => container().querySelector(".target-legend")!;
  expect([...legend().querySelectorAll(".target-legend-colour-by button")].map((button) => button.textContent)).toEqual(["Value (h)", "Compared with empty site (%)"]);
  colourByShare();
  expect(targetMark().getAttribute("aria-valuetext")).toBe("0\u00a0%");
  const layer = scene().layers.get("study_values")!;
  const colours = (layer as THREE.Mesh).geometry.getAttribute("color") as THREE.BufferAttribute;
  const version = colours.version;
  act(() => targetMark().focus());
  press(targetMark(), "PageUp");
  expect(targetMark().getAttribute("aria-valuetext")).toBe("10\u00a0%");
  expect(colours.version).toBeGreaterThan(version);                  // the same layer recoloured
  await waitForTargetSave();
  expect(simulateService.studyPatches).toEqual([]);                  // by share nothing is saved
  colourByValue();
  expect(targetMark().getAttribute("aria-valuetext")).toBe("0\u00a0h");   // by value the ends are the study's own
  colourByShare();
  expect(targetMark().getAttribute("aria-valuetext")).toBe("10\u00a0%");  // the share range is kept
});

test("the stamp shows while the selected study is out of date, even before its values are drawn", async () => {
  await openSimulate(undefined, (service) => { service.studies = [study("1", "sun_hours", ["facades.obj"], "out_of_date")]; });     // no values
  await selectStudy("Sun hours, 21 Dec");
  expect(studyLayerSummary()).toBeNull();
  expect(stamp()!.textContent).toContain("Out of date");
});

test("the palettes are pinned: magma by value, viridis by share; none is offered", async () => {
  await openSimulate(undefined, (service) => {
    service.studies = [study("1", "sun_hours", ["facades.obj"], "current")];
    service.valuesOf = { 1: studyValuesOf({ open: [4, 4, 4], max_volume: [1, 2, 3] }) };
  });
  expect(container().querySelector(".target-legend-palette")).toBeNull();
  expect(targetBar().style.background).toContain(cssColour(studyPaletteColour("magma", 1)));
  const layer = scene().layers.get("study_values")!;
  const colours = (layer as THREE.Mesh).geometry.getAttribute("color") as THREE.BufferAttribute;
  const version = colours.version;
  colourByShare();
  expect(targetBar().style.background).toContain(cssColour(studyPaletteColour("viridis", 1)));
  expect(colours.version).toBeGreaterThan(version);
});

test("during a run, a study whose values are not read yet says they are shown when the run ends", async () => {
  await openSimulate(undefined, (service) => {
    service.studies = [study("1", "sun_hours", ["facades.obj"], "out_of_date"), study("2", "sky_view", ["facades.obj"], "out_of_date")];
    service.valuesOf = { 1: studyValuesOf({ open: [4, 4, 4], max_volume: [1, 2, 3] }), 2: studyValuesOf({ open: [90, 90], max_volume: [40, 60] }, "%") };
  });
  const note = () => container().querySelector(".study-view-note");
  await selectStudy("Sun hours, 21 Dec");
  expect(note()).toBeNull();
  await act(async () => runButton().click());
  await settle();
  expect(note()).toBeNull();                               // the first study's values are on the view already
  expect(studyLayerSummary()).toBe("3 points");
  await selectStudy("Sky view factor");
  expect(studyLayerSummary()).toBeNull();
  expect(note()!.textContent).toBe("Shown when the run ends");
  expect(note()!.getAttribute("role")).toBe("status");
  FakeWebSocket.opened[0].send({ type: "run_finished", stages: ["simulate"], files: [] });
  await settle();
  expect(note()).toBeNull();
  expect(studyLayerSummary()).toBe("2 points");
});

test("the open settings follow the study selected in the list, and leave the focus on it", async () => {
  await openSimulate(undefined, (service) => { service.studies = [study("1", "sun_hours", ["facades.obj"]), study("2", "sky_view", ["facades.obj"])]; });
  const shown = () => studyPopover()?.querySelector<HTMLInputElement>(".study-name")!.value ?? null;
  await selectStudy("Sky view factor");
  expect(shown()).toBeNull();                              // selecting opens nothing
  await openStudySettings("Sun hours, 21 Dec");
  const row = studyRow("Sky view factor").querySelector<HTMLButtonElement>(".study-row-select")!;
  row.focus();
  await selectStudy("Sky view factor");
  expect(shown()).toBe("Sky view factor");
  expect(selectedStudyName()).toBe("Sky view factor");
  expect(document.activeElement).toBe(row);
  expect(studyRow("Sky view factor").querySelector(".study-row-settings")!.getAttribute("aria-expanded")).toBe("true");
});

test("a selected study without a result says so in the view, with why it cannot run", async () => {
  await openSimulate(undefined, (service) => {
    service.studies = [study("1", "sun_hours", ["facades.obj"]), study("2", "sky_view", [], "refused", "Add study surfaces"), study("3", "sky_view", ["facades.obj"], "current")];
    service.studies[2].entry.name = "Done";
    service.valuesOf = { 3: studyValuesOf({ open: [90, 90], max_volume: [40, 60] }, "%") };
  });
  const note = () => container().querySelector(".study-view-note")?.textContent ?? null;
  await selectStudy("Sun hours, 21 Dec");
  expect(note()).toBe("This study has no result yet. Run it to see its values.");
  await selectStudy("Sky view factor");
  expect(note()).toBe("This study has no result yet. Add study surfaces.");
  await selectStudy("Done");
  expect(note()).toBeNull();
});

test("a saved project setting reads the studies again, so those it changes say they are out of date", async () => {
  await openSimulate(undefined, (service) => { service.studies = [study("1", "sky_view", ["facades.obj"], "current")]; });
  const readsBefore = simulateService.count("GET /studies");
  openProjectSettings();
  await settle();
  await typeIn(projectSettings()!.querySelector<HTMLInputElement>('[data-setting="person_height_m"] input:not([type="range"])')!, "1.7");
  await waitForTheSave();
  await settle();
  expect(simulateService.count("GET /studies")).toBeGreaterThan(readsBefore);
});

/** The Sun panel under the studies panel, and its parts. */
const sunPanel = () => container().querySelector<HTMLElement>(".sun-panel")!;
const sunView = (label: string) => buttonIn(sunPanel().querySelector<HTMLElement>(".sun-panel-views")!, label);
const sunStatus = () => sunPanel().querySelector('[role="status"]')?.textContent ?? null;
async function clickAndSettle(target: HTMLElement) {
  await act(async () => target.click());
  await settle();
}
const sunButton = () => container().querySelector<HTMLButtonElement>(".viewer-toolbar .viewer-sun-button")!;
/** Opens the project in Simulate with the sun's disc drawable (a 2D canvas, which jsdom does not have), and opens the sun tool from
 *  the toolbar. */
async function openSunPanel(prepare?: Parameters<typeof openSimulate>[1]) {
  const drawing = { fillStyle: "", beginPath() {}, arc() {}, fill() {} };
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(((kind: string) => (kind === "2d" ? drawing : kind === "webgl2" ? {} : null)) as never);
  await openSimulate(undefined, prepare);
  expect(container().querySelector(".sun-panel")).toBeNull();
  expect(sunButton().getAttribute("aria-pressed")).toBe("false");
  await clickAndSettle(sunButton());
}

test("the open sun tool reads the sun again when North is changed and saved", async () => {
  await openSunPanel();
  const chartReads = () => simulateService.requests.filter((request) => request.startsWith("GET /sun-chart")).length;
  const dayReads = () => simulateService.requests.filter((request) => request.startsWith("GET /sun-positions")).length;
  expect([chartReads(), dayReads()]).toEqual([1, 1]);
  await switchMode("inputs");
  openLocation();
  await settle();
  typeAndLeave(locationSection().querySelector<HTMLInputElement>('[data-setting="north_deg"] input[inputmode]')!, "30");
  await waitForTheSave();
  await settle();
  expect(simulateService.sharedSettings.north_deg).toBe(30);
  expect([chartReads(), dayReads()]).toEqual([2, 2]);                                    // the service turns the vectors by the stored North
});

test("the sun tool opens from the toolbar: the sun path, the sun at a moment and its shadows; no hours in shade", async () => {
  await openSunPanel();
  expect(sunButton().getAttribute("aria-pressed")).toBe("true");
  expect(simulateService.requests).toContain("GET /sun-positions?from=12-21&to=12-21&start=0&end=1440&step=5&time_basis=standard");
  expect(sunStatus()).toBe("Sun 53° above the horizon, 180° from north");
  expect(FakeViewerScene.latest!.sunStudy).toEqual({ sun: [0, -0.6, 0.8], shadows: false });
  expect(simulateService.requests).toContain("GET /sun-chart?date=12-21&time_basis=standard");      // opening the tool shows the sun path
  expect(FakeViewerScene.latest!.layers.get("sun_study")).toBeTruthy();
  expect([...sunPanel().querySelectorAll(".sun-panel-views button")].map((button) => button.textContent)).toEqual(["Sun path only", "Sun path and shadows"]);

  // The moment: a day strip and a time strip, one handle each.
  await clickAndSettle(sunView("Sun path and shadows"));
  expect(FakeViewerScene.latest!.sunStudy.shadows).toBe(true);
  expect([...sunPanel().querySelectorAll('[role="slider"]')].map((slider) => [slider.getAttribute("aria-label"), slider.getAttribute("aria-valuetext")]))
    .toEqual([["Day", "21 December"], ["Time", "12:00"]]);
  const time = sunPanel().querySelector<HTMLElement>('[role="slider"][aria-label="Time"]')!;
  await act(async () => { time.dispatchEvent(new KeyboardEvent("keydown", { key: "Home", bubbles: true, cancelable: true })); });
  await settle();
  expect(sunStatus()).toBe("The sun is below the horizon.");
  expect(FakeViewerScene.latest!.sunStudy.sun).toBeNull();
  // Closed (the panel's close button, or the toolbar's sun button), the view draws nothing of the sun.
  await clickAndSettle(sunPanel().querySelector<HTMLButtonElement>(".sun-panel-close")!);
  expect(container().querySelector(".sun-panel")).toBeNull();
  expect(FakeViewerScene.latest!.sunStudy).toEqual({ sun: null, shadows: false });
  expect(FakeViewerScene.latest!.layers.get("sun_study") ?? null).toBeNull();
});

test("the sun tool is in Envelope too, and stays open across the workspaces", async () => {
  await openSunPanel();
  await switchMode("design");
  await settle();
  expect(sunButton().getAttribute("aria-pressed")).toBe("true");
  expect(container().querySelector(".sun-panel")).not.toBeNull();
  expect(FakeViewerScene.latest!.layers.get("sun_study")).toBeTruthy();
  await clickAndSettle(sunButton());
  expect(container().querySelector(".sun-panel")).toBeNull();
});

test("the clock of the Sun panel is local standard, local solar or local daylight saving time", async () => {
  await openSunPanel();
  const clock = sunPanel().querySelector<HTMLSelectElement>(".sun-panel-clock select")!;
  expect(sunPanel().querySelector(".sun-panel-body")!.lastElementChild!.classList.contains("sun-panel-clock")).toBe(true);     // at the end
  expect([...clock.options].map((option) => option.textContent)).toEqual(["Local standard time", "Local solar time", "Local daylight saving time"]);
  await act(async () => { clock.value = "solar"; clock.dispatchEvent(new Event("change", { bubbles: true })); });
  await settle();
  expect(simulateService.requests).toContain("GET /sun-positions?from=12-21&to=12-21&start=0&end=1440&step=5&time_basis=solar");
});

test("with neither a location nor a weather file the Sun panel says one is needed and reads nothing", async () => {
  await openSunPanel((service) => { service.hasWeatherFile = false; });
  expect(sunPanel().textContent).toContain("Set the location or add a weather file in Inputs to see the sun");
  expect(simulateService.requests.some((request) => request.includes("/sun-"))).toBe(false);
});

test("a study run before its sky patches were kept lists the Sky dome as missing, saying to run it again", async () => {
  await openSimulate(undefined, (service) => {
    service.studies = [study("1", "sky_view", ["facades.obj"], "current")];
    service.valuesOf = { 1: studyValuesOf({ open: [90, 90], max_volume: [40, 60] }, "%") };       // no skyDomeOf: null
  });
  await act(async () => container().querySelector<HTMLButtonElement>(".viewer-backdrop-button")!.click());
  const entry = [...container().querySelectorAll(".viewer-backdrop-panel li")].find((item) => item.textContent?.startsWith("Sky dome"))!;
  expect(entry.querySelector("input")!.disabled).toBe(true);
  expect(entry.textContent).toContain("Run the study again to see its sky dome");
});

test("access lost while a study's sky patches are read is reported, not taken for a study without them", async () => {
  await openSimulate(undefined, (service) => {
    service.studies = [study("1", "sky_view", ["facades.obj"], "current")];
    service.valuesOf = { 1: studyValuesOf({ open: [90, 90], max_volume: [40, 60] }, "%") };
    service.studySkyPatchesFailWith = 401;
  });
  expect(reportedServiceProblems).toHaveLength(1);
});

test("the switch beside Studies hides the selected study from the view and shows it again", async () => {
  await openSimulate(undefined, (service) => {
    service.studies = [study("1", "sun_hours", ["facades.obj"], "current")];
    service.valuesOf = { 1: studyValuesOf({ open: [4, 4, 4], max_volume: [1, 2, 3] }) };
  });
  const shown = () => studiesPanel().querySelector<HTMLInputElement>('.studies-panel-shown input[role="switch"]')!;
  expect(shown().checked).toBe(true);
  expect(studyLayerSummary()).toBe("3 points");
  await clickAndSettle(shown());
  expect(studyLayerSummary()).toBeNull();
  expect(container().querySelector(".target-legend")).toBeNull();
  expect(container().querySelector(".result-card")).toBeNull();
  await clickAndSettle(shown());
  expect(studyLayerSummary()).toBe("3 points");
});

const viewStudy = (from: "surfaces" | "building", metric: string, state: "current" | "out_of_date", settings: object) => {
  const made = study("1", metric, from === "surfaces" ? ["facades.obj"] : [], state, null, { ...settings });
  return { ...made, entry: { ...made.entry, view_from: from } };
};
const card = () => container().querySelector(".view-result-card");

test("a view study of the new building is coloured by value alone, with its own card and no sky dome, and a new view study is added from the menu", async () => {
  await openSimulate(undefined, (service) => {
    service.valuesOf = { "1": viewStudyValuesOf({ max_volume: [80, 40] }, { view_from: "building" }) };
    service.studies = [viewStudy("building", "view_band", "current", { geometry: "max_volume", sample_geometry: true, viewpoint: "standing" })];
  });
  await settle();
  expect(container().querySelector(".target-legend-title")!.textContent).toBe("Open view, 30° band, standing person (%)");
  expect(targetBar().style.background).toContain(cssColour(studyPaletteColour("sky", 1)));      // a view study has its own palette
  expect(container().querySelector(".target-legend-colour-by")).toBeNull();
  expect(card()!.textContent).toContain("The maximum volume");
  expect(card()!.textContent).not.toContain("empty site");
  await chooseAddStudy("From test surfaces", "Views");
  expect(simulateService.studies.at(-1)!.entry.view_from).toBe("surfaces");
});

test("switching the viewpoint in the study's settings saves it and shows the other values of the same result, with no new run", async () => {
  await openSimulate(undefined, (service) => {
    service.valuesOf = { "1": viewStudyValuesOf({ open: [10, 30, 20] }, { view_from: "surfaces" }, { steep: [0, 1, 1], standing: { open: [90, 70, 60] } }) };
    service.studies = [viewStudy("surfaces", "view_band", "current", { geometry: "none", viewpoint: "standing" })];
  });
  await settle();
  const mean = () => card()!.querySelector("tbody td")!.textContent!.replace("\u00a0", " ");
  expect(mean()).toBe("90 %");
  expect(card()!.querySelector(".view-warning, .viewpoint-switch")).toBeNull();
  await openStudySettings("Open view, 30° band");
  const reads = simulateService.count("GET /studies/1/values");
  await clickAndSettle([...studyPopover()!.querySelectorAll<HTMLButtonElement>(".viewpoint-switch .segmented-switch button")][1]);
  expect(simulateService.studyPatches.at(-1)).toEqual({ id: "1", body: { values: { viewpoint: "surface" } } });
  expect(mean()).toBe("25 %");
  expect(container().querySelector(".target-legend-title")!.textContent).toContain("facade or window");
  expect(simulateService.simulationsStarted).toBe(0);
  expect(simulateService.count("GET /studies/1/values")).toBe(reads);
});

test("a view study without a viewpoint draws nothing", async () => {
  await openSimulate(undefined, (service) => {
    service.valuesOf = { "1": viewStudyValuesOf({ open: [10] }, { view_from: "surfaces" }) };
    service.studies = [viewStudy("surfaces", "view_band", "out_of_date", { geometry: "none" })];
  });
  await settle();
  expect(card()).toBeNull();
  expect(studyLayerSummary()).toBeNull();
});

test("a study of distant features names them as they are called in its result, and its grey points do not lower the high end of the colours", async () => {
  await openSimulate(undefined, (service) => {
    const away = Array<number>(300).fill(0);
    const means = (open: number) => ({ surface: { suitable: { open }, all: { open } }, standing: { suitable: null, all: null } });
    const header = { view_from: "surfaces", features: [{ name: "Sea", ...means(80) }, { name: "Hill", ...means(2) }] };
    service.valuesOf = { "1": viewStudyValuesOf({ open: [80, 2, ...away] }, header, { leftOut: [0, 0, ...away.map(() => 2)], steep: [1, 1, ...away.map(() => 1)] }) };
    service.studies = [viewStudy("surfaces", "view_features", "out_of_date", { geometry: "none", view_feature_ids: [1, 2], viewpoint: "surface" })];
  });
  await settle();
  expect(Number(container().querySelector('.target-legend-mark[data-end="high"]')!.getAttribute("aria-valuenow"))).toBeGreaterThan(70);
  expect(container().querySelector(".target-legend-colour-by")).not.toBeNull();
  expect(card()!.textContent).toContain("Sea");
});
