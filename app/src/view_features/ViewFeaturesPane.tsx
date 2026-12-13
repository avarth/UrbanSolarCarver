// The Distant features section of Inputs (design/inputs-panels.md), where the project's view features are made, whichever Views
// criterion keeps them in view; the main view paints them (use_view_features_editor.ts gives both this section and that painting). Top
// to bottom: how many features there are with an (i) that says what they are, the list, the panel of the active feature, the tools
// (PaintTools) with their status line and the note on the grey picture, then folded: the eye height and the form that fills squares by
// numbers.
// Ctrl+Z, Ctrl+Y and Ctrl+Shift+Z undo and redo while the pointer or the focus is in the pane and the focus is not in a text field, or
// while a painting tool is on and the pointer is in the view (*viewTakesKeys*); otherwise they go where they went before.
import { useEffect, useEffectEvent, useRef } from "react";
import type { ViewFeatureJson } from "../api_client/client";
import { messages } from "../messages";
import { SettingTooltip } from "../settings_form/SettingTooltip";
import type { Square } from "../viewer/view_squares";
import { ByNumbers } from "./ByNumbers";
import { EyeHeightField, metresText } from "./EyeHeightField";
import { FeatureList } from "./FeatureList";
import { FeaturePanel } from "./FeaturePanel";
import { PaintTools, type PaintToolsProps } from "./PaintTools";
import "./view_features.css";

export interface ViewFeaturesPaneProps {
  /** The features with the stroke in progress applied, as the list and the panel show them. */
  shown: readonly ViewFeatureJson[];
  activeId: number | null;
  /** The features have been read; until then nothing that saves works. */
  loaded: boolean;
  /** Why the last read or save failed; null when none did. */
  problem: string | null;
  onReload: () => void;
  /** Why nothing can be saved now (a run is in progress); null when it can. */
  disabledReason: string | null;
  onSelect: (id: number | null) => void;
  onAdd: () => void;
  onChangeFeature: (changed: ViewFeatureJson) => void;
  /** Deletes the feature; returns the id of the one now active, null when none is left. */
  onDelete: (id: number) => number | null;
  tools: PaintToolsProps;
  /** The eye height, and whether the eye is inside a building; null without a maximum volume (nothing is painted). */
  eye: {
    top: number; eyeHeightM: number | null; defaultEyeHeightM: number; onEyeHeight: (metres: number | null) => void; disabled: boolean; enclosed: boolean;
  } | null;
  byNumbers: { disabled: boolean; onFill: (squares: Square[]) => void; onClear: (squares: Square[]) => void };
  /** A painting tool is on and the pointer is in the view: the keys of undo and redo come here. */
  viewTakesKeys: boolean;
}

// The fields that take Ctrl+Z for themselves: those a key types into
const FIELDS_THAT_TYPE_NOT = new Set(["checkbox", "radio", "button", "submit", "reset", "color", "range", "file", "image"]);
const typesText = (element: Element | null) => element instanceof HTMLTextAreaElement || element instanceof HTMLSelectElement
  || (element instanceof HTMLInputElement && !FIELDS_THAT_TYPE_NOT.has(element.type)) || (element instanceof HTMLElement && element.isContentEditable);

