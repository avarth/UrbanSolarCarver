// The page (UX 4, 5.1, 6.1, 11, R2 7): the top bar with the device status, then the start screen or the open project. The device
// status is polled every second while the GPU warms up; beside it, once a run of the open project has finished in this page, how
// long the last one took (a pipeline run or a simulation). A request that finds no engine is checked against GET health a few
// times before the page says the engine stopped, so one lost request does not end the session. The runs are followed here, one
// at a time as the engine runs them, so a run goes on being followed while the start screen or another project is open. The
// projects folder and the project menus (on the start screen and on the project name in the top bar) send their requests here:
// a rename keeps the open project open under its new name and on its open step, a delete of it returns to the start screen, a
// reset opens it afresh. Beside the project menu, the open project draws its Settings button (ProjectSettingsDialog) into a place the
// top bar keeps for it. The product name at the left of the top bar returns to the start screen; leaving Inspect with turned
// surfaces not saved, by it or by the switch, asks first (UnsavedTurnsDialog). The theme button at the right of the top bar
// switches the whole app, the 3D view with it, between light and dark (theme/app_theme.tsx).
// Left of it, the ? menu opens the documentation, the issue page and the About dialog, which About in the start screen's footer
// opens too (about/).
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  chooseProjectsFolder, createProject, createProjectFromExample, deleteProject, failureTextOf, getExamples, getHealth, getModes, getProject, getProjectsFolder,
  getCriterionKeys, getSchema, listProjects, moveProjects, openProjectFolder, readTokenFromLaunchUrl, renameProject, resetProjectToExample, serviceProblemOf,
  type ExampleInfo, type HealthReply, type ModeInfo, type MoveProjectsReply, type ProjectDetail, type ProjectsFolderReply, type ProjectSummary,
} from "./api_client/client";
import { useLeavingInspect } from "./inspect/UnsavedTurnsDialog";
import { messages, type MessagePart } from "./messages";
import type { SaveOutcome } from "./settings_form/form_state";
import { MessageParts } from "./settings_form/SettingTooltip";
import { projectFolderPath, sameProjectName } from "./workspace/ProjectDialogs";
import { ProjectMenu, type ProjectActions } from "./workspace/ProjectMenu";
import { moveAutoUpdateChoice } from "./criteria/CarvingStep";
import { ProjectWorkspace, type OpenProjectSettingsSaver, type WorkspaceSteps } from "./workspace/ProjectWorkspace";
import { useRunLoop, type RunRecord } from "./common/run_state";
import { secondsText } from "./common/RunProgress";
import { WorkspaceModeSwitch, type WorkspaceMode } from "./common/WorkspaceModeSwitch";
import { cpuChosenAtLaunch, deviceLine, exampleTitleOf, isWarmingUp, Spinner, StartScreen, type ProjectsFolderChange } from "./workspace/StartScreen";
import { AboutDialog } from "./about/AboutDialog";
import { HelpMenu } from "./about/HelpMenu";
import { AppThemeProvider, rememberedTheme, showTheme, ThemeButton, type AppTheme } from "./theme/app_theme";
import productSymbol from "./theme/favicon.svg";
import "./App.css";

// The product name in the top bar, after its symbol (the favicon); the symbol is decoration, the name is the text read out.
const productMark = <><img className="top-bar-symbol" src={productSymbol} alt="" />{messages.productName}</>;

const accessToken = readTokenFromLaunchUrl();
const HEALTH_POLL_MILLISECONDS = 1000;
const FAILED_POLLS_BEFORE_ENGINE_STOPPED = 3;
const PROJECT_NAME_MAXIMUM_LENGTH = 64;

type ServiceProblem = "access_lost" | "engine_stopped";

interface HealthPolling {
  ask: () => Promise<HealthReply>;
  onReply: (reply: HealthReply) => void;
  /** Called once when polling ends on a problem: at once for a lost token, after the last failed attempt for a stopped engine. */
  onProblem: (problem: ServiceProblem) => void;
  /** Whether to ask again after a reply. */
  askAgainAfter: (reply: HealthReply) => boolean;
  intervalMilliseconds?: number;
  failuresBeforeStopped?: number;
}

