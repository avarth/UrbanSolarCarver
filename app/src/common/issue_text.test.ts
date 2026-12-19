import { expect, test } from "vitest";
import { issueTextOf, viewFeatureFailureOf } from "./issue_text";
import { groupedDigits } from "../format_numbers";
import { messages } from "../messages";

const labelOf = (name: string) => ({ edge_taper: "Lower weight near edges", voxel_size: "Voxel size" })[name] ?? name;

test("a warning the app knows is said in plain words with the setting that changes it", () => {
  expect(issueTextOf({ code: "everything_carved", message: "Thresholding produced an all-False mask (everything carved). Threshold value 0.12 may be too low." }, labelOf))
    .toEqual({ text: "Every voxel was carved: the cutoff is probably too low.", setting: "threshold" });
  expect(issueTextOf({ code: "smoothing_radius_clipped", message: "score_smoothing=9 m is 9 voxels; clipped to 4 voxels (4 m)." }, labelOf))
    .toEqual({ text: "Score smoothing was reduced to 4 m, the largest it can be at this voxel size.", setting: "score_smoothing" });
  expect(issueTextOf({ code: "test_points_blocked", message: "preprocessing: 12 of 400 test points have every ray blocked" }, labelOf).text)
    .toMatch(/^12 of 400 test points see no sky/);
});

test("beside a kept volume, carving all a view criterion decides is not called the whole volume", () => {
  const message = "Keeping the view asked for carves every voxel this criterion decides. Only the voxels it does not decide are kept.";
  expect(issueTextOf({ code: "everything_carved", message }, labelOf))
    .toEqual({ text: "This criterion carved everything it can. Only the parts it cannot carve, such as the base volume, remain. Lower View kept.", setting: "view_kept" });
});

test("beside a kept volume, nothing carved under Whole view speaks of the voxels the criterion decides", () => {
  const message = "No voxel this criterion decides stands on a sight line of the test points from 0 m up, so nothing is carved.";
  expect(issueTextOf({ code: "nothing_carved", message }, labelOf)).toEqual({
    text: "Nothing was carved. No part this criterion can carve blocks the view of the test points from 0 m up.",
    setting: "view_from_height_m",
  });
});

test("a terrain that blocks no sight line is named in the below-horizon warning", () => {
  const message = "preprocessing: view region 'Sea' goes below the horizon, but the terrain blocks no sight line (context_blocks_rays is off) and the region has no \"starts at\" distance. A region below the horizon needs one of the two.";
  const { text, feature } = issueTextOf({ code: "view_below_horizon_without_ground", message }, labelOf);
  expect(text).toBe("Sea has squares below the horizon and the terrain blocks nothing while Account for context blocking is off. From a low test point such a square is a sight line to the ground nearby, and it is counted as a view of Sea. Paint a distant feature at the horizon and above it, or switch Account for context blocking on.");
  expect(feature).toBe("Sea");
});

