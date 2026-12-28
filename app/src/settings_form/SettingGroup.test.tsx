import { DialogFrame } from "../common/dialogs";
import { readFileSync } from "node:fs";
import { act, useReducer } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { SERVICE_SCHEMA, serviceModes } from "../api_client/service_data_for_test";
import { addStyleSheetForTest, click, press, renderForTest, type, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { formReducer, initialFormState, type FormState } from "./form_state";
import { settingsForStep } from "./presentation";
import { SettingField } from "./SettingField";
import { SettingGroup } from "./SettingGroup";
import { SettingToFocusContext } from "./setting_to_focus";

// The service's schema, with an automatic slope limit of the test's own (60, where the engine says 75), so a test sees SettingField
// take it from the schema and not from a number it knows.
const SCHEMA = {
  ...SERVICE_SCHEMA,
  properties: { ...SERVICE_SCHEMA.properties,
    max_slope_deg: { ...SERVICE_SCHEMA.properties.max_slope_deg, automatic_value: 60 } },
};

const MODES = serviceModes("time-based", "daylight", "tilted_plane", "view");

const GRID_PLAN = { resolution: 62, voxel_size: 1, total_voxels: 238328, extent: 62, budget_voxels: 500000000 };

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

function formFor(mode: string, settings: Record<string, unknown> = {}): FormState {
  return initialFormState({ schema: SCHEMA, modes: MODES, settings: { mode, ...settings }, gridPlan: GRID_PLAN });
}

function viewOf(step: Parameters<typeof settingsForStep>[0], mode: string, name: string) {
  const views = settingsForStep(step, mode).flatMap((group) => [...group.essential, ...group.folded]);
  return views.find((view) => view.name === name)!;
}

test("the tooltip opens on hover, focus and click, closes with Escape, and gives the config name, default and grid", () => {
  rendered = renderForTest(<SettingField view={viewOf("settings", "daylight", "voxel_size")} form={formFor("daylight")} onChange={() => {}} />);
  const infoButton = rendered.container.querySelector<HTMLButtonElement>("button.setting-info")!;
  expect(infoButton.getAttribute("aria-expanded")).toBe("false");
  expect(rendered.container.querySelector("[role='tooltip']")).toBeNull();

  act(() => { infoButton.dispatchEvent(new MouseEvent("mouseover", { bubbles: true })); });
  const tooltip = rendered.container.querySelector("[role='tooltip']")!;
  expect(tooltip.textContent).toContain("Edge length of the cubes (voxels) into which the volume is divided.");
  expect(tooltip.textContent).toContain("Config name: voxel_size, default 1.0\u00a0m");
  expect(tooltip.querySelector("code")!.textContent).toBe("voxel_size");
  expect(tooltip.textContent).toContain("62 voxels per side, 238\u202f328 in total");
  expect(infoButton.getAttribute("aria-expanded")).toBe("true");
  press(infoButton, "Escape");
  expect(rendered.container.querySelector("[role='tooltip']")).toBeNull();

  act(() => { infoButton.dispatchEvent(new MouseEvent("mouseout", { bubbles: true })); });
  act(() => infoButton.focus());
  expect(rendered.container.querySelector("[role='tooltip']")).not.toBeNull();
  act(() => infoButton.blur());
  expect(rendered.container.querySelector("[role='tooltip']")).toBeNull();
  click(infoButton);
  expect(rendered.container.querySelector("[role='tooltip']")).not.toBeNull();
  click(infoButton);
  expect(rendered.container.querySelector("[role='tooltip']")).toBeNull();
});

test("a field has its label, its unit, and its value in the unit shown", () => {
  const onChange = vi.fn();
  rendered = renderForTest(<SettingField view={viewOf("carving", "daylight", "performance_kept")} form={formFor("daylight")} onChange={onChange} />);
  expect(rendered.container.textContent).toContain("Performance to keep");
  expect(rendered.container.textContent).toContain("%");
  const numberField = rendered.container.querySelector<HTMLInputElement>("input[inputmode]")!;
  expect(numberField.value).toBe("70");
  expect(rendered.container.querySelector<HTMLInputElement>("input[type='range']")!.value).toBe("70");
  type(numberField, "30");
  expect(onChange).toHaveBeenLastCalledWith({ performance_kept: 0.3 });
});

test("the analysis period is one widget that changes the six period settings", () => {
  const onChange = vi.fn();
  rendered = renderForTest(<SettingField view={viewOf("settings", "time-based", "start_month")} form={formFor("time-based")} onChange={onChange} />);
  expect(rendered.container.textContent).toContain("Analysis period");
  // A date handle moves the start date; a preset sets both dates.
  const startDate = rendered.container.querySelector<HTMLElement>("[role='slider'][aria-label='Start date']")!;
  press(startDate, "ArrowLeft");
  expect(onChange).toHaveBeenLastCalledWith({ start_day: 20 });
  click([...rendered.container.querySelectorAll(".period-preset")].find((button) => button.textContent === "Whole year")!);
  expect(onChange).toHaveBeenLastCalledWith({ start_month: 1, start_day: 1, end_day: 31 });      // the end month is December already
});

test("the plane angle takes one value or one per compass direction", () => {
  const onChange = vi.fn();
  rendered = renderForTest(<SettingField view={viewOf("settings", "tilted_plane", "tilted_plane_angle_deg")} form={formFor("tilted_plane")} onChange={onChange} />);
  expect(rendered.container.querySelector<HTMLInputElement>("input[inputmode]")!.value).toBe("45");
  click(rendered.container.querySelector("input[type='radio'][value='per_direction']")!);
  expect(onChange).toHaveBeenLastCalledWith({ tilted_plane_angle_deg: [45, 45, 45, 45, 45, 45, 45, 45] });
});

test("the shadow tolerated number sets a cutoff, and in the weighted modes the carving rule is named, not chosen", () => {
  const onChange = vi.fn();
  rendered = renderForTest(<SettingField view={viewOf("carving", "time-based", "threshold")} form={formFor("time-based")} onChange={onChange} />);
  expect(rendered.container.textContent).toContain("Shade allowed per voxel");
  type(rendered.container.querySelector<HTMLInputElement>("input[inputmode]")!, "5");
  expect(onChange).toHaveBeenLastCalledWith({ threshold: { method: "cutoff", value: 5 } });
  rendered.unmount();
  for (const [mode, threshold, shown] of [["daylight", null, "Performance to keep"], ["view", null, "Whole view"], ["view", { method: "view_kept" }, "Share of the view"],
                                          ["daylight", { method: "cutoff", value: 1.5 }, "Cutoff 1.5"]] as const) {
    rendered = renderForTest(<SettingField view={viewOf("carving", mode, "threshold")} form={{ ...formFor(mode), userValues: { threshold } }} onChange={onChange} />);
    expect(rendered.container.textContent).toContain("Carving rule");
    expect(rendered.container.querySelector("output")!.textContent).toBe(shown);
    rendered.unmount();
  }
  rendered = null;
});

test("a group folds its other settings under a link-styled button named after the group", () => {
  const [group] = settingsForStep("carving", "time-based");
  rendered = renderForTest(<SettingGroup group={group} form={formFor("time-based")} onChange={() => {}} />);
  expect(rendered.container.querySelector(".setting-group-title")!.textContent).toBe("How much to carve");
  const foldButton = rendered.container.querySelector<HTMLButtonElement>("button.setting-fold")!;
  expect(foldButton.textContent).toBe("More carving settings");
  expect(foldButton.getAttribute("aria-expanded")).toBe("false");
  expect(rendered.container.textContent).not.toContain("Remove everything above a carved voxel");
  click(foldButton);
  expect(foldButton.getAttribute("aria-expanded")).toBe("true");
  expect(rendered.container.textContent).toContain("Remove everything above a carved voxel");
});

test("a group without essential settings is one fold titled with the group name", () => {
  const [carving] = settingsForStep("carving", "tilted_plane");      // the angle rule has no threshold
  rendered = renderForTest(<SettingGroup group={carving} form={formFor("tilted_plane")} onChange={() => {}} />);
  expect(rendered.container.querySelector(".setting-group-title")).toBeNull();
  expect(rendered.container.querySelector("button.setting-fold")!.textContent).toBe("How much to carve");
});

test("the building massing sliders each take a row of their own, as in every other group", () => {
  const [, , massing] = settingsForStep("develop", "daylight");
  rendered = renderForTest(<SettingGroup group={massing} form={formFor("daylight")} onChange={() => {}} />);
  const essentials = rendered.container.querySelector(".setting-group-essential")!;
  expect(essentials.querySelectorAll(":scope > .setting-field input[type='range']")).toHaveLength(3);
});

test("a field error is shown under its field, and opens the fold that holds it", () => {
  let form = formFor("time-based");
  form = formReducer(form, { type: "save_rejected", reply: { field_errors: [{ field: "max_slope_deg", message: "Input should be less than or equal to 90" }], grid_plan: null } });
  const [group] = settingsForStep("carving", "time-based");
  rendered = renderForTest(<SettingGroup group={group} form={form} onChange={() => {}} />);
  const error = rendered.container.querySelector(".setting-error")!;
  expect(error.textContent).toContain("Input should be less than or equal to 90");
  // The slider and the number field of that setting, and nothing else.
  const invalidFields = [...rendered.container.querySelectorAll<HTMLInputElement>("input[aria-invalid='true']")];
  expect(invalidFields.map((field) => field.type)).toEqual(["range", "text"]);
  expect(invalidFields.every((field) => field.closest("[data-setting='max_slope_deg']") !== null)).toBe(true);
  expect(invalidFields.every((field) => field.getAttribute("aria-describedby")!.includes(error.id))).toBe(true);
  expect(rendered.container.querySelector("button.setting-fold")!.getAttribute("aria-expanded")).toBe("true");
});

test("a link to a setting in a closed fold opens it, also when the group is first drawn for the link; one to a setting elsewhere does not", () => {
  const [group] = settingsForStep("carving", "time-based");
  const view = (request: { name: string } | null) => (
    <SettingToFocusContext.Provider value={request}>
      <SettingGroup group={group} form={formFor("time-based")} onChange={() => {}} />
    </SettingToFocusContext.Provider>
  );
  const unfolded = () => rendered!.container.querySelector("button.setting-fold")!.getAttribute("aria-expanded");
  rendered = renderForTest(view(null));
  expect(unfolded()).toBe("false");
  rendered.rerender(view({ name: "voxel_size" }));                      // not in this fold
  expect(unfolded()).toBe("false");
  rendered.rerender(view({ name: "max_slope_deg" }));
  expect(unfolded()).toBe("true");
  expect(rendered.container.querySelector('[data-setting="max_slope_deg"]')).not.toBeNull();
  rendered.unmount();
  rendered = renderForTest(view({ name: "max_slope_deg" }));            // drawn in the render that asks (its section opens for the link)
  expect(unfolded()).toBe("true");
});

test("an optional number left empty is sent as unset", () => {
  const onChange = vi.fn();
  let form = formFor("daylight");
  form = formReducer(form, { type: "values_changed", values: { score_smoothing: 1.2 } });
  rendered = renderForTest(<SettingField view={viewOf("carving", "daylight", "score_smoothing")} form={form} onChange={onChange} />);
  const field = rendered.container.querySelector<HTMLInputElement>("input[inputmode]")!;
  expect(field.value).toBe("1.2");
  type(field, "");
  expect(onChange).toHaveBeenLastCalledWith({ score_smoothing: null });
});

test("the settings form styles take every colour from the tokens", () => {
  const formCss = readFileSync("src/settings_form/settings_form.css", "utf8");
  expect(formCss).not.toMatch(/#[0-9a-f]{3,6}\b|rgb\(/i);
  expect(formCss).toMatch(/\.setting-info\[aria-expanded="true"\]\s*{[^}]*background: var\(--colour-accent-soft\)/);
  expect(formCss).toMatch(/\.setting-group-title\s*{[^}]*font-size: var\(--text-secondary\);[^}]*font-weight: 600;[^}]*color: var\(--colour-muted\)/);
});

