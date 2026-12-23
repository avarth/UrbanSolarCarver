// The criteria's part of the open project (ProjectWorkspace): the selection of a card and the requests that change the criteria
// (use_criterion_selection.ts), a run refused for a criterion shown on that criterion (use_refusal_selection.ts), why Run analysis
// cannot start (and where its setting to fix is), what the results need to know about the criteria (useResultSteps), and the cards'
// lines and the chain line, which read the results (cardsOf).
import {
  reportServiceProblem, updateCriterion, type CriterionEntry, type HealthReply, type ModeInfo, type RunSummary,
} from "../api_client/client";
import { useProjectSession } from "../api_client/project_session";
import { useLatest } from "../hooks/use_latest";
import { messages } from "../messages";
import type { FormStart, FormState, SettingsForm } from "../settings_form/form_state";
import { splitSettings, type StepFormAction } from "../settings_form/two_forms";
import { criterionProgressOf, pipelineRecordOf, runningCriterion, type RunFailure, type RunLoop } from "../common/run_state";
import type { GoToSetting } from "../common/RunProgress";
import { placeOfSetting, runAnalysisBlockOf } from "../settings_form/SettingsStep";
import { VIEW_FEATURES_SETTING } from "../settings_form/presentation";
import type { SettingPlace, StageState } from "../stages";
import {
  activeCriteria, cardLineOf, chainSummaryLine, criteriaProtectingNothing, criterionStatus, stagesDuringRun, type EarlierCriteria, type StagesByCriterion,
} from "./criteria_state";
import type { CriterionListProps } from "./CriterionList";
import type { CriteriaHook } from "./use_criteria";
import { useCriterionSelection, type CriterionSelection } from "./use_criterion_selection";
import { useRefusalSelection } from "./use_refusal_selection";

type CriterionStages = Record<"preprocessing" | "thresholding", StageState>;
const NOT_RUN: CriterionStages = { preprocessing: "missing", thresholding: "missing" };

/** A criterion's stages that have output (none for a criterion the stage status does not list: bypassed, or new). */
function stagesWithOutputOf(stages: CriterionStages | undefined): string[] {
  return stages === undefined ? [] : (["preprocessing", "thresholding"] as const).filter((stage) => stages[stage] !== "missing");
}

export interface WorkspaceCriteriaSource {
  criteria: CriteriaHook;
  /** The criterion whose settings the criterion form holds (the workspace's state), and its setter. */
  shownCriterionId: string;
  setShownCriterionId: (id: string) => void;
  /** The shown criterion's entry; null when the project lists none. */
  criterion: CriterionEntry | null;
  /** The criterion whose results are shown; absent when the project lists none. */
  resultsCriterionId: string | undefined;
  sharedForm: SettingsForm;
  criterionForm: SettingsForm;
  /** The two forms as one (useBothForms): what the steps show and where their changes go. */
  form: FormState;
  dispatch: (action: StepFormAction) => void;
  currentForm: () => FormState;
  schema: Record<string, unknown>;
  modes: ModeInfo[];
  criterionKeys: ReadonlySet<string>;
  runs: RunLoop;
  warmUpState: HealthReply["warm_up"]["state"] | null;
  maxVolumeFiles: number;
  /** The maximum volume is made from the sites (maxVolumeFiles then counts them). */
  maxVolumeFromSites?: boolean;
  /** The stored test surface files (every criterion's). */
  testSurfaceFiles: number;
  hasWeatherFile: boolean;
  /** The project has a location, typed or from its weather file. */
  hasLocation: boolean;
  /** The mode the form shows needs a weather file. */
  modeNeedsWeatherFile: boolean;
  /** The mode the form shows reads only the sun's position from the weather file (Sun hours): a location serves in its place. */
  modeSunPositionOnly: boolean;
  /** Each criterion's stages, as the stage status gives them. */
  criterionStages: StagesByCriterion;
  /** Stages as the steps show them: out of date while the form's analysis settings are not the stored ones. */
  shownAs: <Stage extends string>(stagesOf: Record<Stage, StageState>) => Record<Stage, StageState>;
  refreshStageStatus: () => void;
  /** Follows a request until its reply is in (the app waits for it before a rename, reset or delete of the project). */
  followed: <Reply>(request: Promise<Reply>) => Promise<Reply>;
  /** Asks for the stored test surface files again (after a delete). */
  reloadTestSurfaces: () => Promise<void>;
  /** Opens a step (and shows its layers), or the project settings window. */
  openPlace: (place: SettingPlace) => void;
  /** Moves the focus to a setting's field in the panel or the project settings window. */
  focusSetting: (settingName: string) => void;
  /** Opens the window of the view features, on the feature named *featureName* when the project has one of that name. */
  openViewFeatures: (featureName?: string) => void;
  /** A criterion is shown for a refused run or a link to one of its settings (showCriterion): the Criteria step shows its editor. */
  onShowCriterion: () => void;
}

