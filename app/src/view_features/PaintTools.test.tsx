import { act, useState } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as THREE from "three";
import type { ViewFeatureJson, ViewFeaturesBody, ViewFeaturesReply } from "../api_client/client";
import { byRole, click, renderForTest, settle, type, typeAndLeave, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { FakeViewerScene, pretendTheBrowserHasWebGl } from "../viewer/fake_scene_for_test";
import type { PointerRay } from "../viewer/scene";
import { landingOf, squareUnderRay, viewBandOf } from "../viewer/view_band";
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

const sea: ViewFeatureJson = { id: 1, name: "Sea", colour: "#3d85c6", squares: [[0, 15], [1, 15]] };
const hills: ViewFeatureJson = { id: 2, name: "Hills", colour: "#81b29a", squares: [[10, 16]] };

// The maximum volume 10 by 10 m and 20 m high on the local origin, the scene hemisphere centred on its middle: the eye at (5, 5, 10), the
// band round it on the hemisphere's rim
const MAX_VOLUME = new THREE.BoxGeometry(10, 10, 20).translate(5, 5, 10);
const HEMISPHERE = { centre: [5, 5, 0] as [number, number, number], radius: 50 };
const BAND = viewBandOf(HEMISPHERE, 10);

let rendered: RenderedOverlay | null = null;
let service = new FakeFeatures([]);
beforeEach(() => {
  window.localStorage.clear();
  pretendTheBrowserHasWebGl();
});
afterEach(() => { rendered?.unmount(); rendered = null; vi.unstubAllGlobals(); vi.restoreAllMocks(); });

function ClosableHost({ onClose }: { onClose: () => void }) {
  const features = useViewFeatures("t", "p");
  const [activeId, setActiveId] = useState<number | null>(2);
  return <ViewFeaturesWindow features={features} activeId={activeId} onActivate={setActiveId} criteria={[]} north={0} hemisphere={HEMISPHERE} defaultEyeHeightM={10}
                             geometry={{ maxVolume: MAX_VOLUME, testSurfaces: null, context: null, terrain: null }} onClose={onClose} />;
}

function Host({ startsOn, terrain = null }: { startsOn: number | null; terrain?: THREE.BufferGeometry | null }) {
  const features = useViewFeatures("t", "p");
  const [activeId, setActiveId] = useState<number | null>(startsOn);
  const active = features.features.some((feature) => feature.id === activeId) ? activeId : features.features[0]?.id ?? null;
  return <ViewFeaturesWindow features={features} activeId={active} onActivate={setActiveId} criteria={[]} north={0} hemisphere={HEMISPHERE} defaultEyeHeightM={10}
                             geometry={{ maxVolume: MAX_VOLUME, testSurfaces: null, context: null, terrain }} onClose={() => {}} />;
}

async function open(stored: ViewFeatureJson[], startsOn: number | null = null, terrain: THREE.BufferGeometry | null = null) {
  service = new FakeFeatures(stored);
  vi.stubGlobal("fetch", vi.fn(service.answer));
  rendered = renderForTest(<Host startsOn={startsOn} terrain={terrain} />);
  await settle();
  return rendered.container;
}

const scene = () => FakeViewerScene.ofFeaturesWindow!;
const lastSaved = () => service.saved[service.saved.length - 1];
const squaresOf = (body: ViewFeaturesBody, id: number) => body.features.find((feature) => feature.id === id)!.squares;

/** The middle of *square* where its sight line lands on the band. */
const middleOf = ([column, row]: Square) => landingOf(BAND, column * 2 + 1, -30 + row * 2 + 1, 0);

/** A ray from the eye along the sight line in the middle of *square*: it leaves the band where that square is drawn. */
function rayTo(square: Square): PointerRay {
  const point = middleOf(square);
  return { origin: BAND.eye, direction: [point[0] - BAND.eye[0], point[1] - BAND.eye[1], point[2] - BAND.eye[2]] };
}

const down = (square: Square) => act(() => scene().pressPointer(true, rayTo(square)));
const move = (square: Square) => act(() => scene().sendPointerRay(rayTo(square)));
const up = (square: Square, alt = false) => act(() => scene().pressPointer(false, rayTo(square), { alt }));
const tool = (container: HTMLElement, name: string) => click(byRole(container, "button", name));
const belowHorizonToggle = (container: HTMLElement) => container.querySelector<HTMLInputElement>('input[aria-label="Include below the horizon"]')!;
/** The squares the stroke layer draws given (in the active feature's colour) and taken away (crossed out); null without a stroke. */
function strokeDrawn(): { added: number; taken: number } | null {
  const layer = scene().layers.get("view_stroke");
  if (!layer) return null;
  const added = layer.getObjectByName("stroke_added") as THREE.Mesh, taken = layer.getObjectByName("stroke_taken") as THREE.LineSegments;
  return { added: added.geometry.getAttribute("position").count / 6, taken: taken.geometry.getAttribute("position").count / 4 };
}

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

test("Paint over another feature's squares leaves them to it, gives the active feature the free ones, and says what it left", async () => {
  const container = await open([sea, hills], 2);
  tool(container, "Paint");
  down([0, 15]);
  move([2, 15]);
  expect(strokeDrawn()).toEqual({ added: 1, taken: 0 });                       // the stroke shows only the free square it adds
  up([2, 15]);
  await settle();
  expect(squaresOf(lastSaved(), 1)).toEqual([[0, 15], [1, 15]]);
  expect(squaresOf(lastSaved(), 2)).toEqual([[2, 15], [10, 16]]);
  expect(container.textContent).toContain("2 squares belong to Sea and were left as they are.");
  move([2, 15]);                                                               // the same square: the line stays
  expect(container.textContent).toContain("2 squares belong to Sea and were left as they are.");
  move([3, 15]);                                                               // the pointer moves on over the wall: gone
  expect(container.textContent).not.toContain("were left as they are");
});

test("a stroke over the squares of several other features names none of them", async () => {
  const lake: ViewFeatureJson = { id: 3, name: "Lake", colour: "#9b72aa", squares: [[3, 15]] };
  const container = await open([sea, hills, lake], 2);
  tool(container, "Paint");
  down([0, 15]);
  move([3, 15]);
  up([3, 15]);
  await settle();
  expect(container.textContent).toContain("3 squares belong to other features and were left as they are.");
});

test("Erase takes squares from the active feature only; over other features' squares it saves nothing and adds no undo step", async () => {
  const container = await open([sea, hills], 2);
  tool(container, "Erase");
  down([0, 15]);
  move([1, 15]);
  expect(strokeDrawn()).toEqual({ added: 0, taken: 0 });
  up([1, 15]);
  await settle();
  expect(service.saved).toHaveLength(0);
  expect(byRole<HTMLButtonElement>(container, "button", "Undo").disabled).toBe(true);
  expect(container.textContent).not.toContain("were left as they are");
  down([10, 16]);
  up([10, 16]);
  await settle();
  expect(squaresOf(lastSaved(), 1)).toEqual([[0, 15], [1, 15]]);
  expect(squaresOf(lastSaved(), 2)).toEqual([]);
});

test("Box fills the rectangle between press and release, and with Alt held at release clears it from the active feature only", async () => {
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
  down([0, 15]);
  up([30, 16], true);                                                          // over Sea's squares and some of Hills'
  await settle();
  expect(squaresOf(lastSaved(), 1)).toEqual([[0, 15], [1, 15]]);
  expect(squaresOf(lastSaved(), 2)).toEqual([[31, 15], [31, 16], [32, 15], [32, 16]]);
});

test("Point paints the square in which the eye sees the place clicked on the context or the terrain", async () => {
  const container = await open([sea, hills], 2);
  tool(container, "Point");
  const bearing = (11 * Math.PI) / 180;
  scene().nextHit = [5 + 100 * Math.sin(bearing), 5 + 100 * Math.cos(bearing), 10];      // 11 degrees east of north, at the eye's height
  down([60, 20]);
  up([60, 20]);
  await settle();
  expect(scene().hitLayersAsked.at(-1)).toEqual(["context", "terrain"]);
  expect(squaresOf(lastSaved(), 2)).toEqual([[5, 15], [10, 16]]);
  expect(squaresOf(lastSaved(), 1)).toEqual([[0, 15], [1, 15]]);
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
  expect(strokeDrawn()).toEqual({ added: 1, taken: 0 });
  act(() => { document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); });
  expect(strokeDrawn()).toBeNull();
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
  down([0, 15]);                                      // Sea's own square
  up([0, 15]);
  await settle();
  expect(service.saved).toHaveLength(0);
  expect(byRole<HTMLButtonElement>(container, "button", "Undo").disabled).toBe(true);
});

