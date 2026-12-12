// What a Views criterion looks at: the choice between distant features and targets (ViewLookAt), and, under Targets, the tick list of the
// project's surface sets (ViewTargetPicks), the same list the test surfaces come from, in the form of the test-surface switches. A set
// that is a test surface of the criterion cannot be a target, and the other way round (the service refuses both).
import { useId } from "react";
import type { InputFileInfo, ViewLookAt } from "../api_client/client";
import { messages } from "../messages";
import { SurfaceSetSwitches } from "./SurfaceSetSwitches";

const CHOICES: readonly ViewLookAt[] = ["features", "targets"];

export interface ViewLookAtProps {
  lookAt: ViewLookAt;
  onChange: (lookAt: ViewLookAt) => void;
  /** The choice cannot be changed now (a run is in progress). */
  disabled: boolean;
}

/** "Look at": Distant features or Targets. */
export function ViewLookAt({ lookAt, onChange, disabled }: ViewLookAtProps) {
  const labelId = useId();
  const text = messages.viewLookAt;
  return (
    <div className="setting-field view-look-at" data-setting="view_look_at">
      <span id={labelId} className="setting-label">{text.heading}</span>
      <div className="segmented-switch" role="group" aria-labelledby={labelId}>
        {CHOICES.map((choice) => (
          <button key={choice} type="button" aria-pressed={lookAt === choice} disabled={disabled}
                  onClick={() => { if (choice !== lookAt) onChange(choice); }}>
            {text[choice]}
          </button>
        ))}
      </div>
    </div>
  );
}

export interface ViewTargetPicksProps {
  /** The project's surface sets. */
  sets: InputFileInfo[];
  /** The file names of the sets the criterion picks as targets. */
  picked: readonly string[];
  /** The file names of the criterion's test surfaces. */
  testSurfaceFiles: readonly string[];
  /** Saves the picks: the files of the ticked sets in the order of *sets*. */
  onPick: (files: string[]) => void;
  /** Opens the Site section, where sets are added. */
  onOpenSite: () => void;
  /** Why the ticks cannot be changed now (a run is in progress); null when they can. */
  disabledReason: string | null;
  /** One line under the list: why the last pick was refused; absent: none. */
  problem?: string | null;
}

export function ViewTargetPicks({ sets, picked, testSurfaceFiles, onPick, onOpenSite, disabledReason, problem = null }: ViewTargetPicksProps) {
  const text = messages.viewTargetPicks;
  const ticked = sets.filter((set) => picked.includes(set.name)).map((set) => set.name);
  const toggle = async (fileName: string, on: boolean) => {
    onPick(sets.filter((set) => (set.name === fileName ? on : ticked.includes(set.name))).map((set) => set.name));
    return null;
  };
  const usedAsTestSurface = Object.fromEntries(testSurfaceFiles.map((fileName) => [fileName, text.usedAsTestSurface]));
  return (
    <div className="view-target-picks" data-setting="view_targets">
      <SurfaceSetSwitches sets={sets} chosen={ticked} mode="view" onToggle={toggle} onOpenSite={onOpenSite} disabledReason={disabledReason}
                          hint={text.hint} switchLabel={text.tickLabel} blockedSets={usedAsTestSurface} />
      {problem !== null && <p className="setting-error" role="alert">{problem}</p>}
      {ticked.length === 0 && <p className="view-target-picks-needs">{text.needsPick}</p>}
    </div>
  );
}
