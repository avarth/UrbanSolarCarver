// Sun positions per hour: a choice of the numbers the engine accepts, each with the interval it gives.
import { messages } from "../../messages";
import type { ControlProps } from "./NumberInput";

interface SunStepsPerHourProps extends ControlProps {
  value: number | null;
  /** The numbers the engine accepts, from the settings schema. */
  choices: readonly number[];
  onSteps: (stepsPerHour: number) => void;
}

export function SunStepsPerHour({ value, choices, onSteps, inputId, invalid, describedBy, disabled }: SunStepsPerHourProps) {
  return (
    <select id={inputId} className="setting-select" value={value ?? ""} aria-invalid={invalid} aria-describedby={describedBy} disabled={disabled}
            onChange={(event) => onSteps(Number(event.target.value))}>
      {choices.map((stepsPerHour) => (
        <option key={stepsPerHour} value={stepsPerHour}>{messages.sunStepsOption(stepsPerHour)}</option>
      ))}
    </select>
  );
}
