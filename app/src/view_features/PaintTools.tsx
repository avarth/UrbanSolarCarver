// The tools of the pane "View features": the row of toggle buttons (Look around, Paint, Erase, Box, Point), the check boxes "Fade
// surroundings" and "Include below the horizon" (the pane keeps their state), undo and redo, the status line under them, and
// usePainting, which works the chosen tool from the main view's scene. While a tool is on, the left button works it and the right button
// orbits (ViewerScene.setToolHoldsLeftButton). Paint, Erase and Box find the square by their own ray test: where the ray leaves the band,
// on the far wall (squareUnderRay), so the near wall and the faint surroundings in front never block a stroke; Point asks the scene where the ray meets the context or the terrain and
// takes the square in which the eye sees that place. A stroke is a draft while the button is down and is handed over once, on release;
// Escape, a change of tool, the pane closing or the browser taking the pointer away gives it up.
import { useEffect, useEffectEvent, useState } from "react";
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import { messages } from "../messages";
import type { Point3 } from "../viewer/local_origin";
import type { LayerName, PointerRay, ViewerScene } from "../viewer/scene";
import { squareUnderRay, type ViewBand } from "../viewer/view_band";
import { squareRanges, type Square } from "../viewer/view_squares";
import { boxSquares, squaresBetween, squareSeenFrom, type Stroke, type Tool } from "./painting";
import "./view_features.css";

const text = messages.paintTools;
const TOOLS: readonly { tool: Tool; label: string; help: string }[] = [
  { tool: "look", label: text.look, help: text.lookHelp },
  { tool: "paint", label: text.paint, help: text.paintHelp },
  { tool: "erase", label: text.erase, help: text.eraseHelp },
  { tool: "box", label: text.box, help: text.boxHelp },
  { tool: "point", label: text.point, help: text.pointHelp },
];
// What Point may hit: the things around the site, as the grey skyline shows them
const POINT_LAYERS: readonly LayerName[] = ["context", "terrain"];

export interface PaintToolsProps {
  tool: Tool;
  onTool: (tool: Tool) => void;
  /** The tools that change squares are off (no active feature, or the features have not loaded). */
  paintingOff: boolean;
  /** The status line under the tools (why they wait, why a click painted nothing, what a stroke left to other features); null: none. */
  note: string | null;
  /** Why nothing can be saved now (a run is in progress): the tools that change squares give it as their title. */
  disabledReason?: string | null;
  canUndo: boolean;
  canRedo: boolean;
  onUndo: () => void;
  onRedo: () => void;
  /** The toggle "Include below the horizon": whether it is on, and its change. */
  belowHorizon: boolean;
  onBelowHorizon: (on: boolean) => void;
  /** The check box "Fade surroundings": whether it is on, and its change. */
  fade: boolean;
  onFade: (on: boolean) => void;
}

export function PaintTools({ tool, onTool, paintingOff, note, disabledReason = null, canUndo, canRedo, onUndo, onRedo, belowHorizon,
  onBelowHorizon, fade, onFade }: PaintToolsProps) {
  return (
    <div className="paint-tools">
      <div className="segmented-switch" role="group" aria-label={text.label}>
        {TOOLS.map((entry) => (
          <button key={entry.tool} type="button" aria-pressed={tool === entry.tool} disabled={entry.tool !== "look" && paintingOff}
                  title={entry.tool === "look" ? entry.help : disabledReason ?? entry.help} onClick={() => onTool(entry.tool)}>{entry.label}</button>
        ))}
      </div>
      <label className="paint-tools-toggle" title={text.fadeHelp}>
        <input type="checkbox" aria-label={text.fade} checked={fade} onChange={(event) => onFade(event.target.checked)} />
        <span>{text.fade}</span>
      </label>
      <label className="paint-tools-toggle" title={disabledReason ?? text.belowHorizonHelp}>
        <input type="checkbox" aria-label={text.belowHorizon} checked={belowHorizon} disabled={disabledReason !== null} onChange={(event) => onBelowHorizon(event.target.checked)} />
        <span>{text.belowHorizon}</span>
      </label>
      <div className="paint-tools-history">
        <button type="button" className="secondary-button" disabled={!canUndo} title={text.undoHelp} onClick={onUndo}>{text.undo}</button>
        <button type="button" className="secondary-button" disabled={!canRedo} title={text.redoHelp} onClick={onRedo}>{text.redo}</button>
      </div>
      {note !== null && <p className="paint-tools-note" role="status">{note}</p>}
    </div>
  );
}

interface PaintingOptions {
  tool: Tool;
  /** The band on screen; null while there is none. */
  band: ViewBand | null;
  north: number;
  /** The eye, in the scene's coordinates: Point takes the square in which it sees the place clicked. */
  eye: Point3;
  /** The squares of the stroke so far, at every change; null when it is given up. */
  onDraft: (stroke: Stroke | null) => void;
  /** The stroke, once the button is released. */
  onStroke: (stroke: Stroke) => void;
}

interface StrokeInProgress {
  squares: Square[];
  keys: Set<string>;
  /** Whether the stroke takes its squares away: Erase, or Box while Alt is held. */
  clears: boolean;
  /** Paint and Erase: the square the pointer was last over, to fill the squares between it and the next. */
  last: Square | null;
  /** Box: the square where it started, and the one the pointer is over now. */
  anchor: Square | null;
  corner: Square | null;
}

