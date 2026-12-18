import { expect, test } from "vitest";
import { initialFormState } from "../settings_form/form_state";
import { settingView } from "../settings_form/presentation";
import { CRITERION_KEYS, MODES, SCHEMA } from "../workspace/project_workspace_for_test";
import { criterionWording, settingsInWords } from "./criterion_wording";

const form = initialFormState({ schema: SCHEMA, modes: MODES, settings: { mode: "time-based" }, gridPlan: null });
const entry = (settings: Record<string, unknown>, energyWeighted = false) =>
  ({ id: "1", name: "c", named_by_user: false, colour: "#000000", bypassed: false, settings, energy_weighted: energyWeighted, test_surface_files: [],
     view_look_at: "features" as const });

test("a criterion worded as its card words it: the cutoff with the mode's score unit, the energy-weighted prefix, settings changed", () => {
  const unitOf = (mode: string) => (mode === "daylight" ? "lx" : "");
  expect(criterionWording(form, entry({ mode: "daylight", threshold: { method: "cutoff", value: 0.42 } }), CRITERION_KEYS, unitOf).ruleLine)
    .toBe("Cutoff 0.42\u00a0lx");
  const heating = criterionWording(form, entry({ mode: "benefit" }, true), CRITERION_KEYS, unitOf).settingsLine;
  expect(heating).toMatch(/^Energy-weighted, /);
  expect(criterionWording(form, entry({ mode: "daylight" }), CRITERION_KEYS, unitOf).settingsLine).toBeNull();       // starting values
  const cooling = criterionWording(form, entry({ mode: "radiative_cooling", dew_point_celsius: 12 }), CRITERION_KEYS, unitOf);
  expect(cooling.settingsLine).toBeNull();        // the setting itself is named, not counted
  expect(cooling.changedSettings).toEqual([[settingView("dew_point_celsius", "radiative_cooling").label, "12\u00a0°C"]]);
});

test("the project's settings by name and value; a limit that is not set is left out, FAR has no unit", () => {
  const limited = { ...form, userValues: { ...form.userValues, floor_area_ratio: 2, height_limit: null } };
  expect(settingsInWords(limited, ["floor_area_ratio", "height_limit"])).toEqual([[settingView("floor_area_ratio", "").label, "2"]]);
});
