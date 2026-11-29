// The view features of the open project (ProjectWorkspace holds this once and hands the result down): read when the project opens,
// shown at once when changed, and saved whole in the order they were changed (one project: the workspace is made anew for another).
// A save the service refuses (422, with every problem
// as sentences) puts its text in *problem* and brings back the list as the service stores it.
import { useEffect, useRef, useState } from "react";
import { failureTextOf, getViewFeatures, saveViewFeatures, type ViewFeatureJson, type ViewFeaturesReply } from "../api_client/client";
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
  /** The id a new feature takes: above every id in the list and the service's next id (count up for more than one in a save). */
  nextId: number;
  /** The service's reasons for the last refused save, or that the features could not be read; null once the next change is made. */
  problem: string | null;
  /** Shows what is given at once (the rest stays) and saves the whole list. */
  change: (next: ViewFeaturesChange) => void;
}

const NONE: ViewFeaturesReply = { features: [], eye_height_m: null, next_id: 1 };

export function useViewFeatures(token: string, project: string): ViewFeaturesHook {
  const [stored, setStored] = useState<ViewFeaturesReply>(NONE);
  const [shown, setShown] = useState<ViewFeaturesState>({ features: [], eyeHeightM: null });
  const [problem, setProblem] = useState<string | null>(null);
  // What the screen asks the service to hold, and what the service last said it holds, for code that runs after a reply.
  const wanted = useRef<ViewFeaturesState>(shown);
  const confirmed = useRef<ViewFeaturesReply>(NONE);
  // The saves go one after the other; the replies of a project closed since (the workspace is made anew for each) are dropped.
  const saves = useRef<Promise<void>>(Promise.resolve());
  const generation = useRef(0);

  useEffect(() => {
    const mine = ++generation.current;
    const arrive = (reply: ViewFeaturesReply) => {
      confirmed.current = reply;
      wanted.current = { features: reply.features, eyeHeightM: reply.eye_height_m };
      setStored(reply);
      setShown(wanted.current);
    };
    getViewFeatures(token, project).then((reply) => {
      if (generation.current === mine) arrive(reply);
    }, () => {
      if (generation.current === mine) setProblem(messages.viewFeaturesNotLoaded);
    });
    return () => { generation.current += 1; };
  }, [token, project]);

  const change = (next: ViewFeaturesChange) => {
    const mine = generation.current;
    const asked: ViewFeaturesState = { features: next.features ?? wanted.current.features, eyeHeightM: next.eyeHeightM === undefined ? wanted.current.eyeHeightM : next.eyeHeightM };
    wanted.current = asked;
    setShown(asked);
    setProblem(null);
    saves.current = saves.current.then(async () => {
      if (generation.current !== mine) return;
      try {
        const reply = await saveViewFeatures(token, project, { features: asked.features, eye_height_m: asked.eyeHeightM });
        if (generation.current !== mine) return;
        confirmed.current = reply;
        setStored(reply);
        // A later change is already shown and on its way: only the last reply puts the stored list on the screen.
        if (wanted.current === asked) setShown({ features: reply.features, eyeHeightM: reply.eye_height_m });
      } catch (error) {
        if (generation.current !== mine) return;
        wanted.current = { features: confirmed.current.features, eyeHeightM: confirmed.current.eye_height_m };
        setShown(wanted.current);
        setProblem(failureTextOf(error));
      }
    });
  };

  const nextId = Math.max(stored.next_id, ...shown.features.map((feature) => feature.id + 1));
  return { ...shown, nextId, problem, change };
}