// The chevron is drawn by ::before, whose computed style jsdom does not give: its turn is for a check in a browser.
test("a group's fold is a header in the ink colour, as the panel's sections, not an underlined link", () => {
  const [group] = settingsForStep("carving", "time-based");
  const removeStyles = [addStyleSheetForTest("src/theme/tokens.css"), addStyleSheetForTest("src/settings_form/settings_form.css")];
  try {
    rendered = renderForTest(<SettingGroup group={group} form={formFor("time-based")} onChange={() => {}} />);
    const fold = getComputedStyle(rendered.container.querySelector("button.setting-fold")!);
    expect(fold.textDecorationLine).not.toBe("underline");
    expect(fold.color).toBe("var(--colour-ink)");
  } finally {
    removeStyles.forEach((remove) => remove());
  }
});

test("an invalid field is marked without the outline, which stays the focus mark", () => {
  const formCss = readFileSync("src/settings_form/settings_form.css", "utf8");
  const invalidRules = formCss.match(/[^}]*\[aria-invalid="true"\][^{]*{[^}]*}/g)!;
  expect(invalidRules.length).toBeGreaterThan(0);
  for (const rule of invalidRules) {
    expect(rule).not.toMatch(/outline(-offset)?\s*:/);
    expect(rule).toMatch(/box-shadow:[^;]*var\(--colour-error\)/);
  }
  // Nothing in the form replaces the focus outline of tokens.css, the handles of the strips included.
  expect(formCss).not.toMatch(/outline\s*:/);
});

