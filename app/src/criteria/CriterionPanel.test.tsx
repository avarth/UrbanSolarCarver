import { act } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { initialFormState, type FormState } from "../settings_form/form_state";
import { SERVICE_CRITERION_KEYS as CRITERION_KEYS, SERVICE_MODES as MODES, SERVICE_SCHEMA as SCHEMA } from "../api_client/service_data_for_test";
import { click, renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { CriterionPanel, type CriterionPanelProps, type HoursCountedProps } from "./CriterionPanel";
import { usePanelSections } from "./PanelSection";
import { PANEL_SECTIONS, type PanelSectionId } from "./section_summaries";
import type { TypicalBuildingHook } from "./use_typical_building";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

function formFor(mode: string): FormState {
  return initialFormState({ schema: SCHEMA, modes: MODES, settings: { mode }, gridPlan: null });
}

// The tests of the parts read every part of the panel: all four sections open.
function panelProps(overrides: Partial<CriterionPanelProps> = {}): CriterionPanelProps {
  return {
    openSections: new Set(PANEL_SECTIONS), onToggleSection: () => {}, onOpenSections: () => {},
    testSurfaces: [{ name: "windows.ply", triangle_count: 12 }],
    surfaceSets: [{ name: "roofs.ply", triangle_count: 4 }, { name: "windows.ply", triangle_count: 12 }], onToggleTestSurface: async () => null, onOpenSite: () => {},
    form: formFor("time-based"), stepErrors: [], criterionKeys: CRITERION_KEYS, onChange: () => {}, disabledReason: null,
    weatherDropZone: null, carvingRule: <div className="carving-rule-for-test">carving rule</div>,
    ...overrides,
  };
}

const find = (selector: string) => rendered!.container.querySelector<HTMLElement>(selector);
const follows = (earlier: Element, later: Element) => (earlier.compareDocumentPosition(later) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0;

test("the panel holds the test surfaces, the criterion's settings and the carving rule, in that order, and no Run analysis", () => {
  rendered = renderForTest(<CriterionPanel {...panelProps()} />);
  const parts = [find(".surface-set-switches"), find('[data-setting="start_month"]'), find(".carving-rule-for-test")];
  expect(parts.every((part) => part !== null)).toBe(true);
  expect([...rendered.container.querySelectorAll("button")].map((button) => button.textContent)).not.toContain("Run analysis");
  for (let index = 1; index < parts.length; index++) expect(follows(parts[index - 1]!, parts[index]!)).toBe(true);
  // One switch per set of the project, on for the ones the criterion uses
  const switches = [...rendered.container.querySelectorAll<HTMLInputElement>('.surface-set-switches [role="switch"]')];
  expect(switches.map((input) => [input.getAttribute("aria-label"), input.checked])).toEqual([["Use roofs.ply", false], ["Use windows.ply", true]]);
});

const SEA = { id: 3, name: "Sea", colour: "#3d85c6", squares: [[100, 12]] as [number, number][], blocks_sun_and_sky: false };
const PICKS = { features: [SEA], loaded: true, picked: [3], onPick: () => {}, onDraw: () => {}, disabled: false };

test("a view criterion shows the tick list of features in its settings, before the settings of the mode, and no typed region list", () => {
  rendered = renderForTest(<CriterionPanel {...panelProps({ form: formFor("view"), viewFeatures: PICKS })} />);
  const picks = find(".view-feature-picks")!;
  expect(picks.textContent).toContain("Features to keep in view");
  expect(picks.querySelector<HTMLInputElement>('input[type="checkbox"]')!.checked).toBe(true);
  expect(find('[data-setting="view_regions"]')).toBeNull();
  expect(follows(picks, find('[data-setting="protect_hidden_views"]')!)).toBe(true);
});

test("a view criterion chooses where it looks from; its tooltip says the project's numbers", () => {
  const settingsShown = () => [...rendered!.container.querySelectorAll("[data-setting]")].map((field) => field.getAttribute("data-setting"));
  const onChange = vi.fn();
  rendered = renderForTest(<CriterionPanel {...panelProps({ form: formFor("view"), viewFeatures: PICKS, onChange })} />);
  expect(settingsShown()[0]).toBe("viewpoint");                      // before what is looked at
  expect(follows(find('[data-setting="viewpoint"]')!, find(".view-feature-picks")!)).toBe(true);
  expect(settingsShown().filter((name) => ["viewpoint", "person_height_m", "standing_max_slope_deg"].includes(name!))).toEqual(["viewpoint"]);
  click(find('[data-setting="viewpoint"] .setting-info')!);
  expect(find(".setting-tooltip-extra")!.textContent).toBe("Current values: person height 1.5\u00a0m, slope limit 20°. Change them in Project settings, under View settings.");
  const choices = [...rendered.container.querySelectorAll<HTMLButtonElement>('[data-setting="viewpoint"] .segmented-switch button')];
  expect(choices.map((choice) => [choice.textContent, choice.getAttribute("aria-pressed")])).toEqual([["Standing person", "false"], ["Facade or window", "true"]]);
  click(choices[0]);
  expect(onChange).toHaveBeenCalledExactlyOnceWith({ viewpoint: "standing" });
  rendered.unmount();
  const form = formFor("view");
  rendered = renderForTest(<CriterionPanel {...panelProps({ form: { ...form, userValues: { ...form.userValues, person_height_m: 1.7 } }, viewFeatures: PICKS })} />);
  click(find('[data-setting="viewpoint"] .setting-info')!);
  expect(find(".setting-tooltip-extra")!.textContent).toContain("person height 1.7\u00a0m");
});

test("a criterion of another mode shows no tick list", () => {
  rendered = renderForTest(<CriterionPanel {...panelProps({ form: formFor("daylight"), viewFeatures: PICKS })} />);
  expect(find(".view-feature-picks")).toBeNull();
  rendered.unmount();
  rendered = renderForTest(<CriterionPanel {...panelProps({ form: formFor("view") })} />);
  expect(find(".view-feature-picks")).toBeNull();
});

test("the summary of the settings section of a view criterion names the picked features", () => {
  const two = { ...PICKS, features: [SEA, { ...SEA, id: 5, name: "Hills" }, { ...SEA, id: 6, name: "Park" }], picked: [3, 5] };
  rendered = renderForTest(<PanelInStep {...panelProps({ form: formFor("view"), viewFeatures: two })} />);
  expect(find('.panel-section[data-section="settings"] .panel-section-summary')!.textContent).toBe("Sea, Hills");
});

test("a switch of the panel switches the set on or off for the criterion", async () => {
  const onToggleTestSurface = vi.fn(async (_fileName: string, _on: boolean) => null as string | null);
  rendered = renderForTest(<CriterionPanel {...panelProps({ onToggleTestSurface })} />);
  await act(async () => click(find('[aria-label="Use roofs.ply"]')!));
  expect(onToggleTestSurface).toHaveBeenCalledExactlyOnceWith("roofs.ply", true);
});

test("without any set in the project the panel links to Inputs", () => {
  const onOpenSite = vi.fn();
  rendered = renderForTest(<CriterionPanel {...panelProps({ testSurfaces: [], surfaceSets: [], onOpenSite })} />);
  expect(find(".surface-set-note")!.textContent).toContain("The project has no test surfaces yet.");
  click([...rendered.container.querySelectorAll("button")].find((button) => button.textContent === "Open Inputs")!);
  expect(onOpenSite).toHaveBeenCalledOnce();
});

test("the criterion's settings leave out the shared ones, which the project settings show", () => {
  rendered = renderForTest(<CriterionPanel {...panelProps()} />);
  expect(find('[data-setting="start_month"]')).not.toBeNull();
  for (const shared of ["voxel_size", "north_deg", "ray_batch_size", "context_blocks_rays"]) expect(find(`[data-setting="${shared}"]`), shared).toBeNull();
});

test("a mode with no settings of its own shows its mode line and no group: the rays per sky patch are the project's", () => {
  rendered = renderForTest(<CriterionPanel {...panelProps({ form: formFor("daylight") })} />);
  expect([...rendered.container.querySelectorAll(".setting-group-title")].map((title) => title.textContent)).toEqual([]);
  expect([...rendered.container.querySelectorAll(".settings-step .setting-fold")]).toEqual([]);
  expect(find('[data-setting="rays_per_patch"]')).toBeNull();
  expect(rendered.container.querySelector(".mode-step-note")).not.toBeNull();
});

type PanelWithoutSections = Omit<CriterionPanelProps, "openSections" | "onToggleSection" | "onOpenSections">;

/** The panel with the open sections a step keeps (CriteriaStep keeps them with usePanelSections). */
function PanelInStep(props: PanelWithoutSections) {
  return <CriterionPanel {...props} {...usePanelSections(null)} />;
}

const sectionHeader = (id: PanelSectionId) => find(`.panel-section[data-section="${id}"] .panel-section-header`)!;
const sectionSummary = (id: PanelSectionId) => find(`.panel-section[data-section="${id}"] .panel-section-summary`);
const sectionOpen = (id: PanelSectionId) => sectionHeader(id).getAttribute("aria-expanded") === "true";
const isWarning = (element: Element) => element.classList.contains("panel-section-summary-problem");

test("a criterion opens with only Carving rule open; a criterion without test surfaces opens Test surfaces as well", () => {
  rendered = renderForTest(<PanelInStep {...panelProps()} />);
  expect(PANEL_SECTIONS.filter(sectionOpen)).toEqual(["carving"]);
  rendered.unmount();
  rendered = renderForTest(<PanelInStep {...panelProps({ testSurfaces: [] })} />);
  expect(PANEL_SECTIONS.filter(sectionOpen)).toEqual(["test_surfaces", "carving"]);
});

test("the panel shows three sections with carving open", () => {
  rendered = renderForTest(<PanelInStep {...panelProps()} />);
  const headers = [...rendered.container.querySelectorAll<HTMLButtonElement>(".panel-section-header")];
  expect(headers.map((header) => header.querySelector(".panel-section-title")!.textContent)).toEqual(["Test surfaces", "Settings", "Carving rule"]);
  expect(headers.map((header) => header.getAttribute("aria-expanded"))).toEqual(["false", "false", "true"]);
  // An open section's header names its content; a closed section has none.
  expect(document.getElementById(sectionHeader("carving").getAttribute("aria-controls")!)!.querySelector(".carving-rule-for-test")).not.toBeNull();
  expect(sectionHeader("settings").hasAttribute("aria-controls")).toBe(false);
  expect(find('[data-setting="start_month"]')).toBeNull();
  expect(find(".carving-rule-for-test")).not.toBeNull();
  click(sectionHeader("settings"));
  expect(sectionOpen("settings")).toBe(true);
  expect(find('[data-setting="start_month"]')).not.toBeNull();
  click(sectionHeader("carving"));
  expect(sectionOpen("carving")).toBe(false);
  expect(find(".carving-rule-for-test")).toBeNull();
});

test("a closed section shows its summary", () => {
  const daylight = { ...formFor("daylight"), userValues: { performance_kept: 0.7 } };
  rendered = renderForTest(<PanelInStep {...panelProps({ form: daylight })} />);
  expect(sectionSummary("carving")).toBeNull();                       // open: no summary
  expect(sectionSummary("settings")!.textContent).toBe("Defaults");
  click(sectionHeader("carving"));
  expect(sectionSummary("carving")!.textContent).toBe("Performance to keep 70\u00a0%");
  expect(sectionSummary("test_surfaces")!.textContent).toBe("windows.ply");
  expect(sectionHeader("settings").textContent).toBe("SettingsDefaults");      // in the header, after the title
  rendered.unmount();
  const timeBased = { ...formFor("time-based"), userValues: { start_hour: 7, end_hour: 19 } };
  rendered = renderForTest(<PanelInStep {...panelProps({ form: timeBased })} />);
  expect(sectionSummary("settings")!.textContent).toBe("21 Dec, 7 to 19 h");
  expect(isWarning(sectionSummary("settings")!)).toBe(false);
});

test("a criterion without test surfaces opens its test surfaces section; closed, it says none yet in the warning style", () => {
  rendered = renderForTest(<PanelInStep {...panelProps()} />);
  expect(sectionOpen("test_surfaces")).toBe(false);
  expect(isWarning(sectionSummary("test_surfaces")!)).toBe(false);
  rendered.rerender(<PanelInStep {...panelProps({ testSurfaces: [] })} />);       // the last file goes
  expect(sectionOpen("test_surfaces")).toBe(true);
  click(sectionHeader("test_surfaces"));                                         // the user may close it again
  expect(sectionOpen("test_surfaces")).toBe(false);
  expect(sectionSummary("test_surfaces")!.textContent).toBe("None yet");
  expect(isWarning(sectionSummary("test_surfaces")!)).toBe(true);
  expect(sectionSummary("test_surfaces")!.querySelector(".setting-error-icon")).not.toBeNull();       // a warning icon, not the colour alone
  expect(sectionSummary("settings")!.querySelector(".setting-error-icon")).toBeNull();
});

test("a criterion that is off needs no test surfaces: none is no problem, and the section stays as it is", () => {
  rendered = renderForTest(<PanelInStep {...panelProps({ criterionOn: false })} />);
  rendered.rerender(<PanelInStep {...panelProps({ criterionOn: false, testSurfaces: [] })} />);
  expect(sectionOpen("test_surfaces")).toBe(false);
  expect(sectionSummary("test_surfaces")!.textContent).toBe("None yet");
  expect(isWarning(sectionSummary("test_surfaces")!)).toBe(false);
});

test("a criterion that is off needs no weather file: the weather box is no problem, and Settings stays as it is", () => {
  rendered = renderForTest(<PanelInStep {...panelProps({ criterionOn: false })} />);
  rendered.rerender(<PanelInStep {...panelProps({ criterionOn: false, weatherDropZone: <div className="weather-box-for-test" /> })} />);
  expect(sectionOpen("settings")).toBe(false);
  expect(sectionSummary("settings")!.textContent).toBe("21 Dec, 10 to 14\u00a0h");
  expect(isWarning(sectionSummary("settings")!)).toBe(false);
});

test("closed, the carving rule of a criterion that is off reads Off", () => {
  const daylight = { ...formFor("daylight"), userValues: { performance_kept: 0.7 } };
  rendered = renderForTest(<PanelInStep {...panelProps({ form: daylight, criterionOn: false })} />);
  click(sectionHeader("carving"));
  expect(sectionSummary("carving")!.textContent).toBe("Off");
});

test("a closed section with a problem says so to screen readers in its header; one without says nothing more", () => {
  rendered = renderForTest(<PanelInStep {...panelProps({ testSurfaces: [] })} />);
  expect(sectionOpen("test_surfaces")).toBe(true);                               // it opens for the problem
  click(sectionHeader("test_surfaces"));
  expect(sectionHeader("test_surfaces").querySelector(".visually-hidden")!.textContent).toBe("Needs attention");
  expect(sectionHeader("settings").querySelector(".visually-hidden")).toBeNull();
  click(sectionHeader("test_surfaces"));                                         // open: the content shows what to fix
  expect(sectionHeader("test_surfaces").querySelector(".visually-hidden")).toBeNull();
});

test("inside the sections the test surfaces are switches named by their sets, under no heading of their own; the setting groups' titles are h4", () => {
  rendered = renderForTest(<PanelInStep {...panelProps()} />);
  click(sectionHeader("test_surfaces"));
  const switches = find('.panel-section[data-section="test_surfaces"] .surface-set-switches')!;
  expect(switches.querySelector("h3, h4")).toBeNull();
  expect([...switches.querySelectorAll('[role="switch"]')].map((input) => input.getAttribute("aria-label"))).toEqual(["Use roofs.ply", "Use windows.ply"]);
  expect(find(".input-box")).toBeNull();                              // nothing is uploaded here: the sets are added in the Site section
  click(sectionHeader("settings"));
  const groupTitles = [...rendered.container.querySelectorAll(".panel-section .setting-group-title")];
  expect(groupTitles.length).toBeGreaterThan(0);
  expect(groupTitles.every((title) => title.tagName === "H4")).toBe(true);
});

test("a field error of the criterion's save opens the section that holds the field; the weather box and the values reset open Settings", () => {
  rendered = renderForTest(<PanelInStep {...panelProps()} />);
  expect(sectionOpen("settings")).toBe(false);
  rendered.rerender(<PanelInStep {...panelProps({ form: { ...formFor("time-based"), fieldErrors: { end_hour: "Input should be less than 24" } } })} />);
  expect(sectionOpen("settings")).toBe(true);
  click(sectionHeader("settings"));
  expect(sectionSummary("settings")!.textContent).toBe("1 setting to fix");
  expect(isWarning(sectionSummary("settings")!)).toBe(true);
  rendered.unmount();
  rendered = renderForTest(<PanelInStep {...panelProps()} />);
  rendered.rerender(<PanelInStep {...panelProps({ weatherDropZone: <div className="weather-box-for-test" /> })} />);
  expect(sectionOpen("settings")).toBe(true);
  expect(find('.panel-section[data-section="settings"] .weather-box-for-test')).not.toBeNull();
  click(sectionHeader("settings"));
  expect(isWarning(sectionSummary("settings")!)).toBe(true);
  expect(sectionSummary("settings")!.textContent).toBe("Needs a weather file");
  rendered.unmount();
  rendered = renderForTest(<PanelInStep {...panelProps()} />);
  rendered.rerender(<PanelInStep {...panelProps({ form: { ...formFor("time-based"), valuesResetByModeChange: { settings: ["max_slope_deg"], mode: "time-based" } } })} />);
  expect(sectionOpen("settings")).toBe(true);
  expect(find('.panel-section[data-section="settings"] .mode-values-reset')).not.toBeNull();
});

test("a request to open a section (a link to a setting) opens it, once per request", () => {
  function PanelWithRequest(props: PanelWithoutSections & { request: { section: PanelSectionId } | null }) {
    const { request, ...panel } = props;
    return <CriterionPanel {...panel} {...usePanelSections(request)} />;
  }
  rendered = renderForTest(<PanelWithRequest {...panelProps()} request={{ section: "settings" }} />);
  expect(sectionOpen("settings")).toBe(true);                         // also asked for as the step opens
  click(sectionHeader("settings"));
  const request = { section: "settings" as const };
  rendered.rerender(<PanelWithRequest {...panelProps()} request={request} />);
  expect(sectionOpen("settings")).toBe(true);
  expect(find('[data-setting="start_month"]')).not.toBeNull();
  click(sectionHeader("settings"));
  rendered.rerender(<PanelWithRequest {...panelProps()} request={request} />);    // the same request again: done already
  expect(sectionOpen("settings")).toBe(false);
});

// The typical building as the workspace's hook holds it once read: a copy of "Apartment, zone Β", not calculated yet.
const APARTMENT = { room: "average", height: 3, depth: 6, wwr: { ne: 0.4, se: 0.4, sw: 0.4, nw: 0.4 } };
const BUILDING: TypicalBuildingHook = {
  stored: { values: APARTMENT, library_id: "kenak-apartment-b", library_name: "Apartment, zone Β", changed: false, state: "missing" },
  values: APARTMENT, readProblem: null, fieldErrors: {}, problem: null, calculating: false, calculationShare: null, weights: null,
  library: [{ id: "kenak-apartment-b", name: "Apartment, zone Β", group: "Greece, KENAK reference building", read_only: true, source: null, values: APARTMENT }],
  change: () => {}, choose: () => {}, saveToLibrary: () => {}, saveAsNew: async () => null, renameEntry: async () => null, deleteEntry: async () => null,
  calculate: () => {}, readWeights: () => {},
};

function hoursCounted(overrides: Partial<HoursCountedProps> = {}): HoursCountedProps {
  return { energyWeighted: false, onChange: async () => null, building: BUILDING, hasWeatherFile: true, ...overrides };
}

const switchButtons = () => [...rendered!.container.querySelectorAll<HTMLButtonElement>(".hours-counted .segmented-switch button")];

test("the cold period preset belongs to the cold hours rule: Cold hours offers it, Energy-weighted does not", () => {
  const coldPeriod = { kind: "found" as const, dates: { startMonth: 10, startDay: 23, endMonth: 4, endDay: 29 }, baseTemperature: 15 };
  const presetShown = () => [...rendered!.container.querySelectorAll("button")].some((button) => button.textContent!.startsWith("Cold period"));
  rendered = renderForTest(<CriterionPanel {...panelProps({ form: formFor("benefit"), coldPeriod, hoursCounted: hoursCounted() })} />);
  expect(presetShown()).toBe(true);
  rendered.rerender(<CriterionPanel {...panelProps({ form: formFor("benefit"), coldPeriod, hoursCounted: hoursCounted({ energyWeighted: true }) })} />);
  expect(presetShown()).toBe(false);
  expect(rendered.container.textContent).not.toContain("not the typical building");
});

test("in Solar heating, Settings starts with Which hours count: Cold hours shows the balance temperature, Energy-weighted the typical building", async () => {
  const onChange = vi.fn(async () => null);
  rendered = renderForTest(<CriterionPanel {...panelProps({ form: formFor("benefit"), hoursCounted: hoursCounted({ onChange }) })} />);
  const settings = find('.panel-section[data-section="settings"]')!;
  expect(settings.querySelector(".setting-field")!.getAttribute("data-setting")).toBe("energy_weighted");
  expect(switchButtons().map((button) => [button.textContent, button.getAttribute("aria-pressed")])).toEqual([["Cold hours", "true"], ["Energy-weighted", "false"]]);
  expect(find('[data-setting="balance_temperature"]')).not.toBeNull();
  expect(find(".typical-building-box")).toBeNull();
  await act(async () => { switchButtons()[1].dispatchEvent(new MouseEvent("click", { bubbles: true })); });
  expect(onChange).toHaveBeenCalledWith(true);

  rendered.rerender(<CriterionPanel {...panelProps({ form: formFor("benefit"), hoursCounted: hoursCounted({ energyWeighted: true }) })} />);
  expect(find('[data-setting="balance_temperature"]')).toBeNull();
  expect([...find(".typical-building-box")!.querySelectorAll("p")].map((line) => line.textContent))
    .toEqual(["Typical building", "Apartment, zone Β", "Not calculated yet. It is calculated when you run the analysis."]);
  expect(rendered.container.textContent).not.toMatch(/5R1C/);

  // A copy that differs from its entry, calculated: the box says what it was changed from.
  const changed = { ...BUILDING, stored: { ...BUILDING.stored!, changed: true, state: "current" as const } };
  rendered.rerender(<CriterionPanel {...panelProps({ form: formFor("benefit"), hoursCounted: hoursCounted({ energyWeighted: true, building: changed }) })} />);
  expect([...find(".typical-building-box")!.querySelectorAll("p")].map((line) => line.textContent))
    .toEqual(["Typical building", "Changed from Apartment, zone Β", "Calculated"]);

  // A new project: no building yet, and the box asks to choose one.
  const none = { ...BUILDING, values: null, stored: { values: null, library_id: null, library_name: null, changed: false, state: "not_chosen" as const } };
  rendered.rerender(<CriterionPanel {...panelProps({ form: formFor("benefit"), hoursCounted: hoursCounted({ energyWeighted: true, building: none }) })} />);
  expect([...find(".typical-building-box")!.querySelectorAll("p")].map((line) => line.textContent))
    .toEqual(["Typical building", "None chosen", "Choose one from the library to run the analysis."]);
  expect(find(".typical-building-box button")!.textContent).toBe("Choose building");
});

test("Edit building opens the typical building's window; Close ends it and gives the focus back to Edit building", () => {
  rendered = renderForTest(<CriterionPanel {...panelProps({ form: formFor("benefit"), hoursCounted: hoursCounted({ energyWeighted: true }) })} />);
  const edit = [...rendered.container.querySelectorAll<HTMLButtonElement>(".typical-building-box button")].find((button) => button.textContent === "Edit building")!;
  expect(edit.getAttribute("aria-expanded")).toBe("false");
  expect(document.querySelector(".typical-building-sheet")).toBeNull();
  click(edit);
  // The window is drawn into document.body, over the whole app.
  const sheet = document.querySelector<HTMLElement>(".typical-building-sheet")!;
  expect(sheet.closest('[role="dialog"][aria-modal="true"]')).not.toBeNull();
  expect(edit.getAttribute("aria-expanded")).toBe("true");
  expect(edit.getAttribute("aria-controls")).toBe(sheet.id);
  // The sheet is outside the folded sections, so it stays open when Settings is closed.
  expect(sheet.closest(".panel-section")).toBeNull();
  click(document.querySelector<HTMLButtonElement>('[role="dialog"] button[aria-label="Close"]')!);
  expect(document.querySelector(".typical-building-sheet")).toBeNull();
  expect(document.activeElement).toBe(edit);
});

test("another mode has no Which hours count, whatever the criterion says", () => {
  rendered = renderForTest(<CriterionPanel {...panelProps({ form: formFor("time-based"), hoursCounted: hoursCounted({ energyWeighted: true }) })} />);
  expect(find(".hours-counted")).toBeNull();
  expect(find(".typical-building-box")).toBeNull();
});

test("energy-weighted, the Settings summary says so, and the hidden balance temperature is neither summed up nor counted to fix", () => {
  const form = { ...formFor("benefit"), fieldErrors: { balance_offset: "Input should be greater than or equal to 0" } };
  rendered = renderForTest(<CriterionPanel {...panelProps({ form, openSections: new Set(), hoursCounted: hoursCounted({ energyWeighted: true }) })} />);
  expect(sectionSummary("settings")!.textContent).toMatch(/^Energy-weighted, /);
  expect(isWarning(sectionSummary("settings")!)).toBe(false);
  rendered.rerender(<CriterionPanel {...panelProps({ form, openSections: new Set(), hoursCounted: hoursCounted({ energyWeighted: false }) })} />);
  expect(sectionSummary("settings")!.textContent).toBe("1 setting to fix");
});

test("Settings names the mode and says when it is experimental; the values a mode set back are named there", () => {
  rendered = renderForTest(<PanelInStep {...panelProps({ form: { ...formFor("time-based"), valuesResetByModeChange: { settings: ["max_slope_deg"], mode: "time-based" } } })} />);
  expect(find('.panel-section[data-section="settings"]')!.textContent).toContain("Mode: Sun hours");
  expect(find(".mode-values-reset")!.textContent).toBe("Steepest slope of the envelope was reset to its default, because Sun hours cannot use the previous value.");
  expect(rendered.container.textContent).not.toContain("is experimental");
  rendered.rerender(<PanelInStep {...panelProps({ form: formFor("radiative_cooling") })} />);
  expect(rendered.container.textContent).toContain("Night cooling is experimental and assumes horizontal test surfaces.");
  // The service says which modes are experimental, not the mode's name
  rendered.rerender(<PanelInStep {...panelProps({ form: { ...formFor("daylight"), experimentalByMode: { daylight: true } } })} />);
  expect(rendered.container.textContent).toMatch(/is experimental\./);
});

// A Views criterion looks at distant features or at targets (criteria/ViewTargetPicks.tsx)
const TARGET_SETS = [{ name: "roofs.ply", triangle_count: 4, shown_name: "Roofs" }, { name: "windows.ply", triangle_count: 12 }, { name: "church.ply", triangle_count: 40, shown_name: "Church" }];
const LOOKS = { lookAt: "features" as const, onLookAt: () => {}, picked: [] as string[], onPick: () => {} };
const targetSwitches = () => [...rendered!.container.querySelectorAll<HTMLInputElement>('.view-target-picks [role="switch"]')];
const testSurfaceSwitches = () => [...rendered!.container.querySelectorAll<HTMLInputElement>('[data-section="test_surfaces"] [role="switch"]')];

test("a Views criterion has Look at before the rest of its settings, and Distant features shows the tick list of features", () => {
  rendered = renderForTest(<CriterionPanel {...panelProps({ form: formFor("view"), viewFeatures: PICKS, viewTargets: LOOKS, surfaceSets: TARGET_SETS })} />);
  const look = find(".view-look-at")!;
  expect(look.textContent).toContain("View of");
  expect(follows(look, find(".view-feature-picks")!)).toBe(true);
  expect(find(".view-target-picks")).toBeNull();
});

test("Targets shows the tick list of the project's surface sets in place of the features", () => {
  const onLookAt = vi.fn();
  rendered = renderForTest(<CriterionPanel {...panelProps({ form: formFor("view"), viewFeatures: PICKS, surfaceSets: TARGET_SETS,
                                                           viewTargets: { ...LOOKS, lookAt: "targets", onLookAt, picked: ["church.ply"] } })} />);
  expect(find(".view-feature-picks")).toBeNull();
  expect(targetSwitches().map((input) => [input.getAttribute("aria-label"), input.checked])).toEqual([
    ["Keep Roofs in view", false], ["Keep windows.ply in view", false], ["Keep Church in view", true],
  ]);
  const features = [...rendered.container.querySelectorAll<HTMLButtonElement>(".view-look-at button")].find((button) => button.textContent === "Distant features")!;
  click(features);
  expect(onLookAt).toHaveBeenCalledExactlyOnceWith("features");
});

test("a set that is a test surface of the criterion cannot be a target, and the reverse, also while it looks at distant features", () => {
  rendered = renderForTest(<CriterionPanel {...panelProps({ form: formFor("view"), viewFeatures: PICKS, surfaceSets: TARGET_SETS,
                                                           viewTargets: { ...LOOKS, lookAt: "targets", picked: ["church.ply"] } })} />);
  expect(targetSwitches().map((input) => input.disabled)).toEqual([false, true, false]);
  expect(find(".view-target-picks")!.textContent).toContain("Used as a test surface of this criterion");
  expect(testSurfaceSwitches().map((input) => input.disabled)).toEqual([false, false, true]);
  expect(find('[data-section="test_surfaces"]')!.textContent).toContain("Used as a view target of this criterion");
  rendered.unmount();
  rendered = renderForTest(<CriterionPanel {...panelProps({ form: formFor("view"), viewFeatures: PICKS, surfaceSets: TARGET_SETS,
                                                           viewTargets: { ...LOOKS, picked: ["church.ply"] } })} />);
  expect(testSurfaceSwitches().map((input) => input.disabled)).toEqual([false, false, true]);
});

test("a set that is both a test surface and a target (a pick kept while it looked at features) can be switched off in either list", async () => {
  const onToggleTestSurface = vi.fn(async (_fileName: string, _on: boolean) => null as string | null);
  const onPick = vi.fn();
  rendered = renderForTest(<CriterionPanel {...panelProps({ form: formFor("view"), viewFeatures: PICKS, surfaceSets: TARGET_SETS, onToggleTestSurface,
                                                           testSurfaces: [{ name: "church.ply", triangle_count: 40 }],
                                                           viewTargets: { ...LOOKS, lookAt: "targets", picked: ["church.ply"], onPick } })} />);
  const church = (inputs: HTMLInputElement[]) => inputs[2];
  expect([church(testSurfaceSwitches()).checked, church(testSurfaceSwitches()).disabled]).toEqual([true, false]);
  expect([church(targetSwitches()).checked, church(targetSwitches()).disabled]).toEqual([true, false]);
  expect(find('[data-section="test_surfaces"]')!.textContent).toContain("Used as a view target of this criterion");
  expect(find(".view-target-picks")!.textContent).toContain("Used as a test surface of this criterion");
  await act(async () => click(church(testSurfaceSwitches())));
  expect(onToggleTestSurface).toHaveBeenCalledExactlyOnceWith("church.ply", false);
  await act(async () => click(church(targetSwitches())));
  expect(onPick).toHaveBeenCalledExactlyOnceWith([]);
});

test("a criterion of another mode has no Look at and no target reason in its test surfaces", () => {
  rendered = renderForTest(<CriterionPanel {...panelProps({ form: formFor("daylight"), viewFeatures: PICKS, surfaceSets: TARGET_SETS,
                                                           viewTargets: { ...LOOKS, picked: ["church.ply"] } })} />);
  expect(find(".view-look-at")).toBeNull();
  expect(testSurfaceSwitches().every((input) => !input.disabled)).toBe(true);
});

test("looking at targets, the summary of the settings section names the picked sets", () => {
  rendered = renderForTest(<PanelInStep {...panelProps({ form: formFor("view"), viewFeatures: PICKS, surfaceSets: TARGET_SETS,
                                                         viewTargets: { ...LOOKS, lookAt: "targets", picked: ["church.ply", "roofs.ply"] } })} />);
  expect(find('.panel-section[data-section="settings"] .panel-section-summary')!.textContent).toBe("Roofs, Church");
});
