// The Distant features section of Inputs, where the project's view features are made, whichever Views
// criterion keeps them in view; the main view paints them (a view of its own would need a second renderer and a copy of every layer), with the tools in a bar over it (DrawingBar.tsx; use_view_features_editor.ts gives
// this section, the bar and that painting). Top to bottom: how many features there are with an (i) that says what they are and Add feature,
// the list with the active feature's details under its row, and the eye height.
// Ctrl+Z, Ctrl+Y and Ctrl+Shift+Z undo and redo while the pointer or the focus is in the pane or in the bar and the focus is not in a text field, or
// while a painting tool is on and the pointer is in the view (*viewTakesKeys*); otherwise they go where they went before.
import { useEffect, useEffectEvent, useRef } from "react";
import type { ViewFeatureJson } from "../api_client/client";
import { messages } from "../messages";
import { SettingTooltip } from "../settings_form/SettingTooltip";
import { EyeHeightField } from "./EyeHeightField";
import { FeatureDetails } from "./FeatureDetails";
import { FeatureList } from "./FeatureList";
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
  onUndo: () => void;
  onRedo: () => void;
  /** The eye height, and whether the eye is inside a building; null without a maximum volume (nothing is painted). */
  eye: {
    top: number; eyeHeightM: number | null; defaultEyeHeightM: number; onEyeHeight: (metres: number | null) => void; disabled: boolean; enclosed: boolean;
  } | null;
  /** A painting tool is on and the pointer is in the view, or the drawing bar holds the pointer or the focus: the keys of undo and redo come here. */
  viewTakesKeys: boolean;
}

// The fields that take Ctrl+Z for themselves: those a key types into
const FIELDS_THAT_TYPE_NOT = new Set(["checkbox", "radio", "button", "submit", "reset", "color", "range", "file", "image"]);
const typesText = (element: Element | null) => element instanceof HTMLTextAreaElement || element instanceof HTMLSelectElement
  || (element instanceof HTMLInputElement && !FIELDS_THAT_TYPE_NOT.has(element.type)) || (element instanceof HTMLElement && element.isContentEditable);

export function ViewFeaturesPane({ shown, activeId, loaded, problem, onReload, disabledReason, onSelect, onAdd, onChangeFeature, onDelete, onUndo, onRedo, eye,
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
  const undoKey = useEffectEvent(() => onUndo());
  const redoKey = useEffectEvent(() => onRedo());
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

  const usedByOf = (id: number) => criteria.filter((criterion) => (criterion.view_feature_ids ?? []).includes(id)).map((criterion) => criterion.name);
  return (
    <div ref={body} className="view-features-section"
         onPointerEnter={() => { pointerInside.current = true; }} onPointerLeave={() => { pointerInside.current = false; }}>
      <div className="view-features-head">
        {/* Not before the features are read: it does not say there are none before it knows */}
        {loaded && <p className="view-features-count">{shown.length === 0 ? messages.distantFeaturesNone : messages.featureCount(shown.length)}</p>}
        <SettingTooltip settingLabel={messages.viewFeaturesTitle} help={messages.distantFeaturesHelp} />
        <button type="button" className="secondary-button feature-add" data-add-feature disabled={!loaded || disabledReason !== null}
                title={disabledReason ?? undefined} onClick={onAdd}>{messages.addViewFeature}</button>
      </div>
      <FeatureList features={shown} activeId={activeId} onSelect={onSelect} onChange={onChangeFeature} onDelete={remove} usedByOf={usedByOf} disabledReason={disabledReason}
                   detailsOf={(feature) => <FeatureDetails feature={feature} usedBy={usedByOf(feature.id)} onChange={onChangeFeature} disabledReason={disabledReason} />} />
      {problem !== null && <p className="setting-error view-features-problem" role="alert">{problem}</p>}
      {!loaded && problem !== null && (
        <button type="button" className="secondary-button" onClick={onReload}>{messages.viewFeaturesTryAgain}</button>
      )}
      {eye !== null && (
        <EyeHeightField top={eye.top} eyeHeightM={eye.eyeHeightM} defaultEyeHeightM={eye.defaultEyeHeightM} onEyeHeight={eye.onEyeHeight} disabled={eye.disabled} />
      )}
      {eye?.enclosed && <p className="view-features-warning" role="status">{messages.viewFeaturesEyeInBuilding}</p>}
    </div>
  );
}
