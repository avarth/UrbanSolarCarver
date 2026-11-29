// The panel of the active view feature: its name, colour and ground rule (saved when a field is left; the two fields of the ground show
// only for a feature with a square below the horizon or a value, with how many squares no test point counts), how many squares it has
// and where, the criteria that keep it in view, and Delete. A feature that criteria pick or that has squares is deleted only after a
// confirmation that names those criteria and the squares lost; one without either goes at once. Each field's accessible name holds
// the feature's name, so a screen reader says which feature a field belongs to. While a run is in progress the fields and Delete are off.
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import type { ViewFeatureJson } from "../api_client/client";
import { DialogButtons, DialogFrame } from "../common/dialogs";
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import { useLatest } from "../hooks/use_latest";
import { listedWithAnd, messages } from "../messages";
import { extentOf, middleAltitudeDeg, type Square } from "../viewer/view_squares";
import "./view_features.css";

/** What a field of metres holds once left: the number, null for an empty field, or the reason it is refused. */
function metresOf(text: string, mustBePositive: boolean): { value: number | null } | { problem: string } {
  const trimmed = text.trim();
  if (trimmed === "") return { value: null };
  const value = Number(trimmed.replace(",", "."));
  if (!Number.isFinite(value)) return { problem: messages.viewFeatureNotNumber };
  if (mustBePositive && value <= 0) return { problem: messages.viewFeatureNeedsPositive };
  return { value };
}

const textOf = (metres: number | null | undefined) => (metres == null ? "" : String(metres));

/** A text field that keeps what is typed until it is left, then gives it to *commit*, which returns the reason it is refused or null. */
function CommittedField({ label, name, value, help, commit, className, disabledReason }: {
  label: string; name: string; value: string; help?: string; commit: (text: string) => string | null; className?: string; disabledReason: string | null;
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
               title={disabledReason ?? help} disabled={disabledReason !== null}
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
  /** The steepest altitude (degrees) the highest test point counts for this feature (painting.ts, countedLimitDeg); null: no limit known. */
  countedLimitDeg?: number | null;
  /** The feature's squares as saved, without a stroke in progress: the ground fields and the count follow them, so they do not come and go mid-stroke. */
  savedSquares?: readonly [number, number][];
}

export function FeaturePanel({ feature, otherNames, usedBy, onChange, onDelete, disabledReason = null, countedLimitDeg = null, savedSquares = feature.squares ?? [] }: FeaturePanelProps) {
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const squares = (feature.squares ?? []) as Square[];
  const extent = extentOf(squares);
  const groundShown = savedSquares.some((square) => middleAltitudeDeg(square) < 0) || feature.starts_at_m != null || feature.level_m != null;
  const uncounted = countedLimitDeg === null ? 0 : savedSquares.filter((square) => middleAltitudeDeg(square) < countedLimitDeg).length;
  // Rounded before it is written, so a limit just under 0 reads 0.0, not -0.0
  const limitText = countedLimitDeg === null ? "" : (Math.round(countedLimitDeg * 10) / 10 + 0).toFixed(1);
  const commitName = (text: string) => {
    const name = text.trim();
    if (name === "") return messages.viewFeatureNameEmpty;
    if (otherNames.some((other) => other.toLowerCase() === name.toLowerCase())) return messages.viewFeatureNameTaken;
    if (name !== feature.name) onChange({ ...feature, name });
    return null;
  };
  const commitMetres = (field: "starts_at_m" | "level_m") => (text: string) => {
    const parsed = metresOf(text, field === "starts_at_m");
    if ("problem" in parsed) return parsed.problem;
    if (parsed.value !== (feature[field] ?? null)) onChange({ ...feature, [field]: parsed.value });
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
      {groundShown && (
        <>
          <h3 className="feature-ground-heading">{messages.viewFeatureGroundHeading}</h3>
          <p className="feature-ground-note">{messages.viewFeatureGroundNote}</p>
          <CommittedField label={messages.viewFeatureStartsAt} name={feature.name} value={textOf(feature.starts_at_m)} help={messages.viewFeatureStartsAtHelp}
                          commit={commitMetres("starts_at_m")} disabledReason={disabledReason} />
          <CommittedField label={messages.viewFeatureLevel} name={feature.name} value={textOf(feature.level_m)} help={messages.viewFeatureLevelHelp}
                          commit={commitMetres("level_m")} disabledReason={disabledReason} />
          {countedLimitDeg !== null && savedSquares.length > 0 && (
            <p className="feature-counted">
              {uncounted === 0 ? messages.viewFeatureAllCounted : messages.viewFeatureCounted(limitText, uncounted, savedSquares.length)}
            </p>
          )}
        </>
      )}
      <p className="feature-extent">
        {extent === null ? messages.viewFeatureNoSquares
          : messages.viewFeatureExtent(squares.length, extent.bearing[0], extent.bearing[1], extent.altitude[0], extent.altitude[1])}
      </p>
      <p className="feature-used-by">
        <span className="feature-used-by-label">{messages.viewFeatureUsedBy}</span>{" "}
        {usedBy.length === 0 ? messages.viewFeatureUsedByNone : listedWithAnd([...usedBy])}
      </p>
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
