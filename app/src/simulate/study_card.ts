// The figures of a study's result card, from its values: the points that are not on the study's geometry (its test surfaces, the
// surroundings, the terrain and the ground) apart from those on it, whole and by the way they face. The Simulate view and the project
// report read the same figures from here.
import { columnOf, countedPoints, distributionOf, FACING_GROUPS, facingGroups, keptShareOf, OPEN_COLUMN, shareAtOrAbove, valuesAt, type FacingGroup,
  type StudyGeometry, type StudyStand, type StudyStatistics } from "../viewer/study_values";
import type { StudyValues } from "../viewer/study_values_decoder";

export interface StudyCaseRow {
  case: StudyStand;
  mean: number;
  lowestTenth: number;
  /** The share of points (0 to 1) at or above the target; null without one. */
  shareAtTarget: number | null;
  /** The share (0 to 1) of the empty site's value that this case takes away; null for the empty site, and when that gives nothing. */
  lost: number | null;
}

/** The result card's content: the statistics of the points that are not on the study's geometry, without the ground it stands on, and
 *  of those on it, whole and by facing. */
export interface StudyCard {
  unit: string;
  /** A quick sun hours result counted the sun on every this many days; 1 otherwise. */
  sunDayStep: number;
  /** The cases on the study's files, the surroundings, the terrain and the ground, all on the same points: the empty site, the maximum volume
   *  (its column is in the result of a study on the envelope, the massing or the base volume) and what the study has on the site; none
   *  when the study samples none of them. */
  rows: StudyCaseRow[];
  /** Points on ground under a building were left out of them. */
  groundLeftOut: boolean;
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
  cases: { case: StudyStand; part: NonNullable<Part> }[];
  groundLeftOut: boolean;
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
  const openAtCounted = open === null ? null : valuesAt(open, counted);
  const stands = [...new Set<StudyStand>(["none", "max_volume", geometry])].filter((stand) => stand !== "max_volume" || geometry !== "none");
  return {
    cases: stands.flatMap((stand) => {
      const column = stand === geometry ? shown : values.values[columnOf(stand)];
      const part = column === undefined ? null : partOf(valuesAt(column, counted), openAtCounted);
      return part === null ? [] : [{ case: stand, part }];
    }),
    groundLeftOut: counted.length < split,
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
    rows: parts.cases.map(({ case: stand, part }) => ({ case: stand, ...part.distribution, shareAtTarget: shareAtOrAbove(part.values, target),
                                                      lost: stand === "none" || part.kept === null ? null : Math.max(0, 1 - part.kept) })),
    groundLeftOut: parts.groundLeftOut,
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
