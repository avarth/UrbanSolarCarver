import { act, useState } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as THREE from "three";
import { FakeViewerScene, pretendTheBrowserHasNoWebGl, pretendTheBrowserHasWebGl } from "../viewer/fake_scene_for_test";
import type { BandFeature } from "../viewer/layers";
import { layerHooks } from "../viewer/layer_hooks";
import type { Hemisphere } from "../viewer/sky_dome";
import { renderForTest, type, typeAndLeave, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { ViewFeaturesViewport, type ViewportGeometry } from "./ViewFeaturesViewport";

vi.mock("../viewer/scene", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../viewer/scene")>()), ViewerScene: (await import("../viewer/fake_scene_for_test")).FakeViewerScene,
}));

let rendered: RenderedOverlay | null = null;
beforeEach(() => pretendTheBrowserHasWebGl());
afterEach(() => {
  rendered?.unmount();
  rendered = null;
  vi.restoreAllMocks();
});

/** A box from *min* to *max*. */
function box(min: [number, number, number], max: [number, number, number]): THREE.BufferGeometry {
  const geometry = new THREE.BoxGeometry(max[0] - min[0], max[1] - min[1], max[2] - min[2]);
  return geometry.translate((min[0] + max[0]) / 2, (min[1] + max[1]) / 2, (min[2] + max[2]) / 2);
}

// The maximum volume 40 by 20 m and 30 m high, standing at z = 5: the eye is at (20, 10) in plan, by default (as the workspace gives it
// here) 15 m above its base
const GEOMETRY: ViewportGeometry = {
  maxVolume: box([0, 0, 5], [40, 20, 35]), testSurfaces: box([0, 0, 5], [40, 0.1, 35]), context: box([60, 0, 0], [80, 20, 25]), terrain: box([-200, -200, -1], [200, 200, 0]),
};
const HEMISPHERE: Hemisphere = { centre: [20, 10, 5], radius: 50 };
const SEA: BandFeature = { id: 1, name: "Sea", colour: "#3d85c6", squares: [[100, 13]] };
const HILLS: BandFeature = { id: 2, name: "Hills", colour: "#81b29a", squares: [[5, 20]] };

interface Shown {
  geometry?: ViewportGeometry;
  features?: BandFeature[];
  eyeHeightM?: number | null;
  onEyeHeight?: (metres: number | null) => void;
  hemisphere?: Hemisphere;
  defaultEyeHeightM?: number;
}

function viewport({ geometry = GEOMETRY, features = [SEA, HILLS], eyeHeightM = null, onEyeHeight = () => {}, hemisphere = HEMISPHERE, defaultEyeHeightM = 15 }: Shown = {}) {
  return <ViewFeaturesViewport geometry={geometry} north={0} hemisphere={hemisphere} features={features} activeId={1} eyeHeightM={eyeHeightM}
                               defaultEyeHeightM={defaultEyeHeightM} onEyeHeight={onEyeHeight} />;
}

const scene = () => FakeViewerScene.ofFeaturesWindow!;
const eyeField = (container: HTMLElement) => container.querySelector<HTMLInputElement>('input[aria-label="Eye height (m)"]')!;
const skylineOfBand = () => {
  const wall = scene().layers.get("view_features")!.children.find((child) => child.name === "band_skyline") as THREE.Mesh | undefined;
  return (wall?.material as THREE.ShaderMaterial | undefined)?.uniforms.skyline.value;
};

test("the window's view shows the maximum volume, the test surfaces, the surroundings drawn faint and the band with its grid", () => {
  rendered = renderForTest(viewport());
  expect(scene().layersWithObjects().sort()).toEqual(["context", "max_volume", "terrain", "test_surfaces", "view_features"]);
  expect([...scene().dimmed].sort()).toEqual(["context", "terrain"]);
  const band = scene().layers.get("view_features")!;
  expect(band.children.some((child) => child.name === "band_grid")).toBe(true);
  expect(layerHooks(band).setPointer).toBeDefined();                                // the grid follows the pointer
  expect(band.children.filter((child) => child.name.startsWith("view_feature_"))).toHaveLength(2);
  band.traverse((object) => expect(object.renderOrder).toBeLessThan(0));          // before the faint surroundings, which show over it
  expect(rendered.container.querySelector(".viewer-compass")).not.toBeNull();
  expect(rendered.container.textContent).toContain("The grey picture is what the middle of the site sees. The analysis checks every test point.");
});