test("Undo brings back the squares as they were before the stroke and saves them; Redo does the stroke again", async () => {
  const container = await open([sea, hills], 2);
  tool(container, "Paint");
  down([20, 15]);
  up([20, 15]);
  await settle();
  expect(squaresOf(lastSaved(), 2)).toEqual([[10, 16], [20, 15]]);
  click(byRole(container, "button", "Undo"));
  await settle();
  expect(lastSaved().features).toEqual([sea, hills]);
  expect(byRole<HTMLButtonElement>(container, "button", "Undo").disabled).toBe(true);
  click(byRole(container, "button", "Redo"));
  await settle();
  expect(squaresOf(lastSaved(), 2)).toEqual([[10, 16], [20, 15]]);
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
  let open_ = true;
  function Closable() {
    const [shown, setShown] = useState(true);
    open_ = shown;
    return shown ? <ClosableHost onClose={() => setShown(false)} /> : null;
  }
  service = new FakeFeatures([sea, hills]);
  vi.stubGlobal("fetch", vi.fn(service.answer));
  rendered = renderForTest(<Closable />);
  await settle();
  tool(rendered.container, "Paint");
  down([20, 15]);
  move([21, 15]);
  click(byRole(rendered.container, "button", "Close"));
  expect(open_).toBe(false);
  await settle();
  expect(service.saved).toHaveLength(0);
});

