// The 3D view (UX 8): a three.js scene with Z up in local coordinates, one ground aid (the ground grid, the compass ring or
// neither, R2 2), and one slot per layer.
// Orbit with the left mouse button, pan with the right, zoom with the wheel (while a tool holds the left button: orbit with the right, pan
// with the middle). A click (a press and release within 5 px and 400 ms)
// goes to the listeners of onLayerClick, unless an opaque surrounding (context, terrain) is nearer along the ray. Camera moves of frameAll, frameBox and viewTop take 400 ms, and are instant under
// prefers-reduced-motion. No React here: the overlays (viewer_overlays/) read the camera through
// onCameraChange and call the methods below. The sun tool adds a sun that casts shadows (sun_shading.ts).
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { LineMaterial } from "three/examples/jsm/lines/LineMaterial.js";
import { messages } from "../messages";
import { colourToken, viewportBackground, type ViewportTheme } from "./colour_scales";
import { northDirection } from "./compass";
import { compassRing } from "./compass_ring";
import { groundGrid, groundGridSpacing } from "./ground_grid";
import type { Point3 } from "./local_origin";
import { LAYER_NAMES, SURROUNDING_LAYERS, applyLayerAppearance, dimmedAppearance, disposeLayer, type LayerName } from "./layers";
import type { Hemisphere } from "./sky_dome";
import { layerHooks } from "./layer_hooks";
import { skylineCubeMap } from "./skyline";
import { isSolidMesh, SunShading, type PictureLight } from "./sun_shading";
import { fitTextSpritesToView } from "./text_sprite";
import type { ViewBand } from "./view_band";
import { GRID } from "./view_squares";

export type { LayerName } from "./layers";
export type { ViewportTheme } from "./colour_scales";

/** What lies on the ground (R2 2): nothing, the ground grid of UX 8.1, or the compass ring around the scene. */
export type GroundAid = "off" | "grid" | "compass_ring";

/** The ground aids in the order the toolbar button goes through them. */
export const GROUND_AIDS: readonly GroundAid[] = ["off", "grid", "compass_ring"];

/** The ground aid the toolbar button switches to from *current*: off, ground grid, compass ring, and off again. */
export function nextGroundAid(current: GroundAid): GroundAid {
  return GROUND_AIDS[(GROUND_AIDS.indexOf(current) + 1) % GROUND_AIDS.length];
}

export interface CameraState {
  yawDegrees: number;          // clockwise turn of the view about Z from the top view with +Y up the screen
  elevationDegrees: number;    // how far the view looks down: 90 in the top view, 0 looking level
  metresPerPixel: number;      // at the orbit target
}

/** Where a camera stands and what it looks at, in the scene's local coordinates (m). */
export interface CameraView {
  position: Point3;
  target: Point3;
}

export interface LayerDescription {
  label: string;
  detail: string | null;
  dimmed: boolean;
}

const CAMERA_MOVE_MILLISECONDS = 400;
export const DEFAULT_SKY_DOME_OPACITY = 0.6;
const FIELD_OF_VIEW_DEGREES = 35;
const FRAME_MARGIN = 1.1;
const CLICK_MAX_PIXELS = 5;                 // a press that moved further is an orbit drag
const CLICK_MAX_MILLISECONDS = 400;
// The layers drawn opaque that a click does not pass through to the layer listened to (the maximum volume is see-through in Inspect).
const CLICK_OCCLUDING_LAYERS: readonly LayerName[] = SURROUNDING_LAYERS.filter((name) => name !== "base_image");
// How much farther than the nearest occluding hit a layer's hit may be and still take the click: test surfaces lie on context faces.
const CLICK_OCCLUSION_TOLERANCE_METRES = 0.05;
const TOP_VIEW_TILT_RADIANS = 1e-3;         // a hair off straight down, so "up" on the screen is defined and points north
export const FIRST_VIEW_DIRECTION = new THREE.Vector3(-0.5, -0.9, 0.75).normalize();     // from the south-south-west, above
const PICTURE_QUALITY = 0.9;
const EMPTY_SCENE_RADIUS_METRES = 60;
const BAND_VIEW_ELEVATION_RADIANS = (15 * Math.PI) / 180;      // frameBand looks at the band a little from above
const BAND_FRAMED_ALTITUDE_DEGREES = 25;                         // and frames its wall up to this altitude
const BAND_FRAME_RIM_POINTS = 64;                                // the rims of the cylinder are fitted at this many bearings
const EMPTY_SCENE_HEMISPHERE: Hemisphere = { centre: [0, 0, 0], radius: EMPTY_SCENE_RADIUS_METRES };
// The layers drawn after the hours in shade, over them: the sun path and the sky dome, and the compass ring (three.js layer 1; the
// rest is layer 0).
// The layers whose meshes cast and catch the sun's shadows, and those that make up the site the shadow camera covers.
const SHADOW_LAYERS: readonly LayerName[] = ["max_volume", "base_volume", "test_surfaces", "context", "terrain", "envelope", "building_massing", "massing_received", "inspect_surfaces"];
const SITE_LAYERS: readonly LayerName[] = ["max_volume", "base_volume", "test_surfaces", "envelope", "building_massing", "inspect_surfaces"];
const toDegrees = (radians: number) => (radians / Math.PI) * 180;
const normalisedDegrees = (angle: number) => ((angle % 360) + 360) % 360;

/** Camera yaw and elevation from its forward and its screen-up directions (both unit vectors in model coordinates). */
export function cameraOrientation(forward: ArrayLike<number>, screenUp: ArrayLike<number>): { yawDegrees: number; elevationDegrees: number } {
  // Without roll, the forward and the screen-up directions share the horizontal direction the view faces; their sum is never
  // vertical, whether the camera looks straight down (forward vertical) or level (screen-up vertical).
  const facingX = forward[0] + screenUp[0], facingY = forward[1] + screenUp[1];
  return {
    yawDegrees: normalisedDegrees(toDegrees(Math.atan2(facingX, facingY))),
    elevationDegrees: toDegrees(Math.asin(Math.max(-1, Math.min(1, -forward[2])))),
  };
}

export function metresPerPixelAt(distanceMetres: number, fieldOfViewDegrees: number, viewportHeightPixels: number): number {
  return (2 * distanceMetres * Math.tan((fieldOfViewDegrees * Math.PI) / 360)) / viewportHeightPixels;
}

/**
 * Shifts the picture *shiftPixels* to the right (and *downPixels* down) without moving the camera, so what the camera looks at, which
 * it orbits about, sits in the middle of the part of the view a floating panel leaves free, moved by what the user panned.
 */
