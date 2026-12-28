// The pure helpers of the scene, and the clicks of the real ViewerScene: jsdom has no WebGL, so the renderer is replaced by one
// that draws nothing, and the container and the canvas are given the size of a view.
import * as THREE from "three";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { addStyleSheetForTest } from "../viewer_overlays/render_for_test";
import { cameraOrientation, describeView, metresPerPixelAt, nextGroundAid, panAsPictureShift, pictureViewOf, shiftPicture, ViewerScene, type CameraState, type PointerRay } from "./scene";

// What the renderer and the skyline's render targets were asked to free, in order
const freed = vi.hoisted(() => [] as string[]);

vi.mock("three", async (importOriginal) => {
  const three = await importOriginal<typeof import("three")>();
  class RendererThatDrawsNothing {
    readonly domElement = document.createElement("canvas");
    readonly shadowMap = { enabled: false, type: 0 };
    setPixelRatio(): void {}
    setSize(): void {}
    render(): void {}
    dispose(): void { freed.push("renderer"); }
    forceContextLoss(): void { freed.push("context"); }
  }
  return { ...three, WebGLRenderer: RendererThatDrawsNothing };
});

// The skyline's render target, without a GPU: its dispose is recorded under the eye's height
vi.mock("./skyline", async (importOriginal) => {
  const three = await import("three");
  return {
    ...(await importOriginal<typeof import("./skyline")>()),
    skylineCubeMap: (_renderer: unknown, _objects: unknown, eye: [number, number, number]) =>
      ({ texture: new three.CubeTexture(), dispose: () => freed.push(`skyline at ${eye[2]}`) }),
  };
});

test("camera yaw is the clockwise turn from the top view with +Y up the screen", () => {
  expect(cameraOrientation([0, 0, -1], [0, 1, 0])).toEqual({ yawDegrees: 0, elevationDegrees: 90 });
  const turned = cameraOrientation([0, 0, -1], [Math.sin(Math.PI / 6), Math.cos(Math.PI / 6), 0]);
  expect(turned.yawDegrees).toBeCloseTo(30);
  const level = cameraOrientation([-1, 0, 0], [0, 0, 1]);       // looking along -X
  expect(level.yawDegrees).toBeCloseTo(270);
  expect(level.elevationDegrees).toBeCloseTo(0);
});

test("a shifted picture puts what the camera looks at to the right by the shift, and a shift of 0 clears it", () => {
  const camera = new THREE.PerspectiveCamera(45, 1000 / 800, 1, 1000);
  camera.position.set(0, -100, 0);
  camera.up.set(0, 0, 1);
  camera.lookAt(0, 0, 0);
  camera.updateMatrixWorld();
  shiftPicture(camera, 150, 1000, 800);
  const projected = new THREE.Vector3(0, 0, 0).project(camera);
  expect((projected.x + 1) / 2 * 1000).toBeCloseTo(650, 6);     // 150 px right of the middle of 1000 px
  expect(projected.y).toBeCloseTo(0, 9);
  shiftPicture(camera, 0, 1000, 800);
  expect(camera.view?.enabled ?? false).toBe(false);
  expect(new THREE.Vector3(0, 0, 0).project(camera).x).toBeCloseTo(0, 9);
});

test("metres per pixel at the orbit target", () => {
  expect(metresPerPixelAt(100, 90, 1000)).toBeCloseTo(0.2);
});

test("the accessible name lists the layers on screen with their counts and states", () => {
  expect(describeView([])).toBe("3D view, empty.");
  expect(describeView([
    { label: "Maximum volume", detail: null, dimmed: false },
    { label: "Kept voxels", detail: "16 126 voxels", dimmed: true },
  ])).toBe("3D view showing: Maximum volume; Kept voxels, 16 126 voxels, out of date.");
});

test("the ground aid button cycles off, ground grid, compass ring, and back to off", () => {
  expect(nextGroundAid("off")).toBe("grid");
  expect(nextGroundAid("grid")).toBe("compass_ring");
  expect(nextGroundAid("compass_ring")).toBe("off");
});

// Clicks on a layer -------------------------------------------------------------------------------------------------------------

const VIEW_WIDTH = 800, VIEW_HEIGHT = 600;

let removeTokens: () => void = () => {};
let viewer: ViewerScene | null = null;