export function ViewFeaturesPane({ shown, activeId, loaded, problem, onReload, disabledReason, onSelect, onAdd, onChangeFeature, onDelete, tools, eye, byNumbers,
  viewTakesKeys, criteria }: ViewFeaturesPaneProps & {
  /** The project's criteria, to name those that keep a feature in view. */
  criteria: readonly { id: string; name: string; view_feature_ids?: number[] }[];
}) {
  const body = useRef<HTMLDivElement>(null);
  // Where the focus goes once a delete has taken its row: the feature that follows, or the button that adds one.
  const focusAfterDelete = useRef<number | "add" | null>(null);
  useEffect(() => {
    if (focusAfterDelete.current === null) return;
    const target = focusAfterDelete.current === "add" ? "[data-add-feature]" : `[data-feature-id="${focusAfterDelete.current}"]`;
    body.current?.querySelector<HTMLElement>(target)?.focus();
    focusAfterDelete.current = null;
  }, [shown]);
  const remove = (id: number) => { focusAfterDelete.current = onDelete(id) ?? "add"; };

  const pointerInside = useRef(false);
  const undoKey = useEffectEvent(() => tools.onUndo());
  const redoKey = useEffectEvent(() => tools.onRedo());
  const fromView = useEffectEvent(() => viewTakesKeys);
  useEffect(() => {
    const keys = (event: KeyboardEvent) => {
      if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
      const key = event.key.toLowerCase();
      const isUndo = key === "z" && !event.shiftKey, isRedo = key === "y" || (key === "z" && event.shiftKey);
      if (!isUndo && !isRedo) return;
      const focused = document.activeElement;
      const focusInside = focused !== null && body.current !== null && body.current.contains(focused);
      if ((!pointerInside.current && !focusInside && !fromView()) || typesText(focused)) return;
      event.preventDefault();
      if (isUndo) undoKey();
      else redoKey();
    };
    document.addEventListener("keydown", keys);
    return () => document.removeEventListener("keydown", keys);
  }, []);

  const active = shown.find((feature) => feature.id === activeId) ?? null;
  return (
    <div ref={body} className="view-features-section"
         onPointerEnter={() => { pointerInside.current = true; }} onPointerLeave={() => { pointerInside.current = false; }}>
      <div className="view-features-head">
        {/* Not before the features are read: it does not say there are none before it knows */}
        {loaded && <p className="view-features-count">{shown.length === 0 ? messages.distantFeaturesNone : messages.featureCount(shown.length)}</p>}
        <SettingTooltip settingLabel={messages.viewFeaturesTitle} help={messages.distantFeaturesHelp} />
      </div>
      <FeatureList features={shown} activeId={active?.id ?? null} onSelect={onSelect} onAdd={onAdd} disabled={!loaded || disabledReason !== null}
                   disabledReason={disabledReason} />
      {problem !== null && <p className="setting-error view-features-problem" role="alert">{problem}</p>}
      {!loaded && problem !== null && (
        <button type="button" className="secondary-button" onClick={onReload}>{messages.viewFeaturesTryAgain}</button>
      )}
      {active !== null && (
        <FeaturePanel key={active.id} feature={active} otherNames={shown.filter((feature) => feature.id !== active.id).map((feature) => feature.name)}
                      usedBy={criteria.filter((criterion) => (criterion.view_feature_ids ?? []).includes(active.id)).map((criterion) => criterion.name)}
                      onChange={onChangeFeature} onDelete={() => remove(active.id)} disabledReason={disabledReason} />
      )}
      <PaintTools {...tools} />
      {eye !== null && (
        <p className={eye.enclosed ? "view-features-warning" : "view-features-note"} role={eye.enclosed ? "status" : undefined}>
          {eye.enclosed ? messages.viewFeaturesEyeInBuilding : messages.viewFeaturesSkylineNote}
        </p>
      )}
      {eye !== null && (
        <details className="view-features-fold">
          <summary>{messages.viewFeaturesEyeHeightFolded(metresText(eye.eyeHeightM ?? eye.defaultEyeHeightM))}</summary>
          <EyeHeightField top={eye.top} eyeHeightM={eye.eyeHeightM} defaultEyeHeightM={eye.defaultEyeHeightM} onEyeHeight={eye.onEyeHeight} disabled={eye.disabled} />
        </details>
      )}
      <details className="view-features-fold">
        <summary title={messages.viewFeaturesByNumbersHelp}>{messages.viewFeaturesByNumbers}</summary>
        <ByNumbers featureName={active?.name ?? null} disabled={byNumbers.disabled} disabledReason={disabledReason} onFill={byNumbers.onFill}
                   onClear={byNumbers.onClear} heading={false} />
      </details>
    </div>
  );
}
