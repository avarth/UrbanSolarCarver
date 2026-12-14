// What Inspect puts over the 3D view: the Geometries panel at the top left (FilesPanel), and under it Back to inputs, a button of its own. The view itself draws the orientation of the test
// surfaces (the inspect_surfaces layer, given by useInspectView); ProjectWorkspace gives both to ViewerPane. Nothing in Inspect runs
// the engine or changes a setting; Save and Restore original wait while a run of the project goes on.
import { useEffect, useRef, type ReactNode } from "react";
import { messages } from "../messages";
import type { Point3 } from "../viewer/local_origin";
import { FilesPanel } from "./FilesPanel";
import type { InspectionHook } from "./use_inspection";
import "./inspect.css";

interface InspectViewProps {
  inspection: InspectionHook;
  origin: Point3;
  /** Why Save and Restore original cannot be pressed now (a run of the project); null when they can. */
  saveDisabledReason: string | null;
  /** The notice of input files changed in the project folder or missing from it, at the top of the Geometries panel. */
  notice?: ReactNode;
  /** Back to inputs, under the Geometries panel: the check is opened from Inputs, and leaves to it. */
  onBack: () => void;
}

/** After a save or restore that made analyses out of date: says so, with the way to Envelope, where the analysis runs. */
export function AnalysisOutOfDateNotice({ criteria, onGoToEnvelope }: { criteria: number; onGoToEnvelope?: () => void }) {
  return (
    <div className="input-changes-notice" role="status">
      <p>{messages.analysisOutOfDateAfterSave(criteria)}</p>
      {onGoToEnvelope !== undefined && <button type="button" className="secondary-button" onClick={onGoToEnvelope}>{messages.goToEnvelope}</button>}
    </div>
  );
}

function BackArrowIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M13 8H3M7 4L3 8l4 4" />
    </svg>
  );
}

export function InspectView({ inspection, origin, saveDisabledReason, notice, onBack }: InspectViewProps) {
  // The check opens from Check geometry in Inputs' panel, which hides: the focus follows to Back to inputs, not to the page's start
  const backButton = useRef<HTMLButtonElement>(null);
  useEffect(() => backButton.current?.focus(), []);
  return (
    <div className="inspect-view" data-covers-view-left>
      <FilesPanel inspection={inspection} origin={origin} saveDisabledReason={saveDisabledReason} notice={notice} />
      {/* Under the panel, folded or not: the way back is always in view */}
      <button ref={backButton} type="button" className="secondary-button inspect-back" onClick={onBack}>
        <BackArrowIcon />
        {messages.backToInputs}
      </button>
    </div>
  );
}