beforeEach(() => {
  removeTokens = addStyleSheetForTest("src/theme/tokens.css");
  vi.stubGlobal("ResizeObserver", class { observe(): void {} disconnect(): void {} });
  vi.stubGlobal("matchMedia", () => ({ matches: true }));          // prefers-reduced-motion: camera moves are instant
  const textContext = { font: "", fillStyle: "", textBaseline: "", measureText: () => ({ width: 40 }), fillText: () => {} };      // for the text of the ground grid
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(((kind: string) => (kind === "2d" ? textContext : null)) as never);
  vi.spyOn(HTMLCanvasElement.prototype, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 0, VIEW_WIDTH, VIEW_HEIGHT));
  Object.assign(HTMLCanvasElement.prototype, { setPointerCapture: () => {}, releasePointerCapture: () => {}, hasPointerCapture: () => false });
});

afterEach(() => {
  viewer?.dispose();
  viewer = null;
  removeTokens();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

/** A scene whose "inspect_surfaces" layer is a 4 m cube at the origin, framed so the middle of the view looks at it. */
function viewerWithACube(): { scene: ViewerScene; canvas: HTMLCanvasElement; cube: THREE.Mesh } {
  const container = document.createElement("div");
  Object.defineProperty(container, "clientWidth", { value: VIEW_WIDTH });
  Object.defineProperty(container, "clientHeight", { value: VIEW_HEIGHT });
  const scene = new ViewerScene(container);
  viewer = scene;
  const cube = new THREE.Mesh(new THREE.BoxGeometry(4, 4, 4), new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }));
  scene.setLayer("inspect_surfaces", cube);
  return { scene, canvas: container.querySelector("canvas")!, cube };
}

function pointer(canvas: HTMLCanvasElement, type: "pointerdown" | "pointerup", x: number, y: number, button = 0): void {
  canvas.dispatchEvent(new MouseEvent(type, { clientX: x, clientY: y, button, bubbles: true }));
}

test("a pointerdown and a pointerup at the same place is a click: the listener gets the nearest mesh of the layer that was hit", () => {
  const { scene, canvas, cube } = viewerWithACube();
  const clicked: THREE.Intersection[] = [];
  scene.onLayerClick("inspect_surfaces", (intersection) => clicked.push(intersection));
  pointer(canvas, "pointerdown", 400, 300);
  pointer(canvas, "pointerup", 400, 300);
  expect(clicked).toHaveLength(1);
  expect(clicked[0].object).toBe(cube);
  expect(clicked[0].faceIndex).toBeGreaterThanOrEqual(0);
});

test("a pointer that moved 20 px between pointerdown and pointerup is an orbit drag, not a click; 3 px is a click", () => {
  const { scene, canvas } = viewerWithACube();
  const listener = vi.fn();
  scene.onLayerClick("inspect_surfaces", listener);
  pointer(canvas, "pointerdown", 400, 300);
  pointer(canvas, "pointerup", 420, 300);
  expect(listener).not.toHaveBeenCalled();
  pointer(canvas, "pointerdown", 400, 300);
  pointer(canvas, "pointerup", 402, 302);
  expect(listener).toHaveBeenCalledTimes(1);
});

test("a press held for more than 400 ms is not a click, and a right button press is not one either", () => {
  const { scene, canvas } = viewerWithACube();
  const listener = vi.fn();
  scene.onLayerClick("inspect_surfaces", listener);
  let now = 1000;
  vi.spyOn(performance, "now").mockImplementation(() => now);
  pointer(canvas, "pointerdown", 400, 300);
  now += 401;
  pointer(canvas, "pointerup", 400, 300);
  expect(listener).not.toHaveBeenCalled();
  pointer(canvas, "pointerdown", 400, 300, 2);
  pointer(canvas, "pointerup", 400, 300, 2);
  expect(listener).not.toHaveBeenCalled();
  pointer(canvas, "pointerdown", 400, 300);
  now += 399;
  pointer(canvas, "pointerup", 400, 300);
  expect(listener).toHaveBeenCalledTimes(1);
});

