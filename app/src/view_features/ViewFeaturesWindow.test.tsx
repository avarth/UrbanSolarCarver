import { act, useState } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as THREE from "three";
import type { ViewFeatureJson, ViewFeaturesBody, ViewFeaturesReply } from "../api_client/client";
import { byRole, click, holdReply, renderForTest, settle, type, typeAndLeave, type RenderedOverlay } from "../viewer_overlays/render_for_test";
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

const sea: ViewFeatureJson = { id: 1, name: "Sea", colour: "#3d85c6", squares: [[0, 15], [1, 15]] };
const hills: ViewFeatureJson = { id: 2, name: "Hills", colour: "#81b29a", squares: [[10, 16]] };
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
                             hemisphere={{ centre: [5, 5, 0], radius: 50 }} defaultEyeHeightM={10} disabledReason={disabledReason}
                             onClose={() => {}} />;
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
  expect(lastSaved().features[2]).toEqual({ id: 3, name: "Feature 2", colour: "#3d85c6", squares: [] });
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

// A maximum volume on z = 0, 30 m high; a sea with squares below the horizon
const SEA_BELOW: ViewFeatureJson = { id: 1, name: "Sea", colour: "#3d85c6", squares: [[0, 13], [1, 13], [0, 14], [0, 15]] };
const MAX_VOLUME_GEOMETRY: ViewportGeometry = { ...NO_GEOMETRY, maxVolume: new THREE.BoxGeometry(10, 10, 30).translate(5, 5, 15) };

async function openWithMaxVolume(stored: ViewFeatureJson[]) {
  pretendTheBrowserHasWebGl();
  service = new FakeFeatures(stored);
  vi.stubGlobal("fetch", vi.fn(service.answer));
  rendered = renderForTest(<Host startsOn={1} geometry={MAX_VOLUME_GEOMETRY} />);
  await settle();
  return rendered.container;
}

test("a feature with squares below the horizon has no section Below the horizon, no Begins at or At level, no count, and the wall no dimmed squares or limit line", async () => {
  const container = await openWithMaxVolume([SEA_BELOW]);
  expect(container.textContent).not.toContain("Below the horizon");
  expect(container.querySelector('input[aria-label^="Begins at"], input[aria-label^="At level"]')).toBeNull();
  expect(container.textContent).not.toContain("No test point counts");
  expect([...container.querySelectorAll(".feature-panel input")].map((input) => input.getAttribute("aria-label"))).toEqual(["Name of Sea", "Colour of Sea"]);
  const band = FakeViewerScene.ofFeaturesWindow!.layers.get("view_features")!;
  expect(band.children.filter((child) => child.name.startsWith("view_")).map((child) => child.name)).toEqual(["view_feature_1"]);
  expect(band.children.some((child) => child.name.includes("limit") || child.name.includes("uncounted"))).toBe(false);
});

test("the line of what a Fill left goes when another feature is selected, and on undo and redo", async () => {
  pretendTheBrowserHasWebGl();
  service = new FakeFeatures([sea, hills]);
  vi.stubGlobal("fetch", vi.fn(service.answer));
  rendered = renderForTest(<Host startsOn={2} geometry={{ ...NO_GEOMETRY, maxVolume: new THREE.BoxGeometry(10, 10, 20).translate(5, 5, 10) }} />);
  await settle();
  const container = rendered.container;
  const left = "2 squares belong to Sea and were left as they are.";
  const fill = (to: string) => {
    type(box(container, "To (bearing, °) for Hills"), to);
    type(box(container, "Top (altitude, °) for Hills"), "2");
    click(byRole(container, "button", "Fill"));
  };
  fill("6");                                                            // gives Hills [2, 15], leaves Sea's two
  await settle();
  expect(container.textContent).toContain(left);
  click(byRole(container, "button", "Undo"));
  await settle();
  expect(container.textContent).not.toContain(left);
  fill("4");                                                            // only Sea's squares: nothing changes, Redo still waits
  await settle();
  expect(container.textContent).toContain(left);
  click(byRole(container, "button", "Redo"));
  await settle();
  expect(container.textContent).not.toContain(left);
  fill("4");
  await settle();
  expect(container.textContent).toContain(left);
  click(byRole(container, "button", "Sea, 2 squares"));
  expect(container.textContent).not.toContain(left);
});

