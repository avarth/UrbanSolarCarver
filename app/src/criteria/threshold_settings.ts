// The settings that decide how much a criterion carves, and what each control of the carving rule writes to them (CarvingStep): the
// cutoff of Sun hours, and the two rules of a view criterion with the setting each one reads.
import { shownValue, type FormState } from "../settings_form/form_state";
import { storedThresholdOf } from "../settings_form/stored_threshold";
import { cutoffStep, roundedToStep } from "./cutoff_preview";

// The settings that decide the cutoff: the rule (and its value), the performance to keep, the view kept and the height.
export const THRESHOLD_SETTINGS = ["threshold", "performance_kept", "view_kept", "view_from_height_m"] as const;

/** The threshold settings of *values* as one text, to tell whether two sets of settings cut the same. */
export const thresholdSettingsKey = (values: Record<string, unknown>) => JSON.stringify(THRESHOLD_SETTINGS.map((name) => values[name] ?? null));

/** The cutoff the form sets in Sun hours: Shade allowed per voxel, 0 when unset, as the engine applies it. */
export function cutoffTheFormSets(form: FormState): number {
  const storedRule = storedThresholdOf(shownValue(form, "threshold"));
  return storedRule?.method === "cutoff" && storedRule.value !== null ? storedRule.value : 0;
}

/** The settings of a cutoff let go on the histogram: the cutoff rounded as the slider rounds it. */
export function cutoffSettings(cutoff: number, highestScore: number): Record<string, unknown> {
  return { threshold: { method: "cutoff", value: roundedToStep(cutoff, cutoffStep(highestScore)) } };
}

/** The two rules a view criterion offers: Whole view and Share of the view. */
export type ViewRule = "view_from_height" | "view_kept";

// The settings of a view criterion's two rules: Whole view's height and Share of the view's share.
export const VIEW_RULE_SETTINGS = ["view_from_height_m", "view_kept"] as const;
export type ViewRuleSetting = (typeof VIEW_RULE_SETTINGS)[number];

/** The setting whose value *rule* reads. */
export const settingOfViewRule = (rule: ViewRule): ViewRuleSetting => (rule === "view_from_height" ? "view_from_height_m" : "view_kept");

/**
 * The settings of one of a view criterion's rules at a value in the engine's units (metres, a share from 0 to 1): the rule's method and
 * value, and the setting of the other rule unset, as the engine warns about a setting its rule does not read.
 */
export function viewRuleSettings(rule: ViewRule, value: unknown): Record<string, unknown> {
  return rule === "view_from_height"
    ? { threshold: { method: "view_from_height" }, view_from_height_m: value, view_kept: null }
    : { threshold: { method: "view_kept" }, view_kept: value, view_from_height_m: null };
}
