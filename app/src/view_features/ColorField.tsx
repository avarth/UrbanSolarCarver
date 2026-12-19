// The colour field of a view feature's row: not seen, under the swatch, so the browser opens its picker there when Color is chosen in the
// row's menu.
import { useEffect, useRef, useState } from "react";
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import { useLatest } from "../hooks/use_latest";
import { messages } from "../messages";
import "./view_features.css";

/**
 * The colour picker: what is picked shows at once and is saved when the picker reports its final value (the browser's own change
 * event, which React's onChange is not: that one fires on every move) or when the field is left; a colour that did not change is not saved.
 */
export function ColorField({ id, name, value, onCommit, disabled }: { id: number; name: string; value: string; onCommit: (colour: string) => void; disabled: boolean }) {
  const [draft, setDraft] = useState(value);
  useChangedDuringRender(value, () => setDraft(value));
  const field = useRef<HTMLInputElement>(null);
  const latest = useLatest({ value, onCommit });
  useEffect(() => {
    const input = field.current!;
    const picked = () => {
      if (input.value !== latest.current.value) latest.current.onCommit(input.value);
    };
    input.addEventListener("change", picked);
    return () => input.removeEventListener("change", picked);
  }, [latest]);
  return (
    <input ref={field} type="color" className="feature-color-field" tabIndex={-1} data-color-of={id} value={draft} disabled={disabled}
           aria-label={messages.viewFeatureFieldLabel(messages.viewFeatureColor, name)}
           onChange={(event) => setDraft(event.target.value)} onBlur={() => { if (draft !== value) onCommit(draft); }} />
  );
}
