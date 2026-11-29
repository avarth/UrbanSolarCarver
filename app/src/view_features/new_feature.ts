// A new view feature: the next free name and the first colour of the palette that no feature has.
import type { ViewFeatureJson } from "../api_client/client";

/** The colours features start with (the eight of the Views criterion's old region list, which a feature replaced). */
export const FEATURE_COLOURS: readonly string[] = ["#e07a5f", "#3d85c6", "#81b29a", "#f2cc8f", "#9b72aa", "#e9c46a", "#5aa9a3", "#b5838d"];

/** "Feature N" with the lowest N not taken (names are compared without regard to case, as the service does). */
export function nextFeatureName(features: readonly ViewFeatureJson[]): string {
  const taken = new Set(features.map((feature) => feature.name.toLowerCase()));
  let number = 1;
  while (taken.has(`feature ${number}`)) number += 1;
  return `Feature ${number}`;
}

/** The first palette colour no feature has; the first one when all are in use. */
export function nextFeatureColour(features: readonly ViewFeatureJson[]): string {
  const used = new Set(features.map((feature) => feature.colour.toLowerCase()));
  return FEATURE_COLOURS.find((colour) => !used.has(colour)) ?? FEATURE_COLOURS[0];
}

/** A feature with no squares and no ground rule, taking the id *id* (the hook's nextId). */
export function newFeature(features: readonly ViewFeatureJson[], id: number): ViewFeatureJson {
  return { id, name: nextFeatureName(features), colour: nextFeatureColour(features), squares: [], starts_at_m: null, level_m: null };
}
