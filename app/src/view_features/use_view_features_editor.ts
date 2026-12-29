// The editing of the view features while Inputs shows the Distant features section: what the section shows and does, and what the main view paints
// (a ViewPainting, which ViewerPane draws with BandPainter) with the drawing bar over it (DrawingBar). The features are the hook's (ProjectWorkspace holds it once).
//
// A stroke is shown as a draft while the button is down and saved once on release. Undo and redo (the buttons, and the keys the pane
// takes: Ctrl+Z, Ctrl+Y and Ctrl+Shift+Z) step through the strokes and the fills and clears by numbers, restoring the squares of every
// feature; the steps last while the pane is open and go when a refused save brings the stored list back. The tools change only the
// active feature: adding gives it the squares no feature holds, and the bar's status line says how many squares of other
// features a stroke or a Fill left as they were, until the pointer next moves to another square of the wall. The check box "Include below
// the horizon" is off unless chosen or a feature has squares below the horizon; off, the band, the tools and a Fill keep to the horizon
// and up, and turning it off takes the squares below the horizon from every feature (one step of undo). "Fade surroundings" is off
// when the pane opens and is not saved.
//
// The painting tools share the main view with the site, block, ground and base image tools: choosing one of them calls *endOtherTools*,
// and another tool turned on (*otherToolOn*) sets Look around again. So does a run starting (*disabledReason*), and the section opening.
// While a run is in progress every control that would save is off and says why: the service refuses a save then.
import { createElement, useMemo, useState, type ReactNode } from "react";
import type { BufferGeometry } from "three";
import type { ViewFeatureJson } from "../api_client/client";
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import { useKeyedValue } from "../hooks/use_keyed_value";
import { messages } from "../messages";
import type { Bounds3 } from "../viewer/local_origin";
import { eyeIsEnclosed, eyeOf } from "../viewer/skyline";
import type { Hemisphere } from "../viewer/sky_dome";
import { viewBandOf } from "../viewer/view_band";
import { GRID, isBelowHorizon, withoutSquares, withSquares, type Square } from "../viewer/view_squares";
import type { ViewPainting } from "../viewer_overlays/viewer_pane_types";
import { newFeature } from "./new_feature";
import {
  heldByOthers, history, restoreSquares, squaresChanged, squaresOfFeatures, strokeApplied, type BandPainting, type PointerState,
  type SquaresOfFeatures, type Stroke, type Tool,
} from "./painting";
import type { ViewFeaturesHook } from "./use_view_features";
import { DrawingBar, type BarTool, type DrawingBarProps } from "./DrawingBar";
import { BandPainter } from "./use_band_painting";
import type { ViewFeaturesPaneProps } from "./ViewFeaturesPane";

export interface ViewFeaturesEditorOptions {
  features: ViewFeaturesHook;
  /** The active feature's id; null for none. */
  activeId: number | null;
  onActivate: (id: number | null) => void;
  /** The workspace's geometry, in local coordinates: the eye stands in the maximum volume; the context tells whether it is in a building. */
  geometry: { maxVolume: BufferGeometry | null; context: BufferGeometry | null; terrain: BufferGeometry | null };
  /** North, degrees. */
  north: number;
  /** The scene's hemisphere, as the main view's: the band stands on its rim; null without a maximum volume. */
  hemisphere: Hemisphere | null;
  /** The eye's height (m above the base of the maximum volume) while none is saved, as the main view's band has it. */
  defaultEyeHeightM: number;
  /** Why nothing can be saved now (a run is in progress); null when it can. */
  disabledReason: string | null;
  /** Another tool of the view is on: the editor falls back to Look around. */
  otherToolOn: boolean;
  /** Called when a painting tool starts: ends the site, block, ground and base image tools and picking on the surroundings. */
  endOtherTools: () => void;
  /** Whether Inputs shows the Distant features section: hidden, there is no painting and the tool is Look around; opened, the steps of undo start again. */
  open: boolean;
}

export interface ViewFeaturesEditor {
  /** What the main view paints; null while the pane is closed, and without a maximum volume or hemisphere. */
  painting: ViewPainting | null;
  /** Everything ViewFeaturesPane renders from, but the criteria and its closing. */
  pane: ViewFeaturesPaneProps;
  /** The drawing bar, drawn over the main view while the section is open; null otherwise. */
  bar: ReactNode;
  /** A tool other than Look around is on. */
  toolOn: boolean;
  /** Sets Look around (another tool of the view starts), giving up a stroke in progress. */
  toLook: () => void;
}

