// The 3D view of the window "View features": a second ViewerScene, made when the window opens and disposed when it closes.
//
// What it shows: the maximum volume, the test surfaces of every criterion (the features belong to the project), the context and the
// terrain drawn faint, the base image where and as faint as the main view shows it (while its layer is on there), and the band round
// the eye. The band is a wall with the features' squares where their sight lines meet it,
// standing on the compass ring of the scene hemisphere the workspace gives, as in the main view. A compass as in the main view sits in a
// corner. Without a maximum volume, or without WebGL, a plain line instead.
//
// Aids near the pointer: around the direction under the pointer the band shows, lightly, its grid, its horizon line and a grey picture
// of what the eye in the middle of the site sees (viewer/skyline.ts). The picture is drawn again only when the eye or the geometry
// changes, and is not shown while the eye is inside a building. With *belowHorizon* off, the wall, its aids and the tools start at the
// horizon.
//
// The tools: the chosen tool is worked here (PaintTools.tsx). The square under the pointer is marked with its sight line, and the line
// under the view names it, or says what the last stroke left to other features until the pointer next moves over the wall.
//
// Under the view: the eye height (saved with the features when its field is left; while none is saved, the workspace's default), with a
// line that says it is only for this drawing.
//
// The camera frames the band when the view opens and when the band's place or size changes (not when *belowHorizon* changes).
import { useEffect, useEffectEvent, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { formatNumber } from "../format_numbers";
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import { useKeyedValue } from "../hooks/use_keyed_value";
import { messages } from "../messages";
import { useAppTheme } from "../theme/app_theme";
import { baseImageLayer, placeBaseImage, setBaseImageOpacity, type BaseImagePicture } from "../viewer/base_image_layer";
import { contextLayer, maxVolumeLayer, terrainLayer, testSurfacesLayer, viewBandLayer, viewPointerLayer, viewStrokeLayer, type BandFeature } from "../viewer/layers";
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
import { groundDistanceM, type Stroke, type Tool } from "./painting";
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
  /** The scene's hemisphere, as the main view's: the band stands on its rim, the compass ring; null without a maximum volume. */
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
  /** The height of the lowest ground of the model in the scene's coordinates, which a sight line under the pointer is measured to; null: the base of the maximum volume. */
  groundLevelZ?: number | null;
  /** What the last stroke or Fill left to other features, said under the view in place of the square under the pointer; null: nothing. */
  note?: string | null;
  /** The pointer moved over another square of the wall: the note has been read. */
  onPointerOverWall?: () => void;
  /** Whether the wall reaches below the horizon; off, it starts at the horizon and no tool reaches a square under it. Absent: on. */
  belowHorizon?: boolean;
  /** The base image as the main view shows it; null or absent: none (no image, or its layer hidden in the main view). */
  baseImage?: BaseImagePicture | null;
}

const ALL_TEST_SURFACES = "all";
const BAND_FIRST = 10;

export function boundsOfGeometry(geometry: THREE.BufferGeometry | null): Bounds3 | null {
  if (geometry === null) return null;
  geometry.computeBoundingBox();
  const box = geometry.boundingBox!;
  return box.isEmpty() ? null : [box.min.toArray(), box.max.toArray()];
}

export function ViewFeaturesViewport(props: ViewFeaturesViewportProps) {
  const bounds = useMemo(() => boundsOfGeometry(props.geometry.maxVolume), [props.geometry.maxVolume]);
  // The hemisphere is null only without a maximum volume and test surfaces: the same line
  if (bounds === null || props.hemisphere === null) return <p className="view-features-view-line" role="status">{messages.viewFeaturesNeedMaxVolume}</p>;
  return <BandView {...props} bounds={bounds} hemisphere={props.hemisphere} />;
}

const NO_STROKES = () => {};

