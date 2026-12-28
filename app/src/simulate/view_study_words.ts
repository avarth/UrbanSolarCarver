// How the result card and the project report word the figures of a view study: the names of its cases, its warnings and notes, what its
// figures are compared with, and how it was calculated.
import { formatNumber, formattedNumber, groupedDigits, withUnit } from "../format_numbers";
import { messages } from "../messages";
import { columnOf } from "../viewer/study_values";
import { DEFAULT_PERSON_HEIGHT, DEFAULT_STANDING_SLOPE, type Viewpoint } from "../viewer/viewpoint";
import { WITHOUT_CONTEXT, type ViewCase, type ViewStudyCard } from "./view_study_card";

/** A percentage, whole; one between 0 and 1 % with a decimal, so a small view does not read as none. */
export const viewPercent = (percent: number) => formatNumber(percent, "%", percent > 0 && percent < 1 ? 1 : 0);

export const viewCaseName = (each: ViewCase) => messages.viewCases[each] ?? messages.studyStands[each];

/** What the cases of *card* are compared with: the empty site with the site without *neighbors*, each *building* with the empty site,
 *  or *both*; null when nothing is compared. */
export function viewComparisonOf(card: ViewStudyCard): "both" | "neighbors" | "building" | null {
  const compared = card.rows.filter((row) => row.lost !== null).map((row) => row.case);
  if (compared.length === 0) return null;
  if (!compared.includes("none")) return "building";
  return compared.some((each) => each !== "none") ? "both" : "neighbors";
}

/** That *share* (0 to 1) of the surface does not suit the viewpoint, and whether it is counted; null when all of it does. A share that
 *  would round to 0 % is given with a decimal, and one just under the whole is not called the whole. *estimated*: read from the
 *  files before a run, where the ground under buildings is not yet left out. */
export function unsuitableText(viewpoint: Viewpoint, share: number, maxSlope: number, included: boolean, estimated = false): string | null {
  if (share <= 0) return null;
  if (share === 1 && !included) return messages.viewNoneSuitable[viewpoint](formattedNumber(maxSlope));
  const shown = share < 1 && share > 0.99 ? 99 : share * 100;
  return messages.viewUnsuitable[viewpoint](estimated && share < 1 ? messages.aboutPercent(viewPercent(shown), !included) : viewPercent(shown), formattedNumber(maxSlope), included);
}

/** What makes the figures of *card* questionable: surfaces that do not suit the viewpoint, and slopes with nothing under them.
 *  *exclusionsListed*: the page already lists the surfaces left out, so only those that are counted are warned of. */
export function viewWarningsOf(card: ViewStudyCard, exclusionsListed = false): string[] {
  const unsuitable = exclusionsListed && !card.included ? null : unsuitableText(card.viewpoint, card.unsuitableShare, card.method?.standing_max_slope_deg ?? DEFAULT_STANDING_SLOPE, card.included);
  return [...(unsuitable === null ? [] : [unsuitable]),
          ...(card.unsupportedShare >= 0.01 ? [messages.viewUnsupportedSlope(viewPercent(card.unsupportedShare * 100))] : [])];
}

/** What the result card warns of: why there is no figure at all, and slopes with nothing under them, whose figures are too high. What else is
 *  left out or counted is in the project report. */
export function viewResultWarningsOf(card: ViewStudyCard): string[] {
  if (card.rows.length > 0) return card.unsupportedShare >= 0.01 ? [messages.viewUnsupportedSlope(viewPercent(card.unsupportedShare * 100))] : [];
  return card.unsuitableShare === 1 ? viewWarningsOf(card) : viewSurfaceNotesOf(card);
}

/** The viewpoint of *card* as a line: "Standing person, 1.5 m above the surface". */
export function viewpointLineOf(card: ViewStudyCard): string {
  return messages.viewpointLine[card.viewpoint](withUnit(formattedNumber(card.method?.person_height_m ?? DEFAULT_PERSON_HEIGHT), messages.units.metres));
}

/** The rules and tolerances *card* was calculated with, as names and values; none for a result that does not record them. */
export function viewMethodOf(card: ViewStudyCard): [string, string][] {
  const { method } = card, words = messages.viewMethod;
  if (method === null) return [];
  const metres = (value: number) => withUnit(formattedNumber(value), messages.units.metres);
  const ofSurface = card.viewpoint === "surface", ofOpenView = method.feature_cell_deg === null;
  return [
    ofSurface ? words.fromSurface(metres(method.origin_offset_m)) : words.fromPerson(metres(method.person_height_m)),
    ...(ofOpenView ? [words.directions(groupedDigits(method.direction_count)), words.highest[card.viewpoint]] : []),
    words.suitable(formattedNumber(method.standing_max_slope_deg)),
    words.spacing(metres(method.sample_spacing_m)),
    words.downward(formattedNumber(method.downward_within_deg)),
    ...(card.from === "surfaces" ? [words.ground(formattedNumber(method.ground_max_slope_deg)), words.neighborRoof(metres(method.roof_reach_m))] : []),
    ...(ofSurface && method.surface_tolerance_m !== null ? [words.skin(metres(method.surface_tolerance_m), card.rows.some((row) => row.case === "envelope" || row.case === "massing"))] : []),
    ...(card.belowHorizonOpen ? [words.belowHorizon] : []),
    ...(ofOpenView ? [] : [words.featureCells(formattedNumber(method.feature_cell_deg!), formattedNumber(method.feature_cell_height_deg!), String(method.lines_per_cell))]),
    words.rayLength(metres(method.ray_length_m)),
  ];
}

/** What a reader of the figures of *card* has to know of its surfaces: those that face away, and those on roofs of neighbors. */
export function viewSurfaceNotesOf(card: ViewStudyCard): string[] {
  return [
    ...(card.facesAwayShare > 0 ? [messages.viewFacesAway(viewPercent(card.facesAwayShare * 100))] : []),
    ...(card.onNeighbors ? [messages.viewOnNeighbors] : []),
  ];
}

/** The case of *card* each column of the features' means is of, those that have a mean. */
export function viewFeatureCasesOf(card: ViewStudyCard): { case: ViewCase; column: string }[] {
  return card.rows.map(({ case: each }) => ({ case: each, column: each === WITHOUT_CONTEXT ? each : columnOf(each) }))
    .filter(({ column }) => card.features.some(({ means }) => means?.[column] !== undefined));
}