/** Asks for the health until *askAgainAfter* says stop, retrying failed requests; returns the function that stops it. */
export function pollHealth({ ask, onReply, onProblem, askAgainAfter, intervalMilliseconds = HEALTH_POLL_MILLISECONDS,
                             failuresBeforeStopped = FAILED_POLLS_BEFORE_ENGINE_STOPPED }: HealthPolling): () => void {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let stopped = false;          // a reply that arrives after the stop must start no new round
  let failures = 0;
  const askOnce = async () => {
    try {
      const reply = await ask();
      if (stopped) return;
      failures = 0;
      onReply(reply);
      if (askAgainAfter(reply)) timer = setTimeout(askOnce, intervalMilliseconds);
    } catch (error) {
      if (stopped) return;
      const kind = serviceProblemOf(error);
      if (kind === "access_lost") return onProblem(kind);
      failures += 1;
      if (failures < failuresBeforeStopped) timer = setTimeout(askOnce, intervalMilliseconds);
      else if (kind === "engine_stopped") onProblem(kind);
      // another refusal (a 500) repeated: polling ends, and the device status keeps its last state
    }
  };
  void askOnce();
  return () => {
    stopped = true;
    clearTimeout(timer);
  };
}

/** The title of an example as a project name, numbered when a project of that name exists ("Perimeter block 2"). */
export function freeProjectName(title: string, existingNames: string[]): string {
  const taken = new Set(existingNames.map((name) => name.toLowerCase()));
  const base = title.slice(0, PROJECT_NAME_MAXIMUM_LENGTH);
  if (!taken.has(base.toLowerCase())) return base;
  for (let number = 2; ; number++) {
    const suffix = ` ${number}`;
    const candidate = `${base.slice(0, PROJECT_NAME_MAXIMUM_LENGTH - suffix.length)}${suffix}`;
    if (!taken.has(candidate.toLowerCase())) return candidate;
  }
}

function MessageText({ parts }: { parts: MessagePart[] }) {
  return <p><MessageParts parts={parts} /></p>;
}

export function DeviceStatus({ warmUp }: { warmUp: HealthReply["warm_up"] }) {
  const [reasonOpen, setReasonOpen] = useState(false);
  if (isWarmingUp(warmUp)) return <span className="device-status"><Spinner />{messages.gpuPreparing}</span>;
  if (warmUp.state === "ready") {
    return (
      <span className="device-status" title={warmUp.device_name ? messages.gpuReadyWithDevice(warmUp.device_name) : undefined}>
        <span className="device-dot device-dot-ready" />{messages.gpuReady}
      </span>
    );
  }
  if (cpuChosenAtLaunch(warmUp)) return <span className="device-status"><span className="device-dot" />{messages.cpuModeChosenAtLaunch}</span>;
  if (warmUp.state === "cpu") {
    return <span className="device-status" title={messages.noCudaGpuFound}><span className="device-dot" />{messages.cpuMode}</span>;
  }
  return (
    <span className="device-status device-status-problem">
      <span className="device-dot device-dot-error" />
      <button type="button" className="link-button" aria-expanded={reasonOpen} onClick={() => setReasonOpen(!reasonOpen)}>{messages.gpuNotAvailable}</button>
      {reasonOpen && <span className="device-reason" role="status">{warmUp.problem ?? messages.gpuNotAvailable}</span>}
    </span>
  );
}

/**
 * The time of the last finished run of each project in this page (a pipeline run or a simulation), in seconds, by the project's
 * name in lower case: *times* with *record*'s once it has finished, else *times* itself.
 */
export function lastRunSecondsWith(times: ReadonlyMap<string, number>, record: RunRecord | null): ReadonlyMap<string, number> {
  if (record === null || record.state.final !== "finished" || record.state.endedAt === null) return times;
  const project = record.project.toLowerCase();
  const seconds = (record.state.endedAt - record.state.startedAt) / 1000;
  return times.get(project) === seconds ? times : new Map(times).set(project, seconds);
}