test("the tooltip stays open while the pointer moves from the i onto it, over a strip across the gap", () => {
  rendered = renderForTest(<SettingField view={viewOf("settings", "daylight", "voxel_size")} form={formFor("daylight")} onChange={() => {}} />);
  const infoButton = rendered.container.querySelector<HTMLButtonElement>("button.setting-info")!;
  act(() => { infoButton.dispatchEvent(new MouseEvent("mouseover", { bubbles: true })); });
  const tooltip = rendered.container.querySelector("[role='tooltip']")!;
  act(() => { infoButton.dispatchEvent(new MouseEvent("mouseout", { bubbles: true, relatedTarget: tooltip })); });
  act(() => { tooltip.dispatchEvent(new MouseEvent("mouseover", { bubbles: true, relatedTarget: infoButton })); });
  expect(rendered.container.querySelector("[role='tooltip']")).not.toBeNull();
  act(() => { tooltip.dispatchEvent(new MouseEvent("mouseout", { bubbles: true, relatedTarget: document.body })); });
  expect(rendered.container.querySelector("[role='tooltip']")).toBeNull();
  const formCss = readFileSync("src/settings_form/settings_form.css", "utf8");
  expect(formCss).toMatch(/\.setting-tooltip::after\s*{[^}]*top: var\(--setting-tooltip-bridge-top, -9px\);[^}]*height: 9px;/);
});

