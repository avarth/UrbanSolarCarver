// The warnings of a run in plain words (UX 6.3): the engine reports each with a code and a message written for the command line
// (config names, "all-False mask"). The app says it by its code, with numbers read from the message, and names the setting that
// changes it, which the run panel links to. A code the app does not know shows the engine's message as written.
import { messages } from "../messages";
import { replacingSettingOf, VIEW_FEATURES_SETTING } from "../settings_form/presentation";
import { groupedDigits } from "../format_numbers";
import type { RunIssue } from "./run_state";

export interface IssueText {
  text: string;
  /** The setting that changes what the warning is about; null: none in the app. */
  setting: string | null;
  /** For the setting view_features: the feature the warning is about, so the link opens the window on it; absent: none in particular. */
  feature?: string;
}

/** The numbers in *message*, in order, as written ("12", "0.25", "-15"). */
function numbersIn(message: string): string[] {
  return message.match(/-?\d+(?:[.,]\d+)*(?:e-?\d+)?/gi) ?? [];
}

/** The text after *prefix* up to *end* in *message*; null when it is not there. */
function between(message: string, prefix: string, end: string): string | null {
  const start = message.indexOf(prefix);
  if (start < 0) return null;
  const from = start + prefix.length;
  const stop = message.indexOf(end, from);
  return message.slice(from, stop < 0 ? undefined : stop);
}

/** The failure of a run that stopped because the squares of a feature hold no direction cell, in plain words; null for any other failure. */
export function viewFeatureFailureOf(message: string): IssueText | null {
  const name = between(message, "view region '", "' holds no cell");
  return name === null ? null : { text: messages.viewFeatureTooSmall(name), setting: VIEW_FEATURES_SETTING, feature: name };
}

