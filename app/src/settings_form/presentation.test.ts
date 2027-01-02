// @vitest-environment node
import { expect, test } from "vitest";
import {
  fieldSettingOf, fromDisplayValue, presentedSettingOf, SETTING_PRESENTATIONS, settingIsShownIn, settingsForStep, settingsOfField, settingView,
  shownSliderOf, toDisplayValue, unitBesideValue,
} from "./presentation";

const names = (views: { name: string }[]) => views.map((view) => view.name);

test("essential settings of the Settings step per mode", () => {
  const PERSON = ["person_height_m", "standing_max_slope_deg"];           // the project's in every mode: view studies read them too
  const essentialNames = (mode: string) => settingsForStep("settings", mode).flatMap((group) => names(group.essential));
  expect(essentialNames("time-based")).toEqual(["latitude", "longitude", "time_zone", "north_deg", "start_month", "voxel_size", ...PERSON]);
  expect(essentialNames("benefit")).toContain("balance_temperature");
  expect(essentialNames("tilted_plane")).toEqual(["latitude", "longitude", "time_zone", "north_deg", "tilted_plane_angle_deg", "voxel_size", ...PERSON]);
  expect(essentialNames("radiative_cooling")).toEqual(["latitude", "longitude", "time_zone", "north_deg", "dew_point_celsius", "voxel_size", ...PERSON]);
});

test("the Settings step groups, their folds and their fold labels", () => {
  const groups = settingsForStep("settings", "time-based");
  expect(groups.map((group) => group.title)).toEqual(["Location", "When", "Detail", "View settings"]);     // no mode specific settings: left out
  const [, when, detail] = groups;
  expect(names(when.folded)).toEqual(["time_basis", "sun_steps_per_hour", "min_altitude"]);
  expect(when.foldLabel).toBe("More sun settings");
  // The computer's settings come last in the detail fold. The sample spacing is the engine's (half the voxel size),
  // the grid margin is hidden for now, and the edge strip is shown in Night cooling only. The rays per sky patch are shared by the
  // criteria (2026-11-09), so they are in every mode's Detail fold, which the project settings show.
  expect(names(detail.folded)).toEqual(["rays_per_patch", "ray_batch_size", "max_study_points"]);
  expect(detail.foldLabel).toBe("More detail settings");
  const benefitModeGroup = settingsForStep("settings", "benefit")[2];
  expect(benefitModeGroup.title).toBe("Mode specific");
  expect(names(benefitModeGroup.essential)).toEqual(["balance_temperature"]);      // with its dead band, as one widget
  expect(names(benefitModeGroup.folded)).toEqual(["include_harm"]);
  expect(benefitModeGroup.foldLabel).toBe("More mode settings");
  // The sky-patch modes add the rays per sky patch; time-based traces sun positions and has none.
  const irradianceDetail = settingsForStep("settings", "irradiance").find((group) => group.title === "Detail")!;
  expect(names(irradianceDetail.folded)).toEqual(["rays_per_patch", "ray_batch_size", "max_study_points"]);
  // Night cooling: the edge strip is a setting of its own, in its fold, because it changes which voxels are removed first beside a street
  // or courtyard.
  const coolingModeGroup = settingsForStep("settings", "radiative_cooling").find((group) => group.title === "Mode specific")!;
  expect(names(coolingModeGroup.folded)).toEqual(["min_sky_elevation_deg", "edge_taper"]);
  expect(coolingModeGroup.folded.at(-1)!.help).toBe("Gives less weight to test points closer than this to the edge of a test surface "
    + "when choosing which voxels to remove first. The performance to keep still counts these points in full. 0 turns it off.");
  for (const mode of ["time-based", "irradiance", "benefit", "daylight", "tilted_plane"]) expect(settingIsShownIn("edge_taper", mode), mode).toBe(false);
  for (const hidden of ["grid_step", "margin_frac"]) {
    expect(settingsForStep("settings", "radiative_cooling").flatMap((group) => [...names(group.essential), ...names(group.folded)])).not.toContain(hidden);
  }
});

