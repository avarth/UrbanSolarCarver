import { act, useReducer, useState } from "react";
import { afterEach, expect, test } from "vitest";
import type { ConfigErrorReply } from "../api_client/client";
import { SERVICE_SCHEMA, serviceModes } from "../api_client/service_data_for_test";
import { byRole, click, renderForTest, type, typeAndLeave, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { formReducer, initialFormState } from "./form_state";
import { useLocationGroup, type SiteState } from "./LocationLead";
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
  return { location: { ...THESSALONIKI, source: "weather_file", time_zone_origin: "weather_file" }, weatherDistanceKm: null, weatherTimeZone: 2, ...overrides };
}

function typedSite(overrides: Partial<SiteState> = {}): SiteState {
  return { location: { ...TYPED_ATHENS, source: "typed", time_zone_origin: "typed" }, weatherDistanceKm: 14, weatherTimeZone: 2, ...overrides };
}

const NO_SITE: SiteState = { location: null, weatherDistanceKm: null, weatherTimeZone: null };

interface HarnessProps {
  site: SiteState;
  settings?: Record<string, unknown>;
  hasWeatherFile?: boolean;
  saved: Record<string, unknown>[];
  /** The engine's messages of a refused save the form starts with (no field: a model validator's). */
  refusedWith?: ConfigErrorReply["field_errors"];
}

/** The Location group as the workspace draws it: the form's state follows the changes, as the saver's saves would. */
function Harness({ site, settings = { mode: "time-based" }, hasWeatherFile = true, saved, refusedWith = [] }: HarnessProps) {
  const [form, dispatch] = useReducer(formReducer, undefined, () => {
    const opened = initialFormState({
      schema: SERVICE_SCHEMA, modes: serviceModes("time-based"), settings,
      gridPlan: { resolution: 62, voxel_size: 1, total_voxels: 238328, extent: 62, budget_voxels: 500000000 },
    });
    if (refusedWith.length === 0) return opened;
    return formReducer(opened, { type: "save_rejected", reply: { field_errors: refusedWith, grid_plan: null } });
  });
  const location = useLocationGroup({
    form, site, weatherPlace: "Thessaloniki, GRC", hasWeatherFile, weatherBox: <p>the weather box</p>, disabled: false,
    onChange: (values) => {
      saved.push(values);
      dispatch({ type: "values_changed", values });
    },
  });
  // "Close settings" takes the fields away while the group stays, as the Settings window closing does (Escape, no blur first)
  const [fieldsShown, setFieldsShown] = useState(true);
  return (
    <>
      <button type="button" onClick={() => setFieldsShown((shown) => !shown)}>{fieldsShown ? "Close settings" : "Open settings"}</button>
      {fieldsShown && (
        <SettingsStep form={form} disabledReason={null} onChange={location.onChange} settingShown={(name) => LOCATION_SETTINGS.has(name)}
                      groupLeads={{ Location: location.lead }} fieldExtras={location.fieldExtras} />
      )}
    </>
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

function buttonIn(root: HTMLElement, text: string): HTMLButtonElement {
  return [...root.querySelectorAll("button")].find((button) => button.textContent === text)!;
}

const SWITCH_NAME ="Use the weather file's location";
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
  expect(saved).toEqual([{ ...THESSALONIKI, time_zone_origin: "weather_file" }]);
  expect(switchOf(container).checked).toBe(false);
  for (const name of LOCATION_SETTINGS) expect(fieldInput(container, name).disabled).toBe(false);
});

test("switching off rounds the weather file's time zone to the nearest quarter hour, as the engine takes a typed one", () => {
  const somewhere = { latitude: 28.6, longitude: 77.2, time_zone: 5.8 };
  const saved: Record<string, unknown>[] = [];
  const site = fileSite({ location: { ...somewhere, source: "weather_file", time_zone_origin: "weather_file" }, weatherTimeZone: 5.8 });
  const container = render({ site, saved });
  click(switchOf(container));
  expect(saved).toEqual([{ ...somewhere, time_zone: 5.75, time_zone_origin: "weather_file" }]);
});

