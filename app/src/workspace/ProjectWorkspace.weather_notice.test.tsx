// The notice of a new weather file (weather_change_notice.ts) in the open project, against a fake service: when it comes, what its
// buttons save, and the heating season preset that follows the file. Which files and modes bring no notice is weather_change_notice.test.
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import {
  FakeService, NO_LOCATION, NOTHING_RUN, addWeatherFileInSettings, buttonIn, closeProjectSettings, container, endWorkspaceTest, openPanelSection, openProjectSettings,
  openStep, openWorkspace, pressRunAnalysis, project, projectSettings, settle, startWorkspaceTest, stepIsOpen, typeAndLeave, waitForTheSave,
} from "./project_workspace_for_test";
import { click } from "../viewer_overlays/render_for_test";

vi.mock("../viewer/scene", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../viewer/scene")>()), ViewerScene: (await import("../viewer/fake_scene_for_test")).FakeViewerScene,
}));

let service: FakeService;
beforeEach(startWorkspaceTest);
afterEach(endWorkspaceTest);

const BRISBANE = { location: "Brisbane, AUS", latitude: -27.38 };
const GOLDEN = { location: "Golden, CO, USA", latitude: 39.74 };

async function addWeatherFile() {
  await addWeatherFileInSettings();
  if (!stepIsOpen("Criteria")) openStep("Criteria");
  openPanelSection("Settings");
}

/** Past the wait before the cold period is asked for, and its reply. */
const waitForTheColdPeriod = async () => {
  await act(async () => { await vi.advanceTimersByTimeAsync(450); });
  await settle();
};

const weatherNotice = () => container().querySelector<HTMLElement>(".weather-change-notice");
const noticeText = () => weatherNotice()!.querySelector("p")!.textContent;
const noticeRegion = () => container().querySelector<HTMLElement>(".weather-change-region");
const startDateHandle = () => container().querySelector<HTMLElement>('.period-control [role="slider"][aria-label="Start date"]');
const BRISBANE_SHIFT = "The new weather file (Brisbane, AUS) is in the southern hemisphere: winter there is June to August. " +
  "Shift the analysis period by six months, to 21 Jun, 10 to 14 h?";

test("a project opened with a weather file in the other hemisphere shows no notice: only a weather file added in this session does", async () => {
  service = new FakeService(NOTHING_RUN, null);
  await openWorkspace(service, { ...project(NOTHING_RUN), weather_location: BRISBANE.location, weather_latitude: BRISBANE.latitude });
  openStep("Criteria");
  expect(weatherNotice()).toBeNull();
});

test("a weather file in the other hemisphere: the notice offers the period six months on, which goes through the saver", async () => {
  service = new FakeService(NOTHING_RUN, null);
  service.uploadedWeather = BRISBANE;
  await openWorkspace(service, project(NOTHING_RUN));
  await addWeatherFile();
  expect(noticeText()).toBe(BRISBANE_SHIFT);
  expect(buttonIn(weatherNotice()!, "Keep").getAttribute("aria-label")).toBe("Keep the analysis period");
  act(() => buttonIn(weatherNotice()!, "Shift by six months").click());
  expect(weatherNotice()).toBeNull();
  expect(document.activeElement).toBe(startDateHandle());           // the focus goes to the period the button changed
  await waitForTheSave();
  await settle();
  expect(service.savedValues).toEqual([{ mode: "time-based", start_month: 6, end_month: 6 }]);      // the settings changed, as the period control sends
});

