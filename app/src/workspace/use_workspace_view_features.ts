// The project's view features as the open project holds them (design: view protection): read once here, as the Distant features section
// shows them and the criteria's panels tick them; which feature is active in Inputs' Distant features section; and the band the main
// view draws them on (useViewBand). After each save the criteria are read again (a deleted feature has left their picks) and so is
// the stage status (a criterion whose picked feature changed is out of date), and so are the studies (a tick of "Blocks sun and sky"
// changes their settings); the studies are read again after every save, whatever it changed. A save that renamed, recoloured or deleted a feature
// also fetches again the shown run summary and view squares, which name a run's regions by the features' current names
// (reloadFeatureNamesRef, set by the workspace once the result steps are made); one that changed only squares, ground or the eye height
// fetches nothing more.
import { useMemo, useRef, useState, type RefObject } from "react";
import type { BufferGeometry } from "three";
import type { ViewSquaresResult } from "../api_client/client";
import { useProjectSession } from "../api_client/project_session";
import type { CriteriaHook } from "../criteria/use_criteria";
import { useViewFeaturePicks, type ViewFeaturePicksHook } from "../criteria/use_view_feature_picks";
import { useKeyedValue } from "../hooks/use_keyed_value";
import type { WorkspaceMode } from "../common/WorkspaceModeSwitch";
import { boundsOf } from "../steps/input_meshes";
import { namesOrColoursChanged, useViewFeatures, type ViewFeaturesHook } from "../view_features/use_view_features";
import type { Hemisphere } from "../viewer/sky_dome";
import { defaultEyeHeightM, eyeIsEnclosed, eyeOf } from "../viewer/skyline";
import { viewBandOf } from "../viewer/view_band";
import { stillSeenBandOf } from "../viewer/view_squares";

interface WorkspaceViewFeaturesOptions {
  criteria: CriteriaHook;
  followed: <Reply>(request: Promise<Reply>) => Promise<Reply>;
  refreshStageStatus: () => void;
  /** Called after every save of the features: the studies read their state again (a tick changes their settings). */
  onFeaturesSaved: () => void;
  /** The shown criterion and the features it has stored as picked: the band draws its picks. */
  criterionId: string;
  storedPicks: readonly number[];
  /** Inputs shows the Distant features section, where the features are painted. */
  open: boolean;
  /** Opens Inputs at the Distant features section. */
  onOpen: () => void;
}

export interface WorkspaceViewFeatures {
  viewFeaturePicks: ViewFeaturePicksHook;
  viewFeatures: ViewFeaturesHook;
  /** Inputs shows the Distant features section (the *open* given). */
  viewFeaturesOpen: boolean;
  activeViewFeatureId: number | null;
  setActiveViewFeatureId: (id: number | null) => void;
  /** Opens the section, on the feature called *featureName* when the project has one (a link from a run's warning names it). */
  openViewFeatures: (featureName?: string) => void;
  /** The features the shown criterion picks, the same array while the ids are the same. */
  pickedFeatures: readonly number[];
  /** The feature drawn stronger on the band: the one active in the open section; absent while it is closed. */
  bandActiveId: number | undefined;
  /** The result steps' fetch of the names of a run's regions, called after a save that renamed, recoloured or deleted a feature. */
  reloadFeatureNamesRef: RefObject<() => void>;
}

export function useWorkspaceViewFeatures({ criteria, followed, refreshStageStatus, onFeaturesSaved, criterionId, storedPicks, open, onOpen }: WorkspaceViewFeaturesOptions): WorkspaceViewFeatures {
  const { token, project } = useProjectSession();
  const viewFeaturePicks = useViewFeaturePicks({ criteria, followed, refreshStageStatus });
  const reloadFeatureNamesRef = useRef<() => void>(() => {});
  const viewFeatures = useViewFeatures(token, project, (before, after) => {
    viewFeaturePicks.refresh();
    onFeaturesSaved();
    if (namesOrColoursChanged(before, after)) reloadFeatureNamesRef.current();
  });
  const viewFeaturesOpen = open;
  const [activeViewFeatureId, setActiveViewFeatureId] = useState<number | null>(null);
  const openViewFeatures = (featureName?: string) => {
    const named = featureName === undefined ? undefined : viewFeatures.features.find((feature) => feature.name === featureName);
    if (named !== undefined) setActiveViewFeatureId(named.id);
    onOpen();
  };
  // The main view draws the features of the project on a band standing on the compass ring (the eye above its centre): those the shown
  // Views criterion picks, the one active in the open section stronger, and the others fainter.
  const pickedFeatureIds = viewFeaturePicks.picksOf(criterionId, storedPicks);
  const pickedFeatures = useKeyedValue(pickedFeatureIds, pickedFeatureIds.join(","));
  const bandActiveId = viewFeaturesOpen ? (activeViewFeatureId ?? viewFeatures.features[0]?.id) : undefined;
  return {
    viewFeaturePicks, viewFeatures, viewFeaturesOpen, activeViewFeatureId, setActiveViewFeatureId, openViewFeatures,
    pickedFeatures, bandActiveId, reloadFeatureNamesRef,
  };
}