test("switching on saves the three as null", () => {
  const saved: Record<string, unknown>[] = [];
  const container = render({ site: typedSite(), settings: { mode: "time-based", ...TYPED_ATHENS }, saved });
  expect(switchOf(container).checked).toBe(false);
  click(switchOf(container));
  expect(saved).toEqual([{ latitude: null, longitude: null, time_zone: null, time_zone_origin: "typed" }]);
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
  expect(saved).toEqual([{ longitude: 22.95, time_zone: 2, time_zone_origin: "estimated" }]);
  expect(fieldInput(container, "time_zone").value).toBe("2");
  expect(container.textContent).toContain("estimated from the longitude, check it");
  // The user's own time zone ends the estimate
  type(fieldInput(container, "time_zone"), "3");
  expect(saved[1]).toEqual({ time_zone: 3, time_zone_origin: "typed" });
  expect(container.textContent).not.toContain("estimated from the longitude");
});

test("a time zone the user typed stays when the longitude moves, even when it is the old longitude's estimate", () => {
  // Thessaloniki with UTC+2 typed, its longitude moved to 21.7, where round(longitude / 15) gives 1: Greece is still UTC+2
  const thessaloniki = { latitude: 40.6, longitude: 22.95, time_zone: 2 };
  const saved: Record<string, unknown>[] = [];
  const site = typedSite({ location: { ...thessaloniki, source: "typed", time_zone_origin: "typed" } });
  const container = render({ site, settings: { mode: "time-based", ...thessaloniki }, saved });
  type(fieldInput(container, "longitude"), "21.7");
  expect(saved).toEqual([{ longitude: 21.7 }]);
  expect(fieldInput(container, "time_zone").value).toBe("2");
  expect(container.textContent).not.toContain("estimated from the longitude");
});

test("an estimated time zone not checked yet follows the longitude", () => {
  const saved: Record<string, unknown>[] = [];
  const site = typedSite({ location: { ...TYPED_ATHENS, source: "typed", time_zone_origin: "estimated" } });
  const container = render({ site, settings: { mode: "time-based", ...TYPED_ATHENS }, saved });
  type(fieldInput(container, "longitude"), "-105.18");
  expect(saved).toEqual([{ longitude: -105.18, time_zone: -7, time_zone_origin: "estimated" }]);
  expect(container.textContent).toContain("estimated from the longitude, check it");
});

test("a longitude typed one character at a time decides the time zone from the values the edit began with", () => {
  // Thessaloniki's file, UTC+2, copied by the switch; the longitude retyped as 23.5 passes through 2 (UTC+0) on the way
  const saved: Record<string, unknown>[] = [];
  const container = render({ site: fileSite(), saved });
  click(switchOf(container));
  const longitude = fieldInput(container, "longitude");
  type(longitude, "2");
  expect(fieldInput(container, "time_zone").value).toBe("0");
  for (const text of ["23", "23.", "23.5"]) type(longitude, text);
  // 23.5 suggests UTC+2, the file's own: the zone is the file's again, not an estimate to check
  expect(fieldInput(container, "time_zone").value).toBe("2");
  expect(container.textContent).not.toContain("estimated from the longitude");
  expect(saved.at(-1)).toEqual({ longitude: 23.5 });
  expect(saved.filter((values) => "time_zone" in values).at(-1)).toEqual({ longitude: 23, time_zone: 2, time_zone_origin: "weather_file" });
});

test("a longitude emptied, then typed, still decides the time zone from the longitude before", () => {
  // The Golden file's UTC−7, copied by the switch: Thessaloniki's longitude typed into the emptied field gives UTC+2
  const golden = { latitude: 39.74, longitude: -105.18, time_zone: -7 };
  const saved: Record<string, unknown>[] = [];
  const site = fileSite({ location: { ...golden, source: "weather_file", time_zone_origin: "weather_file" }, weatherTimeZone: -7 });
  const container = render({ site, saved });
  click(switchOf(container));
  const longitude = fieldInput(container, "longitude");
  for (const text of ["", "2", "22", "22.", "22.9", "22.95"]) type(longitude, text);
  expect(fieldInput(container, "time_zone").value).toBe("2");
  expect(container.textContent).toContain("estimated from the longitude, check it");
});

test("a new longitude edit, after the field was left, starts from the values then", () => {
  const saved: Record<string, unknown>[] = [];
  const container = render({ site: fileSite(), saved });
  click(switchOf(container));
  const longitude = fieldInput(container, "longitude");
  typeAndLeave(longitude, "-105.18");           // the file's UTC+2 follows: UTC−7, an estimate
  expect(fieldInput(container, "time_zone").value).toBe("-7");
  type(longitude, "23");                        // this edit begins with an estimate, which follows: UTC+2, still an estimate
  expect(saved.at(-1)).toEqual({ longitude: 23, time_zone: 2, time_zone_origin: "estimated" });
  expect(container.textContent).toContain("estimated from the longitude, check it");
});