test("the eye field says what it is: the height the band is drawn for, not where the test points are", async () => {
  await openWithMaxVolume([sea]);
  const eye = box(rendered!.container, "Height the band is drawn for (m)");
  expect(eye.title).toMatch(/middle height of the test surfaces/);
  expect(eye.title).toMatch(/view_eye_height_m$/);
  expect(rendered!.container.querySelector(".view-features-eye-note")!.textContent).toBe(
    "Only for this drawing: it sets where the horizon sits on the band and what the grey picture shows. The analysis uses every test point at its own height.");
});

test("there is no button to look from a test surface", async () => {
  const container = await openWithMaxVolume([sea]);
  expect([...container.querySelectorAll("button")].some((button) => /Look from|middle of the site/.test(button.textContent ?? ""))).toBe(false);
});

test("the panel gives the square count with its bearings and altitudes, and names the criteria that keep the feature in view", async () => {
  const container = await open([sea, hills], 1);
  expect(container.querySelector(".feature-extent")!.textContent).toBe("2 squares, bearings 0° to 4°, altitudes 0° to 2°");
  expect(container.querySelector(".feature-used-by")!.textContent).toBe("Used by Views 1 and Views 2");
  click(byRole(container, "button", "Hills, 1 square"));
  expect(container.querySelector(".feature-used-by")!.textContent).toBe("Used by Views 2");
  click(byRole(container, "button", "Add feature"));
  await settle();
  expect(container.querySelector(".feature-used-by")!.textContent).toBe("Used by No criterion yet. Tick it in a Views criterion to keep it in view.");
  expect(container.querySelector(".feature-extent")!.textContent).toBe("No squares yet");
});

test("every field's accessible name holds the feature's name", async () => {
  const container = await open([sea, hills], 1);
  const names = [...container.querySelectorAll(".feature-panel input, .by-numbers input")].map((input) => input.getAttribute("aria-label"));
  expect(names).toEqual(["Name of Sea", "Colour of Sea",
    "From (bearing, °) for Sea", "To (bearing, °) for Sea", "Bottom (altitude, °) for Sea", "Top (altitude, °) for Sea"]);
  click(byRole(container, "button", "Hills, 1 square"));
  expect([...container.querySelectorAll(".feature-panel input, .by-numbers input")].map((input) => input.getAttribute("aria-label"))).toEqual(["Name of Hills", "Colour of Hills",
    "From (bearing, °) for Hills", "To (bearing, °) for Hills", "Bottom (altitude, °) for Hills", "Top (altitude, °) for Hills"]);
});

test("By numbers: Fill gives the active feature the free squares of the rectangle and says which it left; Clear takes the active feature's only", async () => {
  pretendTheBrowserHasWebGl();
  service = new FakeFeatures([sea, hills]);
  vi.stubGlobal("fetch", vi.fn(service.answer));
  rendered = renderForTest(<Host startsOn={2} geometry={{ ...NO_GEOMETRY, maxVolume: new THREE.BoxGeometry(10, 10, 20).translate(5, 5, 10) }} />);
  await settle();
  const container = rendered.container;
  const [from, to, bottom, top] = ["From (bearing, °)", "To (bearing, °)", "Bottom (altitude, °)", "Top (altitude, °)"].map((label) => box(container, `${label} for Hills`));
  type(from, "0");
  type(to, "6");
  type(bottom, "0");
  type(top, "2");
  click(byRole(container, "button", "Fill"));
  await settle();
  expect(lastSaved().features).toEqual([sea, { ...hills, squares: [[2, 15], [10, 16]] }]);
  expect(container.querySelector(".feature-extent")!.textContent).toBe("2 squares, bearings 4° to 22°, altitudes 0° to 4°");
  expect(container.textContent).toContain("2 squares belong to Sea and were left as they are.");
  click(byRole(container, "button", "Clear"));
  await settle();
  expect(lastSaved().features).toEqual([sea, hills]);
  expect(container.textContent).not.toContain("were left as they are");
  const saves = service.saved.length;
  click(byRole(container, "button", "Clear"));                          // only Sea's squares left in the rectangle: nothing changes
  await settle();
  expect(service.saved).toHaveLength(saves);
});

