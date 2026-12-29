// The state of one run as its events arrive: each stage waiting, running or done, the batch count of the ray tracing,
// the issues, and how the run ended. The engine reports progress 0 of 1 when a stage starts and 1 of 1 when it ends, and the
// batches of the ray tracing in between; a stage counts as done when a later stage starts or the run finishes, since the
// last batch of the ray tracing is not the end of its stage.
//
// A run of a chain runs each criterion's preprocessing and thresholding in the chain's order, then exporting and
// massing: the progress of each is kept under its own key (progressKey), so two criteria's stages do not overwrite each other.
//
// useRunLoop runs one pipeline at a time, as the engine does: it starts a run, follows its events and keeps the last run's
// state, for any project, so a run goes on being followed while another project is open. A simulation of the studies (Simulate's
// Run) is one more job of the same loop, of one stage, "simulate", whose events name the study being run.
//
// Before the engine, a run that analyses an energy-weighted criterion calculates the typical building's weights when they are
// missing or out of date: progress of the stage "typical_building", of no criterion, which the run's reply does not list. Its
// first event puts it at the front of the run's order; it is not a pipeline stage (runStages leaves it out).
import { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiError, cancelRun, configErrorOf, failureTextOf, reportServiceProblem, startRun, startSimulation as postSimulation, type FieldErrorReply,
} from "../api_client/client";
import { subscribeToRunEvents, type IssueValues, type RunEvent } from "../api_client/events";
import { useLatest } from "../hooks/use_latest";
import { messages } from "../messages";
import type { PipelineStage } from "../stages";

export type StageRunState = "waiting" | "running" | "done";
export type RunEnding = "finished" | "failed" | "cancelled" | "connection_lost";

export interface StageProgress {
  state: StageRunState;
  done: number;
  total: number;
}

export interface RunIssue {
  /** The stage that raised it; null for an issue raised before any stage began (the config loading). */
  stage: string | null;
  /** The criterion whose stage raised it; null or absent for a stage of the whole chain. */
  criterion?: string | null;
  /** The study whose simulation raised it; null or absent outside Simulate. */
  study?: string | null;
  code: string;
  /** The engine's wording, for the command line. */
  message: string;
  /** The numbers and names of the warning, which the app's sentence uses (issue_text.ts). */
  values: IssueValues;
}

export interface RunFailure {
  error_type: string;
  message: string;
  field_errors: FieldErrorReply[];
  /** The names in the message, which the app's sentence uses (viewFeatureFailureOf); absent: none. */
  values?: IssueValues;
  /** The criterion whose settings a refused start found invalid (ConfigErrorReply.criterion); absent or null: none named. */
  criterion?: string | null;
}

export interface RunState {
  /** The progress keys (progressKey) of the stages the run brings up to date, in the order it runs them. */
  order: string[];
  stages: Record<string, StageProgress>;
  issues: RunIssue[];
  final: RunEnding | null;
  failure: RunFailure | null;
  /** The close code of a connection that ended before the run's last event. */
  lostConnectionCode: number | null;
  startedAt: number;
  endedAt: number | null;
  /** In a simulation, the id of the study the engine is running (from its progress events); absent in a pipeline run. */
  study?: string | null;
}

/** The one stage of a simulation (Simulate's Run), outside the pipeline stages. */
export const SIMULATE_STAGE = "simulate";
/** The calculation of the typical building's weights a run may do before the engine, outside the pipeline stages. */
export const TYPICAL_BUILDING_STAGE = "typical_building";

const STAGE_DISPLAY_NAMES: Record<PipelineStage | typeof SIMULATE_STAGE | typeof TYPICAL_BUILDING_STAGE, string> = {
  preprocessing: "Analysis",
  thresholding: "Carving",
  exporting: "Envelope mesh",
  massing: "Massing",
  simulate: "Simulation",
  typical_building: messages.typicalBuilding,
};

export function stageDisplayName(stage: string): string {
  return STAGE_DISPLAY_NAMES[stage as PipelineStage] ?? stage;
}

const CRITERION_STAGES: readonly string[] = ["preprocessing", "thresholding"];
const KEY_SEPARATOR = ":";

/**
 * Where a stage's progress is kept in a run: "<criterion id>:<stage>" for a criterion's preprocessing or thresholding, the stage
 * alone for exporting and massing, which read the whole chain (and for any stage of a run whose reply named no criterion).
 */
export function progressKey(criterion: string | null, stage: string): string {
  return criterion === null ? stage : `${criterion}${KEY_SEPARATOR}${stage}`;
}