test("the skyline is drawn from the eye in the middle of the maximum volume and the band shows it", () => {
  rendered = renderForTest(viewport());
  expect(scene().skylines.map(({ eye }) => eye)).toEqual([[20, 10, 20]]);
  expect(skylineOfBand()).toBe(scene().skylines[0].texture);
});

test("the eye height field shows the default without saving it, and a typed height is saved when the field is left", () => {
  const saved: (number | null)[] = [];
  function Host() {
    const [eyeHeightM, setEyeHeightM] = useState<number | null>(null);
    return viewport({ eyeHeightM, onEyeHeight: (metres) => { saved.push(metres); setEyeHeightM(metres); } });
  }
  rendered = renderForTest(<Host />);
  const field = eyeField(rendered.container);
  expect(field.value).toBe("15");
  expect(field.title).toMatch(/changes no analysis/);
  expect(field.title).toMatch(/view_eye_height_m/);
  type(field, "3");
  expect(saved).toEqual([]);                                   // only when the field is left
  typeAndLeave(field, "3");
  expect(saved).toEqual([3]);
  expect(scene().skylines.at(-1)!.eye).toEqual([20, 10, 8]);
  typeAndLeave(field, "31");                                   // above the top of the maximum volume
  expect(saved).toEqual([3]);
  expect(rendered.container.querySelector('[role="alert"]')!.textContent).toBe("Enter a height from 0 to 30 m");
  typeAndLeave(field, "");                                     // emptied: back to the default
  expect(saved).toEqual([3, null]);
  expect(field.value).toBe("15");
});

test("while no height is saved the eye stands at the default the workspace gives, the same the field shows", () => {
  rendered = renderForTest(viewport({ defaultEyeHeightM: 9 }));
  expect(eyeField(rendered.container).value).toBe("9");
  expect(scene().skylines.map(({ eye }) => eye)).toEqual([[20, 10, 14]]);
  rendered.rerender(viewport({ defaultEyeHeightM: 9, eyeHeightM: 3 }));          // a saved height wins
  expect(eyeField(rendered.container).value).toBe("3");
  expect(scene().skylines.at(-1)!.eye).toEqual([20, 10, 8]);
});

/** The grid, the horizon line and the grey picture of the band on screen. */
const spotlit = () => ["band_grid", "band_horizon", "band_skyline"].map((name) => scene().layers.get("view_features")!.getObjectByName(name)!);

test("the grid and the grey picture follow the pointer where its ray leaves the band, by a uniform, and hide when it leaves the view", () => {
  rendered = renderForTest(viewport());
  expect(spotlit().map((object) => object.visible)).toEqual([false, false, false]);
  const bandSets = scene().layerSets.get("view_features");
  // The eye at (20, 10, 20), the band's radius 50: a level ray along +y leaves the band at (20, 60, 20), north of the eye
  act(() => scene().sendPointerRay({ origin: [20, -100, 20], direction: [0, 1, 0] }));
  expect(spotlit().map((object) => object.visible)).toEqual([true, true, true]);
  const pointer = ((spotlit()[0] as THREE.LineSegments).material as THREE.ShaderMaterial).uniforms.pointer.value as THREE.Vector3;
  expect(pointer.toArray()).toEqual([0, 1, 0]);
  act(() => scene().sendPointerRay({ origin: [20, -100, 20], direction: [0.2, 1, 0] }));
  expect(pointer.x).toBeGreaterThan(0);
  expect(scene().layerSets.get("view_features")).toBe(bandSets);                   // no band made again on a move
  act(() => scene().sendPointerRay({ origin: [20, -100, 20], direction: [-1, 0, 0] }));     // misses the band
  expect(spotlit().map((object) => object.visible)).toEqual([false, false, false]);
  act(() => scene().sendPointerRay({ origin: [20, -100, 20], direction: [0, 1, 0] }));
  const redraws = scene().redraws;
  act(() => scene().sendPointerRay(null));                                          // the pointer leaves the view
  expect(spotlit().map((object) => object.visible)).toEqual([false, false, false]);
  expect(scene().redraws).toBe(redraws + 1);
});

test("a band made again while the pointer is over it shows the grid where the pointer is", () => {
  rendered = renderForTest(viewport());
  act(() => scene().sendPointerRay({ origin: [20, -100, 20], direction: [0, 1, 0] }));
  rendered.rerender(viewport({ features: [{ ...SEA, squares: [[100, 13], [101, 13]] }, HILLS] }));
  expect(spotlit().map((object) => object.visible)).toEqual([true, true, true]);
  // Another eye: the same ray, worked out from the new eye at (20, 10, 8) to where it leaves the band at (20, 60, 20)
  rendered.rerender(viewport({ eyeHeightM: 3 }));
  const pointer = ((spotlit()[0] as THREE.LineSegments).material as THREE.ShaderMaterial).uniforms.pointer.value as THREE.Vector3;
  expect(pointer.distanceTo(new THREE.Vector3(0, 50, 12).normalize())).toBeLessThan(1e-9);
});

