// Where the user is in an open project, and where each link leads.
//
// Links and the reasons of a run lead to a step of Envelope, a section of
// Inputs, the project settings window or another mode. A link often hides the
// panel that it lies in. The keyboard focus then moves to the place that the
// link names, so that it does not fall back to the start of the page.
import { useEffect, useEffectEvent, useRef, useState, type RefObject, type UIEvent } from "react";
import type { WorkspaceMode } from "../common/WorkspaceModeSwitch";
import { firstCriteriaShows } from "../criteria/criteria_shows";
import type { CriteriaShows } from "../criteria/CriteriaStep";
import type { InputsSection, SettingPlace, StepName } from "../stages";
import { useKeptScroll } from "./use_kept_scroll";
import { useSettingToFocus, type SettingToFocus } from "./use_setting_to_focus";

/** The open steps and sections, which App keeps while a project is renamed. */
export interface WorkspaceSteps {
  /** Null while every step is closed. */
  open: StepName | null;
  /** Step whose layers the 3D view shows: the last one opened. */
  view: StepName;
  /** Absent until the Criteria step first opens. */
  criteria?: { shows: CriteriaShows; criterionId: string };
  /** Null while every section is closed. The Site section if absent. */
  inputsOpen?: InputsSection | null;
}

interface NavigationOptions {
  mode: WorkspaceMode;
  startSteps?: WorkspaceSteps;
  onStepsChange?: (steps: WorkspaceSteps) => void;
  selectedCriterionId: string;
  criterionCount: number;
  criterionKeys: ReadonlySet<string>;
  onGoToInputs: () => void;
  onGoToEnvelope?: () => void;
  onGoToDevelop: () => void;
  onGoToOutputs: () => void;
}

/** Elements of the page that the links search or focus. */
export interface WorkspaceElements {
  inputsPanel: RefObject<HTMLElement | null>;
  envelopePanel: RefObject<HTMLElement | null>;
  developPanel: RefObject<HTMLElement | null>;
  outputsPanel: RefObject<HTMLElement | null>;
  outputsTitle: RefObject<HTMLHeadingElement | null>;
  checkGeometryButton: RefObject<HTMLButtonElement | null>;
  settingsButton: RefObject<HTMLButtonElement | null>;
  settingsContent: RefObject<HTMLDivElement | null>;
}

export interface Navigation extends SettingToFocus {
  openStep: StepName | null;
  viewStep: StepName;
  /** Opens a step of Envelope, or closes the open one if null. */
  openTheStep: (step: StepName | null) => void;
  inputsSection: InputsSection | null;
  openInputsSection: (section: InputsSection | null) => void;
  /** Whether the Criteria step shows the list or one criterion's editor. */
  criteriaShows: CriteriaShows;
  showInCriteria: (shows: CriteriaShows) => void;
  settingsOpen: boolean;
  openSettings: () => void;
  closeSettings: () => void;

  goToInputs: (section: InputsSection) => void;
  /** Goes to the box of the maximum volume, to add the first file. */
  goToAddFiles: () => void;
  goToDistantFeatures: () => void;
  goToOutputs: () => void;
  goBackFromCheck: () => void;
  /** Goes to the place where a setting is changed. */
  openPlace: (place: SettingPlace) => void;

  /** Scroll handlers that keep the scroll of a panel while it is hidden. */
  keepInputsScroll: (event: UIEvent) => void;
  keepEnvelopeScroll: (event: UIEvent) => void;
}