test("a tooltip opened by a click closes when the pointer presses elsewhere", () => {
  rendered = renderForTest(<SettingField view={viewOf("settings", "daylight", "voxel_size")} form={formFor("daylight")} onChange={() => {}} />);
  const infoButton = rendered.container.querySelector<HTMLButtonElement>("button.setting-info")!;
  click(infoButton);
  act(() => { rendered!.container.querySelector("[role='tooltip']")!.dispatchEvent(new Event("pointerdown", { bubbles: true })); });
  expect(rendered.container.querySelector("[role='tooltip']")).not.toBeNull();      // a press on the tooltip itself keeps it
  act(() => { document.body.dispatchEvent(new Event("pointerdown", { bubbles: true })); });
  expect(rendered.container.querySelector("[role='tooltip']")).toBeNull();
});

test("a count shows what it counts beside the value and after the default: Smoothing passes, Rays per batch", () => {
  rendered = renderForTest(<SettingField view={viewOf("envelope_and_massing", "daylight", "smooth_iters")} form={formFor("daylight")} onChange={() => {}} />);
  expect(rendered.container.querySelector(".setting-unit")!.textContent).toBe("passes");
  click(rendered.container.querySelector("button.setting-info")!);
  expect(rendered.container.querySelector("[role='tooltip']")!.textContent).toContain("Config name: smooth_iters, default 2\u00a0passes");
  rendered.unmount();
  rendered = renderForTest(<SettingField view={viewOf("settings", "daylight", "ray_batch_size")} form={formFor("daylight")} onChange={() => {}} />);
  expect(rendered.container.querySelector(".setting-unit")!.textContent).toBe("rays");
});

