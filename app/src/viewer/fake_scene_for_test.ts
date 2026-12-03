// A stand-in for ViewerScene in tests. jsdom has no WebGL, so a test that renders ViewerPane (or the workspace around it)
// swaps the scene for this one with vi.mock and reads what the pane asked the scene to draw:
//   vi.mock("./scene", async (importOriginal) => ({
//     ...(await importOriginal<typeof import("./scene")>()), ViewerScene: (await import("./fake_scene_for_test")).FakeViewerScene }));
import type * as THREE from "three";
import { CubeTexture } from "three";
import { vi } from "vitest";
import type { Point3 } from "./local_origin";
import type { CameraState, GroundAid, LayerName, PointerButton, PointerRay, ViewClick, ViewerScene, ViewportTheme } from "./scene";
import type { ViewBand } from "./view_band";
import type { Hemisphere } from "./sky_dome";

/** Makes the canvas give a WebGL context, as a browser with WebGL does (jsdom gives none); vi.restoreAllMocks undoes it. */
export function pretendTheBrowserHasWebGl(): void {
  // A 2d context that draws nothing, for the text sprites some layers make (the hour labels of the sun path)
  const textContext = { font: "", fillStyle: "", textBaseline: "", measureText: () => ({ width: 40 }), fillText() {} } as unknown as RenderingContext;
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(((kind: string) => (kind === "webgl2" ? ({} as RenderingContext) : kind === "2d" ? textContext : null)) as never);
}

/**
 * Makes the canvas give no context, as a browser without WebGL does, without jsdom's "Not implemented" line in the test output;
 * vi.restoreAllMocks undoes it.
 */
export function pretendTheBrowserHasNoWebGl(): void {
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(() => null);
}

/** Every public method of ViewerScene, with its signature: a method the scene gains or changes must be faked too. */
export class FakeViewerScene implements Pick<ViewerScene, keyof ViewerScene> {
  /** The scene of the ViewerPane on screen; null once it is disposed (the pane unmounted), so a later test cannot read it. */
  static latest: FakeViewerScene | null = null;
  /** The scene of the window of the view features (made in its viewport); null once it is disposed (the window closed). */
  static ofFeaturesWindow: FakeViewerScene | null = null;
  /** When set, the next scene throws it from its constructor (a fault of the scene, not a missing WebGL). */
  static constructorError: Error | null = null;
  readonly layers = new Map<LayerName, THREE.Object3D | null>();
  readonly visibleLayers = new Set<LayerName>();
  readonly dimmed = new Set<LayerName>();
  /** The ground aid the pane chose last; undefined until it chooses one. */
  groundAid: GroundAid | undefined = undefined;
  /** The scene hemisphere the pane gave last; undefined until it gives one. */
  sceneHemisphere: Hemisphere | null | undefined = undefined;
  disposed = false;
  /** Whether dispose let go of the WebGL context, as the scene does. */
  contextReleased = false;
  /** Made in the viewport of the window of the view features. */
  readonly inFeaturesWindow: boolean;

  constructor(container: HTMLElement) {
    const error = FakeViewerScene.constructorError;
    FakeViewerScene.constructorError = null;
    if (error !== null) throw error;
    this.inFeaturesWindow = container.closest(".view-features-viewport") !== null;
    if (this.inFeaturesWindow) FakeViewerScene.ofFeaturesWindow = this;
    else FakeViewerScene.latest = this;
  }

  setLayer(name: LayerName, object: THREE.Object3D | null): void {
    this.layers.set(name, object);
    this.layerSets.set(name, (this.layerSets.get(name) ?? 0) + 1);
  }

  setLayerVisible(name: LayerName, visible: boolean): void {
    if (visible) this.visibleLayers.add(name);
    else this.visibleLayers.delete(name);
  }

  setLayerDimmed(name: LayerName, dimmed: boolean): void {
    if (dimmed) this.dimmed.add(name);
    else this.dimmed.delete(name);
  }

  /** The layers that hold an object, in the order they were first set. */
  layersWithObjects(): LayerName[] {
    return [...this.layers].filter(([, object]) => object !== null).map(([name]) => name);
  }

