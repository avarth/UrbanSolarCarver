// Threshold changes with the carving updating by itself (Settings > Carving): each goes through a queue (threshold_queue.ts), one
// carving run at a time, the last value of each criterion next. A run whose value the user left while it ran is marked so
// (RunRecord.isSuperseded): its results are not fetched and the carving stays dimmed until the next value's run, or, when none follows,
// until the results the service holds have been fetched. Each value is saved to the criterion it was given for, with the mode it was
// given in: through the form while that criterion is shown, else straight to it (saveToCriterion); a value of a mode the criterion no
// longer has, or of a criterion gone, is dropped. A carving run starts only while every criterion that is on has a current analysis.
import { useRef, useState } from "react";
import type { RunLoop } from "../common/run_state";
import { thresholdControlOf } from "../criteria/CarvingStep";
import type { CriteriaOfResults } from "../criteria/use_workspace_criteria";
import { analysisDiffersFromStored, type FormState, type SaveOutcome } from "../settings_form/form_state";
import type { PipelineStage } from "../stages";
import { CARVING_STAGES } from "./result_stages";
import { createThresholdUpdateQueue, type ThresholdUpdateQueue } from "./threshold_queue";

/** What the queue reads of the latest render when a value's turn comes (useLatest in useResultSteps). */
export interface ThresholdUpdatesLatest {
  context: Pick<CriteriaOfResults, "saveToCriterion" | "analysisWaitsFor" | "chainOrder"> & {
    /** The selected criterion, whose values go through the form. */
    criterionId?: string;
    form: FormState;
    currentForm: () => FormState;
    changeAndSave: (values: Record<string, unknown>) => Promise<SaveOutcome>;
    runs: RunLoop;
  };
  /** The selected criterion's own analysis is out of date for the settings shown: its carving is locked. */
  analysisOutOfDate: boolean;
  /** Fetches the results the service holds for *stages*, keeping them dimmed until then. */
  showResultsTheServiceHolds: (stages: readonly PipelineStage[]) => void;
}

/** A value of the threshold queue: the threshold settings and the mode they were given in (the queue keys it by criterion). */
interface ThresholdValue {
  values: Record<string, unknown>;
  mode: string;
}

export interface ThresholdUpdates {
  /** Queues *values* of the threshold settings, given in *mode* for the criterion *criterionId*. */
  submitThreshold: (values: Record<string, unknown>, mode: string, criterionId: string) => void;
  /**
   * A change is on its way to a carving run (saved, then the run asked for): the view says Updating from the change on, not Out of
   * date for the moment before the run starts, and nothing offers Update carving meanwhile.
   */
  carvingUpdatePending: boolean;
}

/** *project*: the open project's name, which the runs are started for. */
export function useThresholdUpdates(latest: { readonly current: ThresholdUpdatesLatest }, project: string): ThresholdUpdates {
  /** Every criterion that is on has a current analysis (the selected one's, and the others' by analysisWaitsFor). */
  const carvingRunsNow = () => !latest.current.analysisOutOfDate && (latest.current.context.analysisWaitsFor ?? null) === null;
  /** Whether the save just stored changed what the analysis reads, or the form still shows other analysis settings. */
  const analysisChangedBy = (revisionBefore: number) => {
    const shownForm = latest.current.context.currentForm();
    return shownForm.storedAnalysisRevision !== revisionBefore || analysisDiffersFromStored(shownForm);
  };
  // Made at the first threshold change, not during a render, as its runs read the latest render's context (*latest*).
  const thresholdQueue = useRef<ThresholdUpdateQueue<ThresholdValue> | null>(null);
  const [carvingUpdatePending, setCarvingUpdatePending] = useState(false);
  const queueEnded = () => setCarvingUpdatePending(false);
  const newThresholdQueue = () => createThresholdUpdateQueue<ThresholdValue>(async ({ values, mode }, isSuperseded, criterionId) => {
    const now = latest.current.context;
    if (thresholdControlOf(mode) === null) return false;
    if (criterionId === (now.criterionId ?? "")) {
      if (now.form.mode !== mode || latest.current.analysisOutOfDate) return false;
      const revisionBefore = now.currentForm().storedAnalysisRevision;
      const outcome = await now.changeAndSave(values);
      if (outcome !== "saved" && outcome !== "none") return false;
      // The save stored a mode or an analysis setting a refused save had left in the form: the carving waits for Run analysis.
      if (analysisChangedBy(revisionBefore)) return false;
    } else if (now.saveToCriterion === undefined || !(await now.saveToCriterion(criterionId, mode, values))) {
      return false;
    }
    if (!carvingRunsNow()) return false;
    // The service thresholds again from the first criterion whose carving is not current, this one, and the criteria after it.
    const runOutcome = await now.runs.start(project, CARVING_STAGES, "carving_update", { isSuperseded, chainOrder: latest.current.context.chainOrder });
    return runOutcome !== "up_to_date" && runOutcome !== "not_started";
  }, () => latest.current.showResultsTheServiceHolds(CARVING_STAGES), queueEnded);
  const submitThreshold = (values: Record<string, unknown>, mode: string, criterionId: string) => {
    thresholdQueue.current ??= newThresholdQueue();
    setCarvingUpdatePending(true);
    thresholdQueue.current.submit({ values, mode }, criterionId);
  };
  return { submitThreshold, carvingUpdatePending };
}
