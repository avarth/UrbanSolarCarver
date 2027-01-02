// @vitest-environment node
import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import type { IssueValues } from "../api_client/events";
import { SERVICE_ISSUES } from "../api_client/service_data_for_test";
import { groupedDigits } from "../format_numbers";
import { messages } from "../messages";
import { issueTextOf, viewFeatureFailureOf } from "./issue_text";

const LABELS: Record<string, string> = { edge_taper: "Lower weight near edges", voxel_size: "Voxel size" };
const labelOf = (name: string) => LABELS[name] ?? name;
const AS_THE_ENGINE_SAYS_IT = "the engine's own words";
/** What the app says for a warning with these values; the message is one no sentence may read anything from. */
const said = (code: string, values: IssueValues = {}, mode = "") => issueTextOf({ code, values, message: AS_THE_ENGINE_SAYS_IT }, labelOf, mode);

// Every call of report_issue in the package (tools/write_app_test_service_data.py lists them), so a warning added to the engine, or
// a value taken from one, fails here instead of reaching the user in the engine's words.

// The warnings the app has no sentence for yet: it shows the engine's.
const WITHOUT_A_SENTENCE = [
  "<name>_empty", "float32_coordinates", "geometry_manifest_unusable", "kept_volume_not_closed", "nothing_left_to_decide",
  "performance_kept_unused", "view_target_in_max_volume", "view_target_unseen", "view_targets_coarsened",
];
/** A value the engine works out at run time: a text that reads as a number, except where the app needs another kind. */
const sampleOf = (name: string) => (name === "settings" || name === "names" ? ["voxel_size"] : "12");
const reported = SERVICE_ISSUES.map(({ code, values }) => ({
  code, values: Object.fromEntries(Object.entries(values).map(([name, written]) => [name, written ?? sampleOf(name)])),
}));

test("every warning of the engine has a sentence, or is known to have none", () => {
  const shownAsWritten = reported.filter(({ code, values }) => said(code, values).text === AS_THE_ENGINE_SAYS_IT).map(({ code }) => code);
  expect([...new Set(shownAsWritten)].sort()).toEqual(WITHOUT_A_SENTENCE);
});

test("no sentence shows a value that is missing", () => {
  for (const { code, values } of reported) expect(said(code, values).text, code).not.toMatch(/undefined|NaN|null/);
});

test("an unknown code, or one whose values are not there, keeps the engine's wording", () => {
  const engineWords = { text: AS_THE_ENGINE_SAYS_IT, setting: null };
  expect(said("w")).toEqual(engineWords);
  expect(said("test_points_blocked")).toEqual(engineWords);
  expect(said("everything_carved", { rule: "a rule of a later version" })).toEqual(engineWords);
  expect(said("performance_kept_not_reached", { most_percent: "70.0" })).toEqual(engineWords);
});

// The sentences

test("a warning the app knows is said in plain words with the setting that changes it", () => {
  expect(said("everything_carved", { rule: "cutoff", others_remain: false })).toEqual({ text: "The whole volume was removed. The cutoff is probably too low.", setting: "threshold" });
  expect(said("nothing_carved", { rule: "cutoff", no_scores: false })).toEqual({ text: "Nothing was removed. The cutoff is probably too high.", setting: "threshold" });
  expect(said("smoothing_radius_clipped", { radius_m: "4" }))
    .toEqual({ text: "Score smoothing was reduced to 4 m, the maximum for this voxel size.", setting: "score_smoothing" });
  expect(said("test_points_blocked", { points: 12, all_points: 400, looking_at: "sky", context_hides: true }).text).toMatch(/^12 of 400 test points have no view of the sky/);
});

test("a cutoff that carves everything or nothing links to the performance to keep in a weighted criterion, to the cutoff in Sun hours", () => {
  for (const code of ["everything_carved", "nothing_carved"]) {
    for (const mode of ["daylight", "irradiance", "benefit", "radiative_cooling"]) expect(said(code, { rule: "cutoff", no_scores: false, others_remain: false }, mode).setting).toBe("performance_kept");
    for (const mode of ["time-based", "view"]) expect(said(code, { rule: "cutoff", no_scores: false, others_remain: false }, mode).setting).toBe("threshold");
  }
});

test("under the view kept rule the carved-nothing and carved-everything warnings point to the view kept", () => {
  expect(said("nothing_carved", { rule: "view_kept" }))
    .toEqual({ text: "Nothing was removed, because the volume already allows the required view.", setting: "view_kept" });
  expect(said("everything_carved", { rule: "view_kept", others_remain: false }))
    .toEqual({ text: "The whole volume had to be removed to keep this view. Lower the required view.", setting: "view_kept" });
});

