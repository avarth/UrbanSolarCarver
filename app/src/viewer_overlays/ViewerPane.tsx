// The 3D view beside the step panel: the scene and its overlays, the layers built from what the project has so far.
// Each step shows its own layers by default; the layers menu turns them on and off until another step opens.
// The sky dome is the exception: once hidden in the menu it stays hidden on this computer until shown again.
// The maximum volume is a light solid in Inputs, Mode and Settings and a ghost, off by default, in the later steps. Result
// layers that are out of date, or being replaced by a run, are dimmed, and while one of them is shown a stamp at the top
// of the view says so ("Out of date", or "Updating" during a run); a thin bar along the top shows a run's progress. In Simulate
// the selected study's values are one more layer, dimmed when the study is out of date, and the stamp shows while it is.
// In Inspect the orientation of the test surfaces is one more layer, which replaces the test surfaces in the view; a click on a surface
// is reported, and a request to frame a box moves the camera. Simulate's sun tool draws the year's sun path with the chosen day and
// the sun (the sun_study layer) and the shadows at that time (the scene's setSunStudy). The sun tool's button is in the toolbar, its
// panel (given by the workspace) under it, in every workspace.
// Without WebGL (a remote desktop, a blocked graphics card) the scene cannot start: the view says so, and the steps go on working.
// Framing leaves out the part of the view a panel lies over (leftInsetOf), so the model is never hidden behind it; the picture shifts and the camera still orbits about the centre of the compass ring.
// The shift follows the panels as they open, close or resize, and the window as it resizes (watchPanelsCoveringView), so that point stays in the middle of the free part of the view.
import { useEffect, useEffectEvent, useImperativeHandle, useMemo, useRef, useState } from "react";
import type * as THREE from "three";
import type { SkippedSurfaces } from "../api_client/client";
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import { messages } from "../messages";
import { carvedVoxelsByCriterion } from "../viewer/carved_by_criterion_decoder";
import { colourToken } from "../viewer/colour_scales";
import { patchCorners } from "../viewer/study_values_decoder";
import { buildingMassingLayer, massingOutsideLayer, massingReceivedLayer, massingRoomLayer, carvedByCriterionLayer, carvedVoxelsLayer, contextLayer, envelopeLayer, inspectSurfacesLayer, keptColumnTops, keptVoxelColouring, keptVoxelsLayer, maxVolumeLayer, skippedSurfacesLayer, skyDomeLayer, baseVolumeLayer, splitScorePoints, studyValuesLayer, sunPathLayer, sunStudyLayer, nearestMeshDistance, setHighlightLayer, terrainLayer, testSurfacesLayer, viewBandLayer, viewTargetsLayer, volumeOutline, type BandFeature, type SetLabel, type TestSurfacesPart, type VolumeOutline } from "../viewer/layers";
import { layerHooks } from "../viewer/layer_hooks";
import type { Point3 } from "../viewer/local_origin";
import { DEFAULT_SKY_DOME_OPACITY, ViewerScene, type CameraState, type GroundAid, type LayerName, type PointerRay, type ViewportTheme } from "../viewer/scene";
import { voxelCentres } from "../viewer/score_points_decoder";
import { sunPathLegend, sunPathObjects } from "../viewer/sun_path";
import { sunStudyObjects } from "../viewer/sun_study";
import { squareUnderRay } from "../viewer/view_band";
import { squareRanges } from "../viewer/view_squares";
import { useAppTheme } from "../theme/app_theme";
import { AxisGizmo } from "./AxisGizmo";
import { Compass } from "./Compass";
import { BackdropMenu, type BackdropName, type BackdropRow } from "./BackdropMenu";
import { LayersMenu, type LayersMenuEntry, type LayersMenuPart } from "./LayersMenu";
import { Legend, type LegendContent } from "./Legend";
import { ScaleBar } from "./ScaleBar";
import { useKeyedValue } from "../hooks/use_keyed_value";
import { COVERED_LEFT_VARIABLE, leftInsetOf, overlayInsetOf, watchPanelsCoveringView } from "./panels_over_view";
import { useSceneLayers } from "./use_scene_layers";
import { rememberedGroundAid, ViewToolbar } from "./ViewToolbar";
import { NO_VIEWER_RESULTS, type CriterionSwatch, type JoinedFile, type SetUse, type ViewerPaneProps } from "./viewer_pane_types";
import "./overlays.css";

const SKY_DOME_HIDDEN_KEY = "usc.skyDomeHidden";

/** Whether the user hid the sky dome on this computer (it then starts hidden until shown again); false when storage is blocked. */
function rememberedSkyDomeHidden(): boolean {
  try {
    return window.localStorage.getItem(SKY_DOME_HIDDEN_KEY) === "true";
  } catch {
    return false;
  }
}

function rememberSkyDomeHidden(hidden: boolean): void {
  try {
    if (hidden) window.localStorage.setItem(SKY_DOME_HIDDEN_KEY, "true");
    else window.localStorage.removeItem(SKY_DOME_HIDDEN_KEY);
  } catch {
    // storage is blocked: the choice lasts for this view only
  }
}

/** The line under the skipped surfaces in the layers menu: how many, counted by reason. */
export function skippedSurfacesLine({ surface_count, surfaces }: SkippedSurfaces): string {
  const counts = new Map<string, number>();
  for (const { reason } of surfaces) counts.set(reason, (counts.get(reason) ?? 0) + 1);
  const why = [...counts].map(([reason, count]) => `${count} ${messages.skippedSurfaceReasons[reason] ?? reason}`).join(", ");
  return messages.skippedSurfacesLine(surfaces.length, surface_count, why);
}

