// A criterion's carving rule (UX 5.5, 11; once the Carving step, now in the criterion's panel, CriterionPanel). A weighted criterion but
// Views has one setting, the performance to keep: a number field and, once it has been carved, what the carving gives with a chart of
// performance against volume, on which the setting can be moved (PerformanceToKeep). A view criterion has its two rules at the top, Whole
// view, which it opens on, and Share of the view with its share in %. Sun hours has Shade allowed per voxel in m²·h, the angle rule a
// message. Then the histogram with its cutoff line (not in a view criterion, whose rules are not a cutoff on the scores), and the other
// carving settings folded last. Whole view has no control in the main view: the height from which test points are counted is first in the
// fold, 0 (every test point) by default, and a height above 0 is said in one line under the rule, with a Change that opens the fold at it.
// What the carving removed is on the criterion's card (cardResultLine).
// With the project's "Update the carving as I change its settings" on (Settings > Carving, kept in project.json), letting go of a
// slider, of the setting on the chart, of the line on the histogram or leaving the number field reruns the carving, as does a change of
// another carving setting (a switch or a choice at once, a number field when the user leaves it, a slider when it is let go); off, Update
// carving in the pinned bar or on the view's Out of date stamp does.
// The line on the histogram can be dragged in Sun hours, whose setting is a cutoff: it previews the share of the volume a cutoff keeps,
// worked out from the score points, and sets the cutoff. For the other modes it shows the last carving's cutoff.
// When the analysis is out of date the results of the last carving are shown dimmed, the controls disabled, with a line that says so (Run
// analysis is in the bar pinned under the Criteria step).
import { useEffect, useEffectEvent, useId, useMemo, useRef, useState, type FocusEvent, type FormEvent, type KeyboardEvent, type PointerEvent } from "react";
import type { PerformanceSummary, RunSummary, ViewCellsSummary, ViewTargetsSummary } from "../api_client/client";
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import { messages } from "../messages";
import { shownValue, type FormState } from "../settings_form/form_state";
import { fromDisplayValue, settingsForStep, settingView, thresholdIsShadowToleratedIn, toDisplayValue, type SettingView } from "../settings_form/presentation";
import { defaultTextOf, fieldErrorOf, WarningIcon } from "../settings_form/SettingField";
import { SettingGroup } from "../settings_form/SettingGroup";
import { SettingTooltip } from "../settings_form/SettingTooltip";
import { NumberInput, type NumberRange } from "../settings_form/widgets/NumberInput";
import type { ThresholdSpec } from "../settings_form/widgets/ThresholdRule";
import type { ScorePoints } from "../viewer/score_points_decoder";
import { cutoffStep, keptShareAt, rankScorePoints, roundedToStep } from "./cutoff_preview";
import { formatNumber, formatPercent, formattedNumber, groupedDigits, withUnit } from "../format_numbers";
import { askedShareText, figuresAtPerformance, PERCENT_STEP, percentOf, performanceRange, pointsByVolume } from "./performance_curve";
import { PerformanceResults } from "./PerformanceResults";
import { ScoreHistogram } from "./ScoreHistogram";
import { ViewKeptResults } from "./ViewKeptResults";
import "../theme/panels.css";

type CarvingSummary = NonNullable<RunSummary["carving"]>;
/** The two rules a view criterion offers: Whole view and Share of the view. */
type ViewRule = "view_from_height" | "view_kept";

