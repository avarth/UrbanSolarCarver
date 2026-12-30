// The dialogs of the start screen and the project menu: New project, which asks for a name; Rename, checked by the project-name rule before it is sent; Delete, which names the
// project and its folder and waits for the project name to be typed; Reset to the example, after a confirmation; Move projects, after the projects folder changed; and the reason
// Open folder failed. Each is modal: the focus moves into it and stays there with Tab, and Escape or Cancel closes it (not while
// its request is out). A refusal of the service is shown in the dialog in the service's words, and the dialog stays open. The frame,
// buttons and request are common/dialogs.tsx.
import { useId, useState, type FormEvent } from "react";
import { messages } from "../messages";
import { DialogButtons, DialogFrame, ProblemLine, useDialogRequest } from "../common/dialogs";
import "../theme/panels.css";

// The project-name rule of the service (local_web_service/project_names.py), so a name it would refuse is not sent.
// tests/data/project_name_cases.json holds both to it. \p{L}: a letter of any language, \p{M}: a mark of a letter, \p{Nd}: a digit.
const PROJECT_NAME_PATTERN = /^[\p{L}\p{Nd}][\p{L}\p{M}\p{Nd} _()-]{0,63}$/u;
const WINDOWS_DEVICE_NAME_PATTERN = /^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$/i;
const PROJECT_NAME_MAXIMUM_LENGTH = 64;

/** The name as the service stores it: without the spaces around it, and with each accented letter as one character. */
export function storedProjectName(name: string): string {
  return name.normalize("NFC").replace(/^ +| +$/g, "");
}

/** Why the service would refuse *name* as a project name, or null when it follows the rule. */
export function projectNameProblem(name: string): string | null {
  const storedName = storedProjectName(name);
  if (!PROJECT_NAME_PATTERN.test(storedName)) return messages.projectNameInvalid;
  if (WINDOWS_DEVICE_NAME_PATTERN.test(storedName)) return messages.projectNameIsWindowsDeviceName(storedName);
  return null;
}

/** Whether two names are one project: project folders ignore letter case, as on Windows. */
export function sameProjectName(firstName: string, secondName: string): boolean {
  return firstName.toLowerCase() === secondName.toLowerCase();
}

/** The folder of a project: the projects folder (as the service gives it, with its own separator) and the project name. */
export function projectFolderPath(projectsFolder: string, projectName: string): string {
  const separator = projectsFolder.includes("\\") ? "\\" : "/";
  return projectsFolder.endsWith(separator) ? `${projectsFolder}${projectName}` : `${projectsFolder}${separator}${projectName}`;
}

/** New project: the name is all it asks; the setup window that opens over the new project asks for the rest, and may be skipped. */
export function NewProjectDialog({ onCreate, onClose }: { onCreate: (name: string) => Promise<string | null>; onClose: () => void }) {
  const [name, setName] = useState("");
  const { problem, setProblem, busy, send } = useDialogRequest(onClose);
  const fieldId = useId();
  const hintId = useId();
  const create = (event: FormEvent) => {
    event.preventDefault();
    if (busy || !name.trim()) return;
    const nameProblem = projectNameProblem(name);
    if (nameProblem !== null) return setProblem(nameProblem);
    void send(() => onCreate(storedProjectName(name)));
  };
  return (
    <DialogFrame title={messages.newProject} busy={busy} onClose={onClose}>
      <form className="project-dialog-form" onSubmit={create}>
        <label htmlFor={fieldId}>{messages.projectNameLabel}</label>
        <input id={fieldId} className="setting-number project-dialog-field" value={name} maxLength={PROJECT_NAME_MAXIMUM_LENGTH} autoComplete="off"
               aria-describedby={hintId} aria-invalid={problem !== null || undefined}
               onChange={(event) => { setName(event.target.value); setProblem(null); }} />
        <p id={hintId} className="start-hint">{messages.projectNameHint}</p>
        <ProblemLine problem={problem} />
        <DialogButtons confirmLabel={messages.createProject} confirmDisabled={!name.trim()} busy={busy} onCancel={onClose} />
      </form>
    </DialogFrame>
  );
}

interface RenameProjectDialogProps {
  projectName: string;
  onRename: (newName: string) => Promise<string | null>;
  onClose: () => void;
}

export function RenameProjectDialog({ projectName, onRename, onClose }: RenameProjectDialogProps) {
  const [newName, setNewName] = useState(projectName);
  const { problem, setProblem, busy, send } = useDialogRequest(onClose);
  const fieldId = useId();
  const hintId = useId();
  const unchanged = storedProjectName(newName) === projectName;
  const rename = (event: FormEvent) => {
    event.preventDefault();
    if (busy || unchanged) return;
    const nameProblem = projectNameProblem(newName);
    if (nameProblem !== null) return setProblem(nameProblem);
    void send(() => onRename(storedProjectName(newName)));
  };
  return (
    <DialogFrame title={messages.renameProjectTitle(projectName)} busy={busy} onClose={onClose}>
      <form className="project-dialog-form" onSubmit={rename}>
        <label htmlFor={fieldId}>{messages.newProjectNameLabel}</label>
        <input id={fieldId} className="setting-number project-dialog-field" value={newName} maxLength={PROJECT_NAME_MAXIMUM_LENGTH}
               aria-describedby={hintId} aria-invalid={problem !== null || undefined}
               onChange={(event) => { setNewName(event.target.value); setProblem(null); }} />
        <p id={hintId} className="start-hint">{messages.projectNameHint}</p>
        <ProblemLine problem={problem} />
        <DialogButtons confirmLabel={messages.renameProject} confirmDisabled={!newName.trim() || unchanged} busy={busy} onCancel={onClose} />
      </form>
    </DialogFrame>
  );
}

