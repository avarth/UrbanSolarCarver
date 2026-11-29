import { act, useState } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as THREE from "three";
import type { ViewFeatureJson, ViewFeaturesBody, ViewFeaturesReply } from "../api_client/client";
import { byRole, click, holdReply, press, renderForTest, settle, type, typeAndLeave, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { FakeViewerScene, pretendTheBrowserHasWebGl } from "../viewer/fake_scene_for_test";
import { ViewFeaturesWindow } from "./ViewFeaturesWindow";
import type { ViewportGeometry } from "./ViewFeaturesViewport";
import { useViewFeatures } from "./use_view_features";

vi.mock("../viewer/scene", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../viewer/scene")>()), ViewerScene: (await import("../viewer/fake_scene_for_test")).FakeViewerScene,
}));

/** The service's side of the view features: the stored list, the id the next feature takes, every body saved, and a refusal on demand. */
class FakeFeatures {
  features: ViewFeatureJson[];
  nextId: number;
  eyeHeightM: number | null = null;
  readonly saved: ViewFeaturesBody[] = [];
  refuseWith: string | null = null;
  /** While set, a PUT is answered only once this resolves. */
  savesWaitFor: Promise<void> | null = null;
  constructor(features: ViewFeatureJson[] = []) {
    this.features = features;
    this.nextId = Math.max(1, ...features.map((feature) => feature.id + 1));
  }
  answer = async (address: string, init?: RequestInit): Promise<Response> => {
    expect(address).toBe("/api/projects/p/view-features");
    if (init?.method === "PUT") {
      const body = JSON.parse(String(init.body)) as ViewFeaturesBody;
      this.saved.push(body);
      await holdReply(this.savesWaitFor);
      if (this.refuseWith !== null) return new Response(JSON.stringify({ detail: this.refuseWith }), { status: 422 });
      this.features = body.features;
      this.eyeHeightM = body.eye_height_m ?? null;
      this.nextId = Math.max(this.nextId, ...body.features.map((feature) => feature.id + 1));
    }
    const reply: ViewFeaturesReply = { features: this.features, eye_height_m: this.eyeHeightM, next_id: this.nextId };
    return new Response(JSON.stringify(reply), { status: 200 });
  };
}

const sea: ViewFeatureJson = { id: 1, name: "Sea", colour: "#3d85c6", squares: [[0, 15], [1, 15]], starts_at_m: 300, level_m: 0 };
const hills: ViewFeatureJson = { id: 2, name: "Hills", colour: "#81b29a", squares: [[10, 16]], starts_at_m: null, level_m: null };
const CRITERIA = [{ id: "1", name: "Views 1", view_feature_ids: [1] }, { id: "2", name: "Views 2", view_feature_ids: [1, 2] }];

let rendered: RenderedOverlay | null = null;
let service = new FakeFeatures();
beforeEach(() => {
  window.localStorage.clear();
  service = new FakeFeatures();
  vi.stubGlobal("fetch", vi.fn(service.answer));
});
afterEach(() => { rendered?.unmount(); rendered = null; vi.unstubAllGlobals(); vi.restoreAllMocks(); });

// Without a maximum volume the window's 3D view is a line; the test of the eye height gives it one
const NO_GEOMETRY: ViewportGeometry = { maxVolume: null, testSurfaces: null, context: null, terrain: null };

function Host({ criteria = CRITERIA, startsOn = null, geometry = NO_GEOMETRY, disabledReason = null }: {
  criteria?: typeof CRITERIA; startsOn?: number | null; geometry?: ViewportGeometry; disabledReason?: string | null;
}) {
  const features = useViewFeatures("t", "p");
  const [activeId, setActiveId] = useState<number | null>(startsOn);
  return <ViewFeaturesWindow features={features} activeId={activeId} onActivate={setActiveId} criteria={criteria} geometry={geometry} north={0}
                             hemisphere={{ centre: [0, 0, 0], radius: 50 }} defaultEyeHeightM={10} disabledReason={disabledReason} onClose={() => {}} />;
}

async function open(stored: ViewFeatureJson[], startsOn: number | null = null, criteria: typeof CRITERIA = CRITERIA) {
  service = new FakeFeatures(stored);
  vi.stubGlobal("fetch", vi.fn(service.answer));
  rendered = renderForTest(<Host startsOn={startsOn} criteria={criteria} />);
  await settle();
  return rendered.container;
}

