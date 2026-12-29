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
import { useEffect, useEffectEvent, useState } from "react";
import type * as THREE from "three";
import type { SkippedSurfaces } from "../api_client/client";
import { messages } from "../messages";
import { colourToken } from "../viewer/colour_scales";
import { nearestMeshDistance } from "../viewer/layers";
import { layerHooks } from "../viewer/layer_hooks";
import type { Point3 } from "../viewer/local_origin";
import { DEFAULT_SKY_DOME_OPACITY, type GroundAid, type LayerName, type PointerRay, type ViewportTheme } from "../viewer/scene";
import { sunPathLegend } from "../viewer/sun_path";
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
import { useBuiltLayers, useCarvedByCriterionLayer, useVoxelLayers } from "./use_result_layers";
import { useInputLayers } from "./use_input_layers";
import { useInspectActions, useInspectLayer } from "./use_inspect_layer";
import { isDecidedByPainting, useLayerChoice } from "./use_layer_choice";
import { useSceneLayers } from "./use_scene_layers";
import { useSkyLayers } from "./use_sky_layers";
import { usePaintedStudy, useStudyLayer } from "./use_study_layer";
import { useViewerScene } from "./use_viewer_scene";
import { useViewLayers } from "./use_view_layers";
import { rememberedGroundAid, ViewToolbar } from "./ViewToolbar";
import { NO_VIEWER_RESULTS, type CriterionSwatch, type SetUse, type ViewerPaneProps } from "./viewer_pane_types";
import "./overlays.css";

/** The line under the skipped surfaces in the layers menu: how many, counted by reason. */
export function skippedSurfacesLine({ surface_count, surfaces }: SkippedSurfaces): string {
  const counts = new Map<string, number>();
  for (const { reason } of surfaces) counts.set(reason, (counts.get(reason) ?? 0) + 1);
  const why = [...counts].map(([reason, count]) => `${count} ${messages.skippedSurfaceReasons[reason] ?? reason}`).join(", ");
  return messages.skippedSurfacesLine(surfaces.length, surface_count, why);
}

const NO_SHIFT: Point3 = [0, 0, 0];
const NO_LAYERS: readonly LayerName[] = [];
const NO_CRITERIA: readonly CriterionSwatch[] = [];
const NO_OPACITY_CHANGE = (): void => {};
/** How far behind the nearest face of the context or terrain a set may lie and still be named at the pointer: test surfaces lie on context faces. */
const SURROUNDINGS_TOLERANCE_METRES = 0.05;
/** The layers of the toolbar's Backdrop, in its order. */
const BACKDROP_LAYERS: readonly BackdropName[] = ["base_image", "sky_dome", "view_features"];
const RESULT_LAYERS: readonly LayerName[] = ["skipped_surfaces", "kept_voxels", "carved_voxels", "carved_by_criterion", "sky_dome", "envelope", "building_massing",
  "massing_room", "massing_received", "massing_outside"];
/**
 * The mode the sky dome on screen was analysed in, for its legend: the one its score points name; without them, the form's mode
 * while the analysis is current; else null (no mode named), since the form's mode may not be the one the dome on screen was made in.
 */
function analysedSkyDomeMode(scorePointsMode: string | null, formMode: string | null, analysisCurrent: boolean): string | null {
  return scorePointsMode ?? (analysisCurrent ? formMode : null);
}