/** "Last run 7.0 s", muted like the device status; nothing before a run of the open project has finished in this page. */
export function LastRunTime({ seconds }: { seconds: number | undefined }) {
  if (seconds === undefined) return null;
  return <span className="device-status last-run-time">{messages.lastRun(secondsText(seconds))}</span>;
}

export function App() {
  const [theme, setTheme] = useState<AppTheme>(rememberedTheme);
  const [aboutOpen, setAboutOpen] = useState(false);
  // The place in the top bar where the open project draws its Settings button.
  const [settingsButtonSlot, setSettingsButtonSlot] = useState<HTMLSpanElement | null>(null);
  const [health, setHealth] = useState<HealthReply | null>(null);
  const [problem, setProblem] = useState<ServiceProblem | null>(null);
  const [setup, setSetup] = useState<{ schema: Record<string, unknown>; modes: ModeInfo[]; criterionKeys: ReadonlySet<string> } | null>(null);
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null);
  const [examples, setExamples] = useState<ExampleInfo[] | null>(null);
  // Whether the examples were read since the start screen last showed: the project made from each changes while a project is
  // open (made, renamed or deleted), so the start screen lists them only once read again. Their titles stay valid for the top bar.
  const [examplesCurrent, setExamplesCurrent] = useState(false);
  const [openProject, setOpenProject] = useState<ProjectDetail | null>(null);
  const [projectsFolder, setProjectsFolder] = useState<ProjectsFolderReply | null>(null);
  // Counts the resets of the open project: the workspace is made again for the fresh copy, which keeps the project's name.
  const [openProjectResets, setOpenProjectResets] = useState(0);
  // A project Create project has just made opens with its setup window, until that closes (design/new-project-setup.md)
  const [newProjectSetup, setNewProjectSetup] = useState(false);
  // The workspace is made again for a renamed project too, and then opens with the steps and the Inputs section it had open.
  const openWorkspaceSteps = useRef<WorkspaceSteps | undefined>(undefined);
  const [workspaceStartSteps, setWorkspaceStartSteps] = useState<WorkspaceSteps | undefined>(undefined);
  // The workspace's mode: kept here, like the steps, so that a renamed project (its workspace made again) stays in the mode it was in.
  // A project opens in Inputs, where the work starts.
  const [workspaceMode, setWorkspaceMode] = useState<WorkspaceMode>("inputs");
  // The settings to fix each mode holds, as the open workspace reports them: the switch marks those modes.
  const [modeFixes, setModeFixes] = useState<Partial<Record<WorkspaceMode, number>>>({});
  // The open project was deleted from the top bar: the start screen then takes the focus on its heading.
  const [focusStartScreenHeading, setFocusStartScreenHeading] = useState(false);
  const openProjectSettings = useRef<OpenProjectSettingsSaver | null>(null);
  const engineCheck = useRef<(() => void) | null>(null);

  /** A failed request: a lost token is said at once; a missing engine only once GET health finds none either. */
  const handleServiceProblem = useCallback((error: unknown) => {
    const kind = serviceProblemOf(error);
    if (kind === "access_lost") setProblem(kind);
    if (kind !== "engine_stopped" || engineCheck.current !== null) return;
    engineCheck.current = pollHealth({
      ask: () => getHealth(accessToken),
      onReply: (reply) => {
        engineCheck.current = null;      // the engine answered: the next failed request is checked again
        setHealth(reply);
      },
      onProblem: setProblem,
      askAgainAfter: () => false,
    });
  }, []);

  const runs = useRunLoop(accessToken, handleServiceProblem);
  const [lastRunSeconds, setLastRunSeconds] = useState<ReadonlyMap<string, number>>(new Map());
  // A finished run's time is noted once, when the run loop shows its record.
  const [timedRun, setTimedRun] = useState<RunRecord | null>(null);
  if (runs.current !== timedRun) {
    const record = runs.current;
    setTimedRun(record);
    setLastRunSeconds((times) => lastRunSecondsWith(times, record));
  }
  // Save in the dialog waits, as Save in the Geometries panel does, while a run of the open project goes on.
  const openProjectRunActive = openProject !== null && runs.activeRun !== null && sameProjectName(runs.activeRun.project, openProject.name);
  const leavingInspect = useLeavingInspect(workspaceMode, openProjectRunActive ? messages.runInProgress : null);

  // Before the page is painted, so a dark theme never shows light first.
  useLayoutEffect(() => showTheme(theme), [theme]);

  useEffect(() => {
    const stopPolling = pollHealth({
      ask: () => getHealth(accessToken), onReply: setHealth, onProblem: setProblem, askAgainAfter: (reply) => isWarmingUp(reply.warm_up),
    });
    Promise.all([getSchema(accessToken), getModes(accessToken), getCriterionKeys(accessToken)])
      .then(([schema, modes, criterionKeys]) => setSetup({ schema, modes, criterionKeys: new Set(criterionKeys) })).catch(handleServiceProblem);
    return () => {
      stopPolling();
      engineCheck.current?.();
    };
  }, [handleServiceProblem]);

  /**
   * The projects and the examples, whose project (the one made from each) changes with every project made, renamed or deleted:
   * the examples the start screen shows wait for their answer.
   */
  const askForStartScreenLists = useCallback(() => {
    listProjects(accessToken).then(setProjects).catch(handleServiceProblem);
    getExamples(accessToken).then((read) => {
      setExamples(read);
      setExamplesCurrent(true);
    }).catch(handleServiceProblem);
  }, [handleServiceProblem]);
  const readStartScreenLists = () => {
    setExamplesCurrent(false);
    askForStartScreenLists();
  };
  const readProjectsFolder = useCallback(() => getProjectsFolder(accessToken).then(setProjectsFolder).catch(handleServiceProblem), [handleServiceProblem]);

  // While a project is open the examples are not current, so the start screen that shows next waits for them.
  const startScreenShown = openProject === null;
  if (!startScreenShown && examplesCurrent) setExamplesCurrent(false);
  useEffect(() => {
    if (startScreenShown) askForStartScreenLists();
  }, [startScreenShown, askForStartScreenLists]);

  // Whether the folder may change depends on a run being active, so it is asked again when a run starts or ends.
  const anyRunActive = runs.activeRun !== null;
  useEffect(() => {
    if (startScreenShown) void readProjectsFolder();
  }, [startScreenShown, anyRunActive, readProjectsFolder]);

  /** A failed request in words (failureTextOf), once the app has looked at it for a lost token or a stopped engine. */
  const failureText = (error: unknown): string => {
    handleServiceProblem(error);
    return failureTextOf(error);
  };

  /** Opens the project the request gives; resolves with the reason it failed, or null. */
  const openFrom = async (request: Promise<ProjectDetail>, withSetup = false): Promise<string | null> => {
    try {
      setOpenProject(await request);
      setNewProjectSetup(withSetup);
      setWorkspaceStartSteps(undefined);
      setWorkspaceMode("inputs");
      setFocusStartScreenHeading(false);
      return null;
    } catch (error) {
      return failureText(error);
    }
  };

  /** Resolves with the service's reason when the request fails, or null once it and *then* are done. */
  const reasonIfRefused = async <Reply,>(request: () => Promise<Reply>, then: (reply: Reply) => void): Promise<string | null> => {
    try {
      then(await request());
      return null;
    } catch (error) {
      return failureText(error);
    }
  };
  const isOpenProject = (name: string) => openProject !== null && sameProjectName(openProject.name, name);

  /**
   * After a rename, reset or delete: the open project's settings saver sends nothing more when its workspace closes (a save
   * to the old name, or of the old values over the fresh copy), and the run record and the auto-update choice follow the change.
   */
  const afterProjectChange = (name: string, newName: string | null, keepsAutoUpdate: boolean) => {
    if (isOpenProject(name)) openProjectSettings.current?.cancel();
    runs.forget(name);
    moveAutoUpdateChoice(name, keepsAutoUpdate ? newName : null);
    setLastRunSeconds((times) => {
      const moved = new Map(times);
      const seconds = moved.get(name.toLowerCase());
      moved.delete(name.toLowerCase());
      if (keepsAutoUpdate && newName !== null && seconds !== undefined) moved.set(newName.toLowerCase(), seconds);
      return moved;
    });
  };

  /**
   * Before a rename, reset or delete of the open project: its uploads and removals of input files under way end, then its waiting
   * or failed settings save is sent; resolves with how that save ended, or null for a project that is not open.
   */
  const settleOpenProject = async (name: string): Promise<SaveOutcome | null> => {
    const saver = isOpenProject(name) ? openProjectSettings.current : null;
    if (saver === null) return null;
    await saver.waitForInputChanges();
    return saver.flush();
  };

  const projectActions: ProjectActions = {
    openFolder: (name) => reasonIfRefused(() => openProjectFolder(accessToken, name), () => {}),
    rename: async (name, newName) => {
      // The settings are saved under the old name first; a save that fails keeps the project as it is.
      if ((await settleOpenProject(name)) === "failed") return messages.settingsNotSavedSoNotRenamed;
      return reasonIfRefused(() => renameProject(accessToken, name, newName), (renamed) => {
        afterProjectChange(name, renamed.name, true);
        if (!isOpenProject(name)) return readStartScreenLists();
        setOpenProject(renamed);
        setWorkspaceStartSteps(openWorkspaceSteps.current);
      });
    },
    delete: async (name, confirmName) => {
      await settleOpenProject(name);     // the save is discarded with the project, failed or not
      return reasonIfRefused(() => deleteProject(accessToken, name, confirmName), () => {
        afterProjectChange(name, null, false);
        if (!isOpenProject(name)) return readStartScreenLists();
        setFocusStartScreenHeading(true);
        setOpenProject(null);     // the start screen then reads its lists
      });
    },
    resetToExample: async (name) => {
      await settleOpenProject(name);     // the save is replaced by the example's, failed or not
      return reasonIfRefused(() => resetProjectToExample(accessToken, name), (reset) => {
        afterProjectChange(name, null, false);
        if (!isOpenProject(name)) return readStartScreenLists();
        setOpenProject(reset);
        setWorkspaceStartSteps(undefined);
        setWorkspaceMode("inputs");
        setOpenProjectResets((resets) => resets + 1);
      });
    },
  };

  const changeProjectsFolder = async (): Promise<ProjectsFolderChange> => {
    try {
      const choice = await chooseProjectsFolder(accessToken);
      if (choice.status === "changed") {
        // The start screen waits while the picker is open; should a project be open all the same, it belongs to the old folder,
        // as does the last run: a project of the same name in the new folder does not show that run's failure or warnings.
        openProjectSettings.current?.cancel();
        if (runs.current !== null) runs.forget(runs.current.project);
        setLastRunSeconds(new Map());
        setOpenProject(null);
        readStartScreenLists();
      }
      if (choice.status === "unavailable") return { status: "unavailable", problem: choice.problem ?? "" };
      return choice.status === "changed" ? { status: "changed", path: choice.path } : { status: "cancelled" };
    } catch (error) {
      return { status: "refused", reason: failureText(error) };
    } finally {
      void readProjectsFolder();      // the folder in use, and whether it may change (a run elsewhere may have started)
    }
  };

  const moveProjectsHere = async (): Promise<MoveProjectsReply | string> => {
    try {
      return await moveProjects(accessToken);
    } catch (error) {
      return failureText(error);
    } finally {
      readStartScreenLists();
    }
  };

  const runActiveFor = (name: string) => runs.activeRun !== null && sameProjectName(runs.activeRun.project, name);

  if (problem !== null) {
    return <div className="service-problem-overlay" role="alert"><MessageText parts={problem === "access_lost" ? messages.accessLost : messages.engineStopped} /></div>;
  }
  return (
    <AppThemeProvider value={theme}>
      <div className="app">
        <header className="top-bar">
          {openProject
            ? (
              <button type="button" className="top-bar-product top-bar-home" title={messages.backToProjects}
                      onClick={() => leavingInspect.leave(() => setOpenProject(null))}>{productMark}</button>
            )
            : <span className="top-bar-product">{productMark}</span>}
          {openProject && (
            <>
              <ProjectMenu projectName={openProject.name} exampleTitle={exampleTitleOf(openProject.example, examples)}
                           projectFolderPath={projectsFolder && projectFolderPath(projectsFolder.path, openProject.name)}
                           runActive={runActiveFor(openProject.name)} actions={projectActions} placement="top_bar"
                           beforeChange={leavingInspect.leave} />
              <span ref={setSettingsButtonSlot} className="top-bar-settings-slot" />
              <WorkspaceModeSwitch mode={workspaceMode} settingsToFix={modeFixes} onChange={(mode) => {
                if (mode !== workspaceMode) leavingInspect.leave(() => setWorkspaceMode(mode));
              }} />
            </>
          )}
          <span className="top-bar-device">
            {health && <DeviceStatus warmUp={health.warm_up} />}
            {openProject && <LastRunTime seconds={lastRunSeconds.get(openProject.name.toLowerCase())} />}
          </span>
          <HelpMenu onShowAbout={() => setAboutOpen(true)} />
          <ThemeButton theme={theme} onChange={setTheme} />
        </header>
        {openProject === null && (
          <StartScreen accessToken={accessToken} health={health} projects={projects} examples={examplesCurrent ? examples : null} projectsFolder={projectsFolder}
                       activeRunProject={runs.activeRun?.project ?? null} projectActions={projectActions} headingTakesFocus={focusStartScreenHeading}
                       onCreateProject={(name) => openFrom(createProject(accessToken, name), true)}
                       onOpenProject={(name) => openFrom(getProject(accessToken, name))}
                       onTryExample={(example) => openFrom(example.project
                         ? getProject(accessToken, example.project)       // made from this example before (R2 7.4)
                         : createProjectFromExample(accessToken, freeProjectName(example.title, (projects ?? []).map((project) => project.name)), example.name))}
                       onChangeProjectsFolder={changeProjectsFolder} onMoveProjects={moveProjectsHere} onShowAbout={() => setAboutOpen(true)} />
        )}
        {openProject !== null && setup !== null && (
          <ProjectWorkspace key={`${openProject.name}/${openProjectResets}`} token={accessToken} project={openProject} schema={setup.schema} modes={setup.modes} criterionKeys={setup.criterionKeys}
                            mode={workspaceMode} warmUpState={health?.warm_up.state ?? null} runs={runs} onServiceProblem={handleServiceProblem}
                            onShowProjects={() => setOpenProject(null)} onSettingsSaverReady={(saver) => { openProjectSettings.current = saver; }}
                            startSteps={workspaceStartSteps} onStepsChange={(steps) => { openWorkspaceSteps.current = steps; }}
                            onInspectUnsavedChange={leavingInspect.onUnsavedChange} onInspectTurnsReady={leavingInspect.onTurnsReady}
                            onGoToEnvelope={() => leavingInspect.leave(() => setWorkspaceMode("design"))} onGoToInspect={() => setWorkspaceMode("inspect")}
                            onGoToInputs={() => leavingInspect.leave(() => setWorkspaceMode("inputs"))}
                            onGoToOutputs={() => leavingInspect.leave(() => setWorkspaceMode("outputs"))}
                            onGoToDevelop={() => leavingInspect.leave(() => setWorkspaceMode("develop"))} onModeFixesChange={setModeFixes}
                            settingsButtonSlot={settingsButtonSlot}
                            startsWithSetup={newProjectSetup} onSetupClosed={() => setNewProjectSetup(false)} />
        )}
        {leavingInspect.dialog}
        {aboutOpen && (
          <AboutDialog version={health?.version ?? null}
                       device={health && !isWarmingUp(health.warm_up) ? deviceLine(health.warm_up) || null : null}
                       onClose={() => setAboutOpen(false)} />
        )}
      </div>
    </AppThemeProvider>
  );
}
