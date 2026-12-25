// What the result steps read for the selected criterion from a run summary of the whole chain: its carving, whether it is the last of the chain, the volume it leaves, how its view regions were
// cut into cells or its targets sampled, and from those where the 3D view cuts its test surfaces (a Views criterion that counts its
// points from a height).
import type { RunSummary, ViewCellsSummary, ViewTargetsSummary } from "../api_client/client";
import { countedFromHeightOf, type TestPointHeights } from "../criteria/CarvingStep";
import { volumeFiguresOf, type VolumeFigures } from "../criteria/volume_figures";
import type { FormState } from "../settings_form/form_state";
import type { Point3 } from "../viewer/local_origin";

/**
 * The selected criterion's entry in the run summary, which lists the criteria that are on in chain order; without a criterion, the last
 * one listed. Undefined for a criterion the summary does not list, and for a summary that lists none. Everything below is read from it.
 */
function entryOfCriterion(summary: RunSummary | null, criterionId?: string) {
  const entries = summary?.criteria ?? [];
  return criterionId === undefined ? entries[entries.length - 1] : entries.find((candidate) => candidate.id === criterionId);
}

/**
 * The carving of the selected criterion in the run summary (its entry of the chain's criteria); without a criterion, or from a
 * summary that lists none, the carving of the last criterion that is on, which such a summary still carries.
 */
export function carvingOfCriterion(summary: RunSummary | null, criterionId?: string): RunSummary["carving"] {
  const listsCriteria = (summary?.criteria ?? []).length > 0;
  if (criterionId === undefined || !listsCriteria) return summary?.carving ?? null;
  return entryOfCriterion(summary, criterionId)?.carving ?? null;
}

/**
 * Whether the criterion whose carving is shown (carvingOfCriterion) is the last of the criteria that are on, so that no later one removes
 * more volume; true as well for a criterion the summary does not list.
 */
export function isLastInChain(summary: RunSummary | null, criterionId?: string): boolean {
  const entries = summary?.criteria ?? [];
  const entry = entryOfCriterion(summary, criterionId);
  return entry === undefined || entry === entries[entries.length - 1];
}

/**
 * The volume the selected criterion leaves (volumeFiguresOf), from the counts of its own carving: the voxels it received, those it kept
 * and those of the maximum volume. They are one carving's, so they fit each other whatever the summary lists now: the criteria that are
 * on today, in today's order, which need not be the chain this carving was made in (one before it switched off or carved again since,
 * the list reordered). Null for a summary that lists no criteria, for a criterion it does not list or that has no carving, and for a
 * carving that does not report the maximum volume (one of an earlier version).
 */
export function volumeFiguresOfCriterion(summary: RunSummary | null, criterionId?: string): VolumeFigures | null {
  const carving = entryOfCriterion(summary, criterionId)?.carving ?? null;
  return carving === null ? null : volumeFiguresOf(carving, carving.voxels_occupied, carving.voxels_max_volume);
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
