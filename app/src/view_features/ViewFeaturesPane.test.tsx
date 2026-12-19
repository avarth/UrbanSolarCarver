import { act, useState } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as THREE from "three";
import type { ViewFeatureJson, ViewFeaturesBody, ViewFeaturesReply } from "../api_client/client";
import { byRole, click, holdReply, renderForTest, settle, type, typeAndLeave, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { FakeViewerScene } from "../viewer/fake_scene_for_test";
import type { PointerRay, ViewerScene } from "../viewer/scene";
import { landingOf, squareUnderRay, viewBandOf } from "../viewer/view_band";
import type { Square } from "../viewer/view_squares";
import { useSceneLayers } from "../viewer_overlays/use_scene_layers";
import type { ViewPainting } from "../viewer_overlays/ViewerPane";
import { messages } from "../messages";
import { useViewFeatures } from "./use_view_features";
import { useViewFeaturesEditor } from "./use_view_features_editor";
import { ViewFeaturesPane } from "./ViewFeaturesPane";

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

const sea: ViewFeatureJson = { id: 1, name: "Sea", colour: "#3d85c6", squares: [[0, 15], [1, 15]], blocks_sun_and_sky: false };
const hills: ViewFeatureJson = { id: 2, name: "Hills", colour: "#81b29a", squares: [[10, 16]], blocks_sun_and_sky: false };
const CRITERIA = [{ id: "1", name: "Views 1", view_feature_ids: [1] }, { id: "2", name: "Views 2", view_feature_ids: [1, 2] }];

// The maximum volume 10 by 10 m and 20 m high on the local origin, the scene hemisphere centred on its middle: the eye at (5, 5, 10), the
// band round it on the hemisphere's rim
const MAX_VOLUME = new THREE.BoxGeometry(10, 10, 20).translate(5, 5, 10);
const HEMISPHERE = { centre: [5, 5, 0] as [number, number, number], radius: 50 };
const BAND = viewBandOf(HEMISPHERE, 10);

let rendered: RenderedOverlay | null = null;
let service = new FakeFeatures();
let testScene = new FakeViewerScene(document.createElement("div"));
/** The painting the editor gave last; null while it gives none. */
let lastPainting: ViewPainting | null = null;
beforeEach(() => {
  window.localStorage.clear();
  service = new FakeFeatures();
  vi.stubGlobal("fetch", vi.fn(service.answer));
  testScene = new FakeViewerScene(document.createElement("div"));
  lastPainting = null;
});
afterEach(() => { rendered?.unmount(); rendered = null; vi.unstubAllGlobals(); vi.restoreAllMocks(); });

const real = (scene: FakeViewerScene) => scene as unknown as ViewerScene;

/** The main view's part, as ViewerPane plays it: it draws the painter and puts the band it tells in the slot "view_features". */
function View({ painting }: { painting: ViewPainting }) {
  const [band, setBand] = useState<THREE.Object3D | null>(null);
  useSceneLayers(real(testScene), [{ name: "view_features", object: band, visible: true, dimmed: false }]);
  return painting.painter(real(testScene), [], setBand);
}

interface HostProps {
  criteria?: typeof CRITERIA;
  startsOn?: number | null;
  maxVolume?: THREE.BufferGeometry | null;
  context?: THREE.BufferGeometry | null;
  terrain?: THREE.BufferGeometry | null;
  disabledReason?: string | null;
  otherToolOn?: boolean;
  endOtherTools?: () => void;
}

function Host({ criteria = CRITERIA, startsOn = null, maxVolume = null, context = null, terrain = null, disabledReason = null, otherToolOn = false,
  endOtherTools = () => {} }: HostProps) {
  const features = useViewFeatures("t", "p");
  const [activeId, setActiveId] = useState<number | null>(startsOn);
  const editor = useViewFeaturesEditor({
    features, activeId, onActivate: setActiveId, geometry: { maxVolume, context, terrain }, north: 0, hemisphere: maxVolume === null ? null : HEMISPHERE,
    defaultEyeHeightM: 10, disabledReason, otherToolOn, endOtherTools, open: true,
  });
  lastPainting = editor.painting;
  return (
    <>
      <ViewFeaturesPane {...editor.pane} criteria={criteria} />
      {editor.bar}
      {editor.painting !== null && <View painting={editor.painting} />}
    </>
  );
}

async function open(stored: ViewFeatureJson[], startsOn: number | null = null, criteria: typeof CRITERIA = CRITERIA) {
  service = new FakeFeatures(stored);
  vi.stubGlobal("fetch", vi.fn(service.answer));
  rendered = renderForTest(<Host startsOn={startsOn} criteria={criteria} />);
  await settle();
  return rendered.container;
}

/** The pane with a maximum volume, so the main view paints: *startsOn* active. */
async function openToPaint(stored: ViewFeatureJson[], startsOn: number | null = 1, props: HostProps = {}) {
  service = new FakeFeatures(stored);
  vi.stubGlobal("fetch", vi.fn(service.answer));
  rendered = renderForTest(<Host startsOn={startsOn} maxVolume={MAX_VOLUME} {...props} />);
  await settle();
  return rendered.container;
}

const scene = () => testScene;
const lastSaved = () => service.saved[service.saved.length - 1];
const squaresOf = (body: ViewFeaturesBody, id: number) => body.features.find((feature) => feature.id === id)!.squares;
const field = (container: HTMLElement, label: string, name: string) => container.querySelector<HTMLInputElement>(`input[aria-label="${label} of ${name}"]`)!;
const box = (container: HTMLElement, label: string) => container.querySelector<HTMLInputElement>(`input[aria-label="${label}"]`)!;
const eyeField = (container: HTMLElement) => container.querySelector<HTMLInputElement>(".view-features-eye input")!;
/** The text of the "i" beside *label*. */
const aboutText = (container: HTMLElement, label: string) => {
  const info = container.querySelector<HTMLButtonElement>(`.setting-info[aria-label="${messages.aboutSetting(label)}"]`)!;
  click(info);
  const shown = container.querySelector('[role="tooltip"]')!.textContent!;
  click(info);
  return shown;
};
/** Chooses *item* in the menu of the feature *name*. */
const chooseFor = (container: HTMLElement, name: string, item: string) => {
  click(byRole(container, "button", `Actions for ${name}`));
  click(byRole(container, "menuitem", item));
};
const nameInDialog = (container: HTMLElement) => container.querySelector<HTMLInputElement>('.project-dialog input[aria-label="Name"]')!;
/** Renames the feature *name* to *next* in its dialog. */
const rename = (container: HTMLElement, name: string, next: string) => {
  chooseFor(container, name, "Rename");
  type(nameInDialog(container), next);
  click(byRole(container.querySelector<HTMLElement>(".project-dialog")!, "button", "Rename"));
};
/** Shows the fields of Numbers in the drawing bar. */
const openNumbers = (container: HTMLElement) => click(byRole(container, "button", "Numbers"));
const rowNames = (container: HTMLElement) => [...container.querySelectorAll(".feature-row-name")].map((row) => row.textContent);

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
const belowHorizonToggle = (container: HTMLElement) => box(container, "Include below the horizon");
const pressKey = (target: EventTarget, key: string, extra: KeyboardEventInit = {}) =>
  act(() => { target.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, ...extra })); });
