// The window "View features": one place, floating over the app, where the project's view features are made, whichever Views criterion
// keeps them in view. Left: the list, and the panel of the active feature. Right: the tools (PaintTools), the 3D view of the band
// (ViewFeaturesViewport) and the form that fills squares by numbers. The features are the hook's (ProjectWorkspace holds it once). A stroke
// is shown as a draft while the button is down and saved once on release. Undo and redo (the buttons, Ctrl+Z, Ctrl+Y and Ctrl+Shift+Z
// while the pointer or the focus is in the window and the focus is not in a text field) step through the strokes and the fills and
// clears by numbers, restoring the squares of every feature; the steps last while the window is open and go when a refused save brings
// the stored list back. The tools change only the active feature: adding gives it the squares no feature holds, and the line under the
// view says how many squares of other features a stroke or a Fill left as they were, until the pointer next moves over the wall. The
// toggle "Include below the horizon" is off unless chosen or a feature has squares below the horizon; off, the band, the tools and a
// Fill keep to the horizon and up, and turning it off takes the squares below the horizon from every feature (one step of undo).
// While a run is in progress (disabledReason) every control that would save is off and says why: the service refuses a save then.
import { useEffect, useEffectEvent, useMemo, useRef, useState } from "react";
import type { ViewFeatureJson } from "../api_client/client";
import { FloatingWindow } from "../common/FloatingWindow";
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import { messages } from "../messages";
import type { BaseImagePicture } from "../viewer/base_image_layer";
import type { Hemisphere } from "../viewer/sky_dome";
import { isBelowHorizon, withoutSquares, withSquares, type Square } from "../viewer/view_squares";
import { ByNumbers } from "./ByNumbers";
import { FeatureList } from "./FeatureList";
import { FeaturePanel } from "./FeaturePanel";
import { newFeature } from "./new_feature";
import {
  heldByOthers, history, restoreSquares, squaresChanged, squaresOfFeatures, strokeApplied, type SquaresOfFeatures, type Stroke, type Tool,
} from "./painting";
import { PaintTools } from "./PaintTools";
import type { ViewFeaturesHook } from "./use_view_features";
import { boundsOfGeometry, ViewFeaturesViewport, type ViewportGeometry } from "./ViewFeaturesViewport";
import "./view_features.css";

const STORAGE_KEY = "usc.viewFeaturesWindow";
// The first size, when none is remembered: most of the app's window, so the 3D view has room
const INITIAL_SHARE = { width: 0.7, height: 0.75 };
const initialSize = () => ({ width: Math.round(window.innerWidth * INITIAL_SHARE.width), height: Math.round(window.innerHeight * INITIAL_SHARE.height) });
// The fields that take Ctrl+Z for themselves: those a key types into
const FIELDS_THAT_TYPE_NOT = new Set(["checkbox", "radio", "button", "submit", "reset", "color", "range", "file", "image"]);
const typesText = (element: Element | null) => element instanceof HTMLTextAreaElement || element instanceof HTMLSelectElement
  || (element instanceof HTMLInputElement && !FIELDS_THAT_TYPE_NOT.has(element.type)) || (element instanceof HTMLElement && element.isContentEditable);

/**
 * *stored* with the fields of *edited* other than its squares: the panel shows the feature with the stroke in progress, and a field it
 * commits mid-stroke must not save the half stroke's squares.
 */
function fieldsOnto(stored: ViewFeatureJson, edited: ViewFeatureJson): ViewFeatureJson {
  const { squares: _shownSquares, ...fields } = edited;
  return { ...stored, ...fields };
}

/** A step of undo: the squares of every feature before it and after it. */
interface Step {
  before: SquaresOfFeatures;
  after: SquaresOfFeatures;
}

interface ViewFeaturesWindowProps {
  features: ViewFeaturesHook;
  /** The active feature's id; null for none. */
  activeId: number | null;
  onActivate: (id: number | null) => void;
  /** The project's criteria, to name those that keep a feature in view. */
  criteria: readonly { id: string; name: string; view_feature_ids?: number[] }[];
  /** What the 3D view draws: the workspace's geometry, North (degrees) and the scene's hemisphere. */
  geometry: ViewportGeometry;
  north: number;
  hemisphere: Hemisphere | null;
  /** The base image as the main view shows it, drawn under the band too; null or absent: none. */
  baseImage?: BaseImagePicture | null;
  /** The eye's height (m above the base of the maximum volume) while none is saved, as the main view's band has it. */
  defaultEyeHeightM: number;
  /** Why nothing can be saved now (a run is in progress); null when it can. */
  disabledReason?: string | null;
  onClose: () => void;
}

