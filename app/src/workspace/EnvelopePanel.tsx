// The panel of Envelope: the Criteria step, then Envelope and massing.
//
// The panel stays in the page while another mode shows, so its scroll, its
// folds and the values not yet saved are kept.
import { useState, type ReactNode, type Ref } from "react";
import { failureTextOf, markModeChosen, reportServiceProblem, type CriterionEntry, type ModeInfo, type ProjectDetail } from "../api_client/client";
import { useProjectSession } from "../api_client/project_session";
import type { InputRole } from "../common/InputBox";
import { CriteriaStep } from "../criteria/CriteriaStep";
import { CriterionPanel, type CriterionPanelProps } from "../criteria/CriterionPanel";
import { FirstMode } from "../criteria/FirstMode";
import type { TestSurfaceCalls } from "../criteria/test_surface_calls";
import type { CriteriaHook } from "../criteria/use_criteria";
import { useTypicalBuilding } from "../criteria/use_typical_building";
import type { ViewTargetPicks } from "../criteria/use_view_feature_picks";
import type { WorkspaceCriteria } from "../criteria/use_workspace_criteria";
import { messages } from "../messages";
import { hemisphereOfLatitude } from "../settings_form/analysis_period";
import { SettingsToFix } from "../settings_form/SettingsStep";
import { STEP_NAMES, type StepName } from "../stages";
import type { ResultSteps } from "./result_steps";
import { StepAccordion, type AccordionStep } from "./StepAccordion";
import { stepMark, stepNotUsableYet, stepSummary, type ProjectViewState } from "./step_summaries";
import type { InputFiles } from "./use_input_files";
import type { Navigation } from "./use_navigation";
import type { ProjectForms } from "./use_project_forms";
import type { WorkspaceViewFeatures } from "./use_workspace_view_features";

interface EnvelopePanelProps {
  panelRef: Ref<HTMLElement>;
  isShown: boolean;
  project: ProjectDetail;
  navigation: Navigation;
  inputFiles: InputFiles;
  inputRoles: readonly InputRole[];
  forms: ProjectForms;
  criterionKeys: ReadonlySet<string>;
  /** The mode that the form shows. */
  modeInfo: ModeInfo | undefined;
  criteria: CriteriaHook;
  /** Null if the project has no criterion. */
  criterion: CriterionEntry | null;
  criterionId: string;
  workspaceCriteria: WorkspaceCriteria;
  testSurfaceCalls: TestSurfaceCalls;
  resultSteps: ResultSteps;
  viewFeatures: WorkspaceViewFeatures;
  /** What the shown criterion looks at, and the sets it picks as targets. */
  viewTargets: ViewTargetPicks;
  /** Weather file box, shown if the criterion's mode lacks its weather file. */
  weatherBox: ReactNode;
  coldPeriod: CriterionPanelProps["coldPeriod"];
  weatherChangeNotice: CriterionPanelProps["weatherChangeNotice"];
  viewState: ProjectViewState;
  /** Why the inputs cannot change. Null if they can. */
  disabledReason: string | null;
  /** Whether a run of this project is in progress. */
  runActive: boolean;
  refreshStageStatus: () => void;
  inputChangesNotice: ReactNode;
  /** Null if the last save did not fail. */
  saveFailureNotice: ReactNode;
}