test("a click that hits nothing of the layer, a layer that is hidden, and a listener that was removed do not call the listener", () => {
  const { scene, canvas } = viewerWithACube();
  const listener = vi.fn();
  const stop = scene.onLayerClick("inspect_surfaces", listener);
  const other = vi.fn();
  scene.onLayerClick("test_surfaces", other);
  const click = (x: number, y: number) => { pointer(canvas, "pointerdown", x, y); pointer(canvas, "pointerup", x, y); };
  click(5, 5);                                   // the corner of the view, beside the cube
  expect(listener).not.toHaveBeenCalled();
  scene.setLayerVisible("inspect_surfaces", false);
  click(400, 300);
  expect(listener).not.toHaveBeenCalled();
  scene.setLayerVisible("inspect_surfaces", true);
  click(400, 300);
  expect(listener).toHaveBeenCalledTimes(1);
  expect(other).not.toHaveBeenCalled();
  stop();
  click(400, 300);
  expect(listener).toHaveBeenCalledTimes(1);
});

/** A 2 m square test surface facing up at height *z*, centred on the origin, as the only mesh of a layer. */
function squareAt(z: number): THREE.Mesh {
  const square = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }));
  square.position.set(0, 0, z);
  return square;
}

/** A scene seen from straight above with a 4 m context box from z 0 to 4 under the middle of the view and *surface* as the test surfaces. */
function viewerWithAContextBox(surface: THREE.Mesh): { scene: ViewerScene; canvas: HTMLCanvasElement } {
  const { scene, canvas } = viewerWithACube();
  scene.setLayer("inspect_surfaces", surface);
  const box = new THREE.Mesh(new THREE.BoxGeometry(4, 4, 4), new THREE.MeshBasicMaterial());
  box.position.set(0, 0, 2);
  scene.setLayer("context", box);
  scene.frameBox([-5, -5, 0], [5, 5, 5]);
  scene.viewTop();
  return { scene, canvas };
}

test("a click on a context building does not reach a test surface behind it", () => {
  const { scene, canvas } = viewerWithAContextBox(squareAt(1));         // inside the box, under its roof
  const listener = vi.fn();
  scene.onLayerClick("inspect_surfaces", listener);
  pointer(canvas, "pointerdown", 400, 300);
  pointer(canvas, "pointerup", 400, 300);
  expect(listener).not.toHaveBeenCalled();
  scene.setLayerVisible("context", false);                              // a hidden layer hides nothing
  pointer(canvas, "pointerdown", 400, 300);
  pointer(canvas, "pointerup", 400, 300);
  expect(listener).toHaveBeenCalledTimes(1);
});

test("a click on a test surface lying on a face of a context building reaches it", () => {
  const { scene, canvas } = viewerWithAContextBox(squareAt(4));         // on the roof of the box
  const listener = vi.fn();
  scene.onLayerClick("inspect_surfaces", listener);
  pointer(canvas, "pointerdown", 400, 300);
  pointer(canvas, "pointerup", 400, 300);
  expect(listener).toHaveBeenCalledTimes(1);
});

test("frameBox puts the camera where frameAll would for a layer of that box: a box a tenth the size is seen from a tenth the distance", () => {
  const { scene } = viewerWithACube();
  const metresPerPixel: number[] = [];
  scene.onCameraChange((camera) => metresPerPixel.push(camera.metresPerPixel));
  scene.frameBox([-10, -10, -10], [10, 10, 10]);
  const wide = metresPerPixel[metresPerPixel.length - 1];
  scene.frameBox([-1, -1, -1], [1, 1, 1]);
  const close = metresPerPixel[metresPerPixel.length - 1];
  expect(close / wide).toBeCloseTo(0.1, 2);
  scene.frameBox([-10, -10, -10], [10, 10, 10]);
  expect(metresPerPixel[metresPerPixel.length - 1]).toBeCloseTo(wide);
});