export function ViewFeaturesWindow({ features, activeId, onActivate, criteria, geometry, north, hemisphere, defaultEyeHeightM, disabledReason = null,
  baseImage = null, onClose }: ViewFeaturesWindowProps) {
  const body = useRef<HTMLDivElement>(null);
  // Where the focus goes once a delete has taken its row: the feature that follows, or the button that adds one.
  const focusAfterDelete = useRef<number | "add" | null>(null);
  useEffect(() => {
    if (focusAfterDelete.current === null) return;
    const target = focusAfterDelete.current === "add" ? "[data-add-feature]" : `[data-feature-id="${focusAfterDelete.current}"]`;
    body.current?.querySelector<HTMLElement>(target)?.focus();
    focusAfterDelete.current = null;
  }, [features.features]);

  const list = features.features;
  const stored = list.find((feature) => feature.id === activeId) ?? null;
  const [chosenTool, setTool] = useState<Tool>("look");
  const frozen = disabledReason !== null;
  const paintingOff = !features.loaded || stored === null || frozen;
  const tool = paintingOff ? "look" : chosenTool;
  // The stroke in progress, drawn over the list as it is
  const [draft, setDraft] = useState<Stroke | null>(null);
  const shown = useMemo(() => (draft === null || stored === null ? list : strokeApplied(list, stored.id, draft)), [list, stored, draft]);
  const active = shown.find((feature) => feature.id === activeId) ?? null;
  // The band shows the saved squares; the stroke is drawn over it by itself, so a drag does not build the band again
  const bandFeatures = useMemo(() => list.map(({ id, name, colour, squares = [] }) => ({ id, name, colour, squares })), [list]);
  const replace = (next: typeof list) => features.change({ features: next });

  // The steps of undo, kept in one object that changes in place (the count makes the buttons follow); a new one after a refused save
  const [steps, setSteps] = useState(() => history<Step>());
  const [, setStepCount] = useState(0);
  useChangedDuringRender(features.revertCount, () => setSteps(history<Step>()));
  const stepped = () => setStepCount((count) => count + 1);
  /** Saves *next* as one step of undo, when it changes a square. */
  const changeSquares = (next: ViewFeatureJson[]) => {
    if (!squaresChanged(list, next)) return;
    steps.push({ before: squaresOfFeatures(list), after: squaresOfFeatures(next) });
    stepped();
    replace(next);
  };
  // What the last stroke or Fill left to other features, said under the view until the pointer next moves over the wall, another
  // feature is selected, or a step is undone or redone
  const [leftNote, setLeftNote] = useState<string | null>(null);
  useChangedDuringRender(stored?.id ?? null, () => setLeftNote(null));
  const undo = () => {
    if (frozen) return;
    const step = steps.undo();
    if (step === null) return;
    stepped();
    setLeftNote(null);
    replace(restoreSquares(list, step.before));
  };
  const redo = () => {
    if (frozen) return;
    const step = steps.redo();
    if (step === null) return;
    stepped();
    setLeftNote(null);
    replace(restoreSquares(list, step.after));
  };
  const noteLeft = (squares: readonly Square[] | null) => {
    const left = squares === null || stored === null ? null : heldByOthers(list, stored.id, squares);
    setLeftNote(left === null || left.count === 0 ? null : messages.viewFeaturesLeftAsTheyAre(left.count, left.names));
  };
  const finishStroke = (stroke: Stroke) => {
    setDraft(null);
    noteLeft(stroke.clears ? null : stroke.squares);
    if (stored !== null) changeSquares(strokeApplied(list, stored.id, stroke));
  };

  // The toggle "Include below the horizon": on while chosen, and always while a feature has squares there, so no square is ever on a
  // part of the band that is not drawn. Turning it off takes those squares from every feature, as one step of undo.
  const [belowChosen, setBelowChosen] = useState(false);
  const featuresBelow = list.filter((feature) => (feature.squares ?? []).some(isBelowHorizon));
  const belowHorizon = belowChosen || featuresBelow.length > 0;
  const switchBelowHorizon = (on: boolean) => {
    setBelowChosen(on);
    if (on || featuresBelow.length === 0) return;
    const taken = featuresBelow.reduce((count, feature) => count + (feature.squares ?? []).filter(isBelowHorizon).length, 0);
    changeSquares(list.map((feature) => ({ ...feature, squares: (feature.squares ?? []).filter((square) => !isBelowHorizon(square)) })));
    setLeftNote(messages.viewFeaturesTookBelowHorizon(taken, featuresBelow.map((feature) => feature.name).join(", ")));
  };

  const pointerInside = useRef(false);
  const undoKey = useEffectEvent(undo);
  const redoKey = useEffectEvent(redo);
  useEffect(() => {
    const keys = (event: KeyboardEvent) => {
      if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
      const key = event.key.toLowerCase();
      const isUndo = key === "z" && !event.shiftKey, isRedo = key === "y" || (key === "z" && event.shiftKey);
      if (!isUndo && !isRedo) return;
      const focused = document.activeElement;
      const focusInside = focused !== null && body.current !== null && body.current.contains(focused);
      if ((!pointerInside.current && !focusInside) || typesText(focused)) return;
      event.preventDefault();
      if (isUndo) undoKey();
      else redoKey();
    };
    document.addEventListener("keydown", keys);
    return () => document.removeEventListener("keydown", keys);
  }, []);

  // The lowest ground of the model, which the ground distance under the pointer is measured to: the lowest elevation of the terrain,
  // else the base of the maximum volume
  const lowestGroundZ = useMemo(() => boundsOfGeometry(geometry.terrain ?? geometry.maxVolume)?.[0][2] ?? null, [geometry.terrain, geometry.maxVolume]);

  const add = () => {
    const added = newFeature(list, features.nextId);
    replace([...list, added]);
    onActivate(added.id);
  };
  const remove = (id: number) => {
    const at = list.findIndex((feature) => feature.id === id);
    const following = list[at + 1] ?? list[at - 1] ?? null;
    replace(list.filter((feature) => feature.id !== id));
    onActivate(following?.id ?? null);
    focusAfterDelete.current = following?.id ?? "add";
  };

  return (
    <FloatingWindow title={messages.viewFeaturesTitle} onClose={onClose} storageKey={STORAGE_KEY} initial={initialSize()}>
      <div ref={body} className="view-features" onPointerEnter={() => { pointerInside.current = true; }} onPointerLeave={() => { pointerInside.current = false; }}>
        <div className="view-features-side">
          <FeatureList features={shown} activeId={active?.id ?? null} onSelect={onActivate} onAdd={add} disabled={!features.loaded || frozen}
                       disabledReason={disabledReason} />
          {features.problem !== null && <p className="setting-error" role="alert">{features.problem}</p>}
          {!features.loaded && features.problem !== null && (
            <button type="button" className="secondary-button" onClick={features.reload}>{messages.viewFeaturesTryAgain}</button>
          )}
          {active !== null && (
            <FeaturePanel key={active.id} feature={active} otherNames={list.filter((feature) => feature.id !== active.id).map((feature) => feature.name)}
                          usedBy={criteria.filter((criterion) => (criterion.view_feature_ids ?? []).includes(active.id)).map((criterion) => criterion.name)}
                          onChange={(changed) => replace(list.map((feature) => (feature.id === changed.id ? fieldsOnto(feature, changed) : feature)))}
                          onDelete={() => remove(active.id)} disabledReason={disabledReason} />
          )}
        </div>
        <div className="view-features-main">
          <PaintTools tool={tool} onTool={setTool} paintingOff={paintingOff} noFeature={features.loaded && stored === null} disabledReason={disabledReason}
                      canUndo={!frozen && steps.canUndo()} canRedo={!frozen && steps.canRedo()} onUndo={undo} onRedo={redo}
                      belowHorizon={belowHorizon} onBelowHorizon={switchBelowHorizon} />
          <ViewFeaturesViewport geometry={geometry} north={north} hemisphere={hemisphere} features={bandFeatures} activeId={active?.id ?? null}
                                eyeHeightM={features.eyeHeightM} defaultEyeHeightM={defaultEyeHeightM} onEyeHeight={(eyeHeightM) => features.change({ eyeHeightM })}
                                eyeHeightDisabled={!features.loaded || frozen} tool={tool} draft={draft} onDraft={setDraft} onStroke={finishStroke}
                                groundLevelZ={lowestGroundZ} note={leftNote} onPointerOverWall={() => setLeftNote(null)} belowHorizon={belowHorizon}
                                baseImage={baseImage} />
          <ByNumbers featureName={active?.name ?? null} disabled={!features.loaded || frozen} disabledReason={disabledReason}
                     onFill={(asked) => {
                       if (stored === null) return;
                       // With the toggle off a Fill keeps to the horizon and up, as the tools do
                       const squares = belowHorizon ? asked : asked.filter((square) => !isBelowHorizon(square));
                       noteLeft(squares);
                       if (squares.length < asked.length) setLeftNote(messages.viewFeaturesFillLeftBelowHorizon);
                       changeSquares(withSquares(list, stored.id, squares));
                     }}
                     onClear={(squares) => {
                       if (stored === null) return;
                       noteLeft(null);
                       changeSquares(withoutSquares(list, stored.id, squares));
                     }} />
        </div>
      </div>
    </FloatingWindow>
  );
}