test("Fill and Clear wait for numbers, and for an active feature", async () => {
  const container = await open([sea]);
  expect(byRole<HTMLButtonElement>(container, "button", "Fill").disabled).toBe(true);
  expect(byRole<HTMLButtonElement>(container, "button", "Clear").disabled).toBe(true);
  expect(byRole<HTMLButtonElement>(container, "button", "Clear").title).toBe("Take the squares of this rectangle from the selected feature");
  click(byRole(container, "button", "Sea, 2 squares"));
  expect(byRole<HTMLButtonElement>(container, "button", "Fill").disabled).toBe(false);
  expect(byRole<HTMLButtonElement>(container, "button", "Fill").title).toBe("Give the free squares of this rectangle to the selected feature");
  expect(byRole<HTMLButtonElement>(container, "button", "Clear").disabled).toBe(false);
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
  for (const label of ["Name", "Colour"]) expect(field(container, label, "Sea").disabled, label).toBe(true);
  expect(box(container, "Height the band is drawn for (m)").disabled).toBe(true);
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
  const eye = box(rendered.container, "Height the band is drawn for (m)");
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
  expect(box(rendered.container, "Height the band is drawn for (m)").disabled).toBe(true);
  const frame = rendered.container.ownerDocument.querySelector<HTMLElement>(".floating-window")!;
  expect(frame.style.width).toBe(`${Math.round(window.innerWidth * 0.7)}px`);
  expect(frame.style.height).toBe(`${Math.round(window.innerHeight * 0.75)}px`);
  release();
  await settle();
  expect(box(rendered.container, "Height the band is drawn for (m)").disabled).toBe(false);
});


test("Include below the horizon is off without squares there and on with them; turning it off takes them from every feature as one step of undo", async () => {
  const container = await openWithMaxVolume([sea, hills]);
  const toggle = () => box(container, "Include below the horizon");
  expect(toggle().checked).toBe(false);
  rendered!.unmount();
  const ridge: ViewFeatureJson = { id: 3, name: "Ridge", colour: "#f2cc8f", squares: [[40, 14], [40, 15]] };
  const opened = await openWithMaxVolume([SEA_BELOW, hills, ridge]);
  const toggleOf = () => box(opened, "Include below the horizon");
  expect(toggleOf().checked).toBe(true);
  expect(toggleOf().closest("label")!.title).toContain("Turning it off takes the squares below the horizon from every feature; Undo brings them back.");
  click(toggleOf());
  await settle();
  expect(lastSaved().features).toEqual([{ ...SEA_BELOW, squares: [[0, 15]] }, hills, { ...ridge, squares: [[40, 15]] }]);
  expect(opened.textContent).toContain("4 squares below the horizon taken from Sea, Ridge. Undo brings them back.");
  expect(toggleOf().checked).toBe(false);
  click(byRole(opened, "button", "Undo"));
  await settle();
  expect(lastSaved().features).toEqual([SEA_BELOW, hills, ridge]);
  expect(toggleOf().checked).toBe(true);
});

test("with Include below the horizon off, a Fill by numbers leaves out the squares below the horizon and says so; on, it fills them", async () => {
  const container = await openWithMaxVolume([sea, hills]);
  const [from, to, bottom, top] = ["From (bearing, °)", "To (bearing, °)", "Bottom (altitude, °)", "Top (altitude, °)"].map((label) => box(container, `${label} for Sea`));
  type(from, "20");
  type(to, "22");
  type(bottom, "-4");
  type(top, "2");
  click(byRole(container, "button", "Fill"));
  await settle();
  expect(lastSaved().features[0].squares).toEqual([[0, 15], [1, 15], [10, 15]]);
  expect(container.textContent).toContain("The squares below the horizon were left out. Turn on Include below the horizon to fill them.");
  click(box(container, "Include below the horizon"));
  click(byRole(container, "button", "Fill"));
  await settle();
  expect(lastSaved().features[0].squares).toEqual([[0, 15], [1, 15], [10, 13], [10, 14], [10, 15]]);
});

test("while a run is in progress Include below the horizon cannot be changed and says why", async () => {
  pretendTheBrowserHasWebGl();
  service = new FakeFeatures([SEA_BELOW]);
  vi.stubGlobal("fetch", vi.fn(service.answer));
  rendered = renderForTest(<Host startsOn={1} geometry={MAX_VOLUME_GEOMETRY} disabledReason="A run is in progress" />);
  await settle();
  const toggle = box(rendered.container, "Include below the horizon");
  expect([toggle.disabled, toggle.closest("label")!.title]).toEqual([true, "A run is in progress"]);
});