export function useNavigation(options: NavigationOptions): { navigation: Navigation; elements: WorkspaceElements } {
  const { mode, startSteps, selectedCriterionId, criterionCount, criterionKeys } = options;
  const [openStep, setOpenStep] = useState<StepName | null>(startSteps?.open ?? "criteria");
  const [viewStep, setViewStep] = useState<StepName>(startSteps?.view ?? "criteria");
  const [inputsSection, openInputsSection] = useState<InputsSection | null>(startSteps?.inputsOpen === undefined ? "site" : startSteps.inputsOpen);
  // Null until the Criteria step first opens. The number of criteria then
  // decides, and later changes of that number do not.
  const [criteriaShows, showInCriteria] = useState<CriteriaShows | null>(startSteps?.criteria?.shows ?? null);
  if (openStep === "criteria" && criteriaShows === null) showInCriteria(firstCriteriaShows(criterionCount));
  const reportSteps = useEffectEvent((steps: WorkspaceSteps) => options.onStepsChange?.(steps));
  useEffect(() => reportSteps({
    open: openStep, view: viewStep, ...(criteriaShows === null ? {} : { criteria: { shows: criteriaShows, criterionId: selectedCriterionId } }),
    inputsOpen: inputsSection,
  }), [openStep, viewStep, criteriaShows, selectedCriterionId, inputsSection]);

  const inputsPanel = useRef<HTMLElement>(null);
  const envelopePanel = useRef<HTMLElement>(null);
  const developPanel = useRef<HTMLElement>(null);
  const outputsPanel = useRef<HTMLElement>(null);
  const settingsButton = useRef<HTMLButtonElement>(null);
  const settingsContent = useRef<HTMLDivElement>(null);
  const keepEnvelopeScroll = useKeptScroll(envelopePanel, mode === "design");
  const keepInputsScroll = useKeptScroll(inputsPanel, mode === "inputs");

  const openTheStep = (step: StepName | null) => {
    setOpenStep(step);
    if (step !== null) setViewStep(step);
  };
  const goToInputs = (section: InputsSection) => {
    options.onGoToInputs();
    openInputsSection(section);
  };

  const [settingsOpen, setSettingsOpen] = useState(false);
  const openSettings = () => setSettingsOpen(true);
  const closeSettings = () => {
    setSettingsOpen(false);
    settingsButton.current?.focus();
  };

  // Each count goes up when a link asks for the focus. The effect then runs
  // after the render that shows the panel.
  const outputsTitle = useRef<HTMLHeadingElement>(null);
  const [outputsTitleRequest, setOutputsTitleRequest] = useState(0);
  const goToOutputs = () => {
    options.onGoToOutputs();
    setOutputsTitleRequest((count) => count + 1);
  };
  useEffect(() => {
    if (outputsTitleRequest > 0) outputsTitle.current?.focus();
  }, [outputsTitleRequest]);

  const [featuresRequest, setFeaturesRequest] = useState(0);
  const goToDistantFeatures = () => {
    goToInputs("distant_features");
    setFeaturesRequest((count) => count + 1);
  };
  useEffect(() => {
    if (featuresRequest === 0) return;
    const section = inputsPanel.current?.querySelector(".view-features-section");
    (section?.querySelector<HTMLElement>(".feature-row[aria-current=true]") ?? section?.querySelector<HTMLElement>("[data-add-feature]"))?.focus();
  }, [featuresRequest]);

  const [addFilesRequest, setAddFilesRequest] = useState(0);
  const goToAddFiles = () => {
    goToInputs("site");
    setAddFilesRequest((count) => count + 1);
  };
  useEffect(() => {
    if (addFilesRequest > 0) inputsPanel.current?.querySelector<HTMLButtonElement>(".inputs-step .input-add")?.focus();
  }, [addFilesRequest]);

  // Leaving the check may first ask about unsaved turns. The focus therefore
  // waits until the mode is Inputs, and not only for the next render.
  const checkGeometryButton = useRef<HTMLButtonElement>(null);
  const isBackFromCheck = useRef(false);
  const goBackFromCheck = () => {
    isBackFromCheck.current = true;
    options.onGoToInputs();
  };
  useEffect(() => {
    if (mode !== "inputs" || !isBackFromCheck.current) return;
    isBackFromCheck.current = false;
    checkGeometryButton.current?.focus();
  }, [mode]);

  const openPlace = (place: SettingPlace) => {
    if (place === "project_settings") openSettings();
    else if (place === "inputs") goToInputs("location");
    else if (place === "outputs") options.onGoToOutputs();
    else if (place === "develop") options.onGoToDevelop();
    else {
      // The steps are in Envelope, and the link may be in another mode.
      if (mode !== "design") options.onGoToEnvelope?.();
      openTheStep(place);
    }
  };

  const settingToFocus = useSettingToFocus({
    panel: envelopePanel, inputsPanel, developPanel, outputsPanel, settingsContent, criterionKeys, showCriterionEditor: () => showInCriteria("editor"),
    openProjectSettings: openSettings, openInputs: () => goToInputs("location"), openOutputs: options.onGoToOutputs, openDevelop: options.onGoToDevelop,
  });

  return {
    navigation: {
      ...settingToFocus, openStep, viewStep, openTheStep, inputsSection, openInputsSection,
      criteriaShows: criteriaShows ?? firstCriteriaShows(criterionCount), showInCriteria, settingsOpen, openSettings, closeSettings,
      goToInputs, goToAddFiles, goToDistantFeatures, goToOutputs, goBackFromCheck, openPlace, keepInputsScroll, keepEnvelopeScroll,
    },
    elements: { inputsPanel, envelopePanel, developPanel, outputsPanel, outputsTitle, checkGeometryButton, settingsButton, settingsContent },
  };
}