function BandView({ geometry, north, hemisphere, features, activeId, eyeHeightM, defaultEyeHeightM, onEyeHeight, eyeHeightDisabled = false, bounds, tool = "look", draft = null, onDraft = NO_STROKES,
                    onStroke = NO_STROKES, groundLevelZ = null, note = null, onPointerOverWall = NO_STROKES, belowHorizon = true, baseImage = null }: ViewFeaturesViewportProps & { bounds: Bounds3; hemisphere: Hemisphere }) {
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
  // The base image: a plane of this scene's own, since each WebGL renderer holds its own copy of a texture, made again only for another
  // bitmap. It is placed and faded before the next frame as the main view's plane, and a frame is asked for, since nothing else in this
  // view changes when only the image moves.
  const baseImageBitmap = baseImage?.bitmap ?? null;
  const baseImageObject = useMemo(() => scene && baseImageBitmap && baseImageLayer(baseImageBitmap), [scene, baseImageBitmap]);
  const baseImageAlignment = baseImage?.alignment ?? null;
  const baseImageSize = baseImage?.size ?? null;
  const baseImageOpacity = baseImage?.opacity ?? 1;
  const [originX, originY, originZ] = baseImage?.origin ?? [0, 0, 0];
  useLayoutEffect(() => {
    if (baseImageObject === null || baseImageAlignment === null || baseImageSize === null) return;
    placeBaseImage(baseImageObject, baseImageAlignment, baseImageSize, [originX, originY, originZ]);
    setBaseImageOpacity(baseImageObject, baseImageOpacity);
    scene?.redraw();
  }, [scene, baseImageObject, baseImageAlignment, baseImageSize, baseImageOpacity, originX, originY, originZ]);
  useSceneLayers(scene, [
    { name: "max_volume", object: maxVolumeObject, visible: true, dimmed: false },
    { name: "test_surfaces", object: testSurfacesObject, visible: true, dimmed: false },
    { name: "context", object: contextObject, visible: true, dimmed: true },          // faint: the band behind them stays readable
    { name: "terrain", object: terrainObject, visible: true, dimmed: true },
    { name: "base_image", object: baseImageObject, visible: true, dimmed: false },   // as faint as its opacity in the main view
  ]);

  const eyePoint = eyeOf(hemisphere, bounds, eyeHeightM ?? defaultEyeHeightM);
  const eye = useKeyedValue(eyePoint, eyePoint.join(","));
  const band = useMemo(() => viewBandOf(hemisphere, eye[2], belowHorizon ? GRID.bottomDeg : 0), [hemisphere, eye, belowHorizon]);
  // Once the layers above are in the scene (effects run in order): the skyline of the eye, made again for a new eye or new geometry only.
  // The scene owns it, frees the one before, and frees the last when it is disposed. Then the band that reads it, made again when a square
  // changes too, so a skyline replaced is replaced in the band in the same commit, before a frame is drawn.
  // The grey picture the band shows: the skyline, or none while the eye is inside a building, where it is one grey patch of the
  // building's inside (the line under the view says so then).
  const picture = useRef<THREE.CubeTexture | null>(null);
  const shownBand = useRef<THREE.Object3D | null>(null);
  const enclosed = useMemo(() => eyeIsEnclosed(contextObject, eye), [contextObject, eye]);
  useEffect(() => {
    if (scene === null) return;
    const skyline = scene.renderSkyline(eye);
    picture.current = enclosed ? null : skyline;
    if (shownBand.current !== null) layerHooks(shownBand.current).setSkyline?.(picture.current);
  }, [scene, eye, enclosed, maxVolumeObject, contextObject, terrainObject]);
  // The pointer's last ray: a band made again (another eye, another square) works out from it where the pointer points on that band
  const lastRay = useRef<PointerRay | null>(null);
  useEffect(() => {
    if (scene === null) return;
    const bandObject = viewBandLayer(features, band, north, { spotlight: true, activeId: activeId ?? undefined, skyline: picture.current });
    // The band is the farthest thing in the view: it is drawn before the faint surroundings, which then show over it and do not hide it
    // (they are drawn see-through but still write depth, and three.js cannot sort them by distance: every layer stands at the origin).
    bandObject.traverse((object) => { object.renderOrder -= BAND_FIRST; });
    pointBand(scene, bandObject, band, lastRay.current);
    shownBand.current = bandObject;
    scene.setLayer("view_features", bandObject);
  }, [scene, band, features, north, activeId, maxVolumeObject, contextObject, terrainObject]);
  // The grid and the grey picture follow the pointer by uniforms only: the band is not made again. The scene tells the ray as the
  // pointer moves and as the camera moves under it, and draws a frame after; leaving the view draws none, so that one asks for it.
  const pointAt = useEffectEvent((ray: PointerRay | null) => {
    lastRay.current = ray;
    if (scene !== null && shownBand.current !== null) pointBand(scene, shownBand.current, band, ray);
    if (ray === null) scene?.redraw();
  });
  useEffect(() => scene?.onPointerRay((ray) => pointAt(ray)), [scene]);
  // The whole cylinder fills the view, from the ground (or the wall's bottom, when higher) up to 25 degrees, the model in the middle:
  // when the view opens and when the band's place or size changes (the eye's height does not change it).
  const framedBand = useKeyedValue(band, `${band.eye[0]},${band.eye[1]},${band.groundZ},${band.radius}`);
  // The compass ring of the scene hemisphere, as in the main view: the wall's foot line
  useEffect(() => scene?.setSceneHemisphere(hemisphere), [scene, hemisphere]);
  useEffect(() => scene?.frameBand(framedBand), [scene, framedBand]);
  // The stroke over the band: what it will really do, the free squares it gives the active feature or the active feature's squares it takes
  useEffect(() => {
    if (scene === null) return;
    const active = features.find((feature) => feature.id === activeId);
    let strokeObject: THREE.Object3D | null = null;
    if (draft !== null && active !== undefined) {
      const held = new Map(features.flatMap((feature) => feature.squares.map(([column, row]) => [`${column},${row}`, feature.id] as const)));
      const holder = ([column, row]: Square) => held.get(`${column},${row}`);
      strokeObject = viewStrokeLayer(band, north, draft.clears ? { added: [], colour: active.colour, taken: draft.squares.filter((square) => holder(square) === active.id) }
        : { added: draft.squares.filter((square) => holder(square) === undefined), colour: active.colour, taken: [] });
      strokeObject.traverse((object) => { object.renderOrder -= BAND_FIRST - 1; });      // over the band, under the faint surroundings
    }
    scene.setLayer("view_stroke", strokeObject);
  }, [scene, draft, band, north, features, activeId]);
  const { hovered, problem } = usePainting(scene, { tool, band, north, eye, onDraft, onStroke });
  const pointerOverWall = useEffectEvent(() => onPointerOverWall());
  useEffect(() => {
    if (hovered !== null) pointerOverWall();
  }, [hovered]);
  useEffect(() => {
    scene?.setLayer("view_pointer", hovered === null ? null : viewPointerLayer(band, north, hovered));
  }, [scene, hovered, band, north]);

  if (!hasWebGl || sceneFailed) return <p className="view-features-view-line" role="status">{messages.viewFeaturesNeedWebGl}</p>;
  return (
    <div className="view-features-view">
      <div className="view-features-viewport">
        <div ref={container} className="viewer-canvas" />
        <Compass yawDegrees={yawDegrees} northDegrees={north} theme={theme} onViewTop={() => scene?.viewTop()} />
      </div>
      <EyeHeightField top={bounds[1][2] - bounds[0][2]} eyeHeightM={eyeHeightM} defaultEyeHeightM={defaultEyeHeightM} onEyeHeight={onEyeHeight}
                      disabled={eyeHeightDisabled} />
      {problem !== null ? <p className="view-features-view-warning" role="status">{problem}</p>
        : note !== null ? <p className="view-features-view-pointer" role="status">{note}</p>
        : hovered !== null ? <p className="view-features-view-pointer">{pointerLine(hovered, features, eye[2] - (groundLevelZ ?? bounds[0][2]))}</p>
        : (
          <p className={enclosed ? "view-features-view-warning" : "view-features-view-note"} role={enclosed ? "status" : undefined}>
            {enclosed ? messages.viewFeaturesEyeInBuilding : messages.viewFeaturesSkylineNote}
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
      <p className="view-features-eye-note">{messages.viewFeaturesEyeHeightNote}</p>
    </div>
  );
}
