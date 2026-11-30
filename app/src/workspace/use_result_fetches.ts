// The results the service holds, fetched again with the stage status when the page may show older ones, and the stages kept dimmed
// while those fetches are under way. After the last threshold value ended without a run (its save was not stored, its run did not
// start, or the service had nothing to run), the run before it is no longer superseded, but its results were not fetched; and "up to
// date" may come to a page that did not follow the run that made the results. The stages stay dimmed until those fetches have ended,
// so results from before are never shown as current.
import { useState } from "react";
import type { PipelineStage, StageState } from "../stages";
import { PIPELINE_STAGES } from "./result_stages";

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

export interface ResultFetches {
  /** Fetches again the results of *stagesToFetch* and asks for the stage status again. */
  showResultsTheServiceHolds: (stagesToFetch: readonly PipelineStage[]) => void;
  /** The stages whose results are being fetched again: their layers are dimmed until the fetches end. */
  stagesBeingFetched: PipelineStage[];
}

export function useResultFetches(reloadResults: (stages: readonly string[]) => Promise<void>, refreshStageStatus: () => void): ResultFetches {
  const [fetchesUnderWay, setFetchesUnderWay] = useState<Partial<Record<PipelineStage, number>>>({});
  const showResultsTheServiceHolds = (stagesToFetch: readonly PipelineStage[]) => {
    const countFetches = (change: number) => setFetchesUnderWay((current) => ({
      ...current, ...Object.fromEntries(stagesToFetch.map((stage) => [stage, (current[stage] ?? 0) + change])),
    }));
    countFetches(1);
    void reloadResults(stagesToFetch).then(() => countFetches(-1));
    refreshStageStatus();
  };
  const stagesBeingFetched = PIPELINE_STAGES.filter((stage) => (fetchesUnderWay[stage] ?? 0) > 0);
  return { showResultsTheServiceHolds, stagesBeingFetched };
}
