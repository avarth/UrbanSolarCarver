// How the 3D view shows the layers of the run results (UX 6.3, 8.2): the layers each stage's results are drawn in, which of them are
// dimmed (out of date, being brought up to date by a run, or being fetched again), which are listed as missing after a run that
// stopped before their stage, and which could not be read. Pure functions of the run record, the stage status and the results;
// result_steps.tsx hands what they find to the view.
import { runStages, stageRunState, type RunRecord } from "../common/run_state";
import { messages } from "../messages";
import type { PipelineStage, StageState } from "../stages";
import type { ResultName, RunResults } from "../steps/run_results";
import type { LayerName } from "../viewer/scene";
import { ANALYSIS_OF_CRITERION } from "./result_stages";

/** The layers each stage's results are drawn in (the band of the view features and the targets only while they show what is still seen). */
const LAYERS_OF_STAGE: Record<PipelineStage, LayerName[]> = {
  preprocessing: ["sky_dome"],
  thresholding: ["kept_voxels", "carved_voxels", "carved_by_criterion", "view_features", "view_targets"],
  exporting: ["envelope"],
  massing: ["building_massing", "massing_room", "massing_received", "massing_outside"],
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