test("Drop pieces smaller than is shown and typed in m³ at the voxel size the form shows, and stored in voxels", () => {
  const onChange = vi.fn();
  rendered = renderForTest(<SettingField view={viewOf("envelope_and_massing", "daylight", "min_voxels")} form={formFor("daylight", { voxel_size: 0.5 })}
                                         onChange={onChange} />);
  const field = rendered.container.querySelector<HTMLInputElement>("input[inputmode]")!;
  expect(field.value).toBe("37.5");                                        // 300 voxels of 0.125 m³
  expect(rendered.container.querySelector(".setting-unit")!.textContent).toBe("m³");
  type(field, "40.2");                                                     // a decimal is taken: it is a volume
  expect(onChange).toHaveBeenLastCalledWith({ min_voxels: 322 });
  click(rendered.container.querySelector("button.setting-info")!);
  expect(rendered.container.querySelector("[role='tooltip']")!.textContent).toContain("default 37.5\u00a0m³");
});

test("Sun positions per hour offers the choices of the schema", () => {
  const start = formFor("time-based"), { sun_steps_per_hour } = start.schemaProperties;
  const schemaProperties = { ...start.schemaProperties, sun_steps_per_hour: { ...sun_steps_per_hour, enum: [1, 4, 12] } };
  rendered = renderForTest(<SettingField view={viewOf("settings", "time-based", "sun_steps_per_hour")} form={{ ...start, schemaProperties }} onChange={() => {}} />);
  expect([...rendered.container.querySelectorAll("option")].map((option) => option.value)).toEqual(["1", "4", "12"]);
});

test("Sun positions per hour says per hour in each choice", () => {
  rendered = renderForTest(<SettingField view={viewOf("settings", "time-based", "sun_steps_per_hour")} form={formFor("time-based")} onChange={() => {}} />);
  const options = [...rendered.container.querySelectorAll("option")].map((option) => option.textContent);
  expect(options.slice(0, 2)).toEqual(["1 per hour", "2 per hour (every 30 minutes)"]);
  expect(options).toContain("12 per hour (every 5 minutes)");
  expect(options.at(-1)).toBe("60 per hour (every minute)");
});

