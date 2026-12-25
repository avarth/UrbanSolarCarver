// @vitest-environment node
import { expect, test } from "vitest";
import { issueTextOf, viewFeatureFailureOf } from "./issue_text";
import { groupedDigits } from "../format_numbers";
import { messages } from "../messages";

const labelOf = (name: string) => ({ edge_taper: "Lower weight near edges", voxel_size: "Voxel size" })[name] ?? name;

test("a warning the app knows is said in plain words with the setting that changes it", () => {
  expect(issueTextOf({ code: "everything_carved", message: "Thresholding produced an all-False mask (everything carved). Threshold value 0.12 may be too low." }, labelOf))
    .toEqual({ text: "The whole volume was removed. The cutoff is probably too low.", setting: "threshold" });
  expect(issueTextOf({ code: "smoothing_radius_clipped", message: "score_smoothing=9 m is 9 voxels; clipped to 4 voxels (4 m)." }, labelOf))
    .toEqual({ text: "Score smoothing was reduced to 4 m, the maximum for this voxel size.", setting: "score_smoothing" });
  expect(issueTextOf({ code: "test_points_blocked", message: "preprocessing: 12 of 400 test points have every ray blocked" }, labelOf).text)
    .toMatch(/^12 of 400 test points have no view of/);
});

test("beside a kept volume, carving all a view criterion decides is not called the whole volume", () => {
  const message = "Keeping the view asked for carves every voxel this criterion decides. Only the voxels it does not decide are kept.";
  expect(issueTextOf({ code: "everything_carved", message }, labelOf))
    .toEqual({ text: "Only the parts that cannot be carved remain, such as the base volume. Lower the required view.", setting: "view_kept" });
});

test("beside a kept volume, nothing carved under Whole view speaks of the voxels the criterion decides", () => {
  const message = "No voxel this criterion decides stands on a sight line of the test points from 0 m up, so nothing is carved.";
  expect(issueTextOf({ code: "nothing_carved", message }, labelOf)).toEqual({
    text: "Nothing was removed. No part that can be carved blocks the view of the test points from 0 m up.",
    setting: "view_from_height_m",
  });
});

test("a terrain that blocks no sight line is named in the below-horizon warning", () => {
  const message = "preprocessing: view region 'Sea' goes below the horizon, but the terrain blocks no sight line (context_blocks_rays is off) and the region has no \"starts at\" distance. A region below the horizon needs one of the two.";
  const { text, feature } = issueTextOf({ code: "view_below_horizon_without_ground", message }, labelOf);
  expect(text).toBe("Part of Sea is below the horizon and Account for context blocking is off, so nearby ground may be counted as a view of Sea. Turn on Account for context blocking, or draw Sea above the horizon only.");
  expect(feature).toBe("Sea");
});

test("under the view kept rule the carved-nothing and carved-everything warnings point to the view kept", () => {
  expect(issueTextOf({ code: "nothing_carved", message: "The view asked for is already kept without carving: 82% of the view." }, labelOf))
    .toEqual({ text: "Nothing was removed, because the volume already allows the required view.", setting: "view_kept" });
  expect(issueTextOf({ code: "everything_carved", message: "Keeping the view asked for removes the whole volume. Every voxel is carved." }, labelOf))
    .toEqual({ text: "The whole volume had to be removed to keep this view. Lower the required view.", setting: "view_kept" });
  expect(issueTextOf({ code: "nothing_carved", message: "Thresholding produced an all-True mask (nothing carved). Threshold value 3 may be too high." }, labelOf))
    .toEqual({ text: "Nothing was removed. The cutoff is probably too high.", setting: "threshold" });
});

test("the settings a mode does not use are named by their labels", () => {
  expect(issueTextOf({ code: "settings_unused_by_mode", message: "mode 'tilted_plane' does not use: edge_taper, voxel_size (ignored)" }, labelOf).text)
    .toBe("This mode does not use: Lower weight near edges, Voxel size.");
});

test("the three kinds of zero weights point to the setting each depends on", () => {
  const settingOf = (message: string) => issueTextOf({ code: "zero_patch_weights", message }, labelOf).setting;
  expect(settingOf("benefit mode: no hours in the analysis period are below balance_temperature - balance_offset = 12 °C")).toBe("balance_temperature");
  expect(settingOf("benefit mode (include_harm=true): hot-hour harm exceeds cold-hour benefit for every sky patch")).toBe("include_harm");
  expect(settingOf("benefit mode (simulated_weights_path): the artifact's benefit weights are zero everywhere")).toBe("start_month");
});

