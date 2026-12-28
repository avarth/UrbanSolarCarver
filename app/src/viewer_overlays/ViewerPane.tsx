// The 3D view beside the step panel (UX 4, 8): the scene and its overlays, the layers built from what the project has so far.
// Each step shows its own layers by default (UX 8.2); the layers menu turns them on and off until another step opens.
// The sky dome is the exception: once hidden in the menu it stays hidden on this computer until shown again.
// The maximum volume is a light solid in Inputs, Mode and Settings and a ghost, off by default, in the later steps. Result
// layers that are out of date, or being replaced by a run, are dimmed (UX 6.3), and while one of them is shown a stamp at the top
// of the view says so ("Out of date", or "Updating" during a run); a thin bar along the top shows a run's progress. In Simulate
// the selected study's values are one more layer, dimmed when the study is out of date, and the stamp shows while it is.
// In Inspect the orientation of the test surfaces is one more layer, which replaces the test surfaces in the view; a click on a surface
// is reported, and a request to frame a box moves the camera. Simulate's sun tool draws the year's sun path with the chosen day and
// the sun (the sun_study layer) and the shadows at that time (the scene's setSunStudy). The sun tool's button is in the toolbar, its
// panel (given by the workspace) under it, in every workspace.
// Without WebGL (a remote desktop, a blocked graphics card) the scene cannot start: the view says so, and the steps go on working.
// Framing leaves out the part of the view a panel lies over (leftInsetOf), so the model is never hidden behind it; the picture shifts and the camera still orbits about the centre of the compass ring.
// The shift follows the panels as they open, close or resize, and the window as it resizes (watchPanelsCoveringView), so that point stays in the middle of the free part of the view.
import { useEffect, useEffectEvent, useImperativeHandle, useMemo, useRef, useState, type ReactNode, type Ref } from "react";
import type * as THREE from "three";
import type { RunSummary, SkippedSurfaces, SkyDome } from "../api_client/client";
import type { Alignment } from "../base_image/alignment";
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import { messages } from "../messages";
import { carvedVoxelsByCriterion, type CarvedByCriterion } from "../viewer/carved_by_criterion_decoder";
import { colourToken } from "../viewer/colour_scales";
import type { StudyView } from "../viewer/study_values";
import { patchCorners } from "../viewer/study_values_decoder";
import {
  buildingMassingLayer, massingOutsideLayer, massingReceivedLayer, massingRoomLayer, carvedByCriterionLayer, carvedVoxelsLayer, contextLayer, envelopeLayer, inspectSurfacesLayer, keptColumnTops, keptVoxelColouring, keptVoxelsLayer, maxVolumeLayer,
  skippedSurfacesLayer, skyDomeLayer, baseVolumeLayer, splitScorePoints, studyValuesLayer, sunPathLayer, sunStudyLayer, nearestMeshDistance, setHighlightLayer, terrainLayer, testSurfacesLayer, viewBandLayer, viewTargetsLayer, volumeOutline,
  type BandFeature, type InspectLayerFile, type MaxVolumeAppearance, type SetLabel, type TestSurfacesPart, type ViewTargetPart, type ViewTargetShade, type VolumeOutline,
} from "../viewer/layers";
import { layerHooks } from "../viewer/layer_hooks";
import type { Point3 } from "../viewer/local_origin";
import { DEFAULT_SKY_DOME_OPACITY, ViewerScene, type CameraState, type CameraView, type GroundAid, type LayerName, type PointerRay, type ViewportTheme } from "../viewer/scene";
import { voxelCentres, type ScorePoints } from "../viewer/score_points_decoder";
import type { Hemisphere } from "../viewer/sky_dome";
import { sunPathLegend, sunPathObjects, type SunPathWithNorth } from "../viewer/sun_path";
import { sunStudyObjects } from "../viewer/sun_study";
import { squareUnderRay, type ViewBand } from "../viewer/view_band";
import { squareRanges } from "../viewer/view_squares";
import type { SunStudyView } from "../viewer/sun_study";
import { useAppTheme } from "../theme/app_theme";
import { AxisGizmo } from "./AxisGizmo";
import { Compass } from "./Compass";
import { BackdropMenu, type BackdropName, type BackdropRow } from "./BackdropMenu";
import { LayersMenu, type LayersMenuEntry, type LayersMenuPart } from "./LayersMenu";
import { Legend, type LegendContent } from "./Legend";
import { ScaleBar } from "./ScaleBar";
import { useKeyedValue } from "../hooks/use_keyed_value";
import { useSceneLayers } from "./use_scene_layers";
import { rememberedGroundAid, ViewToolbar } from "./ViewToolbar";
import "./overlays.css";