export function shiftPicture(camera: THREE.PerspectiveCamera, shiftPixels: number, widthPixels: number, heightPixels: number, downPixels = 0): void {
  if (shiftPixels !== 0 || downPixels !== 0) camera.setViewOffset(widthPixels, heightPixels, -shiftPixels, -downPixels, widthPixels, heightPixels);
  else camera.clearViewOffset();
}

/**
 * The view a picture of another shape needs to show all that a view on screen shows. The screen's camera at *offset* from the point it
 * turns about, *turnsAbout*, has its picture panned by *pan* ([pixels right, pixels down]), and the part of the view no panel covers is
 * *freeAspect* wide for its height; the picture is *pictureAspect*. It looks at the middle of that part, from as far as the wider of the two asks.
 */
export function pictureViewOf({ turnsAbout, offset, screenRight, screenUp, pan, metresPerPixel, freeAspect }: {
  turnsAbout: THREE.Vector3; offset: THREE.Vector3; screenRight: THREE.Vector3; screenUp: THREE.Vector3; pan: readonly [number, number]; metresPerPixel: number; freeAspect: number;
}, pictureAspect: number): CameraView {
  const target = turnsAbout.clone().addScaledVector(screenRight, -pan[0] * metresPerPixel).addScaledVector(screenUp, pan[1] * metresPerPixel);
  const position = target.clone().addScaledVector(offset, Math.max(1, freeAspect / pictureAspect));
  return { position: position.toArray(), target: target.toArray() };
}

/**
 * A pan of the orbit controls, which moved the camera and its target by *moved* (metres), as the picture shift that shows the same:
 * [pixels right, pixels down], for a camera whose screen right and up are *right* and *up* and *metresPerPixel* at the target.
 */
export function panAsPictureShift(moved: THREE.Vector3, right: THREE.Vector3, up: THREE.Vector3, metresPerPixel: number): [number, number] {
  return [-moved.dot(right) / metresPerPixel, moved.dot(up) / metresPerPixel];
}

/** The view's accessible name (UX 12): the layers on screen, with their counts and whether they are out of date. */
export function describeView(layers: LayerDescription[]): string {
  if (!layers.length) return messages.viewEmpty;
  const items = layers.map((layer) => [layer.label, layer.detail, layer.dimmed ? messages.outOfDate : null].filter(Boolean).join(", "));
  return messages.viewShowing(items.join("; "));
}

interface LayerSlot {
  object: THREE.Object3D | null;
  visible: boolean;
  dimmed: boolean;
}

interface Press {
  x: number;
  y: number;
  time: number;
}

/** The ray under the pointer, in the frame the layers are built in. */
export interface PointerRay {
  origin: Point3;
  direction: Point3;
}

/**
 * A mouse button pressed or released on the view: which (0 left, 1 middle, 2 right), the ray under the pointer (null when the view has
 * no size), whether Alt was held, and whether the release is a cancel (the browser took the pointer away) rather than the button going up.
 */
export interface PointerButton {
  down: boolean;
  button: number;
  ray: PointerRay | null;
  alt: boolean;
  cancelled: boolean;
}

// The bit of PointerEvent.buttons that holds each button (left, middle, right)
const BUTTON_BITS = [1, 4, 2];

/** A click on the view: pixels from its top left corner, and whether Shift was held. */
export interface ViewClick {
  x: number;
  y: number;
  shift: boolean;
}

interface CameraMove {
  startTime: number;
  fromTarget: THREE.Vector3;
  toTarget: THREE.Vector3;
  from: THREE.Spherical;
  to: THREE.Spherical;
  fromShift: number;
  toShift: number;
  fromPan: THREE.Vector2;
}

function easeInOut(t: number): number {
  return t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
}

/** Spherical coordinates of an offset about Z (phi from +Z, theta from +X toward +Y). */
function sphericalAboutZ(offset: THREE.Vector3): THREE.Spherical {
  const radius = offset.length();
  return new THREE.Spherical(radius, Math.acos(Math.max(-1, Math.min(1, offset.z / radius))), Math.atan2(offset.y, offset.x));
}

function offsetOf(spherical: THREE.Spherical): THREE.Vector3 {
  const horizontal = spherical.radius * Math.sin(spherical.phi);
  return new THREE.Vector3(horizontal * Math.cos(spherical.theta), horizontal * Math.sin(spherical.theta), spherical.radius * Math.cos(spherical.phi));
}

function prefersReducedMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export class ViewerScene {
  private readonly container: HTMLElement;
  private readonly renderer: THREE.WebGLRenderer;
  private readonly scene = new THREE.Scene();
  private readonly camera: THREE.PerspectiveCamera;
  private readonly controls: OrbitControls;
  private readonly resizeObserver: ResizeObserver;
  private readonly hoverLabel: HTMLDivElement;
  private readonly slots = new Map<LayerName, LayerSlot>(LAYER_NAMES.map((name) => [name, { object: null, visible: true, dimmed: false }]));
  private readonly cameraListeners = new Set<(camera: CameraState) => void>();
  private theme: ViewportTheme = "light";
  private northDegrees = 0;
  private pictureShift = 0;       // pixels to the right, set when framing: half of what a floating panel covers
  // What the user panned, in pixels right and down: a pan shifts the picture and leaves the orbit point (the compass ring's centre)
  // where it is (user, 2026-11-08). A framing brings it back to 0.
  private readonly userPan = new THREE.Vector2();
  private panAnchor: THREE.Vector3 | null = null;     // the orbit point when the user took hold of the view
  private skyDomeOpacity = DEFAULT_SKY_DOME_OPACITY;
  private envelopeSeeThrough = false;
  private groundAid: GroundAid = "grid";
  private sceneHemisphere: Hemisphere | null = null;
  private grid: THREE.Group | null = null;
  private ring: THREE.Group | null = null;
  private hasFramedContent = false;
  private cameraMove: CameraMove | null = null;
  private frameRequest: number | null = null;
  // How many pixels of the view's left side a floating panel covers, asked each time the camera frames something.
  private leftInset: () => number = () => 0;
  private pendingHover: { x: number; y: number } | null = null;
  // Where the pointer stands over the canvas (null off it): after a camera change the ray under it is told again
  private pointerAt: { x: number; y: number } | null = null;
  private readonly pointerRayListeners = new Set<(ray: PointerRay | null) => void>();
  private readonly pointerButtonListeners = new Set<(event: PointerButton) => void>();
  private buttonsHeld = 0;        // the buttons last told to the listeners as down (bits of PointerEvent.buttons)
  private pressedOnCanvas = false;  // a pointerdown on the canvas is held: moves tell its buttons until none is held
  private pointerText: string | null = null;
  /** Where the pointer was when the label last showed the pointer text (or nothing); null while a layer's own label shows or the pointer is away. */
  private labelAt: { x: number; y: number } | null = null;
  private press: Press | null = null;
  private readonly clickListeners = new Map<LayerName, Set<(intersection: THREE.Intersection) => void>>();
  private readonly viewClickListeners = new Set<(click: ViewClick) => void>();
  private readonly sunShading: SunShading;
  private skyline: THREE.WebGLCubeRenderTarget | null = null;

  constructor(container: HTMLElement) {
    this.container = container;
    this.renderer = new THREE.WebGLRenderer({ antialias: true });
    this.renderer.setPixelRatio(window.devicePixelRatio);
    this.renderer.shadowMap.enabled = true;          // only Simulate's sun casts shadows, and only while asked to
    this.renderer.shadowMap.type = THREE.PCFShadowMap;
    this.renderer.shadowMap.autoUpdate = false;      // drawn again when the sun casts (SunShading.prepare)
    this.renderer.localClippingEnabled = true;       // the test surfaces of a view criterion cut at the height it counts from
    const canvas = this.renderer.domElement;
    canvas.style.display = "block";
    canvas.style.width = "100%";
    canvas.style.height = "100%";
    canvas.setAttribute("role", "img");
    container.appendChild(canvas);

    this.camera = new THREE.PerspectiveCamera(FIELD_OF_VIEW_DEGREES, 1, 0.1, 10_000);
    this.camera.up.set(0, 0, 1);
    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.addEventListener("change", () => {
      this.panToPicture();
      this.cameraChanged();
    });
    this.controls.addEventListener("start", () => {                  // the user takes over from a camera move
      this.cameraMove = null;
      this.panAnchor = this.controls.target.clone();
    });
    this.controls.addEventListener("end", () => { this.panAnchor = null; });

    const skyLight = new THREE.HemisphereLight(colourToken("light-sky"), colourToken("light-ground"), 2.2);
    skyLight.position.set(0, 0, 1);
    const fixedLight = new THREE.DirectionalLight(colourToken("light-sky"), 1.6);
    fixedLight.position.set(-0.45, -0.7, 1);
    this.scene.add(skyLight, fixedLight);
    this.sunShading = new SunShading({
      scene: this.scene, renderer: this.renderer, skyLight, fixedLight,
      shadowMeshes: () => this.shadowMeshes(),
      siteBox: () => this.boxOf(SITE_LAYERS, false),
      terrainShown: () => { const terrain = this.slots.get("terrain")!; return terrain.object !== null && terrain.visible; },
    });

    this.hoverLabel = document.createElement("div");
    this.hoverLabel.style.cssText = "position:absolute;pointer-events:none;display:none;padding:2px 6px;border-radius:var(--radius-small);" +
      "font:var(--text-secondary)/var(--line-height) var(--font-family);";
    container.appendChild(this.hoverLabel);
    canvas.addEventListener("pointermove", (event) => {
      // A button pressed or let go while another is held comes as a move; buttons held since a press outside the canvas (a drag
      // from a text field or a window's title bar passing over) are not the canvas's to tell.
      if (this.pressedOnCanvas) this.tellPointerButtons(event, event.buttons);
      this.queueHover(event);
    });
    canvas.addEventListener("pointerleave", () => {
      this.pendingHover = null;
      this.pointerAt = null;
      this.labelAt = null;
      this.hoverLabel.style.display = "none";
      for (const listener of [...this.pointerRayListeners]) listener(null);
    });
    canvas.addEventListener("pointerdown", (event) => {
      this.press = event.button === 0 ? { x: event.clientX, y: event.clientY, time: performance.now() } : null;
      this.pressedOnCanvas = true;
      this.tellPointerButtons(event, event.buttons | BUTTON_BITS[event.button]);
    });
    canvas.addEventListener("pointercancel", (event) => {
      this.press = null;
      this.cancelPointerButtons(event);
    });
    canvas.addEventListener("lostpointercapture", (event) => this.cancelPointerButtons(event));
    canvas.addEventListener("pointerup", (event) => {
      this.tellPointerButtons(event, event.buttons & ~BUTTON_BITS[event.button]);
      this.released(event);
    });

    this.resizeObserver = new ResizeObserver(() => this.resize());
    this.resizeObserver.observe(container);

    this.rebuildGroundAids();
    this.placeCamera(new THREE.Vector3(), FIRST_VIEW_DIRECTION.clone().multiplyScalar(this.fittingDistance(EMPTY_SCENE_RADIUS_METRES)));
    this.setViewportTheme("light");
    this.resize();
  }

  setNorth(northDegrees: number): void {
    this.northDegrees = northDegrees;
    this.rebuildGroundAids();
    this.cameraChanged();
  }

  /** Puts an object in a layer's slot (null empties it); the slot keeps its visible and dimmed states. */
  setLayer(name: LayerName, object: THREE.Object3D | null): void {
    const slot = this.slots.get(name)!;
    if (slot.object) {
      this.scene.remove(slot.object);
      disposeLayer(slot.object);
    }
    slot.object = object;
    if (object) {
      object.name = name;
      layerHooks(object).applyTheme?.(this.theme);
      layerHooks(object).followCamera?.(this.camera.position);
      this.scene.add(object);
    }
    this.refreshLayers();
    if (name === "max_volume" || !this.slots.get("max_volume")!.object) this.rebuildGroundAids();
    if (object && !this.hasFramedContent) {
      this.hasFramedContent = true;
      this.frameAll(true);
    }
  }

  setLayerVisible(name: LayerName, visible: boolean): void {
    this.slots.get(name)!.visible = visible;
    this.refreshLayers();
  }

  /** Out of date: drawn at 35 % opacity and desaturated. */
  setLayerDimmed(name: LayerName, dimmed: boolean): void {
    this.slots.get(name)!.dimmed = dimmed;
    this.refreshLayers();
  }

  /** The hemisphere around the whole scene (R2 2), the one the sun path and the sky dome are drawn on: the compass ring lies on its rim. */
  setSceneHemisphere(hemisphere: Hemisphere | null): void {
    this.sceneHemisphere = hemisphere;
    this.rebuildGroundAids();
    // The ring can move after the first framing (the test surfaces load after the maximum volume): the orbit point follows its centre,
    // the camera moved with it, so the view is not turned (user, 2026-11-06: the orbit turns about the compass ring's centre).
    if (hemisphere === null || this.modelBox().isEmpty()) return;
    const shift = this.contentSphere().centre.sub(this.controls.target);
    if (shift.lengthSq() < 1e-12) return;
    this.cameraMove = null;
    this.controls.target.add(shift);
    this.camera.position.add(shift);
    this.controls.update();
    this.cameraChanged();
  }

  setGroundAid(aid: GroundAid): void {
    this.groundAid = aid;
    this.showChosenGroundAid();
    this.requestRender();
  }

  setSkyDomeOpacity(opacity: number): void {
    this.skyDomeOpacity = Math.min(1, Math.max(0, opacity));
    this.refreshLayers();
  }

  /** The sun tool: the sun toward *sun* (a vector toward it in model coordinates; null for none), casting shadows on the solid layers
   *  and the ground when *shadows*; in the light of *picture* where the view is no study. */
  setSunStudy(sun: Point3 | null, shadows: boolean, picture?: PictureLight): void {
    this.sunShading.set(sun, shadows, picture);
    this.requestRender();
  }

  /** Draws the frame again: a layer changed in place (the study's values recoloured for a new target). */
  redraw(): void {
    this.requestRender();
  }

  /** The view as it stands, drawn on *ground* at once, as the data address of a JPEG: white for the project report's pictures. */
  picture(ground = "#ffffff"): string {
    const background = this.scene.background;
    this.scene.background = new THREE.Color(ground);
    this.sunShading.prepare();
    this.renderer.render(this.scene, this.camera);
    const image = this.renderer.domElement.toDataURL("image/jpeg", PICTURE_QUALITY);     // before the browser clears the drawing buffer
    this.scene.background = background;
    this.requestRender();
    return image;
  }

  /** Draws the envelope see-through whether or not the building massing is shown (Simulate, the study's values on the envelope). */
  setEnvelopeSeeThrough(seeThrough: boolean): void {
    this.envelopeSeeThrough = seeThrough;
    this.refreshLayers();
  }

  setViewportTheme(theme: ViewportTheme): void {
    this.theme = theme;
    this.scene.background = new THREE.Color(viewportBackground(theme));
    for (const object of [this.grid, this.ring, ...[...this.slots.values()].map((slot) => slot.object)]) if (object) layerHooks(object).applyTheme?.(theme);
    const dark = theme === "dark";
    this.hoverLabel.style.background = colourToken(dark ? "overlay-on-dark" : "panel");
    this.hoverLabel.style.color = colourToken(dark ? "ink-on-dark" : "ink");
    this.hoverLabel.style.border = `1px solid ${colourToken(dark ? "line-on-dark" : "line")}`;
    this.requestRender();
  }

  /**
   * Gives the scene the function that says how many pixels of the view's left side a floating panel covers (the Studies or Files
   * panel, the step panel lying over a narrow window); framing then fits and centres things in the rest of the view.
   */
  setLeftInsetSource(source: () => number): void {
    this.leftInset = source;
  }

  /**
   * Shifts the picture again for what the floating panels cover now (a panel opened, closed or resized, the window resized), so the
   * point the camera orbits about stays in the middle of the free part of the view; the camera does not move. A camera move under
   * way keeps the shift it set out with.
   */
  fitPictureToPanels(): void {
    if (this.cameraMove) return;
    const shift = this.insetPixels() / 2;
    if (Math.abs(shift - this.pictureShift) < 0.5) return;
    this.setPictureShift(shift);
    this.cameraChanged();
  }

  /** Turns the camera at once to the direction of the app's first view, about the point and from the distance it has now. */
  turnToFirstView(): void {
    const distance = this.camera.position.distanceTo(this.controls.target);
    this.moveCamera(this.controls.target.clone(), FIRST_VIEW_DIRECTION.clone().multiplyScalar(distance), true);
  }

  /** The view on screen as a picture *aspect* wide for its height has to be taken, to show all of the part no floating panel covers. */
  pictureView(aspect: number): CameraView {
    const width = Math.max(1, this.container.clientWidth), height = Math.max(1, this.container.clientHeight);
    const offset = this.camera.position.clone().sub(this.controls.target);
    return pictureViewOf({
      turnsAbout: this.controls.target, offset, pan: [this.userPan.x, this.userPan.y],
      screenRight: new THREE.Vector3(1, 0, 0).applyQuaternion(this.camera.quaternion), screenUp: new THREE.Vector3(0, 1, 0).applyQuaternion(this.camera.quaternion),
      metresPerPixel: metresPerPixelAt(offset.length(), this.camera.fov, height), freeAspect: Math.max(1, width - this.insetPixels()) / height,
    }, aspect);
  }

  /** Takes the camera to *view* at once. */
  showView({ position, target }: CameraView): void {
    const lookedAt = new THREE.Vector3(...target);
    this.moveCamera(lookedAt, new THREE.Vector3(...position).sub(lookedAt), true);
  }

  /** Moves the camera, in its current direction, so every visible layer fits the view. */
  frameAll(instant = false): void {
    const { centre, radius } = this.contentSphere();
    this.frameSphere(centre, radius, instant);
  }

  /** Moves the camera, in its current direction, so the box from *min* to *max* (local coordinates) fits the view, as frameAll does for the layers;
   *  *closer* cuts the sphere framed to a share of the box's. */
  frameBox(min: Point3, max: Point3, { instant = false, closer = 1 } = {}): void {
    const sphere = new THREE.Box3(new THREE.Vector3(...min), new THREE.Vector3(...max)).getBoundingSphere(new THREE.Sphere());
    this.frameSphere(sphere.center, Math.max(sphere.radius * closer, 0.5), instant);
  }

  /**
   * Frames the cylinder of *band* at once: the camera, from the side it looks from now and a little above, looks at the band's axis, as
   * near as lets the whole cylinder from the ground (or the wall's bottom, when higher) up to BAND_FRAMED_ALTITUDE_DEGREES above the horizon fit the part of the view no
   * floating panel covers, its width and its height, at any eye height (the wall's top, at 46 degrees, is far above the model). The
   * orbit then turns about the axis.
   */
  frameBand(band: ViewBand): void {
    const top = band.eye[2] + band.radius * Math.tan(BAND_FRAMED_ALTITUDE_DEGREES * Math.PI / 180);
    // From the ground, or from the grid's bottom (-30 degrees) when the eye is so high that it is above the ground. The grid's bottom
    // even when the wall starts at the horizon: switching what is below the horizon on or off does not move the camera
    const bottom = Math.max(band.groundZ, band.eye[2] - band.radius * Math.tan(-GRID.bottomDeg * Math.PI / 180));
    const target = new THREE.Vector3(band.eye[0], band.eye[1], (bottom + top) / 2);
    const facing = this.camera.position.clone().sub(this.controls.target).setZ(0);
    if (facing.lengthSq() < 1e-12) facing.copy(FIRST_VIEW_DIRECTION).setZ(0);
    facing.normalize();
    const direction = facing.clone().multiplyScalar(Math.cos(BAND_VIEW_ELEVATION_RADIANS)).setZ(Math.sin(BAND_VIEW_ELEVATION_RADIANS));
    // The rims of the framed cylinder: its bottom and its wall at the framed altitude, all round
    const rims: THREE.Vector3[] = [];
    for (let step = 0; step < BAND_FRAME_RIM_POINTS; step += 1) {
      const angle = (2 * Math.PI * step) / BAND_FRAME_RIM_POINTS;
      const [x, y] = [band.eye[0] + band.radius * Math.sin(angle), band.eye[1] + band.radius * Math.cos(angle)];
      rims.push(new THREE.Vector3(x, y, bottom), new THREE.Vector3(x, y, top));
    }
    const [width, height] = [this.container.clientWidth, this.container.clientHeight];
    const aspect = width > 0 && height > 0 ? width / height : this.camera.aspect;
    const freeShare = 1 - this.insetPixels() / Math.max(1, width);       // the picture is shifted into the part no panel covers
    const probe = new THREE.PerspectiveCamera(this.camera.fov, aspect, 0.01, 1e9);
    probe.up.set(0, 0, 1);
    const fits = (distance: number) => {
      probe.position.copy(target).addScaledVector(direction, distance);
      probe.lookAt(target);
      probe.updateMatrixWorld();
      return rims.every((point) => {
        const projected = point.clone().project(probe);
        return Math.abs(projected.x) <= freeShare / FRAME_MARGIN && Math.abs(projected.y) <= 1 / FRAME_MARGIN && Math.abs(projected.z) <= 1;
      });
    };
    // The cylinder shrinks on the screen as the camera backs away: the nearest distance at which it fits, by halving
    let [near, far] = [0, band.radius * 50];
    for (let step = 0; step < 40; step += 1) {
      const middle = (near + far) / 2;
      if (fits(middle)) far = middle;
      else near = middle;
    }
    this.moveCamera(target, direction.multiplyScalar(far), true);
  }

  /** Looks straight down on everything visible, with north up the screen. */
  viewTop(): void {
    const { centre, radius } = this.contentSphere();
    this.moveCamera(centre, this.topViewOffset(this.fittingDistance(radius)));
  }

  /** Looks straight down, with north up the screen, about the point it turns about now and from as far as now: the zoom is kept. */
  viewTopAtCurrentZoom(): void {
    const distance = this.camera.position.distanceTo(this.controls.target);
    this.moveCamera(this.controls.target.clone(), this.topViewOffset(distance));
  }

  /** The camera's place from the point it turns about, *distance* away, for a view straight down with north up the screen. */
  private topViewOffset(distance: number): THREE.Vector3 {
    const [northX, northY] = northDirection(this.northDegrees);
    const tilt = Math.sin(TOP_VIEW_TILT_RADIANS);
    return new THREE.Vector3(-northX * tilt, -northY * tilt, Math.cos(TOP_VIEW_TILT_RADIANS)).multiplyScalar(distance);
  }

  /**
   * Calls *listener* with the ray under the pointer, in the frame the layers are built in, as the pointer moves over the canvas and when
   * the camera moves under a still pointer (a zoom by the wheel, a framing), and with null when it leaves. Returns the function that stops
   * the calls.
   */
  onPointerRay(listener: (ray: PointerRay | null) => void): () => void {
    this.pointerRayListeners.add(listener);
    return () => this.pointerRayListeners.delete(listener);
  }

  /**
   * Calls *listener* whenever a mouse button goes down or up on the canvas (up also outside it, while the controls hold the pointer),
   * with the ray under the pointer then, however the browser reports it: a button let go while another is held comes as a move or as
   * the release of the other one. When the browser cancels the pointer or the canvas loses it, each button held is told as released
   * and cancelled. Returns the function that stops the calls.
   */
  onPointerButton(listener: (event: PointerButton) => void): () => void {
    this.pointerButtonListeners.add(listener);
    return () => this.pointerButtonListeners.delete(listener);
  }

  /**
   * While on, the left button belongs to a tool and does not move the camera: the right button orbits, the middle one pans, the wheel
   * zooms, and the cursor is a crosshair. Off: the left button orbits, the right one pans, as at first.
   */
  setToolHoldsLeftButton(on: boolean): void {
    this.controls.mouseButtons = on ? { LEFT: null, MIDDLE: THREE.MOUSE.PAN, RIGHT: THREE.MOUSE.ROTATE }
      : { LEFT: THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.DOLLY, RIGHT: THREE.MOUSE.PAN };
    this.renderer.domElement.style.cursor = on ? "crosshair" : "";
  }

  /** The text shown at the pointer where the layer under it has no label of its own (the view features' squares); null for none. */
  setPointerText(text: string | null): void {
    this.pointerText = text;
    // A pane sets it in answer to the ray under the pointer, which is told before the label is drawn: the label follows at once,
    // not at the next move of the pointer (it showed the text of the place before)
    if (this.labelAt !== null) this.showHoverLabel(text, this.labelAt);
  }

  /** The label at the pointer with *label*, or hidden for none. */
  private showHoverLabel(label: string | null, pointer: { x: number; y: number }): void {
    this.hoverLabel.style.display = label ? "block" : "none";
    if (!label) return;
    this.hoverLabel.textContent = label;
    this.hoverLabel.style.left = `${pointer.x + 12}px`;
    this.hoverLabel.style.top = `${pointer.y + 12}px`;
  }

  /** Calls *listener* now and after every camera change; returns the function that stops the calls. */
  onCameraChange(listener: (camera: CameraState) => void): () => void {
    this.cameraListeners.add(listener);
    listener(this.cameraState());
    return () => this.cameraListeners.delete(listener);
  }

  /**
   * Calls *listener* with the nearest mesh hit in the layer *name* whenever the view is clicked: the left button pressed and released
   * within 5 px and 400 ms, which an orbit drag is not. A click that hits nothing of the layer, or a hidden layer, calls nothing, and
   * so does one whose hit lies behind a visible context or terrain mesh (by more than 5 cm, so a surface lying on one takes it).
   * Returns the function that stops the calls.
   */
  onLayerClick(name: LayerName, listener: (intersection: THREE.Intersection) => void): () => void {
    const listeners = this.clickListeners.get(name) ?? new Set();
    listeners.add(listener);
    this.clickListeners.set(name, listeners);
    return () => { listeners.delete(listener); };
  }

  /**
   * Calls *listener* whenever the view is clicked (as onLayerClick counts a click), wherever: with the place in pixels from the
   * view's top left corner and whether Shift was held. Returns the function that stops the calls.
   */
  onViewClick(listener: (click: ViewClick) => void): () => void {
    this.viewClickListeners.add(listener);
    return () => { this.viewClickListeners.delete(listener); };
  }

  /** Where the local point *point* is drawn, in pixels from the view's top left corner; null when it is behind the camera. */
  toScreen(point: Point3): [number, number] | null {
    this.camera.updateMatrixWorld();
    const projected = new THREE.Vector3(...point).project(this.camera);
    if (projected.z > 1 || projected.z < -1) return null;
    return [((projected.x + 1) / 2) * this.container.clientWidth, ((1 - projected.y) / 2) * this.container.clientHeight];
  }

  /** Where the camera is, in local coordinates (a pick's ray runs from it to the point clicked). */
  cameraPosition(): Point3 {
    return [this.camera.position.x, this.camera.position.y, this.camera.position.z];
  }

  /** The local point on the level plane z = *levelZ* under the pixel (x, y) of the view; null when the ray misses it (looking up). */
  pointOnLevel(x: number, y: number, levelZ: number): Point3 | null {
    const width = Math.max(1, this.container.clientWidth), height = Math.max(1, this.container.clientHeight);
    this.camera.updateMatrixWorld();
    const raycaster = new THREE.Raycaster();
    raycaster.setFromCamera(new THREE.Vector2((x / width) * 2 - 1, -(y / height) * 2 + 1), this.camera);
    const hit = raycaster.ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 0, 1), -levelZ), new THREE.Vector3());
    return hit ? [hit.x, hit.y, levelZ] : null;
  }

  /**
   * What *eye* (local coordinates) sees of *objects* (the context, the terrain and the maximum volume's edges), as a cube map of *faceSize*
   * pixels a face (skyline.ts), whether their layers are shown or not. The caller gives the objects, not the slots: a caller drawn inside
   * the component that fills the slots runs its effects before the slots get their new objects. The scene owns the cube map: the next call
   * frees it, and so does dispose, before the renderer goes. A layer that reads it is to be replaced before the next frame.
   */
  renderSkyline(eye: Point3, objects: readonly THREE.Object3D[], faceSize?: number): THREE.CubeTexture {
    this.skyline?.dispose();
    this.skyline = skylineCubeMap(this.renderer, objects, eye, faceSize);
    return this.skyline.texture;
  }

  describe(): string {
    const shown: LayerDescription[] = [];
    for (const name of LAYER_NAMES) {
      const slot = this.slots.get(name)!;
      if (slot.object && slot.visible) shown.push({ label: messages.layerNames[name], detail: layerHooks(slot.object).summary ?? null, dimmed: slot.dimmed });
    }
    return describeView(shown);
  }

  dispose(): void {
    if (this.frameRequest !== null) cancelAnimationFrame(this.frameRequest);
    this.resizeObserver.disconnect();
    this.controls.dispose();
    for (const slot of this.slots.values()) if (slot.object) disposeLayer(slot.object);
    if (this.grid) disposeLayer(this.grid);
    if (this.ring) disposeLayer(this.ring);
    this.sunShading.dispose();
    this.skyline?.dispose();            // needs the renderer's records, which renderer.dispose clears
    this.skyline = null;
    this.renderer.dispose();
    this.renderer.forceContextLoss();   // dispose alone keeps the WebGL context, and a browser allows only a few at once
    this.renderer.domElement.remove();
    this.hoverLabel.remove();
  }

  // ------------------------------------------------------------------------------------------------------------------------

  private frameSphere(centre: THREE.Vector3, radius: number, instant = false): void {
    const offset = this.camera.position.clone().sub(this.controls.target).normalize().multiplyScalar(this.fittingDistance(radius));
    this.moveCamera(centre, offset, instant);
  }

  /** The covered width on the left, at most half the view, so a wide panel never leaves nothing to frame in. */
  private insetPixels(): number {
    return Math.min(Math.max(0, this.leftInset()), Math.max(1, this.container.clientWidth) / 2);
  }

  private refreshLayers(): void {
    const envelope = this.slots.get("envelope")!, massing = this.slots.get("building_massing")!;
    if (envelope.object) layerHooks(envelope.object).setSeeThrough?.(this.envelopeSeeThrough || (envelope.visible && massing.visible && massing.object !== null));
    for (const [name, slot] of this.slots) {
      if (!slot.object) continue;
      slot.object.visible = slot.visible;
      const [dimmedOpacity, desaturation] = slot.dimmed ? dimmedAppearance(name) : [1, 0];
      applyLayerAppearance(slot.object, dimmedOpacity * (name === "sky_dome" ? this.skyDomeOpacity : 1), desaturation);
    }
    this.fitPixelSizedObjects();
    this.renderer.domElement.setAttribute("aria-label", this.describe());
    this.requestRender();
  }

  /** The solid meshes of the visible layers that cast and catch the sun's shadows. */
  private shadowMeshes(): THREE.Mesh[] {
    const meshes: THREE.Mesh[] = [];
    for (const name of SHADOW_LAYERS) {
      const slot = this.slots.get(name)!;
      if (slot.object && slot.visible) slot.object.traverse((object) => { if (isSolidMesh(object)) meshes.push(object); });
    }
    return meshes;
  }

  /**
   * The ground aids, both built and only the chosen one shown. The grid is sized and placed for the maximum volume (or whatever
   * is in the view without one); the compass ring lies on the rim of the scene hemisphere (R2 2). Without a scene hemisphere
   * (nothing loaded yet) the ring is drawn around the local origin, EMPTY_SCENE_RADIUS_METRES wide, as the grid is.
   */
  private rebuildGroundAids(): void {
    const modelBox = this.modelBox();
    const size = modelBox.isEmpty() ? new THREE.Vector3() : modelBox.getSize(new THREE.Vector3());
    const centre = modelBox.isEmpty() ? new THREE.Vector3() : modelBox.getCenter(new THREE.Vector3());
    const longestSide = Math.max(size.x, size.y, size.z);
    for (const aid of [this.grid, this.ring]) {
      if (!aid) continue;
      this.scene.remove(aid);
      disposeLayer(aid);
    }
    this.grid = groundGrid(groundGridSpacing(longestSide || EMPTY_SCENE_RADIUS_METRES), [centre.x, centre.y]);
    layerHooks(this.grid).applyTheme?.(this.theme);
    this.ring = compassRing(this.sceneHemisphere ?? EMPTY_SCENE_HEMISPHERE, this.northDegrees, this.theme);
    this.scene.add(this.grid, this.ring);
    this.showChosenGroundAid();
    this.fitPixelSizedObjects();
    this.requestRender();
  }

  private showChosenGroundAid(): void {
    if (this.grid) this.grid.visible = this.groundAid === "grid";
    if (this.ring) this.ring.visible = this.groundAid === "compass_ring";
  }

  private boxOf(names: readonly LayerName[], visibleOnly = true): THREE.Box3 {
    const box = new THREE.Box3();
    for (const name of names) {
      const slot = this.slots.get(name)!;
      if (slot.object && (slot.visible || !visibleOnly)) box.expandByObject(slot.object);
    }
    return box;
  }

  /** The maximum volume, shown or not, or whatever is in the view without one: the grid stands on it and the camera orbits about it. */
  private modelBox(): THREE.Box3 {
    const modelLayers = this.slots.get("max_volume")!.object ? ["max_volume" as const] : LAYER_NAMES.filter((name) => name !== "sky_dome" && name !== "sun_path"
      && !SURROUNDING_LAYERS.includes(name));
    return this.boxOf(modelLayers, false);
  }

  /**
   * What the camera frames, centred on the compass ring at the model's middle height, so the orbit turns about the point the ring, the
   * sun path and the sky dome are drawn around (the model's middle without a hemisphere): the sphere reaches every visible layer, the
   * surroundings only when nothing else is shown (they can reach far beyond the site).
   */
  private contentSphere(): { centre: THREE.Vector3; radius: number } {
    const siteBox = this.boxOf(LAYER_NAMES.filter((name) => !SURROUNDING_LAYERS.includes(name)));
    const box = siteBox.isEmpty() ? this.boxOf(SURROUNDING_LAYERS) : siteBox;
    if (box.isEmpty()) return { centre: new THREE.Vector3(), radius: EMPTY_SCENE_RADIUS_METRES };
    const modelBox = this.modelBox();
    const centre = (modelBox.isEmpty() ? box : modelBox).getCenter(new THREE.Vector3());
    if (this.sceneHemisphere !== null) centre.setX(this.sceneHemisphere.centre[0]).setY(this.sceneHemisphere.centre[1]);
    const farthestCorner = new THREE.Vector3(Math.max(centre.x - box.min.x, box.max.x - centre.x), Math.max(centre.y - box.min.y, box.max.y - centre.y),
                                             Math.max(centre.z - box.min.z, box.max.z - centre.z));
    return { centre, radius: Math.max(farthestCorner.length(), 0.5) };
  }

  /** The camera distance at which a sphere of *radius* fills the narrower side of the part of the view no floating panel covers. */
  private fittingDistance(radius: number): number {
    const verticalHalfAngle = (this.camera.fov * Math.PI) / 360;
    const freeShare = 1 - this.insetPixels() / Math.max(1, this.container.clientWidth);
    const horizontalHalfAngle = Math.atan(Math.tan(verticalHalfAngle) * this.camera.aspect * freeShare);
    return (FRAME_MARGIN * radius) / Math.sin(Math.min(verticalHalfAngle, horizontalHalfAngle));
  }

  /** The camera orbits about *target* in every workspace: a floating panel shifts the picture, not the target. */
  private moveCamera(target: THREE.Vector3, offset: THREE.Vector3, instant = false): void {
    const shift = this.insetPixels() / 2;
    if (instant || prefersReducedMotion()) {
      this.cameraMove = null;
      this.userPan.set(0, 0);
      this.setPictureShift(shift);
      this.placeCamera(target, offset);
      return;
    }
    this.cameraMove = {
      startTime: performance.now(),
      fromTarget: this.controls.target.clone(),
      toTarget: target.clone(),
      from: sphericalAboutZ(this.camera.position.clone().sub(this.controls.target)),
      to: sphericalAboutZ(offset),
      fromShift: this.pictureShift,
      toShift: shift,
      fromPan: this.userPan.clone(),
    };
    this.requestRender();
  }

  private setPictureShift(shift: number): void {
    this.pictureShift = shift;
    shiftPicture(this.camera, shift + this.userPan.x, Math.max(1, this.container.clientWidth), Math.max(1, this.container.clientHeight), this.userPan.y);
  }

  /**
   * A pan of the controls moves their target, the point the camera orbits about. It is turned into a shift of the picture, and the
   * camera and the target go back, so the orbit stays about the compass ring's centre however the view is panned.
   */
  private panToPicture(): void {
    if (this.panAnchor === null) return;
    const moved = this.controls.target.clone().sub(this.panAnchor);
    if (moved.lengthSq() < 1e-18) return;
    const right = new THREE.Vector3(1, 0, 0).applyQuaternion(this.camera.quaternion);
    const up = new THREE.Vector3(0, 1, 0).applyQuaternion(this.camera.quaternion);
    const metresPerPixel = metresPerPixelAt(this.camera.position.distanceTo(this.controls.target), this.camera.fov, Math.max(1, this.container.clientHeight));
    const [rightPixels, downPixels] = panAsPictureShift(moved, right, up, metresPerPixel);
    this.userPan.x += rightPixels;
    this.userPan.y += downPixels;
    this.controls.target.sub(moved);
    this.camera.position.sub(moved);
    this.setPictureShift(this.pictureShift);
  }

  private placeCamera(target: THREE.Vector3, offset: THREE.Vector3): void {
    this.controls.target.copy(target);
    this.camera.position.copy(target).add(offset);
    this.controls.update();
    this.cameraChanged();
  }

  private stepCameraMove(now: number): void {
    const move = this.cameraMove!;
    const t = Math.min(1, (now - move.startTime) / CAMERA_MOVE_MILLISECONDS);
    const eased = easeInOut(t);
    let turn = move.to.theta - move.from.theta;
    turn = Math.atan2(Math.sin(turn), Math.cos(turn));        // the shorter way round
    const spherical = new THREE.Spherical(
      move.from.radius + (move.to.radius - move.from.radius) * eased,
      move.from.phi + (move.to.phi - move.from.phi) * eased,
      move.from.theta + turn * eased,
    );
    if (t >= 1) this.cameraMove = null;
    this.userPan.copy(move.fromPan).multiplyScalar(1 - eased);         // a framing takes the pan back to the middle
    this.setPictureShift(move.fromShift + (move.toShift - move.fromShift) * eased);
    this.placeCamera(move.fromTarget.clone().lerp(move.toTarget, eased), offsetOf(spherical));
  }

  private cameraState(): CameraState {
    const forward = this.camera.getWorldDirection(new THREE.Vector3());
    const screenUp = new THREE.Vector3(0, 1, 0).applyQuaternion(this.camera.quaternion);
    const heightPixels = Math.max(1, this.container.clientHeight);
    return {
      ...cameraOrientation(forward.toArray(), screenUp.toArray()),
      metresPerPixel: metresPerPixelAt(this.camera.position.distanceTo(this.controls.target), this.camera.fov, heightPixels),
    };
  }

  private cameraChanged(): void {
    const distance = this.camera.position.distanceTo(this.controls.target);
    this.camera.near = Math.max(0.01, distance / 1000);
    this.camera.far = distance * 20 + 4000;         // the grid reaches 1 km past the model
    this.camera.updateProjectionMatrix();
    for (const slot of this.slots.values()) if (slot.object) layerHooks(slot.object).followCamera?.(this.camera.position);
    // A still pointer is over something else now (a zoom by the wheel, a framing): its ray is told again in the frame drawn next
    this.pendingHover ??= this.pointerAt;
    const state = this.cameraState();
    for (const listener of this.cameraListeners) listener(state);
    this.requestRender();
  }

  private resize(): void {
    const width = Math.max(1, this.container.clientWidth), height = Math.max(1, this.container.clientHeight);
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    this.setPictureShift(this.cameraMove ? this.pictureShift : this.insetPixels() / 2);
    this.camera.updateProjectionMatrix();
    this.fitPixelSizedObjects();
    this.cameraChanged();
  }

  /** The 3 px lines and the labels are sized in pixels and need the size of the view. */
  private fitPixelSizedObjects(): void {
    const width = Math.max(1, this.container.clientWidth), height = Math.max(1, this.container.clientHeight);
    this.scene.traverse((object) => {
      const material = (object as THREE.Mesh).material;
      if (material instanceof LineMaterial) material.resolution.set(width, height);
    });
    fitTextSpritesToView(this.scene, height, this.camera.fov);
  }

  private queueHover(event: PointerEvent): void {
    const bounds = this.renderer.domElement.getBoundingClientRect();
    this.pendingHover = { x: event.clientX - bounds.left, y: event.clientY - bounds.top };
    this.pointerAt = this.pendingHover;
    this.requestRender();
  }

  /** The hover label of the layer under the pointer (the storey of the building massing), else the text the pane gave for the pointer. */
  private updateHover(): void {
    const pointer = this.pendingHover;
    this.pendingHover = null;
    if (!pointer) return;
    this.camera.updateMatrixWorld();
    const raycaster = new THREE.Raycaster();
    const width = this.container.clientWidth, height = this.container.clientHeight;
    raycaster.setFromCamera(new THREE.Vector2((pointer.x / width) * 2 - 1, -(pointer.y / height) * 2 + 1), this.camera);
    const { origin, direction } = raycaster.ray;
    for (const listener of [...this.pointerRayListeners]) listener({ origin: origin.toArray(), direction: direction.toArray() });
    const massing = this.slots.get("building_massing")!;
    let label: string | null = null;
    const hoverLabelOf = massing.object && layerHooks(massing.object).hoverLabel;
    if (massing.object && massing.visible && hoverLabelOf) {
      const hit = raycaster.intersectObject(massing.object, true).find((intersection) => intersection.object instanceof THREE.Mesh);
      label = hit ? hoverLabelOf(hit) : null;
    }
    // Where the label shows the pane's text (no label of a layer there), a later setPointerText draws it again
    this.labelAt = label === null ? pointer : null;
    this.showHoverLabel(label ?? this.pointerText, pointer);
  }

  /** Tells the listeners each button that went down or up between the buttons held before and *held* now. */
  private tellPointerButtons(event: PointerEvent, held: number, cancelled = false): void {
    const before = this.buttonsHeld;
    this.buttonsHeld = held;
    if (held === 0) this.pressedOnCanvas = false;
    if (this.pointerButtonListeners.size === 0 || before === held) return;
    const ray = this.rayAt(event);
    BUTTON_BITS.forEach((bit, button) => {
      if ((before & bit) === (held & bit)) return;
      for (const listener of [...this.pointerButtonListeners]) listener({ down: (held & bit) !== 0, button, ray, alt: event.altKey, cancelled });
    });
  }

  private cancelPointerButtons(event: PointerEvent): void {
    this.tellPointerButtons(event, 0, true);
  }

  /** The ray under the pointer of *event*; null when the view has no size. */
  private rayAt(event: PointerEvent): PointerRay | null {
    const bounds = this.renderer.domElement.getBoundingClientRect();
    if (bounds.width === 0 || bounds.height === 0) return null;
    this.camera.updateMatrixWorld();
    const raycaster = new THREE.Raycaster();
    raycaster.setFromCamera(new THREE.Vector2(((event.clientX - bounds.left) / bounds.width) * 2 - 1, -((event.clientY - bounds.top) / bounds.height) * 2 + 1), this.camera);
    return { origin: raycaster.ray.origin.toArray(), direction: raycaster.ray.direction.toArray() };
  }

  private released(event: PointerEvent): void {
    const press = this.press;
    this.press = null;
    if (!press || event.button !== 0) return;
    const moved = Math.hypot(event.clientX - press.x, event.clientY - press.y);
    if (moved > CLICK_MAX_PIXELS || performance.now() - press.time > CLICK_MAX_MILLISECONDS) return;
    const bounds = this.renderer.domElement.getBoundingClientRect();
    if (bounds.width === 0 || bounds.height === 0) return;
    const click: ViewClick = { x: event.clientX - bounds.left, y: event.clientY - bounds.top, shift: event.shiftKey };
    for (const listener of [...this.viewClickListeners]) listener(click);
    this.camera.updateMatrixWorld();          // the camera may have moved since the last frame
    const raycaster = new THREE.Raycaster();
    raycaster.setFromCamera(new THREE.Vector2(((event.clientX - bounds.left) / bounds.width) * 2 - 1, -((event.clientY - bounds.top) / bounds.height) * 2 + 1), this.camera);
    const nearestMeshHit = (name: LayerName): THREE.Intersection | undefined => {
      const slot = this.slots.get(name)!;
      if (!slot.object || !slot.visible) return undefined;
      slot.object.updateMatrixWorld(true);
      return raycaster.intersectObject(slot.object, true).find((intersection) => intersection.object instanceof THREE.Mesh);
    };
    for (const [name, listeners] of this.clickListeners) {
      if (listeners.size === 0) continue;
      const hit = nearestMeshHit(name);
      if (!hit) continue;
      const occluders = CLICK_OCCLUDING_LAYERS.filter((occluding) => occluding !== name).map(nearestMeshHit);
      const nearestOccluder = Math.min(...occluders.map((occluder) => occluder?.distance ?? Infinity));
      if (hit.distance > nearestOccluder + CLICK_OCCLUSION_TOLERANCE_METRES) continue;
      for (const listener of [...listeners]) listener(hit);
    }
  }

  private requestRender(): void {
    if (this.frameRequest !== null) return;
    this.frameRequest = requestAnimationFrame((now) => {
      this.frameRequest = null;
      if (this.cameraMove) this.stepCameraMove(now);
      if (this.pendingHover) this.updateHover();
      this.sunShading.prepare();
      this.renderer.render(this.scene, this.camera);
      if (this.cameraMove) this.requestRender();
    });
  }
}
