// The Location section of Inputs in the open project against a fake service: the weather file removed while the location
// comes from it leaves its values as the typed location, the undo of that removal gives the location back to the file while it is
// unchanged, and a weather file added afterwards does not take the location over again. "Find a city" and "Pick on map" ask for the city
// list and the outline when first used, and save a picked city or a point placed on the map as the project's location.
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { byRole, click, type } from "../viewer_overlays/render_for_test";
import {
  addWeatherFileInInputs, buttonIn, container, endWorkspaceTest, FakeService, NO_LOCATION, NOTHING_RUN, openLocation, openStep, openWorkspace,
  pinnedBar, pressedMode, project, locationSection, reasonOf, inputsWeatherBox, settle, startWorkspaceTest, stepIsOpen, waitForTheSave,
} from "./project_workspace_for_test";

vi.mock("../viewer/scene", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../viewer/scene")>()), ViewerScene: (await import("../viewer/fake_scene_for_test")).FakeViewerScene,
}));

beforeEach(startWorkspaceTest);
afterEach(endWorkspaceTest);

const THESSALONIKI = { latitude: 40.52, longitude: 22.97, time_zone: 2 };

const fieldInput = (name: string) => locationSection().querySelector<HTMLInputElement>(`[data-setting="${name}"] input`)!;
const locationSwitch = () => locationSection().querySelector<HTMLInputElement>("[role='switch'][aria-label=\"Use the weather file's location\"]");
const locationValues = () => ["latitude", "longitude", "time_zone"].map((name) => fieldInput(name).value);

async function openWithLocationFromFile() {
  const service = new FakeService(NOTHING_RUN, null);
  service.fileLocation = THESSALONIKI;
  const opened = { ...project(NOTHING_RUN), site_location: { ...THESSALONIKI, source: "weather_file" as const, time_zone_origin: "weather_file" as const },
                   weather_time_zone: THESSALONIKI.time_zone };
  await openWorkspace(service, opened);
  return service;
}

async function removeWeatherFile() {
  openLocation();
  const remove = locationSection().querySelector<HTMLButtonElement>('[aria-label="Remove weather.epw"]')!;
  click(remove);
  await settle();
  await waitForTheSave();       // the form's save of the location the service kept
}

test("a weather file removed while the location comes from it leaves its values, editable, with no switch", async () => {
  await openWithLocationFromFile();
  openLocation();
  expect(locationSwitch()!.checked).toBe(true);
  expect(locationValues()).toEqual(["40.52", "22.97", "2"]);
  expect(fieldInput("latitude").disabled).toBe(true);
  await removeWeatherFile();
  expect(locationSwitch()).toBeNull();
  expect(locationValues()).toEqual(["40.52", "22.97", "2"]);
  for (const name of ["latitude", "longitude", "time_zone"]) expect(fieldInput(name).disabled).toBe(false);
});

/** Undoes the last removal with the Undo of the weather file's box in Inputs' Location. */
async function undoWeatherFileRemoval() {
  openLocation();
  const undo = buttonIn(inputsWeatherBox()!, "Undo");
  await act(async () => {
    click(undo);
  });
  await settle();
  await waitForTheSave();
  await settle();
}

test("the undo of that removal takes the location from the weather file again, while the location is still the file's", async () => {
  const service = await openWithLocationFromFile();
  await removeWeatherFile();
  await undoWeatherFileRemoval();
  expect(service.savedValues.at(-1)).toMatchObject({ latitude: null, longitude: null, time_zone: null, time_zone_origin: "typed" });
  expect(locationSwitch()!.checked).toBe(true);
  expect(fieldInput("latitude").disabled).toBe(true);
  expect(locationValues()).toEqual(["40.52", "22.97", "2"]);
});

test("the undo of that removal keeps a location changed since", async () => {
  const service = await openWithLocationFromFile();
  await removeWeatherFile();
  type(fieldInput("latitude"), "41");
  await waitForTheSave();
  const savesBefore = service.savedValues.length;
  await undoWeatherFileRemoval();
  expect(service.savedValues.slice(savesBefore).some((values) => values.latitude === null)).toBe(false);
  expect(locationSwitch()!.checked).toBe(false);
  expect(locationValues()).toEqual(["41", "22.97", "2"]);
});