export function stageOfKey(key: string): string {
  return key.slice(key.lastIndexOf(KEY_SEPARATOR) + 1);
}

/** The criterion of a progress key; null for a stage of the whole chain. */
export function criterionOfKey(key: string): string | null {
  const separator = key.lastIndexOf(KEY_SEPARATOR);
  return separator < 0 ? null : key.slice(0, separator);
}

/**
 * The progress keys of a run, in the order it runs them: each criterion's stages (StartRunReply.criterion_stages) in the chain's
 * order (*chainOrder*, the ids of the cards; the reply's object reads number-like ids in ascending order), then exporting and
 * massing. A reply that names no criterion stages keeps the stages as they are.
 */
export function runOrderOf(stages: readonly string[], criterionStages?: Record<string, string[]>, chainOrder: readonly string[] = []): string[] {
  const running = Object.keys(criterionStages ?? {}).filter((id) => criterionStages![id].length > 0);
  if (running.length === 0) return [...stages];
  const inChainOrder = [...chainOrder.filter((id) => running.includes(id)), ...running.filter((id) => !chainOrder.includes(id))];
  return [
    ...inChainOrder.flatMap((id) => criterionStages![id].map((stage) => progressKey(id, stage))),
    ...stages.filter((stage) => !CRITERION_STAGES.includes(stage)),
  ];
}

/** A run that has just started: its first stage running, the others waiting. *stages*: its progress keys (runOrderOf). */
export function initialRunState(stages: string[], startedAt = Date.now()): RunState {
  return {
    order: stages,
    stages: Object.fromEntries(stages.map((stage, index) => [stage, { state: index === 0 ? "running" : "waiting", done: 0, total: 0 }])),
    issues: [],
    final: null,
    failure: null,
    lostConnectionCode: null,
    startedAt,
    endedAt: null,
  };
}

function withEveryStageDone(stages: Record<string, StageProgress>): Record<string, StageProgress> {
  return Object.fromEntries(Object.entries(stages).map(([stage, progress]) => [stage, { ...progress, state: "done" }]));
}

export function runReducer(state: RunState, event: RunEvent, now = Date.now()): RunState {
  if (state.final !== null) return state;
  switch (event.type) {
    case "stage_progress": {
      if (event.stage === null) return state;
      if (event.stage === TYPICAL_BUILDING_STAGE && !state.order.includes(TYPICAL_BUILDING_STAGE)) state = withTypicalBuildingFirst(state);
      const ownKey = progressKey(event.criterion, event.stage);
      const key = state.order.includes(ownKey) ? ownKey : event.stage;
      const position = state.order.indexOf(key);
      if (position < 0) return state;
      const stages = { ...state.stages };
      state.order.forEach((earlier, index) => {
        if (index < position) stages[earlier] = { ...stages[earlier], state: "done" };
      });
      stages[key] = { state: "running", done: event.done, total: event.total };
      return event.study === undefined ? { ...state, stages } : { ...state, stages, study: event.study };
    }
    case "issue":
      return { ...state, issues: [...state.issues, { stage: event.stage, criterion: event.criterion ?? null, study: event.study ?? null, code: event.code, message: event.message, values: event.values ?? {} }] };
    case "run_finished":
      return { ...state, stages: withEveryStageDone(state.stages), final: "finished", endedAt: now };
    case "run_failed":
      return { ...state, final: "failed", endedAt: now,
               failure: { error_type: event.error_type, message: event.message, field_errors: event.field_errors, values: event.values } };
    case "run_cancelled":
      return { ...state, final: "cancelled", endedAt: now };
    case "connection_lost":
      return { ...state, final: "connection_lost", lostConnectionCode: event.code, endedAt: now };
  }
}

/** The run with the typical building's calculation in front of its stages, which wait until it is done. */
function withTypicalBuildingFirst(state: RunState): RunState {
  const waiting = Object.fromEntries(Object.entries(state.stages).map(([key, progress]) => [key, { ...progress, state: "waiting" as const }]));
  return { ...state, order: [TYPICAL_BUILDING_STAGE, ...state.order], stages: { [TYPICAL_BUILDING_STAGE]: { state: "running", done: 0, total: 0 }, ...waiting } };
}

/** The pipeline stages of the run, each once, in the order it runs them (not the typical building's calculation). */
export function runStages(state: RunState): string[] {
  return [...new Set(state.order.map(stageOfKey))].filter((stage) => stage !== TYPICAL_BUILDING_STAGE);
}