test("beside a kept volume, carving all a criterion decides is not called the whole volume", () => {
  expect(said("everything_carved", { rule: "cutoff", others_remain: true }))
    .toEqual({ text: "Only the parts that cannot be carved remain, such as the base volume. The cutoff is probably too low.", setting: "threshold" });
  expect(said("everything_carved", { rule: "view_from_height", from_height_m: "12", others_remain: true })).toEqual({
    text: "Only the parts that cannot be carved remain, such as the base volume. A greater height includes fewer test points and keeps more volume.",
    setting: "view_from_height_m",
  });
  expect(said("everything_carved", { rule: "view_kept", others_remain: true }))
    .toEqual({ text: "Only the parts that cannot be carved remain, such as the base volume. Lower the required view.", setting: "view_kept" });
});

test("under Whole view the carved-nothing and carved-everything warnings name the height", () => {
  expect(said("everything_carved", { rule: "view_from_height", from_height_m: "12", others_remain: false })).toEqual({
    text: "The whole volume had to be removed to keep the whole view of the test points from 12 m up. A greater height includes fewer test points and keeps more volume.",
    setting: "view_from_height_m",
  });
  expect(said("nothing_carved", { rule: "view_from_height", from_height_m: "6", beside_kept_volume: false })).toEqual({
    text: "Nothing was removed, because the volume does not block the view of the test points from 6 m up. Lower the height to include more test points.",
    setting: "view_from_height_m",
  });
  // At 0 m every point is counted: there is no lower height to suggest.
  expect(said("nothing_carved", { rule: "view_from_height", from_height_m: "0", beside_kept_volume: false }).text)
    .toBe("Nothing was removed, because the volume does not block the view of the test points from 0 m up.");
  expect(said("nothing_carved", { rule: "view_from_height", from_height_m: "0", beside_kept_volume: true })).toEqual({
    text: "Nothing was removed. No part that can be carved blocks the view of the test points from 0 m up.",
    setting: "view_from_height_m",
  });
});

test("a performance that takes the whole volume names the performance, not a cutoff", () => {
  expect(said("everything_carved", { rule: "performance_kept" }))
    .toEqual({ text: "Everything this criterion can remove had to be removed to keep this performance. Lower the performance to keep.", setting: "performance_kept" });
});

test("a performance no cut reaches is said in plain words, with the digits the engine wrote", () => {
  const text = "The required performance cannot be reached: a cut gives 79.97\u00a0% at most. The result removes the least that keeps this much.";
  expect(said("performance_kept_not_reached", { most_percent: "79.97", kept_volume_in_the_way: false })).toEqual({ text, setting: "performance_kept" });
  expect(said("performance_kept_not_reached", { most_percent: "79.97", kept_volume_in_the_way: true }))
    .toEqual({ text: `${text} The volume under the base height is never removed.`, setting: "performance_kept" });
  expect(said("performance_kept_not_reached", { most_percent: "70.0", kept_volume_in_the_way: false }).text).toContain("a cut gives 70.0\u00a0% at most");
});

test("nothing reaching the test surfaces is said in plain words", () => {
  expect(said("performance_no_open_rays"))
    .toEqual({ text: "Nothing reaches the test surfaces of this criterion on an empty site, so there is no performance to keep.", setting: null });
});

test("two values for one carving rule link to the setting that disagrees", () => {
  expect(said("threshold_value_disagrees", { setting: "view_kept" }))
    .toEqual({ text: "The settings give the required view two different values. The one written with the rule is used.", setting: "view_kept" });
  for (const setting of ["performance_kept", "view_from_height_m"]) {
    expect(said("threshold_value_disagrees", { setting }))
      .toEqual({ text: "The settings give the carving rule two different values. The one written with the rule is used.", setting });
  }
});

test("the settings a mode does not use are named by their labels", () => {
  expect(said("settings_unused_by_mode", { settings: ["edge_taper", "voxel_size"] }).text).toBe("This mode does not use: Lower weight near edges, Voxel size.");
});

test("a cutoff is not blamed when no voxel has a score", () => {
  expect(said("nothing_carved", { rule: "cutoff", no_scores: true }, "irradiance"))
    .toEqual({ text: "Nothing was removed, because no voxel blocks what this criterion protects.", setting: null });
});