test("a study whose surfaces gave no point says it ran on its geometry's points, with the spacing and the count", () => {
  const message = "The study surfaces gave no test point at a spacing of 0.5 m (each must be a single flat face); the study ran on the 12,345 test points on the geometry's faces alone.";
  const { text, setting } = issueTextOf({ code: "study_surfaces_without_points", message }, labelOf);
  expect(text).toBe(messages.issues.studySurfacesWithoutPoints("0.5", groupedDigits(12345)));
  expect(text).toMatch(/^The study surfaces have no test points? at a spacing of 0\.5 m/);
  expect(setting).toBeNull();
});

test("an unknown code, or a message whose numbers cannot be read, keeps the engine's wording", () => {
  expect(issueTextOf({ code: "w", message: "1 panel skipped" }, labelOf)).toEqual({ text: "1 panel skipped", setting: null });
  expect(issueTextOf({ code: "test_points_blocked", message: "blocked" }, labelOf)).toEqual({ text: "blocked", setting: null });
});

const VIEW_MESSAGES = {
  noOpenRays: "thresholding: no test point sees any view region on an empty site, so there is no view to keep. Nothing is carved. A test surface facing up sees no region below the horizon.",
  notReached: "thresholding: the view kept is 62.3% at most, less than the 75.0% asked for. The result carves the least that keeps this much.",
  belowHorizon: "preprocessing: view region 'Sea' goes below the horizon, but the run has no terrain and the region has no \"starts at\" distance. A region below the horizon needs one of the two.",
  coarsened: "preprocessing: the view regions would need direction cells 0.25 degrees wide, more than one run traces; they are cut 0.5 degrees wide instead. Sight lines are then farther apart than one voxel at the far side of the site, so the scores can show bands. A larger voxel_size or smaller regions avoid it.",
  unused: "view_kept=0.75 is unused: mode 'view' thresholds with 'cutoff=0.5'.",
  aboveHighestPoint: "thresholding: views are to be kept from 40 m up, above the highest test point (30 m above the lowest), so no test point is counted and no voxel is carved for the views.",
  countedLoseView: "thresholding: the test points from 12 m up keep 80.5% of their view, not all of it. The kept volume holds voxels on their sight lines, and these are never carved.",
  heightUnused: "view_from_height_m=12.0 is unused: mode 'view' thresholds with 'view_kept'.",
  disagrees: "threshold value 0.8 and view_kept=0.75 disagree; using the threshold value 0.8.",
  blockedHidden: "preprocessing: 12 of 400 test points have every ray blocked by the terrain or the ground before a region starts: they lie below the terrain or at a region's level, or every region they face is hidden by the terrain or lands on land before it starts, so they keep no view. Existing buildings do not hide sight lines in this criterion. Check the test surfaces there and the regions' \"starts at\" and level.",
  blockedView: "preprocessing: 12 of 400 test points have every ray blocked by the context, the terrain or the ground before a region starts: they lie inside a context mass, below the terrain or at a region's level, or every region they face is hidden or lands on land before it starts, so they keep no view. Check the test surfaces there and the regions' \"starts at\" and level.",
};