const PANELS_COVERING_VIEW = "[data-covers-view-left], .workspace-panel";
// What the overlays along the bottom (Simulate's legend) keep clear of: the panels, and the popover of a study's settings beside
// them, which the framing does not count (the picture does not move when a popover opens).
const PANELS_COVERING_OVERLAYS = `${PANELS_COVERING_VIEW}, .study-popover`;
/** The CSS variable on the viewer pane: how many pixels of its left side those panels cover (overlays.css, .target-legend). */
export const COVERED_LEFT_VARIABLE = "--viewer-covered-left";

/** How many pixels of *view*'s left side the panels found by *selector* lie over; a panel beside the view, or in its right half, covers nothing. */
function insetOf(view: HTMLElement, selector: string): number {
  const viewRect = view.getBoundingClientRect();
  let inset = 0;
  for (const panel of document.querySelectorAll<HTMLElement>(selector)) {
    if (panel.hidden) continue;
    const rect = panel.getBoundingClientRect();
    if (rect.width === 0 || rect.bottom <= viewRect.top || rect.top >= viewRect.bottom || rect.left > viewRect.left + viewRect.width / 2) continue;
    inset = Math.max(inset, rect.right - viewRect.left);
  }
  return inset;
}

/**
 * How many pixels of *view*'s left side a panel lies over: a floating panel marked data-covers-view-left (Simulate's studies, Inspect's
 * files), or the step panel when a narrow window lays it over the view.
 */
export function leftInsetOf(view: HTMLElement): number {
  return insetOf(view, PANELS_COVERING_VIEW);
}

/**
 * Calls *changed*, at most once a frame, when what the panels cover of *view* may have changed: the view or a panel resized, a panel
 * opened, closed or shown (another workspace). Returns the function that stops watching.
 */
export function watchPanelsCoveringView(view: HTMLElement, changed: () => void): () => void {
  let frame: number | null = null;
  const queue = () => {
    if (frame === null) frame = requestAnimationFrame(() => { frame = null; changed(); });
  };
  // Every browser the app supports has ResizeObserver; the test environment (jsdom) does not, and there only the mutations are watched
  const resizes = typeof ResizeObserver === "function" ? new ResizeObserver(queue) : null;
  const watched = new Set<Element>();
  const watchPanels = () => {
    for (const panel of document.querySelectorAll(PANELS_COVERING_VIEW)) {
      if (watched.has(panel)) continue;
      watched.add(panel);
      resizes?.observe(panel);
    }
  };
  resizes?.observe(view);
  watchPanels();
  const mutations = new MutationObserver(() => { watchPanels(); queue(); });
  mutations.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden"] });
  return () => {
    mutations.disconnect();
    resizes?.disconnect();
    if (frame !== null) cancelAnimationFrame(frame);
  };
}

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

/** What the runs have produced for the view; each is null until its stage has written it. */
export interface ViewerResults {
  scorePoints: ScorePoints | null;
  carving: RunSummary["carving"];
  skyDome: SkyDome | null;
  /** The test surfaces of the criterion shown that the run left out; null when it left none out. */
  skippedSurfaces: SkippedSurfaces | null;
  envelope: THREE.BufferGeometry | null;
  massing: THREE.BufferGeometry | null;
  /** The part of the form FAR asks that lies outside the envelope (Develop); null or absent when there is none. */
  massingOutside?: THREE.BufferGeometry | null;
  /** The modules of the envelope the form leaves unused (Develop); null or absent when there are none. */
  massingRoom?: THREE.BufferGeometry | null;
  /** The floors received from sites short of FAR (Develop); null or absent when there are none. */
  massingReceived?: THREE.BufferGeometry | null;
  /** Which criterion removed each voxel; null with fewer than two criteria on, or until every one has run. */
  carvedByCriterion: CarvedByCriterion | null;
}