test("a cancelled pointer gives the stroke up and saves nothing; a left button let go while the right one is held ends it as a release", async () => {
  const container = await open([sea, hills], 2);
  tool(container, "Paint");
  down([20, 15]);
  act(() => scene().pressPointer(false, null, { cancelled: true }));
  expect(strokeDrawn()).toBeNull();
  move([21, 15]);                                     // no button held: nothing is added
  expect(strokeDrawn()).toBeNull();
  await settle();
  expect(service.saved).toHaveLength(0);
  down([30, 15]);
  act(() => scene().pressPointer(true, rayTo([30, 15]), { button: 2 }));      // the right one, to orbit
  up([31, 15]);                                       // the left let go first, as the scene tells it
  act(() => scene().pressPointer(false, rayTo([31, 15]), { button: 2 }));
  move([33, 15]);
  await settle();
  expect(service.saved).toHaveLength(1);
  expect(squaresOf(lastSaved(), 2)).toEqual([[10, 16], [30, 15], [31, 15]]);
  expect(strokeDrawn()).toBeNull();
});

test("a rename committed while a stroke is open saves the name with the stored squares; the release then saves the stroke as one step", async () => {
  const container = await open([sea, hills], 2);
  tool(container, "Paint");
  const name = container.querySelector<HTMLInputElement>('input[aria-label="Name of Hills"]')!;
  type(name, "Peaks");
  down([20, 15]);                                     // a free square, given to Hills in the draft
  act(() => name.dispatchEvent(new FocusEvent("focusout", { bubbles: true })));
  await settle();
  expect(lastSaved().features).toEqual([sea, { ...hills, name: "Peaks" }]);
  up([20, 15]);
  await settle();
  expect(lastSaved().features).toEqual([sea, { ...hills, name: "Peaks", squares: [[10, 16], [20, 15]] }]);
  click(byRole(container, "button", "Undo"));
  await settle();
  expect(lastSaved().features).toEqual([sea, { ...hills, name: "Peaks" }]);
  expect(byRole<HTMLButtonElement>(container, "button", "Undo").disabled).toBe(true);
});

