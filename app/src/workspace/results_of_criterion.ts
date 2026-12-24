// What the result steps read for the selected criterion from a run summary of the whole chain: its carving, its place in the chain, the volume it leaves, how its view regions were
// cut into cells or its targets sampled, and from those where the 3D view cuts its test surfaces (a Views criterion that counts its
// points from a height).
import type { RunSummary, ViewCellsSummary, ViewTargetsSummary } from "../api_client/client";
import { countedFromHeightOf, type TestPointHeights } from "../criteria/CarvingStep";
import { volumeFiguresOf, type VolumeFigures } from "../criteria/volume_figures";
import type { FormState } from "../settings_form/form_state";
import type { Point3 } from "../viewer/local_origin";

/**
 * The carving of the selected criterion in the run summary (its entry of the chain's criteria); without a criterion, or from a
 * summary that lists none, the carving of the last criterion that is on.
 */
export function carvingOfCriterion(summary: RunSummary | null, criterionId?: string): RunSummary["carving"] {
  const entries = summary?.criteria ?? [];
  if (criterionId === undefined || entries.length === 0) return summary?.carving ?? null;
  return entries.find((entry) => entry.id === criterionId)?.carving ?? null;
}

/**
 * Whether the criterion whose carving is shown (carvingOfCriterion) is the first and the last of the criteria that are on, which the run
 * summary lists in chain order; both for a criterion it does not list.
 */
export function placeInChainOf(summary: RunSummary | null, criterionId?: string): { first: boolean; last: boolean } {
  const entries = summary?.criteria ?? [];
  const place = criterionId === undefined ? entries.length - 1 : entries.findIndex((entry) => entry.id === criterionId);
  return place === -1 ? { first: true, last: true } : { first: place === 0, last: place === entries.length - 1 };
}

/** The selected criterion's entry in the run summary; without a criterion, the last one listed. */
function entryOfCriterion(summary: RunSummary | null, criterionId?: string) {
  const entries = summary?.criteria ?? [];
  return criterionId === undefined ? entries[entries.length - 1] : entries.find((candidate) => candidate.id === criterionId);
}

/**
 * The volume the selected criterion leaves (volumeFiguresOf), read against the maximum volume: the voxels the first listed criterion
 * started with. Null for a summary that lists no criteria, for a criterion it does not list or that has no carving, and while a count is
 * missing.
 * The summary lists the criteria that are on now, in today's order, each with the counts of its own last carving. Those are one chain only
 * when each criterion received what the one before it kept. After a reorder, or while an earlier criterion was carved again and this one
 * was not, they are not, and there are no figures: the first listed criterion's voxels would not be this carving's maximum volume. A first
 * criterion that was switched off leaves counts that still fit; the page knows of that one (useCurveValidity, earlierAsCarved).
 */
export function volumeFiguresOfCriterion(summary: RunSummary | null, criterionId?: string): VolumeFigures | null {
  const entries = summary?.criteria ?? [];
  const place = criterionId === undefined ? entries.length - 1 : entries.findIndex((candidate) => candidate.id === criterionId);
  if (place < 0) return null;
  const entry = entries[place];
  if (entry.carving === null) return null;
  for (let later = 1; later <= place; later += 1) {
    const keptBefore = entries[later - 1].carving?.voxels_kept;
    if (keptBefore === undefined || entries[later].voxels_at_start !== keptBefore) return null;
  }
  return volumeFiguresOf(entry.carving, entry.voxels_at_start, entries[0].voxels_at_start);
}

/**
 * How the selected criterion's view regions were cut into cells in the run summary (a view criterion that looks at distant
 * features); null for one that looks at targets, another mode or no run.
 */
export function viewCellsOfCriterion(summary: RunSummary | null, criterionId?: string): ViewCellsSummary | null {
  return entryOfCriterion(summary, criterionId)?.view_cells ?? null;
}

/** The selected criterion's targets and how they were sampled in the run summary (a view criterion that looks at targets); else null. */
export function viewTargetsOfCriterion(summary: RunSummary | null, criterionId?: string): ViewTargetsSummary | null {
  return entryOfCriterion(summary, criterionId)?.view_targets ?? null;
}

/**
 * Where the 3D view cuts the selected criterion's test surfaces: for a view criterion on Whole view that counts its test points from a
 * height above 0 (the one the fold's control shows, *heldHeight* while it is moved), at the elevation of its lowest test point plus that
 * height, in the local coordinates of the meshes; null in every other case, and before an analysis has reported that elevation.
 */
export function testSurfacesCutOf(form: FormState, criterionId: string | undefined, heldHeight: number | null,
                                  pointHeights: TestPointHeights | null, origin: Point3): { groupId: string; z: number } | null {
  const height = countedFromHeightOf(form, heldHeight);
  const lowestZ = pointHeights?.points_lowest_z ?? null;
  if (height === null || lowestZ === null || criterionId === undefined) return null;
  return { groupId: criterionId, z: lowestZ + height - origin[2] };
}
