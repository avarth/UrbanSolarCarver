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
import { SurfaceSetsBox } from "../common/SurfaceSetsBox";
import { useGroundSurfaces, type GroundTool } from "./use_ground_surfaces";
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
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import { AnalysisOutOfDateNotice, InspectView } from "../inspect/InspectView";
import type { InspectTurns } from "../inspect/UnsavedTurnsDialog";
import { useInspectView } from "../inspect/use_inspection";
import { listedWithAnd, messages } from "../messages";
import { hemisphereOfLatitude } from "../settings_form/analysis_period";
import { shownValue, storedValue, type SaveOutcome } from "../settings_form/form_state";
import { ANALYSIS_PERIOD_FIELDS, fieldSettingOf } from "../settings_form/presentation";
import type { ViewerScene, ViewportTheme } from "../viewer/scene";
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
import { useColdPeriod } from "../settings_form/cold_period_request";
import { boundsOf, joinedOrNull } from "../steps/input_meshes";
import { carvedByNote, InputsStep } from "../steps/InputsStep";
import { InputBox, type InputRole, type RemoveInputFile } from "../common/InputBox";
import { useResultSteps, type OutputsOptions } from "./result_steps";
import type { RunLoop } from "../common/run_state";
import { SaveFailureNotice, saveFailureTextOf, SettingsStep, SettingsToFix } from "../settings_form/SettingsStep";
import { ProjectSettingsButton, ProjectSettingsDialog } from "./ProjectSettingsDialog";
import { StepAccordion, type AccordionStep } from "./StepAccordion";
import { inputsSectionMark, inputsSectionSummary, projectSettingsSummary, settingsToFixIn, stepMark, stepNotUsableYet, stepSummary, type InputsExtras } from "./step_summaries";
import { plainModeName } from "../modes";
import { INPUTS_SECTIONS, STEP_NAMES, type InputsSection, type StepName } from "../stages";
import { analysisPeriodOf, useSunPathOfStoredPeriod } from "../steps/sun_path_request";
import { useInputFiles } from "./use_input_files";
import { planBoundsOf, useBaseImage } from "./use_base_image";
import { useBaseImageTool } from "./use_base_image_tool";
import { northSettingFromImage } from "../base_image/alignment";
import { BaseImageBox } from "../base_image/BaseImageBox";
import { ProjectSetupDialog } from "./ProjectSetupDialog";
import { HeightsSettings } from "../sites/HeightsSettings";
import { SiteEditor } from "../sites/SiteEditor";
import { useViewFeaturesEditor } from "../view_features/use_view_features_editor";
import { ViewFeaturesPane } from "../view_features/ViewFeaturesPane";
import { maxHeightOf, siteArea } from "../sites/site_geometry";
import { InputChangesNotice } from "./InputChangesNotice";
import { useProjectForms } from "./use_project_forms";
import { useSurfaceSetDrawing } from "./use_surface_set_drawing";
import { useWorkspaceInspection } from "./use_workspace_inspection";
import { useNavigation, type WorkspaceSteps } from "./use_navigation";
import { RunBlockerAction, WEATHER_SETTING } from "./RunBlockerAction";
import { useStageStatus } from "./use_stage_status";
import { periodChangedSince, weatherChangeSuggestion } from "../settings_form/weather_change_notice";
import { useLocationGroup } from "../settings_form/LocationLead";
import { WorldMapDialog } from "../common/WorldMapDialog";
import { useLocationPlaces } from "./use_location_places";
import { isLocationSetting, LOCATION_SETTINGS } from "../settings_form/site_location";
import { projectViewStateOf } from "./workspace_view_state";
import type { WorkspaceMode } from "../common/WorkspaceModeSwitch";
import { CarvingUpdatesGroup, useCarvingUpdates } from "./use_carving_updates";
import { sceneViewOf, useReportView } from "../outputs/report_view";
import { PICTURE_HEIGHT, PICTURE_WIDTH } from "../outputs/report_html";
import { useProjectPicture } from "./use_project_picture";
import { useInspectPrompt, useSelectPromptedFile } from "./use_inspect_prompt";
import { DEFAULT_SITE_HEIGHT, useSiteEditing } from "./use_site_editing";
import { useSurfacePicking } from "./use_surface_picking";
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