export const NO_VIEWER_RESULTS: ViewerResults = { scorePoints: null, carving: null, skyDome: null, skippedSurfaces: null, envelope: null, massing: null, carvedByCriterion: null };

/** What the carved-by-criterion layer and its legend need of a criterion. */
export interface CriterionSwatch {
  id: string;
  name: string;
  colour: string;       // "#RRGGBB"
}

// The surface sets as the criterion in question uses them, which steps/surface_set_drawing.ts works out.
/** How the criterion in question uses a set. "plain": there is no criterion in question. */
export type SetUse = "test_surface" | "view_target" | "unused" | "plain";

export interface SurfaceSetRow {
  file: string;
  /** The name the app shows for the set. */
  name: string;
  use: SetUse;
  shown: boolean;
}

/** A set joined in one of the drawing's geometries, with how many of its triangles are the set's. */
export interface JoinedFile {
  file: string;
  triangles: number;
}

/** The set whose row is pointed at in a list, with its mesh. */
export interface PointedSet {
  file: string;
  geometry: THREE.BufferGeometry;
}

export interface SurfaceSetsDrawing {
  /** The sets, in the order of the sets given. */
  rows: SurfaceSetRow[];
  /** The criterion in question; null when there is none. */
  criterion: { id: string; name: string; colour: string } | null;
  /** The shown test surfaces of the criterion, joined. */
  used: THREE.BufferGeometry | null;
  /** The shown sets the criterion does not use, joined. */
  unused: THREE.BufferGeometry | null;
  /** Every shown set, joined, when there is no criterion in question. */
  plain: THREE.BufferGeometry | null;
  /** The shown view targets of the criterion, in the order of the sets given. */
  targetFiles: string[];
  /** The sets joined in used, unused and plain, in the order they were joined; a set without a mesh is not among them. */
  joinedFiles: { used: JoinedFile[]; unused: JoinedFile[]; plain: JoinedFile[] };
}

/**
 * The targets of the shown Views criterion, drawn in the slot "view_targets", shown and hidden with the Surface sets entry: its *parts*
 * (the meshes of the sets it picks that are ticked, in the criterion's colour) as outlines and, with the criterion's carving, its *shades*
 * (the patches of each target and the share of each still seen), which the Surface sets entry offers to show in their place, as for the
 * features' squares. *criterionId*: the criterion shown, whose choice between the two is kept apart from the others'.
 */
export interface ViewTargets {
  parts: ViewTargetPart[];
  shades?: ViewTargetShade[];
  criterionId: string;
}

/** What Inspect shows: the files as the surface orientation layer draws them, and what the view reports back. */
export interface InspectView {
  files: InspectLayerFile[];
  arrows: boolean;
  /** A click on a surface of a file. */
  onSurfaceClick: (fileName: string, surface: number) => void;
  /** The box to bring into view (local coordinates); a new *request* number moves the camera, the same one does not. */
  frame: { min: Point3; max: Point3; request: number } | null;
}

/**
 * The view features being painted (Inputs shows the Distant features section). *painter* gives the element that draws and works the band in the
 * scene (view_features/use_band_painting.ts) and tells the band to put in the slot "view_features"; *skylineSources* are the layers the
 * band's grey picture shows (the maximum volume, the context, the terrain).
 */
export interface ViewPainting {
  fade: boolean;
  painter: (scene: ViewerScene, skylineSources: readonly (THREE.Object3D | null)[], onBand: (band: THREE.Object3D | null) => void) => ReactNode;
}

/** The view on screen for a picture of the given shape (width over height). */
export type PictureView = (aspect: number) => CameraView;

