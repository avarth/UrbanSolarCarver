// The tools that align the base image in the view, on the fake scene: a plain top view of 10 pixels a metre with the local origin
// at pixel (400, 300) and y up the screen. The local origin is (1000, 2000, 5) in the model, so a click at pixel (x, y) is the model
// point (1000 + (x - 400) / 10, 2000 + (300 - y) / 10). The image is 200 x 100 px at 0.1 m a pixel, centred on the local origin.
import { act } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { FakeViewerScene } from "../viewer/fake_scene_for_test";
import type { Point3 } from "../viewer/local_origin";
import { byRole, click, press, renderForTest, type, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { movedTo, pixelToModel, scaledAbout, twoPointMatch, type Alignment, type ImageSize } from "./alignment";
import type { AlignToolKind } from "./align_tool";
import { BaseImageAligner } from "./BaseImageAligner";
import type { SnapCandidates } from "./snap_candidates";

const ORIGIN: Point3 = [1000, 2000, 5];
const SIZE: ImageSize = { width: 200, height: 100 };
const ALIGNMENT: Alignment = { centre_x: 1000, centre_y: 2000, metres_per_pixel: 0.1, turn_deg: 0 };
const NO_CANDIDATES: SnapCandidates = { corners: [], edges: [] };

let rendered: RenderedOverlay | null = null;
afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

function open(kind: AlignToolKind, candidates: SnapCandidates = NO_CANDIDATES) {
  const scene = new FakeViewerScene(document.createElement("div"));
  const calls = { onPreview: vi.fn(), onApply: vi.fn(), onClose: vi.fn() };
  const element = (shown: AlignToolKind) => (
    <BaseImageAligner scene={scene} origin={ORIGIN} kind={shown} alignment={ALIGNMENT} size={SIZE} northDeg={0} candidates={candidates}
                      onPreview={calls.onPreview} onApply={calls.onApply} onClose={calls.onClose} />
  );
  rendered = renderForTest(element(kind));
  return {
    scene, ...calls, bar: () => rendered!.container.querySelector<HTMLElement>("[role='toolbar']")!,
    switchTo: (other: AlignToolKind) => rendered!.rerender(element(other)),
  };
}

/** Clicks the fake top view at the model point (x, y). */
function clickAt(scene: FakeViewerScene, x: number, y: number) {
  act(() => scene.clickView(400 + (x - ORIGIN[0]) * 10, 300 - (y - ORIGIN[1]) * 10));
}

const keyDown = (key: string) => act(() => { window.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true })); });

function expectPlanPoint(actual: [number, number], expected: [number, number]) {
  expect(actual[0]).toBeCloseTo(expected[0], 9);
  expect(actual[1]).toBeCloseTo(expected[1], 9);
}

test("starting a tool turns the view to the top view at the current zoom, once: switching tools leaves the view as it is", () => {
  const { scene, switchTo, bar } = open("move");
  expect(scene.viewsFromTheTopAtCurrentZoom).toBe(1);
  expect(scene.viewsFromTheTop).toBe(0);      // no refit
  switchTo("scale");
  expect(bar().textContent).toContain("Scale");
  expect(scene.viewsFromTheTopAtCurrentZoom).toBe(1);
});

test("Move: an image click then a model click applies movedTo", () => {
  const { scene, bar, onApply } = open("move");
  expect(bar().textContent).toContain("Click a point on the image");
  clickAt(scene, 1003, 2002);                 // the pixel (130, 30)
  expect(bar().textContent).toContain("Click the same point on the model");
  clickAt(scene, 1005, 2005);
  expect(bar().textContent).toContain("Press Apply");
  click(byRole(bar(), "button", "Apply"));
  expect(onApply).toHaveBeenCalledOnce();
  expectPlanPoint(pixelToModel(onApply.mock.calls[0][0], SIZE, [130, 30]), [1005, 2005]);
});

test("while an Apply is being saved, Apply and Enter do nothing, so a double click stores one step", () => {
  const scene = new FakeViewerScene(document.createElement("div"));
  const onApply = vi.fn();
  rendered = renderForTest(
    <BaseImageAligner scene={scene} origin={ORIGIN} kind="move" alignment={ALIGNMENT} size={SIZE} northDeg={0} candidates={NO_CANDIDATES}
                      onPreview={() => {}} onApply={onApply} onClose={() => {}} applying />,
  );
  clickAt(scene, 1003, 2002);
  clickAt(scene, 1005, 2005);
  const apply = byRole<HTMLButtonElement>(rendered.container, "button", "Apply");
  expect(apply.disabled).toBe(true);
  click(apply);
  keyDown("Enter");
  expect(onApply).not.toHaveBeenCalled();
});

