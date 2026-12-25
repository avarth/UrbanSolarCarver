import { afterEach, expect, test, vi } from "vitest";
import { initialFormState } from "../settings_form/form_state";
import { click, renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { SERVICE_CRITERION_KEYS as CRITERION_KEYS, SERVICE_MODES as MODES, SERVICE_SCHEMA as SCHEMA } from "../api_client/service_data_for_test";
import { ProjectSettingsButton, ProjectSettingsDialog } from "./ProjectSettingsDialog";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const PLAN_WITHIN_BUDGET = { resolution: 62, voxel_size: 1, total_voxels: 238328, extent: 62, budget_voxels: 500000000 };
const form = initialFormState({ schema: SCHEMA, modes: MODES, settings: { mode: "time-based" }, gridPlan: PLAN_WITHIN_BUDGET });
// The window is drawn into the page's body, not into the container.
const dialog = () => document.body.querySelector<HTMLElement>("[role='dialog']");
const field = (setting: string) => dialog()!.querySelector<HTMLElement>(`[data-setting="${setting}"]`);

function renderDialog(overrides: Partial<Parameters<typeof ProjectSettingsDialog>[0]> = {}) {
  const props = { form, stepErrors: [], criterionKeys: CRITERION_KEYS, onChange: () => {}, disabledReason: null, inputRoles: [],
                  onClose: () => {}, ...overrides };
  rendered = renderForTest(<ProjectSettingsDialog {...props} />);
  return props;
}

test("the window shows only the shared settings, with the grid line under Voxel size", () => {
  renderDialog();
  expect(dialog()!.querySelector("h2")!.textContent).toBe("Project settings");
  expect(field("voxel_size")).not.toBeNull();
  // The location, north and the weather file are in Inputs
  for (const ofInputs of ["latitude", "longitude", "time_zone", "north_deg", "weather_file"]) expect(field(ofInputs), ofInputs).toBeNull();
  for (const ofTheCriterion of ["start_month", "time_basis", "sun_steps_per_hour", "rays_per_patch"]) expect(field(ofTheCriterion), ofTheCriterion).toBeNull();
  for (const ofAStep of ["floor_height", "final_mesh_format"]) expect(field(ofAStep), ofAStep).toBeNull();
  expect([...field("voxel_size")!.querySelectorAll(".setting-note")].map((note) => note.textContent))
    .toContain("62 voxels per side, 238 328 in total");
  expect(dialog()!.textContent).not.toContain("These settings apply to every criterion");
});

test("the window is one column: Detail, Context and View settings, then the carving and the heights", () => {
  renderDialog({ carving: <div data-setting="carving_updates_itself" />, heights: <div data-setting="heights" /> });
  expect(dialog()!.querySelectorAll(".project-settings-column")).toHaveLength(0);
  const titles = [...dialog()!.querySelectorAll(".setting-group-title")].map((title) => title.textContent);
  expect(titles).toEqual(["Detail", "Context", "View settings"]);
  const content = dialog()!.querySelector<HTMLElement>(".project-settings")!;
  expect(field("person_height_m")!.textContent).toContain("Person height");
  expect(field("standing_max_slope_deg")!.textContent).toContain("Slope limit");
  const shown = [...content.querySelectorAll<HTMLElement>("[data-setting]")].map((element) => element.dataset.setting);
  expect(shown.indexOf("carving_updates_itself")).toBeGreaterThan(shown.indexOf("voxel_size"));
  expect(shown.indexOf("heights")).toBeGreaterThan(shown.indexOf("carving_updates_itself"));
});

test("the context switch is greyed out with the reason until the project has context or terrain", () => {
  renderDialog();
  expect(field("context_blocks_rays")!.querySelector<HTMLInputElement>("input")!.disabled).toBe(true);
  expect(field("context_blocks_rays")!.textContent).toContain("Add context or terrain in Inputs to use this.");
  rendered!.unmount();
  renderDialog({ inputRoles: ["terrain"] });
  expect(field("context_blocks_rays")!.querySelector<HTMLInputElement>("input")!.disabled).toBe(false);
});

test("a message of the shared settings' save that names no setting is shown in the window", () => {
  renderDialog({ stepErrors: ["Add a weather file to run this mode"] });
  expect(dialog()!.querySelector(".step-error")!.textContent).toBe("Add a weather file to run this mode");
});

test("while a run is in progress the fields wait and say why", () => {
  renderDialog({ disabledReason: "A run is in progress" });
  expect(dialog()!.querySelector(".step-reason")!.textContent).toBe("A run is in progress");
  expect(field("voxel_size")!.querySelector<HTMLInputElement>("input[inputmode]")!.disabled).toBe(true);
});

test("Done and × close the window, which ends with the settings", () => {
  const onClose = vi.fn();
  renderDialog({ onClose });
  expect([...dialog()!.querySelectorAll("button")].map((button) => button.textContent)).not.toContain("Envelope and massing");
  click([...dialog()!.querySelectorAll("button")].find((button) => button.textContent === "Done")!);
  click(dialog()!.querySelector("button[aria-label='Close']")!);
  expect(onClose).toHaveBeenCalledTimes(2);
});

test("the Settings button gives the summary in its tooltip and the ! of a step row while a shared setting is to fix", () => {
  const onOpen = vi.fn();
  rendered = renderForTest(<ProjectSettingsButton summary="0.5 m voxels" settingsToFix={0} open={false} onOpen={onOpen} />);
  const button = rendered.container.querySelector("button")!;
  expect(button.textContent).toBe("Project settings");
  expect(button.title).toBe("0.5 m voxels. Opens the settings shared by all criteria.");
  expect(button.getAttribute("aria-label")).toBeNull();
  expect(button.querySelector(".step-mark-error")).toBeNull();
  click(button);
  expect(onOpen).toHaveBeenCalledOnce();
  rendered.rerender(<ProjectSettingsButton summary="0.5 m voxels" settingsToFix={2} open={false} onOpen={onOpen} />);
  expect(button.querySelector(".step-mark-error")!.textContent).toBe("!");
  expect(button.getAttribute("aria-label")).toBe("Project settings, 2 settings to fix");
});