const NO_CAMERA: CameraState = { yawDegrees: 0, elevationDegrees: 90, metresPerPixel: 0 };
const NO_SHIFT: Point3 = [0, 0, 0];
const NO_LAYERS: readonly LayerName[] = [];
const EMPTY_OUTLINE: VolumeOutline = { segments: new Float32Array(0), outwardNormals: new Float32Array(0) };
const NO_CRITERIA: readonly CriterionSwatch[] = [];
const NO_BAND_FEATURES: BandFeature[] = [];
const NO_OPACITY_CHANGE = (): void => {};
/** How far behind the nearest face of the context or terrain a set may lie and still be named at the pointer: test surfaces lie on context faces. */
const SURROUNDINGS_TOLERANCE_METRES = 0.05;
/** The layers of the toolbar's Backdrop, in its order. */
const BACKDROP_LAYERS: readonly BackdropName[] = ["base_image", "sky_dome", "view_features"];
const RESULT_LAYERS: readonly LayerName[] = ["skipped_surfaces", "kept_voxels", "carved_voxels", "carved_by_criterion", "sky_dome", "envelope", "building_massing",
  "massing_room", "massing_received", "massing_outside"];
const WEBGL_CONTEXT = "webgl2";
// What painting the view features shows, whatever the Layers menu chose: the band, and not the sky dome and the sun path on its circle
const PAINTING_SHOWS: Partial<Record<LayerName, boolean>> = { view_features: true, sky_dome: false, sun_path: false };     // what three.js's WebGLRenderer asks the canvas for

/**
 * The mode the sky dome on screen was analysed in, for its legend: the one its score points name; without them, the form's mode
 * while the analysis is current; else null (no mode named), since the form's mode may not be the one the dome on screen was made in.
 */
export function analysedSkyDomeMode(scorePointsMode: string | null, formMode: string | null, analysisCurrent: boolean): string | null {
  return scorePointsMode ?? (analysisCurrent ? formMode : null);
}

/** Whether the browser gives a canvas a WebGL context; the test context is freed again at once. */
export function browserHasWebGl(): boolean {
  const context = document.createElement("canvas").getContext(WEBGL_CONTEXT) as WebGL2RenderingContext | null;
  context?.getExtension?.("WEBGL_lose_context")?.loseContext();
  return context !== null;
}

