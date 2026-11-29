// The parts that show and start runs (UX 5.5 to 5.7, 6): the criterion's carving rule, the Envelope and massing and Export steps,
// their buttons (Run analysis and Build envelope pinned under the steps in Criteria, with the progress of a carving
// update; Build envelope and Build massing in the two parts of their step, R2 5), the progress under the button that started a run, and what
// the 3D view draws of the results (dimmed while out of date or replaced, listed as missing after a run that stopped before their
// stage). ProjectWorkspace gives them the project's form, stage status and run loop; the results are fetched here and again as
// each stage of a run is done.
import { useRef, useState, type ReactNode } from "react";
import { downloadWithToken, failureTextOf, reportServiceProblem, type RunSummary, type ViewCellsSummary } from "../api_client/client";
import { useProjectSession } from "../api_client/project_session";
import { useLatest } from "../hooks/use_latest";
import { messages } from "../messages";
import { analysisDiffersFromStored, shownValue, type FormState, type SaveOutcome } from "../settings_form/form_state";
import type { StepFormAction } from "../settings_form/two_forms";
import type { Point3 } from "../viewer/local_origin";
import type { LayerName } from "../viewer/scene";
import type { ViewerPaneProps } from "../viewer_overlays/ViewerPane";
import { CarvingStep, countedFromHeightOf, thresholdControlOf } from "../criteria/CarvingStep";
import { CriteriaRunBar } from "../criteria/CriteriaRunBar";
import { carvingUpdatedText, runActionOf } from "../criteria/criteria_state";
import type { CriteriaOfResults } from "../criteria/use_workspace_criteria";
import { EnvelopeAndMassingStep } from "../steps/EnvelopeAndMassingStep";
import { DevelopView } from "../develop/DevelopView";
import type { SiteOfDevelop } from "../develop/SiteRules";
import { exportDownloads, ExportStep, type ExportDownload } from "../steps/ExportStep";
import { RunProgress, type GoToSetting } from "../common/RunProgress";
import { RunReportPanel } from "../steps/RunReportPanel";
import { runAnalysisAfterSaving, RunAnalysisButton, SettingsToFix } from "../settings_form/SettingsStep";
import {
  activeRunReason, criteriaCarvedBy, criterionProgressOf, pipelineRecordOf, runProgressShare, runStages, stageRunState, type RunLoop, type RunOrigin, type RunOutcome,
  type RunRecord,
} from "../common/run_state";
import { useResultsFollowingRun, useRunResults, type ResultName, type RunResults } from "../steps/run_results";
import type { PipelineStage, StageState, StepName } from "../stages";
import { createThresholdUpdateQueue, type ThresholdUpdateQueue } from "./threshold_queue";

export const ANALYSIS_STAGES: PipelineStage[] = ["thresholding"];     // Run analysis: preprocessing is added when it is out of date
export const CARVING_STAGES: PipelineStage[] = ["thresholding"];
export const BUILD_STAGES: PipelineStage[] = ["exporting"];     // Build envelope, pinned in Criteria (Develop builds the massing)
// Build envelope and Build massing (R2 5): the massing reads the carving, not the envelope, so each runs its own stage. A mesh
// format change runs the envelope's.
export const ENVELOPE_STAGES: PipelineStage[] = ["exporting"];
export const MASSING_STAGES: PipelineStage[] = ["massing"];
// A mesh format change rebuilds every part that exists: the envelope (Carve) and the massing (Develop).
const FORMAT_STAGES: PipelineStage[] = ["exporting", "massing"];
const PIPELINE_STAGES: readonly PipelineStage[] = ["preprocessing", "thresholding", "exporting", "massing"];
/** The stages each criterion runs on its own; exporting and massing read the whole chain. */
const ANALYSIS_OF_CRITERION: readonly PipelineStage[] = ["preprocessing", "thresholding"];

/** The step whose summary counts the warnings of a run started by each button (a simulation's are Simulate's). */
const STEP_OF_ORIGIN: Record<Exclude<RunOrigin, "simulate">, StepName> = {
  carving_run_analysis: "criteria",
  carving_update: "criteria",
  build: "envelope_and_massing",
  build_envelope: "envelope_and_massing",
  build_massing: "envelope_and_massing",
  export_format: "export",
};

/** The layers each stage's results are drawn in (the band of the view features only while it shows what is still seen). */
const LAYERS_OF_STAGE: Record<PipelineStage, LayerName[]> = {
  preprocessing: ["sky_dome"],
  thresholding: ["kept_voxels", "carved_voxels", "carved_by_criterion", "view_features"],
  exporting: ["envelope"],
  massing: ["building_massing"],
};

