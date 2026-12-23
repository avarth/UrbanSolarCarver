// The number field of a carving setting (a cutoff, a height, a view kept, a performance to keep) with its slider where it has one, and the
// number the control holds while the user moves or types it. ThresholdControl (CarvingStep) and PerformanceToKeep draw their setting with it.
import { useEffect, useId, useRef, useState } from "react";
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import { messages } from "../messages";
import type { FormState } from "../settings_form/form_state";
import { thresholdIsShadowToleratedIn, type SettingView } from "../settings_form/presentation";
import { defaultTextOf, fieldErrorOf, WarningIcon } from "../settings_form/SettingField";
import { SettingTooltip } from "../settings_form/SettingTooltip";
import { NumberInput, type NumberRange } from "../settings_form/widgets/NumberInput";
import { formattedNumber, withUnit } from "../format_numbers";
import "../theme/panels.css";

// Keys that move a range input; letting go of one is letting go of the slider.
export const SLIDER_KEYS = new Set(["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "PageUp", "PageDown"]);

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
export function useHeldNumber(stored: number | null, onHandOn: (number: number) => void): HeldNumber {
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

export interface ThresholdFieldProps {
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
export function ThresholdField({ view, form, storedNumber, shownNumber, held, help = view.help, disabled: disabledOtherwise, lockedUnlessError = false, range, slider,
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
