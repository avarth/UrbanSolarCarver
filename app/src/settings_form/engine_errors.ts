// The engine's config errors in the interface's words. An error goes under the settings it is about, so their fields are outlined
// and their folds open. One with a code is said in the interface's own sentence, from its values. Any other shows the engine's
// message, which is written for the YAML and the command line, with the labels in place of config names ("voxel_size").
import type { FieldErrorReply } from "../api_client/client";
import { inSentence, messages } from "../messages";
import { plainModeName } from "../modes";
import { ANALYSIS_PERIOD_FIELDS, presentedSettingOf, replacingSettingOf, SETTING_PRESENTATIONS, settingIsShownIn, settingView, thresholdIsShadowToleratedIn } from "./presentation";

/** A sentence of the interface for an engine error, under each of *settings*, or for the step when there are none. */
interface WordedError {
  settings: string[];
  message: string;
}

/** An engine error as the form shows it; *namesItsSettings*: the message says which settings it is about. */
export interface ShownConfigError extends WordedError {
  namesItsSettings: boolean;
}

// A config name in an engine message: a lower-case word with underscores ("voxel_size"), maybe followed by "=value".
const CONFIG_NAME = /\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b/g;
const QUOTED_MODE = /\bmode '([a-z_-]+)'/g;
const VIEW_MODE = "view";

const capitalised = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** The name the interface gives a setting in *mode*: its label, or for one of the six period settings its own field name. */
function shownNameOf(setting: string, mode: string): string {
  if (Object.hasOwn(messages.periodFieldNames, setting)) return messages.periodFieldNames[setting as keyof typeof messages.periodFieldNames];
  return settingView(setting, mode).label;
}

/** *message* with the labels of *mode* in place of config names and plain mode names in place of engine ones. */
function inInterfaceWords(message: string, mode: string, asSentence = true): string {
  const named = message
    .replace(QUOTED_MODE, (_whole, engineName: string) => plainModeName(engineName))
    .replace(CONFIG_NAME, (name) => (Object.hasOwn(SETTING_PRESENTATIONS, name) ? inSentence(shownNameOf(name, mode)) : name));
  return asSentence ? capitalised(named) : named;
}

/**
 * The interface's sentence for each code of the engine (SettingsCheckError in the package), or null where the mode has no setting to
 * send the person to.
 */
const WORDING_BY_CODE: Record<string, (error: FieldErrorReply, mode: string) => WordedError | null> = {
  day_not_in_month: ({ settings = [], values = {} }, mode) => ({
    settings,
    message: messages.dayNotInMonth(shownNameOf(settings[0], mode), Number(values.day), messages.monthNames[Number(values.month) - 1], Number(values.days_in_month)),
  }),
  analysis_period_incomplete: ({ values = {} }) => (
    { settings: [ANALYSIS_PERIOD_FIELDS[0]], message: messages.periodIncomplete(plainModeName(String(values.mode))) }),
  weather_file_missing: () => ({ settings: [], message: messages.weatherFileNeeded }),
  // A mode that reads only the sun's position (Sun hours) has the location in place of the file
  location_missing: () => ({ settings: [], message: messages.locationNeeded }),
  // Kept under the three fields, so it counts as settings to fix; they draw no error for it, the Location group's note says it.
  location_partly_given: ({ settings = [] }) => ({ settings, message: messages.locationPartlyTyped }),
  // A setting and a carving rule that were removed, in a criterion stored by an earlier version. carve_fraction is the only setting.
  setting_removed: (_error, mode) => (
    { settings: settingIsShownIn("performance_kept", mode) ? ["performance_kept"] : [], message: messages.removedCarveAmount }),
  threshold_method_removed: (_error, mode) => {
    const sentence = removedRuleSentenceOf("threshold", mode);
    return sentence === null ? null : { settings: ["threshold"], message: sentence };
  },
};
export const WORDED_SETTING_ERRORS: readonly string[] = Object.keys(WORDING_BY_CODE);

/**
 * Where the form shows an engine error of a save or a run in *mode*, and in which words. An error of a setting the mode does
 * not show (an error of a run, of a stored config.yaml) goes to the step with the setting's label, so it is never hidden.
 */
export function shownConfigErrorOf(error: FieldErrorReply, mode: string): ShownConfigError {
  const { field, message, code = "", settings = [] } = error;
  const worded = Object.hasOwn(WORDING_BY_CODE, code) ? WORDING_BY_CODE[code](error, mode) : null;
  if (worded !== null) return { ...worded, namesItsSettings: field === null };
  if (field === null) {
    const presented = settings.filter((name) => Object.hasOwn(SETTING_PRESENTATIONS, name));
    return { settings: presented, message: inInterfaceWords(message, mode), namesItsSettings: true };
  }
  if (field === "epw_path") return { settings: [], message: messages.weatherFileNeeded, namesItsSettings: true };
  // The engine names a part of a setting after a dot ("threshold.value"); the error goes under the setting the form shows.
  const setting = presentedSettingOf(field);
  // A setting the form has no field for: the mode by the name of its step, any other by the engine's name for it.
  if (setting === null) {
    const name = field === "mode" ? messages.modeGroupLabel : field;
    return { settings: [], message: messages.settingProblem(name, inInterfaceWords(message, mode, false)), namesItsSettings: true };
  }
  return { settings: [setting], message: inInterfaceWords(message, mode), namesItsSettings: settings.includes(setting) };
}

/**
 * The interface's sentence for a removed carving rule stored in *setting*, which names what replaces the rule in *mode*: a performance to
 * keep, Sun hours' cutoff, or one of a view criterion's two rules. Null in a mode that has no rule to set (the angle rule), where the
 * engine's message is shown in the interface's words.
 */
function removedRuleSentenceOf(setting: string, mode: string): string | null {
  if (replacingSettingOf(setting, mode) !== setting) return messages.removedCarvingRule;
  if (mode === VIEW_MODE) return messages.removedCarvingRuleOfView;
  return thresholdIsShadowToleratedIn(mode) ? messages.removedCarvingRuleOfCutoff : null;
}

/** An error on a setting the mode does not show, said for the step with the setting's name (once, when it already names it). */
export function errorOfHiddenSetting(setting: string, error: ShownConfigError, mode: string): string {
  return error.namesItsSettings ? error.message : messages.settingProblem(shownNameOf(setting, mode), error.message);
}
