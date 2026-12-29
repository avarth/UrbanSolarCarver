// The parts that show and start runs: the criterion's carving rule, the Envelope and massing and Export steps,
// their buttons (Run analysis and Build envelope pinned under the steps in Criteria, with the progress of a carving
// update; Build envelope and Build massing in the two parts of their step), the progress under the button that started a run, and what
// the 3D view draws of the results (dimmed while out of date or replaced, listed as missing after a run that stopped before their
// stage). ProjectWorkspace gives them the project's form, stage status and run loop; the results are fetched here and again as
// each stage of a run is done.
// Parts of it have files of their own: the stages each button runs (result_stages.ts), the layers dimmed, missing or unreadable
// (result_layers.ts), the selected criterion's part of a run summary (results_of_criterion.ts), the queue of threshold changes
// (use_threshold_updates.ts), whether the performance curve holds for a preview (use_curve_validity.ts), the fetches of the results the service holds (use_result_fetches.ts) and the cards that wait for
// their numbers after a run (use_criteria_awaiting_numbers.ts).
import { useState, type ReactNode } from "react";
import { downloadWithToken, failureTextOf, getHealth, getProject, getRunSummary, getScorePoints, getSkyPatches, getStudies, getStudyValues, reportServiceProblem, type ReportView } from "../api_client/client";
import { useProjectSession } from "../api_client/project_session";
import { useLatest } from "../hooks/use_latest";
import { messages } from "../messages";
import { shownValue, type FormState, type SaveOutcome } from "../settings_form/form_state";
import type { StepFormAction } from "../settings_form/two_forms";
import type { Point3 } from "../viewer/local_origin";
import type { LayerName } from "../viewer/scene";
import type { ViewerPaneProps } from "../viewer_overlays/viewer_pane_types";
import { CarvingStep, testPointHeightsOf, thresholdControlOf } from "../criteria/CarvingStep";
import { CriteriaRunBar } from "../criteria/CriteriaRunBar";
import { carvingUpdatedText, runActionOf } from "../criteria/criteria_state";
import type { CriteriaOfResults } from "../criteria/use_workspace_criteria";
import { EnvelopeAndMassingStep } from "../steps/EnvelopeAndMassingStep";
import { DevelopView } from "../develop/DevelopView";
import type { SiteOfDevelop } from "../develop/SiteRules";
import { colouredStoreyCount } from "../steps/EnvelopeAndMassingStep";

/** A drawn site as the project report names it: Develop's name and area, and its max height. */
export type SiteOfReport = SiteOfDevelop & { height: number };
/** What the Outputs workspace hands the project report: the drawn sites (null for a mesh maximum volume), whether there is a terrain, and
 *  the inputs its pictures draw. */
export interface OutputsOptions {
  sites: SiteOfReport[] | null;
  terrain: boolean;
  geometry: Pick<ReportGeometry, "hemisphere" | "maxVolume" | "baseVolume" | "testSurfaces" | "testSurfaceSets" | "distantFeatures" | "context" | "terrain">;
  /** A file these draw is still being read. */
  modelReading: boolean;
  /** The view the user chose for the report's pictures (null: the standard one), what changes it, and what gives the view on screen for a
   *  picture of the given shape (null while there is no 3D view). */
  reportView: ReportView | null;
  onReportViewChange: (view: ReportView | null) => void;
  viewOnScreen: (() => CameraView) | null;
}