/**
 * How far the run is with a pipeline stage: done once every criterion's is, waiting while none has started, running in between;
 * null when the run does not bring it up to date. With *criterion*: that criterion's own stage only (and a stage of a run that
 * named no criterion).
 */
export function stageRunState(state: RunState, stage: string, criterion?: string): StageRunState | null {
  const keys = state.order.filter((key) => stageOfKey(key) === stage
    && (criterion === undefined || criterionOfKey(key) === null || criterionOfKey(key) === criterion));
  if (keys.length === 0) return null;
  const states = keys.map((key) => state.stages[key].state);
  if (states.every((progress) => progress === "done")) return "done";
  return states.every((progress) => progress === "waiting") ? "waiting" : "running";
}

/** The pipeline stages of the run that are done so far (for every criterion). */
export function stagesDone(state: RunState): string[] {
  return runStages(state).filter((stage) => stageRunState(state, stage) === "done");
}

/** The criterion whose stage the run is working on; null when it is on exporting or massing, or not running. */
export function runningCriterion(state: RunState): string | null {
  if (state.final !== null) return null;
  const running = state.order.find((key) => state.stages[key].state === "running");
  return running === undefined ? null : criterionOfKey(running);
}

/** The state of each criterion's stages in the run, by criterion id (the cards' status while it runs). */
export function criterionProgressOf(state: RunState): Record<string, Record<string, StageRunState>> {
  const progress: Record<string, Record<string, StageRunState>> = {};
  for (const key of state.order) {
    const criterion = criterionOfKey(key);
    if (criterion !== null) progress[criterion] = { ...progress[criterion], [stageOfKey(key)]: state.stages[key].state };
  }
  return progress;
}

/** The ids of the criteria whose thresholding the run has in its order, in that order. */
export function criteriaCarvedBy(state: RunState): string[] {
  return state.order.filter((key) => stageOfKey(key) === "thresholding").flatMap((key) => criterionOfKey(key) ?? []);
}

/** How far the run is, 0 to 1, for the progress bar: the finished stages and the batch fraction of the running one. */
export function runProgressShare(state: RunState): number {
  if (state.order.length === 0) return 1;
  let share = 0;
  for (const stage of state.order) {
    const progress = state.stages[stage];
    if (progress.state === "done") share += 1;
    else if (progress.state === "running" && progress.total > 0) share += Math.min(1, progress.done / progress.total);
  }
  return share / state.order.length;
}

// The loop of runs -------------------------------------------------------------------------------------------------------

/**
 * The button that started a run: its progress and outcome are shown under it. "build" is Carving's Build envelope and
 * massing, which opens the Envelope and massing step and shows its run there; "build_envelope" and "build_massing" are the
 * buttons of that step's two parts. "simulate" is Simulate's Run: a simulation of the studies, which shares the engine with
 * the pipeline runs (one job at a time) but none of their stages.
 */
export type RunOrigin = "carving_run_analysis" | "carving_update" | "build" | "build_envelope" | "build_massing" | "export_format"
  | "simulate";

/** The run of *project* the steps of Design follow (the last run's record, unless it was a simulation); null otherwise. */
export function pipelineRecordOf(runs: Pick<RunLoop, "current">, project: string): RunRecord | null {
  const record = runs.current;
  return record !== null && record.project === project && record.origin !== "simulate" ? record : null;
}

/** Why a run cannot start now: a simulation or a run of the pipeline is starting or under way; null when none is. */
export function activeRunReason(activeRun: RunLoop["activeRun"]): string | null {
  if (activeRun === null) return null;
  return activeRun.origin === "simulate" ? messages.simulationInProgress : messages.runInProgress;
}

export interface RunRecord {
  /** Counts the runs asked for in this page, so each one is followed once. */
  serial: number;
  project: string;
  origin: RunOrigin;
  runId: string | null;
  state: RunState;
  /** The service's reason when it refused to start the run (a run already active, inputs missing); null otherwise. */
  refusal: string | null;
  /**
   * The inputs a refused start lacked (MissingInputsReply.missing_inputs: "max_volume", "test_surfaces:<criterion id>", ...);
   * absent for any other record.
   */
  missingInputs?: string[];
  /**
   * Whether the user has left the value the run was started for (a threshold moved again while it ran): its results are then
   * neither fetched nor shown as current, since the run that follows brings the value the user is at. Absent: never.
   */
  isSuperseded?: () => boolean;
}

/** How a request to run ended: as the run ended, with nothing to run, or with no run started (refused, or a run active). */
export type RunOutcome = RunEnding | "up_to_date" | "not_started";