const lastSaved = () => service.saved[service.saved.length - 1];
const field = (container: HTMLElement, label: string, name: string) => container.querySelector<HTMLInputElement>(`input[aria-label="${label} of ${name}"]`)!;
const box = (container: HTMLElement, label: string) => container.querySelector<HTMLInputElement>(`input[aria-label="${label}"]`)!;
const rowNames = (container: HTMLElement) => [...container.querySelectorAll(".feature-row-name")].map((row) => row.textContent);

test("the list shows each feature's colour, name and number of squares, the active one marked", async () => {
  const container = await open([sea, hills], 2);
  expect(rowNames(container)).toEqual(["Sea", "Hills"]);
  const rows = [...container.querySelectorAll<HTMLElement>(".feature-row")];
  expect(rows.map((row) => row.getAttribute("aria-label"))).toEqual(["Sea, 2 squares", "Hills, 1 square"]);
  expect(rows.map((row) => row.getAttribute("aria-current"))).toEqual([null, "true"]);
  expect(rows[0].querySelector<HTMLElement>(".feature-swatch")!.style.background).toBe("rgb(61, 133, 198)");
});

test("Add feature gives the next free name and the first unused colour, saves, and makes it the active one", async () => {
  const container = await open([{ ...sea, name: "Feature 1", colour: "#e07a5f" }, hills]);
  click(byRole(container, "button", "Add feature"));
  await settle();
  expect(lastSaved().features.map((feature) => [feature.id, feature.name, feature.colour])).toEqual([
    [1, "Feature 1", "#e07a5f"], [2, "Hills", "#81b29a"], [3, "Feature 2", "#3d85c6"],
  ]);
  expect(lastSaved().features[2]).toMatchObject({ squares: [], starts_at_m: null, level_m: null });
  expect(rowNames(container)).toEqual(["Feature 1", "Hills", "Feature 2"]);
  expect(container.querySelector(".feature-row[aria-current=true] .feature-row-name")!.textContent).toBe("Feature 2");
  click(byRole(container, "button", "Add feature"));
  await settle();
  expect(lastSaved().features.map((feature) => feature.id)).toEqual([1, 2, 3, 4]);
});

test("a rename saves when the field is left; a name another feature has is refused in the field and nothing is sent", async () => {
  const container = await open([sea, hills], 1);
  typeAndLeave(field(container, "Name", "Sea"), "Ocean");
  await settle();
  expect(lastSaved().features[0].name).toBe("Ocean");
  const saves = service.saved.length;
  typeAndLeave(field(container, "Name", "Ocean"), "hills");
  await settle();
  expect(container.querySelector("[role=alert]")!.textContent).toBe("Another feature has this name");
  expect(field(container, "Name", "Ocean").getAttribute("aria-invalid")).toBe("true");
  expect(service.saved).toHaveLength(saves);
  typeAndLeave(field(container, "Name", "Ocean"), "  ");
  expect(container.querySelector("[role=alert]")!.textContent).toBe("A feature needs a name");
});

test("a colour saves when the picker is left", async () => {
  const container = await open([sea, hills], 1);
  typeAndLeave(field(container, "Colour", "Sea"), "#112233");
  await settle();
  expect(lastSaved().features[0].colour).toBe("#112233");
});

test("Starts at and Level save when left, and Level is kept while Starts at is emptied", async () => {
  const container = await open([sea, hills], 1);
  typeAndLeave(field(container, "Starts at (m)", "Sea"), "");
  await settle();
  expect(lastSaved().features[0]).toMatchObject({ starts_at_m: null, level_m: 0 });
  typeAndLeave(field(container, "Level (m)", "Sea"), "12.5");
  await settle();
  expect(lastSaved().features[0]).toMatchObject({ starts_at_m: null, level_m: 12.5 });
  typeAndLeave(field(container, "Starts at (m)", "Sea"), "450");
  await settle();
  expect(lastSaved().features[0]).toMatchObject({ starts_at_m: 450, level_m: 12.5 });
  const saves = service.saved.length;
  typeAndLeave(field(container, "Starts at (m)", "Sea"), "-3");
  expect(container.querySelector("[role=alert]")!.textContent).toBe("Enter a distance above 0");
  typeAndLeave(field(container, "Level (m)", "Sea"), "high");
  expect(service.saved).toHaveLength(saves);
});

