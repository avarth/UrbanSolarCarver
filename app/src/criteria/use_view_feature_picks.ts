// The view features the criteria pick, as the criteria's panels tick them: a tick shows at once and the saves go to the service one
// after the other, each with the picks as they were asked, so two quick ticks end with both picked (the last reply wins). A save the
// service refuses ends the ones waiting behind it, puts its text in *problem* and brings the stored picks back. After the window of the
// features saves them, the criteria's picks are read again from the project, and a read older than the latest change is dropped; only the
// picks are taken from it, so a criterion edit that landed meanwhile is not undone.
import { useRef, useState } from "react";
import { failureTextOf, getProject, reportServiceProblem } from "../api_client/client";
import { useProjectSession } from "../api_client/project_session";
import { useLatest } from "../hooks/use_latest";
import type { CriteriaHook } from "./use_criteria";

interface ViewFeaturePicksSource {
  criteria: CriteriaHook;
  /** Follows a request until its reply is in (the app waits for it before a rename, reset or delete of the project). */
  followed: <Reply>(request: Promise<Reply>) => Promise<Reply>;
  refreshStageStatus: () => void;
}

export interface ViewFeaturePicksHook {
  /** The ids criterion *id* picks as shown: those asked and not yet confirmed, else *stored* (the criterion entry's). */
  picksOf: (id: string, stored: readonly number[]) => readonly number[];
  /** Shows the picks and saves them after the saves already waiting. */
  pick: (id: string, ids: number[]) => void;
  /** The reason the last save was refused; null once the next pick is made. */
  problem: string | null;
  /** Reads the criteria's picks and the stage status again (after the features were saved). */
  refresh: () => void;
}

export function useViewFeaturePicks(source: ViewFeaturePicksSource): ViewFeaturePicksHook {
  const { token, project, onServiceProblem } = useProjectSession();
  const latest = useLatest(source);
  const [asked, setAsked] = useState<Record<string, readonly number[]>>({});
  const [problem, setProblem] = useState<string | null>(null);
  const saves = useRef<Promise<void>>(Promise.resolve());
  const waiting = useRef(0);
  const failures = useRef(0);
  // Counts the changes of the picks and the reads asked for: a read that is not the latest count is older than a change and is dropped.
  const sequence = useRef(0);

  const pick = (id: string, ids: number[]) => {
    setAsked((current) => ({ ...current, [id]: ids }));
    setProblem(null);
    const failuresBefore = failures.current;
    waiting.current += 1;
    saves.current = saves.current.then(async () => {
      try {
        if (failures.current !== failuresBefore) return;
        await latest.current.followed(latest.current.criteria.setViewFeatures(id, ids));
        sequence.current += 1;
        latest.current.refreshStageStatus();
      } catch (error) {
        failures.current += 1;
        if (!reportServiceProblem(error, onServiceProblem)) setProblem(failureTextOf(error));
      } finally {
        waiting.current -= 1;
        if (waiting.current === 0) setAsked({});
      }
    });
  };

  const refresh = () => {
    latest.current.refreshStageStatus();
    sequence.current += 1;
    const mine = sequence.current;
    getProject(token, project).then((detail) => {
      if (mine === sequence.current) latest.current.criteria.applyViewFeatureIds(detail.criteria ?? []);
    }).catch(onServiceProblem);
  };

  return { picksOf: (id, stored) => asked[id] ?? stored, pick, problem, refresh };
}
