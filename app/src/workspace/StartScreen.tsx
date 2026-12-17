// The start screen (UX 5.1, R2 7.1, 7.2): the GPU's warm-up while it lasts, three cards side by side (a new project, the
// projects there are, newest first, each with its menu, with the projects folder and its Change folder at the foot, and the
// bundled examples), and a footer with the version, About and the device. The top bar shows the device's state, so the footer only
// names the GPU, or says why the CPU is used. Choosing a project opens it at its Inputs step.
import { useEffect, useEffectEvent, useId, useRef, useState, type FormEvent, type ReactNode, type Ref } from "react";
import type { ExampleInfo, HealthReply, ProjectsFolderReply, ProjectSummary } from "../api_client/client";
import { useLatest } from "../hooks/use_latest";
import { dateAndTime, messages } from "../messages";
import { MODE_TILES } from "../modes";
import { MessageParts } from "../settings_form/SettingTooltip";
import { projectFolderPath, sameProjectName } from "./ProjectDialogs";
import { ProjectMenu, type ProjectActions } from "./ProjectMenu";
import "../theme/panels.css";

/** How Change folder ended: the service's answer, or its refusal (409: a run is active, or the picker is open already). */
export type ProjectsFolderChange =
  | { status: "changed" | "cancelled" }
  | { status: "unavailable"; problem: string }
  | { status: "refused"; reason: string };

interface StartScreenProps {
  health: HealthReply | null;
  projects: ProjectSummary[] | null;
  examples: ExampleInfo[] | null;
  projectsFolder: ProjectsFolderReply | null;
  /** The project of the run starting or under way, or null: its menu waits. */
  activeRunProject: string | null;
  projectActions: ProjectActions;
  /** The open project was just deleted from the top bar: the page heading takes the focus. */
  headingTakesFocus?: boolean;
  /** Each resolves with the reason the project could not be made or opened, or null once it is open. */
  onCreateProject: (name: string) => Promise<string | null>;
  onOpenProject: (name: string) => Promise<string | null>;
  onTryExample: (example: ExampleInfo) => Promise<string | null>;
  /** Shows the folder picker on this computer; resolves once it is closed. */
  onChangeProjectsFolder: () => Promise<ProjectsFolderChange>;
  /** About beside the version in the footer: the caller opens the About dialog. */
  onShowAbout: () => void;
}

/**
 * The title of the example a project came from, for its Reset to the example; null for a project not made from one, and while
 * the examples are not read (Reset is then not offered yet), so the example's inner name never shows.
 */
export function exampleTitleOf(example: string | null | undefined, examples: ExampleInfo[] | null): string | null {
  if (example === null || example === undefined) return null;
  return examples?.find((candidate) => candidate.name === example)?.title ?? null;
}

export function isWarmingUp(warmUp: HealthReply["warm_up"] | undefined): boolean {
  return warmUp === undefined || warmUp.state === "not_started" || warmUp.state === "running";
}

/**
 * The CPU was chosen when USC started (usc ui --device cpu) on a computer that has a CUDA device. A CPU state without
 * cuda_available true means no CUDA device was found.
 */
export function cpuChosenAtLaunch(warmUp: HealthReply["warm_up"]): boolean {
  return warmUp.state === "cpu" && warmUp.cuda_available === true;
}

/** The device line of the footer once the warm-up has ended: the GPU's name, the CPU and why, or why Warp cannot run (with the engine's repair). */
export function deviceLine(warmUp: HealthReply["warm_up"]): string {
  switch (warmUp.state) {
    case "ready":
      return warmUp.device_name ?? "";
    case "cpu":
      return cpuChosenAtLaunch(warmUp) ? messages.cpuModeChosenAtLaunch : messages.noCudaGpuFound;
    default:
      return warmUp.problem ?? messages.gpuNotAvailable;
  }
}

export function Spinner() {
  return <span className="spinner" aria-hidden="true" />;
}

const CARD_ICON_PROPS = { width: 20, height: 20, viewBox: "0 0 20 20", fill: "none", stroke: "currentColor", strokeWidth: 1.6,
                          strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true } as const;