export interface RunStartOptions {
  /** Goes into the run's record (RunRecord.isSuperseded). */
  isSuperseded?: () => boolean;
  /** The ids of the project's criteria in chain order: the order of their stages in the run (runOrderOf). */
  chainOrder?: readonly string[];
}

export interface RunLoop {
  /** The run in progress, or the last one, of any project. */
  current: RunRecord | null;
  /** The project and button of the run starting or in progress (the engine runs one at a time); null when none is. */
  activeRun: { project: string; origin: RunOrigin } | null;
  /**
   * A short message at a button, for three seconds: "Results are up to date" when the service had nothing to run, "A run is in
   * progress" when the button was pressed while a run was starting or under way.
   */
  notice: RunNotice | null;
  /** Brings *produce* up to date; resolves at the run's last event. */
  start: (project: string, produce: string[], origin: RunOrigin, options?: RunStartOptions) => Promise<RunOutcome>;
  /**
   * Runs the studies of *project* that need a run, or the study of *studyId* alone (POST simulate), as a run of origin "simulate",
   * followed through the same events; resolves at its last event. It changes no pipeline stage, so the stage status of the project
   * is not taken as stale while it runs.
   */
  startSimulation: (project: string, studyId?: string) => Promise<RunOutcome>;
  cancel: () => void;
  /**
   * Made before a request about *project* (its stage status), it tells when the reply comes whether the reply still holds: not
   * when it was asked for or answered while a run of the project was starting or under way, nor after one started since. A run
   * removes the records of its stages when it starts and writes them when it ends, so a status read across a run says
   * "missing" for results on screen.
   */
  replyStillHolds: (project: string) => () => boolean;
  /**
   * Drops the last run's record when it is of *project* (names ignore letter case) and no run is starting or under way: a project
   * renamed, reset or deleted does not show the failure, cancel or warnings of a run of its old content.
   */
  forget: (project: string) => void;
}

export interface RunNotice {
  project: string;
  origin: RunOrigin;
  message: string;
}

export const NOTICE_MILLISECONDS = 3000;
const WEBSOCKET_CLOSE_UNAUTHORIZED = 4401;

/** A refused start whose settings the service found invalid (ConfigError), as a failed run that names its fields. */
function refusedSettingsFailure(error: unknown): RunFailure | null {
  const reply = configErrorOf(error);
  if (reply === null) return null;
  return { error_type: "ConfigError", message: reply.field_errors.map((fieldError) => fieldError.message).join(" "), field_errors: reply.field_errors,
           criterion: reply.criterion ?? null };
}

/** The inputs a refused start lacked (MissingInputsReply), or undefined for another refusal. */
function missingInputsOf(error: unknown): string[] | undefined {
  if (!(error instanceof ApiError) || typeof error.body !== "object" || error.body === null) return undefined;
  const missing = (error.body as { missing_inputs?: unknown }).missing_inputs;
  return Array.isArray(missing) ? missing.map(String) : undefined;
}

/** What a connection that ended before the run's last event says about the service, as a failed request would say it. */
function problemOfLostConnection(code: number): unknown {
  return code === WEBSOCKET_CLOSE_UNAUTHORIZED ? new ApiError(401, { detail: "The token was refused." }) : new TypeError("The engine closed the connection.");
}

