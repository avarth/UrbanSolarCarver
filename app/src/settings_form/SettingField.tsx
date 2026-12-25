// One setting in the form (UX 7, 11): its plain label with the "i" of its tooltip, the control with the unit beside the value,
// and, after a rejected save, the message under it with a warning icon and the field outlined in the error colour.
import { useId, useState, type ReactNode } from "react";
import { messages } from "../messages";
import type { GridPlanReply } from "../api_client/client";
import { formatNumber, formattedNumber, withUnit } from "../format_numbers";
import { plainModeName } from "../modes";
import type { ColdPeriodState, Hemisphere } from "./analysis_period";
import { defaultValue, shownValue, type FormState, type SchemaProperty } from "./form_state";
import {
  ANALYSIS_PERIOD_FIELDS, BALANCE_TEMPERATURE_FIELDS, fromDisplayValue, settingsOfField, settingView, shownSliderOf, thresholdIsShadowToleratedIn,
  toDisplayValue, unitBesideValue, type SettingView,
} from "./presentation";
import { SettingTooltip } from "./SettingTooltip";
import { AnalysisPeriod, type AnalysisPeriodField } from "./widgets/AnalysisPeriod";
import { BalanceTemperatureSlider } from "./widgets/BalanceTemperatureSlider";
import { MeshFormat } from "./widgets/MeshFormat";
import { NumberInput, type ControlProps, type NumberRange } from "./widgets/NumberInput";
import { RangeSlider, spokenValue, type AutomaticValue } from "./widgets/RangeSlider";
import { SunStepsPerHour } from "./widgets/SunStepsPerHour";
import { storedThresholdOf } from "./stored_threshold";
import { ThresholdRule } from "./widgets/ThresholdRule";
import { TiltedPlaneAngles } from "./widgets/TiltedPlaneAngles";
import "./settings_form.css";

/** What a step adds under one of its fields: quiet lines, under its error too (the grid and the sample spacing under Voxel
 *  size), and the error in the step's own words in place of the engine's message (the grid over the budget). */
export interface SettingFieldExtras {
  /** A line of the page's own at the end of the tooltip (the project's person under View from). */
  tooltipLine?: string;
  notes?: ReactNode[];
  errorContent?: ReactNode;
  /** The cold period of the weather file, for the period control's preset in Solar heating; null or absent in the other modes. */
  coldPeriod?: ColdPeriodState | null;
  /** The hemisphere of the weather file, for the period control's heating season preset; northern when absent. */
  hemisphere?: Hemisphere;
  /** The field is greyed out whatever its group says (a setting whose inputs the project has no files for); its notes say why. */
  disabled?: boolean;
  /** The maximum volume's footprint (m2) the plot area stands for when none is typed (Develop); null until a massing is built. */
  footprintArea?: number | null;
  /** The value shown in place of the form's (the weather file's location in Location, with the field disabled); absent: the form's. */
  shownValue?: number | null;
  /** A text pasted into the field: returns whether the page took it, so the field does not (a pair of coordinates in Latitude). */
  onPasteText?: (text: string) => boolean;
  /** The number field was left, which ends its editing (Longitude: the time zone is decided from the values its editing began with). */
  onLeave?: () => void;
  /** Lines under the field in the error style, for a setting that is accepted but may not be what was meant. */
  warnings?: string[];
  /**
   * A message of the last refused save that a note of the step says instead: the field then draws neither it nor the error outline
   * (a partly typed location, said once under the Location fields). Any other message is drawn as usual.
   */
  errorSaidByNote?: string;
}

export interface SettingFieldProps {
  view: SettingView;
  form: FormState;
  onChange: (values: Record<string, unknown>) => void;
  disabled?: boolean;
  extras?: SettingFieldExtras;
}

// The words shown for the options of a choice the engine names in code.
const CHOICE_NAMES: Record<string, Record<string, string>> = {
  plate_stacking: { supported: messages.switchedOn, free: messages.switchedOff }, time_basis: messages.timeBasisChoices, rays_per_patch: messages.raysPerPatchChoices,
  keep_side: messages.keepSideChoices, viewpoint: messages.viewpoints,
};

