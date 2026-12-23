// A criterion's carving rule (UX 5.5, 11; once the Carving step, now in the criterion's panel, CriterionPanel): in the weighted
// modes the carving rule at the top (Manual or Automatic; a view criterion offers Whole view, which it opens on, and Share of the
// view), then the control of the rule (Shade allowed per voxel in m²·h for Sun hours, Carve amount in % under Manual, the share in %,
// a line for Automatic; the angle rule's message), the histogram with its cutoff line (not in a view criterion, whose rules are not a
// cutoff on the scores), and the other carving settings folded last. Whole view has no control in the main view: the height from which
// test points are counted is first in the fold, 0 (every test point) by default, and a height above 0 is said in one line under the
// rule, with a Change that opens the fold at it. What the carving removed is on the criterion's card (cardResultLine).
// With the project's "Update the carving as I change its settings" on (Settings > Carving, kept in project.json), letting go of the
// slider, of the line on the histogram or leaving the number field reruns the carving, as does a change of another carving setting (a
// switch or a choice at once, a number field when the user leaves it, a slider when it is let go); off, Update carving in the pinned
// bar or on the view's Out of date stamp does.
// The line on the histogram can be dragged in every rule of the other modes: it previews the share of the volume a cutoff keeps, worked out from the
// score points, and sets the carve amount that cutoff stands for (Manual; Automatic turns into Manual, which the step says), or
// the cutoff itself (Shade allowed per voxel). A cutoff a weighted mode's config holds (from the command line or an earlier version) is
// shown as Manual, at the carve amount it stands for.
// Under the histogram a weighted mode shows its performance and the volume left (PerformanceResults) or, for an analysis from before they
// were reported, a line that says to run it again; the preview of the line then gives both figures, read from their curve.
// When the analysis is out of date the histogram of the last carving is shown dimmed, its controls disabled, with a
// line that says so (Run analysis is in the bar pinned under the Criteria step).
import { useEffect, useEffectEvent, useId, useMemo, useRef, useState, type FocusEvent, type FormEvent, type KeyboardEvent, type PointerEvent } from "react";
import type { RunSummary, ViewCellsSummary, ViewTargetsSummary } from "../api_client/client";
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import { messages } from "../messages";
import { shownValue, type FormState } from "../settings_form/form_state";
import { fromDisplayValue, settingsForStep, settingView, thresholdIsShadowToleratedIn, toDisplayValue, type SettingView } from "../settings_form/presentation";
import { defaultTextOf, fieldErrorOf, WarningIcon } from "../settings_form/SettingField";
import { SettingGroup } from "../settings_form/SettingGroup";
import { SettingTooltip } from "../settings_form/SettingTooltip";
import { NumberInput } from "../settings_form/widgets/NumberInput";
import type { ThresholdSpec } from "../settings_form/widgets/ThresholdRule";
import type { ScorePoints } from "../viewer/score_points_decoder";
import { carveAmountAt, cutoffForCarveAmount, cutoffStep, keptShareAt, rankScorePoints, roundedToStep, type RankedScorePoints } from "./cutoff_preview";
import { formatNumber, formatPercent, formattedNumber, groupedDigits, withUnit } from "../format_numbers";
import { figuresAtCutoff } from "./performance_curve";
import { PerformanceResults } from "./PerformanceResults";
import { ScoreHistogram } from "./ScoreHistogram";
import { ViewKeptResults } from "./ViewKeptResults";
import "../theme/panels.css";

type CarvingSummary = NonNullable<RunSummary["carving"]>;
/** The carving rule of a weighted mode: Manual (a carve amount), Automatic (head/tail breaks), or in a view criterion Whole view or Share of the view. */
type CarvingRule = "view_from_height" | "view_kept" | "carve_fraction" | "headtail";

