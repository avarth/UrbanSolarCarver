// "By numbers": a rectangle of bearings and altitudes typed in degrees, rounded outward to the grid, whose free squares Fill gives to the
// active feature (a square another feature has stays with it) or whose squares Clear takes from the active feature only.
import { useState } from "react";
import { messages } from "../messages";
import { squaresOfRectangle, type Square } from "../viewer/view_squares";
import "./view_features.css";

interface ByNumbersProps {
  /** The active feature's name; null while there is none (Fill and Clear then wait). */
  featureName: string | null;
  onFill: (squares: Square[]) => void;
  onClear: (squares: Square[]) => void;
  /** The features have not been read, or cannot be saved now: Fill and Clear wait. */
  disabled: boolean;
  /** Why they cannot be saved now (a run is in progress), given as the buttons' title; null otherwise. */
  disabledReason?: string | null;
  /** Whether it shows its own title; off where a fold's summary names it. Absent: on. */
  heading?: boolean;
}

const FIELDS = [
  { key: "from", label: messages.byNumbersFrom },
  { key: "to", label: messages.byNumbersTo },
  { key: "bottom", label: messages.byNumbersBottom },
  { key: "top", label: messages.byNumbersTop },
] as const;

type Key = (typeof FIELDS)[number]["key"];

export function ByNumbers({ featureName, onFill, onClear, disabled, disabledReason = null, heading = true }: ByNumbersProps) {
  const [texts, setTexts] = useState<Record<Key, string>>({ from: "0", to: "10", bottom: "0", top: "10" });
  const numbers = FIELDS.map(({ key }) => (texts[key].trim() === "" ? NaN : Number(texts[key].replace(",", "."))));
  const valid = numbers.every(Number.isFinite);
  const squares = () => squaresOfRectangle(numbers[0], numbers[1], numbers[2], numbers[3]);
  return (
    <section className="by-numbers" aria-label={messages.viewFeaturesByNumbers}>
      {heading && <h3 className="by-numbers-title" title={messages.viewFeaturesByNumbersHelp}>{messages.viewFeaturesByNumbers}</h3>}
      <div className="by-numbers-fields">
        {FIELDS.map(({ key, label }) => (
          <label key={key} className="by-numbers-field">
            <span>{label}</span>
            <input className="setting-number" value={texts[key]} title={messages.viewFeaturesByNumbersHelp}
                   aria-label={featureName === null ? label : messages.byNumbersField(label, featureName)}
                   onChange={(event) => setTexts({ ...texts, [key]: event.target.value })} />
          </label>
        ))}
      </div>
      <div className="by-numbers-buttons">
        <button type="button" className="secondary-button" disabled={disabled || !valid || featureName === null} title={disabledReason ?? messages.byNumbersFillTitle}
                onClick={() => onFill(squares())}>{messages.byNumbersFill}</button>
        <button type="button" className="secondary-button" disabled={disabled || !valid || featureName === null} title={disabledReason ?? messages.byNumbersClearTitle}
                onClick={() => onClear(squares())}>{messages.byNumbersClear}</button>
      </div>
    </section>
  );
}
