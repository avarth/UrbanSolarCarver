// What a cutoff on the histogram of a criterion's carving rule would carve, worked out in the browser from the score points of the last
// carving (UX proposal 1), before any run: the share of the volume it keeps. The points are ranked by the score the engine compared
// with the cutoff, highest first.
// The run gives the exact numbers: it applies the slope limit and sees every voxel where the points are thinned (over a million voxels).

/** The compared scores of the points, highest first; points without a finite compared score are left out. */
export function rankScorePoints(compared: Float32Array): Float64Array {
  return Float64Array.from(compared).filter(Number.isFinite).sort((first, second) => second - first);
}

/** How many points score above *cutoff* (the ones it carves): a binary search of the descending scores. */
function countAbove(ranked: Float64Array, cutoff: number): number {
  let low = 0, high = ranked.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (ranked[middle] > cutoff) low = middle + 1;
    else high = middle;
  }
  return low;
}

/** The share of the points, 0 to 1, that *cutoff* keeps: the volume kept before the slope limit. All of it without points. */
export function keptShareAt(ranked: Float64Array, cutoff: number): number {
  const count = ranked.length;
  return count === 0 ? 1 : (count - countAbove(ranked, cutoff)) / count;
}

/** A step for a cutoff up to *highest*: a hundredth of it or less, rounded down to a power of ten (1 when there is no range). */
export function cutoffStep(highest: number): number {
  return highest > 0 ? 10 ** Math.floor(Math.log10(highest / 100)) : 1;
}

/** *value* rounded to a whole number of *step*, without the floating point noise of the division (0.30000000000000004). */
export function roundedToStep(value: number, step: number): number {
  return Number((Math.round(value / step) * step).toPrecision(12));
}