test("the panel gives the square count with its bearings and altitudes, and names the criteria that keep the feature in view", async () => {
  const container = await open([sea, hills], 1);
  expect(container.querySelector(".feature-extent")!.textContent).toBe("2 squares, bearings 0° to 4°, altitudes 0° to 2°");
  expect(container.querySelector(".feature-used-by")!.textContent).toBe("Used by Views 1 and Views 2");
  click(byRole(container, "button", "Hills, 1 square"));
  expect(container.querySelector(".feature-used-by")!.textContent).toBe("Used by Views 2");
  click(byRole(container, "button", "Add feature"));
  await settle();
  expect(container.querySelector(".feature-used-by")!.textContent).toBe("Used by No criterion");
  expect(container.querySelector(".feature-extent")!.textContent).toBe("No squares yet");
});

test("every field's accessible name holds the feature's name", async () => {
  const container = await open([sea, hills], 2);
  const names = [...container.querySelectorAll(".feature-panel input, .by-numbers input")].map((input) => input.getAttribute("aria-label"));
  expect(names).toEqual(["Name of Hills", "Colour of Hills", "Starts at (m) of Hills", "Level (m) of Hills",
    "From (bearing, °) for Hills", "To (bearing, °) for Hills", "Bottom (altitude, °) for Hills", "Top (altitude, °) for Hills"]);
});

test("By numbers: Fill gives the rectangle to the active feature, taking it from others; Clear takes it from whichever has it", async () => {
  const container = await open([sea, hills], 2);
  const [from, to, bottom, top] = ["From (bearing, °)", "To (bearing, °)", "Bottom (altitude, °)", "Top (altitude, °)"].map((label) => box(container, `${label} for Hills`));
  type(from, "0");
  type(to, "4");
  type(bottom, "0");
  type(top, "2");
  click(byRole(container, "button", "Fill"));
  await settle();
  expect(lastSaved().features).toEqual([
    { ...sea, squares: [] },
    { ...hills, squares: [[0, 15], [1, 15], [10, 16]] },
  ]);
  expect(container.querySelector(".feature-extent")!.textContent).toBe("3 squares, bearings 0° to 22°, altitudes 0° to 4°");
  type(to, "2");
  click(byRole(container, "button", "Clear"));
  await settle();
  expect(lastSaved().features[1].squares).toEqual([[1, 15], [10, 16]]);
});

test("Fill waits for numbers, and for an active feature", async () => {
  const container = await open([sea]);
  expect(byRole<HTMLButtonElement>(container, "button", "Fill").disabled).toBe(true);
  click(byRole(container, "button", "Sea, 2 squares"));
  expect(byRole<HTMLButtonElement>(container, "button", "Fill").disabled).toBe(false);
  type(box(container, "From (bearing, °) for Sea"), "");
  expect(byRole<HTMLButtonElement>(container, "button", "Fill").disabled).toBe(true);
  expect(byRole<HTMLButtonElement>(container, "button", "Clear").disabled).toBe(true);
});

test("a refused save shows the service's sentences and brings the stored list back", async () => {
  const container = await open([sea, hills], 1);
  service.refuseWith = "Two view features are called Sea; give each its own name.";
  click(byRole(container, "button", "Add feature"));
  await settle();
  expect(container.querySelector(".view-features-side > [role=alert]")!.textContent).toBe("Two view features are called Sea; give each its own name.");
  expect(rowNames(container)).toEqual(["Sea", "Hills"]);
  service.refuseWith = null;
  click(byRole(container, "button", "Add feature"));
  await settle();
  expect(container.querySelector(".view-features-side > [role=alert]")).toBeNull();
  expect(rowNames(container)).toEqual(["Sea", "Hills", "Feature 1"]);
});