const CARD_ICONS = {
  new: <svg {...CARD_ICON_PROPS}><rect x="3" y="3" width="14" height="14" rx="2" /><path d="M10 6.5v7M6.5 10h7" /></svg>,
  open: <svg {...CARD_ICON_PROPS}><path d="M2.5 5.5a1 1 0 0 1 1-1h4l1.6 1.8h7.4a1 1 0 0 1 1 1v8.2a1 1 0 0 1-1 1h-13a1 1 0 0 1-1-1z" /></svg>,
  example: (
    <svg {...CARD_ICON_PROPS}>
      <circle cx="10" cy="10" r="3.2" />
      <path d="M10 2.5v2M10 15.5v2M2.5 10h2M15.5 10h2M4.7 4.7l1.4 1.4M13.9 13.9l1.4 1.4M4.7 15.3l1.4-1.4M13.9 6.1l1.4-1.4" />
    </svg>
  ),
};

/** A card's heading with its symbol, and the line under it. */
function CardHeading({ icon, title, lead, headingRef }: { icon: ReactNode; title: string; lead?: string; headingRef?: Ref<HTMLHeadingElement> }) {
  return (
    <div className="start-card-heading">
      <span className="start-card-icon">{icon}</span>
      <div>
        <h2 ref={headingRef} tabIndex={headingRef ? -1 : undefined}>{title}</h2>
        {lead && <p className="start-hint">{lead}</p>}
      </div>
    </div>
  );
}

/** Projects newest first by their last change. */
export function newestFirst(projects: ProjectSummary[]): ProjectSummary[] {
  return [...projects].sort((first, second) => Date.parse(second.modified) - Date.parse(first.modified));
}

/** While the folder picker is open, every choice of the start screen waits, described by the line that says where the picker is. */
interface WaitsForPicker {
  /** The id of that line while the picker is open; null otherwise. */
  pickerWaitId: string | null;
}

function NewProjectCard({ onCreateProject, pickerWaitId }: Pick<StartScreenProps, "onCreateProject"> & WaitsForPicker) {
  const [name, setName] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const fieldId = useId();
  const hintId = useId();
  const create = async (event: FormEvent) => {
    event.preventDefault();
    if (!name.trim() || busy) return;
    setBusy(true);
    const reason = await onCreateProject(name.trim());
    setBusy(false);
    setProblem(reason);
  };
  return (
    <section className="start-card">
      <CardHeading icon={CARD_ICONS.new} title={messages.newProject} lead={messages.newProjectLead} />
      <form className="start-new-project" onSubmit={create}>
        <label htmlFor={fieldId}>{messages.projectNameLabel}</label>
        <input id={fieldId} className="setting-number start-name-field" value={name} maxLength={64} aria-describedby={hintId}
               aria-invalid={problem !== null || undefined} onChange={(event) => { setName(event.target.value); setProblem(null); }} />
        <p id={hintId} className="start-hint">{messages.projectNameHint}</p>
        {problem !== null && <p className="setting-error" role="alert">{problem}</p>}
        <button type="submit" className="primary-button" disabled={!name.trim() || busy || pickerWaitId !== null}
                aria-describedby={pickerWaitId ?? undefined}>{messages.createProject}</button>
      </form>
    </section>
  );
}