export function ViewerPane({ maxVolume, baseVolume = null, surfaceSets, onSurfaceSetsShownChange, pointedSet = null, pointedShape = null, onSurfaceSetPointed, criteria = NO_CRITERIA, context = null, terrain = null, sunPath, hemisphere,
                             maxVolumeAppearance, shownByDefault,
                             northDegrees, framingRequest, centreContent, results = NO_VIEWER_RESULTS, localOrigin = NO_SHIFT, dimmedLayers = NO_LAYERS,
                             missingLayers = NO_LAYERS, missingLayerNotes, runProgress = null, overlayContent, mode = null,
                             analysisCurrent = false, skyDomeTitle, skyDomeChoiceRemembered = true, study = null, studyOutOfDate = false, envelopeSeeThrough = false, inspect = null, sunStudy = null, sunTool = null,
                             viewBand = null, requestViewBand = null, viewBandNote = null, viewTargets = null, sceneTool = null, stampAction = null, outOfDateNote = messages.viewerStampOutOfDateNotes.design, massingLegend = false, testSurfacesCut = null,
                             baseImage = null, baseImageAlignment = null, baseImageOpacity = 1, onBaseImageOpacityChange = NO_OPACITY_CHANGE,
                             painting = null, pictureViewRef }: ViewerPaneProps) {
  const container = useRef<HTMLDivElement>(null);
  const [scene, setScene] = useState<ViewerScene | null>(null);
  const [sceneUnavailable] = useState(() => !browserHasWebGl());
  const [camera, setCamera] = useState<CameraState>(NO_CAMERA);
  const theme: ViewportTheme = useAppTheme();
  const [groundAid, setGroundAid] = useState<GroundAid>(rememberedGroundAid);
  const [visibleByChoice, setVisibleByChoice] = useState<Partial<Record<LayerName, boolean>>>({});
  // The sky dome shows where the step shows it, so a first sky-based run shows what it weighed; hidden by the user, it stays hidden
  // (across steps, projects and launches on this computer) until shown again.
  const [skyDomeHidden, setSkyDomeHidden] = useState(rememberedSkyDomeHidden);
  const [skyDomeOpacity, setSkyDomeOpacity] = useState(DEFAULT_SKY_DOME_OPACITY);
  // Per criterion (viewBand.criterionId), whether the band shows what is still seen in place of the features: kept across steps while
  // the project is open; a criterion not chosen for starts on the features.
  const [stillSeenOfCriterion, setStillSeenOfCriterion] = useState<Readonly<Record<string, boolean>>>({});
  // A change of step brings back its layers: the choices made in the menu are dropped.
  useChangedDuringRender(shownByDefault.join(","), () => setVisibleByChoice({}));
  const { scorePoints, carving, skyDome, skippedSurfaces, envelope, massing, carvedByCriterion } = results;
  const massingOutside = results.massingOutside ?? null;
  const massingRoom = results.massingRoom ?? null;
  const massingReceived = results.massingReceived ?? null;
  const origin = useKeyedValue(localOrigin, localOrigin.join(","));

  useEffect(() => {
    if (sceneUnavailable) return;
    let viewer: ViewerScene;
    try {
      viewer = new ViewerScene(container.current!);
    } catch (error) {
      // A fault of the scene, not a missing WebGL: said in the console; the view stays empty and the steps go on working
      console.error(error);
      return;
    }
    const stopListening = viewer.onCameraChange(setCamera);
    // The width the panels and a study's popover cover, for the legend to keep clear of (the camera's framing is apart)
    const pane = container.current!.parentElement!;
    const coverOverlays = () => pane.style.setProperty(COVERED_LEFT_VARIABLE, `${Math.round(overlayInsetOf(container.current!))}px`);
    coverOverlays();
    const stopWatchingOverlays = watchPanelsCoveringView(container.current!, coverOverlays);
    viewer.setLeftInsetSource(() => leftInsetOf(container.current!));
    const stopWatchingPanels = watchPanelsCoveringView(container.current!, () => viewer.fitPictureToPanels());
    setScene(viewer);
    return () => {
      stopWatchingPanels();
      stopWatchingOverlays();
      stopListening();
      viewer.dispose();
      setScene(null);
    };
  }, [sceneUnavailable]);

  useImperativeHandle(scene === null ? undefined : pictureViewRef, () => (aspect: number) => scene!.pictureView(aspect), [scene]);
  useEffect(() => scene?.setViewportTheme(theme), [scene, theme]);
  useEffect(() => scene?.setGroundAid(groundAid), [scene, groundAid]);
  useEffect(() => scene?.setNorth(northDegrees), [scene, northDegrees]);
  useEffect(() => scene?.setSceneHemisphere(hemisphere), [scene, hemisphere]);
  useEffect(() => scene?.setSkyDomeOpacity(skyDomeOpacity), [scene, skyDomeOpacity]);

  // The objects of the layers, each made again when what it is drawn from changes (and for a new scene), and only once there is a
  // scene. Every layer gets its own copy of the geometry: the scene disposes a layer's objects when the layer is replaced.
  const maxVolumeObject = useMemo(() => scene && maxVolume && maxVolumeLayer(maxVolume.clone(), maxVolumeAppearance), [scene, maxVolume, maxVolumeAppearance]);
  const baseVolumeObject = useMemo(() => scene && baseVolume && baseVolumeLayer(baseVolume.clone(), maxVolumeAppearance), [scene, baseVolume, maxVolumeAppearance]);
  // The ticked sets in one layer: the test surfaces of the criterion in question
  // filled in its colour ("used"), the sets it does not use faint ("unused"), and with no criterion in question every set in the accent
  // colour ("plain"). Its view targets are the view targets' layer. Each part names its sets at the pointer, with their use. The layer is
  // made again only for a new drawing, which the workspace keeps until a set, a tick or the criterion in question changes.
  const usedSets = surfaceSets.used;
  const criterionInQuestion = surfaceSets.criterion;
  const testSurfacesObject = useMemo(() => {
    if (scene === null) return null;
    const { used, unused, plain, joinedFiles, rows, criterion } = surfaceSets;
    const labelsOf = (files: readonly JoinedFile[]): SetLabel[] => files.map(({ file, triangles }) => {
      const row = rows.find((candidate) => candidate.file === file)!;
      return { label: messages.surfaceSetUse(row.name, row.use, criterion?.name ?? null), triangles };
    });
    const parts: TestSurfacesPart[] = [];
    if (used !== null) parts.push({ name: "used", colour: criterion?.colour ?? null, geometry: used.clone(), labels: labelsOf(joinedFiles.used) });
    if (unused !== null) parts.push({ name: "unused", colour: null, geometry: unused.clone(), faint: true, labels: labelsOf(joinedFiles.unused) });
    if (plain !== null) parts.push({ name: "plain", colour: null, geometry: plain.clone(), labels: labelsOf(joinedFiles.plain) });
    return parts.length > 0 ? testSurfacesLayer(parts) : null;
  }, [scene, surfaceSets]);
  // The set, site or block whose row is pointed at, in magenta over the rest, in its own slot so that the test surfaces layer and its cut
  // stay as they are; one row is pointed at a time
  const pointedGeometry = pointedSet?.geometry ?? pointedShape;
  const setHighlightObject = useMemo(() => scene && pointedGeometry && setHighlightLayer(pointedGeometry.clone()), [scene, pointedGeometry]);
  // The cut moves in place (two clipping planes), so it follows the height's slider as it is dragged without making the layer again. It
  // applies to the criterion in question's test surfaces only.
  const cutZ = testSurfacesCut !== null && criterionInQuestion !== null && testSurfacesCut.groupId === criterionInQuestion.id ? testSurfacesCut.z : null;
  const testSurfacesCutShown = cutZ !== null && usedSets !== null;
  useEffect(() => {
    if (testSurfacesObject === null) return;
    layerHooks(testSurfacesObject).cutAt?.(cutZ === null ? null : { part: "used", z: cutZ });
    scene?.redraw();
  }, [scene, testSurfacesObject, cutZ]);
  const contextObject = useMemo(() => scene && context && contextLayer(context.clone()), [scene, context]);
  const terrainObject = useMemo(() => scene && terrain && terrainLayer(terrain.clone()), [scene, terrain]);
  // The band as it is painted, with its grid and the grey picture of what the eye sees of these layers; null while not painting
  const isPainting = painting !== null;
  const [paintingBand, setPaintingBand] = useState<THREE.Object3D | null>(null);
  const sunPathObject = useMemo(() => {
    const northTurnDegrees = sunPath === null ? 0 : northDegrees - sunPath.northDegrees;
    return scene && sunPath && hemisphere && sunPathLayer(sunPathObjects(sunPath.path, hemisphere, northTurnDegrees), hemisphere);
  }, [scene, sunPath, hemisphere, northDegrees]);

  // Under the rule Whole view the kept voxels are coloured by heights of test points, in metres, up to the height asked for (the
  // run's view block carries a curve against the height, or the counted points, only under that rule).
  const heights = carving?.view?.curve?.against === "height_m" || carving?.view?.counted != null;
  const heightAsked = carving !== null && heights ? (carving.view?.counted?.from_m ?? carving.threshold_value) : null;
  const keptColouring = useMemo(() => (scorePoints === null || carving === null ? null : keptVoxelColouring(scorePoints, carving.threshold_value, heightAsked)),
                                    [scorePoints, carving, heightAsked]);
  // The voxels need the mask and the cutoff of a carving: score points without them (the carving did not run) are not drawn.
  const voxels = useMemo(() => {
    if (scorePoints === null || scorePoints.kept === null || carving === null || keptColouring === null) return null;
    return splitScorePoints(scorePoints, voxelCentres(scorePoints.header, scorePoints.indices, origin), keptColouring.values);
  }, [scorePoints, carving, origin, keptColouring]);
  const outline = useMemo(() => (maxVolume ? volumeOutline(maxVolume) : EMPTY_OUTLINE), [maxVolume]);
  const keptVoxelsObject = useMemo(() => scene && voxels && carving && scorePoints && keptColouring && keptVoxelsLayer({
    voxels: voxels.kept, voxelSize: scorePoints.header.voxel_size, colourRange: keptColouring.range, voxelCount: carving.voxels_kept,
  }), [scene, voxels, carving, scorePoints, keptColouring]);
  const carvedVoxelsObject = useMemo(() => scene && voxels && carving && scorePoints && carvedVoxelsLayer({
    voxels: voxels.carved, voxelSize: scorePoints.header.voxel_size, voxelCount: carving.voxels_removed, outline, keptTopAt: keptColumnTops(scorePoints, origin),
  }), [scene, voxels, carving, scorePoints, outline, origin]);
  // Each carved voxel in the colour of the criterion that removed it, whose id the layer names; the layer is drawn again when a colour
  // changes. It is a layer of up to a million cubes that starts hidden: it is built (and the voxels listed, thinned to the cap of the
  // score points) only while it is shown, and dropped when it is hidden again.
  // With a base volume it is shown where the maximum volume is, under the maximum volume's dotted edges: without
  // them nothing marks the max height, and the base volume reads as the whole site (decided 2026-12-17)
  const shownAtFirst = (name: LayerName) => {
    if (name === "view_features") return viewBand !== null && viewBand.startsHidden !== true;
    if (name === "base_volume") return shownByDefault.includes("max_volume") || shownByDefault.includes("base_volume");
    return shownByDefault.includes(name);
  };
  const isVisible = (name: LayerName) => (isPainting && PAINTING_SHOWS[name] !== undefined ? PAINTING_SHOWS[name] : visibleByChoice[name]
    ?? (name === "inspect_surfaces" || (shownAtFirst(name) && !(name === "sky_dome" && skyDomeChoiceRemembered && skyDomeHidden))));
  const showsCarvedByCriterion = carvedByCriterion !== null && isVisible("carved_by_criterion");
  const carvedVoxelsOfCriteria = useMemo(() => (carvedByCriterion !== null && showsCarvedByCriterion ? carvedVoxelsByCriterion(carvedByCriterion, origin) : null),
                                         [carvedByCriterion, showsCarvedByCriterion, origin]);
  const listedColours = carvedByCriterion === null ? [] : carvedByCriterion.criterionIds.map((id) => criteria.find((entry) => entry.id === id)?.colour ?? colourToken("carved"));
  const criterionColours = useKeyedValue(listedColours, listedColours.join(","));
  const carvedByCriterionObject = useMemo(() => scene && carvedByCriterion && carvedVoxelsOfCriteria
    && carvedByCriterionLayer({ voxels: carvedVoxelsOfCriteria, colours: criterionColours, voxelSize: carvedByCriterion.voxelSize }),
  [scene, carvedByCriterion, carvedVoxelsOfCriteria, criterionColours]);
  const skyDomeObject = useMemo(() => scene && skyDome && hemisphere && skyDomeLayer(skyDome, hemisphere), [scene, skyDome, hemisphere]);
  // The band of the features: made again when the features, the band, the active feature, North or the choice of what it shows change.
  // Under "Features" it draws the picked features and, fainter, the project's others; under "Still seen" the squares of the run, each
  // shaded by its share still seen, not the features as they are now.
  // The same choice serves the targets of a Views criterion (their patches shaded, in place of their outlines).
  const stillSeenOffered = viewBand?.runFeatures !== undefined && viewBand.shades !== undefined;
  const targetsStillSeenOffered = viewTargets?.shades !== undefined;
  const bandCriterion = viewBand?.criterionId ?? viewTargets?.criterionId ?? "";
  const stillSeenChosen = !isPainting && stillSeenOfCriterion[bandCriterion] === true;
  const stillSeenShown = stillSeenChosen && stillSeenOffered;
  const targetsStillSeenShown = stillSeenChosen && targetsStillSeenOffered;
  const chooseStillSeen = (stillSeen: boolean) => setStillSeenOfCriterion((choices) => ({ ...choices, [bandCriterion]: stillSeen }));
  const bandFeatures = useMemo(() => (viewBand === null ? NO_BAND_FEATURES : stillSeenShown ? viewBand.runFeatures!
    : [...viewBand.features, ...(viewBand.unpicked ?? NO_BAND_FEATURES)]), [viewBand, stillSeenShown]);
  const bandShades = stillSeenShown ? viewBand!.shades : undefined;
  const fainterIds = useMemo(() => (stillSeenShown ? undefined : viewBand?.unpicked?.map(({ id }) => id)), [viewBand, stillSeenShown]);
  const targetsShades = targetsStillSeenShown ? viewTargets!.shades : undefined;
  // Drawn while a ticked target is there, or under Still seen a patch (of a file gone from the project, which has no row of its own)
  const targetsDrawn = viewTargets !== null && (viewTargets.parts.length > 0 || (targetsShades !== undefined && targetsShades.length > 0));
  const viewTargetsObject = useMemo(() => (scene && targetsDrawn && viewTargets ? viewTargetsLayer(viewTargets.parts, { shades: targetsShades }) : null),
                                    [scene, targetsDrawn, viewTargets, targetsShades]);
  // The layer is listed while a feature of the project or the run has squares, so the switch stays reachable when the set shown has none
  // (the features emptied after a run, or a run without squares); it then draws nothing.
  const hasSquares = (features: readonly BandFeature[] | undefined) => features?.some(({ squares }) => squares.length > 0) ?? false;
  const bandDrawn = isPainting || (viewBand !== null && (hasSquares(viewBand.features) || hasSquares(viewBand.unpicked) || hasSquares(viewBand.runFeatures)));
  const shownHasSquares = hasSquares(bandFeatures);
  const viewBandObject = useMemo(() => (scene && !isPainting && bandDrawn && shownHasSquares && viewBand
    ? viewBandLayer(bandFeatures, viewBand.band, northDegrees, { spotlight: false, activeId: viewBand.activeId, shades: bandShades, fainterIds }) : null),
  [scene, isPainting, bandDrawn, shownHasSquares, viewBand, bandFeatures, bandShades, fainterIds, northDegrees]);
  const featureOfSquare = useMemo(() => new Map((bandDrawn ? bandFeatures : NO_BAND_FEATURES).flatMap(({ id, name, squares }) => squares.map(([column, row]) =>
    [`${column},${row}`, { name, kept: !(fainterIds?.includes(id) ?? false) }] as const))), [bandDrawn, bandFeatures, fainterIds]);
  const skippedSurfacesObject = useMemo(() => scene && skippedSurfaces && skippedSurfacesLayer(skippedSurfaces.surfaces, origin), [scene, skippedSurfaces, origin]);
  const envelopeObject = useMemo(() => scene && envelope && envelopeLayer(envelope.clone()), [scene, envelope]);
  const massingObject = useMemo(() => scene && massing && buildingMassingLayer(massing.clone()), [scene, massing]);
  const massingOutsideObject = useMemo(() => scene && massingOutside && massingOutsideLayer(massingOutside.clone()), [scene, massingOutside]);
  const massingRoomObject = useMemo(() => scene && massingRoom && massingRoomLayer(massingRoom.clone()), [scene, massingRoom]);
  const massingReceivedObject = useMemo(() => scene && massingReceived && massingReceivedLayer(massingReceived.clone()), [scene, massingReceived]);

  // The study's patches are placed once per set of values and made into a layer once per set of patches; the colours are painted
  // then, and again in place for a new column shown, target or range.
  const studyValues = study?.values ?? null;
  const studyCorners = useMemo(() => (studyValues === null ? null : patchCorners(studyValues, origin)), [studyValues, origin]);
  const drawnStudy = study !== null && study.values.values[study.column] !== undefined ? study : null;
  const studyDrawn = drawnStudy !== null;
  const studyObject = useMemo(() => (scene && studyDrawn && studyCorners ? studyValuesLayer(studyCorners) : null), [scene, studyDrawn, studyCorners]);

  // Inspect: the surface orientation is made once per set of files and arrows; a click on it goes to the newest onSurfaceClick.
  const inspectFiles = inspect !== null && inspect.files.length > 0 ? inspect.files : null;
  const inspectArrows = inspect?.arrows ?? false;
  const inspecting = inspect !== null;
  const inspectObject = useMemo(() => scene && inspectFiles && inspectSurfacesLayer(inspectFiles, { arrows: inspectArrows }), [scene, inspectFiles, inspectArrows]);

  // Simulate's sun tool: its layer is made again when the day, the time or the hemisphere changes (a few hundred line points).
  const sunChart = sunStudy?.chart ?? null;
  const sunVector = useKeyedValue(sunStudy?.sun ?? null, sunStudy?.sun?.join(",") ?? "");
  const sunStudyObject = useMemo(() => scene && sunChart && hemisphere && sunStudyLayer(sunStudyObjects(sunChart, sunVector, hemisphere), hemisphere),
                                 [scene, sunChart, hemisphere, sunVector]);
  const sunShadows = sunStudy?.shadows ?? false;

  // The layers in the order of the layers menu. *listed*: the menu lists the layer (the surface sets are listed while the project has a
  // set, all unticked included, so they can be shown again; in Inspect the orientation layer takes their place, and they are hidden). The
  // view targets are not listed: they are sets, shown and hidden with the Surface sets entry. A slot keeps its dimmed state when its
  // layer is replaced, so new data of a layer still out of date stays dimmed. The band is a result only while it shows what is still seen.
  const setsShown = !inspecting && isVisible("test_surfaces") && surfaceSets.rows.some((row) => row.shown);
  const targetsShown = targetsDrawn && setsShown;
  const isDimmed = (name: LayerName) => (dimmedLayers.includes(name) && (RESULT_LAYERS.includes(name) || (name === "view_features" && stillSeenShown) || (name === "view_targets" && targetsStillSeenShown)))
    || (painting?.fade === true && (name === "context" || name === "terrain"));
  const layer = (name: LayerName, listed: boolean, object: THREE.Object3D | null, visible: boolean | null = listed ? isVisible(name) : null) => ({
    name, listed, object, visible, dimmed: name === "study_values" ? (drawnStudy?.dimmed ?? false) : isDimmed(name),
  });
  const layers = [
    layer("max_volume", maxVolume !== null, maxVolumeObject),
    layer("base_volume", baseVolume !== null, baseVolumeObject),
    layer("test_surfaces", !inspecting && surfaceSets.rows.length > 0, testSurfacesObject, inspecting ? false : undefined),
    layer("skipped_surfaces", skippedSurfaces !== null, skippedSurfacesObject),
    layer("context", context !== null, contextObject),
    layer("terrain", terrain !== null, terrainObject),
    layer("base_image", baseImage !== null, baseImage),
    layer("kept_voxels", voxels !== null, keptVoxelsObject),
    layer("carved_voxels", voxels !== null, carvedVoxelsObject),
    layer("carved_by_criterion", carvedByCriterion !== null, carvedByCriterionObject),
    layer("sun_path", sunPath !== null && hemisphere !== null, sunPathObject),
    layer("sky_dome", skyDome !== null && hemisphere !== null, skyDomeObject),
    layer("view_features", bandDrawn, isPainting ? paintingBand : viewBandObject),
    layer("view_targets", false, viewTargetsObject, targetsShown),
    layer("set_highlight", false, setHighlightObject, setHighlightObject !== null && !inspecting),
    layer("envelope", envelope !== null, envelopeObject),
    layer("building_massing", massing !== null, massingObject),
    layer("massing_room", massingRoom !== null, massingRoomObject),
    layer("massing_received", massingReceived !== null, massingReceivedObject),
    layer("massing_outside", massingOutside !== null, massingOutsideObject),
    layer("study_values", studyDrawn, studyObject),
    layer("inspect_surfaces", inspectFiles !== null, inspectObject),
    layer("sun_study", false, sunStudyObject),          // drawn while the sun tool is open; not in the menu
  ];
  useSceneLayers(scene, layers);
  const present = layers.filter(({ listed }) => listed).map(({ name }) => name);

  const { colourBy: studyColourBy, range: [studyLow, studyHigh] = [], palette: studyPalette, column: studyColumn, marked: studyMarked } = drawnStudy ?? {};
  const paintStudy = useEffectEvent(() => {
    if (drawnStudy === null || studyObject === null) return;
    layerHooks(studyObject).recolour?.(drawnStudy);
    scene?.redraw();
  });
  useEffect(() => paintStudy(), [studyObject, studyColumn, studyColourBy, studyLow, studyHigh, studyPalette, studyMarked]);

  // Pointing at a square of the band names its feature and the square's bearings and altitudes (a feature the criterion does not keep in
  // view says so), or under "Still seen" how much of it is still seen (the scene shows the text at the pointer). Pointing at a target
  // names it, or under "Still seen" says how much of the patch is still seen (the layer's hook hoverLabelAt). Pointing at a set names it
  // with its use by the criterion in question; a band square or a target over it comes first.
  const bandTextAt = (ray: PointerRay): string | null => {
    const square = viewBand === null || !isVisible("view_features") ? null : squareUnderRay(viewBand.band, ray, northDegrees);
    if (square === null) return null;
    const key = `${square[0]},${square[1]}` as const;
    const feature = featureOfSquare.get(key);
    if (feature === undefined) return null;
    const { name } = feature;
    const share = bandShades?.get(key);
    if (share !== undefined) return share === null ? messages.viewStillSeenNone : messages.viewStillSeenSquareLabel(name, share * 100);
    if (!feature.kept) return viewBand?.ofObstacles === true ? messages.viewBandNotBlockingLabel(name) : messages.viewBandNotKeptLabel(name);
    const { bearing, altitude } = squareRanges(square);
    return messages.viewBandSquareLabel(name, bearing[0], bearing[1], altitude[0], altitude[1]);
  };
  const targetsTextAt = (ray: PointerRay): string | null => (viewTargetsObject === null || !targetsShown ? null
    : layerHooks(viewTargetsObject).hoverLabelAt?.(ray) ?? null);
  // While painting, the text at the pointer is the painting's (use_band_painting.ts), which writes it only when the square changes
  const setsNamed = setsShown && !isPainting;
  // A set behind the shown context or terrain is not named: as for a click, a set up to 5 cm behind their nearest face still is, since test
  // surfaces lie on context faces
  const nearestSurroundingAt = (ray: PointerRay): number => nearestMeshDistance(
    [isVisible("context") ? contextObject : null, isVisible("terrain") ? terrainObject : null].filter((object): object is THREE.Object3D => object !== null), ray);
  const setsTextAt = (ray: PointerRay): string | null => (testSurfacesObject === null || !setsNamed ? null
    : layerHooks(testSurfacesObject).hoverLabelAt?.(ray, nearestSurroundingAt(ray) + SURROUNDINGS_TOLERANCE_METRES) ?? null);
  const pointedAt = useEffectEvent((ray: PointerRay | null) => {
    scene?.setPointerText(ray === null ? null : bandTextAt(ray) ?? targetsTextAt(ray) ?? setsTextAt(ray));
  });
  // A change of the features, of North, of what the band shows or of the layer's visibility clears the text, which would else stay until
  // the pointer moves.
  const bandShown = !isPainting && bandDrawn && isVisible("view_features");
  useEffect(() => {
    if (!scene || !(bandShown || targetsShown || setsNamed)) return;
    const stop = scene.onPointerRay((ray) => pointedAt(ray));
    return () => {
      stop();
      scene.setPointerText(null);
    };
  }, [scene, bandShown, targetsShown, setsNamed, viewBand, viewTargetsObject, testSurfacesObject, northDegrees, stillSeenShown]);

  const surfaceClicked = useEffectEvent((intersection: THREE.Intersection) => {
    const hit = inspectObject && layerHooks(inspectObject).fileAndSurfaceOf?.(intersection);
    if (hit) inspect?.onSurfaceClick(hit.fileName, hit.surface);
  });
  // While painting, a click is the painting tool's (or the camera's), not a click on a surface: none is picked and none is flipped
  useEffect(() => {
    if (!scene || !inspecting || isPainting) return;
    return scene.onLayerClick("inspect_surfaces", (intersection) => surfaceClicked(intersection));
  }, [scene, inspecting, isPainting]);
  const inspectFrame = inspect?.frame ?? null;
  const orbitsAboutInspectedFile = useRef(false);
  const inspectFrameRequest = inspectFrame?.request;
  const frameInspected = useEffectEvent(() => {
    if (!inspectFrame) return;
    scene?.frameBox(inspectFrame.min, inspectFrame.max);
    orbitsAboutInspectedFile.current = true;
  });
  useEffect(() => frameInspected(), [scene, inspectFrameRequest]);
  useEffect(() => {                                       // leaving Inspect takes the orbit back from the file it framed to the model
    if (inspecting || !orbitsAboutInspectedFile.current) return;
    orbitsAboutInspectedFile.current = false;
    scene?.frameAll();
  }, [scene, inspecting]);
  useEffect(() => scene?.setSunStudy(sunVector, sunShadows), [scene, sunVector, sunShadows]);
  useEffect(() => scene?.setEnvelopeSeeThrough(envelopeSeeThrough), [scene, envelopeSeeThrough]);
  useEffect(() => scene?.redraw(), [scene, baseImage, baseImageAlignment, baseImageOpacity, origin]);
  useEffect(() => {
    if (framingRequest > 0) scene?.frameAll();
  }, [scene, framingRequest]);

  // The surface sets have a row each, from one set up, marked by how the criterion in question uses it. The entry's own check box works
  // as the others' do (a change of step brings back the step's choice) and is checked while the layer is shown with any set ticked, half
  // checked while some are not; which sets are ticked is kept apart (*surfaceSets*), so hiding the layer does not change it.
  const setRowsShown = isVisible("test_surfaces");
  const markOf = (use: SetUse): LayersMenuPart["mark"] => {
    if (use === "plain" || criterionInQuestion === null) return null;
    if (use === "unused") return { kind: "faint", colour: colourToken(theme === "dark" ? "test-surface-unused-on-dark" : "test-surface-unused") };
    return { kind: use === "test_surface" ? "filled" : "hatched", colour: criterionInQuestion.colour };
  };
  const setParts: LayersMenuPart[] = surfaceSets.rows.map(({ file, name, use, shown: ticked }) =>
    ({ id: file, label: name, mark: markOf(use), title: messages.surfaceSetUse(name, use, criterionInQuestion?.name ?? null), visible: setRowsShown && ticked }));
  // While painting, the rows whose layers the painting decides cannot be changed, and say why
  const lockedNote = (name: LayerName) => (!isPainting || PAINTING_SHOWS[name] === undefined ? undefined
    : name === "view_features" ? messages.viewFeaturesLayerNote : messages.hiddenWhilePainting);
  // The base image, the sky dome and the distant features are in the toolbar's Backdrop, not in the Layers menu
  const backdropRows: BackdropRow[] = BACKDROP_LAYERS.map((name) => ({
    name,
    // With no band drawn (one only on request, on another criterion) the row is unticked whatever was chosen while a band was drawn:
    // ticking it is what asks for the band
    visible: isVisible(name) && !(name === "view_features" && !bandDrawn),
    unavailable: present.includes(name) || (name === "view_features" && requestViewBand !== null) ? null
      : name === "base_image" ? messages.backdropNoBaseImage
        : name === "view_features" ? viewBandNote ?? messages.backdropNoDistantFeatures
          : missingLayers.includes("sky_dome") ? missingLayerNotes?.sky_dome ?? messages.noResultForStage : messages.backdropNoSkyDome,
    locked: lockedNote(name),
    opacity: name === "base_image" ? baseImageOpacity : name === "sky_dome" ? skyDomeOpacity : undefined,
    note: name === "view_features" ? messages.viewFeaturesLayerNote : undefined,
    stillSeen: name === "view_features" && stillSeenOffered ? stillSeenShown : undefined,
  }));
  const changeBackdropOpacity = (name: BackdropName, opacity: number) => {
    if (name === "base_image") onBaseImageOpacityChange(opacity);
    else if (name === "sky_dome") setSkyDomeOpacity(opacity);
  };
  const inLayersMenu = (name: LayerName) => !(BACKDROP_LAYERS as readonly LayerName[]).includes(name);
  const entries: LayersMenuEntry[] = [
    ...present.filter(inLayersMenu).map((name) => (name === "test_surfaces"
      ? { name, available: true, visible: setParts.some((part) => part.visible), partlyVisible: setParts.some((part) => part.visible)
          && !setParts.every((part) => part.visible), parts: setParts, note: testSurfacesCutShown ? messages.testSurfacesNotCounted : undefined,
          stillSeen: targetsStillSeenOffered ? targetsStillSeenShown : undefined }
      : { name, available: true, visible: isVisible(name), note: name === "skipped_surfaces" && skippedSurfaces !== null ? skippedSurfacesLine(skippedSurfaces)
          : name === "view_features" ? messages.viewFeaturesLayerNote : undefined,
          stillSeen: name === "view_features" && stillSeenOffered ? stillSeenShown : undefined,
          locked: lockedNote(name) })),
    ...missingLayers.filter((name) => !present.includes(name) && inLayersMenu(name)).map((name) => ({ name, available: false, visible: false, note: missingLayerNotes?.[name] })),
  ];
  const allSetFiles = surfaceSets.rows.map(({ file }) => file);
  const changeVisible = (name: LayerName, visible: boolean) => {
    if (lockedNote(name) !== undefined) return;
    setVisibleByChoice((choices) => ({ ...choices, [name]: visible }));
    if (name === "view_features" && visible) requestViewBand?.();
    if (name === "sky_dome" && skyDomeChoiceRemembered) {
      rememberSkyDomeHidden(!visible);
      setSkyDomeHidden(!visible);
    }
    // Shown again with every set unticked: nothing would appear, so they are all ticked
    if (visible && name === "test_surfaces" && !surfaceSets.rows.some((row) => row.shown)) onSurfaceSetsShownChange?.(allSetFiles, true);
  };
  const changePartVisible = (_name: LayerName, file: string, visible: boolean) => {
    if (setRowsShown) {
      onSurfaceSetsShownChange?.([file], visible);
      return;
    }
    // Every row showed as unticked: ticking one shows the layer with that set alone, whatever was unticked before, so any set is seen
    // alone in two clicks (the entry off, then its row)
    setVisibleByChoice((choices) => ({ ...choices, test_surfaces: true }));
    onSurfaceSetsShownChange?.(allSetFiles.filter((other) => other !== file), false);
    onSurfaceSetsShownChange?.([file], true);
  };
  const shown = (name: LayerName) => (name === "view_targets" ? targetsShown : present.includes(name) && isVisible(name));
  const legend: LegendContent = {
    sunPath: shown("sun_path") && sunPath ? sunPathLegend(sunPath.path) : undefined,
    keptVoxels: shown("kept_voxels") && scorePoints && carving
      ? { title: heights ? messages.keptVoxelsHeightTitle : messages.scoreOfModeWithUnit(scorePoints.header.mode, scorePoints.header.score_unit),
          mode: scorePoints.header.mode, heights, cutoff: heightAsked ?? carving.threshold_value, plain: keptColouring?.range === null,
          unit: heights ? "m" : scorePoints.header.score_unit || undefined, thinningStep: scorePoints.header.thinning_step }
      : undefined,
    skyDome: shown("sky_dome") && skyDome
      ? { title: skyDomeTitle ?? messages.skyDomeLegend(analysedSkyDomeMode(scorePoints?.header.mode ?? null, mode, analysisCurrent)),
          lowestWeight: Math.min(...skyDome.weights),
          highestWeight: Math.max(...skyDome.weights) }
      : undefined,
    viewStillSeen: (shown("view_features") && stillSeenShown) || (targetsShown && targetsStillSeenShown),
    carvedByCriterion: shown("carved_by_criterion") && carvedByCriterion
      ? { criteria: carvedByCriterion.criterionIds.flatMap((id) => criteria.filter((entry) => entry.id === id).map(({ name, colour }) => ({ name, colour }))),
          thinningStep: carvedVoxelsOfCriteria?.thinningStep ?? 1 }
      : undefined,
    massing: massingLegend ? { form: shown("building_massing"), room: shown("massing_room"), received: shown("massing_received"),
                                    outside: shown("massing_outside") } : undefined,
  };
  const dimmedResultShown = dimmedLayers.some((name) => shown(name) && (name !== "view_features" || stillSeenShown)
    && (name !== "view_targets" || targetsStillSeenShown)) || studyOutOfDate;
  const overlay = typeof overlayContent === "function" ? overlayContent(theme) : overlayContent;
  const progressPercent = runProgress === null ? 0 : Math.round(runProgress * 100);
  const progressBar = runProgress !== null && (
    <div className="viewer-run-progress" role="progressbar" aria-label={messages.runProgress} aria-valuemin={0} aria-valuemax={100}
         aria-valuenow={progressPercent}>
      <div className="viewer-run-progress-bar" style={{ width: `${progressPercent}%` }} />
    </div>
  );
  if (sceneUnavailable) {
    return (
      <div className="viewer-pane viewer-pane-unavailable">
        {progressBar}
        <div className="viewer-unavailable-content">
          <p className="viewer-unavailable" role="status">{messages.viewerNeedsWebGl}</p>
          {centreContent}
        </div>
        {overlay}
      </div>
    );
  }
  return (
    <div className="viewer-pane">
      <div ref={container} className="viewer-canvas" />
      {progressBar}
      <Compass yawDegrees={camera.yawDegrees} northDegrees={northDegrees} theme={theme} onViewTop={() => scene?.viewTop()} />
      <ViewToolbar theme={theme} groundAid={groundAid} onFrameAll={() => scene?.frameAll()} onTopView={() => scene?.viewTop()}
                   onGroundAidChange={setGroundAid} sunTool={sunTool === null ? null : { open: sunTool.open, onToggle: sunTool.onToggle }}
                   backdrop={<BackdropMenu rows={backdropRows} theme={theme} onVisibleChange={changeVisible} onOpacityChange={changeBackdropOpacity}
                                           onStillSeenChange={chooseStillSeen} />} />
      {sunTool?.open === true && <div className="viewer-tool-panels">{sunTool.panel}</div>}
      {/* The layers menu over the legend in one column, so the menu's list scrolls in the room the legend leaves it */}
      <div className="viewer-right-column">
        {entries.length > 0 && (
          <LayersMenu entries={entries} theme={theme}
                      onVisibleChange={changeVisible} onPartVisibleChange={changePartVisible} onStillSeenChange={chooseStillSeen}
                      onPartPointed={(name, partId) => { if (name === "test_surfaces") onSurfaceSetPointed?.(partId); }} />
        )}
        <Legend content={legend} theme={theme} />
      </div>
      <AxisGizmo yawDegrees={camera.yawDegrees} elevationDegrees={camera.elevationDegrees} theme={theme} />
      <ScaleBar metresPerPixel={camera.metresPerPixel} theme={theme} />
      {dimmedResultShown && (
        <div className="viewer-overlay viewer-out-of-date" data-viewport-theme={theme} role="status">
          <strong>{runProgress === null ? messages.viewerStampOutOfDate : messages.viewerStampUpdating}</strong>
          <span>{runProgress === null ? outOfDateNote : messages.viewerStampUpdatingNote}</span>
          {runProgress === null && stampAction}
        </div>
      )}
      {centreContent && <div className="viewer-centre" data-viewport-theme={theme}>{centreContent}</div>}
      {overlay}
      {scene !== null && sceneTool !== null && sceneTool(scene)}
      {scene !== null && painting !== null && painting.painter(scene, [maxVolumeObject, contextObject, terrainObject], setPaintingBand)}
    </div>
  );
}
