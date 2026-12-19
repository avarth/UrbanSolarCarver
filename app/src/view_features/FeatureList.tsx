// The list of the project's view features: each row a colour, the name and the number of squares, with a small mark after the name of a
// feature that blocks sun and sky, and a menu with Rename (in a dialog), Color and Delete. The active row is marked and its feature's
// details are drawn under it (*detailsOf*). A feature that criteria pick or that has squares is deleted only after a confirmation that
// names those criteria and the squares lost; one without either goes at once. While a run is in progress the menu's items wait.
import { useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import type { ViewFeatureJson } from "../api_client/client";
import { ActionMenu } from "../common/ActionMenu";
import { DialogButtons, DialogFrame } from "../common/dialogs";
import { listedWithAnd, messages } from "../messages";
import { ColorField } from "./ColorField";
import "./view_features.css";

interface FeatureListProps {
  features: readonly ViewFeatureJson[];
  activeId: number | null;
  onSelect: (id: number) => void;
  onChange: (feature: ViewFeatureJson) => void;
  onDelete: (id: number) => void;
  /** The names of the criteria that keep a feature in view. */
  usedByOf: (id: number) => readonly string[];
  /** What is drawn under the active feature's row. */
  detailsOf: (feature: ViewFeatureJson) => ReactNode;
  /** Why nothing can be saved now (a run is in progress); null when it can. */
  disabledReason: string | null;
}

export function FeatureList({ features, activeId, onSelect, onChange, onDelete, usedByOf, detailsOf, disabledReason }: FeatureListProps) {
  const [dialog, setDialog] = useState<{ kind: "rename" | "delete"; id: number } | null>(null);
  const list = useRef<HTMLUListElement>(null);
  const asked = features.find((feature) => feature.id === dialog?.id) ?? null;
  const choose = (feature: ViewFeatureJson, key: string) => {
    if (key === "rename") setDialog({ kind: "rename", id: feature.id });
    else if (key === "color") openPicker(list.current?.querySelector<HTMLInputElement>(`[data-color-of="${feature.id}"]`) ?? null);
    else if (usedByOf(feature.id).length > 0 || squaresOf(feature) > 0) setDialog({ kind: "delete", id: feature.id });
    else onDelete(feature.id);
  };
  if (features.length === 0) return null;
  return (
    <>
      <ul ref={list} className="feature-list" aria-label={messages.viewFeatureListLabel}>
        {features.map((feature) => {
          const squares = squaresOf(feature), active = feature.id === activeId;
          return (
            <li key={feature.id} className={active ? "feature-item feature-item-active" : "feature-item"}>
              <div className="feature-line">
                <button type="button" className="feature-row" data-feature-id={feature.id} aria-current={active ? "true" : undefined}
                        aria-label={messages.viewFeatureRowLabel(feature.name, squares, feature.blocks_sun_and_sky)} onClick={() => onSelect(feature.id)}>
                  <span className="feature-swatch" style={{ background: feature.colour }} aria-hidden="true" />
                  <span className="feature-row-name">{feature.name}</span>
                  {feature.blocks_sun_and_sky && <span className="feature-row-obstacle" title={messages.blocksSunAndSky} aria-hidden="true">{"◐"}</span>}
                  <span className="feature-row-count" title={messages.viewFeatureSquareCount(squares)} aria-hidden="true">{squares}</span>
                </button>
                <ColorField id={feature.id} name={feature.name} value={feature.colour} onCommit={(colour) => onChange({ ...feature, colour })} disabled={disabledReason !== null} />
                <ActionMenu label={messages.viewFeatureActions(feature.name)} symbol={<span aria-hidden="true">⋯</span>} onChoose={(key) => choose(feature, key)}
                            items={[
                              { key: "rename", label: messages.renameViewFeature, disabledReason },
                              { key: "color", label: messages.viewFeatureColor, disabledReason },
                              { key: "delete", label: messages.deleteViewFeatureItem, disabledReason },
                            ]} />
              </div>
              {active && detailsOf(feature)}
            </li>
          );
        })}
      </ul>
      {asked !== null && dialog?.kind === "rename" && (
        <RenameFeatureDialog name={asked.name} otherNames={features.filter(({ id }) => id !== asked.id).map(({ name }) => name)}
                             onRename={(name) => { setDialog(null); onChange({ ...asked, name }); }} onClose={() => setDialog(null)} />
      )}
      {asked !== null && dialog?.kind === "delete" && (
        <DeleteFeatureDialog name={asked.name} usedBy={usedByOf(asked.id)} squares={squaresOf(asked)} onDelete={() => { setDialog(null); onDelete(asked.id); }}
                             onClose={() => setDialog(null)} />
      )}
    </>
  );
}

const squaresOf = (feature: ViewFeatureJson) => feature.squares?.length ?? 0;

/** Opens the browser's colour picker of *field*, which the row does not show. */
function openPicker(field: HTMLInputElement | null) {
  try {
    field?.showPicker();
  } catch {
    field?.click();      // a browser that refuses showPicker here opens it on a click
  }
}

function RenameFeatureDialog({ name, otherNames, onRename, onClose }: { name: string; otherNames: readonly string[]; onRename: (name: string) => void; onClose: () => void }) {
  const [draft, setDraft] = useState(name);
  const problemId = useId();
  const typed = draft.trim();
  const problem = typed === "" ? messages.viewFeatureNameEmpty
    : otherNames.some((other) => other.toLowerCase() === typed.toLowerCase()) ? messages.viewFeatureNameTaken : null;
  const rename = (event: FormEvent) => {
    event.preventDefault();
    if (problem === null && typed !== name) onRename(typed);
  };
  return (
    <DialogFrame title={messages.renameViewFeatureTitle(name)} busy={false} onClose={onClose}>
      <form className="project-dialog-form" onSubmit={rename}>
        <input type="text" className="setting-number project-dialog-field" aria-label={messages.viewFeatureName} value={draft} data-autofocus
               aria-invalid={problem !== null || undefined} aria-describedby={problem === null ? undefined : problemId}
               onChange={(event) => setDraft(event.target.value)} />
        {problem !== null && <p id={problemId} className="setting-error" role="alert">{problem}</p>}
        <DialogButtons confirmLabel={messages.renameViewFeature} confirmDisabled={problem !== null || typed === name} busy={false} onCancel={onClose} />
      </form>
    </DialogFrame>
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