const AUTO_UPDATE_STORAGE_PREFIX = "usc.autoUpdate.";
const CARVING_GROUP = "How much to carve";
const VIEW_MODE = "view";
const VIEW_RULES: readonly ViewRule[] = ["view_from_height", "view_kept"];
// The settings that decide the cutoff: the rule (and its value), the performance to keep, the view kept and the height.
export const THRESHOLD_SETTINGS = ["threshold", "performance_kept", "view_kept", "view_from_height_m"] as const;
const PERFORMANCE_SETTING = "performance_kept";
const COUNTED_FROM_SETTING = "view_from_height_m";
// The settings of a view criterion's two rules: Whole view's height and Share of the view's share.
const VIEW_RULE_SETTINGS = ["view_from_height_m", "view_kept"] as const;
// A height's slider moves in steps of one metre.
const HEIGHT_STEP = 1;
// Keys that move a range input; letting go of one is letting go of the slider.
const SLIDER_KEYS = new Set(["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "PageUp", "PageDown"]);

export function autoUpdateStorageKey(project: string): string {
  return `${AUTO_UPDATE_STORAGE_PREFIX}${project}`;
}

/** The choice an earlier version kept in this browser for the project (true or false); null when none was kept. It is moved into the
 *  project once (project.json carving_updates_itself), then forgotten here. */
export function browserAutoUpdateChoice(project: string): boolean | null {
  try {
    const choice = window.localStorage.getItem(autoUpdateStorageKey(project));
    return choice === null ? null : choice !== "off";
  } catch {
    return null;
  }
}

export function forgetBrowserAutoUpdateChoice(project: string): void {
  try {
    window.localStorage.removeItem(autoUpdateStorageKey(project));
  } catch {
    // storage is blocked: nothing was kept
  }
}

/**
 * Carries the auto-update choice of a project to its new name (*to*), or drops it (*to* null) for a project deleted or reset
 * to its example. Without storage there is nothing to carry.
 */
export function moveAutoUpdateChoice(from: string, to: string | null): void {
  try {
    const choice = window.localStorage.getItem(autoUpdateStorageKey(from));
    window.localStorage.removeItem(autoUpdateStorageKey(from));
    if (to !== null && choice !== null) window.localStorage.setItem(autoUpdateStorageKey(to), choice);
  } catch {
    // storage is blocked: no choice was kept
  }
}

/** The setting that carves in *mode*: Shade allowed per voxel (threshold), Performance to keep (performance_kept), a view criterion's share (view_kept), or none. */
export function thresholdControlOf(mode: string): SettingView | null {
  return settingsForStep("carving", mode).find((group) => group.title === CARVING_GROUP)?.essential[0] ?? null;
}

/**
 * The rule a view criterion carves by: an unset threshold, or the method view_from_height, is Whole view. Null for a rule its config names
 * that this step does not offer (it then shows neither rule chosen, and says so), and in the other modes.
 */
export function viewRuleOf(form: FormState): ViewRule | null {
  if (form.mode !== VIEW_MODE) return null;
  const method = (shownValue(form, "threshold") as ThresholdSpec | null)?.method ?? "view_from_height";
  return method === "view_from_height" || method === "view_kept" ? method : null;
}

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
 * The control of the carving rule at the top of a mode other than those with a performance to keep: Shade allowed per voxel (Sun hours), the
 * share of Share of the view; null for the angle rule, for Whole view, whose height is in the fold (countedFromControlOf), and for a view
 * criterion whose config holds a rule the app does not offer.
 */
function ruleControlOf(form: FormState): SettingView | null {
  const control = thresholdControlOf(form.mode);
  if (control === null || control.name === "threshold") return control;
  return viewRuleOf(form) === "view_kept" ? control : null;
}

/** The height from which test points are counted, drawn first in the fold under Whole view; null under another rule or mode. */
export function countedFromControlOf(form: FormState): SettingView | null {
  return viewRuleOf(form) === "view_from_height" ? settingView(COUNTED_FROM_SETTING, form.mode) : null;
}

/**
 * The height (m) from which a view criterion on Whole view counts its test points: the number moved or typed in the fold and not handed
 * on yet (*heldHeight*), else the form's; null when it counts every test point (0) or is not on Whole view.
 */
export function countedFromHeightOf(form: FormState, heldHeight: number | null): number | null {
  if (countedFromControlOf(form) === null) return null;
  const stored = shownValue(form, COUNTED_FROM_SETTING);
  const height = heldHeight ?? (typeof stored === "number" ? stored : 0);
  return height > 0 ? height : null;
}

/** How high a view criterion's test points reach: the top above the lowest (m) and the elevation of the lowest in the model. */
export type TestPointHeights = Pick<ViewCellsSummary, "points_top_m" | "points_lowest_z">;

/**
 * The heights of a view criterion's test points from its last analysis: in its view cells when it looks at distant features, in its
 * targets summary when it looks at targets (a run reports one of the two); null before an analysis.
 */
export function testPointHeightsOf(cells: ViewCellsSummary | null | undefined, targets: ViewTargetsSummary | null | undefined): TestPointHeights | null {
  return cells ?? targets ?? null;
}

/** The help of the height, naming the elevation of the lowest test point in the model when the analysis reported it. */
function countedFromHelp(view: SettingView, lowestZ: number | null | undefined): string {
  return lowestZ == null ? view.help
    : view.help.replace(messages.countedFromDatum, messages.countedFromDatumAt(withUnit(formattedNumber(lowestZ), messages.units.metres)));
}

/**
 * The settings of one of a view criterion's rules at a value in the engine's units (metres, a share from 0 to 1): the rule's method and
 * value, and the setting of the other rule and carve_fraction unset, as the engine warns about a setting its rule does not read.
 */
function viewRuleSettings(rule: ViewRule, value: unknown): Record<string, unknown> {
  return rule === "view_from_height"
    ? { threshold: { method: "view_from_height" }, view_from_height_m: value, view_kept: null, carve_fraction: null }
    : { threshold: { method: "view_kept" }, view_kept: value, view_from_height_m: null, carve_fraction: null };
}

/** The number the threshold control shows: the cutoff (0 when unset, as the engine applies it), the height in m, or the view kept in %. */
function thresholdControlNumber(form: FormState, view: SettingView): number {
  if (view.name === "threshold") return cutoffTheFormSets(form);
  const shown = toDisplayValue(view.name, shownValue(form, view.name));
  return typeof shown === "number" ? shown : 0;
}

/** The settings a number of the threshold control stands for: the cutoff (Shade allowed per voxel), or a view criterion's height or share. */
function thresholdControlValues(view: SettingView, shownNumber: number): Record<string, unknown> {
  if (view.name === "threshold") return { threshold: { method: "cutoff", value: shownNumber } };
  return viewRuleSettings(view.name === "view_from_height_m" ? "view_from_height" : "view_kept", fromDisplayValue(view.name, shownNumber));
}

/** The settings of a performance to keep, given in %: the threshold unset, so the engine carves by it. */
function performanceSettings(percent: number): Record<string, unknown> {
  return { threshold: null, [PERFORMANCE_SETTING]: fromDisplayValue(PERFORMANCE_SETTING, percent) };
}

/** The cutoff the form sets in Sun hours: Shade allowed per voxel, 0 when unset, as the engine applies it. */
function cutoffTheFormSets(form: FormState): number {
  const spec = shownValue(form, "threshold") as ThresholdSpec | null;
  return spec?.method === "cutoff" && typeof spec.value === "number" ? spec.value : 0;
}

/**
 * The settings of a cutoff let go on the histogram: the cutoff rounded as the slider rounds it. A cutoff reads no carve_fraction, so that
 * is unset, as the engine warns about one that its rule does not read.
 */
function cutoffSettings(cutoff: number, highestScore: number): Record<string, unknown> {
  return { threshold: { method: "cutoff", value: roundedToStep(cutoff, cutoffStep(highestScore)) }, carve_fraction: null };
}

/** The threshold settings of *values* as one text, to tell whether two sets of settings cut the same. */
const thresholdSettingsKey = (values: Record<string, unknown>) => JSON.stringify(THRESHOLD_SETTINGS.map((name) => values[name] ?? null));

interface HeldNumber {
  /** The number moved or typed, until the form holds it; null: the form's stands. */
  number: number | null;
  hold: (number: number | null) => void;
  /** The user is done with *number*: it is handed on, and held until the form has it. */
  handOn: (number: number) => void;
}

/**
 * The number a control holds from the first move or keystroke until the form holds it: handed on (*onHandOn*) when the user lets go of it
 * or leaves the field. *stored* is the number of the form's settings. A number handed on reaches the form only when its run is next (it may
 * wait behind a run in progress), so going back to the stored number is handed on too while an earlier one is still on its way: it
 * replaces the waiting one, and the run uses the number the user is at.
 */
function useHeldNumber(stored: number | null, onHandOn: (number: number) => void): HeldNumber {
  const [heldNumber, setHeldNumber] = useState<number | null>(null);
  // The number last handed on to run, or the stored number once the form holds a number, however it got there.
  const lastNumberHandedOn = useRef(stored);
  useChangedDuringRender(stored, () => {
    if (heldNumber === stored) setHeldNumber(null);
  });
  useEffect(() => {
    lastNumberHandedOn.current = stored;
  }, [stored]);
  const handOn = (number: number) => {
    const earlierNumberOnItsWay = lastNumberHandedOn.current !== stored;
    if (number !== stored || earlierNumberOnItsWay) {
      lastNumberHandedOn.current = number;
      onHandOn(number);
    }
    setHeldNumber(number === stored ? null : number);
  };
  return { number: heldNumber, hold: setHeldNumber, handOn };
}

interface ThresholdFieldProps {
  view: SettingView;
  form: FormState;
  /** The number the form's settings stand for (thresholdControlNumber); null: none, and the field is empty. */
  storedNumber: number | null;
  /** The number the field shows: held, previewed or stored. */
  shownNumber: number | null;
  held: HeldNumber;
  /** The tooltip's text, where it is not the setting's help (the height names the elevation of its datum). */
  help?: string;
  disabled: boolean;
  /** The analysis is out of date: the control is disabled unless it holds an error, which stays open to be fixed. */
  lockedUnlessError?: boolean;
  range: NumberRange;
  /** The slider beside the field: its ends, its step and where it stands; absent, there is none. */
  slider?: { low: number; high: number; step: number; value: number; onMove: (value: number) => void };
  /** The highest score, named at the slider's end (Shade allowed per voxel). */
  highestScore?: number;
  /** A number was typed, or null when the field of a setting without one was emptied. */
  onNumber: (shownNumber: number | null) => void;
}

/** The number field of the threshold with its label, its slider where it has one, and the message of a number refused. */
function ThresholdField({ view, form, storedNumber, shownNumber, held, help = view.help, disabled: disabledOtherwise, lockedUnlessError = false, range, slider,
                          highestScore, onNumber }: ThresholdFieldProps) {
  const inputId = useId();
  const labelId = `${inputId}-label`;
  const errorId = `${inputId}-error`;
  // A number refused in the field (above 100 % for a share, below 0) is said under it and never handed on.
  const [refusedInput, setRefusedInput] = useState<string | null>(null);
  const error = refusedInput ?? fieldErrorOf(form, view);
  const disabled = disabledOtherwise || (lockedUnlessError && fieldErrorOf(form, view) === undefined);
  const commit = () => {
    if (held.number === null) return;
    // A number refused in the field is not run; the field already went back to the number before it.
    if (refusedInput === null) held.handOn(held.number);
    else if (held.number === storedNumber) held.hold(null);
  };
  const describedBy = error === undefined ? undefined : errorId;
  return (
    <div className="setting-field threshold-control" data-setting={view.name} data-input-id={inputId}>
      <div className="setting-label-row">
        <label id={labelId} htmlFor={inputId} className="setting-label">{view.label}</label>
        <SettingTooltip settingLabel={view.label} help={help} configName={view.name}
                        defaultText={defaultTextOf(view, form, thresholdIsShadowToleratedIn(form.mode))} />
      </div>
      <div className="setting-control">
        {slider !== undefined && (
          <input type="range" className="setting-range" min={slider.low} max={slider.high} step={slider.step}
                 value={slider.value} aria-labelledby={labelId} aria-describedby={describedBy} disabled={disabled}
                 onChange={(event) => slider.onMove(Number(event.target.value))} onPointerUp={commit}
                 onKeyUp={(event) => { if (SLIDER_KEYS.has(event.key)) commit(); }} />
        )}
        <span className="threshold-number" onBlur={commit} onKeyDown={(event) => { if (event.key === "Enter") commit(); }}>
          <NumberInput id={inputId} className="setting-number setting-number-short" value={shownNumber} mayBeEmpty={storedNumber === null} {...range}
                       invalid={error !== undefined} describedBy={describedBy} disabled={disabled} onValue={onNumber} onRefused={setRefusedInput} />
        </span>
        <span className="setting-unit">{view.unit}</span>
      </div>
      {highestScore !== undefined && (
        <div className="threshold-slider-ends" aria-hidden="true">
          <span>{messages.sliderLowestEnd}</span>
          <span>{messages.sliderHighestScore(withUnit(formattedNumber(highestScore), view.unit))}</span>
        </div>
      )}
      {error !== undefined && <p id={errorId} className="setting-error"><WarningIcon /><span>{error}</span></p>}
    </div>
  );
}

interface ThresholdControlProps extends Pick<ThresholdFieldProps, "view" | "form" | "help" | "disabled" | "lockedUnlessError"> {
  /** The number the form's settings stand for (thresholdControlNumber). */
  storedNumber: number;
  highestScore: number | null;
  /** The highest test point above the lowest, in m: the top of a height's slider; null before the analysis has run, when the height has none. */
  topHeight: number | null;
  autoUpdate: boolean;
  /** The number the line on the histogram stands for while it is dragged, shown in place of the control's own. */
  previewNumber?: number | null;
  /** The number moved or typed and not handed on yet (auto-update on), or null: the line on the histogram follows it. */
  onHeldNumberChange?: (heldNumber: number | null) => void;
  onChangeValue: (shownNumber: number) => void;
  onCommit: (shownNumber: number) => void;
}

/**
 * The slider and number field of Sun hours' cutoff and of a view criterion's height and share. With auto-update on, the number moved or
 * typed is held here until the user lets go of the slider or leaves the field, then handed on to run; off, it goes to the form at once.
 */
function ThresholdControl({ storedNumber: stored, highestScore, topHeight, autoUpdate, previewNumber = null, onHeldNumberChange, onChangeValue, onCommit,
                            ...field }: ThresholdControlProps) {
  const { view } = field;
  const held = useHeldNumber(stored, onCommit);
  const tellHeldNumber = useEffectEvent((number: number | null) => onHeldNumberChange?.(number));
  useEffect(() => tellHeldNumber(held.number), [held.number]);
  useEffect(() => () => tellHeldNumber(null), []);
  const isCutoff = view.name === "threshold";
  const isHeight = view.name === "view_from_height_m";
  // The view kept is above 0: its slider starts at the lowest share the setting offers.
  const lowest = view.name === "view_kept" && view.slider !== undefined ? Math.round(view.slider.low * 100) : 0;
  const shownNumber = previewNumber ?? held.number ?? stored;
  // A height has no top of its own: its slider ends at the highest test point, which the analysis reports, and without it is a number field.
  const highest = isCutoff ? Math.max(highestScore ?? 0, stored) : isHeight ? (topHeight ?? 0) : 100;
  const hasSlider = !isHeight || topHeight !== null;
  // A height's slider steps by 1 m and its last stop is the highest test point itself, which is rarely a whole number of metres: the
  // slider runs to the next whole metre and that stop stands for the top.
  const sliderEnd = isHeight ? Math.ceil(highest / HEIGHT_STEP) * HEIGHT_STEP : highest;
  const change = (value: number) => (autoUpdate ? held.hold(value) : onChangeValue(value));
  const slider = {
    low: lowest, high: sliderEnd, step: isCutoff ? cutoffStep(highest) : isHeight ? HEIGHT_STEP : 1,
    value: isHeight && shownNumber >= highest ? sliderEnd : Math.min(shownNumber, highest),
    onMove: (value: number) => change(Math.min(value, highest)),
  };
  return (
    <ThresholdField {...field} storedNumber={stored} shownNumber={shownNumber} held={held} range={{ minimum: lowest, maximum: isCutoff || isHeight ? undefined : 100 }}
                    slider={hasSlider ? slider : undefined} highestScore={isCutoff ? highest : undefined} onNumber={(typed) => change(typed!)} />
  );
}

interface PerformanceToKeepProps {
  view: SettingView;
  form: FormState;
  /** What the last carving gives; null before a carving, or where it reported none. */
  performance: PerformanceSummary | null;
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
function PerformanceToKeep({ view, form, performance, curveHolds, formDiffersFromCarving, disabled, analysisOutOfDate, resultsClassName, placeInChain, metricName,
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
  const carvesAtCutoff = (shownValue(form, "threshold") as ThresholdSpec | null)?.method === "cutoff";
  return (
    <>
      <div className="carving-content">
        <ThresholdField view={view} form={form} storedNumber={stored} shownNumber={shownPercent} held={held} disabled={disabled} lockedUnlessError={analysisOutOfDate}
                        range={{ exclusiveMinimum: 0, maximum: 100 }}
                        onNumber={(typed) => held.hold(typed === null ? null : settable(percentOf(typed / 100)))} />
        {carvesAtCutoff && <p className="step-reason">{messages.cutoffFromConfig}</p>}
      </div>
      {performance !== null && (
        <div className={resultsClassName}>
          <PerformanceResults performance={performance} first={placeInChain.first} last={placeInChain.last} metricName={metricName}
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

interface ViewRuleChoiceProps {
  /** Null: the config names another rule, and neither is chosen. */
  rule: ViewRule | null;
  disabled: boolean;
  onChoose: (rule: ViewRule) => void;
}

/** The carving rule of a view criterion (UX 5.5): Whole view or Share of the view, side by side at the top. */
function ViewRuleChoice({ rule, disabled, onChoose }: ViewRuleChoiceProps) {
  const labelId = useId();
  const view = settingView("threshold", VIEW_MODE);
  return (
    <div className="setting-field carving-rule-choice" data-setting="threshold">
      {/* The panel's section is titled Carving rule already: the label names the choice for screen readers. */}
      <span id={labelId} className="setting-label visually-hidden">{view.label}</span>
      <div role="radiogroup" aria-labelledby={labelId} className="carving-rule-options carving-rule-options-view">
        {VIEW_RULES.map((choice) => (
          <label key={choice}>
            <input type="radio" name={labelId} value={choice} checked={rule === choice} disabled={disabled} onChange={() => onChoose(choice)} />
            {messages.carvingRuleChoices[choice]}
          </label>
        ))}
      </div>
      {/* Its "i" beside the two rules, after them in the reading and tab order as on the screen */}
      <SettingTooltip settingLabel={view.label} help={view.help} configName="threshold" defaultText={messages.carvingRuleChoices[VIEW_RULES[0]]} />
    </div>
  );
}

export interface CarvingStepProps {
  form: FormState;
  isWeightedMode: boolean;
  summary: CarvingSummary | null;
  /** How the criterion's regions were cut into cells in the last run (a view criterion); null or absent without one. */
  viewCells?: ViewCellsSummary | null;
  /** The targets and how they were sampled in the last run (a view criterion that looks at targets); null or absent without one. */
  viewTargets?: ViewTargetsSummary | null;
  /** The project's view features, whose colours the run's regions (named by them) are drawn in; absent: none. */
  viewFeatures?: readonly { name: string; colour: string }[];
  /** Whether the criterion is the first and the last of the chain of criteria that are on; absent: it is the only one. */
  placeInChain?: { first: boolean; last: boolean };
  /** The name Simulate gives a check metric, null while the names are not read yet; absent: no names. */
  metricNameOf?: (metric: string) => string | null;
  scorePoints: ScorePoints | null;
  /** The analysis is out of date (preprocessing not current): the carving is locked until it runs again. */
  analysisOutOfDate: boolean;
  /** The carving shown is out of date or being replaced: drawn dimmed. */
  carvingDimmed: boolean;
  /** The performance curve of *summary* holds for another performance: only the performance to keep or the cutoff changed since its carving, or nothing (useCurveValidity). */
  curveHolds: boolean;
  /** The project's choice (Settings > Carving): a change of the carving rule reruns the carving. */
  autoUpdate: boolean;
  /** Why the threshold cannot be changed now (a run other than a carving update, or the analysis out of date); null when it can. */
  thresholdDisabledReason: string | null;
  /** Why the other carving settings cannot be changed now (a run of the project); null when they can. */
  settingsDisabledReason: string | null;
  onChange: (values: Record<string, unknown>) => void;
  /** The threshold settings to apply and run, with auto-update on: the rule, its cutoff, or the performance to keep. */
  onThresholdCommit: (values: Record<string, unknown>) => void;
  /** A carving setting was changed with auto-update on and the user is done with it: the carving reruns with it. */
  onCarvingSettingCommit: () => void;
  /** Whether the reason the controls are disabled is written over them; false where Run analysis says it (the Criteria step's pinned bar). */
  showsDisabledReason?: boolean;
  /** The height moved or typed in the fold under Whole view and not handed on yet, or null: the 3D view cuts the test surfaces at it. */
  onHeldHeightChange?: (heldHeight: number | null) => void;
  /** The criterion shown: the value each view rule last had is remembered per criterion, and a performance not handed on yet is its own. Absent: one criterion. */
  criterionId?: string;
}

interface CountingFromLineProps {
  heightM: number;
  /** The test points counted from that height and those with a view, from results in date with it; null without. */
  counted: { points: number; total: number } | null;
  onChange: () => void;
}

/** Under Whole view with a height above 0: the height in use, never out of sight, with the points counted and a Change that opens the fold at it. */
function CountingFromLine({ heightM, counted, onChange }: CountingFromLineProps) {
  const height = withUnit(formattedNumber(heightM), messages.units.metres);
  return (
    <p className="step-reason counting-from-line">
      <span>{counted === null ? messages.countingFrom(height) : messages.countingFromOf(height, groupedDigits(counted.points), groupedDigits(counted.total))}</span>
      {" "}
      <button type="button" className="link-button" aria-label={messages.changeCountedFromName} onClick={onChange}>{messages.changeCountedFrom}</button>
    </p>
  );
}

/** A cutoff let go on the histogram: drawn until the carving it starts comes back, while the form holds the settings before it or those it set. */
interface ReleasedCutoff {
  cutoff: number;
  settingsKeys: string[];
}

export function CarvingStep(props: CarvingStepProps) {
  const { form, summary, scorePoints, analysisOutOfDate, autoUpdate, isWeightedMode } = props;
  const settingChangedSinceCommit = useRef(false);
  const [draggedCutoff, setDraggedCutoff] = useState<number | null>(null);
  const [heldControlNumber, setHeldControlNumber] = useState<number | null>(null);
  const [released, setReleased] = useState<ReleasedCutoff | null>(null);
  // Change beside the height in use opens the fold and moves the focus to the height's field.
  const [unfoldRequest, setUnfoldRequest] = useState(0);
  const carvingSettings = useRef<HTMLDivElement>(null);
  // The value each rule of a view criterion last had, by criterion and setting ("criterion/view_kept"). Choosing a rule unsets the
  // other rule's setting (the engine warns about a setting its rule does not read), so without this, Share and back to Whole view
  // would start the height again at 0. Kept while the project is open, not saved.
  const lastViewRuleValues = useRef(new Map<string, unknown>());
  useChangedDuringRender(summary, () => setReleased(null));
  const comparedScores = scorePoints?.comparedScores ?? null;
  const kept = scorePoints?.kept ?? null;
  // A view criterion's rules are not a cutoff on the scores: it draws no histogram and has no cut to preview.
  const hasHistogram = form.mode !== VIEW_MODE;
  const ranked = useMemo(() => (hasHistogram && comparedScores !== null ? rankScorePoints(comparedScores) : null), [hasHistogram, comparedScores]);
  const scoreUnit = scorePoints?.header.score_unit ?? "";
  // The end of the Shade allowed per voxel slider: the highest score the cutoff is compared with, above which a cutoff carves nothing more;
  // the highest raw score until a carving has run on this analysis.
  const highestScore = scorePoints?.header.compared_score_max ?? scorePoints?.header.score_max ?? null;
  const thresholdView = thresholdControlOf(form.mode);
  // The weighted modes but Views set the performance to keep, and their carving reports what it gives.
  const performanceControl = isWeightedMode && form.mode !== VIEW_MODE ? thresholdView : null;
  const viewRule = viewRuleOf(form);
  const ruleControl = ruleControlOf(form);
  const countedFromControl = countedFromControlOf(form);
  const groups = settingsForStep("carving", form.mode).map((group) => ({
    // The control of the rule is not drawn again in the fold, nor is the threshold. A view criterion's height is drawn by this step first in
    // the fold under Whole view (with the slider the analysis gives it) and not under Share of the view, and its score smoothing does not
    // apply to Whole view.
    ...group, essential: [], folded: group.folded.filter((view) => view.name !== "threshold" && view.name !== COUNTED_FROM_SETTING
      && !(viewRule === "view_from_height" && view.name === "score_smoothing")),
    foldLabel: messages.moreSettingsOfGroup[group.title as keyof typeof messages.moreSettingsOfGroup] ?? group.foldLabel,
  }));
  const thresholdDisabled = props.thresholdDisabledReason !== null;
  // A region of the run has the colour of the feature that has its name now; one the project no longer has has none. A run that
  // looks at targets lists its targets there, which are no features: none takes a colour, even one named like a feature.
  const looksAtTargets = summary?.view?.looks_at === "targets";
  const regionColours = new Map(looksAtTargets ? [] : (props.viewFeatures ?? []).map((feature) => [feature.name, feature.colour]));
  const colourOfRegion = (name: string) => regionColours.get(name);
  // While the analysis is out of date the carving settings wait for Run analysis, except one with an error, which stays open to
  // be fixed (SettingGroup fieldsWithErrorEditable); a change there is saved but runs nothing.
  const settingsDisabled = analysisOutOfDate || props.settingsDisabledReason !== null;
  const fieldsWithErrorEditable = analysisOutOfDate && props.settingsDisabledReason === null;
  // The angle rule has no threshold, so nothing updates on its own there: Update carving runs it.
  const autoUpdating = autoUpdate && thresholdView !== null;
  const applyThreshold = (values: Record<string, unknown>) => (autoUpdating ? props.onThresholdCommit(values) : props.onChange(values));
  // Every change goes to the form at once; with auto-update on the run follows when the user is done with the field, so typing
  // "45" saves and runs 45, not 4 (a run disables the settings and would take the focus away mid-number).
  const changeCarvingSetting = (values: Record<string, unknown>) => {
    props.onChange(values);
    if (autoUpdating) settingChangedSinceCommit.current = true;
  };
  const commitCarvingSetting = () => {
    if (!settingChangedSinceCommit.current) return;
    settingChangedSinceCommit.current = false;
    if (!analysisOutOfDate) props.onCarvingSettingCommit();
  };
  const isNumberField = (target: EventTarget) => target instanceof HTMLInputElement && target.type === "text" && target.hasAttribute("inputmode");
  const commitChoice = (event: FormEvent) => {
    const target = event.target;
    if (target instanceof HTMLSelectElement || (target instanceof HTMLInputElement && (target.type === "checkbox" || target.type === "radio"))) commitCarvingSetting();
  };
  // A slider runs once the user lets it go, or after a key moved it, as the threshold slider does: not on every step of a drag.
  // Leaving it runs a move not run yet (a drag let go outside the window).
  const isSlider = (target: EventTarget) => target instanceof HTMLInputElement && target.type === "range";
  const commitNumberOnLeave = (event: FocusEvent) => { if (isNumberField(event.target) || isSlider(event.target)) commitCarvingSetting(); };
  const commitNumberOnEnter = (event: KeyboardEvent) => { if (event.key === "Enter" && isNumberField(event.target)) commitCarvingSetting(); };
  const commitSliderOnRelease = (event: PointerEvent) => { if (isSlider(event.target)) commitCarvingSetting(); };
  const commitSliderAfterKey = (event: KeyboardEvent) => { if (SLIDER_KEYS.has(event.key) && isSlider(event.target)) commitCarvingSetting(); };
  const disabledReason = analysisOutOfDate ? null : (props.thresholdDisabledReason ?? props.settingsDisabledReason);
  const resultsClassName = props.carvingDimmed || analysisOutOfDate ? "carving-content carving-content-dimmed" : "carving-content";
  const thresholdLocked = thresholdDisabled || analysisOutOfDate;

  // The cutoff on the histogram. In Sun hours: dragged, moved on the slider or typed and not handed on yet, let go and on its way to a run,
  // set in the form since the carving shown (dimmed, or a change not stored yet), or the last carving's. Any but the last is a preview. In
  // the other modes it is the last carving's.
  const cutoffIsSet = thresholdView?.name === "threshold";
  const heldCutoff = cutoffIsSet ? heldControlNumber : null;
  const settingsKey = thresholdSettingsKey(form.userValues);
  const formDiffersFromCarving = props.carvingDimmed || settingsKey !== thresholdSettingsKey(form.stored.values);
  const releasedCutoff = released !== null && released.settingsKeys.includes(settingsKey) ? released.cutoff : null;
  const formCutoff = cutoffIsSet && formDiffersFromCarving ? cutoffTheFormSets(form) : null;
  const shownCutoff = summary === null ? null : draggedCutoff ?? heldCutoff ?? releasedCutoff ?? formCutoff ?? summary.threshold_value;
  const cutoffIsPreview = summary !== null && shownCutoff !== summary.threshold_value;
  const cutoffText = (cutoff: number) => withUnit(formattedNumber(cutoff), scoreUnit);
  const keptText = (cutoff: number) => formatNumber(keptShareAt(ranked!, cutoff) * 100, messages.units.percent);
  const previewNote = cutoffIsPreview && ranked !== null && shownCutoff !== null ? messages.cutoffPreview(cutoffText(shownCutoff), keptText(shownCutoff)) : null;
  const performance = performanceControl === null ? null : summary?.performance ?? null;
  const lacksPerformanceMeasure = performanceControl !== null && performance === null && summary?.performance_measure_missing === true;
  // While the line is dragged, the control of the rule shows the number it stands for.
  const previewNumber = draggedCutoff === null ? null : roundedToStep(draggedCutoff, cutoffStep(highestScore ?? 0));
  const releaseCutoff = (cutoff: number) => {
    setDraggedCutoff(null);
    if (ranked === null) return;
    const values = cutoffSettings(cutoff, highestScore ?? 0);
    const settingsKeyAfter = thresholdSettingsKey({ ...form.userValues, ...values });
    if (settingsKeyAfter === settingsKey) return;          // let go where it started: nothing to run
    setReleased({ cutoff, settingsKeys: [settingsKey, settingsKeyAfter] });
    applyThreshold(values);
  };
  // One of a view criterion's rules starts at the value the form holds for its setting, the setting's default when the rule before it left
  // it unset. Each rule leaves unset what the one it replaces had set and it does not read.
  // A view rule chosen again starts at the value it had when the user left it, unless the form holds a value for its setting.
  const viewRuleKey = (setting: string) => `${props.criterionId ?? ""}/${setting}`;
  const rememberViewRuleValues = () => {
    for (const setting of VIEW_RULE_SETTINGS) {
      const value = form.userValues[setting];
      if (value !== undefined && value !== null) lastViewRuleValues.current.set(viewRuleKey(setting), value);
    }
  };
  const viewRuleStart = (setting: (typeof VIEW_RULE_SETTINGS)[number]) => {
    const held = form.userValues[setting];
    if (held !== undefined && held !== null) return held;
    const remembered = lastViewRuleValues.current.get(viewRuleKey(setting));
    return remembered !== undefined ? remembered : shownValue(form, setting);
  };
  const chooseViewRule = (next: ViewRule) => {
    rememberViewRuleValues();
    applyThreshold(viewRuleSettings(next, viewRuleStart(next === "view_from_height" ? "view_from_height_m" : "view_kept")));
  };
  // Under Whole view: the height the fold's control shows, and the points the results counted from it while they are in date with it.
  const heldHeight = countedFromControl === null ? null : heldControlNumber;
  const countedFromHeight = countedFromHeightOf(form, heldHeight);
  const countedByRun = summary?.view?.counted ?? null;
  const countedInDate = countedByRun != null && countedByRun.from_m === countedFromHeight && !props.carvingDimmed && !analysisOutOfDate
    ? { points: countedByRun.points, total: summary!.view!.points_with_view } : null;
  const tellHeldHeight = useEffectEvent((height: number | null) => props.onHeldHeightChange?.(height));
  useEffect(() => tellHeldHeight(heldHeight), [heldHeight]);
  useEffect(() => () => tellHeldHeight(null), []);
  const focusCountedFrom = useEffectEvent(() => {
    carvingSettings.current?.querySelector<HTMLInputElement>(`[data-setting="${COUNTED_FROM_SETTING}"] input[inputmode]`)?.focus();
  });
  useEffect(() => { if (unfoldRequest > 0) focusCountedFrom(); }, [unfoldRequest]);
  // The height of the highest test point above the lowest, the end of the height's slider; null without one above 0 (no slider).
  const pointHeights = testPointHeightsOf(props.viewCells, props.viewTargets);
  const pointsTop = pointHeights?.points_top_m ?? null;
  const topHeight = pointsTop !== null && pointsTop > 0 ? pointsTop : null;
  const countedFromField = countedFromControl === null ? null : {
    setting: COUNTED_FROM_SETTING,
    holdsAnError: fieldErrorOf(form, countedFromControl) !== undefined,
    content: (
      <ThresholdControl key={countedFromControl.name} view={countedFromControl} form={form} storedNumber={thresholdControlNumber(form, countedFromControl)}
                        highestScore={null} topHeight={topHeight} help={countedFromHelp(countedFromControl, pointHeights?.points_lowest_z)}
                        autoUpdate={autoUpdating} disabled={thresholdDisabled} lockedUnlessError={analysisOutOfDate}
                        onHeldNumberChange={setHeldControlNumber}
                        onChangeValue={(shownNumber) => props.onChange(thresholdControlValues(countedFromControl, shownNumber))}
                        onCommit={(shownNumber) => props.onThresholdCommit(thresholdControlValues(countedFromControl, shownNumber))} />
    ),
  };
  return (
    <div className="carving-step">
      {analysisOutOfDate && (
        <div className="carving-locked">
          <p className="step-reason">{messages.analysisOutOfDate}</p>
        </div>
      )}
      {disabledReason !== null && (props.showsDisabledReason ?? true) && <p className="step-reason">{disabledReason}</p>}
      {/* Only the results of the carving are dimmed (UX 5.5, 6.3); the controls are disabled instead, so their labels, the reasons
          and the messages of settings to fix keep their contrast next to what they explain (UX 12). */}
      {performanceControl !== null ? (
        <PerformanceToKeep key={`${props.criterionId ?? ""}/${form.mode}`} view={performanceControl} form={form} performance={performance} curveHolds={props.curveHolds && !analysisOutOfDate}
                           formDiffersFromCarving={formDiffersFromCarving} disabled={thresholdDisabled} analysisOutOfDate={analysisOutOfDate}
                           resultsClassName={resultsClassName} placeInChain={props.placeInChain ?? { first: true, last: true }}
                           metricName={performance === null ? null : props.metricNameOf?.(performance.metric)} onCommit={applyThreshold} />
      ) : (
        <div className="carving-content">
          {thresholdView === null ? <p className="step-reason">{messages.angleRuleHasNoThreshold}</p> : (
            <>
              {form.mode === VIEW_MODE && <ViewRuleChoice rule={viewRule} disabled={thresholdLocked} onChoose={chooseViewRule} />}
              {countedFromControl !== null ? (countedFromHeight !== null && (
                <CountingFromLine heightM={countedFromHeight} counted={countedInDate} onChange={() => setUnfoldRequest((request) => request + 1)} />
              )) : ruleControl === null ? <p className="step-reason">{messages.viewRuleFromConfig}</p> : (
                <ThresholdControl key={ruleControl.name} view={ruleControl} form={form} storedNumber={thresholdControlNumber(form, ruleControl)}
                                  highestScore={highestScore} topHeight={null} autoUpdate={autoUpdating}
                                  disabled={thresholdDisabled} lockedUnlessError={analysisOutOfDate} previewNumber={previewNumber}
                                  onHeldNumberChange={setHeldControlNumber}
                                  onChangeValue={(shownNumber) => props.onChange(thresholdControlValues(ruleControl, shownNumber))}
                                  onCommit={(shownNumber) => props.onThresholdCommit(thresholdControlValues(ruleControl, shownNumber))} />
              )}
            </>
          )}
        </div>
      )}
      {lacksPerformanceMeasure && <p className="performance-older-analysis">{messages.performanceResults.olderAnalysis}</p>}
      {summary !== null && (
        <div className={resultsClassName}>
          {hasHistogram && thresholdView !== null && comparedScores !== null && kept !== null && shownCutoff !== null && (
            <ScoreHistogram comparedScores={comparedScores} kept={kept} cutoff={shownCutoff} carvingCutoff={summary.threshold_value}
                            cutoffIsPreview={cutoffIsPreview} unit={scoreUnit}
                            axisTitle={messages.scoreOfModeWithUnit(scorePoints?.header.mode ?? form.mode, scoreUnit)}
                            slopeLimitVoxelsRemoved={summary.slope_limit_extra_voxels_removed} previewNote={previewNote}
                            cutoffValueText={(cutoff) => messages.cutoffHandleValue(cutoffText(cutoff), keptText(cutoff))}
                            cutoffDisabled={!cutoffIsSet || thresholdLocked || ranked === null}
                            onCutoffMove={cutoffIsSet ? setDraggedCutoff : undefined} onCutoffRelease={cutoffIsSet ? releaseCutoff : undefined} />
          )}
          {form.mode === VIEW_MODE && summary.view != null && (
            <ViewKeptResults view={summary.view} cells={props.viewCells ?? null} colourOfRegion={colourOfRegion} />
          )}
        </div>
      )}
      <div ref={carvingSettings} className="carving-settings" onChange={commitChoice} onBlur={commitNumberOnLeave} onKeyDown={commitNumberOnEnter}
           onPointerUp={commitSliderOnRelease} onKeyUp={commitSliderAfterKey}>
        {groups.map((group) => (
          <SettingGroup key={group.title} group={group} form={form} onChange={changeCarvingSetting} disabled={settingsDisabled}
                        fieldsWithErrorEditable={fieldsWithErrorEditable} foldLead={group.title === CARVING_GROUP ? countedFromField : null}
                        unfoldRequest={group.title === CARVING_GROUP ? unfoldRequest : 0} />
        ))}
      </div>
    </div>
  );
}
