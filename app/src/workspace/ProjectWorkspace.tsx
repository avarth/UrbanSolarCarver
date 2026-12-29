// An open project: in Inputs, the sections of the inputs in the left panel (Location, Site, Base image, Distant features);
// in Envelope, the step accordion (Criteria, Result); the 3D view beside either. It holds what the steps share: the input files and their meshes (use_input_files.ts), the criteria (useCriteria)
// and their cards' requests, the two settings forms (the shared settings, shown in the project settings window that the Settings
// button in the top bar opens, ProjectSettingsDialog, and the selected criterion's, shown in its panel; the steps read them as one),
// the stage status the step summaries read
// (use_stage_status.ts, workspace_view_state.ts), and the sun path (sun_path_request.ts) the 3D view draws. The criteria's selection,
// run conditions and cards are in use_workspace_criteria.ts. The parts that start runs and show their results (the criterion's
// carving rule, Envelope and massing, Export) are put together in result_steps.tsx from these and the app's run loop. In Simulate the
// steps are hidden and the studies (use_studies.ts) are shown over the view (SimulateView), the selected one's values drawn on the
// geometry Simulate shows (use_study_view.ts). In Inspect the steps are hidden too and the Geometries panel (InspectView) is shown over the
// view, which draws the orientation of the test surfaces (use_inspection.ts); turns not saved are reported to the app, which asks
// before Inspect is left. The project's typical building (use_typical_building.ts) is read once the shown criterion counts its hours
// by it (Energy-weighted, in Solar heating).
// The parts of the Site section have files of their own: the sites and the drawn context blocks (use_site_editing.tsx), test surfaces
// picked on the surroundings (use_surface_picking.tsx) or drawn on the ground (use_ground_surfaces.ts). So have the base image under the model
// (use_base_image.ts, edited in Inputs, Base image) and its alignment tools in the view (use_base_image_tool.tsx), and the prompt to check face directions in Inspect
// (use_inspect_prompt.tsx). So do the view features and their band (use_workspace_view_features.ts), where the user is
// and where links lead (use_navigation.ts, RunBlockerAction.tsx), the carving's reruns switch (use_carving_updates.tsx) and what the 3D view shows in each mode (view_of_mode.ts).
import { useCallback, useEffect, useEffectEvent, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { failureTextOf, markModeChosen, reportServiceProblem, type HealthReply, type ModeInfo, type ProjectDetail } from "../api_client/client";
import { ProjectSessionContext } from "../api_client/project_session";
import { activeCriteria } from "../criteria/criteria_state";
import { LastRemovalContext } from "../common/last_removal";
import { SurfaceSetPointingContext } from "../common/surface_set_pointing";
import { SettingToFocusContext } from "../settings_form/setting_to_focus";
import { CriteriaStep } from "../criteria/CriteriaStep";
import { CriterionPanel } from "../criteria/CriterionPanel";
import { FirstMode } from "../criteria/FirstMode";
import { useTestSurfaceCalls } from "../criteria/test_surface_calls";
import { useCriteria } from "../criteria/use_criteria";
import { useTypicalBuilding } from "../criteria/use_typical_building";
import { useWorkspaceCriteria } from "../criteria/use_workspace_criteria";
import { AnalysisOutOfDateNotice, InspectView } from "../inspect/InspectView";
import type { InspectTurns } from "../inspect/UnsavedTurnsDialog";
import { useInspectView } from "../inspect/use_inspection";
import { messages } from "../messages";
import { hemisphereOfLatitude } from "../settings_form/analysis_period";
import { shownValue, storedValue, type SaveOutcome } from "../settings_form/form_state";
import { fieldSettingOf } from "../settings_form/presentation";
import type { ViewportTheme } from "../viewer/scene";
import { sceneHemisphere } from "../viewer/sky_dome";
import { SimulateView } from "../simulate/SimulateView";
import { standingPersonOf } from "../viewer/viewpoint";
import { useStudies } from "../simulate/use_studies";
import { useStudyView } from "../simulate/use_study_view";
import { featuresPickedBy, obstaclesBlockStudy } from "../simulate/study_features";
import { useSunStudy } from "../simulate/use_sun_study";
import { SunPanel } from "../simulate/SunPanel";
import type { PictureView } from "../viewer_overlays/viewer_pane_types";
import { ViewerPane } from "../viewer_overlays/ViewerPane";
import { boundsOf, joinedOrNull } from "../steps/input_meshes";
import { type InputRole } from "../common/InputBox";
import { useResultSteps, type OutputsOptions } from "./result_steps";
import type { RunLoop } from "../common/run_state";
import { SaveFailureNotice, saveFailureTextOf, SettingsToFix } from "../settings_form/SettingsStep";
import { ProjectSettingsButton, ProjectSettingsDialog } from "./ProjectSettingsDialog";
import { StepAccordion, type AccordionStep } from "./StepAccordion";
import { projectSettingsSummary, settingsToFixIn, stepMark, stepNotUsableYet, stepSummary } from "./step_summaries";
import { STEP_NAMES, type StepName } from "../stages";
import { useSunPathOfStoredPeriod } from "../steps/sun_path_request";
import { useInputFiles } from "./use_input_files";
import { InputsPanel } from "./InputsPanel";
import { useInputsTools } from "./use_inputs_tools";
import { useLocationInputs } from "./use_location_inputs";
import { useWeatherChangeNotice } from "./use_weather_change_notice";
import { planBoundsOf, useBaseImage } from "./use_base_image";
import { ProjectSetupDialog } from "./ProjectSetupDialog";
import { HeightsSettings } from "../sites/HeightsSettings";
import { maxHeightOf, siteArea } from "../sites/site_geometry";
import { InputChangesNotice } from "./InputChangesNotice";
import { useProjectForms } from "./use_project_forms";
import { useSurfaceSetDrawing } from "./use_surface_set_drawing";
import { useWorkspaceInspection } from "./use_workspace_inspection";
import { useNavigation, type WorkspaceSteps } from "./use_navigation";
import { RunBlockerAction } from "./RunBlockerAction";
import { useStageStatus } from "./use_stage_status";
import { projectViewStateOf } from "./workspace_view_state";
import type { WorkspaceMode } from "../common/WorkspaceModeSwitch";
import { CarvingUpdatesGroup, useCarvingUpdates } from "./use_carving_updates";
import { sceneViewOf, useReportView } from "../outputs/report_view";
import { PICTURE_HEIGHT, PICTURE_WIDTH } from "../outputs/report_html";
import { useProjectPicture } from "./use_project_picture";
import { useInspectPrompt, useSelectPromptedFile } from "./use_inspect_prompt";
import { DEFAULT_SITE_HEIGHT } from "./use_site_editing";
import { useViewTargets } from "./use_view_targets";
import { useViewBand, useWorkspaceViewFeatures } from "./use_workspace_view_features";
import { viewOfMode } from "./view_of_mode";

// The id the service gives the first criterion of a project (a new one's, or an earlier version's made a chain of one).
const FIRST_CRITERION_ID = "1";

interface ProjectWorkspaceProps {
  /**
   * Inputs: its sections beside the 3D view. Design (Envelope): the steps beside it. Develop and Outputs: a panel of their own. Simulate and
   * Inspect: the view has the whole window.
   */
  mode: WorkspaceMode;
  token: string;
  project: ProjectDetail;
  schema: Record<string, unknown>;
  modes: ModeInfo[];
  /** The names of the settings that belong to a criterion (GET criterion-keys); every other setting is shared by the criteria. */
  criterionKeys: ReadonlySet<string>;
  warmUpState: HealthReply["warm_up"]["state"] | null;
  /** The app's runs, one at a time: while one of this project is active the service refuses uploads, removals and saves. */
  runs: RunLoop;
  /** A request failed: the app shows the engine-stopped or access-lost overlay when the failure is one of those. */
  onServiceProblem: (error: unknown) => void;
  onShowProjects: () => void;
  /**
   * Given the saver of the settings once the workspace is open, and null when it closes: before a rename, reset or delete the app
   * waits for the input files under way, then saves or drops.
   */
  onSettingsSaverReady?: (saver: OpenProjectSettingsSaver | null) => void;
  /** The steps and the Inputs section to open with (the workspace made again for a renamed project); absent: Criteria and Site. */
  startSteps?: WorkspaceSteps;
  /** A project Create project has just made: the setup window opens over it. */
  startsWithSetup?: boolean;
  /** The setup window closed (Start, Skip setup): it is not shown again for this project. */
  onSetupClosed?: () => void;
  /** Told the open step and the step the view shows whenever either changes. */
  onStepsChange?: (steps: WorkspaceSteps) => void;
  /**
   * Told whether Inspect holds turned surfaces not saved or has a save or restore under way, whenever that changes (false once the
   * workspace closes).
   */
  onInspectUnsavedChange?: (unsaved: boolean) => void;
  /** Given what saves, drops and waits for the turns not saved once the workspace is open, and null when it closes. */
  onInspectTurnsReady?: (turns: InspectTurns | null) => void;
  /** Goes to Envelope, as the switch in the header does (from the check of the geometry, or a link shown in Outputs). */
  onGoToEnvelope?: () => void;
  /** Opens the check of the geometry ("inspect"): Inputs' Check geometry, and the prompt after the first test surface file; absent:
   * neither is shown. */
  onGoToInspect?: () => void;
  /** Goes to Inputs, as the switch in the header does (a link to the site's files, or to a location setting to fix). */
  onGoToInputs: () => void;
  /** Goes to Outputs, as the switch in the header does (a mesh format to fix, Files in Outputs). */
  onGoToOutputs: () => void;
  /** Switches to the Develop workspace (a link to a massing setting shown in another mode). */
  onGoToDevelop: () => void;
  /** Tells the header's switch how many settings to fix each mode holds, as they change. */
  onModeFixesChange?: (fixes: Partial<Record<WorkspaceMode, number>>) => void;
  /** The place in the top bar where the Settings button is drawn; null or absent: no button (the window still opens from a run's reason). */
  settingsButtonSlot?: HTMLElement | null;
}

/** The settings saver of the open project, as the app uses it around a rename, reset or delete of that project. */
export interface OpenProjectSettingsSaver {
  /** Sends a waiting or failed save now; resolves with how it ended. */
  flush: () => Promise<SaveOutcome>;
  /** Drops a waiting or failed save, so closing the project sends nothing. */
  cancel: () => void;
  /** Resolves once the uploads and removals of input files under way have ended, so none reaches a renamed, reset or deleted project. */
  waitForInputChanges: () => Promise<void>;
}

export function ProjectWorkspace(props: ProjectWorkspaceProps) {
  // The token, the project's name and the app's handler of failed requests, for the hooks and panels of the open project.
  const { token, project: { name }, onServiceProblem } = props;
  const session = useMemo(() => ({ token, project: name, onServiceProblem }), [token, name, onServiceProblem]);
  return <ProjectSessionContext value={session}><OpenProject {...props} /></ProjectSessionContext>;
}

function OpenProject(props: ProjectWorkspaceProps) {
  const { token, project, modes, criterionKeys, warmUpState, runs, onServiceProblem } = props;
  const criteria = useCriteria(token, project, props.startSteps?.criteria?.criterionId);
  // The studies of Simulate, kept while Design is shown (the selection stays); SimulateView reads them when Simulate opens.
  const studies = useStudies();
  // The criterion whose settings the criterion form holds: the selected one, once its settings are in (a card just selected waits
  // for GET criteria/{id}/settings). Its panel, its results and the run's check of its test surfaces follow it. A project that lists
  // none (its migration failed) still has the settings of one.
  // The form starts from the first criterion's settings (formStarts), so that is the criterion it holds at the start; a workspace made
  // again on another criterion asks for its settings as a press on its card does.
  const [shownCriterionId, setShownCriterionId] = useState(criteria.criteria[0]?.id ?? "");
  const formCriterionId = shownCriterionId === "" ? FIRST_CRITERION_ID : shownCriterionId;
  // The shown criterion; while a deleted one's place waits for the next one's settings, the selected one.
  const criterion = criteria.criteria.find((entry) => entry.id === shownCriterionId) ?? criteria.criteria.find((entry) => entry.id === criteria.selectedId) ?? null;
  const criterionId = criterion?.id ?? FIRST_CRITERION_ID;
  const resultsCriterionId = criteria.criteria.length > 0 ? formCriterionId : undefined;
  const { sharedForm, criterionForm, form, dispatch, flushSave, cancelSave, changeAndSave, currentForm } = useProjectForms({
    token, project, schema: props.schema, modes, criterionKeys, criteria, formCriterionId,
  });
  const runActive = runs.activeRun?.project === project.name;
  // Files changed in the project folder, found by a stage status read: their lists and meshes are asked for again (the input files'
  // hook, set below), and so are the studies, which may now be out of date.
  const reloadInputRoles = useRef<(roles: string[]) => void>(() => {});
  // The inspection is read again too while Inspect is shown: turns staged on a file replaced by hand are then dropped at once.
  const reloadInspection = useRef<() => void>(() => {});
  const { criterionStages, refreshStageStatus, shownAs, shownStages, everyCriterionCarved, inputChanges, dismissChanges } = useStageStatus({
    project, criteria: criteria.criteria, form, runs,
    onInputFilesChanged: (roles) => {
      reloadInputRoles.current(roles);
      reloadInspection.current();
      void studies.refresh();
    },
  });
  // The prompt to check face directions in Inspect: offered with the first test surface file imported while it is not answered.
  const inspectPrompt = useInspectPrompt(project, props.onGoToInspect);
  const [framingRequest, setFramingRequest] = useState(0);
  const frameAllInputs = () => setFramingRequest((count) => count + 1);
  const inputFiles = useInputFiles({
    project, modes, currentForm, sharedForm, refreshStageStatus, onInputsLoaded: frameAllInputs,
    onFileAdded: (role, fileName) => { if (role === "test_surfaces") inspectPrompt.offerFor(fileName); },
  });
  const { files, origin, weather, meshes, baseVolume, reloadRoles, followedInputChange, waitForInputChanges, sites: siteInput, contextBlocks, contextBlocksMesh } = inputFiles;
  // The studies are read again when the sites, their heights or the source of the maximum volume change: a study on the base volume
  // waits once there is no base height, and the others go out of date (also when the change is made in Settings while in Simulate).
  // So they are when a project setting is saved (the voxel size, the standing person), and when the site's location or the weather file changes: Sun hours, which waits for a location, can then be added and run.
  const refreshStudiesAfterInputs = useEffectEvent(() => void studies.refresh());
  const studyInputsKey = JSON.stringify([siteInput.heights, siteInput.sites, siteInput.source,       // the values, not the objects read again
                                         weather.site.location, weather.fileRevision, sharedForm.form.stored.values]);
  const studyInputsSeen = useRef<string | null>(null);
  useEffect(() => {
    if (studyInputsSeen.current !== null && studyInputsSeen.current !== studyInputsKey) refreshStudiesAfterInputs();
    studyInputsSeen.current = studyInputsKey;
  }, [studyInputsKey]);
  const inputChangesNotice = <InputChangesNotice changes={inputChanges} onDismiss={dismissChanges} />;
  const tellSettingsSaver = useEffectEvent((open: boolean) => {
    props.onSettingsSaverReady?.(open ? { flush: flushSave, cancel: cancelSave, waitForInputChanges } : null);
  });
  useEffect(() => {
    tellSettingsSaver(true);
    return () => tellSettingsSaver(false);
  }, []);
  const { navigation, elements } = useNavigation({
    mode: props.mode, startSteps: props.startSteps, onStepsChange: props.onStepsChange, selectedCriterionId: criteria.selectedId,
    criterionCount: criteria.criteria.length, criterionKeys, onGoToInputs: props.onGoToInputs, onGoToEnvelope: props.onGoToEnvelope,
    onGoToDevelop: props.onGoToDevelop, onGoToOutputs: props.onGoToOutputs,
  });
  const { openStep, goToInputs, focusSettingInPanel } = navigation;
  const { inputsPanel, envelopePanel, developPanel, outputsPanel, outputsTitle, checkGeometryButton, settingsButton, settingsContent } = elements;
  const [setupOpen, setSetupOpen] = useState(props.startsWithSetup === true);
  // The carving reruns as its settings change: the project's choice (project.json), in Settings > Carving.
  const { carvingUpdatesItself, changeCarvingUpdates } = useCarvingUpdates(project);
  // The view of the report's pictures (project.json), and what gives the view on screen for it
  const [reportView, changeReportView] = useReportView(project);
  // Gives the view on screen for a picture of the report; null while there is no 3D view. A function in a state is set through another.
  const [pictureView, setPictureView] = useState<PictureView | null>(null);
  const keepPictureView = useCallback((give: PictureView | null) => setPictureView(() => give), []);

  const modeInfo = modes.find((candidate) => candidate.name === form.mode);
  const modeNeedsWeatherFile = modeInfo?.needs_epw ?? false;
  const modeSunPositionOnly = modeInfo?.sun_position_only ?? false;
  const hasWeatherFile = files.weather.length > 0;
  // The site's location, typed or from the weather file: the Sun tool and Sun hours, which read only the sun's position, need it and not the file.
  const siteLocation = weather.site.location;
  const hasLocation = siteLocation !== null;
  const modeLacksWeatherInput = modeNeedsWeatherFile && !(modeSunPositionOnly ? hasLocation : hasWeatherFile);
  const maxVolumeMesh = meshes.max_volume, testSurfacesMesh = meshes.test_surfaces, contextMesh = meshes.context, terrainMesh = meshes.terrain;
  // The Context layer draws the context files and the drawn blocks together
  const contextGeometry = useMemo(() => joinedOrNull([contextMesh.geometry, contextBlocksMesh.geometry]), [contextMesh.geometry, contextBlocksMesh.geometry]);
  const hasContext = files.context.length > 0 || contextBlocks.blocks.length > 0;
  const maxVolume = maxVolumeMesh.geometry, testSurfaces = testSurfacesMesh.geometry;
  // The bounds of the maximum volume and the test surfaces loaded so far: the sun path and the sky dome are drawn around them
  const inputsBounds = useMemo(() => boundsOf([maxVolume, testSurfaces]), [maxVolume, testSurfaces]);
  // The criterion whose use of the surface sets the 3D view shows: the shown one
  // in Envelope's steps and in Develop; none in Inputs, Simulate, Inspect and Outputs, where every set is drawn alike, with no view targets
  // and no cut.
  const criterionInQuestion = props.mode === "design" || props.mode === "develop" ? criterion : null;
  const { surfaceSets, setSurfaceSetsShown, pointedSet, pointSurfaceSet } = useSurfaceSetDrawing(files.test_surfaces, criterionInQuestion, testSurfacesMesh.byFile);
  const sceneSphere = useMemo(() => (inputsBounds === null ? null : sceneHemisphere(inputsBounds)), [inputsBounds]);
  const northDegrees = Number(shownValue(form, "north_deg") ?? 0);
  // The user's own map or plan under the model, first placed on the plan of the maximum volume's bounds
  const planBounds = useMemo(() => planBoundsOf(inputFiles.joinedBounds), [inputFiles.joinedBounds]);
  const baseImage = useBaseImage({ project: project.name, planBounds, northDeg: northDegrees, origin });
  const baseImagePlaced = baseImage.preview ?? baseImage.alignment;
  // The test point spacing of the carving (the grid step, else half the voxel size), which a study follows until it has its own.
  const gridStep = shownValue(form, "grid_step");
  const carvingSpacing = typeof gridStep === "number" && gridStep > 0 ? gridStep : Number(shownValue(form, "voxel_size") ?? 1) / 2;

  const reportSaveProblem = useEffectEvent((error: unknown) => reportServiceProblem(error, onServiceProblem));
  useEffect(() => {
    if (form.saveFailure !== null) reportSaveProblem(form.saveFailure);
  }, [form.saveFailure]);

  // The sun path of the stored period, as soon as the weather file and the period are there, before any run.
  const sunPath = useSunPathOfStoredPeriod({ form, siteLocation, northDegrees, criterionId: resultsCriterionId });
  const { coldPeriod, notice: weatherChangeNotice } = useWeatherChangeNotice({
    weather, hasWeatherFile, form, modeReadsPeriod: modeInfo?.needs_period ?? false, energyWeighted: criterion?.energy_weighted ?? false, navigation,
  });

  const inputsDisabledReason = runActive ? messages.runInProgress : null;
  const inputRolesWithFiles = (Object.keys(files) as InputRole[]).filter((role) => files[role].length > 0);

  // The criterion's test surfaces (test_surface_calls.ts): the 3D view loads the stored files again after each change (a replaced
  // file keeps its name). The local origin follows the maximum volume only, so it does not change with them.
  const testSurfaceCalls = useTestSurfaceCalls({
    criteria, criterionId, refreshStageStatus, followed: followedInputChange, onStoredFiles: inputFiles.storeTestSurfaceFiles,
  });
  const inspecting = props.mode === "inspect";
  const { inspection, surfacesChanged } = useWorkspaceInspection({
    inspecting, refreshStageStatus, reloadStoredFiles: testSurfaceCalls.reloadStoredFiles,
    onUnsavedChange: props.onInspectUnsavedChange, onTurnsReady: props.onInspectTurnsReady,
  });
  const inspectView = useInspectView(inspection, origin, inspecting);
  useSelectPromptedFile(inspectPrompt.fileToSelectRef, inspecting, inspection);
  // Set once the render is committed: the hooks above call these with a reply.
  useLayoutEffect(() => {
    reloadInspection.current = inspection.reload;
    reloadInputRoles.current = reloadRoles;
  });

  // The criterion's files as stored, in its order; a file just added shows once the stored files have been asked for again.
  const criterionTestSurfaces = criterion === null ? files.test_surfaces
    : (criterion.test_surface_files ?? []).flatMap((name) => files.test_surfaces.filter((file) => file.name === name));

  // The project's view features, read once here: Inputs' Distant features section shows them, and the criteria's panels tick them.
  // Which feature is active is kept here for the same reason; the section is open while Inputs shows it.
  const workspaceFeatures = useWorkspaceViewFeatures({
    criteria, followed: followedInputChange, refreshStageStatus, onFeaturesSaved: () => void studies.refresh(), criterionId, storedPicks: criterion?.view_feature_ids ?? [],
    open: props.mode === "inputs" && navigation.inputsSection === "distant_features",
    onOpen: navigation.goToDistantFeatures,
  });
  const { viewFeaturePicks, viewFeatures, openViewFeatures, reloadFeatureNamesRef } = workspaceFeatures;

  // The criteria's part: the selection, the requests of the cards, why a run cannot start, and what the results and cards read.
  const workspaceCriteria = useWorkspaceCriteria({
    criteria, shownCriterionId, setShownCriterionId, criterion, resultsCriterionId, sharedForm, criterionForm, form, dispatch,
    currentForm, schema: props.schema, modes, criterionKeys, runs, warmUpState,
    maxVolumeFiles: siteInput.source === "sites" ? siteInput.sites.length : files.max_volume.length, maxVolumeFromSites: siteInput.source === "sites",
    testSurfaceFiles: files.test_surfaces.length, hasWeatherFile, hasLocation, modeNeedsWeatherFile, modeSunPositionOnly, criterionStages, shownAs, refreshStageStatus,
    followed: followedInputChange, reloadTestSurfaces: testSurfaceCalls.reloadStoredFiles, openPlace: navigation.openPlace,
    focusSetting: (settingName) => focusSettingInPanel(fieldSettingOf(settingName)), openViewFeatures, onShowCriterion: () => navigation.showInCriteria("editor"),
  });
  const { selection, active, ownStages } = workspaceCriteria;
  const resultSteps = useResultSteps({
    ...workspaceCriteria.ofResults,
    criterionId: resultsCriterionId, criterionKeys, viewFeatures: viewFeatures.features,
    scoreUnitOf: (mode) => modes.find((candidate) => candidate.name === mode)?.score_unit ?? "",
    metricNameOf: (metric) => studies.metrics.find((candidate) => candidate.name === metric)?.label ?? null,
    form, currentForm, dispatch, flushSave, changeAndSave, isWeightedMode: modeInfo?.score_kind === "weighted_sum", stages: shownStages,
    refreshStageStatus, runs, runBlocker: workspaceCriteria.runBlocker, everyCriterionCarved, projectRunActive: runActive, origin, openStep: navigation.openTheStep,
    carvingUpdatesItself, onGoToOutputs: navigation.goToOutputs,
    baseHeights: siteInput.source === null ? null : JSON.stringify([siteInput.heights.base, siteInput.sites.map((site) => site.base_height ?? null)]),
    runBlockerAction: (
      <RunBlockerAction place={workspaceCriteria.runBlockerPlace} criterion={workspaceCriteria.runBlockerCriterion} showCriterion={selection.showCriterion}
                        navigation={navigation} sharedForm={sharedForm.form} criterionKeys={criterionKeys} lacksLocation={modeSunPositionOnly && !hasLocation} />
    ),
    goToSetting: workspaceCriteria.goToSetting,
  });
  const cards = workspaceCriteria.cardsOf(resultSteps, inputsDisabledReason);
  useLayoutEffect(() => {
    reloadFeatureNamesRef.current = resultSteps.reloadFeatureNames;
  });
  // What the shown Views criterion looks at and its targets; a set removed with its picks dropped leaves them in the criteria read again.
  const viewTargets = viewFeaturePicks.targetsOf(criterionId, { lookAt: criterion?.view_look_at ?? "features", files: criterion?.view_target_files ?? [] });
  // The band of the shown criterion's view features in the main view (the ticked ones too, for the other modes and Simulate), and its
  // eye's default height, which the pane uses too. A criterion that looks at targets has no band: its targets are drawn instead (in the
  // modes that draw the band of a Views criterion).
  const looksAtTargets = form.mode === "view" && props.mode !== "simulate" && viewTargets.lookAt === "targets";
  // The band on request (the painted features where no criterion draws a band) is built once the user first ticks it in Backdrop
  const [viewBandRequested, setViewBandRequested] = useState(false);
  const studyShown = props.mode === "simulate" ? studies.studies.find((study) => study.entry.id === studies.selectedId)?.entry : undefined;
  const { defaultEyeHeight, viewBand, bandOffered, bandNeedsVolume } = useViewBand({
    studyFeatures: featuresPickedBy(studyShown), obstaclesBlock: obstaclesBlockStudy(studyShown),
    mode: form.mode, workspaceMode: props.mode, looksAtTargets, viewFeaturesOpen: workspaceFeatures.viewFeaturesOpen, maxVolume, testSurfaces, contextGeometry, sceneSphere, viewFeatures,
    pickedFeatures: workspaceFeatures.pickedFeatures, bandActiveId: workspaceFeatures.bandActiveId,
    viewSquares: resultSteps.results.viewSquares, criterionId, bandRequested: viewBandRequested,
  });
  // Its targets are drawn while it is the criterion in question, those whose sets are ticked.
  const targetsDrawn = useViewTargets({
    lookAt: looksAtTargets && criterionInQuestion !== null ? "targets" : "features", criterionId, colour: criterion?.colour ?? "", files: viewTargets.files,
    shownFiles: surfaceSets.targetFiles, sets: files.test_surfaces, byFile: testSurfacesMesh.byFile, result: resultSteps.results.viewTargets, origin,
  });
  const viewState = projectViewStateOf({
    files, form, sharedForm: sharedForm.form, criterionForm: criterionForm.form, criterionKeys, northDegrees, stages: shownStages,
    summary: resultSteps.results.summary, criteria: criteria.criteria, active,
    drawnBlocks: contextBlocks.blocks.length,
    sites: siteInput.source === "sites" ? { count: siteInput.sites.length, area: siteInput.sites.reduce((sum, site) => sum + siteArea(site), 0) } : null,
  });
  // The header's switch marks a mode that holds settings to fix: Inputs (the location) and Outputs (the mesh format) have settings of
  // their own.
  const inputsToFix = settingsToFixIn("inputs", viewState);
  const outputsToFix = settingsToFixIn("outputs", viewState);
  const reportModeFixes = useEffectEvent((fixes: Partial<Record<WorkspaceMode, number>>) => props.onModeFixesChange?.(fixes));
  useEffect(() => reportModeFixes({ inputs: inputsToFix, outputs: outputsToFix }), [inputsToFix, outputsToFix]);

  const changeSettings = (values: Record<string, unknown>) => dispatch({ type: "values_changed", values });
  const location = useLocationInputs({
    inputFiles, modes, form, sharedStepErrors: sharedForm.form.stepErrors, onChange: changeSettings, disabledReason: inputsDisabledReason, inputRoles: inputRolesWithFiles,
  });
  // A new project asks for the mode of its first criterion once: the mode goes with the criterion's settings, its editor opens.
  const [modeToChoose, setModeToChoose] = useState(project.mode_to_choose);
  const chooseFirstMode = (mode: string) => {
    dispatch({ type: "mode_chosen", mode });
    setModeToChoose(false);
    navigation.showInCriteria("editor");
    markModeChosen(token, project.name).catch(onServiceProblem);
  };
  // A criterion that is off (the chain skips it) needs no test surfaces nor weather file: its panel asks for neither.
  const criterionOn = !(criterion?.bypassed ?? false);
  // Which hours count of a Solar heating criterion; the switch changes its config, so its stages are read again.
  const energyWeighted = criterion?.energy_weighted ?? false;
  const typicalBuilding = useTypicalBuilding({
    active: form.mode === "benefit" && energyWeighted, runActive, weatherRevision: weather.fileRevision, onSaved: refreshStageStatus,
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
  const tools = useInputsTools({
    project, section: props.mode === "inputs" ? navigation.inputsSection : null, disabledReason: inputsDisabledReason, inputFiles, context: contextGeometry,
    northDegrees, baseImage, viewFeatures: workspaceFeatures, hemisphere: sceneSphere, defaultEyeHeight, reloadStoredFiles: testSurfaceCalls.reloadStoredFiles,
    refreshStageStatus, onSitesImported: frameAllInputs,
  });
  const stepContent: Record<StepName, ReactNode> = {
    criteria: (
      <CriteriaStep list={cards.list} load={selection.load} chainLine={cards.chainLine} shows={navigation.criteriaShows} onShowsChange={navigation.showInCriteria}
                    firstMode={modeToChoose ? <FirstMode onChoose={chooseFirstMode} disabledReason={inputsDisabledReason} /> : null}
                    panelProblem={workspaceCriteria.panelProblem} panel={
        <CriterionPanel key={criterionId} {...navigation.panelSections} testSurfaces={criterionTestSurfaces} criterionOn={criterionOn} testSurfaceDrawingProblems={testSurfacesMesh.drawingProblems}
                        surfaceSets={files.test_surfaces} onOpenSite={() => goToInputs("site")}
                        onToggleTestSurface={(fileName, on) => (on ? testSurfaceCalls.use(fileName) : testSurfaceCalls.remove(fileName))} form={form}
                        stepErrors={criterionForm.form.stepErrors} criterionKeys={criterionKeys}
                        onChange={changeSettings} disabledReason={inputsDisabledReason}
                        weatherDropZone={criterionOn && modeLacksWeatherInput ? location.weatherBoxOfCriterion : null} inputRoles={inputRolesWithFiles}
                        coldPeriod={coldPeriod} hemisphere={hemisphereOfLatitude(siteLocation?.latitude ?? null)}
                        weatherChangeNotice={weatherChangeNotice}
                        carvingRule={resultSteps.carvingRule} scoreUnit={modeInfo?.score_unit}
                        viewFeatures={{ features: viewFeatures.features, loaded: viewFeatures.loaded, picked: viewFeaturePicks.picksOf(criterionId, criterion?.view_feature_ids ?? []), onPick: (ids) => viewFeaturePicks.pick(criterionId, ids),
                                        onDraw: () => openViewFeatures(), disabled: inputsDisabledReason !== null,
                                        problem: viewFeaturePicks.problem ?? (viewFeatures.loaded ? null : viewFeatures.problem) }}
                        viewTargets={{ lookAt: viewTargets.lookAt, onLookAt: (lookAt) => viewFeaturePicks.pickTargets(criterionId, { lookAt, files: viewTargets.files }),
                                       picked: viewTargets.files, onPick: (picked) => viewFeaturePicks.pickTargets(criterionId, { lookAt: viewTargets.lookAt, files: picked }),
                                       problem: viewFeaturePicks.problem }}
                        hoursCounted={{ energyWeighted, onChange: changeEnergyWeighted, building: typicalBuilding, hasWeatherFile }} />
      } />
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
    content: stepContent[name],
    // A step that cannot be used yet shows the fields it holds with an error, so a setting to fix is never out of reach.
    feedbackWhenNotUsable: (
      <>
        {resultSteps.feedbackWhenNotUsable[name]}
        {name === "envelope_and_massing" && (
          <SettingsToFix step={name} form={form} onChange={changeSettings} disabledReason={inputsDisabledReason} />
        )}
      </>
    ),
  }));

  const pinnedActions: Partial<Record<StepName, ReactNode>> = resultSteps.pinnedAction;
  const openStepUsable = openStep !== null && stepNotUsableYet(openStep, viewState) === null;
  const openStepAction = openStep !== null && openStepUsable ? (pinnedActions[openStep] ?? null) : null;
  // A save that failed without field errors leaves the form showing values the service did not store: said whichever step is open.
  const saveFailureText = saveFailureTextOf(form.saveFailure);
  const saveFailureNotice = saveFailureText === null ? null : <SaveFailureNotice text={saveFailureText} onSaveAgain={() => void flushSave()} />;
  // Shown in Inputs and Envelope: its "Add files" leads to the Site section.
  const hasNoMeshInputs = files.max_volume.length === 0 && files.test_surfaces.length === 0 && siteInput.sites.length === 0 && siteInput.source !== "sites";
  const emptyViewContent = hasNoMeshInputs && (
    <div className="viewer-empty-state">
      <p>{messages.noInputsYet}</p>
      <button type="button" className="primary-button" onClick={navigation.goToAddFiles}>
        {messages.addFiles}
      </button>
      <button type="button" className="link-button" onClick={props.onShowProjects}>{messages.orTryAnExample}</button>
    </div>
  );

  const simulating = props.mode === "simulate";
  const designResults = resultSteps.viewer.results;
  const studyView = useStudyView({
    studies, active: simulating, runs, northDegrees, editDisabled: runActive, viewFeatures: viewFeatures.features,
  });
  const sunStudy = useSunStudy({ active: true, location: siteLocation, northDegrees: Number(storedValue(sharedForm.form, "north_deg") ?? 0) });
  const sunTool = { open: sunStudy.settings.open, onToggle: () => sunStudy.change({ open: !sunStudy.settings.open }),
                    panel: <SunPanel sunStudy={sunStudy} /> };
  const simulateView = (theme: ViewportTheme) => (
    <SimulateView studies={studies} criteria={criteria.criteria} storedTestSurfaces={files.test_surfaces} runs={runs}
                  hasSurroundings={hasContext} hasTerrain={files.terrain.length > 0}
                  envelopeBuilt={designResults.envelope !== null} massingBuilt={designResults.massing !== null} hasBaseVolume={baseVolume.geometry !== null} carvingSpacing={carvingSpacing}
                  person={standingPersonOf((name) => shownValue(form, name))} viewFeatures={viewFeatures.features}
                  onStoredFilesChange={() => { void testSurfaceCalls.reloadStoredFiles(); refreshStageStatus(); }} studyView={studyView}
                  theme={theme} notice={inputChangesNotice} />
  );
  const criteriaOutOfDate = activeCriteria(criteria.criteria).filter((criterion) => criterionStages[criterion.id]?.preprocessing === "out_of_date").length;
  const inspectNotice = (
    <>
      {inputChangesNotice}
      {surfacesChanged && criteriaOutOfDate > 0 && <AnalysisOutOfDateNotice criteria={criteriaOutOfDate} onGoToEnvelope={props.onGoToEnvelope} />}
    </>
  );
  const inspectOverlay = <InspectView inspection={inspection} origin={origin} saveDisabledReason={inputsDisabledReason} notice={inspectNotice} onBack={navigation.goBackFromCheck} />;
  // Develop has a left panel of its own, in steps as Envelope's, and draws the massing with Design's results.
  const developing = props.mode === "develop";
  const developContent = developing && resultSteps.develop({
    sites: siteInput.source === "sites" ? siteInput.sites.map((site) => ({ name: site.name, area: siteArea(site) })) : null,
    terrain: files.terrain.length > 0,
  });
  // Outputs has a panel of its own too: the mesh format and every file to take away, with the envelope in the view.
  const outputting = props.mode === "outputs";
  const reportOptions: OutputsOptions = {
    sites: siteInput.source === "sites" ? siteInput.sites.map((site) => ({ name: site.name, area: siteArea(site), height: maxHeightOf(site, siteInput.heights) })) : null,
    terrain: files.terrain.length > 0,
    geometry: { hemisphere: sceneSphere, maxVolume, baseVolume: baseVolume.geometry, testSurfaces, context: contextGeometry, terrain: terrainMesh.geometry,
                testSurfaceSets: files.test_surfaces.filter(({ name }) => Object.hasOwn(testSurfacesMesh.byFile, name))
                  .map(({ name, shown_name: shownName }) => ({ name: shownName ?? name, geometry: testSurfacesMesh.byFile[name] })),
                distantFeatures: viewFeatures.features.map(({ id, name, colour, squares = [] }) => ({ id, name, colour, squares })) },
    modelReading: [maxVolumeMesh, testSurfacesMesh, contextMesh, contextBlocksMesh, terrainMesh, baseVolume].some(({ reading }) => reading),
    reportView, onReportViewChange: changeReportView, viewOnScreen: pictureView === null ? null : () => pictureView(PICTURE_WIDTH / PICTURE_HEIGHT),
  };
  // The project's picture on the start screen, from the same meshes as the report's
  const { envelope, massing, massingReceived = null } = designResults;
  useProjectPicture({
    ...reportOptions.geometry, envelope, massing, massingReceived, origin, northDegrees, massingRoom: null, massingOutside: null, carvedByCriterion: null,
    view: reportView === null ? null : sceneViewOf(reportView, origin),
  }, project.picture ?? null, runActive || reportOptions.modelReading || resultSteps.resultsReading, (siteLocation?.latitude ?? 0) < 0);
  const view = viewOfMode(props.mode, {
    results: resultSteps.viewer, step: navigation.viewStep, hasCriterion: criterion !== null, emptyView: emptyViewContent, stampAction: resultSteps.stampAction,
    studyView, simulateOverlay: simulateView, inspectOverlay, outputsOverlay: resultSteps.outputsOverlay,
  });

  // The Settings button, drawn in the top bar, and its window.
  const settingsButtonElement = props.settingsButtonSlot != null && createPortal(
    <ProjectSettingsButton summary={projectSettingsSummary(viewState)} settingsToFix={settingsToFixIn("project_settings", viewState)} open={navigation.settingsOpen}
                           onOpen={navigation.openSettings} buttonRef={settingsButton} />,
    props.settingsButtonSlot,
  );
  const settingsDialog = navigation.settingsOpen && (
    <ProjectSettingsDialog form={form} stepErrors={sharedForm.form.stepErrors} criterionKeys={criterionKeys} onChange={changeSettings}
                           disabledReason={inputsDisabledReason} inputRoles={inputRolesWithFiles} onClose={navigation.closeSettings} contentRef={settingsContent}
                           carving={<CarvingUpdatesGroup on={carvingUpdatesItself} onChange={changeCarvingUpdates} />}
                           heights={siteInput.source === null ? undefined : (
                             <HeightsSettings fromSites={siteInput.source === "sites"} heights={siteInput.heights} onChange={siteInput.setHeights}
                                              startingMax={siteInput.sites[0]?.height ?? DEFAULT_SITE_HEIGHT} disabledReason={inputsDisabledReason} />
                           )} />
  );

  // The setup of a new project: the Location group as in Settings, the way in, the heights; Start opens the Site section on the way chosen
  const { usesSites, maxVolumeChosen, setMaxVolumeChosen, setSiteTool } = tools.siteEditing;
  const setupWay = usesSites ? "sites" : maxVolumeChosen ? "mesh" : null;
  const closeSetup = () => {
    setSetupOpen(false);
    props.onSetupClosed?.();
  };
  const setupDialog = setupOpen && !navigation.settingsOpen && (
    <ProjectSetupDialog way={setupWay} hasLocation={hasLocation} disabledReason={inputsDisabledReason}
                        location={location.inSetup}
                        onChooseWay={(way) => {
                          if (way === "sites") void siteInput.setSource("sites");
                          else {
                            setMaxVolumeChosen(true);
                            if (usesSites) void siteInput.setSource("mesh");
                          }
                        }}
                        heights={(way) => siteInput.source === null ? null : (
                          <HeightsSettings fromSites={way === "sites"} heights={siteInput.heights} onChange={siteInput.setHeights}
                                           startingMax={siteInput.sites[0]?.height ?? DEFAULT_SITE_HEIGHT} disabledReason={inputsDisabledReason} />
                        )}
                        onSkip={closeSetup}
                        onStart={(way) => {
                          closeSetup();
                          goToInputs("site");
                          if (way === "sites" && inputsDisabledReason === null) setSiteTool({ kind: "draw" });
                        }} />
  );

  return (
    <LastRemovalContext.Provider value={inputFiles.lastRemoval}>
    <SurfaceSetPointingContext.Provider value={pointSurfaceSet}>
    <SettingToFocusContext.Provider value={navigation.settingToFocus}>
    <div className="workspace">
      {settingsButtonElement}
      {settingsDialog}
      {setupDialog}
      {location.worldMapDialog}
      {tools.siteEditing.importDialog}
      <InputsPanel panelRef={inputsPanel} checkGeometryRef={checkGeometryButton} isShown={props.mode === "inputs"} project={project} navigation={navigation}
                   inputFiles={inputFiles} inputsBounds={inputsBounds} tools={tools} baseImage={baseImage} northDegrees={northDegrees}
                   viewFeatures={workspaceFeatures} criteria={criteria.criteria} sharedForm={sharedForm} locationSection={location.section}
                   inspectPrompt={inspectPrompt} viewState={viewState} disabledReason={inputsDisabledReason}
                   inputChangesNotice={inputChangesNotice} saveFailureNotice={saveFailureNotice} onGoToInspect={props.onGoToInspect} />
      {developing && <aside ref={developPanel} className="workspace-panel develop-panel" aria-label={messages.developTitle}>{saveFailureNotice}{developContent}</aside>}
      {outputting && (
        <aside ref={outputsPanel} className="workspace-panel outputs-panel" aria-label={messages.workspaceModes.outputs}>
          <h2 ref={outputsTitle} className="outputs-title" tabIndex={-1}>{messages.workspaceModes.outputs}</h2>
          {saveFailureNotice}
          {resultSteps.outputs(reportOptions)}
        </aside>
      )}
      <aside ref={envelopePanel} className="workspace-panel steps-panel" hidden={props.mode !== "design"} onScrollCapture={navigation.keepEnvelopeScroll}>
        {inputChangesNotice}
        <StepAccordion steps={steps} openStep={openStep} onOpenStep={navigation.openTheStep}
                       pinnedAction={saveFailureNotice === null && openStepAction === null ? null : <>{saveFailureNotice}{openStepAction}</>} />
      </aside>
      <section className="workspace-view">
        <ViewerPane pictureViewRef={keepPictureView} maxVolume={maxVolume} baseVolume={baseVolume.geometry} surfaceSets={surfaceSets} onSurfaceSetsShownChange={setSurfaceSetsShown}
                    pointedSet={pointedSet} pointedShape={tools.siteEditing.pointedShape} onSurfaceSetPointed={pointSurfaceSet}
                    sunStudy={sunStudy.view} sunTool={sunTool} viewBand={viewBand} requestViewBand={bandOffered ? () => setViewBandRequested(true) : null}
                    viewBandNote={bandNeedsVolume ? messages.backdropDistantFeaturesNeedVolume : null} viewTargets={targetsDrawn}
                    criteria={active.map(({ id, name, colour }) => ({ id, name, colour }))} context={contextGeometry} terrain={terrainMesh.geometry} sunPath={sunPath}
                    baseImage={baseImage.layer} baseImageAlignment={baseImagePlaced} baseImageOpacity={baseImage.opacity} onBaseImageOpacityChange={baseImage.setOpacity}
                    hemisphere={sceneSphere} northDegrees={northDegrees} framingRequest={framingRequest} localOrigin={origin} mode={form.mode}
                    analysisCurrent={(ownStages ?? shownStages).preprocessing === "current"} runProgress={resultSteps.viewer.runProgress} inspect={inspectView}
                    {...view}
                    sceneTool={tools.sceneTool} painting={tools.viewFeaturesEditor.painting} />
      </section>
    </div>
    </SettingToFocusContext.Provider>
    </SurfaceSetPointingContext.Provider>
    </LastRemovalContext.Provider>
  );
}
