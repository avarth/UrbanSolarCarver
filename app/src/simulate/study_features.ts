// The distant features a study of Distant features in view looks for: its picks, from its settings, and their names.

/** The setting that holds the picks: the features' ids, in the order the run has them. */
export const VIEW_FEATURE_IDS = "view_feature_ids";
const FEATURES_METRIC = "view_features";

/** A distant feature of the project as a study picks it. */
export interface StudyFeature {
  id: number;
  name: string;
  squares?: readonly unknown[];
}

/** The features a study of Distant features in view picks; null for a study of another metric. */
export function featuresPickedBy(entry: { metric: string; settings?: Record<string, unknown> } | undefined): number[] | null {
  if (entry === undefined || entry.metric !== FEATURES_METRIC) return null;
  const value = entry.settings?.[VIEW_FEATURE_IDS];
  return Array.isArray(value) ? value.filter((id): id is number => typeof id === "number") : [];
}

/** The features with painted squares, which a study can look for. */
export const paintedFeatures = (features: readonly StudyFeature[]) => features.filter(({ squares = [] }) => squares.length > 0);

/** The names of the features *picked* that have painted squares, in the order of the picks, as the service gives them to a run. */
export function namesOfPicked(picked: number[] | null, features: readonly StudyFeature[]): string[] {
  const painted = paintedFeatures(features);
  return (picked ?? []).flatMap((id) => painted.filter((feature) => feature.id === id).map(({ name }) => name));
}

/** Whether the distant features ticked "Blocks sun and sky" block the study: those of sun and sky (also with no study selected) and Sky
 *  exposure, not the other metrics of views. */
export const obstaclesBlockStudy = (entry: { metric: string; view_from?: string | null } | undefined) =>
  entry?.view_from == null || entry.metric === "sky_exposure";
