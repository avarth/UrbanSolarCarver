// The fields of Numbers in the drawing bar: a rectangle of bearings and altitudes typed in degrees, rounded outward to the grid, whose free
// squares Fill gives to the active feature (a square another feature has stays with it) or whose squares Clear takes from the active feature only.
import { useState } from "react";
import { messages } from "../messages";
import { SettingTooltip } from "../settings_form/SettingTooltip";
import { squaresOfRectangle, type Square } from "../viewer/view_squares";
import "./view_features.css";

export interface ByNumbersProps {
  /** The active feature's name; null while there is none (Fill and Clear then wait). */
  featureName: string | null;
  onFill: (squares: Square[]) => void;
  onClear: (squares: Square[]) => void;
  /** The features have not been read, or cannot be saved now: Fill and Clear wait. */
  disabled: boolean;
  /** Why they cannot be saved now (a run is in progress), given as the buttons' title; null otherwise. */
  disabledReason: string | null;
}

type Key = "from" | "to" | "bottom" | "top";

export function ByNumbers({ featureName, onFill, onClear, disabled, disabledReason }: ByNumbersProps) {
  const [texts, setTexts] = useState<Record<Key, string>>({ from: "0", to: "10", bottom: "0", top: "10" });
  const numbers = (["from", "to", "bottom", "top"] as const).map((key) => (texts[key].trim() === "" ? NaN : Number(texts[key].replace(",", "."))));
  const valid = numbers.every(Number.isFinite);
  const squares = () => squaresOfRectangle(numbers[0], numbers[1], numbers[2], numbers[3]);
  const field = (key: Key, label: string) => (
    <input className="setting-number" inputMode="decimal" value={texts[key]} aria-label={featureName === null ? label : messages.byNumbersField(label, featureName)}
           onChange={(event) => setTexts({ ...texts, [key]: event.target.value })} />
  );
  return (
    <div className="by-numbers" role="group" aria-label={messages.viewFeaturesByNumbers}>
      <span className="by-numbers-range">{messages.byNumbersBearing} {field("from", messages.byNumbersFrom)} {messages.byNumbersRangeTo} {field("to", messages.byNumbersTo)} °</span>
      <span className="by-numbers-range">{messages.byNumbersAltitude} {field("bottom", messages.byNumbersBottom)} {messages.byNumbersRangeTo} {field("top", messages.byNumbersTop)} °</span>
      <SettingTooltip settingLabel={messages.viewFeaturesByNumbers} help={messages.viewFeaturesByNumbersHelp} />
      <button type="button" className="secondary-button" disabled={disabled || !valid || featureName === null} title={disabledReason ?? messages.byNumbersFillTitle}
              onClick={() => onFill(squares())}>{messages.byNumbersFill}</button>
      <button type="button" className="secondary-button" disabled={disabled || !valid || featureName === null} title={disabledReason ?? messages.byNumbersClearTitle}
              onClick={() => onClear(squares())}>{messages.byNumbersClear}</button>
    </div>
  );
}
