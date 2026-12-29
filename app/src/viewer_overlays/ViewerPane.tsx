// The 3D view with the menus, the legend and the stamps over it.
//
// The pane keeps what the user chooses in the view: the shown layers, the
// ground aid and the opacity of the sky dome. Everything else is a prop. The
// files named use_*_layers.ts build the layers, and one list here gives them to
// the scene.
//
// Without WebGL the pane says so, and the rest of the app keeps working.
import { useEffect, useState } from "react";
import type * as THREE from "three";
import { useKeyedValue } from "../hooks/use_keyed_value";
import { messages } from "../messages";
import { useAppTheme } from "../theme/app_theme";
import type { Point3 } from "../viewer/local_origin";
import { DEFAULT_SKY_DOME_OPACITY, type GroundAid, type LayerName, type ViewportTheme } from "../viewer/scene";
import { AxisGizmo } from "./AxisGizmo";
import { BackdropMenu, type BackdropName } from "./BackdropMenu";
import { Compass } from "./Compass";
import { LayersMenu } from "./LayersMenu";
import { Legend } from "./Legend";
import { legendOf } from "./pane_legend";
import { backdropRows, layersMenuEntries, lockedNote, type MenuLayers } from "./pane_menus";
import { ScaleBar } from "./ScaleBar";
import { useInputLayers } from "./use_input_layers";
import { useInspectActions, useInspectLayer } from "./use_inspect_layer";
import { useLayerChoice } from "./use_layer_choice";
import { usePointerText } from "./use_pointer_text";
import { useBuiltLayers, useCarvedByCriterionLayer, useVoxelLayers } from "./use_result_layers";
import { useSceneLayers } from "./use_scene_layers";
import { useSkyLayers } from "./use_sky_layers";
import { usePaintedStudy, useStudyLayer } from "./use_study_layer";
import { useViewLayers } from "./use_view_layers";
import { useViewerScene } from "./use_viewer_scene";
import { NO_VIEWER_RESULTS, type CriterionSwatch, type ViewerPaneProps } from "./viewer_pane_types";
import { rememberedGroundAid, ViewToolbar } from "./ViewToolbar";
import "./overlays.css";

// The default of a prop that is an object must be one object for all renders.
// The layers would be rebuilt on each render otherwise.
const NO_SHIFT: Point3 = [0, 0, 0];
const NO_LAYERS: readonly LayerName[] = [];
const NO_CRITERIA: readonly CriterionSwatch[] = [];
const NO_OPACITY_CHANGE = (): void => {};

/** Layers that are dimmed when the results are out of date. */
const RESULT_LAYERS: readonly LayerName[] = ["skipped_surfaces", "kept_voxels", "carved_voxels", "carved_by_criterion", "sky_dome", "envelope", "building_massing",
  "massing_room", "massing_received", "massing_outside"];

/** Bar along the top of the view with the progress of a run, from 0 to 1. */
function RunProgressBar({ progress }: { progress: number }) {
  const percent = Math.round(progress * 100);
  return (
    <div className="viewer-run-progress" role="progressbar" aria-label={messages.runProgress} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}>
      <div className="viewer-run-progress-bar" style={{ width: `${percent}%` }} />
    </div>
  );
}