/** The messages of the last rejected save for the settings *view* draws (the six of the analysis period; a weighted criterion's threshold with its performance to keep), or undefined. */
export function fieldErrorOf(form: FormState, view: SettingView): string | undefined {
  const errors = settingsOfField(view.name, form.mode).map((name) => form.fieldErrors[name]).filter((error) => error !== undefined);
  return errors.length === 0 ? undefined : errors.join(" ");
}

/** The types a schema property allows, its "anyOf" members included. */
function typesOf(property: SchemaProperty | undefined): (string | undefined)[] {
  if (property === undefined) return [];
  return property.anyOf ? property.anyOf.map((member) => member.type) : [property.type];
}

/** The engine's bounds of a number setting, the exclusive ones ("more than 0", "less than 360") included. */
export function rangeOf(property: SchemaProperty | undefined): NumberRange {
  const bounded = property?.anyOf?.find((member) => member.type === "number" || member.type === "integer") ?? property;
  return { minimum: bounded?.minimum, maximum: bounded?.maximum, exclusiveMinimum: bounded?.exclusiveMinimum, exclusiveMaximum: bounded?.exclusiveMaximum };
}

/**
 * The bounds of a share (0 to 1) as bounds of the percent the form shows: each times 100, and an exclusive one still exclusive, so 0 % is
 * refused where the engine wants a share above 0. A side the engine does not bound is held to 0 or to 100.
 */
function percentRangeOf(shareRange: NumberRange): NumberRange {
  const inPercent = (bound: number | undefined) => (bound === undefined ? undefined : bound * 100);
  const exclusiveMinimum = inPercent(shareRange.exclusiveMinimum), exclusiveMaximum = inPercent(shareRange.exclusiveMaximum);
  return {
    exclusiveMinimum, exclusiveMaximum,
    minimum: exclusiveMinimum === undefined ? inPercent(shareRange.minimum) ?? 0 : undefined,
    maximum: exclusiveMaximum === undefined ? inPercent(shareRange.maximum) ?? 100 : undefined,
  };
}

/**
 * The grid line of Voxel size (under the field and in its tooltip): the grid last planned. A refused save plans none, so while
 * the voxel size shown is not the one planned the line says it is the grid of the saved one. Null without a plan. After a run,
 * the time its scoring took on this machine, and a rough time at this size (scoringEstimateOf).
 */
export function gridLineOf(form: FormState): string | null {
  const plan = form.gridPlan;
  if (plan === null) return null;
  if (shownValue(form, "voxel_size") !== plan.voxel_size) {
    return messages.gridSizeAtSavedVoxelSize(withUnit(formattedNumber(plan.voxel_size), "m"), plan.resolution, plan.total_voxels);
  }
  const estimate = scoringEstimateOf(plan);
  return estimate === null ? messages.gridSize(plan.resolution, plan.total_voxels)
    : messages.gridSizeAndScoring(messages.gridSize(plan.resolution, plan.total_voxels), estimate);
}

// Within this share of the last run's voxel count the grid counts as the same size: the line gives the last time alone.
const SAME_GRID_SHARE = 0.05;

/**
 * "The last analysis took 4.8 s to score" with the grid of the last run; with another grid, the time scaled by the voxel count
 * ("...; at this size, about 40 s"): rays cross more voxels and test points follow the voxel size, so the time grows about as the
 * voxels do. A rough guide on this machine, scoring only. Null before a run has scored every criterion that is on.
 */
export function scoringEstimateOf(plan: Pick<GridPlanReply, "total_voxels" | "last_scoring_seconds" | "last_scoring_voxels">): string | null {
  const seconds = plan.last_scoring_seconds, voxels = plan.last_scoring_voxels;
  if (seconds == null || voxels == null || voxels <= 0) return null;
  const ratio = plan.total_voxels / voxels;
  if (Math.abs(ratio - 1) <= SAME_GRID_SHARE) return messages.lastScoring(formatNumber(seconds, messages.units.seconds, 1));
  return messages.lastScoringAndEstimate(formatNumber(seconds, messages.units.seconds, 1), roughDuration(seconds * ratio));
}

