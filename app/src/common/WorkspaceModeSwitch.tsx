// The Design / Develop / Simulate / Inspect / Outputs switch of the top bar: Design is the pipeline (the steps beside the 3D view), Develop and
// Outputs have a panel of their own (the massing; every file to take away), Simulate and Inspect give the view the whole window (the studies;
// the orientation of the test surfaces). A group of toggle buttons, the pressed one is the mode in use; a mode that holds settings to fix
// shows the red mark of a step row, and its name says how many (design/workspace-modes.md, "Marks on the mode switch").
import { messages } from "../messages";

export type WorkspaceMode = "inputs" | "design" | "develop" | "simulate" | "inspect" | "outputs";

const MODES: WorkspaceMode[] = ["inputs", "design", "develop", "simulate", "inspect", "outputs"];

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
          <button key={choice} type="button" aria-pressed={mode === choice} onClick={() => onChange(choice)}
                  aria-label={toFix > 0 ? messages.modeWithFixes(name, toFix) : undefined}>
            {name}
            {toFix > 0 && <span className="step-mark step-mark-error" aria-hidden="true">!</span>}
          </button>
        );
      })}
    </div>
  );
}