  /** The North the pane gave last, in degrees; undefined until it gives one. */
  northDegrees: number | undefined = undefined;
  setNorth(northDegrees: number): void {
    this.northDegrees = northDegrees;
  }

  setSceneHemisphere(hemisphere: Hemisphere | null): void {
    this.sceneHemisphere = hemisphere;
  }

  setGroundAid(aid: GroundAid): void {
    this.groundAid = aid;
  }

  /** The sky dome's opacity the pane gave last; undefined until it gives one. */
  skyDomeOpacity: number | undefined = undefined;
  setSkyDomeOpacity(opacity: number): void {
    this.skyDomeOpacity = opacity;
  }

  /** The last call of setSunStudy: the sun and whether it casts shadows. */
  sunStudy: { sun: Point3 | null; shadows: boolean } = { sun: null, shadows: false };

  setSunStudy(sun: Point3 | null, shadows: boolean): void {
    this.sunStudy = { sun, shadows };
  }

  /** How many times the pane asked for the frame to be drawn again (a layer changed in place). */
  redraws = 0;
  redraw(): void {
    this.redraws += 1;
  }

  /** Whether the pane asked for the envelope see-through on its own (Simulate); false until it asks. */
  envelopeSeeThrough = false;
  setEnvelopeSeeThrough(seeThrough: boolean): void {
    this.envelopeSeeThrough = seeThrough;
  }
  /** The viewport theme the pane gave last; undefined until it gives one. */
  theme: ViewportTheme | undefined = undefined;
  setViewportTheme(theme: ViewportTheme): void {
    this.theme = theme;
  }

  leftInsetSource: (() => number) | null = null;
  setLeftInsetSource(source: () => number): void {
    this.leftInsetSource = source;
  }
  /** How many times the pane asked to shift the picture again for the panels. */
  picturesFitted = 0;
  fitPictureToPanels(): void {
    this.picturesFitted += 1;
  }
  /** How many times the pane asked to frame everything, to look from the top, and to look from the top at the current zoom. */
  framedAll = 0;
  viewsFromTheTop = 0;
  viewsFromTheTopAtCurrentZoom = 0;
  frameAll(): void {
    this.framedAll += 1;
  }

  /** The bands the window asked the camera to frame, in order. */
  framedBands: ViewBand[] = [];
  frameBand(band: ViewBand): void {
    this.framedBands.push(band);
  }

  /** The boxes the pane asked the camera to frame, in order. */
  framedBoxes: { min: Point3; max: Point3 }[] = [];
  frameBox(min: Point3, max: Point3): void {
    this.framedBoxes.push({ min, max });
  }

  private readonly clickListeners = new Map<LayerName, Set<(intersection: THREE.Intersection) => void>>();
  onLayerClick(name: LayerName, listener: (intersection: THREE.Intersection) => void): () => void {
    const listeners = this.clickListeners.get(name) ?? new Set();
    listeners.add(listener);
    this.clickListeners.set(name, listeners);
    return () => { listeners.delete(listener); };
  }

  /** Clicks the view as the user would, with *intersection* as what the click hit in the layer *name*. */
  clickLayer(name: LayerName, intersection: THREE.Intersection): void {
    for (const listener of [...(this.clickListeners.get(name) ?? [])]) listener(intersection);
  }

  /** How many listeners are waiting for a click on the layer *name*. */
  clickListenerCount(name: LayerName): number {
    return this.clickListeners.get(name)?.size ?? 0;
  }
  viewTop(): void {
    this.viewsFromTheTop += 1;
  }
  viewTopAtCurrentZoom(): void {
    this.viewsFromTheTopAtCurrentZoom += 1;
  }

  // A plain top view for the site tools: 10 pixels a metre, the local origin at pixel (400, 300), y up the screen
  private readonly viewClickListeners = new Set<(click: ViewClick) => void>();
  onViewClick(listener: (click: ViewClick) => void): () => void {
    this.viewClickListeners.add(listener);
    return () => { this.viewClickListeners.delete(listener); };
  }
  /** Clicks the view at the pixel (x, y), as the user would. */
  clickView(x: number, y: number, shift = false): void {
    for (const listener of [...this.viewClickListeners]) listener({ x, y, shift });
  }
  toScreen(point: Point3): [number, number] | null {
    return [400 + point[0] * 10, 300 - point[1] * 10];
  }
  /** The camera stands 100 m east of the origin, so a pick's ray runs west (toward -x). */
  cameraPosition(): Point3 {
    return [100, 0, 0];
  }

