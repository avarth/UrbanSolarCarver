// The start screen: the GPU's warm-up while it lasts; the projects there are as tiles with their pictures, newest first
// and the newest large, each with its menu, under a New project button, with the projects folder and its Change folder below them; the bundled examples as tiles
// too, each with its description behind an "i"; and a footer with the version, About and the device. The top bar shows the device's state,
// so the footer only names the GPU, or says why the CPU is used. Choosing a project opens it at its Inputs step.
import { useEffect, useEffectEvent, useId, useRef, useState, type ReactNode } from "react";
import { examplePictureUrl, projectPictureUrl, type ExampleInfo, type HealthReply, type MoveProjectsReply, type ProjectsFolderReply, type ProjectSummary } from "../api_client/client";
import { useLatest } from "../hooks/use_latest";
import { dateAndTime, messages } from "../messages";
import { MODE_TILES } from "../modes";
import { MessageParts, SettingTooltip } from "../settings_form/SettingTooltip";
import { MoveProjectsDialog, NewProjectDialog, projectFolderPath, sameProjectName } from "./ProjectDialogs";
import { ProjectMenu, type ProjectActions } from "./ProjectMenu";
import { TilePicture } from "./TilePicture";
import "../theme/panels.css";

/** How Change folder ended: the service's answer, or its refusal (409: a run is active, or the picker is open already). */
export type ProjectsFolderChange =
  | { status: "changed"; path: string }
  | { status: "cancelled" }
  | { status: "unavailable"; problem: string }
  | { status: "refused"; reason: string };

/** The projects of the folder in use before the change, as long as they are there. */
interface LeftBehind {
  folder: string;
  count: number;
}

