// "Find a city" and "Pick on map" in Inputs' Location of the open project, against a fake service: the city list and the outline
// are asked for when first used, a picked city and a point placed on the map are saved as the project's location.
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { byRole, click, type } from "../viewer_overlays/render_for_test";
import {
  endWorkspaceTest, FakeService, locationSection, NO_LOCATION, NOTHING_RUN, openLocation, openWorkspace, project, settle, startWorkspaceTest, waitForTheSave,
} from "./project_workspace_for_test";

vi.mock("../viewer/scene", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../viewer/scene")>()), ViewerScene: (await import("../viewer/fake_scene_for_test")).FakeViewerScene,
}));

beforeEach(startWorkspaceTest);
afterEach(endWorkspaceTest);

const fieldInput = (name: string) => locationSection().querySelector<HTMLInputElement>(`[data-setting="${name}"] input`)!;
const locationValues = () => ["latitude", "longitude", "time_zone"].map((name) => fieldInput(name).value);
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