/** The squares the stroke layer draws given (in the active feature's colour) and taken away (crossed out); null without a stroke. */
function strokeDrawn(): { added: number; taken: number } | null {
  const layer = scene().layers.get("view_stroke");
  if (!layer) return null;
  const added = layer.getObjectByName("stroke_added") as THREE.Mesh, taken = layer.getObjectByName("stroke_taken") as THREE.LineSegments;
  return { added: added.geometry.getAttribute("position").count / 6, taken: taken.geometry.getAttribute("position").count / 4 };
}

// ---- The list, the details of a feature and Numbers ----

test("the list shows each feature's colour, name and number of squares, the active one marked", async () => {
  const container = await open([sea, hills], 2);
  expect(rowNames(container)).toEqual(["Sea", "Hills"]);
  const rows = [...container.querySelectorAll<HTMLElement>(".feature-row")];
  expect(rows.map((row) => row.getAttribute("aria-label"))).toEqual(["Sea, 2 squares", "Hills, 1 square"]);
  expect(rows.map((row) => row.getAttribute("aria-current"))).toEqual([null, "true"]);
  expect(rows[0].querySelector<HTMLElement>(".feature-swatch")!.style.background).toBe("rgb(61, 133, 198)");
});

test("the section has no title or close button of its own (Inputs names it); its first row counts the features, with an (i)", async () => {
  service = new FakeFeatures([sea]);
  vi.stubGlobal("fetch", vi.fn(service.answer));
  rendered = renderForTest(<Host />);
  await settle();
  const section = rendered.container.querySelector<HTMLElement>(".view-features-section")!;
  expect(section.querySelector("h2")).toBeNull();
  expect(section.hasAttribute("data-covers-view-left")).toBe(false);
  expect(section.querySelector("button[aria-label=Close]")).toBeNull();
  expect(section.querySelector(".view-features-count")!.textContent).toBe("1 feature");
  expect(section.querySelector(".view-features-head [aria-label='About distant features']")).not.toBeNull();
});

test("Add feature gives the next free name and the first unused colour, saves, and makes it the active one", async () => {
  const container = await open([{ ...sea, name: "Feature 1", colour: "#e07a5f" }, hills]);
  click(byRole(container, "button", "Add feature"));
  await settle();
  expect(lastSaved().features.map((feature) => [feature.id, feature.name, feature.colour])).toEqual([
    [1, "Feature 1", "#e07a5f"], [2, "Hills", "#81b29a"], [3, "Feature 2", "#3d85c6"],
  ]);
  expect(lastSaved().features[2]).toEqual({ id: 3, name: "Feature 2", colour: "#3d85c6", squares: [], blocks_sun_and_sky: false });
  expect(rowNames(container)).toEqual(["Feature 1", "Hills", "Feature 2"]);
  expect(container.querySelector(".feature-row[aria-current=true] .feature-row-name")!.textContent).toBe("Feature 2");
  click(byRole(container, "button", "Add feature"));
  await settle();
  expect(lastSaved().features.map((feature) => feature.id)).toEqual([1, 2, 3, 4]);
});

test("Rename in a feature's menu saves the name; an empty name or one another feature has is refused in the dialog and nothing is sent", async () => {
  const container = await open([sea, hills], 1);
  rename(container, "Sea", "Ocean");
  await settle();
  expect(lastSaved().features[0].name).toBe("Ocean");
  expect(container.querySelector(".project-dialog")).toBeNull();
  const saves = service.saved.length;
  rename(container, "Ocean", "hills");
  await settle();
  expect(container.querySelector("[role=alert]")!.textContent).toBe("Another feature has this name");
  expect(nameInDialog(container).getAttribute("aria-invalid")).toBe("true");
  type(nameInDialog(container), "  ");
  expect(container.querySelector("[role=alert]")!.textContent).toBe("A feature needs a name");
  expect(byRole<HTMLButtonElement>(container.querySelector(".project-dialog")!, "button", "Rename").disabled).toBe(true);
  expect(service.saved).toHaveLength(saves);
});

test("a colour saves when the picker is left", async () => {
  const container = await open([sea, hills], 1);
  typeAndLeave(field(container, "Color", "Sea"), "#112233");
  await settle();
  expect(lastSaved().features[0].colour).toBe("#112233");
});