test("a dew point outside the formula's range is shown with the range the engine sends", () => {
  expect(said("dew_point_outside_fit", { dew_point_celsius: "31.0", lowest_celsius: "-20", highest_celsius: "30" })).toEqual({
    text: "The night dew point, 31.0 °C, is outside the range of the sky emissivity formula (−20 to 30 °C). The cooling weights may be inaccurate.",
    setting: "dew_point_celsius",
  });
});

test("the kinds of zero weights point to the setting each depends on", () => {
  expect(said("zero_patch_weights", { cause: "no_cold_hours" }).setting).toBe("balance_temperature");
  expect(said("zero_patch_weights", { cause: "harm_exceeds_benefit" }).setting).toBe("include_harm");
  expect(said("zero_patch_weights", { cause: "no_benefit" }).setting).toBe("start_month");
  expect(said("zero_patch_weights", { cause: "no_sun" })).toEqual({
    text: "The weather file has no sunlight in the hours that count, so nothing was removed. Change the analysis period.", setting: "start_month",
  });
});

test("a study whose surfaces gave no point says it ran on its geometry's points, with the spacing and the count", () => {
  const { text, setting } = said("study_surfaces_without_points", { spacing_m: "0.5", points: 12345 });
  expect(text).toBe(messages.issues.studySurfacesWithoutPoints("0.5", groupedDigits(12345)));
  expect(text).toMatch(/^The study surfaces have no test points? at a spacing of 0\.5 m/);
  expect(setting).toBeNull();
});

test("the view warnings read in plain words and point to their setting", () => {
  expect(said("view_no_open_rays", { looking_at: "regions" })).toEqual({
    text: "No feature is visible from the test surfaces, so nothing was removed. Existing buildings may hide the features, and nothing below the horizon is visible from a surface facing up. Check the features, the test surfaces and View from.",
    setting: "view_features",
  });
  expect(said("view_kept_not_reached", { most_percent: "62.3" }))
    .toEqual({ text: "The required view cannot be reached. The result keeps the maximum possible, 62.3\u00a0% of the view.", setting: "view_kept" });
  expect(said("view_cells_coarsened")).toEqual({
    text: "The view directions are more than one voxel apart at the far side of the site, so the result may show bands. Use a larger voxel size or smaller features.",
    setting: "voxel_size",
  });
  expect(said("view_kept_unused")).toEqual({ text: "view_kept is used only with the carving rule Share of the view.", setting: "view_kept" });
  expect(said("view_from_height_unused")).toEqual({ text: "view_from_height_m is used only with the carving rule Whole view.", setting: "view_from_height_m" });
  expect(said("score_smoothing_unused")).toEqual({ text: "score_smoothing is used only with the carving rule Share of the view.", setting: "threshold" });
  expect(said("view_height_above_points", { from_height_m: "40", highest_point_m: "30" })).toEqual({
    text: "Nothing was removed for the views. Only test points from 40 m up are included, but the highest is 30 m above the lowest. Lower the height.",
    setting: "view_from_height_m",
  });
  expect(said("view_counted_points_lose_view", { from_height_m: "12", kept_percent: "80.5" })).toEqual({
    text: "The test points from 12 m up keep 80.5 % of their view. Parts that cannot be carved, such as the base volume, block the rest.",
    setting: "view_from_height_m",
  });
});

test("a feature below the horizon is named, with what would tell its land from the ground nearby", () => {
  expect(said("view_below_horizon_without_ground", { region: "Sea", terrain_blocks_nothing: false })).toEqual({
    text: "Part of Sea is below the horizon and the project has no terrain, so nearby ground may be counted as a view of Sea. Add a terrain, or draw Sea above the horizon only.",
    setting: "view_features",
    feature: "Sea",
  });
  expect(said("view_below_horizon_without_ground", { region: "Sea", terrain_blocks_nothing: true })).toEqual({
    text: "Part of Sea is below the horizon and Account for context blocking is off, so nearby ground may be counted as a view of Sea. Turn on Account for context blocking, or draw Sea above the horizon only.",
    setting: "view_features",
    feature: "Sea",
  });
});

