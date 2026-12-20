// The tools that align the base image in the view (design/base-image.md, 4.2 and 4.3): two-point match, Scale, Turn and Move. An
// overlay over the view, as the site editor's: the clicks are SVG, projected from the scene on every camera change; the bar with the
// line of what to do, the number to type, Apply and Cancel is HTML. The tool starts by turning the view to look from above, at the
// current zoom. A click on the view is a point on the image's level (local z = 0): on the image it becomes a pixel of the image as it
// lies now, on the model it snaps to the corners and edges of the model within 10 pixels of where they are drawn. The order of the clicks and what they give are in align_tool.ts. A finished tool
// shows its result on the image before Apply (onPreview); Cancel and Esc put the stored alignment back. Backspace takes back the last
// click, Enter applies. Plan points are in the model's own coordinates; the scene works in local ones (*origin* subtracted).
import { typedNumber } from "../format_numbers";
import { useEffect, useEffectEvent, useMemo, useState } from "react";
import { messages } from "../messages";
import type { ScreenPoint } from "../sites/site_drawing";
import type { Point3 } from "../viewer/local_origin";
import type { PointerRay, ViewerScene } from "../viewer/scene";
import { modelToPixel, pixelToModel, type Alignment, type ImageSize, type PixelPoint, type PlanPoint } from "./alignment";
import { alignToolReducer, nextClick, promptOf, resultOf, startTool, type AlignToolEvent, type AlignToolKind, type AlignToolState } from "./align_tool";
import { snappedPoint, type SnapCandidates } from "./snap_candidates";
import "../theme/panels.css";
import "./base_image.css";

export const ALIGN_TOOL_NAMES: Record<AlignToolKind, string> = {
  match: messages.baseImageMatchTool,
  scale: messages.baseImageScaleTool,
  turn: messages.baseImageRotateTool,
  move: messages.baseImageMoveTool,
};

export interface BaseImageAlignerProps {
  scene: Pick<ViewerScene, "onCameraChange" | "onViewClick" | "onPointerRay" | "toScreen" | "pointOnLevel" | "viewTopAtCurrentZoom">;
  origin: Point3;
  kind: AlignToolKind;
  /** The stored alignment: image clicks are read on the image where it lies with it. */
  alignment: Alignment;
  size: ImageSize;
  northDeg: number;
  candidates: SnapCandidates;
  /** The finished tool's result, to show on the image before Apply; null: show the stored alignment. */
  onPreview: (alignment: Alignment | null) => void;
  onApply: (alignment: Alignment) => void;
  onClose: () => void;
  /** Why the service refused the last Apply; absent or null: it did not. */
  refusal?: string | null;
  /** An Apply is being saved: Apply waits, so a double click does not store the same alignment twice. */
  applying?: boolean;
}

/** The point under the pointer: where it lies in the plan, and what it snapped to (a model click only). */
interface Hover {
  point: PlanPoint;
  snap: "vertex" | "edge" | null;
}

/** A ray that meets the plane z = 0 in front of the camera meets it here (local coordinates); null: it does not. */
function groundOfRay(ray: PointerRay): [number, number] | null {
  const [, , directionZ] = ray.direction;
  if (Math.abs(directionZ) < 1e-9) return null;
  const along = -ray.origin[2] / directionZ;
  if (along < 0) return null;
  return [ray.origin[0] + along * ray.direction[0], ray.origin[1] + along * ray.direction[1]];
}

function isOnImage(pixel: PixelPoint, size: ImageSize): boolean {
  return pixel[0] >= 0 && pixel[0] <= size.width && pixel[1] >= 0 && pixel[1] <= size.height;
}

/** The lines drawn between the clicks: each image click to its model click (match, move), or the two clicks of a line (scale, turn). */
function linesBetween(kind: AlignToolKind, imagePoints: PlanPoint[], modelPoints: PlanPoint[]): [PlanPoint, PlanPoint][] {
  const lines: [PlanPoint, PlanPoint][] = [];
  if (kind === "match" || kind === "move") {
    imagePoints.forEach((imagePoint, index) => {
      if (modelPoints[index]) lines.push([imagePoint, modelPoints[index]]);
    });
  } else {
    if (imagePoints.length === 2) lines.push([imagePoints[0], imagePoints[1]]);
    if (modelPoints.length === 2) lines.push([modelPoints[0], modelPoints[1]]);
  }
  return lines;
}

