// A field for a number. It is a text field, because a number field writes and reads decimals in the language of the computer: "1,5" in the
// field beside "1.5 m" in the app's texts. The app writes a point everywhere and reads a point or a comma. The up and down arrows
// change the number by 1, as in a number field.
import type { InputHTMLAttributes } from "react";
import { typedNumber } from "../../format_numbers";

interface DecimalInputProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "type" | "value" | "onChange" | "min" | "max" | "step"> {
  value: string;
  onText: (text: string) => void;
  /** Where the arrows stop. */
  lowest?: number;
  highest?: number;
}

/** The text after an arrow: *text* one up or down, not past *lowest* and *highest*. */
function steppedText(text: string, step: 1 | -1, lowest = -Infinity, highest = Infinity): string {
  const number = typedNumber(text);
  const next = !Number.isNaN(number) ? number + step : Number.isFinite(lowest) ? lowest : step;
  return String(Number(Math.min(highest, Math.max(lowest, next)).toPrecision(12)));
}

export function DecimalInput({ value, onText, lowest, highest, onKeyDown, ...rest }: DecimalInputProps) {
  return (
    <input inputMode="decimal" autoComplete="off" {...rest} type="text" value={value} onChange={(event) => onText(event.target.value)}
           onKeyDown={(event) => {
             if (event.key === "ArrowUp" || event.key === "ArrowDown") {
               event.preventDefault();
               onText(steppedText(value, event.key === "ArrowUp" ? 1 : -1, lowest, highest));
             }
             onKeyDown?.(event);
           }} />
  );
}
