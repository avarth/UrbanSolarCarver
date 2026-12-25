// @vitest-environment node
import { expect, test } from "vitest";
import { initialFormState, type FormState } from "../settings_form/form_state";
import { SERVICE_CRITERION_KEYS as CRITERION_KEYS, SERVICE_MODES as MODES, SERVICE_SCHEMA as SCHEMA } from "../api_client/service_data_for_test";
import { settingsToFixByPlace } from "../settings_form/SettingsStep";
import {
  carvingRuleSummary, criterionSettingsSummary, DEFAULT_OPEN_SECTIONS, sectionOfSetting, settingsToFixBySection, testSurfacesSummary,
} from "./section_summaries";

function formFor(settings: Record<string, unknown>): FormState {
  return initialFormState({ schema: SCHEMA, modes: MODES, settings, gridPlan: null });
}

test("the test surfaces in one line: the file's name, two names, a count, or none yet", () => {
  expect(testSurfacesSummary([])).toBe("None yet");
  expect(testSurfacesSummary(["windows.ply"])).toBe("windows.ply");
  expect(testSurfacesSummary(["a.ply", "b.ply"])).toBe("a.ply, b.ply");
  expect(testSurfacesSummary(["a.ply", "b.ply", "c.ply"])).toBe("3 files");
});

test("the settings in one line: the analysis period of a mode that reads one", () => {
  expect(criterionSettingsSummary(formFor({ mode: "time-based" }), CRITERION_KEYS)).toBe("21 Dec, 10 to 14 h");
  expect(criterionSettingsSummary(formFor({ mode: "time-based", start_hour: 7, end_hour: 19 }), CRITERION_KEYS)).toBe("21 Dec, 7 to 19 h");
});

test("the settings in one line of a mode without a period: its starting values, or how many of the criterion's settings changed", () => {
  expect(criterionSettingsSummary(formFor({ mode: "daylight" }), CRITERION_KEYS)).toBe("Defaults");
  // A shared setting is the project settings': it changes nothing here.
  expect(criterionSettingsSummary(formFor({ mode: "daylight", voxel_size: 2 }), CRITERION_KEYS)).toBe("Defaults");
  // A carving setting is the carving rule's.
  expect(criterionSettingsSummary(formFor({ mode: "daylight", max_slope_deg: 45 }), CRITERION_KEYS)).toBe("Defaults");
  // The rays per sky patch are shared (2026-11-09): the project settings'.
  expect(criterionSettingsSummary(formFor({ mode: "daylight", rays_per_patch: 1 }), CRITERION_KEYS)).toBe("Defaults");
  expect(criterionSettingsSummary(formFor({ mode: "view" }), CRITERION_KEYS, ["Sea", "Hills"])).toBe("Sea, Hills");
  expect(criterionSettingsSummary(formFor({ mode: "view" }), CRITERION_KEYS, [])).toBe("Defaults");
  expect(criterionSettingsSummary(formFor({ mode: "daylight" }), CRITERION_KEYS, ["Sea"])).toBe("Defaults");
  expect(criterionSettingsSummary(formFor({ mode: "radiative_cooling", dew_point_celsius: 12 }), CRITERION_KEYS)).toBe("1 setting changed");
  expect(criterionSettingsSummary(formFor({ mode: "radiative_cooling", dew_point_celsius: 12, min_sky_elevation_deg: 10 }), CRITERION_KEYS)).toBe("2 settings changed");
});

test("the carving rule in one line: the performance to keep, a fixed cutoff, a view rule, or the angle rule", () => {
  expect(carvingRuleSummary(formFor({ mode: "daylight", performance_kept: 0.7 }))).toBe("Performance to keep 70\u00a0%");
  expect(carvingRuleSummary(formFor({ mode: "daylight" }))).toBe("Performance to keep 70\u00a0%");                  // the starting value
  expect(carvingRuleSummary(formFor({ mode: "daylight", performance_kept: 0.705 }))).toBe("Performance to keep 70.5\u00a0%");
  expect(carvingRuleSummary(formFor({ mode: "daylight", threshold: { method: "performance_kept", value: 0.8 } }))).toBe("Performance to keep 80\u00a0%");
  expect(carvingRuleSummary(formFor({ mode: "daylight", threshold: { method: "cutoff", value: 0.42 } }))).toBe("Cutoff 0.42");
  expect(carvingRuleSummary(formFor({ mode: "daylight", threshold: { method: "cutoff", value: 0.42 } }), "lx")).toBe("Cutoff 0.42 lx");       // the mode's score unit
  expect(carvingRuleSummary(formFor({ mode: "time-based", threshold: { method: "cutoff", value: 1.5 } }))).toBe("Cutoff 1.5 m²·h");
  expect(carvingRuleSummary(formFor({ mode: "time-based" }))).toBe("Cutoff 0 m²·h");       // unset: the engine cuts at 0
  expect(carvingRuleSummary(formFor({ mode: "tilted_plane" }))).toBe("Removes everything above the planes");
  expect(carvingRuleSummary(formFor({ mode: "view" }))).toBe("Whole view kept");
  expect(carvingRuleSummary(formFor({ mode: "view", view_from_height_m: 0 }))).toBe("Whole view kept");
  expect(carvingRuleSummary(formFor({ mode: "view", view_from_height_m: 12 }))).toBe("Whole view kept from 12\u00a0m up");
  expect(carvingRuleSummary(formFor({ mode: "view", threshold: { method: "view_kept" } }))).toBe("Required view 75\u00a0%");
  expect(carvingRuleSummary(formFor({ mode: "view", threshold: { method: "view_kept" }, view_kept: 0.6 }))).toBe("Required view 60\u00a0%");
  expect(carvingRuleSummary(formFor({ mode: "view", threshold: { method: "cutoff", value: 0.5 } }), "m²")).toBe("Cutoff 0.5\u00a0m²");
  expect(carvingRuleSummary(formFor({ mode: "view", threshold: { method: "performance_kept" } }))).toBe("Set in the config file");       // no rule of its own
});