test("a first weather file counts as after a northern one; the heating season preset follows the hemisphere of the file, northern in the tropics", async () => {
  service = new FakeService(NOTHING_RUN, null);
  service.uploadedWeather = BRISBANE;
  await openWorkspace(service, { ...project(NOTHING_RUN), inputs: { ...project(NOTHING_RUN).inputs, weather: [] }, weather_location: null, weather_latitude: null, ...NO_LOCATION });
  openStep("Criteria");
  openPanelSection("Settings");
  expect(buttonIn(container(), "Heating season, October to April")).toBeDefined();
  await addWeatherFile();
  expect(noticeText()).toContain("(Brisbane, AUS) is in the southern hemisphere");
  expect(buttonIn(container(), "Heating season, October to April")).toBeUndefined();
  expect(buttonIn(container(), "Heating season, April to October")).toBeDefined();
  service.uploadedWeather = { location: "Darwin, AUS", latitude: -12.46 };       // the preset follows this file, not the one before
  await addWeatherFile();
  expect(buttonIn(container(), "Heating season, October to April")).toBeDefined();
});

const fieldInput = (name: string) => projectSettings()!.querySelector<HTMLInputElement>(`[data-setting="${name}"] input`)!;

/** Types the site's latitude and longitude in the Location group (its switch turned off first, as the weather file's values are locked), and saves. */
async function typeLocation(latitude: string, longitude: string) {
  openProjectSettings();
  const useFile = projectSettings()!.querySelector<HTMLInputElement>("[role='switch'][aria-label=\"Use the weather file's location\"]");
  if (useFile?.checked) {
    click(useFile);
    await waitForTheSave();
    await settle();
  }
  typeAndLeave(fieldInput("latitude"), latitude);
  typeAndLeave(fieldInput("longitude"), longitude);
  await waitForTheSave();
  await settle();
  closeProjectSettings();
  if (!stepIsOpen("Criteria")) openStep("Criteria");
  openPanelSection("Settings");
}

test("a typed latitude in the other hemisphere brings the notice, naming the site, and the heating season follows it", async () => {
  service = new FakeService(NOTHING_RUN, null);
  await openWorkspace(service, project(NOTHING_RUN));
  await typeLocation("-27.38", "153.03");
  expect(noticeText()).toBe("The site is in the southern hemisphere: winter there is June to August. " +
    "Shift the analysis period by six months, to 21 Jun, 10 to 14\u00a0h?");
  expect(buttonIn(container(), "Heating season, April to October")).toBeDefined();
  act(() => buttonIn(weatherNotice()!, "Shift by six months").click());
  await waitForTheSave();
  await settle();
  expect(service.savedValues.at(-1)).toEqual({ mode: "time-based", start_month: 6, end_month: 6 });
});

test("a typed latitude in the same hemisphere brings no notice", async () => {
  service = new FakeService(NOTHING_RUN, null);
  await openWorkspace(service, project(NOTHING_RUN));
  await typeLocation("40.60", "22.95");
  expect(weatherNotice()).toBeNull();
});

test("Keep dismisses the notice and saves nothing; a later weather file brings a notice again", async () => {
  service = new FakeService(NOTHING_RUN, null);
  service.uploadedWeather = BRISBANE;
  await openWorkspace(service, project(NOTHING_RUN));
  await addWeatherFile();
  act(() => buttonIn(weatherNotice()!, "Keep").click());
  expect(weatherNotice()).toBeNull();
  expect(document.activeElement).toBe(startDateHandle());
  await waitForTheSave();
  expect(service.savedValues).toEqual([]);
  service.uploadedWeather = GOLDEN;                 // back north, the period still northern: the notice asks about the change again
  await addWeatherFile();
  expect(noticeText()).toBe("The new weather file (Golden, CO, USA) is in the northern hemisphere: winter there is December to February. " +
    "Shift the analysis period by six months, to 21 Jun, 10 to 14 h?");
});

test("while a run is in progress the notice's buttons are disabled, as the settings are", async () => {
  service = new FakeService(NOTHING_RUN, null);
  service.uploadedWeather = BRISBANE;
  await openWorkspace(service, project(NOTHING_RUN));
  await addWeatherFile();
  await pressRunAnalysis();
  for (const name of ["Shift by six months", "Keep"]) expect(buttonIn(weatherNotice()!, name).disabled).toBe(true);
});