/** Whether the results hold what a layer draws: the voxels need the score points with the carving's mask and its summary. */
function layerHasData(layer: LayerName, results: RunResults): boolean {
  switch (layer) {
    case "kept_voxels":
    case "carved_voxels":
      return results.scorePoints?.kept != null && results.summary?.carving != null;
    case "sky_dome":
      return results.skyDome !== null;
    case "envelope":
      return results.envelope !== null;
    case "building_massing":
      return results.massing !== null;
    default:
      return true;
  }
}

/**
 * Whether a stage's layers are dimmed: while a run of the project brings the stage up to date, until the run has done it;
 * after a run of a value the user has since left, whose results were not fetched (the run that follows brings them); while
 * the stage's results are fetched again (*stagesBeingFetched*), since what is on screen may be older; otherwise while its stage
 * status is not current (UX 6.3).
 */
export function isStageDimmed(stage: PipelineStage, record: RunRecord | null, stages: Record<PipelineStage, StageState>,
                              stagesBeingFetched: readonly PipelineStage[] = [], criterion?: string): boolean {
  if (stagesBeingFetched.includes(stage)) return true;
  // The selected criterion's analysis and carving (*criterion*) are dimmed by a run that has that stage to do for it, until the
  // run is done with the stage for every criterion (its results are fetched then); a run that thresholds only the criteria after
  // it leaves its carving as it is.
  const ownStageInRun = record !== null && stageRunState(record.state, stage, criterion) !== null;
  const inRun = ownStageInRun ? stageRunState(record.state, stage) : null;
  const runUnderWay = record !== null && record.state.final === null && record.refusal === null;
  if (runUnderWay && inRun !== null) return inRun !== "done";
  if (record !== null && inRun !== null && (record.isSuperseded?.() ?? false)) return true;
  return stages[stage] !== "current";
}

/** *criterion*: the selected one, whose analysis and carving are drawn (isStageDimmed). */
export function dimmedLayersOf(record: RunRecord | null, stages: Record<PipelineStage, StageState>,
                               stagesBeingFetched: readonly PipelineStage[] = [], criterion?: string): LayerName[] {
  return (Object.keys(LAYERS_OF_STAGE) as PipelineStage[])
    .filter((stage) => isStageDimmed(stage, record, stages, stagesBeingFetched, ANALYSIS_OF_CRITERION.includes(stage) ? criterion : undefined))
    .flatMap((stage) => LAYERS_OF_STAGE[stage]);
}

/** The layers each result draws; a result without one shows nowhere in the view. */
const LAYERS_OF_RESULT: Partial<Record<ResultName, LayerName[]>> = {
  scorePoints: ["kept_voxels", "carved_voxels"], skyDome: ["sky_dome"], envelope: ["envelope"], massing: ["building_massing"],
};

/** The layers whose result could not be read, with the note the layers menu shows for each. */
export function unreadableLayerNotes(results: RunResults): Partial<Record<LayerName, string>> {
  return Object.fromEntries(results.unreadable.flatMap((name) => (LAYERS_OF_RESULT[name] ?? []).map(
    (layer) => [layer, name === "skyDome" ? messages.skyDomeUnreadable : messages.resultUnreadable]))) as Partial<Record<LayerName, string>>;
}

/** The layers of a run that was cancelled or failed whose stage left no data: listed with the missing-result note (UX 8.2). */
export function missingLayersOf(record: RunRecord | null, results: RunResults, isWeightedMode: boolean): LayerName[] {
  if (record === null || (record.state.final !== "cancelled" && record.state.final !== "failed")) return [];
  // layerHasData has no case for the by-criterion layer, which exists only with several criteria: useResultSteps lists it as missing then.
  return runStages(record.state).flatMap((stage) => LAYERS_OF_STAGE[stage as PipelineStage] ?? [])
    .filter((layer) => (layer !== "sky_dome" || isWeightedMode) && !layerHasData(layer, results));
}

/**
 * The stages whose results to fetch when the service answers that *produce* is up to date: the stages asked for, and the
 * earlier ones the page does not hold as current. "Up to date" says all of them are current, and a page that did not follow
 * the run that made them (it was reloaded during the run, or the run was started in another tab) holds an older status and
 * no results or older ones for them.
 */
export function stagesToFetchWhenUpToDate(produce: readonly string[], stages: Record<PipelineStage, StageState>): PipelineStage[] {
  const lastAskedFor = Math.max(...produce.map((stage) => PIPELINE_STAGES.indexOf(stage as PipelineStage)));
  return PIPELINE_STAGES.filter((stage, index) => produce.includes(stage) || (index < lastAskedFor && stages[stage] !== "current"));
}

/**
 * The carving of the selected criterion in the run summary (its entry of the chain's criteria); without a criterion, or from a
 * summary that lists none, the carving of the last criterion that is on.
 */
