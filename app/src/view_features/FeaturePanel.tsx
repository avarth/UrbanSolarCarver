// The panel of the active view feature: its name and colour (saved when a field is left), how many squares it has and where, the
// criteria that keep it in view, the tick "Blocks sun and sky" with its note, and Delete. A feature that criteria pick or that has squares is deleted only after a
// confirmation that names those criteria and the squares lost; one without either goes at once. Each field's accessible name holds
// the feature's name, so a screen reader says which feature a field belongs to. While a run is in progress the fields and Delete are off.
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import type { ViewFeatureJson } from "../api_client/client";
import { DialogButtons, DialogFrame } from "../common/dialogs";
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import { useLatest } from "../hooks/use_latest";
import { listedWithAnd, messages } from "../messages";
import { extentOf, type Square } from "../viewer/view_squares";
import { obstacleNote } from "./obstacle_note";
import "./view_features.css";

/** A text field that keeps what is typed until it is left, then gives it to *commit*, which returns the reason it is refused or null. */
function CommittedField({ label, name, value, commit, className, disabledReason }: {
  label: string; name: string; value: string; commit: (text: string) => string | null; className?: string; disabledReason: string | null;
}) {
  const [draft, setDraft] = useState(value);
  const [problem, setProblem] = useState<string | null>(null);
  const problemId = useId();
  useChangedDuringRender(value, () => { setDraft(value); setProblem(null); });
  const leave = () => {
    if (draft === value) return setProblem(null);
    setProblem(commit(draft));
  };
  return (
    <div className="feature-field">
      <label className="feature-field-label">
        <span>{label}</span>
        <input className={`setting-number ${className ?? ""}`} value={draft} aria-label={messages.viewFeatureFieldLabel(label, name)}
               title={disabledReason ?? undefined} disabled={disabledReason !== null}
               aria-invalid={problem !== null || undefined} aria-describedby={problem === null ? undefined : problemId}
               onChange={(event) => { setDraft(event.target.value); setProblem(null); }} onBlur={leave}
               onKeyDown={(event) => { if (event.key === "Enter") event.currentTarget.blur(); }} />
      </label>
      {problem !== null && <p id={problemId} className="setting-error" role="alert">{problem}</p>}
    </div>
  );
}

function DeleteFeatureDialog({ name, usedBy, squares, onDelete, onClose }: {
  name: string; usedBy: readonly string[]; squares: number; onDelete: () => void; onClose: () => void;
}) {
  const explanationId = useId();
  const remove = (event: FormEvent) => {
    event.preventDefault();
    onDelete();
  };
  return (
    <DialogFrame title={messages.deleteViewFeatureTitle} busy={false} onClose={onClose} describedBy={explanationId}>
      <form className="project-dialog-form" onSubmit={remove}>
        <p id={explanationId}>{messages.deleteViewFeatureExplanation(name, usedBy.length === 0 ? null : listedWithAnd([...usedBy]), squares)}</p>
        <DialogButtons confirmLabel={messages.deleteViewFeature} confirmDisabled={false} busy={false} onCancel={onClose} cancelHasFocus />
      </form>
    </DialogFrame>
  );
}

interface FeaturePanelProps {
  feature: ViewFeatureJson;
  /** The names of the other features. */
  otherNames: readonly string[];
  /** The names of the criteria that keep this feature in view. */
  usedBy: readonly string[];
  onChange: (feature: ViewFeatureJson) => void;
  onDelete: () => void;
  /** Why the feature cannot be changed now (a run is in progress): the fields and Delete are off and give it as their title. */
  disabledReason?: string | null;
}

export function FeaturePanel({ feature, otherNames, usedBy, onChange, onDelete, disabledReason = null }: FeaturePanelProps) {
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const squares = (feature.squares ?? []) as Square[];
  const extent = extentOf(squares);
  const note = obstacleNote(squares);
  const commitName = (text: string) => {
    const name = text.trim();
    if (name === "") return messages.viewFeatureNameEmpty;
    if (otherNames.some((other) => other.toLowerCase() === name.toLowerCase())) return messages.viewFeatureNameTaken;
    if (name !== feature.name) onChange({ ...feature, name });
    return null;
  };
  return (
    <section className="feature-panel" aria-label={feature.name}>
      <CommittedField label={messages.viewFeatureName} name={feature.name} value={feature.name} commit={commitName} className="feature-name-field"
                      disabledReason={disabledReason} />
      <div className="feature-field">
        <label className="feature-field-label">
          <span>{messages.viewFeatureColour}</span>
          <ColourField name={feature.name} value={feature.colour} onCommit={(colour) => onChange({ ...feature, colour })} disabledReason={disabledReason} />
        </label>
      </div>
      <p className="feature-extent">
        {extent === null ? messages.viewFeatureNoSquares
          : messages.viewFeatureExtent(squares.length, extent.bearing[0], extent.bearing[1], extent.altitude[0], extent.altitude[1])}
      </p>
      <p className="feature-used-by">
        <span className="feature-used-by-label">{messages.viewFeatureUsedBy}</span>{" "}
        {usedBy.length === 0 ? messages.viewFeatureUsedByNone : listedWithAnd([...usedBy])}
      </p>
      <label className="feature-obstacle-toggle" title={disabledReason ?? messages.blocksSunAndSkyHint}>
        <input type="checkbox" aria-label={messages.viewFeatureFieldLabel(messages.blocksSunAndSky, feature.name)} checked={feature.blocks_sun_and_sky ?? false}
               disabled={disabledReason !== null} onChange={(event) => onChange({ ...feature, blocks_sun_and_sky: event.target.checked })} />
        <span>{messages.blocksSunAndSky}</span>
      </label>
      {feature.blocks_sun_and_sky && note !== null && <p className="feature-obstacle-note">{note}</p>}
      <button type="button" className="secondary-button feature-delete" disabled={disabledReason !== null} title={disabledReason ?? undefined}
              onClick={() => (usedBy.length > 0 || squares.length > 0 ? setConfirmingDelete(true) : onDelete())}>
        {messages.deleteViewFeature}
      </button>
      {confirmingDelete && <DeleteFeatureDialog name={feature.name} usedBy={usedBy} squares={squares.length} onDelete={onDelete}
                                                onClose={() => setConfirmingDelete(false)} />}
    </section>
  );
}

/**
 * The colour picker: what is picked shows at once and is saved when the picker reports its final value (the browser's own change
 * event, which React's onChange is not: that one fires on every move) or when the field is left; a colour that did not change is not saved.
 */
function ColourField({ name, value, onCommit, disabledReason }: { name: string; value: string; onCommit: (colour: string) => void; disabledReason: string | null }) {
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
    <input ref={field} type="color" className="feature-colour-field" value={draft} aria-label={messages.viewFeatureFieldLabel(messages.viewFeatureColour, name)}
           disabled={disabledReason !== null} title={disabledReason ?? undefined}
           onChange={(event) => setDraft(event.target.value)} onBlur={() => { if (draft !== value) onCommit(draft); }} />
  );
}
