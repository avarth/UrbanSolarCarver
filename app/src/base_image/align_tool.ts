// The tools that align the base image in the view: two-point match, Scale, Turn and Move. This is the order of their clicks, without
// the view: which click is due, what a click does, and the alignment the finished clicks give. BaseImageAligner feeds it the clicks.
import { messages } from "../messages";
import {
  movedTo, scaledAbout, turnedToBearing, turnedToLine, twoPointMatch, TOO_CLOSE_METRES, TOO_CLOSE_PIXELS,
  type Alignment, type ImageSize, type PixelPoint, type PlanPoint, type Refusal,
} from "./alignment";

export type AlignToolKind = "match" | "scale" | "turn" | "move";
export type ClickTarget = "image" | "model";

export interface AlignToolState {
  kind: AlignToolKind;
  turnBy: "bearing" | "model_line";       // only for "turn"
  pixels: PixelPoint[];                   // image clicks so far
  points: PlanPoint[];                    // model clicks so far
  typed: number | null;                   // the length (scale) or bearing (turn) typed
  refusal: string | null;
}

export type AlignToolEvent =
  | { type: "image_click"; pixel: PixelPoint }
  | { type: "model_click"; point: PlanPoint }
  | { type: "typed"; value: number | null }
  | { type: "turn_by"; turnBy: "bearing" | "model_line" }
  | { type: "step_back" };                // Backspace: drop the last click

type Step = ClickTarget | "typed";

export function startTool(kind: AlignToolKind): AlignToolState {
  return { kind, turnBy: "bearing", pixels: [], points: [], typed: null, refusal: null };
}

/** The steps of the tool in order; a click step is a click on the image or on the model, "typed" a number typed in the bar. */
function stepsOf(state: AlignToolState): Step[] {
  switch (state.kind) {
    case "match": return ["image", "model", "image", "model"];
    case "scale": return ["image", "image", "typed"];
    case "turn": return state.turnBy === "bearing" ? ["image", "image", "typed"] : ["image", "image", "model", "model"];
    case "move": return ["image", "model"];
  }
}

function clicksMade(state: AlignToolState): number {
  return state.pixels.length + state.points.length;
}

/** What the tool waits for: a click on the image or the model, a typed number, or nothing (done). */
export function nextClick(state: AlignToolState): ClickTarget | "typed" | "done" {
  const step = stepsOf(state)[clicksMade(state)];
  if (step === undefined) return "done";
  if (step === "typed" && state.typed !== null) return "done";
  return step;
}

const distance = (a: readonly number[], b: readonly number[]) => Math.hypot(a[0] - b[0], a[1] - b[1]);

export function alignToolReducer(state: AlignToolState, event: AlignToolEvent): AlignToolState {
  const due = nextClick(state);
  switch (event.type) {
    case "image_click": {
      if (due !== "image") return state;
      if (state.pixels.length === 1 && distance(state.pixels[0], event.pixel) < TOO_CLOSE_PIXELS) {
        return { ...state, refusal: messages.baseImagePrompts.tooClose };
      }
      return { ...state, pixels: [...state.pixels, event.pixel], refusal: null };
    }
    case "model_click": {
      if (due !== "model") return state;
      if (state.points.length === 1 && distance(state.points[0], event.point) < TOO_CLOSE_METRES) {
        return { ...state, refusal: messages.baseImagePrompts.tooClose };
      }
      return { ...state, points: [...state.points, event.point], refusal: null };
    }
    case "typed": {
      if (due !== "typed" && !(due === "done" && state.typed !== null)) return state;
      return { ...state, typed: event.value, refusal: null };
    }
    case "turn_by": {
      if (state.kind !== "turn" || event.turnBy === state.turnBy) return state;
      return { ...state, turnBy: event.turnBy, points: [], typed: null, refusal: null };
    }
    case "step_back": {
      if (state.typed !== null) return { ...state, typed: null, refusal: null };
      const last = stepsOf(state)[clicksMade(state) - 1];
      if (last === "image") return { ...state, pixels: state.pixels.slice(0, -1), refusal: null };
      if (last === "model") return { ...state, points: state.points.slice(0, -1), refusal: null };
      return state;
    }
  }
}

/** The alignment the finished clicks give (or a refusal from the maths); null while the tool is not done. */
export function resultOf(state: AlignToolState, alignment: Alignment, size: ImageSize, northDeg: number): Alignment | Refusal | null {
  if (nextClick(state) !== "done") return null;
  const [pixelA, pixelB] = state.pixels;
  const [pointA, pointB] = state.points;
  switch (state.kind) {
    case "match": return twoPointMatch(size, [pixelA, pixelB], [pointA, pointB]);
    case "scale": return scaledAbout(alignment, size, [pixelA, pixelB], state.typed as number);
    case "turn":
      return state.turnBy === "bearing"
        ? turnedToBearing(alignment, size, [pixelA, pixelB], state.typed as number, northDeg)
        : turnedToLine(alignment, size, [pixelA, pixelB], [pointA, pointB]);
    case "move": return movedTo(alignment, size, pixelA, pointA);
  }
}

/** The line of the tool's bar: the click or number due, or the refusal of the last click. */
export function promptOf(state: AlignToolState): string {
  if (state.refusal !== null) return state.refusal;
  const prompts = messages.baseImagePrompts;
  switch (nextClick(state)) {
    case "image": return state.pixels.length === 1 ? prompts.clickSecondOnImage : prompts.clickOnImage;
    case "model":
      if (state.kind === "turn") return prompts.clickLineOnModel;
      return state.points.length === 1 ? prompts.clickSecondOnModel : prompts.clickOnModel;
    case "typed": return state.kind === "scale" ? prompts.typeLength : prompts.typeBearing;
    case "done": return prompts.ready;
  }
}
