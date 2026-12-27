// The project's test surfaces as surface sets (design/test-surfaces-on-context.md): the Test surfaces box of the Site section lists every
// set, uploaded or picked on the surroundings, with the criteria and studies that use it. Add files uploads sets, From surroundings
// opens picking in the view; a set's row has a button to rename it and, for a picked set, to edit its picks, for a drawn one its outline. A set in use cannot be removed: it is
// switched off in its criteria and studies first (user, 2026-11-09). A set that criteria pick as a target of their Views is removed after
// asking: it leaves their targets too. A criterion chooses among the sets with SurfaceSetSwitches.
import { useId, useState, type FormEvent, type ReactNode } from "react";
import type { InputFileInfo } from "../api_client/client";
import { listedWithAnd, messages } from "../messages";
import { MODE_TILES } from "../modes";
import { DialogButtons, DialogFrame, useDialogRequest } from "./dialogs";
import { InputBox, type AddInputFiles, type RemoveInputFile } from "./InputBox";

const ICON = { width: 14, height: 14, viewBox: "0 0 14 14", fill: "none", stroke: "currentColor", strokeWidth: 1.4, strokeLinecap: "round",
               strokeLinejoin: "round", "aria-hidden": true } as const;

/** A pencil: rename. */
function RenameIcon() {
  return <svg {...ICON}><path d="M2.5 11.5l.7-2.9 6.1-6.1 2.2 2.2-6.1 6.1z" /><path d="M8 3.8l2.2 2.2" /></svg>;
}

/** An outline with its vertices: edit the outline. */
function EditOutlineIcon() {
  return (
    <svg {...ICON}>
      <path d="M3 10.5l1.2-7 7 1.5-1.7 6.2z" />
      {[[3, 10.5], [4.2, 3.5], [11.2, 5], [9.5, 11.2]].map(([x, y]) => <circle key={`${x}-${y}`} cx={x} cy={y} r={1.3} fill="currentColor" stroke="none" />)}
    </svg>
  );
}

/** A pointer on a face: edit the picks. */
function EditPicksIcon() {
  return <svg {...ICON}><path d="M4 2.5l6.5 4.2-2.9.7 1.6 3.2-1.5.8-1.6-3.2-2.1 2z" /></svg>;
}

/** What a mode's test surfaces may be (mode_tiles.json, protects_hint), with the note on flat panels. */
export function protectsHintOf(mode: string): string {
  return `${MODE_TILES.find((tile) => tile.engine_name === mode)?.protects_hint ?? messages.testSurfacesHint} ${messages.flatPanelsHint}`;
}

interface SurfaceSetsBoxProps {
  /** The project's surface sets (its stored test surface files). */
  files: InputFileInfo[];
  onAddFiles: AddInputFiles;
  onRemoveFile: RemoveInputFile;
  /** Why sets cannot be added, picked or removed now (a run is in progress); null when they can. */
  disabledReason: string | null;
  /** The sets the 3D view cannot draw, one text each naming the file. */
  drawingProblems?: string[];
  /** Opens picking on the surroundings and the maximum volume; absent without either. */
  onPickFromSurroundings?: () => void;
  /** Shows a set by another name; resolves with the reason it could not, or null. */
  onRenameSet: (fileName: string, name: string) => Promise<string | null>;
  /** Opens picking on a picked set's picks (Edit picks). */
  onEditPicks: (fileName: string) => void;
  /** Draws a new set on the ground (design/test-surfaces-on-ground.md); absent: no Draw. */
  onDraw?: () => void;
  /** Opens a drawn set's outline in the site editor (Edit outline). */
  onEditOutline?: (fileName: string) => void;
  /** The names of the criteria that pick a set as a target; absent: none does. */
  targetedBy?: (fileName: string) => string[];
}