test("the view warnings read in plain words and point to their setting", () => {
  const of = (code: string, message: string) => issueTextOf({ code, message }, labelOf);
  expect(of("view_no_open_rays", VIEW_MESSAGES.noOpenRays)).toEqual({
    text: "No feature is visible from the test surfaces, so nothing was removed. Existing buildings may hide the features, and nothing below the horizon is visible from a surface facing up. Check the features, the test surfaces and View from.",
    setting: "view_features",
  });
  expect(of("view_kept_not_reached", VIEW_MESSAGES.notReached)).toEqual({
    text: "The required view cannot be reached. The result keeps the maximum possible, 62.3\u00a0% of the view.",
    setting: "view_kept",
  });
  expect(of("view_below_horizon_without_ground", VIEW_MESSAGES.belowHorizon)).toEqual({
    text: "Part of Sea is below the horizon and the project has no terrain, so nearby ground may be counted as a view of Sea. Add a terrain, or draw Sea above the horizon only.",
    setting: "view_features",
    feature: "Sea",
  });
  expect(of("view_cells_coarsened", VIEW_MESSAGES.coarsened)).toEqual({
    text: "The view directions are more than one voxel apart at the far side of the site, so the result may show bands. Use a larger voxel size or smaller features.",
    setting: "voxel_size",
  });
  expect(of("view_kept_unused", VIEW_MESSAGES.unused)).toEqual({
    text: "view_kept is used only with the carving rule Share of the view.",
    setting: "view_kept",
  });
  expect(of("view_height_above_points", VIEW_MESSAGES.aboveHighestPoint)).toEqual({
    text: "Nothing was removed for the views. Only test points from 40 m up are included, but the highest is 30 m above the lowest. Lower the height.",
    setting: "view_from_height_m",
  });
  expect(of("view_counted_points_lose_view", VIEW_MESSAGES.countedLoseView)).toEqual({
    text: "The test points from 12 m up keep 80.5 % of their view. Parts that cannot be carved, such as the base volume, block the rest.",
    setting: "view_from_height_m",
  });
  expect(of("view_from_height_unused", VIEW_MESSAGES.heightUnused)).toEqual({
    text: "view_from_height_m is used only with the carving rule Whole view.",
    setting: "view_from_height_m",
  });
  for (const [code, message] of [["view_height_above_points", VIEW_MESSAGES.aboveHighestPoint], ["view_counted_points_lose_view", VIEW_MESSAGES.countedLoseView]]) {
    expect(of(code, message).text).not.toMatch(/thresholding:|view_from_height/);
  }
  expect(of("everything_carved", "Keeping every view from 12 m up removes the whole volume. Every voxel is carved. A greater height counts fewer test points and keeps more.")).toEqual({
    text: "The whole volume had to be removed to keep the whole view of the test points from 12 m up. A greater height includes fewer test points and keeps more volume.",
    setting: "view_from_height_m",
  });
  expect(of("nothing_carved", "No voxel stands on a sight line of the test points from 6 m up, so nothing is carved.")).toEqual({
    text: "Nothing was removed, because the volume does not block the view of the test points from 6 m up. Lower the height to include more test points.",
    setting: "view_from_height_m",
  });
  // At 0 m every point is counted: there is no lower height to suggest.
  expect(of("nothing_carved", "No voxel stands on a sight line of the test points from 0 m up, so nothing is carved.").text)
    .toBe("Nothing was removed, because the volume does not block the view of the test points from 0 m up.");
  expect(of("score_smoothing_unused", "score_smoothing=1.5 is unused: mode 'view' thresholds with 'view_from_height 0.0', which cuts heights, not scores.")).toEqual({
    text: "score_smoothing is used only with the carving rule Share of the view.",
    setting: "threshold",
  });
  // another rule keeps the cutoff text
  expect(of("everything_carved", "Thresholding produced an all-False mask (everything carved). Threshold value 0.12 may be too low.").text)
    .toBe("The whole volume was removed. The cutoff is probably too low.");
  expect(of("threshold_value_disagrees", VIEW_MESSAGES.disagrees)).toEqual({
    text: "The settings give the required view two different values. The one written with the rule is used.",
    setting: "view_kept",
  });
  expect(of("threshold_value_disagrees", "threshold value 0.8 and performance_kept=0.7 disagree; using the threshold value 0.8.")).toEqual({
    text: "The settings give the carving rule two different values. The one written with the rule is used.",
    setting: "performance_kept",
  });
  expect(of("threshold_value_disagrees", "threshold value 6.0 and view_from_height_m=12.0 disagree; using the threshold value 6.0.")).toEqual({
    text: "The settings give the carving rule two different values. The one written with the rule is used.",
    setting: "view_from_height_m",
  });
});

test("a cutoff that carves everything or nothing links to the performance to keep in a weighted criterion, to the cutoff in Sun hours", () => {
  const everything = { code: "everything_carved", message: "Thresholding produced an all-False mask (everything carved). Threshold value 0.12 may be too low." };
  const nothing = { code: "nothing_carved", message: "Thresholding produced an all-True mask (nothing carved). Threshold value 3 may be too high." };
  for (const issue of [everything, nothing]) {
    for (const mode of ["daylight", "irradiance", "benefit", "radiative_cooling"]) expect(issueTextOf(issue, labelOf, mode).setting).toBe("performance_kept");
    for (const mode of ["time-based", "view"]) expect(issueTextOf(issue, labelOf, mode).setting).toBe("threshold");
  }
});

