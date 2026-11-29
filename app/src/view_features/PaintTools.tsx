// The tools of the window "View features": the row of toggle buttons (Look around, Paint, Erase, Box, Point) with undo and redo, and
// usePainting, which works the chosen tool from the window's scene. While a tool is on, the left button works it and the right button
// orbits (ViewerScene.setToolHoldsLeftButton). Paint, Erase and Box find the square by their own ray test on the wall (squareUnderRay),
// so the faint surroundings in front of it never block a stroke; Point asks the scene where the ray meets the context or the terrain and
// takes the square in which the eye sees that place. A stroke is a draft while the button is down and is handed over once, on release;
// Escape, a change of tool or the window closing gives it up.
import { useEffect, useEffectEvent, useState } from "react";
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import { messages } from "../messages";
import type { Point3 } from "../viewer/local_origin";
import type { LayerName, PointerRay, ViewerScene } from "../viewer/scene";
import { squareUnderRay, type ViewBand } from "../viewer/view_band";
import type { Square } from "../viewer/view_squares";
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

interface PaintToolsProps {
  tool: Tool;
  onTool: (tool: Tool) => void;
  /** The tools that change squares are off (no active feature, or the features have not loaded). */
  paintingOff: boolean;
  /** There is no feature to paint: one line says to add one. */
  noFeature: boolean;
  canUndo: boolean;
  canRedo: boolean;
  onUndo: () => void;
  onRedo: () => void;
}

export function PaintTools({ tool, onTool, paintingOff, noFeature, canUndo, canRedo, onUndo, onRedo }: PaintToolsProps) {
  return (
    <div className="paint-tools">
      <div className="segmented-switch" role="group" aria-label={text.label}>
        {TOOLS.map((entry) => (
          <button key={entry.tool} type="button" aria-pressed={tool === entry.tool} title={entry.help} disabled={entry.tool !== "look" && paintingOff}
                  onClick={() => onTool(entry.tool)}>{entry.label}</button>
        ))}
      </div>
      <div className="paint-tools-history">
        <button type="button" className="secondary-button" disabled={!canUndo} title={text.undoHelp} onClick={onUndo}>{text.undo}</button>
        <button type="button" className="secondary-button" disabled={!canRedo} title={text.redoHelp} onClick={onRedo}>{text.redo}</button>
      </div>
      {noFeature && <p className="paint-tools-note">{text.needFeature}</p>}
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
  /** Paint and Erase: the square the pointer was last over, to fill the squares between it and the next. */
  last: Square | null;
  /** Box: the square where it started. */
  anchor: Square | null;
}

const sameSquare = (a: Square | null, b: Square | null) => a === b || (a !== null && b !== null && a[0] === b[0] && a[1] === b[1]);

/** Works *tool* from *scene*; gives the square under the pointer (null off the wall) and why the last click painted nothing (null). */
export function usePainting(scene: ViewerScene | null, { tool, band, north, eye, onDraft, onStroke }: PaintingOptions): { hovered: Square | null; problem: string | null } {
  const [hovered, setHovered] = useState<Square | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useChangedDuringRender(tool, () => setProblem(null));
  const squareOf = useEffectEvent((ray: PointerRay | null) => (ray === null || band === null ? null : squareUnderRay(band, north, ray)));
  const pointSquare = useEffectEvent((ray: PointerRay): Square | null => {
    const place = scene?.firstHit(ray, POINT_LAYERS) ?? null;
    const square = place === null ? null : squareSeenFrom(eye, place, north);
    if (square === null) setProblem(place === null ? messages.viewFeaturesPointMissed : messages.viewFeaturesPointOutsideBand);
    return square;
  });
  const draft = useEffectEvent((stroke: Stroke | null) => onDraft(stroke));
  const finish = useEffectEvent((stroke: Stroke) => onStroke(stroke));

  useEffect(() => {
    if (scene === null) return;
    scene.setToolHoldsLeftButton(tool !== "look");
    let stroke: StrokeInProgress | null = null;
    const add = (squares: readonly Square[]) => {
      for (const square of squares) {
        const key = `${square[0]},${square[1]}`;
        if (stroke!.keys.has(key)) continue;
        stroke!.keys.add(key);
        stroke!.squares.push(square);
      }
    };
    // The pointer over *square* (null: off the wall) during a stroke of Paint, Erase or Box
    const reach = (square: Square | null) => {
      if (stroke === null) return;
      if (tool === "box") {
        if (square === null) return;
        stroke.anchor ??= square;
        stroke.squares = boxSquares(stroke.anchor, square);
      } else if (tool === "paint" || tool === "erase") {
        add(square === null ? [] : stroke.last === null ? [square] : squaresBetween(stroke.last, square));
        stroke.last = square;
      } else return;
      draft({ squares: [...stroke.squares], clears: tool === "erase" });
    };
    const stopRays = scene.onPointerRay((ray) => {
      const square = squareOf(ray);
      setHovered((before) => (sameSquare(before, square) ? before : square));
      reach(square);
    });
    const stopButtons = scene.onPointerButton(({ down, button, ray, alt }) => {
      if (button !== 0 || tool === "look") return;
      if (down) {
        setProblem(null);
        stroke = { squares: [], keys: new Set(), last: null, anchor: null };
        if (tool !== "point") return reach(squareOf(ray));
        const square = pointSquare(ray);
        if (square === null) stroke = null;
        else {
          add([square]);
          draft({ squares: [...stroke.squares], clears: false });
        }
        return;
      }
      if (stroke === null) return;
      if (tool !== "point") reach(squareOf(ray));
      const done: Stroke = { squares: stroke.squares, clears: tool === "erase" || (tool === "box" && alt) };
      stroke = null;
      if (done.squares.length === 0) draft(null);
      else finish(done);
    });
    const giveUp = () => {
      if (stroke === null) return;
      stroke = null;
      draft(null);
    };
    const escape = (event: KeyboardEvent) => { if (event.key === "Escape") giveUp(); };
    document.addEventListener("keydown", escape);
    return () => {
      stopRays();
      stopButtons();
      document.removeEventListener("keydown", escape);
      giveUp();
    };
  }, [scene, tool]);

  return { hovered, problem };
}