test("a carving rule stored as a bare number or as a name alone reads as the same rule written out", () => {
  // The spellings the engine accepts in a config written by hand (pydantic_schemas.py, _normalize_threshold): a number is a score cutoff,
  // a name is that rule with the value of its own setting
  const written = (mode: string, threshold: unknown, settings: Record<string, unknown> = {}) => carvingRuleSummary(formFor({ mode, threshold, ...settings }), "lx");
  expect(written("time-based", 5)).toBe(written("time-based", { method: "cutoff", value: 5 }));
  expect(written("time-based", 5)).toContain("Cutoff 5");
  expect(written("daylight", 0.42)).toBe("Cutoff 0.42\u00a0lx");
  expect(written("daylight", "performance_kept", { performance_kept: 0.8 })).toBe("Performance to keep 80\u00a0%");
  expect(written("view", "view_kept", { view_kept: 0.6 })).toBe("Required view 60\u00a0%");
  expect(written("view", "view_from_height", { view_from_height_m: 12 })).toBe("Whole view kept from 12\u00a0m up");
  // As the engine reads a name: whatever its case, spaces around it left out
  expect(written("view", " View_Kept ", { view_kept: 0.6 })).toBe("Required view 60\u00a0%");
});

test("the section that holds a setting: Carving rule for a carving setting, Settings for the others", () => {
  expect(sectionOfSetting("mode")).toBe("settings");
  expect(sectionOfSetting("max_slope_deg")).toBe("carving");
  expect(sectionOfSetting("threshold.value")).toBe("carving");
  expect(sectionOfSetting("start_month")).toBe("settings");
  expect(sectionOfSetting("end_hour")).toBe("settings");
  expect(sectionOfSetting("rays_per_patch")).toBe("settings");
  expect([...DEFAULT_OPEN_SECTIONS].sort()).toEqual(["carving"]);
});

test("the settings to fix by section: the criterion's fields with an error, one field for the six period settings, and the messages that name none", () => {
  const form = { ...formFor({ mode: "time-based" }),
    fieldErrors: { start_month: "bad", end_hour: "bad", max_slope_deg: "too steep", mode: "unknown", voxel_size: "too small" },
    stepErrors: ["Add a weather file to run this mode"] };
  expect(settingsToFixBySection(form, CRITERION_KEYS)).toEqual({ settings: 3, carving: 1 });
  expect(settingsToFixBySection(formFor({ mode: "daylight" }), CRITERION_KEYS)).toEqual({});
  // Counted as the places count them: the mode in Criteria, the shared voxel size in the project settings.
  expect(settingsToFixByPlace({ fieldErrors: {}, stepErrors: [] }, form, CRITERION_KEYS)).toEqual({ criteria: 4, project_settings: 1 });
});

test("an error on the threshold of a weighted criterion is one of its performance to keep: the two count once", () => {
  const form = { ...formFor({ mode: "daylight" }), fieldErrors: { threshold: "removed", performance_kept: "too high" } };
  expect(settingsToFixBySection(form, CRITERION_KEYS)).toEqual({ carving: 1 });
  expect(settingsToFixByPlace(formFor({ mode: "daylight" }), form, CRITERION_KEYS)).toEqual({ criteria: 1 });
});

test("the angle rule's settings in one line: its angle, or one per direction", () => {
  expect(criterionSettingsSummary(formFor({ mode: "tilted_plane", tilted_plane_angle_deg: 60 }), CRITERION_KEYS)).toBe("60\u00a0°");
  expect(criterionSettingsSummary(formFor({ mode: "tilted_plane", tilted_plane_angle_deg: [10, 20, 30, 40, 50, 60, 70, 80] }), CRITERION_KEYS)).toBe("One angle per direction");
});
