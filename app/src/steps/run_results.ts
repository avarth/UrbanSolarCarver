// The results of the project's runs that the steps and the 3D view show: the run summary, the score points, the sky dome, what a
// Views criterion still sees of each painted square, the envelope and building massing meshes and plates.json. Each is fetched again when a stage that writes it has run (UX 6.3:
// results arrive stage by stage), and the result of the last request wins. A result a stage has not written (yet) is null. The
// score points and the sky dome are those of the selected criterion: another criterion selected fetches them again, and so does
// the selected one gaining results in its stage status (turned back on after a bypass). The run summary, which lists only the
// criteria that are on, is fetched again when they change.
import { useCallback, useEffect, useEffectEvent, useRef, useState } from "react";
import type * as THREE from "three";
import {
  ApiError, getCarvedByCriterion, getRunFileJson, getRunSummary, getScorePoints, getSkippedSurfaces, getSkyPatches, getViewSquares, getViewTargets, reportServiceProblem, runFileUrl,
  type RunSummary, type SkippedSurfaces, type SkyDome, type ViewSquaresResult, type ViewTargetsResult,
} from "../api_client/client";
import { useProjectSession } from "../api_client/project_session";
import { useLatest } from "../hooks/use_latest";
import { loadMesh, MeshNotReadableError } from "../viewer/loaders";
import type { Point3 } from "../viewer/local_origin";
import { decodeCarvedByCriterion, type CarvedByCriterion } from "../viewer/carved_by_criterion_decoder";
import { decodeScorePoints, type ScorePoints } from "../viewer/score_points_decoder";
import type { PlatesFile } from "./EnvelopeAndMassingStep";
import { exportedMeshPath, MASSING_JSON_PATH, MASSING_OBJ_PATH, meshFormatOf } from "./ExportStep";
import { criterionOfKey, runStages, stageOfKey, stagesDone, type RunRecord } from "../common/run_state";
import type { PipelineStage } from "../stages";

export interface RunResults {
  summary: RunSummary | null;
  scorePoints: ScorePoints | null;
  skyDome: SkyDome | null;
  /** The test surfaces of the selected criterion the run left out; null when it left none out. */
  skippedSurfaces: SkippedSurfaces | null;
  /** Per feature of the selected Views criterion's carving, its squares and the share of each still seen; null for another mode. */
  viewSquares: ViewSquaresResult | null;
  /** Per target of the selected Views criterion's carving, its patches and the share of each still seen; null for a criterion that looks at features, or another mode. */
  viewTargets: ViewTargetsResult | null;
  /** The results asked for that could not be read; not so for one the stage has not written (a 404), or a run with no sky dome (null). */
  unreadable: readonly ResultName[];
  envelope: THREE.BufferGeometry | null;
  massing: THREE.BufferGeometry | null;
  /** The part of the form FAR asks outside the envelope (massing/outside.obj); null when the massing wrote none. */
  massingOutside: THREE.BufferGeometry | null;
  /** The envelope's modules the form leaves unused (massing/room.obj); null when the massing wrote none. */
  massingRoom: THREE.BufferGeometry | null;
  /** The floors sites with extra receive from sites short of FAR (massing/received.obj); null when the massing wrote none. */
  massingReceived: THREE.BufferGeometry | null;
  platesFile: PlatesFile | null;
  /** Which criterion removed each voxel: only with two or more criteria on, once every one has run. */
  carvedByCriterion: CarvedByCriterion | null;
}

export type ResultName = Exclude<keyof RunResults, "unreadable">;

const NO_RESULTS: RunResults = { summary: null, scorePoints: null, skyDome: null, skippedSurfaces: null, viewSquares: null, viewTargets: null, unreadable: [], envelope: null, massing: null, massingOutside: null, massingRoom: null, massingReceived: null, platesFile: null, carvedByCriterion: null };

/**
 * What each stage writes. The score points need the carving's mask, so they follow thresholding, not the analysis; the run
 * summary holds the numbers of the carving, the envelope and the massing.
 */
