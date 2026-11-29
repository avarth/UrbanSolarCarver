// The view features of the open project (ProjectWorkspace holds this once and hands the result down): read when the project opens,
// shown at once when changed, and saved whole in the order they were changed (one project: the workspace is made anew for another).
// Nothing is changed or saved before the list has been read, or a save would replace the project's features with an empty list. A save
// the service refuses (422, with every problem as sentences) or that does not arrive puts its text in *problem*, drops the saves still
// waiting behind it and brings back the list the service last confirmed, so the screen and the service hold the same list.
import { useEffect, useRef, useState } from "react";
import { failureTextOf, getViewFeatures, saveViewFeatures, type ViewFeatureJson, type ViewFeaturesReply } from "../api_client/client";
import { useLatest } from "../hooks/use_latest";
import { messages } from "../messages";

export interface ViewFeaturesState {
  features: ViewFeatureJson[];
  eyeHeightM: number | null;
}

export interface ViewFeaturesChange {
  features?: ViewFeatureJson[];
  eyeHeightM?: number | null;
}

export interface ViewFeaturesHook extends ViewFeaturesState {
  /** Whether the list has been read from the service; before that, and after a failed read, a change does nothing. */
  loaded: boolean;
  /** The id a new feature takes: above every id in the list and the service's next id (count up for more than one in a save). */
  nextId: number;
  /** The service's reasons for the last refused save, or that the features could not be read; null once the next change is made or saved. */
  problem: string | null;
  /** How many times a refused save brought back the list the service last confirmed (what was undone since then is gone). */
  revertCount: number;
  /** Shows what is given at once (the rest stays) and saves the whole list; does nothing until *loaded*. */
  change: (next: ViewFeaturesChange) => void;
  /** Reads the list again after a failed read. */
  reload: () => void;
}

const NONE: ViewFeaturesReply = { features: [], eye_height_m: null, next_id: 1 };

/** Whether *after* renames, recolours or leaves out a feature of *before*: what names a run's regions and colours its results changed. */
export function namesOrColoursChanged(before: readonly ViewFeatureJson[], after: readonly ViewFeatureJson[]): boolean {
  return before.some((was) => {
    const now = after.find((feature) => feature.id === was.id);
    return now === undefined || now.name !== was.name || now.colour !== was.colour;
  });
}

/**
 * *onSaved* is told after each save the service accepted, with the features the service held before it and holds now (the criteria
 * that pick a feature may have changed or gone out of date, and a run's results name its regions by the features' names).
 */
export function useViewFeatures(token: string, project: string,
                                onSaved?: (before: readonly ViewFeatureJson[], after: readonly ViewFeatureJson[]) => void): ViewFeaturesHook {
  const [stored, setStored] = useState<ViewFeaturesReply>(NONE);
  const [shown, setShown] = useState<ViewFeaturesState>({ features: [], eyeHeightM: null });
  const [loaded, setLoaded] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [revertCount, setRevertCount] = useState(0);
  // What the screen asks the service to hold, and what the service last said it holds, for code that runs after a reply.
  const wanted = useRef<ViewFeaturesState>(shown);
  const confirmed = useRef<ViewFeaturesReply>(NONE);
  const isLoaded = useRef(false);
  // The saves go one after the other; a failure ends the ones waiting (they were made on top of the list that failed), and the replies
  // of a project closed since (the workspace is made anew for each) are dropped.
  const saves = useRef<Promise<void>>(Promise.resolve());
  const failures = useRef(0);
  const generation = useRef(0);
  const latestOnSaved = useLatest(onSaved);

  useEffect(() => {
    const mine = ++generation.current;
    getViewFeatures(token, project).then((reply) => {
      if (generation.current !== mine) return;
      confirmed.current = reply;
      wanted.current = { features: reply.features, eyeHeightM: reply.eye_height_m };
      isLoaded.current = true;
      setStored(reply);
      setShown(wanted.current);
      setLoaded(true);
    }, () => {
      if (generation.current === mine) setProblem(messages.viewFeaturesNotLoaded);
    });
    return () => { generation.current += 1; };
  }, [token, project, attempt]);

  const reload = () => {
    setProblem(null);
    setAttempt((count) => count + 1);
  };

  const change = (next: ViewFeaturesChange) => {
    if (!isLoaded.current) return;
    const mine = generation.current;
    const failuresBefore = failures.current;
    const asked: ViewFeaturesState = { features: next.features ?? wanted.current.features, eyeHeightM: next.eyeHeightM === undefined ? wanted.current.eyeHeightM : next.eyeHeightM };
    wanted.current = asked;
    setShown(asked);
    setProblem(null);
    saves.current = saves.current.then(async () => {
      if (generation.current !== mine || failures.current !== failuresBefore) return;
      try {
        const reply = await saveViewFeatures(token, project, { features: asked.features, eye_height_m: asked.eyeHeightM });
        if (generation.current !== mine) return;
        const before = confirmed.current.features;
        confirmed.current = reply;
        setStored(reply);
        setProblem(null);
        latestOnSaved.current?.(before, reply.features);
        // A later change is already shown and on its way: only the last reply puts the stored list on the screen.
        if (wanted.current === asked) {
          wanted.current = { features: reply.features, eyeHeightM: reply.eye_height_m };
          setShown(wanted.current);
        }
      } catch (error) {
        if (generation.current !== mine) return;
        failures.current += 1;
        wanted.current = { features: confirmed.current.features, eyeHeightM: confirmed.current.eye_height_m };
        setShown(wanted.current);
        setRevertCount((count) => count + 1);
        setProblem(failureTextOf(error));
      }
    });
  };

  const nextId = Math.max(stored.next_id, ...shown.features.map((feature) => feature.id + 1));
  return { ...shown, loaded, nextId, problem, revertCount, change, reload };
}