export function ViewerPane({
  pictureViewRef, maxVolume, baseVolume = null, maxVolumeAppearance, surfaceSets, onSurfaceSetsShownChange, pointedSet = null, pointedShape = null,
  onSurfaceSetPointed, context = null, terrain = null, baseImage = null, baseImageAlignment = null, baseImageOpacity = 1,
  onBaseImageOpacityChange = NO_OPACITY_CHANGE, northDegrees, hemisphere, sunPath, localOrigin = NO_SHIFT, framingRequest, shownByDefault,
  dimmedLayers = NO_LAYERS, missingLayers = NO_LAYERS, missingLayerNotes, results = NO_VIEWER_RESULTS, criteria = NO_CRITERIA, mode = null,
  analysisCurrent = false, runProgress = null, massingLegend = false, envelopeSeeThrough = false, testSurfacesCut = null, skyDomeTitle,
  skyDomeChoiceRemembered = true, viewBand = null, requestViewBand = null, viewBandNote = null, viewTargets = null, painting = null, study = null,
  studyOutOfDate = false, inspect = null, sunStudy = null, sunTool = null, centreContent, overlayContent, sceneTool = null,
  outOfDateNote = messages.viewerStampOutOfDateNotes.design, stampAction = null,
}: ViewerPaneProps) {
  const theme: ViewportTheme = useAppTheme();
  const [groundAid, setGroundAid] = useState<GroundAid>(rememberedGroundAid);
  const [skyDomeOpacity, setSkyDomeOpacity] = useState(DEFAULT_SKY_DOME_OPACITY);
  const { container, scene, unavailable, camera } = useViewerScene({ theme, groundAid, northDegrees, hemisphere, skyDomeOpacity, pictureViewRef });
  const origin = useKeyedValue(localOrigin, localOrigin.join(","));
  const isPainting = painting !== null;
  const [paintedBand, setPaintedBand] = useState<THREE.Object3D | null>(null);
  const { isVisible, choose } = useLayerChoice({ shownByDefault, viewBand, isPainting, skyDomeChoiceRemembered });

  // These hooks build the layers and give nothing to the scene. Their order
  // matters where two layers lie on one surface: three.js then draws the object
  // made last on top.
  const { skyDome, skippedSurfaces, envelope, massing, carvedByCriterion } = results;
  const inputs = useInputLayers(scene, { maxVolume, baseVolume, maxVolumeAppearance, surfaceSets, testSurfacesCut, pointedSet, pointedShape, context, terrain });
  const voxels = useVoxelLayers(scene, results, origin, maxVolume);
  const byCriterion = useCarvedByCriterionLayer(scene, carvedByCriterion, criteria, origin, isVisible("carved_by_criterion"));
  const sky = useSkyLayers(scene, { hemisphere, northDegrees, skyDome, sunPath, sunStudy });
  const { band, targets, chooseStillSeen } = useViewLayers(scene, viewBand, viewTargets, northDegrees, isPainting ? paintedBand : undefined);
  const built = useBuiltLayers(scene, results, origin);
  const studyLayer = useStudyLayer(scene, study, origin);
  const inspectLayer = useInspectLayer(scene, inspect);
  const isInspecting = inspect !== null;

  // The view targets are surface sets, so they show and hide with them.
  const setsShown = !isInspecting && isVisible("test_surfaces") && surfaceSets.rows.some((row) => row.shown);
  const targetsShown = targets.available && setsShown;
  // The band and the targets are results only while they show "View remaining".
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
    layer("test_surfaces", !isInspecting && surfaceSets.rows.length > 0, inputs.surfaceSets, isInspecting ? false : undefined),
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
    layer("set_highlight", false, inputs.highlight, inputs.highlight !== null && !isInspecting),
    layer("envelope", envelope !== null, built.envelope),
    layer("building_massing", massing !== null, built.massing),
    layer("massing_room", results.massingRoom != null, built.massingRoom),
    layer("massing_received", results.massingReceived != null, built.massingReceived),
    layer("massing_outside", results.massingOutside != null, built.massingOutside),
    layer("study_values", studyLayer.drawn !== null, studyLayer.object),
    layer("inspect_surfaces", isInspecting && inspect.files.length > 0, inspectLayer),
    layer("sun_study", false, sky.sunStudy),
  ];
  useSceneLayers(scene, layers);

  // The effects below act on layers that the scene already has. React runs
  // effects in the order they are written, so they must stay below
  // useSceneLayers.
  usePaintedStudy(scene, studyLayer);
  usePointerText(scene, {
    viewBand, band, bandShown: !isPainting && band.available && isVisible("view_features"), northDegrees, targets: targets.object, targetsShown,
    surfaceSets: inputs.surfaceSets, surfaceSetsNamed: setsShown && !isPainting,
    surroundings: [isVisible("context") ? inputs.context : null, isVisible("terrain") ? inputs.terrain : null],
  });
  useInspectActions(scene, inspect, inspectLayer, isPainting);
  const sunShadows = sunStudy?.shadows ?? false;
  const { sunVector } = sky;
  useEffect(() => scene?.setSunStudy(sunVector, sunShadows), [scene, sunVector, sunShadows]);
  useEffect(() => scene?.setEnvelopeSeeThrough(envelopeSeeThrough), [scene, envelopeSeeThrough]);
  useEffect(() => scene?.redraw(), [scene, baseImage, baseImageAlignment, baseImageOpacity, origin]);
  useEffect(() => {
    if (framingRequest > 0) scene?.frameAll();
  }, [scene, framingRequest]);

  const present = layers.filter(({ listed }) => listed).map(({ name }) => name);
  const menuLayers: MenuLayers = { present, isVisible, missing: missingLayers, missingNotes: missingLayerNotes, isPainting };
  const backdrop = backdropRows(menuLayers, { band, bandOnRequest: requestViewBand !== null, bandNote: viewBandNote, baseImageOpacity, skyDomeOpacity });
  const entries = layersMenuEntries(menuLayers, { surfaceSets, theme, isCut: inputs.isCut, targets }, skippedSurfaces);
  const allSetFiles = surfaceSets.rows.map(({ file }) => file);
  const changeVisible = (name: LayerName, visible: boolean) => {
    if (lockedNote(name, isPainting) !== undefined) return;
    choose(name, visible);
    if (name === "view_features" && visible) requestViewBand?.();
    // With every set unticked the layer would show nothing.
    if (visible && name === "test_surfaces" && !surfaceSets.rows.some((row) => row.shown)) onSurfaceSetsShownChange?.(allSetFiles, true);
  };
  const changeSetVisible = (_name: LayerName, file: string, visible: boolean) => {
    if (isVisible("test_surfaces")) {
      onSurfaceSetsShownChange?.([file], visible);
      return;
    }
    // While the layer is hidden every set looks unticked. Ticking one shows
    // that set alone, whatever was ticked before.
    choose("test_surfaces", true);
    onSurfaceSetsShownChange?.(allSetFiles.filter((other) => other !== file), false);
    onSurfaceSetsShownChange?.([file], true);
  };
  const changeOpacity = (name: BackdropName, opacity: number) => {
    if (name === "base_image") onBaseImageOpacityChange(opacity);
    else if (name === "sky_dome") setSkyDomeOpacity(opacity);
  };

  const isShown = (name: LayerName) => (name === "view_targets" ? targetsShown : present.includes(name) && isVisible(name));
  const bandShowsStillSeen = isShown("view_features") && band.stillSeen;
  const targetsShowStillSeen = targetsShown && targets.stillSeen;
  const legend = legendOf({
    isShown, results, voxelScale: voxels.scale, sunPath, skyDomeTitle, mode, analysisCurrent, showsStillSeen: bandShowsStillSeen || targetsShowStillSeen, criteria,
    thinningStep: byCriterion.thinningStep, namesMassing: massingLegend,
  });
  const showsOldResult = studyOutOfDate || dimmedLayers.some((name) => {
    if (name === "view_features") return bandShowsStillSeen;
    if (name === "view_targets") return targetsShowStillSeen;
    return isShown(name);
  });

  const progressBar = runProgress !== null && <RunProgressBar progress={runProgress} />;
  const overlay = typeof overlayContent === "function" ? overlayContent(theme) : overlayContent;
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
                   backdrop={<BackdropMenu rows={backdrop} theme={theme} onVisibleChange={changeVisible} onOpacityChange={changeOpacity}
                                           onStillSeenChange={chooseStillSeen} />} />
      {sunTool?.open === true && <div className="viewer-tool-panels">{sunTool.panel}</div>}
      {/* One column, so the list of the menu scrolls in the room that the legend leaves. */}
      <div className="viewer-right-column">
        {entries.length > 0 && (
          <LayersMenu entries={entries} theme={theme}
                      onVisibleChange={changeVisible} onPartVisibleChange={changeSetVisible} onStillSeenChange={chooseStillSeen}
                      onPartPointed={(name, file) => { if (name === "test_surfaces") onSurfaceSetPointed?.(file); }} />
        )}
        <Legend content={legend} theme={theme} />
      </div>
      <AxisGizmo yawDegrees={camera.yawDegrees} elevationDegrees={camera.elevationDegrees} theme={theme} />
      <ScaleBar metresPerPixel={camera.metresPerPixel} theme={theme} />
      {showsOldResult && (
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
