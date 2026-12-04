import { act } from "react";
import { afterEach, expect, test, vi } from "vitest";
import * as THREE from "three";
import { FakeViewerScene } from "../viewer/fake_scene_for_test";
import type { BandFeature } from "../viewer/layers";
import type { Hemisphere } from "../viewer/sky_dome";
import { viewBandOf } from "../viewer/view_band";
import type { ViewerScene } from "../viewer/scene";
import { renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { useSceneLayers } from "../viewer_overlays/use_scene_layers";
import { pointerLine, type BandPainting } from "./painting";
import { BandPainter, useBandPainting } from "./use_band_painting";

let rendered: RenderedOverlay | null = null;
afterEach(() => {
  rendered?.unmount();
  rendered = null;
  vi.restoreAllMocks();
});

// The eye at (20, 10, 20): 15 m above the base of a maximum volume standing at z = 5, under the hemisphere's centre; the band's radius 50
const HEMISPHERE: Hemisphere = { centre: [20, 10, 5], radius: 50 };
const SEA: BandFeature = { id: 1, name: "Sea", colour: "#3d85c6", squares: [[100, 13]] };
const HILLS: BandFeature = { id: 2, name: "Hills", colour: "#81b29a", squares: [[5, 20]] };
const NO_SOURCES: readonly (THREE.Object3D | null)[] = [];
const [SOURCE_A, SOURCE_B] = [new THREE.Group(), new THREE.Group()];

function painting(changes: Partial<BandPainting> & { eyeZ?: number; radius?: number } = {}): BandPainting {
  const { eyeZ = 20, radius = HEMISPHERE.radius, ...rest } = changes;
  return {
    band: viewBandOf({ ...HEMISPHERE, radius }, eyeZ), north: 0, eye: [20, 10, eyeZ], features: [SEA, HILLS], activeId: 1, tool: "look", draft: null,
    onDraft: () => {}, onStroke: () => {}, skyline: true, fade: false, eyeAboveGroundM: eyeZ - 5, onPointer: () => {}, ...rest,
  };
}

// The caller owns the slot "view_features" and puts the band there, as ViewerPane does
function Host({ scene, shown, sources = NO_SOURCES }: { scene: ViewerScene; shown: BandPainting | null; sources?: readonly (THREE.Object3D | null)[] }) {
  const band = useBandPainting(scene, shown, sources);
  useSceneLayers(scene, [{ name: "view_features", object: band, visible: true, dimmed: false }]);
  return null;
}

const newScene = () => new FakeViewerScene(document.createElement("div"));
const real = (scene: FakeViewerScene) => scene as unknown as ViewerScene;
const skylineOfBand = (scene: FakeViewerScene) => {
  const wall = scene.layers.get("view_features")!.children.find((child) => child.name === "band_skyline") as THREE.Mesh | undefined;
  return (wall?.material as THREE.ShaderMaterial | undefined)?.uniforms.skyline.value;
};
// A ray from the south that passes over the eye and leaves the band on the far (north) wall at (20, 60, 15), 5.7 degrees below the horizon
const BELOW_HORIZON_RAY = { origin: [20, -100, 31] as [number, number, number], direction: [0, 1, -0.1] as [number, number, number] };

test("the band is drawn with its spotlight and the eye's skyline, and none while the eye is inside a building", () => {
  const scene = newScene();
  rendered = renderForTest(<Host scene={real(scene)} shown={painting()} />);
  const band = scene.layers.get("view_features")!;
  expect(band.children.some((child) => child.name === "band_grid")).toBe(true);
  expect(band.children.filter((child) => child.name.startsWith("view_feature_"))).toHaveLength(2);
  expect(scene.skylines.map(({ eye }) => eye)).toEqual([[20, 10, 20]]);
  expect(skylineOfBand(scene)).toBe(scene.skylines[0].texture);
  rendered.rerender(<Host scene={real(scene)} shown={painting({ skyline: false })} />);
  expect(skylineOfBand(scene)).toBeNull();
});

test("the skyline is drawn again when the eye or the geometry changes, not when a square changes", () => {
  const scene = newScene();
  rendered = renderForTest(<Host scene={real(scene)} shown={painting()} sources={[SOURCE_A]} />);
  rendered.rerender(<Host scene={real(scene)} shown={painting({ features: [{ ...SEA, squares: [[100, 13], [101, 13]] }, HILLS] })} sources={[SOURCE_A]} />);
  expect(scene.skylines).toHaveLength(1);
  rendered.rerender(<Host scene={real(scene)} shown={painting({ eyeZ: 8 })} sources={[SOURCE_A]} />);
  expect(scene.skylines.map(({ eye }) => eye)).toEqual([[20, 10, 20], [20, 10, 8]]);
  rendered.rerender(<Host scene={real(scene)} shown={painting({ eyeZ: 8 })} sources={[SOURCE_B]} />);
  expect(scene.skylines).toHaveLength(3);
  expect(scene.skylines[2].objects).toEqual([SOURCE_B]);
});

test("the scene frames the band when painting starts and when the band's size changes, not when the eye only rises", () => {
  const scene = newScene();
  rendered = renderForTest(<Host scene={real(scene)} shown={painting()} />);
  expect(scene.framedBands).toEqual([{ eye: [20, 10, 20], radius: 50, groundZ: 5, bottomDeg: -30 }]);
  rendered.rerender(<Host scene={real(scene)} shown={painting({ eyeZ: 8 })} />);
  expect(scene.framedBands).toHaveLength(1);
  rendered.rerender(<Host scene={real(scene)} shown={painting({ eyeZ: 8, radius: 80 })} />);
  expect(scene.framedBands).toHaveLength(2);
  rendered.rerender(<Host scene={real(scene)} shown={null} />);
  rendered.rerender(<Host scene={real(scene)} shown={painting({ eyeZ: 8, radius: 80 })} />);
  expect(scene.framedBands).toHaveLength(3);                     // opened again: framed again
});

test("the pointer's square is outlined, named at the pointer with its ground distance, and told up", () => {
  const scene = newScene();
  const onPointer = vi.fn();
  rendered = renderForTest(<Host scene={real(scene)} shown={painting({ onPointer })} />);
  act(() => scene.sendPointerRay(BELOW_HORIZON_RAY));
  expect(scene.layers.get("view_pointer")).not.toBeNull();
  const last = onPointer.mock.calls.at(-1)![0] as { hovered: [number, number]; problem: string | null; inView: boolean };
  expect(last.inView).toBe(true);
  expect(last.problem).toBeNull();
  expect(scene.pointerText).toBe(pointerLine(last.hovered, [SEA, HILLS], 15));
  expect(scene.pointerText).toContain("meets the ground");
  act(() => scene.sendPointerRay(null));
  expect(onPointer.mock.calls.at(-1)![0]).toEqual({ hovered: null, problem: null, inView: false });
  expect(scene.pointerText).toBeNull();
  expect(scene.layers.get("view_pointer") ?? null).toBeNull();
});

test("a draft is drawn over the band and goes when it ends", () => {
  const scene = newScene();
  rendered = renderForTest(<Host scene={real(scene)} shown={painting({ draft: { squares: [[50, 10]], clears: false } })} />);
  const stroke = scene.layers.get("view_stroke")!;
  expect(stroke).not.toBeNull();
  expect(stroke.children.find((child) => child.name === "stroke_added")).toBeDefined();
  rendered.rerender(<Host scene={real(scene)} shown={painting()} />);
  expect(scene.layers.get("view_stroke") ?? null).toBeNull();
});

test("with Fade surroundings on, the band and the stroke are drawn before everything else", () => {
  const scene = newScene();
  const draft = { squares: [[50, 10] as [number, number]], clears: false };
  rendered = renderForTest(<Host scene={real(scene)} shown={painting({ draft })} />);
  const orders = (name: "view_features" | "view_stroke") => { const found: number[] = []; scene.layers.get(name)!.traverse((object) => found.push(object.renderOrder)); return found; };
  const [bandBefore, strokeBefore] = [orders("view_features"), orders("view_stroke")];
  rendered.rerender(<Host scene={real(scene)} shown={painting({ draft, fade: true })} />);
  expect(orders("view_features")).toEqual(bandBefore.map((order) => order - 10));
  expect(orders("view_stroke")).toEqual(strokeBefore.map((order) => order - 9));
});

test("ending the painting mid-stroke gives the draft up, empties the stroke and pointer layers and gives the left button back", () => {
  const scene = newScene();
  const onDraft = vi.fn();
  const onStroke = vi.fn();
  rendered = renderForTest(<Host scene={real(scene)} shown={painting({ tool: "paint", onDraft, onStroke })} />);
  expect(scene.toolHoldsLeftButton).toBe(true);
  act(() => scene.sendPointerRay(BELOW_HORIZON_RAY));
  act(() => scene.pressPointer(true, BELOW_HORIZON_RAY));
  expect(onDraft).toHaveBeenLastCalledWith(expect.objectContaining({ clears: false }));
  rendered.rerender(<Host scene={real(scene)} shown={null} />);
  expect(onDraft).toHaveBeenLastCalledWith(null);
  expect(onStroke).not.toHaveBeenCalled();
  expect(scene.layers.get("view_stroke") ?? null).toBeNull();
  expect(scene.layers.get("view_pointer") ?? null).toBeNull();
  expect(scene.pointerText).toBeNull();
  expect(scene.toolHoldsLeftButton).toBe(false);
});

test("the painter tells the band to the slot's owner, and gone it empties the stroke and pointer layers and tells null", () => {
  const scene = newScene();
  const onBand = vi.fn();
  rendered = renderForTest(<BandPainter scene={real(scene)} painting={painting({ tool: "paint", draft: { squares: [[50, 10]], clears: false } })} skylineSources={NO_SOURCES} onBand={onBand} />);
  act(() => scene.sendPointerRay(BELOW_HORIZON_RAY));
  expect(onBand.mock.calls.at(-1)![0]).not.toBeNull();
  expect(scene.layers.get("view_stroke")).not.toBeNull();
  rendered.unmount();
  rendered = null;
  expect(onBand).toHaveBeenLastCalledWith(null);
  expect(scene.layers.get("view_stroke")).toBeNull();
  expect(scene.layers.get("view_pointer")).toBeNull();
  expect(scene.toolHoldsLeftButton).toBe(false);
});