/** A tool whose last step is a number typed in the bar: Scale (a length) and Turn by a bearing. */
function waitsForNumber(state: AlignToolState): boolean {
  return state.kind === "scale" || (state.kind === "turn" && state.turnBy === "bearing");
}

function isTyping(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName));
}

export function BaseImageAligner(props: BaseImageAlignerProps) {
  const { scene, origin, kind, alignment, size, northDeg, candidates, onApply, onClose } = props;
  const [, setCameraTick] = useState(0);
  useEffect(() => scene.onCameraChange(() => setCameraTick((tick) => tick + 1)), [scene]);

  // The view turns to look from above, north up, at the zoom it has, once: a switch to another tool leaves it as the user set it
  useEffect(() => {
    scene.viewTopAtCurrentZoom();
  }, [scene]);

  const [state, setState] = useState<AlignToolState>(() => startTool(kind));
  const [typedText, setTypedText] = useState("");
  const [hover, setHover] = useState<Hover | null>(null);
  if (state.kind !== kind) {
    setState(startTool(kind));
    setTypedText("");
    setHover(null);
  }
  const dispatch = (event: AlignToolEvent) => setState((current) => alignToolReducer(current, event));
  const due = nextClick(state);

  const result = useMemo(() => resultOf(state, alignment, size, northDeg), [state, alignment, size, northDeg]);
  const fitted = result !== null && !("refused" in result) ? result : null;
  const preview = fitted;
  const previewChanged = useEffectEvent((shown: Alignment | null) => props.onPreview(shown));
  useEffect(() => previewChanged(preview), [preview]);

  const planToScreen = (point: PlanPoint): ScreenPoint | null => scene.toScreen([point[0] - origin[0], point[1] - origin[1], 0]);
  // A corner or edge of the model is drawn at its own height
  const modelToScreen = (point: Point3): ScreenPoint | null => scene.toScreen([point[0] - origin[0], point[1] - origin[1], point[2] - origin[2]]);
  const groundAt = (x: number, y: number): PlanPoint | null => {
    const local = scene.pointOnLevel(x, y, 0);
    return local === null ? null : [local[0] + origin[0], local[1] + origin[1]];
  };

  const viewClicked = useEffectEvent((x: number, y: number) => {
    if (due !== "image" && due !== "model") return;
    const ground = groundAt(x, y);
    if (ground === null) return;
    if (due === "model") {
      dispatch({ type: "model_click", point: snappedPoint(ground, [x, y], candidates, modelToScreen).point });
      return;
    }
    const pixel = modelToPixel(alignment, size, ground);
    if (isOnImage(pixel, size)) dispatch({ type: "image_click", pixel });
    else setState((current) => ({ ...current, refusal: messages.baseImagePrompts.outsideImage }));
  });
  useEffect(() => scene.onViewClick(({ x, y }) => viewClicked(x, y)), [scene]);

  const pointerMoved = useEffectEvent((ray: PointerRay | null) => {
    const local = ray === null ? null : groundOfRay(ray);
    const ground: PlanPoint | null = local === null ? null : [local[0] + origin[0], local[1] + origin[1]];
    const pointer = ground === null ? null : planToScreen(ground);
    if (ground === null || pointer === null) setHover(null);
    else if (due === "model") setHover(snappedPoint(ground, pointer, candidates, modelToScreen));
    else setHover({ point: ground, snap: null });
  });
  useEffect(() => scene.onPointerRay((ray) => pointerMoved(ray)), [scene]);

  const cancel = () => {
    props.onPreview(null);
    onClose();
  };
  const apply = () => {
    if (fitted !== null && !props.applying) onApply(fitted);
  };
  const stepBack = () => {
    if (state.typed !== null) setTypedText("");
    dispatch({ type: "step_back" });
  };
  const typeNumber = (text: string) => {
    setTypedText(text);
    const value = typedNumber(text);
    dispatch({ type: "typed", value: Number.isFinite(value) ? value : null });
  };
  // The field is shown once both points of the line are on the image; a field taken away forgets its text
  const numberShown = waitsForNumber(state) && state.pixels.length === 2;
  if (!numberShown && typedText !== "") setTypedText("");

  const keyPressed = useEffectEvent((event: KeyboardEvent) => {
    if (isTyping(event.target)) return;
    if (event.key === "Escape") cancel();
    else if (event.key === "Backspace") stepBack();
    else if (event.key === "Enter" && !(event.target instanceof HTMLButtonElement)) apply();   // a focused button takes its own Enter
    else return;
    event.preventDefault();
  });
  useEffect(() => {
    const listener = (event: KeyboardEvent) => keyPressed(event);
    window.addEventListener("keydown", listener);
    return () => window.removeEventListener("keydown", listener);
  }, []);

  // ---- On the screen: the clicks on the image where it is shown now (with the preview, if any), the model clicks, the pointer
  const shownAlignment = preview ?? alignment;
  const imagePoints = state.pixels.map((pixel) => pixelToModel(shownAlignment, size, pixel));
  const lines = linesBetween(state.kind, imagePoints, state.points);
  const hoverScreen = hover !== null && (due === "image" || due === "model") ? planToScreen(hover.point) : null;
  const line = result !== null && "refused" in result ? result.refused : promptOf(state);
  const name = ALIGN_TOOL_NAMES[kind];

  return (
    <div className="base-image-aligner">
      <div className="base-image-aligner-bar" role="toolbar" aria-label={name}>
        <strong>{name}</strong>
        {state.kind === "turn" && (
          <span className="segmented-switch" role="group" aria-label={messages.baseImageRotateBy}>
            <button type="button" aria-pressed={state.turnBy === "bearing"} onClick={() => dispatch({ type: "turn_by", turnBy: "bearing" })}>
              {messages.baseImageRotateByBearing}
            </button>
            <button type="button" aria-pressed={state.turnBy === "model_line"} onClick={() => dispatch({ type: "turn_by", turnBy: "model_line" })}>
              {messages.baseImageRotateByModelLine}
            </button>
          </span>
        )}
        <span className="base-image-aligner-prompt" aria-live="polite">{line}</span>
        {numberShown && (
          <label className="base-image-number">
            <input type="text" inputMode="decimal" value={typedText} autoFocus style={{ width: "8ch" }}
                   aria-label={state.kind === "scale" ? messages.baseImageLength : messages.baseImageBearing}
                   onChange={(event) => typeNumber(event.target.value)}
                   onKeyDown={(event) => {
                     if (event.key === "Enter") apply();
                     else if (event.key === "Escape") cancel();
                     else return;
                     event.preventDefault();
                   }} />
            <span className="base-image-number-unit">{state.kind === "scale" ? "m" : "°"}</span>
          </label>
        )}
        <span className="base-image-aligner-buttons">
          <button type="button" className="secondary-button" onClick={cancel}>{messages.baseImageCancel}</button>
          <button type="button" className="primary-button" disabled={fitted === null || props.applying} onClick={apply}>{messages.baseImageApply}</button>
        </span>
        {props.refusal && <span className="base-image-aligner-problem" role="alert">{props.refusal}</span>}
      </div>
      <svg className="base-image-aligner-drawing" aria-hidden="true">
        {lines.map(([a, b], index) => {
          const aScreen = planToScreen(a), bScreen = planToScreen(b);
          return aScreen && bScreen && (
            <line key={`line-${index}`} className="base-image-aligner-line" x1={aScreen[0]} y1={aScreen[1]} x2={bScreen[0]} y2={bScreen[1]} />
          );
        })}
        {imagePoints.map((point, index) => {
          const at = planToScreen(point);
          return at && <circle key={`image-${index}`} className="base-image-aligner-image-click" cx={at[0]} cy={at[1]} r={6} />;
        })}
        {state.points.map((point, index) => {
          const at = planToScreen(point);
          return at && <circle key={`model-${index}`} className="base-image-aligner-model-click" cx={at[0]} cy={at[1]} r={4} />;
        })}
        {hoverScreen && <circle className="base-image-aligner-pointer" cx={hoverScreen[0]} cy={hoverScreen[1]} r={3.5} />}
        {hoverScreen && hover?.snap && <circle className="base-image-aligner-snap" cx={hoverScreen[0]} cy={hoverScreen[1]} r={8} />}
      </svg>
    </div>
  );
}