export function ViewerPane({ maxVolume, baseVolume = null, surfaceSets, onSurfaceSetsShownChange, pointedSet = null, pointedShape = null, onSurfaceSetPointed, criteria = NO_CRITERIA, context = null, terrain = null, sunPath, hemisphere,
                             maxVolumeAppearance, shownByDefault,
                             northDegrees, framingRequest, centreContent, results = NO_VIEWER_RESULTS, localOrigin = NO_SHIFT, dimmedLayers = NO_LAYERS,
                             missingLayers = NO_LAYERS, missingLayerNotes, runProgress = null, overlayContent, mode = null,
                             analysisCurrent = false, skyDomeTitle, skyDomeChoiceRemembered = true, study = null, studyOutOfDate = false, envelopeSeeThrough = false, inspect = null, sunStudy = null, sunTool = null,
                             viewBand = null, requestViewBand = null, viewBandNote = null, viewTargets = null, sceneTool = null, stampAction = null, outOfDateNote = messages.viewerStampOutOfDateNotes.design, massingLegend = false, testSurfacesCut = null,
                             baseImage = null, baseImageAlignment = null, baseImageOpacity = 1, onBaseImageOpacityChange = NO_OPACITY_CHANGE,
                             painting = null, pictureViewRef }: ViewerPaneProps) {
  const theme: ViewportTheme = useAppTheme();
  const [groundAid, setGroundAid] = useState<GroundAid>(rememberedGroundAid);
  const [skyDomeOpacity, setSkyDomeOpacity] = useState(DEFAULT_SKY_DOME_OPACITY);
  const { container, scene, unavailable, camera } = useViewerScene({ theme, groundAid, northDegrees, hemisphere, skyDomeOpacity, pictureViewRef });
  const origin = useKeyedValue(localOrigin, localOrigin.join(","));
  const { scorePoints, skyDome, skippedSurfaces, envelope, massing, carvedByCriterion } = results;
  const isPainting = painting !== null;
  const [paintedBand, setPaintedBand] = useState<THREE.Object3D | null>(null);
  const { isVisible, choose } = useLayerChoice({ shownByDefault, viewBand, isPainting, skyDomeChoiceRemembered });

  // These hooks build the layers and give nothing to the scene.
  const inputs = useInputLayers(scene, { maxVolume, baseVolume, maxVolumeAppearance, surfaceSets, testSurfacesCut, pointedSet, pointedShape, context, terrain });
  const voxels = useVoxelLayers(scene, results, origin, maxVolume);
  const byCriterion = useCarvedByCriterionLayer(scene, carvedByCriterion, criteria, origin, isVisible("carved_by_criterion"));
  const built = useBuiltLayers(scene, results, origin);
  const { band, targets, chooseStillSeen } = useViewLayers(scene, viewBand, viewTargets, northDegrees, isPainting ? paintedBand : undefined);
  const sky = useSkyLayers(scene, { hemisphere, northDegrees, skyDome, sunPath, sunStudy });
  const studyLayer = useStudyLayer(scene, study, origin);
  const inspecting = inspect !== null;
  const inspectObject = useInspectLayer(scene, inspect);

  // The view targets are surface sets, so they show and hide with them.
  const setsShown = !inspecting && isVisible("test_surfaces") && surfaceSets.rows.some((row) => row.shown);
  const targetsShown = targets.available && setsShown;
  // The band and the targets are results only while they show "Still seen".
  const isResult = (name: LayerName) => RESULT_LAYERS.includes(name) || (name === "view_features" && band.stillSeen) || (name === "view_targets" && targets.stillSeen);
  const isDimmed = (name: LayerName) => (dimmedLayers.includes(name) && isResult(name)) || (painting?.fade === true && (name === "context" || name === "terrain"));
  // `listed` is whether a menu offers the layer. A layer in no menu gives its
  // own `visible`, or null to leave the scene's as it is.
  const layer = (name: LayerName, listed: boolean, object: THREE.Object3D | null, visible: boolean | null = listed ? isVisible(name) : null) => ({
    name, listed, object, visible, dimmed: name === "study_values" ? (studyLayer.drawn?.dimmed ?? false) : isDimmed(name),
  });
  // In the order of the layers menu.
  const layers = [
    layer("max_volume", maxVolume !== null, inputs.maxVolume),
    layer("base_volume", baseVolume !== null, inputs.baseVolume),
    // In Inspect the orientation layer takes the place of the surface sets.
    layer("test_surfaces", !inspecting && surfaceSets.rows.length > 0, inputs.surfaceSets, inspecting ? false : undefined),
    layer("skipped_surfaces", skippedSurfaces !== null, built.skippedSurfaces),
    layer("context", context !== null, inputs.context),
    layer("terrain", terrain !== null, inputs.terrain),
    layer("base_image", baseImage !== null, baseImage),
    layer("kept_voxels", voxels.available, voxels.kept),
    layer("carved_voxels", voxels.available, voxels.carved),
    layer("carved_by_criterion", carvedByCriterion !== null, byCriterion.object),
    layer("sun_path", sunPath !== null && hemisphere !== null, sky.sunPath),
    layer("sky_dome", skyDome !== null && hemisphere !== null, sky.skyDome),
    layer("view_features", band.available, band.object),
    layer("view_targets", false, targets.object, targetsShown),
    layer("set_highlight", false, inputs.highlight, inputs.highlight !== null && !inspecting),
    layer("envelope", envelope !== null, built.envelope),
    layer("building_massing", massing !== null, built.massing),
    layer("massing_room", results.massingRoom != null, built.massingRoom),
    layer("massing_received", results.massingReceived != null, built.massingReceived),
    layer("massing_outside", results.massingOutside != null, built.massingOutside),
    layer("study_values", studyLayer.drawn !== null, studyLayer.object),
    layer("inspect_surfaces", inspecting && inspect.files.length > 0, inspectObject),
    layer("sun_study", false, sky.sunStudy),
  ];
  useSceneLayers(scene, layers);
  const present = layers.filter(({ listed }) => listed).map(({ name }) => name);

  // The effects below act on layers that the scene already has. React runs
  // effects in the order they are written, so they must stay below
  // useSceneLayers.
  usePaintedStudy(scene, studyLayer);

  // Pointing at a square of the band names its feature and the square's bearings and altitudes (a feature the criterion does not keep in
  // view says so), or under "Still seen" how much of it is still seen (the scene shows the text at the pointer). Pointing at a target
  // names it, or under "Still seen" says how much of the patch is still seen (the layer's hook hoverLabelAt). Pointing at a set names it
  // with its use by the criterion in question; a band square or a target over it comes first.
  const bandTextAt = (ray: PointerRay): string | null => {
    const square = viewBand === null || !isVisible("view_features") ? null : squareUnderRay(viewBand.band, ray, northDegrees);
    if (square === null) return null;
    const key = `${square[0]},${square[1]}` as const;
    const feature = band.featureOfSquare.get(key);
    if (feature === undefined) return null;
    const { name } = feature;
    const share = band.shades?.get(key);
    if (share !== undefined) return share === null ? messages.viewStillSeenNone : messages.viewStillSeenSquareLabel(name, share * 100);
    if (!feature.picked) return viewBand?.ofObstacles === true ? messages.viewBandNotBlockingLabel(name) : messages.viewBandNotKeptLabel(name);
    const { bearing, altitude } = squareRanges(square);
    return messages.viewBandSquareLabel(name, bearing[0], bearing[1], altitude[0], altitude[1]);
  };
  const targetsTextAt = (ray: PointerRay): string | null => (targets.object === null || !targetsShown ? null
    : layerHooks(targets.object).hoverLabelAt?.(ray) ?? null);
  // While painting, the text at the pointer is the painting's (use_band_painting.ts), which writes it only when the square changes
  const setsNamed = setsShown && !isPainting;
  // A set behind the shown context or terrain is not named: as for a click, a set up to 5 cm behind their nearest face still is, since test
  // surfaces lie on context faces
  const nearestSurroundingAt = (ray: PointerRay): number => nearestMeshDistance(
    [isVisible("context") ? inputs.context : null, isVisible("terrain") ? inputs.terrain : null].filter((object): object is THREE.Object3D => object !== null), ray);
  const setsTextAt = (ray: PointerRay): string | null => (inputs.surfaceSets === null || !setsNamed ? null
    : layerHooks(inputs.surfaceSets).hoverLabelAt?.(ray, nearestSurroundingAt(ray) + SURROUNDINGS_TOLERANCE_METRES) ?? null);
  const pointedAt = useEffectEvent((ray: PointerRay | null) => {
    scene?.setPointerText(ray === null ? null : bandTextAt(ray) ?? targetsTextAt(ray) ?? setsTextAt(ray));
  });
  // A change of the features, of North, of what the band shows or of the layer's visibility clears the text, which would else stay until
  // the pointer moves.
  const bandShown = !isPainting && band.available && isVisible("view_features");
  useEffect(() => {
    if (!scene || !(bandShown || targetsShown || setsNamed)) return;
    const stop = scene.onPointerRay((ray) => pointedAt(ray));
    return () => {
      stop();
      scene.setPointerText(null);
    };
  }, [scene, bandShown, targetsShown, setsNamed, viewBand, targets.object, inputs.surfaceSets, northDegrees, band.stillSeen]);

  useInspectActions(scene, inspect, inspectObject, isPainting);
  const sunShadows = sunStudy?.shadows ?? false;
  const { sunVector } = sky;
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
    if (use === "plain" || surfaceSets.criterion === null) return null;
    if (use === "unused") return { kind: "faint", colour: colourToken(theme === "dark" ? "test-surface-unused-on-dark" : "test-surface-unused") };
    return { kind: use === "test_surface" ? "filled" : "hatched", colour: surfaceSets.criterion.colour };
  };
  const setParts: LayersMenuPart[] = surfaceSets.rows.map(({ file, name, use, shown: ticked }) =>
    ({ id: file, label: name, mark: markOf(use), title: messages.surfaceSetUse(name, use, surfaceSets.criterion?.name ?? null), visible: setRowsShown && ticked }));
  // While painting, the rows whose layers the painting decides cannot be changed, and say why
  const lockedNote = (name: LayerName) => (!isPainting || !isDecidedByPainting(name) ? undefined
    : name === "view_features" ? messages.viewFeaturesLayerNote : messages.hiddenWhilePainting);
  // The base image, the sky dome and the distant features are in the toolbar's Backdrop, not in the Layers menu
  const backdropRows: BackdropRow[] = BACKDROP_LAYERS.map((name) => ({
    name,
    // With no band drawn (one only on request, on another criterion) the row is unticked whatever was chosen while a band was drawn:
    // ticking it is what asks for the band
    visible: isVisible(name) && !(name === "view_features" && !band.available),
    unavailable: present.includes(name) || (name === "view_features" && requestViewBand !== null) ? null
      : name === "base_image" ? messages.backdropNoBaseImage
        : name === "view_features" ? viewBandNote ?? messages.backdropNoDistantFeatures
          : missingLayers.includes("sky_dome") ? missingLayerNotes?.sky_dome ?? messages.noResultForStage : messages.backdropNoSkyDome,
    locked: lockedNote(name),
    opacity: name === "base_image" ? baseImageOpacity : name === "sky_dome" ? skyDomeOpacity : undefined,
    note: name === "view_features" ? messages.viewFeaturesLayerNote : undefined,
    stillSeen: name === "view_features" && band.stillSeenOffered ? band.stillSeen : undefined,
  }));
  const changeBackdropOpacity = (name: BackdropName, opacity: number) => {
    if (name === "base_image") onBaseImageOpacityChange(opacity);
    else if (name === "sky_dome") setSkyDomeOpacity(opacity);
  };
  const inLayersMenu = (name: LayerName) => !(BACKDROP_LAYERS as readonly LayerName[]).includes(name);
  const entries: LayersMenuEntry[] = [
    ...present.filter(inLayersMenu).map((name) => (name === "test_surfaces"
      ? { name, available: true, visible: setParts.some((part) => part.visible), partlyVisible: setParts.some((part) => part.visible)
          && !setParts.every((part) => part.visible), parts: setParts, note: inputs.isCut ? messages.testSurfacesNotCounted : undefined,
          stillSeen: targets.stillSeenOffered ? targets.stillSeen : undefined }
      : { name, available: true, visible: isVisible(name), note: name === "skipped_surfaces" && skippedSurfaces !== null ? skippedSurfacesLine(skippedSurfaces)
          : name === "view_features" ? messages.viewFeaturesLayerNote : undefined,
          stillSeen: name === "view_features" && band.stillSeenOffered ? band.stillSeen : undefined,
          locked: lockedNote(name) })),
    ...missingLayers.filter((name) => !present.includes(name) && inLayersMenu(name)).map((name) => ({ name, available: false, visible: false, note: missingLayerNotes?.[name] })),
  ];
  const allSetFiles = surfaceSets.rows.map(({ file }) => file);
  const changeVisible = (name: LayerName, visible: boolean) => {
    if (lockedNote(name) !== undefined) return;
    choose(name, visible);
    if (name === "view_features" && visible) requestViewBand?.();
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
    choose("test_surfaces", true);
    onSurfaceSetsShownChange?.(allSetFiles.filter((other) => other !== file), false);
    onSurfaceSetsShownChange?.([file], true);
  };
  const shown = (name: LayerName) => (name === "view_targets" ? targetsShown : present.includes(name) && isVisible(name));
  const legend: LegendContent = {
    sunPath: shown("sun_path") && sunPath ? sunPathLegend(sunPath.path) : undefined,
    keptVoxels: shown("kept_voxels") && scorePoints && voxels.scale
      ? { title: voxels.scale.heights ? messages.keptVoxelsHeightTitle : messages.scoreOfModeWithUnit(scorePoints.header.mode, scorePoints.header.score_unit),
          mode: scorePoints.header.mode, heights: voxels.scale.heights, cutoff: voxels.scale.cutoff, plain: voxels.scale.oneColour,
          unit: voxels.scale.heights ? "m" : scorePoints.header.score_unit || undefined, thinningStep: scorePoints.header.thinning_step }
      : undefined,
    skyDome: shown("sky_dome") && skyDome
      ? { title: skyDomeTitle ?? messages.skyDomeLegend(analysedSkyDomeMode(scorePoints?.header.mode ?? null, mode, analysisCurrent)),
          lowestWeight: Math.min(...skyDome.weights),
          highestWeight: Math.max(...skyDome.weights) }
      : undefined,
    viewStillSeen: (shown("view_features") && band.stillSeen) || (targetsShown && targets.stillSeen),
    carvedByCriterion: shown("carved_by_criterion") && carvedByCriterion
      ? { criteria: carvedByCriterion.criterionIds.flatMap((id) => criteria.filter((entry) => entry.id === id).map(({ name, colour }) => ({ name, colour }))),
          thinningStep: byCriterion.thinningStep }
      : undefined,
    massing: massingLegend ? { form: shown("building_massing"), room: shown("massing_room"), received: shown("massing_received"),
                                    outside: shown("massing_outside") } : undefined,
  };
  const dimmedResultShown = dimmedLayers.some((name) => shown(name) && (name !== "view_features" || band.stillSeen)
    && (name !== "view_targets" || targets.stillSeen)) || studyOutOfDate;
  const overlay = typeof overlayContent === "function" ? overlayContent(theme) : overlayContent;
  const progressPercent = runProgress === null ? 0 : Math.round(runProgress * 100);
  const progressBar = runProgress !== null && (
    <div className="viewer-run-progress" role="progressbar" aria-label={messages.runProgress} aria-valuemin={0} aria-valuemax={100}
         aria-valuenow={progressPercent}>
      <div className="viewer-run-progress-bar" style={{ width: `${progressPercent}%` }} />
    </div>
  );
  if (unavailable) {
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
      {scene !== null && painting !== null && painting.painter(scene, [inputs.maxVolume, inputs.context, inputs.terrain], setPaintedBand)}
    </div>
  );
}