interface ViewBandOptions {
  /** The shown criterion's mode. */
  mode: string;
  /** The workspace the main view is in. */
  workspaceMode: WorkspaceMode;
  /** The shown Views criterion looks at targets, which the view draws (use_view_targets.ts) in place of the band. */
  looksAtTargets: boolean;
  viewFeaturesOpen: boolean;
  maxVolume: BufferGeometry | null;
  testSurfaces: BufferGeometry | null;
  /** The context files and the drawn blocks together: an eye inside them is moved up (defaultEyeHeightM). */
  contextGeometry: BufferGeometry | null;
  sceneSphere: Hemisphere | null;
  viewFeatures: ViewFeaturesHook;
  pickedFeatures: readonly number[];
  bandActiveId: number | undefined;
  /** The squares of the shown criterion's run with the share of each still seen; null before it is carved. */
  viewSquares: ViewSquaresResult | null;
  /** The user has asked for the band on request (ticked Distant features in Backdrop) since the project opened. */
  bandRequested: boolean;
  criterionId: string;
  /** The features the selected study looks for (Distant features in view), while Simulate is open; null for any other study. */
  studyFeatures?: readonly number[] | null;
  /** Whether the features ticked "Blocks sun and sky" block the selected study (obstaclesBlockStudy). */
  obstaclesBlock?: boolean;
}

/**
 * The band of the main view. A Views criterion's band, in Envelope, Develop and Inspect, has its picked features as they are now and, once
 * it is carved, the squares of its run with the share of each still seen (stillSeenBandOf), which the layers menu offers to show in
 * their place. Besides that:
 * - in Envelope and in Inputs (as in the Site step before Inputs was a workspace), a criterion of any other mode but the angle rule
 *   (tilted_plane) has the features ticked "Blocks sun and sky", which block
 *   sun and sky in its run, and the project's other features with squares, fainter (*ofObstacles*: the pointer says they do not
 *   block); the angle rule has no band;
 * - in Simulate the band holds those ticked features and, fainter, the others, whatever the shown criterion's mode (a Views one too),
 *   since the Simulate studies of sun and sky, and Sky exposure, use them; a study of Distant features in view has the features it picks instead and,
 *   fainter, the others, and any other view study has no band of its own;
 * - in Develop and Inspect a criterion of any mode but Views has the same band as in Simulate, with the layer switched off
 *   until the user switches it on (*startsHidden*): the band is there on request, not in the way of the massing or the surfaces.
 * A Views criterion that looks at targets picks no feature: its band holds the project's painted features, all at full strength, shown
 * from the start (*showsAllFeatures*), as a Views criterion's features show by themselves.
 * Anywhere else (a criterion of another mode with no ticked feature, the angle rule) the band holds the project's painted features, all at
 * full strength (*onRequest*, design/backdrop-menu.md). That band, and the search for its default
 * eye height, wait until the user first ticks Distant features in the toolbar's Backdrop (*bandRequested*); until then *bandOffered* says
 * there is one to ask for. Without a maximum volume, or without painted squares, there is no band. The eye of the band, the same in the band of results and in the painting: the stored height, else the
 * default (skyline.ts), found once per geometry and only while a band is drawn; 0 without a maximum volume, when no band is drawn.
 */