/** The bounds of *geometry*; null without it or when it is empty. */
export function boundsOfGeometry(geometry: BufferGeometry | null): Bounds3 | null {
  if (geometry === null) return null;
  geometry.computeBoundingBox();
  const box = geometry.boundingBox!;
  return box.isEmpty() ? null : [box.min.toArray(), box.max.toArray()];
}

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

const NO_POINTER: PointerState = { hovered: null, inView: false };

export function useViewFeaturesEditor({ features, activeId, onActivate, geometry, north, hemisphere, defaultEyeHeightM, disabledReason, otherToolOn,
  endOtherTools, open }: ViewFeaturesEditorOptions): ViewFeaturesEditor {
  const list = features.features;
  const stored = list.find((feature) => feature.id === activeId) ?? null;
  const frozen = disabledReason !== null;

  // Where the eye stands and the band round it; none without a maximum volume or hemisphere
  const bounds = useMemo(() => boundsOfGeometry(geometry.maxVolume), [geometry.maxVolume]);
  const canPaint = bounds !== null && hemisphere !== null;
  const eyeHeightM = features.eyeHeightM ?? defaultEyeHeightM;
  const eyePoint = canPaint ? eyeOf(hemisphere, bounds, eyeHeightM) : null;
  const eye = useKeyedValue(eyePoint, eyePoint?.join(",") ?? "");
  const enclosed = useMemo(() => eye !== null && eyeIsEnclosed(geometry.context, eye), [geometry.context, eye]);
  // The lowest ground of the model, which the ground distance under the pointer is measured to: the lowest elevation of the terrain,
  // else the base of the maximum volume
  const lowestGroundZ = useMemo(() => boundsOfGeometry(geometry.terrain ?? geometry.maxVolume)?.[0][2] ?? null, [geometry.terrain, geometry.maxVolume]);

  const [chosenTool, setTool] = useState<Tool>("look");
  const paintingOff = !features.loaded || stored === null || frozen || !canPaint || !open;
  const tool = paintingOff ? "look" : chosenTool;
  // Look around again when another tool of the view starts, a run starts, or the pane opens or closes
  useChangedDuringRender(otherToolOn, () => { if (otherToolOn) setTool("look"); });
  useChangedDuringRender(frozen, () => { if (frozen) setTool("look"); });
  // Numbers in the bar: its fields show, and the view turns as with Look around
  const [numbers, setNumbers] = useState(false);
  const chooseTool = (chosen: BarTool) => {
    setNumbers(chosen === "numbers");
    const next: Tool = chosen === "numbers" ? "look" : chosen;
    if (next !== "look" && tool === "look") endOtherTools();
    setTool(next);
  };
  const [fade, setFade] = useState(false);
  // Whether the pointer or the focus is in the bar
  const [barHolds, setBarHolds] = useState({ pointer: false, focus: false });

  // The stroke in progress, drawn over the list as it is
  const [draft, setDraft] = useState<Stroke | null>(null);
  const shown = useMemo(() => (draft === null || stored === null ? list : strokeApplied(list, stored.id, draft)), [list, stored, draft]);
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
  // What the last stroke or Fill left to other features, said under the tools until the pointer next moves to another square of the
  // wall, another feature is selected, or a step is undone or redone
  const [leftNote, setLeftNote] = useState<string | null>(null);
  useChangedDuringRender(stored?.id ?? null, () => setLeftNote(null));
  // Only while the section is shown: hidden in another mode it stays mounted, and its keys must not undo what is not on screen
  const undo = () => {
    if (frozen || !open) return;
    const step = steps.undo();
    if (step === null) return;
    stepped();
    setLeftNote(null);
    replace(restoreSquares(list, step.before));
  };
  const redo = () => {
    if (frozen || !open) return;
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

  // What the pointer is over in the main view: a move to another square of the wall has the note read
  const [pointer, setPointer] = useState<PointerState>(NO_POINTER);
  const onPointer = (state: PointerState) => {
    if (state.hovered !== null && state.hovered !== pointer.hovered) setLeftNote(null);
    setPointer(state);
  };

  // The pane opened again: the steps of undo, the notes and the choices of the last time go; closed, Look around
  useChangedDuringRender(open, () => {
    setTool("look");
    setDraft(null);
    setFade(false);
    setBelowChosen(false);
    setLeftNote(null);
    setPointer(NO_POINTER);
    setNumbers(false);
    setBarHolds({ pointer: false, focus: false });
    if (open) setSteps(history<Step>());
  });

  const add = () => {
    const added = newFeature(list, features.nextId);
    replace([...list, added]);
    onActivate(added.id);
  };
  /** Deletes the feature *id* and makes the one after it (else the one before) active; returns that one's id, null when none is left. */
  const remove = (id: number): number | null => {
    const at = list.findIndex((feature) => feature.id === id);
    const following = list[at + 1] ?? list[at - 1] ?? null;
    replace(list.filter((feature) => feature.id !== id));
    onActivate(following?.id ?? null);
    return following?.id ?? null;
  };

  const band = useMemo(() => (eye === null || hemisphere === null ? null : viewBandOf(hemisphere, eye[2], belowHorizon ? GRID.bottomDeg : 0)),
    [hemisphere, eye, belowHorizon]);
  const bandPainting: BandPainting | null = !open || band === null || eye === null || bounds === null ? null : {
    band, north, eye, features: bandFeatures, activeId: stored?.id ?? null, tool, draft, onDraft: setDraft, onStroke: finishStroke,
    skyline: !enclosed, fade, eyeAboveGroundM: eye[2] - (lowestGroundZ ?? bounds[0][2]), onPointer,
  };
  const painting: ViewPainting | null = bandPainting === null ? null : {
    fade,
    painter: (scene, skylineSources, onBand) => createElement(BandPainter, { scene, painting: bandPainting, skylineSources, onBand }),
  };

  // The status line: the first that applies
  const note = disabledReason
    ?? (!canPaint ? messages.viewFeaturesNeedMaxVolume : null)
    ?? (features.loaded && stored === null ? messages.paintTools.needFeature : null)
    ?? leftNote;

  const pane: ViewFeaturesPaneProps = {
    shown, activeId: stored?.id ?? null, loaded: features.loaded, problem: features.problem, onReload: features.reload, disabledReason,
    onSelect: onActivate, onAdd: add, onDelete: remove,
    onChangeFeature: (changed) => replace(list.map((feature) => (feature.id === changed.id ? fieldsOnto(feature, changed) : feature))),
    onUndo: undo, onRedo: redo,
    eye: bounds === null || !canPaint ? null : {
      top: bounds[1][2] - bounds[0][2], eyeHeightM: features.eyeHeightM, defaultEyeHeightM, enclosed,
      onEyeHeight: (metres) => features.change({ eyeHeightM: metres }), disabled: !features.loaded || frozen,
    },
    viewTakesKeys: barHolds.pointer || barHolds.focus || (tool !== "look" && pointer.inView),
  };
  const bar: DrawingBarProps = {
    feature: stored, tool: numbers ? "numbers" : tool, onTool: chooseTool, paintingOff, note, disabledReason, canUndo: !frozen && steps.canUndo(),
    canRedo: !frozen && steps.canRedo(), onUndo: undo, onRedo: redo, belowHorizon, onBelowHorizon: switchBelowHorizon, fade, onFade: setFade,
    onHeld: (by, held) => setBarHolds((holds) => ({ ...holds, [by]: held })),
    byNumbers: {
      disabled: !features.loaded || frozen,
      onFill: (asked) => {
        if (stored === null) return;
        // With the toggle off a Fill keeps to the horizon and up, as the tools do
        const squares = belowHorizon ? asked : asked.filter((square) => !isBelowHorizon(square));
        noteLeft(squares);
        if (squares.length < asked.length) setLeftNote(messages.viewFeaturesFillLeftBelowHorizon);
        changeSquares(withSquares(list, stored.id, squares));
      },
      onClear: (squares) => {
        if (stored === null) return;
        noteLeft(null);
        changeSquares(withoutSquares(list, stored.id, squares));
      },
    },
  };

  return { painting, pane, bar: open ? createElement(DrawingBar, bar) : null, toolOn: tool !== "look", toLook: () => setTool("look") };
}