test("a longitude edit ends when the settings close with the field never left, so the next edit starts from the values then", () => {
  const saved: Record<string, unknown>[] = [];
  const container = render({ site: fileSite(), saved });
  click(switchOf(container));
  type(fieldInput(container, "longitude"), "-105.18");     // the file's UTC+2 follows: UTC−7, an estimate
  click(buttonIn(container, "Close settings"));
  click(buttonIn(container, "Open settings"));
  type(fieldInput(container, "longitude"), "23");          // begins with the estimate, which follows: UTC+2, still an estimate
  expect(saved.at(-1)).toEqual({ longitude: 23, time_zone: 2, time_zone_origin: "estimated" });
  expect(container.textContent).toContain("estimated from the longitude, check it");
});

test("a time zone copied from the weather file that stays at a longitude whose estimate is another says to check it", () => {
  // Madrid's file (UTC+1) borrowed for Athens: the zone stays, as it was set on purpose, but nobody checked it for Athens
  const madrid = { latitude: 40.42, longitude: -3.7, time_zone: 1 };
  const saved: Record<string, unknown>[] = [];
  const site = fileSite({ location: { ...madrid, source: "weather_file", time_zone_origin: "weather_file" }, weatherTimeZone: 1 });
  const container = render({ site, saved });
  click(switchOf(container));
  expect(container.textContent).not.toContain("check it");             // at the file's own place it is the file's zone
  type(fieldInput(container, "longitude"), "23.7");
  expect(fieldInput(container, "time_zone").value).toBe("1");
  expect(saved.at(-1)).toEqual({ longitude: 23.7, time_zone: 1, time_zone_origin: "weather_file_unchecked" });
  expect(container.textContent).toContain("from the weather file, check it for this longitude");
  expect(container.textContent).not.toContain("estimated from the longitude");
  // Typing the zone is checking it
  type(fieldInput(container, "time_zone"), "2");
  expect(container.textContent).not.toContain("check it");
});

test("the service's mark of a file's time zone not checked for the longitude is still shown when the project is opened", () => {
  const borrowed = { ...TYPED_ATHENS, time_zone: 1 };
  const site = typedSite({ location: { ...borrowed, source: "typed", time_zone_origin: "weather_file_unchecked" }, weatherTimeZone: 1 });
  const container = render({ site, settings: { mode: "time-based", ...borrowed }, saved: [] });
  expect(container.textContent).toContain("from the weather file, check it for this longitude");
});

test("a longitude typed over a time zone unlike the longitude's estimate leaves the time zone alone", () => {
  // Madrid keeps UTC+1, while round(longitude / 15) gives 0 there: the user set it on purpose
  const madrid = { latitude: 40.42, longitude: -3.7, time_zone: 1 };
  const saved: Record<string, unknown>[] = [];
  const site = typedSite({ location: { ...madrid, source: "typed", time_zone_origin: "typed" }, weatherTimeZone: 1 });
  const container = render({ site, settings: { mode: "time-based", ...madrid }, saved });
  type(fieldInput(container, "longitude"), "-3.6");
  expect(saved).toEqual([{ longitude: -3.6 }]);
});

test("a time zone copied from the weather file by the switch follows a longitude typed after it", () => {
  const golden = { latitude: 39.74, longitude: -105.18, time_zone: -7 };
  const saved: Record<string, unknown>[] = [];
  const site = fileSite({ location: { ...golden, source: "weather_file", time_zone_origin: "weather_file" }, weatherTimeZone: -7 });
  const container = render({ site, saved });
  click(switchOf(container));
  expect(saved).toEqual([{ ...golden, time_zone_origin: "weather_file" }]);
  expect(container.textContent).not.toContain("estimated from the longitude");          // the file's zone is not an estimate
  type(fieldInput(container, "longitude"), "22.95");          // Thessaloniki: not UTC−7
  expect(saved[1]).toEqual({ longitude: 22.95, time_zone: 2, time_zone_origin: "estimated" });
  expect(fieldInput(container, "time_zone").value).toBe("2");
});

test("a time zone more than 3 hours from the longitude's is warned about", () => {
  const farZone = { ...TYPED_ATHENS, time_zone: -7 };
  const site = typedSite({ location: { ...farZone, source: "typed", time_zone_origin: "typed" } });
  const container = render({ site, settings: { mode: "time-based", ...farZone }, saved: [] });
  expect(container.textContent).toContain("UTC−7 does not match this longitude. Check the time zone.");
});

