// The band of the view features as it is painted, in a given scene (the main view's: ViewerPane calls this while the pane View features is
// open). It makes the band: the wall with every feature's squares, the active one stronger, and near the pointer its grid, its horizon
// line and a grey picture of what the eye in the middle of the site sees (viewer/skyline.ts). The caller puts that object in the scene's
// "view_features" slot, which it owns (BandPainter, the element ViewerPane draws while painting, tells it the band); this hook sets the slots "view_stroke" (the stroke in progress: what it will really do) and
// "view_pointer" (the square under the pointer with its sight line), and the scene's text at the pointer (pointerLine). It works the
// chosen tool (usePainting) and tells the caller what the pointer is over. The grey picture is drawn again only for another eye or other
// geometry (*skylineSources*), and is not shown while the eye is inside a building (*painting.skyline* false). With *painting.fade* the band
// and the stroke are drawn before everything else, so the faint context and terrain show over them and do not hide them (they are drawn
// see-through but still write depth, and three.js cannot sort them by distance: every layer stands at the origin).
// The camera frames the band when painting starts and when the band's place or size changes (not for the eye height or the horizon).
// Painting ended (*painting* null): a stroke in progress is given up, the stroke and the pointer layers and the text are emptied, and the
// left button orbits again.
import { useEffect, useEffectEvent, useLayoutEffect, useMemo, useRef, useState } from "react";
import type * as THREE from "three";
import { useKeyedValue } from "../hooks/use_keyed_value";
import { viewBandLayer, viewPointerLayer, viewStrokeLayer } from "../viewer/layers";
import { layerHooks } from "../viewer/layer_hooks";
import type { Point3 } from "../viewer/local_origin";
import type { PointerRay, ViewerScene } from "../viewer/scene";
import { exitOf, type ViewBand } from "../viewer/view_band";
import { GRID, type Square } from "../viewer/view_squares";
import { pointerLine, type BandPainting, type Stroke } from "./painting";
import { usePainting } from "./PaintTools";

/** How far the band is drawn before the rest while the surroundings are faint; the stroke one step after it. */
const BAND_FIRST = 10;
const NO_EYE: Point3 = [0, 0, 0];

/** *items* kept as one array while it holds the same items in the same order. */
function useSameItems<T>(items: readonly T[]): readonly T[] {
  const [held, setHeld] = useState(items);
  if (held.length === items.length && held.every((item, index) => Object.is(item, items[index]))) return held;
  setHeld(items);
  return items;
}

const bandKey = (band: ViewBand | null) => (band === null ? "" : `${band.eye.join(",")},${band.radius},${band.groundZ},${band.bottomDeg}`);

/**
 * Draws and works *painting* in *scene*; returns the band to put in the "view_features" slot, null while not painting. *skylineSources*:
 * the layer objects the grey picture is drawn from (the maximum volume, the context, the terrain; null for one the project lacks).
 */
