// What a criterion protects (spec 7.2, design/test-surfaces-on-context.md): one switch per surface set of the project, on for the
// sets the criterion uses, under the hint of what its mode may protect. The sets are added, picked and named in the Site section
// (SurfaceSetsBox); without any the section says so, with a link there. A Views criterion's list of targets is the same list under its
// own hint and switch label (ViewTargetPicks). A set can be blocked: its switch cannot be turned on and the reason is under its name.
// A blocked set that is on already (a target ticked as a test surface while the criterion looked at distant features) can still be
// turned off, so the conflict the run refuses can be undone from either list. Pointing at a set's row draws the set in the 3D view
// (surface_set_pointing.ts).
import { useContext, useState } from "react";
import type { InputFileInfo } from "../api_client/client";
import { SurfaceSetPointingContext } from "../common/surface_set_pointing";
import { protectsHintOf } from "../common/SurfaceSetsBox";
import { usePointedRow } from "../hooks/row_pointing";
import { messages } from "../messages";
import { WarningIcon } from "../settings_form/SettingField";
import "../theme/panels.css";

interface SurfaceSetSwitchesProps {
  /** The project's surface sets. */
  sets: InputFileInfo[];
  /** The file names of the sets the criterion uses. */
  chosen: readonly string[];
  /** The criterion's mode, whose hint the section gives. */
  mode: string;
  /** Switches a set on or off for the criterion; resolves with the reason it could not, or null. */
  onToggle: (fileName: string, on: boolean) => Promise<string | null>;
  /** Opens the Site section, where sets are added. */
  onOpenSite: () => void;
  /** Why sets cannot be switched now (a run is in progress); null when they can. */
  disabledReason: string | null;
  /** The sets the 3D view cannot draw, one text each naming the file. */
  drawingProblems?: string[];
  /** The hint in place of the mode's. */
  hint?: string;
  /** The name of a set's switch, in place of "Use <set>". */
  switchLabel?: (shownName: string) => string;
  /** The sets whose switch cannot be turned on, by file name, each with its reason; one already on can be turned off. */
  blockedSets?: Readonly<Record<string, string>>;
}

export function SurfaceSetSwitches({ sets, chosen, mode, onToggle, onOpenSite, disabledReason, drawingProblems = [], hint, switchLabel = messages.useSurfaceSet,
                                    blockedSets = {} }: SurfaceSetSwitchesProps) {
  const [problem, setProblem] = useState<string | null>(null);
  const pointSurfaceSet = useContext(SurfaceSetPointingContext);
  const pointRow = usePointedRow<string>((file, pointed) => pointSurfaceSet?.(pointed ? file : null));
  const toggle = async (fileName: string, on: boolean) => {
    setProblem(null);
    setProblem(await onToggle(fileName, on));
  };
  return (
    <div className="surface-set-switches">
      <p className="input-box-hint">{hint ?? protectsHintOf(mode)}</p>
      {sets.length === 0 ? (
        <p className="surface-set-note">
          {messages.noSurfaceSets}{" "}
          <button type="button" className="link-button" onClick={onOpenSite}>{messages.openInputs}</button>
        </p>
      ) : (
        <div className="surface-set-list">
          {sets.map((set) => {
            const name = set.shown_name ?? set.name;
            const on = chosen.includes(set.name);
            const blocked = blockedSets[set.name] !== undefined;
            return (
              <label key={set.name} className="surface-set-row" title={set.shown_name !== set.name ? set.name : undefined} {...pointRow(set.name, set.name)}>
                <span className="surface-set-label">
                  <span className="input-file-name">{name}</span>
                  <span className="input-file-detail">{messages.triangleCount(set.triangle_count)}</span>
                  {blocked && <span className="input-file-detail surface-set-reason">{blockedSets[set.name]}</span>}
                </span>
                <input type="checkbox" role="switch" className="setting-switch" aria-label={switchLabel(name)} checked={on}
                       disabled={disabledReason !== null || (blocked && !on)} onChange={(event) => void toggle(set.name, event.target.checked)} />
              </label>
            );
          })}
        </div>
      )}
      {[...(problem === null ? [] : [problem]), ...drawingProblems].map((text) => <p key={text} className="input-box-problem"><WarningIcon />{text}</p>)}
    </div>
  );
}