test("framing beside a panel: the free part of the view sets the distance, the model is centred in it, and the panel counts for at most half", () => {
  const { scene, canvas, cube } = viewerWithACube();
  const metresPerPixel: number[] = [];
  scene.onCameraChange((camera) => metresPerPixel.push(camera.metresPerPixel));
  const framedWith = (insetPixels: number) => {
    scene.setLeftInsetSource(() => insetPixels);
    scene.frameAll(true);
    return metresPerPixel[metresPerPixel.length - 1];
  };
  const clear = framedWith(0);
  const beside = framedWith(VIEW_WIDTH * 0.375);
  expect(beside).toBeGreaterThan(clear);                    // the cube fits the narrower free part
  // The cube's centre is drawn at the middle of the free part, not of the whole view
  const clicked: THREE.Intersection[] = [];
  scene.onLayerClick("inspect_surfaces", (intersection) => clicked.push(intersection));
  const freeMiddle = VIEW_WIDTH * 0.375 + (VIEW_WIDTH * 0.625) / 2;
  pointer(canvas, "pointerdown", freeMiddle, VIEW_HEIGHT / 2);
  pointer(canvas, "pointerup", freeMiddle, VIEW_HEIGHT / 2);
  expect(clicked.map((hit) => hit.object)).toEqual([cube]);
  pointer(canvas, "pointerdown", VIEW_WIDTH * 0.1, VIEW_HEIGHT / 2);
  pointer(canvas, "pointerup", VIEW_WIDTH * 0.1, VIEW_HEIGHT / 2);
  expect(clicked).toHaveLength(1);                          // under the panel there is nothing
  // A panel wider than half the view counts as half
  expect(framedWith(VIEW_WIDTH * 0.9)).toBeCloseTo(framedWith(VIEW_WIDTH * 0.5), 9);
});

test("the picture follows the panels: a panel that goes away after framing brings the orbit point back to the middle, the camera unmoved", () => {
  const { scene, canvas, cube } = viewerWithACube();
  let insetPixels = VIEW_WIDTH * 0.375;
  scene.setLeftInsetSource(() => insetPixels);
  scene.frameAll(true);
  const { camera } = scene as unknown as { camera: THREE.PerspectiveCamera };
  const placed = camera.position.clone();
  const clicked: THREE.Intersection[] = [];
  scene.onLayerClick("inspect_surfaces", (intersection) => clicked.push(intersection));
  const clickAt = (x: number) => {
    pointer(canvas, "pointerdown", x, VIEW_HEIGHT / 2);
    pointer(canvas, "pointerup", x, VIEW_HEIGHT / 2);
  };
  insetPixels = 0;                                           // the panel now lies beside the view (a wider window)
  scene.fitPictureToPanels();
  expect(camera.position.toArray()).toEqual(placed.toArray());
  clickAt(VIEW_WIDTH / 2);
  expect(clicked.map((hit) => hit.object)).toEqual([cube]);  // drawn in the middle of the whole view
  insetPixels = VIEW_WIDTH * 0.375;                          // and back over it
  scene.fitPictureToPanels();
  clickAt(VIEW_WIDTH * 0.375 + (VIEW_WIDTH * 0.625) / 2);
  expect(clicked).toHaveLength(2);
});

test("framing orbits about the maximum volume, however far the other visible layers reach, and still fits them", () => {
  const { scene } = viewerWithACube();
  const box = (centre: [number, number, number], side: number) => {
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(side, side, side));
    mesh.position.set(...centre);
    mesh.updateMatrixWorld();
    return mesh;
  };
  scene.setLayer("max_volume", box([5, 5, 10], 10));
  scene.setLayer("sky_dome", box([5, -20, 60], 100));
  const { camera, controls } = scene as unknown as { camera: THREE.PerspectiveCamera; controls: { target: THREE.Vector3 } };

  scene.frameAll(true);
  expect(controls.target.toArray()).toEqual([5, 5, 10]);
  const framed = camera.position.distanceTo(controls.target);
  scene.setLayerVisible("max_volume", false);               // a hidden maximum volume stays the orbit point
  scene.frameAll(true);
  expect(controls.target.toArray()).toEqual([5, 5, 10]);
  scene.setLayerVisible("max_volume", true);

  scene.setLayer("sky_dome", null);
  scene.frameAll(true);
  expect(camera.position.distanceTo(controls.target)).toBeLessThan(framed);     // the dome's reach counted in the distance
});

test("with a scene hemisphere the orbit turns about the centre of the compass ring, at the middle height of the model", () => {
  const { scene } = viewerWithACube();
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(10, 10, 20));
  mesh.position.set(5, 5, 10);
  mesh.updateMatrixWorld();
  scene.setLayer("max_volume", mesh);
  scene.setSceneHemisphere({ centre: [40, 30, 0], radius: 60 });
  const { controls } = scene as unknown as { controls: { target: THREE.Vector3 } };

  scene.frameAll(true);
  expect(controls.target.distanceTo(new THREE.Vector3(40, 30, 10))).toBeLessThan(1e-9);
  scene.viewTop();
  scene.setSceneHemisphere(null);
  scene.frameAll(true);
  expect(controls.target.toArray()).toEqual([5, 5, 10]);
});