/** The project report as last written, kept while the project is open. */
interface WrittenReport {
  html: string | null;
  at: Date | null;
  writing: boolean;
  failed: boolean;
}
import { exportDownloads, ExportStep, type ExportDownload } from "../steps/ExportStep";
import { RunProgress, type GoToSetting } from "../common/RunProgress";
import { RunReportPanel } from "../steps/RunReportPanel";
import { criterionWording, settingsInWords } from "../outputs/criterion_wording";
import { developReportOfSettings } from "../develop/develop_figures";
import { gatherReportInput } from "../outputs/gather_report";
import { projectReport } from "../outputs/project_report";
import { ProjectReportPanel } from "../outputs/ProjectReportPanel";
import { ReportCard } from "../outputs/ReportCard";
import { modelViewOf, reportViewWords, sceneViewOf } from "../outputs/report_view";
import type { CameraView } from "../viewer/scene";
import { openReportPainter, type ReportGeometry } from "../outputs/report_pictures";
import { decodeScorePoints } from "../viewer/score_points_decoder";
import { decodeStudyValues } from "../viewer/study_values_decoder";
import { runAnalysisAfterSaving, RunAnalysisButton, SettingsToFix } from "../settings_form/SettingsStep";
import {
  activeRunReason, criteriaCarvedBy, pipelineRecordOf, runProgressShare, runStages, stageRunState, type RunLoop, type RunOrigin, type RunOutcome,
  type RunRecord,
} from "../common/run_state";
import { useResultsFollowingRun, useRunResults, type RunResults } from "../steps/run_results";
import type { PipelineStage, StageState, StepName } from "../stages";
import { dimmedLayersOf, isStageDimmed, missingLayersOf, unreadableLayerNotes } from "./result_layers";
import { ANALYSIS_STAGES, BUILD_STAGES, CARVING_STAGES, ENVELOPE_STAGES, FORMAT_STAGES, MASSING_STAGES } from "./result_stages";
import { carvingOfCriterion, isLastInChain, testSurfacesCutOf, viewCellsOfCriterion, viewTargetsOfCriterion, volumeFiguresOfCriterion } from "./results_of_criterion";
import { useCriteriaAwaitingNumbers } from "./use_criteria_awaiting_numbers";
import { useCurveValidity } from "./use_curve_validity";
import { stagesToFetchWhenUpToDate, useResultFetches } from "./use_result_fetches";
import { useThresholdUpdates } from "./use_threshold_updates";

/** Where the warnings of a run are counted: a step of Envelope or Outputs (a format change). */
export type WarningsPlace = StepName | "outputs" | "develop";

/** The place that counts the warnings of a run started by each button (a simulation's are Simulate's). */
const PLACE_OF_ORIGIN: Record<Exclude<RunOrigin, "simulate">, WarningsPlace> = {
  carving_run_analysis: "criteria",
  carving_update: "criteria",
  build: "envelope_and_massing",
  build_envelope: "envelope_and_massing",
  build_massing: "develop",          // shown under Build massing in Develop; no step of Envelope shows or counts them
  export_format: "outputs",
};

export interface ResultStepsContext extends CriteriaOfResults {
  /** The selected criterion, whose carving, score points and sky dome are shown; absent: the service's default. */
  criterionId?: string;
  /** The settings that belong to a criterion (GET criterion-keys): a run failing on another, a shared one, names no criterion. */
  criterionKeys?: ReadonlySet<string>;
  /** The score unit of a mode ("kWh"), for a cutoff in a report; "" when it has none. */
  scoreUnitOf?: (mode: string) => string;
  /** The name Simulate gives a check metric, for the help of a criterion's performance; null while the names are not read yet. */
  metricNameOf?: (metric: string) => string | null;
  /** The project's view features: the colours the regions of a view result are drawn in (the run names them as the features were named then). */
  viewFeatures?: readonly { id: number; name: string; colour: string }[];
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
  /** The project's base heights as text, below which nothing is carved: a change of them alone leaves the analysis current. Null: not read yet; absent: none. */
  baseHeights?: string | null;
  /** Goes to the Outputs workspace (Files in Outputs, in Envelope and Develop). */
  onGoToOutputs: () => void;
  /** A run of this project is starting or in progress: the service refuses to save its settings. */
  projectRunActive: boolean;
  origin: Point3;
  openStep: (step: StepName) => void;
  goToSetting: GoToSetting;
}

/** The settings the report's Input data part lists besides the voxel size and north: the rules, and how a massing's floors are set. */
const DEVELOP_RULES = ["floor_area_ratio", "site_coverage", "height_limit", "plot_area"], FLOOR_SETTINGS = ["ground_floor_height", "floor_height", "min_plate_dimension"];

const NO_EARLIER_CRITERIA = { ids: [], everyCarvingCurrent: true };

/** The results as the 3D pane draws them. The run report lies over the view. */
export type ResultsInView = Required<Pick<ViewerPaneProps,
  "results" | "dimmedLayers" | "missingLayers" | "missingLayerNotes" | "runProgress" | "overlayContent" | "testSurfacesCut">>;