test("Time offers standard, daylight saving and solar time, sends the engine's value and names time_basis in its tooltip", () => {
  const onChange = vi.fn();
  rendered = renderForTest(<SettingField view={viewOf("settings", "time-based", "time_basis")} form={formFor("time-based")} onChange={onChange} />);
  const select = rendered.container.querySelector("select")!;
  expect([...select.querySelectorAll("option")].map((option) => option.textContent)).toEqual(["Standard time", "Daylight saving time", "Solar time"]);
  expect(select.value).toBe("standard");
  type(select, "daylight_saving");
  expect(onChange).toHaveBeenCalledWith({ time_basis: "daylight_saving" });
  type(select, "solar");
  expect(onChange).toHaveBeenCalledWith({ time_basis: "solar" });
  const infoButton = rendered.container.querySelector<HTMLButtonElement>("button.setting-info")!;
  act(() => { infoButton.dispatchEvent(new MouseEvent("mouseover", { bubbles: true })); });
  expect(rendered.container.querySelector("[role='tooltip']")!.textContent).toContain("Config name: time_basis, default Standard time");
});

test("a number outside the engine's range is refused in the field, with a message, and never reaches the form", () => {
  const onChange = vi.fn();
  const form = initialFormState({
    schema: SCHEMA, modes: MODES, settings: { mode: "daylight" }, gridPlan: GRID_PLAN });
  const fieldOf = (step: Parameters<typeof settingsForStep>[0], name: string) => {
    rendered?.unmount();
    rendered = renderForTest(<SettingField view={viewOf(step, "daylight", name)} form={form} onChange={onChange} />);
    return rendered.container.querySelector<HTMLInputElement>("input[inputmode]")!;
  };
  const message = () => rendered!.container.querySelector(".setting-error")?.textContent ?? null;

  let field = fieldOf("carving", "max_slope_deg");
  type(field, "0");
  expect(onChange).not.toHaveBeenCalled();
  expect(message()).toBe("Use a number above 0, up to 90.");
  expect(field.getAttribute("aria-invalid")).toBe("true");
  expect(field.getAttribute("aria-describedby")).toBe(rendered!.container.querySelector(".setting-error")!.id);
  type(field, "91");
  expect(onChange).not.toHaveBeenCalled();
  type(field, "45");
  expect(onChange).toHaveBeenLastCalledWith({ max_slope_deg: 45 });
  expect(message()).toBeNull();

  field = fieldOf("settings", "north_deg");
  type(field, "360");
  expect(message()).toBe("Use 0 or more, below 360.");
  type(field, "-1");
  expect(message()).toBe("Use 0 or more, below 360.");
  // Leaving the field shows the value the form holds again, and the message says why the typed one was not taken.
  act(() => field.dispatchEvent(new FocusEvent("focusout", { bubbles: true })));
  expect(field.value).toBe("0");
  expect(message()).toBe("Use 0 or more, below 360.");
  type(field, "359.5");
  expect(onChange).toHaveBeenLastCalledWith({ north_deg: 359.5 });
  expect(message()).toBeNull();

  field = fieldOf("carving", "carve_above_min_consecutive");
  type(field, "2.5");
  expect(message()).toBe("Use a whole number.");
  type(field, "0");
  expect(message()).toBe("Use 1 or more.");
  expect(onChange).toHaveBeenCalledTimes(2);
});

test("a share shown in percent keeps the engine's bounds: 0 is refused where the share must be above 0", () => {
  // Develop, Site coverage: the engine takes a share above 0, up to 1 (pydantic_schemas.py, site_coverage)
  const onChange = vi.fn();
  rendered = renderForTest(<SettingField view={viewOf("develop", "daylight", "site_coverage")} form={formFor("daylight")} onChange={onChange} />);
  const field = rendered.container.querySelector<HTMLInputElement>("input[inputmode]")!;
  const message = () => rendered!.container.querySelector(".setting-error")?.textContent ?? null;
  type(field, "0");
  expect(onChange).not.toHaveBeenCalled();
  expect(message()).toBe("Use a number above 0, up to 100.");
  type(field, "101");
  expect(onChange).not.toHaveBeenCalled();
  type(field, "60");
  expect(onChange).toHaveBeenLastCalledWith({ site_coverage: 0.6 });
  expect(message()).toBeNull();
  type(field, "100");
  expect(onChange).toHaveBeenLastCalledWith({ site_coverage: 1 });
  rendered.unmount();
  // A share that may be 0 takes it: Overhang allowed per module
  rendered = renderForTest(<SettingField view={viewOf("develop", "daylight", "plate_tolerance")} form={formFor("daylight", { plate_tolerance: 0.2 })} onChange={onChange} />);
  type(rendered.container.querySelector<HTMLInputElement>("input[inputmode]")!, "0");
  expect(onChange).toHaveBeenLastCalledWith({ plate_tolerance: 0 });
});