export function carvingOfCriterion(summary: RunSummary | null, criterionId?: string): RunSummary["carving"] {
  const entries = summary?.criteria ?? [];
  if (criterionId === undefined || entries.length === 0) return summary?.carving ?? null;
  return entries.find((entry) => entry.id === criterionId)?.carving ?? null;
}

/** How the selected criterion's view regions were cut into cells in the run summary (a view criterion's entry); null for another mode or no run. */
export function viewCellsOfCriterion(summary: RunSummary | null, criterionId?: string): ViewCellsSummary | null {
  const entries = summary?.criteria ?? [];
  const entry = criterionId === undefined ? entries[entries.length - 1] : entries.find((candidate) => candidate.id === criterionId);
  return entry?.view_cells ?? null;
}

/** The level each region used (m), by region name, from the cells of a run; undefined without cells. `levels` runs in the order of `regions`. */
export function regionLevelsOf(cells: ViewCellsSummary | null): Record<string, number | null> | undefined {
  return cells === null ? undefined : Object.fromEntries(cells.regions.map((name, index) => [name, cells.levels[index] ?? null]));
}

/**
 * Where the 3D view cuts the selected criterion's test surfaces: for a view criterion on Whole view that counts its test points from a
 * height above 0 (the one the fold's control shows, *heldHeight* while it is moved), at the elevation of its lowest test point plus that
 * height, in the local coordinates of the meshes; null in every other case, and before an analysis has reported that elevation.
 */
export function testSurfacesCutOf(form: FormState, criterionId: string | undefined, heldHeight: number | null, cells: ViewCellsSummary | null,
                                  origin: Point3): { groupId: string; z: number } | null {
  const height = countedFromHeightOf(form, heldHeight);
  const lowestZ = cells?.points_lowest_z ?? null;
  if (height === null || lowestZ === null || criterionId === undefined) return null;
  return { groupId: criterionId, z: lowestZ + height - origin[2] };
}

export interface ResultStepsContext extends CriteriaOfResults {
  /** The selected criterion, whose carving, score points and sky dome are shown; absent: the service's default. */
  criterionId?: string;
  /** The settings that belong to a criterion (GET criterion-keys): a run failing on another, a shared one, names no criterion. */
  criterionKeys?: ReadonlySet<string>;
  /** The project's view features: the colours the regions of a view result are drawn in (the run names them as the features were named then). */
  viewFeatures?: readonly { name: string; colour: string }[];
  form: FormState;
  /** The form after every action so far, read after a save is awaited. */
  currentForm: () => FormState;
  /** Changes the settings, each in the form that owns it (bothForms). */
  dispatch: (action: StepFormAction) => void;
  flushSave: () => Promise<SaveOutcome>;
  changeAndSave: (values: Record<string, unknown>) => Promise<SaveOutcome>;
  isWeightedMode: boolean;
  stages: Record<PipelineStage, StageState>;
  /** Asks for the stage status again; *completedStages* count as current until the reply. */
  refreshStageStatus: (completedStages?: readonly string[]) => void;
  runs: RunLoop;
  /** Why no run can start now (a run, the inputs, a setting, the warm-up), as Criteria says it; null when one can. */
  runBlocker: string | null;
  /** What leads to a setting to fix that *runBlocker* names in another place (Open settings); absent: nothing. */
  runBlockerAction?: ReactNode;
  /** Every criterion that is on has a current carving: Build envelope, pinned in Criteria, waits until then. */
  everyCriterionCarved: boolean;
  /** The project's choice: the carving reruns as its settings change (Settings > Carving, project.json). */
  carvingUpdatesItself: boolean;
  /** A run of this project is starting or in progress: the service refuses to save its settings. */
  projectRunActive: boolean;
  origin: Point3;
  openStep: (step: StepName) => void;
  goToSetting: GoToSetting;
}

/** A value of the threshold queue: the threshold settings and the mode they were given in (the queue keys it by criterion). */
interface ThresholdValue {
  values: Record<string, unknown>;
  mode: string;
}