test("the skyline is drawn again when the eye height or the geometry changes, not when a square changes, and the old one is freed", () => {
  rendered = renderForTest(viewport());
  const first = scene().skylines[0].texture;
  const freed = vi.fn();
  first.addEventListener("dispose", freed);

  rendered.rerender(viewport({ features: [{ ...SEA, squares: [[100, 13], [101, 13]] }, HILLS] }));
  expect(scene().skylines).toHaveLength(1);
  expect(skylineOfBand()).toBe(first);
  expect(freed).not.toHaveBeenCalled();

  rendered.rerender(viewport({ eyeHeightM: 3 }));
  expect(scene().skylines.map(({ eye }) => eye)).toEqual([[20, 10, 20], [20, 10, 8]]);
  expect(freed).toHaveBeenCalledTimes(1);
  expect(skylineOfBand()).toBe(scene().skylines[1].texture);

  rendered.rerender(viewport({ eyeHeightM: 3, geometry: { ...GEOMETRY, context: box([60, 0, 0], [80, 20, 50]) } }));
  expect(scene().skylines).toHaveLength(3);
});

test("closing the window frees the skyline before the scene's renderer, and lets go of the WebGL context", () => {
  rendered = renderForTest(viewport());
  const fake = scene();
  const freed = vi.fn();
  fake.skylines[0].texture.addEventListener("dispose", freed);
  rendered.unmount();                                          // the fake's cube map throws if it is freed after its scene
  rendered = null;
  expect(fake.disposed).toBe(true);
  expect(freed).toHaveBeenCalledTimes(1);
  expect(fake.contextReleased).toBe(true);
});

test("the camera frames the band when the view opens and when the band's size changes, not when the eye only rises", () => {
  rendered = renderForTest(viewport());
  // the band round the eye at (20, 10, 20), on the hemisphere's base, its radius the hemisphere's
  expect(scene().framedBands).toEqual([{ eye: [20, 10, 20], radius: 50, groundZ: 5 }]);
  rendered.rerender(viewport({ eyeHeightM: 3 }));
  expect(scene().framedBands).toHaveLength(1);
  rendered.rerender(viewport({ eyeHeightM: 3, hemisphere: { ...HEMISPHERE, radius: 80 } }));
  expect(scene().framedBands.at(-1)).toEqual({ eye: [20, 10, 8], radius: 80, groundZ: 5 });
  expect(scene().framedBands).toHaveLength(2);
});

test("when the eye stands inside a building the line under the view says so, in place of the usual one", () => {
  const note = "The grey picture is what the middle of the site sees.";
  const inside = "The eye is inside a building at this height, so the grey picture shows its inside. Change the eye height.";
  rendered = renderForTest(viewport());
  expect(rendered.container.textContent).toContain(note);
  expect(rendered.container.textContent).not.toContain(inside);
  rendered.rerender(viewport({ geometry: { ...GEOMETRY, context: box([10, 0, 10], [30, 20, 30]) } }));      // round the eye at (20, 10, 20)
  expect(rendered.container.textContent).toContain(inside);
  expect(rendered.container.textContent).not.toContain(note);
  // and the band draws no grey picture, which would be one grey patch of the building's inside; the grid still follows the pointer
  expect(skylineOfBand()).toBeNull();
  act(() => scene().sendPointerRay({ origin: [20, -100, 20], direction: [0, 1, 0] }));
  expect(spotlit().map((object) => object.visible)).toEqual([true, true, false]);
  rendered.rerender(viewport());                                                   // out of the building: the picture is back, in place
  expect(skylineOfBand()).toBe(scene().skylines.at(-1)!.texture);
  expect(spotlit().map((object) => object.visible)).toEqual([true, true, true]);
});

test("the window's ground aid is the compass ring, drawn as the wall's foot line: round the eye in plan, on the ground, at the band's radius", () => {
  // A hemisphere centred off the eye: the band's radius is the hemisphere's plus the eye's plan distance from its centre
  rendered = renderForTest(viewport({ hemisphere: { centre: [0, 10, 5], radius: 50 } }));
  expect(scene().groundAid).toBe("compass_ring");
  expect(scene().sceneHemisphere).toEqual({ centre: [20, 10, 5], radius: 70 });
  rendered.rerender(viewport({ hemisphere: { centre: [0, 10, 5], radius: 50 }, eyeHeightM: 3 }));      // the eye's height leaves it where it is
  expect(scene().sceneHemisphere).toEqual({ centre: [20, 10, 5], radius: 70 });
});