export interface ResultSteps {
  content: Record<"envelope_and_massing", ReactNode>;
  /** The Outputs workspace's panel: the mesh format, every file to take away, the envelope's and the massing's, and the project report. */
  outputs: (options: OutputsOptions) => ReactNode;
  /** The project report, over the view of Outputs; null while it is not open. */
  outputsOverlay: ReactNode;
  /** The Develop workspace's panel (DevelopView), given the drawn sites (null for a mesh maximum volume) and whether there is a terrain. */
  develop: (options: { sites: SiteOfDevelop[] | null; terrain: boolean }) => ReactNode;
  /** The criterion's carving rule, or, before its first analysis, why there is none yet. */
  carvingRule: ReactNode;
  /** The bar pinned under a step: in Criteria, Run analysis and Build envelope with the progress of their runs. */
  pinnedAction: Partial<Record<StepName, ReactNode>>;
  viewer: ResultsInView;
  /** On the view's Out of date stamp in Envelope: the run the pinned bar offers (Update carving or Run analysis), never a study; null
   *  when none is needed or one is running. */
  stampAction: ReactNode;
  results: RunResults;
  /** A result is being fetched now. */
  resultsReading: boolean;
  /** Fetches again the run summary and the view squares when they are shown: they name a Views run's regions by the features' current
   *  names, so a feature renamed, recoloured or deleted shows there at once. */
  reloadFeatureNames: () => void;
  /** The criteria whose thresholding the last run did and whose new numbers are not in yet: their cards say Running. */
  criteriaAwaitingNumbers: ReadonlySet<string>;
  /** The warnings of the project's last run, by the place that started it (an Envelope step, or Outputs for a format change). */
  warningsOf: Partial<Record<WarningsPlace, number>>;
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
  const [results, reloadResults, reloadSummary, summaryAnswers, fetchResults, resultsReading] = useRunResults({
    origin: context.origin, criterionId: context.criterionId, criterionStagesWithResults: context.criterionStagesWithResults,
    carvedByCriterionIds: context.carvedByCriterionIds, activeCriterionIds: context.activeCriterionIds,
    stagesWithResults: (Object.keys(stages) as PipelineStage[]).filter((stage) => stages[stage] !== "missing"),
  });
  const autoUpdate = context.carvingUpdatesItself;
  // The report open over the view: the run report (from Envelope's link or Outputs) or the project report (from Outputs, with the
  // sites, the terrain and the inputs it draws).
  // Each shows in the view it was opened from: the run report opened in Outputs is not over Envelope's view after a switch.
  const [reportOpen, setReportOpen] = useState<"run" | "project" | null>(null);
  const [report, setReport] = useState<WrittenReport>({ html: null, at: null, writing: false, failed: false });
  // The height moved in the carving step's fold and not handed on yet: the 3D view's cut of the test surfaces follows it.
  const [heldCountedFromHeight, setHeldCountedFromHeight] = useState<number | null>(null);
  const [downloadProblem, setDownloadProblem] = useState<string | null>(null);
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
  // card goes on saying Running.
  const criteriaAwaitingNumbers = useCriteriaAwaitingNumbers(record, summaryAnswers);

  // The results the service holds, fetched again with the stage status when the page may show older ones; the stages stay dimmed
  // until those fetches have ended.
  const { showResultsTheServiceHolds, stagesBeingFetched } = useResultFetches(reloadResults, context.refreshStageStatus);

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
  // Threshold changes with auto-update on go through the queue: one carving run at a time, the last value of each criterion next.
  const thresholdUpdates = useThresholdUpdates(latest, project);
  const carvingUpdatePending = thresholdUpdates.carvingUpdatePending;
  const submitThreshold = (values: Record<string, unknown>) => thresholdUpdates.submitThreshold(values, form.mode, context.criterionId ?? "");

  const feedback = (origin: RunOrigin, foldWarnings = false, finishedNote: string | null = null) => (
    <RunProgress runs={runs} project={project} origin={origin} mode={form.mode} onGoToSetting={context.goToSetting} criterionNames={context.criterionNames}
                 criterionModes={context.criterionModes} shownCriterionId={context.criterionId} criterionKeys={context.criterionKeys} foldWarnings={foldWarnings} finishedNote={finishedNote} />
  );

