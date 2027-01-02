// The warnings of a run in plain words: the engine reports each with a code, its values (the numbers and names in it) and a message
// written for the command line (config names, "all-False mask"). The app says it by its code and values, never by reading the
// message, and names the setting that changes it, which the run panel links to. A code the app does not know, or one without a value
// its sentence needs, shows the engine's message as written. issue_text.test.ts goes through every warning the engine can report.
import type { IssueValues } from "../api_client/events";
import { messages } from "../messages";
import { replacingSettingOf, VIEW_FEATURES_SETTING } from "../settings_form/presentation";
import { groupedDigits } from "../format_numbers";
import type { RunFailure, RunIssue } from "./run_state";

/** The engine's error for a feature smaller than one direction cell (ViewRegionTooSmallError in errors.py). */
const VIEW_REGION_TOO_SMALL = "ViewRegionTooSmallError";

export interface IssueText {
  text: string;
  /** The setting that changes what the warning is about; null: none in the app. */
  setting: string | null;
  /** For the setting view_features: the feature the warning is about, so the link opens the window on it; absent: none in particular. */
  feature?: string;
}

/** The failure of a run that stopped because the squares of a feature hold no direction cell, in plain words; null for any other failure. */
export function viewFeatureFailureOf(failure: Pick<RunFailure, "error_type" | "values">): IssueText | null {
  const name = failure.error_type === VIEW_REGION_TOO_SMALL ? failure.values?.region : undefined;
  return typeof name !== "string" ? null : { text: messages.viewFeatureTooSmall(name), setting: VIEW_FEATURES_SETTING, feature: name };
}

/** Reads the values of one warning and remembers whether one asked for was not there. */
class ValueReader {
  missing = false;
  constructor(private readonly values: IssueValues) {}

  private read(name: string) {
    if (!(name in this.values)) this.missing = true;
    return this.values[name];
  }
  /** A name, or a quantity with the digits the engine gave it. */
  text(name: string): string {
    return String(this.read(name));
  }
  count(name: string): string {
    return groupedDigits(Number(this.read(name)));
  }
  isTrue(name: string): boolean {
    return this.read(name) === true;
  }
  names(name: string): readonly string[] {
    const value = this.read(name);
    return Array.isArray(value) ? value : [];
  }
}

/** The plain text of an issue and its setting; *labelOf* gives a setting's label in the form, *mode* is that of the issue's criterion. */
export function issueTextOf(issue: Pick<RunIssue, "code" | "message" | "values">, labelOf: (settingName: string) => string, mode = ""): IssueText {
  const values = new ValueReader(issue.values);
  const said = sentenceOf(issue.code, values, labelOf, mode);
  return said === null || values.missing ? { text: issue.message, setting: null } : said;
}