test("the window tells the band how wide a square is on screen where the pointer points, by a uniform only", () => {
  rendered = renderForTest(viewport());
  const bandSets = scene().layerSets.get("view_features");
  const fineStrength = () => ((scene().layers.get("view_features")!.getObjectByName("band_grid") as THREE.LineSegments).material as THREE.ShaderMaterial).uniforms.lineStrength.value;
  // The fake camera looks straight down at 10 pixels a metre; 2 degrees of the wall 50 m round the eye is 1.75 m, 17 pixels: full
  act(() => scene().sendPointerRay({ origin: [20, -100, 20], direction: [0, 1, 0] }));
  expect(fineStrength()).toBe(1);
  // Zoomed out to 1 pixel a metre: a square is under 2 pixels wide, and the fine lines are gone
  vi.spyOn(scene(), "toScreen").mockImplementation((point) => [400 + point[0], 300 - point[1]]);
  act(() => scene().sendPointerRay({ origin: [20, -100, 20], direction: [0, 1, 0] }));
  expect(fineStrength()).toBe(0);
  expect(scene().layerSets.get("view_features")).toBe(bandSets);
});

test("a fault of the scene shows the same plain line as a browser without WebGL", () => {
  FakeViewerScene.constructorError = new Error("no scene");
  const error = vi.spyOn(console, "error").mockImplementation(() => {});
  rendered = renderForTest(viewport());
  expect(error).toHaveBeenCalled();
  expect(rendered.container.querySelector('[role="status"]')!.textContent).toMatch(/WebGL/);
  expect(eyeField(rendered.container)).toBeNull();
});

test("without a maximum volume, or without WebGL, a plain line takes the view's place", () => {
  rendered = renderForTest(viewport({ geometry: { ...GEOMETRY, maxVolume: null } }));
  expect(rendered.container.textContent).toContain("Add a maximum volume to see the band.");
  expect(FakeViewerScene.ofFeaturesWindow).toBeNull();
  rendered.unmount();

  vi.restoreAllMocks();
  pretendTheBrowserHasNoWebGl();
  rendered = renderForTest(viewport());
  expect(rendered.container.querySelector('[role="status"]')!.textContent).toMatch(/WebGL/);
  expect(FakeViewerScene.ofFeaturesWindow).toBeNull();
  expect(eyeField(rendered.container)).toBeNull();
});

// Looking from a test surface ---------------------------------------------------------------------------------------------------

/** What a click on a test surface hits: *point*, on a face whose normal is *normal* (the fake camera stands 100 m east of the origin). */
function surfaceHit(point: [number, number, number], normal: [number, number, number]): THREE.Intersection {
  return { distance: 1, point: new THREE.Vector3(...point), object: new THREE.Mesh(), face: { a: 0, b: 1, c: 2, normal: new THREE.Vector3(...normal), materialIndex: 0 } };
}

test("only while armed does a click on a test surface give the point, 1 m out along the surface's normal, turned toward the camera", () => {
  const given: [number, number, number][] = [];
  const shown = (armed: boolean) => <ViewFeaturesViewport geometry={GEOMETRY} north={0} hemisphere={HEMISPHERE} features={[SEA]} activeId={1} eyeHeightM={null} defaultEyeHeightM={15}
                                                          onEyeHeight={() => {}} armed={armed} onLookFrom={(point) => given.push(point)} />;
  rendered = renderForTest(shown(false));
  expect(scene().clickListenerCount("test_surfaces")).toBe(0);
  expect(rendered.container.textContent).toContain("The grey picture is what the middle of the site sees.");

  rendered.rerender(shown(true));
  expect(scene().clickListenerCount("test_surfaces")).toBe(1);
  expect(rendered.container.textContent).toContain("Click a test surface to look from it.");
  scene().clickLayer("test_surfaces", surfaceHit([5, 0, 12], [1, 0, 0]));        // faces the camera
  scene().clickLayer("test_surfaces", surfaceHit([5, 0, 12], [-3, 0, 0]));       // faces away: turned round, and made 1 m long
  scene().clickLayer("test_surfaces", surfaceHit([5, 4, 12], [0, 0, 2]));        // a soffit seen from below (the camera is at z = 0): its normal up faces away
  expect(given).toEqual([[6, 0, 12], [6, 0, 12], [5, 4, 11]]);

  rendered.rerender(shown(false));
  expect(scene().clickListenerCount("test_surfaces")).toBe(0);
});