/** The criteria's parts of the result steps' context (useResultSteps, which extends it). */
export interface CriteriaOfResults {
  /** The selected criterion's stages with output (run_results.ts asks for its score points and sky dome only then). */
  criterionStagesWithResults?: readonly string[];
  /** The criteria that are on, in chain order, when there are two or more and every one has run: the by-criterion layer is asked for then. */
  carvedByCriterionIds?: readonly string[] | null;
  /** The criteria that are on, in chain order: the run summary lists only those, so it is fetched again when they change. */
  activeCriterionIds?: readonly string[];
  /** Two or more criteria are on: the by-criterion layer belongs to the view, and is listed as missing while it has no data. */
  carvedByCriterionWanted?: boolean;
  /** The thresholding of some criterion that is on is not current (as shown): the by-criterion layer is dimmed. */
  carvedByCriterionOutOfDate?: boolean;
  /**
   * The selected criterion's own analysis and carving stages, as shown (out of date while the form differs from the stored
   * settings): its carving rule locks while its own analysis is out of date. Absent: the project's stages.
   */
  criterionStages?: Record<"preprocessing" | "thresholding", StageState>;
  /** The criteria that are on before the selected one, whose carvings it receives (useCurveValidity). Absent: none. */
  earlierCriteria?: EarlierCriteria;
  /** The ids of the criteria in chain order: the order of their stages in a run's progress. */
  chainOrder?: readonly string[];
  /** The criteria's names by id, which label their stages in a run's progress; absent with one criterion. */
  criterionNames?: Readonly<Record<string, string>>;
  /** The criteria's modes by id: how a run's failure or warning names the settings of a criterion that is not shown. */
  criterionModes?: Readonly<Record<string, string>>;
  /**
   * Another criterion that is on and whose analysis is not current (and whether it protects nothing): a carving change of the
   * selected one is then saved but runs nothing, since the run would trace that criterion first, which only Run analysis starts
   * (M10). Absent or null: none.
   */
  analysisWaitsFor?: { name: string; protectsNothing: boolean } | null;
  /**
   * Why the builds wait while the analysis of the chain is not current, naming the criterion (with several criteria): "Run the
   * analysis for {name} first", "Choose test surfaces for {name} first". Absent or null: the settings changed since the analysis.
   */
  buildWaitReason?: string | null;
  /** The selected criterion is off: its panel says so in place of a carving rule. */
  criterionBypassed?: boolean;
  /**
   * Saves threshold values to a criterion that is not the one shown (a value of the threshold queue whose turn came after another
   * card was selected): its settings with the values, if it still has *mode*. Resolves with whether they were stored.
   */
  saveToCriterion?: (criterionId: string, mode: string, values: Record<string, unknown>) => Promise<boolean>;
  /**
   * Shows a run refused for another criterion's settings: selects that criterion and marks the fields once its settings are
   * shown. Absent: the fields are marked in the forms shown.
   */
  showRefusalOfCriterion?: (criterionId: string, fieldErrors: RunFailure["field_errors"]) => void;
}

