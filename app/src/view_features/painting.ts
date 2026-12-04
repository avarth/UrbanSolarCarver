// What the tools of the window "View features" do to the squares, as pure functions (PaintTools.tsx works them from the pointer): the
// rectangle of a box, the squares a fast drag passes over, the square in which the eye sees a place, where a sight line meets the ground,
// a stroke given to the selected feature, the squares it leaves to other features, and the steps of undo, each holding the squares of
// every feature before and after. Also what the main view needs to paint (BandPainting) and the text it shows at the pointer.
import { formatNumber } from "../format_numbers";
import { messages } from "../messages";
import type { BandFeature } from "../viewer/layers";
import type { Point3 } from "../viewer/local_origin";
import type { ViewBand } from "../viewer/view_band";
import { GRID, squareAt, squareRanges, withoutSquares, withSquares, type Square } from "../viewer/view_squares";

/** Look around: the usual orbit. Paint and Erase: the squares under the pointer. Box: a rectangle of squares. Point: a click on the model. */
export type Tool = "look" | "paint" | "erase" | "box" | "point";

/** What a stroke does: the free squares it gives to the active feature, or the active feature's squares it takes when *clears*. */
export interface Stroke {
  squares: Square[];
  clears: boolean;
}

/** What the pointer is over while painting: the square (null off the wall), why the last click painted nothing, whether it is in the view. */
export interface PointerState {
  hovered: Square | null;
  problem: string | null;
  inView: boolean;
}

/** What the main view needs to paint the view features (use_band_painting.ts draws and works it). */
export interface BandPainting {
  /** The band for the eye, starting at the horizon (bottomDeg 0) while squares below it are left out. */
  band: ViewBand;
  north: number;
  eye: Point3;
  /** Every feature of the project as saved; the stroke in progress is drawn over them by itself. */
  features: readonly BandFeature[];
  activeId: number | null;
  tool: Tool;
  draft: Stroke | null;
  onDraft: (stroke: Stroke | null) => void;
  onStroke: (stroke: Stroke) => void;
  /** False while the eye is inside a building: the band shows no grey picture. */
  skyline: boolean;
  /** Fade surroundings: the band and the stroke are drawn first, so the faint context and terrain show over them and do not hide them. */
  fade: boolean;
  /** The eye's height above the lowest ground of the model, which a sight line below the horizon is measured to. */
  eyeAboveGroundM: number;
  onPointer: (state: PointerState) => void;
}

/** The square under the pointer, its feature, and below the horizon where a sight line in its middle meets the ground *eyeAboveGroundM* under the eye. */
export function pointerLine(square: Square, features: readonly BandFeature[], eyeAboveGroundM: number): string {
  const { bearing, altitude } = squareRanges(square);
  const owner = features.find((feature) => feature.squares.some(([column, row]) => column === square[0] && row === square[1]));
  const named = messages.viewFeaturesUnderPointer(bearing[0], bearing[1], altitude[0], altitude[1], owner?.name ?? null);
  const distance = groundDistanceM(eyeAboveGroundM, (altitude[0] + altitude[1]) / 2);
  return distance === null ? named : `${named} ${messages.viewFeaturesMeetsGround(formatNumber(distance, messages.units.metres))}`;
}

const DEGREES = 180 / Math.PI;

/** The column steps from *from* to *to* the shorter way around (-89 to 90). */
function columnStep(from: number, to: number): number {
  const ahead = (((to - from) % GRID.columns) + GRID.columns) % GRID.columns;
  // Exactly half a turn apart (90 columns, 180 degrees) both ways are as short: it goes forward, clockwise from *from*
  return ahead > GRID.columns / 2 ? ahead - GRID.columns : ahead;
}

const wrapColumn = (column: number) => ((column % GRID.columns) + GRID.columns) % GRID.columns;

/** The squares of the rectangle with corners *a* and *b*: the rows between them, the columns the shorter way around. */
export function boxSquares(a: Square, b: Square): Square[] {
  const step = columnStep(a[0], b[0]);
  const first = step >= 0 ? a[0] : b[0];
  const [bottom, top] = [Math.min(a[1], b[1]), Math.max(a[1], b[1])];
  const squares: Square[] = [];
  for (let offset = 0; offset <= Math.abs(step); offset += 1) {
    for (let row = bottom; row <= top; row += 1) squares.push([wrapColumn(first + offset), row]);
  }
  return squares;
}

/** The squares on the straight way from *a* to *b* (both in), the columns the shorter way around: a fast drag leaves no gap. */
export function squaresBetween(a: Square, b: Square): Square[] {
  const columns = columnStep(a[0], b[0]), rows = b[1] - a[1];
  const steps = Math.max(Math.abs(columns), Math.abs(rows));
  const squares: Square[] = [];
  for (let step = 0; step <= steps; step += 1) {
    const share = steps === 0 ? 0 : step / steps;
    squares.push([wrapColumn(a[0] + Math.round(columns * share)), a[1] + Math.round(rows * share)]);
  }
  return squares;
}

