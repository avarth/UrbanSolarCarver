// The cutoff line on a carving's histogram of voxel scores (CarvingStep, ScoreHistogram). In Sun hours the cutoff is the criterion's own
// setting: the line can be moved, previews the share of the volume a cutoff keeps, worked out from the score points, and sets the cutoff
// when it is let go. In the weighted modes the line is a mark at the last carving's cutoff. This hook holds where the line stands, whether
// that is a preview, and what is said of it.
import { useMemo, useState } from "react";
import type { RunSummary } from "../api_client/client";
import { formatNumber, formattedNumber, withUnit } from "../format_numbers";
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import { messages } from "../messages";
import type { FormState } from "../settings_form/form_state";
import { cutoffStep, keptShareAt, rankScorePoints, roundedToStep } from "./cutoff_preview";
import { cutoffSettings, cutoffTheFormSets, thresholdSettingsKey } from "./threshold_settings";

type CarvingSummary = NonNullable<RunSummary["carving"]>;

/** A cutoff let go on the histogram: drawn until the carving it starts comes back, while the form holds the settings before it or those it set. */
interface ReleasedCutoff {
  cutoff: number;
  settingsKeys: string[];
}

interface CutoffOnHistogramInputs {
  form: FormState;
  /** The carving shown; null before one, when there is no line. */
  summary: CarvingSummary | null;
  /** The scores the histogram draws, which say what a cutoff keeps; null for a criterion without a histogram (Views) and before they are read. */
  scores: Float32Array | null;
  /** The end of the cutoff's range, which decides how a cutoff is rounded; null before the scores are read. */
  highestScore: number | null;
  scoreUnit: string;
  /** The cutoff is the criterion's own setting (Sun hours): the line stands where the setting is, and letting it go sets it. */
  cutoffIsSet: boolean;
  /** A cutoff moved on the slider or typed in the field and not handed on yet; null without one. */
  heldCutoff: number | null;
  /** The form's threshold settings differ from those of the carving shown, or a run is replacing it. */
  formDiffersFromCarving: boolean;
  /** Whether threshold settings handed on earlier are still on their way to the form (they may wait behind a run in progress). */
  earlierSettingsOnTheirWay: () => boolean;
  /** Hands on the settings of a cutoff let go on the line: to the form, and to a run with auto-update on. */
  onRelease: (values: Record<string, unknown>) => void;
}

export interface CutoffOnHistogram {
  /** Where the line stands; null without a carving. */
  shown: number | null;
  /** The line is not at the last carving's cutoff. */
  isPreview: boolean;
  /** What a preview keeps, said under the histogram; null while the line is at the carving's cutoff or the scores cannot say. */
  previewNote: string | null;
  /** While the line is dragged, the number it stands for, rounded as the slider rounds it, for the control of the rule; null otherwise. */
  draggedNumber: number | null;
  /** The scores can say what a cutoff keeps, which a move of the line needs. */
  canPreview: boolean;
  /** A cutoff with what it keeps, as the line's handle reads to a screen reader. */
  valueText: (cutoff: number) => string;
  /** The line is at *cutoff* while it is dragged. */
  move: (cutoff: number) => void;
  /** The line was let go at *cutoff*. */
  release: (cutoff: number) => void;
}

/**
 * Where the cutoff line stands. In Sun hours, the first of these that there is: the cutoff the line is dragged to; the one moved on the
 * slider or typed and not handed on yet; the one let go and on its way to a run; the one the form holds since the carving shown (dimmed,
 * or a change not stored yet); the last carving's. Any but the last is a preview. In the other modes it is the last carving's.
 */
export function useCutoffOnHistogram({ form, summary, scores, highestScore, scoreUnit, cutoffIsSet, heldCutoff, formDiffersFromCarving, earlierSettingsOnTheirWay,
                                       onRelease }: CutoffOnHistogramInputs): CutoffOnHistogram {
  const [draggedCutoff, setDraggedCutoff] = useState<number | null>(null);
  const [released, setReleased] = useState<ReleasedCutoff | null>(null);
  // A new carving has come back: the cutoff let go is the carving's now, or was replaced
  useChangedDuringRender(summary, () => setReleased(null));
  const ranked = useMemo(() => (scores !== null ? rankScorePoints(scores) : null), [scores]);

  const settingsKey = thresholdSettingsKey(form.userValues);
  const releasedCutoff = released !== null && released.settingsKeys.includes(settingsKey) ? released.cutoff : null;
  const formCutoff = cutoffIsSet && formDiffersFromCarving ? cutoffTheFormSets(form) : null;
  const shown = summary === null ? null : draggedCutoff ?? heldCutoff ?? releasedCutoff ?? formCutoff ?? summary.threshold_value;
  const isPreview = summary !== null && shown !== summary.threshold_value;
  const cutoffText = (cutoff: number) => withUnit(formattedNumber(cutoff), scoreUnit);
  const keptText = (cutoff: number) => formatNumber(keptShareAt(ranked!, cutoff) * 100, messages.units.percent);
  const previewNote = isPreview && ranked !== null && shown !== null ? messages.cutoffPreview(cutoffText(shown), keptText(shown)) : null;

  const release = (cutoff: number) => {
    setDraggedCutoff(null);
    if (ranked === null) return;
    const values = cutoffSettings(cutoff, highestScore ?? 0);
    const settingsKeyAfter = thresholdSettingsKey({ ...form.userValues, ...values });
    // Let go at the form's cutoff: nothing to run, unless another cutoff is on its way to the form. Then this one is handed on too, so
    // that it replaces the one that waits and the carving ends where the line stands (as a number typed back does, useHeldNumber).
    if (settingsKeyAfter === settingsKey && !earlierSettingsOnTheirWay()) return;
    setReleased({ cutoff, settingsKeys: [settingsKey, settingsKeyAfter] });
    onRelease(values);
  };

  return {
    shown, isPreview, previewNote,
    draggedNumber: draggedCutoff === null ? null : roundedToStep(draggedCutoff, cutoffStep(highestScore ?? 0)),
    canPreview: ranked !== null,
    valueText: (cutoff) => messages.cutoffHandleValue(cutoffText(cutoff), keptText(cutoff)),
    move: setDraggedCutoff,
    release,
  };
}