/** The plain text of an issue and its setting; *labelOf* gives a setting's label in the form, *mode* is that of the issue's criterion. */
export function issueTextOf(issue: Pick<RunIssue, "code" | "message">, labelOf: (settingName: string) => string, mode = ""): IssueText {
  const { code, message } = issue;
  const words = messages.issues;
  const n = numbersIn(message);
  switch (code) {
    case "everything_carved":
      if (message.includes("view asked for carves every voxel this criterion decides")) return { text: words.viewKeptAllDecidedCarved, setting: "view_kept" };
      if (message.includes("view asked for removes")) return { text: words.viewKeptEverythingCarved, setting: "view_kept" };
      if (message.includes("performance asked for carves every voxel")) return { text: words.performanceEverythingCarved, setting: "performance_kept" };
      if (message.includes("Keeping every view from")) {
        const height = between(message, "Keeping every view from ", " m up");
        if (height !== null) return { text: words.viewHeightEverythingCarved(height), setting: "view_from_height_m" };
      }
      return { text: words.everythingCarved, setting: replacingSettingOf("threshold", mode) };
    case "nothing_carved":
      if (message.includes("view asked for is already kept")) return { text: words.viewKeptNothingCarved, setting: "view_kept" };
      if (message.includes("No voxel this criterion decides stands on a sight line")) {
        const height = between(message, "test points from ", " m up");
        if (height !== null) return { text: words.viewHeightNothingDecidedCarved(height), setting: "view_from_height_m" };
      }
      if (message.includes("No voxel stands on a sight line")) {
        const height = between(message, "test points from ", " m up");
        if (height !== null) return { text: words.viewHeightNothingCarved(height), setting: "view_from_height_m" };
      }
      return { text: words.nothingCarved, setting: replacingSettingOf("threshold", mode) };
    case "nothing_left_to_carve":
      return { text: words.nothingLeftToCarve, setting: null };
    case "threshold_value_disagrees":
      if (message.includes("view_kept=")) return { text: words.viewKeptDisagrees, setting: "view_kept" };
      if (message.includes("view_from_height_m=")) return { text: words.thresholdValueDisagrees, setting: "view_from_height_m" };
      if (message.includes("performance_kept=")) return { text: words.thresholdValueDisagrees, setting: "performance_kept" };
      return { text: words.thresholdValueDisagrees, setting: "threshold" };
    case "performance_kept_not_reached": {
      const most = between(message, "the performance is ", "% at most");
      if (most === null) break;
      return { text: words.performanceNotReached(most, message.includes("The kept volume")), setting: "performance_kept" };
    }
    case "performance_no_open_rays":
      return { text: words.performanceNoOpenRays, setting: null };
    case "settings_unused_by_mode": {
      const names = between(message, "does not use: ", " (ignored)");
      if (names === null) break;
      return { text: words.settingsUnused(names.split(", ").map(labelOf)), setting: null };
    }
    case "smoothing_radius_clipped": {
      const radius = between(message, "voxels (", " m)");
      return { text: words.smoothingClipped(radius), setting: "score_smoothing" };
    }
    case "edge_taper_ignored":
      return { text: words.edgeTaperIgnored, setting: "edge_taper" };
    case "edge_taper_excluded_component":
      return { text: words.edgeTaperExcluded, setting: "edge_taper" };
    case "test_points_blocked":
      if (n.length < 2) break;
      // The view criterion's own wordings (preprocessing.py) name the ground and the regions, not the sky.
      if (message.includes("before a region starts")) {
        const [blocked, total] = [groupedDigits(Number(n[0])), groupedDigits(Number(n[1]))];
        const text = message.includes("Existing buildings do not hide") ? words.viewPointsBlockedBuildingsDoNotHide(blocked, total) : words.viewPointsBlocked(blocked, total);
        return { text, setting: null };
      }
      return { text: words.testPointsBlocked(n[0], n[1]), setting: null };
    case "test_surface_components_skipped": {
      const counts = between(message, "Test surface: ", " components");
      if (counts === null) break;
      return { text: words.testSurfacesSkipped(counts), setting: null };
    }
    case "horizontal_test_surfaces":
      if (n.length < 2) break;
      return { text: words.horizontalTestSurfaces(n[0], n[1]), setting: "tilted_plane_angle_deg" };
    case "context_not_closed":
      return { text: words.contextNotClosed, setting: null };
    case "footprint_unreadable":
      return { text: words.footprintUnreadable, setting: null };
    case "footprint_mismatch":
      if (n.length < 1) break;
      return { text: words.footprintMismatch(n[0]), setting: null };
    case "raised_part":
      if (n.length < 2) break;
      return { text: words.raisedPart(n[1]), setting: null };
    case "no_plates_fit":
      return { text: words.noPlatesFit, setting: "min_plate_dimension" };
    case "nonfinite_scores": {
      const share = between(message, "values (", "%");
      if (share === null) break;
      return { text: words.nonfiniteScores(share), setting: null };
    }
    case "no_sun_vectors":
      return { text: words.noSunVectors, setting: "min_altitude" };
    case "no_sun_positions":
      return { text: words.noSunPositions, setting: "min_altitude" };
    case "study_surfaces_without_points":
      // The spacing is the study's own (its popover), not a setting of the form: no link.
      if (n.length < 2) break;
      return { text: words.studySurfacesWithoutPoints(n[0], groupedDigits(Number(n[1].replace(/,/g, "")))), setting: null };
    case "zero_patch_weights":
      if (message.includes("below")) return { text: words.noColdHours, setting: "balance_temperature" };
      if (message.includes("harm")) return { text: words.harmEverywhere, setting: "include_harm" };
      return { text: words.zeroWeights, setting: "start_month" };
    case "dew_point_outside_fit":
      if (n.length < 1) break;
      return { text: words.dewPointOutsideFit(n[0]), setting: "dew_point_celsius" };
    case "balance_point_unused":
      return { text: words.balancePointUnused, setting: null };
    case "ray_batch_size_clamped":
      if (n.length < 2) break;
      return { text: words.rayBatchClamped(n[1]), setting: "ray_batch_size" };
    case "mesh_cleanup_kept_largest_part":
      return { text: words.keptLargestPart, setting: null };
    case "view_no_open_rays":
      return { text: words.viewNoOpenRays, setting: VIEW_FEATURES_SETTING };
    case "view_kept_not_reached": {
      const reached = between(message, "the view kept is ", "% at most");
      if (reached === null) break;
      return { text: words.viewKeptNotReached(reached), setting: "view_kept" };
    }
    case "view_below_horizon_without_ground": {
      const name = between(message, "view region '", "' goes below");
      if (name === null) break;
      const text = message.includes("the terrain blocks no sight line") ? words.viewBelowHorizonTerrainBlocksNothing(name) : words.viewBelowHorizonWithoutGround(name);
      return { text, setting: VIEW_FEATURES_SETTING, feature: name };
    }
    case "view_cells_coarsened":
      return { text: words.viewCellsCoarsened, setting: "voxel_size" };
    case "view_kept_unused":
      return { text: words.viewKeptUnused(labelOf("view_kept")), setting: "view_kept" };
    case "view_from_height_unused":
      return { text: words.viewFromHeightUnused(labelOf("view_from_height_m")), setting: "view_from_height_m" };
    case "score_smoothing_unused":
      // Its field is hidden under Whole view: the link goes to the rule, where Share of the view brings the smoothing back.
      return { text: words.scoreSmoothingUnused(labelOf("score_smoothing")), setting: "threshold" };
    case "view_no_surface_to_stand_on":
      return { text: words.viewNoSurfaceToStandOn(n[0]), setting: "viewpoint" };
    case "view_surfaces_too_steep":
      return { text: words.viewSurfacesTooSteep(n[0], n[1], n[2]), setting: "standing_max_slope_deg" };
    case "view_surfaces_suit_standing":
      return { text: words.viewSurfacesSuitStanding(n[0], n[1], n[2]), setting: "viewpoint" };
    case "view_height_above_points": {
      const height = between(message, "kept from ", " m up"), top = between(message, "highest test point (", " m above");
      if (height === null || top === null) break;
      return { text: words.viewHeightAbovePoints(height, top), setting: "view_from_height_m" };
    }
    case "view_counted_points_lose_view": {
      const height = between(message, "test points from ", " m up"), kept = between(message, " m up keep ", "% of");
      if (height === null || kept === null) break;
      return { text: words.viewCountedPointsLoseView(height, kept), setting: "view_from_height_m" };
    }
    case "experimental_mode":
      return { text: words.experimentalMode, setting: null };
  }
  return { text: message, setting: null };
}
