// The rectangle a person types for a view region (from and to a bearing, bottom and top an altitude) and the outline of corners
// the engine stores. A rectangle is written bottom edge first, with the bearings rising, and with a corner at least every 90
// degrees: the engine reads each corner within 180 degrees of the one before, so a wider rectangle needs corners between.

/** Bearings in degrees clockwise from north, each from 0 up to but not including 360 (*to* is 360 more than *from* for the whole horizon); altitudes in degrees above the horizon. */
export interface RegionRectangle {
  from: number;
  to: number;
  bottom: number;
  top: number;
}

const WIDEST_STEP = 90;

const clean = (value: number) => Number(value.toFixed(10));
const bearingOf = (value: number) => clean(((value % 360) + 360) % 360);

/**
 * Along the bottom from *from* to *to* (rising, across north when *to* is below *from*), then back along the top. A *to* that is a
 * different number from *from* but the same bearing (0 and 360) is the whole horizon: a full turn from *from*.
 */
export function outlineOfRectangle({ from, to, bottom, top }: RegionRectangle): [number, number][] {
  const width = bearingOf(to - from) === 0 && to !== from ? 360 : bearingOf(to - from);
  const steps = Math.max(1, Math.ceil(width / WIDEST_STEP));
  const bearings = Array.from({ length: steps + 1 }, (_, index) => clean(from + (width * index) / steps));
  return [...bearings.map((bearing): [number, number] => [bearing, bottom]),
          ...[...bearings].reverse().map((bearing): [number, number] => [bearing, top])];
}

/** The rectangle *outline* stands for (see outlineOfRectangle), or null for any other outline. */
export function rectangleOfOutline(outline: readonly (readonly [number, number])[]): RegionRectangle | null {
  if (outline.length < 4 || outline.length % 2 !== 0) return null;
  const half = outline.length / 2;
  const bottomEdge = outline.slice(0, half), topEdge = outline.slice(half);
  const bottom = bottomEdge[0][1], top = topEdge[0][1];
  if (!(top > bottom)) return null;
  if (!bottomEdge.every(([, altitude]) => altitude === bottom) || !topEdge.every(([, altitude]) => altitude === top)) return null;
  for (let index = 0; index < half; index += 1) {
    if (topEdge[half - 1 - index][0] !== bottomEdge[index][0]) return null;
    if (index > 0 && !(bottomEdge[index][0] > bottomEdge[index - 1][0])) return null;
  }
  // The engine reads each corner within 180 degrees of the one before, so a wider step is not the rectangle it looks like.
  if (bottomEdge.some(([bearing], index) => index > 0 && bearing - bottomEdge[index - 1][0] > 180)) return null;
  const first = bottomEdge[0][0], last = bottomEdge[half - 1][0];
  const width = last - first;
  if (!(width > 0 && width <= 360)) return null;
  // A full turn reads back as the whole horizon: from the first bearing to that bearing plus 360 (0 to 360).
  return { from: bearingOf(first), to: width === 360 ? bearingOf(first) + 360 : bearingOf(last), bottom, top };
}

/** The colours a new region takes in turn. */
export const REGION_COLOURS: readonly string[] = ["#e07a5f", "#3d85c6", "#81b29a", "#f2cc8f", "#9b72aa", "#e9c46a", "#5aa9a3", "#b5838d"];

/** The colour a region shows: its own, or the preset of its position in the list while it has none (nothing is stored until one is picked). */
export function regionColourOf(colour: string | null | undefined, index: number): string {
  return colour ?? REGION_COLOURS[index % REGION_COLOURS.length];
}

/** The first of REGION_COLOURS not in *used*, or the first of them when all are. */
export function nextRegionColour(used: readonly (string | null | undefined)[]): string {
  const taken = new Set(used.map((colour) => colour?.toLowerCase()));
  return REGION_COLOURS.find((colour) => !taken.has(colour.toLowerCase())) ?? REGION_COLOURS[0];
}

/** "Region N" with the lowest N not in *names*. */
export function nextRegionName(names: readonly string[]): string {
  let number = 1;
  while (names.includes(`Region ${number}`)) number += 1;
  return `Region ${number}`;
}
