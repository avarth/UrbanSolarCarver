// The folded sections of a criterion's panel (CriterionPanel): which section holds a setting, the one line each says while it is
// closed, and the settings to fix in each. Carving rule starts open; Test surfaces, Mode and Settings start closed (Test surfaces opens when the criterion has none).
import { messages } from "../messages";
import { periodFromSettings, periodInWords, type AnalysisPeriodField } from "../settings_form/analysis_period";
import { defaultValue, sameValue, settingIsRead, shownValue, type FormState } from "../settings_form/form_state";
import { ANALYSIS_PERIOD_FIELDS, fieldSettingOf, presentedSettingOf, SETTING_PRESENTATIONS, settingIsShownIn, settingView, unitBesideValue } from "../settings_form/presentation";
import { storedThresholdOf } from "../settings_form/stored_threshold";
import { thresholdControlOf, viewRuleOf } from "./CarvingStep";
import { askedShareText } from "./performance_curve";
import { performanceToKeepOf } from "./PerformanceToKeep";
import { formattedNumber, withUnit } from "../format_numbers";
import { fieldsWithErrors } from "../settings_form/SettingsStep";

export type PanelSectionId = "test_surfaces" | "settings" | "carving";

/** The sections in the order of the panel. */
export const PANEL_SECTIONS: readonly PanelSectionId[] = ["test_surfaces", "settings", "carving"];

export const DEFAULT_OPEN_SECTIONS: ReadonlySet<PanelSectionId> = new Set(["carving"]);

const PLANE_ANGLE = "tilted_plane_angle_deg";

/** The section whose field shows a setting: Carving rule for a carving setting, Settings for the others. */
export function sectionOfSetting(name: string): PanelSectionId {
  const presented = presentedSettingOf(name);
  return presented !== null && SETTING_PRESENTATIONS[presented].step === "carving" ? "carving" : "settings";
}

/** "windows.ply"; "a.ply, b.ply"; "3 files"; "None yet". */
export function testSurfacesSummary(files: string[]): string {
  if (files.length === 0) return messages.noTestSurfacesYet;
  if (files.length === 1) return files[0];
  if (files.length === 2) return messages.twoFileNames(files[0], files[1]);
  return messages.fileCount(files.length);
}

/**
 * A mode that reads an analysis period: the period in words, "21 Dec, 7 to 19 h". The angle rule: its angle, "45 °", or that there is
 * one per direction. A view criterion that picks features: their names, "Sea, Hills". Another mode: "Starting values" while none of
 * the criterion's settings in Settings differs from the mode's starting values, else "2 settings changed".
 */
export function criterionSettingsSummary(form: FormState, criterionKeys: ReadonlySet<string>, pickedFeatureNames: readonly string[] = []): string {
  if (settingIsShownIn(ANALYSIS_PERIOD_FIELDS[0], form.mode)) {
    const settings = Object.fromEntries(ANALYSIS_PERIOD_FIELDS.map((name) => [name, shownValue(form, name)])) as Record<AnalysisPeriodField, number | null>;
    const period = periodFromSettings(settings);
    if (period !== null) return periodInWords(period);
  }
  if (settingIsShownIn(PLANE_ANGLE, form.mode)) {
    const angle = shownValue(form, PLANE_ANGLE);
    if (typeof angle === "number") return withUnit(formattedNumber(angle), "°");
    if (Array.isArray(angle)) return messages.anglesPerDirectionSummary;
  }
  if (form.mode === "view" && pickedFeatureNames.length > 0) return pickedFeatureNames.join(", ");
  const changedFields = new Set(Object.entries(form.userValues)
    .filter(([name, value]) => criterionKeys.has(name) && SETTING_PRESENTATIONS[name]?.step === "settings" && settingIsShownIn(name, form.mode)
      && settingIsRead(form, settingView(name, form.mode)) && !sameValue(value, defaultValue(form, name)))
    .map(([name]) => fieldSettingOf(name)));
  return changedFields.size === 0 ? messages.startingValues : messages.settingsChanged(changedFields.size);
}

/**
 * "Performance to keep 70 %", "Whole view kept", "Whole view kept from 12 m up" or "Required view 75 %" (a view criterion's own rules), "Cutoff 1.5 m²·h" (a fixed cutoff, in Shade allowed per voxel's unit or, in a weighted mode, the mode's score
 * unit), that the config names a rule the app does not offer, or the angle rule's line.
 */
export function carvingRuleSummary(form: FormState, scoreUnit = ""): string {
  const control = thresholdControlOf(form.mode);
  if (control === null) return messages.angleRuleSummary;
  const storedRule = storedThresholdOf(shownValue(form, "threshold"));
  if (control.name === "threshold" || storedRule?.method === "cutoff") {
    // Shade allowed per voxel unset is a cutoff at 0, as the engine applies it.
    const cutoff = storedRule?.method === "cutoff" && storedRule.value !== null ? storedRule.value : 0;
    return messages.cutoffSummary(withUnit(formattedNumber(cutoff), control.name === "threshold" ? unitBesideValue(control) : scoreUnit));
  }
  const rule = viewRuleOf(form);
  if (rule === "view_from_height") {
    const height = shownValue(form, "view_from_height_m");
    return typeof height === "number" && height > 0 ? messages.wholeViewKeptFromSummary(withUnit(formattedNumber(height), messages.units.metres)) : messages.wholeViewKeptSummary;
  }
  if (rule === "view_kept") {
    const viewKept = shownValue(form, "view_kept");
    return typeof viewKept === "number" ? messages.requiredViewSummary(withUnit(formattedNumber(viewKept * 100), messages.units.percent)) : messages.carvingRuleChoices.view_kept;
  }
  const performanceToKeep = form.mode === "view" ? null : performanceToKeepOf(form);
  return performanceToKeep === null ? messages.ruleFromConfigSummary : messages.performanceKeptSummary(askedShareText(performanceToKeep));
}

/**
 * The settings to fix in each section: the criterion's fields with an error of its last save, counted as the steps count them
 * (fieldsWithErrors), and the messages that name no setting, which Settings shows.
 */
export function settingsToFixBySection(form: { fieldErrors: FormState["fieldErrors"]; stepErrors: readonly string[]; mode?: string }, criterionKeys: ReadonlySet<string>)
  : Partial<Record<PanelSectionId, number>> {
  const counts: Partial<Record<PanelSectionId, number>> = {};
  const count = (section: PanelSectionId, added: number) => { if (added > 0) counts[section] = (counts[section] ?? 0) + added; };
  for (const name of fieldsWithErrors(form.fieldErrors, form.mode)) if (criterionKeys.has(name)) count(sectionOfSetting(name), 1);
  count("settings", form.stepErrors.length);
  return counts;
}
