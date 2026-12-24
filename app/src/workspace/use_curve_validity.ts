// Whether the performance curve of the selected criterion's last carving still holds for the preview of another performance (CarvingStep). It is
// a curve over the cuts, so it stays right while only the criterion's own performance to keep or cutoff changes, stored or not, running or not; anything
// else the carving reads makes it another curve: the analysis, what the earlier criteria left, the base height, the other carving settings.
// The stage status says that a carving is out of date but not why. So the page notes what a carving was made with when its summary comes
// while the service calls it current, and compares it with what holds now. Without such a note (a project opened with its carving out of
// date), or once something happened that the note cannot answer for, the reason is not known and the curve does not hold.
// The same note says whether the criteria before the selected one are those its carving was made after (earlierAsCarved), which the Volume
// row of a criterion without a performance needs: the run summary lists the criteria that are on now, not those a carving followed.
import { useMemo, useState } from "react";
import type { RunSummary } from "../api_client/client";
import { criterionOfKey, stageOfKey, stageRunState, type RunRecord } from "../common/run_state";
import { THRESHOLD_SETTINGS } from "../criteria/CarvingStep";
import type { EarlierCriteria } from "../criteria/criteria_state";
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import { inKeyOrder, shownValue, type FormState } from "../settings_form/form_state";
import { settingsForStep } from "../settings_form/presentation";
import type { StageState } from "../stages";

/** What a carving was made with, as the page knew it when its summary came. */
interface CarvingNote {
  /** The carving's numbers, as text: the note is of these and no others. */
  carving: string;
  /** The stored carving settings other than the performance or the cutoff, and those of the performance or the cutoff. */
  otherSettings: string;
  thresholdSettings: string;
  earlierIds: readonly string[];
  baseHeights: string;
  /** The run (RunRecord.serial) the page had followed last when the note was made; null: none. */
  afterRun: number | null;
}

export interface CurveValiditySource {
  criterionId: string | undefined;
  form: FormState;
  /** The run summary shown and the selected criterion's carving in it. */
  summary: RunSummary | null;
  carving: RunSummary["carving"];
  record: RunRecord | null;
  /** The selected criterion's own stages, as shown. */
  stages: Record<"preprocessing" | "thresholding", StageState>;
  carvingDimmed: boolean;
  earlierCriteria: EarlierCriteria;
  /** The base heights of the project as text; null while they are not read yet. */
  baseHeights: string | null;
}

/** The settings *names* with *values*, the defaults filled in, as one text. */
function settingsKey(form: FormState, names: readonly string[], values: Record<string, unknown>): string {
  const withValues = { ...form, userValues: values };
  return JSON.stringify(names.map((name) => inKeyOrder(shownValue(withValues, name) ?? null)));
}

/** The carving settings of the form's mode other than the performance or the cutoff (the slope limit, the smoothing). */
function otherCarvingSettings(mode: string): string[] {
  return settingsForStep("carving", mode, null).flatMap((group) => [...group.essential, ...group.folded]).map((view) => view.name)
    .filter((name) => !(THRESHOLD_SETTINGS as readonly string[]).includes(name));
}

/** Whether a run since the note of criterion *id* has a stage that changes what its carving received: its analysis, or any stage of an earlier criterion. */
function runChangedWhatItReceived(run: RunRecord, id: string, note: CarvingNote): boolean {
  return run.serial !== note.afterRun && run.state.order.some((key) => {
    const criterion = criterionOfKey(key);
    return (criterion !== null && note.earlierIds.includes(criterion)) || (stageOfKey(key) === "preprocessing" && (criterion === null || criterion === id));
  });
}

/** What the page knows of the carving shown for the selected criterion. */
export interface CarvingValidity {
  /** Its performance curve holds for the preview of another performance. */
  curveHolds: boolean;
  /**
   * The criteria before the selected one are those its carving was made after, in the same order: the run summary's list is then the
   * chain as it was carved, and its first criterion's voxels are this carving's maximum volume. False once one before it was switched off,
   * removed or moved, and while the page cannot tell (a project opened with this carving out of date).
   */
  earlierAsCarved: boolean;
}

export function useCurveValidity(source: CurveValiditySource): CarvingValidity {
  const { criterionId, form, summary, carving, record, stages, earlierCriteria, baseHeights } = source;
  // By criterion, so the note of one stays while another is selected.
  const [notes, setNotes] = useState<Readonly<Record<string, CarvingNote>>>({});
  // The run the page was following when the summary shown came, as far as it was then.
  const [recordAtSummary, setRecordAtSummary] = useState<RunRecord | null>(null);
  useChangedDuringRender(summary, () => setRecordAtSummary(record));

  const carvingText = useMemo(() => JSON.stringify(carving), [carving]);
  const id = criterionId ?? "";
  const otherNames = otherCarvingSettings(form.mode);
  const storedOtherSettings = settingsKey(form, otherNames, form.stored.values), storedThresholdSettings = settingsKey(form, THRESHOLD_SETTINGS, form.stored.values);
  const note = notes[id];
  const run = record === null || record.refusal !== null ? null : record;

  const runCarvesIt = run !== null && stageRunState(run.state, "thresholding", criterionId) !== null;
  const summaryIsOfRun = run !== null && recordAtSummary?.serial === run.serial && stageRunState(recordAtSummary.state, "thresholding", criterionId) === "done";
  const receivedUnchanged = stages.preprocessing === "current" && earlierCriteria.everyCarvingCurrent;
  const noteIsOfCarving = note !== undefined && note.carving === carvingText;
  const receivesTheSame = receivedUnchanged && noteIsOfCarving && note.earlierIds.join() === earlierCriteria.ids.join() && note.baseHeights === baseHeights;

  // A new note: the service calls the carving current, and the summary is not one from before a run that carved it again.
  const canNote = carving !== null && baseHeights !== null && !source.carvingDimmed && receivedUnchanged && (!runCarvesIt || summaryIsOfRun);
  const noteIsNeeded = !noteIsOfCarving || (summaryIsOfRun && note.afterRun !== run.serial);
  // A note dropped: a run since changed what the carving received (it may have ended before it carved this criterion again), or the carving is
  // out of date though everything noted is as it was, which something the page did not see explains.
  const runUnderWay = run !== null && run.state.final === null;
  const outOfDateUnexplained = receivesTheSame && source.carvingDimmed && stages.thresholding === "out_of_date" && !runUnderWay && !form.pendingSave
    && note.otherSettings === storedOtherSettings && note.thresholdSettings === storedThresholdSettings;
  const isDropped = (noted: string) => (noted === id && outOfDateUnexplained) || (run !== null && runChangedWhatItReceived(run, noted, notes[noted]));
  if (canNote && noteIsNeeded) {
    setNotes({ ...notes, [id]: {
      carving: carvingText, otherSettings: storedOtherSettings, thresholdSettings: storedThresholdSettings, earlierIds: earlierCriteria.ids, baseHeights,
      afterRun: run?.serial ?? null,
    } });
  } else if (Object.keys(notes).some(isDropped)) {
    setNotes(Object.fromEntries(Object.entries(notes).filter(([noted]) => !isDropped(noted))));
  }

  const noteStands = noteIsOfCarving && !isDropped(id);
  return {
    curveHolds: receivesTheSame && noteStands && note.otherSettings === settingsKey(form, otherNames, form.userValues),
    earlierAsCarved: noteStands && note.earlierIds.join() === earlierCriteria.ids.join(),
  };
}