const RESULTS_OF_STAGE: Record<PipelineStage, ResultName[]> = {
  preprocessing: ["skyDome", "skippedSurfaces"],
  thresholding: ["summary", "scorePoints", "viewSquares", "viewTargets"],
  exporting: ["summary", "envelope"],
  massing: ["summary", "massing", "massingOutside", "massingRoom", "massingReceived", "platesFile"],
};
const MESH_RESULTS: ResultName[] = ["envelope", "massing", "massingOutside", "massingRoom", "massingReceived"];
/** The results of one criterion (the summary holds every criterion's numbers). */
const CRITERION_RESULTS: ResultName[] = ["scorePoints", "skyDome", "skippedSurfaces", "viewSquares", "viewTargets"];
const NOT_FOUND = 404;
/** The part of the form FAR asks that the envelope does not allow, written by the massing stage when there is one. */
const MASSING_OUTSIDE_PATH = "massing/outside.obj";
/** The envelope's modules the form leaves unused, written by the massing stage when there are any. */
const MASSING_ROOM_PATH = "massing/room.obj";
/** The floors received from sites short of FAR (a transfer between sites), written by the massing stage when there are any. */
const MASSING_RECEIVED_PATH = "massing/received.obj";

export function resultsOfStages(stages: readonly string[]): ResultName[] {
  return [...new Set(stages.flatMap((stage) => RESULTS_OF_STAGE[stage as PipelineStage] ?? []))];
}

/**
 * What to fetch when the project opens: the results of the project's stages, and the score points and sky dome only when the
 * selected criterion's own stages wrote them (given as *criterionStages*; absent: as the project's).
 */
export function resultsAtOpen(stages: readonly string[], criterionStages?: readonly string[]): ResultName[] {
  if (criterionStages === undefined) return resultsOfStages(stages);
  const ofCriterion = resultsOfStages(criterionStages).filter((name) => CRITERION_RESULTS.includes(name));
  return [...new Set([...resultsOfStages(stages).filter((name) => !CRITERION_RESULTS.includes(name)), ...ofCriterion])];
}

interface RunResultsSource {
  /** The local origin the meshes are drawn in; a new one reloads them. */
  origin: Point3;
  /** The stages with results when the project opens. */
  stagesWithResults: readonly string[];
  /** The criterion whose score points and sky dome are shown; absent: the service's default (the last criterion that is on). */
  criterionId?: string;
  /** That criterion's stages with output: its score points and sky dome are asked for only when they are there (no 404s). */
  criterionStagesWithResults?: readonly string[];
  /**
   * The criteria that are on, in chain order, when there are two or more and every one has thresholding output: the carved-by-criterion
   * layer is asked for only then (the service answers 404 otherwise). It is fetched again when this list changes (a reorder, bypass or
   * delete) and with each run's thresholding. Absent or null: the layer is not asked for.
   */
  carvedByCriterionIds?: readonly string[] | null;
  /**
   * The criteria that are on, in chain order. The run summary lists only those, so it is fetched again when this list changes (one
   * turned on or off, added, deleted or moved). Absent: the summary is fetched at open and after runs only.
   */
  activeCriterionIds?: readonly string[];
}

/**
 * The results, the function that fetches again what the given stages write (its promise resolves once every fetch has ended),
 * the one that fetches the run summary again, how many summary requests have been answered, and the one that fetches the named
 * results again; last, whether any result is being fetched now.
 */