export function useBandPainting(scene: ViewerScene | null, painting: BandPainting | null,
  skylineSources: readonly (THREE.Object3D | null)[]): THREE.Object3D | null {
  const band = useKeyedValue(painting?.band ?? null, bandKey(painting?.band ?? null));
  const eye = useKeyedValue(painting?.eye ?? NO_EYE, (painting?.eye ?? NO_EYE).join(","));
  const sources = useSameItems(skylineSources);
  const isPainting = painting !== null;
  const features = painting?.features;
  const activeId = painting?.activeId ?? null;
  const north = painting?.north ?? 0;
  const fade = painting?.fade ?? false;
  const skylineShown = painting?.skyline ?? false;

  // The callbacks of the last painting: a stroke given up as painting ends is told to the painting it belonged to
  const last = useRef<BandPainting | null>(null);
  useLayoutEffect(() => {
    if (painting !== null) last.current = painting;
  });

  const bandObject = useMemo(() => {
    if (scene === null || band === null || features === undefined) return null;
    const object = viewBandLayer(features, band, north, { spotlight: true, activeId: activeId ?? undefined, skyline: null });
    if (fade) object.traverse((child) => { child.renderOrder -= BAND_FIRST; });
    return object;
  }, [scene, band, features, north, activeId, fade]);

  // The skyline of the eye, made again for a new eye or new geometry only; the scene owns it, frees the one before, and frees the last when
  // it is disposed. The band shows it, or none while the eye is inside a building.
  const picture = useRef<THREE.CubeTexture | null>(null);
  useEffect(() => {
    if (scene === null || !isPainting) return;
    const skyline = scene.renderSkyline(eye, sources.filter((source) => source !== null));
    picture.current = skylineShown ? skyline : null;
  }, [scene, isPainting, eye, skylineShown, sources]);
  // The pointer's last ray: a band made again (another eye, another square) works out from it where the pointer points on that band
  const lastRay = useRef<PointerRay | null>(null);
  useEffect(() => {
    if (scene === null || bandObject === null || band === null) return;
    layerHooks(bandObject).setSkyline?.(picture.current);
    pointBand(scene, bandObject, band, lastRay.current);
    scene.redraw();
  }, [scene, bandObject, band, eye, skylineShown, sources]);
  // The grid and the grey picture follow the pointer by uniforms only: the band is not made again. Leaving the view draws no frame by
  // itself, so that one asks for it.
  const [inView, setInView] = useState(false);
  const pointAt = useEffectEvent((ray: PointerRay | null) => {
    lastRay.current = ray;
    setInView(ray !== null);
    if (scene !== null && bandObject !== null && band !== null) pointBand(scene, bandObject, band, ray);
    if (ray === null) scene?.redraw();
  });
  useEffect(() => {
    if (scene === null || !isPainting) return;
    return scene.onPointerRay((ray) => pointAt(ray));
  }, [scene, isPainting]);

  // Framed when painting starts and when the band's place or size changes
  const frameKey = band === null ? null : `${band.eye[0]},${band.eye[1]},${band.groundZ},${band.radius}`;
  const framed = useKeyedValue(band, frameKey ?? "");
  useEffect(() => {
    if (framed !== null && frameKey !== null) scene?.frameBand(framed);
  }, [scene, frameKey]);   // eslint-disable-line react-hooks/exhaustive-deps -- the band of that key

  // The stroke over the band: the free squares it gives the active feature, or the active feature's squares it takes
  const draft = painting?.draft ?? null;
  useEffect(() => {
    if (scene === null) return;
    const active = features?.find((feature) => feature.id === activeId);
    let strokeObject: THREE.Object3D | null = null;
    if (band !== null && draft !== null && features !== undefined && active !== undefined) {
      const held = new Map(features.flatMap((feature) => feature.squares.map(([column, row]) => [`${column},${row}`, feature.id] as const)));
      const holder = ([column, row]: Square) => held.get(`${column},${row}`);
      strokeObject = viewStrokeLayer(band, north, draft.clears ? { added: [], colour: active.colour, taken: draft.squares.filter((square) => holder(square) === active.id) }
        : { added: draft.squares.filter((square) => holder(square) === undefined), colour: active.colour, taken: [] });
      if (fade) strokeObject.traverse((object) => { object.renderOrder -= BAND_FIRST - 1; });
    }
    scene.setLayer("view_stroke", strokeObject);
  }, [scene, draft, band, north, features, activeId, fade]);

  // The tools listen to the scene only while painting; painting ended gives the left button back to the camera
  const { hovered, problem } = usePainting(isPainting ? scene : null, {
    tool: painting?.tool ?? "look", band, north, eye,
    onDraft: (stroke: Stroke | null) => last.current?.onDraft(stroke),
    onStroke: (stroke: Stroke) => last.current?.onStroke(stroke),
  });
  useEffect(() => {
    if (scene === null || !isPainting) return;
    return () => {
      scene.setToolHoldsLeftButton(false);
      scene.setLayer("view_stroke", null);
      scene.setLayer("view_pointer", null);
    };
  }, [scene, isPainting]);
  const pointed = isPainting ? hovered : null;
  useEffect(() => {
    scene?.setLayer("view_pointer", pointed === null || band === null ? null : viewPointerLayer(band, north, pointed));
  }, [scene, pointed, band, north]);
  const eyeAboveGround = painting?.eyeAboveGroundM ?? 0;
  useEffect(() => {
    if (scene === null || !isPainting) return;
    scene.setPointerText(pointed === null || features === undefined ? null : pointerLine(pointed, features, eyeAboveGround));
  }, [scene, isPainting, pointed, features, eyeAboveGround]);
  useEffect(() => {
    if (scene === null || !isPainting) return;
    return () => scene.setPointerText(null);
  }, [scene, isPainting]);
  const tell = useEffectEvent(() => painting?.onPointer({ hovered: pointed, problem: isPainting ? problem : null, inView: isPainting && inView }));
  useEffect(() => tell(), [pointed, problem, inView]);

  return bandObject;
}

/** Draws and works *painting* in *scene* (useBandPainting) and tells *onBand* the band to put in the slot "view_features", null once gone. */
export function BandPainter({ scene, painting, skylineSources, onBand }: {
  scene: ViewerScene; painting: BandPainting; skylineSources: readonly (THREE.Object3D | null)[]; onBand: (band: THREE.Object3D | null) => void;
}): null {
  const band = useBandPainting(scene, painting, skylineSources);
  useEffect(() => onBand(band), [band, onBand]);
  useEffect(() => () => onBand(null), [onBand]);
  return null;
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