test("the top view at the current zoom looks straight down, north up the screen, about the same point from the same distance", () => {
  const { scene } = viewerWithACube();
  scene.frameAll(true);
  const { camera, controls } = scene as unknown as { camera: THREE.PerspectiveCamera; controls: { target: THREE.Vector3; update(): void } };
  camera.position.copy(controls.target).add(new THREE.Vector3(3, -4, 2));      // zoomed in to 5.39 m, looking from the south-east
  controls.update();
  const [target, distance] = [controls.target.clone(), camera.position.distanceTo(controls.target)];
  scene.setNorth(30);
  scene.viewTopAtCurrentZoom();
  expect(controls.target.distanceTo(target)).toBeLessThan(1e-9);
  expect(camera.position.distanceTo(controls.target)).toBeCloseTo(distance, 9);
  const states: CameraState[] = [];
  scene.onCameraChange((state) => states.push(state));
  expect(states[0].elevationDegrees).toBeCloseTo(90, 0);     // 0.06 degrees off, as the top view
  expect(states[0].yawDegrees).toBeCloseTo(30, 6);       // north, 30 degrees clockwise from +Y, is up the screen
});

test("a compass ring that moves after the first framing (the test surfaces load later) takes the orbit point with it, the view not turned", () => {
  const { scene } = viewerWithACube();
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(10, 10, 20));
  mesh.position.set(5, 5, 10);
  mesh.updateMatrixWorld();
  scene.setLayer("max_volume", mesh);
  scene.setSceneHemisphere({ centre: [5, 5, 0], radius: 20 });
  const { camera, controls } = scene as unknown as { camera: THREE.PerspectiveCamera; controls: { target: THREE.Vector3 } };
  scene.frameAll(true);
  const offset = camera.position.clone().sub(controls.target);
  scene.setSceneHemisphere({ centre: [40, 30, 0], radius: 60 });          // a test surface far out widens the ring
  expect(controls.target.distanceTo(new THREE.Vector3(40, 30, 10))).toBeLessThan(1e-9);
  expect(camera.position.clone().sub(controls.target).distanceTo(offset)).toBeLessThan(1e-9);
});

test("a pan of the controls is turned into a shift of the picture: the orbit point stays, what it looks at moves on the screen", () => {
  const { scene } = viewerWithACube();
  scene.frameAll(true);
  const controls = (scene as unknown as { controls: { target: THREE.Vector3; object: THREE.PerspectiveCamera; dispatchEvent(event: { type: string }): void } }).controls;
  const orbitPoint = controls.target.clone();
  const before = scene.toScreen([0, 0, 0])!;
  const camera = controls.object;
  const right = new THREE.Vector3(1, 0, 0).applyQuaternion(camera.quaternion);
  controls.dispatchEvent({ type: "start" });
  // What OrbitControls does on a drag to the right: the camera and its target move left
  const moved = right.clone().multiplyScalar(-2);
  controls.target.add(moved);
  camera.position.add(moved);
  controls.dispatchEvent({ type: "change" });
  controls.dispatchEvent({ type: "end" });
  expect(controls.target.distanceTo(orbitPoint)).toBeLessThan(1e-9);
  const after = scene.toScreen([0, 0, 0])!;
  expect(after[0] - before[0]).toBeGreaterThan(5);          // the picture moved right, with the drag
  expect(Math.abs(after[1] - before[1])).toBeLessThan(1e-6);
  scene.frameAll(true);                                      // a framing takes the pan back
  expect(scene.toScreen([0, 0, 0])![0]).toBeCloseTo(before[0], 6);
});