test("settings drawn as one field are found by the name of their first setting", () => {
  expect(fieldSettingOf("end_hour")).toBe("start_month");
  expect(fieldSettingOf("balance_offset")).toBe("balance_temperature");
  expect(fieldSettingOf("voxel_size")).toBe("voxel_size");
  expect(settingsOfField("balance_temperature")).toEqual(["balance_temperature", "balance_offset"]);
  expect(settingsOfField("start_month")).toHaveLength(6);
  expect(settingsOfField("voxel_size")).toEqual(["voxel_size"]);
  // The threshold of a weighted criterion is set by its performance to keep; Sun hours and Views draw it themselves
  expect(fieldSettingOf("threshold", "daylight")).toBe("performance_kept");
  expect(settingsOfField("performance_kept", "daylight")).toEqual(["performance_kept", "threshold"]);
  for (const mode of ["time-based", "view"]) expect(fieldSettingOf("threshold", mode)).toBe("threshold");
});

test("a ranged setting has its slider in the units shown: a share stored as 0 to 1 slides from 0 to 100 %", () => {
  expect(shownSliderOf(settingView("voxel_size", "daylight"))).toEqual({ low: 0.1, high: 5, step: 0.1 });
  expect(shownSliderOf(settingView("plate_tolerance", "daylight"))).toEqual({ low: 0, high: 100, step: 1 });
  expect(shownSliderOf(settingView("smooth_iters", "daylight"))).toBeUndefined();      // a count keeps its number field
});

test("the analysis period is one setting labelled by its start month entry", () => {
  const when = settingsForStep("settings", "irradiance").find((group) => group.title === "When")!;
  expect(when.essential[0]).toMatchObject({ name: "start_month", label: "Analysis period", widget: "analysis_period" });
  expect(names(settingsForStep("settings", "daylight")[0].essential)).toEqual(["latitude", "longitude", "time_zone", "north_deg"]);
});

test("time-based carving folds the cut-above and slope settings", () => {
  const [group] = settingsForStep("carving", "time-based");
  expect(names(group.essential)).toEqual(["threshold"]);
  expect(group.essential[0]).toMatchObject({ label: "Shade allowed per voxel", unit: "m²·h" });
  expect(names(group.folded)).toEqual(["carve_above", "carve_above_min_consecutive", "max_slope_deg"]);
  expect(group.foldLabel).toBe("More carving settings");
});

test("weighted carving shows the performance to keep and folds the carving rule, in each of the four weighted modes", () => {
  for (const mode of ["daylight", "irradiance", "benefit", "radiative_cooling"]) {
    const [group] = settingsForStep("carving", mode);
    expect(names(group.essential), mode).toEqual(["performance_kept"]);
    expect(group.essential[0]).toMatchObject({ label: "Performance to keep", unit: "%", display: "percent" });
    expect(names(group.folded), mode).toEqual(["threshold", "score_smoothing", "carve_above", "carve_above_min_consecutive", "max_slope_deg"]);
    expect(group.folded[0]).toMatchObject({ label: "Carving rule", unit: "choice" });
  }
  expect(names(settingsForStep("carving", "tilted_plane")[0].essential)).toEqual([]);
});

test("percent settings convert both ways", () => {
  expect(toDisplayValue("performance_kept", 0.3)).toBe(30);
  expect(fromDisplayValue("plate_tolerance", 20)).toBe(0.2);
  expect(toDisplayValue("voxel_size", 0.3)).toBe(0.3);
  expect(fromDisplayValue("performance_kept", null)).toBeNull();
});

test("which modes show a setting", () => {
  expect(settingIsShownIn("voxel_size", "daylight")).toBe(true);
  expect(settingIsShownIn("start_day", "daylight")).toBe(false);
  expect(settingIsShownIn("performance_kept", "time-based")).toBe(false);
  expect(settingIsShownIn("threshold", "tilted_plane")).toBe(false);
});

