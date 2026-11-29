import { act, useState } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as THREE from "three";
import type { ViewFeatureJson, ViewFeaturesBody, ViewFeaturesReply } from "../api_client/client";
import { byRole, click, renderForTest, settle, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { FakeViewerScene, pretendTheBrowserHasWebGl } from "../viewer/fake_scene_for_test";
import type { PointerRay } from "../viewer/scene";
import { pointOnBand, viewBandOf } from "../viewer/view_band";
import type { Square } from "../viewer/view_squares";
import { ViewFeaturesWindow } from "./ViewFeaturesWindow";
import { useViewFeatures } from "./use_view_features";

vi.mock("../viewer/scene", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../viewer/scene")>()), ViewerScene: (await import("../viewer/fake_scene_for_test")).FakeViewerScene,
}));

/** The service's side: the stored list and every body saved; a refusal on demand. */
class FakeFeatures {
  features: ViewFeatureJson[];
  readonly saved: ViewFeaturesBody[] = [];
  refuseWith: string | null = null;
  constructor(features: ViewFeatureJson[]) {
    this.features = features;
  }
  answer = async (_address: string, init?: RequestInit): Promise<Response> => {
    if (init?.method === "PUT") {
      const body = JSON.parse(String(init.body)) as ViewFeaturesBody;
      this.saved.push(body);
      if (this.refuseWith !== null) return new Response(JSON.stringify({ detail: this.refuseWith }), { status: 422 });
      this.features = body.features;
    }
    const reply: ViewFeaturesReply = { features: this.features, eye_height_m: null, next_id: 10 };
    return new Response(JSON.stringify(reply), { status: 200 });
  };
}

const sea: ViewFeatureJson = { id: 1, name: "Sea", colour: "#3d85c6", squares: [[0, 15], [1, 15]], starts_at_m: 300, level_m: 0 };
const hills: ViewFeatureJson = { id: 2, name: "Hills", colour: "#81b29a", squares: [[10, 16]], starts_at_m: null, level_m: null };

// The maximum volume 10 by 10 m and 20 m high on the local origin: the eye at (5, 5, 10); the band around it on the hemisphere's base
const MAX_VOLUME = new THREE.BoxGeometry(10, 10, 20).translate(5, 5, 10);
const HEMISPHERE = { centre: [0, 0, 0] as [number, number, number], radius: 50 };
const BAND = viewBandOf(HEMISPHERE, [5, 5]);

let rendered: RenderedOverlay | null = null;
let service = new FakeFeatures([]);
beforeEach(() => {
  window.localStorage.clear();
  pretendTheBrowserHasWebGl();
});
afterEach(() => { rendered?.unmount(); rendered = null; vi.unstubAllGlobals(); vi.restoreAllMocks(); });

function Host({ startsOn }: { startsOn: number | null }) {
  const features = useViewFeatures("t", "p");
  const [activeId, setActiveId] = useState<number | null>(startsOn);
  const active = features.features.some((feature) => feature.id === activeId) ? activeId : features.features[0]?.id ?? null;
  return <ViewFeaturesWindow features={features} activeId={active} onActivate={setActiveId} criteria={[]} north={0} hemisphere={HEMISPHERE}
                             geometry={{ maxVolume: MAX_VOLUME, testSurfaces: null, context: null, terrain: null }} onClose={() => {}} />;
}

async function open(stored: ViewFeatureJson[], startsOn: number | null = null) {
  service = new FakeFeatures(stored);
  vi.stubGlobal("fetch", vi.fn(service.answer));
  rendered = renderForTest(<Host startsOn={startsOn} />);
  await settle();
  return rendered.container;
}

const scene = () => FakeViewerScene.ofFeaturesWindow!;
const lastSaved = () => service.saved[service.saved.length - 1];
const squaresOf = (body: ViewFeaturesBody, id: number) => body.features.find((feature) => feature.id === id)!.squares;

/** A ray from the band's axis, level, to the middle of *square* on the wall. */
function rayTo([column, row]: Square): PointerRay {
  const point = pointOnBand(BAND, column * 2 + 1, -30 + row * 2 + 1, 0);
  const origin: [number, number, number] = [BAND.centre[0], BAND.centre[1], point[2]];
  const direction = new THREE.Vector3(point[0] - origin[0], point[1] - origin[1], 0).normalize();
  return { origin, direction: direction.toArray() };
}

