// The eye height in the Distant features section of Inputs: how high above the base of the maximum volume the band and its grey picture are seen from.
// It shows the workspace's default while none is saved (shown, not saved); a typed height is saved with the features when the field is
// left, an emptied field goes back to the default. A line under it says it is only for this drawing.
import { useId, useState } from "react";
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import { messages } from "../messages";
import "./view_features.css";

/** A height in metres as the field shows it: to the centimetre, without trailing zeros. */
export const metresText = (metres: number) => String(Math.round(metres * 100) / 100);

export function EyeHeightField({ top, eyeHeightM, defaultEyeHeightM, onEyeHeight, disabled }: {
  /** The height of the maximum volume: the highest eye. */
  top: number;
  /** The saved height; null: *defaultEyeHeightM*. */
  eyeHeightM: number | null;
  defaultEyeHeightM: number;
  /** A height typed in the field, once it is left; null when it is emptied (back to the default). */
  onEyeHeight: (metres: number | null) => void;
  disabled: boolean;
}) {
  const shown = metresText(eyeHeightM ?? defaultEyeHeightM);
  const [draft, setDraft] = useState(shown);
  const [problem, setProblem] = useState<string | null>(null);
  const problemId = useId();
  useChangedDuringRender(shown, () => { setDraft(shown); setProblem(null); });
  const leave = () => {
    const text = draft.trim();
    if (text === shown) return setProblem(null);
    if (text === "") {
      setDraft(shown);
      if (eyeHeightM !== null) onEyeHeight(null);
      return setProblem(null);
    }
    const metres = Number(text.replace(",", "."));
    if (!Number.isFinite(metres)) return setProblem(messages.viewFeatureNotNumber);
    if (metres < 0 || metres > top) return setProblem(messages.viewFeaturesEyeHeightOutOfRange(metresText(top)));
    setProblem(null);
    onEyeHeight(metres);
  };
  return (
    <div className="view-features-eye">
      <label className="feature-field-label">
        <span>{messages.viewFeaturesEyeHeight}</span>
        <input className="setting-number" value={draft} inputMode="decimal" disabled={disabled} aria-label={messages.viewFeaturesEyeHeight} title={messages.viewFeaturesEyeHeightHelp}
               aria-invalid={problem !== null || undefined} aria-describedby={problem === null ? undefined : problemId}
               onChange={(event) => { setDraft(event.target.value); setProblem(null); }} onBlur={leave}
               onKeyDown={(event) => { if (event.key === "Enter") event.currentTarget.blur(); }} />
      </label>
      {problem !== null && <p id={problemId} className="setting-error" role="alert">{problem}</p>}
      <p className="view-features-eye-note">{messages.viewFeaturesEyeHeightNote}</p>
    </div>
  );
}