test("looking from a point draws the grey picture from it once, marks it, and leaves the band, its squares and the camera alone", () => {
  const features = [SEA, HILLS];
  const shown = (lookFrom: [number, number, number] | null) => <ViewFeaturesViewport geometry={GEOMETRY} north={0} hemisphere={HEMISPHERE} features={features}
                                                                                       activeId={1} eyeHeightM={null} defaultEyeHeightM={15} onEyeHeight={() => {}} lookFrom={lookFrom} />;
  rendered = renderForTest(shown(null));
  const band = scene().layers.get("view_features")!;
  const squares = band.children.filter((child) => child.name.startsWith("view_feature_"));
  const framed = scene().framedBands.length;
  const first = scene().skylines[0].texture;
  const freed = vi.fn();
  first.addEventListener("dispose", freed);

  rendered.rerender(shown([-5, 10, 20]));
  expect(scene().skylines.map(({ eye }) => eye)).toEqual([[20, 10, 20], [-5, 10, 20]]);
  expect(freed).toHaveBeenCalledTimes(1);                                          // the same path as the eye: the scene frees the one before
  expect(skylineOfBand()).toBe(scene().skylines[1].texture);
  expect(scene().layers.get("view_features")).toBe(band);                          // not made again
  expect(band.children.filter((child) => child.name.startsWith("view_feature_"))).toEqual(squares);
  expect(scene().framedBands).toHaveLength(framed);
  expect(scene().layers.get("view_look_from")!.getObjectByName("look_from_point")!.position.toArray()).toEqual([-5, 10, 20]);
  expect(rendered.container.textContent).toContain("The grey picture is what this point sees.");
  expect(eyeField(rendered.container).disabled).toBe(true);

  rendered.rerender(shown(null));
  expect(scene().skylines.map(({ eye }) => eye)).toEqual([[20, 10, 20], [-5, 10, 20], [20, 10, 20]]);
  expect(skylineOfBand()).toBe(scene().skylines[2].texture);
  expect(scene().layers.get("view_features")).toBe(band);
  expect(scene().layers.get("view_look_from")).toBeNull();
  expect(eyeField(rendered.container).disabled).toBe(false);
  expect(rendered.container.textContent).toContain("The grey picture is what the middle of the site sees.");
});

test("looking from a point inside a building hides the grey picture, and a point in the open shows it again", () => {
  const shown = (lookFrom: [number, number, number] | null) => <ViewFeaturesViewport geometry={GEOMETRY} north={0} hemisphere={HEMISPHERE} features={[SEA]} activeId={1}
                                                                                       eyeHeightM={null} defaultEyeHeightM={15} onEyeHeight={() => {}} lookFrom={lookFrom} />;
  rendered = renderForTest(shown(null));
  act(() => scene().sendPointerRay({ origin: [20, -100, 20], direction: [0, 1, 0] }));
  expect(spotlit().map((object) => object.visible)).toEqual([true, true, true]);
  rendered.rerender(shown([70, 10, 10]));                                            // inside the context's block from (60, 0, 0) to (80, 20, 25)
  expect(skylineOfBand()).toBeNull();
  expect(spotlit().map((object) => object.visible)).toEqual([true, true, false]);
  rendered.rerender(shown([-5, 10, 20]));                                            // in the open
  expect(skylineOfBand()).toBe(scene().skylines.at(-1)!.texture);
  expect(spotlit().map((object) => object.visible)).toEqual([true, true, true]);
});

test("a point inside a building says so under the view, in place of the usual line", () => {
  const geometry = { ...GEOMETRY, context: box([10, 0, 10], [30, 20, 30]) };      // round the eye at (20, 10, 20)
  const shown = (lookFrom: [number, number, number] | null) => <ViewFeaturesViewport geometry={geometry} north={0} hemisphere={HEMISPHERE} features={[SEA]} activeId={1}
                                                                                       eyeHeightM={null} defaultEyeHeightM={15} onEyeHeight={() => {}} lookFrom={lookFrom} />;
  rendered = renderForTest(shown([100, 100, 20]));                                  // outside it
  expect(rendered.container.textContent).toContain("The grey picture is what this point sees.");
  rendered.rerender(shown([15, 5, 20]));                                            // inside it
  expect(rendered.container.textContent).toContain("This point is inside a building, so the grey picture shows its inside. Go back to the middle of the site, then look from another test surface.");
  expect(rendered.container.textContent).not.toContain("Change the eye height");
});