test("a time zone within 3 hours of the longitude's has no such warning, Spain's UTC+1 included", () => {
  let container = render({ site: typedSite(), settings: { mode: "time-based", ...TYPED_ATHENS }, saved: [] });
  expect(container.textContent).not.toContain("far from this longitude");
  rendered?.unmount();
  const madrid = { latitude: 40.42, longitude: -3.7, time_zone: 1 };
  container = render({ site: NO_SITE, hasWeatherFile: false, settings: { mode: "time-based", ...madrid }, saved: [] });
  expect(container.textContent).not.toContain("far from this longitude");
});

test("a location partly typed says once, in a muted note, that all three are needed", () => {
  const container = render({ site: NO_SITE, hasWeatherFile: false, settings: { mode: "time-based", latitude: 40.52 }, saved: [] });
  const notes = [...container.querySelectorAll(".setting-note")].filter((note) => note.textContent === "Enter the latitude, the longitude and the time zone.");
  expect(notes).toHaveLength(1);
  expect(notes[0].closest("[data-setting]")!.getAttribute("data-setting")).toBe("time_zone");
});

test("the engine's refusal of a partly typed location draws no error under the three fields; other errors still show", () => {
  const partly = { field: null, message: "any words", code: "location_partly_given", settings: ["latitude", "longitude", "time_zone"] };
  let container = render({ site: NO_SITE, hasWeatherFile: false, settings: { mode: "time-based", latitude: 40.52 }, saved: [], refusedWith: [partly] });
  expect(container.querySelectorAll(".setting-error")).toHaveLength(0);
  for (const name of LOCATION_SETTINGS) expect(fieldInput(container, name).getAttribute("aria-invalid")).not.toBe("true");
  expect(container.textContent).toContain("Enter the latitude, the longitude and the time zone.");
  rendered?.unmount();
  const quarterHours = { field: null, message: "time_zone must be a whole number of quarter hours (0.25)", settings: ["time_zone"] };
  container = render({ site: NO_SITE, hasWeatherFile: false, settings: { mode: "time-based", ...TYPED_ATHENS }, saved: [], refusedWith: [quarterHours] });
  expect(container.querySelector('[data-setting="time_zone"] .setting-error')).not.toBeNull();
});

test("no location, or all three typed, has no such note", () => {
  let container = render({ site: NO_SITE, hasWeatherFile: false, saved: [] });
  expect(container.textContent).not.toContain("all three are needed");
  rendered?.unmount();
  container = render({ site: typedSite(), settings: { mode: "time-based", ...TYPED_ATHENS }, saved: [] });
  expect(container.textContent).not.toContain("all three are needed");
});

test("the estimate the service stored is still marked when the project is opened", () => {
  const site = typedSite({ location: { ...TYPED_ATHENS, source: "typed", time_zone_origin: "estimated" } });
  const container = render({ site, settings: { mode: "time-based", ...TYPED_ATHENS }, saved: [] });
  expect(container.textContent).toContain("estimated from the longitude, check it");
});

test("a typed time zone unlike the weather file's is warned about, with both clocks", () => {
  const site = typedSite({ weatherTimeZone: -7 });
  const container = render({ site, settings: { mode: "time-based", ...TYPED_ATHENS }, saved: [] });
  expect(container.textContent).toContain("The weather file uses UTC−7, but the site's time zone is UTC+2.");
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
  expect(saved).toEqual([{ latitude: 40.5965, longitude: 22.9519, time_zone: 2, time_zone_origin: "estimated" }]);
  expect(fieldInput(container, "latitude").value).toBe("40.5965");
  expect(fieldInput(container, "longitude").value).toBe("22.9519");
});

test("a pair pasted into a Latitude being typed replaces what was typed", () => {
  const saved: Record<string, unknown>[] = [];
  const container = render({ site: NO_SITE, hasWeatherFile: false, saved });
  type(fieldInput(container, "latitude"), "4");
  expect(paste(fieldInput(container, "latitude"), "40.5965, 22.9519")).toBe(true);
  expect(fieldInput(container, "latitude").value).toBe("40.5965");
});

test("a pasted text that is not a pair is left to the field", () => {
  const saved: Record<string, unknown>[] = [];
  const container = render({ site: NO_SITE, hasWeatherFile: false, saved });
  expect(paste(fieldInput(container, "latitude"), "40.5965")).toBe(false);
  expect(saved).toEqual([]);
});
