// "Find a city" and "Pick on map" in the Location group: what a picked city and a point of the map save, and how the search
// field lists and picks.
import { act, useEffect, useReducer } from "react";
import { afterEach, expect, test } from "vitest";
import type { CityRow } from "../api_client/client";
import { SERVICE_SCHEMA, serviceModes } from "../api_client/service_data_for_test";
import { byRole, click, press, renderForTest, type, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { citiesFromRows, type City } from "./city_search";
import { formReducer, initialFormState } from "./form_state";
import { useLocationGroup, type LocationGroup, type SiteState } from "./LocationLead";
import { SettingsStep } from "./SettingsStep";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const ROWS: CityRow[] = [
  ["Madrid", "Spain", 40.4, -3.69, 1, 5567000, []],
  ["Athens", "Greece", 37.99, 23.73, 2, 3242000, ["Athinai"]],
  ["Patra", "Greece", 38.23, 21.73, 2, 163360, ["Patras"]],
  ["Athens", "United States of America", 33.96, -83.38, -5, 110301, []],
  ["Seres", "Greece", 41.09, 23.55, 2, 55886, ["Serres"]],
];
const CITIES = citiesFromRows(ROWS);
const LOCATION_SETTINGS = new Set(["latitude", "longitude", "time_zone"]);
const NO_SITE: SiteState = { location: null, weatherDistanceKm: null, weatherTimeZone: null };
const FILE_SITE: SiteState = {
  location: { latitude: 40.52, longitude: 22.97, time_zone: 2, source: "weather_file", time_zone_origin: "weather_file" },
  weatherDistanceKm: null, weatherTimeZone: 2,
};

interface HarnessProps {
  saved: Record<string, unknown>[];
  cities?: readonly City[] | null;
  citiesFailed?: boolean;
  site?: SiteState;
  settings?: Record<string, unknown>;
  hasWeatherFile?: boolean;
  disabled?: boolean;
  /** What the page was asked for: "cities" when the field took the focus, "map" when the button was pressed. */
  asked?: string[];
  /** Receives the group, to take a map point as the map window does. */
  groupRef?: { current: LocationGroup | null };
}

function Harness({ saved, cities = CITIES, citiesFailed = false, site = NO_SITE, settings = { mode: "time-based" }, hasWeatherFile = false,
                   disabled = false, asked = [], groupRef }: HarnessProps) {
  const [form, dispatch] = useReducer(formReducer, undefined, () => initialFormState({
    schema: SERVICE_SCHEMA, modes: serviceModes("time-based"), settings,
    gridPlan: { resolution: 62, voxel_size: 1, total_voxels: 238328, extent: 62, budget_voxels: 500000000 },
  }));
  const location = useLocationGroup({
    form, site, weatherPlace: "Thessaloniki, GRC", hasWeatherFile, weatherBox: <p>the weather box</p>, disabled,
    onChange: (values) => {
      saved.push(values);
      dispatch({ type: "values_changed", values });
    },
    finder: { cities, citiesFailed, askForCities: () => asked.push("cities"), openMap: () => asked.push("map") },
  });
  useEffect(() => {
    if (groupRef !== undefined) groupRef.current = location;
  });
  return (
    <SettingsStep form={form} disabledReason={null} onChange={location.onChange} settingShown={(name) => LOCATION_SETTINGS.has(name)}
                  groupLeads={{ Location: <>{location.lead}{location.citySearch}</> }} fieldExtras={location.fieldExtras} />
  );
}

function render(props: HarnessProps): HTMLElement {
  rendered = renderForTest(<Harness {...props} />);
  return rendered.container;
}

const searchOf = (container: HTMLElement) => byRole<HTMLInputElement>(container, "combobox", "Find a city");
const optionsOf = (container: HTMLElement) => [...container.querySelectorAll('[role="option"]')].map((option) => option.textContent);
const fieldValues = (container: HTMLElement) => ["latitude", "longitude", "time_zone"]
  .map((name) => container.querySelector<HTMLInputElement>(`[data-setting="${name}"] input`)!.value);

function focus(field: HTMLElement): void {
  act(() => field.focus());
}

function mouseDown(element: Element): void {
  act(() => {
    element.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, cancelable: true }));
  });
}

test("typing lists the cities found, with country and time zone", () => {
  const container = render({ saved: [] });
  const search = searchOf(container);
  focus(search);
  type(search, "ath");
  expect(optionsOf(container)).toEqual(["Athens, Greece · UTC+2", "Athens, United States of America · UTC−5"]);
  expect(search.getAttribute("aria-expanded")).toBe("true");
  type(search, "a");
  expect(optionsOf(container)).toEqual([]);
  expect(search.getAttribute("aria-expanded")).toBe("false");
});

test("a city found by another name shows that name", () => {
  const container = render({ saved: [] });
  focus(searchOf(container));
  type(searchOf(container), "serres");
  expect(optionsOf(container)).toEqual(["Seres (Serres), Greece · UTC+2"]);
});

test("picking a city fills the latitude, the longitude and the time zone, with no note to check", () => {
  const saved: Record<string, unknown>[] = [];
  const container = render({ saved });
  focus(searchOf(container));
  type(searchOf(container), "ath");
  mouseDown(container.querySelectorAll('[role="option"]')[0]);
  expect(saved).toEqual([{ latitude: 37.99, longitude: 23.73, time_zone: 2, time_zone_origin: "typed" }]);
  expect(fieldValues(container)).toEqual(["37.99", "23.73", "2"]);
  expect(container.textContent).not.toContain("check it");
  expect(searchOf(container).value).toBe("");
  expect(optionsOf(container)).toEqual([]);
});