// A maximum volume on z = 0, 30 m high; a sea with squares below the horizon
const SEA_BELOW: ViewFeatureJson = { id: 1, name: "Sea", colour: "#3d85c6", squares: [[0, 13], [1, 13], [0, 14], [0, 15]], blocks_sun_and_sky: false };
const MAX_VOLUME_30 = new THREE.BoxGeometry(10, 10, 30).translate(5, 5, 15);

async function openWithMaxVolume(stored: ViewFeatureJson[]) {
  return openToPaint(stored, 1, { maxVolume: MAX_VOLUME_30 });
}

test("a feature with squares below the horizon has no section Below the horizon, no Begins at or At level, no count, and the wall no dimmed squares or limit line", async () => {
  const container = await openWithMaxVolume([SEA_BELOW]);
  expect(container.textContent).not.toContain("Below the horizon");
  expect(container.querySelector('input[aria-label^="Begins at"], input[aria-label^="At level"]')).toBeNull();
  expect(container.textContent).not.toContain("No test point counts");
  expect([...container.querySelectorAll(".feature-details input")].map((input) => input.getAttribute("aria-label"))).toEqual(["Blocks sun and sky of Sea"]);
  const band = scene().layers.get("view_features")!;
  expect(band.children.filter((child) => child.name.startsWith("view_")).map((child) => child.name)).toEqual(["view_feature_1"]);
  expect(band.children.some((child) => child.name.includes("limit") || child.name.includes("uncounted"))).toBe(false);
});