  const carvingUpdateRunning = runs.activeRun?.project === project && runs.activeRun.origin === "carving_update";
  const otherRunActive = runs.activeRun !== null && !(autoUpdate && carvingUpdateRunning);
  const settingsDisabledReason = projectRunActive ? messages.runInProgress : null;
  const thresholdView = thresholdControlOf(form.mode);
  const changeSettings = (values: Record<string, unknown>) => dispatch({ type: "values_changed", values });

  // A build reads the carving of every criterion, so it waits while the analysis of any is out of date: it would run that analysis
  // first, which only Run analysis starts. The first reason that blocks a run comes first, as for Run analysis.
  // Before any analysis has run nothing changed: the reason says to run it (Develop's Build massing shows it on a new project).
  const neverAnalysed = stages.preprocessing === "missing";
  const buildWait = chainAnalysisOutOfDate ? context.buildWaitReason ?? (neverAnalysed ? messages.buildWaitsForFirstAnalysis : messages.buildWaitsForAnalysis) : null;
  const buildBlocker = runBlocker ?? buildWait;
  // A build whose result is current is secondary: nothing waits on it, and a primary button would read as a step still to do.
  const buildButton = (label: string, produce: PipelineStage[], origin: RunOrigin, current = false) => (
    <RunAnalysisButton blocker={buildBlocker} label={label} feedback={feedback(origin)} secondary={current}
                       onRunAnalysis={() => void startAfterSaving(produce, origin)} />
  );
  // The build pinned in Criteria builds the envelope; its run is shown in the Envelope step, which it opens. It waits with
  // the reason above, and, as the Criteria step does not offer it before, while a carving is not current.
  const pinnedBuildBlocker = runBlocker ?? buildWait ?? (context.everyCriterionCarved ? null : messages.buildWaitsForCarving);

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
  // buttons wait.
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
  const viewTargets = viewTargetsOfCriterion(results.summary, context.criterionId);
  const carvingDimmed = isStageDimmed("thresholding", record, ownStages, stagesBeingFetched, context.criterionId);
  const curveHolds = useCurveValidity({
    criterionId: context.criterionId, form, summary: results.summary, carving: criterionCarving, record, stages: ownStages, carvingDimmed,
    earlierCriteria: context.earlierCriteria ?? NO_EARLIER_CRITERIA, baseHeights: context.baseHeights === undefined ? "" : context.baseHeights,
  });
  const volumeFromSummary = volumeFiguresOfCriterion(results.summary, context.criterionId);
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
      <CarvingStep form={form} isWeightedMode={context.isWeightedMode} summary={criterionCarving} volume={volumeFromSummary}
                   viewCells={viewCells} viewTargets={viewTargets} viewFeatures={context.viewFeatures} scorePoints={results.scorePoints}
                   lastInChain={isLastInChain(results.summary, context.criterionId)} metricNameOf={context.metricNameOf}
                   analysisOutOfDate={analysisOutOfDate}
                   carvingDimmed={carvingDimmed} curveHolds={curveHolds}
                   autoUpdate={autoUpdate}
                   thresholdDisabledReason={otherRunActive ? activeRunReason(runs.activeRun) : null} settingsDisabledReason={settingsDisabledReason}
                   onChange={changeSettings}
                   onThresholdCommit={submitThreshold}
                   onCarvingSettingCommit={() => { if (thresholdView !== null) submitThreshold({}); }}
                   showsDisabledReason={false} onHeldHeightChange={setHeldCountedFromHeight} criterionId={context.criterionId} />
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
            onClick={() => {
              // The run's progress, Cancel and outcome are in Criteria's pinned bar: it is opened, whatever step was
              context.openStep("criteria");
              runTheNeededStages();
            }}>
      {runAction === "carving" ? messages.updateCarving : messages.runAnalysis}
    </button>
  );
  const criteriaRunBar = (
    <CriteriaRunBar runAction={runAction} runBlocker={runBlocker} buildBlocker={pinnedBuildBlocker} envelopeCurrent={stages.exporting === "current"}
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
                              envelope={envelopeBuilt ? results.summary?.envelope ?? null : null} maxVolumeM3={results.summary?.chain?.max_volume_m3 ?? null}
                              envelopeOutOfDate={stages.exporting === "out_of_date"}
                              envelopeButton={buildButton(messages.buildEnvelope, ENVELOPE_STAGES, "build_envelope", stages.exporting === "current")} buildFeedback={feedback("build")}
                              hasRunReport={stages.exporting !== "missing" || stages.massing !== "missing"} onOpenRunReport={() => setReportOpen("run")}
                              onGoToOutputs={context.onGoToOutputs} />
    ),
  };
  // Outputs: the format, usable before any build (a format chosen is written by the next build), and the files of each part built.
  const nothingBuilt = stages.exporting === "missing" && stages.massing === "missing";
  const reportCard = (options: OutputsOptions) => {
    const { reportView, onReportViewChange, viewOnScreen } = options;
    return (
      <ReportCard view={{ words: reportViewWords(reportView, Number(shownValue(form, "north_deg") ?? 0)), chosen: reportView !== null }}
                  onUseCurrentView={viewOnScreen === null ? null : () => onReportViewChange(modelViewOf(viewOnScreen(), context.origin))}
                  onResetView={() => onReportViewChange(null)} writtenAt={report.at} writing={report.writing}
                  disabledReason={runs.activeRun?.project === project ? messages.runInProgress : options.modelReading || resultsReading ? messages.reportWaitsForModel : null}
                  onGenerate={() => void generateReport(options)} onOpen={() => setReportOpen("project")} />
    );
  };
  const outputs = (options: OutputsOptions) => (
    <ExportStep form={form} disabledReason={activeRunReason(runs.activeRun)}
                // With nothing built a format change rebuilds nothing, so the lock's reason does not apply
                formatRunReason={nothingBuilt ? null : formatRunReason}
                onFormatChange={(format) => void changeMeshFormat(format)} note={nothingBuilt ? messages.exportNeedsBuild : null}
                downloads={exportDownloads({ project, meshFormat, envelopeFile: results.summary?.envelope?.mesh_file ?? null, envelope: stages.exporting,
                                             massingFile: results.summary?.massing?.export_mesh_file ?? null, massing: stages.massing,
                                             stagesBeingRebuilt: stagesStillToFinish })}
                onDownload={download} formatFeedback={feedback("export_format")} downloadProblem={downloadProblem}
                report={reportCard(options)} />
  );
  // The project report, from the project as stored now and the figures the panels show: a criterion's period and carving rule as
  // its card words them (the form with the criterion's own settings), Develop's figures in m², whatever unit is chosen there.
  const writeProjectReport = async ({ sites, terrain, geometry, reportView }: OutputsOptions) => {
    const shown = (name: string) => shownValue(form, name);
    const north = Number(shown("north_deg") ?? 0);
    const voxelSize = shown("voxel_size");
    const { carvedByCriterion } = results;
    const painter = openReportPainter({ ...geometry, origin: context.origin, northDegrees: north, carvedByCriterion, envelope: results.envelope, massing: results.massing,
                                        massingRoom: results.massingRoom, massingReceived: results.massingReceived, massingOutside: results.massingOutside,
                                        view: reportView === null ? null : sceneViewOf(reportView, context.origin) });
    const input = await gatherReportInput({
      project: () => getProject(token, project),
      summary: () => getRunSummary(token, project),
      studies: () => getStudies(token, project),
      studyValues: async (studyId) => decodeStudyValues(await getStudyValues(token, project, studyId)),
      version: async () => (await getHealth(token)).version,
      scorePoints: async (criterionId) => decodeScorePoints(await getScorePoints(token, project, criterionId)),
      sky: (criterionId) => getSkyPatches(token, project, criterionId),
    }, {
      stages, runInProgress: runs.activeRun?.project === project, north, written: new Date(),
      develop: developReportOfSettings(shown, results.platesFile, sites !== null, terrain, "m2"),
      drawnSites: sites === null ? null : sites.map(({ name, height, area }) => ({ name, height, area })),
      massingFloors: massingBuilt && results.platesFile !== null ? colouredStoreyCount(results.platesFile) : null,
      surroundingsBlock: typeof shown("context_blocks_rays") === "boolean" ? shown("context_blocks_rays") as boolean : null,
      voxelSize: typeof voxelSize === "number" ? voxelSize : null,
      keySettings: settingsInWords(form, ["voxel_size", ...(north === 0 ? [] : ["north_deg"]), ...DEVELOP_RULES, ...(stages.massing === "missing" ? [] : FLOOR_SETTINGS)]), scoreUnitOf: context.scoreUnitOf ?? (() => ""), painter,
      word: (entry, pickedNames) => criterionWording(form, entry, context.criterionKeys ?? new Set(), context.scoreUnitOf ?? (() => ""), pickedNames),
      drawnFeatures: geometry.distantFeatures.filter(({ squares }) => squares.length > 0),
      viewFeatureNames: new Map((context.viewFeatures ?? []).map((feature) => [feature.id, feature.name])),
    }).finally(() => painter?.dispose());
    return projectReport(input);
  };
  // Written when the user asks, never by itself; a report that fails leaves the last one as it was
  const generateReport = async (options: OutputsOptions) => {
    setReportOpen("project");
    setReport((last) => ({ ...last, writing: true, failed: false }));
    try {
      const html = await writeProjectReport(options);
      setReport({ html, at: new Date(), writing: false, failed: false });
    } catch (error) {
      reportServiceProblem(error, onServiceProblem);
      setReport((last) => ({ ...last, writing: false, failed: true }));
    }
  };

  // Develop: the massing's settings, its build, its figures and storeys; its files are in Outputs.
  const develop = ({ sites, terrain }: { sites: SiteOfDevelop[] | null; terrain: boolean }) => (
    <DevelopView form={form} onChange={changeSettings} disabledReason={settingsDisabledReason}
                 buildButton={buildButton(messages.buildMassing, MASSING_STAGES, "build_massing")}
                 platesFile={massingBuilt ? results.platesFile : null} outOfDate={stages.massing === "out_of_date"}
                 sites={sites} terrain={terrain}
                 onPickStep={(allocation) => void pickStep(allocation)} pickBlocker={buildBlocker} onGoToOutputs={context.onGoToOutputs} />
  );

  // The 3D view follows the step: a part written by a run that then failed is not drawn, as its stage is not recorded.
  const viewerResults: RunResults = { ...results, envelope: envelopeBuilt ? results.envelope : null, massing: massingBuilt ? results.massing : null,
                                      massingOutside: massingBuilt ? results.massingOutside : null, massingRoom: massingBuilt ? results.massingRoom : null,
                                      massingReceived: massingBuilt ? results.massingReceived : null };
  const unreadableNotes = unreadableLayerNotes(viewerResults);
  const warningsOf: Partial<Record<WarningsPlace, number>> = {};
  if (record !== null && record.origin !== "simulate" && record.state.final !== null && record.state.issues.length > 0) {
    warningsOf[PLACE_OF_ORIGIN[record.origin]] = record.state.issues.length;
  }

  return {
    content,
    outputs,
    outputsOverlay: reportOpen !== "project" ? null
      : <ProjectReportPanel report={report.writing || report.failed ? null : report.html} failed={report.failed} onClose={() => { setReportOpen(null); setReport((last) => ({ ...last, failed: false })); }} />,
    develop,
    carvingRule,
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
      testSurfacesCut: testSurfacesCutOf(form, context.criterionId, heldCountedFromHeight, testPointHeightsOf(viewCells, viewTargets), context.origin),
      runProgress: running ? runProgressShare(record.state) : carvingUpdatePending ? 0 : null,
      overlayContent: reportOpen === "run" ? <RunReportPanel onClose={() => setReportOpen(null)} /> : null,
    },
    results,
    resultsReading,
    reloadFeatureNames: () => void fetchResults((["summary", "viewSquares"] as const).filter((name) => results[name] !== null)),
    criteriaAwaitingNumbers,
    warningsOf,
    feedback,
    feedbackWhenNotUsable: {
      envelope_and_massing: <>{feedback("build")}{feedback("build_envelope")}</>,
    },
    startRun,
  };
}