export function useRunResults({ origin, stagesWithResults, criterionId, criterionStagesWithResults, carvedByCriterionIds = null,
                               activeCriterionIds }: RunResultsSource): [RunResults, (stages: readonly string[]) => Promise<void>, () => Promise<void>, number,
                               (names: readonly ResultName[]) => Promise<void>, boolean] {
  const { token, project, onServiceProblem } = useProjectSession();
  const [results, setResults] = useState<RunResults>(NO_RESULTS);
  // How many summary requests have been answered, kept or failed: a card waiting for numbers after a run waits for an answer, not
  // for a summary that differs (a failed one, or the first run's, may leave it null as before).
  const [summaryAnswers, setSummaryAnswers] = useState(0);
  const [fetchesOut, setFetchesOut] = useState(0);
  const latestRequest = useRef<Partial<Record<ResultName, number>>>({});
  const carvedByKey = carvedByCriterionIds === null ? null : carvedByCriterionIds.join(",");
  const source = useLatest({ token, origin, criterionId, carvedByKey, onServiceProblem });

  /** *summary*: the run summary of this round of fetches, asked for once however many results read it. */
  const fetchResult = useCallback((name: ResultName, summary: () => Promise<RunSummary>): Promise<RunResults[ResultName]> => {
    const { token: currentToken, origin: currentOrigin, criterionId: currentCriterion } = source.current;
    switch (name) {
      case "summary":
        return summary();
      case "scorePoints":
        return getScorePoints(currentToken, project, currentCriterion).then(decodeScorePoints);
      case "skyDome":
        return getSkyPatches(currentToken, project, currentCriterion);
      case "skippedSurfaces":
        return getSkippedSurfaces(currentToken, project, currentCriterion);
      case "viewSquares":
        return getViewSquares(currentToken, project, currentCriterion);
      case "viewTargets":
        return getViewTargets(currentToken, project, currentCriterion);
      case "envelope":
        // The file exporting wrote, which the run summary names: a format chosen since without a build has no file yet.
        return summary().then((reply) => {
          const meshFile = reply.envelope?.mesh_file;
          return meshFile === undefined ? null : loadMesh(runFileUrl(project, exportedMeshPath(meshFile)), currentToken, meshFormatOf(meshFile), currentOrigin);
        });
      case "massing":
        return loadMesh(runFileUrl(project, MASSING_OBJ_PATH), currentToken, "obj", currentOrigin);
      case "massingOutside":
        return loadMesh(runFileUrl(project, MASSING_OUTSIDE_PATH), currentToken, "obj", currentOrigin);
      case "massingRoom":
        return loadMesh(runFileUrl(project, MASSING_ROOM_PATH), currentToken, "obj", currentOrigin);
      case "massingReceived":
        return loadMesh(runFileUrl(project, MASSING_RECEIVED_PATH), currentToken, "obj", currentOrigin);
      case "platesFile":
        return getRunFileJson<PlatesFile>(currentToken, project, MASSING_JSON_PATH);
      case "carvedByCriterion":
        // Not asked for while the criteria that are on are fewer than two or one of them has not run: the service would answer 404.
        return source.current.carvedByKey === null ? Promise.resolve(null) : getCarvedByCriterion(currentToken, project).then(decodeCarvedByCriterion);
    }
  }, [project, source]);

  // The score points and sky dome asked for since the criterion shown was selected (or the project opened).
  const askedOfCriterion = useRef(new Set<ResultName>());

  const fetchResults = useCallback((names: readonly ResultName[]): Promise<void> => {
    names.filter((name) => CRITERION_RESULTS.includes(name)).forEach((name) => askedOfCriterion.current.add(name));
    let summaryRequest: Promise<RunSummary> | null = null;
    const summary = () => (summaryRequest ??= getRunSummary(source.current.token, project));
    const fetches = names.map((name) => {
      const request = (latestRequest.current[name] ?? 0) + 1;
      latestRequest.current[name] = request;
      const keep = (value: RunResults[ResultName], unreadable = false) => {
        if (latestRequest.current[name] !== request) return;
        if (name === "summary") setSummaryAnswers((answers) => answers + 1);
        setResults((current) => {
          const others = current.unreadable.filter((other) => other !== name);
          return { ...current, [name]: value, unreadable: unreadable ? [...others, name] : others };
        });
      };
      return fetchResult(name, summary).then((value) => keep(value)).catch((error) => {
        // A result the stage has not written is a 404 and stays null. Any other failure that is not a refusal may be a lost
        // engine: the app asks GET health before it says so, so a mesh the view cannot read only costs that check. Such a mesh is
        // unreadable as well, since that check finds the engine there and says nothing.
        const isMissingResult = error instanceof ApiError && error.status === NOT_FOUND;
        const reported = !isMissingResult && reportServiceProblem(error, source.current.onServiceProblem);
        keep(null, !isMissingResult && (!reported || error instanceof MeshNotReadableError));
      });
    });
    setFetchesOut((out) => out + 1);
    return Promise.all(fetches).then(() => setFetchesOut((out) => out - 1));     // each fetch handles its own failure, so none rejects
  }, [project, fetchResult, source]);

  // The thresholding of the criteria also writes what the by-criterion layer shows.
  const reload = useCallback((stages: readonly string[]) => fetchResults([...resultsOfStages(stages), ...(stages.includes("thresholding") ? ["carvedByCriterion" as const] : [])]),
                             [fetchResults]);

  const fetchAtOpen = useEffectEvent(() => {
    fetchResults(resultsAtOpen(stagesWithResults, criterionStagesWithResults));
  });
  // eslint-disable-next-line react-hooks/set-state-in-effect -- counts the requests it sends, so the first render already waits for them
  useEffect(() => fetchAtOpen(), []);

  // The criteria that are on changed (or, at open, are there): the new layer is asked for when every criterion has run, and replaces the
  // one shown when it arrives (the old one stays meanwhile, so the layer does not flash to missing after a reorder). When the layer
  // is no longer asked for (fewer than two criteria on, or one has not run) it is dropped, and a reply still out is not kept.
  useEffect(() => {
    if (carvedByKey === null) {
      latestRequest.current.carvedByCriterion = (latestRequest.current.carvedByCriterion ?? 0) + 1;
      // eslint-disable-next-line react-hooks/set-state-in-effect -- with the count above in one step: no reply lands between
      setResults((current) => (current.carvedByCriterion === null ? current : { ...current, carvedByCriterion: null }));
    } else {
      fetchResults(["carvedByCriterion"]);
    }
  }, [carvedByKey, fetchResults]);

  // The criteria that are on changed: the summary, which lists only those, is fetched again (at open it comes with the other results).
  const activeKey = activeCriterionIds?.join(",");
  const lastActiveKey = useRef(activeKey);
  const fetchSummary = useEffectEvent(() => {
    fetchResults(["summary"]);
  });
  useEffect(() => {
    if (activeKey === lastActiveKey.current) return;
    lastActiveKey.current = activeKey;
    fetchSummary();
  }, [activeKey]);

  // Another criterion selected: its score points and sky dome replace the last one's, which are not shown meanwhile.
  const writtenOfCriterion = criterionStagesWithResults === undefined ? CRITERION_RESULTS
    : resultsOfStages(criterionStagesWithResults).filter((name) => CRITERION_RESULTS.includes(name));
  const firstCriterion = useRef(criterionId);
  const fetchWrittenOfCriterion = useEffectEvent(() => {
    fetchResults(writtenOfCriterion);
  });
  useEffect(() => {
    if (criterionId === firstCriterion.current) return;
    firstCriterion.current = criterionId;
    setResults((current) => ({ ...current, scorePoints: null, skyDome: null, skippedSurfaces: null, viewSquares: null, viewTargets: null, unreadable: current.unreadable.filter((name) => !CRITERION_RESULTS.includes(name)) }));
    // A request still out for the criterion before is not kept.
    for (const name of CRITERION_RESULTS) latestRequest.current[name] = (latestRequest.current[name] ?? 0) + 1;
    askedOfCriterion.current = new Set();
    fetchWrittenOfCriterion();
  }, [criterionId]);

  // The criterion shown gains results it had not (it is turned back on after a bypass, and its stage status lists its stages
  // again): they are fetched, unless already asked for (a run that wrote them fetched them as it ended).
  const writtenKey = writtenOfCriterion.join(",");
  const lastWrittenKey = useRef(writtenKey);
  const fetchWrittenNotAskedFor = useEffectEvent(() => {
    const notAskedFor = writtenOfCriterion.filter((name) => !askedOfCriterion.current.has(name));
    if (criterionId === firstCriterion.current && notAskedFor.length > 0) fetchResults(notAskedFor);
  });
  useEffect(() => {
    if (writtenKey === lastWrittenKey.current) return;          // unchanged, or at open, where resultsAtOpen decides
    lastWrittenKey.current = writtenKey;
    fetchWrittenNotAskedFor();
  }, [writtenKey]);

  // The meshes are drawn in the local origin of the inputs; new inputs can move it.
  const originKey = origin.join(",");
  const firstOrigin = useRef(originKey);
  const reloadMeshesShown = useEffectEvent(() => {
    fetchResults(MESH_RESULTS.filter((name) => results[name] !== null));
  });
  useEffect(() => {
    if (originKey === firstOrigin.current) return;
    firstOrigin.current = originKey;
    reloadMeshesShown();
  }, [originKey]);

  const reloadSummary = useCallback(() => fetchResults(["summary"]), [fetchResults]);
  return [results, reload, reloadSummary, summaryAnswers, fetchResults, fetchesOut > 0];
}