export interface ResultSteps {
  content: Record<"envelope_and_massing" | "export", ReactNode>;
  /** The Develop workspace's panel (DevelopView), given the drawn sites (null for a mesh maximum volume) and whether there is a terrain. */
  develop: (options: { sites: SiteOfDevelop[] | null; terrain: boolean }) => ReactNode;
  /** The criterion's carving rule, or, before its first analysis, why there is none yet. */
  carvingRule: ReactNode;
  /** How the selected criterion's view regions were cut in the last run (the cells, and the level each region used); null without one. */
  viewCells: ViewCellsSummary | null;
  /** The bar pinned under a step: in Criteria, Run analysis and Build envelope with the progress of their runs. */
  pinnedAction: Partial<Record<StepName, ReactNode>>;
  viewer: Pick<ViewerPaneProps, "results" | "dimmedLayers" | "missingLayers" | "missingLayerNotes" | "runProgress" | "overlayContent" | "testSurfacesCut">;
  /** On the view's Out of date stamp in Carve: the run the pinned bar offers (Update carving or Run analysis), never a study; null
   *  when none is needed or one is running. */
  stampAction: ReactNode;
  results: RunResults;
  /** Fetches again the run summary and the view squares when they are shown: they name a Views run's regions by the features' current
   *  names, so a feature renamed, recoloured or deleted shows there at once. */
  reloadFeatureNames: () => void;
  /** The criteria whose thresholding the last run did and whose new numbers are not in yet: their cards say Running. */
  criteriaAwaitingNumbers: ReadonlySet<string>;
  /** The warnings of the project's last run, by the step that started it. */
  warningsOfStep: Partial<Record<StepName, number>>;
  /** The progress and outcome shown under a button. */
  feedback: (origin: RunOrigin) => ReactNode;
  /** How the last run a step started ended, for a step that cannot be used now (a cancelled first analysis). */
  feedbackWhenNotUsable: Partial<Record<StepName, ReactNode>>;
  /** Starts a run of the project from a button; when the service has nothing to run, the results it holds are fetched. */
  startRun: (produce: string[], origin: RunOrigin) => Promise<RunOutcome>;
}

