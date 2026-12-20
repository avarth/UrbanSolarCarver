// The one-line summary and the state mark of each step row (UX 4.1), and the summary of the project settings that the Settings
// button's tooltip gives, from what the app knows of the open project.
import type { SiteLocationReply } from "../api_client/client";
import { messages } from "../messages";
import { coordinatesText } from "../settings_form/site_location";
import { formatPercent, formattedNumber, withUnit } from "../format_numbers";
import { plainModeName } from "../modes";
import type { InputsSection, PipelineStage, SettingPlace, StageState, StepMark, StepName } from "../stages";

export interface ProjectViewState {
  maxVolumeFiles: number;
  /** A project whose maximum volume is made from its sites: how many and their plan area; absent or null for one made from files. */
  sites?: { count: number; area: number } | null;
  hasWeatherFile: boolean;
  /** The files of the optional existing surroundings and terrain; absent: none. */
  contextFiles?: number;
  /** The context blocks drawn in the Site section, kept in the project and joined into the context. */
  drawnBlocks?: number;
  terrainFiles?: number;
  /** The mode of the criterion. */
  mode: string;
  /** The only criterion is off (the chain skips it); absent: it is on, or there are several. */
  criterionOff?: boolean;
  northDegrees: number;
  voxelSize: number;
  /**
   * Settings whose last save was refused, by the place that shows them, a step or the project settings window (messages that name
   * no setting count where they are shown).
   */
  settingsToFix: Partial<Record<SettingPlace, number>>;
  stages: Record<PipelineStage, StageState>;
  /** From the run summary of the last carving; null before one. */
  keptPercent: number | null;
  /**
   * With several criteria, those that are on in carving order, each with the share of the volume it kept (from the run summary;
   * null before its carving); absent or null with one criterion.
   */
  criteriaInChain?: { name: string; keptPercent: number | null }[] | null;
  totalFloorArea: number | null;
  storeys: number | null;
}

function inputsSummary(state: ProjectViewState): string {
  if (state.sites) {
    if (state.sites.count === 0) return messages.siteMissing;
    return messages.sitesInputsSummary(state.sites.count, state.sites.area, state.contextFiles ?? 0, (state.terrainFiles ?? 0) > 0, state.drawnBlocks ?? 0);
  }
  if (state.maxVolumeFiles === 0) return messages.maxVolumeMissing;
  return messages.inputsSummary(state.maxVolumeFiles, state.contextFiles ?? 0, (state.terrainFiles ?? 0) > 0, state.drawnBlocks ?? 0);
}

/** The settings to fix in a step, or in the project settings window. */
export const settingsToFixIn = (place: SettingPlace, state: Pick<ProjectViewState, "settingsToFix">) => state.settingsToFix[place] ?? 0;

/** What the project knows of its site's location: the service's account of it (typed or from the weather file), and the weather file's place. */
export interface SiteSummary {
  location: SiteLocationReply | null;
  /** "Thessaloniki, GRC"; null without a weather file or when its LOCATION line has no place. */
  place: string | null;
}

/**
 * The location in Inputs' Location row: typed coordinates, after the listed city they are near when the service names one
 * ("Athens, Greece · 37.98° N, 23.73° E"); the weather file's place; or "Location not set".
 */
function locationSummary({ location, place }: SiteSummary): string {
  if (location === null) return messages.locationNotSet;
  const coordinates = coordinatesText(location.latitude, location.longitude);
  if (location.source === "typed") {
    const near = location.nearest_city ?? null;
    return near === null ? coordinates : messages.locationNamedAfterCity(near.name, near.country, coordinates);
  }
  return messages.locationSummaryFromWeatherFile(place ?? coordinates);
}

/** The project settings in a line, for the Settings button's tooltip: "0.5 m voxels" (the location and north are in Inputs). */
export function projectSettingsSummary(state: Pick<ProjectViewState, "voxelSize">): string {
  return messages.voxelsOfSize(withUnit(formattedNumber(state.voxelSize), "m"));
}

function carvingSummary(state: ProjectViewState): string {
  const carving = state.stages.thresholding;
  if (carving === "out_of_date") return messages.outOfDateSummary;     // with or without the summary of that carving
  if (carving === "missing" || state.keptPercent === null) return messages.notRunYet;
  return messages.keptShare(formatPercent(state.keptPercent));
}

/**
 * One criterion: its mode and its carving, "Solar heating, 56 % kept", "Daylight, Out of date", or "Daylight, Off" while it is off.
 * Several: the ones that are on in order, each with the share it kept, "Daylight 70 %, then Winter sun on facades 80 %", once the
 * carving is current; "All off" when none is on. A criterion the user did not name is called by its mode.
 */
