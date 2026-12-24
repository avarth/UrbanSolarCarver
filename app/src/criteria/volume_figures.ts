// The volume a criterion leaves: as a share of the maximum volume and of what the criterion received, and the parts of the maximum volume
// the result block's bar shows (ResultBlock), so every kind of criterion shows its volume the same way. Two sources give the same figures,
// both of the carving itself: the shares the engine reports with a weighted criterion's performance, and the carving's voxel counts (those
// it received, those it kept, those of the maximum volume). Figures that do not fit each other are refused, never drawn.
import type { PerformanceSummary, RunSummary } from "../api_client/client";

type CarvingSummary = NonNullable<RunSummary["carving"]>;

/** What became of the maximum volume, each a share of it (0 to 1); the four add up to 1. */
export interface VolumeParts {
  /** What the criterion kept. */
  kept: number;
  /** What the criterion's rule removed (its cutoff, with "carve above"), the slope limit's voxels apart. */
  removedByRule: number;
  /** What the criterion's slope limit removed. */
  removedBySlopeLimit: number;
  /** What the criteria before it removed; 0 for the first. */
  removedByEarlierCriteria: number;
}

export interface VolumeFigures {
  /** The kept voxels over those of the maximum volume. */
  volume: number;
  /** The kept voxels over those the criterion received. */
  volumeOfReceived: number;
  parts: VolumeParts;
}

/**
 * The volume figures of a carving that received *voxelsAtStart* voxels of a maximum volume of *maximumVolumeVoxels*. Null while either
 * count is not known or not above 0, and for counts that do not fit each other (more received than the maximum volume holds, more kept
 * and taken by the slope limit than received): those are not one carving's counts.
 */
export function volumeFiguresOf(carving: Pick<CarvingSummary, "voxels_kept" | "slope_limit_extra_voxels_removed">, voxelsAtStart: number | null | undefined,
                                maximumVolumeVoxels: number | null | undefined): VolumeFigures | null {
  if (voxelsAtStart == null || maximumVolumeVoxels == null || voxelsAtStart <= 0 || maximumVolumeVoxels <= 0) return null;
  const kept = carving.voxels_kept;
  const removedBySlopeLimit = carving.slope_limit_extra_voxels_removed;
  const removedByRule = voxelsAtStart - kept - removedBySlopeLimit;
  const removedByEarlierCriteria = maximumVolumeVoxels - voxelsAtStart;
  if (kept < 0 || removedBySlopeLimit < 0 || removedByRule < 0 || removedByEarlierCriteria < 0) return null;
  return {
    volume: kept / maximumVolumeVoxels,
    volumeOfReceived: kept / voxelsAtStart,
    parts: {
      kept: kept / maximumVolumeVoxels,
      removedByRule: removedByRule / maximumVolumeVoxels,
      removedBySlopeLimit: removedBySlopeLimit / maximumVolumeVoxels,
      removedByEarlierCriteria: removedByEarlierCriteria / maximumVolumeVoxels,
    },
  };
}

// A share that is 0 but for the rounding of the engine's divisions
const ROUNDING = 1e-9;

/**
 * The volume figures of a weighted criterion's carving, from the shares its performance block reports. The engine measures them against
 * the maximum volume itself, so they hold for the carving whatever the run summary lists now. Null for a carving that kept nothing: its
 * two shares are then both 0 and cannot say what it received (the carving's voxel counts can, volumeFiguresOf); and for shares that do
 * not fit each other. A criterion that received nothing has no performance block at all.
 */
export function volumeFiguresOfPerformance(performance: Pick<PerformanceSummary, "volume" | "volume_of_received" | "slope_limit_volume">): VolumeFigures | null {
  const kept = performance.volume;
  const keptOfReceived = performance.volume_of_received;
  if (keptOfReceived <= 0) return null;
  // What the criterion received, as a share of the maximum volume
  const received = kept / keptOfReceived;
  const removedBySlopeLimit = performance.slope_limit_volume ?? 0;
  const removedByRule = received - kept - removedBySlopeLimit;
  const removedByEarlierCriteria = 1 - received;
  if (removedByRule < -ROUNDING || removedByEarlierCriteria < -ROUNDING) return null;
  return {
    volume: kept,
    volumeOfReceived: keptOfReceived,
    parts: { kept, removedByRule: Math.max(0, removedByRule), removedBySlopeLimit, removedByEarlierCriteria: Math.max(0, removedByEarlierCriteria) },
  };
}
