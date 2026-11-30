// Whether the carving reruns by itself as its settings change: the project's choice (project.json), switched in the Carving group of
// the project settings window (CarvingUpdatesGroup). A choice an earlier version kept in this browser is moved into the project once,
// when the workspace opens. The switch shows the new choice at once and goes back when the service refuses it.
import { useEffect, useEffectEvent, useState } from "react";
import { reportServiceProblem, setCarvingUpdates, type ProjectDetail } from "../api_client/client";
import { useProjectSession } from "../api_client/project_session";
import { browserAutoUpdateChoice, forgetBrowserAutoUpdateChoice } from "../criteria/CarvingStep";
import { messages } from "../messages";
import { SettingTooltip } from "../settings_form/SettingTooltip";
import { Subheading } from "../settings_form/Subheading";

/** The Carving group of Settings (data-setting), whose switch the carving's reruns follow. */
export const CARVING_UPDATES_SETTING = "carving_updates_itself";

export interface CarvingUpdates {
  /** The carving reruns as its settings change. */
  carvingUpdatesItself: boolean;
  /** Shows *on* at once and stores it in the project; a refusal puts the switch back. */
  changeCarvingUpdates: (on: boolean) => void;
}

export function useCarvingUpdates(project: ProjectDetail): CarvingUpdates {
  const { token, onServiceProblem } = useProjectSession();
  const [carvingUpdatesItself, setCarvingUpdatesItselfShown] = useState(
    () => browserAutoUpdateChoice(project.name) ?? project.carving_updates_itself ?? true);
  const changeCarvingUpdates = (on: boolean) => {
    setCarvingUpdatesItselfShown(on);
    setCarvingUpdates(token, project.name, on).catch((error: unknown) => {
      if (!reportServiceProblem(error, onServiceProblem)) setCarvingUpdatesItselfShown(!on);
    });
  };
  const moveBrowserChoice = useEffectEvent(() => {
    const kept = browserAutoUpdateChoice(project.name);
    if (kept === null) return;
    forgetBrowserAutoUpdateChoice(project.name);
    if (kept !== (project.carving_updates_itself ?? true)) {
      setCarvingUpdates(token, project.name, kept).catch((error: unknown) => reportServiceProblem(error, onServiceProblem));
    }
  });
  useEffect(() => moveBrowserChoice(), []);
  return { carvingUpdatesItself, changeCarvingUpdates };
}

/** The Carving group of the project settings window: the switch Update when the threshold changes, with its help. */
export function CarvingUpdatesGroup({ on, onChange }: { on: boolean; onChange: (on: boolean) => void }) {
  return (
    <div className="setting-group" data-setting={CARVING_UPDATES_SETTING}>
      <Subheading className="setting-group-title">{messages.carvingGroup}</Subheading>
      <div className="setting-label-row">
        <label className="switch-row">
          <input type="checkbox" role="switch" className="setting-switch" checked={on}
                 onChange={(event) => onChange(event.target.checked)} />
          {messages.updateWhenThresholdChanges}
        </label>
        <SettingTooltip settingLabel={messages.updateWhenThresholdChanges} help={messages.updateWhenThresholdChangesHelp} />
      </div>
    </div>
  );
}
