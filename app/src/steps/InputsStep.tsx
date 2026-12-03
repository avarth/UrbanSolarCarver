// The Site step (UX 5.2, spec 7.1; named Inputs until design/new-project-setup.md): one box per input, in this order: the context
// (optional), the project's test surfaces as surface sets (SurfaceSetsBox), which the criteria and studies choose among, the terrain
// (optional), the base image (optional, base_image/BaseImageBox.tsx), and the sites or the maximum volume. Each has "Import" (picker, or drop the files onto the box) and a remove button
// per file; under the boxes the size of all inputs together and the warning when it does not look like metres. The boxes are
// common/InputBox.tsx; the weather file is in the project settings (ProjectSettingsDialog).
// While a run of the project is active the service refuses uploads and removals, so both are disabled with the reason. Under the boxes,
// how many removed files the project folder keeps (inputs/removed/), with Show to open that folder.
import { useState, type ReactNode } from "react";
import type { InputFileInfo } from "../api_client/client";
import { InputBox, type AddInputFiles, type InputRole, type RemoveInputFile } from "../common/InputBox";
import { messages } from "../messages";
import { WarningIcon } from "../settings_form/SettingField";
import type { Bounds3 } from "../viewer/local_origin";
import { sizeWarning } from "../viewer/size_check";
import { formatNumber, formattedNumber } from "../format_numbers";
import { plainModeName } from "../modes";
import "../theme/panels.css";

/**
 * "Carved by Daylight, then Sun hours. ..." for a project that was carved further with an earlier version of the app (its
 * record stays, spec 9); null for one that was not.
 */
export function carvedByNote(chain: readonly { mode: string }[]): string | null {
  return chain.length === 0 ? null : messages.carvedBy(chain.map((step) => plainModeName(step.mode)).join(", then "));
}

const NO_FILES: InputFileInfo[] = [];

/** "52 × 44 × 30 m": whole metres from 10 m up, finer below. */
export function inputsSizeText(bounds: Bounds3): string {
  const sides = [0, 1, 2].map((axis) => bounds[1][axis] - bounds[0][axis]);
  const sideText = (side: number) => (side >= 10 ? formatNumber(side) : formattedNumber(side));
  return messages.inputsSize(sideText(sides[0]), sideText(sides[1]), sideText(sides[2]));
}

interface InputsStepProps {
  /** The files of each role; a role left out has none. */
  files: Partial<Record<InputRole, InputFileInfo[]>>;
  /** The bounds of all input meshes together, null before any is shown. */
  inputsBounds: Bounds3 | null;
  onAddFiles: AddInputFiles;
  onRemoveFile: RemoveInputFile;
  disabledReason: string | null;
  /** Per mesh role, the files the 3D view cannot draw (one text each naming the file). */
  drawingProblems?: Partial<Record<InputRole, string[]>>;
  /** How carving further made the maximum volume; null for one the user added. */
  maxVolumeNote?: string | null;
  /** In place of the maximum volume's box: the choice between a maximum volume and a site, or the Site card (sites/SiteInput.tsx). */
  maxVolumeBox?: ReactNode;
  /** At the end of the maximum volume's box: the link to a site instead. */
  maxVolumeFooter?: ReactNode;
  /** After the context: the project's test surfaces as surface sets (SurfaceSetsBox). */
  testSurfacesBox?: ReactNode;
  /** After the terrain: the user's own map or plan under the model (BaseImageBox). */
  baseImageBox?: ReactNode;
  /** In the Context box: beside Import (Draw), and under the files (the drawn blocks), design/context-blocks.md. */
  contextExtraAction?: ReactNode;
  contextFooter?: ReactNode;
  /** The removed files kept under inputs/removed/ of the project folder, and opening that folder; absent: no line about them. */
  removedFiles?: { count: number; show: () => Promise<string | null> };
}

export function InputsStep({ files, inputsBounds, onAddFiles, onRemoveFile, disabledReason, drawingProblems = {},
                             maxVolumeNote = null, maxVolumeBox, maxVolumeFooter = null, testSurfacesBox = null, baseImageBox = null, removedFiles,
                             contextExtraAction = null, contextFooter = null }: InputsStepProps) {
  const warning = inputsBounds === null ? null : sizeWarning(inputsBounds);
  const [showProblem, setShowProblem] = useState<string | null>(null);
  const roleBox = (role: InputRole) => (role === "max_volume" && maxVolumeBox !== undefined ? <div key={role}>{maxVolumeBox}</div> : (
    <InputBox key={role} role={role} files={files[role] ?? NO_FILES}
              onAddFiles={onAddFiles} onRemoveFile={onRemoveFile} disabledReason={disabledReason} drawingProblems={drawingProblems[role]}
              note={role === "max_volume" ? maxVolumeNote : null}
              footer={role === "max_volume" ? maxVolumeFooter : role === "context" ? contextFooter : null}
              extraAction={role === "context" ? contextExtraAction : null} />
  ));
  // Context first, then the test surfaces picked on it, the terrain, the base image, and last the sites or the maximum volume: what
  // is around the site is added before the site is drawn (user, 2026-11-10).
  return (
    <div className="inputs-step">
      {roleBox("context")}
      {testSurfacesBox}
      {roleBox("terrain")}
      {baseImageBox}
      {roleBox("max_volume")}
      {removedFiles !== undefined && removedFiles.count > 0 && (
        <p className="inputs-removed">
          {messages.removedFilesKept(removedFiles.count)}{" "}
          <button type="button" className="link-button" onClick={() => { void removedFiles.show().then(setShowProblem); }}>{messages.showRemovedFiles}</button>
          {showProblem !== null && <span className="input-box-problem"><WarningIcon />{showProblem}</span>}
        </p>
      )}
      {inputsBounds !== null && (
        <div className="inputs-size">
          <div className="inputs-size-title">{messages.inputsSizeTitle}</div>
          <div>{inputsSizeText(inputsBounds)}</div>
          {warning !== null && <p className="inputs-size-warning"><WarningIcon />{warning}</p>}
        </div>
      )}
    </div>
  );
}