/** The settings of the Location group, drawn in Inputs' Location and in the setup: the coordinates, the time zone and north. */
const isInLocationGroup = (name: string) => name === "north_deg" || isLocationSetting(name);
const NO_STEP_ERRORS: readonly string[] = [];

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
  const { files, joinedBounds, origin, weather, meshes, baseVolume, addFiles, removeFile, lastRemoval, removedFiles, storeTestSurfaceFiles, reloadRoles, followedInputChange, waitForInputChanges,
          sites: siteInput, contextBlocks, contextBlocksMesh } = useInputFiles({
    project, modes, currentForm, sharedForm, refreshStageStatus, onInputsLoaded: frameAllInputs,
    onFileAdded: (role, fileName) => { if (role === "test_surfaces") inspectPrompt.offerFor(fileName); },
  });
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
  const planBounds = useMemo(() => planBoundsOf(joinedBounds), [joinedBounds]);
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
  const { coldPeriod, answeredWeatherFileRevision } = useColdPeriod({ form, hasWeatherFile, weatherFileRevision: weather.fileRevision });
  const modeReadsPeriod = modeInfo?.needs_period ?? false;
  const periodShown = analysisPeriodOf(form, modeReadsPeriod);
  // The cold period belongs to the cold hours rule: an energy-weighted criterion is offered no cold period, by the notice nor the preset.
  const weatherChangeSuggestionNow = weatherChangeSuggestion(weather.fileChange, {
    mode: form.mode, modeReadsPeriod, period: periodShown, coldPeriod: criterion?.energy_weighted ? null : coldPeriod, answeredWeatherFileRevision,
  });
  // Once the period is not the one the new file came with, the notice has nothing more to say about it, even if the period comes back.
  const weatherChangeOutlived = weather.fileChange !== null && periodChangedSince(weather.fileChange, periodShown);
  const setWeatherFileChange = weather.setFileChange;
  useEffect(() => {
    if (weatherChangeOutlived) setWeatherFileChange(null);
  }, [weatherChangeOutlived, setWeatherFileChange]);

  const inputsDisabledReason = runActive ? messages.runInProgress : null;
  const inputRolesWithFiles = (Object.keys(files) as InputRole[]).filter((role) => files[role].length > 0);

  // The criterion's test surfaces (test_surface_calls.ts): the 3D view loads the stored files again after each change (a replaced
  // file keeps its name). The local origin follows the maximum volume only, so it does not change with them.
  const testSurfaceCalls = useTestSurfaceCalls({
    criteria, criterionId, refreshStageStatus, followed: followedInputChange, onStoredFiles: storeTestSurfaceFiles,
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

  // Either button of the notice ends it; the focus, on a button that goes away, moves to the period the notice was about.
  const endWeatherChangeNotice = () => {
    weather.setFileChange(null);
    focusSettingInPanel(fieldSettingOf(ANALYSIS_PERIOD_FIELDS[0]));
  };

  // The project's view features, read once here: Inputs' Distant features section shows them, and the criteria's panels tick them.
  // Which feature is active is kept here for the same reason; the section is open while Inputs shows it.
  const {
    viewFeaturePicks, viewFeatures, viewFeaturesOpen, activeViewFeatureId, setActiveViewFeatureId, openViewFeatures,
    pickedFeatures, bandActiveId, reloadFeatureNamesRef,
  } = useWorkspaceViewFeatures({
    criteria, followed: followedInputChange, refreshStageStatus, onFeaturesSaved: () => void studies.refresh(), criterionId, storedPicks: criterion?.view_feature_ids ?? [],
    open: props.mode === "inputs" && navigation.inputsSection === "distant_features",
    onOpen: navigation.goToDistantFeatures,
  });

  // The criteria's part: the selection, the requests of the cards, why a run cannot start, and what the results and cards read.
  const workspaceCriteria = useWorkspaceCriteria({
    criteria, shownCriterionId, setShownCriterionId, criterion, resultsCriterionId, sharedForm, criterionForm, form, dispatch,
    currentForm, schema: props.schema, modes, criterionKeys, runs, warmUpState,
    maxVolumeFiles: siteInput.source === "sites" ? siteInput.sites.length : files.max_volume.length, maxVolumeFromSites: siteInput.source === "sites",
    testSurfaceFiles: files.test_surfaces.length, hasWeatherFile, hasLocation, modeNeedsWeatherFile, modeSunPositionOnly, criterionStages, shownAs, refreshStageStatus,
    followed: followedInputChange, reloadTestSurfaces: testSurfaceCalls.reloadStoredFiles, openPlace: navigation.openPlace,
    focusSetting: (settingName) => focusSettingInPanel(fieldSettingOf(settingName)), openViewFeatures, onShowCriterion: () => navigation.showInCriteria("editor"),
  });
  // A new weather file's notice belongs to the criterion whose form it is shown in: while it waits, the Criteria step opens on that
  // editor. It does so as the step opens or the notice comes; the list can be chosen after.
  const editorForWeatherNotice = openStep === "criteria" && weatherChangeSuggestionNow !== null;
  useChangedDuringRender(editorForWeatherNotice, () => {
    if (editorForWeatherNotice) navigation.showInCriteria("editor");
  }, { before: false });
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
    mode: form.mode, workspaceMode: props.mode, looksAtTargets, viewFeaturesOpen, maxVolume, testSurfaces, contextGeometry, sceneSphere, viewFeatures, pickedFeatures, bandActiveId,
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

  // The modes the weather file is needed for: Sun hours, which reads only the sun's position, not once the project has a location.
  const modesNeedingWeatherFile = modes.filter((mode) => mode.needs_epw && !(mode.sun_position_only && hasLocation));
  const weatherHint = messages.weatherNeededFor(listedWithAnd(modesNeedingWeatherFile.map((mode) => plainModeName(mode.name))));
  const weatherBox = (
    <InputBox role="weather" files={files.weather} weatherLocation={weather.location} weatherHint={weatherHint} onAddFiles={addFiles}
              onRemoveFile={removeFile} disabledReason={inputsDisabledReason} weatherNeeded showsDisabledReason={false} />
  );
  // The weather file in the Location group, in Inputs and in the setup
  const locationWeatherBox = (
    <InputBox role="weather" files={files.weather} weatherLocation={weather.location} weatherHint={weatherHint} onAddFiles={addFiles}
              onRemoveFile={removeFile} disabledReason={inputsDisabledReason} showsDisabledReason={false} />
  );
  const changeSettings = (values: Record<string, unknown>) => dispatch({ type: "values_changed", values });
  // The Location group: the weather file, its distance and the switch first, the typed location's rules on its fields. The setup
  // window and Inputs' Location draw the same group.
  // "Find a city" and "Pick on map": the city list and the map's outline come with the app and are read when first used.
  const places = useLocationPlaces(token);
  const [worldMapOpen, setWorldMapOpen] = useState(false);
  const worldMapOpenedFrom = useRef<HTMLElement | null>(null);
  const openWorldMap = () => {
    worldMapOpenedFrom.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    places.askForCities();
    places.askForOutline();
    setWorldMapOpen(true);
  };
  const closeWorldMap = () => {
    setWorldMapOpen(false);
    worldMapOpenedFrom.current?.focus();
  };
  const locationGroup = useLocationGroup({
    form, site: weather.site, weatherPlace: weather.location, hasWeatherFile, weatherBox: locationWeatherBox,
    disabled: inputsDisabledReason !== null, onChange: changeSettings,
    finder: { cities: places.cities, citiesFailed: places.citiesFailed, askForCities: places.askForCities, openMap: openWorldMap },
  });
  // Drawn after the other windows, so it lies over the setup window when opened from there.
  const worldMapDialog = worldMapOpen && (
    <WorldMapDialog outline={places.outline} outlineFailed={places.outlineFailed} cities={places.cities} current={weather.site.location}
                    onUse={(point) => {
                      locationGroup.takeMapPoint(point);
                      closeWorldMap();
                    }} onClose={closeWorldMap} />
  );
  // The source, the file's values and the distance depend on the saved location (the service derives them): asked again when it changes.
  const storedLocation = JSON.stringify(LOCATION_SETTINGS.map((name) => form.stored.values[name] ?? null));
  const storedLocationBefore = useRef(storedLocation);
  const refreshSite = useEffectEvent(() => weather.refreshSite());
  useEffect(() => {
    if (storedLocationBefore.current === storedLocation) return;
    storedLocationBefore.current = storedLocation;
    refreshSite();
  }, [storedLocation]);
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
  // The site tools work while the Site section of Inputs is open; a run in progress stops them. The block tools too, whatever the
  // maximum volume is made from.
  const siteSectionShown = props.mode === "inputs" && navigation.inputsSection === "site";
  const inputsToolsOpen = siteSectionShown && inputsDisabledReason === null;
  // The sites and the drawn context blocks, as the Site section edits them
  const {
    siteTool, setSiteTool, blockTool, setBlockTool, usesSites, maxVolumeChosen, setMaxVolumeChosen, siteLevel,
    maxVolumeBox, maxVolumeFooter, drawBlockButton, contextBlocksList, importDialog, blockEditor, siteEditor, sitePicker, pointedShape,
  } = useSiteEditing({
    siteInput, contextBlocks, files, origin, contextGeometry, terrain: terrainMesh.geometry, disabledReason: inputsDisabledReason,
    toolsOpen: inputsToolsOpen, carvedFurther: (project.carving_chain ?? []).length > 0, onImported: frameAllInputs,
  });
  // Test surfaces drawn on the ground, with the site editor; one tool open at a time
  const ground = useGroundSurfaces({
    token, project: project.name, sets: files.test_surfaces, onServiceProblem,
    onSaved: async () => {
      await testSurfaceCalls.reloadStoredFiles();
      reloadRoles(["test_surfaces"]);
      refreshStageStatus();
    },
  });
  if (ground.tool !== null && (!inputsToolsOpen || siteTool !== null || blockTool !== null
    || (ground.editedFile !== null && !files.test_surfaces.some((file) => file.name === ground.editedFile)))) ground.end();
  // Test surfaces picked on the surroundings: picking starts in the Site section's Test surfaces box and ends when the section is not
  // shown any more. The surroundings picked on are the context files and the drawn blocks, the geometry the view draws (the service finds
  // a pick in the joined context, which holds both).
  const surfacePicking = useSurfacePicking({
    testSurfaceFiles: files.test_surfaces, applies: siteSectionShown, context: contextGeometry, maxVolume, origin,
    onStart: () => ground.end(), reloadStoredFiles: testSurfaceCalls.reloadStoredFiles, reloadRoles, refreshStageStatus,
  });
  const startGround = (tool: GroundTool) => {
    setSiteTool(null);
    setBlockTool(null);
    surfacePicking.cancelPicking();
    ground.start(tool);
  };
  // The editing of the view features while Inputs shows their section: the main view paints them. Its painting tools are tools of the view too:
  // choosing one ends the site, block, ground and base image tools and picking on the surroundings (the base image tool ends as another
  // tool is on), and starting any of those sets it back to Look around.
  const otherToolOn = siteTool !== null || blockTool !== null || ground.tool !== null || surfacePicking.pickerTool !== null;
  const endOtherTools = () => {
    setSiteTool(null);
    setBlockTool(null);
    surfacePicking.cancelPicking();
    ground.end();
  };
  const baseImageSectionShown = props.mode === "inputs" && navigation.inputsSection === "base_image";
  const viewFeaturesEditor = useViewFeaturesEditor({
    features: viewFeatures, activeId: activeViewFeatureId ?? viewFeatures.features[0]?.id ?? null, onActivate: setActiveViewFeatureId,
    geometry: { maxVolume, context: contextGeometry, terrain: terrainMesh.geometry }, north: northDegrees, hemisphere: sceneSphere,
    defaultEyeHeightM: defaultEyeHeight, disabledReason: inputsDisabledReason, open: viewFeaturesOpen,
    otherToolOn, endOtherTools,
  });
  // The tools that align the base image in the view, which work while Inputs shows the Base image section and no run is active: one
  // tool of the view at a time with the ones above
  const baseImageTool = useBaseImageTool({
    baseImage, open: baseImageSectionShown && inputsDisabledReason === null, origin, northDeg: northDegrees,
    otherToolOn: otherToolOn || viewFeaturesEditor.toolOn,
    endOtherTools: () => {
      endOtherTools();
      viewFeaturesEditor.toLook();
    },
    snapTo: { maxVolume, context: contextGeometry, sites: siteInput.sites, blocks: contextBlocks.blocks },
  });
  // The tool of the view while Inputs is open: the aligner of the base image, the block editor, the editor of the test surfaces drawn on
  // the ground, the site editor, the picker of a site or block to edit, or the drawing bar of the distant features, the first that applies. Picking on the surroundings comes
  // before them all.
  const groundTool = ground.editorTool;
  const groundEditor = groundTool === null ? null : (scene: ViewerScene) => (
    <SiteEditor scene={scene} origin={origin} sites={ground.site ? [ground.site] : []} snapSites={[...siteInput.sites, ...contextBlocks.blocks]}
                tool={groundTool} level={ground.site ? ground.site.points[0][2] : siteLevel} newSiteName={ground.newName} onFinishDrawing={ground.finishDrawing}
                onChangeSite={(_, site) => ground.change(site)} onClose={ground.close} onDrawHole={ground.startHole}
                onUndo={ground.undo} onRedo={ground.redo} canUndo={ground.canUndo} canRedo={ground.canRedo} refusal={ground.refusal} flatElevation />
  );
  const sceneTool = baseImageTool.aligner ?? blockEditor ?? (inputsToolsOpen ? groundEditor ?? siteEditor ?? sitePicker : null)
    ?? (viewFeaturesEditor.bar === null ? null : () => viewFeaturesEditor.bar);
  const removeSurfaceSet: RemoveInputFile = async (role, fileName, dropTargetPicks) => {
    const problem = await removeFile(role, fileName, dropTargetPicks);
    if (dropTargetPicks === true && problem === null) viewFeaturePicks.refresh();
    return problem;
  };
  const criteriaTargeting = (fileName: string) => criteria.criteria.filter((entry) => (entry.view_target_files ?? []).includes(fileName)).map((entry) => entry.name);
  const testSurfacesBox = (
    <>
    <SurfaceSetsBox files={files.test_surfaces} onAddFiles={addFiles} onRemoveFile={removeSurfaceSet} targetedBy={criteriaTargeting} disabledReason={inputsDisabledReason}
                    drawingProblems={testSurfacesMesh.drawingProblems} onPickFromSurroundings={(hasContext || maxVolume !== null) && props.mode === "inputs" ? surfacePicking.startPicking : undefined}
                    onRenameSet={surfacePicking.renameSet} onEditPicks={(fileName) => { void surfacePicking.editPicks(fileName); }}
                    onDraw={props.mode === "inputs" ? () => startGround({ kind: "draw" }) : undefined}
                    onEditOutline={props.mode === "inputs" ? (fileName) => startGround({ kind: "edit", file: fileName }) : undefined} />
    {inspectPrompt.prompt(files.test_surfaces)}
    </>
  );
  // North set from the image: the stored turn stays as it is, so the image does not move and only its shown Rotate becomes 0
  const useImageNorth = () => {
    if (baseImage.alignment === null) return;
    sharedForm.dispatch({ type: "values_changed", values: { north_deg: northSettingFromImage(baseImage.alignment) } });
  };
  const inputsSectionContent: Record<InputsSection, ReactNode> = {
    // The messages of the shared settings' save that name no setting are shown here and in the Settings window: a change made in
    // either can bring them (the location or the weather file wanted, a setting of another criterion).
    location: (
      <SettingsStep form={form} stepErrors={sharedForm.form.stepErrors} onChange={locationGroup.onChange} disabledReason={inputsDisabledReason}
                    inputRoles={inputRolesWithFiles} withoutInputs="disabled" settingShown={isInLocationGroup}
                    groupLeads={{ Location: <><div data-setting={WEATHER_SETTING}>{locationGroup.lead}</div>{locationGroup.citySearch}</> }} fieldExtras={locationGroup.fieldExtras} />
    ),
    site: (
      <InputsStep files={files} inputsBounds={inputsBounds} onAddFiles={addFiles} testSurfacesBox={testSurfacesBox}
                  onRemoveFile={removeFile} disabledReason={inputsDisabledReason} maxVolumeNote={carvedByNote(project.carving_chain ?? [])}
                  maxVolumeBox={maxVolumeBox} maxVolumeFooter={maxVolumeFooter} removedFiles={removedFiles}
                  contextExtraAction={drawBlockButton} contextFooter={contextBlocksList}
                  drawingProblems={{ max_volume: maxVolumeMesh.drawingProblems, context: contextMesh.drawingProblems, terrain: terrainMesh.drawingProblems }} />
    ),
    base_image: (
      <BaseImageBox state={baseImage} northDeg={northDegrees} disabledReason={inputsDisabledReason} activeTool={baseImageTool.kind}
                    onStartTool={baseImageTool.start} onUseImageNorth={useImageNorth} />
    ),
    distant_features: <ViewFeaturesPane {...viewFeaturesEditor.pane} criteria={criteria.criteria} />,
  };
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
                        weatherDropZone={criterionOn && modeLacksWeatherInput ? weatherBox : null} inputRoles={inputRolesWithFiles}
                        coldPeriod={coldPeriod} hemisphere={hemisphereOfLatitude(siteLocation?.latitude ?? null)}
                        weatherChangeNotice={weatherChangeSuggestionNow === null ? null : { suggestion: weatherChangeSuggestionNow, onDismiss: endWeatherChangeNotice }}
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

  // The sections of Inputs, each with its mark and summary as Envelope's steps have; none waits for anything.
  const inputsExtras: InputsExtras = {
    site: { location: siteLocation, place: hasWeatherFile ? weather.location : null },
    baseImageName: baseImage.info?.file_name ?? null,
    featureCount: viewFeatures.features.length,
  };
  const inputsSections: AccordionStep<InputsSection>[] = INPUTS_SECTIONS.map((section) => ({
    name: section,
    title: messages.inputsSectionTitles[section],
    summary: inputsSectionSummary(section, viewState, inputsExtras),
    mark: inputsSectionMark(section, viewState, inputsExtras),
    notUsableYet: null,
    content: inputsSectionContent[section],
  }));

  const pinnedActions: Partial<Record<StepName, ReactNode>> = resultSteps.pinnedAction;
  const openStepUsable = openStep !== null && stepNotUsableYet(openStep, viewState) === null;
  const openStepAction = openStep !== null && openStepUsable ? (pinnedActions[openStep] ?? null) : null;
  // A save that failed without field errors leaves the form showing values the service did not store: said whichever step is open.
  const saveFailureText = saveFailureTextOf(form.saveFailure);
  const saveFailureNotice = saveFailureText === null ? null : <SaveFailureNotice text={saveFailureText} onSaveAgain={() => void flushSave()} />;
  // Under Inputs' sections: a failed save, said whichever section is open, and the way into the check of the geometry (the orientation
  // of the test surfaces), which gives the view the whole window.
  const inputsPinnedAction = (
    <>
      {saveFailureNotice}
      {props.onGoToInspect !== undefined && (
        <button ref={checkGeometryButton} type="button" className="secondary-button" onClick={props.onGoToInspect}>{messages.checkGeometry}</button>
      )}
    </>
  );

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
  const setupWay = usesSites ? "sites" : maxVolumeChosen ? "mesh" : null;
  const closeSetup = () => {
    setSetupOpen(false);
    props.onSetupClosed?.();
  };
  const setupDialog = setupOpen && !navigation.settingsOpen && (
    <ProjectSetupDialog way={setupWay} hasLocation={hasLocation} disabledReason={inputsDisabledReason}
                        location={(
                          <SettingsStep form={form} stepErrors={NO_STEP_ERRORS} onChange={locationGroup.onChange} disabledReason={inputsDisabledReason}
                                        settingShown={isInLocationGroup} groupLeads={{ Location: <>{locationGroup.lead}{locationGroup.citySearch}</> }} fieldExtras={locationGroup.fieldExtras} />
                        )}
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
    <LastRemovalContext.Provider value={lastRemoval}>
    <SurfaceSetPointingContext.Provider value={pointSurfaceSet}>
    <SettingToFocusContext.Provider value={navigation.settingToFocus}>
    <div className="workspace">
      {settingsButtonElement}
      {settingsDialog}
      {setupDialog}
      {worldMapDialog}
      {importDialog}
      <aside ref={inputsPanel} className="workspace-panel inputs-panel" aria-label={messages.workspaceModes.inputs} hidden={props.mode !== "inputs"}
             onScrollCapture={navigation.keepInputsScroll}>
        {inputChangesNotice}
        <StepAccordion steps={inputsSections} openStep={navigation.inputsSection} onOpenStep={navigation.openInputsSection} pinnedAction={inputsPinnedAction} />
      </aside>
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
                    pointedSet={pointedSet} pointedShape={pointedShape} onSurfaceSetPointed={pointSurfaceSet}
                    sunStudy={sunStudy.view} sunTool={sunTool} viewBand={viewBand} requestViewBand={bandOffered ? () => setViewBandRequested(true) : null}
                    viewBandNote={bandNeedsVolume ? messages.backdropDistantFeaturesNeedVolume : null} viewTargets={targetsDrawn}
                    criteria={active.map(({ id, name, colour }) => ({ id, name, colour }))} context={contextGeometry} terrain={terrainMesh.geometry} sunPath={sunPath}
                    baseImage={baseImage.layer} baseImageAlignment={baseImagePlaced} baseImageOpacity={baseImage.opacity} onBaseImageOpacityChange={baseImage.setOpacity}
                    hemisphere={sceneSphere} northDegrees={northDegrees} framingRequest={framingRequest} localOrigin={origin} mode={form.mode}
                    analysisCurrent={(ownStages ?? shownStages).preprocessing === "current"} runProgress={resultSteps.viewer.runProgress} inspect={inspectView}
                    {...view}
                    sceneTool={surfacePicking.pickerTool ?? sceneTool} painting={viewFeaturesEditor.painting} />
      </section>
    </div>
    </SettingToFocusContext.Provider>
    </SurfaceSetPointingContext.Provider>
    </LastRemovalContext.Provider>
  );
}