export interface ViewerPaneProps {
  /** Filled with what gives the view on screen for a picture of the given shape (the project report's), while there is a 3D view. */
  pictureViewRef?: Ref<PictureView>;
  maxVolume: THREE.BufferGeometry | null;
  /** The part of the maximum volume below the base heights: drawn solid, the rest dotted (design/base-height.md). */
  baseVolume?: THREE.BufferGeometry | null;
  /** The project's surface sets, each with how the criterion in question uses it, and the ticked ones joined by use (one row each in Layers). */
  surfaceSets: SurfaceSetsDrawing;
  /** The sets whose rows were ticked or unticked in the layers menu, by file (the pane does not keep which are shown). */
  onSurfaceSetsShownChange?: (files: readonly string[], shown: boolean) => void;
  /** The set whose row is pointed at in a list: drawn in magenta whatever its tick (design/surface-set-hover.md); null when none is. */
  pointedSet?: PointedSet | null;
  /** The site or block whose row is pointed at, drawn in the same magenta (design/site-block-hover.md); null when none is. */
  pointedShape?: THREE.BufferGeometry | null;
  /** The pointer or the focus entered a set's row in the layers menu (its file), or left it (null). */
  onSurfaceSetPointed?: (file: string | null) => void;
  /** The criteria that are on, for the colours and names of the carved-by-criterion layer. */
  criteria?: readonly CriterionSwatch[];
  /** The existing surroundings and the terrain, when the project has them. */
  context?: THREE.BufferGeometry | null;
  terrain?: THREE.BufferGeometry | null;
  /** The sun path of the stored settings; it turns by the North shown since (*northDegrees*), as the compass ring does. */
  sunPath: SunPathWithNorth | null;
  /**
   * Where the sun path and the sky dome are drawn, and the compass ring lies: around the maximum volume and the test surfaces
   * together (R2 2).
   */
  hemisphere: Hemisphere | null;
  maxVolumeAppearance: MaxVolumeAppearance;
  /** The layers the open step shows; a change of step brings these back. */
  shownByDefault: readonly LayerName[];
  northDegrees: number;
  /** Changing this number frames everything visible (the inputs changed). */
  framingRequest: number;
  /** Shown in the middle of the view, over the grid (the empty state of UX 11). */
  centreContent: ReactNode;
  results?: ViewerResults;
  /** The local origin the score points are placed in, as the meshes are. */
  localOrigin?: Point3;
  /** Result layers drawn dimmed: out of date, or waiting for the run under way. */
  dimmedLayers?: readonly LayerName[];
  /** Result layers listed in the layers menu without data: the last run stopped before their stage. */
  missingLayers?: readonly LayerName[];
  /** What the layers menu says under a missing layer, where it is not the run stopping before its stage (Simulate's sky dome). */
  missingLayerNotes?: Partial<Record<LayerName, string>>;
  /** How far the run under way is, 0 to 1; null without a run. */
  runProgress?: number | null;
  /**
   * Whether the sky dome shown is the analysis' (Envelope), whose choice to hide it is remembered on this computer and applies; false
   * for Simulate's study dome, which neither reads nor writes that choice. Absent: true.
   */
  skyDomeChoiceRemembered?: boolean;
  /** The legend says what the massing's parts are (Develop): this form, the room left, the floors cut by the envelope. */
  massingLegend?: boolean;
  /** Shown over the view (the run report). A function is given the viewport theme (Simulate's legend colours follow it). */
  overlayContent?: ReactNode | ((theme: ViewportTheme) => ReactNode);
  /** The mode the form shows. */
  mode?: string | null;
  /** The analysis (preprocessing) is current: it was made in the mode the form shows. */
  analysisCurrent?: boolean;
  /** The sky dome legend's title for a dome that is not Design's (Simulate's study dome); Design's names the mode it was made in. */
  skyDomeTitle?: string;
  /** The base image's plane (workspace/use_base_image.ts makes, places and fades it); null: none. */
  baseImage?: THREE.Object3D | null;
  /** Where the base image lies: its plane is moved in place, so a new alignment draws the view again. */
  baseImageAlignment?: Alignment | null;
  /** The base image's opacity, 0 to 1, and the Layers menu's slider changing it; absent: 1 and nothing to change. */
  baseImageOpacity?: number;
  onBaseImageOpacityChange?: (opacity: number) => void;
  /** The study Simulate shows, drawn as the study_values layer (dimmed when out of date); null for none. */
  study?: StudyView | null;
  /** The study selected in Simulate is out of date: the stamp shows, whether or not its values are drawn. */
  studyOutOfDate?: boolean;
  /** On the Out of date stamp, under its line: the run that brings the results up to date (Envelope only); null for none. */
  stampAction?: ReactNode;
  /** The line of the Out of date stamp: what brings the result up to date. */
  outOfDateNote?: string;
  /** The envelope is drawn see-through even without the building massing (Simulate's envelope). */
  envelopeSeeThrough?: boolean;
  /** Inspect: while set, the test surfaces are hidden and the surface orientation layer is shown in their place. */
  inspect?: InspectView | null;
  /** The sun tool: the sun path, the sun and its shadows; null: none. */
  sunStudy?: SunStudyView | null;
  /** The sun tool's button in the toolbar and, while open, its panel under it; null: no sun tool (no project open). */
  sunTool?: { open: boolean; onToggle: () => void; panel: ReactNode } | null;
  /**
   * The features drawn on the band round the model (the layer "View features"): those the shown Views criterion picks or, for the
   * other modes and in Simulate, those ticked "Blocks sun and sky"; the pane draws the band whenever it has squares, and the workspace
   * decides what it holds (useViewBand). The one active in the Distant features section, if it is open, drawn stronger, and the project's other features
   * (*unpicked*) at about a third of the strength; null: none. With the criterion's carving,
   * also the features of its run with their squares (*runFeatures*) and the share of each square still seen (*shades*, keyed
   * "column,row"; null: no test point sees it on an empty site): the layers menu then offers to show those in place of the features.
   * *criterionId*: the criterion shown, whose choice between the two is kept apart from the others'. *startsHidden*: the layer is
   * listed switched off until the user switches it on (the ticked features in Develop and Inspect). *ofObstacles*: the band of the
   * features that block sun and sky, its fainter features (*unpicked*) those that do not, as the pointer says.
   */
  viewBand?: { features: BandFeature[]; unpicked?: BandFeature[]; band: ViewBand; activeId?: number; runFeatures?: BandFeature[];
               shades?: Map<string, number | null>; criterionId?: string; startsHidden?: boolean; ofObstacles?: boolean } | null;
  /**
   * Set while there is no band but the project has painted features whose band is built on request (useViewBand): Backdrop's Distant
   * features row can then be ticked, which calls it; null: no band to ask for.
   */
  requestViewBand?: (() => void) | null;
  /** Why no band of distant features is drawn although some are painted; null or absent: none are painted, which the row says. */
  viewBandNote?: string | null;
  /** The targets of the shown Views criterion; null: none. */
  viewTargets?: ViewTargets | null;
  /** A tool drawn over the view that needs the scene (drawing and editing sites, sites/SiteEditor.tsx); null: none. */
  sceneTool?: ((scene: ViewerScene) => ReactNode) | null;
  /**
   * The test surfaces of one criterion cut at an elevation (local coordinates, m): in its colour at and above, grey below, for a view
   * criterion that counts its test points from a height; applied while that criterion is the one in question; null: none cut.
   */
  testSurfacesCut?: { groupId: string; z: number } | null;
  /**
   * The view features being painted (Inputs shows the Distant features section): the band is drawn with its grid and grey picture whatever the mode
   * (by the painter), its Layers row shown and locked, without Still seen; the sky dome and the sun path, which stand on the band's
   * circle, hidden and locked; the context and the terrain dimmed while *fade*. The choices of the Layers menu are kept, and come back
   * when the painting ends. Null or absent: not painting.
   */
  painting?: ViewPainting | null;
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
/** The layers of the toolbar's Backdrop, in its order (design/backdrop-menu.md). */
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
    const coverOverlays = () => pane.style.setProperty(COVERED_LEFT_VARIABLE, `${Math.round(insetOf(container.current!, PANELS_COVERING_OVERLAYS))}px`);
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
  // The ticked sets in one layer (design/geometry-visibility.md, "How a set is drawn"): the test surfaces of the criterion in question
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
  // With a base volume (design/base-height.md) it is shown where the maximum volume is, under the maximum volume's dotted edges: without
  // them nothing marks the max height, and the base volume reads as the whole site (user, 2026-12-17)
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
  // The base image, the sky dome and the distant features are in the toolbar's Backdrop (design/backdrop-menu.md), not in the Layers menu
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