const AUTO_UPDATE_STORAGE_PREFIX = "usc.autoUpdate.";
const CARVING_GROUP = "How much to carve";
const VIEW_MODE = "view";
// A view criterion offers its own two rules and no other; in it an unset threshold means Whole view.
const CARVING_RULES: readonly CarvingRule[] = ["carve_fraction", "headtail"];
const VIEW_CARVING_RULES: readonly CarvingRule[] = ["view_from_height", "view_kept"];
// The settings that decide the cutoff: the rule (and its value), the carve amount, the view kept and the height.
const THRESHOLD_SETTINGS = ["threshold", "carve_fraction", "view_kept", "view_from_height_m"] as const;
const COUNTED_FROM_SETTING = "view_from_height_m";
// The settings of a view criterion's two rules: Whole view's height and Share of the view's share.
const VIEW_RULE_SETTINGS = ["view_from_height_m", "view_kept"] as const;
// A height's slider moves in steps of one metre.
const HEIGHT_STEP = 1;
// A carve amount set from the line on the histogram is rounded to a tenth of a percent.
const CARVE_AMOUNT_STEP = 0.001;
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

/** The rules a weighted mode offers, in the order they are shown. */
export function carvingRulesOf(mode: string): readonly CarvingRule[] {
  return mode === VIEW_MODE ? VIEW_CARVING_RULES : CARVING_RULES;
}

/** The setting the threshold control sets in *mode*: Shade allowed per voxel (threshold), Carve amount (carve_fraction), a view criterion's share (view_kept), or none. */
export function thresholdControlOf(mode: string): SettingView | null {
  return settingsForStep("carving", mode).find((group) => group.title === CARVING_GROUP)?.essential[0] ?? null;
}

/**
 * The carving rule the form holds in a weighted mode: Automatic for head/tail breaks, else Manual, which is also how a cutoff the
 * config holds is shown. In a view criterion an unset threshold, or the method view_from_height, is Whole view; a method it
 * does not offer (a carve amount, head/tail breaks, a cutoff) is reported as it is, and matches none of its two rules.
 */
export function carvingRuleOf(form: FormState): CarvingRule {
  const method = (shownValue(form, "threshold") as ThresholdSpec | null)?.method;
  if (method === "headtail") return "headtail";
  if (form.mode !== VIEW_MODE) return "carve_fraction";
  return method === undefined || method === "view_from_height" ? "view_from_height" : method === "view_kept" ? "view_kept" : "carve_fraction";
}

/** A view criterion whose config names a rule this step does not offer: it shows neither rule chosen, and says so. */
function usesRuleFromConfig(form: FormState): boolean {
  return form.mode === VIEW_MODE && !VIEW_CARVING_RULES.includes(carvingRuleOf(form));
}

/**
 * The control of the carving rule in the main view: Shade allowed per voxel (Sun hours), Carve amount (Manual), the share of Share of the
 * view; null for Automatic, which has no setting, for the angle rule, for Whole view, whose height is in the fold (countedFromControlOf),
 * and for a view criterion whose config holds a rule the app does not offer.
 */
export function ruleControlOf(form: FormState): SettingView | null {
  const control = thresholdControlOf(form.mode);
  if (control === null || control.name === "threshold") return control;
  const rule = carvingRuleOf(form);
  if (form.mode === VIEW_MODE) return rule === "view_kept" ? control : null;
  return rule === "headtail" ? null : control;
}