test("a drag of many moves over the same square builds the band once and tells the stroke only when its squares change", async () => {
  const container = await open([sea, hills], 2);
  tool(container, "Paint");
  const bandBuilt = scene().layerSets.get("view_features");
  down([20, 15]);
  const strokeBuilt = scene().layerSets.get("view_stroke");
  for (let step = 0; step < 10; step++) move([20, 15]);
  expect(scene().layerSets.get("view_stroke")).toBe(strokeBuilt);
  move([21, 15]);
  expect(scene().layerSets.get("view_stroke")).toBe(strokeBuilt! + 1);
  expect(strokeDrawn()).toEqual({ added: 2, taken: 0 });
  expect(scene().layerSets.get("view_features")).toBe(bandBuilt);
  up([21, 15]);
  expect(scene().layerSets.get("view_features")).toBe(bandBuilt! + 1);       // the list with the stroke, shown at once
  await settle();
  expect(scene().layerSets.get("view_features")).toBe(bandBuilt! + 2);       // and the list the service confirmed
});

test("Erase marks only the active feature's squares it would take away; Box previews the free squares it adds, and clearing while Alt is held", async () => {
  const container = await open([sea, hills], 2);
  tool(container, "Erase");
  down([10, 16]);
  move([8, 16]);
  expect(strokeDrawn()).toEqual({ added: 0, taken: 1 });                       // [9, 16] and [8, 16] belong to no feature
  act(() => { document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); });
  tool(container, "Box");
  down([0, 16]);
  move([1, 15]);
  expect(strokeDrawn()).toEqual({ added: 2, taken: 0 });                       // Sea's two squares are not free
  act(() => { document.dispatchEvent(new KeyboardEvent("keydown", { key: "Alt", bubbles: true })); });
  expect(strokeDrawn()).toEqual({ added: 0, taken: 0 });                       // and not Hills' to take
  act(() => { document.dispatchEvent(new KeyboardEvent("keyup", { key: "Alt", bubbles: true })); });
  expect(strokeDrawn()).toEqual({ added: 2, taken: 0 });
});

test("Point's reason shows until the pointer moves to another square of the wall", async () => {
  const container = await open([sea, hills], 2);
  tool(container, "Point");
  move([60, 20]);
  scene().nextHit = null;
  down([60, 20]);
  up([60, 20]);
  move([60, 20]);
  expect(container.textContent).toContain("Click the context or the terrain");
  move([61, 20]);
  expect(container.textContent).not.toContain("Click the context or the terrain");
  expect(container.textContent).toContain("Bearing 122 to 124");
});

test("undo after a rename keeps the new name; after a delete it does not bring the feature back", async () => {
  const container = await open([sea, hills], 2);
  tool(container, "Paint");
  down([20, 15]);
  up([20, 15]);
  await settle();
  typeAndLeave(container.querySelector<HTMLInputElement>('input[aria-label="Name of Hills"]')!, "Peaks");
  await settle();
  click(byRole(container, "button", "Undo"));
  await settle();
  expect(lastSaved().features).toEqual([sea, { ...hills, name: "Peaks" }]);
  click(byRole(container, "button", "Redo"));
  await settle();
  click(byRole(container, "button", "Delete feature"));                         // Peaks, which no criterion keeps: it has a square, so it asks
  click(byRole(container.querySelector<HTMLElement>(".project-dialog")!, "button", "Delete feature"));
  await settle();
  expect(lastSaved().features.map((feature) => feature.name)).toEqual(["Sea"]);
  click(byRole(container, "button", "Undo"));
  await settle();
  expect(lastSaved().features).toEqual([sea]);                                  // Sea as it was, Peaks still gone
});

test("the line under the view names the square under the pointer, its feature, and where a sight line there meets the ground", async () => {
  const container = await open([{ ...sea, squares: [[100, 13]] }, hills], 1);
  move([100, 13]);
  // Without a terrain the ground is the base of the maximum volume, the eye 10 m above it: a sight line 3 degrees down meets it 191 m away
  expect(container.textContent).toContain("Bearing 200 to 202, altitude -4 to -2: Sea. A sight line here meets the ground 191 m away.");
  // The sight line runs from the eye to where the middle of the square lands, so it ends on its square
  const sight = scene().layers.get("view_pointer")!.getObjectByName("pointer_sight_line") as THREE.Line;
  const ends = sight.geometry.getAttribute("position");
  expect([ends.getX(0), ends.getY(0), ends.getZ(0)]).toEqual(BAND.eye);
  [ends.getX(1), ends.getY(1), ends.getZ(1)].forEach((value, index) => expect(value).toBeCloseTo(middleOf([100, 13])[index], 4));
  move([50, 20]);
  expect(container.textContent).toContain("Bearing 100 to 102, altitude 10 to 12.");
  expect(container.textContent).not.toContain("meets the ground");
  act(() => scene().sendPointerRay(null));
  expect(container.textContent).toContain("The grey picture is what the middle of the site sees.");
  expect(scene().layers.get("view_pointer")).toBeNull();
});