test("a model click snaps to a corner within 10 pixels of where it is drawn, at its own height", () => {
  const { scene, bar, onApply } = open("move", { corners: [[1005.5, 2005, 8]], edges: [] });   // 3 m above the image's level
  const toScreen = vi.spyOn(scene, "toScreen");
  clickAt(scene, 1003, 2002);
  clickAt(scene, 1005, 2005);                 // 0.5 m, 5 pixels, from the corner
  expect(toScreen).toHaveBeenCalledWith([5.5, 5, 3]);
  click(byRole(bar(), "button", "Apply"));
  expectPlanPoint(pixelToModel(onApply.mock.calls[0][0], SIZE, [130, 30]), [1005.5, 2005]);
});

test("a click off the image is refused and waits for one on it", () => {
  const { scene, bar } = open("move");
  clickAt(scene, 1020, 2000);                 // 20 m east of the centre: the image is 20 m wide
  expect(bar().textContent).toContain("Click on the image.");
  clickAt(scene, 1003, 2002);
  expect(bar().textContent).toContain("Click the same point on the model");
});

test("Match previews before Apply and Cancel puts the stored alignment back", () => {
  const { scene, bar, onPreview, onApply, onClose } = open("match");
  clickAt(scene, 1000, 2000);                 // the pixel (100, 50)
  clickAt(scene, 1010, 2000);
  clickAt(scene, 1005, 2000);                 // the pixel (150, 50)
  expect(onPreview).not.toHaveBeenCalledWith(expect.objectContaining({ centre_x: expect.any(Number) }));
  clickAt(scene, 1010, 2010);
  const fitted = twoPointMatch(SIZE, [[100, 50], [150, 50]], [[1010, 2000], [1010, 2010]]);
  expect(onPreview).toHaveBeenLastCalledWith(fitted);
  click(byRole(bar(), "button", "Cancel"));
  expect(onPreview).toHaveBeenLastCalledWith(null);
  expect(onClose).toHaveBeenCalledOnce();
  expect(onApply).not.toHaveBeenCalled();
});

test("Scale waits for the length and applies on Enter", () => {
  const { scene, bar, onApply } = open("scale");
  clickAt(scene, 1000, 2000);                 // the pixel (100, 50)
  clickAt(scene, 1005, 2000);                 // the pixel (150, 50)
  expect(bar().textContent).toContain("Type the real length of the line, in m");
  expect(byRole<HTMLButtonElement>(bar(), "button", "Apply").disabled).toBe(true);
  const length = bar().querySelector<HTMLInputElement>("input[aria-label='Length']")!;
  type(length, "25");
  expect(byRole<HTMLButtonElement>(bar(), "button", "Apply").disabled).toBe(false);
  press(length, "Enter");
  expect(onApply).toHaveBeenCalledWith(scaledAbout(ALIGNMENT, SIZE, [[100, 50], [150, 50]], 25));
});

test("Move shows its result on the image before Apply, as every tool does; Esc closes without applying", () => {
  const { scene, onApply, onClose, onPreview } = open("move");
  clickAt(scene, 1003, 2002);                 // the pixel (130, 30)
  clickAt(scene, 1005, 2005);
  expect(onPreview).toHaveBeenLastCalledWith(movedTo(ALIGNMENT, SIZE, [130, 30], [1005, 2005]));
  keyDown("Escape");
  expect(onClose).toHaveBeenCalledOnce();
  expect(onPreview).toHaveBeenLastCalledWith(null);
  expect(onApply).not.toHaveBeenCalled();
});

test("Backspace takes back the last click", () => {
  const { scene, bar } = open("move");
  clickAt(scene, 1003, 2002);
  keyDown("Backspace");
  expect(bar().textContent).toContain("Click a point on the image");
});

test("Rotate switches to a model line: the two image clicks are kept and two model clicks follow", () => {
  const { scene, bar, onApply } = open("turn");
  clickAt(scene, 1000, 2000);
  clickAt(scene, 1005, 2000);                 // the image's line runs east
  click(byRole(bar(), "button", "Click a model line"));
  expect(bar().textContent).toContain("Click the two ends of the line on the model");
  clickAt(scene, 1000, 2000);
  clickAt(scene, 1000, 2010);                 // the model's line runs north
  keyDown("Enter");
  expect(onApply.mock.calls[0][0].turn_deg).toBeCloseTo(-90, 9);
});