export function EnvelopePanel({ panelRef, ...props }: EnvelopePanelProps) {
  const { token, onServiceProblem } = useProjectSession();
  const { project, navigation, inputFiles, forms, modeInfo, criteria, criterion, criterionId, workspaceCriteria, testSurfaceCalls, resultSteps, viewTargets } = props;
  const { viewState, disabledReason, refreshStageStatus } = props;
  const { form, dispatch } = forms;
  const { files, weather } = inputFiles;
  const { viewFeatures, viewFeaturePicks, openViewFeatures } = props.viewFeatures;
  const changeSettings = (values: Record<string, unknown>) => dispatch({ type: "values_changed", values });

  // A new project asks once for the mode of its first criterion.
  const [modeToChoose, setModeToChoose] = useState(project.mode_to_choose);
  const chooseFirstMode = (mode: string) => {
    dispatch({ type: "mode_chosen", mode });
    setModeToChoose(false);
    navigation.showInCriteria("editor");
    markModeChosen(token, project.name).catch(onServiceProblem);
  };

  const energyWeighted = criterion?.energy_weighted ?? false;
  const typicalBuilding = useTypicalBuilding({
    active: form.mode === "benefit" && energyWeighted, runActive: props.runActive, weatherRevision: weather.fileRevision, onSaved: refreshStageStatus,
  });
  const changeEnergyWeighted = async (on: boolean): Promise<string | null> => {
    try {
      await criteria.setEnergyWeighted(criterionId, on);
      refreshStageStatus();
      return null;
    } catch (error) {
      return reportServiceProblem(error, onServiceProblem) ? null : failureTextOf(error);
    }
  };

  // A criterion that is off needs no test surfaces and no weather file.
  const criterionOn = !(criterion?.bypassed ?? false);
  const hasWeatherFile = files.weather.length > 0;
  const hasWeatherInput = modeInfo?.sun_position_only === true ? weather.site.location !== null : hasWeatherFile;
  const lacksWeatherInput = modeInfo?.needs_epw === true && !hasWeatherInput;
  // The files in the order of the criterion. A file that was just added is
  // missing until the stored files are read again.
  const testSurfaces = criterion === null ? files.test_surfaces
    : (criterion.test_surface_files ?? []).flatMap((name) => files.test_surfaces.filter((file) => file.name === name));
  const criterionPanel = (
    <CriterionPanel key={criterionId} {...navigation.panelSections} testSurfaces={testSurfaces} criterionOn={criterionOn}
                    testSurfaceDrawingProblems={inputFiles.meshes.test_surfaces.drawingProblems}
                    surfaceSets={files.test_surfaces} onOpenSite={() => navigation.goToInputs("site")}
                    onToggleTestSurface={(fileName, on) => (on ? testSurfaceCalls.use(fileName) : testSurfaceCalls.remove(fileName))} form={form}
                    stepErrors={forms.criterionForm.form.stepErrors} criterionKeys={props.criterionKeys}
                    onChange={changeSettings} disabledReason={disabledReason}
                    weatherDropZone={criterionOn && lacksWeatherInput ? props.weatherBox : null} inputRoles={props.inputRoles}
                    coldPeriod={props.coldPeriod} hemisphere={hemisphereOfLatitude(weather.site.location?.latitude ?? null)}
                    weatherChangeNotice={props.weatherChangeNotice}
                    carvingRule={resultSteps.carvingRule} scoreUnit={modeInfo?.score_unit}
                    viewFeatures={{ features: viewFeatures.features, loaded: viewFeatures.loaded, picked: viewFeaturePicks.picksOf(criterionId, criterion?.view_feature_ids ?? []),
                                    onPick: (ids) => viewFeaturePicks.pick(criterionId, ids), onDraw: () => openViewFeatures(), disabled: disabledReason !== null,
                                    problem: viewFeaturePicks.problem ?? (viewFeatures.loaded ? null : viewFeatures.problem) }}
                    viewTargets={{ lookAt: viewTargets.lookAt, onLookAt: (lookAt) => viewFeaturePicks.pickTargets(criterionId, { lookAt, files: viewTargets.files }),
                                   picked: viewTargets.files, onPick: (picked) => viewFeaturePicks.pickTargets(criterionId, { lookAt: viewTargets.lookAt, files: picked }),
                                   problem: viewFeaturePicks.problem }}
                    hoursCounted={{ energyWeighted, onChange: changeEnergyWeighted, building: typicalBuilding, hasWeatherFile }} />
  );

  const cards = workspaceCriteria.cardsOf(resultSteps, disabledReason);
  const content: Record<StepName, ReactNode> = {
    criteria: (
      <CriteriaStep list={cards.list} load={workspaceCriteria.selection.load} chainLine={cards.chainLine}
                    shows={navigation.criteriaShows} onShowsChange={navigation.showInCriteria}
                    firstMode={modeToChoose ? <FirstMode onChoose={chooseFirstMode} disabledReason={disabledReason} /> : null}
                    panelProblem={workspaceCriteria.panelProblem} panel={criterionPanel} />
    ),
    ...resultSteps.content,
  };
  const summaryOf = (name: StepName) => {
    const warnings = resultSteps.warningsOf[name];
    const summary = name === "criteria" && modeToChoose ? messages.chooseModeSummary : stepSummary(name, viewState);
    return warnings === undefined ? summary : messages.summaryWithWarnings(summary, messages.warningCount(warnings));
  };
  const steps: AccordionStep[] = STEP_NAMES.map((name) => ({
    name,
    title: messages.stepTitles[name],
    summary: summaryOf(name),
    mark: stepMark(name, viewState),
    notUsableYet: stepNotUsableYet(name, viewState),
    content: content[name],
    // A step that is not usable yet still shows its fields with an error, so
    // that the user can fix them.
    feedbackWhenNotUsable: (
      <>
        {resultSteps.feedbackWhenNotUsable[name]}
        {name === "envelope_and_massing" && <SettingsToFix step={name} form={form} onChange={changeSettings} disabledReason={disabledReason} />}
      </>
    ),
  }));

  const { openStep } = navigation;
  const openStepUsable = openStep !== null && stepNotUsableYet(openStep, viewState) === null;
  const openStepAction = openStepUsable ? resultSteps.pinnedAction[openStep] ?? null : null;
  const pinnedAction = props.saveFailureNotice === null && openStepAction === null ? null : <>{props.saveFailureNotice}{openStepAction}</>;
  return (
    <aside ref={panelRef} className="workspace-panel steps-panel" hidden={!props.isShown} onScrollCapture={navigation.keepEnvelopeScroll}>
      {props.inputChangesNotice}
      <StepAccordion steps={steps} openStep={openStep} onOpenStep={navigation.openTheStep} pinnedAction={pinnedAction} />
    </aside>
  );
}