test("a picture's view looks at the middle of what the screen shows, and stands farther back when the picture is narrower", () => {
  // From the south, 100 m away, half a metre a pixel; the picture is panned 20 px to the right and 10 px down
  const screen = { turnsAbout: new THREE.Vector3(0, 0, 5), offset: new THREE.Vector3(0, -100, 0), screenRight: new THREE.Vector3(1, 0, 0), screenUp: new THREE.Vector3(0, 0, 1),
                   pan: [20, 10] as const, metresPerPixel: 0.5, freeAspect: 1 };
  expect(pictureViewOf(screen, 5 / 3)).toEqual({ position: [-10, -100, 10], target: [-10, 0, 10] });
  expect(pictureViewOf({ ...screen, pan: [0, 0], freeAspect: 2 }, 1)).toEqual({ position: [0, -200, 5], target: [0, 0, 5] });
});

test("a view taken for a picture and shown again puts the camera where it was", () => {
  const { scene } = viewerWithACube();
  scene.showView({ position: [30, -40, 20], target: [1, 2, 3] });
  const again = scene.pictureView(1000);                  // a picture wide enough for all the screen shows
  again.position.forEach((value, axis) => expect(value).toBeCloseTo([30, -40, 20][axis], 6));
  again.target.forEach((value, axis) => expect(value).toBeCloseTo([1, 2, 3][axis], 6));
});

test("a pan's movement as pixels: right of the screen for a move left, down for a move up", () => {
  const right = new THREE.Vector3(1, 0, 0), up = new THREE.Vector3(0, 0, 1);
  expect(panAsPictureShift(new THREE.Vector3(-2, 0, 0), right, up, 0.5)).toEqual([4, 0]);
  expect(panAsPictureShift(new THREE.Vector3(0, 0, 1), right, up, 0.5)).toEqual([-0, 2]);
});

test("the scene frees a skyline when it makes the next, and on dispose frees the last before the renderer, then lets go of the WebGL context", () => {
  const { scene } = viewerWithACube();
  freed.length = 0;
  scene.renderSkyline([0, 0, 1], []);
  scene.renderSkyline([0, 0, 2], []);
  expect(freed).toEqual(["skyline at 1"]);
  scene.dispose();
  viewer = null;
  expect(freed).toEqual(["skyline at 1", "skyline at 2", "renderer", "context"]);
});

// The tools of the window of the view features ----------------------------------------------------------------------------------

test("a button pressed and released tells the listeners which, with the ray under the pointer and whether Alt was held", () => {
  const { scene, canvas } = viewerWithACube();
  const told: { down: boolean; button: number; alt: boolean; hit: [number, number, number] | null }[] = [];
  // Where the ray meets the cube (4 m wide, at the origin)
  const cubeBox = new THREE.Box3(new THREE.Vector3(-2, -2, -2), new THREE.Vector3(2, 2, 2));
  const hitOf = (ray: PointerRay) => new THREE.Ray(new THREE.Vector3(...ray.origin), new THREE.Vector3(...ray.direction).normalize())
    .intersectBox(cubeBox, new THREE.Vector3())?.toArray() ?? null;
  const stop = scene.onPointerButton(({ down, button, ray, alt }) => told.push({ down, button, alt, hit: hitOf(ray!) }));
  canvas.dispatchEvent(new MouseEvent("pointerdown", { clientX: 400, clientY: 300, button: 0, bubbles: true }));
  canvas.dispatchEvent(new MouseEvent("pointerup", { clientX: 400, clientY: 300, button: 0, altKey: true, bubbles: true }));
  expect(told.map(({ down, button, alt }) => [down, button, alt])).toEqual([[true, 0, false], [false, 0, true]]);
  // the middle of the view looks at the cube: the ray meets its surface, 2 m from its middle
  expect(Math.max(...told[0].hit!.map(Math.abs))).toBeCloseTo(2, 6);
  stop();
  pointer(canvas, "pointerdown", 400, 300, 2);
  expect(told).toHaveLength(2);
});

test("while a tool holds the left button the right one orbits, the middle one pans and the cursor is a crosshair; then back", () => {
  const { scene, canvas } = viewerWithACube();
  const controls = (scene as unknown as { controls: { mouseButtons: Record<string, number | null> } }).controls;
  scene.setToolHoldsLeftButton(true);
  expect(controls.mouseButtons).toEqual({ LEFT: null, MIDDLE: THREE.MOUSE.PAN, RIGHT: THREE.MOUSE.ROTATE });
  expect(canvas.style.cursor).toBe("crosshair");
  scene.setToolHoldsLeftButton(false);
  expect(controls.mouseButtons).toEqual({ LEFT: THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.DOLLY, RIGHT: THREE.MOUSE.PAN });
  expect(canvas.style.cursor).toBe("");
});