test("the line of what a Fill left goes when another feature is selected, and on undo and redo", async () => {
  const container = await openToPaint([sea, hills], 2);
  const left = "2 squares belong to Sea and were left as they are.";
  const fill = (to: string) => {
    type(box(container, "To (bearing, °) for Hills"), to);
    type(box(container, "Top (altitude, °) for Hills"), "2");
    click(byRole(container, "button", "Fill"));
  };
  openNumbers(container);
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

test("Eye height says in its (i) that it changes the drawing and not the analysis, and what the gray picture is", async () => {
  const container = await openWithMaxVolume([sea]);
  const about = aboutText(container, "Eye height");
  expect(about).toContain("It changes the drawing only, not the analysis.");
  expect(about).toContain("the middle height of the test surfaces");
  expect(about).toContain("The gray picture on the band is what the middle of the site sees.");
  expect(container.querySelector(".view-features-section")!.textContent).not.toContain("gray picture");      // not in the panel
});

test("there is no button to look from a test surface", async () => {
  const container = await openWithMaxVolume([sea]);
  expect([...container.querySelectorAll("button")].some((button) => /Look from|middle of the site/.test(button.textContent ?? ""))).toBe(false);
});

test("the row under the active feature gives its bearings and altitudes, and names the criteria that keep the feature in view", async () => {
  const container = await open([sea, hills], 1);
  expect(container.querySelector(".feature-extent")!.textContent).toBe("Bearings 0° to 4°, altitudes 0° to 2°");
  expect(container.querySelector(".feature-used-by")!.textContent).toBe("Used by Views 1 and Views 2");
  click(byRole(container, "button", "Hills, 1 square"));
  expect(container.querySelector(".feature-used-by")!.textContent).toBe("Used by Views 2");
  click(byRole(container, "button", "Add feature"));
  await settle();
  expect(container.querySelector(".feature-used-by")!.textContent).toBe("Not used by a criterion yet");
  expect(container.querySelector(".feature-extent")!.textContent).toBe("No squares yet");
});

test("every field's accessible name holds the feature's name, and the drawing bar names the feature drawn", async () => {
  const container = await open([sea, hills], 1);
  openNumbers(container);
  const names = () => [...container.querySelectorAll(".feature-details input, .by-numbers input")].map((input) => input.getAttribute("aria-label"));
  expect(names()).toEqual(["Blocks sun and sky of Sea",
    "From (bearing, °) for Sea", "To (bearing, °) for Sea", "Bottom (altitude, °) for Sea", "Top (altitude, °) for Sea"]);
  expect(container.querySelector(".drawing-bar-feature")!.textContent).toBe("Sea");
  click(byRole(container, "button", "Hills, 1 square"));
  expect(names()).toEqual(["Blocks sun and sky of Hills",
    "From (bearing, °) for Hills", "To (bearing, °) for Hills", "Bottom (altitude, °) for Hills", "Top (altitude, °) for Hills"]);
  expect(container.querySelector(".drawing-bar-feature")!.textContent).toBe("Hills");
});

test("Numbers: Fill gives the active feature the free squares of the rectangle and says which it left; Clear takes the active feature's only", async () => {
  const container = await openToPaint([sea, hills], 2);
  openNumbers(container);
  const [from, to, bottom, top] = ["From (bearing, °)", "To (bearing, °)", "Bottom (altitude, °)", "Top (altitude, °)"].map((label) => box(container, `${label} for Hills`));
  type(from, "0");
  type(to, "6");
  type(bottom, "0");
  type(top, "2");
  click(byRole(container, "button", "Fill"));
  await settle();
  expect(lastSaved().features).toEqual([sea, { ...hills, squares: [[2, 15], [10, 16]] }]);
  expect(container.querySelector(".feature-extent")!.textContent).toBe("Bearings 4° to 22°, altitudes 0° to 4°");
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
  openNumbers(container);
  expect(byRole<HTMLButtonElement>(container, "button", "Fill").disabled).toBe(true);
  expect(byRole<HTMLButtonElement>(container, "button", "Clear").disabled).toBe(true);
  expect(byRole<HTMLButtonElement>(container, "button", "Clear").title).toBe("Remove the squares in this rectangle from the selected feature");
  click(byRole(container, "button", "Sea, 2 squares"));
  expect(byRole<HTMLButtonElement>(container, "button", "Fill").disabled).toBe(false);
  expect(byRole<HTMLButtonElement>(container, "button", "Fill").title).toBe("Assign the free squares in this rectangle to the selected feature");
  expect(byRole<HTMLButtonElement>(container, "button", "Clear").disabled).toBe(false);
  type(box(container, "From (bearing, °) for Sea"), "");
  expect(byRole<HTMLButtonElement>(container, "button", "Fill").disabled).toBe(true);
  expect(byRole<HTMLButtonElement>(container, "button", "Clear").disabled).toBe(true);
});

test("a refused save shows the service's sentences and brings the stored list back", async () => {
  const container = await open([sea, hills], 1);
  service.refuseWith = "Two distant features are called Sea; give each its own name.";
  click(byRole(container, "button", "Add feature"));
  await settle();
  expect(container.querySelector(".view-features-problem")!.textContent).toBe("Two distant features are called Sea; give each its own name.");
  expect(rowNames(container)).toEqual(["Sea", "Hills"]);
  service.refuseWith = null;
  click(byRole(container, "button", "Add feature"));
  await settle();
  expect(container.querySelector(".view-features-problem")).toBeNull();
  expect(rowNames(container)).toEqual(["Sea", "Hills", "Feature 1"]);
});

test("a feature no criterion keeps in view asks first while it has squares, and is deleted at once without; the focus goes to the next row", async () => {
  const third: ViewFeatureJson = { id: 3, name: "Lake", colour: "#9b72aa", squares: [], blocks_sun_and_sky: false };
  service = new FakeFeatures([sea, hills, third]);
  vi.stubGlobal("fetch", vi.fn(service.answer));
  rendered = renderForTest(<Host criteria={[{ id: "1", name: "Views 1", view_feature_ids: [1] }]} startsOn={2} />);
  await settle();
  const container = rendered.container;
  chooseFor(container, "Hills", "Delete");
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
  chooseFor(container, "Lake", "Delete");
  await settle();
  expect(container.querySelector(".project-dialog")).toBeNull();
  expect(lastSaved().features.map((feature) => feature.name)).toEqual(["Sea"]);
  expect(document.activeElement).toBe(byRole(container, "button", "Sea, 2 squares"));
});

test("the only feature deleted leaves the focus on Add feature", async () => {
  const container = await open([{ ...hills, squares: [] }], 2, []);
  chooseFor(container, "Hills", "Delete");
  await settle();
  expect(rowNames(container)).toEqual([]);
  expect(container.querySelector(".view-features-count")!.textContent).toBe("No distant features yet");
  expect(document.activeElement).toBe(byRole(container, "button", "Add feature"));
});

test("deleting a feature that criteria keep in view asks first and names them; Cancel changes nothing", async () => {
  const container = await open([sea, hills], 1);
  chooseFor(container, "Sea", "Delete");
  const dialog = container.querySelector<HTMLElement>(".project-dialog")!;
  expect(dialog.textContent).toContain("Sea is kept in view by Views 1 and Views 2. Deleting it takes it out of there too, and its 2 squares are lost. " +
    "This cannot be undone.");
  expect(service.saved).toHaveLength(0);
  click(byRole(dialog, "button", "Cancel"));
  expect(container.querySelector(".project-dialog")).toBeNull();
  expect(service.saved).toHaveLength(0);
  chooseFor(container, "Sea", "Delete");
  click(byRole(container.querySelector<HTMLElement>(".project-dialog")!, "button", "Delete feature"));
  await settle();
  expect(lastSaved().features.map((feature) => feature.name)).toEqual(["Hills"]);
  expect(document.activeElement).toBe(byRole(container, "button", "Hills, 1 square"));
});

test("while a run is in progress every control that saves is off and says why; looking around and choosing a feature still work", async () => {
  const container = await openToPaint([sea, hills], 1);
  openNumbers(container);
  const button = (label: string) => byRole<HTMLButtonElement>(container, "button", label);
  click(button("Fill"));                              // a step to undo, made before the run
  await settle();
  const saves = service.saved.length;
  rendered!.rerender(<Host startsOn={1} maxVolume={MAX_VOLUME} disabledReason="A run is in progress" />);
  for (const label of ["Paint", "Erase", "Box", "Add feature", "Fill", "Clear", "Undo", "Redo"]) {
    expect(button(label).disabled, label).toBe(true);
  }
  for (const label of ["Paint", "Fill", "Add feature"]) expect(button(label).title, label).toBe("A run is in progress");
  expect(field(container, "Color", "Sea").disabled).toBe(true);
  click(button("Actions for Sea"));
  expect([...container.querySelectorAll("[role=menuitem]")].map((item) => [item.textContent, item.getAttribute("aria-disabled")])).toEqual([["Rename", "true"], ["Color", "true"], ["Delete", "true"]]);
  expect(container.querySelector(".action-menu-reason")!.textContent).toBe("A run is in progress");
  click(button("Actions for Sea"));
  expect(eyeField(container).disabled).toBe(true);
  expect(container.querySelector(".drawing-bar-note")!.textContent).toBe("A run is in progress");
  expect(button("Look around").disabled).toBe(false);
  click(button("Hills, 1 square"));
  expect(container.querySelector(".feature-row[aria-current=true] .feature-row-name")!.textContent).toBe("Hills");
  act(() => button("Look around").focus());
  pressKey(button("Look around"), "z", { ctrlKey: true });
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
  const colour = field(container, "Color", "Sea");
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
  openNumbers(container);
  expect(container.querySelector("[role=alert]")!.textContent).toBe("The distant features could not be loaded.");
  expect(container.querySelector(".view-features-count")).toBeNull();     // it does not say there are none before it knows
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
  expect(container.querySelector(".view-features-count")!.textContent).toBe("1 feature");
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

test("with a maximum volume, the eye height typed in the pane is saved with the features and the main view's band shows them", async () => {
  await openToPaint([sea], null);
  const band = scene().layers.get("view_features")!;
  expect(band.children.filter((child) => child.name === "view_feature_1")).toHaveLength(1);
  const eye = eyeField(rendered!.container);
  expect(eye.value).toBe("10");
  expect(eye.disabled).toBe(false);
  typeAndLeave(eye, "4");
  await settle();
  expect(lastSaved().eye_height_m).toBe(4);
  expect(lastSaved().features).toEqual([sea]);
  expect(scene().skylines.at(-1)!.eye).toEqual([5, 5, 4]);
});

test("the eye height cannot be typed before the features have loaded", async () => {
  let release = () => {};
  const gate = new Promise<void>((resolve) => { release = resolve; });
  service = new FakeFeatures([sea]);
  const answer = service.answer;
  vi.stubGlobal("fetch", vi.fn(async (address: string, init?: RequestInit) => {
    await gate;
    return answer(address, init);
  }));
  rendered = renderForTest(<Host maxVolume={MAX_VOLUME} />);
  expect(eyeField(rendered.container).disabled).toBe(true);
  release();
  await settle();
  expect(eyeField(rendered.container).disabled).toBe(false);
});

test("the eye height field shows the default without saving it; a height out of range is refused in the field; emptied, it goes back to the default", async () => {
  const container = await openWithMaxVolume([sea]);
  const eye = eyeField(container);
  expect(eye.value).toBe("10");
  type(eye, "3");
  expect(service.saved).toHaveLength(0);                     // only when the field is left
  typeAndLeave(eye, "3");
  await settle();
  expect(lastSaved().eye_height_m).toBe(3);
  expect(scene().skylines.at(-1)!.eye).toEqual([5, 5, 3]);
  const saves = service.saved.length;
  typeAndLeave(eye, "31");                                   // above the top of the maximum volume
  await settle();
  expect(service.saved).toHaveLength(saves);
  expect(container.querySelector(".view-features-eye [role=alert]")!.textContent).toBe("Enter a height from 0 to 30 m");
  typeAndLeave(eye, "");
  await settle();
  expect(lastSaved().eye_height_m).toBeNull();
  expect(eye.value).toBe("10");
});

test("when the eye stands inside a building the pane says so, and the band draws no grey picture", async () => {
  const inside = "The eye is inside a building at this height, so the gray picture shows its inside. Change the eye height.";
  const container = await openToPaint([sea], 1);
  expect(container.textContent).not.toContain(inside);
  rendered!.rerender(<Host startsOn={1} maxVolume={MAX_VOLUME} context={new THREE.BoxGeometry(20, 20, 20).translate(5, 5, 10)} />);
  expect(container.textContent).toContain(inside);
  const wall = scene().layers.get("view_features")!.children.find((child) => child.name === "band_skyline") as THREE.Mesh;
  expect((wall.material as THREE.ShaderMaterial).uniforms.skyline.value).toBeNull();
});

test("Include below the horizon is off without squares there and on with them; turning it off takes them from every feature as one step of undo", async () => {
  const container = await openWithMaxVolume([sea, hills]);
  expect(belowHorizonToggle(container).checked).toBe(false);
  rendered!.unmount();
  const ridge: ViewFeatureJson = { id: 3, name: "Ridge", colour: "#f2cc8f", squares: [[40, 14], [40, 15]], blocks_sun_and_sky: false };
  const opened = await openWithMaxVolume([SEA_BELOW, hills, ridge]);
  const toggleOf = () => belowHorizonToggle(opened);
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
  openNumbers(container);
  const [from, to, bottom, top] = ["From (bearing, °)", "To (bearing, °)", "Bottom (altitude, °)", "Top (altitude, °)"].map((label) => box(container, `${label} for Sea`));
  type(from, "20");
  type(to, "22");
  type(bottom, "-4");
  type(top, "2");
  click(byRole(container, "button", "Fill"));
  await settle();
  expect(lastSaved().features[0].squares).toEqual([[0, 15], [1, 15], [10, 15]]);
  expect(container.textContent).toContain("The squares below the horizon were left out. Turn on Include below the horizon to fill them.");
  click(belowHorizonToggle(container));
  click(byRole(container, "button", "Fill"));
  await settle();
  expect(lastSaved().features[0].squares).toEqual([[0, 15], [1, 15], [10, 13], [10, 14], [10, 15]]);
});

test("while a run is in progress Include below the horizon cannot be changed and says why", async () => {
  const container = await openToPaint([SEA_BELOW], 1, { maxVolume: MAX_VOLUME_30, disabledReason: "A run is in progress" });
  const toggle = belowHorizonToggle(container);
  expect([toggle.disabled, toggle.closest("label")!.title]).toEqual([true, "A run is in progress"]);
});

// ---- Blocks sun and sky ----

const tick = (container: HTMLElement, name: string) => container.querySelector<HTMLInputElement>(`input[aria-label="Blocks sun and sky of ${name}"]`)!;
const obstacleNoteText = (container: HTMLElement) => container.querySelector(".feature-obstacle-note")?.textContent ?? null;

test("Blocks sun and sky is off for a feature without the field, and ticking it saves blocks_sun_and_sky true", async () => {
  const { blocks_sun_and_sky: _left, ...old } = sea;
  const container = await open([old as ViewFeatureJson, hills], 1);
  expect(tick(container, "Sea").checked).toBe(false);
  expect(tick(container, "Sea").closest("label")!.textContent).toBe("Blocks sun and sky");
  expect(aboutText(container, "Blocks sun and sky")).toBe("For distant things, such as a mountain or a far tower. Views criteria ignore it.");
  click(tick(container, "Sea"));
  await settle();
  expect(lastSaved().features[0]).toEqual({ ...old, blocks_sun_and_sky: true });
  expect(tick(container, "Sea").checked).toBe(true);
  click(tick(container, "Sea"));
  await settle();
  expect(lastSaved().features[0].blocks_sun_and_sky).toBe(false);
});

test("the tick is off while a run is in progress and says why", async () => {
  const container = await openToPaint([sea, hills], 1, { disabledReason: "A run is in progress" });
  expect([tick(container, "Sea").disabled, tick(container, "Sea").closest("label")!.title]).toEqual([true, "A run is in progress"]);
});

test("the note under the tick shows only while it is on", async () => {
  const container = await open([{ ...sea, blocks_sun_and_sky: true }, hills], 1);
  expect(obstacleNoteText(container)).toBe("Only 2° high, so it blocks little sun.");
  click(tick(container, "Sea"));
  await settle();
  expect(obstacleNoteText(container)).toBeNull();
  click(byRole(container, "button", "Hills, 1 square"));
  expect(obstacleNoteText(container)).toBeNull();
  click(tick(container, "Hills"));
  await settle();
  expect(obstacleNoteText(container)).toBe("Only 4° high, so it blocks little sun.");
});

test("a ticked feature's row says so in its name and shows a mark; an unticked one has neither", async () => {
  const container = await open([{ ...sea, blocks_sun_and_sky: true }, hills], 2);
  const rows = [...container.querySelectorAll<HTMLElement>(".feature-row")];
  expect(rows.map((row) => row.getAttribute("aria-label"))).toEqual(["Sea, 2 squares, blocks sun and sky", "Hills, 1 square"]);
  const mark = rows[0].querySelector<HTMLElement>(".feature-row-obstacle")!;
  expect([mark.getAttribute("aria-hidden"), mark.title]).toEqual(["true", "Blocks sun and sky"]);
  expect(rows[1].querySelector(".feature-row-obstacle")).toBeNull();
});

// ---- The tools, worked in the main view (as in the window's 3D view) ----

test("a drag with Paint gives every square along its path to the active feature and saves once, on release", async () => {
  const container = await openToPaint([sea, hills], 2);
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
  const container = await openToPaint([sea, hills], 2);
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
  const lake: ViewFeatureJson = { id: 3, name: "Lake", colour: "#9b72aa", squares: [[3, 15]], blocks_sun_and_sky: false };
  const container = await openToPaint([sea, hills, lake], 2);
  tool(container, "Paint");
  down([0, 15]);
  move([3, 15]);
  up([3, 15]);
  await settle();
  expect(container.textContent).toContain("3 squares belong to other features and were left as they are.");
});

test("Erase takes squares from the active feature only; over other features' squares it saves nothing and adds no undo step", async () => {
  const container = await openToPaint([sea, hills], 2);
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
  const container = await openToPaint([sea, hills], 2);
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

test("with a tool on, the scene's left button works the tool; with Look around it orbits again; the tools are toggle buttons", async () => {
  const container = await openToPaint([sea, hills], 1);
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
  const container = await openToPaint([sea, hills], 2);
  tool(container, "Paint");
  down([20, 15]);
  expect(strokeDrawn()).toEqual({ added: 1, taken: 0 });
  pressKey(document, "Escape");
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
  const container = await openToPaint([sea, hills], 1);
  tool(container, "Paint");
  down([0, 15]);                                      // Sea's own square
  up([0, 15]);
  await settle();
  expect(service.saved).toHaveLength(0);
  expect(byRole<HTMLButtonElement>(container, "button", "Undo").disabled).toBe(true);
});

test("Undo brings back the squares as they were before the stroke and saves them; Redo does the stroke again", async () => {
  const container = await openToPaint([sea, hills], 2);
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
  // Ctrl+Z with the focus in the pane, not in a text field
  act(() => byRole(container, "button", "Paint").focus());
  pressKey(byRole(container, "button", "Paint"), "z", { ctrlKey: true });
  await settle();
  expect(lastSaved().features).toEqual([sea, hills]);
  // and not while typing in a field
  const saves = service.saved.length;
  openNumbers(container);
  const from = box(container, "From (bearing, °) for Hills");
  act(() => from.focus());
  pressKey(from, "y", { ctrlKey: true });
  await settle();
  expect(service.saved).toHaveLength(saves);
});

test("a Fill of Numbers is a step of undo too, and a refused save brings the stored list back with no step left", async () => {
  const container = await openToPaint([sea, hills], 2);
  openNumbers(container);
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

test("closing the section during a stroke saves nothing", async () => {
  function Closable() {
    const [shown, setShown] = useState(true);
    return <><button type="button" onClick={() => setShown(false)}>Hide</button>{shown && <Host startsOn={2} maxVolume={MAX_VOLUME} />}</>;
  }
  service = new FakeFeatures([sea, hills]);
  vi.stubGlobal("fetch", vi.fn(service.answer));
  rendered = renderForTest(<Closable />);
  await settle();
  tool(rendered.container, "Paint");
  down([20, 15]);
  move([21, 15]);
  click(byRole(rendered.container, "button", "Hide"));
  expect(rendered.container.querySelector(".view-features-section")).toBeNull();
  await settle();
  expect(service.saved).toHaveLength(0);
  expect(scene().toolHoldsLeftButton).toBe(false);
});

test("a cancelled pointer gives the stroke up and saves nothing; a left button let go while the right one is held ends it as a release", async () => {
  const container = await openToPaint([sea, hills], 2);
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

test("a color picked while a stroke is open is saved with the stored squares; the release then saves the stroke as one step", async () => {
  const container = await openToPaint([sea, hills], 2);
  tool(container, "Paint");
  const color = field(container, "Color", "Hills");
  type(color, "#445566");
  down([20, 15]);                                     // a free square, given to Hills in the draft
  act(() => { color.dispatchEvent(new Event("change", { bubbles: true })); });
  await settle();
  const colored = { ...hills, colour: "#445566" };
  expect(lastSaved().features).toEqual([sea, colored]);
  up([20, 15]);
  await settle();
  expect(lastSaved().features).toEqual([sea, { ...colored, squares: [[10, 16], [20, 15]] }]);
  click(byRole(container, "button", "Undo"));
  await settle();
  expect(lastSaved().features).toEqual([sea, colored]);
  expect(byRole<HTMLButtonElement>(container, "button", "Undo").disabled).toBe(true);
});

test("a drag of many moves over the same square builds the band once and tells the stroke only when its squares change", async () => {
  const container = await openToPaint([sea, hills], 2);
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
  const container = await openToPaint([sea, hills], 2);
  tool(container, "Erase");
  down([10, 16]);
  move([8, 16]);
  expect(strokeDrawn()).toEqual({ added: 0, taken: 1 });                       // [9, 16] and [8, 16] belong to no feature
  pressKey(document, "Escape");
  tool(container, "Box");
  down([0, 16]);
  move([1, 15]);
  expect(strokeDrawn()).toEqual({ added: 2, taken: 0 });                       // Sea's two squares are not free
  pressKey(document, "Alt");
  expect(strokeDrawn()).toEqual({ added: 0, taken: 0 });                       // and not Hills' to take
  act(() => { document.dispatchEvent(new KeyboardEvent("keyup", { key: "Alt", bubbles: true })); });
  expect(strokeDrawn()).toEqual({ added: 2, taken: 0 });
});

test("undo after a rename keeps the new name; after a delete it does not bring the feature back", async () => {
  const container = await openToPaint([sea, hills], 2);
  tool(container, "Paint");
  down([20, 15]);
  up([20, 15]);
  await settle();
  rename(container, "Hills", "Peaks");
  await settle();
  click(byRole(container, "button", "Undo"));
  await settle();
  expect(lastSaved().features).toEqual([sea, { ...hills, name: "Peaks" }]);
  click(byRole(container, "button", "Redo"));
  await settle();
  chooseFor(container, "Peaks", "Delete");                         // Peaks, which no criterion keeps: it has a square, so it asks
  click(byRole(container.querySelector<HTMLElement>(".project-dialog")!, "button", "Delete feature"));
  await settle();
  expect(lastSaved().features.map((feature) => feature.name)).toEqual(["Sea"]);
  click(byRole(container, "button", "Undo"));
  await settle();
  expect(lastSaved().features).toEqual([sea]);                                  // Sea as it was, Peaks still gone
});

test("the text at the pointer names the square under it, its feature, and where a sight line there meets the ground", async () => {
  await openToPaint([{ ...sea, squares: [[100, 13]] }, hills], 1);
  move([100, 13]);
  // Without a terrain the ground is the base of the maximum volume, the eye 10 m above it: a sight line 3 degrees down meets it 191 m away
  expect(scene().pointerText).toBe("Bearing 200 to 202, altitude -4 to -2: Sea. A sight line here meets the ground 191 m away.");
  // The sight line runs from the eye to where the middle of the square lands, so it ends on its square
  const sight = scene().layers.get("view_pointer")!.getObjectByName("pointer_sight_line") as THREE.Line;
  const ends = sight.geometry.getAttribute("position");
  expect([ends.getX(0), ends.getY(0), ends.getZ(0)]).toEqual(BAND.eye);
  [ends.getX(1), ends.getY(1), ends.getZ(1)].forEach((value, index) => expect(value).toBeCloseTo(middleOf([100, 13])[index], 4));
  move([50, 20]);
  expect(scene().pointerText).toBe("Bearing 100 to 102, altitude 10 to 12.");
  act(() => scene().sendPointerRay(null));
  expect(scene().pointerText).toBeNull();
  expect(scene().layers.get("view_pointer")).toBeNull();
});

test("a click aimed at the ground inside the band paints the square of the wall behind it, below the ground level", async () => {
  const container = await openToPaint([sea, hills], 2);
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
  await openToPaint([{ ...sea, squares: [[100, 13]] }, hills], 1, { terrain });
  move([100, 13]);
  expect(scene().pointerText).toBe("Bearing 200 to 202, altitude -4 to -2: Sea. A sight line here meets the ground 763 m away.");
});

test("when the pane opens the camera frames the band", async () => {
  await openToPaint([sea, hills], 1);
  // No square below the horizon: the wall starts at the horizon, which does not change the framing
  expect(scene().framedBands.at(-1)).toEqual({ ...BAND, bottomDeg: 0 });
});

test("with no active feature the tools are off and a line says to add a feature", async () => {
  const container = await openToPaint([], null);
  for (const name of ["Paint", "Erase", "Box"]) expect(byRole<HTMLButtonElement>(container, "button", name).disabled).toBe(true);
  expect(container.textContent).toContain("Add a feature to paint");
  expect(scene().toolHoldsLeftButton).toBe(false);
});

test("with Include below the horizon off, a drag down stops at the horizon", async () => {
  const container = await openToPaint([sea, hills], 2);
  expect(belowHorizonToggle(container).checked).toBe(false);
  tool(container, "Paint");
  down([20, 16]);
  move([20, 15]);
  move([20, 10]);                                     // below the horizon: off the wall
  up([20, 10]);
  await settle();
  expect(squaresOf(lastSaved(), 2)).toEqual([[10, 16], [20, 15], [20, 16]]);
});

// ---- New with the pane ----

test("Fade context is off at first, not saved, and reaches the painting", async () => {
  const container = await openToPaint([sea, hills], 1);
  const fade = box(container, "Fade context");
  expect(fade.checked).toBe(false);
  expect(fade.closest("label")!.title).toBe("Draws the context and the terrain faint, so the band behind them shows");
  expect(lastPainting!.fade).toBe(false);
  const orders = () => { const found: number[] = []; scene().layers.get("view_features")!.traverse((object) => found.push(object.renderOrder)); return found; };
  const before = orders();
  click(fade);
  await settle();
  expect(box(container, "Fade context").checked).toBe(true);
  expect(lastPainting!.fade).toBe(true);
  expect(orders()).toEqual(before.map((order) => order - 10));
  expect(service.saved).toHaveLength(0);
});

test("another tool of the view sets the pane back to Look around; choosing Paint ends the other tools", async () => {
  const endOtherTools = vi.fn();
  const container = await openToPaint([sea, hills], 1, { endOtherTools });
  tool(container, "Look around");
  expect(endOtherTools).not.toHaveBeenCalled();
  tool(container, "Paint");
  expect(endOtherTools).toHaveBeenCalledTimes(1);
  expect(scene().toolHoldsLeftButton).toBe(true);
  rendered!.rerender(<Host startsOn={1} maxVolume={MAX_VOLUME} endOtherTools={endOtherTools} otherToolOn />);
  expect(byRole(container, "button", "Look around").getAttribute("aria-pressed")).toBe("true");
  expect(scene().toolHoldsLeftButton).toBe(false);
  expect(endOtherTools).toHaveBeenCalledTimes(1);
});

test("a run started while Paint is on sets Look around, which stays after the run", async () => {
  const container = await openToPaint([sea, hills], 1);
  tool(container, "Paint");
  rendered!.rerender(<Host startsOn={1} maxVolume={MAX_VOLUME} disabledReason="A run is in progress" />);
  expect(byRole(container, "button", "Look around").getAttribute("aria-pressed")).toBe("true");
  expect(scene().toolHoldsLeftButton).toBe(false);
  rendered!.rerender(<Host startsOn={1} maxVolume={MAX_VOLUME} />);
  expect(byRole(container, "button", "Look around").getAttribute("aria-pressed")).toBe("true");
  expect(scene().toolHoldsLeftButton).toBe(false);
});

test("without a maximum volume there is no painting, the tools wait and say why, and the list and Numbers work", async () => {
  const container = await open([sea, hills], 2);
  openNumbers(container);
  expect(lastPainting).toBeNull();
  for (const name of ["Paint", "Erase", "Box"]) expect(byRole<HTMLButtonElement>(container, "button", name).disabled).toBe(true);
  expect(container.querySelector(".drawing-bar-note")!.textContent).toBe("Add a maximum volume to see the band.");
  expect(eyeField(container)).toBeNull();
  click(byRole(container, "button", "Sea, 2 squares"));
  expect(container.querySelector(".feature-row[aria-current=true] .feature-row-name")!.textContent).toBe("Sea");
  type(box(container, "From (bearing, °) for Sea"), "20");
  type(box(container, "To (bearing, °) for Sea"), "22");
  type(box(container, "Top (altitude, °) for Sea"), "2");
  click(byRole(container, "button", "Fill"));
  await settle();
  expect(lastSaved().features[0].squares).toEqual([[0, 15], [1, 15], [10, 15]]);
});

test("Ctrl+Z undoes a stroke with the pointer in the view only while a painting tool is on", async () => {
  const container = await openToPaint([sea, hills], 2);
  tool(container, "Paint");
  down([20, 15]);
  up([20, 15]);
  await settle();
  const saves = service.saved.length;
  tool(container, "Look around");
  move([30, 15]);                                     // the pointer in the view, the focus nowhere in the pane
  pressKey(document.body, "z", { ctrlKey: true });
  await settle();
  expect(service.saved).toHaveLength(saves);          // Look around: the key goes where it went before
  tool(container, "Paint");
  move([31, 15]);
  pressKey(document.body, "z", { ctrlKey: true });
  await settle();
  expect(lastSaved().features).toEqual([sea, hills]);
  act(() => scene().sendPointerRay(null));            // the pointer out of the view
  pressKey(document.body, "y", { ctrlKey: true });
  await settle();
  expect(lastSaved().features).toEqual([sea, hills]);
});

test("the fields of Numbers show only while it is chosen, and the view then turns as with Look around", async () => {
  const container = await openToPaint([sea], 1);
  const pressed = () => [...container.querySelectorAll(".drawing-bar [aria-pressed=true]")].map((each) => each.textContent);
  expect([pressed(), container.querySelector(".by-numbers")]).toEqual([["Look around"], null]);
  tool(container, "Paint");
  openNumbers(container);
  expect(pressed()).toEqual(["Numbers"]);
  expect(container.querySelectorAll(".by-numbers input")).toHaveLength(4);
  expect(scene().toolHoldsLeftButton).toBe(false);
  tool(container, "Paint");
  expect([pressed(), container.querySelector(".by-numbers")]).toEqual([["Paint"], null]);
});

test("the panel holds the features and the eye height, the bar the tools", async () => {
  const container = await openToPaint([sea, hills], 1);
  const panel = container.querySelector<HTMLElement>(".view-features-section")!;
  expect([...panel.querySelectorAll("button")].map((button) => button.getAttribute("aria-label") ?? button.textContent)).toEqual([
    "About distant features", "Add feature", "Sea, 2 squares", "Actions for Sea", "About blocks sun and sky", "Hills, 1 square", "Actions for Hills", "About eye height"]);
  expect(panel.querySelector(".feature-item-active .feature-details")).not.toBeNull();
  expect(panel.querySelectorAll(".feature-details")).toHaveLength(1);
});

test("Ctrl+Z with the pointer over the drawing bar undoes, with Look around on too", async () => {
  const container = await openToPaint([sea, hills], 2);
  openNumbers(container);
  click(byRole(container, "button", "Fill"));
  await settle();
  const saves = service.saved.length;
  pressKey(document.body, "z", { ctrlKey: true });
  await settle();
  expect(service.saved).toHaveLength(saves);
  act(() => { container.querySelector(".drawing-bar")!.dispatchEvent(new MouseEvent("pointerover", { bubbles: true })); });
  pressKey(document.body, "z", { ctrlKey: true });
  await settle();
  expect(lastSaved().features).toEqual([sea, hills]);
});
