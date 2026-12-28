// The figures of a view study's result (StudyEntry.view_from) from the viewpoint shown (viewer/viewpoint.ts): a table of its cases, and for a
// study of the new building, which has one case, its faces by the way they face. The points without a figure (ground under the buildings,
// surfaces that face none of the chosen distant features, surfaces that do not suit the viewpoint) are in none of them. The Simulate view and
// the project report read the same figures from here; `usc simulate` counts the same way (local_web_service/study_figures.py).
import { columnOf, countedPoints, facingGroups, FACING_GROUPS, lossSpreadOf, meanOf, OPEN_COLUMN, patchFacing, ROOF_NORMAL_Z, shareAtOrAbove, valuesAt,
  type FacingGroup, type LossSpread, type StudyStand } from "../viewer/study_values";
import { FACES_AWAY, INSIDE_NEIGHBOR, type MeansByColumn, type ViewMethod } from "../viewer/study_values_decoder";
import { suits, type SeenValues, type Viewpoint } from "../viewer/viewpoint";

/** The column of the site without the new building and without its neighbors (the terrain alone), and the case of that name. */
export const WITHOUT_CONTEXT = "without_context";

/** What stands in a case: nothing new and no neighbors, nothing new ("none", the empty site), or a geometry. */
export type ViewCase = typeof WITHOUT_CONTEXT | StudyStand;

interface Figures {
  mean: number;
  /** The share of points (0 to 1) at or above the target; null without one. */
  shareAtTarget: number | null;
}

export interface ViewCaseRow extends Figures {
  case: ViewCase;
  /** The share of the compared case's view that this case takes away (0 to 1): the empty site against the site without neighbors, the
   *  others against the empty site. Null without that case, or when it sees nothing. */
  lost: number | null;
  /** How that loss is spread over the points; null without the compared case. */
  loss: LossSpread | null;
}

export interface ViewStudyCard {
  from: "surfaces" | "building";
  viewpoint: Viewpoint;
  unit: string;
  /** The cases on the surfaces counted; none without a surface to count. */
  rows: ViewCaseRow[];
  /** A study of the building: its faces by the way they face, when they face more than one way. */
  byFacing: ({ facing: FacingGroup } & Figures)[];
  /** The mean view of each distant feature, for a study of two or more. */
  features: { name: string; means: MeansByColumn }[];
  /** The share of the surface (0 to 1) that does not suit the viewpoint, and whether it is in the figures all the same. */
  unsuitableShare: number;
  included: boolean;
  /** The share of the surface (0 to 1) that faces none of the chosen distant features. */
  facesAwayShare: number;
  /** A standing person: the share of the surface (0 to 1) that slopes with no terrain or building under it. */
  unsupportedShare: number;
  /** The project has no terrain, so the directions below the horizon count as open (the metrics that look there). */
  belowHorizonOpen: boolean;
  /** Surfaces that face up stand on a neighbor's roof, so there is no case without neighbors: it would remove what they stand on. */
  onNeighbors: boolean;
  /** The rules and tolerances of the calculation; null for a result that does not record them. */
  method: ViewMethod | null;
}

interface Column {
  values: Float32Array;
  mean: number;
}

/** What the card needs that does not depend on the target. */
export interface ViewStudyCardParts {
  /** The points the cases and their losses are taken over. */
  counted: Uint32Array;
  card: Omit<ViewStudyCard, "rows" | "byFacing">;
  cases: { case: ViewCase; column: Column; lost: number | null; loss: LossSpread | null }[];
  byFacing: { facing: FacingGroup; column: Column }[];
}

function columnAt(values: Float32Array, indices: Uint32Array): Column {
  const picked = valuesAt(values, indices);
  return { values: picked, mean: meanOf(picked) };
}

const caseOf = (column: string): ViewCase => (column === OPEN_COLUMN ? "none" : column as ViewCase);