test("a performance no cut reaches is said in plain words", () => {
  const message = "thresholding: the performance is 79.97% at most, less than the 80% asked for. The result carves the least that keeps this much.";
  const text = "The required performance cannot be reached: a cut gives 79.97\u00a0% at most. The result removes the least that keeps this much.";
  const textOf = (engineMessage: string) => issueTextOf({ code: "performance_kept_not_reached", message: engineMessage }, labelOf);
  expect(textOf(message)).toEqual({ text, setting: "performance_kept" });
  expect(textOf(`${message} The kept volume holds voxels that stand in the way and are never carved.`))
    .toEqual({ text: `${text} The volume under the base height is never removed.`, setting: "performance_kept" });
  // A share asked with more than one decimal is written with those it has
  expect(textOf("thresholding: the performance is 70.0% at most, less than the 70.049% asked for. The result carves the least that keeps this much.").text)
    .toBe("The required performance cannot be reached: a cut gives 70.0\u00a0% at most. The result removes the least that keeps this much.");
  expect(textOf("a message without the share")).toEqual({ text: "a message without the share", setting: null });
});

test("nothing reaching the test surfaces is said in plain words", () => {
  const message = "thresholding: nothing reaches the test surfaces on an empty site, so there is no performance to keep. No score is cut.";
  expect(issueTextOf({ code: "performance_no_open_rays", message }, labelOf))
    .toEqual({ text: "Nothing reaches the test surfaces of this criterion on an empty site, so there is no performance to keep.", setting: null });
});

test("a performance that takes the whole volume names the performance, not a cutoff", () => {
  const message = "Keeping the performance asked for carves every voxel this criterion decides.";
  expect(issueTextOf({ code: "everything_carved", message }, labelOf))
    .toEqual({ text: "Everything this criterion can remove had to be removed to keep this performance. Lower the performance to keep.", setting: "performance_kept" });
});

test("test points blocked in a view criterion are not said to see no sky", () => {
  const of = (message: string) => issueTextOf({ code: "test_points_blocked", message }, labelOf).text;
  expect(of(VIEW_MESSAGES.blockedView)).toBe(
    "12 of 400 test points have no view, because they are inside the context or below the terrain, or because existing buildings or the terrain hide the features. Check the position and orientation of the test surfaces.");
  expect(of(VIEW_MESSAGES.blockedHidden)).toBe(
    "12 of 400 test points have no view, because they are below the terrain or the terrain hides the features. Check the position and orientation of the test surfaces.");
  // Digits are grouped like the rest of the app.
  expect(of(VIEW_MESSAGES.blockedView.replace("12 of 400", "2826 of 19193"))).toMatch(/^2 826 of 19 193 test points/);
});

test("a run stopped because a feature holds no direction cell is said in plain words and names the feature", () => {
  const message = "preprocessing: view region 'Sea' holds no cell at a cell size of 0.5 by 0.5 degrees";
  expect(viewFeatureFailureOf(message)).toEqual({
    text: "The feature Sea is too small for this run. Paint more squares for it.",
    setting: "view_features",
    feature: "Sea",
  });
  expect(viewFeatureFailureOf("preprocessing: the config is not valid")).toBeNull();
});

test("test surfaces that do not suit the viewpoint of a view criterion are counted, and the setting to change is named", () => {
  const steep = issueTextOf({ code: "view_surfaces_too_steep", message: "preprocessing: 12 of 400 test points lie on surfaces steeper than 20 degrees, where nobody stands." }, labelOf);
  expect(steep.text).toBe("12 of 400 test points are on surfaces steeper than 20°, which is too steep for a standing person. Their view is not protected.");
  expect(steep.setting).toBe("standing_max_slope_deg");
  const level = issueTextOf({ code: "view_surfaces_suit_standing", message: "preprocessing: 30 of 400 test points lie on surfaces at most 20 degrees from level, such as ground" }, labelOf);
  expect(level.text).toMatch(/^30 of 400 test points are on surfaces within 20° of horizontal/);
  expect(level.setting).toBe("viewpoint");
});

test("a standing person on steep surfaces alone is a warning that the criterion protects nothing, and names the viewpoint", () => {
  const issue = issueTextOf({ code: "view_no_surface_to_stand_on", message: "preprocessing: every test surface is steeper than 20 degrees, so there is no surface for a standing person." }, labelOf);
  expect(issue.text).toBe("Every test surface is steeper than 20°, which is too steep for a standing person. No view is protected and nothing was removed. Choose Facade or window under View from.");
  expect(issue.setting).toBe("viewpoint");
});