export function SurfaceSetsBox({ files, onAddFiles, onRemoveFile, disabledReason, drawingProblems, onPickFromSurroundings, onRenameSet,
                                 onEditPicks, onDraw, onEditOutline, targetedBy }: SurfaceSetsBoxProps) {
  const [renaming, setRenaming] = useState<InputFileInfo | null>(null);
  const [removing, setRemoving] = useState<InputFileInfo | null>(null);
  // A set that criteria target is not removed at once: the dialog asks, and its answer removes the set with the picks
  const removeOrAsk: RemoveInputFile = async (role, fileName) => {
    if ((targetedBy?.(fileName) ?? []).length === 0) return onRemoveFile(role, fileName);
    setRemoving(files.find((file) => file.name === fileName) ?? null);
    return null;
  };
  const drawButton = onDraw === undefined ? null : (
    <button type="button" className="input-add" disabled={disabledReason !== null} onClick={onDraw}>{messages.drawGroundSurface}</button>
  );
  const pickButton = onPickFromSurroundings === undefined ? null : (
    <button type="button" className="input-add" disabled={disabledReason !== null} onClick={onPickFromSurroundings}>{messages.pickFromSurroundings}</button>
  );
  const extraAction = drawButton === null && pickButton === null ? null : <>{drawButton}{pickButton}</>;
  // A button with a symbol for each action of a set, in its row (user, 2026-12-21: they fit, and a menu hid them): Rename, then Edit picks of a
  // picked set or Edit outline of a drawn one, where Edit outline also moves the whole outline (SiteEditor's middle handle).
  const fileMenu = (file: InputFileInfo) => {
    const shown = file.shown_name ?? file.name;
    // A symbol each, as the remove button has (user, 2026-12-21); the tooltip and the accessible name say what it does to which set
    const action = (icon: ReactNode, name: string, onClick: () => void) => (
      <button type="button" className="input-row-action" aria-label={name} title={disabledReason === null ? name : `${name}\n${disabledReason}`}
              disabled={disabledReason !== null} onClick={onClick}>{icon}</button>
    );
    return (
      <span className="input-row-actions" role="group" aria-label={messages.surfaceSetActions(shown)}>
        {action(<RenameIcon />, messages.renameSurfaceSetNamed(shown), () => setRenaming(file))}
        {file.picked === true && onPickFromSurroundings !== undefined
          && action(<EditPicksIcon />, messages.editPicksNamed(shown), () => onEditPicks(file.name))}
        {file.drawn === true && onEditOutline !== undefined
          && action(<EditOutlineIcon />, messages.editGroundOutlineNamed(shown), () => onEditOutline(file.name))}
      </span>
    );
  };
  return (
    <>
      <InputBox role="test_surfaces" files={files} hint={messages.surfaceSetsHint} onAddFiles={onAddFiles} onRemoveFile={removeOrAsk}
                disabledReason={disabledReason} drawingProblems={drawingProblems} extraAction={extraAction} fileMenu={fileMenu}
                removeRefusal={(file) => ((file.used_by ?? []).length > 0 ? messages.surfaceSetInUse(listed(file.used_by ?? [])) : null)} />
      {renaming !== null && (
        <RenameSetDialog file={renaming} onRename={(name) => onRenameSet(renaming.name, name)} onClose={() => setRenaming(null)} />
      )}
      {removing !== null && (
        <RemoveTargetSetDialog file={removing} criteria={targetedBy?.(removing.name) ?? []} onRemove={() => onRemoveFile("test_surfaces", removing.name, true)}
                               onClose={() => setRemoving(null)} />
      )}
    </>
  );
}

/** "A", "A and B", "A, B and C". */
export function listed(names: readonly string[]): string {
  return listedWithAnd([...names]);
}

/** Asks whether to remove a surface set that criteria pick as a target; the request's refusal is shown in the dialog. */
function RemoveTargetSetDialog({ file, criteria, onRemove, onClose }: {
  file: InputFileInfo; criteria: readonly string[]; onRemove: () => Promise<string | null>; onClose: () => void;
}) {
  const explanationId = useId();
  const { problem, busy, send } = useDialogRequest(onClose);
  const text = messages.removeTargetSet;
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void send(onRemove);
  };
  return (
    <DialogFrame title={text.title} busy={busy} onClose={onClose} describedBy={explanationId}>
      <form className="project-dialog-form" onSubmit={submit}>
        <p id={explanationId}>{text.explanation(file.shown_name ?? file.name, listed(criteria))}</p>
        {problem !== null && <p className="input-box-problem" role="alert">{problem}</p>}
        <DialogButtons confirmLabel={text.confirm} confirmDisabled={false} busy={busy} onCancel={onClose} cancelHasFocus />
      </form>
    </DialogFrame>
  );
}

/** Asks for a surface set's new name; the request's refusal is shown under the field. */
function RenameSetDialog({ file, onRename, onClose }: { file: InputFileInfo; onRename: (name: string) => Promise<string | null>; onClose: () => void }) {
  const shown = file.shown_name ?? file.name;
  const [name, setName] = useState(shown);
  const { problem, busy, send } = useDialogRequest(onClose);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void send(() => onRename(name));
  };
  return (
    <DialogFrame title={messages.renameSurfaceSetTitle(shown)} busy={busy} onClose={onClose}>
      <form className="project-dialog-form" onSubmit={submit}>
        <input type="text" className="setting-number project-dialog-field" aria-label={messages.surfaceSetName} value={name} maxLength={80}
               data-autofocus onChange={(event) => setName(event.target.value)} />
        {problem !== null && <p className="input-box-problem" role="alert">{problem}</p>}
        <DialogButtons confirmLabel={messages.renameSurfaceSet} confirmDisabled={!name.trim() || name.trim() === shown} busy={busy} onCancel={onClose} />
      </form>
    </DialogFrame>
  );
}
