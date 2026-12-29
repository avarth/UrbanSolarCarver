// What the 3D view shows in each mode of the workspace.
//
// Each mode has one function here, and the function gives the complete answer
// for that mode. What is the same in every mode goes from ProjectWorkspace to
// the 3D pane directly.
import type { ReactNode } from "react";
import type { WorkspaceMode } from "../common/WorkspaceModeSwitch";
import { messages } from "../messages";
import type { StudyViewHook } from "../simulate/use_study_view";
import type { StepName } from "../stages";
import type { MaxVolumeAppearance } from "../viewer/layers";
import type { LayerName } from "../viewer/scene";
import type { StudyView } from "../viewer/study_values";
import type { ViewerPaneProps, ViewerResults } from "../viewer_overlays/viewer_pane_types";
import type { ResultsInView } from "./result_steps";
import {
  LAYERS_SHOWN_IN_INPUTS, LAYERS_SHOWN_IN_INSPECT, LAYERS_SHOWN_IN_OUTPUTS, LAYERS_SHOWN_IN_SIMULATE, LAYERS_SHOWN_IN_STEP, layersShownInDevelop,
} from "./workspace_layers";

/**
 * The props of the 3D pane that depend on the mode.
 *
 * ViewerPaneProps describes each one. Many are optional there. All are required
 * here, so a mode that leaves one out does not compile.
 */
export interface ViewOfMode {
  shownByDefault: readonly LayerName[];
  maxVolumeAppearance: MaxVolumeAppearance;
  centreContent: ReactNode;
  overlayContent: ViewerPaneProps["overlayContent"];
  results: ViewerResults;
  dimmedLayers: readonly LayerName[];
  missingLayers: readonly LayerName[];
  missingLayerNotes: Partial<Record<LayerName, string>>;
  testSurfacesCut: { groupId: string; z: number } | null;
  massingLegend: boolean;
  envelopeSeeThrough: boolean;
  study: StudyView | null;
  studyOutOfDate: boolean;
  /** Undefined for the sky dome of the analysis, which the pane names itself. */
  skyDomeTitle: string | undefined;
  skyDomeChoiceRemembered: boolean;
  outOfDateNote: string;
  stampAction: ReactNode;
}

/** What the functions of the modes choose from. */
export interface ViewSources {
  /** Results of the runs, with the layers that are dimmed or missing. */
  results: ResultsInView;
  /** Step of Envelope whose layers show. */
  step: StepName;
  /** Whether the project has a criterion to show. */
  hasCriterion: boolean;
  /** Shown in the middle of the view while the project has no geometry. */
  emptyView: ReactNode;
  /** Button on the "Out of date" stamp in Envelope. */
  stampAction: ReactNode;
  studyView: Pick<StudyViewHook, "geometry" | "view" | "studyOutOfDate" | "skyDome" | "skyDomeTitle" | "skyDomeMissing">;
  /** The studies, drawn over the view in Simulate. */
  simulateOverlay: ViewerPaneProps["overlayContent"];
  /** The panel of the check of the geometry. */
  inspectOverlay: ReactNode;
  /** The project report. Null while it is closed. */
  outputsOverlay: ReactNode;
}

const NO_STUDY = { study: null, studyOutOfDate: false, envelopeSeeThrough: false, skyDomeTitle: undefined } as const;

function resultsOfDesign({ results, dimmedLayers, missingLayers, missingLayerNotes }: ResultsInView) {
  return { results, dimmedLayers, missingLayers, missingLayerNotes };
}

function viewOfInputs({ results, emptyView }: ViewSources): ViewOfMode {
  return {
    ...resultsOfDesign(results),
    ...NO_STUDY,
    shownByDefault: LAYERS_SHOWN_IN_INPUTS,
    maxVolumeAppearance: "solid",
    centreContent: emptyView,
    // The run report belongs to Envelope. Here it would cover the drawing
    // tools.
    overlayContent: null,
    testSurfacesCut: null,
    massingLegend: false,
    skyDomeChoiceRemembered: false,
    outOfDateNote: messages.viewerStampOutOfDateNotes.design,
    stampAction: null,
  };
}