test("test points blocked in a view criterion are not said to see no sky", () => {
  const blocked = (looking_at: string, context_hides: boolean, points = 12, all_points = 400) =>
    said("test_points_blocked", { points, all_points, looking_at, context_hides }).text;
  expect(blocked("regions", true)).toBe(
    "12 of 400 test points have no view, because they are inside the context or below the terrain, or because existing buildings or the terrain hide the features. Check the position and orientation of the test surfaces.");
  expect(blocked("regions", false)).toBe(
    "12 of 400 test points have no view, because they are below the terrain or the terrain hides the features. Check the position and orientation of the test surfaces.");
  // Digits are grouped like the rest of the app.
  expect(blocked("regions", true, 2826, 19193)).toContain(`${groupedDigits(2826)} of ${groupedDigits(19193)} test points`);
});

test("a criterion that looks at view targets speaks of the targets, not of the sky or of features", () => {
  expect(said("test_points_blocked", { points: 12, all_points: 400, looking_at: "targets", context_hides: true }).text).toBe(
    "12 of 400 test points have no view, because they are inside the context or below the terrain, or because existing buildings or the terrain hide the view targets. Check the position and orientation of the test surfaces.");
  expect(said("test_points_blocked", { points: 12, all_points: 400, looking_at: "targets", context_hides: false }).text).toContain("the terrain hides the view targets");
  expect(said("view_no_open_rays", { looking_at: "targets" })).toEqual({
    text: "No view target is visible from the test surfaces, so nothing was removed. Check which way the targets face and what stands between them and the test surfaces.",
    setting: null,
  });
});

test("test surfaces that do not suit the viewpoint of a view criterion are counted, and the setting to change is named", () => {
  const values = { points: 12, all_points: 400, max_slope_deg: "20" };
  const steep = said("view_surfaces_too_steep", values);
  expect(steep.text).toBe("12 of 400 test points are on surfaces steeper than 20°, which is too steep for a standing person. Their view is not protected.");
  expect(steep.setting).toBe("standing_max_slope_deg");
  const level = said("view_surfaces_suit_standing", values);
  expect(level.text).toMatch(/^12 of 400 test points are on surfaces within 20° of horizontal/);
  expect(level.setting).toBe("viewpoint");
});

test("a standing person on steep surfaces alone is a warning that the criterion protects nothing, and names the viewpoint", () => {
  const issue = said("view_no_surface_to_stand_on", { max_slope_deg: "20" });
  expect(issue.text).toBe("Every test surface is steeper than 20°, which is too steep for a standing person. No view is protected and nothing was removed. Choose Facade or window under View from.");
  expect(issue.setting).toBe("viewpoint");
});

test("a run stopped because a feature holds no direction cell is said in plain words and names the feature", () => {
  // The app knows the failure by the name of its error, which the engine must keep.
  expect(readFileSync("../src/urbansolarcarver/errors.py", "utf8")).toContain("class ViewRegionTooSmallError(");
  expect(viewFeatureFailureOf({ error_type: "ViewRegionTooSmallError", values: { region: "Sea" } })).toEqual({
    text: "The feature Sea is too small for this run. Paint more squares for it.",
    setting: "view_features",
    feature: "Sea",
  });
  expect(viewFeatureFailureOf({ error_type: "ConfigError", values: {} })).toBeNull();
  expect(viewFeatureFailureOf({ error_type: "ViewRegionTooSmallError" })).toBeNull();      // no name to say it with: the engine's message is shown
});

test("the warnings of the mesh, the run report and the rules per site", () => {
  expect(said("mesh_parts_removed", { parts: 3, volume_m3: "41.5", min_face_count: 100 }))
    .toEqual({ text: "3 small pieces of the envelope, 41.5 m³ in total, were left out of the exported mesh.", setting: null });
  expect(said("mesh_parts_removed", { parts: 1, volume_m3: "8.0", min_face_count: 100 }).text)
    .toBe("1 small piece of the envelope, 8.0 m³ in total, was left out of the exported mesh.");
  expect(said("cleanup_removed_everything", { voxels: 20, min_voxels: 300, parts_too_small: true }).setting).toBe("min_voxels");
  expect(said("cleanup_removed_everything", { voxels: 2, min_voxels: 1, parts_too_small: false }).setting).toBe("voxel_size");
  expect(said("run_report_not_written", { old_report_stays: true }).text).toMatch(/from an earlier run/);
  expect(said("run_report_not_written", { old_report_stays: false }).text).not.toMatch(/earlier run/);
  expect(said("site_rules_without_a_site", { names: ["West", "zzz"] }).text).toMatch(/^There are rules for West, zzz, but no site/);
  expect(said("sites_with_one_name", { names: ["West"] }).text).toMatch(/^More than one site is named West/);
});
