// The 3D view of the window "View features": a second ViewerScene, made when the window opens and disposed when it closes. It shows the
// maximum volume, the test surfaces of every criterion (the features belong to the project), the context and the terrain drawn faint, and
// the band round the eye: a wall with the features' squares where their sight lines meet it. Near the direction under the pointer the band
// also shows, lightly, its grid, its horizon line and a grey picture of what the eye in the middle of the maximum volume sees
// (viewer/skyline.ts), drawn again only when the eye or the geometry changes, and not shown while the eye is inside a building. The compass
// ring on the ground, a compass as in the main view in a corner, and the eye height (saved with the features when its field is
// left; while none is saved, the workspace's default). The chosen tool is worked here (PaintTools.tsx): the square under the pointer is
// marked with its sight line, and the line under the view names it. An active feature with "starts at" has a dashed line where its ground
// starts. "Look from a test surface": while armed, a click on a test surface gives the point (1 m out along its normal) the grey picture,
// the building check and the "meets the ground" text use in place of the eye, and a dot marks it; the band, its squares and the camera
// stay as they are, and the point is the window's to keep or forget. Without a maximum volume, or without WebGL, a plain line. The camera
// frames the band when the view opens and when the band's place or size changes.
import { useEffect, useEffectEvent, useId, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { formatNumber } from "../format_numbers";
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import { useKeyedValue } from "../hooks/use_keyed_value";
import { messages } from "../messages";
import { useAppTheme } from "../theme/app_theme";
import { contextLayer, maxVolumeLayer, terrainLayer, testSurfacesLayer, viewBandLayer, viewLookFromLayer, viewPointerLayer, viewStrokeLayer, type BandFeature } from "../viewer/layers";
import { layerHooks } from "../viewer/layer_hooks";
import type { Bounds3, Point3 } from "../viewer/local_origin";
import { ViewerScene } from "../viewer/scene";
import type { PointerRay } from "../viewer/scene";
import { eyeIsEnclosed, eyeOf } from "../viewer/skyline";
import type { Hemisphere } from "../viewer/sky_dome";
import { exitOf, viewBandOf, type ViewBand } from "../viewer/view_band";
import { GRID, squareRanges, type Square } from "../viewer/view_squares";
import { Compass } from "../viewer_overlays/Compass";
import { useSceneLayers } from "../viewer_overlays/use_scene_layers";
import { browserHasWebGl } from "../viewer_overlays/ViewerPane";
import { groundDistanceM, groundStartAltitudeDeg, type Stroke, type Tool } from "./painting";
import { usePainting } from "./PaintTools";
import "./view_features.css";

/** The geometry the workspace holds, in local coordinates; each layer of the window draws its own copy. */
export interface ViewportGeometry {
  maxVolume: THREE.BufferGeometry | null;
  /** The test surfaces of every criterion, joined. */
  testSurfaces: THREE.BufferGeometry | null;
  context: THREE.BufferGeometry | null;
  terrain: THREE.BufferGeometry | null;
}

interface ViewFeaturesViewportProps {
  geometry: ViewportGeometry;
  /** North, degrees. */
  north: number;
  /** The scene's hemisphere, as the main view's: the band's radius follows it. */
  hemisphere: Hemisphere | null;
  features: readonly BandFeature[];
  activeId: number | null;
  /** Metres above the base of the maximum volume; null: *defaultEyeHeightM*. */
  eyeHeightM: number | null;
  /** The eye's height while none is saved (skyline.ts, defaultEyeHeightM), the same as the main view's band. */
  defaultEyeHeightM: number;
  /** A height typed in the field, once it is left; null when it is emptied (back to the default). */
  onEyeHeight: (metres: number | null) => void;
  /** The eye height cannot be changed yet (the features have not loaded). */
  eyeHeightDisabled?: boolean;
  /** The tool the left button works; absent: Look around. */
  tool?: Tool;
  /** The stroke in progress, drawn over the band (which shows *features* as saved); null for none. */
  draft?: Stroke | null;
  /** A stroke's squares so far at every change, null when it is given up; and the stroke once released. */
  onDraft?: (stroke: Stroke | null) => void;
  onStroke?: (stroke: Stroke) => void;
  /** The height of the active feature's ground in the scene's coordinates; null: the base of the maximum volume. */
  groundLevelZ?: number | null;
  /** The active feature's "starts at" (m); null: none. */
  startsAtM?: number | null;
  /** The point the grey picture, the sight lines and the ground distances are seen from in place of the eye; null: the eye. */
  lookFrom?: Point3 | null;
  /** The next click on a test surface gives the point. */
  armed?: boolean;
  /** The point a click on a test surface gave. */
  onLookFrom?: (point: Point3) => void;
}

/** How far in front of a test surface the point looked from stands (m). */
const LOOK_FROM_OFFSET_M = 1;
const MARKER_SHARE = 0.012;            // of the band's radius

const ALL_TEST_SURFACES = "all";
const BAND_FIRST = 10;

function boundsOfGeometry(geometry: THREE.BufferGeometry | null): Bounds3 | null {
  if (geometry === null) return null;
  geometry.computeBoundingBox();
  const box = geometry.boundingBox!;
  return box.isEmpty() ? null : [box.min.toArray(), box.max.toArray()];
}

export function ViewFeaturesViewport(props: ViewFeaturesViewportProps) {
  const bounds = useMemo(() => boundsOfGeometry(props.geometry.maxVolume), [props.geometry.maxVolume]);
  if (bounds === null) return <p className="view-features-view-line" role="status">{messages.viewFeaturesNeedMaxVolume}</p>;
  return <BandView {...props} bounds={bounds} />;
}

const NO_STROKES = () => {};
const NO_POINT = () => {};

function BandView({ geometry, north, hemisphere, features, activeId, eyeHeightM, defaultEyeHeightM, onEyeHeight, eyeHeightDisabled = false, bounds, tool = "look", draft = null, onDraft = NO_STROKES,
                    onStroke = NO_STROKES, groundLevelZ = null, startsAtM = null, lookFrom = null, armed = false,
                    onLookFrom = NO_POINT }: ViewFeaturesViewportProps & { bounds: Bounds3 }) {
  const container = useRef<HTMLDivElement>(null);
  const [hasWebGl] = useState(browserHasWebGl);
  const [scene, setScene] = useState<ViewerScene | null>(null);
  const [sceneFailed, setSceneFailed] = useState(false);
  const [yawDegrees, setYawDegrees] = useState(0);
  const theme = useAppTheme();

  useEffect(() => {
    if (!hasWebGl) return;
    let viewer: ViewerScene;
    try {
      viewer = new ViewerScene(container.current!);
    } catch (error) {
      console.error(error);       // a fault of the scene, not a missing WebGL: the list and By numbers go on working
      // eslint-disable-next-line react-hooks/set-state-in-effect -- only trying to make the scene tells that it cannot start
      setSceneFailed(true);
      return;
    }
    const stopListening = viewer.onCameraChange((camera) => setYawDegrees(camera.yawDegrees));
    setScene(viewer);
    return () => {
      stopListening();
      viewer.dispose();           // frees its WebGL context
      setScene(null);
    };
  }, [hasWebGl]);
  useEffect(() => scene?.setViewportTheme(theme), [scene, theme]);
  useEffect(() => scene?.setNorth(north), [scene, north]);
  // The window's own ground aid, whatever the main view shows: the compass ring, which reads with a band of bearings (its place below)
  useEffect(() => scene?.setGroundAid("compass_ring"), [scene]);

  // Each layer draws a copy of the geometry: the scene disposes a layer's objects when it is replaced.
  const { maxVolume, testSurfaces, context, terrain } = geometry;
  const maxVolumeObject = useMemo(() => scene && maxVolume && maxVolumeLayer(maxVolume.clone(), "solid"), [scene, maxVolume]);
  const testSurfacesObject = useMemo(() => scene && testSurfaces && testSurfacesLayer([{ name: ALL_TEST_SURFACES, colour: null, geometry: testSurfaces.clone() }]),
                                     [scene, testSurfaces]);
  const contextObject = useMemo(() => scene && context && contextLayer(context.clone()), [scene, context]);
  const terrainObject = useMemo(() => scene && terrain && terrainLayer(terrain.clone()), [scene, terrain]);
  useSceneLayers(scene, [
    { name: "max_volume", object: maxVolumeObject, visible: true, dimmed: false },
    { name: "test_surfaces", object: testSurfacesObject, visible: true, dimmed: false },
    { name: "context", object: contextObject, visible: true, dimmed: true },          // faint: the band behind them stays readable
    { name: "terrain", object: terrainObject, visible: true, dimmed: true },
  ]);

  const eyePoint = eyeOf(bounds, eyeHeightM ?? defaultEyeHeightM);
  const eye = useKeyedValue(eyePoint, eyePoint.join(","));
  const band = useMemo(() => hemisphere && viewBandOf(hemisphere, eye), [hemisphere, eye]);
  // Once the layers above are in the scene (effects run in order): the skyline of the eye, made again for a new eye or new geometry only.
  // The scene owns it, frees the one before, and frees the last when it is disposed. Then the band that reads it, made again when a square
  // changes too, so a skyline replaced is replaced in the band in the same commit, before a frame is drawn.
  // Looking from a point: the band stays round the eye, and the band already in the scene takes the new picture in place.
  const viewpointPoint = lookFrom ?? eye;
  const viewpoint = useKeyedValue(viewpointPoint, viewpointPoint.join(","));
  // The grey picture the band shows: the skyline, or none while the eye (or the point) is inside a building, where it is one grey patch
  // of the building's inside (the line under the view says so then).
  const picture = useRef<THREE.CubeTexture | null>(null);
  const shownBand = useRef<THREE.Object3D | null>(null);
  const enclosed = useMemo(() => eyeIsEnclosed(contextObject, viewpoint), [contextObject, viewpoint]);
  useEffect(() => {
    if (scene === null) return;
    const skyline = scene.renderSkyline(viewpoint);
    picture.current = enclosed ? null : skyline;
    if (shownBand.current !== null) layerHooks(shownBand.current).setSkyline?.(picture.current);
  }, [scene, viewpoint, enclosed, maxVolumeObject, contextObject, terrainObject]);
  // The eye's height above the active feature's ground: where the feature's ground starts on the band (the band is the eye's, not the point's)
  const eyeAboveLevel = eye[2] - (groundLevelZ ?? bounds[0][2]);
  const groundStartDeg = startsAtM === null || eyeAboveLevel <= 0 ? undefined : groundStartAltitudeDeg(eyeAboveLevel, startsAtM);
  // The pointer's last ray: a band made again (another eye, another square) works out from it where the pointer points on that band
  const lastRay = useRef<PointerRay | null>(null);
  useEffect(() => {
    if (scene === null) return;
    const bandObject = band && viewBandLayer(features, band, north, { spotlight: true, activeId: activeId ?? undefined, skyline: picture.current, groundStartDeg });
    // The band is the farthest thing in the view: it is drawn before the faint surroundings, which then show over it and do not hide it
    // (they are drawn see-through but still write depth, and three.js cannot sort them by distance: every layer stands at the origin).
    bandObject?.traverse((object) => { object.renderOrder -= BAND_FIRST; });
    if (bandObject !== null && band !== null) pointBand(scene, bandObject, band, lastRay.current);
    shownBand.current = bandObject;
    scene.setLayer("view_features", bandObject);
  }, [scene, band, features, north, activeId, groundStartDeg, maxVolumeObject, contextObject, terrainObject]);
  // The grid and the grey picture follow the pointer by uniforms only: the band is not made again. The scene tells the ray as the
  // pointer moves and as the camera moves under it, and draws a frame after; leaving the view draws none, so that one asks for it.
  const pointAt = useEffectEvent((ray: PointerRay | null) => {
    lastRay.current = ray;
    if (scene !== null && shownBand.current !== null && band !== null) pointBand(scene, shownBand.current, band, ray);
    if (ray === null) scene?.redraw();
  });
  useEffect(() => scene?.onPointerRay((ray) => pointAt(ray)), [scene]);
  // The whole cylinder fills the view, from the ground (or the wall's bottom, when higher) up to 25 degrees, the model in the middle:
  // when the view opens and when the band's place or size changes (the eye's height does not change it).
  const framedBand = useKeyedValue(band, band === null ? "" : `${band.eye[0]},${band.eye[1]},${band.groundZ},${band.radius}`);
  // The compass ring is the wall's foot line: round the eye in plan, on the ground, at the band's radius (the main view's ring is its own)
  useEffect(() => scene?.setSceneHemisphere(framedBand && { centre: [framedBand.eye[0], framedBand.eye[1], framedBand.groundZ], radius: framedBand.radius }),
            [scene, framedBand]);
  useEffect(() => {
    if (framedBand !== null) scene?.frameBand(framedBand);
  }, [scene, framedBand]);
  // The stroke over the band: the squares it gives the active feature, or those it takes from the features that hold them
  useEffect(() => {
    if (scene === null) return;
    const active = features.find((feature) => feature.id === activeId);
    let strokeObject: THREE.Object3D | null = null;
    if (draft !== null && band !== null && active !== undefined) {
      const held = new Map(features.flatMap((feature) => feature.squares.map(([column, row]) => [`${column},${row}`, feature.id] as const)));
      const holder = ([column, row]: Square) => held.get(`${column},${row}`);
      strokeObject = viewStrokeLayer(band, north, draft.clears ? { added: [], colour: active.colour, taken: draft.squares.filter((square) => holder(square) !== undefined) }
        : { added: draft.squares.filter((square) => holder(square) !== active.id), colour: active.colour, taken: [] });
      strokeObject.traverse((object) => { object.renderOrder -= BAND_FIRST - 1; });      // over the band, under the faint surroundings
    }
    scene.setLayer("view_stroke", strokeObject);
  }, [scene, draft, band, north, features, activeId]);
  const { hovered, problem } = usePainting(scene, { tool, band, north, eye: viewpoint, onDraft, onStroke });
  useEffect(() => {
    scene?.setLayer("view_pointer", hovered === null || band === null ? null : viewPointerLayer(band, north, hovered));
  }, [scene, hovered, band, north]);
  // The click that gives the point: the place clicked moved out along the surface's normal, turned to the side the click came from
  const giveLookFrom = useEffectEvent((point: Point3) => onLookFrom(point));
  useEffect(() => {
    if (scene === null || !armed) return;
    return scene.onLayerClick("test_surfaces", (hit) => {
      if (hit.face == null) return;
      const normal = hit.face.normal.clone().transformDirection(hit.object.matrixWorld);
      const camera = new THREE.Vector3(...scene.cameraPosition());
      if (normal.dot(camera.sub(hit.point)) < 0) normal.negate();
      giveLookFrom(hit.point.clone().addScaledVector(normal, LOOK_FROM_OFFSET_M).toArray());
    });
  }, [scene, armed]);
  useEffect(() => {
    scene?.setLayer("view_look_from", lookFrom === null || band === null ? null : viewLookFromLayer(lookFrom, band.radius * MARKER_SHARE));
  }, [scene, lookFrom, band]);

  if (!hasWebGl || sceneFailed) return <p className="view-features-view-line" role="status">{messages.viewFeaturesNeedWebGl}</p>;
  return (
    <div className="view-features-view">
      <div className="view-features-viewport">
        <div ref={container} className="viewer-canvas" />
        <Compass yawDegrees={yawDegrees} northDegrees={north} theme={theme} onViewTop={() => scene?.viewTop()} />
      </div>
      <EyeHeightField top={bounds[1][2] - bounds[0][2]} eyeHeightM={eyeHeightM} defaultEyeHeightM={defaultEyeHeightM} onEyeHeight={onEyeHeight}
                      disabled={eyeHeightDisabled || lookFrom !== null} />
      {problem !== null ? <p className="view-features-view-warning" role="status">{problem}</p>
        : hovered !== null ? <p className="view-features-view-pointer">{pointerLine(hovered, features, viewpoint[2] - (groundLevelZ ?? bounds[0][2]))}</p>
        : (
          <p className={enclosed ? "view-features-view-warning" : "view-features-view-note"} role={enclosed ? "status" : undefined}>
            {enclosed ? (lookFrom === null ? messages.viewFeaturesEyeInBuilding : messages.viewFeaturesPointInBuilding)
              : armed ? messages.viewFeaturesLookFromArmedNote : lookFrom === null ? messages.viewFeaturesSkylineNote : messages.viewFeaturesLookFromNote}
          </p>
        )}
    </div>
  );
}

/**
 * Tells the band on screen (*bandObject*, made for *band*) where *ray* leaves it, as the direction from the eye (null without a ray or
 * when it leaves nowhere on the band), and how many pixels across a square is on screen there: the width of 2 degrees of bearing round
 * the wall at that place, as *scene*'s camera shows it.
 */
function pointBand(scene: ViewerScene, bandObject: THREE.Object3D, band: ViewBand, ray: PointerRay | null): void {
  const hooks = layerHooks(bandObject);
  const exit = ray === null ? null : exitOf(band, ray.origin, ray.direction);
  hooks.setPointer?.(exit === null ? null : [exit[0] - band.eye[0], exit[1] - band.eye[1], exit[2] - band.eye[2]]);
  if (exit === null) return;
  const turn = (GRID.squareDeg * Math.PI) / 180;
  const [x, y] = [exit[0] - band.eye[0], exit[1] - band.eye[1]];
  const beside: Point3 = [band.eye[0] + x * Math.cos(turn) + y * Math.sin(turn), band.eye[1] - x * Math.sin(turn) + y * Math.cos(turn), exit[2]];
  const [here, there] = [scene.toScreen(exit), scene.toScreen(beside)];
  if (here !== null && there !== null) hooks.setSquarePixels?.(Math.hypot(there[0] - here[0], there[1] - here[1]));
}

/** The square under the pointer, its feature, and below the horizon where a sight line in its middle meets the ground *eyeAboveLevel* under the eye. */
function pointerLine(square: Square, features: readonly BandFeature[], eyeAboveLevel: number): string {
  const { bearing, altitude } = squareRanges(square);
  const owner = features.find((feature) => feature.squares.some(([column, row]) => column === square[0] && row === square[1]));
  const named = messages.viewFeaturesUnderPointer(bearing[0], bearing[1], altitude[0], altitude[1], owner?.name ?? null);
  const distance = groundDistanceM(eyeAboveLevel, (altitude[0] + altitude[1]) / 2);
  return distance === null ? named : `${named} ${messages.viewFeaturesMeetsGround(formatNumber(distance, messages.units.metres))}`;
}

const metresText = (metres: number) => String(Math.round(metres * 100) / 100);

/** The eye's height above the base of the maximum volume: the default while none is stored (shown, not saved); saved when left. */
function EyeHeightField({ top, eyeHeightM, defaultEyeHeightM, onEyeHeight, disabled }: {
  top: number; eyeHeightM: number | null; defaultEyeHeightM: number; onEyeHeight: (metres: number | null) => void; disabled: boolean;
}) {
  const shown = metresText(eyeHeightM ?? defaultEyeHeightM);
  const [draft, setDraft] = useState(shown);
  const [problem, setProblem] = useState<string | null>(null);
  const problemId = useId();
  useChangedDuringRender(shown, () => { setDraft(shown); setProblem(null); });
  const leave = () => {
    const text = draft.trim();
    if (text === shown) return setProblem(null);
    if (text === "") {
      setDraft(shown);
      if (eyeHeightM !== null) onEyeHeight(null);
      return setProblem(null);
    }
    const metres = Number(text.replace(",", "."));
    if (!Number.isFinite(metres)) return setProblem(messages.viewFeatureNotNumber);
    if (metres < 0 || metres > top) return setProblem(messages.viewFeaturesEyeHeightOutOfRange(metresText(top)));
    setProblem(null);
    onEyeHeight(metres);
  };
  return (
    <div className="view-features-eye">
      <label className="feature-field-label">
        <span>{messages.viewFeaturesEyeHeight}</span>
        <input className="setting-number" value={draft} inputMode="decimal" disabled={disabled} aria-label={messages.viewFeaturesEyeHeight} title={messages.viewFeaturesEyeHeightHelp}
               aria-invalid={problem !== null || undefined} aria-describedby={problem === null ? undefined : problemId}
               onChange={(event) => { setDraft(event.target.value); setProblem(null); }} onBlur={leave}
               onKeyDown={(event) => { if (event.key === "Enter") event.currentTarget.blur(); }} />
      </label>
      {problem !== null && <p id={problemId} className="setting-error" role="alert">{problem}</p>}
    </div>
  );
}
