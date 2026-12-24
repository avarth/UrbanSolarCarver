// The volume a criterion leaves, from the voxel counts of the run summary: as a share of the maximum volume and of what the criterion
// received, and the parts of the maximum volume the result block's bar shows (ResultBlock). Every kind of criterion has these counts, so
// every kind shows its volume the same way.
import type { RunSummary } from "../api_client/client";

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
 * count is not known or not above 0.
 */
export function volumeFiguresOf(carving: Pick<CarvingSummary, "voxels_kept" | "slope_limit_extra_voxels_removed">, voxelsAtStart: number | null | undefined,
                                maximumVolumeVoxels: number | null | undefined): VolumeFigures | null {
  if (voxelsAtStart == null || maximumVolumeVoxels == null || voxelsAtStart <= 0 || maximumVolumeVoxels <= 0) return null;
  const kept = carving.voxels_kept;
  const removedBySlopeLimit = carving.slope_limit_extra_voxels_removed;
  const removedByRule = voxelsAtStart - kept - removedBySlopeLimit;
  const removedByEarlierCriteria = maximumVolumeVoxels - voxelsAtStart;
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