/** The square in which *eye* sees *point* (model coordinates, North in degrees); null above or below the band, or at the eye itself. */
export function squareSeenFrom(eye: Point3, point: Point3, northDeg: number): Square | null {
  const [dx, dy, dz] = [point[0] - eye[0], point[1] - eye[1], point[2] - eye[2]];
  const across = Math.hypot(dx, dy);
  if (across === 0 && dz === 0) return null;
  return squareAt(Math.atan2(dx, dy) * DEGREES - northDeg, Math.atan2(dz, across) * DEGREES);
}

/** How far away a sight line *altitudeDeg* down meets level ground *eyeAboveLevelM* under the eye; null at or above the horizon, or when the eye is not above the level. */
export function groundDistanceM(eyeAboveLevelM: number, altitudeDeg: number): number | null {
  if (altitudeDeg >= 0 || eyeAboveLevelM <= 0) return null;
  return eyeAboveLevelM / Math.tan(-altitudeDeg / DEGREES);
}

interface HoldsSquares {
  id: number;
  squares?: [number, number][];
}

const keyOf = ([column, row]: Square) => `${column},${row}`;

/** *features* after *stroke*: its free squares given to the feature *activeId*, or its squares taken from that feature only. */
export function strokeApplied<F extends HoldsSquares>(features: readonly F[], activeId: number, stroke: Stroke): F[] {
  return stroke.clears ? withoutSquares(features, activeId, stroke.squares) : withSquares(features, activeId, stroke.squares);
}

/** How many of *squares* a feature other than *activeId* holds, and the names of those features in the order of the list. */
export function heldByOthers(features: readonly (HoldsSquares & { name: string })[], activeId: number, squares: readonly Square[]): { count: number; names: string[] } {
  const wanted = new Set(squares.map(keyOf));
  const names: string[] = [];
  let count = 0;
  for (const feature of features) {
    if (feature.id === activeId) continue;
    const held = (feature.squares ?? []).filter((square) => wanted.has(keyOf(square))).length;
    if (held === 0) continue;
    count += held;
    names.push(feature.name);
  }
  return { count, names };
}

/** The squares of every feature, by id: what a step of undo restores. */
export type SquaresOfFeatures = ReadonlyMap<number, readonly Square[]>;

export function squaresOfFeatures(features: readonly HoldsSquares[]): SquaresOfFeatures {
  return new Map(features.map((feature) => [feature.id, (feature.squares ?? []).map(([column, row]): Square => [column, row])]));
}

/**
 * *features* with the squares *squares* gives each (names and colours stay; a feature deleted since is not brought back). A
 * feature *squares* does not know keeps its own squares but those given to another, so a square still has one feature.
 */
export function restoreSquares<F extends HoldsSquares>(features: readonly F[], squares: SquaresOfFeatures): F[] {
  const given = new Set(features.flatMap((feature) => [...(squares.get(feature.id) ?? [])].map(keyOf)));
  return features.map((feature) => {
    const restored = squares.get(feature.id);
    const kept = restored ?? (feature.squares ?? []).filter((square) => !given.has(keyOf(square)));
    return { ...feature, squares: kept.map(([column, row]): [number, number] => [column, row]) };
  });
}

/** Whether a feature's squares differ between *before* and *after* (their order aside). */
export function squaresChanged(before: readonly HoldsSquares[], after: readonly HoldsSquares[]): boolean {
  const keys = (features: readonly HoldsSquares[]) => JSON.stringify(features.map((feature) => [feature.id, (feature.squares ?? []).map(keyOf).sort()]));
  return keys(before) !== keys(after);
}

export interface History<T> {
  /** Records a step; the steps undone before it cannot be redone any more. */
  push: (step: T) => void;
  /** The last step done, now undone; null when there is none. */
  undo: () => T | null;
  /** The last step undone, now done again; null when there is none. */
  redo: () => T | null;
  canUndo: () => boolean;
  canRedo: () => boolean;
}

/** The steps of undo and redo, the last *limit* of them. */
export function history<T>(limit = 100): History<T> {
  let steps: T[] = [];
  let done = 0;         // the steps before this index are done, the others undone
  return {
    push: (step) => {
      steps = [...steps.slice(0, done), step].slice(-limit);
      done = steps.length;
    },
    undo: () => (done === 0 ? null : steps[--done]),
    redo: () => (done === steps.length ? null : steps[done++]),
    canUndo: () => done > 0,
    canRedo: () => done < steps.length,
  };
}
