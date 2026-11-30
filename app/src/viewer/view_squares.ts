// The grid of the view features: squares 2 degrees on a side, 180 columns (column c covers the bearings 2c to 2c + 2, clockwise from
// true north) and 38 rows (row r covers the altitudes -30 + 2r to -28 + 2r), a square being [column, row]. The same grid as the
// service's (local_web_service/view_features.py). Pure functions: the window that paints the squares and the band layer read them.

export const GRID = { squareDeg: 2, columns: 180, rows: 38, bottomDeg: -30 } as const;

export type Square = readonly [number, number];

/** The row whose bottom edge is the horizon (altitude 0): the rows under it look down. */
export const HORIZON_ROW = -GRID.bottomDeg / GRID.squareDeg;

/** Whether *square* lies below the horizon. */
export const isBelowHorizon = ([, row]: Square) => row < HORIZON_ROW;

const FULL_TURN = 360;
// A degree value a hair under a grid line is on it (0.1 + 0.2 is not 0.3 in floating point).
const TOLERANCE = 1e-9;

const wrapBearing = (bearingDeg: number) => ((bearingDeg % FULL_TURN) + FULL_TURN) % FULL_TURN;
const squareKey = ([column, row]: Square) => column * GRID.rows + row;
const bySquare = (a: Square, b: Square) => a[0] - b[0] || a[1] - b[1];

/** The square a direction falls in; null above or below the altitudes of the grid (-30 up to, not including, 46 degrees). */
export function squareAt(bearingDeg: number, altitudeDeg: number): Square | null {
  if (!Number.isFinite(bearingDeg) || !Number.isFinite(altitudeDeg)) return null;
  const row = Math.floor((altitudeDeg - GRID.bottomDeg) / GRID.squareDeg);
  if (row < 0 || row >= GRID.rows) return null;
  return [Math.floor(wrapBearing(bearingDeg) / GRID.squareDeg) % GRID.columns, row];
}

/** The bearings and the altitudes a square covers. */
export function squareRanges([column, row]: Square): { bearing: [number, number]; altitude: [number, number] } {
  const bottom = GRID.bottomDeg + row * GRID.squareDeg;
  return { bearing: [column * GRID.squareDeg, (column + 1) * GRID.squareDeg], altitude: [bottom, bottom + GRID.squareDeg] };
}

/**
 * The squares a rectangle of bearings and altitudes touches, rounded outward to the grid. A rectangle whose *toDeg* is less than
 * *fromDeg* runs across north; one 360 degrees wide or more is the whole horizon. Altitudes outside the grid are left out.
 */
export function squaresOfRectangle(fromDeg: number, toDeg: number, bottomDeg: number, topDeg: number): Square[] {
  const lowest = Math.max(0, Math.floor((Math.min(bottomDeg, topDeg) - GRID.bottomDeg) / GRID.squareDeg + TOLERANCE));
  const highest = Math.min(GRID.rows - 1, Math.ceil((Math.max(bottomDeg, topDeg) - GRID.bottomDeg) / GRID.squareDeg - TOLERANCE) - 1);
  const width = toDeg - fromDeg >= FULL_TURN ? FULL_TURN : wrapBearing(toDeg - fromDeg);
  const start = wrapBearing(fromDeg);
  const firstColumn = Math.floor(start / GRID.squareDeg + TOLERANCE);
  const lastColumn = Math.ceil((start + width) / GRID.squareDeg - TOLERANCE) - 1;
  const columnCount = Math.min(GRID.columns, lastColumn - firstColumn + 1);
  const squares: Square[] = [];
  for (let step = 0; step < columnCount; step += 1) {
    for (let row = lowest; row <= highest; row += 1) squares.push([(firstColumn + step) % GRID.columns, row]);
  }
  return squares;
}

/**
 * The bearings and altitudes that hold *squares*: the bearings the shorter way around (from the end of the widest empty stretch of
 * columns to its start), so squares on both sides of north give 354 to 4, not 0 to 360; null for none.
 */
export function extentOf(squares: readonly Square[]): { bearing: [number, number]; altitude: [number, number] } | null {
  if (squares.length === 0) return null;
  const columns = [...new Set(squares.map(([column]) => column))].sort((a, b) => a - b);
  // The widest gap between a column and the next one (the last to the first one round the circle); the extent starts after it.
  let startAt = 0;
  let widestGap = -1;
  columns.forEach((column, index) => {
    const next = index + 1 < columns.length ? columns[index + 1] : columns[0] + GRID.columns;
    if (next - column > widestGap) {
      widestGap = next - column;
      startAt = index + 1 < columns.length ? index + 1 : 0;
    }
  });
  const whole = columns.length === GRID.columns;
  const first = whole ? 0 : columns[startAt];
  const last = columns[(startAt + columns.length - 1) % columns.length];
  const rows = squares.map(([, row]) => row);
  return {
    bearing: [first * GRID.squareDeg, whole ? FULL_TURN : (last + 1) * GRID.squareDeg],
    altitude: [GRID.bottomDeg + Math.min(...rows) * GRID.squareDeg, GRID.bottomDeg + (Math.max(...rows) + 1) * GRID.squareDeg],
  };
}

interface HoldsSquares {
  id: number;
  squares?: [number, number][];
}

/** *features* with the squares of *squares* that no feature holds given to the feature *id*: features do not overlap, and a square another feature holds stays with it. */
export function withSquares<F extends HoldsSquares>(features: readonly F[], id: number, squares: readonly Square[]): F[] {
  const held = new Set(features.flatMap((feature) => (feature.squares ?? []).map(squareKey)));
  const free = [...new Map(squares.map((square) => [squareKey(square), square])).values()].filter((square) => !held.has(squareKey(square)));
  return features.map((feature) => (feature.id !== id ? feature
    : { ...feature, squares: [...(feature.squares ?? []), ...free].sort(bySquare).map(([column, row]): [number, number] => [column, row]) }));
}

/** *features* with *squares* taken from the feature *id* only: a square of another feature is not touched. */
export function withoutSquares<F extends HoldsSquares>(features: readonly F[], id: number, squares: readonly Square[]): F[] {
  const cleared = new Set(squares.map(squareKey));
  return features.map((feature) => (feature.id !== id ? feature : { ...feature, squares: (feature.squares ?? []).filter((square) => !cleared.has(squareKey(square))) }));
}

/** A feature of a Views run as the service sends it: its squares and the share of each still seen (null: no test point sees it). */
interface FeatureOfRun {
  feature_id: number | null;
  name: string;
  squares: Square[];
  still_seen: (number | null)[];
}

/** Never drawn: under "Still seen" every square of the run has a shade, which gives its colour. */
const RUN_FEATURE_COLOUR = "#808080";

/**
 * What the band draws under "Still seen" from a Views run's result: each feature of the run with its squares (its id the one the run
 * wrote, or minus its position from 1 when the run named none) and the share still seen of every square, keyed "column,row".
 */
export function stillSeenBandOf(result: { features: readonly FeatureOfRun[] }): { features: { id: number; name: string; colour: string; squares: Square[] }[];
                                                                               shades: Map<string, number | null> } {
  const shades = new Map<string, number | null>();
  const features = result.features.map(({ feature_id, name, squares, still_seen }, position) => {
    squares.forEach(([column, row], index) => shades.set(`${column},${row}`, still_seen[index] ?? null));
    return { id: feature_id ?? -(position + 1), name, colour: RUN_FEATURE_COLOUR, squares };
  });
  return { features, shades };
}
