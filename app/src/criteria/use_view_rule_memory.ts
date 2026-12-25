// The value each of a view criterion's two rules last had (CarvingStep). Choosing a rule unsets the other rule's setting, as the engine
// warns about a setting its rule does not read, so without this memory Share of the view and back to Whole view would start the height
// again at 0. Nothing of it is saved, and it lasts only while the criterion stays selected: its panel, and the carving step with it, is
// made anew when another criterion is selected (ProjectWorkspace keys the panel by criterion).
import { useRef } from "react";
import { shownValue, type FormState } from "../settings_form/form_state";
import { settingOfViewRule, VIEW_RULE_SETTINGS, viewRuleSettings, type ViewRule, type ViewRuleSetting } from "./threshold_settings";

/**
 * The settings a view criterion takes when one of its rules is chosen: the rule, with the value it starts at, and the other rule's
 * setting unset. A rule starts at the value the form holds for its setting; without one, at the value it had when the user left it;
 * and before that at the setting's default. The values the form holds at the choice are remembered for the next one.
 * *criterionId*: whose values they are; absent, there is one criterion.
 */
export function useViewRuleMemory(form: FormState, criterionId: string | undefined): (chosen: ViewRule) => Record<string, unknown> {
  // By criterion and setting ("criterion/view_kept")
  const lastValues = useRef(new Map<string, unknown>());
  const keyOf = (setting: ViewRuleSetting) => `${criterionId ?? ""}/${setting}`;
  const rememberValuesOfForm = () => {
    for (const setting of VIEW_RULE_SETTINGS) {
      const value = form.userValues[setting];
      if (value !== undefined && value !== null) lastValues.current.set(keyOf(setting), value);
    }
  };
  const startValueOf = (setting: ViewRuleSetting) => {
    const held = form.userValues[setting];
    if (held !== undefined && held !== null) return held;
    const remembered = lastValues.current.get(keyOf(setting));
    return remembered !== undefined ? remembered : shownValue(form, setting);
  };
  return (chosen) => {
    rememberValuesOfForm();
    return viewRuleSettings(chosen, startValueOf(settingOfViewRule(chosen)));
  };
}
