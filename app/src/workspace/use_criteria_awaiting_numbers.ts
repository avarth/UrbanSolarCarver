// The criteria whose cards go on saying Running after the run has thresholded them. A criterion whose thresholding the run has done
// shows its numbers once a run summary asked for since is answered: until then its card says Running, as the summary held before has
// its numbers from before the run. A failed answer ends the wait too.
import { useState } from "react";
import { criterionProgressOf, type RunRecord } from "../common/run_state";

/** *summaryAnswers*: how many run summary requests have been answered so far (useRunResults). */
export function useCriteriaAwaitingNumbers(record: RunRecord | null, summaryAnswers: number): ReadonlySet<string> {
  // For the run followed (its serial), the count of answers at the moment each criterion was seen thresholded.
  const [summaryWhenCarved, setSummaryWhenCarved] = useState<{ serial: number | null; byCriterion: ReadonlyMap<string, number> }>(
    { serial: null, byCriterion: new Map() });
  if (record !== null) {
    const newRun = summaryWhenCarved.serial !== record.serial;
    const carvedNow = Object.entries(criterionProgressOf(record.state))
      .filter(([id, progress]) => progress.thresholding === "done" && (newRun || !summaryWhenCarved.byCriterion.has(id)))
      .map(([id]): [string, number] => [id, summaryAnswers]);
    if (newRun || carvedNow.length > 0) {
      setSummaryWhenCarved({ serial: record.serial, byCriterion: new Map([...(newRun ? [] : summaryWhenCarved.byCriterion), ...carvedNow]) });
    }
  }
  return new Set([...summaryWhenCarved.byCriterion].filter(([, answers]) => answers === summaryAnswers).map(([id]) => id));
}