/** A project with no weather file, as Create project makes it, with the location typed or not. */
function withoutWeatherFile(typed: boolean, settings: Record<string, unknown> = {}) {
  const opened = project(NOTHING_RUN, settings);
  const location = typed ? { site_location: { ...THESSALONIKI, source: "typed" as const, time_zone_origin: "typed" as const }, weather_distance_km: null, weather_time_zone: null }
    : NO_LOCATION;
  return { ...opened, inputs: { ...opened.inputs, weather: [] }, weather_location: null, weather_latitude: null, ...location };
}

const weatherDropZone = () => [...container().querySelectorAll(".input-box h4")].find((title) => title.textContent === "Weather file") ?? null;

test("the criterion's weather drop zone shows for Sun hours only while the project has no location at all", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), withoutWeatherFile(false));
  openStep("Criteria");
  expect(weatherDropZone()).not.toBeNull();
  endWorkspaceTest();
  startWorkspaceTest();
  await openWorkspace(new FakeService(NOTHING_RUN, null), withoutWeatherFile(true));
  openStep("Criteria");
  expect(weatherDropZone()).toBeNull();
});

test("Solar heating asks for the weather file in its drop zone and in its run reason, a typed location or not", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), withoutWeatherFile(true, { mode: "benefit" }));
  openStep("Criteria");
  expect(weatherDropZone()).not.toBeNull();
  const run = buttonIn(pinnedBar(), "Run analysis");
  expect(run.disabled).toBe(true);
  expect(reasonOf(run)).toBe("Add a weather file in Inputs to run this mode");
});

test("Sun hours with a typed location and no weather file is not held back for a location or a weather file", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), withoutWeatherFile(true));
  openStep("Criteria");
  const run = buttonIn(pinnedBar(), "Run analysis");
  const reasonId = run.getAttribute("aria-describedby");
  expect(reasonId === null ? "" : document.getElementById(reasonId)!.textContent).not.toMatch(/location|weather file/i);
});

test("Solar heating's Open Inputs switches to Inputs, opens Location and focuses the weather file's Import, not the location (Review Focus 2)", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), withoutWeatherFile(true, { mode: "benefit" }));
  openStep("Criteria");
  act(() => buttonIn(pinnedBar(), "Open Inputs").click());
  await settle();
  expect(pressedMode()).toBe("inputs");
  expect(stepIsOpen("Location")).toBe(true);
  expect(document.activeElement).toBe(inputsWeatherBox()!.querySelector(".input-box-title-row button:not(.setting-info)"));
});

test("a weather file added after that leaves the location typed, and the switch can be turned on", async () => {
  const service = await openWithLocationFromFile();
  await removeWeatherFile();
  await addWeatherFileInInputs();
  openLocation();
  expect(locationSwitch()!.checked).toBe(false);
  expect(locationValues()).toEqual(["40.52", "22.97", "2"]);
  for (const name of ["latitude", "longitude", "time_zone"]) expect(fieldInput(name).disabled).toBe(false);
  click(locationSwitch()!);
  await waitForTheSave();
  await settle();
  expect(service.savedValues.at(-1)).toMatchObject({ latitude: null, longitude: null, time_zone: null });
  expect(locationSwitch()!.checked).toBe(true);
  expect(fieldInput("latitude").disabled).toBe(true);
  expect(locationValues()).toEqual(["40.52", "22.97", "2"]);
});

/** The text of the weather box's (i), opened by a click. */
function weatherHelp(): string | null {
  const info = inputsWeatherBox()!.querySelector<HTMLButtonElement>(".input-box-heading .setting-info");
  if (info === null) return null;
  act(() => info.click());
  const help = document.getElementById(info.getAttribute("aria-describedby")!)!.querySelector(".setting-tooltip-help")!.textContent;
  act(() => info.click());
  return help;
}

test("the weather box names Sun hours among the modes that need a weather file only while the project has no location", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), withoutWeatherFile(false));
  openLocation();
  expect(weatherHelp()).toBe("Needed for Sun hours, Solar energy and Solar heating.");
  expect(inputsWeatherBox()!.querySelector(".input-box-hint")).toBeNull();          // in the (i) only
  endWorkspaceTest();
  startWorkspaceTest();
  await openWorkspace(new FakeService(NOTHING_RUN, null), withoutWeatherFile(true));
  openLocation();
  expect(weatherHelp()).toBe("Needed for Solar energy and Solar heating.");
});