export function useRunLoop(token: string, onServiceProblem: (error: unknown) => void): RunLoop {
  const [current, setCurrent] = useState<RunRecord | null>(null);
  const [activeRun, setActiveRun] = useState<RunLoop["activeRun"]>(null);
  const [notice, setNotice] = useState<RunNotice | null>(null);
  const latestRecord = useRef<RunRecord | null>(null);       // ahead of the render that shows it
  const busy = useRef(false);
  const busyProject = useRef<string | null>(null);
  const runsAskedFor = useRef(0);
  const runsAskedForByProject = useRef(new Map<string, number>());
  const stopEvents = useRef<(() => void) | null>(null);
  const noticeTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const reportProblem = useLatest(onServiceProblem);

  useEffect(() => () => {
    stopEvents.current?.();
    clearTimeout(noticeTimer.current);
  }, []);

  const show = (record: RunRecord) => {
    latestRecord.current = record;
    setCurrent(record);
  };
  const release = () => {
    busy.current = false;
    busyProject.current = null;
    setActiveRun(null);
  };
  const showNotice = (project: string, origin: RunOrigin, message: string) => {
    clearTimeout(noticeTimer.current);
    setNotice({ project, origin, message });
    noticeTimer.current = setTimeout(() => setNotice(null), NOTICE_MILLISECONDS);
  };

  /** Follows the events of the run shown last until its last event, then lets the next run start. */
  const followEvents = useCallback((runId: string) => new Promise<RunOutcome>((resolve) => {
    stopEvents.current = subscribeToRunEvents(runId, token, (event) => {
      const record = latestRecord.current!;
      const state = runReducer(record.state, event);
      if (state === record.state) return;
      show({ ...record, state });
      if (state.final === null) return;
      stopEvents.current?.();
      stopEvents.current = null;
      release();
      if (event.type === "connection_lost") reportProblem.current(problemOfLostConnection(event.code));
      resolve(state.final);
    });
  }), [token, reportProblem]);

  const start = useCallback(async (project: string, produce: string[], origin: RunOrigin, options: RunStartOptions = {}): Promise<RunOutcome> => {
    const { isSuperseded } = options;
    if (busy.current) {
      showNotice(project, origin, messages.runInProgress);
      return "not_started";
    }
    busy.current = true;
    busyProject.current = project;
    setActiveRun({ project, origin });
    const serial = ++runsAskedFor.current;
    runsAskedForByProject.current.set(project, (runsAskedForByProject.current.get(project) ?? 0) + 1);
    let reply;
    try {
      reply = await startRun(token, project, produce);
    } catch (error) {
      release();
      if (reportServiceProblem(error, reportProblem.current)) {
        return "not_started";
      }
      const settingsFailure = refusedSettingsFailure(error);
      if (settingsFailure !== null) {
        show({ serial, project, origin, runId: null, refusal: null, isSuperseded,
               state: { ...initialRunState([]), final: "failed", failure: settingsFailure, endedAt: Date.now() } });
      } else {
        show({ serial, project, origin, runId: null, state: initialRunState([]), refusal: failureTextOf(error), missingInputs: missingInputsOf(error),
               isSuperseded });
      }
      return "not_started";
    }
    if (reply.status === "up_to_date" || reply.run_id === null) {
      release();
      showNotice(project, origin, messages.resultsUpToDate);
      return "up_to_date";
    }
    show({ serial, project, origin, runId: reply.run_id, state: initialRunState(runOrderOf(reply.stages, reply.criterion_stages, options.chainOrder)),
           refusal: null, isSuperseded });
    return followEvents(reply.run_id);
  }, [token, followEvents, reportProblem]);

  // A simulation holds the engine as a run does, but is not a run of the project's stages: busyProject and the count of the
  // project's runs stay as they were, so a stage status read meanwhile still holds.
  const startSimulation = useCallback(async (project: string, studyId?: string): Promise<RunOutcome> => {
    const origin: RunOrigin = "simulate";
    if (busy.current) {
      showNotice(project, origin, messages.runInProgress);
      return "not_started";
    }
    busy.current = true;
    setActiveRun({ project, origin });
    const serial = ++runsAskedFor.current;
    let reply;
    try {
      reply = await postSimulation(token, project, studyId);
    } catch (error) {
      release();
      if (!reportServiceProblem(error, reportProblem.current)) {
        show({ serial, project, origin, runId: null, state: initialRunState([]), refusal: failureTextOf(error) });
      }
      return "not_started";
    }
    if (reply.run_id === null) {
      release();
      showNotice(project, origin, messages.resultsUpToDate);
      return "up_to_date";
    }
    show({ serial, project, origin, runId: reply.run_id, state: initialRunState(reply.stages), refusal: null });
    return followEvents(reply.run_id);
  }, [token, followEvents, reportProblem]);

  const cancel = useCallback(() => {
    const record = latestRecord.current;
    if (record?.runId == null || record.state.final !== null) return;
    cancelRun(token, record.runId).catch((error) => { reportServiceProblem(error, reportProblem.current); });
  }, [token, reportProblem]);

  const replyStillHolds = useCallback((project: string) => {
    const runsBefore = runsAskedForByProject.current.get(project) ?? 0;
    const askedDuringARun = busyProject.current === project;
    return () => !askedDuringARun && busyProject.current !== project && (runsAskedForByProject.current.get(project) ?? 0) === runsBefore;
  }, []);

  const forget = useCallback((project: string) => {
    const record = latestRecord.current;
    if (record === null || record.project.toLowerCase() !== project.toLowerCase() || busy.current) return;
    latestRecord.current = null;
    setCurrent(null);
  }, []);

  return { current, activeRun, notice, start, startSimulation, cancel, replyStillHolds, forget };
}