const down = (square: Square) => act(() => scene().pressPointer(true, rayTo(square)));
const move = (square: Square) => act(() => scene().sendPointerRay(rayTo(square)));
const up = (square: Square, alt = false) => act(() => scene().pressPointer(false, rayTo(square), { alt }));
const tool = (container: HTMLElement, name: string) => click(byRole(container, "button", name));
const paintedOnBand = (id: number) => scene().layers.get("view_features")!.children.some((child) => child.name === `view_feature_${id}`);

test("a drag with Paint gives every square along its path to the active feature and saves once, on release", async () => {
  const container = await open([sea, hills], 2);
  tool(container, "Paint");
  down([20, 15]);
  move([22, 15]);                                     // a fast move: the square between is painted too
  expect(service.saved).toHaveLength(0);              // a draft while the button is down, shown on the band
  expect(container.querySelector(".feature-row[aria-current=true]")!.getAttribute("aria-label")).toBe("Hills, 4 squares");
  up([22, 15]);
  await settle();
  expect(service.saved).toHaveLength(1);
  expect(squaresOf(lastSaved(), 2)).toEqual([[10, 16], [20, 15], [21, 15], [22, 15]]);
  expect(squaresOf(lastSaved(), 1)).toEqual([[0, 15], [1, 15]]);
});

test("Erase takes a square from whichever feature has it", async () => {
  const container = await open([sea, hills], 2);
  tool(container, "Erase");
  down([0, 15]);
  up([0, 15]);
  await settle();
  expect(squaresOf(lastSaved(), 1)).toEqual([[1, 15]]);
  expect(squaresOf(lastSaved(), 2)).toEqual([[10, 16]]);
});

test("Box fills the rectangle between press and release, and with Alt held at release clears it from every feature", async () => {
  const container = await open([sea, hills], 2);
  tool(container, "Box");
  expect(byRole(container, "button", "Box").title).toMatch(/Alt/);
  down([30, 15]);
  move([31, 15]);
  move([32, 16]);
  up([32, 16]);
  await settle();
  expect(service.saved).toHaveLength(1);
  expect(squaresOf(lastSaved(), 2)).toEqual([[10, 16], [30, 15], [30, 16], [31, 15], [31, 16], [32, 15], [32, 16]]);
  down([179, 15]);
  up([0, 15], true);
  await settle();
  expect(squaresOf(lastSaved(), 1)).toEqual([[1, 15]]);
});

test("Point paints the square in which the eye sees the place clicked on the context or the terrain", async () => {
  const container = await open([sea, hills], 2);
  tool(container, "Point");
  scene().nextHit = [5, 105, 10];                     // due north of the eye, at its height
  down([60, 20]);
  up([60, 20]);
  await settle();
  expect(scene().hitLayersAsked.at(-1)).toEqual(["context", "terrain"]);
  expect(squaresOf(lastSaved(), 2)).toEqual([[0, 15], [10, 16]]);
  expect(squaresOf(lastSaved(), 1)).toEqual([[1, 15]]);
  const saves = service.saved.length;
  scene().nextHit = [5, 6, 100];                      // nearly straight up: above the band
  down([60, 20]);
  up([60, 20]);
  await settle();
  expect(service.saved).toHaveLength(saves);
  expect(container.textContent).toContain("That place is seen above or below the band, so it paints no square.");
});

test("with a tool on, the scene's left button works the tool; with Look around it orbits again; the tools are toggle buttons", async () => {
  const container = await open([sea, hills], 1);
  expect(scene().toolHoldsLeftButton).toBe(false);
  expect(byRole(container, "button", "Look around").getAttribute("aria-pressed")).toBe("true");
  tool(container, "Paint");
  expect(scene().toolHoldsLeftButton).toBe(true);
  expect(byRole(container, "button", "Paint").getAttribute("aria-pressed")).toBe("true");
  expect(byRole(container, "button", "Look around").getAttribute("aria-pressed")).toBe("false");
  tool(container, "Look around");
  expect(scene().toolHoldsLeftButton).toBe(false);
  down([20, 15]);                                     // the left button orbits: nothing is painted
  up([20, 15]);
  await settle();
  expect(service.saved).toHaveLength(0);
});

test("Escape during a stroke gives it up and saves nothing, and so does switching the tool", async () => {
  const container = await open([sea, hills], 2);
  tool(container, "Paint");
  down([20, 15]);
  expect(paintedOnBand(2)).toBe(true);
  act(() => { document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); });
  expect(container.querySelector(".feature-row[aria-current=true]")!.getAttribute("aria-label")).toBe("Hills, 1 square");
  up([20, 15]);
  await settle();
  expect(service.saved).toHaveLength(0);
  down([20, 15]);
  tool(container, "Erase");
  up([20, 15]);
  await settle();
  expect(service.saved).toHaveLength(0);
});

