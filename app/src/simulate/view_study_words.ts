// How the result card and the project report word the figures of a view study: the names of its cases, its notes, and what its figures
// are compared with.
import { formatNumber } from "../format_numbers";
import { messages } from "../messages";
import { columnOf } from "../viewer/study_values";
import { WITHOUT_CONTEXT, type ViewCase, type ViewStudyCard } from "./view_study_card";

/** A percentage, whole; one between 0 and 1 % with a decimal, so a small view does not read as none. */
export const viewPercent = (percent: number) => formatNumber(percent, "%", percent > 0 && percent < 1 ? 1 : 0);

export const viewCaseName = (each: ViewCase) => messages.viewCases[each] ?? messages.studyStands[each];

/** What the cases of *card* are compared with: the empty site with the site without *neighbors*, each *building* with the empty site,
 *  or *both*; null when nothing is compared. */
export function viewComparisonOf(card: ViewStudyCard): "both" | "neighbors" | "building" | null {
  const compared = card.parts.flatMap(({ rows }) => rows.filter((row) => row.lost !== null).map((row) => row.case));
  if (compared.length === 0) return null;
  if (!compared.includes("none")) return "building";
  return compared.some((each) => each !== "none") ? "both" : "neighbors";
}

/** What the figures of *card* leave out or take as open. */
export function viewNotesOf(card: ViewStudyCard): string[] {
  return [
    ...(card.facesAwayShare > 0 ? [messages.viewFacesAway(viewPercent(card.facesAwayShare * 100))] : []),
    ...(card.belowHorizonOpen && card.parts.length > 0 ? [messages.viewBelowHorizonOpen] : []),
    ...(card.onNeighbors ? [messages.viewOnNeighbors] : []),
    ...(card.groundLeftOut ? [messages.viewGroundLeftOut] : []),
  ];
}

/** The case of *card* each column of the features' means is of, those that have a mean. */
export function viewFeatureCasesOf(card: ViewStudyCard): { case: ViewCase; column: string }[] {
  const cases = [...new Set(card.parts.flatMap(({ rows }) => rows.map((row) => row.case)))];
  return cases.map((each) => ({ case: each, column: each === WITHOUT_CONTEXT ? each : columnOf(each) }))
    .filter(({ column }) => card.features.some(({ up, facade }) => up?.[column] !== undefined || facade?.[column] !== undefined));
}