test("turnToFirstView looks from the first direction again after the band was framed from lower down", () => {
  const { scene } = viewerWithACube();
  scene.frameAll(true);
  const before = scene.toScreen([1, 1, 1])!;
  scene.frameBand({ eye: [0, 0, 1.5], radius: 100, groundZ: 0, bottomDeg: -30 });
  scene.frameAll(true);
  expect(scene.toScreen([1, 1, 1])![1]).not.toBeCloseTo(before[1], 1);
  scene.turnToFirstView();
  scene.frameAll(true);
  scene.toScreen([1, 1, 1])!.forEach((value, axis) => expect(value).toBeCloseTo(before[axis], 3));
});

test.each([[1.5], [30], [120]])("frameBand fits the whole cylinder, its width and the wall from the ground (or its bottom) up to 25 degrees, with the eye %s m up", (eyeHeight) => {
  const { scene } = viewerWithACube();
  const band = { eye: [10, 20, eyeHeight] as [number, number, number], radius: 100, groundZ: 0, bottomDeg: -30 };
  const top = eyeHeight + band.radius * Math.tan(25 * Math.PI / 180);
  const bottom = Math.max(0, eyeHeight - band.radius * Math.tan(30 * Math.PI / 180));       // the ground, or the wall's bottom when higher
  scene.frameBand(band);
  const rims: [number, number][] = [];
  for (let step = 0; step < 360; step += 5) {
    const [x, y] = [band.eye[0] + band.radius * Math.sin((step * Math.PI) / 180), band.eye[1] + band.radius * Math.cos((step * Math.PI) / 180)];
    for (const z of [bottom, top]) rims.push(scene.toScreen([x, y, z])!);
  }
  for (const [x, y] of rims) {
    expect(x).toBeGreaterThanOrEqual(0);
    expect(x).toBeLessThanOrEqual(VIEW_WIDTH);
    expect(y).toBeGreaterThanOrEqual(0);
    expect(y).toBeLessThanOrEqual(VIEW_HEIGHT);
  }
  // As near as that allows: the cylinder fills the width or the height of the view, but for the margin
  const widthShare = Math.max(...rims.map(([x]) => Math.abs(x - VIEW_WIDTH / 2))) / (VIEW_WIDTH / 2);
  const heightShare = Math.max(...rims.map(([, y]) => Math.abs(y - VIEW_HEIGHT / 2))) / (VIEW_HEIGHT / 2);
  expect(Math.max(widthShare, heightShare)).toBeCloseTo(1 / 1.1, 2);
  // looking at the axis from the side the camera looked from (the south-south-west) and from outside the cylinder
  expect(scene.toScreen([band.eye[0], band.eye[1], top / 2])![0]).toBeCloseTo(VIEW_WIDTH / 2, 0);
  const [cameraX, cameraY] = scene.cameraPosition();
  expect(Math.hypot(cameraX - band.eye[0], cameraY - band.eye[1])).toBeGreaterThan(band.radius);
  expect(cameraY).toBeLessThan(band.eye[1]);
});

test("a pointer text set after the ray was told (as a pane does, in answer to the ray) shows at once, not at the next move", () => {
  const frames: FrameRequestCallback[] = [];
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => frames.push(callback));
  const drawFrames = () => { while (frames.length > 0) frames.shift()!(performance.now()); };
  const { scene, canvas } = viewerWithACube();
  drawFrames();
  const label = () => [...canvas.parentElement!.querySelectorAll<HTMLElement>("div")].find((element) => element.textContent === "Sea" || element.textContent === "Hills");
  canvas.dispatchEvent(new MouseEvent("pointermove", { clientX: 600, clientY: 300, bubbles: true }));
  drawFrames();
  scene.setPointerText("Sea");                 // set once the ray under the pointer is known
  expect(label()?.textContent).toBe("Sea");
  expect(label()!.style.display).toBe("block");
  scene.setPointerText("Hills");
  expect(label()?.textContent).toBe("Hills");
  scene.setPointerText(null);
  expect([...canvas.parentElement!.querySelectorAll<HTMLElement>("div")].some((element) => element.style.display === "block" && element.textContent === "Hills")).toBe(false);
});