/** The height from which test points are counted, drawn first in the fold under Whole view; null under another rule or mode. */
export function countedFromControlOf(form: FormState): SettingView | null {
  return form.mode === VIEW_MODE && carvingRuleOf(form) === "view_from_height" ? settingView(COUNTED_FROM_SETTING, form.mode) : null;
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

/** The carve amount a cutoff stands for among the score points, to a tenth of a percent. */
function carveAmountSetting(ranked: RankedScorePoints, cutoff: number): number {
  return roundedToStep(carveAmountAt(ranked, cutoff), CARVE_AMOUNT_STEP);
}

/**
 * The carve amount (0 to 1) Manual stands at: the carve_fraction setting, a carve amount the threshold itself gives, or for a
 * cutoff the config holds the amount it carves among the score points (null without them).
 */
export function manualCarveAmountOf(form: FormState, ranked: RankedScorePoints | null): number | null {
  const spec = shownValue(form, "threshold") as ThresholdSpec | null;
  if (spec?.method === "cutoff") return ranked === null || typeof spec.value !== "number" ? null : carveAmountSetting(ranked, spec.value);
  if (spec?.method === "carve_fraction" && typeof spec.value === "number") return spec.value;
  const carveAmount = shownValue(form, "carve_fraction");
  return typeof carveAmount === "number" ? carveAmount : null;
}

/** The settings of Manual at a carve amount (0 to 1): the threshold unset, so the engine carves that amount. Without an amount the carve amount setting stays as it is. */
function manualSettings(carveAmount?: unknown): Record<string, unknown> {
  return { threshold: null, ...(carveAmount === undefined ? {} : { carve_fraction: carveAmount }) };
}

/**
 * The settings of one of a view criterion's rules at a value in the engine's units (metres, a share from 0 to 1): the rule's method and
 * value, and the setting of the other rule and the carve amount unset, as the engine warns about a setting its rule does not read.
 */
function viewRuleSettings(rule: "view_from_height" | "view_kept", value: unknown): Record<string, unknown> {
  return rule === "view_from_height"
    ? { threshold: { method: "view_from_height" }, view_from_height_m: value, view_kept: null, carve_fraction: null }
    : { threshold: { method: "view_kept" }, view_kept: value, view_from_height_m: null, carve_fraction: null };
}

/** The number the threshold control shows: the cutoff (0 when unset, as the engine applies it), the height in m, or the view kept or the Manual carve amount in %. */
export function thresholdControlNumber(form: FormState, view: SettingView, ranked: RankedScorePoints | null): number {
  if (view.name === "threshold") {
    const spec = shownValue(form, "threshold") as ThresholdSpec | null;
    return spec?.method === "cutoff" && typeof spec.value === "number" ? spec.value : 0;
  }
  const shown = toDisplayValue(view.name, view.name === "carve_fraction" ? manualCarveAmountOf(form, ranked) : shownValue(form, view.name));
  return typeof shown === "number" ? shown : 0;
}

/** The settings a number of the threshold control stands for: the cutoff (Shade allowed per voxel), a view criterion's height or share, or Manual at that carve amount. */
export function thresholdControlValues(view: SettingView, shownNumber: number): Record<string, unknown> {
  if (view.name === "threshold") return { threshold: { method: "cutoff", value: shownNumber } };
  const value = fromDisplayValue(view.name, shownNumber);
  if (view.name === "view_from_height_m") return viewRuleSettings("view_from_height", value);
  return view.name === "view_kept" ? viewRuleSettings("view_kept", value) : manualSettings(value);
}

/**
 * The cutoff the form's threshold settings set: Shade allowed per voxel, or a cutoff the config holds, as given, and for Manual the cut
 * its carve amount makes among the score points. Null for Automatic, which only the run finds.
 */
export function cutoffTheFormSets(form: FormState, isWeightedMode: boolean, ranked: RankedScorePoints): number | null {
  const spec = shownValue(form, "threshold") as ThresholdSpec | null;
  if (!isWeightedMode || spec?.method === "cutoff") return typeof spec?.value === "number" ? spec.value : 0;
  if (spec?.method === "headtail") return null;
  const carveAmount = manualCarveAmountOf(form, ranked);
  return carveAmount === null ? null : cutoffForCarveAmount(ranked, carveAmount);
}

/**
 * The settings of a cutoff: the cutoff rounded as the slider rounds it. A cutoff reads no carve amount, so the carve amount is
 * unset, as the engine warns about a carve_fraction that its rule does not read.
 */
function cutoffSettings(cutoff: number, highestScore: number): Record<string, unknown> {
  return { threshold: { method: "cutoff", value: roundedToStep(cutoff, cutoffStep(highestScore)) }, carve_fraction: null };
}

/** The settings a cutoff let go on the histogram sets: in a weighted mode Manual at the carve amount it stands for (which takes Automatic to Manual), in Sun hours the cutoff itself. */
export function settingsForCutoff(isWeightedMode: boolean, ranked: RankedScorePoints, cutoff: number, highestScore: number): Record<string, unknown> {
  return isWeightedMode ? manualSettings(carveAmountSetting(ranked, cutoff)) : cutoffSettings(cutoff, highestScore);
}

/** The settings *names* of *values* as one text, to tell whether two sets of settings carve the same. */
function settingsKeyOf(names: readonly string[], values: Record<string, unknown>): string {
  return JSON.stringify(names.map((name) => values[name] ?? null));
}

const thresholdSettingsKey = (values: Record<string, unknown>) => settingsKeyOf(THRESHOLD_SETTINGS, values);

/** Whether the form changes a carving setting other than the cutoff or amount (the slope limit, the smoothing) from the stored ones. */
function changesOtherCarvingSettings(form: FormState): boolean {
  const names = settingsForStep("carving", form.mode, null).flatMap((group) => [...group.essential, ...group.folded]).map((view) => view.name)
    .filter((name) => !(THRESHOLD_SETTINGS as readonly string[]).includes(name));
  return settingsKeyOf(names, form.userValues) !== settingsKeyOf(names, form.stored.values);
}

interface ThresholdControlProps {
  view: SettingView;
  form: FormState;
  /** The number the form's settings stand for (thresholdControlNumber). */
  storedNumber: number;
  highestScore: number | null;
  /** The highest test point above the lowest, in m: the top of a height's slider; null before the analysis has run, when the height has none. */
  topHeight: number | null;
  /** The tooltip's text, where it is not the setting's help (the height names the elevation of its datum). */
  help?: string;
  autoUpdate: boolean;
  disabled: boolean;
  /** The analysis is out of date: the control is disabled unless it holds an error, which stays open to be fixed. */
  lockedUnlessError?: boolean;
  /** The number the line on the histogram stands for while it is dragged, shown in place of the control's own. */
  previewNumber?: number | null;
  /** The number moved or typed and not handed on yet (auto-update on), or null: the line on the histogram follows it. */
  onHeldNumberChange?: (heldNumber: number | null) => void;
  onChangeValue: (shownNumber: number) => void;
  onCommit: (shownNumber: number) => void;
}

/**
 * The slider and number field of the threshold. With auto-update on, the number moved or typed is held here until the user lets
 * go of the slider or leaves the field, then handed on to run; it shows until the form holds it. A number handed on reaches the
 * form only when its run is next (it may wait behind a run in progress), so going back to the stored number is handed on too
 * while an earlier one is still on its way: it replaces the waiting one, and the run uses the number the user is at.
 */
function ThresholdControl({ view, form, storedNumber: stored, highestScore, topHeight, help = view.help, autoUpdate, disabled: disabledOtherwise, lockedUnlessError = false,
                            previewNumber = null, onHeldNumberChange, onChangeValue, onCommit }: ThresholdControlProps) {
  const inputId = useId();
  const labelId = `${inputId}-label`;
  const errorId = `${inputId}-error`;
  const [heldNumber, setHeldNumber] = useState<number | null>(null);
  // The number last handed on to run, or the stored number once the form holds a number, however it got there.
  const lastNumberHandedOn = useRef(stored);
  useChangedDuringRender(stored, () => {
    if (heldNumber === stored) setHeldNumber(null);
  });
  useEffect(() => {
    lastNumberHandedOn.current = stored;
  }, [stored]);
  const tellHeldNumber = useEffectEvent((number: number | null) => onHeldNumberChange?.(number));
  useEffect(() => tellHeldNumber(heldNumber), [heldNumber]);
  useEffect(() => () => tellHeldNumber(null), []);
  // A number refused in the field (above 100 % for Carve amount, below 0) is said under it and never handed on.
  const [refusedInput, setRefusedInput] = useState<string | null>(null);
  const error = refusedInput ?? fieldErrorOf(form, view);
  const disabled = disabledOtherwise || (lockedUnlessError && fieldErrorOf(form, view) === undefined);
  const isCutoff = view.name === "threshold";
  const isHeight = view.name === "view_from_height_m";
  // The view kept is above 0: its slider starts at the lowest share the setting offers.
  const lowest = view.name === "view_kept" && view.slider !== undefined ? Math.round(view.slider.low * 100) : 0;
  const shownNumber = previewNumber ?? heldNumber ?? stored;
  // A height has no top of its own: its slider ends at the highest test point, which the analysis reports, and without it is a number field.
  const highest = isCutoff ? Math.max(highestScore ?? 0, stored) : isHeight ? (topHeight ?? 0) : 100;
  const hasSlider = !isHeight || topHeight !== null;
  // A height's slider steps by 1 m and its last stop is the highest test point itself, which is rarely a whole number of metres: the
  // slider runs to the next whole metre and that stop stands for the top.
  const sliderEnd = isHeight ? Math.ceil(highest / HEIGHT_STEP) * HEIGHT_STEP : highest;
  const sliderValue = isHeight && shownNumber >= highest ? sliderEnd : Math.min(shownNumber, highest);
  const change = (value: number) => (autoUpdate ? setHeldNumber(value) : onChangeValue(value));
  const commit = () => {
    if (heldNumber === null) return;
    const earlierNumberOnItsWay = lastNumberHandedOn.current !== stored;
    // A number refused in the field is not run; the field already went back to the number before it.
    if (refusedInput === null && (heldNumber !== stored || earlierNumberOnItsWay)) {
      lastNumberHandedOn.current = heldNumber;
      onCommit(heldNumber);
    }
    if (heldNumber === stored) setHeldNumber(null);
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
        {hasSlider && (
          <input type="range" className="setting-range" min={lowest} max={sliderEnd} step={isCutoff ? cutoffStep(highest) : isHeight ? HEIGHT_STEP : 1}
                 value={sliderValue} aria-labelledby={labelId} aria-describedby={describedBy} disabled={disabled}
                 onChange={(event) => change(Math.min(Number(event.target.value), highest))} onPointerUp={commit}
                 onKeyUp={(event) => { if (SLIDER_KEYS.has(event.key)) commit(); }} />
        )}
        <span className="threshold-number" onBlur={commit} onKeyDown={(event) => { if (event.key === "Enter") commit(); }}>
          <NumberInput id={inputId} className="setting-number setting-number-short" value={shownNumber} mayBeEmpty={false} minimum={lowest}
                       maximum={isCutoff || isHeight ? undefined : 100} invalid={error !== undefined} describedBy={describedBy} disabled={disabled}
                       onValue={(typed) => change(typed!)} onRefused={setRefusedInput} />
        </span>
        <span className="setting-unit">{view.unit}</span>
      </div>
      {isCutoff && (
        <div className="threshold-slider-ends" aria-hidden="true">
          <span>{messages.sliderLowestEnd}</span>
          <span>{messages.sliderHighestScore(withUnit(formattedNumber(highest), view.unit))}</span>
        </div>
      )}
      {error !== undefined && <p id={errorId} className="setting-error"><WarningIcon /><span>{error}</span></p>}
    </div>
  );
}

interface CarvingRuleChoiceProps {
  mode: string;
  rule: CarvingRule;
  disabled: boolean;
  onChoose: (rule: CarvingRule) => void;
}

/** The carving rule of a weighted mode (UX 5.5): Manual or Automatic, in a view criterion Whole view or Share of the view, side by side at the top. */
function CarvingRuleChoice({ mode, rule, disabled, onChoose }: CarvingRuleChoiceProps) {
  const labelId = useId();
  const view = settingView("threshold", mode);
  const choices = carvingRulesOf(mode);
  return (
    <div className="setting-field carving-rule-choice" data-setting="threshold">
      {/* The panel's section is titled Carving rule already: the label names the choice for screen readers. */}
      <span id={labelId} className="setting-label visually-hidden">{view.label}</span>
      <div role="radiogroup" aria-labelledby={labelId} className={mode === VIEW_MODE ? "carving-rule-options carving-rule-options-view" : "carving-rule-options"}>
        {choices.map((choice) => (
          <label key={choice}>
            <input type="radio" name={labelId} value={choice} checked={rule === choice} disabled={disabled} onChange={() => onChoose(choice)} />
            {messages.carvingRuleChoices[choice]}
          </label>
        ))}
      </div>
      {/* Its "i" beside Manual | Automatic, after them in the reading and tab order as on the screen */}
      <SettingTooltip settingLabel={view.label} help={view.help} configName="threshold" defaultText={messages.carvingRuleChoices[carvingRulesOf(mode)[0]]} />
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
  /** The project's choice (Settings > Carving): a change of the carving rule reruns the carving. */
  autoUpdate: boolean;
  /** Why the threshold cannot be changed now (a run other than a carving update, or the analysis out of date); null when it can. */
  thresholdDisabledReason: string | null;
  /** Why the other carving settings cannot be changed now (a run of the project); null when they can. */
  settingsDisabledReason: string | null;
  onChange: (values: Record<string, unknown>) => void;
  /** The threshold settings to apply and run, with auto-update on: the rule, its cutoff, or the carve amount. */
  onThresholdCommit: (values: Record<string, unknown>) => void;
  /** A carving setting was changed with auto-update on and the user is done with it: the carving reruns with it. */
  onCarvingSettingCommit: () => void;
  /** Whether the reason the controls are disabled is written over them; false where Run analysis says it (the Criteria step's pinned bar). */
  showsDisabledReason?: boolean;
  /** The height moved or typed in the fold under Whole view and not handed on yet, or null: the 3D view cuts the test surfaces at it. */
  onHeldHeightChange?: (heldHeight: number | null) => void;
  /** The criterion shown: the value each view rule last had is remembered per criterion. Absent: one criterion. */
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
  // A dragged cutoff line switched the rule away from Automatic: the note under the choice says so.
  const [switchedFromAutomatic, setSwitchedFromAutomatic] = useState(false);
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
  const ranked = useMemo(() => (hasHistogram && scorePoints !== null && comparedScores !== null ? rankScorePoints(comparedScores, scorePoints.scores) : null),
                         [hasHistogram, scorePoints, comparedScores]);
  const scoreUnit = scorePoints?.header.score_unit ?? "";
  // The end of the Shade allowed per voxel slider: the highest score the cutoff is compared with, above which a cutoff carves nothing more;
  // the highest raw score until a carving has run on this analysis.
  const highestScore = scorePoints?.header.compared_score_max ?? scorePoints?.header.score_max ?? null;
  const thresholdView = thresholdControlOf(form.mode);
  const rule = carvingRuleOf(form);
  const ruleControl = ruleControlOf(form);
  const countedFromControl = countedFromControlOf(form);
  const groups = settingsForStep("carving", form.mode).map((group) => ({
    // The control of the rule is the threshold, the view kept or the carve amount: none is drawn again in the fold. A view criterion's
    // carve amount is not essential, so only there is it in the fold to take out; its height is drawn by this step first in the fold
    // under Whole view (with the slider the analysis gives it) and not under Share of the view, and its score smoothing does not apply to
    // Whole view.
    ...group, essential: [], folded: group.folded.filter((view) => view.name !== "threshold" && view.name !== COUNTED_FROM_SETTING
      && !(form.mode === VIEW_MODE && view.name === "carve_fraction") && !(rule === "view_from_height" && view.name === "score_smoothing")),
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

  // The cutoff on the histogram: dragged, moved on the slider or typed and not handed on yet, let go and on its way to a run, set
  // in the form since the carving shown (dimmed, or a change not stored yet), or the last carving's. Any but the last is a preview.
  const heldCutoff = heldControlNumber === null || ranked === null || ruleControl === null ? null
    : ruleControl.name === "carve_fraction" ? cutoffForCarveAmount(ranked, heldControlNumber / 100) : heldControlNumber;
  const settingsKey = thresholdSettingsKey(form.userValues);
  const formDiffersFromCarving = props.carvingDimmed || settingsKey !== thresholdSettingsKey(form.stored.values);
  const releasedCutoff = released !== null && released.settingsKeys.includes(settingsKey) ? released.cutoff : null;
  const formCutoff = formDiffersFromCarving && ranked !== null ? cutoffTheFormSets(form, isWeightedMode, ranked) : null;
  const shownCutoff = summary === null ? null : draggedCutoff ?? heldCutoff ?? releasedCutoff ?? formCutoff ?? summary.threshold_value;
  const cutoffIsPreview = summary !== null && shownCutoff !== summary.threshold_value;
  const cutoffText = (cutoff: number) => withUnit(formattedNumber(cutoff), scoreUnit);
  const keptText = (cutoff: number) => formatNumber(keptShareAt(ranked!, cutoff) * 100, messages.units.percent);
  const carveAmountText = (amount: number) => formatNumber(amount * 100, messages.units.percent);
  const formCarveAmount = manualCarveAmountOf(form, ranked);
  // What the last carving gives, in the weighted modes but Views. Its curve holds for any cutoff with the other carving settings of that
  // carving: once one of them changed, or the carving is out of date, a preview is not read from it.
  const reportsPerformance = isWeightedMode && form.mode !== VIEW_MODE;
  const performance = reportsPerformance ? summary?.performance ?? null : null;
  const lacksPerformanceMeasure = reportsPerformance && performance === null && summary?.performance_measure_missing === true;
  const curveHolds = !props.carvingDimmed && !analysisOutOfDate && !changesOtherCarvingSettings(form);
  const previewCutoffOnCurve = cutoffIsPreview && curveHolds ? shownCutoff : null;
  // A curve from before the slope limit is no better than the score points, whose note says that it is from before it.
  const curveOfPreview = performance?.curve?.includes_slope_limit ? performance.curve : null;
  const previewFigures = curveOfPreview === null || previewCutoffOnCurve === null ? null : figuresAtCutoff(curveOfPreview, previewCutoffOnCurve);
  let previewNote: string | null = null;
  if (cutoffIsPreview && ranked !== null && shownCutoff !== null) {
    const amount = draggedCutoff !== null ? carveAmountAt(ranked, draggedCutoff) : heldControlNumber !== null ? heldControlNumber / 100
      : formCarveAmount;
    // In the weighted modes a cut stands for a carve amount, also under Automatic, which letting go of the line turns into Manual.
    if (!isWeightedMode || amount === null) previewNote = messages.cutoffPreview(cutoffText(shownCutoff), keptText(shownCutoff));
    else if (previewFigures === null) previewNote = messages.cutoffPreviewWithCarveAmount(carveAmountText(amount), cutoffText(shownCutoff), keptText(shownCutoff));
    else {
      previewNote = messages.cutoffPreviewWithPerformance(carveAmountText(amount), cutoffText(shownCutoff),
                                                         formatPercent(previewFigures.volume * 100), formatPercent(previewFigures.performance * 100));
    }
  }
  // While the line is dragged, the control of the rule shows the number it stands for.
  const previewNumber = draggedCutoff === null || ranked === null || ruleControl === null ? null
    : ruleControl.name === "carve_fraction" ? roundedToStep(carveAmountAt(ranked, draggedCutoff) * 100, CARVE_AMOUNT_STEP * 100)
    : roundedToStep(draggedCutoff, cutoffStep(highestScore ?? 0));
  const releaseCutoff = (cutoff: number) => {
    setDraggedCutoff(null);
    if (ranked === null) return;
    const values = settingsForCutoff(isWeightedMode, ranked, cutoff, highestScore ?? 0);
    const settingsKeyAfter = thresholdSettingsKey({ ...form.userValues, ...values });
    if (settingsKeyAfter === settingsKey) return;          // let go where it started: nothing to run
    setReleased({ cutoff, settingsKeys: [settingsKey, settingsKeyAfter] });
    if (isWeightedMode && rule === "headtail") setSwitchedFromAutomatic(true);
    applyThreshold(values);
  };
  // Choosing Manual keeps the cut where it is: it starts from the amount the cutoff on the histogram carves (the mode's own amount
  // without a cut to start from). Automatic reads no carve amount. One of a view criterion's rules starts at the value the form holds
  // for its setting, the setting's default when the rule before it left it unset. Each rule leaves unset what the one it replaces
  // had set and it does not read.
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
  const chooseRule = (next: CarvingRule) => {
    setSwitchedFromAutomatic(false);
    rememberViewRuleValues();
    if (next === "headtail") applyThreshold({ threshold: { method: "headtail" }, carve_fraction: null });
    else if (next === "view_from_height") applyThreshold(viewRuleSettings(next, viewRuleStart("view_from_height_m")));
    else if (next === "view_kept") applyThreshold(viewRuleSettings(next, viewRuleStart("view_kept")));
    else applyThreshold(ranked === null || shownCutoff === null ? manualSettings() : settingsForCutoff(true, ranked, shownCutoff, 0));
  };
  const automaticLine = summary !== null && !formDiffersFromCarving ? messages.automaticCut(cutoffText(summary.threshold_value)) : messages.automaticBeforeCarving;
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
      <ThresholdControl key={countedFromControl.name} view={countedFromControl} form={form} storedNumber={thresholdControlNumber(form, countedFromControl, null)}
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
      <div className="carving-content">
        {thresholdView === null ? <p className="step-reason">{messages.angleRuleHasNoThreshold}</p> : (
          <>
            {isWeightedMode && <CarvingRuleChoice mode={form.mode} rule={rule} disabled={thresholdLocked} onChoose={chooseRule} />}
            {switchedFromAutomatic && rule === "carve_fraction" && <p className="step-reason">{messages.ruleSwitchedFromAutomatic}</p>}
            {countedFromControl !== null ? (countedFromHeight !== null && (
              <CountingFromLine heightM={countedFromHeight} counted={countedInDate} onChange={() => setUnfoldRequest((request) => request + 1)} />
            )) : ruleControl === null ? <p className="step-reason">{usesRuleFromConfig(form) ? messages.viewRuleFromConfig : automaticLine}</p> : (
              <ThresholdControl key={ruleControl.name} view={ruleControl} form={form} storedNumber={thresholdControlNumber(form, ruleControl, ranked)}
                                highestScore={highestScore} topHeight={null} autoUpdate={autoUpdating}
                                disabled={thresholdDisabled} lockedUnlessError={analysisOutOfDate} previewNumber={previewNumber}
                                onHeldNumberChange={setHeldControlNumber}
                                onChangeValue={(shownNumber) => props.onChange(thresholdControlValues(ruleControl, shownNumber))}
                                onCommit={(shownNumber) => props.onThresholdCommit(thresholdControlValues(ruleControl, shownNumber))} />
            )}
          </>
        )}
      </div>
      {summary !== null && (
        <div className={resultsClassName}>
          {hasHistogram && thresholdView !== null && comparedScores !== null && kept !== null && shownCutoff !== null && (
            <ScoreHistogram comparedScores={comparedScores} kept={kept} cutoff={shownCutoff} carvingCutoff={summary.threshold_value}
                            cutoffIsPreview={cutoffIsPreview} unit={scoreUnit}
                            axisTitle={messages.scoreOfModeWithUnit(scorePoints?.header.mode ?? form.mode, scoreUnit)}
                            slopeLimitVoxelsRemoved={summary.slope_limit_extra_voxels_removed} previewNote={previewNote}
                            cutoffValueText={(cutoff) => messages.cutoffHandleValue(cutoffText(cutoff), keptText(cutoff))}
                            cutoffDisabled={thresholdLocked || ranked === null} onCutoffMove={setDraggedCutoff} onCutoffRelease={releaseCutoff} />
          )}
          {performance !== null && (
            <PerformanceResults performance={performance} first={props.placeInChain?.first ?? true} last={props.placeInChain?.last ?? true}
                                previewCutoff={previewCutoffOnCurve} metricName={props.metricNameOf?.(performance.metric)} />
          )}
          {lacksPerformanceMeasure && <p className="performance-older-analysis">{messages.performanceResults.olderAnalysis}</p>}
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