interface FollowedRun {
  serial: number | null;
  reloadedStages: Set<string>;
  /** The criteria whose thresholding the run has done (onCriterionCarved). */
  carvedCriteria: Set<string>;
  ended: boolean;
}

/**
 * Fetches again what a run's stages wrote as each one is done, and at the run's end what its unfinished stages left (a
 * cancelled or failed stage removed its old results when it began); calls *onRunEnded* once per run. A run that had ended
 * before the project was opened is not followed again: the project opened with its results. Nothing is fetched for a run whose
 * value the user has left (RunRecord.isSuperseded): its results would show that value until the next run's arrive. With
 * several criteria, *onCriterionCarved* is called once for each criterion whose thresholding is done while the run still has the
 * thresholding of others to do (the stage's results are fetched again once it is done for every criterion).
 */
export function useResultsFollowingRun(record: RunRecord | null, reload: (stages: readonly string[]) => void, onRunEnded: (record: RunRecord) => void,
                                       onCriterionCarved?: (criterionId: string) => void): void {
  const followed = useRef<FollowedRun>({ serial: record?.serial ?? null, reloadedStages: new Set(), carvedCriteria: new Set(), ended: record?.state.final != null });
  const doneStages = record === null ? [] : stagesDone(record.state);
  const doneKeys = record === null ? [] : record.state.order.filter((key) => record.state.stages[key].state === "done");
  const progressKey = record === null ? "" : `${record.serial}:${doneKeys.join(",")}:${record.state.final}`;
  // Runs once for each progress the key tells apart, with the record and callbacks as they are then.
  const followProgress = useEffectEvent(() => {
    if (record === null || record.refusal !== null) return;
    if (followed.current.serial !== record.serial) followed.current = { serial: record.serial, reloadedStages: new Set(), carvedCriteria: new Set(), ended: false };
    const run = followed.current;
    if (run.ended) return;
    const superseded = record.isSuperseded?.() ?? false;
    const stagesToReload = (record.state.final === null ? doneStages : runStages(record.state)).filter((stage) => !run.reloadedStages.has(stage));
    stagesToReload.forEach((stage) => run.reloadedStages.add(stage));
    if (stagesToReload.length > 0 && !superseded) reload(stagesToReload);
    if (record.state.final === null && !run.reloadedStages.has("thresholding")) {
      for (const key of doneKeys) {
        const criterion = criterionOfKey(key);
        if (criterion === null || stageOfKey(key) !== "thresholding" || run.carvedCriteria.has(criterion)) continue;
        run.carvedCriteria.add(criterion);
        if (!superseded) onCriterionCarved?.(criterion);
      }
    }
    if (record.state.final !== null) {
      run.ended = true;
      onRunEnded(record);
    }
  });
  useEffect(() => followProgress(), [progressKey]);
}