test("a feature no criterion keeps in view asks first while it has squares, and is deleted at once without; the focus goes to the next row", async () => {
  const hillsOnly = { ...hills, id: 2 };
  const third: ViewFeatureJson = { id: 3, name: "Lake", colour: "#9b72aa", squares: [] };
  service = new FakeFeatures([sea, hillsOnly, third]);
  vi.stubGlobal("fetch", vi.fn(service.answer));
  rendered = renderForTest(<Host criteria={[{ id: "1", name: "Views 1", view_feature_ids: [1] }]} startsOn={2} />);
  await settle();
  const container = rendered.container;
  click(byRole(container, "button", "Delete feature"));
  const dialog = container.querySelector<HTMLElement>(".project-dialog")!;
  expect(dialog.textContent).toContain("Deleting Hills loses its 1 square. This cannot be undone.");
  expect(dialog.textContent).not.toContain("kept in view");
  expect(service.saved).toHaveLength(0);
  click(byRole(dialog, "button", "Delete feature"));
  await settle();
  expect(container.querySelector(".project-dialog")).toBeNull();
  expect(lastSaved().features.map((feature) => feature.name)).toEqual(["Sea", "Lake"]);
  expect(document.activeElement).toBe(byRole(container, "button", "Lake, 0 squares"));
  expect(container.querySelector(".feature-row[aria-current=true] .feature-row-name")!.textContent).toBe("Lake");
  // Lake has no squares: deleted at once. The last row's delete moves the focus to the one before; the only one left, to the button that adds
  click(byRole(container, "button", "Delete feature"));
  await settle();
  expect(container.querySelector(".project-dialog")).toBeNull();
  expect(lastSaved().features.map((feature) => feature.name)).toEqual(["Sea"]);
  expect(document.activeElement).toBe(byRole(container, "button", "Sea, 2 squares"));
});

test("the only feature deleted leaves the focus on Add feature", async () => {
  const container = await open([{ ...hills, squares: [] }], 2, []);
  click(byRole(container, "button", "Delete feature"));
  await settle();
  expect(rowNames(container)).toEqual([]);
  expect(container.textContent).toContain("No features yet");
  expect(document.activeElement).toBe(byRole(container, "button", "Add feature"));
});

test("deleting a feature that criteria keep in view asks first and names them; Cancel changes nothing", async () => {
  const container = await open([sea, hills], 1);
  click(byRole(container, "button", "Delete feature"));
  const dialog = container.querySelector<HTMLElement>(".project-dialog")!;
  expect(dialog.textContent).toContain("Sea is kept in view by Views 1 and Views 2. Deleting it takes it out of there too, and its 2 squares are lost. " +
    "This cannot be undone.");
  expect(service.saved).toHaveLength(0);
  click(byRole(dialog, "button", "Cancel"));
  expect(container.querySelector(".project-dialog")).toBeNull();
  expect(service.saved).toHaveLength(0);
  click(byRole(container, "button", "Delete feature"));
  click(byRole(container.querySelector<HTMLElement>(".project-dialog")!, "button", "Delete feature"));
  await settle();
  expect(lastSaved().features.map((feature) => feature.name)).toEqual(["Hills"]);
  expect(document.activeElement).toBe(byRole(container, "button", "Hills, 1 square"));
});

test("while a run is in progress every control that saves is off and says why; looking around and choosing a feature still work", async () => {
  pretendTheBrowserHasWebGl();
  service = new FakeFeatures([sea, hills]);
  vi.stubGlobal("fetch", vi.fn(service.answer));
  const geometry = { ...NO_GEOMETRY, maxVolume: new THREE.BoxGeometry(10, 10, 20).translate(5, 5, 10) };
  rendered = renderForTest(<Host startsOn={1} geometry={geometry} />);
  await settle();
  const container = rendered.container;
  const button = (label: string) => byRole<HTMLButtonElement>(container, "button", label);
  click(button("Fill"));                              // a step to undo, made before the run
  await settle();
  const saves = service.saved.length;
  rendered.rerender(<Host startsOn={1} geometry={geometry} disabledReason="A run is in progress" />);
  for (const label of ["Paint", "Erase", "Box", "Point", "Add feature", "Delete feature", "Fill", "Clear", "Undo", "Redo"]) {
    expect(button(label).disabled, label).toBe(true);
  }
  for (const label of ["Paint", "Fill", "Add feature", "Delete feature"]) expect(button(label).title, label).toBe("A run is in progress");
  for (const label of ["Name", "Colour", "Starts at (m)", "Level (m)"]) expect(field(container, label, "Sea").disabled, label).toBe(true);
  expect(box(container, "Eye height (m)").disabled).toBe(true);
  expect(container.querySelector(".paint-tools-note")!.textContent).toBe("A run is in progress");
  expect(button("Look around").disabled).toBe(false);
  click(button("Hills, 1 square"));
  expect(container.querySelector(".feature-row[aria-current=true] .feature-row-name")!.textContent).toBe("Hills");
  act(() => button("Look around").focus());
  act(() => { button("Look around").dispatchEvent(new KeyboardEvent("keydown", { key: "z", ctrlKey: true, bubbles: true })); });
  await settle();
  expect(service.saved).toHaveLength(saves);
});