test("a weather file replaced while the location comes from it draws Envelope's sun path again, at the new file's place", async () => {
  const service = await openWithLocationFromFile();
  service.sunPath = { days: [{ date: "12-21", day_path: [[0, 1, 0], [0, 0, 1]], period_path: [], markers: [] }] };
  await settle();
  const sunPathReads = () => service.requests.filter((request) => request.startsWith("GET /sun-path")).length;
  const readsBefore = sunPathReads();
  service.fileLocation = { latitude: -27.38, longitude: 153.1, time_zone: 10 };          // Brisbane
  await addWeatherFileInInputs();
  await settle();
  expect(sunPathReads()).toBeGreaterThan(readsBefore);
});

// "Find a city" and "Pick on map", in a project without a location or a weather file.
const search = () => byRole<HTMLInputElement>(locationSection(), "combobox", "Find a city");
const mapWindow = () => document.querySelector<HTMLElement>(".world-map-dialog");

async function openWithoutLocation() {
  const service = new FakeService(NOTHING_RUN, null);
  await openWorkspace(service, { ...project(NOTHING_RUN), ...NO_LOCATION, inputs: { ...project(NOTHING_RUN).inputs, weather: [] } });
  openLocation();
  return service;
}

test("a city picked in Find a city is saved as the location; the list is asked for once, when the field is first used", async () => {
  const service = await openWithoutLocation();
  expect(service.requests).not.toContain("GET /api/cities");
  act(() => search().focus());
  await settle();
  type(search(), "ath");
  const option = locationSection().querySelector('[role="option"]')!;
  expect(option.textContent).toBe("Athens, Greece · UTC+2");
  act(() => {
    option.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, cancelable: true }));
  });
  await waitForTheSave();
  expect(locationValues()).toEqual(["37.99", "23.73", "2"]);
  expect(service.savedValues.at(-1)).toMatchObject({ latitude: 37.99, longitude: 23.73, time_zone: 2, time_zone_origin: "typed" });
  act(() => search().blur());
  act(() => search().focus());
  expect(service.requests.filter((request) => request === "GET /api/cities")).toHaveLength(1);
});

test("a point placed on the map is saved with the time zone of the listed city near it, and the map closes", async () => {
  const service = await openWithoutLocation();
  const button = byRole<HTMLButtonElement>(locationSection(), "button", "Pick on map");
  act(() => button.focus());
  click(button);
  await settle();
  expect(service.requests).toContain("GET /api/world-outline");
  expect(service.requests).toContain("GET /api/cities");
  const map = mapWindow()!.querySelector("svg.world-map")!;
  // The whole world at 2 pixels a degree, 720 by 360: 4 degrees west and 40 north of the middle, near Madrid
  for (const kind of ["mousedown", "mouseup"]) {
    act(() => {
      map.dispatchEvent(new MouseEvent(kind, { bubbles: true, cancelable: true, clientX: 360 - 8, clientY: 180 - 80, button: 0 }));
    });
  }
  expect(mapWindow()!.querySelector(".world-map-point")!.textContent).toBe("40.00° N, 4.00° W · 52 km from Madrid, Spain");
  click(byRole(mapWindow()!, "button", "Use this location"));
  await waitForTheSave();
  expect(mapWindow()).toBeNull();
  expect(document.activeElement).toBe(button);
  expect(locationValues()).toEqual(["40", "-4", "1"]);
  expect(service.savedValues.at(-1)).toMatchObject({ latitude: 40, longitude: -4, time_zone: 1, time_zone_origin: "nearest_city" });
  expect(locationSection().textContent).toContain("from Madrid, 52 km away, check it");
});

test("Cancel closes the map and changes nothing", async () => {
  const service = await openWithoutLocation();
  click(byRole(locationSection(), "button", "Pick on map"));
  await settle();
  const savesBefore = service.savedValues.length;
  click(byRole(mapWindow()!, "button", "Cancel"));
  expect(mapWindow()).toBeNull();
  expect(service.savedValues).toHaveLength(savesBefore);
});