test("Solar heating: the notice waits for the cold period of the new file and offers it, keeping the hours", async () => {
  service = new FakeService(NOTHING_RUN, null);
  service.uploadedWeather = BRISBANE;
  await openWorkspace(service, project(NOTHING_RUN, { mode: "benefit" }));
  await waitForTheColdPeriod();                     // of the file the project opened with: none
  service.coldPeriodReply = { status: "found", period: { start_month: 5, start_day: 3, end_month: 9, end_day: 20 } };
  await addWeatherFile();
  expect(weatherNotice()).toBeNull();               // waiting for the new file's answer
  await waitForTheColdPeriod();
  expect(noticeText()).toBe("The new weather file (Brisbane, AUS) has its cold period from 3 May to 20 Sep; the analysis period is 15 Oct to 15 Apr.");     // the starting period of benefit
  act(() => buttonIn(weatherNotice()!, "Use the cold period").click());
  expect(weatherNotice()).toBeNull();
  await waitForTheSave();
  await settle();
  expect(service.savedValues).toEqual([{ mode: "benefit", start_month: 5, start_day: 3, end_month: 9, end_day: 20 }]);           // the hours kept
});

test("Solar heating, energy-weighted: a new file's cold period is not offered, as it belongs to the cold hours rule", async () => {
  service = new FakeService(NOTHING_RUN, null);
  service.uploadedWeather = BRISBANE;
  const energyWeighted = project(NOTHING_RUN, { mode: "benefit" });
  energyWeighted.criteria = energyWeighted.criteria!.map((criterion) => ({ ...criterion, energy_weighted: true }));
  await openWorkspace(service, energyWeighted);
  await waitForTheColdPeriod();
  service.coldPeriodReply = { status: "found", period: { start_month: 5, start_day: 3, end_month: 9, end_day: 20 } };
  await addWeatherFile();
  await waitForTheColdPeriod();
  expect(weatherNotice()).toBeNull();
});

test("the notice is a live region kept on the page, empty until a notice fills it, so screen readers announce what comes", async () => {
  service = new FakeService(NOTHING_RUN, null);
  service.uploadedWeather = BRISBANE;
  await openWorkspace(service, project(NOTHING_RUN));
  openStep("Criteria");
  expect(noticeRegion()!.getAttribute("role")).toBe("status");
  expect(noticeRegion()!.textContent).toBe("");
  await addWeatherFile();                                           // through the Settings window, back to Criteria
  const region = noticeRegion()!;
  expect(region.textContent).toContain(BRISBANE_SHIFT);
  act(() => buttonIn(weatherNotice()!, "Keep").click());
  expect(noticeRegion()).toBe(region);
  expect(region.textContent).toBe("");
});

test("a new weather file without a latitude keeps the hemisphere of the one before it", async () => {
  service = new FakeService(NOTHING_RUN, null);
  service.uploadedWeather = BRISBANE;
  await openWorkspace(service, project(NOTHING_RUN));
  await addWeatherFile();
  act(() => buttonIn(weatherNotice()!, "Keep").click());          // the period stays northern, the file southern
  service.uploadedWeather = { location: null, latitude: null } as unknown as typeof BRISBANE;
  await addWeatherFile();
  expect(weatherNotice()).toBeNull();                               // nothing to say about a file without a latitude
  service.uploadedWeather = GOLDEN;
  await addWeatherFile();                                           // north after the southern file: the notice asks
  expect(noticeText()).toContain("(Golden, CO, USA) is in the northern hemisphere");
});

test("once the period is changed by hand the notice is gone, also when the period is set back", async () => {
  service = new FakeService(NOTHING_RUN, null);
  service.uploadedWeather = BRISBANE;
  await openWorkspace(service, project(NOTHING_RUN));
  await addWeatherFile();
  expect(noticeText()).toBe(BRISBANE_SHIFT);
  act(() => buttonIn(container(), "21 June").click());
  expect(weatherNotice()).toBeNull();
  act(() => buttonIn(container(), "21 December").click());          // the period the file came with, again
  await waitForTheSave();
  await settle();
  expect(weatherNotice()).toBeNull();
});