/** "25 s", "4 min", "1.5 h": a rough time, rounded as an estimate deserves. */
export function roughDuration(seconds: number): string {
  if (seconds < 60) return withUnit(formattedNumber(Math.max(1, Math.round(seconds))), messages.units.seconds);
  if (seconds < 3600) return withUnit(formattedNumber(Math.round(seconds / 60)), messages.units.minutes);
  return withUnit(formattedNumber(Math.round(seconds / 360) / 10), messages.units.hours);
}

// The engine's automatic slope limit of the weighted modes other than view, as the description of max_slope_deg in GET schema states
// it (resolve_max_slope_deg; tests/test_schemas.py::TestSlopeLimit checks the two agree, with this same pattern).
const AUTOMATIC_SLOPE_LIMIT_IN_DESCRIPTION = /None \(default\): (\d+(?:\.\d+)?) for the weighted modes/;

/** A view criterion's corridors have vertical sides, so the engine leaves its slope limit off unless one is set. */
function isViewCriterion(form: FormState): boolean {
  return form.mode === "view";
}

/**
 * What an empty setting does in the form's mode, for a setting whose empty value the engine fills by mode, or null. The slope
 * limit is the one: the engine's number in the weighted modes, off in Sun hours, the angle rule and Views (score smoothing says it
 * in its help). Null in a weighted mode when the schema does not give the number.
 */
export function emptyMeaningOf(view: SettingView, form: FormState): string | null {
  if (view.name !== "max_slope_deg") return null;
  if (isViewCriterion(form) || form.scoreKindByMode[form.mode] !== "weighted_sum") return messages.emptyMeansInMode(messages.switchedOff, plainModeName(form.mode));
  const degrees = AUTOMATIC_SLOPE_LIMIT_IN_DESCRIPTION.exec(form.schemaProperties.max_slope_deg?.description ?? "")?.[1];
  return degrees === undefined ? null : messages.emptyMeansInMode(withUnit(formattedNumber(Number(degrees)), unitBesideValue(view)), plainModeName(form.mode));
}

// The value that switches the slope limit off, and the engine's automatic score smoothing as a multiple of the voxel size, as the
// descriptions of max_slope_deg and score_smoothing in GET schema state them (test_local_web_packaging.py checks they still do).
const SLOPE_LIMIT_OFF_IN_DESCRIPTION = /(\d+(?:\.\d+)?): off\b/;
const AUTOMATIC_SMOOTHING_IN_DESCRIPTION = /auto: (\d+(?:\.\d+)?) × voxel_size/;

/**
 * What the engine does with an empty setting in the form's mode, where the schema says it, else null: the number (where an empty
 * slider starts its handle, so a first key step moves from the value in use) and how it is said ("75 °", or "off" for the slope
 * limit of Sun hours and the angle rule, which 90 switches off, as the tooltip says). The slope limit of the weighted modes;
 * the score smoothing, a multiple of the voxel size.
 */
export function automaticValueOf(view: SettingView, form: FormState): AutomaticValue | null {
  const description = form.schemaProperties[view.name]?.description ?? "";
  const numberIn = (pattern: RegExp) => {
    const found = pattern.exec(description)?.[1];
    return found === undefined ? null : Number(found);
  };
  const said = (value: number | null, text?: string) => (value === null ? null : { value, text: text ?? spokenValue(value, unitBesideValue(view)) });
  if (view.name === "max_slope_deg") {
    return form.scoreKindByMode[form.mode] === "weighted_sum" && !isViewCriterion(form) ? said(numberIn(AUTOMATIC_SLOPE_LIMIT_IN_DESCRIPTION))
      : said(numberIn(SLOPE_LIMIT_OFF_IN_DESCRIPTION), messages.switchedOff);
  }
  if (view.name === "score_smoothing") {
    const factor = numberIn(AUTOMATIC_SMOOTHING_IN_DESCRIPTION), voxelSize = shownValue(form, "voxel_size");
    return said(factor === null || typeof voxelSize !== "number" ? null : Number((factor * voxelSize).toPrecision(12)));
  }
  return null;
}

