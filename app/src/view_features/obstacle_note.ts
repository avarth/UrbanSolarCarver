// The note under the tick "Blocks sun and sky": when the feature's squares reach so low that blocking them would change little, it says so.
// It looks only at the highest square. A square in row r spans altitudes -30 + 2 * r to -28 + 2 * r degrees, so its top is -30 + 2 * (r + 1).
import { messages } from "../messages";
import type { Square } from "../viewer/view_squares";

/** The highest top, in degrees, at which a feature is still worth a note: above it the feature blocks a fair share of the sun. */
const LOW_TOP_LIMIT_DEGREES = 6;

/** The note for a ticked feature with these squares, or null when it has none or reaches above 6 degrees. */
export function obstacleNote(squares: readonly Square[]): string | null {
  if (squares.length === 0) return null;
  const highestRow = Math.max(...squares.map(([, row]) => row));
  const top = -30 + 2 * (highestRow + 1);
  if (top <= 0) return messages.obstacleBelowHorizon;
  if (top <= LOW_TOP_LIMIT_DEGREES) return messages.obstacleOnlyLow(top);
  return null;
}