test("a change shows at once, before the service has answered, and two adds in a row take two ids", async () => {
  const container = await open([sea]);
  let release = () => {};
  service.savesWaitFor = new Promise<void>((resolve) => { release = resolve; });
  click(byRole(container, "button", "Add feature"));
  click(byRole(container, "button", "Add feature"));
  expect(rowNames(container)).toEqual(["Sea", "Feature 1", "Feature 2"]);
  release();
  await settle();
  expect(service.saved.map((body) => body.features.map((feature) => feature.id))).toEqual([[1, 2], [1, 2, 3]]);
  expect(rowNames(container)).toEqual(["Sea", "Feature 1", "Feature 2"]);
});

test("a colour is saved when the picker reports its final value, and not again when the field is then left", async () => {
  const container = await open([sea, hills], 1);
  const colour = field(container, "Colour", "Sea");
  type(colour, "#445566");
  expect(service.saved).toHaveLength(0);
  act(() => { colour.dispatchEvent(new Event("change", { bubbles: true })); });
  await settle();
  expect(service.saved.map((body) => body.features[0].colour)).toEqual(["#445566"]);
  act(() => colour.dispatchEvent(new FocusEvent("focusout", { bubbles: true })));
  await settle();
  expect(service.saved).toHaveLength(1);
  act(() => { colour.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(service.saved).toHaveLength(1);
});

test("while the features are not read, Add feature, Fill and Clear wait and nothing is sent; after a failed read, Try again reads them", async () => {
  let failing = true;
  const answer = service.answer;
  vi.stubGlobal("fetch", vi.fn(async (address: string, init?: RequestInit) => {
    if (failing && init?.method !== "PUT") throw new TypeError("network down");
    return answer(address, init);
  }));
  rendered = renderForTest(<Host />);
  await settle();
  const container = rendered.container;
  expect(container.querySelector("[role=alert]")!.textContent).toBe("The view features could not be loaded.");
  for (const label of ["Add feature", "Fill", "Clear"]) expect(byRole<HTMLButtonElement>(container, "button", label).disabled).toBe(true);
  click(byRole(container, "button", "Add feature"));
  click(byRole(container, "button", "Fill"));
  await settle();
  expect(service.saved).toHaveLength(0);
  failing = false;
  service.features = [sea];
  click(byRole(container, "button", "Try again"));
  await settle();
  expect(rowNames(container)).toEqual(["Sea"]);
  expect(container.querySelector("[role=alert]")).toBeNull();
  expect(container.textContent).not.toContain("Try again");
  expect(byRole<HTMLButtonElement>(container, "button", "Add feature").disabled).toBe(false);
});

test("a change made before the first answer is not sent, so it cannot replace the stored features", async () => {
  let release = () => {};
  const gate = new Promise<void>((resolve) => { release = resolve; });
  service = new FakeFeatures([sea, hills]);
  const answer = service.answer;
  vi.stubGlobal("fetch", vi.fn(async (address: string, init?: RequestInit) => {
    if (init?.method !== "PUT") await gate;
    return answer(address, init);
  }));
  rendered = renderForTest(<Host />);
  const container = rendered.container;
  expect(byRole<HTMLButtonElement>(container, "button", "Add feature").disabled).toBe(true);
  click(byRole(container, "button", "Add feature"));
  release();
  await settle();
  expect(service.saved).toHaveLength(0);
  expect(service.features).toEqual([sea, hills]);
  expect(rowNames(container)).toEqual(["Sea", "Hills"]);
});

test("without a maximum volume the 3D view is a line; with one, the eye height typed there is saved with the features and the band shows them", async () => {
  const container = await open([sea]);
  expect(container.textContent).toContain("Add a maximum volume to see the band.");
  rendered!.unmount();

  pretendTheBrowserHasWebGl();
  service = new FakeFeatures([sea]);
  vi.stubGlobal("fetch", vi.fn(service.answer));
  rendered = renderForTest(<Host geometry={{ ...NO_GEOMETRY, maxVolume: new THREE.BoxGeometry(10, 10, 20).translate(5, 5, 10) }} />);
  await settle();
  const band = FakeViewerScene.ofFeaturesWindow!.layers.get("view_features")!;
  expect(band.children.filter((child) => child.name === "view_feature_1")).toHaveLength(1);
  const eye = box(rendered.container, "Eye height (m)");
  expect(eye.value).toBe("10");
  expect(eye.disabled).toBe(false);
  typeAndLeave(eye, "4");
  await settle();
  expect(lastSaved().eye_height_m).toBe(4);
  expect(lastSaved().features).toEqual([sea]);
  expect(FakeViewerScene.ofFeaturesWindow!.skylines.at(-1)!.eye).toEqual([5, 5, 4]);
});

test("the eye height cannot be typed before the features have loaded, and the window first opens over most of the app's window", async () => {
  pretendTheBrowserHasWebGl();
  let release = () => {};
  const gate = new Promise<void>((resolve) => { release = resolve; });
  service = new FakeFeatures([sea]);
  const answer = service.answer;
  vi.stubGlobal("fetch", vi.fn(async (address: string, init?: RequestInit) => {
    await gate;
    return answer(address, init);
  }));
  rendered = renderForTest(<Host geometry={{ ...NO_GEOMETRY, maxVolume: new THREE.BoxGeometry(10, 10, 20) }} />);
  expect(box(rendered.container, "Eye height (m)").disabled).toBe(true);
  const frame = rendered.container.ownerDocument.querySelector<HTMLElement>(".floating-window")!;
  expect(frame.style.width).toBe(`${Math.round(window.innerWidth * 0.7)}px`);
  expect(frame.style.height).toBe(`${Math.round(window.innerHeight * 0.75)}px`);
  release();
  await settle();
  expect(box(rendered.container, "Eye height (m)").disabled).toBe(false);
});

// Look from a test surface ------------------------------------------------------------------------------------------------------

// The maximum volume 10 by 10 m and 20 m high (the eye at (5, 5, 10)) and a test surface on its east side
const LOOK_GEOMETRY: ViewportGeometry = {
  maxVolume: new THREE.BoxGeometry(10, 10, 20).translate(5, 5, 10), testSurfaces: new THREE.BoxGeometry(0.1, 10, 20).translate(10, 5, 10), context: null, terrain: null,
};
const LOOK_BUTTON = "Look from a test surface";
const lookScene = () => FakeViewerScene.ofFeaturesWindow!;
const clickSurface = (point: [number, number, number]) => act(() => lookScene().clickLayer("test_surfaces", {
  distance: 1, point: new THREE.Vector3(...point), object: new THREE.Mesh(), face: { a: 0, b: 1, c: 2, normal: new THREE.Vector3(1, 0, 0), materialIndex: 0 },
}));

async function openLooking(geometry: ViewportGeometry = LOOK_GEOMETRY) {
  service = new FakeFeatures([sea, hills]);
  vi.stubGlobal("fetch", vi.fn(service.answer));
  pretendTheBrowserHasWebGl();
  rendered = renderForTest(<Host startsOn={1} geometry={geometry} />);
  await settle();
  return rendered.container;
}

test("Look from a test surface arms the next click and switches to Look around; a click elsewhere changes nothing and Escape gives it up", async () => {
  const container = await openLooking();
  click(byRole(container, "button", "Paint"));
  expect(byRole(container, "button", "Paint").getAttribute("aria-pressed")).toBe("true");
  const button = byRole(container, "button", LOOK_BUTTON);
  expect(button.getAttribute("aria-pressed")).toBe("false");
  expect(button.title).toMatch(/1 m in front of the place clicked/);
  expect(lookScene().clickListenerCount("test_surfaces")).toBe(0);

  click(button);
  expect(button.getAttribute("aria-pressed")).toBe("true");
  expect(byRole(container, "button", "Look around").getAttribute("aria-pressed")).toBe("true");
  expect(byRole(container, "button", "Paint").getAttribute("aria-pressed")).toBe("false");
  expect(lookScene().clickListenerCount("test_surfaces")).toBe(1);
  expect(container.textContent).toContain("Click a test surface to look from it.");
  act(() => lookScene().clickLayer("context", { distance: 1, point: new THREE.Vector3(), object: new THREE.Mesh() }));      // a click on anything else
  expect(button.getAttribute("aria-pressed")).toBe("true");
  expect(lookScene().skylines).toHaveLength(1);

  press(document.body, "Escape");
  expect(button.getAttribute("aria-pressed")).toBe("false");
  expect(lookScene().clickListenerCount("test_surfaces")).toBe(0);
  expect(container.textContent).toContain("The grey picture is what the middle of the site sees.");

  click(button);                                                                    // pressed again while armed: given up too
  click(button);
  expect(button.getAttribute("aria-pressed")).toBe("false");
  click(button);
  click(byRole(container, "button", "Box"));                                        // choosing a painting tool gives it up
  expect(button.getAttribute("aria-pressed")).toBe("false");
  expect(lookScene().clickListenerCount("test_surfaces")).toBe(0);
});

test("with a point set the painting tools are off with their reason, the picture is drawn from the point, and Back restores the eye", async () => {
  const container = await openLooking();
  click(byRole(container, "button", LOOK_BUTTON));
  clickSurface([10.05, 5, 10]);                                                     // the surface faces east, as the camera stands: out to x = 11.05
  expect(lookScene().skylines.map(({ eye }) => eye)).toEqual([[5, 5, 10], [11.05, 5, 10]]);
  expect(lookScene().clickListenerCount("test_surfaces")).toBe(0);                  // one point, then disarmed
  expect(byRole(container, "button", "Back to the middle of the site").getAttribute("aria-pressed")).toBeNull();
  expect(container.textContent).toContain("The grey picture is what this point sees.");
  for (const name of ["Paint", "Erase", "Box", "Point"]) {
    const tool = byRole<HTMLButtonElement>(container, "button", name);
    expect(tool.disabled).toBe(true);
    expect(tool.title).toBe("Go back to the middle of the site to paint.");
  }
  expect(byRole(container, "button", "Look around").getAttribute("aria-pressed")).toBe("true");
  expect(lookScene().toolHoldsLeftButton).toBe(false);
  expect(container.querySelector<HTMLInputElement>('input[aria-label="Eye height (m)"]')!.disabled).toBe(true);
  expect(lookScene().layers.get("view_look_from")).toBeTruthy();

  click(byRole(container, "button", "Back to the middle of the site"));
  expect(lookScene().skylines.map(({ eye }) => eye)).toEqual([[5, 5, 10], [11.05, 5, 10], [5, 5, 10]]);
  expect(byRole(container, "button", LOOK_BUTTON).getAttribute("aria-pressed")).toBe("false");
  for (const name of ["Paint", "Erase", "Box", "Point"]) expect(byRole<HTMLButtonElement>(container, "button", name).disabled).toBe(false);
  expect(lookScene().layers.get("view_look_from")).toBeNull();
  expect(container.querySelector<HTMLInputElement>('input[aria-label="Eye height (m)"]')!.disabled).toBe(false);
});

test("a change of the geometry forgets the point, and closing the window does too", async () => {
  const container = await openLooking();
  click(byRole(container, "button", LOOK_BUTTON));
  clickSurface([10.05, 5, 10]);
  expect(byRole(container, "button", "Back to the middle of the site")).toBeTruthy();

  rendered!.rerender(<Host startsOn={1} geometry={{ ...LOOK_GEOMETRY, context: new THREE.BoxGeometry(2, 2, 2).translate(30, 5, 1) }} />);
  await settle();
  expect(byRole(container, "button", LOOK_BUTTON)).toBeTruthy();
  expect(lookScene().skylines.at(-1)!.eye).toEqual([5, 5, 10]);

  click(byRole(container, "button", LOOK_BUTTON));
  clickSurface([10.05, 5, 10]);
  rendered!.unmount();
  rendered = renderForTest(<Host startsOn={1} geometry={LOOK_GEOMETRY} />);         // the window opened again
  await settle();
  expect(byRole(rendered.container, "button", LOOK_BUTTON)).toBeTruthy();
  expect(lookScene().skylines.map(({ eye }) => eye)).toEqual([[5, 5, 10]]);
});

test("without test surfaces the button is off, and says why", async () => {
  const container = await openLooking({ ...LOOK_GEOMETRY, testSurfaces: null });
  const button = byRole<HTMLButtonElement>(container, "button", LOOK_BUTTON);
  expect(button.disabled).toBe(true);
  expect(button.title).toBe("The project has no test surfaces.");
});