const sameSquare = (a: Square | null, b: Square | null) => a === b || (a !== null && b !== null && a[0] === b[0] && a[1] === b[1]);

/**
 * Works *tool* from *scene*; gives the square under the pointer (null off the wall) and why the last click painted nothing (null, and null
 * again once the pointer moves to another square of the wall). The draft is told only when the stroke's squares (or Box's Alt) change.
 */
export function usePainting(scene: ViewerScene | null, { tool, band, north, eye, onDraft, onStroke }: PaintingOptions): { hovered: Square | null; problem: string | null } {
  const [hovered, setHovered] = useState<Square | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useChangedDuringRender(tool, () => setProblem(null));
  const squareOf = useEffectEvent((ray: PointerRay | null) => (ray === null || band === null ? null : squareUnderRay(band, ray, north)));
  const pointSquare = useEffectEvent((ray: PointerRay | null): Square | null => {
    const place = ray === null ? null : scene?.firstHit(ray, POINT_LAYERS) ?? null;
    const square = place === null ? null : squareSeenFrom(eye, place, north);
    if (square === null) setProblem(place === null ? messages.viewFeaturesPointMissed : messages.viewFeaturesPointOutsideBand);
    // A place seen under the wall's bottom, when the wall starts at the horizon: no tool reaches a square there
    if (square !== null && band !== null && squareRanges(square).altitude[0] < band.bottomDeg) {
      setProblem(messages.viewFeaturesPointBelowHorizon);
      return null;
    }
    return square;
  });
  const draft = useEffectEvent((stroke: Stroke | null) => onDraft(stroke));
  const finish = useEffectEvent((stroke: Stroke) => onStroke(stroke));

  useEffect(() => {
    if (scene === null) return;
    scene.setToolHoldsLeftButton(tool !== "look");
    let stroke: StrokeInProgress | null = null;
    let lastHovered: Square | null = null;
    const tell = () => draft({ squares: [...stroke!.squares], clears: stroke!.clears });
    /** Adds *squares* to the stroke; whether one was new. */
    const add = (squares: readonly Square[]) => {
      let added = false;
      for (const square of squares) {
        const key = `${square[0]},${square[1]}`;
        if (stroke!.keys.has(key)) continue;
        stroke!.keys.add(key);
        stroke!.squares.push(square);
        added = true;
      }
      return added;
    };
    // The pointer over *square* (null: off the wall) during a stroke of Paint, Erase or Box
    const reach = (square: Square | null) => {
      if (stroke === null) return;
      if (tool === "box") {
        if (square === null || sameSquare(stroke.corner, square)) return;
        stroke.anchor ??= square;
        stroke.corner = square;
        stroke.squares = boxSquares(stroke.anchor, square);
      } else if (tool === "paint" || tool === "erase") {
        const added = add(square === null ? [] : stroke.last === null ? [square] : squaresBetween(stroke.last, square));
        stroke.last = square;
        if (!added) return;
      } else return;
      tell();
    };
    const stopRays = scene.onPointerRay((ray) => {
      const square = squareOf(ray);
      if (!sameSquare(lastHovered, square)) {
        lastHovered = square;
        setHovered(square);
        if (square !== null) setProblem(null);
      }
      reach(square);
    });
    const giveUp = () => {
      if (stroke === null) return;
      stroke = null;
      draft(null);
    };
    const stopButtons = scene.onPointerButton(({ down, button, ray, alt, cancelled }) => {
      if (button !== 0 || tool === "look") return;
      if (down) {
        setProblem(null);
        stroke = { squares: [], keys: new Set(), clears: tool === "erase" || (tool === "box" && alt), last: null, anchor: null, corner: null };
        if (tool !== "point") return reach(squareOf(ray));
        const square = pointSquare(ray);
        if (square === null) stroke = null;
        else {
          add([square]);
          tell();
        }
        return;
      }
      if (stroke === null) return;
      if (cancelled) return giveUp();              // the browser took the pointer away: nothing is saved
      if (tool !== "point") reach(squareOf(ray));
      const done: Stroke = { squares: stroke.squares, clears: tool === "erase" || (tool === "box" && alt) };
      stroke = null;
      if (done.squares.length === 0) draft(null);
      else finish(done);
    });
    const keys = (event: KeyboardEvent) => {
      if (event.key === "Escape" && event.type === "keydown") return giveUp();
      // Box clears while Alt is held: the draft shows which it will do on release
      if (event.key !== "Alt" || tool !== "box" || stroke === null) return;
      event.preventDefault();
      const clears = event.type === "keydown";
      if (clears === stroke.clears) return;
      stroke.clears = clears;
      if (stroke.squares.length > 0) tell();
    };
    document.addEventListener("keydown", keys);
    document.addEventListener("keyup", keys);
    return () => {
      stopRays();
      stopButtons();
      document.removeEventListener("keydown", keys);
      document.removeEventListener("keyup", keys);
      giveUp();
    };
  }, [scene, tool]);

  return { hovered, problem };
}