function viewOfEnvelope({ results, step, hasCriterion, emptyView, stampAction }: ViewSources): ViewOfMode {
  return {
    ...resultsOfDesign(results),
    ...NO_STUDY,
    shownByDefault: LAYERS_SHOWN_IN_STEP[step],
    maxVolumeAppearance: "ghost",
    centreContent: emptyView,
    overlayContent: results.overlayContent,
    // The cut belongs to the carving rule, so every other mode draws the test
    // surfaces whole.
    testSurfacesCut: hasCriterion ? results.testSurfacesCut : null,
    massingLegend: false,
    skyDomeChoiceRemembered: true,
    outOfDateNote: messages.viewerStampOutOfDateNotes.design,
    stampAction,
  };
}

function viewOfDevelop({ results }: ViewSources): ViewOfMode {
  return {
    // The dimmed layers come with the results, so a massing that is out of
    // date is drawn dimmed.
    ...resultsOfDesign(results),
    ...NO_STUDY,
    shownByDefault: layersShownInDevelop(results.results.massing !== null),
    maxVolumeAppearance: "ghost",
    centreContent: null,
    overlayContent: null,
    testSurfacesCut: null,
    massingLegend: true,
    skyDomeChoiceRemembered: false,
    outOfDateNote: messages.viewerStampOutOfDateNotes.develop,
    stampAction: null,
  };
}

/**
 * Return the view of the selected study.
 *
 * The study's values are drawn on the geometry that the study puts on the site.
 * The sky dome is the study's own. Only the study can be out of date here.
 */
function viewOfSimulate({ results, studyView, simulateOverlay }: ViewSources): ViewOfMode {
  return {
    shownByDefault: LAYERS_SHOWN_IN_SIMULATE[studyView.geometry],
    maxVolumeAppearance: studyView.geometry === "none" ? "ghost" : "solid",
    centreContent: null,
    overlayContent: simulateOverlay,
    results: { ...results.results, skyDome: studyView.skyDome },
    dimmedLayers: studyView.studyOutOfDate ? ["sky_dome"] : [],
    missingLayers: studyView.skyDomeMissing ? ["sky_dome"] : [],
    missingLayerNotes: { sky_dome: messages.studySkyDomeNeedsRun },
    testSurfacesCut: null,
    massingLegend: false,
    envelopeSeeThrough: studyView.geometry === "envelope",
    study: studyView.view,
    studyOutOfDate: studyView.studyOutOfDate,
    skyDomeTitle: studyView.skyDomeTitle,
    skyDomeChoiceRemembered: false,
    outOfDateNote: messages.viewerStampOutOfDateNotes.simulate,
    stampAction: null,
  };
}

function viewOfInspect({ results, inspectOverlay }: ViewSources): ViewOfMode {
  return {
    ...resultsOfDesign(results),
    ...NO_STUDY,
    shownByDefault: LAYERS_SHOWN_IN_INSPECT,
    maxVolumeAppearance: "ghost",
    centreContent: null,
    overlayContent: inspectOverlay,
    dimmedLayers: [],
    testSurfacesCut: null,
    massingLegend: false,
    skyDomeChoiceRemembered: false,
    outOfDateNote: messages.viewerStampOutOfDateNotes.design,
    stampAction: null,
  };
}

function viewOfOutputs({ results, outputsOverlay }: ViewSources): ViewOfMode {
  return {
    ...resultsOfDesign(results),
    ...NO_STUDY,
    shownByDefault: LAYERS_SHOWN_IN_OUTPUTS,
    maxVolumeAppearance: "ghost",
    centreContent: null,
    overlayContent: outputsOverlay,
    testSurfacesCut: null,
    massingLegend: false,
    skyDomeChoiceRemembered: false,
    outOfDateNote: messages.viewerStampOutOfDateNotes.design,
    stampAction: null,
  };
}

const VIEWS: Record<WorkspaceMode, (sources: ViewSources) => ViewOfMode> = {
  inputs: viewOfInputs, design: viewOfEnvelope, develop: viewOfDevelop, simulate: viewOfSimulate, inspect: viewOfInspect, outputs: viewOfOutputs,
};

export function viewOfMode(mode: WorkspaceMode, sources: ViewSources): ViewOfMode {
  return VIEWS[mode](sources);
}
