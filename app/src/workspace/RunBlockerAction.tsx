// The link beside the reason why a run cannot start.
//
// The link leads to what the reason names: another criterion, or a setting
// outside the Criteria step. A reason about the shown criterion has no link.
import type { WorkspaceCriteria } from "../criteria/use_workspace_criteria";
import { messages } from "../messages";
import type { FormState } from "../settings_form/form_state";
import { fieldSettingOf } from "../settings_form/presentation";
import { placeOfSetting } from "../settings_form/SettingsStep";
import { LOCATION_SETTINGS } from "../settings_form/site_location";
import type { SettingPlace } from "../stages";
import type { Navigation } from "./use_navigation";

/** Name under which the weather file's box takes the focus, as a setting does. */
export const WEATHER_SETTING = "weather_file";
const MESH_FORMAT_SETTING = "final_mesh_format";

interface RunBlockerActionProps {
  /** Place of the setting that the reason names. Null if in Criteria. */
  place: SettingPlace | null;
  /** Another criterion that is on and has no test surfaces. */
  criterion: { id: string; name: string } | null;
  showCriterion: WorkspaceCriteria["selection"]["showCriterion"];
  navigation: Navigation;
  sharedForm: FormState;
  criterionKeys: ReadonlySet<string>;
  /** Whether the location is missing, and not the weather file. */
  lacksLocation: boolean;
}

export function RunBlockerAction({ place, criterion, showCriterion, navigation, sharedForm, criterionKeys, lacksLocation }: RunBlockerActionProps) {
  const link = (label: string, onClick: () => void) => (
    <button type="button" className="link-button run-button-reason-action" onClick={onClick}>{label}</button>
  );
  /** Focuses the first shared setting with an error in that place. */
  const focusFirstError = (where: SettingPlace): boolean => {
    const name = Object.keys(sharedForm.fieldErrors).find((setting) => placeOfSetting(setting, criterionKeys) === where);
    if (name !== undefined) navigation.focusSettingInPanel(fieldSettingOf(name));
    return name !== undefined;
  };

  if (criterion !== null) {
    return link(messages.openCriterion(criterion.name), () => {
      navigation.openTheStep("criteria");
      showCriterion(criterion.id, () => navigation.panelSections.onOpenSections(["test_surfaces"]));
    });
  }
  if (place === "outputs") return link(messages.openOutputs, () => navigation.focusSettingInPanel(MESH_FORMAT_SETTING));
  if (place === "inputs") {
    return link(messages.openInputs, () => {
      if (focusFirstError("inputs")) return;
      navigation.goToInputs("location");
      navigation.setSettingToFocus({ name: lacksLocation ? LOCATION_SETTINGS[0] : WEATHER_SETTING });
    });
  }
  if (place === "project_settings") {
    return link(messages.openProjectSettings, () => {
      if (!focusFirstError("project_settings")) navigation.openSettings();
    });
  }
  return null;
}