test("a setting whose empty value is automatic shows 'automatic' in the empty field, 'off' where empty means off, and says in its tooltip what empty does in the mode", () => {
  const tooltipOf = (mode: string, placeholder = "automatic") => {
    rendered?.unmount();
    rendered = renderForTest(<SettingField view={viewOf("carving", mode, "max_slope_deg")} form={formFor(mode)} onChange={() => {}} />);
    expect(rendered.container.querySelector<HTMLInputElement>("input[inputmode]")!.placeholder).toBe(placeholder);
    click(rendered.container.querySelector("button.setting-info")!);
    return rendered.container.querySelector("[role='tooltip']")!.textContent;
  };
  expect(tooltipOf("daylight")).toContain("If empty in Daylight: 60 °.");
  expect(tooltipOf("time-based", "off")).toContain("If empty in Sun hours: off.");
  expect(tooltipOf("tilted_plane", "off")).toContain("If empty in Angle rule: off.");
  // A setting with a value of its own shows no placeholder.
  rendered?.unmount();
  rendered = renderForTest(<SettingField view={viewOf("settings", "daylight", "voxel_size")} form={formFor("daylight")} onChange={() => {}} />);
  expect(rendered.container.querySelector<HTMLInputElement>("input[inputmode]")!.placeholder).toBe("");
});

/** Types *text* one character at a time, as a keyboard does. */
function typeKeys(field: HTMLInputElement, text: string): void {
  type(field, "");
  for (let length = 1; length <= text.length; length++) type(field, text.slice(0, length));
}

test("a number typed past its bound keystroke by keystroke leaves the value the field had before, not the part typed in range", () => {
  // The form behind the field, as the app holds it: every change the field passes on is the value the next save sends.
  function NorthField() {
    const [form, dispatch] = useReducer(formReducer, initialFormState({
      schema: SCHEMA, modes: MODES, settings: { mode: "daylight", north_deg: 20 }, gridPlan: GRID_PLAN }));
    latestNorth = form.userValues.north_deg;
    return <SettingField view={viewOf("settings", "daylight", "north_deg")} form={form} onChange={(values) => dispatch({ type: "values_changed", values })} />;
  }
  let latestNorth: unknown;
  rendered = renderForTest(<NorthField />);
  const field = rendered.container.querySelector<HTMLInputElement>("input[inputmode]")!;
  act(() => field.focus());
  typeKeys(field, "360");
  expect(latestNorth).toBe(20);
  expect(rendered.container.querySelector(".setting-error")!.textContent).toBe("Use 0 or more, below 360.");
  act(() => field.dispatchEvent(new FocusEvent("focusout", { bubbles: true })));
  expect(field.value).toBe("20");
  // A later edit starts from the value then: 45 is taken.
  typeKeys(field, "45");
  expect(latestNorth).toBe(45);
  expect(rendered.container.querySelector(".setting-error")).toBeNull();
});

