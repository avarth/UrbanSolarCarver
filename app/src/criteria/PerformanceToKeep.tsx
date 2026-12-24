// The one setting of a weighted criterion (Daylight, Solar energy, Solar heating, Night cooling), the performance to keep: its number field
// and, once it has been carved, what the carving gives with the chart on which the setting can be moved (PerformanceResults).
import { useState } from "react";
import type { PerformanceSummary } from "../api_client/client";
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import { messages } from "../messages";
import { shownValue, type FormState } from "../settings_form/form_state";
import { fromDisplayValue, type SettingView } from "../settings_form/presentation";
import type { ThresholdSpec } from "../settings_form/widgets/ThresholdRule";
import { roundedToStep } from "./cutoff_preview";
import { formatPercent } from "../format_numbers";
import { askedShareText, figuresAtPerformance, PERCENT_STEP, percentOf, performanceRange, pointsByVolume } from "./performance_curve";
import { PerformanceResults } from "./PerformanceResults";
import { ThresholdField, useHeldNumber } from "./ThresholdField";
import type { VolumeFigures } from "./volume_figures";
import "../theme/panels.css";

const PERFORMANCE_SETTING = "performance_kept";

/**
 * The performance to keep (0 to 1) that a weighted criterion's form asks for: the setting, or a share the threshold itself gives. Null for
 * a cutoff its config holds.
 */
export function performanceToKeepOf(form: FormState): number | null {
  const spec = shownValue(form, "threshold") as ThresholdSpec | null;
  if (spec !== null && spec.method !== PERFORMANCE_SETTING) return null;
  const share = spec?.value ?? shownValue(form, PERFORMANCE_SETTING);
  return typeof share === "number" ? share : null;
}

/**
 * What the step says of a rule the config holds in place of a performance to keep, which a performance set here replaces: a score cutoff,
 * or a rule the engine refuses. Null without one.
 */
function noteOnStoredRule(form: FormState): string | null {
  const stored = shownValue(form, "threshold") as ThresholdSpec | string | number | null | undefined;
  if (stored === null || stored === undefined) return null;
  // A config file may write the rule alone: its name, or a number for a cutoff.
  const method = typeof stored === "number" ? "cutoff" : typeof stored === "string" ? stored : stored.method;
  if (method === PERFORMANCE_SETTING) return null;
  return method === "cutoff" ? messages.cutoffFromConfig : messages.ruleNotUsable;
}

/** The settings of a performance to keep, given in %: the threshold unset, so the engine carves by it. */
function performanceSettings(percent: number): Record<string, unknown> {
  return { threshold: null, [PERFORMANCE_SETTING]: fromDisplayValue(PERFORMANCE_SETTING, percent) };
}

interface PerformanceToKeepProps {
  view: SettingView;
  form: FormState;
  /** What the last carving gives; null before a carving, or where it reported none. */
  performance: PerformanceSummary | null;
  /** The volume the last carving leaves, from the run summary's voxel counts; null while they are not known. */
  volume: VolumeFigures | null;
  /** Its curve holds for another performance (useCurveValidity) and the analysis is up to date. */
  curveHolds: boolean;
  /** The form's settings differ from those of the carving shown, or a run is replacing it. */
  formDiffersFromCarving: boolean;
  disabled: boolean;
  analysisOutOfDate: boolean;
  resultsClassName: string;
  placeInChain: { first: boolean; last: boolean };
  metricName: string | null | undefined;
  /** The settings of a performance the user is done with: typed and the field left, or moved on the chart and let go. */
  onCommit: (values: Record<string, unknown>) => void;
}

/**
 * The one setting of a weighted criterion, the performance to keep, in a number field and as a handle on the chart of the last carving. Both
 * show the share moved or typed, held until the form has it, else the form's. While that is not the carving's the chart shows it on the
 * curve, and a line gives the performance and the volume there where the curve still holds.
 */
export function PerformanceToKeep({ view, form, performance, volume, curveHolds, formDiffersFromCarving, disabled, analysisOutOfDate, resultsClassName, placeInChain, metricName,
                                    onCommit }: PerformanceToKeepProps) {
  const formShare = performanceToKeepOf(form);
  const stored = formShare === null ? null : percentOf(formShare);
  // The share last handed on, until new results come: a carving that was asked no share cannot tell that the form's is not its own.
  const [handedOn, setHandedOn] = useState<number | null>(null);
  useChangedDuringRender(performance, () => setHandedOn(null));
  const held = useHeldNumber(stored, (percent) => {
    setHandedOn(percent);
    onCommit(performanceSettings(percent));
  });
  const shownPercent = held.number ?? stored;
  const asked = performance?.asked == null ? null : percentOf(performance.asked);
  const differsFromCarving = asked !== null ? shownPercent !== asked : held.number !== null || formDiffersFromCarving || handedOn === stored;
  const previewShare = performance === null || shownPercent === null || !differsFromCarving ? null : shownPercent / 100;

  const points = performance === null ? [] : pointsByVolume(performance);
  // The setting is a tenth of a percent at least: 0 keeps nothing, and the engine refuses it.
  const settable = (percent: number) => Math.max(PERCENT_STEP, percent);
  // A share on the chart is rounded, but not past an end of the curve, where it would ask for more than a cut gives, or for a cut where the
  // least carving is enough.
  const percentOnChart = (share: number) => {
    const { least, most } = performanceRange(points);
    const percent = percentOf(share);
    const passes = (end: number) => share <= end && percent / 100 > end;
    return settable(passes(least) || passes(most) ? roundedToStep(percent - PERCENT_STEP, PERCENT_STEP) : percent);
  };
  const curve = performance?.curve ?? null;
  const previewFiguresHold = curveHolds && curve !== null && curve.points.length >= 2 && curve.includes_slope_limit;
  const preview = previewShare !== null && previewFiguresHold ? figuresAtPerformance(points, previewShare) : null;
  const storedRuleNote = noteOnStoredRule(form);
  return (
    <>
      <div className="carving-content">
        <ThresholdField view={view} form={form} storedNumber={stored} shownNumber={shownPercent} held={held} disabled={disabled} lockedUnlessError={analysisOutOfDate}
                        range={{ exclusiveMinimum: 0, maximum: 100 }}
                        onNumber={(typed) => held.hold(typed === null ? null : settable(percentOf(typed / 100)))} />
        {storedRuleNote !== null && <p className="step-reason">{storedRuleNote}</p>}
      </div>
      {performance !== null && (
        <div className={resultsClassName}>
          <PerformanceResults performance={performance} volume={volume} first={placeInChain.first} last={placeInChain.last} metricName={metricName}
                              previewShare={previewShare} previewFiguresHold={previewFiguresHold} chartDisabled={disabled || analysisOutOfDate}
                              onMove={(share) => held.hold(percentOnChart(share))} onRelease={(share) => held.handOn(percentOnChart(share))} />
          {preview !== null && (
            <p className="performance-preview-note">{messages.performancePreview(askedShareText(preview.performance), formatPercent(preview.volume * 100))}</p>
          )}
        </div>
      )}
    </>
  );
}
