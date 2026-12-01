// The Location group of the project settings in the open project against a fake service: the weather file removed while the location
// comes from it leaves its values as the typed location, the undo of that removal gives the location back to the file while it is
// unchanged, and a weather file added afterwards does not take the location over again.
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { click, type } from "../viewer_overlays/render_for_test";
import {
  addWeatherFileInSettings, buttonIn, container, endWorkspaceTest, FakeService, NO_LOCATION, NOTHING_RUN, openProjectSettings, openStep, openWorkspace,
  pinnedBar, project, projectSettings, reasonOf, settingsWeatherBox, settle, startWorkspaceTest, waitForTheSave,
} from "./project_workspace_for_test";

vi.mock("../viewer/scene", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../viewer/scene")>()), ViewerScene: (await import("../viewer/fake_scene_for_test")).FakeViewerScene,
}));

beforeEach(startWorkspaceTest);
afterEach(endWorkspaceTest);

const THESSALONIKI = { latitude: 40.52, longitude: 22.97, time_zone: 2 };

const fieldInput = (name: string) => projectSettings()!.querySelector<HTMLInputElement>(`[data-setting="${name}"] input`)!;
const locationSwitch = () => projectSettings()!.querySelector<HTMLInputElement>("[role='switch'][aria-label=\"Use the weather file's location\"]");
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
  openProjectSettings();
  const remove = projectSettings()!.querySelector<HTMLButtonElement>('[aria-label="Remove weather.epw"]')!;
  click(remove);
  await settle();
  await waitForTheSave();       // the form's save of the location the service kept
}

test("a weather file removed while the location comes from it leaves its values, editable, with no switch", async () => {
  await openWithLocationFromFile();
  openProjectSettings();
  expect(locationSwitch()!.checked).toBe(true);
  expect(locationValues()).toEqual(["40.52", "22.97", "2"]);
  expect(fieldInput("latitude").disabled).toBe(true);
  await removeWeatherFile();
  expect(locationSwitch()).toBeNull();
  expect(locationValues()).toEqual(["40.52", "22.97", "2"]);
  for (const name of ["latitude", "longitude", "time_zone"]) expect(fieldInput(name).disabled).toBe(false);
});

/** Undoes the last removal with the Undo of the weather file's box in the project settings window. */
async function undoWeatherFileRemoval() {
  openProjectSettings();
  const undo = buttonIn(settingsWeatherBox()!, "Undo");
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
  expect(reasonOf(run)).toBe("Add a weather file in Settings to run this mode");
});

test("Sun hours with a typed location and no weather file is not held back for a location or a weather file", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), withoutWeatherFile(true));
  openStep("Criteria");
  const run = buttonIn(pinnedBar(), "Run analysis");
  const reasonId = run.getAttribute("aria-describedby");
  expect(reasonId === null ? "" : document.getElementById(reasonId)!.textContent).not.toMatch(/location|weather file/i);
});

test("Solar heating's run reason opens Settings on the weather file's Import, not on the location", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), withoutWeatherFile(true, { mode: "benefit" }));
  openStep("Criteria");
  act(() => buttonIn(pinnedBar(), "Open settings").click());
  expect(document.activeElement).toBe(settingsWeatherBox()!.querySelector(".input-box-title-row button"));
});

test("a weather file added after that leaves the location typed, and the switch can be turned on", async () => {
  const service = await openWithLocationFromFile();
  await removeWeatherFile();
  await addWeatherFileInSettings();
  openProjectSettings();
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

test("the weather box names Sun hours among the modes that need a weather file only while the project has no location", async () => {
  await openWorkspace(new FakeService(NOTHING_RUN, null), withoutWeatherFile(false));
  openProjectSettings();
  expect(settingsWeatherBox()!.querySelector(".input-box-hint")!.textContent).toBe("Needed for Sun hours, Solar energy and Solar heating.");
  endWorkspaceTest();
  startWorkspaceTest();
  await openWorkspace(new FakeService(NOTHING_RUN, null), withoutWeatherFile(true));
  openProjectSettings();
  expect(settingsWeatherBox()!.querySelector(".input-box-hint")!.textContent).toBe("Needed for Solar energy and Solar heating.");
});

test("a weather file replaced while the location comes from it draws Carve's sun path again, at the new file's place", async () => {
  const service = await openWithLocationFromFile();
  service.sunPath = { days: [{ date: "12-21", day_path: [[0, 1, 0], [0, 0, 1]], period_path: [], markers: [] }] };
  await settle();
  const sunPathReads = () => service.requests.filter((request) => request.startsWith("GET /sun-path")).length;
  const readsBefore = sunPathReads();
  service.fileLocation = { latitude: -27.38, longitude: 153.1, time_zone: 10 };          // Brisbane
  await addWeatherFileInSettings();
  await settle();
  expect(sunPathReads()).toBeGreaterThan(readsBefore);
});