test("the arrow keys and Enter pick from the list", () => {
  const saved: Record<string, unknown>[] = [];
  const container = render({ saved });
  const search = searchOf(container);
  focus(search);
  type(search, "ath");
  expect(container.querySelector('[aria-selected="true"]')!.textContent).toContain("Greece");
  press(search, "ArrowDown");
  expect(container.querySelector('[aria-selected="true"]')!.textContent).toContain("United States");
  expect(search.getAttribute("aria-activedescendant")).toBe(container.querySelector('[aria-selected="true"]')!.id);
  press(search, "ArrowDown");      // past the last: the first again
  press(search, "ArrowUp");        // before the first: the last
  expect(press(search, "Enter")).toBe(true);
  expect(saved).toEqual([{ latitude: 33.96, longitude: -83.38, time_zone: -5, time_zone_origin: "typed" }]);
});

test("picking a city while the weather file gives the location turns that switch off", () => {
  const saved: Record<string, unknown>[] = [];
  const container = render({ saved, site: FILE_SITE, hasWeatherFile: true });
  const fileSwitch = byRole<HTMLInputElement>(container, "switch", "Use the weather file's location");
  expect(fileSwitch.checked).toBe(true);
  focus(searchOf(container));
  type(searchOf(container), "madrid");
  mouseDown(container.querySelector('[role="option"]')!);
  expect(fileSwitch.checked).toBe(false);
  expect(fieldValues(container)).toEqual(["40.4", "-3.69", "1"]);
});

test("the list is asked for when the field takes the focus, and the field says when it has nothing to list", () => {
  const asked: string[] = [];
  rendered = renderForTest(<Harness saved={[]} cities={null} asked={asked} />);
  const container = rendered.container;
  focus(searchOf(container));
  expect(asked).toEqual(["cities"]);
  type(searchOf(container), "ath");
  expect(container.querySelector('.city-search [role="status"]')!.textContent).toBe("Reading the city list…");
  rendered.rerender(<Harness saved={[]} cities={null} citiesFailed asked={asked} />);
  expect(container.querySelector('.city-search [role="status"]')!.textContent).toBe("The city list could not be read. Enter the coordinates.");
  rendered.rerender(<Harness saved={[]} asked={asked} />);
  type(searchOf(container), "zzz");
  expect(container.querySelector('.city-search [role="status"]')!.textContent)
    .toBe("No city of that name in the list. Pick the place on the map or enter its coordinates.");
});

test("Pick on map asks the page for the map; both are disabled with the inputs", () => {
  const asked: string[] = [];
  const container = render({ saved: [], asked });
  click(byRole(container, "button", "Pick on map"));
  expect(asked).toEqual(["map"]);
  rendered!.unmount();
  const disabled = render({ saved: [], disabled: true });
  expect(searchOf(disabled).disabled).toBe(true);
  expect(byRole<HTMLButtonElement>(disabled, "button", "Pick on map").disabled).toBe(true);
});

test("a point of the map near a listed city takes that city's time zone, with a note to check it", () => {
  const saved: Record<string, unknown>[] = [];
  const group = { current: null as LocationGroup | null };
  const container = render({ saved, groupRef: group });
  // West of Madrid: the longitude alone would say UTC+0
  act(() => group.current!.takeMapPoint({ latitude: 40.6, longitude: -3.9 }));
  expect(saved).toEqual([{ latitude: 40.6, longitude: -3.9, time_zone: 1, time_zone_origin: "nearest_city" }]);
  expect(fieldValues(container)).toEqual(["40.6", "-3.9", "1"]);
  expect(container.textContent).toContain("from Madrid, 28 km away, check it");
});

test("a point of the map far from every listed city takes its longitude's time zone", () => {
  const saved: Record<string, unknown>[] = [];
  const group = { current: null as LocationGroup | null };
  const container = render({ saved, groupRef: group });
  act(() => group.current!.takeMapPoint({ latitude: 40, longitude: -30 }));
  expect(saved).toEqual([{ latitude: 40, longitude: -30, time_zone: -2, time_zone_origin: "estimated" }]);
  expect(container.textContent).toContain("estimated from the longitude, check it");
});

test("a time zone the user typed stays theirs when the map point gives the same one", () => {
  const saved: Record<string, unknown>[] = [];
  const group = { current: null as LocationGroup | null };
  const site: SiteState = { location: { latitude: 37.98, longitude: 23.73, time_zone: 2, source: "typed", time_zone_origin: "typed" },
                            weatherDistanceKm: null, weatherTimeZone: null };
  const container = render({ saved, groupRef: group, site, settings: { mode: "time-based", latitude: 37.98, longitude: 23.73, time_zone: 2 } });
  act(() => group.current!.takeMapPoint({ latitude: 38.2, longitude: 21.7 }));
  expect(saved).toEqual([{ latitude: 38.2, longitude: 21.7, time_zone: 2, time_zone_origin: "typed" }]);
  expect(container.textContent).not.toContain("check it");
});

test("a zone taken from the nearest city follows a longitude typed afterwards, and says so without the list", () => {
  const saved: Record<string, unknown>[] = [];
  const site: SiteState = { location: { latitude: 40.6, longitude: -3.9, time_zone: 1, source: "typed", time_zone_origin: "nearest_city" },
                            weatherDistanceKm: null, weatherTimeZone: null };
  const container = render({ saved, site, cities: null, settings: { mode: "time-based", latitude: 40.6, longitude: -3.9, time_zone: 1 } });
  expect(container.textContent).toContain("from the nearest listed city, check it");
  type(container.querySelector<HTMLInputElement>('[data-setting="longitude"] input')!, "30");
  expect(saved.at(-1)).toMatchObject({ longitude: 30, time_zone: 2, time_zone_origin: "estimated" });
});