test("a field the engine names finds its setting by the name or the part before a dot, never by a name every object has", () => {
  expect(presentedSettingOf("voxel_size")).toBe("voxel_size");
  expect(presentedSettingOf("threshold.value")).toBe("threshold");
  expect(presentedSettingOf("mode")).toBeNull();
  expect(presentedSettingOf("constructor")).toBeNull();
  expect(presentedSettingOf("toString.value")).toBeNull();
});

test("every setting shows a unit beside its value", () => {
  const withoutUnit = Object.entries(SETTING_PRESENTATIONS).filter(([, presentation]) => presentation.unit === "").map(([name]) => name);
  expect(withoutUnit).toEqual([]);
  expect(settingView("smooth_iters", "daylight").unit).toBe("passes");
  expect(settingView("ray_batch_size", "daylight").unit).toBe("rays");
  expect(settingView("min_voxels", "daylight").unit).toBe("m³");
});

test("Drop pieces smaller than is shown in m³ at the voxel size the form shows, and stored as whole voxels, at least one", () => {
  expect(toDisplayValue("min_voxels", 300, 0.5)).toBe(37.5);
  expect(toDisplayValue("min_voxels", 300, 0.3)).toBe(8.1);           // not 8.100000000000001
  expect(fromDisplayValue("min_voxels", 37.5, 0.5)).toBe(300);
  expect(fromDisplayValue("min_voxels", 40, 0.5)).toBe(320);
  expect(fromDisplayValue("min_voxels", 0.01, 1)).toBe(1);
  expect(toDisplayValue("min_voxels", null, 0.5)).toBeNull();
  expect(toDisplayValue("performance_kept", 0.3)).toBe(30);          // the percent display needs no voxel size
});

test("Account for context blocking shows in Settings only for a project with context or terrain, in a mode that traces rays", () => {
  const contextGroup = (mode: string, inputRoles: readonly string[]) =>
    settingsForStep("settings", mode, inputRoles).find((group) => group.title === "Context");
  const group = contextGroup("daylight", ["max_volume", "test_surfaces", "context"])!;
  expect(names(group.essential)).toEqual(["context_blocks_rays"]);
  expect(group.essential[0].label).toBe("Account for context blocking");
  expect(names(contextGroup("time-based", ["terrain"])!.essential)).toEqual(["context_blocks_rays"]);
  expect(contextGroup("daylight", ["max_volume", "test_surfaces"])).toBeUndefined();
  expect(contextGroup("daylight", [])).toBeUndefined();
  expect(contextGroup("tilted_plane", ["context", "terrain"])).toBeUndefined();     // the angle rule traces no rays to the sky
  expect(settingsForStep("settings", "daylight").map((group) => group.title)).not.toContain("Context");
});

test("a setting with a singular unit says it for a value of 1: 1 voxel, 2 voxels", () => {
  const view = settingView("carve_above_min_consecutive", "time-based");
  expect(unitBesideValue(view, 1)).toBe("voxel");
  expect(unitBesideValue(view, 2)).toBe("voxels");
  expect(unitBesideValue(view)).toBe("voxels");
});

test("a setting that does nothing without a switch names that switch", () => {
  expect(settingView("smooth_iters", "daylight").shownWhenOn).toBe("apply_smoothing");
  expect(settingView("carve_above_min_consecutive", "daylight").shownWhenOn).toBe("carve_above");
  expect(settingView("voxel_size", "daylight").shownWhenOn).toBeUndefined();
});

test("every setting shown in % is a share stored as 0 to 1 and converted for display, plot coverage included", () => {
  const inPercent = Object.entries(SETTING_PRESENTATIONS).filter(([, presentation]) => presentation.unit === "%").map(([name]) => name);
  expect(inPercent).toContain("site_coverage");
  for (const name of inPercent) expect(SETTING_PRESENTATIONS[name].display, name).toBe("percent");
  expect(fromDisplayValue("site_coverage", 60)).toBe(0.6);
});

test("an empty FAR, plot coverage or height limit reads no limit, not automatic", () => {
  for (const name of ["floor_area_ratio", "site_coverage", "height_limit"]) expect(settingView(name, "daylight").emptyText, name).toBe("no limit");
  expect(settingView("voxel_size", "daylight").emptyText).toBeUndefined();
});