test("a stroke that changes nothing saves nothing and adds no undo step", async () => {
  const container = await open([sea, hills], 1);
  tool(container, "Paint");
  down([0, 15]);
  up([0, 15]);
  await settle();
  expect(service.saved).toHaveLength(0);
  expect(byRole<HTMLButtonElement>(container, "button", "Undo").disabled).toBe(true);
});

test("Undo brings back the squares as they were before the stroke and saves them; Redo does the stroke again", async () => {
  const container = await open([sea, hills], 2);
  tool(container, "Paint");
  down([0, 15]);
  up([0, 15]);
  await settle();
  expect(squaresOf(lastSaved(), 1)).toEqual([[1, 15]]);
  click(byRole(container, "button", "Undo"));
  await settle();
  expect(lastSaved().features).toEqual([sea, hills]);
  expect(byRole<HTMLButtonElement>(container, "button", "Undo").disabled).toBe(true);
  click(byRole(container, "button", "Redo"));
  await settle();
  expect(squaresOf(lastSaved(), 2)).toEqual([[0, 15], [10, 16]]);
  // Ctrl+Z with the focus in the window, not in a text field
  act(() => byRole(container, "button", "Paint").focus());
  act(() => { byRole(container, "button", "Paint").dispatchEvent(new KeyboardEvent("keydown", { key: "z", ctrlKey: true, bubbles: true })); });
  await settle();
  expect(lastSaved().features).toEqual([sea, hills]);
  // and not while typing in a field
  const saves = service.saved.length;
  const name = container.querySelector<HTMLInputElement>('input[aria-label="Name of Hills"]')!;
  act(() => name.focus());
  act(() => { name.dispatchEvent(new KeyboardEvent("keydown", { key: "y", ctrlKey: true, bubbles: true })); });
  await settle();
  expect(service.saved).toHaveLength(saves);
});

test("a By numbers Fill is a step of undo too, and a refused save brings the stored list back with no step left", async () => {
  const container = await open([sea, hills], 2);
  click(byRole(container, "button", "Fill"));            // the form's first rectangle: bearings 0 to 10, altitudes 0 to 10
  await settle();
  expect(byRole<HTMLButtonElement>(container, "button", "Undo").disabled).toBe(false);
  service.refuseWith = "Refused.";
  tool(container, "Paint");
  down([40, 15]);
  up([40, 15]);
  await settle();
  expect(container.textContent).toContain("Refused.");
  expect(byRole<HTMLButtonElement>(container, "button", "Undo").disabled).toBe(true);
  expect(byRole<HTMLButtonElement>(container, "button", "Redo").disabled).toBe(true);
});

test("closing the window during a stroke saves nothing", async () => {
  tool(await open([sea, hills], 2), "Paint");
  down([20, 15]);
  move([21, 15]);
  rendered!.unmount();
  rendered = null;
  await settle();
  expect(service.saved).toHaveLength(0);
});

test("the line under the view names the square under the pointer, its feature, and where a sight line there meets the ground", async () => {
  const container = await open([{ ...sea, squares: [[100, 13]] }, hills], 1);
  move([100, 13]);
  // Sea's level is 0, the eye 10 m above it: a sight line 3 degrees down meets the ground 191 m away
  expect(container.textContent).toContain("Bearing 200 to 202, altitude -4 to -2: Sea. A sight line here meets the ground 191 m away.");
  expect(scene().layers.get("view_pointer")).toBeTruthy();
  move([50, 20]);
  expect(container.textContent).toContain("Bearing 100 to 102, altitude 10 to 12.");
  expect(container.textContent).not.toContain("meets the ground");
  act(() => scene().sendPointerRay(null));
  expect(container.textContent).toContain("The grey picture is what the middle of the site sees.");
  expect(scene().layers.get("view_pointer")).toBeNull();
});

test("an active feature with Starts at shows the line on the wall where its ground starts", async () => {
  await open([sea, hills], 1);
  const band = scene().layers.get("view_features")!;
  expect(band.children.some((child) => child.name === "band_ground_start")).toBe(true);
});

test("when the view opens the camera frames the band", async () => {
  await open([sea, hills], 1);
  expect(scene().framedBands.at(-1)).toEqual(BAND);
});

test("with no active feature the tools are off and a line says to add a feature", async () => {
  const container = await open([]);
  for (const name of ["Paint", "Erase", "Box", "Point"]) expect(byRole<HTMLButtonElement>(container, "button", name).disabled).toBe(true);
  expect(container.textContent).toContain("Add a feature to paint");
  expect(scene().toolHoldsLeftButton).toBe(false);
});