function ChoiceListCard<Item>({ icon, title, lead, items, emptyText, keyOf, onChoose, render, menuOf, footer, pickerWaitId, cardRef, headingRef }: {
  icon: ReactNode;
  title: string;
  lead?: string;
  items: Item[] | null;
  emptyText: string;
  keyOf: (item: Item) => string;
  onChoose: (item: Item) => Promise<string | null>;
  render: (item: Item) => { name: string; detail: string };
  /** The menu beside an item, for items that have one. */
  menuOf?: (item: Item) => ReactNode;
  /** Shown at the foot of the card. */
  footer?: ReactNode;
  cardRef?: Ref<HTMLElement>;
  headingRef?: Ref<HTMLHeadingElement>;
} & WaitsForPicker) {
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const choose = async (item: Item) => {
    if (busy) return;
    setBusy(true);
    setProblem(await onChoose(item));
    setBusy(false);
  };
  return (
    <section ref={cardRef} className="start-card">
      <CardHeading icon={icon} title={title} lead={lead} headingRef={headingRef} />
      {items !== null && items.length === 0 && <p className="start-hint">{emptyText}</p>}
      {items !== null && items.length > 0 && (
        <ul className="start-choice-list">
          {items.map((item) => {
            const { name, detail } = render(item);
            return (
              <li key={keyOf(item)} className="start-choice-row">
                <button type="button" className="start-choice" disabled={busy || pickerWaitId !== null} aria-describedby={pickerWaitId ?? undefined}
                        onClick={() => void choose(item)}>
                  <span className="start-choice-name">{name}</span>
                  <span className="start-choice-detail">{detail}</span>
                </button>
                {menuOf?.(item)}
              </li>
            );
          })}
        </ul>
      )}
      {problem !== null && <p className="setting-error" role="alert">{problem}</p>}
      {footer && <div className="start-card-foot">{footer}</div>}
    </section>
  );
}

/** The projects folder, with Change folder while the service allows it, else why not; and how the last change ended. */
function ProjectsFolderLine({ projectsFolder, choosing, change, pickerLineId, onChooseFolder }: {
  projectsFolder: ProjectsFolderReply;
  choosing: boolean;
  change: ProjectsFolderChange | null;
  pickerLineId: string;
  onChooseFolder: () => void;
}) {
  return (
    <div className="start-projects-folder">
      <p className="start-hint start-projects-folder-line" title={projectsFolder.path}>
        {messages.projectsFolderIs}<span className="start-projects-folder-path">{projectsFolder.path}</span>
      </p>
      {projectsFolder.can_change
        ? <button type="button" className="link-button" disabled={choosing} onClick={onChooseFolder}>{messages.changeFolder}</button>
        : (
          <p className="start-hint">
            {projectsFolder.source === "command_line" ? <MessageParts parts={messages.folderGivenOnCommandLine} /> : messages.folderChangesOnceRunEnds}
          </p>
        )}
      {choosing && <p id={pickerLineId} className="start-hint" role="status">{messages.folderPickerOpen}</p>}
      {change?.status === "unavailable" && (
        <p className="setting-error" role="alert">{change.problem}<MessageParts parts={messages.folderPickerUnavailableWay} /></p>
      )}
      {change?.status === "refused" && <p className="setting-error" role="alert">{change.reason}</p>}
    </div>
  );
}

/**
 * Where the focus goes once the project list shows a change: the renamed project's menu, or the heading once a project is gone;
 * and the list shown when the change was made. The next list is the last one waited for.
 */
type FocusAfterChange = ({ menuOf: string } | { headingOnceGone: string }) & { listAtChange: ProjectSummary[] | null };