export function useResultSteps(context: ResultStepsContext): ResultSteps {
  const { token, project, onServiceProblem } = useProjectSession();
  const { form, dispatch, flushSave, changeAndSave, stages, runs, runBlocker, projectRunActive } = context;
  const meshFormat = String(shownValue(form, "final_mesh_format") ?? "ply");
  const [results, reloadResults, reloadSummary, summaryAnswers, fetchResults] = useRunResults({
    origin: context.origin, criterionId: context.criterionId, criterionStagesWithResults: context.criterionStagesWithResults,
    carvedByCriterionIds: context.carvedByCriterionIds, activeCriterionIds: context.activeCriterionIds,
    stagesWithResults: (Object.keys(stages) as PipelineStage[]).filter((stage) => stages[stage] !== "missing"),
  });
  const autoUpdate = context.carvingUpdatesItself;
  const [runReportOpen, setRunReportOpen] = useState(false);
  // The height moved in the carving step's fold and not handed on yet: the 3D view's cut of the test surfaces follows it.
  const [heldCountedFromHeight, setHeldCountedFromHeight] = useState<number | null>(null);
  const [downloadProblem, setDownloadProblem] = useState<string | null>(null);
  const [fetchesUnderWay, setFetchesUnderWay] = useState<Partial<Record<PipelineStage, number>>>({});
  const record: RunRecord | null = pipelineRecordOf(runs, project);
  const running = record !== null && record.state.final === null && record.refusal === null;

  useResultsFollowingRun(record, reloadResults, (endedRun) => {
    const { state } = endedRun;
    const superseded = endedRun.isSuperseded?.() ?? false;     // its results were not fetched, so its stages are not shown as current
    context.refreshStageStatus(state.final === "finished" && !superseded ? runStages(state) : []);
    // A setting the run found invalid is marked in the form, as a refused save would mark it; a start refused for a criterion's
    // settings marks them in that criterion's panel, which it selects.
    if (state.failure !== null && state.failure.field_errors.length > 0) {
      const { criterion, field_errors: fieldErrors } = state.failure;
      if (criterion != null && context.showRefusalOfCriterion !== undefined) context.showRefusalOfCriterion(criterion, fieldErrors);
      else dispatch({ type: "save_rejected", reply: { field_errors: fieldErrors, grid_plan: form.gridPlan } });
    }
  }, () => void reloadSummary());

  // A criterion whose thresholding the run has done shows its numbers once a run summary asked for since is answered: until then its
  // card goes on saying Running (the summary held before has its numbers from before the run). A failed answer ends the wait too.
  const [summaryWhenCarved, setSummaryWhenCarved] = useState<{ serial: number | null; byCriterion: ReadonlyMap<string, number> }>(
    { serial: null, byCriterion: new Map() });
  if (record !== null) {
    const newRun = summaryWhenCarved.serial !== record.serial;
    const carvedNow = Object.entries(criterionProgressOf(record.state))
      .filter(([id, progress]) => progress.thresholding === "done" && (newRun || !summaryWhenCarved.byCriterion.has(id)))
      .map(([id]): [string, number] => [id, summaryAnswers]);
    if (newRun || carvedNow.length > 0) {
      setSummaryWhenCarved({ serial: record.serial, byCriterion: new Map([...(newRun ? [] : summaryWhenCarved.byCriterion), ...carvedNow]) });
    }
  }
  const criteriaAwaitingNumbers = new Set([...summaryWhenCarved.byCriterion].filter(([, answers]) => answers === summaryAnswers).map(([id]) => id));

  // The results the service holds, fetched again with the stage status, when the page may show older ones. After the last
  // threshold value ended without a run (its save was not stored, its run did not start, or the service had nothing to run),
  // the run before it is no longer superseded, but its results were not fetched; and "up to date" may come to a page that did
  // not follow the run that made the results. The stages stay dimmed until those fetches have ended, so results from before
  // are never shown as current.
  const showResultsTheServiceHolds = (stagesToFetch: readonly PipelineStage[]) => {
    const countFetches = (change: number) => setFetchesUnderWay((current) => ({
      ...current, ...Object.fromEntries(stagesToFetch.map((stage) => [stage, (current[stage] ?? 0) + change])),
    }));
    countFetches(1);
    void reloadResults(stagesToFetch).then(() => countFetches(-1));
    context.refreshStageStatus();
  };
  const stagesBeingFetched = PIPELINE_STAGES.filter((stage) => (fetchesUnderWay[stage] ?? 0) > 0);

  // On "up to date" the steps would otherwise go on saying, from an old stage status, that a stage has not run.
  const startRun = async (produce: string[], origin: RunOrigin): Promise<RunOutcome> => {
    const outcome = await runs.start(project, produce, origin, { chainOrder: context.chainOrder });
    if (outcome === "up_to_date") showResultsTheServiceHolds(stagesToFetchWhenUpToDate(produce, stages));
    return outcome;
  };
  const startAfterSaving = (produce: string[], origin: RunOrigin) => runAnalysisAfterSaving(flushSave, () => void startRun(produce, origin));

  // The selected criterion's carving is locked while its own analysis is out of date for the settings shown (ProjectWorkspace
  // counts every stage out of date while the form's mode or analysis settings are not the stored ones). A carving run then would
  // run the analysis first. While another criterion's analysis is not current, a carving change is saved and runs nothing
  // (analysisWaitsFor). The builds read the whole chain: they wait while any criterion's analysis is out of date.
  const ownStages: Record<PipelineStage, StageState> = context.criterionStages === undefined ? stages : { ...stages, ...context.criterionStages };
  const analysisOutOfDate = ownStages.preprocessing !== "current";
  const chainAnalysisOutOfDate = stages.preprocessing !== "current";
  // What the threshold queue, made once, reads when a value's turn comes, and a format change once its save ends: the context and
  // locks of the latest render.
  const latest = useLatest({ context, analysisOutOfDate, chainAnalysisOutOfDate, showResultsTheServiceHolds });
  /** Every criterion that is on has a current analysis (the selected one's, and the others' by analysisWaitsFor). */
  const carvingRunsNow = () => !latest.current.analysisOutOfDate && (latest.current.context.analysisWaitsFor ?? null) === null;
  /** Whether the save just stored changed what the analysis reads, or the form still shows other analysis settings. */
  const analysisChangedBy = (revisionBefore: number) => {
    const shownForm = latest.current.context.currentForm();
    return shownForm.storedAnalysisRevision !== revisionBefore || analysisDiffersFromStored(shownForm);
  };


  // Threshold changes with auto-update on go through the queue: one carving run at a time, the last value of each criterion next.
  // A run whose value the user left while it ran is marked so (RunRecord.isSuperseded): its results are not fetched and the
  // carving stays dimmed until the next value's run, or, when none follows, until the results the service holds have been fetched.
  // Each value is saved to the criterion it was given for, with the mode it was given in: through the form while that criterion is
  // shown, else straight to it (saveToCriterion); a value of a mode the criterion no longer has, or of a criterion gone, is dropped.
  // Made at the first threshold change, not during a render, as its runs read the latest render's context (*latest*).
  const thresholdQueue = useRef<ThresholdUpdateQueue<ThresholdValue> | null>(null);
  // A change is on its way to a carving run (saved, then the run asked for): the view says Updating from the change on, not Out of
  // date for the moment before the run starts, and nothing offers Update carving meanwhile.
  const [carvingUpdatePending, setCarvingUpdatePending] = useState(false);
  const queueEnded = () => setCarvingUpdatePending(false);
  const newThresholdQueue = () => createThresholdUpdateQueue<ThresholdValue>(async ({ values, mode }, isSuperseded, criterionId) => {
    const now = latest.current.context;
    if (thresholdControlOf(mode) === null) return false;
    if (criterionId === (now.criterionId ?? "")) {
      if (now.form.mode !== mode || latest.current.analysisOutOfDate) return false;
      const revisionBefore = now.currentForm().storedAnalysisRevision;
      const outcome = await now.changeAndSave(values);
      if (outcome !== "saved" && outcome !== "none") return false;
      // The save stored a mode or an analysis setting a refused save had left in the form: the carving waits for Run analysis.
      if (analysisChangedBy(revisionBefore)) return false;
    } else if (now.saveToCriterion === undefined || !(await now.saveToCriterion(criterionId, mode, values))) {
      return false;
    }
    if (!carvingRunsNow()) return false;
    // The service thresholds again from the first criterion whose carving is not current, this one, and the criteria after it.
    const runOutcome = await now.runs.start(project, CARVING_STAGES, "carving_update", { isSuperseded, chainOrder: latest.current.context.chainOrder });
    return runOutcome !== "up_to_date" && runOutcome !== "not_started";
  }, () => latest.current.showResultsTheServiceHolds(CARVING_STAGES), queueEnded);
  const submitThreshold = (values: Record<string, unknown>) => {
    thresholdQueue.current ??= newThresholdQueue();
    setCarvingUpdatePending(true);
    thresholdQueue.current.submit({ values, mode: form.mode }, context.criterionId ?? "");
  };

  const feedback = (origin: RunOrigin, foldWarnings = false, finishedNote: string | null = null) => (
    <RunProgress runs={runs} project={project} origin={origin} mode={form.mode} onGoToSetting={context.goToSetting} criterionNames={context.criterionNames}
                 shownCriterionId={context.criterionId} criterionKeys={context.criterionKeys} foldWarnings={foldWarnings} finishedNote={finishedNote} />
  );

  const carvingUpdateRunning = runs.activeRun?.project === project && runs.activeRun.origin === "carving_update";
  const otherRunActive = runs.activeRun !== null && !(autoUpdate && carvingUpdateRunning);
  const settingsDisabledReason = projectRunActive ? messages.runInProgress : null;
  const thresholdView = thresholdControlOf(form.mode);
  const changeSettings = (values: Record<string, unknown>) => dispatch({ type: "values_changed", values });

  // A build reads the carving of every criterion, so it waits while the analysis of any is out of date: it would run that analysis
  // first, which only Run analysis starts (M10). The first reason that blocks a run comes first, as for Run analysis.
  const buildWait = chainAnalysisOutOfDate ? context.buildWaitReason ?? messages.buildWaitsForAnalysis : null;
  const buildBlocker = runBlocker ?? buildWait;
  const buildButton = (label: string, produce: PipelineStage[], origin: RunOrigin) => (
    <RunAnalysisButton blocker={buildBlocker} label={label} feedback={feedback(origin)} onRunAnalysis={() => void startAfterSaving(produce, origin)} />
  );
  // The build pinned in Criteria builds the envelope; its run is shown in the Envelope step, which it opens. It waits with
  // the reason above, and, as the Criteria step does not offer it before, while no analysis has run or a carving is not current.
  const neverAnalysed = stages.preprocessing === "missing";
  const pinnedBuildBlocker = runBlocker ?? (chainAnalysisOutOfDate ? context.buildWaitReason ?? (neverAnalysed ? messages.buildWaitsForFirstAnalysis : messages.buildWaitsForAnalysis)
    : context.everyCriterionCarved ? null : messages.buildWaitsForCarving);

  // One of the five options of vertical vs spread picked in Develop: saved, then the massing built with it. The engine reuses the
  // other four from the build before, so only the step picked is built.
  const pickStep = async (allocation: number) => {
    const outcome = await changeAndSave({ allocation });
    if (outcome === "saved" || outcome === "none") void startRun(MASSING_STAGES, "build_massing");
  };
  const download = (file: ExportDownload) => {
    setDownloadProblem(null);
    downloadWithToken(token, file.address, file.fileName).catch((error) => {
      if (!reportServiceProblem(error, onServiceProblem)) setDownloadProblem(failureTextOf(error));
    });
  };
  // A format change rebuilds the parts that exist (the envelope, the massing or both), so every file is in the new format at once.
  // They read the carving: while Carving is locked the format is stored and the parts keep their out-of-date marks, as the build
  // buttons wait (M10).
  const formatRunReason = buildWait;
  const changeMeshFormat = async (format: string) => {
    const outcome = await changeAndSave({ final_mesh_format: format });
    const partsBuilt = FORMAT_STAGES.filter((stage) => stages[stage] !== "missing");
    if ((outcome === "saved" || outcome === "none") && partsBuilt.length > 0 && !latest.current.chainAnalysisOutOfDate) void startRun(partsBuilt, "export_format");
  };

  // A part's results show once its stage is recorded, or done in the run under way (as isStageDimmed counts it): a run that wrote
  // the envelope and then failed recorded neither part, and the step does not call a missing stage's results built.
  const builtBy = (stage: PipelineStage) => stages[stage] !== "missing" || (running && stageRunState(record.state, stage) === "done");
  const envelopeBuilt = builtBy("exporting"), massingBuilt = builtBy("massing");
  // The stages the run under way has still to finish: each removes its old files when it begins, so Export does not offer them.
  const stagesStillToFinish = running ? runStages(record.state).filter((stage) => stageRunState(record.state, stage) !== "done") : [];
  const criterionCarving = carvingOfCriterion(results.summary, context.criterionId);
  const viewCells = viewCellsOfCriterion(results.summary, context.criterionId);
  // A carving change of the selected criterion waits for another criterion's analysis: said over the carving when it updates on
  // its own, at Update carving otherwise.
  const waitsFor = context.analysisWaitsFor ?? null;
  const carvingWaitReason = analysisOutOfDate || waitsFor === null ? null
    : waitsFor.protectsNothing ? messages.addTestSurfacesFirst(waitsFor.name) : messages.carvingWaitsForAnalysisOf(waitsFor.name);
  const carvingUpdatesOnItsOwn = autoUpdate && thresholdView !== null;
  // Before the selected criterion's first analysis there is no carving to show: the reason and the carving settings a refused
  // save marked, so they can be fixed. A criterion that is off has no carving in the chain. How a carving update ended is said in
  // the pinned bar, which is in view with the section closed.
  const carvingRule = context.criterionBypassed === true ? <p className="step-reason">{messages.criterionOffNote}</p>
    : ownStages.thresholding === "missing" ? (
    <>
      <p className="step-not-usable">{messages.carvingNeedsAnalysis}</p>
      <SettingsToFix step="carving" form={form} onChange={changeSettings} disabledReason={settingsDisabledReason} />
    </>
  ) : (
    <>
      {carvingWaitReason !== null && carvingUpdatesOnItsOwn && <p className="step-reason">{carvingWaitReason}</p>}
      <CarvingStep form={form} isWeightedMode={context.isWeightedMode} summary={criterionCarving} viewCells={viewCells} viewFeatures={context.viewFeatures} scorePoints={results.scorePoints}
                   analysisOutOfDate={analysisOutOfDate}
                   carvingDimmed={isStageDimmed("thresholding", record, ownStages, stagesBeingFetched, context.criterionId)}
                   autoUpdate={autoUpdate}
                   thresholdDisabledReason={otherRunActive ? activeRunReason(runs.activeRun) : null} settingsDisabledReason={settingsDisabledReason}
                   onChange={changeSettings}
                   onThresholdCommit={submitThreshold}
                   onCarvingSettingCommit={() => { if (thresholdView !== null) submitThreshold({}); }}
                   showsDisabledReason={false} onHeldHeightChange={setHeldCountedFromHeight} />
    </>
  );
  // Criteria's pinned bar: the run the project needs and the build, with the progress and outcome of Run analysis and of a carving
  // update (whose controls are in the Carving rule section, which may be closed), each failure with its links to the settings to
  // fix. The warnings of a run fold behind one line, so the bar stays short. While a carving update runs the bar offers no run: it
  // is bringing up to date the stages that would ask for one. Its Update carving starts the same run for any criterion shown, on or
  // off, as it reads the chain's stages. The line of a finished update stays while the chain is current.
  const neededRun = runActionOf(stages);
  const runAction = carvingUpdateRunning || carvingUpdatePending ? null : neededRun;
  const carvingUpdatedNote = neededRun === null && record !== null && !(record.isSuperseded?.() ?? false)
    ? carvingUpdatedText(criteriaCarvedBy(record.state), context.criterionNames) : null;
  const runTheNeededStages = () => void (runAction === "carving" ? startAfterSaving(CARVING_STAGES, "carving_update") : startAfterSaving(ANALYSIS_STAGES, "carving_run_analysis"));
  const stampAction = runAction === null || running ? null : (
    <button type="button" className="secondary-button viewer-stamp-action" disabled={runBlocker !== null} title={runBlocker ?? undefined}
            onClick={runTheNeededStages}>
      {runAction === "carving" ? messages.updateCarving : messages.runAnalysis}
    </button>
  );
  const criteriaRunBar = (
    <CriteriaRunBar runAction={runAction} runBlocker={runBlocker} buildBlocker={pinnedBuildBlocker}
                    onRun={runTheNeededStages}
                    onBuild={() => {
                      context.openStep("envelope_and_massing");
                      void startAfterSaving(BUILD_STAGES, "build");
                    }}
                    feedback={<>{feedback("carving_run_analysis", true)}{feedback("carving_update", true, carvingUpdatedNote)}</>}
                    runBlockerAction={runBlocker === null ? undefined : context.runBlockerAction} />
  );
  const content = {
    envelope_and_massing: (
      <EnvelopeAndMassingStep form={form} onChange={changeSettings} disabledReason={settingsDisabledReason}
                              envelope={envelopeBuilt ? results.summary?.envelope ?? null : null} envelopeOutOfDate={stages.exporting === "out_of_date"}
                              envelopeButton={buildButton(messages.buildEnvelope, ENVELOPE_STAGES, "build_envelope")} buildFeedback={feedback("build")}
                              hasRunReport={stages.exporting !== "missing" || stages.massing !== "missing"} onOpenRunReport={() => setRunReportOpen(true)} />
    ),
    export: (
      <ExportStep form={form} disabledReason={activeRunReason(runs.activeRun)} formatRunReason={formatRunReason}
                  onFormatChange={(format) => void changeMeshFormat(format)}
                  downloads={exportDownloads({ project, meshFormat, envelopeFile: results.summary?.envelope?.mesh_file ?? null, envelope: stages.exporting,
                                               massingFile: null, massing: "missing",      // the massing's downloads are in Develop
                                               stagesBeingRebuilt: stagesStillToFinish })}
                  onDownload={download} formatFeedback={feedback("export_format")} downloadProblem={downloadProblem} />
    ),
  };

  // Develop: the massing's settings, its build, its figures and storeys, and its downloads.
  const massingDownloads = exportDownloads({ project, meshFormat, envelopeFile: null, envelope: "missing",
                                             massingFile: results.summary?.massing?.export_mesh_file ?? null, massing: stages.massing,
                                             stagesBeingRebuilt: stagesStillToFinish })
    .filter((file) => file.fileName.startsWith(`${project} massing`));
  const develop = ({ sites, terrain }: { sites: SiteOfDevelop[] | null; terrain: boolean }) => (
    <DevelopView form={form} onChange={changeSettings} disabledReason={settingsDisabledReason}
                 buildButton={buildButton(messages.buildMassing, MASSING_STAGES, "build_massing")}
                 platesFile={massingBuilt ? results.platesFile : null} outOfDate={stages.massing === "out_of_date"}
                 downloads={massingDownloads} onDownload={download} sites={sites} terrain={terrain}
                 onPickStep={(allocation) => void pickStep(allocation)} pickBlocker={buildBlocker} />
  );

  // The 3D view follows the step: a part written by a run that then failed is not drawn, as its stage is not recorded.
  const viewerResults: RunResults = { ...results, envelope: envelopeBuilt ? results.envelope : null, massing: massingBuilt ? results.massing : null,
                                      massingOutside: massingBuilt ? results.massingOutside : null, massingRoom: massingBuilt ? results.massingRoom : null,
                                      massingReceived: massingBuilt ? results.massingReceived : null };
  const unreadableNotes = unreadableLayerNotes(viewerResults);
  const warningsOfStep: Partial<Record<StepName, number>> = {};
  if (record !== null && record.origin !== "simulate" && record.state.final !== null && record.state.issues.length > 0) {
    warningsOfStep[STEP_OF_ORIGIN[record.origin]] = record.state.issues.length;
  }

  return {
    content,
    develop,
    carvingRule,
    viewCells,
    pinnedAction: { criteria: criteriaRunBar },
    stampAction,
    viewer: {
      results: { scorePoints: viewerResults.scorePoints, carving: criterionCarving, skyDome: viewerResults.skyDome, skippedSurfaces: viewerResults.skippedSurfaces,
                 envelope: viewerResults.envelope, massing: viewerResults.massing, massingOutside: viewerResults.massingOutside,
                 massingRoom: viewerResults.massingRoom, massingReceived: viewerResults.massingReceived,
                 carvedByCriterion: viewerResults.carvedByCriterion },
      // The by-criterion layer follows every criterion that is on, not only the selected one: it is dimmed too when any of them is not current.
      dimmedLayers: [...new Set([...dimmedLayersOf(record, ownStages, stagesBeingFetched, context.criterionId),
                                 ...(context.carvedByCriterionOutOfDate === true ? ["carved_by_criterion" as const] : [])])],
      missingLayers: [...new Set([...missingLayersOf(record, viewerResults, context.isWeightedMode),
                                  ...(Object.keys(unreadableNotes) as LayerName[]),
                                  ...(context.carvedByCriterionWanted === true && viewerResults.carvedByCriterion === null ? ["carved_by_criterion" as const] : [])])],
      missingLayerNotes: unreadableNotes,
      testSurfacesCut: testSurfacesCutOf(form, context.criterionId, heldCountedFromHeight, viewCells, context.origin),
      runProgress: running ? runProgressShare(record.state) : carvingUpdatePending ? 0 : null,
      overlayContent: runReportOpen
        ? <RunReportPanel onClose={() => setRunReportOpen(false)} />
        : null,
    },
    results,
    reloadFeatureNames: () => void fetchResults((["summary", "viewSquares"] as const).filter((name) => results[name] !== null)),
    criteriaAwaitingNumbers,
    warningsOfStep,
    feedback,
    feedbackWhenNotUsable: {
      envelope_and_massing: <>{feedback("build")}{feedback("build_envelope")}</>,
    },
    startRun,
  };
}