function criteriaSummary(state: ProjectViewState): string {
  const chain = state.criteriaInChain;
  if (chain === undefined || chain === null) {
    return messages.criterionSummary(plainModeName(state.mode), state.criterionOff === true ? messages.criterionOff : carvingSummary(state));
  }
  if (chain.length === 0) return messages.allCriteriaOff;
  if (state.stages.thresholding === "out_of_date") return messages.outOfDateSummary;
  if (state.stages.thresholding === "missing") return messages.notRunYet;
  return chain.map(({ name, keptPercent }) => (keptPercent === null ? name : messages.criterionKeptInChain(name, formatPercent(keptPercent))))
    .reduce((earlier, later) => messages.criteriaThen(earlier, later));
}

/** Whether the envelope is built (UX 4.1): "Envelope built", "Out of date" or "Not built yet". The massing is built in Develop. */
function envelopeAndMassingSummary(state: ProjectViewState): string {
  const { exporting } = state.stages;
  if (exporting === "missing") return messages.notBuiltYet;
  return exporting === "out_of_date" ? messages.outOfDateSummary : messages.envelopePartStates.current;
}

/** "Envelope ready" once the envelope is built, "Out of date" while it is; the massing's files are in Develop. */
/** The summary of a step's row: "Sun hours, 61 % kept", "Not built yet" ... */
export function stepSummary(step: StepName, state: ProjectViewState): string {
  if (settingsToFixIn(step, state) > 0) return messages.settingsToFix(settingsToFixIn(step, state));
  switch (step) {
    case "criteria":
      return criteriaSummary(state);
    case "envelope_and_massing":
      return envelopeAndMassingSummary(state);
  }
}

/** A tick when the step is done, "!" when it has a setting to fix, an empty ring otherwise. */
export function stepMark(step: StepName, state: ProjectViewState): StepMark {
  const { thresholding, exporting } = state.stages;
  if (settingsToFixIn(step, state) > 0) return "error";
  switch (step) {
    case "criteria":
      return thresholding === "current" ? "done" : "none";
    case "envelope_and_massing":
      return exporting === "current" ? "done" : "none";      // the massing is built in Develop
  }
}

/**
 * Why an open step cannot be used yet, or null when it can (UX 4.1: steps are never locked, they explain). Criteria always can:
 * it holds the mode and Run analysis, and says itself that the carving waits for an analysis.
 */
export function stepNotUsableYet(step: StepName, state: ProjectViewState): string | null {
  switch (step) {
    case "envelope_and_massing":
      return state.stages.thresholding === "missing" ? messages.envelopeNeedsAnalysis : null;
    default:
      return null;
  }
}

/** What the rows of Inputs read besides the view state: the site's location, the base image's file and the distant features. */
export interface InputsExtras {
  site: SiteSummary;
  /** The base image's file name; null without one. */
  baseImageName: string | null;
  featureCount: number;
}

/**
 * The summary of a section's row in Inputs: the location, or the count of its settings to fix; "1 volume, 2 context files" for Site;
 * the base image's file name; the count of the distant features. Base image and Distant features say when there is none.
 */
export function inputsSectionSummary(section: InputsSection, state: ProjectViewState, extras: InputsExtras): string {
  switch (section) {
    case "location": {
      const toFix = settingsToFixIn("inputs", state);
      return toFix > 0 ? messages.settingsToFix(toFix) : locationSummary(extras.site);
    }
    case "site":
      return inputsSummary(state);
    case "base_image":
      return extras.baseImageName ?? messages.baseImageNone;
    case "distant_features":
      return extras.featureCount > 0 ? messages.featureCount(extras.featureCount) : messages.distantFeaturesNone;
  }
}

/** A section's mark in Inputs: Location has an error with a setting to fix and is done with a location; Site is done once the
 * maximum volume or a site is there; Base image with an image, Distant features with one feature or more. */
export function inputsSectionMark(section: InputsSection, state: ProjectViewState, extras: InputsExtras): StepMark {
  switch (section) {
    case "location":
      if (settingsToFixIn("inputs", state) > 0) return "error";
      return extras.site.location !== null ? "done" : "none";
    case "site":
      return (state.sites ? state.sites.count : state.maxVolumeFiles) > 0 ? "done" : "none";
    case "base_image":
      return extras.baseImageName !== null ? "done" : "none";
    case "distant_features":
      return extras.featureCount > 0 ? "done" : "none";
  }
}