interface StartScreenProps {
  /** For the requests of the tiles' pictures. */
  accessToken: string;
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
  /** Moves the projects of the folder used before the change to the one in use: what was moved, or the reason it was refused. */
  onMoveProjects: () => Promise<MoveProjectsReply | string>;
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

/** Projects newest first by their last change. */
export function newestFirst(projects: ProjectSummary[]): ProjectSummary[] {
  return [...projects].sort((first, second) => Date.parse(second.modified) - Date.parse(first.modified));
}

/** While the folder picker is open, every choice of the start screen waits, described by the line that says where the picker is. */
interface WaitsForPicker {
  /** The id of that line while the picker is open; null otherwise. */
  pickerWaitId: string | null;
}

/** How many projects show before Show all: two rows of a wide window, where the newest takes the place of four. */
const PROJECTS_SHOWN_FIRST = 5;

interface TileChoice<Item> {
  key: string;
  item: Item;
  name: string;
  detail: string;
  /** A second line under the detail (an example that needs a file of the user's). */
  note?: string;
  /** The address of its picture; null without one. */
  picture: string | null;
  /** What sits beside its name: a project's menu, an example's description. */
  action: ReactNode;
}

/** Tiles with a picture, a name and a line under it; a press on one opens it. */
function ChoiceTiles<Item>({ tiles, firstLarge = false, accessToken, labelledBy, onChoose, pickerWaitId }: {
  tiles: TileChoice<Item>[];
  firstLarge?: boolean;
  accessToken: string;
  labelledBy: string;
  onChoose: (item: Item) => Promise<string | null>;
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
    <>
      <ul className={firstLarge ? "start-tiles start-tiles-first-large" : "start-tiles"} aria-labelledby={labelledBy}>
        {tiles.map(({ key, item, name, detail, note, picture, action }) => (
          <li key={key} className="start-tile">
            <button type="button" className="start-choice" disabled={busy || pickerWaitId !== null} aria-describedby={pickerWaitId ?? undefined}
                    onClick={() => void choose(item)}>
              <TilePicture key={picture} token={accessToken} address={picture} />
              <span className="start-choice-text">
                <span className="start-choice-name">{name}</span>
                <span className="start-choice-detail">{detail}</span>
                {note !== undefined && <span className="start-choice-detail">{note}</span>}
              </span>
            </button>
            <span className="start-tile-action">{action}</span>
          </li>
        ))}
      </ul>
      {problem !== null && <p className="setting-error" role="alert">{problem}</p>}
    </>
  );
}

/** The criteria of an example by their modes' names. */
function criteriaNames(example: ExampleInfo): string {
  return example.modes.map((mode) => MODE_TILES.find((tile) => tile.engine_name === mode)?.plain_name ?? mode).join(", ");
}

/** The picture of a project's tile: its own, else the one of the example it was made from. */
function pictureOfProject(project: ProjectSummary, examples: ExampleInfo[] | null): string | null {
  if (project.picture != null) return projectPictureUrl(project.name, project.picture);
  const example = examples?.find((candidate) => candidate.name === project.example);
  return example?.picture != null ? examplePictureUrl(example.name, example.picture) : null;
}

/** The projects folder, with Change folder unless a run is active; and how the last change ended. */
function ProjectsFolderLine({ projectsFolder, choosing, change, leftBehind, moved, pickerLineId, onChooseFolder, onMoveProjects }: {
  projectsFolder: ProjectsFolderReply;
  choosing: boolean;
  change: ProjectsFolderChange | null;
  /** Null once they were moved, or when there are none. */
  leftBehind: LeftBehind | null;
  moved: MoveProjectsReply | null;
  pickerLineId: string;
  onChooseFolder: () => void;
  onMoveProjects: () => void;
}) {
  return (
    <div className="start-projects-folder">
      <div className="start-projects-folder-choice">
        <p className="start-hint start-projects-folder-line" title={projectsFolder.path}>
          {messages.projectsFolderIs}<span className="start-projects-folder-path">{projectsFolder.path}</span>
        </p>
        {projectsFolder.can_change && <button type="button" className="link-button" disabled={choosing} onClick={onChooseFolder}>{messages.changeFolder}</button>}
      </div>
      {!projectsFolder.can_change && <p className="start-hint">{messages.folderChangesOnceRunEnds}</p>}
      {projectsFolder.folders_not_listed.length > 0 && (
        <p className="start-hint">
          {messages.foldersNotListed(projectsFolder.folders_not_listed.length, projectsFolder.folders_not_listed.map((name) => `"${name}"`).join(", "))}
          {messages.projectNameInvalid}
        </p>
      )}
      {leftBehind !== null && (
        <p className="start-hint">
          {messages.projectsStayInFolder(leftBehind.count, leftBehind.folder)}{" "}
          <button type="button" className="link-button" disabled={choosing || !projectsFolder.can_change} onClick={onMoveProjects}>
            {leftBehind.count === 1 ? messages.moveProjectHere : messages.moveProjectsHere}
          </button>
        </p>
      )}
      {moved !== null && (
        <div role="status">
          <p className="start-hint">{messages.projectsMoved(moved.moved.length)}</p>
          {moved.problems.map(({ name, reason }) => <p key={name} className="setting-error">{messages.projectMoveProblem(name, reason)}</p>)}
        </div>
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

export function StartScreen({ accessToken, health, projects, examples, projectsFolder, activeRunProject, projectActions, headingTakesFocus = false,
                              onCreateProject, onOpenProject, onTryExample, onChangeProjectsFolder, onMoveProjects, onShowAbout }: StartScreenProps) {
  const warmingUp = isWarmingUp(health?.warm_up);
  const [choosingFolder, setChoosingFolder] = useState(false);
  const [folderChange, setFolderChange] = useState<ProjectsFolderChange | null>(null);
  const [leftBehind, setLeftBehind] = useState<LeftBehind | null>(null);
  const [askingToMove, setAskingToMove] = useState(false);
  const [moved, setMoved] = useState<MoveProjectsReply | null>(null);
  const [focusAfterChange, setFocusAfterChange] = useState<FocusAfterChange | null>(null);
  const pickerLineId = useId();
  const pickerWaitId = choosingFolder ? pickerLineId : null;
  const pageHeading = useRef<HTMLHeadingElement>(null);
  const projectsSection = useRef<HTMLElement>(null);
  const newProjectButton = useRef<HTMLButtonElement>(null);
  const [namingProject, setNamingProject] = useState(false);
  const [allProjectsShown, setAllProjectsShown] = useState(false);
  const projectsHeadingId = useId(), examplesHeadingId = useId();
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
      const menuButton = [...projectsSection.current!.querySelectorAll<HTMLButtonElement>(".project-menu-button")]
        .find((button) => button.getAttribute("aria-label") === menuLabel);
      if (menuButton === undefined && !listReadAgain) return;
      menuButton?.focus();
    } else {
      const stillListed = projects.some((project) => sameProjectName(project.name, focusAfterChange.headingOnceGone));
      if (stillListed && !listReadAgain) return;
      if (!stillListed) pageHeading.current?.focus();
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
    setMoved(null);
    const before: LeftBehind = { folder: projectsFolder!.path, count: projects?.length ?? 0 };
    const change = await onChangeProjectsFolder();
    setFolderChange(change);
    setChoosingFolder(false);
    if (change.status !== "changed" || change.path === before.folder) return;
    setLeftBehind(before.count > 0 ? before : null);
    setAskingToMove(before.count > 0);
  };

  const moveProjects = async (): Promise<string | null> => {
    const reply = await onMoveProjects();
    if (typeof reply === "string") return reply;
    setMoved(reply);
    const stayed = reply.problems.filter(({ name }) => !reply.moved.includes(name)).length;      // these can be tried again
    setLeftBehind((before) => (before !== null && stayed > 0 ? { ...before, count: stayed } : null));
    return null;
  };

  const sortedProjects = projects === null ? null : newestFirst(projects);
  return (
    <main className="start-screen">
      {health && warmingUp && (
        <section className="start-device-card" aria-live="polite">
          <Spinner />
          <p><span className="start-device-status">{messages.gpuPreparing}.</span> <span className="start-hint">{messages.gpuWarmUpHint}</span></p>
        </section>
      )}
      <section ref={projectsSection} className="start-section" aria-labelledby={projectsHeadingId}>
        <div className="start-section-heading">
          <h1 id={projectsHeadingId} ref={pageHeading} className="start-heading" tabIndex={-1}>{messages.startScreenHeading}</h1>
          <button ref={newProjectButton} type="button" className="primary-button start-new-project" disabled={pickerWaitId !== null}
                  aria-describedby={pickerWaitId ?? undefined} onClick={() => setNamingProject(true)}>
            <span aria-hidden="true">+ </span>{messages.newProject}
          </button>
        </div>
        {sortedProjects !== null && sortedProjects.length === 0 && <p className="start-hint">{messages.noProjectsYet}</p>}
        {sortedProjects !== null && sortedProjects.length > 0 && (
          <ChoiceTiles firstLarge accessToken={accessToken} labelledBy={projectsHeadingId} pickerWaitId={pickerWaitId} onChoose={(project) => onOpenProject(project.name)}
                       tiles={(allProjectsShown ? sortedProjects : sortedProjects.slice(0, PROJECTS_SHOWN_FIRST)).map((project) => ({
                         key: project.name, item: project, name: project.name, detail: dateAndTime(new Date(project.modified)),
                         picture: pictureOfProject(project, examples),
                         action: (
                           <ProjectMenu projectName={project.name} exampleTitle={exampleTitleOf(project.example, examples)}
                                        projectFolderPath={projectsFolder && projectFolderPath(projectsFolder.path, project.name)}
                                        runActive={activeRunProject !== null && sameProjectName(activeRunProject, project.name)}
                                        actions={rowActions} placement="project_row" waitReasonId={pickerWaitId} />
                         ),
                       }))} />
        )}
        <div className="start-section-foot">
          {projectsFolder !== null && (
            <ProjectsFolderLine projectsFolder={projectsFolder} choosing={choosingFolder} change={folderChange} leftBehind={leftBehind} moved={moved} pickerLineId={pickerLineId}
                                onChooseFolder={() => void chooseFolder()} onMoveProjects={() => setAskingToMove(true)} />
          )}
          {sortedProjects !== null && sortedProjects.length > PROJECTS_SHOWN_FIRST && (
            <button type="button" className="link-button start-show-all" onClick={() => setAllProjectsShown(!allProjectsShown)}>
              {allProjectsShown ? messages.showFewerProjects : messages.showAllProjects(sortedProjects.length)}
            </button>
          )}
        </div>
      </section>
      <section className="start-section" aria-labelledby={examplesHeadingId}>
        <h2 id={examplesHeadingId} className="start-heading">{messages.examplesHeading}</h2>
        {examples !== null && (
          <ChoiceTiles accessToken={accessToken} labelledBy={examplesHeadingId} pickerWaitId={pickerWaitId} onChoose={onTryExample}
                       tiles={examples.map((example) => ({
                         key: example.name, item: example, name: example.title, detail: criteriaNames(example),
                         note: example.needs_weather_file ? messages.exampleNeedsWeatherFile : undefined,
                         picture: example.picture != null ? examplePictureUrl(example.name, example.picture) : null,
                         action: <SettingTooltip settingLabel={example.title} help={example.description} />,
                       }))} />
        )}
      </section>
      {askingToMove && leftBehind !== null && projectsFolder !== null && (
        <MoveProjectsDialog count={leftBehind.count} from={leftBehind.folder} to={projectsFolder.path} onMove={moveProjects} onClose={() => {
          setAskingToMove(false);
          pageHeading.current?.focus();
        }} />
      )}
      {namingProject && (
        <NewProjectDialog onCreate={onCreateProject} onClose={() => {
          setNamingProject(false);
          newProjectButton.current?.focus();
        }} />
      )}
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