export function StartScreen({ health, projects, examples, projectsFolder, activeRunProject, projectActions, headingTakesFocus = false,
                              onCreateProject, onOpenProject, onTryExample, onChangeProjectsFolder, onShowAbout }: StartScreenProps) {
  const warmingUp = isWarmingUp(health?.warm_up);
  const [choosingFolder, setChoosingFolder] = useState(false);
  const [folderChange, setFolderChange] = useState<ProjectsFolderChange | null>(null);
  const [focusAfterChange, setFocusAfterChange] = useState<FocusAfterChange | null>(null);
  const pickerLineId = useId();
  const pickerWaitId = choosingFolder ? pickerLineId : null;
  const pageHeading = useRef<HTMLHeadingElement>(null);
  const projectsCard = useRef<HTMLElement>(null);
  const projectsHeading = useRef<HTMLHeadingElement>(null);
  const shownProjects = useLatest(projects);

  const focusHeadingIfAsked = useEffectEvent(() => {
    if (headingTakesFocus) pageHeading.current?.focus();
  });
  useEffect(() => focusHeadingIfAsked(), []);

  // The renamed row is a new row, and a deleted one is gone: the focus moves on once the list read again shows it. A list read
  // again that does not show it ends the wait, so a later list does not take the focus from where the user has gone since.
  useEffect(() => {
    if (focusAfterChange === null || projects === null) return;
    const listReadAgain = projects !== focusAfterChange.listAtChange;
    if ("menuOf" in focusAfterChange) {
      const menuLabel = messages.projectMenuOf(focusAfterChange.menuOf);
      const menuButton = [...projectsCard.current!.querySelectorAll<HTMLButtonElement>(".project-menu-button")]
        .find((button) => button.getAttribute("aria-label") === menuLabel);
      if (menuButton === undefined && !listReadAgain) return;
      menuButton?.focus();
    } else {
      const stillListed = projects.some((project) => sameProjectName(project.name, focusAfterChange.headingOnceGone));
      if (stillListed && !listReadAgain) return;
      if (!stillListed) projectsHeading.current?.focus();
    }
    setFocusAfterChange(null);
  }, [focusAfterChange, projects]);

  const rowActions: ProjectActions = {
    ...projectActions,
    rename: async (name, newName) => {
      const reason = await projectActions.rename(name, newName);
      if (reason === null) setFocusAfterChange({ menuOf: newName, listAtChange: shownProjects.current });
      return reason;
    },
    delete: async (name, confirmName) => {
      const reason = await projectActions.delete(name, confirmName);
      if (reason === null) setFocusAfterChange({ headingOnceGone: name, listAtChange: shownProjects.current });
      return reason;
    },
  };

  const chooseFolder = async () => {
    if (choosingFolder) return;
    setChoosingFolder(true);
    setFolderChange(null);
    setFolderChange(await onChangeProjectsFolder());
    setChoosingFolder(false);
  };

  return (
    <main className="start-screen">
      <h1 ref={pageHeading} className="start-heading" tabIndex={-1}>{messages.startScreenHeading}</h1>
      {health && warmingUp && (
        <section className="start-device-card" aria-live="polite">
          <Spinner />
          <p><span className="start-device-status">{messages.gpuPreparing}.</span> <span className="start-hint">{messages.gpuWarmUpHint}</span></p>
        </section>
      )}
      <div className="start-cards">
        <NewProjectCard onCreateProject={onCreateProject} pickerWaitId={pickerWaitId} />
        <ChoiceListCard icon={CARD_ICONS.open} title={messages.openProject} items={projects === null ? null : newestFirst(projects)} emptyText={messages.noProjectsYet}
                        keyOf={(project) => project.name} onChoose={(project) => onOpenProject(project.name)}
                        render={(project) => ({ name: project.name, detail: dateAndTime(new Date(project.modified)) })}
                        pickerWaitId={pickerWaitId} cardRef={projectsCard} headingRef={projectsHeading}
                        menuOf={(project) => (
                          <ProjectMenu projectName={project.name} exampleTitle={exampleTitleOf(project.example, examples)}
                                       projectFolderPath={projectsFolder && projectFolderPath(projectsFolder.path, project.name)}
                                       runActive={activeRunProject !== null && sameProjectName(activeRunProject, project.name)}
                                       actions={rowActions} placement="project_row" waitReasonId={pickerWaitId} />
                        )}
                        footer={projectsFolder !== null && (
                          <ProjectsFolderLine projectsFolder={projectsFolder} choosing={choosingFolder} change={folderChange} pickerLineId={pickerLineId}
                                              onChooseFolder={() => void chooseFolder()} />
                        )} />
        <ChoiceListCard icon={CARD_ICONS.example} title={messages.tryExample} lead={messages.tryExampleLead} items={examples} emptyText="" keyOf={(example) => example.name} onChoose={onTryExample}
                        render={(example) => ({ name: example.title, detail: messages.exampleDetail(MODE_TILES.find((tile) => tile.engine_name === example.mode)?.plain_name ?? example.mode, example.description) })} pickerWaitId={pickerWaitId} />
      </div>
      {health && (
        <footer className="start-footer">
          <span>{messages.versionLine(health.version)}</span>
          <button type="button" className="link-button" onClick={onShowAbout}>{messages.about}</button>
          {!warmingUp && deviceLine(health.warm_up) && <span className="start-device-line" aria-live="polite">{deviceLine(health.warm_up)}</span>}
        </footer>
      )}
    </main>
  );
}
