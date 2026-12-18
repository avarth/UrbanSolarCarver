// The figures of a view study's result (StudyEntry.view_from), from its values: a table of its cases for the surfaces that face up and
// one for the facades. A study of the new building has one case, its own geometry, and its facades by compass point too. The points
// without a figure (ground under the buildings, surfaces that face none of the chosen distant features) are in none of them. The
// Simulate view and the project report read the same figures from here.
import { columnOf, countedPoints, distributionOf, facingGroups, FACING_GROUPS, OPEN_COLUMN, patchFacing, ROOF_NORMAL_Z, shareAtOrAbove, valuesAt,
  type FacingGroup, type StudyStand } from "../viewer/study_values";
import { FACES_AWAY, INSIDE_NEIGHBOR, type FeatureMeans, type StudyValues } from "../viewer/study_values_decoder";

/** The column of the site without the new building and without its neighbors (the terrain alone), and the case of that name. */
export const WITHOUT_CONTEXT = "without_context";

/** What stands in a case: nothing new and no neighbors, nothing new ("none", the empty site), or a geometry. */
export type ViewCase = typeof WITHOUT_CONTEXT | StudyStand;
export type Facade = Exclude<FacingGroup, "roof">;

interface Figures {
  mean: number;
  lowestTenth: number;
  /** The share of points (0 to 1) at or above the target; null without one. */
  shareAtTarget: number | null;
}

export interface ViewCaseRow extends Figures {
  case: ViewCase;
  /** The share of the compared case's view that this case takes away (0 to 1): the empty site against the site without neighbors, the
   *  others against the empty site. Null without that case, or when it sees nothing. */
  lost: number | null;
}

export interface ViewStudyCard {
  from: "surfaces" | "building";
  unit: string;
  /** The surfaces that face up, then the facades; a part without points is left out. */
  parts: { surface: "up" | "facade"; rows: ViewCaseRow[] }[];
  /** A study of the building: its facades by the compass point they face, those with points. */
  byFacing: ({ facing: Facade } & Figures)[];
  /** The mean view of each distant feature, for a study of two or more. */
  features: FeatureMeans[];
  /** The share of the surface (0 to 1) that faces none of the chosen distant features. */
  facesAwayShare: number;
  /** The project has no terrain, so the directions below the horizon count as open (the metrics that look there). */
  belowHorizonOpen: boolean;
  /** Points on ground under the building or under a neighbor were left out. */
  groundLeftOut: boolean;
  /** Surfaces that face up stand on a neighbor's roof, so their table has no case without neighbors: it would remove what they stand on. */
  onNeighbors: boolean;
}

interface Column {
  values: Float32Array;
  mean: number;
  lowestTenth: number;
}

/** What the card needs that does not depend on the target. */
export interface ViewStudyCardParts {
  card: Omit<ViewStudyCard, "parts" | "byFacing">;
  parts: { surface: "up" | "facade"; cases: { case: ViewCase; column: Column; lost: number | null }[] }[];
  byFacing: { facing: Facade; column: Column }[];
}

function columnAt(values: Float32Array, indices: Uint32Array): Column {
  const picked = valuesAt(values, indices);
  return { values: picked, ...distributionOf(picked) };
}

const caseOf = (column: string): ViewCase => (column === OPEN_COLUMN ? "none" : column as ViewCase);

export function viewStudyCardPartsOf(values: StudyValues, stand: StudyStand, northDegrees: number): ViewStudyCardParts {
  const { header, quads, leftOut, covered } = values;
  const count = header.point_count;
  const from = header.view_from ?? "surfaces";
  const counted = countedPoints(covered, count, leftOut);
  const up: number[] = [], facade: number[] = [];
  for (const point of counted) ((patchFacing(quads, point)?.up ?? 0) > ROOF_NORMAL_Z ? up : facade).push(point);
  let away = 0, onGround = 0;
  for (let point = 0; point < count; point++) {
    if (covered?.[point] === 1 || leftOut?.[point] === INSIDE_NEIGHBOR) onGround += 1;
    else if (leftOut?.[point] === FACES_AWAY) away += 1;
  }
  const shown = columnOf(stand);
  const columns = from === "building" ? header.columns.filter((column) => column === shown) : header.columns;
  const onNeighbors = header.on_neighbors === true && columns.includes(WITHOUT_CONTEXT) && up.length > 0;
  const parts = ([["up", up], ["facade", facade]] as const).filter(([, points]) => points.length > 0).map(([surface, points]) => {
    const indices = Uint32Array.from(points);
    const shownHere = onNeighbors && surface === "up" ? columns.filter((column) => column !== WITHOUT_CONTEXT) : columns;
    const columnsHere = new Map(shownHere.map((column) => [column, columnAt(values.values[column], indices)]));
    return { surface, cases: shownHere.map((column) => {
      const compared = column === WITHOUT_CONTEXT ? undefined : columnsHere.get(column === OPEN_COLUMN ? WITHOUT_CONTEXT : OPEN_COLUMN);
      const own = columnsHere.get(column)!;
      return { case: caseOf(column), column: own, lost: compared === undefined || compared.mean <= 0 ? null : 1 - own.mean / compared.mean };
    }) };
  });
  const isCounted = new Uint8Array(count);
  for (const point of counted) isCounted[point] = 1;
  const groups = from === "building" ? facingGroups(quads, 0, count, northDegrees) : null;
  const byFacing = groups === null ? [] : FACING_GROUPS.filter((group): group is Facade => group !== "roof")
    .map((facing) => ({ facing, points: groups[facing].filter((point) => isCounted[point] === 1) }))
    .filter(({ points }) => points.length > 0)
    .map(({ facing, points }) => ({ facing, column: columnAt(values.values[shown], points) }));
  const features = header.features ?? [];
  return {
    card: {
      from, unit: header.unit, features: features.length > 1 ? features : [],
      facesAwayShare: away === 0 ? 0 : away / (count - onGround), belowHorizonOpen: header.below_horizon_open === true, groundLeftOut: onGround > 0,
      onNeighbors,
    },
    parts, byFacing,
  };
}

const figuresOf = (column: Column, target: number | null): Figures =>
  ({ mean: column.mean, lowestTenth: column.lowestTenth, shareAtTarget: shareAtOrAbove(column.values, target) });

/** The card from its *parts*, at *target* (the low end by value, which "at target" reads). */
export function viewStudyCardFromParts(parts: ViewStudyCardParts, target: number | null): ViewStudyCard {
  return {
    ...parts.card,
    parts: parts.parts.map(({ surface, cases }) => ({ surface, rows: cases.map((each) => ({ case: each.case, ...figuresOf(each.column, target), lost: each.lost })) })),
    byFacing: parts.byFacing.map(({ facing, column }) => ({ facing, ...figuresOf(column, target) })),
  };
}

/** The card of a view study with *stand* on the site. */
export function viewStudyCardOf(values: StudyValues, stand: StudyStand, target: number | null, northDegrees: number): ViewStudyCard {
  return viewStudyCardFromParts(viewStudyCardPartsOf(values, stand, northDegrees), target);
}

/** The card with its features called *names*: those a current result was run for, as they are called now (a rename changes no result).
 *  Names that do not match the features in number leave them as the run called them. */
export function withFeatureNames(card: ViewStudyCard, names: readonly string[]): ViewStudyCard {
  return names.length === 0 || names.length !== card.features.length ? card : { ...card, features: card.features.map((feature, index) => ({ ...feature, name: names[index] })) };
}