/** The carving rule of a weighted mode whose threshold is unset: a view criterion keeps the whole view, the others the performance to keep. */
function defaultRuleOf(form: FormState): string {
  return isViewCriterion(form) ? messages.carvingRuleChoices.view_from_height : settingView("performance_kept", form.mode).label;
}

/** The default as the tooltip writes it ("1.0 m", "on", "21 Dec, 10 to 14 h", "automatic"). */
export function defaultTextOf(view: SettingView, form: FormState, isShadowTolerated: boolean): string {
  if (view.widget === "analysis_period") {
    const period = ANALYSIS_PERIOD_FIELDS.map((name) => defaultValue(form, name));
    return period.every((value) => typeof value === "number") ? messages.periodSummary(...(period as [number, number, number, number, number, number]))
      : messages.automatic;
  }
  const value = toDisplayValue(view.name, defaultValue(form, view.name), shownValue(form, "voxel_size"));
  const unit = unitBesideValue(view, value);
  if (view.widget === "threshold" && value === null) return isShadowTolerated ? withUnit("0", unit) : defaultRuleOf(form);
  if (value === null) return view.emptyText ?? (automaticValueOf(view, form)?.text === messages.switchedOff ? messages.switchedOff : messages.automatic);
  if (typeof value === "boolean") return value ? messages.switchedOn : messages.switchedOff;
  if (typeof value === "string") return CHOICE_NAMES[view.name]?.[value] ?? value;
  if (typeof value === "number" && CHOICE_NAMES[view.name]?.[String(value)] !== undefined) return CHOICE_NAMES[view.name][String(value)];
  if (Array.isArray(value)) return withUnit(value.join(", "), unit);
  // A decimal setting reads like the engine's own default (1.0, not 1); a whole-number one stays whole.
  const isDecimalSetting = typesOf(form.schemaProperties[view.name]).includes("number") && view.display === undefined;
  return withUnit(typeof value === "number" && isDecimalSetting && Number.isInteger(value) ? value.toFixed(1) : String(value), unit);
}

export function WarningIcon() {
  return (
    <svg className="setting-error-icon" viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
      <path d="M8 1.5 15 14H1z" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" />
      <path d="M8 6v4M8 11.5v1" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  );
}

/** The plot area a switch to typing starts from before a massing has measured the maximum volume's footprint (m2). */
const PLOT_AREA_TO_TYPE_FROM = 1000;