export function viewStudyCardPartsOf(values: SeenValues, stand: StudyStand, northDegrees: number): ViewStudyCardParts {
  const { header, quads, leftOut, covered, steep, viewpoint, included } = values;
  const count = header.point_count;
  const from = header.view_from ?? "surfaces";
  const counted = countedPoints(covered, count, leftOut);
  let away = 0, onGround = 0, unsuitable = 0;
  for (let point = 0; point < count; point++) {
    if (covered?.[point] === 1 || leftOut?.[point] === INSIDE_NEIGHBOR) {
      onGround += 1;
      continue;
    }
    if (steep !== undefined && !suits(viewpoint, steep[point] === 1)) unsuitable += 1;
    if (leftOut?.[point] === FACES_AWAY) away += 1;
  }
  const seen = count - onGround, shareOf = (points: number, all: number) => (points === 0 || all <= 0 ? 0 : points / all);
  const shown = columnOf(stand);
  const ofStudy = from === "building" ? header.columns.filter((column) => column === shown) : header.columns;
  const onNeighbors = header.on_neighbors === true && ofStudy.includes(WITHOUT_CONTEXT) && counted.some((point) => (patchFacing(quads, point)?.up ?? 0) > ROOF_NORMAL_Z);
  const columns = counted.length === 0 ? [] : onNeighbors ? ofStudy.filter((column) => column !== WITHOUT_CONTEXT) : ofStudy;
  const held = new Map(columns.map((column) => [column, columnAt(values.values[column], counted)]));
  const cases = columns.map((column) => {
    const compared = column === WITHOUT_CONTEXT ? undefined : held.get(column === OPEN_COLUMN ? WITHOUT_CONTEXT : OPEN_COLUMN);
    const own = held.get(column)!;
    return { case: caseOf(column), column: own, lost: compared === undefined || compared.mean <= 0 ? null : 1 - own.mean / compared.mean,
             loss: compared === undefined ? null : lossSpreadOf(own.values, compared.values) };
  });
  const isCounted = new Uint8Array(count);
  for (const point of counted) isCounted[point] = 1;
  const groups = from === "building" ? facingGroups(quads, 0, count, northDegrees) : null;
  const byFacing = groups === null ? [] : FACING_GROUPS.map((facing) => ({ facing, points: groups[facing].filter((point) => isCounted[point] === 1) }))
    .filter(({ points }) => points.length > 0)
    .map(({ facing, points }) => ({ facing, column: columnAt(values.values[shown], points) }));
  const features = header.features ?? [];
  return {
    card: {
      from, viewpoint, unit: header.unit, features: features.length > 1 ? features.map((feature) => ({ name: feature.name, means: feature[viewpoint][included ? "all" : "suitable"] })) : [],
      unsuitableShare: shareOf(unsuitable, seen), included, facesAwayShare: shareOf(away, included ? seen : seen - unsuitable),
      unsupportedShare: viewpoint === "standing" ? shareOf(header.unsupported_slope_count?.[included ? "all" : "suitable"] ?? 0, included ? seen : seen - unsuitable) : 0,
      belowHorizonOpen: header.below_horizon_open === true, onNeighbors, method: header.method ?? null,
    },
    counted, cases, byFacing: byFacing.length > 1 ? byFacing : [],
  };
}

const figuresOf = (column: Column, target: number | null): Figures =>
  ({ mean: column.mean, shareAtTarget: shareAtOrAbove(column.values, target) });

/** The card from its *parts*, at *target* (the low end by value, which "at target" reads). */
export function viewStudyCardFromParts(parts: ViewStudyCardParts, target: number | null): ViewStudyCard {
  return {
    ...parts.card,
    rows: parts.cases.map((each) => ({ case: each.case, ...figuresOf(each.column, target), lost: each.lost, loss: each.loss })),
    byFacing: parts.byFacing.map(({ facing, column }) => ({ facing, ...figuresOf(column, target) })),
  };
}

/** The card of a view study with *stand* on the site. */
export function viewStudyCardOf(values: SeenValues, stand: StudyStand, target: number | null, northDegrees: number): ViewStudyCard {
  return viewStudyCardFromParts(viewStudyCardPartsOf(values, stand, northDegrees), target);
}

/** The card with its features called *names*: those a current result was run for, as they are called now (a rename changes no result).
 *  Names that do not match the features in number leave them as the run called them. */
export function withFeatureNames(card: ViewStudyCard, names: readonly string[]): ViewStudyCard {
  return names.length === 0 || names.length !== card.features.length ? card : { ...card, features: card.features.map((feature, index) => ({ ...feature, name: names[index] })) };
}
