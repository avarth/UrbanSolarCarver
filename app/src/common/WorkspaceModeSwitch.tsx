// The Inputs / Envelope / Develop / Simulate / Outputs switch of the top bar: Inputs holds the site's files and the location, Envelope is the
// pipeline (the steps beside the 3D view), Develop and Outputs have a panel of their own (the massing; every file to take away), Simulate
// gives the view the whole window (the studies). The check of the geometry ("inspect", the orientation of the test surfaces) is part of
// Inputs: opened from its Check geometry, it has no button, and Inputs stays pressed while it is shown; pressing Inputs leaves it
// (design/workspace-modes.md, "Inputs"). A group of toggle buttons, the pressed one is the mode in use; a mode that holds settings to fix
// shows the red mark of a step row, and its name says how many (design/workspace-modes.md, "Marks on the mode switch").
import { messages } from "../messages";

export type WorkspaceMode = "inputs" | "design" | "develop" | "simulate" | "inspect" | "outputs";

/** The modes with a button: every mode but the check, which Inputs opens. */
type SwitchMode = Exclude<WorkspaceMode, "inspect">;
const MODES: SwitchMode[] = ["inputs", "design", "develop", "simulate", "outputs"];

/** The button pressed for a mode: its own, or Inputs for the check. */
const pressedFor = (mode: WorkspaceMode): SwitchMode => (mode === "inspect" ? "inputs" : mode);

interface WorkspaceModeSwitchProps {
  mode: WorkspaceMode;
  onChange: (mode: WorkspaceMode) => void;
  /** How many settings to fix each mode holds; a mode absent or at 0 shows no mark. */
  settingsToFix?: Partial<Record<WorkspaceMode, number>>;
}

export function WorkspaceModeSwitch({ mode, onChange, settingsToFix = {} }: WorkspaceModeSwitchProps) {
  return (
    <div className="segmented-switch workspace-mode-switch" role="group" aria-label={messages.workspaceModeLabel}>
      {MODES.map((choice) => {
        const name = messages.workspaceModes[choice];
        const toFix = settingsToFix[choice] ?? 0;
        return (
          <button key={choice} type="button" aria-pressed={pressedFor(mode) === choice} onClick={() => onChange(choice)}
                  aria-label={toFix > 0 ? messages.modeWithFixes(name, toFix) : undefined}>
            {name}
            {toFix > 0 && <span className="step-mark step-mark-error" aria-hidden="true">!</span>}
          </button>
        );
      })}
    </div>
  );
}