test("a camera move under a still pointer tells the ray under it again; off the canvas it tells nothing", () => {
  const frames: FrameRequestCallback[] = [];
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => frames.push(callback));
  const drawFrames = () => { while (frames.length > 0) frames.shift()!(performance.now()); };
  const { scene, canvas } = viewerWithACube();
  drawFrames();
  const rays: (number[] | null)[] = [];
  scene.onPointerRay((ray) => rays.push(ray && ray.direction));
  canvas.dispatchEvent(new MouseEvent("pointermove", { clientX: 600, clientY: 300, bubbles: true }));
  drawFrames();
  expect(rays).toHaveLength(1);
  scene.frameBand({ eye: [10, 20, 30], radius: 100, groundZ: 0, bottomDeg: -30 });          // the camera moves; the pointer does not
  drawFrames();
  expect(rays).toHaveLength(2);
  expect(rays[1]).not.toEqual(rays[0]);
  canvas.dispatchEvent(new MouseEvent("pointerleave", { bubbles: true }));
  expect(rays.at(-1)).toBeNull();
  scene.frameBand({ eye: [10, 20, 1.5], radius: 100, groundZ: 0, bottomDeg: -30 });
  drawFrames();
  expect(rays).toHaveLength(3);
});

/** A pointer event as the browser sends it, with the buttons held after it. */
function pointerWith(canvas: HTMLCanvasElement, type: string, button: number, buttons: number): void {
  canvas.dispatchEvent(new MouseEvent(type, { clientX: 400, clientY: 300, button, buttons, bubbles: true }));
}

test("a left button let go while the right one is held is told as the left going up, from the move or the release that shows it", () => {
  const { scene, canvas } = viewerWithACube();
  const told: [boolean, number, boolean][] = [];
  scene.onPointerButton(({ down, button, cancelled }) => told.push([down, button, cancelled]));
  pointerWith(canvas, "pointerdown", 0, 1);
  pointerWith(canvas, "pointermove", 2, 3);        // the right one pressed while the left is held comes as a move
  pointerWith(canvas, "pointermove", 0, 2);        // the left let go first
  pointerWith(canvas, "pointerup", 2, 0);          // then the right: the only pointerup
  expect(told).toEqual([[true, 0, false], [true, 2, false], [false, 0, false], [false, 2, false]]);
  told.length = 0;
  pointerWith(canvas, "pointerdown", 0, 1);
  pointerWith(canvas, "pointerdown", 2, 3);
  pointerWith(canvas, "pointerup", 2, 0);          // a browser that sends no move between: both go up with the last release
  expect(told).toEqual([[true, 0, false], [true, 2, false], [false, 0, false], [false, 2, false]]);
});

test("a drag begun outside the view tells no button when it passes over the canvas or is let go there", () => {
  const { scene, canvas } = viewerWithACube();
  const told: [boolean, number, boolean][] = [];
  scene.onPointerButton(({ down, button, cancelled }) => told.push([down, button, cancelled]));
  pointerWith(canvas, "pointermove", 0, 1);        // the left button held since a press on the Name field or the title bar
  pointerWith(canvas, "pointermove", 0, 1);
  pointerWith(canvas, "pointerup", 0, 0);
  expect(told).toEqual([]);
  pointerWith(canvas, "pointerdown", 0, 1);        // a press on the canvas afterwards is told as before
  pointerWith(canvas, "pointerup", 0, 0);
  expect(told).toEqual([[true, 0, false], [false, 0, false]]);
});

test("a cancelled pointer, or the canvas losing it, tells each button held as released and cancelled, once", () => {
  const { scene, canvas } = viewerWithACube();
  const told: [boolean, number, boolean][] = [];
  scene.onPointerButton(({ down, button, cancelled }) => told.push([down, button, cancelled]));
  pointerWith(canvas, "pointerdown", 0, 1);
  pointerWith(canvas, "pointercancel", 0, 0);
  pointerWith(canvas, "lostpointercapture", 0, 0);
  expect(told).toEqual([[true, 0, false], [false, 0, true]]);
  pointerWith(canvas, "pointerdown", 0, 1);
  pointerWith(canvas, "lostpointercapture", 0, 0);
  pointerWith(canvas, "pointerup", 0, 0);
  expect(told.slice(2)).toEqual([[true, 0, false], [false, 0, true]]);
});