/** The app's sentence for a code; null when it has none. */
function sentenceOf(code: string, values: ValueReader, labelOf: (settingName: string) => string, mode: string): IssueText | null {
  const words = messages.issues;
  switch (code) {
    case "everything_carved":
      switch (values.text("rule")) {
        case "view_kept":
          return { text: values.isTrue("others_remain") ? words.viewKeptAllDecidedCarved : words.viewKeptEverythingCarved, setting: "view_kept" };
        case "view_from_height":
          return {
            text: values.isTrue("others_remain") ? words.viewHeightAllDecidedCarved : words.viewHeightEverythingCarved(values.text("from_height_m")),
            setting: "view_from_height_m",
          };
        case "performance_kept":
          return { text: words.performanceEverythingCarved, setting: "performance_kept" };
        case "cutoff":
          return { text: values.isTrue("others_remain") ? words.allDecidedCarved : words.everythingCarved, setting: replacingSettingOf("threshold", mode) };
      }
      return null;
    case "nothing_carved":
      switch (values.text("rule")) {
        case "view_kept":
          return { text: words.viewKeptNothingCarved, setting: "view_kept" };
        case "view_from_height": {
          const height = values.text("from_height_m");
          const text = values.isTrue("beside_kept_volume") ? words.viewHeightNothingDecidedCarved(height) : words.viewHeightNothingCarved(height);
          return { text, setting: "view_from_height_m" };
        }
        case "cutoff":
          return values.isTrue("no_scores") ? { text: words.nothingScored, setting: null }
            : { text: words.nothingCarved, setting: replacingSettingOf("threshold", mode) };
      }
      return null;
    case "nothing_left_to_carve":
      return { text: words.nothingLeftToCarve, setting: null };
    case "threshold_value_disagrees": {
      const setting = values.text("setting");
      return { text: setting === "view_kept" ? words.viewKeptDisagrees : words.thresholdValueDisagrees, setting };
    }
    case "performance_kept_not_reached":
      return { text: words.performanceNotReached(values.text("most_percent"), values.isTrue("kept_volume_in_the_way")), setting: "performance_kept" };
    case "performance_no_open_rays":
      return { text: words.performanceNoOpenRays, setting: null };
    case "settings_unused_by_mode":
      return { text: words.settingsUnused(values.names("settings").map(labelOf)), setting: null };
    case "smoothing_radius_clipped":
      return { text: words.smoothingClipped(values.text("radius_m")), setting: "score_smoothing" };
    case "edge_taper_ignored":
      return { text: words.edgeTaperIgnored, setting: "edge_taper" };
    case "edge_taper_excluded_component":
      return { text: words.edgeTaperExcluded, setting: "edge_taper" };
    case "test_points_blocked": {
      const blocked = values.count("points"), total = values.count("all_points");
      const lookingAt = values.text("looking_at");
      if (lookingAt !== "regions" && lookingAt !== "targets") return { text: words.testPointsBlocked(blocked, total), setting: null };
      const lookedAt = lookingAt === "targets" ? words.theViewTargets : words.theFeatures;
      const text = values.isTrue("context_hides") ? words.viewPointsBlocked(blocked, total, lookedAt)
        : words.viewPointsBlockedBuildingsDoNotHide(blocked, total, lookedAt);
      return { text, setting: null };
    }
    case "test_surface_components_skipped":
      return { text: words.testSurfacesSkipped(values.text("counts")), setting: null };
    case "horizontal_test_surfaces":
      return { text: words.horizontalTestSurfaces(values.count("points"), values.count("all_points")), setting: "tilted_plane_angle_deg" };
    case "context_not_closed":
      return { text: words.contextNotClosed, setting: null };
    case "footprint_unreadable":
      return { text: words.footprintUnreadable, setting: null };
    case "footprint_mismatch":
      return { text: words.footprintMismatch(values.text("percent_outside")), setting: null };
    case "raised_part":
      return { text: words.raisedPart(values.text("height_m")), setting: null };
    case "no_plates_fit":
      return { text: words.noPlatesFit, setting: "min_plate_dimension" };
    case "nonfinite_scores":
      return { text: words.nonfiniteScores(values.text("percent")), setting: null };
    case "no_sun_vectors":
      return { text: words.noSunVectors, setting: "min_altitude" };
    case "no_sun_positions":
      return { text: words.noSunPositions, setting: "min_altitude" };
    case "study_surfaces_without_points":
      // The spacing is the study's own (its popover), not a setting of the form: no link.
      return { text: words.studySurfacesWithoutPoints(values.text("spacing_m"), values.count("points")), setting: null };
    case "zero_patch_weights":
      switch (values.text("cause")) {
        case "no_cold_hours":
          return { text: words.noColdHours, setting: "balance_temperature" };
        case "harm_exceeds_benefit":
          return { text: words.harmEverywhere, setting: "include_harm" };
        case "no_benefit":
          return { text: words.zeroWeights, setting: "start_month" };
        case "no_sun":
          return { text: words.noSunInPeriod, setting: "start_month" };
      }
      return null;
    case "dew_point_outside_fit":
      return { text: words.dewPointOutsideFit(values.text("dew_point_celsius"), values.text("lowest_celsius"), values.text("highest_celsius")), setting: "dew_point_celsius" };
    case "balance_point_unused":
      return { text: words.balancePointUnused, setting: null };
    case "ray_batch_size_clamped":
      return { text: words.rayBatchClamped(values.text("lowered_to")), setting: "ray_batch_size" };
    case "mesh_cleanup_kept_largest_part":
      return { text: words.keptLargestPart, setting: null };
    case "mesh_parts_removed":
      return { text: words.meshPartsRemoved(values.count("parts"), values.text("volume_m3")), setting: null };
    case "cleanup_removed_everything":
      return values.isTrue("parts_too_small") ? { text: words.cleanupRemovedEverything, setting: "min_voxels" }
        : { text: words.cleanupRemovedThinParts, setting: "voxel_size" };
    case "kept_volume_not_recorded":
      return { text: words.keptVolumeNotRecorded, setting: null };
    case "run_report_not_written":
      return { text: words.runReportNotWritten(values.isTrue("old_report_stays")), setting: null };
    case "site_rules_without_a_site":
      return { text: words.siteRulesWithoutASite([...values.names("names")]), setting: null };
    case "sites_with_one_name":
      return { text: words.sitesWithOneName([...values.names("names")]), setting: null };
    case "view_no_open_rays":
      return values.text("looking_at") === "targets" ? { text: words.viewNoOpenRaysToTargets, setting: null }
        : { text: words.viewNoOpenRays, setting: VIEW_FEATURES_SETTING };
    case "view_kept_not_reached":
      return { text: words.viewKeptNotReached(values.text("most_percent")), setting: "view_kept" };
    case "view_below_horizon_without_ground": {
      const name = values.text("region");
      const text = values.isTrue("terrain_blocks_nothing") ? words.viewBelowHorizonTerrainBlocksNothing(name) : words.viewBelowHorizonWithoutGround(name);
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
      return { text: words.viewNoSurfaceToStandOn(values.text("max_slope_deg")), setting: "viewpoint" };
    case "view_surfaces_too_steep":
      return { text: words.viewSurfacesTooSteep(values.count("points"), values.count("all_points"), values.text("max_slope_deg")), setting: "standing_max_slope_deg" };
    case "view_surfaces_suit_standing":
      return { text: words.viewSurfacesSuitStanding(values.count("points"), values.count("all_points"), values.text("max_slope_deg")), setting: "viewpoint" };
    case "view_height_above_points":
      return { text: words.viewHeightAbovePoints(values.text("from_height_m"), values.text("highest_point_m")), setting: "view_from_height_m" };
    case "view_counted_points_lose_view":
      return { text: words.viewCountedPointsLoseView(values.text("from_height_m"), values.text("kept_percent")), setting: "view_from_height_m" };
    case "experimental_mode":
      return { text: words.experimentalMode, setting: null };
  }
  return null;
}
