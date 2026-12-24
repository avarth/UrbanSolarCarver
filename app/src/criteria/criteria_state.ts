// What the criteria list needs to know about its cards, with no React: which criteria are on, the status of a card, its result
// line, where the selection goes when a card is removed, the order after a card is moved, and the files of the other criteria.
import type { ChainSummary, CriterionCarvingSummary, CriterionEntry } from "../api_client/client";
import { messages } from "../messages";
import { formattedNumber, formatPercent, groupedDigits, withUnit } from "../format_numbers";
import type { StageRunState } from "../common/run_state";
import type { StageState } from "../stages";

export type CardStatus =
  | { kind: "current" | "out_of_date" | "running" | "bypassed" | "no_test_surfaces" | "not_run" }
  | { kind: "updates_from"; from: string };

/** The criteria that are on before a criterion in the chain, in order, and whether the carving of each is current. */
export interface EarlierCriteria {
  ids: readonly string[];
  everyCarvingCurrent: boolean;
}

/** What a run of the project would do: its analysis (and the carving after it), only the carving, or nothing (null). */
export type RunAction = "analysis" | "carving" | null;

/** The run the stages call for (the project's, which sum up the criteria that are on): Criteria's pinned button offers this one. */
export function runActionOf(stages: Record<"preprocessing" | "thresholding", StageState>): RunAction {
  if (stages.preprocessing !== "current") return "analysis";
  return stages.thresholding === "current" ? null : "carving";
}

/**
 * "Carving updated: Daylight, Solar energy." for the criteria *carvedIds* of a finished run, by their names; "Carving updated."
 * with one criterion (absent *criterionNames*) or when the names are gone; null when the run carved nothing.
 */
export function carvingUpdatedText(carvedIds: readonly string[], criterionNames: Readonly<Record<string, string>> | undefined): string | null {
  if (carvedIds.length === 0) return null;
  const names = carvedIds.flatMap((id) => criterionNames?.[id] ?? []);
  return names.length === 0 ? messages.carvingUpdated : messages.carvingUpdatedOf(names.join(", "));
}

/** The stages of each criterion that is on, by criterion id (a bypassed criterion is not in it). */
export type StagesByCriterion = Record<string, Record<"preprocessing" | "thresholding", StageState>>;

/**
 * The stages of each criterion as the service gives them (ProjectDetail.criterion_status, StageStatusReply.criteria: a dict of
 * dicts the generated types leave open), with a stage it does not name as missing; empty without them.
 */
export function stagesByCriterionOf(status: Record<string, Record<string, StageState>> | undefined): StagesByCriterion {
  return Object.fromEntries(Object.entries(status ?? {}).map(([id, stages]) => [id, {
    preprocessing: stages.preprocessing ?? "missing", thresholding: stages.thresholding ?? "missing",
  }]));
}

/** The criteria that are on, in chain order. */
export function activeCriteria(criteria: CriterionEntry[]): CriterionEntry[] {
  return criteria.filter((criterion) => !criterion.bypassed);
}

/**
 * What a card says about its criterion. Bypassed, running and without test surfaces come first. Then, from its stages: current;
 * not run yet when either stage is missing; out of date when its preprocessing is, or when its thresholding is and every earlier
 * criterion that is on is current; "updates from" the first earlier criterion that is on and not current when its thresholding
 * is out of date only because that one will change the voxels it decides among (out of date while any criterion that is on
 * protects nothing, since no run starts then). During a run, *stagesByCriterion* are those stagesDuringRun gives.
 */
export function criterionStatus(entry: CriterionEntry, criteria: CriterionEntry[], stagesByCriterion: StagesByCriterion, runningId: string | null): CardStatus {
  if (entry.bypassed) return { kind: "bypassed" };
  if (runningId === entry.id) return { kind: "running" };
  if ((entry.test_surface_files ?? []).length === 0) return { kind: "no_test_surfaces" };
  const stages = stagesByCriterion[entry.id];
  if (stages === undefined || stages.preprocessing === "missing" || stages.thresholding === "missing") return { kind: "not_run" };
  if (stages.preprocessing === "out_of_date") return { kind: "out_of_date" };
  if (stages.thresholding === "current") return { kind: "current" };
  const active = activeCriteria(criteria);
  const earlier = active.slice(0, active.findIndex((criterion) => criterion.id === entry.id));
  const earlierNotCurrent = earlier.find((criterion) => !isCurrent(stagesByCriterion[criterion.id]));
  // "Updates from" names only a criterion a run brings up to date first: while any criterion that is on protects nothing, the run
  // is refused.
  const runRefused = criteriaProtectingNothing(criteria).length > 0;
  return earlierNotCurrent === undefined || runRefused ? { kind: "out_of_date" } : { kind: "updates_from", from: earlierNotCurrent.name };
}

/** The criteria that are on and protect nothing (no test surfaces): a run refuses to start while there is one. */
export function criteriaProtectingNothing(criteria: CriterionEntry[]): CriterionEntry[] {
  return activeCriteria(criteria).filter((criterion) => (criterion.test_surface_files ?? []).length === 0);
}

function isCurrent(stages: StagesByCriterion[string] | undefined): boolean {
  return stages !== undefined && stages.preprocessing === "current" && stages.thresholding === "current";
}

/**
 * The stages of each criterion while a run goes on (*progress*: the state of each criterion's stages in it, run_state's
 * criterionProgressOf): a stage the run has done is current, one it has still to do is out of date (the status read before the
 * run may call it current), a missing one stays missing until done. The cards read their status from these.
 */
