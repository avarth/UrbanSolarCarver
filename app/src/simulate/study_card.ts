// The figures of a study's result card, from its values: the points that are not on the study's geometry (its test surfaces, the
// surroundings, the terrain and the ground) apart from those on it, whole and by the way they face. `usc simulate` counts the same way
// (local_web_service/study_figures.py); tests/data/study_figure_cases.json holds both to the same figures.
import { columnOf, countedPoints, FACING_GROUPS, facingGroups, keptShareOf, lossSpreadOf, meanOf, OPEN_COLUMN, shareAtOrAbove, valuesAt, type FacingGroup,
  type LossSpread, type StudyGeometry, type StudyStand } from "../viewer/study_values";
import type { StudyValues } from "../viewer/study_values_decoder";

export interface StudyFigures {
  mean: number;
  /** The share of points (0 to 1) at or above the target; null without one. */
  shareAtTarget: number | null;
}

export interface StudyCaseRow extends StudyFigures {
  case: StudyStand;
  /** The share (0 to 1) of the empty site's value that this case takes away; null for the empty site, and when that gives nothing. */
  lost: number | null;
}

/** The result card's content: the figures of the points that are not on the study's geometry, without the ground it stands on, and
 *  of those on it, whole and by facing. */
export interface StudyCard {
  unit: string;
  /** A quick sun hours result counted the sun on every this many days; 1 otherwise. */
  sunDayStep: number;
  /** The cases on the study's files, the surroundings, the terrain and the ground, all on the same points: the empty site, the maximum volume
   *  (its column is in the result of a study on the envelope, the massing or the base volume) and what the study has on the site; none
   *  when the study samples none of them. */
  rows: StudyCaseRow[];
  /** How the loss to what the study has on the site is spread over those points; null for a study on nothing. */
  loss: LossSpread | null;
  /** The faces of the study's geometry; null when the study does not sample them. */
  building: { stand: StudyGeometry; figures: StudyFigures; byFacing: Record<FacingGroup, StudyFigures | null> } | null;
}

/** The part of the figures that does not depend on the target; null for no points. */
const partOf = (values: Float32Array) => (values.length === 0 ? null : { values, mean: meanOf(values) });

type Part = ReturnType<typeof partOf>;

const withTarget = (part: Part, target: number | null): StudyFigures | null =>
  part === null ? null : { mean: part.mean, shareAtTarget: shareAtOrAbove(part.values, target) };

/** What the card's figures need that does not depend on the target, from the values *shown* (a column of *values*). */
export interface StudyCardParts {
  /** The points the cases and the loss are taken over. */
  counted: Uint32Array;
  cases: { case: StudyStand; part: NonNullable<Part>; kept: number | null }[];
  loss: LossSpread | null;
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
    counted,
    cases: stands.flatMap((stand) => {
      const column = stand === geometry ? shown : values.values[columnOf(stand)];
      const part = column === undefined ? null : partOf(valuesAt(column, counted));
      return part === null ? [] : [{ case: stand, part, kept: openAtCounted === null ? null : keptShareOf(part.values, openAtCounted) }];
    }),
    loss: geometry === "none" || openAtCounted === null ? null : lossSpreadOf(valuesAt(shown, counted), openAtCounted),
    building: partOf(shown.subarray(split)),
    byFacing: facing === null ? null : Object.fromEntries(FACING_GROUPS.map((group) => [group, partOf(valuesAt(shown, facing[group]))])) as Record<FacingGroup, Part>,
  };
}

/** The card from its *parts*, at *target* (the low end by value, which "at target" reads). */
export function studyCardFromParts(parts: StudyCardParts, values: StudyValues, geometry: StudyStand, target: number | null): StudyCard {
  const building = geometry === "none" ? null : withTarget(parts.building, target);
  return {
    unit: values.header.unit,
    sunDayStep: values.header.sun_day_step ?? 1,
    rows: parts.cases.map(({ case: stand, part, kept }) => ({ case: stand, ...withTarget(part, target)!, lost: stand === "none" || kept === null ? null : Math.max(0, 1 - kept) })),
    loss: parts.loss,
    building: building === null || geometry === "none" || parts.byFacing === null ? null : {
      stand: geometry, figures: building,
      byFacing: Object.fromEntries(FACING_GROUPS.map((group) => [group, withTarget(parts.byFacing![group], target)])) as Record<FacingGroup, StudyFigures | null>,
    },
  };
}

/** The card of a study on *geometry*, from its own column of *values*: what the view shows by default. */
export function studyCardOf(values: StudyValues, geometry: StudyStand, target: number | null, northDegrees: number): StudyCard {
  const shown = values.values[columnOf(geometry)] ?? new Float32Array(0);
  return studyCardFromParts(studyCardPartsOf(values, shown, geometry, northDegrees), values, geometry, target);
}