interface DeleteProjectDialogProps {
  projectName: string;
  /** Null while the projects folder is not known yet: the dialog then names the project only. */
  projectFolderPath: string | null;
  onDelete: (confirmName: string) => Promise<string | null>;
  onClose: () => void;
}

export function DeleteProjectDialog({ projectName, projectFolderPath, onDelete, onClose }: DeleteProjectDialogProps) {
  const [typedName, setTypedName] = useState("");
  const { problem, setProblem, busy, send } = useDialogRequest(onClose);
  const fieldId = useId();
  const explanationId = useId();
  const folderId = useId();
  // As the service checks it: the name exactly as it is written, however its accents are stored.
  const nameMatches = typedName.normalize("NFC") === projectName.normalize("NFC");
  const remove = (event: FormEvent) => {
    event.preventDefault();
    if (busy || !nameMatches) return;
    void send(() => onDelete(typedName));
  };
  return (
    <DialogFrame title={messages.deleteProjectTitle(projectName)} busy={busy} onClose={onClose}
                 describedBy={projectFolderPath !== null ? `${explanationId} ${folderId}` : explanationId}>
      <form className="project-dialog-form" onSubmit={remove}>
        <p id={explanationId}>{messages.deleteProjectExplanation(projectName)}</p>
        {projectFolderPath !== null && <p id={folderId}>{messages.projectFolderIs}<span className="project-dialog-path">{projectFolderPath}</span></p>}
        <label htmlFor={fieldId}>{messages.typeProjectNameToConfirm(projectName)}</label>
        <input id={fieldId} className="setting-number project-dialog-field" value={typedName} autoComplete="off" spellCheck={false}
               aria-invalid={problem !== null || undefined} onChange={(event) => { setTypedName(event.target.value); setProblem(null); }} />
        <ProblemLine problem={problem} />
        <DialogButtons confirmLabel={messages.deleteProjectButton} confirmDisabled={!nameMatches} busy={busy} onCancel={onClose} />
      </form>
    </DialogFrame>
  );
}

interface ResetProjectDialogProps {
  projectName: string;
  exampleTitle: string;
  onReset: () => Promise<string | null>;
  onClose: () => void;
}

export function ResetProjectDialog({ projectName, exampleTitle, onReset, onClose }: ResetProjectDialogProps) {
  const { problem, busy, send } = useDialogRequest(onClose);
  const explanationId = useId();
  const reset = (event: FormEvent) => {
    event.preventDefault();
    if (!busy) void send(onReset);
  };
  return (
    <DialogFrame title={messages.resetProjectTitle(projectName)} busy={busy} onClose={onClose} describedBy={explanationId}>
      <form className="project-dialog-form" onSubmit={reset}>
        <p id={explanationId}>{messages.resetProjectExplanation(projectName, exampleTitle)}</p>
        <ProblemLine problem={problem} />
        <DialogButtons confirmLabel={messages.resetProjectButton} confirmDisabled={false} busy={busy} onCancel={onClose} cancelHasFocus />
      </form>
    </DialogFrame>
  );
}

interface MoveProjectsDialogProps {
  count: number;
  from: string;
  to: string;
  /** Resolves with the reason the service refused, or null once the projects are moved. */
  onMove: () => Promise<string | null>;
  onClose: () => void;
}

/** After the projects folder changed: whether the projects of the earlier one move along. */
export function MoveProjectsDialog({ count, from, to, onMove, onClose }: MoveProjectsDialogProps) {
  const { problem, busy, send } = useDialogRequest(onClose);
  const explanationId = useId();
  const move = (event: FormEvent) => {
    event.preventDefault();
    if (!busy) void send(onMove);
  };
  return (
    <DialogFrame title={messages.moveProjectsTitle(count)} busy={busy} onClose={onClose} describedBy={explanationId}>
      <form className="project-dialog-form" onSubmit={move}>
        <div id={explanationId}>
          <p>{messages.moveProjectsExplanation(count)}</p>
          <dl className="project-dialog-folders">
            <dt>{messages.moveFrom}</dt><dd className="project-dialog-path">{from}</dd>
            <dt>{messages.moveTo}</dt><dd className="project-dialog-path">{to}</dd>
          </dl>
        </div>
        <p className="start-hint" role="status">{busy ? messages.movingProjects : messages.moveProjectsCare}</p>
        <ProblemLine problem={problem} />
        <DialogButtons confirmLabel={messages.moveProjectsButton(count)} confirmDisabled={false} busy={busy} onCancel={onClose}
                       cancelLabel={count === 1 ? messages.leaveProject : messages.leaveProjects} cancelHasFocus />
      </form>
    </DialogFrame>
  );
}

export function ProjectProblemDialog({ title, problem, onClose }: { title: string; problem: string; onClose: () => void }) {
  const problemId = useId();
  return (
    <DialogFrame title={title} busy={false} onClose={onClose} describedBy={problemId}>
      <p id={problemId} className="setting-error">{problem}</p>
      <div className="project-dialog-buttons">
        <button type="button" className="secondary-button" onClick={onClose}>{messages.closePanel}</button>
      </div>
    </DialogFrame>
  );
}
