import { expect, test } from "vitest";
import { issueTextOf } from "./issue_text";

const labelOf = (name: string) => ({ edge_taper: "Lower weight near edges", voxel_size: "Voxel size" })[name] ?? name;

test("a warning the app knows is said in plain words with the setting that changes it", () => {
  expect(issueTextOf({ code: "everything_carved", message: "Thresholding produced an all-False mask (everything carved). Threshold value 0.12 may be too low." }, labelOf))
    .toEqual({ text: "Every voxel was carved: the cutoff is probably too low.", setting: "threshold" });
  expect(issueTextOf({ code: "smoothing_radius_clipped", message: "score_smoothing=9 m is 9 voxels; clipped to 4 voxels (4 m)." }, labelOf))
    .toEqual({ text: "Score smoothing was reduced to 4 m, the largest it can be at this voxel size.", setting: "score_smoothing" });
  expect(issueTextOf({ code: "test_points_blocked", message: "preprocessing: 12 of 400 test points have every ray blocked" }, labelOf).text)
    .toMatch(/^12 of 400 test points see no sky/);
});

test("under the view kept rule the carved-nothing and carved-everything warnings point to the view kept", () => {
  expect(issueTextOf({ code: "nothing_carved", message: "The view asked for is already kept without carving: 60.0% of the view an empty site leaves is kept. Nothing is carved." }, labelOf))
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

test("an unknown code, or a message whose numbers cannot be read, keeps the engine's wording", () => {
  expect(issueTextOf({ code: "w", message: "1 panel skipped" }, labelOf)).toEqual({ text: "1 panel skipped", setting: null });
  expect(issueTextOf({ code: "test_points_blocked", message: "blocked" }, labelOf)).toEqual({ text: "blocked", setting: null });
});

const VIEW_MESSAGES = {
  noOpenRays: "thresholding: no test point sees any view region on an empty site, so there is no view to keep. Nothing is carved. A test surface facing up sees no region below the horizon.",
  notReached: "thresholding: the view kept is 62.3% at most, less than the 75.0% asked for. The result carves at carve fraction 1, the most this criterion can carve.",
  belowHorizon: "preprocessing: view region 'Sea' goes below the horizon, but the run has no terrain and the region has no \"starts at\" distance. A region below the horizon needs one of the two.",
  coarsened: "preprocessing: the view regions would need direction cells 0.25 degrees wide, more than one run traces; they are cut 0.5 degrees wide instead. Sight lines are then farther apart than one voxel at the far side of the site, so the scores can show bands. A larger voxel_size or smaller regions avoid it.",
  unused: "view_kept=0.75 is unused: mode 'view' thresholds with 'carve_fraction'.",
  disagrees: "threshold value 0.8 and view_kept=0.75 disagree; using the threshold value 0.8.",
  blockedHidden: "preprocessing: 12 of 400 test points have every ray blocked by the terrain or the ground before a region starts: they lie below the terrain or at a region's level, or every region they face is hidden by the terrain or lands on land before it starts, so they keep no view. Existing buildings do not hide sight lines in this criterion. Check the test surfaces there and the regions' \"starts at\" and level.",
  blockedView: "preprocessing: 12 of 400 test points have every ray blocked by the context, the terrain or the ground before a region starts: they lie inside a context mass, below the terrain or at a region's level, or every region they face is hidden or lands on land before it starts, so they keep no view. Check the test surfaces there and the regions' \"starts at\" and level.",
};

test("the view warnings read in plain words and point to their setting", () => {
  const of = (code: string, message: string) => issueTextOf({ code, message }, labelOf);
  expect(of("view_no_open_rays", VIEW_MESSAGES.noOpenRays)).toEqual({
    text: "No test point sees any region, so nothing was carved. A surface facing up sees nothing below the horizon, and existing buildings may hide the rest. Check the regions and the test surfaces.",
    setting: "view_regions",
  });
  expect(of("view_kept_not_reached", VIEW_MESSAGES.notReached)).toEqual({
    text: "The view kept asked for cannot be reached: carving keeps at most 62.3% of the view, and the result is the most it carves. Ask for less.",
    setting: "view_kept",
  });
  expect(of("view_below_horizon_without_ground", VIEW_MESSAGES.belowHorizon)).toEqual({
    text: "Region Sea reaches below the horizon, and the run has no terrain and the region has no \u201cstarts at\u201d distance. Add terrain or give the region a \u201cstarts at\u201d distance.",
    setting: "view_regions",
  });
  expect(of("view_cells_coarsened", VIEW_MESSAGES.coarsened)).toEqual({
    text: "The regions are sampled more coarsely than one voxel at the far side of the site, so the view kept may show bands. Use a larger voxel size or smaller regions.",
    setting: "voxel_size",
  });
  expect(of("view_kept_unused", VIEW_MESSAGES.unused)).toEqual({
    text: "view_kept is not used: the carving rule is not View kept.",
    setting: "view_kept",
  });
  expect(of("threshold_value_disagrees", VIEW_MESSAGES.disagrees)).toEqual({
    text: "The cutoff and the view kept disagree; the cutoff is used.",
    setting: "view_kept",
  });
  expect(of("threshold_value_disagrees", "threshold value 0.1 and carve_fraction=0.4 disagree; using the threshold value 0.1.").setting).toBe("threshold");
});

test("test points blocked in a view criterion are not said to see no sky", () => {
  const of = (message: string) => issueTextOf({ code: "test_points_blocked", message }, labelOf).text;
  expect(of(VIEW_MESSAGES.blockedView)).toBe(
    "12 of 400 test points keep no view: they lie inside the context, below the terrain or at a region\u2019s level, or every region they face is hidden or starts beyond the land before it. Check the test surfaces there and the regions\u2019 \u201cstarts at\u201d and level.");
  expect(of(VIEW_MESSAGES.blockedHidden)).toBe(
    "12 of 400 test points keep no view: they lie below the terrain or at a region\u2019s level, or every region they face is hidden by the terrain or starts beyond the land before it. Existing buildings do not hide views in this criterion. Check the test surfaces there and the regions\u2019 \u201cstarts at\u201d and level.");
});