test("the message of a refused number goes when the value changes from elsewhere", () => {
  const form = formFor("daylight");
  const view = viewOf("carving", "daylight", "max_slope_deg");
  const schemaForm = { ...form, schemaProperties: { ...form.schemaProperties,
    max_slope_deg: { anyOf: [{ type: "number", exclusiveMinimum: 0, maximum: 90 }, { type: "null" }], default: null } } } as FormState;
  rendered = renderForTest(<SettingField view={view} form={schemaForm} onChange={() => {}} />);
  const field = rendered.container.querySelector<HTMLInputElement>("input[inputmode]")!;
  typeKeys(field, "0");
  act(() => field.dispatchEvent(new FocusEvent("focusout", { bubbles: true })));
  expect(rendered.container.querySelector(".setting-error")).not.toBeNull();
  rendered.rerender(<SettingField view={view} form={formReducer(schemaForm, { type: "values_changed", values: { max_slope_deg: 30 } })} onChange={() => {}} />);
  expect(rendered.container.querySelector(".setting-error")).toBeNull();
});

test("Escape inside a dialog closes the tooltip and leaves the dialog open", () => {
  const onClose = vi.fn();
  rendered = renderForTest(
    <DialogFrame title="Window" busy={false} onClose={onClose}>
      <SettingField view={viewOf("settings", "daylight", "voxel_size")} form={formFor("daylight")} onChange={() => {}} />
    </DialogFrame>);
  const infoButton = rendered.container.querySelector<HTMLButtonElement>("button.setting-info")!;
  act(() => { infoButton.dispatchEvent(new MouseEvent("mouseover", { bubbles: true })); });
  expect(rendered.container.querySelector("[role='tooltip']")).not.toBeNull();
  press(infoButton, "Escape");
  expect(rendered.container.querySelector("[role='tooltip']")).toBeNull();
  expect(onClose).not.toHaveBeenCalled();
  press(infoButton, "Escape");
  expect(onClose).toHaveBeenCalledOnce();
});

test("a setting is not drawn while the switch it needs is off", () => {
  const group = { title: "Envelope", essential: [viewOf("envelope_and_massing", "daylight", "apply_smoothing")],
                  folded: [viewOf("envelope_and_massing", "daylight", "smooth_iters")], foldLabel: "More" };
  const form = { ...formFor("daylight"), userValues: { apply_smoothing: false } };
  rendered = renderForTest(<SettingGroup group={group} form={form} onChange={() => {}} disabled={false} />);
  expect(rendered.container.querySelector(".setting-fold")).toBeNull();     // nothing to unfold
  rendered.rerender(<SettingGroup group={group} form={{ ...form, userValues: { apply_smoothing: true } }} onChange={() => {}} disabled={false} />);
  click(rendered.container.querySelector<HTMLButtonElement>(".setting-fold")!);
  expect(rendered.container.querySelector('[data-setting="smooth_iters"]')).not.toBeNull();
});

test("Floors rest on floors below is a switch: on is supported, off is free", () => {
  const onChange = vi.fn();
  rendered = renderForTest(<SettingField view={viewOf("develop", "daylight", "plate_stacking")} form={formFor("daylight")} onChange={onChange} />);
  const floors = rendered.container.querySelector<HTMLInputElement>("input[role='switch']")!;
  expect(floors.checked).toBe(true);
  click(floors);
  expect(onChange).toHaveBeenCalledExactlyOnceWith({ plate_stacking: "free" });
});

function modeSpecificText(mode: string, form: FormState = formFor(mode)): string {
  const groups = settingsForStep("settings", mode).filter((group) => group.title === "Mode specific");
  rendered = renderForTest(<>{groups.map((group) => <SettingGroup key={group.title} group={group} form={form} onChange={() => {}} />)}</>);
  const text = rendered.container.textContent!;
  return text;
}

test("a view form shows the switch that protects hidden views and no typed regions, a daylight form no switch", () => {
  const view = modeSpecificText("view");
  expect(view).toContain("Protect hidden views");
  expect(view).not.toContain("View regions");
  expect(rendered!.container.querySelector("[data-setting='view_regions']")).toBeNull();
  expect(rendered!.container.querySelector("input[type='checkbox'][role='switch']")).not.toBeNull();
  rendered!.unmount();
  const daylight = modeSpecificText("daylight");
  expect(daylight).not.toContain("Protect hidden views");
});