  pointOnLevel(x: number, y: number, levelZ: number): Point3 | null {
    return [(x - 400) / 10, (300 - y) / 10, levelZ];
  }

  private readonly pointerRayListeners = new Set<(ray: PointerRay | null) => void>();
  onPointerRay(listener: (ray: PointerRay | null) => void): () => void {
    this.pointerRayListeners.add(listener);
    return () => { this.pointerRayListeners.delete(listener); };
  }

  /** How many listeners are waiting for the pointer's ray. */
  pointerRayListenerCount(): number {
    return this.pointerRayListeners.size;
  }

  /** Moves the pointer as the user would: *ray* is the ray under it, null when it leaves the canvas. */
  sendPointerRay(ray: PointerRay | null): void {
    for (const listener of [...this.pointerRayListeners]) listener(ray);
  }

  private readonly pointerButtonListeners = new Set<(event: PointerButton) => void>();
  onPointerButton(listener: (event: PointerButton) => void): () => void {
    this.pointerButtonListeners.add(listener);
    return () => { this.pointerButtonListeners.delete(listener); };
  }

  /**
   * Presses (*down*) or releases a mouse button as the scene tells it, the pointer over *ray*; the left button, no Alt and not cancelled
   * unless given (a cancelled release: the browser took the pointer away).
   */
  pressPointer(down: boolean, ray: PointerRay | null, { button = 0, alt = false, cancelled = false }: { button?: number; alt?: boolean; cancelled?: boolean } = {}): void {
    for (const listener of [...this.pointerButtonListeners]) listener({ down, button, ray, alt, cancelled });
  }

  /** How many times the window put an object (or null) in each layer's slot. */
  readonly layerSets = new Map<LayerName, number>();

  /** Whether the left button works a tool (the window asked for it last); false until asked. */
  toolHoldsLeftButton = false;
  setToolHoldsLeftButton(on: boolean): void {
    this.toolHoldsLeftButton = on;
  }

  /** What firstHit answers next, whatever the ray; and the layers each call asked about, in order. */
  nextHit: Point3 | null = null;
  readonly hitLayersAsked: LayerName[][] = [];
  firstHit(_ray: PointerRay, names: readonly LayerName[]): Point3 | null {
    this.hitLayersAsked.push([...names]);
    return this.nextHit;
  }

  /** The text the pane gave for the pointer last; null for none. */
  pointerText: string | null = null;
  setPointerText(text: string | null): void {
    this.pointerText = text;
  }

  /**
   * Each skyline asked for, in order: the eye and the cube map given (an empty one, which a test can watch being disposed). As the scene
   * does, the next one frees the one before and dispose frees the last; a cube map freed after the scene is disposed throws, as three.js
   * does once the renderer is gone.
   */
  readonly skylines: { eye: Point3; texture: THREE.CubeTexture }[] = [];
  renderSkyline(eye: Point3, _faceSize?: number): THREE.CubeTexture {
    this.skylines.at(-1)?.texture.dispose();
    const texture = new CubeTexture();
    texture.addEventListener("dispose", () => {
      if (this.disposed) throw new TypeError("a skyline freed after its renderer");
    });
    this.skylines.push({ eye, texture });
    return texture;
  }

  /** The layers with an object, as the scene's accessible name would list them. */
  describe(): string {
    return this.layersWithObjects().join(", ");
  }

  onCameraChange(_listener: (camera: CameraState) => void): () => void {
    return () => {};
  }

  dispose(): void {
    this.skylines.at(-1)?.texture.dispose();       // before the renderer, as the scene does
    this.disposed = true;
    this.contextReleased = true;
    if (FakeViewerScene.latest === this) FakeViewerScene.latest = null;
    if (FakeViewerScene.ofFeaturesWindow === this) FakeViewerScene.ofFeaturesWindow = null;
  }
}
