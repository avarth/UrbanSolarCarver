// The figures of a study's result card, from its values: the points that are not on the study's geometry (its test surfaces, the
// surroundings, the terrain and the ground) apart from those on it, whole and by the way they face. The Simulate view and the project
// report read the same figures from here.
import { columnOf, countedPoints, distributionOf, FACING_GROUPS, facingGroups, keptShareOf, OPEN_COLUMN, shareAtOrAbove, valuesAt, type FacingGroup,
  type StudyGeometry, type StudyStand, type StudyStatistics } from "../viewer/study_values";
import type { StudyValues } from "../viewer/study_values_decoder";

/** The result card's content: the statistics of the points that are not on the study's geometry, without the ground it stands on, and
 *  of those on it, whole and by facing. */
export interface StudyCard {
  unit: string;
  /** A quick sun hours result counted the sun on every this many days; 1 otherwise. */
  sunDayStep: number;
  /** The study's files, the surroundings, the terrain and the ground; null when the study samples none of them. */
  surroundings: StudyStatistics | null;
  /** Points on ground the study's geometry stands on were left out of them. */
  groundLeftOut: boolean;
  /** What the same points keep of the no-build value with the maximum volume standing instead, for a study on the envelope, the
   *  massing or the base volume (its result has the maximum volume's column too); null otherwise. */
  maxVolumeKeptShare: number | null;
  /** The faces of the study's geometry; null when the study does not sample them. */
  building: { stand: StudyGeometry; statistics: StudyStatistics; byFacing: Record<FacingGroup, StudyStatistics | null> } | null;
}

/** The part of the statistics that does not depend on the target, of *values* and of their no-build values *open*; null for no points. */
function partOf(values: Float32Array, open: Float32Array | null) {
  if (values.length === 0) return null;
  return { values, distribution: distributionOf(values), kept: open === null ? null : keptShareOf(values, open) };
}

type Part = ReturnType<typeof partOf>;

const withTarget = (part: Part, target: number | null): StudyStatistics | null =>
  part === null ? null : { ...part.distribution, shareAtTarget: shareAtOrAbove(part.values, target), keptShare: part.kept };

/** What the card's figures need that does not depend on the target, from the values *shown* (a column of *values*). */
export interface StudyCardParts {
  surroundings: Part;
  groundLeftOut: boolean;
  maxVolumeKept: number | null;
  building: Part;
  byFacing: Record<FacingGroup, Part> | null;
}

/** The points on the study's geometry are the last ones; the card has them apart, and by the way they face. */
export function studyCardPartsOf(values: StudyValues, shown: Float32Array, geometry: StudyStand, northDegrees: number): StudyCardParts {
  const open = values.values[OPEN_COLUMN] ?? null;
  const count = shown.length;
  const onGeometry = geometry === "none" ? 0 : Math.min(count, Math.max(0, values.header.geometry_point_count ?? 0));
  const split = count - onGeometry;
  const counted = countedPoints(values.covered, split);
  const facing = onGeometry === 0 ? null : facingGroups(values.quads, split, count, northDegrees);
  const maxVolume = geometry === "max_volume" || geometry === "none" ? null : values.values[columnOf("max_volume")] ?? null;
  return {
    surroundings: partOf(valuesAt(shown, counted), open === null ? null : valuesAt(open, counted)),
    groundLeftOut: counted.length < split,
    maxVolumeKept: maxVolume === null || open === null || counted.length === 0 ? null : keptShareOf(valuesAt(maxVolume, counted), valuesAt(open, counted)),
    building: partOf(shown.subarray(split), open === null ? null : open.subarray(split)),
    byFacing: facing === null ? null : Object.fromEntries(FACING_GROUPS.map((group) =>
      [group, partOf(valuesAt(shown, facing[group]), open === null ? null : valuesAt(open, facing[group]))])) as Record<FacingGroup, Part>,
  };
}

/** The card from its *parts*, at *target* (the low end by value, which "at target" reads). */
export function studyCardFromParts(parts: StudyCardParts, values: StudyValues, geometry: StudyStand, target: number | null): StudyCard {
  const building = geometry === "none" ? null : withTarget(parts.building, target);
  return {
    unit: values.header.unit,
    sunDayStep: values.header.sun_day_step ?? 1,
    surroundings: withTarget(parts.surroundings, target),
    groundLeftOut: parts.groundLeftOut,
    maxVolumeKeptShare: parts.maxVolumeKept,
    building: building === null || geometry === "none" || parts.byFacing === null ? null : {
      stand: geometry, statistics: building,
      byFacing: Object.fromEntries(FACING_GROUPS.map((group) => [group, withTarget(parts.byFacing![group], target)])) as Record<FacingGroup, StudyStatistics | null>,
    },
  };
}

/** The card of a study on *geometry*, from its own column of *values*: what the view shows by default. */
export function studyCardOf(values: StudyValues, geometry: StudyStand, target: number | null, northDegrees: number): StudyCard {
  const shown = values.values[columnOf(geometry)] ?? new Float32Array(0);
  return studyCardFromParts(studyCardPartsOf(values, shown, geometry, northDegrees), values, geometry, target);
}
