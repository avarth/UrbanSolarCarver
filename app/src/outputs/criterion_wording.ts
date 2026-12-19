// A criterion's period (or angle, or settings changed) and carving rule, worded as its card's Settings and Carving rule sections word
// them (CriterionPanel), from its stored settings: the project report's line for each criterion.
import type { CriterionEntry } from "../api_client/client";
import { STANDING_SLOPE, VIEWPOINT_SETTING } from "../viewer/viewpoint";
import { carvingRuleSummary, criterionSettingsSummary } from "../criteria/section_summaries";
import { messages } from "../messages";
import { formattedNumber, withUnit } from "../format_numbers";
import { ANALYSIS_PERIOD_FIELDS, BALANCE_TEMPERATURE_FIELDS, SETTING_PRESENTATIONS, settingIsShownIn, settingView, toDisplayValue, unitBesideValue } from "../settings_form/presentation";
import { defaultValue, sameValue, settingIsRead, shownValue, type FormState } from "../settings_form/form_state";

const PLANE_ANGLE = "tilted_plane_angle_deg", FAR = "floor_area_ratio", VIEWPOINT_SETTINGS: readonly string[] = ["viewpoint", "person_height_m", "standing_max_slope_deg"];

/** A criterion in the report's words: its period, angle or features in view; the other settings the user changed, as label and value;
 *  and its carving rule. */
export interface CriterionWords {
  settingsLine: string | null;
  changedSettings: [string, string][];
  ruleLine: string;
}

/** A setting's value as its field shows it; null for one that has no short form (a table of values). */
function valueInWords(name: string, value: unknown, mode: string): string | null {
  const view = settingView(name, mode), shown = toDisplayValue(name, value);
  if (typeof shown === "boolean") return shown ? messages.report.yes : messages.report.no;
  if (typeof shown === "number") return name === FAR ? formattedNumber(shown) : withUnit(formattedNumber(shown), view.display === "percent" ? messages.units.percent : unitBesideValue(view, shown));
  return typeof shown === "string" ? (name === "viewpoint" ? messages.viewpoints[shown] : shown) : null;
}

/** The project's settings *names* as label and value; one without a value (no limit set) is left out. */
export function settingsInWords(form: FormState, names: readonly string[]): [string, string][] {
  return names.flatMap((name): [string, string][] => {
    const value = shownValue(form, name), shown = value == null ? null : valueInWords(name, value, "");
    return shown === null ? [] : [[settingView(name, "").label, shown]];
  });
}

/** *form*'s schema and modes with *entry*'s settings as the user's (those that differ from its mode's starting values, as a stored form
 *  reads them); its period or settings line (null at the starting values: a card's "Starting values" says nothing in a report) and its
 *  carving rule with the mode's score unit. A view criterion's line names what it keeps in view (*pickedNames*), as its card does. */
export function criterionWording(form: FormState, entry: CriterionEntry, criterionKeys: ReadonlySet<string>, scoreUnitOf: (mode: string) => string,
                                 pickedNames: readonly string[] = []): CriterionWords {
  const settings = entry.settings ?? {};
  const mode = String(settings.mode ?? form.mode);
  const starting = form.startingValuesByMode[mode] ?? {};
  const userValues = Object.fromEntries(Object.entries(settings).filter(([name, value]) =>
    name !== "mode" && !(name in starting && sameValue(value, starting[name]))));
  const criterionForm: FormState = { ...form, mode, userValues };
  const energyWeighted = entry.energy_weighted ?? false;
  const readKeys = energyWeighted ? new Set([...criterionKeys].filter((name) => !(BALANCE_TEMPERATURE_FIELDS as readonly string[]).includes(name))) : criterionKeys;
  const summary = energyWeighted ? criterionSettingsSummary(criterionForm, readKeys) : criterionSettingsSummary(criterionForm, readKeys, pickedNames);
  const changed = Object.entries(userValues).filter(([name, value]) => readKeys.has(name) && SETTING_PRESENTATIONS[name]?.step === "settings" && settingIsShownIn(name, mode)
    && !(ANALYSIS_PERIOD_FIELDS as readonly string[]).includes(name) && name !== PLANE_ANGLE && settingIsRead(criterionForm, settingView(name, mode)) && !sameValue(value, defaultValue(criterionForm, name)));
  // A card counts the settings changed; the report names them
  const countsChanges = summary === messages.startingValues || summary === messages.settingsChanged(changed.length);
  const settingsLine = energyWeighted ? messages.energyWeightedSummary(summary) : countsChanges ? null : summary;
  // Where a view criterion looks from is named also at its defaults
  const viewpoint = VIEWPOINT_SETTINGS.filter((name) => settingIsShownIn("viewpoint", mode) && (name !== "person_height_m" || shownValue(criterionForm, "viewpoint") === "standing") && settingIsRead(criterionForm, settingView(name, mode)))
    .map((name): [string, unknown] => [name, shownValue(name === VIEWPOINT_SETTING ? criterionForm : form, name)]);       // the person is the project's
  const changedSettings = [...viewpoint, ...changed.filter(([name]) => !VIEWPOINT_SETTINGS.includes(name))].flatMap(([name, value]): [string, string][] => {
    const shown = valueInWords(name, value, mode);
    return shown === null ? [] : [[name === STANDING_SLOPE ? messages.viewSlopeLimitInReport : settingView(name, mode).label, shown]];
  });
  return { settingsLine, changedSettings, ruleLine: carvingRuleSummary(criterionForm, scoreUnitOf(mode)) };
}