export interface WorkspaceCriteria {
  selection: CriterionSelection;
  /** The criteria that are on, in chain order. */
  active: CriterionEntry[];
  /** Why Run analysis cannot start, as Criteria says it; null when it can. */
  runBlocker: string | null;
  /** The place of the setting to fix that the run's reason names, when it is not Criteria (the project settings window); else null. */
  runBlockerPlace: SettingPlace | null;
  /** The other criterion that is on and protects nothing, when that is why Run analysis waits; null otherwise. */
  runBlockerCriterion: { id: string; name: string } | null;
  /** The shown criterion's own analysis and carving stages, as shown; absent when the project lists none. */
  ownStages: CriterionStages | undefined;
  ofResults: CriteriaOfResults;
  /** A failed run's link to a setting (the criterion the run named, when it named one). */
  goToSetting: GoToSetting;
  /** What the shown criterion's panel says over its settings about a refused start; null when nothing. */
  panelProblem: string | null;
  /** The cards and the chain line, from the results. */
  cardsOf: (resultSteps: { results: { summary: RunSummary | null }; criteriaAwaitingNumbers: ReadonlySet<string> },
            disabledReason: string | null) => {
    list: CriterionListProps; chainLine: string | null;
  };
}

export function useWorkspaceCriteria(source: WorkspaceCriteriaSource): WorkspaceCriteria {
  const { token, project, onServiceProblem } = useProjectSession();
  const { criteria, criterion, resultsCriterionId, criterionKeys, runs, criterionStages, shownAs, form } = source;
  const selection = useCriterionSelection({
    criteria, shownCriterionId: source.shownCriterionId, setShownCriterionId: source.setShownCriterionId, criterionForm: source.criterionForm,
    sharedForm: source.sharedForm, refreshStageStatus: source.refreshStageStatus, followed: source.followed, afterDelete: source.reloadTestSurfaces,
    onShowCriterion: source.onShowCriterion,
    criterionStartOf: (settings): FormStart => ({
      schema: source.schema, modes: source.modes, settings: splitSettings(settings, criterionKeys).criterion, gridPlan: null,
    }),
  });

  // A start refused for another criterion's settings marks them once that criterion's panel shows them, with the forms then.
  const latestForms = useLatest({ dispatch: source.dispatch, currentForm: source.currentForm });
  const markRunErrors = (fieldErrors: RunFailure["field_errors"]) => {
    latestForms.current.dispatch({ type: "save_rejected", reply: { field_errors: fieldErrors, grid_plan: latestForms.current.currentForm().gridPlan } });
  };
  const showRefusalOfCriterion = (id: string, fieldErrors: RunFailure["field_errors"]) => selection.showCriterion(id, () => markRunErrors(fieldErrors));
  // A failed run's link to the setting it names: the place that holds the setting opens and the focus goes to its field. A setting
  // of the criterion the run named is focused in that criterion's panel, selected first, with the run's errors marked there again.
  const goToSetting: GoToSetting = (settingName, criterionId = null, featureName) => {
    // The view features are not a setting of the form. A link about one feature opens Inputs' Distant features section on it; one about
    // the criterion's picks ("A Views criterion needs at least one feature with painted squares.") shows the criterion's tick list in Envelope.
    if (settingName === VIEW_FEATURES_SETTING) {
      if (featureName !== undefined) {
        source.openViewFeatures(featureName);
        return;
      }
      source.openPlace("criteria");
      const known = criterionId !== null && criteria.criteria.some((entry) => entry.id === criterionId);
      if (known && criterionId !== source.shownCriterionId) selection.showCriterion(criterionId);
      else source.onShowCriterion();
      return;
    }
    const step = placeOfSetting(settingName, criterionKeys);
    if (step === null) return;
    source.openPlace(step);
    const focusField = () => source.focusSetting(settingName);
    const known = criteria.criteria.some((entry) => entry.id === criterionId);
    if (step !== "criteria" || criterionId === null || criterionId === source.shownCriterionId || !known) {
      focusField();
      return;
    }
    const failure = pipelineRecordOf(runs, project)?.state.failure ?? null;
    selection.showCriterion(criterionId, () => {
      if (failure?.criterion === criterionId) markRunErrors(failure.field_errors);
      focusField();
    });
  };

  // Run analysis is pinned in Criteria: it names a setting to fix in another place with that place (Settings, a later step). Every
  // criterion that is on needs test surfaces (a bypassed one needs none), and a weather file when its mode reads one. With several
  // criteria every reason about a criterion names it, the shown one's too.
  const active = activeCriteria(criteria.criteria);
  const protectingNothing = criteriaProtectingNothing(criteria.criteria);
  const severalCriteria = criteria.criteria.length >= 2;
  const modeOf = (entry: CriterionEntry) => (entry.id === criterion?.id ? form.mode : entry.settings?.mode);
  // What another criterion that is on lacks: the weather file, or only the location when its mode reads only the sun's position
  const lackingOf = (entry: CriterionEntry) => {
    const mode = source.modes.find((candidate) => candidate.name === modeOf(entry));
    if (mode === undefined || !mode.needs_epw) return null;
    return (mode.sun_position_only ? !source.hasLocation : !source.hasWeatherFile) ? { sunPositionOnly: mode.sun_position_only } : null;
  };
  const otherLacking = active.filter((entry) => entry.id !== criterion?.id).find((entry) => lackingOf(entry) !== null);
  const otherProtectingNothing = protectingNothing.find((entry) => entry.id !== criterion?.id);
  const runConditions = {
    runActive: runs.activeRun !== null, simulationActive: runs.activeRun?.origin === "simulate", maxVolumeFiles: source.maxVolumeFiles, maxVolumeFromSites: source.maxVolumeFromSites,
    testSurfaceFiles: criterion === null ? source.testSurfaceFiles : criterion.bypassed ? 1 : (criterion.test_surface_files ?? []).length,
    otherCriterionWithoutTestSurfaces: otherProtectingNothing?.name ?? null,
    noCriterionOn: criteria.criteria.length > 0 && active.length === 0,
    modeNeedsWeatherFile: source.modeNeedsWeatherFile && !(criterion?.bypassed ?? false),
    modeSunPositionOnly: source.modeSunPositionOnly,
    otherCriterionNeedingWeatherFile: otherLacking?.name ?? null, otherCriterionSunPositionOnly: otherLacking !== undefined && lackingOf(otherLacking)?.sunPositionOnly === true,
    hasWeatherFile: source.hasWeatherFile, hasLocation: source.hasLocation, form, warmUpState: source.warmUpState, criterionKeys,
    shownCriterionName: severalCriteria ? criterion?.name ?? null : null,
    stepErrorsByPlace: { project_settings: source.sharedForm.form.stepErrors, criteria: source.criterionForm.form.stepErrors },
  };
  const runBlock = runAnalysisBlockOf({ ...runConditions, shownIn: "criteria" });
  const runBlocker = runBlock?.reason ?? null;
  const runBlockerPlace = runBlock?.settingsElsewhere ?? null;
  // The other criterion that holds the run because it protects nothing: the reason leads to it (user, 2026-11-11)
  const runBlockerCriterion = runBlock?.criterionElsewhere === true && otherProtectingNothing !== undefined
    ? { id: otherProtectingNothing.id, name: otherProtectingNothing.name } : null;

  // The shown criterion's own analysis and carving: its carving rule locks while its analysis is out of date; another criterion's
  // analysis out of date keeps a carving change from running (result_steps.tsx).
  const ownStages = resultsCriterionId === undefined ? undefined : shownAs(criterionStages[resultsCriterionId] ?? NOT_RUN);
  const waitedFor = active.find((entry) => entry.id !== resultsCriterionId && criterionStages[entry.id]?.preprocessing !== "current");
  const earlier = active.slice(0, Math.max(0, active.findIndex((entry) => entry.id === resultsCriterionId)));
  const earlierCriteria: EarlierCriteria = {
    ids: earlier.map((entry) => entry.id), everyCarvingCurrent: earlier.every((entry) => shownAs(criterionStages[entry.id] ?? NOT_RUN).thresholding === "current"),
  };
  const analysisWaitsFor = waitedFor === undefined ? null : { name: waitedFor.name, protectsNothing: protectingNothing.includes(waitedFor) };
  // With several criteria the builds name the first criterion that is on whose analysis is not current (the shown one as shown).
  const notAnalysed = active.find((entry) => (entry.id === resultsCriterionId ? ownStages : criterionStages[entry.id])?.preprocessing !== "current");
  const buildWaitReason = !severalCriteria || notAnalysed === undefined ? null
    : protectingNothing.includes(notAnalysed) ? messages.addTestSurfacesFirst(notAnalysed.name) : messages.carvingWaitsForAnalysisOf(notAnalysed.name);
  // A threshold value of another criterion, whose turn in the threshold queue came after this one was selected: its settings with
  // the value, while it is there with the mode the value was given in.
  const saveToCriterion = async (id: string, mode: string, values: Record<string, unknown>): Promise<boolean> => {
    const entry = criteria.current().criteria.find((candidate) => candidate.id === id);
    if (entry === undefined || entry.settings?.mode !== mode) return false;
    try {
      criteria.applyReply(await source.followed(updateCriterion(token, project, id, { values: { ...entry.settings, ...values } })));
      source.refreshStageStatus();
      return true;
    } catch (error) {
      reportServiceProblem(error, onServiceProblem);
      return false;
    }
  };
  // Which criterion removed each voxel: asked for with two or more criteria on, once every one has thresholding output (the service
  // answers 404 before), and again whenever the criteria that are on change.
  const carvedByCriterionWanted = active.length >= 2;
  const everyOneCarved = active.every((entry) => stagesWithOutputOf(criterionStages[entry.id]).includes("thresholding"));
  const ofResults: CriteriaOfResults = {
    criterionStagesWithResults: resultsCriterionId === undefined ? undefined : stagesWithOutputOf(criterionStages[resultsCriterionId]),
    carvedByCriterionIds: carvedByCriterionWanted && everyOneCarved ? active.map((entry) => entry.id) : null,
    activeCriterionIds: active.map((entry) => entry.id),
    carvedByCriterionWanted,
    carvedByCriterionOutOfDate: active.some((entry) => shownAs(criterionStages[entry.id] ?? NOT_RUN).thresholding !== "current"),
    criterionStages: ownStages, earlierCriteria,
    chainOrder: criteria.criteria.map((entry) => entry.id),
    analysisWaitsFor, buildWaitReason, showRefusalOfCriterion, saveToCriterion,
    criterionBypassed: criterion?.bypassed ?? false,
    criterionModes: Object.fromEntries(criteria.criteria.map((entry) => [entry.id, String(modeOf(entry) ?? "")])),
    criterionNames: severalCriteria ? Object.fromEntries(criteria.criteria.map((entry) => [entry.id, entry.name])) : undefined,
  };

  // A start refused because criteria that are on protect nothing shows the first of them (the selected one when it is among them); its
  // editor opens and its panel asks for test surfaces.
  const record = pipelineRecordOf(runs, project);
  const panelProblem = useRefusalSelection({
    record, criteria: criteria.criteria, selectedId: criteria.selectedId, shownCriterion: criterion, showCriterion: (id) => selection.showCriterion(id),
  });

  // The cards (CriteriaStep): their lines from the criteria's stages and the run summary. While a run of the project goes on, the
  // criterion it works on says Running and the stages it has done or still has to do count as current or out of date.
  const cardsOf: WorkspaceCriteria["cardsOf"] = (resultSteps, disabledReason) => {
    const runUnderWay = record !== null && record.state.final === null && record.refusal === null;
    const runningId = runUnderWay ? runningCriterion(record.state) : null;
    const cardStages = runUnderWay ? stagesDuringRun(criterionStages, criterionProgressOf(record.state)) : criterionStages;
    const summaryCriteria = resultSteps.results.summary?.criteria ?? [];
    const statusOf = (entry: CriterionEntry) => (resultSteps.criteriaAwaitingNumbers.has(entry.id) ? { kind: "running" as const }
      : criterionStatus(entry, criteria.criteria, cardStages, runningId));
    // What the chain kept, under the cards, only while every card that is on shows its current result: otherwise its numbers are
    // those of the run before.
    const chainCurrent = active.every((entry) => statusOf(entry).kind === "current");
    return {
      list: {
        criteria: criteria.criteria,
        selectedId: criteria.selectedId,
        lineOf: (entry) => cardLineOf(statusOf(entry), summaryCriteria.find((summary) => summary.id === entry.id), active[0]?.id === entry.id),
        runningId,
        disabledReason,
        ...selection.requests,
      },
      chainLine: chainCurrent ? chainSummaryLine(resultSteps.results.summary?.chain, resultSteps.results.summary?.carving, active.length) : null,
    };
  };

  return {
    selection, active, runBlocker, runBlockerPlace, runBlockerCriterion, ownStages,
    ofResults, goToSetting, panelProblem, cardsOf,
  };
}