export function SettingField({ view, form, onChange, disabled: groupDisabled = false, extras }: SettingFieldProps) {
  const disabled = groupDisabled || extras?.disabled === true;
  const inputId = useId();
  const labelId = `${inputId}-label`;
  const errorId = `${inputId}-error`;
  // A number refused in the field itself (out of range) is said under it, in place of the last save's message: it is newer.
  const [refusedInput, setRefusedInput] = useState<string | null>(null);
  const savedError = fieldErrorOf(form, view);
  const error = refusedInput ?? (savedError === extras?.errorSaidByNote ? undefined : savedError);
  const control: ControlProps = { inputId, labelId, invalid: error !== undefined, describedBy: error === undefined ? undefined : errorId, disabled,
                                  onRefusedInput: setRefusedInput };
  const property = form.schemaProperties[view.name];
  const types = typesOf(property);
  const isShadowTolerated = thresholdIsShadowToleratedIn(form.mode);
  const voxelSize = shownValue(form, "voxel_size");
  const shown = extras?.shownValue !== undefined ? extras.shownValue : toDisplayValue(view.name, shownValue(form, view.name), voxelSize);
  const unit = unitBesideValue(view, shown);
  const changeTo = (value: unknown) => onChange({ [view.name]: fromDisplayValue(view.name, value, voxelSize) });
  // Controls made of several inputs are labelled as a group; the others are the target of their label.
  const isGroupOfInputs = view.widget === "analysis_period" || view.widget === "tilted_plane_angles" || view.widget === "mesh_format"
    || view.widget === "balance_temperature" || view.widget === "plot_area";
  // Without harm counted the balance strip has one handle, the temperature below which sun counts, and is named and explained as that.
  const harmCounted = shownValue(form, "include_harm") === true;
  const isOneEndOfBalance = view.widget === "balance_temperature" && !harmCounted;
  const label = isOneEndOfBalance ? messages.balanceSunCountsBelow : view.label;
  const help = isOneEndOfBalance ? messages.balanceSunCountsBelowHelp : view.help;

  let controlElement: ReactNode;
  switch (view.widget) {
    case "analysis_period":
      controlElement = (
        <AnalysisPeriod {...control} onChange={onChange} coldPeriod={extras?.coldPeriod ?? null} hemisphere={extras?.hemisphere}
                        values={Object.fromEntries(ANALYSIS_PERIOD_FIELDS.map((name) => [name, shownValue(form, name)])) as Record<AnalysisPeriodField, number | null>} />
      );
      break;
    case "threshold":
      controlElement = <ThresholdRule {...control} value={storedThresholdOf(shown)} defaultRule={defaultRuleOf(form)} isShadowTolerated={isShadowTolerated} unit={unit} onThreshold={changeTo} />;
      break;
    case "tilted_plane_angles":
      controlElement = (
        <TiltedPlaneAngles {...control} value={shown as number | number[] | null} unit={unit} onAngles={changeTo}
                           startingAngle={typeof defaultValue(form, view.name) === "number" ? (defaultValue(form, view.name) as number) : null} />
      );
      break;
    case "sun_steps_per_hour":
      controlElement = <SunStepsPerHour {...control} value={shown as number | null} onSteps={changeTo} />;
      break;
    case "mesh_format":
      controlElement = <MeshFormat {...control} value={shown as string | null} onFormat={changeTo} />;
      break;
    case "plot_area": {
      // Develop's plot area: the maximum volume's footprint (no value) or another value, typed; switching to typing starts from
      // the footprint when a massing has measured it.
      const typed = typeof shown === "number";
      const footprint = extras?.footprintArea ?? null;
      controlElement = (
        <div className="plot-area-control">
          <div className="segmented-switch setting-segmented" role="group" aria-labelledby={labelId}>
            <button type="button" aria-pressed={!typed} disabled={disabled} onClick={() => typed && changeTo(null)}>{messages.plotAreaFootprint}</button>
            <button type="button" aria-pressed={typed} disabled={disabled}
                    onClick={() => !typed && changeTo(Math.round(footprint ?? PLOT_AREA_TO_TYPE_FROM))}>{messages.plotAreaTyped}</button>
          </div>
          {typed ? (
            <div className="setting-control">
              <NumberInput id={inputId} ariaLabelledBy={labelId} value={shown as number} mayBeEmpty={false} invalid={control.invalid}
                           describedBy={control.describedBy} disabled={disabled} {...rangeOf(property)} onValue={changeTo} onRefused={setRefusedInput} />
              {unit && <span className="setting-unit">{unit}</span>}
            </div>
          ) : (
            <p className="setting-note plot-area-footprint">
              {footprint === null ? messages.plotAreaFootprintAfterBuild : messages.plotAreaFootprintIs(formatNumber(footprint, messages.units.squareMetres))}
            </p>
          )}
        </div>
      );
      break;
    }
    case "balance_temperature": {
      const [, deadBandName] = BALANCE_TEMPERATURE_FIELDS;
      const deadBand = shownValue(form, deadBandName);
      controlElement = (
        <BalanceTemperatureSlider {...control} balanceTemperature={typeof shown === "number" ? shown : null}
                                  deadBand={typeof deadBand === "number" ? deadBand : null}
                                  track={view.slider!} unit={unit} onChange={onChange} harmCounted={harmCounted}
                                  invalid={control.invalid || BALANCE_TEMPERATURE_FIELDS.some((name) => form.fieldErrors[name] !== undefined)} />
      );
      break;
    }
    default:
      if (view.name === "plate_stacking") {
        controlElement = (
          <input id={inputId} type="checkbox" role="switch" className="setting-switch" checked={shown === "supported"} disabled={disabled}
                 aria-invalid={control.invalid} aria-describedby={control.describedBy} onChange={(event) => changeTo(event.target.checked ? "supported" : "free")} />
        );
      } else if (types.includes("boolean")) {
        controlElement = (
          <input id={inputId} type="checkbox" role="switch" className="setting-switch" checked={shown === true} disabled={disabled}
                 aria-invalid={control.invalid} aria-describedby={control.describedBy} onChange={(event) => changeTo(event.target.checked)} />
        );
      } else if (property?.enum && view.widget === "segmented") {
        // Two or three choices side by side, the one in use pressed (Keep: Frontage | Interior)
        controlElement = (
          <div className="segmented-switch setting-segmented" role="group" aria-labelledby={labelId}>
            {property.enum.map((option) => (
              <button key={String(option)} type="button" aria-pressed={String(shown) === String(option)} disabled={disabled}
                      onClick={() => changeTo(option)}>
                {CHOICE_NAMES[view.name]?.[String(option)] ?? String(option)}
              </button>
            ))}
          </div>
        );
      } else if (property?.enum) {
        controlElement = (
          <select id={inputId} className="setting-select" value={String(shown ?? "")} disabled={disabled} aria-invalid={control.invalid}
                  aria-describedby={control.describedBy}
                  onChange={(event) => changeTo(property.enum?.find((option) => String(option) === event.target.value) ?? event.target.value)}>
            {property.enum.map((option) => (
              <option key={String(option)} value={String(option)}>{CHOICE_NAMES[view.name]?.[String(option)] ?? String(option)}</option>
            ))}
          </select>
        );
      } else {
        // The engine's bounds, from GET schema; those of a share shown in percent, in percent.
        const engineRange = view.display === "percent" ? percentRangeOf(rangeOf(property)) : rangeOf(property);
        const value = typeof shown === "number" ? shown : null;
        const mayBeEmpty = types.includes("null");
        const placeholder = !mayBeEmpty || defaultValue(form, view.name) !== null ? undefined
          : view.emptyText ?? (automaticValueOf(view, form)?.text === messages.switchedOff ? messages.switchedOff : messages.automatic);
        const slider = shownSliderOf(view);
        controlElement = slider !== undefined ? (
          <>
            <RangeSlider {...control} value={value} slider={slider} engineRange={engineRange} mayBeEmpty={mayBeEmpty} unit={unit} placeholder={placeholder}
                         automatic={value === null ? automaticValueOf(view, form) : null} onValue={changeTo} />
            {view.sliderEnds !== undefined && (
              <div className="setting-slider-ends" aria-hidden="true"><span>{view.sliderEnds[0]}</span><span>{view.sliderEnds[1]}</span></div>
            )}
          </>
        ) : (
          <div className="setting-control">
            <NumberInput id={inputId} value={value} mayBeEmpty={mayBeEmpty} wholeNumbers={types.includes("integer") && view.display === undefined}
                         invalid={control.invalid}
                         describedBy={control.describedBy} disabled={disabled} {...engineRange} onValue={changeTo} onRefused={setRefusedInput}
                         placeholder={placeholder} onPasteText={extras?.onPasteText} onLeave={extras?.onLeave} />
            {unit && <span className="setting-unit">{unit}</span>}
          </div>
        );
      }
  }

  return (
    // data-input-id names the input the label targets (a group's first), which a link to the setting focuses.
    <div className="setting-field" data-setting={view.name} data-input-id={inputId}>
      <div className="setting-label-row">
        {isGroupOfInputs ? <span id={labelId} className="setting-label">{label}</span>
          : <label id={labelId} htmlFor={inputId} className="setting-label">{label}</label>}
        <SettingTooltip settingLabel={label} help={help} defaultText={defaultTextOf(view, form, isShadowTolerated)}
                        configName={view.widget === "analysis_period" ? messages.analysisPeriodConfigNames : view.name}
                        extraLine={(view.name === "voxel_size" ? gridLineOf(form) : emptyMeaningOf(view, form)) ?? extras?.tooltipLine} />
      </div>
      {controlElement}
      {error !== undefined && <p id={errorId} className="setting-error"><WarningIcon /><span>{refusedInput ?? extras?.errorContent ?? error}</span></p>}
      {extras?.warnings?.map((warning) => <p key={warning} className="setting-error"><WarningIcon /><span>{warning}</span></p>)}
      {extras?.notes?.map((note, index) => <p key={index} className="setting-note">{note}</p>)}
    </div>
  );
}
