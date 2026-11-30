// The Location group of the project settings in the open project against a fake service: the weather file removed while the location
// comes from it leaves its values as the typed location, and a weather file added afterwards does not take the location over again.
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { click } from "../viewer_overlays/render_for_test";
import {
  addWeatherFileInSettings, endWorkspaceTest, FakeService, NOTHING_RUN, openProjectSettings, openWorkspace, project, projectSettings, settle,
  startWorkspaceTest, waitForTheSave,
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
  const opened = { ...project(NOTHING_RUN), site_location: { ...THESSALONIKI, source: "weather_file" as const, time_zone_estimated: false },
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
