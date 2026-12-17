// A criterion's period (or angle, or settings changed) and carving rule, worded as its card's Settings and Carving rule sections word
// them (CriterionPanel), from its stored settings: the project report's line for each criterion.
import type { CriterionEntry } from "../api_client/client";
import { carvingRuleSummary, criterionSettingsSummary } from "../criteria/section_summaries";
import { messages } from "../messages";
import { BALANCE_TEMPERATURE_FIELDS } from "../settings_form/presentation";
import { sameValue, type FormState } from "../settings_form/form_state";

/** *form*'s schema and modes with *entry*'s settings as the user's (those that differ from its mode's starting values, as a stored form
 *  reads them); its period or settings line (null at the starting values: a card's "Starting values" says nothing in a report) and its
 *  carving rule with the mode's score unit. A view criterion's line names what it keeps in view (*pickedNames*), as its card does. */
export function criterionWording(form: FormState, entry: CriterionEntry, criterionKeys: ReadonlySet<string>, scoreUnitOf: (mode: string) => string,
                                 pickedNames: readonly string[] = []) {
  const settings = entry.settings ?? {};
  const mode = String(settings.mode ?? form.mode);
  const starting = form.startingValuesByMode[mode] ?? {};
  const userValues = Object.fromEntries(Object.entries(settings).filter(([name, value]) =>
    name !== "mode" && !(name in starting && sameValue(value, starting[name]))));
  const criterionForm: FormState = { ...form, mode, userValues };
  const energyWeighted = entry.energy_weighted ?? false;
  const readKeys = energyWeighted ? new Set([...criterionKeys].filter((name) => !(BALANCE_TEMPERATURE_FIELDS as readonly string[]).includes(name))) : criterionKeys;
  const summary = energyWeighted ? criterionSettingsSummary(criterionForm, readKeys) : criterionSettingsSummary(criterionForm, readKeys, pickedNames);
  const settingsLine = energyWeighted ? messages.energyWeightedSummary(summary) : summary === messages.startingValues ? null : summary;
  return { settingsLine, ruleLine: carvingRuleSummary(criterionForm, scoreUnitOf(mode)) };
}