test("under the view kept rule the carved-nothing and carved-everything warnings point to the view kept", () => {
  expect(issueTextOf({ code: "nothing_carved", message: "The view asked for is already kept without carving: 82% of the view." }, labelOf))
    .toEqual({ text: "Nothing was carved: the volume already keeps the view asked for. Raise the view kept to carve.", setting: "view_kept" });
  expect(issueTextOf({ code: "everything_carved", message: "Keeping the view asked for removes the whole volume. Every voxel is carved." }, labelOf))
    .toEqual({ text: "Every voxel was carved: keeping this view takes the whole volume. Lower the view kept.", setting: "view_kept" });
  expect(issueTextOf({ code: "nothing_carved", message: "Thresholding produced an all-True mask (nothing carved). Threshold value 3 may be too high." }, labelOf))
    .toEqual({ text: "Nothing was carved: the cutoff is probably too high.", setting: "threshold" });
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
  expect(text).toMatch(/^The study surfaces gave no test point at a spacing of 0\.5 m/);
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
  unused: "view_kept=0.75 is unused: mode 'view' thresholds with 'carve_fraction'.",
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
    text: "No test point sees any feature, so nothing was carved. A surface facing up sees nothing below the horizon, and existing buildings may hide the rest. Check the features, the test surfaces and View from.",
    setting: "view_features",
  });
  expect(of("view_kept_not_reached", VIEW_MESSAGES.notReached)).toEqual({
    text: "The view share you asked for cannot be reached. The result keeps the most possible, 62.3 % of the view.",
    setting: "view_kept",
  });
  expect(of("view_below_horizon_without_ground", VIEW_MESSAGES.belowHorizon)).toEqual({
    text: "Sea has squares below the horizon and the project has no terrain. From a low test point such a square is a sight line to the ground nearby, and it is counted as a view of Sea. Paint a distant feature at the horizon and above it, or add a terrain.",
    setting: "view_features",
    feature: "Sea",
  });
  expect(of("view_cells_coarsened", VIEW_MESSAGES.coarsened)).toEqual({
    text: "The features are sampled more coarsely than one voxel at the far side of the site, so the view kept may show bands. Use a larger voxel size or smaller features.",
    setting: "voxel_size",
  });
  expect(of("view_kept_unused", VIEW_MESSAGES.unused)).toEqual({
    text: "view_kept is not used: the carving rule is not Share of the view.",
    setting: "view_kept",
  });
  expect(of("view_height_above_points", VIEW_MESSAGES.aboveHighestPoint)).toEqual({
    text: "Nothing was carved for the views. Test points count from 40 m up, but the highest is only 30 m above the lowest. Lower the height.",
    setting: "view_from_height_m",
  });
  expect(of("view_counted_points_lose_view", VIEW_MESSAGES.countedLoseView)).toEqual({
    text: "The test points from 12 m up keep 80.5 % of their view, not all of it. The kept volume holds voxels on their sight lines, and these are never carved.",
    setting: "view_from_height_m",
  });
  expect(of("view_from_height_unused", VIEW_MESSAGES.heightUnused)).toEqual({
    text: "view_from_height_m is not used: the carving rule is not Whole view.",
    setting: "view_from_height_m",
  });
  for (const [code, message] of [["view_height_above_points", VIEW_MESSAGES.aboveHighestPoint], ["view_counted_points_lose_view", VIEW_MESSAGES.countedLoseView]]) {
    expect(of(code, message).text).not.toMatch(/thresholding:|view_from_height/);
  }
  expect(of("everything_carved", "Keeping every view from 12 m up removes the whole volume. Every voxel is carved. A greater height counts fewer test points and keeps more.")).toEqual({
    text: "Every voxel was carved: keeping the whole view of the test points from 12 m up takes the whole volume. A greater height counts fewer test points and keeps more.",
    setting: "view_from_height_m",
  });
  expect(of("nothing_carved", "No voxel stands on a sight line of the test points from 6 m up, so nothing is carved.")).toEqual({
    text: "Nothing was carved: no voxel stands on a sight line of the test points from 6 m up. Lower the height to count more test points.",
    setting: "view_from_height_m",
  });
  // At 0 m every point is counted: there is no lower height to suggest.
  expect(of("nothing_carved", "No voxel stands on a sight line of the test points from 0 m up, so nothing is carved.").text)
    .toBe("Nothing was carved: no voxel stands on a sight line of the test points from 0 m up.");
  expect(of("score_smoothing_unused", "score_smoothing=1.5 is unused: mode 'view' thresholds with 'view_from_height 0.0', which cuts heights, not scores.")).toEqual({
    text: "score_smoothing is not used with Whole view. It applies only with Share of the view.",
    setting: "threshold",
  });
  // another rule keeps the cutoff text
  expect(of("everything_carved", "Thresholding produced an all-False mask (everything carved). Threshold value 0.12 may be too low.").text)
    .toBe("Every voxel was carved: the cutoff is probably too low.");
  expect(of("threshold_value_disagrees", VIEW_MESSAGES.disagrees)).toEqual({
    text: "The cutoff and the view kept disagree; the cutoff is used.",
    setting: "view_kept",
  });
  expect(of("threshold_value_disagrees", "threshold value 0.1 and carve_fraction=0.4 disagree; using the threshold value 0.1.").setting).toBe("threshold");
});

test("test points blocked in a view criterion are not said to see no sky", () => {
  const of = (message: string) => issueTextOf({ code: "test_points_blocked", message }, labelOf).text;
  expect(of(VIEW_MESSAGES.blockedView)).toBe(
    "12 of 400 test points keep no view: they lie inside the context or below the terrain, or the features they face are hidden by existing buildings or the terrain. Check the test surfaces there.");
  expect(of(VIEW_MESSAGES.blockedHidden)).toBe(
    "12 of 400 test points keep no view: they lie below the terrain, or the features they face are hidden by the terrain. Check the test surfaces there.");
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
  expect(steep.text).toBe("12 of 400 test points are on surfaces steeper than 20°, where nobody stands. Their view is not protected.");
  expect(steep.setting).toBe("standing_max_slope_deg");
  const level = issueTextOf({ code: "view_surfaces_suit_standing", message: "preprocessing: 30 of 400 test points lie on surfaces at most 20 degrees from level, such as ground" }, labelOf);
  expect(level.text).toMatch(/^30 of 400 test points are on surfaces 20° from level or flatter/);
  expect(level.setting).toBe("viewpoint");
});

test("a standing person on steep surfaces alone is a warning that the criterion protects nothing, and names the viewpoint", () => {
  const issue = issueTextOf({ code: "view_no_surface_to_stand_on", message: "preprocessing: every test surface is steeper than 20 degrees, so there is no surface for a standing person." }, labelOf);
  expect(issue.text).toBe("Every test surface is steeper than 20°, so none suits a standing person. This criterion protects no view and carves nothing. Choose Facade or window under View from.");
  expect(issue.setting).toBe("viewpoint");
});
