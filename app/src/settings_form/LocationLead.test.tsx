import { act, useReducer } from "react";
import { afterEach, expect, test } from "vitest";
import { SERVICE_SCHEMA, serviceModes } from "../api_client/service_data_for_test";
import { byRole, click, renderForTest, type, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { formReducer, initialFormState } from "./form_state";
import { locationGroupOf, type SiteState } from "./LocationLead";
import { SettingsStep } from "./SettingsStep";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const LOCATION_SETTINGS = new Set(["latitude", "longitude", "time_zone"]);
const THESSALONIKI = { latitude: 40.52, longitude: 22.97, time_zone: 2 };
const TYPED_ATHENS = { latitude: 37.98, longitude: 23.73, time_zone: 2 };

function fileSite(overrides: Partial<SiteState> = {}): SiteState {
  return { location: { ...THESSALONIKI, source: "weather_file", time_zone_estimated: false }, weatherDistanceKm: null, weatherTimeZone: 2, ...overrides };
}

function typedSite(overrides: Partial<SiteState> = {}): SiteState {
  return { location: { ...TYPED_ATHENS, source: "typed", time_zone_estimated: false }, weatherDistanceKm: 14, weatherTimeZone: 2, ...overrides };
}

const NO_SITE: SiteState = { location: null, weatherDistanceKm: null, weatherTimeZone: null };

interface HarnessProps {
  site: SiteState;
  settings?: Record<string, unknown>;
  hasWeatherFile?: boolean;
  saved: Record<string, unknown>[];
}

/** The Location group as the workspace draws it: the form's state follows the changes, as the saver's saves would. */
function Harness({ site, settings = { mode: "time-based" }, hasWeatherFile = true, saved }: HarnessProps) {
  const [form, dispatch] = useReducer(formReducer, undefined, () => initialFormState({
    schema: SERVICE_SCHEMA, modes: serviceModes("time-based"), settings,
    gridPlan: { resolution: 62, voxel_size: 1, total_voxels: 238328, extent: 62, budget_voxels: 500000000 },
  }));
  const location = locationGroupOf({
    form, site, weatherPlace: "Thessaloniki, GRC", hasWeatherFile, weatherBox: <p>the weather box</p>, disabled: false,
    onChange: (values) => {
      saved.push(values);
      dispatch({ type: "values_changed", values });
    },
  });
  return (
    <SettingsStep form={form} disabledReason={null} onChange={location.onChange} settingShown={(name) => LOCATION_SETTINGS.has(name)}
                  groupLeads={{ Location: location.lead }} fieldExtras={location.fieldExtras} />
  );
}

function render(props: HarnessProps): HTMLElement {
  rendered = renderForTest(<Harness {...props} />);
  return rendered.container;
}

function fieldInput(container: HTMLElement, name: string): HTMLInputElement {
  return container.querySelector<HTMLInputElement>(`[data-setting="${name}"] input`)!;
}

function paste(field: HTMLInputElement, text: string): boolean {
  const event = new Event("paste", { bubbles: true, cancelable: true });
  Object.defineProperty(event, "clipboardData", { value: { getData: () => text } });
  act(() => {
    field.dispatchEvent(event);
  });
  return event.defaultPrevented;
}

const SWITCH_NAME = "Use the weather file's location";
const switchOf = (container: HTMLElement) => byRole<HTMLInputElement>(container, "switch", SWITCH_NAME);

test("with the location from the weather file the switch is on and the fields show the file's values, read-only", () => {
  const container = render({ site: fileSite(), saved: [] });
  expect(switchOf(container).checked).toBe(true);
  expect([fieldInput(container, "latitude").value, fieldInput(container, "longitude").value, fieldInput(container, "time_zone").value])
    .toEqual(["40.52", "22.97", "2"]);
  for (const name of LOCATION_SETTINGS) expect(fieldInput(container, name).disabled).toBe(true);
});

test("switching off saves the file's three values and frees the fields", () => {
  const saved: Record<string, unknown>[] = [];
  const container = render({ site: fileSite(), saved });
  click(switchOf(container));
  expect(saved).toEqual([{ ...THESSALONIKI, time_zone_estimated: false }]);
  expect(switchOf(container).checked).toBe(false);
  for (const name of LOCATION_SETTINGS) expect(fieldInput(container, name).disabled).toBe(false);
});

test("switching on saves the three as null", () => {
  const saved: Record<string, unknown>[] = [];
  const container = render({ site: typedSite(), settings: { mode: "time-based", ...TYPED_ATHENS }, saved });
  expect(switchOf(container).checked).toBe(false);
  click(switchOf(container));
  expect(saved).toEqual([{ latitude: null, longitude: null, time_zone: null, time_zone_estimated: false }]);
});

test("without a weather file there is no switch, and the fields can be typed", () => {
  const container = render({ site: NO_SITE, hasWeatherFile: false, saved: [] });
  expect(container.querySelector("[role=switch]")).toBeNull();
  for (const name of LOCATION_SETTINGS) expect(fieldInput(container, name).disabled).toBe(false);
});

test("a longitude typed while the time zone is empty fills the time zone from it and says it is an estimate", () => {
  const saved: Record<string, unknown>[] = [];
  const container = render({ site: NO_SITE, hasWeatherFile: false, saved });
  type(fieldInput(container, "longitude"), "22.95");
  expect(saved).toEqual([{ longitude: 22.95, time_zone: 2, time_zone_estimated: true }]);
  expect(fieldInput(container, "time_zone").value).toBe("2");
  expect(container.textContent).toContain("estimated from the longitude, check it");
  // The user's own time zone ends the estimate
  type(fieldInput(container, "time_zone"), "3");
  expect(saved[1]).toEqual({ time_zone: 3, time_zone_estimated: false });
  expect(container.textContent).not.toContain("estimated from the longitude");
});

test("a longitude typed over a time zone the user has set leaves the time zone alone", () => {
  const saved: Record<string, unknown>[] = [];
  const container = render({ site: typedSite(), settings: { mode: "time-based", ...TYPED_ATHENS }, saved });
  type(fieldInput(container, "longitude"), "30");
  expect(saved).toEqual([{ longitude: 30 }]);
});

test("the estimate the service stored is still marked when the project is opened", () => {
  const site = typedSite({ location: { ...TYPED_ATHENS, source: "typed", time_zone_estimated: true } });
  const container = render({ site, settings: { mode: "time-based", ...TYPED_ATHENS }, saved: [] });
  expect(container.textContent).toContain("estimated from the longitude, check it");
});

test("a typed time zone unlike the weather file's is warned about, with both clocks", () => {
  const site = typedSite({ weatherTimeZone: -7 });
  const container = render({ site, settings: { mode: "time-based", ...TYPED_ATHENS }, saved: [] });
  expect(container.textContent).toContain("The weather file's hours are in UTC−7; the site's clock is UTC+2.");
});

test("a typed time zone equal to the weather file's has no warning", () => {
  const container = render({ site: typedSite(), settings: { mode: "time-based", ...TYPED_ATHENS }, saved: [] });
  expect(container.textContent).not.toContain("hours are in");
});

test("the weather file's line gives its distance from a typed site, as a warning above 50 km", () => {
  let container = render({ site: typedSite(), settings: { mode: "time-based", ...TYPED_ATHENS }, saved: [] });
  expect(container.textContent).toContain("Thessaloniki, GRC, 14 km from the site");
  expect(container.querySelector(".location-lead .setting-error")).toBeNull();
  rendered?.unmount();
  container = render({ site: typedSite({ weatherDistanceKm: 152 }), settings: { mode: "time-based", ...TYPED_ATHENS }, saved: [] });
  expect(container.querySelector(".location-lead .setting-error")!.textContent).toBe("Thessaloniki, GRC, 152 km from the site");
});

test("pasting a pair of coordinates into Latitude saves both", () => {
  const saved: Record<string, unknown>[] = [];
  const container = render({ site: NO_SITE, hasWeatherFile: false, saved });
  expect(paste(fieldInput(container, "latitude"), "40.5965, 22.9519")).toBe(true);
  expect(saved).toEqual([{ latitude: 40.5965, longitude: 22.9519, time_zone: 2, time_zone_estimated: true }]);
  expect(fieldInput(container, "latitude").value).toBe("40.5965");
  expect(fieldInput(container, "longitude").value).toBe("22.9519");
});

test("a pasted text that is not a pair is left to the field", () => {
  const saved: Record<string, unknown>[] = [];
  const container = render({ site: NO_SITE, hasWeatherFile: false, saved });
  expect(paste(fieldInput(container, "latitude"), "40.5965")).toBe(false);
  expect(saved).toEqual([]);
});