export function stagesDuringRun(stagesByCriterion: StagesByCriterion, progress: Record<string, Record<string, StageRunState>>): StagesByCriterion {
  const during: StagesByCriterion = { ...stagesByCriterion };
  for (const [id, stages] of Object.entries(progress)) {
    const ofCriterion = { ...(during[id] ?? { preprocessing: "missing", thresholding: "missing" }) };
    for (const stage of ["preprocessing", "thresholding"] as const) {
      const runState = stages[stage];
      if (runState === "done") ofCriterion[stage] = "current";
      else if (runState !== undefined && ofCriterion[stage] === "current") ofCriterion[stage] = "out_of_date";
    }
    during[id] = ofCriterion;
  }
  return during;
}

/** The words of a card's status; null for a current criterion, whose card shows its result line instead. */
export function cardStatusText(status: CardStatus): string | null {
  switch (status.kind) {
    case "current":
      return null;
    case "out_of_date":
      return messages.criterionOutOfDate;
    case "updates_from":
      return messages.criterionUpdatesFrom(status.from);
    case "running":
      return messages.criterionRunning;
    case "bypassed":
      return messages.criterionOff;
    case "no_test_surfaces":
      return messages.criterionNeedsTestSurfaces;
    case "not_run":
      return messages.criterionNotRunYet;
  }
}

/**
 * What a criterion's carving gives, in one line that always ends with the volume it kept. Before the volume: "Whole view kept" for a view
 * criterion that counts every test point, "Whole view kept from 12 m up" for one that counts them from a height, "View kept 75 %" for one
 * whose run reports the share, "Performance 71 %" for a weighted mode whose run reports the performance, and nothing for the others
 * ("Keeps 61 % of the volume"). Null while the criterion has no numbers.
 * The volume is the one that reached the criterion: the maximum volume for the *first*, what the one before kept for a later one ("the
 * remaining volume").
 */
export function cardResultLine(summary: CriterionCarvingSummary, first = true): string | null {
  const carving = summary.carving;
  if (carving === null) return null;
  const kept = formatPercent(carving.retention_pct);
  // Under Whole view the run counts the test points from the height up (all of them at 0); under Share of the view it reports the share kept.
  const counted = carving.view?.counted ?? null;
  if (counted !== null) {
    const wholeView = counted.from_m > 0 ? messages.wholeViewKeptFromSummary(withUnit(formattedNumber(counted.from_m), messages.units.metres)) : messages.wholeViewKeptSummary;
    return messages.criterionVolumeKeptAfter(wholeView, kept, first);
  }
  const viewKept = carving.view?.view_kept ?? null;
  if (viewKept !== null) return messages.criterionVolumeKeptAfter(messages.viewKeptSummary(formatPercent(viewKept * 100)), kept, first);
  const performance = carving.performance?.performance ?? null;
  return performance !== null
    ? messages.criterionVolumeKeptWithPerformance(formatPercent(performance * 100), kept, first)
    : messages.criterionVolumeKept(kept, first);
}

/**
 * "Combined result: kept 61 % of the maximum volume" with two or more criteria on. With a base height (the kept volume of the
 * last criterion, *lastCarving*) it adds "12 400 m³ of it above the base height", and then shows with one criterion too, as
 * "Result: ...". Null without a chain, with one criterion and no base height, or when the share is unknown.
 */
export function chainSummaryLine(chain: ChainSummary | null | undefined, lastCarving: CriterionCarvingSummary["carving"] | undefined,
                                 criteriaOn: number): string | null {
  if (chain === null || chain === undefined || criteriaOn < 1 || chain.share_of_max_volume_kept === null) return null;
  const kept = lastCarving?.kept_volume ?? null;
  if (criteriaOn < 2 && kept === null) return null;
  return messages.chainKept(formatPercent(chain.share_of_max_volume_kept * 100),
    kept === null ? null : groupedDigits(Math.round(kept.decided_volume_kept_m3)), criteriaOn);
}

/**
 * The selection once *removedId* is removed from *criteria* (the list before the removal): unchanged unless the removed card is the
 * selected one, then the card after it, else the one before it. With no other card the selection stays as it is.
 */
export function selectionAfterRemoving(criteria: CriterionEntry[], removedId: string, selectedId: string): string {
  if (removedId !== selectedId) return selectedId;
  const position = criteria.findIndex((criterion) => criterion.id === removedId);
  const neighbour = criteria[position + 1] ?? criteria[position - 1];
  return neighbour === undefined ? selectedId : neighbour.id;
}

/** A card's line: its result while current (empty until the run summary is in), else the words of its status. */
export function cardLineOf(status: CardStatus, summary: CriterionCarvingSummary | undefined, first = true): string {
  return cardStatusText(status) ?? (summary === undefined ? null : cardResultLine(summary, first)) ?? "";
}

/** The order once the card *id* moves one place up (-1) or down (1); null when it is at that end already. */
export function orderAfterMoving(ids: readonly string[], id: string, step: -1 | 1): string[] | null {
  const position = ids.indexOf(id);
  const target = position + step;
  if (position < 0 || target < 0 || target >= ids.length) return null;
  const order = [...ids];
  [order[position], order[target]] = [order[target], order[position]];
  return order;
}

/** The order once the card *draggedId* is dropped on *targetId*: it takes that card's place; null when nothing moves. */
export function orderAfterDropping(ids: readonly string[], draggedId: string, targetId: string): string[] | null {
  const from = ids.indexOf(draggedId), to = ids.indexOf(targetId);
  if (from < 0 || to < 0 || from === to) return null;
  const order = ids.filter((id) => id !== draggedId);
  order.splice(to, 0, draggedId);
  return order;
}