export function useViewBand({ mode, workspaceMode, looksAtTargets, viewFeaturesOpen, maxVolume, testSurfaces, contextGeometry, sceneSphere, viewFeatures, pickedFeatures,
                              bandActiveId, viewSquares, criterionId, bandRequested, studyFeatures = null, obstaclesBlock = true }: ViewBandOptions) {
  const viewsCriterion = mode === "view" && workspaceMode !== "simulate";
  const ofStudy = studyFeatures !== null;
  const showsViews = ofStudy || (viewsCriterion && !looksAtTargets);
  const picks = useKeyedValue(ofStudy ? studyFeatures : pickedFeatures, (ofStudy ? studyFeatures : pickedFeatures).join(","));
  const hasObstacles = viewFeatures.features.some(({ blocks_sun_and_sky, squares = [] }) => blocks_sun_and_sky && squares.length > 0);
  // Obstacles count only when a feature is ticked and has squares, so the eye height is not searched for when no band results.
  const carveRule = workspaceMode === "design" || workspaceMode === "inputs";
  const obstaclesApply = carveRule ? mode !== "view" && mode !== "tilted_plane" : workspaceMode === "simulate" ? obstaclesBlock : mode !== "view";
  const showsObstacles = hasObstacles && obstaclesApply && !ofStudy;
  const hasPaintedFeatures = viewFeatures.features.some(({ squares = [] }) => squares.length > 0);
  const showsAllFeatures = viewsCriterion && looksAtTargets && hasPaintedFeatures;
  const onRequest = !showsViews && !showsObstacles && !showsAllFeatures && hasPaintedFeatures;
  // The band stands around the maximum volume: without one there is none to draw or to ask for
  const bandNeedsVolume = hasPaintedFeatures && maxVolume === null;
  const bandOffered = onRequest && !bandRequested && !bandNeedsVolume;
  const startsHidden = onRequest || (showsObstacles && (workspaceMode === "develop" || workspaceMode === "inspect"));
  const bandWanted = showsViews || showsObstacles || showsAllFeatures || (onRequest && bandRequested) || viewFeaturesOpen;
  const defaultEyeHeight = useMemo(() => {
    const volume = bandWanted ? boundsOf([maxVolume]) : null;
    if (volume === null || sceneSphere === null) return 0;
    return defaultEyeHeightM(volume, boundsOf([testSurfaces]), (heightM) => eyeIsEnclosed(contextGeometry, eyeOf(sceneSphere, volume, heightM)));
  }, [bandWanted, maxVolume, testSurfaces, contextGeometry, sceneSphere]);
  const viewBand = useMemo(() => {
    const bounds = showsViews || showsObstacles || showsAllFeatures || (onRequest && bandRequested) ? boundsOf([maxVolume]) : null;
    const bandFeatureOf = ({ id, name, colour, squares = [] }: { id: number; name: string; colour: string; squares?: [number, number][] }) => ({ id, name, colour, squares });
    const drawnFull = ({ id, blocks_sun_and_sky }: { id: number; blocks_sun_and_sky?: boolean }) =>
      (showsViews ? picks.includes(id) : showsObstacles ? blocks_sun_and_sky === true : true);
    const features = viewFeatures.features.filter(drawnFull).map(bandFeatureOf);
    const fainter = ({ id, blocks_sun_and_sky }: { id: number; blocks_sun_and_sky?: boolean }) => (showsViews ? !picks.includes(id) : !blocks_sun_and_sky);
    const unpicked = showsViews || showsObstacles
      ? viewFeatures.features.filter((feature) => fainter(feature) && (feature.squares ?? []).length > 0).map(bandFeatureOf) : [];
    const run = !showsViews || ofStudy || viewSquares === null ? null : stillSeenBandOf(viewSquares);
    const hasSquares = (list: { squares: unknown[] }[]) => list.some(({ squares }) => squares.length > 0);
    if (bounds === null || sceneSphere === null || !(hasSquares(features) || unpicked.length > 0 || (run !== null && hasSquares(run.features)))) return null;
    return { features, unpicked, band: viewBandOf(sceneSphere, eyeOf(sceneSphere, bounds, viewFeatures.eyeHeightM ?? defaultEyeHeight)[2]), activeId: bandActiveId, criterionId,
             ...(run === null ? {} : { runFeatures: run.features, shades: run.shades }), ...(startsHidden ? { startsHidden } : {}), ...(showsObstacles ? { ofObstacles: true } : {}) };
  }, [showsViews, showsObstacles, showsAllFeatures, onRequest, bandRequested, startsHidden, maxVolume, sceneSphere, viewFeatures.features, viewFeatures.eyeHeightM, defaultEyeHeight, picks, ofStudy, bandActiveId, viewSquares, criterionId]);
  return { defaultEyeHeight, viewBand, bandOffered, bandNeedsVolume };
}