test("a click aimed at the ground inside the band paints the square of the wall behind it, below the ground level", async () => {
  const container = await open([sea, hills], 2);
  click(belowHorizonToggle(container));
  tool(container, "Paint");
  // From above and outside, toward the ground 20 m north of the eye: the ray goes on through the ground to the far wall
  const origin: [number, number, number] = [5, -195, 60];
  const ray: PointerRay = { origin, direction: [0, 220, -60] };
  const farWall = squareUnderRay(BAND, ray, 0)!;
  expect(farWall[0]).toBe(0);                                                        // north
  const middle = landingOf(BAND, farWall[0] * 2 + 1, -30 + farWall[1] * 2 + 1, 0);
  expect(middle[2]).toBeLessThan(0);                                                 // the wall below the ground level
  act(() => scene().pressPointer(true, ray));
  act(() => scene().pressPointer(false, ray));
  await settle();
  expect(squaresOf(lastSaved(), 2)).toEqual([[...farWall], [10, 16]].sort((a, b) => a[0] - b[0] || a[1] - b[1]));
});

test("with a terrain, a sight line under the pointer is measured to the terrain's lowest point", async () => {
  // The terrain's lowest point 30 m below the base of the maximum volume: the eye 40 m above it, a sight line 3 degrees down meets it 763 m away
  const terrain = new THREE.BoxGeometry(400, 400, 10).translate(5, 5, -25);
  const container = await open([{ ...sea, squares: [[100, 13]] }, hills], 1, terrain);
  move([100, 13]);
  expect(container.textContent).toContain("Bearing 200 to 202, altitude -4 to -2: Sea. A sight line here meets the ground 763 m away.");
});

test("when the view opens the camera frames the band", async () => {
  await open([sea, hills], 1);
  // No square below the horizon: the wall starts at the horizon, which does not change the framing
  expect(scene().framedBands.at(-1)).toEqual({ ...BAND, bottomDeg: 0 });
});

test("with no active feature the tools are off and a line says to add a feature", async () => {
  const container = await open([]);
  for (const name of ["Paint", "Erase", "Box", "Point"]) expect(byRole<HTMLButtonElement>(container, "button", name).disabled).toBe(true);
  expect(container.textContent).toContain("Add a feature to paint");
  expect(scene().toolHoldsLeftButton).toBe(false);
});

test("with Include below the horizon off, a drag down stops at the horizon and Point says a place below it paints nothing", async () => {
  const container = await open([sea, hills], 2);
  expect(belowHorizonToggle(container).checked).toBe(false);
  tool(container, "Paint");
  down([20, 16]);
  move([20, 15]);
  move([20, 10]);                                     // below the horizon: off the wall
  up([20, 10]);
  await settle();
  expect(squaresOf(lastSaved(), 2)).toEqual([[10, 16], [20, 15], [20, 16]]);
  tool(container, "Point");
  const saves = service.saved.length;
  scene().nextHit = [5, 5 + 100, 10 - 100 * Math.tan((5 * Math.PI) / 180)];      // north, 5 degrees down from the eye
  down([60, 20]);
  up([60, 20]);
  await settle();
  expect(service.saved).toHaveLength(saves);
  expect(container.textContent).toContain("That place is seen below the horizon. Turn on Include below the horizon to paint it.");
  click(belowHorizonToggle(container));
  down([60, 20]);
  up([60, 20]);
  await settle();
  expect(squaresOf(lastSaved(), 2)).toContainEqual([0, 12]);
});
